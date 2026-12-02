"""Scoring: floor/anchor-normalised benchmark scores -> Intelligence Index +
industry capability indexes -> report.md + index.json."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .common import ROOT, read_json

WEIGHTS_PATH = ROOT / "weights.yaml"


def logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def bench_score(p: float, anchor: float = 0.99, mode: str = "logit",
                floor: float = 0.5) -> float:
    """Per-benchmark score on 0-100: accuracy `floor` -> 0, `anchor` -> 100.

    logit:  100 * (logit(p) - logit(floor)) / (logit(anchor) - logit(floor)),
            clipped. With floor=0.5 this is AA's clip(logit(p)/logit(anchor)),
            which scores every accuracy at or below 50% as 0.
    linear: 100 * (p - floor) / (anchor - floor), clipped.

    Use the chance level as `floor` for multiple-choice benchmarks so random
    guessing scores 0 rather than a free 25 points.
    """
    if not 0.0 <= floor < anchor < 1.0:
        raise ValueError(f"need 0 <= floor < anchor < 1 (floor={floor}, anchor={anchor})")
    if mode == "linear":
        return max(0.0, min(100.0, 100.0 * (p - floor) / (anchor - floor)))
    if mode != "logit":
        raise ValueError(f"unknown score_mode {mode!r} (logit | linear)")
    if p <= floor:
        return 0.0
    if p >= anchor:
        return 100.0
    lo = logit(floor) if floor > 0.0 else logit(1e-6)
    return max(0.0, min(100.0, 100.0 * (logit(p) - lo) / (logit(anchor) - lo)))


def floor_for(name: str, cfg: dict) -> float:
    """Score floor for benchmark `name`: first matching `chance` pattern
    (fnmatch), else the global `score_floor`."""
    from fnmatch import fnmatch
    for pat, c in (cfg.get("chance") or {}).items():
        if fnmatch(name, pat):
            return float(c)
    return float(cfg.get("score_floor", 0.5))


def geometric_mean(xs: list[float]) -> float:
    if not xs:
        return 0.0
    return math.exp(sum(math.log(max(x, 1e-9)) for x in xs) / len(xs))


def load_benchmarks(run_dir: Path) -> dict[str, dict]:
    """Merge all <engine>.json files into {benchmark: {value, n, detail}}."""
    out: dict[str, dict] = {}
    for jf in sorted(run_dir.glob("*.json")):
        if jf.name in ("run_config.json", "index.json", "status.json", "usage.json"):
            continue
        d = read_json(jf)
        for name, entry in d.get("benchmarks", {}).items():
            entry = dict(entry)
            entry["engine"] = d.get("engine", jf.stem)
            out[name] = entry
    return out


BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20261201  # fixed: the same run always gives the same intervals


def std_error(p: float, raw: dict) -> float | None:
    """Standard error of a benchmark's accuracy.

    Uses the engine's own estimate when it has one (lm-eval, tau2). Otherwise,
    for pass/fail benchmarks with a known n, the Agresti-Coull estimate, which
    stays sensible at 0% or 100% where the plain binomial SE collapses to 0.
    """
    se = raw.get("stderr")
    if isinstance(se, (int, float)) and se > 0:
        return float(se)
    n = raw.get("n")
    if isinstance(n, int) and n > 0:
        pt = (p * n + 2) / (n + 4)
        return math.sqrt(pt * (1 - pt) / (n + 4))
    return None


def _indexes(scores: dict[str, float], cfg: dict) -> tuple[float | None, dict[str, float | None]]:
    """Intelligence Index and industry indexes from per-benchmark scores."""
    def comp(bnames):
        present = [scores[b] for b in bnames if b in scores]
        return sum(present) / len(present) if present else None

    ii_scores = [s for c in cfg["intelligence_index"]["components"]
                 if (s := comp(c["benchmarks"])) is not None]
    ii = geometric_mean(ii_scores) if ii_scores else None
    idx = {}
    for key, spec in cfg["indices"].items():
        pairs = [(s, float(c["weight"])) for c in spec["components"]
                 if (s := comp(c["benchmarks"])) is not None]
        w = sum(wt for _, wt in pairs)
        idx[key] = sum(s * wt for s, wt in pairs) / w if pairs else None
    return ii, idx


def _percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def _ci(xs: list[float]) -> list[float] | None:
    return [round(_percentile(xs, 0.025), 2), round(_percentile(xs, 0.975), 2)] if xs else None


def compute(run_dir: Path, weights_path: Path = WEIGHTS_PATH) -> dict:
    import random

    cfg = yaml.safe_load(weights_path.read_text())
    anchor = float(cfg.get("score_anchor", cfg.get("logit_anchor", 0.99)))
    mode = str(cfg.get("score_mode", "logit"))
    raw = load_benchmarks(run_dir)

    bench: dict[str, dict] = {}
    for name, e in raw.items():
        p = float(e["value"])
        floor = floor_for(name, cfg)
        bench[name] = {
            "raw": e,
            "p": p,
            "se": std_error(p, e),
            "floor": floor,
            "score": round(bench_score(p, anchor, mode, floor), 2),
        }

    # Parametric bootstrap: redraw each accuracy from N(p, se), push it
    # through the scoring curve and the index formulas, take percentiles.
    rng = random.Random(BOOTSTRAP_SEED)
    draws_b: dict[str, list[float]] = {n: [] for n in bench}
    draws_ii: list[float] = []
    draws_idx: dict[str, list[float]] = {k: [] for k in cfg["indices"]}
    for _ in range(BOOTSTRAP_DRAWS if bench else 0):
        sc = {}
        for n, d in bench.items():
            p = d["p"] if not d["se"] else min(1.0, max(0.0, rng.gauss(d["p"], d["se"])))
            sc[n] = bench_score(p, anchor, mode, d["floor"])
            draws_b[n].append(sc[n])
        ii_d, idx_d = _indexes(sc, cfg)
        if ii_d is not None:
            draws_ii.append(ii_d)
        for k, v in idx_d.items():
            if v is not None:
                draws_idx[k].append(v)

    ii_val, idx_val = _indexes({n: d["score"] for n, d in bench.items()}, cfg)
    result: dict = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score_mode": f"{mode}, anchor={anchor}, floor={cfg.get('score_floor', 0.5)} "
                      f"(chance-level floors for multiple-choice)",
        "ci": f"95%, parametric bootstrap ({BOOTSTRAP_DRAWS} draws, seed {BOOTSTRAP_SEED})",
        "benchmarks": {
            n: {"accuracy": d["p"], "stderr": d["se"],
                "accuracy_ci": ([round(max(0.0, d["p"] - 1.96 * d["se"]), 4),
                                 round(min(1.0, d["p"] + 1.96 * d["se"]), 4)]
                                if d["se"] else None),
                "score": d["score"], "score_ci": _ci(draws_b[n]) if d["se"] else None,
                "n": d["raw"].get("n"), "floor": d["floor"], "engine": d["raw"].get("engine"),
                "health": d["raw"].get("health")}
            for n, d in sorted(bench.items())
        },
        "intelligence_index": round(ii_val, 2) if ii_val is not None else None,
        "intelligence_index_ci": _ci(draws_ii) if ii_val is not None else None,
        "indices": {},
        "missing": {},
        "usage": (read_json(run_dir / "usage.json").get("engines")
                  if (run_dir / "usage.json").exists() else None),
    }

    ii = cfg["intelligence_index"]
    n_run = sum(1 for c in ii["components"] if any(b in bench for b in c["benchmarks"]))
    result["intelligence_index_label"] = ii["label"]
    result["intelligence_index_components"] = f"{n_run}/{len(ii['components'])}"
    ii_missing = [f"{c['name']}:{b}" for c in ii["components"]
                  for b in c["benchmarks"] if b not in bench]
    if ii_missing:
        result["missing"]["intelligence_index"] = sorted(set(ii_missing))

    for key, spec in cfg["indices"].items():
        n_comp = sum(1 for c in spec["components"] if any(b in bench for b in c["benchmarks"]))
        missing = [f"{c['name']}:{b}" for c in spec["components"]
                   for b in c["benchmarks"] if b not in bench]
        v = idx_val[key]
        result["indices"][key] = {
            "label": spec["label"],
            "score": round(v, 2) if v is not None else None,
            "score_ci": _ci(draws_idx[key]) if v is not None else None,
            "n_components": n_comp,
            "n_components_total": len(spec["components"]),
            "weights_source": "AA Capability Indexes (artificialanalysis.ai)",
        }
        if missing:
            result["missing"][key] = sorted(set(missing))
    return result


# ---------------------------------------------------------------------------

def _fmt_ci(ci, bare: bool = False) -> str:
    if not ci:
        return "-" if bare else ""
    s = f"{ci[0]:.1f} to {ci[1]:.1f}"
    return s if bare else f"(95% CI {s})"


def _fmt(x, nd=2):
    return f"{x:.{nd}f}" if isinstance(x, (int, float)) else "-"


def write_report(run_dir: Path, profile_label: str, tier: str, data: dict,
                  config: dict | None = None) -> Path:
    md: list[str] = []
    md.append(f"# Evaluation report: {profile_label}")
    md.append("")
    md.append(f"- **Tier:** {tier}")
    md.append(f"- **Generated:** {data['generated_utc']} (UTC)")
    if config:
        md.append(f"- **Base URL:** `{config.get('base_url')}`  ")
        md.append(f"- **Model ID:** `{config.get('model')}`")
    md.append(f"- **Scoring:** {data['score_mode']}")
    if config and config.get("reasoning"):
        md.append(f"- **Reasoning:** {config['reasoning']}")
    md.append("")

    ii = data["intelligence_index"]
    md.append(f"## Intelligence Index: **{_fmt(ii)}** {_fmt_ci(data.get('intelligence_index_ci'))}")
    if data.get("intelligence_index_components"):
        md.append("")
        md.append(f"Components run: {data['intelligence_index_components']}")
    md.append("")
    md.append(f"({data.get('intelligence_index_label', 'Intelligence Index')})")
    md.append("")

    md.append("## Industry capability indexes")
    md.append("")
    md.append("| Index | Score | 95% CI | Components run |")
    md.append("|---|---|---|---|")
    for v in data["indices"].values():
        md.append(f"| {v['label']} | **{_fmt(v['score'])}** | {_fmt_ci(v.get('score_ci'), bare=True)} "
                  f"| {v['n_components']}/{v.get('n_components_total', '?')} |")
    md.append("")

    md.append("## Benchmark detail")
    md.append("")
    md.append("| Benchmark | Engine | n | Accuracy | Floor | Score | Score 95% CI |")
    md.append("|---|---|---|---|---|---|---|")
    for name, d in data["benchmarks"].items():
        fl = d.get("floor")
        se = d.get("stderr")
        acc = f"{d['accuracy']*100:.1f}%" + (f" ± {1.96*se*100:.1f}" if se else "")
        md.append(
            f"| {name} | {d.get('engine') or '-'} | {d.get('n') or '-'} "
            f"| {acc} | {f'{fl*100:.0f}%' if fl is not None else '-'} "
            f"| {d['score']:.1f} | {_fmt_ci(d.get('score_ci'), bare=True)} |"
        )
    md.append("")
    md.append("Accuracy ± is the 95% margin (1.96 standard errors). Wide intervals "
              "mean the benchmark is too small to separate close results.")
    md.append("")

    health_rows = []
    for name, d in data["benchmarks"].items():
        h = d.get("health")
        if not h or not h.get("n"):
            continue
        bad = h["null"] + h["empty"] + h["unparsed"]
        if bad:
            health_rows.append((name, h))
    if health_rows:
        md.append("## Response health")
        md.append("")
        md.append("Questions where the model's reply was unusable. High rates usually "
                  "mean a setup problem (token budget, reasoning output in the wrong "
                  "field, answer format) rather than a knowledge gap. Per-question "
                  "logs: `lm/<task>/**/samples_*.jsonl`.")
        md.append("")
        md.append("| Benchmark | n | No content | Empty | Answer not extracted |")
        md.append("|---|---|---|---|---|")
        for name, h in health_rows:
            pct = lambda k, h=h: f"{h[k]} ({100*h[k]/h['n']:.0f}%)"  # noqa: E731
            flag = " ⚠" if (h["null"] + h["empty"] + h["unparsed"]) / h["n"] > 0.05 else ""
            md.append(f"| {name}{flag} | {h['n']} | {pct('null')} | {pct('empty')} "
                      f"| {pct('unparsed')} |")
        md.append("")

    if data.get("usage"):
        md.append("## Tokens and latency")
        md.append("")
        md.append("Measured by OpenII's local relay. Reasoning tokens are only "
                  "counted where the server reports them. Tau2 counts include the "
                  "user simulator and judges, which run on the same endpoint.")
        md.append("")
        md.append("| Engine | Requests | Errors | Input tokens | Output tokens | "
                  "Reasoning tokens | Latency p50 / p95 | Wall time |")
        md.append("|---|---|---|---|---|---|---|---|")
        tot = {"requests": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0,
               "reasoning_tokens": 0}
        for eng, u in data["usage"].items():
            for k in tot:
                tot[k] += u.get(k, 0)
            lat = (f"{u['latency_p50_s']:.1f} s / {u['latency_p95_s']:.1f} s"
                   if u.get("latency_p50_s") is not None else "-")
            wall = f"{u['wall_seconds'] / 3600:.2f} h" if u.get("wall_seconds") else "-"
            md.append(f"| {eng} | {u.get('requests', 0):,} | {u.get('errors', 0):,} "
                      f"| {u.get('input_tokens', 0):,} | {u.get('output_tokens', 0):,} "
                      f"| {u.get('reasoning_tokens', 0):,} | {lat} | {wall} |")
        md.append(f"| **total** | {tot['requests']:,} | {tot['errors']:,} "
                  f"| {tot['input_tokens']:,} | {tot['output_tokens']:,} "
                  f"| {tot['reasoning_tokens']:,} | | |")
        no_usage = sum(u.get("no_usage", 0) for u in data["usage"].values())
        if no_usage:
            md.append("")
            md.append(f"{no_usage:,} successful responses carried no `usage` field, "
                      f"so token totals are a lower bound.")
        md.append("")

    if data.get("missing"):
        md.append("## Incomplete")
        md.append("")
        for idx, missing in data["missing"].items():
            md.append(f"- {idx}: {', '.join(missing)}")
        md.append("")

    md.append("## Method")
    md.append("")
    if data["score_mode"].startswith("logit"):
        md.append("- Per-benchmark score: logit scale from the benchmark's floor "
                  "(0 points) to the anchor accuracy (100 points), "
                  "`100 * (logit(p) - logit(floor)) / (logit(anchor) - logit(floor))`, "
                  "clipped. Multiple-choice benchmarks use chance level as the floor.")
    else:
        md.append("- Per-benchmark score: `100 * (p - floor) / (anchor - floor)`, "
                  "clipped (linear). Multiple-choice benchmarks use chance level "
                  "as the floor.")
    md.append("- Intelligence Index = geometric mean of its components; "
              "industry indexes = weighted mean using AA's published "
              "capability-index weights.")
    md.append("- Proprietary AA components (AA-Briefcase, AA-Omniscience, "
              "AutomationBench-AA, GDP.pdf, MLCR-AA, FrontierCode-AA) are proxied "
              "by local benchmarks; the mapping is in `weights.yaml` "
              "(`aa_component` fields).")
    md.append("- Reproducible inputs: fixed sample limits, fixed SWE-bench id list, "
              "fixed Terminal-Bench task list, tau2 seed 300, temperature 0 in "
              "every engine. Server-side batching can still cause small run-to-run "
              "differences.")
    md.append("- Scores from runs at different reasoning levels are not directly "
              "comparable; compare like with like.")
    md.append("")

    p = run_dir / "report.md"
    p.write_text("\n".join(md))
    return p
