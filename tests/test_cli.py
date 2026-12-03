"""CLI, profiles and tiers."""

import os
import time
from pathlib import Path

import pytest

from openii import cli, common
from openii.common import ConfigError, Profile
from openii.tiers import TIERS


def test_profiles_load(monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    p = Profile.load("example")
    assert p.base_root == "http://10.0.0.5:8000/v1"
    assert p.litellm_model == "openai/my-model"


def test_profile_missing_key(monkeypatch):
    monkeypatch.delenv("MY_MODEL_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="api key empty"):
        Profile.load("example")


def test_adhoc_requires_full_url(monkeypatch):
    monkeypatch.setenv("K", "x")
    with pytest.raises(ConfigError, match="FULL chat-completions"):
        Profile.adhoc("m", "http://h:8000/v1", "m", "K")
    assert Profile.adhoc("m", "http://h:8000/v1/chat/completions/", "m", "K").base_root == "http://h:8000/v1"


def test_adhoc_rejects_url_as_model():
    with pytest.raises(ConfigError, match="not a URL"):
        Profile.adhoc("m", "http://h:8000/v1/chat/completions", "http://h:8000/", None)
    # ids with slashes or colons are fine (HF-style and tagged names)
    Profile.adhoc("m", "http://h:8000/v1/chat/completions", "Qwen/Qwen3-32B:q4", None)


def test_adhoc_key_is_optional(monkeypatch):
    """No --api-key-env: an unprotected endpoint gets a placeholder key."""
    url = "http://h:8000/v1/chat/completions"
    p = Profile.adhoc("m", url, "m", None)
    assert p.api_key == "" and p.env()["OPENAI_API_KEY"] == "EMPTY"
    monkeypatch.delenv("OPENII_TEST_UNSET_KEY", raising=False)
    with pytest.raises(ConfigError, match="OPENII_TEST_UNSET_KEY"):
        Profile.adhoc("m", url, "m", "OPENII_TEST_UNSET_KEY")


def test_bad_tier_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["run", "--tier", "huge", "--profile", "example"])
    assert e.value.code == 2


def test_latest_run_dir_is_newest_not_alphabetical(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "RESULTS_DIR", tmp_path)
    newer = tmp_path / "aaa" / "smoke" / "20261201-000000"
    older = tmp_path / "zzz" / "smoke" / "20261130-000000"
    for d in (older, newer):
        d.mkdir(parents=True)
    now = time.time()
    os.utime(older, (now - 100, now - 100))
    os.utime(newer, (now, now))
    assert cli.latest_run_dir() == newer


def test_report_cmd_on_empty_run(tmp_path, capsys):
    rd = tmp_path / "p" / "smoke" / "x"
    rd.mkdir(parents=True)
    assert cli.main(["report", str(rd)]) == 0
    assert (rd / "report.md").exists() and (rd / "index.json").exists()


def test_tiers_are_well_formed():
    for t in TIERS.values():
        tasks = [s.task for s in t.lm]
        assert len(tasks) == len(set(tasks)), t.name
    std = TIERS["standard"]
    assert std.swebench == 100 and std.swe_ids_key() == "standard"


def test_swe_id_list_covers_full_tier():
    ids = common.read_json(common.TASKS_DIR / "swe_ids_lite.json")
    assert len(ids) == 300 and ids == sorted(ids) and len(set(ids)) == 300
    assert TIERS["full"].swebench <= len(ids)


# --- reasoning ----------------------------------------------------------

def _write_profile(monkeypatch, tmp_path, body: str):
    monkeypatch.setattr(common, "PROFILES_DIR", tmp_path)
    monkeypatch.setenv("K", "x")
    (tmp_path / "p.yaml").write_text(
        "name: p\nbase_url: http://h/v1/chat/completions\nmodel: qwen-x\n"
        "api_key_env: K\n" + body)
    return Profile.load("p")


def test_example_profile_reasoning(monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    p = Profile.load("example")
    # YAML reads bare `off` as False; it must come back as the level name
    assert p.reasoning.level == "off" and p.reasoning.style == "qwen"
    assert p.reasoning.extra() == {"chat_template_kwargs": {"enable_thinking": False}}


def test_reasoning_styles(monkeypatch, tmp_path):
    p = _write_profile(monkeypatch, tmp_path, "reasoning: {style: openai}\n")
    assert p.reasoning.level == "medium"
    assert p.reasoning.extra() == {"reasoning_effort": "medium"}
    assert p.reasoning.aux_extra() == {}  # openai style has no "off"
    p.with_reasoning("high")
    assert p.reasoning.extra() == {"reasoning_effort": "high"}
    with pytest.raises(ConfigError, match="no level 'off'"):
        p.with_reasoning("off")


def test_qwen_style_has_no_effort_levels(monkeypatch, tmp_path):
    p = _write_profile(monkeypatch, tmp_path, "reasoning: {style: qwen, default: on}\n")
    assert p.reasoning.on and p.reasoning.aux_extra() == {
        "chat_template_kwargs": {"enable_thinking": False}}
    with pytest.raises(ConfigError, match="supported: \\['off', 'on'\\]"):
        p.with_reasoning("high")


def test_custom_style_and_bool_keys(monkeypatch, tmp_path):
    p = _write_profile(monkeypatch, tmp_path, (
        "reasoning:\n  style: custom\n  default: on\n  levels:\n"
        "    off: {think: false}\n    on: {think: true}\n    high: {think: true, budget: 9}\n"))
    assert p.reasoning.extra() == {"think": True}
    assert p.with_reasoning("high").reasoning.extra() == {"think": True, "budget": 9}
    assert p.reasoning.aux_extra() == {"think": False}


def test_legacy_thinking_disable(monkeypatch, tmp_path):
    p = _write_profile(monkeypatch, tmp_path,
                       "thinking_disable:\n  chat_template_kwargs: {enable_thinking: false}\n")
    assert p.reasoning.style == "custom" and p.reasoning.level == "off"
    assert p.reasoning.extra() == {"chat_template_kwargs": {"enable_thinking": False}}
    with pytest.raises(ConfigError):
        p.with_reasoning("on")


def test_bad_style_rejected(monkeypatch, tmp_path):
    with pytest.raises(ConfigError, match="reasoning.style"):
        _write_profile(monkeypatch, tmp_path, "reasoning: {style: magic}\n")


def test_adhoc_reasoning_defaults(monkeypatch):
    monkeypatch.setenv("K", "x")
    url = "http://h/v1/chat/completions"
    assert Profile.adhoc("Qwen 3/27b", url, "Qwen3-27B", "K").reasoning.style == "qwen"
    p = Profile.adhoc("Qwen 3/27b", url, "gpt-oss", "K")
    assert p.reasoning.style == "none" and p.name == "Qwen-3-27b"
    assert Profile.adhoc("x", url, "gpt-oss", "K", "openai").reasoning.level == "medium"


def test_run_dir_name_includes_reasoning(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "RESULTS_DIR", tmp_path)
    d = common.run_dir_for("p", "smoke", "high", timestamp="20261201-000000")
    assert d == tmp_path / "p" / "smoke" / "20261201-000000_reasoning-high"


# --- run / resume (engines mocked) ----------------------------------------

def _fake_engines(monkeypatch, calls):
    class Fake:
        def __init__(self, name):
            self.name = name

        def run(self, prof, tier, out):
            calls.append((self.name, prof.reasoning.level, out))

    monkeypatch.setattr(cli, "RUNNERS", {n: Fake(n) for n in cli.ENGINES})


def test_run_and_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    monkeypatch.setattr(cli, "run_dir_for",
                        lambda p, t, r: (tmp_path / f"{p}-{t}-{r}").resolve())
    (tmp_path / "example-smoke-on").mkdir()
    calls = []
    _fake_engines(monkeypatch, calls)
    assert cli.main(["run", "--profile", "example", "--tier", "smoke",
                     "--only", "lm", "--reasoning", "on"]) == 0
    out = tmp_path / "example-smoke-on"
    cfg = common.read_json(out / "run_config.json")
    assert cfg["reasoning"] == "on (qwen)" and cfg["engines"] == ["lm"]
    assert calls == [("lm", "on", out)]

    # resume into the same dir with another engine: engines are merged
    calls.clear()
    assert cli.main(["run", "--profile", "example", "--tier", "smoke", "--only", "tau3",
                     "--reasoning", "on", "--run-dir", str(out)]) == 0
    assert calls == [("tau3", "on", out)]
    assert common.read_json(out / "run_config.json")["engines"] == ["lm", "tau3"]

    # a different reasoning level must not be mixed into the same run
    assert cli.main(["run", "--profile", "example", "--tier", "smoke",
                     "--run-dir", str(out)]) == 2


def test_run_dir_must_be_a_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    assert cli.main(["run", "--profile", "example", "--tier", "smoke",
                     "--run-dir", str(tmp_path)]) == 2


def test_reasoning_level_unsupported_by_style_is_usage_error(monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    assert cli.main(["run", "--profile", "example", "--reasoning", "high"]) == 2


def test_container_ca_bundle_overrides_profile_path(monkeypatch, tmp_path):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    monkeypatch.setenv("OPENII_CA_BUNDLE", "/tmp/openii-ca.pem")
    assert Profile.load("example").ca_bundle == "/tmp/openii-ca.pem"
    monkeypatch.setenv("K", "x")
    p = Profile.adhoc("m", "http://h/v1/chat/completions", "m", "K", ca_bundle="/host/ca.crt")
    assert p.ca_bundle == "/tmp/openii-ca.pem"


def test_bin_run_passes_run_subcommand():
    # `bin/run --profile x` must reach `openii.cli run --profile x`
    text = (common.ROOT / "bin" / "run").read_text()
    assert 'openii.cli run "$@"' in text


def test_merged_ca_bundle_keeps_current_trust_store(tmp_path, monkeypatch):
    base = tmp_path / "trust.pem"
    base.write_text("BASE-AND-DIND-CA\n")
    custom = tmp_path / "corp.crt"
    custom.write_text("CORP-CA\n")
    monkeypatch.setenv("SSL_CERT_FILE", str(base))
    monkeypatch.setattr(common, "ROOT", tmp_path)
    merged = Path(common._merged_ca_bundle(str(custom))).read_text()
    assert merged == "BASE-AND-DIND-CA\nCORP-CA\n"


def test_ci_and_compose_yaml_parse():
    """A YAML syntax error in a workflow silently disables CI (0 jobs run)."""
    import yaml
    files = sorted((common.ROOT / ".github" / "workflows").glob("*.yml"))
    files.append(common.ROOT / "docker-compose.yml")
    assert len(files) >= 2
    for f in files:
        d = yaml.safe_load(f.read_text())
        assert isinstance(d, dict), f
    wf = yaml.safe_load((common.ROOT / ".github/workflows/tests.yml").read_text())
    assert set(wf["jobs"]) >= {"test", "docker-config"}


# --- timeouts -----------------------------------------------------------------

def test_sh_timeout_kills_whole_process_tree(tmp_path):
    import time as _t
    pidfile = tmp_path / "child.pid"
    t0 = _t.monotonic()
    r = common.sh(["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"],
                  cwd=tmp_path, log=tmp_path / "x.log", timeout=1)
    assert r.returncode == common.TIMEOUT_RC
    assert _t.monotonic() - t0 < 20
    child = int(pidfile.read_text())
    _t.sleep(0.2)
    # the grandchild is dead too (gone, or a zombie where PID 1 does not reap)
    try:
        state = Path(f"/proc/{child}/stat").read_text().split()[2]
    except FileNotFoundError:
        state = "gone"
    assert state in ("gone", "Z")
    assert "TIMEOUT after 1s" in (tmp_path / "x.log").read_text()
    assert common.timeout_msg(r, 7200) == "timed out after 2.0 h"


def test_sh_normal_exit_code(tmp_path):
    assert common.sh(["sh", "-c", "exit 3"], cwd=tmp_path).returncode == 3


def test_profile_timeouts(monkeypatch, tmp_path):
    p = _write_profile(monkeypatch, tmp_path,
                       "reasoning: {style: qwen}\ntimeouts: {lm_task: 60}\n")
    assert p.timeout("lm_task") == 60
    assert p.timeout("terminal") == common.DEFAULT_TIMEOUTS["terminal"]
    p.with_reasoning("on")
    assert p.timeout("terminal") == 2 * common.DEFAULT_TIMEOUTS["terminal"]
    p.timeout_scale = 1.5
    assert p.timeout("lm_task") == 90
    with pytest.raises(ConfigError, match="unknown timeouts"):
        _write_profile(monkeypatch, tmp_path, "timeouts: {lm: 60}\n")


def test_run_routes_engines_through_meter(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    monkeypatch.setattr(cli, "run_dir_for", lambda p, t, r: tmp_path / f"run-{len(list(tmp_path.iterdir()))}")
    urls = []

    class Fake:
        def run(self, prof, tier, out):
            urls.append(prof.base_url)

    monkeypatch.setattr(cli, "RUNNERS", {n: Fake() for n in cli.ENGINES})
    for d in ("run-0", "run-1"):
        (tmp_path / d).mkdir(exist_ok=True)
    assert cli.main(["run", "--profile", "example", "--tier", "smoke", "--only", "lm,tau3"]) == 0
    assert urls[0].startswith("http://127.0.0.1:") and urls[0].endswith("/lm/v1/chat/completions")
    assert urls[1].endswith("/tau3/v1/chat/completions")
    run = next(p for p in tmp_path.iterdir() if (p / "usage.json").exists())
    assert set(common.read_json(run / "usage.json")["engines"]) == {"lm", "tau3"}  # wall time
    urls.clear()
    assert cli.main(["run", "--profile", "example", "--tier", "smoke", "--only", "lm",
                     "--no-meter"]) == 0
    assert urls == ["http://10.0.0.5:8000/v1/chat/completions"]
