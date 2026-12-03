"""Web UI: run discovery and scoring, status/progress, compare, job queue,
HTTP API and its access controls (no browser, no Node)."""

from __future__ import annotations

import json
import os
import stat
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from openii import cli
from openii.common import read_json, write_json
from openii.webui import data, jobs, server

BENCH = ("aime24", "gpqa_diamond_cot_n_shot", "bbh_fewshot", "humaneval_plus",
         "leaderboard_instruction_following")


def _run(root: Path, profile="m", tier="smoke", ts="20261201-000000", level="off",
         acc=0.6, n=200, engines=("lm", "swe"), status: dict | None = None) -> Path:
    d = root / profile / tier / f"{ts}_reasoning-{level}"
    write_json(d / "run_config.json", {"profile": profile, "label": profile.upper(),
                                       "model": profile, "tier": tier,
                                       "reasoning": f"{level} (qwen)",
                                       "engines": list(engines)})
    write_json(d / "lm.json", {"engine": "lm", "benchmarks": {
        b: {"value": acc, "n": n} for b in BENCH}})
    write_json(d / "swe.json", {"engine": "swe", "benchmarks": {
        "swebench": {"value": acc / 2, "n": 100}}})
    write_json(d / "usage.json", {"engines": {
        "lm": {"requests": 10, "errors": 1, "input_tokens": 1000, "output_tokens": 500,
               "reasoning_tokens": 0, "latency_p50_s": 2.0, "latency_p95_s": 5.0, "latency_total_s": 30.0,
               "wall_seconds": 60.0},
        "swe": {"requests": 30, "errors": 0, "input_tokens": 3000, "output_tokens": 1500,
                "reasoning_tokens": 0, "latency_p50_s": 4.0, "latency_p95_s": 9.0, "latency_total_s": 90.0,
                "wall_seconds": 120.0}}})
    if status is not None:
        write_json(d / "status.json", status)
    return d


# --- data ---------------------------------------------------------------------

def test_list_runs_scores_and_summarises(tmp_path):
    _run(tmp_path, "a", ts="20261130-000000", acc=0.5)
    _run(tmp_path, "b", ts="20261201-000000", acc=0.8)
    (tmp_path / ".webui" / "jobs" / "x").mkdir(parents=True)  # not a run
    (tmp_path / "junk" / "smoke" / "nope").mkdir(parents=True)  # no run_config.json
    runs = data.list_runs(tmp_path, data.ScoreCache())
    assert [r["id"] for r in runs] == ["b/smoke/20261201-000000_reasoning-off",
                                       "a/smoke/20261130-000000_reasoning-off"]
    b = runs[0]
    assert b["label"] == "B" and b["reasoning_level"] == "off"
    assert b["intelligence_index"] > runs[1]["intelligence_index"]
    assert b["intelligence_index_ci"][0] <= b["intelligence_index"] <= b["intelligence_index_ci"][1]
    assert b["benchmarks"]["swebench"]["accuracy"] == 0.4
    u = b["usage"]
    assert u["requests"] == 40 and u["errors"] == 1 and u["output_tokens"] == 2000
    assert u["latency_mean_s"] == pytest.approx(3.0) and u["latency_p50_s"] == pytest.approx(3.5)
    assert u["wall_seconds"] == 180.0
    assert b["status"]["state"] == "incomplete"  # no status.json, no index.json


def test_score_cache_invalidates_on_change(tmp_path):
    d = _run(tmp_path)
    cache = data.ScoreCache()
    first = cache.compute(d)
    assert cache.compute(d) is first
    time.sleep(0.01)
    write_json(d / "lm.json", {"engine": "lm", "benchmarks": {"aime24": {"value": 0.1, "n": 5}}})
    assert cache.compute(d) is not first
    assert set(cache.compute(d)["benchmarks"]) == {"aime24", "swebench"}


