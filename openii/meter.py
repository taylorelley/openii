"""Token and latency metering for every engine.

A small local relay sits between the engines and the model endpoint: each
engine is pointed at http://127.0.0.1:<port>/<engine>/v1, and the relay
forwards to the real endpoint (same path below /v1, same auth header, the
profile's CA bundle and proxy settings), recording per engine:

  requests, errors, input/output/reasoning tokens (from each response's
  `usage`), and latency (mean, p50, p95).

Engines do not stream (lm-eval, litellm and tau2 all send non-streamed
chat completions); a streamed request is still relayed, but its body is
buffered and its tokens are not counted.
"""

from __future__ import annotations

import http.server
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .common import read_json, write_json

# Headers a client sends that must not be forwarded verbatim.
_HOP = {"host", "content-length", "connection", "keep-alive", "proxy-connection",
        "transfer-encoding", "upgrade", "accept-encoding"}


class Meter:
    def __init__(self, upstream_root: str, ca_bundle: str | None = None,
                 timeout: float = 3600.0):
        """upstream_root: the endpoint's API root (base_url minus
        /chat/completions)."""
        self.upstream_root = upstream_root.rstrip("/")
        self.timeout = timeout
        self._ctx = (ssl.create_default_context(cafile=ca_bundle) if ca_bundle
                     else ssl.create_default_context())
        self._lock = threading.Lock()
        self.stats: dict[str, dict] = {}
        self._server: http.server.ThreadingHTTPServer | None = None

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> Meter:
        meter = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):  # noqa: N802
                meter._relay(self, "POST")

            def do_GET(self):  # noqa: N802
                meter._relay(self, "GET")

            def log_message(self, *a):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    @property
    def port(self) -> int:
        assert self._server, "meter not started"
        return self._server.server_address[1]

    def root(self, engine: str) -> str:
        """API root an engine should use (litellm-style base)."""
        return f"http://127.0.0.1:{self.port}/{engine}/v1"

    def url(self, engine: str) -> str:
        """Full chat-completions URL an engine should use."""
        return self.root(engine) + "/chat/completions"

    # -- relay ---------------------------------------------------------------

    def _relay(self, h: http.server.BaseHTTPRequestHandler, method: str) -> None:
        parts = h.path.lstrip("/").split("/", 2)  # <engine>/v1/<rest>
        if len(parts) < 3 or parts[1] != "v1":
            return self._reply(h, 404, b'{"error":"OpenII meter: expected /<engine>/v1/..."}')
        engine, rest = parts[0], parts[2]
        body = h.rfile.read(int(h.headers.get("Content-Length") or 0)) if method == "POST" else None
        headers = {k: v for k, v in h.headers.items() if k.lower() not in _HOP}
        req = urllib.request.Request(f"{self.upstream_root}/{rest}", data=body,
                                     headers=headers, method=method)
        t0 = time.monotonic()
        status, payload, ctype = 502, b"", "application/json"
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                status, payload = r.status, r.read()
                ctype = r.headers.get("Content-Type", ctype)
        except urllib.error.HTTPError as e:
            status, payload = e.code, e.read()
            ctype = e.headers.get("Content-Type", ctype) if e.headers else ctype
        except Exception as e:  # network error / timeout: tell the client
            payload = json.dumps({"error": {"message": f"OpenII meter: upstream error: {e}",
                                            "type": "upstream_error"}}).encode()
        latency = time.monotonic() - t0
        if rest.endswith("chat/completions") or rest.endswith("completions"):
            self._record(engine, status, payload, latency)
        self._reply(h, status, payload, ctype)

    @staticmethod
    def _reply(h, status: int, payload: bytes, ctype: str = "application/json") -> None:
        h.send_response(status)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(payload)))
        h.end_headers()
        h.wfile.write(payload)

    def _record(self, engine: str, status: int, payload: bytes, latency: float) -> None:
        usage = {}
        if status < 400:
            try:
                usage = json.loads(payload).get("usage") or {}
            except (ValueError, AttributeError):
                usage = {}
        details = usage.get("completion_tokens_details") or {}
        with self._lock:
            s = self.stats.setdefault(engine, _empty())
            s["requests"] += 1
            s["errors"] += status >= 400
            s["no_usage"] += status < 400 and not usage
            s["input_tokens"] += int(usage.get("prompt_tokens") or 0)
            s["output_tokens"] += int(usage.get("completion_tokens") or 0)
            s["reasoning_tokens"] += int(details.get("reasoning_tokens") or 0)
            s["latencies"].append(latency)

    # -- results -------------------------------------------------------------

    def summary(self) -> dict[str, dict]:
        with self._lock:
            return {e: _summarise(s) for e, s in self.stats.items()}

    def save(self, out: Path, wall_seconds: dict[str, float] | None = None) -> Path:
        """Merge into <run>/usage.json (adds to an earlier, resumed run)."""
        path = out / "usage.json"
        old = read_json(path) if path.exists() else {"engines": {}}
        merged = dict(old.get("engines", {}))
        for e, s in self.summary().items():
            merged[e] = _merge(merged.get(e), s)
        for e, w in (wall_seconds or {}).items():
            merged.setdefault(e, _summarise(_empty()))
            merged[e]["wall_seconds"] = round(merged[e].get("wall_seconds", 0) + w, 1)
        write_json(path, {"engines": merged})
        return path


def _empty() -> dict:
    return {"requests": 0, "errors": 0, "no_usage": 0, "input_tokens": 0,
            "output_tokens": 0, "reasoning_tokens": 0, "latencies": []}


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def _summarise(s: dict) -> dict:
    lat = s["latencies"]
    return {k: v for k, v in s.items() if k != "latencies"} | {
        "latency_mean_s": round(sum(lat) / len(lat), 3) if lat else None,
        "latency_p50_s": round(_pct(lat, 0.5), 3) if lat else None,
        "latency_p95_s": round(_pct(lat, 0.95), 3) if lat else None,
        "latency_total_s": round(sum(lat), 1),
    }


def _merge(old: dict | None, new: dict) -> dict:
    """Add counts; latency percentiles of a merged run are approximated by
    the newer run's (percentiles do not add)."""
    if not old:
        return new
    out = dict(new)
    for k in ("requests", "errors", "no_usage", "input_tokens", "output_tokens",
              "reasoning_tokens", "latency_total_s"):
        out[k] = round(old.get(k, 0) + new.get(k, 0), 1)
    if out["requests"]:
        out["latency_mean_s"] = round(out["latency_total_s"] / out["requests"], 3)
    if "wall_seconds" in old:
        out["wall_seconds"] = old["wall_seconds"]
    return out
