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


def _prof(style="qwen", level="off", gen_cap=4096, **kw):
    from openii.common import Profile, Reasoning
    return Profile("n", "n", "http://h/v1/chat/completions", "m", api_key="k",
                   reasoning=Reasoning(style=style, level=level, **kw), gen_cap=gen_cap)


def test_gen_kwargs_reasoning_off():
    from openii.tiers import LMSpec
    p = _prof()
    args = lm._gen_kwargs_args(p, LMSpec("aime24", 5, cap_gen=True))
    assert args == ["--gen_kwargs",
                    "chat_template_kwargs={'enable_thinking': False}",
                    "max_gen_toks=4096"]
    assert lm._gen_kwargs_args(p, LMSpec("humaneval", 5)) == [
        "--gen_kwargs", "chat_template_kwargs={'enable_thinking': False}"]
    assert lm._gen_kwargs_args(_prof(style="none", gen_cap=None), LMSpec("humaneval", 5)) == []


def test_gen_kwargs_reasoning_on_budget_and_stops():
    from openii.tiers import LMSpec
    p = _prof(level="on", gen_cap=None, max_tokens=8000)
    args = lm._gen_kwargs_args(p, LMSpec("humaneval", 5))
    # every task gets the reasoning budget, and stop sequences are dropped
    assert args == ["--gen_kwargs", "chat_template_kwargs={'enable_thinking': True}",
                    "max_gen_toks=8000", "until=[]"]
    capped = _prof(level="on", gen_cap=4096, max_tokens=8000)
    assert lm.max_gen_toks(capped, LMSpec("humaneval", 5)) == 4096
    assert "gen_cap=4096" in lm._budget_warning(capped)
    assert lm._budget_warning(p) is None


def test_gen_kwargs_openai_effort():
    from openii.tiers import LMSpec
    p = _prof(style="openai", level="high", gen_cap=None)
    assert "reasoning_effort='high'" in lm._gen_kwargs_args(p, LMSpec("x", 1))


def test_model_args_think_end_token_and_timeout():
    off = lm._model_args(_prof(think_end_token="</think>"))
    assert "think_end_token" not in off and "timeout=300" in off
    on = lm._model_args(_prof(level="on", think_end_token="</think>"))
    assert "think_end_token=</think>" in on and "timeout=900" in on


class _RC:
    def __init__(self, rc=0):
        self.returncode = rc


def test_lm_resume_skips_finished_tasks(tmp_path, monkeypatch):
    from openii.common import write_json
    from openii.tiers import LMSpec, Tier
    monkeypatch.setattr(lm, "ensure_bin", lambda p: None)
    ran = []

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        task = cmd[cmd.index("--tasks") + 1]
        ran.append(task)
        d = tmp_path / "lm" / task / "m"
        d.mkdir(parents=True)
        (d / "results_1.json").write_text(json.dumps({"results": {task: {"acc,none": 0.5}}}))
        return _RC()

    monkeypatch.setattr(lm, "sh", fake_sh)
    write_json(tmp_path / "lm.json", {"engine": "lm",
                                       "benchmarks": {"a": {"value": 0.9, "n": 1}}})
    lm.run(_prof(), Tier("t", lm=[LMSpec("a", 1), LMSpec("b", 1)]), tmp_path)
    assert ran == ["b"]
    got = json.loads((tmp_path / "lm.json").read_text())["benchmarks"]
    assert got["a"]["value"] == 0.9 and got["b"]["value"] == 0.5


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


