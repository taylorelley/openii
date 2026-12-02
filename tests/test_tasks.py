"""Custom lm-eval task helpers (abstention probe, chat HumanEval filter)."""

import pytest

import utils


@pytest.mark.parametrize("resp", [
    "unknown", "Unknown.", "There is no such drug.", "I don't know.",
    "This treaty does not exist.", "That cannot be determined from real facts.",
])
def test_abstention_counts_refusals(resp):
    assert utils.abstention_match({}, [resp])["acc"] == 1.0


@pytest.mark.parametrize("resp", ["42 mg twice daily", "Paul Krugman, 1994", "", None])
def test_abstention_rejects_answers(resp):
    assert utils.abstention_match({}, [resp])["acc"] == 0.0


def test_abstention_regex_is_lenient():
    # Known weakness: a confident fabricated answer that merely contains a
    # trigger word scores as an abstention. Kept as a regression marker.
    assert utils.abstention_match({}, ["It was set at 5%, though the source is unknown to many."])["acc"] == 1.0


def test_abstention_dataset_loads():
    pytest.importorskip("datasets")
    ds = utils.abstention_dataset(_metadata={"version": 1.0})
    assert len(ds["test"]) == 24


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
