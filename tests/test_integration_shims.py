"""bin/patch_tau2.py and openii/tb_agent.py, against stand-ins for upstream."""

import importlib
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

UPSTREAM_SNIPPET = '''import json

from tau2.config import DEFAULT_LLM_NL_ASSERTIONS, DEFAULT_LLM_NL_ASSERTIONS_ARGS


def judge():
    return generate(
            model=DEFAULT_LLM_NL_ASSERTIONS,
            messages=messages,
            call_name="nl_assertions_eval",
            **DEFAULT_LLM_NL_ASSERTIONS_ARGS,
        )
'''


def _load_patch():
    spec = importlib.util.spec_from_file_location("patch_tau2", ROOT / "bin" / "patch_tau2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_patch_tau2_applies_once(tmp_path):
    mod = _load_patch()
    text, done = mod.patch(UPSTREAM_SNIPPET)
    assert len(done) == 2
    assert 'os.environ.get("TAU2_NL_JUDGE_MODEL"' in text
    assert 'json.loads(os.environ["TAU2_NL_JUDGE_ARGS"])' in text
    assert text.startswith("import os\nimport json\n")
    compile(text, "x", "exec")
    again, done2 = mod.patch(text)
    assert again == text and done2 == []


def test_patch_tau2_upgrades_old_single_patch():
    mod = _load_patch()
    old = UPSTREAM_SNIPPET.replace(
        "model=DEFAULT_LLM_NL_ASSERTIONS,",
        'model=os.environ.get("TAU2_NL_JUDGE_MODEL", DEFAULT_LLM_NL_ASSERTIONS),')
    _, done = mod.patch(old)
    assert done == ["**DEFAULT_LLM_NL_ASSERTIONS_ARGS,"]


def test_patch_tau2_fails_loudly_on_upstream_change():
    with pytest.raises(SystemExit, match="upstream changed"):
        _load_patch().patch("import json\n")


def test_tb_agent_injects_extra_body(monkeypatch):
    class FakeLLM:
        def call(self, prompt, **kwargs):
            return kwargs

    class Terminus2:
        def __init__(self, *a, **k):
            self._llm = FakeLLM()

    for name in ("terminal_bench", "terminal_bench.agents",
                 "terminal_bench.agents.terminus_2"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    leaf = types.ModuleType("terminal_bench.agents.terminus_2.terminus_2")
    leaf.Terminus2 = Terminus2
    monkeypatch.setitem(sys.modules, leaf.__name__, leaf)
    monkeypatch.delitem(sys.modules, "openii.tb_agent", raising=False)
    tb_agent = importlib.import_module("openii.tb_agent")

    monkeypatch.setenv("OPENII_EXTRA_BODY", '{"reasoning_effort": "high"}')
    assert tb_agent.OpenIITerminus2()._llm.call("p") == {
        "extra_body": {"reasoning_effort": "high"}}
    monkeypatch.setenv("OPENII_EXTRA_BODY", "{}")
    assert tb_agent.OpenIITerminus2()._llm.call("p") == {}
