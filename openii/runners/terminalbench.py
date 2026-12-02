"""Terminal-Bench runner: host-side terminus-2 agent (litellm) + docker tasks.

terminus-2 runs the model from the HOST (no in-container install), so custom
endpoints, CA bundles and env auth all work through the profile as-is.

MITM-network support: the test containers install pytest over HTTPS (uv).
On networks with a MITM inspection proxy the container's curl/uv reject the
proxy's certificate. We fix that by copying the profile's CA bundle into each
task's tests/ dir (which TB copies into the container at /tests) and
prepending a preamble to the uv setup/run scripts that installs the CA into
the container trust store and switches uv to native TLS. Idempotent (marker
guarded); only applied when the profile carries a ca_bundle.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..common import ROOT, Profile, ensure_bin, sh, timeout_msg, write_json
from ..tiers import TB_DATASET

TB = Path(__file__).resolve().parents[2] / "vendor" / "terminal-bench"
CLI = TB / ".venv" / "bin" / "terminal-bench"

NAME = "terminal_bench"

CA_MARKER = "# >>> openii CA preamble (injected, do not edit) >>>"

CA_PREAMBLE = (
    CA_MARKER + "\n"
    "if [ -f /tests/.openii-ca.pem ]; then\n"
    "  mkdir -p /usr/local/share/ca-certificates 2>/dev/null\n"
    "  cp /tests/.openii-ca.pem /usr/local/share/ca-certificates/openii-ca.crt 2>/dev/null\n"
    "  update-ca-certificates >/dev/null 2>&1 || true\n"
    "fi\n"
    "export UV_NATIVE_TLS=1\n"
    "# <<< openii CA preamble <<<\n"
)


# ---------------------------------------------------------------------------
# dataset prep
# ---------------------------------------------------------------------------

def _dataset_dir(tb_dataset: str) -> Path:
    name, _, ver = tb_dataset.partition("==")
    return Path.home() / ".cache" / "terminal-bench" / name / ver


def _ensure_dataset(tbbin: Path, tb_dataset: str, env: dict, log: Path) -> Path:
    """Make sure the pinned dataset is cached; return its directory."""
    ddir = _dataset_dir(tb_dataset)
    if not ddir.is_dir():
        print(f"[terminal] downloading dataset {tb_dataset}")
        r = sh([str(tbbin), "datasets", "download", "-d", tb_dataset],
               cwd=TB, env=env, log=log, timeout=1800)
        if r.returncode != 0:
            raise RuntimeError(f"dataset download failed (rc={r.returncode}); see {log}")
    if not ddir.is_dir():
        raise RuntimeError(f"dataset cache missing after download: {ddir}")
    return ddir


def _trust_ca_in_containers(ddir: Path, ca_pem: Path) -> int:
    """Inject the CA into each task's tests/ dir and prepend a trust preamble
    to the uv setup/run scripts. Returns the number of scripts patched."""
    patched = 0
    for task_dir in sorted(ddir.iterdir()):
        tests = task_dir / "tests"
        if not tests.is_dir():
            continue
        (tests / ".openii-ca.pem").write_text(ca_pem.read_text())
        for script in ("setup-uv-pytest.sh", "run-uv-pytest.sh"):
            p = tests / script
            if not p.exists() or CA_MARKER in p.read_text():
                continue
            first, _, rest = p.read_text().partition("\n")
            p.write_text(first + "\n" + CA_PREAMBLE + rest)
            patched += 1
    return patched


# ---------------------------------------------------------------------------
# result parsing
# ---------------------------------------------------------------------------

def _iter_entries(jf: Path):
    """Yield per-task entries from a TB results file (new or legacy format)."""
    try:
        d = json.loads(jf.read_text())
    except Exception:
        return
    if isinstance(d, dict) and isinstance(d.get("results"), list):
        for e in d["results"]:
            if isinstance(e, dict):
                yield e
    elif isinstance(d, dict):
        yield d


def _parse(out_dir: Path, expected: list[str] | None = None) -> tuple[float, int, list]:
    """Aggregate TB trial results; return (pass_rate, n, detail rows).

    Tasks in `expected` that produced no result entry (harness crash, docker
    build failure) are added as failures so they can't inflate the pass rate.
    """
    seen: dict[str, dict] = {}
    files = sorted(out_dir.glob("**/results.json")) + sorted(out_dir.glob("**/result.json"))
    for jf in files:
        for e in _iter_entries(jf):
            trial = e.get("trial_name") or e.get("task_id") or str(jf.parent)
            if trial in seen:
                continue
            if "is_resolved" in e:
                resolved = bool(e["is_resolved"])  # null = unresolved (e.g. parse_error)
                fail = e.get("failure_mode")
            elif e.get("reward") is not None:
                resolved = float(e["reward"]) >= 0.5
                fail = None
            else:
                continue  # not a trial entry
            seen[trial] = {
                "task": e.get("task_id") or e.get("task") or jf.parent.name,
                "trial": trial,
                "passed": resolved,
                "failure_mode": fail,
            }
    if not seen:
        raise RuntimeError(f"no terminal-bench result files under {out_dir}")
    have = {r["task"] for r in seen.values()}
    for t in expected or []:
        if t not in have:
            seen[f"missing:{t}"] = {"task": t, "trial": None, "passed": False,
                                    "failure_mode": "no_result"}
    rows = sorted(seen.values(), key=lambda r: r["task"])
    passes = sum(1 for r in rows if r["passed"])
    return passes / len(rows), len(rows), rows


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(CLI)
    if not tier.terminal_bench:
        return
    env = profile.env()
    # openii.tb_agent (terminus-2 + reasoning fields) must be importable in
    # the terminal-bench venv.
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
    env["OPENII_EXTRA_BODY"] = json.dumps(profile.reasoning.extra())
    out_dir = out / NAME
    log = out_dir / "run.log"

    ddir = _ensure_dataset(CLI, TB_DATASET, env, out_dir / "dataset.log")
    if profile.ca_bundle:
        n = _trust_ca_in_containers(ddir, Path(profile.ca_bundle).expanduser())
        print(f"[terminal] CA preamble applied to {n} test script(s) in {ddir.name}")

    cmd = [
        str(CLI), "run",
        "--agent-import-path", "openii.tb_agent:OpenIITerminus2",
        "--model", profile.litellm_model,
        "--agent-kwarg", f"api_base={profile.base_root}",
        "--agent-kwarg", "temperature=0",
        "--dataset", TB_DATASET,
        *sum((["--task-id", t] for t in tier.terminal_bench), []),
        "--n-attempts", "1",
        "--n-concurrent", str(max(1, profile.concurrency // 2)),
        "--output-path", str(out_dir),
        "--no-upload-results",
    ]
    print(f"[terminal] {len(tier.terminal_bench)} tasks ({TB_DATASET})")
    limit = profile.timeout("terminal")
    r = sh(cmd, cwd=TB, env=env, log=log, timeout=limit)
    if r.returncode != 0:
        # TB returns nonzero if any task failed; keep the partial results
        # (tasks without a result count as failures).
        print(f"[terminal] run {timeout_msg(r, limit)}; collecting partial results")
    value, n, results = _parse(out_dir, tier.terminal_bench)
    n_pass = sum(1 for x in results if x["passed"])
    print(f"[terminal] {n_pass}/{n} tasks passed")
    write_json(out / f"{NAME}.json", {
        "engine": NAME,
        "benchmarks": {
            NAME: {
                "value": value,
                "n": n,
                "detail": {
                    "metric": "task pass rate (is_resolved)",
                    "agent": "terminus-2 (host-side litellm, OpenII extra_body wrapper)",
                    "dataset": TB_DATASET,
                    "tasks": results,
                },
            }
        },
    })
