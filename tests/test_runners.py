"""Result parsers for each engine (synthetic harness outputs)."""

import json

import pytest

from openii.runners import lm, tau3, terminalbench
from openii.tiers import TIERS


def _lm_results(tmp_path, results, group_subtasks=None):
    d = tmp_path / "model__x"
    d.mkdir(parents=True)
    (d / "results_2026.json").write_text(json.dumps(
        {"results": results, "group_subtasks": group_subtasks or {}}))
    return tmp_path


def test_parse_gpqa_needs_named_filter(tmp_path):
    out = _lm_results(tmp_path, {"gpqa_diamond_cot_n_shot": {
        "alias": "gpqa", "exact_match,strict-match": 0.3,
        "exact_match_stderr,strict-match": 0.03,
        "exact_match,flexible-extract": 0.4,
        "exact_match_stderr,flexible-extract": 0.03,
    }})
    with pytest.raises(RuntimeError, match="not in results"):
        lm._parse_task(out, "gpqa_diamond_cot_n_shot", "acc")
    spec = next(s for s in TIERS["standard"].lm if s.task == "gpqa_diamond_cot_n_shot")
    r = lm._parse_task(out, spec.task, spec.metric)
    assert r["value"] == 0.4


def test_parse_prefers_exact_task_key(tmp_path):
    out = _lm_results(tmp_path, {
        "humaneval_plus": {"pass@1,create_test": 0.9},
        "humaneval": {"pass@1,create_test": 0.5},
    })
    assert lm._parse_task(out, "humaneval", "pass@1")["value"] == 0.5


def test_parse_group_falls_back_to_subtask(tmp_path):
    out = _lm_results(
        tmp_path,
        {"leaderboard_instruction_following": {"alias": "g"},
         "leaderboard_ifeval": {"prompt_level_strict_acc,none": 0.7,
                                "inst_level_strict_acc,none": 0.8}},
        {"leaderboard_instruction_following": ["leaderboard_ifeval"]},
    )
    r = lm._parse_task(out, "leaderboard_instruction_following", "prompt_level_strict_acc")
    assert r["value"] == 0.7


def test_parse_normalises_percent_scale(tmp_path):
    out = _lm_results(tmp_path, {"longbench_hotpotqa": {"score,none": 45.0}})
    assert lm._parse_task(out, "longbench_hotpotqa", "score")["value"] == 0.45


def test_gen_kwargs():
    from openii.common import Profile
    from openii.tiers import LMSpec
    p = Profile("n", "n", "http://h/v1/chat/completions", "m", api_key="k",
                thinking_disable={"chat_template_kwargs": {"enable_thinking": False}},
                gen_cap=4096)
    args = lm._gen_kwargs_args(p, LMSpec("aime24", 5, cap_gen=True))
    assert args == ["--gen_kwargs",
                    "chat_template_kwargs={'enable_thinking': False}",
                    "max_gen_toks=4096"]
    assert "max_gen_toks=4096" not in lm._gen_kwargs_args(p, LMSpec("humaneval", 5))


def test_tau3_missing_reward_stays_aligned():
    p1, n, rows = tau3._pass1({"simulations": [
        {"task_id": "a", "reward_info": {"reward": None}},
        {"task_id": "b", "reward_info": {"reward": 1.0}},
        {"task_id": "c"},
    ]})
    assert n == 3 and p1 == pytest.approx(1 / 3)
    assert [(r["task"], r["reward"]) for r in rows] == [("a", 0.0), ("b", 1.0), ("c", 0.0)]


def test_terminalbench_parse_and_missing_tasks(tmp_path):
    run = tmp_path / "2026-12-01"
    run.mkdir()
    (run / "results.json").write_text(json.dumps({"results": [
        {"trial_name": "hello-world.1", "task_id": "hello-world", "is_resolved": True},
        {"trial_name": "fix-git.1", "task_id": "fix-git", "is_resolved": None,
         "failure_mode": "parse_error"},
    ]}))
    # per-trial result.json duplicates must not double count
    (run / "hello-world.1").mkdir()
    (run / "hello-world.1" / "results.json").write_text(json.dumps(
        {"trial_name": "hello-world.1", "task_id": "hello-world", "is_resolved": True}))
    v, n, rows = terminalbench._parse(tmp_path)
    assert (v, n) == (0.5, 2)
    v, n, rows = terminalbench._parse(tmp_path, ["hello-world", "fix-git", "csv-to-parquet"])
    assert n == 3 and v == pytest.approx(1 / 3)
    assert {"task": "csv-to-parquet", "trial": None, "passed": False,
            "failure_mode": "no_result"} in rows


def test_terminalbench_ca_injection_idempotent(tmp_path):
    task = tmp_path / "hello-world" / "tests"
    task.mkdir(parents=True)
    (task / "run-uv-pytest.sh").write_text("#!/bin/bash\nuv run pytest\n")
    ca = tmp_path / "ca.pem"
    ca.write_text("PEM")
    assert terminalbench._trust_ca_in_containers(tmp_path, ca) == 1
    assert terminalbench._trust_ca_in_containers(tmp_path, ca) == 0
    body = (task / "run-uv-pytest.sh").read_text()
    assert body.startswith("#!/bin/bash\n" + terminalbench.CA_MARKER)
    assert body.count(terminalbench.CA_MARKER) == 1
    assert (task / ".openii-ca.pem").read_text() == "PEM"
