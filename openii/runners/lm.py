"""lm-evaluation-harness runner: generative tasks only (chat-completions safe)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..common import ROOT, Profile, ensure_bin, read_json, sh, timeout_msg, write_json

HARNESS = ROOT / "vendor" / "lm-evaluation-harness"
CLI = HARNESS / ".venv" / "bin" / "lm-eval"

NAME = "lm"


def _model_args(prof: Profile) -> str:
    # NOTE: `generation_kwargs` is *not* a recognized model_arg for the API
    # model classes in lm-eval: it is silently dropped. Per-request fields
    # (chat_template_kwargs, reasoning_effort, ...) go via --gen_kwargs, which
    # lm-eval merges into the chat-completions payload.
    args = (
        f"model={prof.model},"
        f"base_url={prof.base_url},"
        f"timeout={900 if prof.reasoning.on else 300},"
        f"num_concurrent={prof.concurrency}"
    )
    if prof.reasoning.on and prof.reasoning.think_end_token:
        # server returns thinking inline in `content`: strip up to this token
        args += f",think_end_token={prof.reasoning.think_end_token}"
    return args


def max_gen_toks(prof: Profile, spec) -> int | None:
    """Generation budget override for a task, or None for the task default.

    Reasoning on: every task gets reasoning.max_tokens, because thinking
    tokens count against max_tokens and task defaults (128-1024) would cut the
    answer off. profile.gen_cap (a gateway-timeout clamp) still applies.
    Reasoning off: only long-generation (cap_gen) tasks are clamped.
    """
    if prof.reasoning.on:
        budget = prof.reasoning.max_tokens
        return min(budget, prof.gen_cap) if prof.gen_cap else budget
    if spec.cap_gen and prof.gen_cap:
        return prof.gen_cap
    return None


def _gen_kwargs_args(prof: Profile, spec) -> list[str]:
    """Build --gen_kwargs: reasoning fields + generation budget.

    With reasoning on, task stop sequences are dropped (until=[]): servers
    apply stop strings to the thinking text too, so a few-shot stop such as
    "\n\n" would end generation inside the reasoning.
    """
    pairs: list[str] = []
    for key, val in prof.reasoning.extra().items():
        # repr() is ast.literal_eval-compatible (True/False, single quotes).
        pairs.append(f"{key}={val!r}")
    mgt = max_gen_toks(prof, spec)
    if mgt:
        pairs.append(f"max_gen_toks={mgt}")
    if prof.reasoning.on:
        pairs.append("until=[]")
    if not pairs:
        return []
    return ["--gen_kwargs"] + pairs


def _parse_task(outdir: Path, task: str, metric: str) -> dict:
    """Read the new-CLI results file -> {value, n, detail}."""
    files = sorted(outdir.glob("*/results_*.json")) or sorted(
        outdir.glob("results_*.json")
    )
    if not files:
        raise FileNotFoundError(str(outdir))
    data = read_json(files[-1])
    entries = data.get("results", {})
    # Prefer the exact task key; fall back to a prefix match (versioned or
    # suffixed result keys) only when there is no exact entry.
    entry = entries.get(task)
    if entry is None:
        for key, e in entries.items():
            if key.startswith(task):
                entry = e
                break
    if entry is None:
        raise RuntimeError(f"no results entry for task {task} in {files[-1]}")
    # Group aggregates (e.g. leaderboard_instruction_following) carry no
    # metrics themselves; the subtask entries do. Fall back to the first
    # subtask when the matched entry has no numeric metric.
    if not any(isinstance(v, (int, float)) and "stderr" not in k
               for k, v in entry.items()):
        subtasks = data.get("group_subtasks", {}).get(task, [])
        for st in subtasks:
            if st in entries:
                entry = entries[st]
                break
    key = None
    for k in (f"{metric},none", metric):
        if k in entry:
            key = k
            break
    if key is None:
        candidates = [k for k, v in entry.items()
                      if k.startswith(metric) and "stderr" not in k
                      and isinstance(v, (int, float))]
        if len(candidates) == 1:
            key = candidates[0]
    if key is None:
        # unambiguous fallback: exactly one numeric metric (besides sample_len)
        numeric = [k for k, v in entry.items()
                   if "stderr" not in k and k != "sample_len"
                   and isinstance(v, (int, float))]
        if len(numeric) == 1:
            key = numeric[0]
        else:
            avail = [k for k, v in entry.items()
                     if "stderr" not in k and isinstance(v, (int, float))]
            raise RuntimeError(f"metric {metric} not in results (have: {avail})")
    value = float(entry[key])
    stderr = _stderr_for(entry, key)
    # longbench-style scores: normalize a 0-100 scale to 0-1 if needed
    # (the vendored harness reports 0-1, but stay version-tolerant).
    if value > 1.0:
        value = value / 100.0
        stderr = stderr / 100.0 if stderr is not None else None
    n = entry.get("sample_len") or (data.get("n-samples", {}).get(task) or {}).get("effective")
    detail = {k: v for k, v in entry.items() if "stderr" not in k}
    detail["metric_key"] = key
    return {"value": value, "n": n, "stderr": stderr, "detail": detail}


def _stderr_for(entry: dict, key: str) -> float | None:
    """lm-eval reports the standard error of `metric,filter` as
    `metric_stderr,filter` (or "N/A" when it could not be computed)."""
    metric, _, filt = key.partition(",")
    v = entry.get(f"{metric}_stderr,{filt}" if filt else f"{metric}_stderr")
    return float(v) if isinstance(v, (int, float)) else None


# lm-eval substitutes this for a null `content` (e.g. the answer stayed in a
# reasoning field, or generation ran out of tokens). The default is "", which
# is indistinguishable from an empty answer, so OpenII sets its own marker.
NULL_MARKER = "[openii:null-content]"
INVALID_MARKER = "[invalid]"  # lm-eval regex filters' no-match fallback


def _flatten(x) -> list[str]:
    if isinstance(x, str):
        return [x]
    if isinstance(x, (list, tuple)):
        return [s for item in x for s in _flatten(item)]
    return [] if x is None else [str(x)]


def sample_health(outdir: Path) -> dict | None:
    """Per-task response health from lm-eval's --log_samples output.

    null:     the API returned no content at all
    empty:    content was blank
    unparsed: the answer extractor found nothing (regex fallback or blank)
    """
    files = sorted(outdir.glob("**/samples_*.jsonl"))
    if not files:
        return None
    n = null = empty = unparsed = 0
    for f in files:
        # split on "\n" only: str.splitlines() also breaks on U+2028, U+0085,
        # form feed etc., which json.dumps(ensure_ascii=False) leaves raw
        # inside strings (GPQA's questions contain U+2028)
        for line in f.read_text(errors="replace").split("\n"):
            if not line.strip():
                continue
            try:
                s = json.loads(line)
            except json.JSONDecodeError:
                continue  # a damaged line must not fail the whole engine
            n += 1
            raw = _flatten(s.get("resps"))
            if any(r == NULL_MARKER for r in raw):
                null += 1
            elif all(not r.strip() for r in raw):
                empty += 1
            filtered = _flatten(s.get("filtered_resps"))
            if not filtered or all(f_.strip() in ("", INVALID_MARKER, NULL_MARKER)
                                   for f_ in filtered):
                unparsed += 1
    return {"n": n, "null": null, "empty": empty, "unparsed": unparsed}


def _sandboxed(cmd: list[str], env: dict, outdir: Path) -> tuple[list[str], dict]:
    """Run lm-eval as an unprivileged user when the container entrypoint set
    one up (OPENII_SANDBOX_UID/GID/HOME). HumanEval executes model-written
    code inside lm-eval; as this user it cannot read the Docker client key
    (kept under /root), so it cannot drive the privileged DinD daemon.
    Outside the container nothing changes."""
    uid, gid = env.get("OPENII_SANDBOX_UID"), env.get("OPENII_SANDBOX_GID")
    home = env.get("OPENII_SANDBOX_HOME")
    if not (uid and gid and home) or os.geteuid() != 0:
        return cmd, env
    outdir.mkdir(parents=True, exist_ok=True)
    for d, _dirs, files in os.walk(outdir):
        os.chown(d, int(uid), int(gid))
        for f in files:
            os.chown(os.path.join(d, f), int(uid), int(gid))
    env = {k: v for k, v in env.items() if not k.startswith("DOCKER_")}
    env.update(HOME=home, HF_HOME=f"{home}/huggingface", XDG_CACHE_HOME=f"{home}/.cache")
    return ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups",
            "--no-new-privs", "--", *cmd], env


def _budget_warning(prof: Profile) -> str | None:
    if prof.reasoning.on and prof.gen_cap and prof.gen_cap < prof.reasoning.max_tokens:
        return (f"[lm] WARNING: reasoning is on but gen_cap={prof.gen_cap} < "
                f"reasoning.max_tokens={prof.reasoning.max_tokens}; long "
                f"thinking will be truncated (answers may come back empty)")
    return None


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(CLI)
    env = profile.env()
    # HumanEval's code_eval metric refuses to execute model-generated code
    # unless explicitly allowed. This is a sandboxed eval host; the generated
    # code is scored in-process with a timeout, which is the benchmark's design.
    env["HF_ALLOW_CODE_EVAL"] = "1"
    env["LMEVAL_MODEL_NONE_ANSWER_PLACEHOLDER"] = NULL_MARKER
    if prof_warn := _budget_warning(profile):
        print(prof_warn, file=sys.stderr)
    # Resume: keep results already in <run>/lm.json (from an earlier, partly
    # failed run into the same --run-dir) and only run the missing tasks.
    prev = out / f"{NAME}.json"
    benchmarks: dict = read_json(prev).get("benchmarks", {}) if prev.exists() else {}
    failures: list[str] = []
    for i, spec in enumerate(tier.lm, 1):
        outdir = out / NAME / spec.task
        if spec.task in benchmarks:
            print(f"[lm] ({i}/{len(tier.lm)}) {spec.task}: already done, skipping")
            continue
        print(f"[lm] ({i}/{len(tier.lm)}) {spec.task} (limit={spec.limit})")
        cmd = [
            str(CLI), "run",
            "--model", "local-chat-completions",
            "--model_args", _model_args(profile),
            "--tasks", spec.task,
            "--include_path", "openii/tasks/lm",
            "--apply_chat_template",
            "--output_path", str(outdir),
            # humaneval & friends are marked UNSAFE_CODE; this eval host
            # deliberately executes model-generated code (scored in-process
            # with a timeout). Confirm it up front so tasks don't bail.
            "--confirm_run_unsafe_code",
            # per-question prompts/responses, for the response-health check
            # and for inspecting failures
            "--log_samples",
        ]
        if spec.limit is not None:
            cmd += ["--limit", str(spec.limit)]
        if spec.num_fewshot is not None:
            cmd += ["--num_fewshot", str(spec.num_fewshot)]
        if spec.system:
            cmd += ["--system_instruction", spec.system]
        cmd += _gen_kwargs_args(profile, spec)
        cmd, task_env = _sandboxed(cmd, env, outdir)
        limit = profile.timeout("lm_task")
        r = sh(cmd, cwd=ROOT, env=task_env, log=out / NAME / f"{spec.task}.log", timeout=limit)
        try:
            if r.returncode != 0:
                raise RuntimeError(
                    f"{timeout_msg(r, limit)}; see {out/NAME/(spec.task + '.log')}"
                )
            benchmarks[spec.task] = _parse_task(outdir, spec.task, spec.metric)
            health = sample_health(outdir)
            if health:
                benchmarks[spec.task]["health"] = health
        except (RuntimeError, FileNotFoundError) as e:
            failures.append(f"{spec.task}: {e}")
            print(f"[lm]   {spec.task} FAILED: {e}", file=sys.stderr)
            continue
        print(f"[lm]   {spec.task}: {benchmarks[spec.task]['value']:.4f}")
        write_json(prev, {"engine": NAME, "benchmarks": benchmarks})  # incremental

    write_json(out / f"{NAME}.json", {"engine": NAME, "benchmarks": benchmarks})
    if failures and not benchmarks:
        raise RuntimeError(f"all {len(tier.lm)} tasks failed: {failures}")
    if failures:
        print(f"[lm] {len(failures)}/{len(tier.lm)} tasks failed: {failures}",
              file=sys.stderr)
