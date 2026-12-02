"""End-to-end engine runs against a fake model server (no network needed).

Skipped unless the engines are installed (bin/setup.sh, or inside the
OpenII image: `bin/openii-docker selftest`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from openii.common import ROOT, Profile, Reasoning
from openii.meter import Meter
from openii.tiers import LMSpec, Tier

from .fake_llm import FakeLLM

LM_EVAL = ROOT / "vendor" / "lm-evaluation-harness" / ".venv" / "bin" / "lm-eval"
TAU2 = ROOT / "vendor" / "tau2-bench" / ".venv" / "bin" / "tau2"
needs_lm = pytest.mark.skipif(not LM_EVAL.exists(), reason="lm-eval not installed")
needs_tau2 = pytest.mark.skipif(not TAU2.exists(), reason="tau2 not installed")


@pytest.fixture
def fake():
    f = FakeLLM()
    yield f
    f.stop()


def _profile(url: str, level: str = "off") -> Profile:
    return Profile("fake", "fake", url, "fake-qwen", api_key="x",
                   reasoning=Reasoning(style="qwen", level=level))


@pytest.fixture
def outdir():
    """Like tmp_path, but traversable (0755): inside the container lm-eval
    runs as an unprivileged user, and pytest's own temp dirs are 0700 root."""
    import shutil
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="openii-it-"))
    d.chmod(0o755)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@needs_lm
@pytest.mark.parametrize("level", ["off", "on"])
def test_lm_engine_end_to_end_through_meter(fake, outdir, level):
    tmp_path = outdir
    from openii.runners import lm

    meter = Meter(fake.url.removesuffix("/chat/completions")).start()
    try:
        prof = _profile(meter.url("lm"), level)
        lm.run(prof, Tier("t", lm=[LMSpec("abstention", 48, metric="acc")]), tmp_path)
    finally:
        meter.stop()
    res = json.loads((tmp_path / "lm.json").read_text())["benchmarks"]["abstention"]
    # 24 made-up questions answered "unknown" + the 4 facts the fake knows
    assert res["n"] == 48 and res["value"] == pytest.approx(28 / 48)
    assert res["stderr"] and res["health"] == {"n": 48, "null": 0, "empty": 0, "unparsed": 0}
    req = fake.requests[0]
    assert req["chat_template_kwargs"] == {"enable_thinking": level == "on"}
    assert req["max_tokens"] == (16384 if level == "on" else 128)
    usage = meter.summary()["lm"]
    assert usage["requests"] == 48 and usage["input_tokens"] == 48 * 7
    if os.environ.get("OPENII_SANDBOX_UID"):  # in the container: ran unprivileged
        results = next((tmp_path / "lm" / "abstention").glob("**/results_*.json"))
        assert results.stat().st_uid == int(os.environ["OPENII_SANDBOX_UID"])


@needs_tau2
def test_tau2_retail_simulation_end_to_end(fake, tmp_path):
    from openii.runners import tau3

    tau3.run(_profile(fake.url), Tier("t", tau3={"retail": 1}), tmp_path)
    d = json.loads((tmp_path / "tau3.json").read_text())["benchmarks"]["tau3"]
    task = d["detail"]["by_domain"]["retail"]["per_task"][0]
    assert d["n"] == 1 and task["reward_missing"] is False
    assert task["termination"] == "user_stop"
    assert any(not r.get("tools") for r in fake.requests)  # user simulator was called


def test_fake_llm_answers():
    assert FakeLLM.content_for({"messages": [{"role": "user", "content": "gold?"}]}) == "Au"
    assert FakeLLM.content_for({"messages": [{"role": "user", "content": "x"}],
                                "tools": [{}]}).startswith("I'm sorry")
    assert Path(__file__).parent.joinpath("fake_llm.py").exists()
