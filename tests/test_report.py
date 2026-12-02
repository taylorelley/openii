"""Scoring and report generation (no API calls)."""

import json
import math

import pytest
import yaml

from openii import report
from openii.common import write_json


def test_logit_anchor_maps_to_100():
    assert report.bench_score(0.99) == pytest.approx(100.0)
    assert report.bench_score(1.0) == 100.0
    assert report.bench_score(0.0) == 0.0


def test_logit_scores_half_or_below_as_zero():
    # Documented behaviour, and the main methodological caveat of logit mode.
    assert report.bench_score(0.5) == 0.0
    assert report.bench_score(0.3) == 0.0
    assert report.bench_score(0.6) > 0.0


def test_linear_mode():
    assert report.bench_score(0.495, anchor=0.99, mode="linear") == pytest.approx(50.0)
    assert report.bench_score(1.0, mode="linear") == 100.0


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        report.bench_score(0.5, mode="sigmoid")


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
    rd = _run_dir(tmp_path, {
        "lm": {"aime24": 0.99, "gpqa_diamond_cot_n_shot": 0.99, "bbh_fewshot": 0.99,
               "humaneval": 0.99, "leaderboard_instruction_following": 0.99},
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
    md = report.write_report(rd, "m", "smoke", data).read_text()
    assert "| lm |" in md  # engine column populated
    assert "/5 |" in md and "/4 |" in md  # per-index totals, not a fixed /6


def test_industry_weights_renormalise(tmp_path):
    # only two economics components present: 30 * 100 + 25 * 0 over 55
    rd = _run_dir(tmp_path, {"lm": {
        "mmlu_high_school_macroeconomics_generative": 0.99,
        "mmlu_high_school_microeconomics_generative": 0.99,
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
    rd = _run_dir(tmp_path / "run", {"lm": {"humaneval": 0.495}})
    data = report.compute(rd, wp)
    assert data["score_mode"].startswith("linear")
    assert data["benchmarks"]["humaneval"]["score"] == pytest.approx(50.0)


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