def test_resolve_run_refuses_escapes(tmp_path):
    d = _run(tmp_path)
    rid = data.run_id(tmp_path, d)
    assert data.resolve_run(tmp_path, rid) == d.resolve()
    for bad in ("", "../x", "m/smoke", f"{rid}/..", "/etc/passwd", "m/smoke/../../../etc",
                "m/smoke/nope"):
        with pytest.raises(data.NotFound):
            data.resolve_run(tmp_path, bad)


def test_logs_are_confined_to_the_run(tmp_path):
    d = _run(tmp_path)
    (d / "lm").mkdir()
    (d / "lm" / "aime24.log").write_text("x" * 10 + "tail")
    assert [x["path"] for x in data.list_logs(d)] == ["lm/aime24.log"]
    full = data.read_log(d, "lm/aime24.log")
    assert full["text"].endswith("tail") and full["offset"] == 14
    assert data.read_log(d, "lm/aime24.log", offset=10)["text"] == "tail"
    assert data.read_log(d, "lm/aime24.log", max_bytes=4)["truncated"]
    for bad in ("run_config.json", "../../../../etc/hosts", "lm/missing.log"):
        with pytest.raises(data.NotFound):
            data.read_log(d, bad)


def test_status_running_stale_and_progress(tmp_path):
    now = datetime.now(timezone.utc)
    st = {"state": "running", "engine": "lm", "engines_done": [], "engines_failed": {},
          "updated_utc": now.isoformat(timespec="seconds"),
          "usage": {"lm": {"requests": 3}}}
    d = _run(tmp_path, engines=("lm", "tau3"), status=st)
    (d / "lm").mkdir()
    (d / "lm" / "bbh_fewshot.log").write_text("...")
    cfg = read_json(d / "run_config.json")
    s = data.run_status(d, cfg)
    assert s["state"] == "running"
    # smoke tier: 5 of its lm tasks are in lm.json; tau3 has one domain
    from openii.tiers import TIERS
    assert s["progress"]["lm"] == {"done": 5, "total": len(TIERS["smoke"].lm),
                                   "failed": False, "finished": False}
    assert s["progress"]["tau3"]["done"] == 0
    assert s["current"]["step"]["name"] == "bbh_fewshot"
    assert s["live_usage"] == {"lm": {"requests": 3}}

    st["updated_utc"] = (now - timedelta(seconds=data.STALE_SECONDS + 5)).isoformat()
    write_json(d / "status.json", st)
    assert data.run_status(d, cfg)["state"] == "stale"

    write_json(d / "status.json", st | {"state": "done", "engines_done": ["lm", "tau3"]})
    s = data.run_status(d, cfg)
    assert s["state"] == "done" and s["fraction"] == 1.0 and s["live_usage"] is None


def test_compare_runs_baseline_diffs(tmp_path):
    a = _run(tmp_path, "a", acc=0.5, n=2000)
    b = _run(tmp_path, "b", acc=0.7, n=2000, level="on")
    c = _run(tmp_path, "c", acc=0.505, n=2000)
    res = data.compare_runs(tmp_path, [a, b, c], data.ScoreCache())
    assert [r["id"].split("/")[0] for r in res["runs"]] == ["a", "b", "c"]
    aime = next(r for r in res["benchmarks"] if r["key"] == "aime24")
    assert aime["cells"][0]["diff"] == 0
    assert aime["cells"][1]["significant"] is True and aime["cells"][1]["diff"] == pytest.approx(0.2)
    assert aime["cells"][2]["significant"] is False
    ii = res["indexes"][0]
    assert ii["key"] == "intelligence_index" and ii["cells"][1]["diff"] > 0
    assert any("reasoning" in w for w in res["warnings"])
    with pytest.raises(ValueError):
        data.compare_runs(tmp_path, [a], data.ScoreCache())


