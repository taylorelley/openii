"""Scoring and report generation (no API calls)."""


import pytest
import yaml

from openii import report
from openii.common import write_json


def test_logit_anchor_maps_to_100():
    assert report.bench_score(0.99) == pytest.approx(100.0)
    assert report.bench_score(1.0) == 100.0
    assert report.bench_score(0.0) == 0.0


def test_aa_convention_is_floor_half():
    # floor=0.5 reproduces clip(logit(p)/logit(anchor)): <=50% scores 0
    assert report.bench_score(0.5, floor=0.5) == 0.0
    assert report.bench_score(0.3, floor=0.5) == 0.0
    assert report.bench_score(0.9, floor=0.5) == pytest.approx(
        100 * report.logit(0.9) / report.logit(0.99))


def test_floor_maps_to_zero_and_is_monotonic():
    assert report.bench_score(0.25, floor=0.25) == 0.0
    assert report.bench_score(0.2, floor=0.25) == 0.0
    xs = [report.bench_score(p / 100, floor=0.01) for p in range(1, 100)]
    assert xs == sorted(xs) and xs[-1] == pytest.approx(100.0)


def test_low_floor_avoids_index_collapse():
    weak = report.bench_score(0.4, floor=0.01)
    strong = report.bench_score(0.8, floor=0.01)
    assert weak > 30
    ii = report.geometric_mean([weak] + [strong] * 5)
    assert ii > 0.8 * strong  # one weak component no longer zeroes the index
    old = report.geometric_mean([report.bench_score(0.4, floor=0.5)]
                                + [report.bench_score(0.8, floor=0.5)] * 5)
    assert old < 1  # what the AA convention gave


def test_linear_mode():
    assert report.bench_score(0.5, anchor=0.99, mode="linear", floor=0.01) == pytest.approx(50.0)
    assert report.bench_score(0.25, mode="linear", floor=0.25) == 0.0
    assert report.bench_score(1.0, mode="linear", floor=0.0) == 100.0


def test_unknown_mode_and_bad_floor_rejected():
    with pytest.raises(ValueError):
        report.bench_score(0.5, mode="sigmoid")
    with pytest.raises(ValueError):
        report.bench_score(0.5, anchor=0.9, floor=0.95)


def test_floor_for_patterns():
    cfg = {"score_floor": 0.01, "chance": {"gpqa*": 0.25, "mmlu_pro_*": 0.1}}
    assert report.floor_for("mmlu_pro_law", cfg) == 0.1
    assert report.floor_for("gpqa_diamond_cot_n_shot", cfg) == 0.25
    assert report.floor_for("aime24", cfg) == 0.01
    assert report.floor_for("aime24", {}) == 0.5  # no config: AA convention


def test_geometric_mean():
    assert report.geometric_mean([4.0, 9.0]) == pytest.approx(6.0)
    assert report.geometric_mean([]) == 0.0
    # zero component floors at 1e-9 and drags the mean towards 0
    assert report.geometric_mean([0.0, 100.0]) < 0.01


def _run_dir(tmp_path, benches: dict[str, dict[str, float]]):
    for engine, vals in benches.items():
        write_json(tmp_path / f"{engine}.json", {
            "engine": engine,
            "benchmarks": {k: {"value": v, "n": 10} for k, v in vals.items()},
        })
    return tmp_path


def test_compute_and_report(tmp_path):
    # also covers: chance floors from weights.yaml, Floor column, reasoning line
    rd = _run_dir(tmp_path, {
        "lm": {"aime24": 0.99, "gpqa_diamond_cot_n_shot": 0.99, "bbh_fewshot": 0.99,
               "humaneval_plus": 0.99, "leaderboard_instruction_following": 0.99},
        "swe": {"swebench": 0.99},
    })
    data = report.compute(rd)
    assert data["intelligence_index"] == pytest.approx(100.0)
    assert data["intelligence_index_components"] == "6/6"
    assert data["benchmarks"]["swebench"]["engine"] == "swe"
    # aime25 + minerva_math not run -> listed as missing
    assert "math:aime25" in data["missing"]["intelligence_index"]

    eng = data["indices"]["engineering"]
    assert eng["n_components_total"] == 5
    assert data["benchmarks"]["gpqa_diamond_cot_n_shot"]["floor"] == 0.25
    md = report.write_report(rd, "m", "smoke", data, {"reasoning": "on (qwen)"}).read_text()
    assert "| lm |" in md  # engine column populated
    assert "**Reasoning:** on (qwen)" in md and "| 25% |" in md
    assert "/5 |" in md and "/4 |" in md  # per-index totals, not a fixed /6


