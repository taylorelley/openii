"""CLI, profiles and tiers."""

import os
import time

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
