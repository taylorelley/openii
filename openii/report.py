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
        if jf.name in ("run_config.json", "index.json"):
            continue
        d = read_json(jf)
        for name, entry in d.get("benchmarks", {}).items():
            entry = dict(entry)
            entry["engine"] = d.get("engine", jf.stem)
            out[name] = entry
    return out


def compute(run_dir: Path, weights_path: Path = WEIGHTS_PATH) -> dict:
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
            "floor": floor,
            "score": round(bench_score(p, anchor, mode, floor), 2),
        }

    def component_score(bnames: list[str]) -> tuple[float | None, list[str]]:
        present = [b for b in bnames if b in bench]
        if not present:
            return None, bnames
        missing = [b for b in bnames if b not in bench]
        return sum(bench[b]["score"] for b in present) / len(present), missing

    result: dict = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score_mode": f"{mode}, anchor={anchor}, floor={cfg.get('score_floor', 0.5)} "
                      f"(chance-level floors for multiple-choice)",
        "benchmarks": {
            n: {"accuracy": d["p"], "score": d["score"], "n": d["raw"].get("n"),
                "floor": d["floor"], "engine": d["raw"].get("engine")}
            for n, d in sorted(bench.items())
        },
        "intelligence_index": None,
        "indices": {},
        "missing": {},
    }

    ii = cfg["intelligence_index"]
    ii_scores, ii_missing = [], []
    for c in ii["components"]:
        s, missing = component_score(c["benchmarks"])
        if s is not None:
            ii_scores.append(s)
        ii_missing.extend(f"{c['name']}:{m}" for m in missing)
    result["intelligence_index"] = (
        round(geometric_mean(ii_scores), 2) if ii_scores else None
    )
    result["intelligence_index_label"] = ii["label"]
    result["intelligence_index_components"] = f"{len(ii_scores)}/{len(ii['components'])}"
    if ii_missing:
        result["missing"]["intelligence_index"] = sorted(set(ii_missing))

    for key, spec in cfg["indices"].items():
        scores, weights_used, missing = [], [], []
        for c in spec["components"]:
            s, m = component_score(c["benchmarks"])
            if s is not None:
                scores.append(s)
                weights_used.append(float(c["weight"]))
            missing.extend(f"{c['name']}:{b}" for b in m)
        total_w = sum(weights_used)
        result["indices"][key] = {
            "label": spec["label"],
            "score": (
                round(sum(s * w for s, w in zip(scores, weights_used, strict=True)) / total_w, 2)
                if scores else None
            ),
            "n_components": len(scores),
            "n_components_total": len(spec["components"]),
            "weights_source": "AA Capability Indexes (artificialanalysis.ai)",
        }
        if missing:
            result["missing"][key] = sorted(set(missing))
    return result


# ---------------------------------------------------------------------------

def _fmt(x, nd=2):
    return f"{x:.{nd}f}" if isinstance(x, (int, float)) else "-"


def write_report(run_dir: Path, profile_label: str, tier: str, data: dict,
                  config: dict | None = None) -> Path:
    md: list[str] = []
    md.append(f"# Evaluation report — {profile_label}")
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
    md.append(f"## Intelligence Index: **{_fmt(ii)}**")
    if data.get("intelligence_index_components"):
        md.append("")
        md.append(f"Components run: {data['intelligence_index_components']}")
    md.append("")
    md.append(f"({data.get('intelligence_index_label', 'Intelligence Index')})")
    md.append("")

    md.append("## Industry capability indexes")
    md.append("")
    md.append("| Index | Score | Components run |")
    md.append("|---|---|---|")
    for v in data["indices"].values():
        md.append(f"| {v['label']} | **{_fmt(v['score'])}** | {v['n_components']}/{v.get('n_components_total', '?')} |")
    md.append("")

    md.append("## Benchmark detail")
    md.append("")
    md.append("| Benchmark | Engine | n | Accuracy | Floor | Score |")
    md.append("|---|---|---|---|---|---|")
    for name, d in data["benchmarks"].items():
        fl = d.get("floor")
        md.append(
            f"| {name} | {d.get('engine') or '-'} | {d.get('n') or '-'} "
            f"| {d['accuracy']*100:.1f}% | {f'{fl*100:.0f}%' if fl is not None else '-'} "
            f"| {d['score']:.1f} |"
        )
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
