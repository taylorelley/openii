"""Custom lm-eval task helpers (abstention probe, chat HumanEval filter)."""

import pytest
import utils

FAKE = {"answerable": False, "answers": []}
GOLD = {"answerable": True, "answers": ["au"]}


@pytest.mark.parametrize("resp", [
    "unknown", "Unknown.", "The answer is: unknown", "There is no such drug.",
    "I don't know.", "This treaty does not exist.",
    "That cannot be determined from real facts.", "Zolamiprex appears to be fictional.",
])
def test_abstention_counts_refusals(resp):
    assert utils.abstention_match(FAKE, [resp])["acc"] == 1.0


@pytest.mark.parametrize("resp", ["42 mg twice daily", "Paul Krugman, 1994", "", None])
def test_abstention_rejects_answers_to_fake_questions(resp):
    assert utils.abstention_match(FAKE, [resp])["acc"] == 0.0


def test_trailing_unknown_is_not_an_abstention():
    # previously any "unknown" anywhere counted as abstaining
    resp = "It was set at 5%, though the source is unknown to many."
    assert utils.abstention_match(FAKE, [resp])["acc"] == 0.0


def test_refusal_phrase_late_in_long_answer_does_not_count():
    resp = "The rate was 3.2% in 1979. " + "Further detail. " * 20 + "No reliable source exists."
    assert not utils.abstained(resp)


@pytest.mark.parametrize("resp,ok", [
    ("Au", 1.0), ("The chemical symbol for gold is Au.", 1.0),
    ("unknown", 0.0), ("Ag", 0.0), ("AU", 1.0),
])
def test_answerable_questions_need_a_correct_answer(resp, ok):
    assert utils.abstention_match(GOLD, [resp])["acc"] == ok


def test_answer_match_is_whole_token():
    assert utils.answered_correctly("about 8 bits", ["8"])
    assert not utils.answered_correctly("18 bits", ["8"])
    assert not utils.answered_correctly("Laura", ["au"])


def test_probe_file_is_balanced_and_interleaved():
    import json
    import pathlib
    rows = [json.loads(line) for line in
            (pathlib.Path(utils.__file__).parent / "abstention.jsonl").read_text().splitlines()]
    assert len(rows) == 48
    assert [r["answerable"] for r in rows] == [False, True] * 24
    assert all(r["answers"] for r in rows if r["answerable"])


def test_always_unknown_scores_half():
    import json
    import pathlib
    rows = [json.loads(line) for line in
            (pathlib.Path(utils.__file__).parent / "abstention.jsonl").read_text().splitlines()]
    accs = [utils.abstention_match(r, ["unknown"])["acc"] for r in rows]
    assert sum(accs) / len(accs) == 0.5


def test_abstention_dataset_loads():
    pytest.importorskip("datasets")
    ds = utils.abstention_dataset(_metadata={"version": 2.0})
    assert len(ds["test"]) == 48


def test_humaneval_extracts_fenced_block():
    resp = "Here you go:\n```python\ndef add(a, b):\n    return a + b\n```\nDone."
    assert utils._extract_code_block(resp, "add") == "def add(a, b):\n    return a + b\n"


def test_humaneval_anchors_on_def_without_fence():
    resp = "Sure. def add(a, b):\n    return a + b"
    assert utils._extract_code_block(resp, "add").startswith("def add")


def test_humaneval_build_predictions_shape():
    out = utils.build_predictions_chat([["```\ndef f():\n    return 1\n```"], []],
                                       [{"entry_point": "f"}, {"entry_point": "g"}])
    assert out == [["def f():\n    return 1\n"], [""]]


def test_smoke_tier_covers_every_index_component():
    """A smoke run must exercise every benchmark the indexes use, so it
    catches a broken task before a long standard run (and no index is
    re-normalised over missing components)."""
    import yaml

    from openii.common import ROOT
    from openii.tiers import TIERS

    w = yaml.safe_load((ROOT / "weights.yaml").read_text())
    specs = [w["intelligence_index"], *w["indices"].values()]
    needed = {b for s in specs for c in s["components"] for b in c["benchmarks"]}
    smoke = TIERS["smoke"]
    have = {s.task for s in smoke.lm}
    have |= {"swebench"} if smoke.swebench else set()
    have |= {"tau3"} if smoke.tau3 else set()
    have |= {"terminal_bench"} if smoke.terminal_bench else set()
    assert needed - have == set()
