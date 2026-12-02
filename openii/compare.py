"""Compare two finished runs: bin/compare RUN_A RUN_B [--out FILE].

Both runs are re-scored with the current weights (no API calls), so older
runs get confidence intervals too. A difference is flagged as significant
when it exceeds 1.96 x the combined standard error of the two runs. That is a
per-row test: with many rows, expect about 1 in 20 false flags.
"""

from __future__ import annotations

import math
from pathlib import Path

from . import report
from .common import read_json


def _se_from_ci(ci) -> float | None:
    return (ci[1] - ci[0]) / (2 * 1.96) if ci else None


def _verdict(diff: float, se_a: float | None, se_b: float | None) -> str:
    if se_a is None or se_b is None:
        return "?"
    se = math.sqrt(se_a ** 2 + se_b ** 2)
    if se == 0:
        return "?"
    return "yes" if abs(diff) > 1.96 * se else "no"


def _cfg(run: Path) -> dict:
    p = run / "run_config.json"
    return read_json(p) if p.exists() else {}


def compare(a: Path, b: Path) -> str:
    da, db = report.compute(a), report.compute(b)
    ca, cb = _cfg(a), _cfg(b)
    md = ["# Comparison: A vs B", ""]
    for tag, run, c in (("A", a, ca), ("B", b, cb)):
        md.append(f"- **{tag}:** `{run}` ({c.get('label', '?')}, tier {c.get('tier', '?')}, "
                  f"reasoning {c.get('reasoning', '?')})")
    warn = []
    if ca.get("tier") != cb.get("tier"):
        warn.append("the runs use different tiers (different sample sizes)")
    for name in sorted(set(da["benchmarks"]) & set(db["benchmarks"])):
        na, nb = da["benchmarks"][name].get("n"), db["benchmarks"][name].get("n")
        if na and nb and na != nb:
            warn.append(f"{name}: different n ({na} vs {nb})")
    if warn:
        md += ["", "**Caution:** " + "; ".join(warn) + "."]
    md += ["", "Significant = the difference is larger than 1.96 times the combined "
           "standard error. One row in 20 can be flagged by chance.", ""]

    md += ["## Indexes", "", "| Index | A | B | B - A | Significant |", "|---|---|---|---|---|"]
    rows = [("Intelligence Index", da["intelligence_index"], db["intelligence_index"],
             da.get("intelligence_index_ci"), db.get("intelligence_index_ci"))]
    for k, va in da["indices"].items():
        vb = db["indices"].get(k, {})
        rows.append((va["label"], va["score"], vb.get("score"),
                     va.get("score_ci"), vb.get("score_ci")))
    for label, sa, sb, cia, cib in rows:
        if sa is None or sb is None:
            md.append(f"| {label} | {_f(sa)} | {_f(sb)} | - | - |")
            continue
        md.append(f"| {label} | {sa:.1f} | {sb:.1f} | {sb - sa:+.1f} "
                  f"| {_verdict(sb - sa, _se_from_ci(cia), _se_from_ci(cib))} |")

    md += ["", "## Benchmarks (accuracy)", "",
           "| Benchmark | A | B | B - A | Significant |", "|---|---|---|---|---|"]
    for name in sorted(set(da["benchmarks"]) | set(db["benchmarks"])):
        ba, bb = da["benchmarks"].get(name), db["benchmarks"].get(name)
        if not ba or not bb:
            md.append(f"| {name} | {_pct(ba)} | {_pct(bb)} | - | - |")
            continue
        diff = bb["accuracy"] - ba["accuracy"]
        md.append(f"| {name} | {_pct(ba)} | {_pct(bb)} | {diff * 100:+.1f} pt "
                  f"| {_verdict(diff, ba.get('stderr'), bb.get('stderr'))} |")
    return "\n".join(md) + "\n"


def _f(x) -> str:
    return f"{x:.1f}" if isinstance(x, (int, float)) else "-"


def _pct(b) -> str:
    if not b:
        return "-"
    se = b.get("stderr")
    return f"{b['accuracy'] * 100:.1f}%" + (f" ± {1.96 * se * 100:.1f}" if se else "")


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="compare", description=__doc__)
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--out", help="also write the markdown here")
    args = ap.parse_args(argv)
    md = compare(Path(args.run_a).resolve(), Path(args.run_b).resolve())
    print(md)
    if args.out:
        Path(args.out).write_text(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
