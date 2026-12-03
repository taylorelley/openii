"""Download everything a tier needs before running it (then `--offline`).

  bin/prefetch --tier standard [--profile NAME] [--swe-images]

lm tasks: datasets, HumanEval's scorer, IFEval's tokenizer data (inside the
container as the lm sandbox user, into the cache lm-eval later reads).
SWE-bench Lite dataset; Terminal-Bench dataset; optionally the SWE-bench
Docker images for the tier's instances (large). Records each HuggingFace
dataset's revision in PREFETCH_FILE; runs copy it into run_config.json.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from .common import ROOT, Profile, read_json, sh, with_saved_hf_token, write_json

PREFETCH_FILE = Path.home() / ".cache" / "openii" / "prefetch.json"
LOG_DIR = Path.home() / ".cache" / "openii"

_SWE_SNIPPET = (
    "import json, datasets\n"
    "datasets.load_dataset({ds!r}, split='test')\n"
    "try:\n"
    "    from huggingface_hub import HfApi; sha = HfApi().dataset_info({ds!r}).sha\n"
    "except Exception: sha = None\n"
    "print('OPENII_REVISIONS ' + json.dumps({{'swebench': {{'dataset': {ds!r}, "
    "'config': None, 'revision': sha}}}}))\n"
)


def _revisions(log: Path) -> dict:
    out: dict = {}
    if not log.exists():
        return out
    for line in log.read_text(errors="replace").splitlines():
        if line.startswith("OPENII_REVISIONS "):
            out.update(json.loads(line.split(" ", 1)[1]))
    return out


def swe_image(instance_id: str) -> str:
    """The per-instance image mini-swe-agent runs (docker.io/swebench/...)."""
    return f"docker.io/swebench/sweb.eval.x86_64.{instance_id.replace('__', '_1776_')}:latest".lower()


def prefetch(tier, profile: Profile | None, engines: list[str], swe_images: bool) -> dict:
    from .runners import lm, swebench, terminalbench

    env = profile.env() if profile else with_saved_hf_token(os.environ.copy())
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    revisions: dict = {}
    failures: list[str] = []

    if "lm" in engines and tier.lm:
        tasks = [s.task for s in tier.lm]
        print(f"[prefetch] lm: {len(tasks)} tasks")
        cmd = [str(lm.HARNESS / ".venv" / "bin" / "python"), "-m", "openii._prefetch_lm", *tasks]
        # HumanEval's code_eval scorer refuses to load without this flag (the
        # lm runner sets it too). Prefetch only loads it; no code is executed.
        env_lm = dict(env, PYTHONPATH=str(ROOT), HF_ALLOW_CODE_EVAL="1")
        cmd, env_lm = lm._sandboxed(cmd, env_lm, LOG_DIR / "sandbox-scratch")
        log = LOG_DIR / "prefetch-lm.log"
        log.unlink(missing_ok=True)
        r = sh(cmd, cwd=ROOT, env=env_lm, log=log, timeout=6 * 3600)
        revisions.update(_revisions(log))
        if r.returncode != 0:
            failures.append(f"lm (rc={r.returncode}; see {log})")

    if "swe" in engines and tier.swebench:
        print("[prefetch] swe: SWE-bench Lite dataset")
        log = LOG_DIR / "prefetch-swe.log"
        log.unlink(missing_ok=True)
        r = sh([str(swebench.VENV / "bin" / "python"), "-c",
                _SWE_SNIPPET.format(ds=swebench.DATASET)], cwd=ROOT, env=env, log=log,
               timeout=3600)
        revisions.update(_revisions(log))
        if r.returncode != 0:
            failures.append(f"swe dataset (rc={r.returncode}; see {log})")
        if swe_images:
            ids = swebench._ids(tier)
            print(f"[prefetch] swe: pulling {len(ids)} instance images (large)")
            for i in ids:
                r = sh(["docker", "pull", "-q", swe_image(i)], cwd=ROOT, env=env,
                       log=LOG_DIR / "prefetch-swe-images.log", timeout=3600)
                if r.returncode != 0:
                    failures.append(f"image {swe_image(i)}")

    if "terminal" in engines and tier.terminal_bench:
        print(f"[prefetch] terminal: {terminalbench.TB_DATASET}")
        try:
            terminalbench._ensure_dataset(terminalbench.CLI, terminalbench.TB_DATASET, env,
                                          LOG_DIR / "prefetch-terminal.log")
        except RuntimeError as e:
            failures.append(f"terminal ({e})")

    old = read_json(PREFETCH_FILE) if PREFETCH_FILE.exists() else {}
    record = {
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "datasets": {**old.get("datasets", {}), **revisions},
    }
    write_json(PREFETCH_FILE, record)
    print(f"[prefetch] {len(revisions)} dataset revisions recorded in {PREFETCH_FILE}")
    if failures:
        print("[prefetch] FAILED:", *failures, sep="\n  ", file=sys.stderr)
    return {"failures": failures, **record}


def recorded_revisions() -> dict:
    return read_json(PREFETCH_FILE).get("datasets", {}) if PREFETCH_FILE.exists() else {}
