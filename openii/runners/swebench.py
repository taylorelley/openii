"""SWE-bench Lite runner: mini-swe-agent (sandboxed) + docker eval.

Agent pass: `mini-extra swebench` runs every instance inside that instance's
official SWE-bench docker image (the same environment the evaluation uses),
so model-issued shell commands never run on the host. Predictions are saved
per instance as they finish, and a re-run into the same run dir skips
instances already predicted.
Eval: `swebench eval SWE-bench/SWE-bench_Lite` in docker (resolved %).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from ..common import ROOT, Profile, ensure_bin, read_json, sh, timeout_msg, write_json

SWE = ROOT / "vendor" / "swe-bench"
VENV = SWE / ".venv"
IDS_FILE = ROOT / "openii" / "tasks" / "swe_ids_lite.json"
# The SWE-bench org copy: swebench 5.x needs its image / eval_script /
# log_parser columns (princeton-nlp/SWE-bench_Lite lacks them, and eval fails
# with KeyError: 'image'). Same 300 instances. The agent reads the same
# dataset (mini-swe-agent's "lite" alias still means princeton-nlp).
DATASET = "SWE-bench/SWE-bench_Lite"
SUBSET, SPLIT = DATASET, "test"
# Agent step budget per instance. (The previous runner set `max_steps`, which
# mini-swe-agent does not recognise, so it ran unbounded.)
STEP_LIMIT = 100

NAME = "swe"


def _ids(tier) -> list[str]:
    all_ids = read_json(IDS_FILE)
    return all_ids[: tier.swebench]


def _filter_regex(ids: list[str]) -> str:
    """Anchored regex matching exactly `ids` (mini-extra --filter uses re.match)."""
    return "^(" + "|".join(re.escape(i) for i in ids) + ")$"


def _mswea_config(profile: Profile, out: Path) -> Path:
    """Overrides on top of mini-swe-agent's bundled swebench.yaml."""
    model_kwargs: dict = {"temperature": 0.0}
    extra = profile.reasoning.extra()
    if extra:
        model_kwargs["extra_body"] = extra
    cfg: dict = {
        "agent": {"step_limit": STEP_LIMIT},
        "environment": {"environment_class": "docker"},
        "model": {"model_kwargs": model_kwargs, "cost_tracking": "ignore_errors"},
    }
    path = out / NAME / "mswea.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return path


def _agent_env(profile: Profile) -> dict:
    env = profile.env()
    env["OPENAI_API_BASE"] = profile.base_root
    env["OPENAI_BASE_URL"] = profile.base_root
    env["MSWEA_COST_TRACKING"] = "ignore_errors"  # unknown internal model
    env["MSWEA_CONFIGURED"] = "true"
    return env


def _bundled_config() -> Path:
    cfg = next(iter(VENV.glob(
        "lib/python*/site-packages/minisweagent/config/benchmarks/swebench.yaml")), None)
    if cfg is None:
        raise RuntimeError("cannot locate mini-swe-agent swebench.yaml in swe venv")
    return cfg


def _load_preds(agent_dir: Path, ids: list[str], model: str) -> list[dict]:
    """preds.json (dict keyed by instance id) -> rows in `ids` order. Instances
    the agent never reached get an empty patch (scored as unresolved)."""
    pj = agent_dir / "preds.json"
    got = read_json(pj) if pj.exists() else {}
    rows = []
    for i in ids:
        p = got.get(i) or {}
        rows.append({
            "instance_id": i,
            "model_name_or_path": p.get("model_name_or_path") or model,
            "model_patch": p.get("model_patch") or "",
        })
    return rows


RUN_ID = "openii"


def _eval_cmd(preds: Path, ids: list[str], workers: int, report_dir: Path,
              timeout_s: int = 1800) -> list[str]:
    """`swebench eval` for our predictions. swebench 5.x has no `lite` alias
    (only full/verified/multilingual/multimodal); a HuggingFace id passes
    through untouched, so name the dataset in full."""
    return [
        str(VENV / "bin" / "swebench"), "eval", DATASET,
        "--split", SPLIT,
        "-p", str(preds),
        "--run-id", RUN_ID,
        "--report-dir", str(report_dir),
        "-t", str(timeout_s),
        *sum((["-i", i] for i in ids), []),
        "-j", str(workers),
    ]