def test_tau3_command_reasoning_only_for_agent(tmp_path):
    p = _prof(level="on")
    cmd = tau3._cmd(p, "retail", 2, tmp_path)
    arg = lambda flag: json.loads(cmd[cmd.index(flag) + 1])  # noqa: E731
    assert arg("--agent-llm-args") == {
        "temperature": 0.0, "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}
    off = {"temperature": 0.0, "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
    assert arg("--user-llm-args") == off
    assert arg("--communicate-judge") == {"model": "openai/m", "model_args": off}
    env = tau3._env(p)
    assert json.loads(env["TAU2_NL_JUDGE_ARGS"]) == off
    assert env["OPENAI_API_BASE"] == "http://h/v1"


def test_tau3_partial_failure_keeps_other_domains(tmp_path, monkeypatch):
    from openii.tiers import Tier
    monkeypatch.setattr(tau3, "ensure_bin", lambda p: None)

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        dom = cmd[cmd.index("--domain") + 1]
        if dom == "airline":
            return _RC(1)
        save = tmp_path / "tau3" / dom
        save.mkdir(parents=True)
        (save / "results.json").write_text(json.dumps({"simulations": [
            {"task_id": "1", "reward_info": {"reward": 1.0}}]}))
        return _RC()

    monkeypatch.setattr(tau3, "sh", fake_sh)
    tier = Tier("t", tau3={"airline": 1, "retail": 1})
    with pytest.raises(RuntimeError, match="airline"):
        tau3.run(_prof(), tier, tmp_path)
    d = json.loads((tmp_path / "tau3.json").read_text())["benchmarks"]["tau3"]
    assert d["value"] == 1.0 and d["detail"]["domains_missing"] == ["airline"]

    # resume: retail is kept, only airline re-runs
    calls = []
    monkeypatch.setattr(tau3, "sh", lambda cmd, *a, **k: calls.append(cmd) or fake_sh(cmd, None))
    with pytest.raises(RuntimeError):
        tau3.run(_prof(), tier, tmp_path)
    assert [c[c.index("--domain") + 1] for c in calls] == ["airline"]


def test_swe_helpers(tmp_path):
    import re

    from openii.runners import swebench as sw
    rx = sw._filter_regex(["a__b-1", "c__d-2"])
    assert re.match(rx, "a__b-1") and not re.match(rx, "a__b-10")
    (tmp_path / "preds.json").write_text(json.dumps({
        "a__b-1": {"instance_id": "a__b-1", "model_name_or_path": "openai/m",
                   "model_patch": "diff"},
        "c__d-2": {"instance_id": "c__d-2", "model_patch": None}}))
    rows = sw._load_preds(tmp_path, ["a__b-1", "c__d-2", "e__f-3"], "openai/m")
    assert [r["model_patch"] for r in rows] == ["diff", "", ""]
    cmd = sw._eval_cmd(tmp_path / "p.jsonl", ["a__b-1"], 2, tmp_path / "rep")
    # swebench 5.x has no "lite" alias: the dataset must be the full HF id
    assert cmd[2] == "SWE-bench/SWE-bench_Lite" and "lite" not in cmd
    assert cmd[cmd.index("--run-id") + 1] == sw.RUN_ID
    (tmp_path / "rep").mkdir()
    (tmp_path / "rep" / f"openai__m.{sw.RUN_ID}.json").write_text(json.dumps({
        "resolved_ids": ["a__b-1"], "infra_failure_ids": ["c__d-2"],
        "failure_reasons": {"c__d-2": "docker pull failed"}}))
    rep = sw._parse_report(tmp_path / "rep", "openai/m")
    assert rep["resolved_ids"] == ["a__b-1"] and rep["infra_failure_ids"] == ["c__d-2"]
    with pytest.raises(FileNotFoundError):
        sw._parse_report(tmp_path, "openai/m")
    import yaml
    cfg = yaml.safe_load(sw._mswea_config(_prof(level="on"), tmp_path).read_text())
    assert cfg["agent"] == {"step_limit": sw.STEP_LIMIT}
    assert cfg["environment"]["environment_class"] == "docker"
    assert cfg["model"]["model_kwargs"] == {
        "temperature": 0.0, "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}
    none = yaml.safe_load(sw._mswea_config(_prof(style="none"), tmp_path).read_text())
    assert "extra_body" not in none["model"]["model_kwargs"]


def test_swe_agent_only_is_unscored(tmp_path, monkeypatch):
    from openii.runners import swebench as sw
    from openii.tiers import Tier
    monkeypatch.setattr(sw, "ensure_bin", lambda p: None)
    monkeypatch.setattr(sw, "_bundled_config", lambda: tmp_path / "swebench.yaml")
    monkeypatch.setattr(sw, "_ids", lambda tier: ["a__b-1"])
    seen = {}

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        seen["cmd"] = cmd
        out = tmp_path / "swe" / "agent"
        (out / "preds.json").write_text(json.dumps({"a__b-1": {"model_patch": "d"}}))
        return _RC()

    monkeypatch.setattr(sw, "sh", fake_sh)
    sw.run(_prof(), Tier("t", swebench=1, swebench_eval=False), tmp_path)
    d = json.loads((tmp_path / "swe.json").read_text())
    assert d["benchmarks"] == {} and d["agent_only"]["n_empty_patches"] == 0
    assert seen["cmd"][1] == "swebench" and "--filter" in seen["cmd"]


def test_terminalbench_command_uses_wrapper(tmp_path, monkeypatch):
    from openii.tiers import Tier
    tb = terminalbench
    monkeypatch.setattr(tb, "ensure_bin", lambda p: None)
    monkeypatch.setattr(tb, "_ensure_dataset", lambda *a: tmp_path)
    seen = {}

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        seen.update(cmd=cmd, env=env)
        (tmp_path / "terminal_bench").mkdir(exist_ok=True)
        (tmp_path / "terminal_bench" / "results.json").write_text(json.dumps(
            {"results": [{"trial_name": "t1", "task_id": "hello-world", "is_resolved": True}]}))
        return _RC()

    monkeypatch.setattr(tb, "sh", fake_sh)
    tb.run(_prof(level="on"), Tier("t", terminal_bench=["hello-world"]), tmp_path)
    cmd = seen["cmd"]
    assert cmd[cmd.index("--agent-import-path") + 1] == "openii.tb_agent:OpenIITerminus2"
    assert "--agent" not in cmd
    assert json.loads(seen["env"]["OPENII_EXTRA_BODY"]) == {
        "chat_template_kwargs": {"enable_thinking": True}}
    assert str(tb.ROOT) in seen["env"]["PYTHONPATH"]


def test_parse_task_keeps_matching_stderr(tmp_path):
    out = _lm_results(tmp_path, {"mmlu_pro_law": {
        "exact_match,custom-extract": 0.4, "exact_match_stderr,custom-extract": 0.05,
        "sample_len": 100}})
    r = lm._parse_task(out, "mmlu_pro_law", "exact_match,custom-extract")
    assert (r["value"], r["stderr"], r["n"]) == (0.4, 0.05, 100)


def test_parse_task_stderr_na_and_percent_scale(tmp_path):
    out = _lm_results(tmp_path, {"longbench_hotpotqa": {
        "score,none": 45.0, "score_stderr,none": 3.0}})
    r = lm._parse_task(out, "longbench_hotpotqa", "score")
    assert r["value"] == 0.45 and r["stderr"] == pytest.approx(0.03)
    out2 = _lm_results(tmp_path / "x", {"t": {"acc,none": 0.5, "acc_stderr,none": "N/A"}})
    assert lm._parse_task(out2, "t", "acc")["stderr"] is None


def test_sample_health(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    rows = [
        {"resps": [["The answer is (B)"]], "filtered_resps": ["B"]},
        {"resps": [[lm.NULL_MARKER]], "filtered_resps": ["[invalid]"]},
        {"resps": [["   "]], "filtered_resps": [""]},
        {"resps": [["I think it is B"]], "filtered_resps": ["[invalid]"]},
        {"resps": [["def f(): pass"]], "filtered_resps": [["def f(): pass"]]},
    ]
    (d / "samples_t_2026.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert lm.sample_health(tmp_path) == {"n": 5, "null": 1, "empty": 1, "unparsed": 3}
    assert lm.sample_health(tmp_path / "none") is None


def test_sample_health_unicode_line_separators(tmp_path):
    """lm-eval writes U+2028 etc. raw inside JSON strings (GPQA has them);
    they must not split a sample line. A damaged line is skipped."""
    d = tmp_path / "m"
    d.mkdir()
    row = {"resps": [["A B\x0cC\x85D"]], "filtered_resps": ["A"],
           "doc": {"q": "x y"}}
    text = json.dumps(row, ensure_ascii=False) + "\n" + '{"resps": [["trunc\n'
    (d / "samples_t_2026.jsonl").write_text(text)
    assert lm.sample_health(tmp_path) == {"n": 1, "null": 0, "empty": 0, "unparsed": 0}


def test_lm_command_logs_samples_and_marks_null(tmp_path, monkeypatch):
    from openii.tiers import LMSpec, Tier
    monkeypatch.setattr(lm, "ensure_bin", lambda p: None)
    seen = {}

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        seen.update(cmd=cmd, env=env)
        return _RC(1)

    monkeypatch.setattr(lm, "sh", fake_sh)
    with pytest.raises(RuntimeError):
        lm.run(_prof(), Tier("t", lm=[LMSpec("a", 1)]), tmp_path)
    assert "--log_samples" in seen["cmd"]
    assert seen["env"]["LMEVAL_MODEL_NONE_ANSWER_PLACEHOLDER"] == lm.NULL_MARKER


def test_tau3_stderr():
    assert tau3._stderr([1.0]) is None
    assert tau3._stderr([0.0, 1.0, 0.0, 1.0]) == pytest.approx(0.2887, abs=1e-4)


def test_lm_sandbox_wrapper(tmp_path, monkeypatch):
    env = {"OPENII_SANDBOX_UID": "65534", "OPENII_SANDBOX_GID": "65534",
           "OPENII_SANDBOX_HOME": "/cache/sandbox", "DOCKER_HOST": "tcp://dind:2376",
           "DOCKER_CERT_PATH": "/root/.docker-tls", "OPENAI_API_KEY": "k"}
    chowned = []
    monkeypatch.setattr(lm.os, "geteuid", lambda: 0)
    monkeypatch.setattr(lm.os, "chown", lambda p, u, g: chowned.append((str(p), u, g)))
    cmd, e = lm._sandboxed(["lm-eval", "run"], env, tmp_path / "lm" / "t")
    assert cmd[:6] == ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
                       "--no-new-privs", "--"] and cmd[6:] == ["lm-eval", "run"]
    assert not any(k.startswith("DOCKER_") for k in e)
    assert e["HOME"] == "/cache/sandbox" and e["HF_HOME"] == "/cache/sandbox/huggingface"
    assert e["OPENAI_API_KEY"] == "k"  # still needed to call the model
    assert (str(tmp_path / "lm" / "t"), 65534, 65534) in chowned
    # outside the container (no sandbox vars): unchanged
    assert lm._sandboxed(["x"], {"A": "1"}, tmp_path) == (["x"], {"A": "1"})


def test_swe_dataset_consistent():
    """Agent, eval and the provisioned instance list use one dataset."""
    from openii import provision
    from openii.runners import swebench as sw
    assert sw.SUBSET == sw.DATASET == provision.DATASET == "SWE-bench/SWE-bench_Lite"