def test_rescore_writes_report(tmp_path):
    d = _run(tmp_path)
    s = data.rescore(tmp_path, d, data.ScoreCache())
    assert (d / "report.md").exists() and (d / "index.json").exists()
    assert s["report_md"].startswith("# Evaluation report: M")
    assert data.run_status(d, read_json(d / "run_config.json"))["state"] == "done"


def test_dumps_drops_nan():
    assert json.loads(data.dumps({"a": float("nan"), "b": [float("inf"), 1.0]})) == \
        {"a": None, "b": [None, 1.0]}


# --- CLI status.json ------------------------------------------------------------

def test_cli_run_writes_status(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    out = tmp_path / "run"
    monkeypatch.setattr(cli, "run_dir_for", lambda p, t, r: out)
    seen = []

    class Ok:
        def run(self, prof, tier, o):
            seen.append(read_json(o / "status.json"))

    class Boom:
        def run(self, prof, tier, o):
            raise RuntimeError("no docker")

    monkeypatch.setattr(cli, "RUNNERS", {"lm": Ok(), "swe": Boom(), "tau3": Ok(),
                                         "terminal": Ok()})
    assert cli.main(["run", "--profile", "example", "--tier", "smoke", "--only", "lm,swe",
                     "--no-meter"]) == 1
    assert seen[0]["state"] == "running" and seen[0]["engine"] == "lm"
    st = read_json(out / "status.json")
    assert st["state"] == "done_with_errors" and st["engine"] is None
    assert st["engines_done"] == ["lm"] and st["engines_failed"] == {"swe": "no docker"}
    assert st["finished_utc"]


def test_cli_run_marks_interrupt_cancelled(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    out = tmp_path / "run"
    monkeypatch.setattr(cli, "run_dir_for", lambda p, t, r: out)

    class Interrupt:
        def run(self, prof, tier, o):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "RUNNERS", {n: Interrupt() for n in cli.ENGINES})
    with pytest.raises(KeyboardInterrupt):
        cli.main(["run", "--profile", "example", "--tier", "smoke", "--no-meter"])
    assert read_json(out / "status.json")["state"] == "cancelled"


# --- launch requests ----------------------------------------------------------------

def test_build_argv_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    d = _run(tmp_path, "example")
    args, clean, _ = jobs.build_argv(
        {"profile": "example", "tier": "smoke", "reasoning": "on", "only": ["tau3", "lm"],
         "offline": True, "timeout_scale": "2", "run_dir": data.run_id(tmp_path, d)},
        tmp_path, ["example"])
    assert args[:4] == ["--profile", "example", "--tier", "smoke"]
    assert "--only" in args and args[args.index("--only") + 1] == "lm,tau3"
    assert args[args.index("--run-dir") + 1] == str(d.resolve())
    assert "--offline" in args and args[args.index("--timeout-scale") + 1] == "2"
    assert clean["only"] == ["lm", "tau3"]
    # all engines = no --only
    args, _, _ = jobs.build_argv({"profile": "example", "only": jobs.ENGINES}, tmp_path, ["example"])
    assert "--only" not in args


@pytest.mark.parametrize("req, msg", [
    ({"profile": "nope"}, "unknown profile"),
    ({"profile": "example", "tier": "huge"}, "unknown tier"),
    ({"profile": "example", "reasoning": "max"}, "unknown reasoning"),
    ({"profile": "example", "only": ["lm", "rm -rf"]}, "subset"),
    ({"profile": "example", "timeout_scale": 999}, "between"),
    ({"profile": "example", "run_dir": "../../etc"}, "not a run"),
    ({"mode": "adhoc", "base_url": "file:///etc/passwd", "model": "m"}, "http"),
    ({"mode": "adhoc", "base_url": "http://h/v1/chat/completions", "model": "m",
      "api_key": "k\n--offline"}, "single line"),
    ({"mode": "adhoc", "base_url": "http://h/v1/chat/completions", "model": "m",
      "api_key": ["k"]}, "single line"),
    ({"mode": "adhoc", "base_url": "http://h/v1/chat/completions",
      "model": "http://h:8080/"}, "not a URL"),
    ({"mode": "shell"}, "unknown mode"),
])
def test_build_argv_rejects(tmp_path, monkeypatch, req, msg):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    monkeypatch.delenv("OPENII_TEST_UNSET_KEY", raising=False)
    with pytest.raises(jobs.JobError, match=msg):
        jobs.build_argv(req, tmp_path, ["example"])


def test_build_argv_needs_api_key(tmp_path, monkeypatch):
    monkeypatch.delenv("MY_MODEL_API_KEY", raising=False)
    with pytest.raises(jobs.JobError, match="api key empty"):
        jobs.build_argv({"profile": "example"}, tmp_path, ["example"])


def test_build_argv_adhoc(tmp_path):
    args, clean, secrets = jobs.build_argv(
        {"mode": "adhoc", "base_url": "http://h:8000/v1/chat/completions", "model": "qwen3",
         "api_key": " sk-very-secret ", "reasoning_style": "qwen"}, tmp_path, [])
    assert args[:8] == ["--base-url", "http://h:8000/v1/chat/completions", "--model", "qwen3",
                        "--api-key-env", jobs.ADHOC_KEY_ENV, "--label", "qwen3"]
    assert secrets == {jobs.ADHOC_KEY_ENV: "sk-very-secret"}
    assert clean["api_key_set"] is True
    assert "sk-very-secret" not in json.dumps(clean) + " ".join(args)  # the key itself is never stored


def test_profile_job_keeps_adhoc_key_env(tmp_path, monkeypatch):
    """Only ad-hoc jobs scrub OPENII_ADHOC_API_KEY; a profile may name it."""
    monkeypatch.setenv(jobs.ADHOC_KEY_ENV, "sk-from-env")
    out = tmp_path / "env.txt"
    py = _fake_python(tmp_path, f'echo "${jobs.ADHOC_KEY_ENV}" > {out}\n')
    jm = jobs.JobManager(tmp_path / "results", python=py)
    j = {"id": "p1", "state": "queued", "request": {"mode": "profile"},
         "argv": ["openii", "run"], "created_utc": "x"}
    jm._jobs["p1"] = j
    jm._start(j)
    assert _wait(lambda: jm.get("p1")["state"] not in jobs.ACTIVE)
    assert out.read_text().strip() == "sk-from-env"


def test_failed_launch_keeps_key_for_retry(tmp_path, monkeypatch):
    jm = jobs.JobManager(tmp_path / "results", python=str(tmp_path / "fakepy"))
    monkeypatch.setattr(jm, "_schedule", lambda: None)
    j = jm.submit({"mode": "adhoc", "base_url": "http://h/v1/chat/completions", "model": "m",
                   "api_key": "sk-typed"}, [])
    monkeypatch.setattr(jm, "log_path", lambda _id: tmp_path / "missing" / "x.log")
    with pytest.raises(OSError):
        jm._start(jm._jobs[j["id"]])
    assert jm._secrets[j["id"]] == {jobs.ADHOC_KEY_ENV: "sk-typed"}


def test_build_argv_adhoc_without_key(tmp_path):
    """An unprotected endpoint: no key, no --api-key-env."""
    args, clean, secrets = jobs.build_argv(
        {"mode": "adhoc", "base_url": "http://h:8000/v1/chat/completions", "model": "m",
         "api_key": "  "}, tmp_path, [])
    assert "--api-key-env" not in args and secrets == {} and clean["api_key_set"] is False


def test_job_gets_key_in_env_only(tmp_path):
    """The typed key reaches the CLI's environment, not its argv or the job file."""
    out = tmp_path / "env.txt"
    py = _fake_python(tmp_path, f'echo "$@" > {out}.argv\necho "${jobs.ADHOC_KEY_ENV}" > {out}\n')
    jm = jobs.JobManager(tmp_path / "results", python=py)
    j = jm.submit({"mode": "adhoc", "base_url": "http://h/v1/chat/completions", "model": "m",
                   "api_key": "sk-typed"}, [])
    assert _wait(lambda: jm.get(j["id"])["state"] not in jobs.ACTIVE)
    assert out.read_text().strip() == "sk-typed"
    assert "sk-typed" not in Path(f"{out}.argv").read_text()
    assert "sk-typed" not in (jm.dir / f"{j['id']}.json").read_text()
    assert not jm._secrets


# --- job queue (fake CLI) --------------------------------------------------------------

def _fake_python(tmp_path: Path, body: str) -> str:
    """Stands in for `python -u -m openii.cli run ...`."""
    p = tmp_path / "fakepy"
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def _wait(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_jobs_run_queue_and_record_run_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    results = tmp_path / "results"
    rd = results / "example" / "smoke" / "20261201-000000_reasoning-off"
    py = _fake_python(tmp_path, f'echo "[openii] run dir: {rd}"\necho args: "$@"\n'
                                'echo "results: $OPENII_RESULTS_DIR"\nsleep 0.3\n')
    jm = jobs.JobManager(results, max_parallel=1, python=py)
    a = jm.submit({"profile": "example", "tier": "smoke"}, ["example"])
    b = jm.submit({"profile": "example", "tier": "smoke"}, ["example"])
    assert a["state"] == "running" and b["state"] == "queued"
    assert _wait(lambda: jm.get(b["id"])["state"] == "done")
    ja = jm.get(a["id"])
    assert ja["state"] == "done" and ja["returncode"] == 0
    assert ja["run_id"] == "example/smoke/20261201-000000_reasoning-off"
    log = jm.log_path(a["id"]).read_text()
    assert "args: -u -m openii.cli run --profile example --tier smoke" in log
    assert f"results: {results.resolve()}" in log  # runs write where the UI reads
    # persisted, and reloaded by a new manager (e.g. after a restart)
    again = jobs.JobManager(results, python=py)
    assert {j["id"] for j in again.list()} == {a["id"], b["id"]}


def test_jobs_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    jm = jobs.JobManager(tmp_path, python=_fake_python(tmp_path, "exit 1\n"))
    j = jm.submit({"profile": "example"}, ["example"])
    assert _wait(lambda: jm.get(j["id"])["state"] == "done_with_errors")
    jm.python = _fake_python(tmp_path, "exit 3\n")
    j = jm.submit({"profile": "example"}, ["example"])
    assert _wait(lambda: jm.get(j["id"])["state"] == "failed")


def test_jobs_cancel_running_and_queued(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    # traps SIGINT like the CLI does (cleans up, then exits)
    py = _fake_python(tmp_path, "trap 'echo interrupted; exit 130' INT\n"
                                "echo started\nwhile true; do sleep 0.1; done\n")
    jm = jobs.JobManager(tmp_path, python=py, cancel_grace=5)
    a = jm.submit({"profile": "example"}, ["example"])
    b = jm.submit({"profile": "example"}, ["example"])
    assert _wait(lambda: "started" in jm.log_path(a["id"]).read_text())
    assert jm.cancel(b["id"])["state"] == "cancelled"
    assert jm.cancel(a["id"])["state"] == "cancelling"
    assert _wait(lambda: jm.get(a["id"])["state"] == "cancelled")
    assert "interrupted" in jm.log_path(a["id"]).read_text()


def test_jobs_restart_marks_active_jobs(tmp_path):
    d = tmp_path / ".webui" / "jobs"
    write_json(d / "1.json", {"id": "1", "state": "running", "created_utc": "a"})
    write_json(d / "2.json", {"id": "2", "state": "queued", "created_utc": "b"})
    jm = jobs.JobManager(tmp_path)
    assert jm.get("1")["state"] == "detached" and jm.get("2")["state"] == "cancelled"


# --- HTTP ------------------------------------------------------------------------------

@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>OpenII</title>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    results = tmp_path / "results"
    _run(results, "a", acc=0.5)
    _run(results, "b", acc=0.7)
    servers = []

    def start(**kw):
        app = server.App(results, static_dir=static, **kw)
        srv = server.serve(app, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}", app

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def _req(url, method="GET", body=None, headers=None):
    h = dict(headers or {})
    data_ = None
    if body is not None:
        data_ = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=data_, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if "json" in resp.headers.get("Content-Type", "")
                                 else raw.decode(errors="replace")), resp.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw[:1] == b"{" else raw.decode(errors="replace")), e.headers


POST = {"X-OpenII-Request": "1"}


def test_http_read_endpoints(web):
    base, _ = web()
    st, meta, h = _req(base + "/api/meta")
    assert st == 200 and not meta["read_only"] and "smoke" in meta["tiers"]
    assert {p["name"] for p in meta["profiles"]} >= {"example"}
    assert next(p for p in meta["profiles"] if p["name"] == "example")["key_set"] is True
    assert "default-src 'self'" in h["Content-Security-Policy"]
    st, runs, _ = _req(base + "/api/runs")
    ids = [r["id"] for r in runs["runs"]]
    assert st == 200 and len(ids) == 2
    st, run, _ = _req(base + "/api/run?id=" + ids[0])
    assert st == 200 and run["scores"]["benchmarks"] and "config" in run
    st, cmp_, _ = _req(base + "/api/compare?ids=" + ",".join(ids))
    assert st == 200 and len(cmp_["runs"]) == 2
    assert _req(base + "/api/run?id=../../etc")[0] == 404
    assert _req(base + "/api/run/log?id=" + ids[0] + "&path=run_config.json")[0] == 404
    assert _req(base + "/api/nope")[0] == 404


def test_http_static_and_spa_fallback(web):
    base, _ = web()
    st, body, h = _req(base + "/runs/a/smoke/x")
    assert st == 200 and "<title>OpenII</title>" in body and h["Cache-Control"] == "no-cache"
    st, body, h = _req(base + "/assets/app.js")
    assert st == 200 and body == "console.log(1)" and "javascript" in h["Content-Type"]
    st, _, h = _req(base + "/assets/app.js", headers={"Accept-Encoding": "gzip"})
    assert h["Content-Encoding"] == "gzip"
    st, body, _ = _req(base + "/../../etc/passwd")
    assert "root:" not in body


def test_http_rejects_foreign_host_and_csrf(web):
    base, _ = web()
    assert _req(base + "/api/runs", headers={"Host": "evil.example:8765"})[0] == 421
    assert _req(base + "/api/runs", headers={"Host": "localhost:8765"})[0] == 200
    # POST without the custom header (what a cross-site form would send)
    st, body, _ = _req(base + "/api/jobs", "POST", {"profile": "example"})
    assert st == 403 and "X-OpenII-Request" in body["error"]
    st, _, _ = _req(base + "/api/jobs", "POST", {"profile": "example"},
                    {**POST, "Content-Type": "text/plain"})
    assert st == 415


def test_http_launch_validation_and_jobs(web, tmp_path):
    base, app = web(max_parallel=1)
    app.jobs.python = _fake_python(tmp_path, "echo hi\n")
    st, body, _ = _req(base + "/api/jobs", "POST", {"profile": "nope"}, POST)
    assert st == 400 and "unknown profile" in body["error"]
    st, job, _ = _req(base + "/api/jobs", "POST", {"profile": "example", "tier": "smoke"}, POST)
    assert st == 201 and job["state"] in ("running", "done")
    assert _wait(lambda: _req(base + "/api/job?id=" + job["id"])[1]["state"] == "done")
    st, log, _ = _req(base + "/api/job/log?id=" + job["id"])
    assert "hi" in log["text"]
    assert _req(base + "/api/jobs")[1]["jobs"][0]["id"] == job["id"]
    st, res, _ = _req(base + "/api/run/rescore", "POST",
                      {"id": "a/smoke/20261201-000000_reasoning-off"}, POST)
    assert st == 200 and res["report_md"]


def test_http_read_only(web):
    base, _ = web(read_only=True)
    assert _req(base + "/api/meta")[1]["read_only"] is True
    assert _req(base + "/api/jobs", "POST", {"profile": "example"}, POST)[0] == 403
    assert _req(base + "/api/run/rescore", "POST", {"id": "x"}, POST)[0] == 403
    assert _req(base + "/api/jobs")[1] == {"jobs": []}


def test_http_token(web):
    base, _ = web(token="s3cret")
    assert _req(base + "/api/runs")[0] == 401
    assert _req(base + "/api/runs", headers={"Authorization": "Bearer wrong"})[0] == 401
    assert _req(base + "/api/runs", headers={"Authorization": "Bearer s3cret"})[0] == 200
    assert _req(base + "/api/runs", headers={"Cookie": "openii_token=s3cret"})[0] == 200
    # with a token, any Host header is fine (the token is the gate)
    assert _req(base + "/api/runs", headers={"Authorization": "Bearer s3cret",
                                             "Host": "evalhost.internal"})[0] == 200

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    op = urllib.request.build_opener(NoRedirect)
    with pytest.raises(urllib.error.HTTPError) as e:
        op.open(base + "/?token=s3cret")
    assert e.value.code == 303
    assert "openii_token=s3cret" in e.value.headers["Set-Cookie"]
    assert "HttpOnly" in e.value.headers["Set-Cookie"]


def test_main_refuses_public_bind_without_token(capsys, monkeypatch):
    monkeypatch.delenv("OPENII_WEBUI_TOKEN", raising=False)
    assert server.main(["--host", "0.0.0.0"]) == 2
    assert "token" in capsys.readouterr().err


def test_bundled_ui_is_present():
    """The built UI ships in the package (rebuild: npm --prefix webui run build)."""
    idx = server.STATIC_DIR / "index.html"
    assert idx.exists()
    html = idx.read_text()
    assert "/assets/app.js" in html and "/theme.js" in html
    assert (server.STATIC_DIR / "assets" / "app.js").exists()
    assert "<script>" not in html  # inline scripts would break the CSP


def test_bin_webui_is_executable():
    p = Path(__file__).resolve().parent.parent / "bin" / "webui"
    assert os.access(p, os.X_OK) and "openii.webui" in p.read_text()


# --- review fixes: runs outlive the web UI; ad-hoc runs can be resumed ----------

def test_job_output_goes_to_log_file_not_a_pipe(tmp_path, monkeypatch):
    """If the web UI stops mid-run, the CLI must keep a writable stdout: it
    writes to the log file itself, never to a pipe only the server reads."""
    monkeypatch.setenv("MY_MODEL_API_KEY", "k")
    results = tmp_path / "results"
    rd = results / "example" / "smoke" / "20261201-000000_reasoning-off"
    py = _fake_python(tmp_path, f'echo "[openii] run dir: {rd}"\nsleep 0.4\necho "late output"\n')
    jm = jobs.JobManager(results, python=py)
    j = jm.submit({"profile": "example"}, ["example"])
    proc = jm._procs[j["id"]]
    assert proc.stdout is None  # no pipe: the child holds the log file itself
    assert _wait(lambda: jm.get(j["id"])["run_id"] == "example/smoke/20261201-000000_reasoning-off")
    assert _wait(lambda: jm.get(j["id"])["state"] == "done")
    assert "late output" in jm.log_path(j["id"]).read_text()


def test_restart_recovers_run_id_from_log(tmp_path):
    rd = tmp_path / "p" / "smoke" / "20261201-000000_reasoning-off"
    d = tmp_path / ".webui" / "jobs"
    write_json(d / "j1.json", {"id": "j1", "state": "running", "created_utc": "a", "run_id": None})
    (d / "j1.log").write_text(f"[openii] run dir: {rd}\n[openii] === lm ===\n")
    jm = jobs.JobManager(tmp_path)
    assert jm.get("j1")["state"] == "detached"
    assert jm.get("j1")["run_id"] == "p/smoke/20261201-000000_reasoning-off"


def test_adhoc_run_records_key_env_and_can_be_resumed(tmp_path, monkeypatch):
    """The form resumes an ad-hoc run with its original endpoint, model, label
    and reasoning style; those arguments must pass the CLI's resume checks."""
    monkeypatch.setenv("ADHOC_KEY", "sk-not-stored")
    results = tmp_path / "results"
    monkeypatch.setattr(cli, "RUNNERS", {n: type("F", (), {"run": lambda *a: None})() for n in cli.ENGINES})
    monkeypatch.setattr(cli, "run_dir_for", lambda p, t, r: results / p / t / f"20261201-000000_reasoning-{r}")
    first = ["run", "--base-url", "http://h:8000/v1/chat/completions", "--model", "qwen3-8b",
             "--api-key-env", "ADHOC_KEY", "--label", "Qwen 3 8B", "--reasoning-style", "qwen",
             "--tier", "smoke", "--only", "lm", "--no-meter"]
    assert cli.main(first) == 0
    run = next(results.glob("*/smoke/*"))
    cfg = read_json(run / "run_config.json")
    assert cfg["api_key_env"] == "ADHOC_KEY" and cfg["reasoning_style"] == "qwen"
    assert "sk-not-stored" not in (run / "run_config.json").read_text()

    # what the Launch page sends for "Resume" on this run
    req = {"mode": "adhoc", "base_url": cfg["base_url"], "model": cfg["model"],
           "label": cfg["label"], "api_key": "sk-typed-again",
           "reasoning_style": cfg["reasoning_style"], "tier": "smoke", "reasoning": "off",
           "only": ["tau3"], "run_dir": data.run_id(results, run)}
    args, _, secrets = jobs.build_argv(req, results, ["example"])
    for k, v in secrets.items():
        monkeypatch.setenv(k, v)  # what JobManager puts in the CLI's environment
    assert cli.main(["run", *args, "--no-meter"]) == 0
    assert read_json(run / "run_config.json")["engines"] == ["lm", "tau3"]


def test_run_finishes_after_web_ui_process_exits(tmp_path):
    """The real scenario: the server process dies mid-run. The CLI (its own
    session, writing to its own log file) must keep going and finish."""
    import subprocess
    import sys
    results = tmp_path / "results"
    marker = tmp_path / "finished"
    py = _fake_python(tmp_path, "echo started\nsleep 1\n"
                                "for i in 1 2 3; do echo \"still writing $i\"; done\n"
                                f"touch {marker}\n")
    server = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from openii.webui import jobs\n"
        f"jm = jobs.JobManager(Path({str(results)!r}), python={py!r})\n"
        "j = jm.submit({'mode': 'adhoc', 'base_url': 'http://h/v1/chat/completions',"
        " 'model': 'm'}, [])\n"
        "print(j['id'], flush=True)\n"
        "time.sleep(0.3)\n"
        "os._exit(0)  # the web UI goes away mid-run\n"
    )
    out = subprocess.run([sys.executable, "-c", server], cwd=Path(__file__).resolve().parent.parent,
                         env={**os.environ, "K": "x"}, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    job_id = out.stdout.split()[0]
    assert _wait(marker.exists, timeout=15), "the run did not finish after the UI exited"
    log = (results / ".webui" / "jobs" / f"{job_id}.log").read_text()
    assert "started" in log and "still writing 3" in log
