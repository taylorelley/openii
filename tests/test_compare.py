"""bin/compare."""

from openii import compare
from openii.common import write_json

BENCH = ("aime24", "gpqa_diamond_cot_n_shot", "bbh_fewshot", "humaneval_plus",
         "leaderboard_instruction_following", "swebench")


def _run(d, acc, n, tier="standard", reasoning="off (qwen)"):
    d.mkdir(parents=True)
    write_json(d / "lm.json", {"engine": "lm", "benchmarks": {
        b: {"value": acc[i], "n": n} for i, b in enumerate(BENCH)}})
    write_json(d / "run_config.json", {"label": "m", "tier": tier, "reasoning": reasoning})
    return d


def test_compare_flags_only_real_differences(tmp_path):
    a = _run(tmp_path / "a", [0.30, 0.50, 0.60, 0.70, 0.80, 0.30], 2000)
    b = _run(tmp_path / "b", [0.60, 0.51, 0.60, 0.70, 0.80, 0.30], 2000, reasoning="on (qwen)")
    md = compare.compare(a, b)
    rows = {line.split("|")[1].strip(): line for line in md.splitlines() if line.startswith("| ")}
    assert rows["aime24"].rstrip().endswith("| yes |")          # +30 pt on n=2000
    assert rows["gpqa_diamond_cot_n_shot"].rstrip().endswith("| no |")  # +1 pt: noise
    assert "+30.0 pt" in rows["aime24"]
    assert "reasoning on (qwen)" in md and "Caution" not in md


def test_compare_small_samples_not_significant_and_warns(tmp_path):
    a = _run(tmp_path / "a", [0.30, 0.5, 0.6, 0.7, 0.8, 0.3], 10, tier="smoke")
    b = _run(tmp_path / "b", [0.50, 0.5, 0.6, 0.7, 0.8, 0.3], 20)
    md = compare.compare(a, b)
    aime = next(line for line in md.splitlines() if line.startswith("| aime24"))
    assert aime.rstrip().endswith("| no |")   # +20 pt on n=10/20 is within noise
    assert "different tiers" in md and "aime24: different n (10 vs 20)" in md


def test_compare_cli_writes_file(tmp_path, capsys):
    a = _run(tmp_path / "a", [0.3] * 6, 100)
    b = _run(tmp_path / "b", [0.3] * 6, 100)
    out = tmp_path / "cmp.md"
    assert compare.main([str(a), str(b), "--out", str(out)]) == 0
    assert out.read_text().startswith("# Comparison")
    assert "Intelligence Index" in capsys.readouterr().out
