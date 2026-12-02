"""SWE-bench Lite runner: mini-swe-agent agent pass + optional docker eval.

Agent pass: per-instance git clone at base commit, mini-swe-agent (yolo),
capture `git diff HEAD` as the model patch.
Eval: `swebench eval lite` in docker (resolved %).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import yaml

from ..common import ROOT, Profile, ensure_bin, read_json, sh, write_json

SWE = ROOT / "vendor" / "swe-bench"
VENV = SWE / ".venv"
IDS_FILE = ROOT / "openii" / "tasks" / "swe_ids_lite.json"
DATASET = "princeton-nlp/SWE-bench_Lite"
MAX_STEPS = 30

NAME = "swe"


def _ids(tier) -> list[str]:
    all_ids = read_json(IDS_FILE)
    return all_ids[: tier.swebench]


def _mswea_config(profile: Profile, out: Path) -> Path | None:
    """mini-swe-agent override: yolo mode + (if thinking model) thinking off."""
    cfg: dict = {"agent": {"mode": "yolo", "max_steps": MAX_STEPS}}
    if profile.thinking_disable:
        cfg["model"] = {
            "model_kwargs": {"extra_body": profile.thinking_disable}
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


def _run_instance(inst_id: str, row: dict, profile: Profile,
                  workdir: Path, cfg_paths: list[Path], logf) -> str:
    repo, base_commit, problem = row["repo"], row["base_commit"], row["problem_statement"]
    org, name = repo.split("/")
    testbed = workdir / inst_id / name
    if testbed.exists():
        shutil.rmtree(testbed)
    testbed.mkdir(parents=True)
    logf.write(f"\n=== {inst_id}: {repo} @ {base_commit[:12]}\n".encode())
    for cmd in (
            ["git", "init", str(testbed)],
            ["git", "fetch", "--depth", "1", "--no-tags",
             f"https://github.com/{org}/{name}.git", base_commit],
            ["git", "checkout", "FETCH_HEAD"],
            ["git", "config", "user.email", "eval@local"],
            ["git", "config", "user.name", "eval"],
        ):
            subprocess.run(cmd, cwd=testbed, check=True,
                           stdout=logf, stderr=subprocess.STDOUT)

    task_text = (
        f"{problem}\n\n"
        f"IMPORTANT: Work only in the current directory. Submit your final answer "
        f"as a unified diff of the source files you changed (exclude any test or "
        f"repro scripts you created)."
    )
    cmd = [
        str(VENV / "bin" / "mini-swe-agent"),
        "-m", profile.litellm_model,
        "-t", task_text,
        "-y",
    ]
    for c in cfg_paths:
        cmd += ["-c", str(c)]
    r = subprocess.run(cmd, cwd=testbed, env=_agent_env(profile),
                       stdout=logf, stderr=subprocess.STDOUT, text=False)
    logf.write(f"\n[mini-swe-agent exit {r.returncode}]\n".encode())
    return subprocess.run(
        ["git", "diff", "HEAD"], cwd=testbed,
        capture_output=True, text=True,
    ).stdout.strip()


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(VENV / "bin" / "mini-swe-agent")
    if tier.swebench is None:
        return
    ids = _ids(tier)
    print(f"[swe] {len(ids)} instances from {DATASET}")

    import datasets  # from the swe-bench venv's site-packages

    ds = datasets.load_dataset(DATASET, split="test")
    by_id = {r["instance_id"]: r for r in ds}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise RuntimeError(f"instances not in {DATASET}: {missing}")

    workdir = out / NAME / "workspaces"
    preds = out / NAME / "preds.jsonl"
    preds.parent.mkdir(parents=True, exist_ok=True)
    pkg_cfg = next(iter(VENV.glob(
        "lib/python*/site-packages/minisweagent/config/mini.yaml")), None)
    if pkg_cfg is None:
        raise RuntimeError("cannot locate mini-swe-agent default config in swe venv")
    local_cfg = _mswea_config(profile, out)
    cfg_paths = [pkg_cfg, local_cfg]

    rows = []
    for i, inst_id in enumerate(ids, 1):
        logp = out / NAME / f"{inst_id}.log"
        print(f"[swe] ({i}/{len(ids)}) {inst_id}")
        with open(logp, "ab") as logf:
            try:
                patch = _run_instance(
                    inst_id, by_id[inst_id], profile, workdir, cfg_paths, logf
                )
            except (subprocess.SubprocessError, OSError) as e:
                # e.g. a transient git fetch failure: score this instance as
                # unresolved (empty patch) rather than abort the whole engine.
                logf.write(f"\n[openii] instance setup failed: {e}\n".encode())
                print(f"[swe]   {inst_id}: FAILED ({e}); recorded as empty patch")
                patch = ""
        if not patch:
            print(f"[swe]   {inst_id}: empty patch")
        rows.append({
            "instance_id": inst_id,
            "model_name_or_path": profile.litellm_model,
            "model_patch": patch,
        })
        # write after every instance so a crash keeps the work done so far
        preds.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    benchmarks: dict = {"swebench": {
        "value": 0.0,
        "n": len(ids),
        "detail": {
            "agent_pass": True,
            "n_empty_patches": sum(1 for r in rows if not r["model_patch"]),
            "preds": str(preds),
            "evaluated": False,
        },
    }}
    if not tier.swebench_eval:
        # Unevaluated patches have no resolved rate. Don't emit a scored
        # benchmark (a 0.0 here would zero the geometric-mean index).
        write_json(out / f"{NAME}.json", {
            "engine": NAME, "benchmarks": {},
            "agent_only": benchmarks["swebench"]["detail"] | {"n": len(ids)},
        })
        print("[swe] agent-only mode (no docker eval); not scored")
        return

    # ---- docker eval ----
    print(f"[swe] swebench eval (docker) on {len(ids)} instances ...")
    idf = out / NAME / "ids.txt"
    idf.write_text("\n".join(ids) + "\n")
    r = sh([
        str(VENV / "bin" / "swebench"), "eval", "lite",
        "-p", str(preds),
        *sum((["-i", i] for i in ids), []),
        "-j", str(max(1, profile.concurrency // 2)),
    ], cwd=out / NAME, log=out / NAME / "eval.log")
    text = (out / NAME / "eval.log").read_text(errors="replace")
    resolved = None
    for line in text.splitlines():
        if "Instances resolved:" in line:
            resolved = int(line.split("Instances resolved:")[1].strip().split("/")[0])
    if resolved is None:
        raise RuntimeError(
            "swebench eval did not report resolved count; see "
            f"{out/NAME/'eval.log'} (rc={r.returncode})"
        )
    value = resolved / len(ids)
    print(f"[swe] resolved {resolved}/{len(ids)} = {value:.3f}")
    benchmarks["swebench"]["value"] = value
    benchmarks["swebench"]["detail"]["evaluated"] = True
    write_json(out / f"{NAME}.json", {"engine": NAME, "benchmarks": benchmarks})
