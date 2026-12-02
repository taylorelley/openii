"""openii.meter: relay + accounting, against a real local upstream."""

import http.server
import json
import threading
import urllib.error
import urllib.request

import pytest

from openii.meter import Meter

SEEN = []


class Upstream(http.server.BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append((self.path, self.headers.get("Authorization"), body))
        if body.get("fail"):
            return self._send(500, {"error": "boom"})
        usage = None if body.get("no_usage") else {
            "prompt_tokens": 10, "completion_tokens": 5,
            "completion_tokens_details": {"reasoning_tokens": 3}}
        self._send(200, {"choices": [{"message": {"content": "hi"}}], "usage": usage})

    def do_GET(self):  # noqa: N802
        self._send(200, {"data": [{"id": "m"}]})

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


@pytest.fixture
def meter():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    m = Meter(f"http://127.0.0.1:{srv.server_address[1]}/v1").start()
    SEEN.clear()
    yield m
    m.stop()
    srv.shutdown()


def _post(url, body, auth="Bearer k"):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": auth})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, json.loads(r.read())


def test_relays_and_counts(meter):
    status, body = _post(meter.url("lm"), {"model": "m"})
    assert status == 200 and body["choices"][0]["message"]["content"] == "hi"
    path, auth, _ = SEEN[0]
    assert path == "/v1/chat/completions" and auth == "Bearer k"
    _post(meter.url("lm"), {"model": "m"})
    _post(meter.url("tau3"), {"no_usage": True})
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(meter.url("tau3"), {"fail": True})
    assert e.value.code == 500  # upstream status passed through
    s = meter.summary()
    assert s["lm"]["requests"] == 2 and s["lm"]["input_tokens"] == 20
    assert s["lm"]["output_tokens"] == 10 and s["lm"]["reasoning_tokens"] == 6
    assert s["lm"]["latency_p50_s"] is not None
    assert s["tau3"] == s["tau3"] | {"requests": 2, "errors": 1, "no_usage": 1}


def test_get_passthrough_not_counted(meter):
    with urllib.request.urlopen(meter.root("swe") + "/models", timeout=10) as r:
        assert json.loads(r.read())["data"][0]["id"] == "m"
    assert meter.summary() == {}


def test_bad_path_and_upstream_down():
    m = Meter("http://127.0.0.1:9/v1", timeout=2).start()  # port 9: nothing listens
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            _post(f"http://127.0.0.1:{m.port}/nope", {})
        assert e.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as e:
            _post(m.url("lm"), {})
        assert e.value.code == 502 and b"upstream error" in e.value.read()
        assert m.summary()["lm"]["errors"] == 1
    finally:
        m.stop()


def test_save_merges_across_resumed_runs(meter, tmp_path):
    _post(meter.url("lm"), {})
    meter.save(tmp_path, {"lm": 7200})
    meter.save(tmp_path, {"lm": 3600})  # same counters again, as a resumed run would add
    u = json.loads((tmp_path / "usage.json").read_text())["engines"]["lm"]
    assert u["requests"] == 2 and u["input_tokens"] == 20 and u["wall_seconds"] == 10800


def test_report_section(tmp_path):
    from openii import report
    from openii.common import write_json
    write_json(tmp_path / "usage.json", {"engines": {"lm": {
        "requests": 1200, "errors": 3, "no_usage": 2, "input_tokens": 1_500_000,
        "output_tokens": 400_000, "reasoning_tokens": 0, "latency_p50_s": 2.1,
        "latency_p95_s": 9.8, "wall_seconds": 5400}}})
    md = report.write_report(tmp_path, "m", "smoke", report.compute(tmp_path)).read_text()
    assert "| lm | 1,200 | 3 | 1,500,000 | 400,000 | 0 | 2.1 s / 9.8 s | 1.50 h |" in md
    assert "2 successful responses carried no `usage`" in md


def test_profile_env_bypasses_proxy_for_local_hops(monkeypatch):
    from openii.common import Profile
    monkeypatch.setenv("NO_PROXY", "corp.local")
    env = Profile("n", "n", "http://h/v1/chat/completions", "m", api_key="k").env()
    assert env["NO_PROXY"].split(",") == ["corp.local", "127.0.0.1", "localhost"]
    p = Profile("n", "n", "https://h/v1/chat/completions", "m", api_key="k", ca_bundle="/x")
    q = p.via("http://127.0.0.1:5/lm/v1/chat/completions")
    assert q.base_root == "http://127.0.0.1:5/lm/v1" and q.ca_bundle == "/x"
    assert p.base_url == "https://h/v1/chat/completions"