def test_industry_weights_renormalise(tmp_path):
    # only two economics components present: 30 * 100 + 25 * 0 over 55
    # (gpqa at 20% is below its 25% chance floor -> 0)
    rd = _run_dir(tmp_path, {"lm": {
        "mmlu_pro_economics": 0.99,
        "gpqa_diamond_cot_n_shot": 0.2,
    }})
    econ = report.compute(rd)["indices"]["economics"]
    assert econ["n_components"] == 2
    assert econ["score"] == pytest.approx(100 * 30 / 55, abs=0.01)


def test_score_mode_from_weights(tmp_path):
    w = yaml.safe_load(report.WEIGHTS_PATH.read_text())
    w["score_mode"] = "linear"
    wp = tmp_path / "w.yaml"
    wp.write_text(yaml.safe_dump(w))
    rd = _run_dir(tmp_path / "run", {"lm": {"humaneval": 0.5}})
    data = report.compute(rd, wp)
    assert data["score_mode"].startswith("linear")
    assert data["benchmarks"]["humaneval"]["score"] == pytest.approx(50.0)  # floor 0.01


def test_weights_reference_known_benchmarks():
    """Every benchmark named in weights.yaml must be produced by some runner,
    otherwise a component is permanently 'missing'."""
    from openii.tiers import TIERS
    produced = {s.task for t in TIERS.values() for s in t.lm}
    produced |= {"swebench", "tau3", "terminal_bench"}
    w = yaml.safe_load(report.WEIGHTS_PATH.read_text())
    named = {b for c in w["intelligence_index"]["components"] for b in c["benchmarks"]}
    for spec in w["indices"].values():
        named |= {b for c in spec["components"] for b in c["benchmarks"]}
    assert named - produced == set()


def test_industry_weights_sum_to_100():
    w = yaml.safe_load(report.WEIGHTS_PATH.read_text())
    for key, spec in w["indices"].items():
        assert sum(c["weight"] for c in spec["components"]) == 100, key


def test_mmlu_pro_floor_is_ten_percent():
    w = yaml.safe_load(report.WEIGHTS_PATH.read_text())
    assert report.floor_for("mmlu_pro_law", w) == 0.1


# --- confidence intervals ---------------------------------------------------

def test_std_error_sources():
    # engine-supplied stderr wins
    assert report.std_error(0.5, {"stderr": 0.04, "n": 100}) == 0.04
    # Agresti-Coull for pass/fail with known n: never 0, even at 0% or 100%
    assert report.std_error(1.0, {"n": 10}) > 0.05
    assert report.std_error(0.0, {"n": 10}) > 0.05
    assert report.std_error(0.5, {}) is None


def _ci_run(tmp_path, n):
    from openii.common import write_json
    write_json(tmp_path / "lm.json", {"engine": "lm", "benchmarks": {
        b: {"value": 0.7, "n": n} for b in
        ("aime24", "gpqa_diamond_cot_n_shot", "bbh_fewshot", "humaneval_plus",
         "leaderboard_instruction_following", "mmlu_pro_economics")}})
    write_json(tmp_path / "swe.json", {"engine": "swe", "benchmarks": {
        "swebench": {"value": 0.3, "n": n}}})
    return report.compute(tmp_path)


def test_bootstrap_intervals_contain_estimate_and_shrink_with_n(tmp_path):
    small = _ci_run(tmp_path / "a", 20)
    big = _ci_run(tmp_path / "b", 2000)
    for d in (small, big):
        lo, hi = d["intelligence_index_ci"]
        assert lo <= d["intelligence_index"] <= hi
        b = d["benchmarks"]["swebench"]
        assert b["score_ci"][0] <= b["score"] <= b["score_ci"][1]
        econ = d["indices"]["economics"]
        assert econ["score_ci"][0] <= econ["score"] <= econ["score_ci"][1]
    width = lambda d: d["intelligence_index_ci"][1] - d["intelligence_index_ci"][0]  # noqa: E731
    assert width(big) < width(small) / 3


def test_bootstrap_is_deterministic(tmp_path):
    a = _ci_run(tmp_path / "a", 50)
    b = _ci_run(tmp_path / "b", 50)
    assert a["intelligence_index_ci"] == b["intelligence_index_ci"]


def test_report_shows_ci_and_health(tmp_path):
    from openii.common import write_json
    write_json(tmp_path / "lm.json", {"engine": "lm", "benchmarks": {
        "mmlu_pro_law": {"value": 0.4, "n": 100, "stderr": 0.05,
                         "health": {"n": 100, "null": 12, "empty": 0, "unparsed": 3}},
        "aime24": {"value": 0.2, "n": 25,
                   "health": {"n": 25, "null": 0, "empty": 0, "unparsed": 0}}}})
    data = report.compute(tmp_path)
    md = report.write_report(tmp_path, "m", "smoke", data).read_text()
    assert "40.0% ± 9.8" in md
    assert "## Response health" in md and "mmlu_pro_law ⚠ | 100 | 12 (12%)" in md
    assert "| aime24 |" not in md.split("## Response health")[1]  # healthy: not listed
    assert "(95% CI " in md
