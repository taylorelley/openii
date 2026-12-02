"""lm-evaluation-harness runner: generative tasks only (chat-completions safe)."""

from __future__ import annotations

import sys
from pathlib import Path

from ..common import ROOT, Profile, ensure_bin, read_json, sh, write_json

HARNESS = ROOT / "vendor" / "lm-evaluation-harness"
CLI = HARNESS / ".venv" / "bin" / "lm-eval"

NAME = "lm"


def _model_args(prof: Profile) -> str:
    # NOTE: `generation_kwargs` is *not* a recognized model_arg for the API
    # model classes in lm-eval — it is silently dropped, so passing the
    # thinking-disable flag there does nothing. Extra per-request generation
    # kwargs (including chat_template_kwargs) must be passed via --gen_kwargs,
    # which merges into each task's generation_kwargs and reaches the payload.
    return (
        f"model={prof.model},"
        f"base_url={prof.base_url},"
        f"timeout=300,"
        f"num_concurrent={prof.concurrency}"
    )


def _gen_kwargs_args(prof: Profile, spec) -> list[str]:
    """Build --gen_kwargs: thinking-disable + gateway max-gen clamp.

    Some gateways 504s non-streamed responses past ~60s, so
    long-generation tasks are clamped to profile.gen_cap. chat_template_kwargs
    is required for thinking models (qwen) or the answer lands in `reasoning`
    and `content` comes back null.
    """
    pairs: list[str] = []
    for key, val in (prof.thinking_disable or {}).items():
        # repr() is ast.literal_eval-compatible (True/False, single quotes).
        pairs.append(f"{key}={val!r}")
    if spec.cap_gen and prof.gen_cap:
        pairs.append(f"max_gen_toks={prof.gen_cap}")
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
    value = None
    for k in (f"{metric},none", metric):
        if k in entry:
            value = float(entry[k])
            break
    if value is None:
        candidates = {k: v for k, v in entry.items()
                      if k.startswith(metric) and isinstance(v, (int, float))}
        if len(candidates) == 1:
            value = float(next(iter(candidates.values())))
    if value is None:
        # unambiguous fallback: exactly one numeric metric (besides sample_len)
        numeric = {k: v for k, v in entry.items()
                   if "stderr" not in k and k != "sample_len"
                   and isinstance(v, (int, float))}
        if len(numeric) == 1:
            value = float(next(iter(numeric.values())))
        else:
            avail = [k for k, v in entry.items()
                     if "stderr" not in k and isinstance(v, (int, float))]
            raise RuntimeError(f"metric {metric} not in results (have: {avail})")
    # longbench-style scores: normalize a 0-100 scale to 0-1 if needed
    # (the vendored harness reports 0-1, but stay version-tolerant).
    if value > 1.0:
        value = value / 100.0
    n = entry.get("sample_len")
    detail = {k: v for k, v in entry.items() if "stderr" not in k}
    return {"value": value, "n": n, "detail": detail}


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(CLI)
    env = profile.env()
    # HumanEval's code_eval metric refuses to execute model-generated code
    # unless explicitly allowed. This is a sandboxed eval host; the generated
    # code is scored in-process with a timeout, which is the benchmark's design.
    env["HF_ALLOW_CODE_EVAL"] = "1"
    benchmarks: dict = {}
    failures: list[str] = []
    for i, spec in enumerate(tier.lm, 1):
        outdir = out / NAME / spec.task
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
        ]
        if spec.limit is not None:
            cmd += ["--limit", str(spec.limit)]
        if spec.num_fewshot is not None:
            cmd += ["--num_fewshot", str(spec.num_fewshot)]
        if spec.system:
            cmd += ["--system_instruction", spec.system]
        cmd += _gen_kwargs_args(profile, spec)
        r = sh(cmd, cwd=ROOT, env=env, log=out / NAME / f"{spec.task}.log")
        try:
            if r.returncode != 0:
                raise RuntimeError(
                    f"rc={r.returncode}; see {out/NAME/(spec.task + '.log')}"
                )
            benchmarks[spec.task] = _parse_task(outdir, spec.task, spec.metric)
        except (RuntimeError, FileNotFoundError) as e:
            failures.append(f"{spec.task}: {e}")
            print(f"[lm]   {spec.task} FAILED: {e}", file=sys.stderr)
            continue
        print(f"[lm]   {spec.task}: {benchmarks[spec.task]['value']:.4f}")

    write_json(out / f"{NAME}.json", {"engine": NAME, "benchmarks": benchmarks})
    if failures and not benchmarks:
        raise RuntimeError(f"all {len(tier.lm)} tasks failed: {failures}")
    if failures:
        print(f"[lm] {len(failures)}/{len(tier.lm)} tasks failed: {failures}",
              file=sys.stderr)
