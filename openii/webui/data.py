"""Read side of the web UI: discover runs under results/, score them with the
current weights (cached), work out live progress, and compare runs.

Nothing here calls a model API or writes into a run dir except `rescore`.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import yaml

from .. import report
from ..common import read_json, write_json
from ..compare import _se_from_ci, _verdict
from ..tiers import TIERS

# A run that says "running" but has not written a heartbeat for this long is
# reported as stale (killed, host rebooted, or a container that went away).
STALE_SECONDS = 180
_TS = re.compile(r"^(\d{8}-\d{6})")
_SKIP_JSON = {"run_config.json", "index.json", "status.json", "usage.json"}


class NotFound(LookupError):
    pass


# ---------------------------------------------------------------------------
# run discovery and paths

def run_dirs(root: Path) -> list[Path]:
    """results/<profile>/<tier>/<run> dirs that look like OpenII runs."""
    out = []
    for p in root.glob("*/*/*"):
        if any(part.startswith(".") for part in p.relative_to(root).parts):
            continue
        if p.is_dir() and (p / "run_config.json").exists():
            out.append(p)
    return out


def resolve_run(root: Path, run_id: str) -> Path:
    """Run id (path relative to results/) -> run dir, refusing anything that
    escapes results/ or is not a run."""
    if not run_id or "\x00" in run_id:
        raise NotFound("no run id")
    root = root.resolve()
    p = (root / run_id).resolve()
    if root not in p.parents or len(p.relative_to(root).parts) != 3:
        raise NotFound(f"not a run: {run_id}")
    if not (p / "run_config.json").exists():
        raise NotFound(f"not a run: {run_id}")
    return p


def run_id(root: Path, p: Path) -> str:
    return p.resolve().relative_to(root.resolve()).as_posix()


def _started(p: Path, cfg: dict) -> str:
    m = _TS.match(p.name)
    if m:
        dt = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S")
        return dt.isoformat()
    return datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")


def _safe_json(p: Path) -> dict:
    try:
        return read_json(p)
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------------------
# scoring cache: report.compute runs a 2,000-draw bootstrap, so cache per run
# keyed on the files it reads (and weights.yaml).

class ScoreCache:
    def __init__(self, weights_path: Path = report.WEIGHTS_PATH):
        self.weights_path = weights_path
        self._lock = threading.Lock()
        self._cache: dict[Path, tuple[tuple, dict]] = {}

    def _sig(self, run: Path) -> tuple:
        files = [run / "usage.json", self.weights_path]
        files += [f for f in run.glob("*.json") if f.name not in _SKIP_JSON]
        sig = []
        for f in sorted(files):
            try:
                st = f.stat()
                sig.append((f.name, st.st_mtime_ns, st.st_size))
            except OSError:
                pass
        return tuple(sig)

    def compute(self, run: Path) -> dict:
        sig = self._sig(run)
        with self._lock:
            hit = self._cache.get(run)
            if hit and hit[0] == sig:
                return hit[1]
        data = report.compute(run, self.weights_path)
        with self._lock:
            self._cache[run] = (sig, data)
        return data


# ---------------------------------------------------------------------------
# status and progress

def run_status(run: Path, cfg: dict, now: float | None = None) -> dict:
    """State of a run: running | stale | done | done_with_errors | cancelled |
    incomplete, with per-engine progress."""
    now = time.time() if now is None else now
    st = _safe_json(run / "status.json") if (run / "status.json").exists() else {}
    state = st.get("state")
    age = None
    if st.get("updated_utc"):
        try:
            upd = datetime.fromisoformat(st["updated_utc"]).timestamp()
            age = max(0.0, now - upd)
        except ValueError:
            pass
    if state == "running" and (age is None or age > STALE_SECONDS):
        state = "stale"
    if state is None:
        # runs from before status.json existed, or a CLI that died early
        state = "done" if (run / "index.json").exists() else "incomplete"

    engines = cfg.get("engines") or []
    tier = TIERS.get(cfg.get("tier", ""))
    progress = {e: _engine_progress(run, e, tier, st) for e in engines}
    units = sum(p["total"] for p in progress.values())
    done = sum(p["done"] for p in progress.values())
    current = None
    if state in ("running", "stale"):
        current = {"engine": st.get("engine"), "step": _current_step(run, st.get("engine"))}
    return {
        "state": state,
        "heartbeat_age_s": round(age, 1) if age is not None else None,
        "started_utc": st.get("started_utc"),
        "finished_utc": st.get("finished_utc"),
        "engines_failed": st.get("engines_failed") or {},
        "progress": progress,
        "fraction": round(done / units, 4) if units else None,
        "current": current,
        "live_usage": st.get("usage") if state in ("running", "stale") else None,
    }


def _engine_progress(run: Path, engine: str, tier, st: dict) -> dict:
    total, done = 1, 0
    f = run / f"{engine}.json"
    d = _safe_json(f) if f.exists() else {}
    if engine == "lm" and tier is not None:
        total = max(1, len(tier.lm))
        done = sum(1 for s in tier.lm if s.task in d.get("benchmarks", {}))
    elif engine == "tau3" and tier is not None and tier.tau3:
        total = len(tier.tau3)
        bd = d.get("benchmarks", {}).get("tau3", {}).get("detail", {}).get("by_domain", {})
        done = sum(1 for k in tier.tau3 if k in bd)
    else:
        done = 1 if f.exists() else 0
    finished = engine in (st.get("engines_done") or []) or engine in (st.get("engines_failed") or {})
    if finished:
        done = total if engine in (st.get("engines_done") or []) else done
    return {"done": done, "total": total,
            "failed": engine in (st.get("engines_failed") or {}),
            "finished": finished or (not st and f.exists())}


def _current_step(run: Path, engine: str | None) -> dict | None:
    """The most recently written log for the engine (e.g. lm/gpqa....log)."""
    if not engine:
        return None
    logs = [p for p in (run / engine).glob("**/*.log")] if (run / engine).is_dir() else []
    if not logs:
        return None
    newest = max(logs, key=lambda p: p.stat().st_mtime)
    return {"log": newest.relative_to(run).as_posix(),
            "name": newest.stem,
            "updated_s_ago": round(time.time() - newest.stat().st_mtime, 1)}


# ---------------------------------------------------------------------------
# summaries

def _usage_totals(usage: dict | None) -> dict | None:
    if not usage:
        return None
    keys = ("requests", "errors", "input_tokens", "output_tokens", "reasoning_tokens",
            "no_usage")
    tot = {k: sum(int(u.get(k) or 0) for u in usage.values()) for k in keys}
    tot["wall_seconds"] = round(sum(float(u.get("wall_seconds") or 0) for u in usage.values()), 1)
    lat = sum(float(u.get("latency_total_s") or 0) for u in usage.values())
    tot["latency_mean_s"] = round(lat / tot["requests"], 3) if tot["requests"] else None
    p50s = [(u.get("latency_p50_s"), u.get("requests") or 0) for u in usage.values()
            if u.get("latency_p50_s") is not None]
    w = sum(n for _, n in p50s)
    # request-weighted mean of per-engine medians (an approximation)
    tot["latency_p50_s"] = round(sum(v * n for v, n in p50s) / w, 3) if w else None
    return tot


def summary(root: Path, run: Path, cache: ScoreCache, full: bool = False) -> dict:
    cfg = _safe_json(run / "run_config.json")
    data = cache.compute(run)
    rid = run_id(root, run)
    reasoning = cfg.get("reasoning") or "off"
    s = {
        "id": rid,
        "profile": cfg.get("profile") or run.parts[-3],
        "label": cfg.get("label") or run.parts[-3],
        "model": cfg.get("model"),
        "tier": cfg.get("tier") or run.parts[-2],
        "reasoning": reasoning,
        "reasoning_level": reasoning.split(" ")[0],
        "started": _started(run, cfg),
        "engines": cfg.get("engines") or [],
        "status": run_status(run, cfg),
        "intelligence_index": data["intelligence_index"],
        "intelligence_index_ci": data.get("intelligence_index_ci"),
        "intelligence_index_components": data.get("intelligence_index_components"),
        "indices": {k: {"label": v["label"], "score": v["score"], "score_ci": v.get("score_ci"),
                        "n_components": v["n_components"],
                        "n_components_total": v.get("n_components_total")}
                    for k, v in data["indices"].items()},
        "benchmarks": {k: {"accuracy": v["accuracy"], "score": v["score"], "n": v.get("n"),
                           "stderr": v.get("stderr"), "engine": v.get("engine")}
                       for k, v in data["benchmarks"].items()},
        "usage": _usage_totals(data.get("usage")),
    }
    if full:
        s["config"] = cfg
        s["scores"] = data
        rp = run / "report.md"
        s["report_md"] = rp.read_text(errors="replace") if rp.exists() else None
        s["logs"] = list_logs(run)
    return s


def list_runs(root: Path, cache: ScoreCache) -> list[dict]:
    out = []
    for run in run_dirs(root):
        try:
            out.append(summary(root, run, cache))
        except Exception as e:  # one broken run must not hide the rest
            out.append({"id": run_id(root, run), "error": str(e),
                        "label": run.parts[-3], "profile": run.parts[-3],
                        "tier": run.parts[-2], "started": _started(run, {}),
                        "status": {"state": "error"}})
    out.sort(key=lambda r: r.get("started") or "", reverse=True)
    return out


def rescore(root: Path, run: Path, cache: ScoreCache) -> dict:
    """Same as `bin/report RUN`: rewrite index.json and report.md."""
    cfg = _safe_json(run / "run_config.json")
    data = cache.compute(run)
    report.write_report(run, cfg.get("label", run.parts[-3]), cfg.get("tier", run.parts[-2]),
                        data, cfg)
    write_json(run / "index.json", data)
    return summary(root, run, cache, full=True)


# ---------------------------------------------------------------------------
# logs

def list_logs(run: Path) -> list[dict]:
    logs = []
    for p in run.glob("**/*.log"):
        if p.is_file():
            st = p.stat()
            logs.append({"path": p.relative_to(run).as_posix(), "size": st.st_size,
                         "mtime": st.st_mtime})
    logs.sort(key=lambda x: x["mtime"], reverse=True)
    return logs


def read_log(run: Path, rel: str, offset: int | None = None,
             max_bytes: int = 256_000) -> dict:
    """Tail of a log in the run dir. offset=None: the last max_bytes;
    otherwise everything from offset (for polling)."""
    p = (run / rel).resolve()
    if run.resolve() not in p.parents or p.suffix != ".log" or not p.is_file():
        raise NotFound(f"no such log: {rel}")
    return tail_file(p, offset, max_bytes)


def tail_file(p: Path, offset: int | None, max_bytes: int = 256_000) -> dict:
    size = p.stat().st_size
    start = max(0, size - max_bytes) if offset is None else min(max(0, offset), size)
    if size - start > max_bytes:
        start = size - max_bytes
    with open(p, "rb") as fh:
        fh.seek(start)
        text = fh.read(size - start).decode("utf-8", errors="replace")
    return {"text": text, "offset": size, "start": start, "truncated": start > 0}


# ---------------------------------------------------------------------------
# compare: N runs against a baseline (the first)

def compare_runs(root: Path, runs: list[Path], cache: ScoreCache) -> dict:
    if len(runs) < 2:
        raise ValueError("pick at least two runs to compare")
    sums = [summary(root, r, cache) for r in runs]
    datas = [cache.compute(r) for r in runs]
    base = datas[0]
    warnings = []
    tiers = {s["tier"] for s in sums}
    if len(tiers) > 1:
        warnings.append("The runs use different tiers (different sample sizes).")
    levels = {s["reasoning_level"] for s in sums}
    if len(levels) > 1:
        warnings.append("The runs use different reasoning levels.")

    def cell(val, ci_or_se, base_val, base_se, is_ci=True):
        se = _se_from_ci(ci_or_se) if is_ci else ci_or_se
        if val is None or base_val is None:
            return {"value": val, "diff": None, "significant": None}
        diff = val - base_val
        v = _verdict(diff, base_se, se)
        return {"value": val, "diff": diff, "significant": None if v == "?" else v == "yes"}

    rows_idx = []
    keys = [("intelligence_index", base.get("intelligence_index_label", "Intelligence Index"))]
    keys += [(k, v["label"]) for k, v in base["indices"].items()]
    for key, label in keys:
        cells = []
        if key == "intelligence_index":
            bv, bse = base["intelligence_index"], _se_from_ci(base.get("intelligence_index_ci"))
            for d in datas:
                cells.append(cell(d["intelligence_index"], d.get("intelligence_index_ci"), bv, bse))
        else:
            b = base["indices"][key]
            bse = _se_from_ci(b.get("score_ci"))
            for d in datas:
                x = d["indices"].get(key, {})
                cells.append(cell(x.get("score"), x.get("score_ci"), b["score"], bse))
        rows_idx.append({"key": key, "label": label, "cells": cells})

    rows_b = []
    names = sorted(set().union(*(d["benchmarks"] for d in datas)))
    for name in names:
        b = base["benchmarks"].get(name)
        cells = []
        for d in datas:
            x = d["benchmarks"].get(name)
            if x is None:
                cells.append({"value": None, "diff": None, "significant": None})
                continue
            c = cell(x["accuracy"], x.get("stderr"), b["accuracy"] if b else None,
                     b.get("stderr") if b else None, is_ci=False)
            c["n"] = x.get("n")
            c["stderr"] = x.get("stderr")
            c["score"] = x.get("score")
            cells.append(c)
        ns = {c.get("n") for c in cells if c.get("n")}
        if len(ns) > 1:
            warnings.append(f"{name}: different sample sizes ({', '.join(map(str, sorted(ns)))}).")
        rows_b.append({"key": name, "label": name, "cells": cells})
    return {"runs": sums, "indexes": rows_idx, "benchmarks": rows_b, "warnings": warnings}


# ---------------------------------------------------------------------------
# metadata for the UI

def weights_meta(weights_path: Path = report.WEIGHTS_PATH) -> dict:
    cfg = yaml.safe_load(weights_path.read_text())
    ii = cfg["intelligence_index"]
    return {
        "intelligence_index": {"label": ii["label"],
                               "components": [{"name": c["name"], "benchmarks": c["benchmarks"],
                                               "aa_component": c.get("aa_component")}
                                              for c in ii["components"]]},
        "indices": {k: {"label": v["label"],
                        "components": [{"name": c["name"], "weight": c["weight"],
                                        "benchmarks": c["benchmarks"],
                                        "aa_component": c.get("aa_component")}
                                       for c in v["components"]]}
                    for k, v in cfg["indices"].items()},
        "score_mode": cfg.get("score_mode", "logit"),
        "score_anchor": cfg.get("score_anchor", 0.99),
    }


def tiers_meta() -> dict:
    return {name: {"lm": [{"task": s.task, "limit": s.limit} for s in t.lm],
                   "swebench": t.swebench, "tau3": t.tau3,
                   "terminal_bench": len(t.terminal_bench)}
            for name, t in TIERS.items()}


def finite(x):
    """JSON has no NaN/inf."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [finite(v) for v in x]
    return x


def dumps(obj) -> bytes:
    return json.dumps(finite(obj), separators=(",", ":")).encode()