def _parse_report(report_dir: Path, model: str) -> dict:
    """Read swebench's JSON report (<model>.<run_id>.json)."""
    path = report_dir / f"{model.replace('/', '__')}.{RUN_ID}.json"
    if not path.exists():
        raise FileNotFoundError(str(path))
    r = read_json(path)
    return {
        "resolved_ids": r.get("resolved_ids", []),
        "error_ids": r.get("error_ids", []),
        "infra_failure_ids": r.get("infra_failure_ids", []),
        "failure_reasons": r.get("failure_reasons", {}),
        "empty_patch_ids": r.get("empty_patch_ids", []),
        "report": str(path),
    }


def run(profile: Profile, tier, out: Path) -> None:
    mini_extra = VENV / "bin" / "mini-extra"
    ensure_bin(mini_extra)
    if tier.swebench is None:
        return
    ids = _ids(tier)
    agent_dir = out / NAME / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    print(f"[swe] {len(ids)} instances from {DATASET} (agent in per-instance docker)")

    cmd = [
        str(mini_extra), "swebench",
        "--subset", SUBSET, "--split", SPLIT,
        "--filter", _filter_regex(ids),
        "-o", str(agent_dir),
        "-m", profile.litellm_model,
        "-w", str(max(1, profile.concurrency // 2)),
        "-c", str(_bundled_config()),
        "-c", str(_mswea_config(profile, out)),
    ]
    limit = profile.timeout("swe_agent")
    r = sh(cmd, cwd=out / NAME, env=_agent_env(profile), log=out / NAME / "agent.log",
           timeout=limit)
    if r.returncode != 0:
        print(f"[swe] agent batch {timeout_msg(r, limit)}; collecting what finished "
              f"(unfinished instances score as unresolved)")

    rows = _load_preds(agent_dir, ids, profile.litellm_model)
    preds = out / NAME / "preds.jsonl"
    preds.write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    n_empty = sum(1 for x in rows if not x["model_patch"])
    print(f"[swe] {len(ids) - n_empty}/{len(ids)} non-empty patches")
    detail = {
        "agent": "mini-swe-agent (swebench batch, docker)",
        "step_limit": STEP_LIMIT,
        "n_empty_patches": n_empty,
        "preds": str(preds),
    }

    if not tier.swebench_eval:
        # Unevaluated patches have no resolved rate. Don't emit a scored
        # benchmark (a 0.0 here would zero the geometric-mean index).
        write_json(out / f"{NAME}.json", {
            "engine": NAME, "benchmarks": {}, "agent_only": detail | {"n": len(ids)},
        })
        print("[swe] agent-only mode (no docker eval); not scored")
        return

    print(f"[swe] swebench eval (docker) on {len(ids)} instances ...")
    report_dir = out / NAME / "eval"
    limit = profile.timeout("swe_eval")
    r = sh(_eval_cmd(preds, ids, max(1, profile.concurrency // 2), report_dir),
           cwd=out / NAME, log=out / NAME / "eval.log", timeout=limit)
    try:
        rep = _parse_report(report_dir, profile.litellm_model)
    except FileNotFoundError as e:
        raise RuntimeError(
            f"swebench eval wrote no report ({e}); see {out/NAME/'eval.log'} "
            f"({timeout_msg(r, limit)})"
        ) from None
    resolved = len(set(rep["resolved_ids"]) & set(ids))
    value = resolved / len(ids)
    print(f"[swe] resolved {resolved}/{len(ids)} = {value:.3f}")
    if rep["infra_failure_ids"]:
        print(f"[swe] WARNING: {len(rep['infra_failure_ids'])} instance(s) failed for "
              f"infrastructure reasons (counted as unresolved): {rep['infra_failure_ids']}")
    write_json(out / f"{NAME}.json", {"engine": NAME, "benchmarks": {"swebench": {
        "value": value, "n": len(ids),
        "detail": detail | {"resolved": resolved} | rep,
    }}})
