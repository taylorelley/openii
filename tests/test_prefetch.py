"""bin/prefetch and --offline."""

import json

from openii import cli, common, prefetch
from openii.tiers import LMSpec, Tier


class _RC:
    def __init__(self, rc=0):
        self.returncode = rc


def test_prefetch_runs_each_engine_and_records_revisions(tmp_path, monkeypatch):
    monkeypatch.setattr(prefetch, "LOG_DIR", tmp_path)
    monkeypatch.setattr(prefetch, "PREFETCH_FILE", tmp_path / "prefetch.json")
    from openii.runners import swebench, terminalbench
    monkeypatch.setattr(swebench, "_ids", lambda tier: ["a__b-1"])
    monkeypatch.setattr(terminalbench, "_ensure_dataset", lambda *a: calls.append(["tb"]))
    calls = []

    def fake_sh(cmd, cwd, env=None, log=None, timeout=None):
        calls.append(cmd)
        if "openii._prefetch_lm" in cmd:
            log.write_text('OPENII_REVISIONS {"aime24": {"dataset": "x/aime", '
                           '"config": null, "revision": "abc"}}\n')
            assert env["PYTHONPATH"] == str(common.ROOT)
        elif cmd[1] == "-c":
            log.write_text('OPENII_REVISIONS {"swebench": {"dataset": "p/lite", '
                           '"config": null, "revision": "def"}}\n')
        return _RC()

    monkeypatch.setattr(prefetch, "sh", fake_sh)
    tier = Tier("t", lm=[LMSpec("aime24", 5), LMSpec("abstention", 48)], swebench=1,
                terminal_bench=["hello-world"])
    res = prefetch.prefetch(tier, None, ["lm", "swe", "terminal"], swe_images=True)
    assert res["failures"] == []
    assert calls[0][-2:] == ["aime24", "abstention"]
    assert ["docker", "pull", "-q",
            "docker.io/swebench/sweb.eval.x86_64.a_1776_b-1:latest"] in calls
    assert ["tb"] in calls
    saved = json.loads((tmp_path / "prefetch.json").read_text())["datasets"]
    assert saved["aime24"]["revision"] == "abc" and saved["swebench"]["revision"] == "def"
    assert prefetch.recorded_revisions() == saved


def test_prefetch_reports_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(prefetch, "LOG_DIR", tmp_path)
    monkeypatch.setattr(prefetch, "PREFETCH_FILE", tmp_path / "prefetch.json")
    monkeypatch.setattr(prefetch, "sh", lambda *a, **k: _RC(1))
    res = prefetch.prefetch(Tier("t", lm=[LMSpec("x", 1)]), None, ["lm"], False)
    assert res["failures"] and res["failures"][0].startswith("lm")


def test_offline_env(monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    p = common.Profile.load("example")
    assert "HF_HUB_OFFLINE" not in p.env()
    p.offline = True
    env = p.env()
    assert env["HF_HUB_OFFLINE"] == env["HF_DATASETS_OFFLINE"] == env["HF_EVALUATE_OFFLINE"] == "1"


def test_run_records_offline_and_revisions(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    monkeypatch.setattr(cli, "run_dir_for", lambda p, t, r: tmp_path)
    monkeypatch.setattr(cli, "recorded_revisions", lambda: {"aime24": {"revision": "abc"}})
    seen = []

    class Fake:
        def run(self, prof, tier, out):
            seen.append(prof.offline)

    monkeypatch.setattr(cli, "RUNNERS", {n: Fake() for n in cli.ENGINES})
    assert cli.main(["run", "--profile", "example", "--tier", "smoke", "--only", "lm",
                     "--offline", "--no-meter"]) == 0
    cfg = common.read_json(tmp_path / "run_config.json")
    assert cfg["offline"] is True and cfg["datasets"]["aime24"]["revision"] == "abc"
    assert seen == [True]


# --- saved Hugging Face token (bin/setup.sh) --------------------------------

def test_saved_hf_token_fills_hf_token(tmp_path, monkeypatch):
    from openii.common import with_saved_hf_token
    tok = tmp_path / "token"
    tok.write_text("hf_saved\n")
    monkeypatch.setenv("HF_TOKEN_PATH", str(tok))
    assert with_saved_hf_token({})["HF_TOKEN"] == "hf_saved"


def test_exported_hf_token_wins_over_saved(tmp_path, monkeypatch):
    from openii.common import with_saved_hf_token
    tok = tmp_path / "token"
    tok.write_text("hf_saved")
    monkeypatch.setenv("HF_TOKEN_PATH", str(tok))
    assert with_saved_hf_token({"HF_TOKEN": "hf_env"})["HF_TOKEN"] == "hf_env"


def test_no_saved_hf_token_leaves_env_alone(tmp_path, monkeypatch):
    from openii.common import with_saved_hf_token
    monkeypatch.setenv("HF_TOKEN_PATH", str(tmp_path / "missing"))
    assert "HF_TOKEN" not in with_saved_hf_token({})


def test_saved_hf_token_path_matches_hub(tmp_path, monkeypatch):
    """HF_HOME defaults to $XDG_CACHE_HOME/huggingface, as in huggingface_hub."""
    from openii.common import saved_hf_token
    monkeypatch.delenv("HF_TOKEN_PATH", raising=False)
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    (tmp_path / "huggingface").mkdir()
    (tmp_path / "huggingface" / "token").write_text("hf_xdg")
    assert saved_hf_token() == "hf_xdg"


def test_saved_hf_token_expands_user(tmp_path, monkeypatch):
    from openii.common import saved_hf_token
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "tok").write_text("hf_home")
    monkeypatch.setenv("HF_TOKEN_PATH", "~/tok")
    assert saved_hf_token() == "hf_home"
