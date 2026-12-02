"""OpenII web UI: bin/webui [--port 8765] [--read-only] [--token T]

Serves a single-page app (openii/webui/static, prebuilt from webui/) and a
small JSON API over results/. Standard library only.

Security model: the UI can start evaluation runs, and runs execute
model-written code, so by default it listens on 127.0.0.1 only. Listening on
another address needs a token (--token or OPENII_WEBUI_TOKEN), or an
explicit --no-token when something else restricts access (bin/openii-docker
publishes the port on the host's loopback only). Without a token, requests
must carry a loopback Host header (blocks DNS rebinding), and every POST
needs a custom header and a JSON body (blocks cross-site requests).
"""

from __future__ import annotations

import argparse
import gzip
import hmac
import http.server
import ipaddress
import json
import mimetypes
import os
import sys
import threading
import urllib.parse
from http.cookies import SimpleCookie
from pathlib import Path

import yaml

from ..common import PROFILES_DIR, REASONING_LEVELS, RESULTS_DIR, Reasoning
from ..tiers import TIERS
from . import data
from .jobs import ENGINES, JobError, JobManager

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024
CSRF_HEADER = "X-OpenII-Request"
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1", "[::1]"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class App:
    def __init__(self, results: Path = RESULTS_DIR, profiles_dir: Path = PROFILES_DIR,
                 token: str | None = None, read_only: bool = False, max_parallel: int = 1,
                 allowed_hosts: tuple[str, ...] = (), static_dir: Path = STATIC_DIR):
        self.results = results
        self.results.mkdir(parents=True, exist_ok=True)
        self.profiles_dir = profiles_dir
        self.token = token or None
        self.read_only = read_only
        self.allowed_hosts = {h.lower() for h in allowed_hosts} | LOOPBACK_NAMES
        self.static_dir = static_dir
        self.cache = data.ScoreCache()
        self.jobs = None if read_only else JobManager(results, max_parallel)
        self._gz: dict[Path, tuple[float, bytes]] = {}
        self._gz_lock = threading.Lock()

    # -- metadata ----------------------------------------------------------------

    def profiles(self) -> list[dict]:
        out = []
        for p in sorted(self.profiles_dir.glob("*.yaml")):
            try:
                d = yaml.safe_load(p.read_text()) or {}
                r = Reasoning.from_profile(d)
                try:
                    levels = [lv for lv in REASONING_LEVELS if lv in r.table()]
                except Exception:
                    levels = []
                key_env = d.get("api_key_env")
                out.append({
                    "name": p.stem, "label": d.get("label", d.get("name", p.stem)),
                    "model": d.get("model"), "reasoning_style": r.style,
                    "reasoning_default": r.level, "reasoning_levels": levels,
                    "api_key_env": key_env,
                    "key_set": bool(d.get("api_key") or (key_env and os.environ.get(key_env))),
                    "notes": d.get("notes", ""),
                })
            except Exception as e:
                out.append({"name": p.stem, "label": p.stem, "error": str(e)})
        return out

    def meta(self) -> dict:
        return {
            "read_only": self.read_only,
            "auth": bool(self.token),
            "engines": ENGINES,
            "reasoning_levels": list(REASONING_LEVELS),
            "tiers": data.tiers_meta(),
            "tier_order": [t for t in ("smoke", "standard", "full") if t in TIERS]
                          + sorted(set(TIERS) - {"smoke", "standard", "full"}),
            "profiles": self.profiles(),
            "weights": data.weights_meta(),
            "max_parallel": self.jobs.max_parallel if self.jobs else 0,
        }

    def static(self, rel: str) -> Path | None:
        rel = rel.lstrip("/") or "index.html"
        p = (self.static_dir / rel).resolve()
        if self.static_dir.resolve() not in p.parents or not p.is_file():
            return None
        return p

    def gzipped(self, p: Path) -> bytes:
        mt = p.stat().st_mtime
        with self._gz_lock:
            hit = self._gz.get(p)
            if hit and hit[0] == mt:
                return hit[1]
        body = gzip.compress(p.read_bytes(), 6)
        with self._gz_lock:
            self._gz[p] = (mt, body)
        return body


class HttpError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def make_handler(app: App):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "openii-webui"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            if os.environ.get("OPENII_WEBUI_ACCESS_LOG"):
                super().log_message(fmt, *args)

        # -- plumbing -------------------------------------------------------------

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", CSP)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, status: int = 200):
            self._send(status, data.dumps(obj), "application/json",
                       {"Cache-Control": "no-store"})

        def _error(self, status: int, msg: str):
            self._json({"error": msg}, status)

        def _host_ok(self) -> bool:
            if app.token:
                return True  # the token is the gate; any Host is fine
            host = (self.headers.get("Host") or "").strip().lower()
            if host.startswith("["):
                name = host[: host.find("]") + 1]
            else:
                name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
            if name in app.allowed_hosts:
                return True
            try:
                return ipaddress.ip_address(name.strip("[]")).is_loopback
            except ValueError:
                return False

        def _authed(self) -> bool:
            if not app.token:
                return True
            auth = self.headers.get("Authorization") or ""
            if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), app.token):
                return True
            c = SimpleCookie(self.headers.get("Cookie") or "")
            tok = c.get("openii_token")
            return bool(tok and hmac.compare_digest(tok.value, app.token))

        def _body(self) -> dict:
            if self.headers.get(CSRF_HEADER) != "1":
                raise HttpError(403, f"missing {CSRF_HEADER} header")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise HttpError(415, "expected application/json")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise HttpError(413, "request too large")
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise HttpError(400, "invalid JSON") from None
            if not isinstance(d, dict):
                raise HttpError(400, "expected a JSON object")
            return d

        def _run(self, q: dict) -> Path:
            return data.resolve_run(app.results, (q.get("id") or [""])[0])

        def _writable(self):
            if app.read_only or app.jobs is None:
                raise HttpError(403, "the web UI is in read-only mode")

        # -- dispatch -------------------------------------------------------------

        def do_HEAD(self):  # noqa: N802
            self.do_GET()

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

        def _dispatch(self, method: str):
            try:
                if not self._host_ok():
                    raise HttpError(421, "unexpected Host header (start the UI with "
                                         "--allowed-host NAME or use a token)")
                url = urllib.parse.urlsplit(self.path)
                q = urllib.parse.parse_qs(url.query)
                if url.path.startswith("/api/"):
                    if not self._authed():
                        raise HttpError(401, "token required")
                    return self._api(method, url.path[5:], q)
                if method != "GET":
                    raise HttpError(405, "method not allowed")
                return self._static(url.path, q)
            except HttpError as e:
                self._error(e.status, str(e))
            except data.NotFound as e:
                self._error(404, str(e))
            except (JobError, ValueError) as e:
                self._error(400, str(e))
            except BrokenPipeError:
                pass
            except Exception as e:  # pragma: no cover - last resort
                self._error(500, f"{type(e).__name__}: {e}")

        def _static(self, path: str, q: dict):
            if app.token and "token" in q:
                # /?token=... : remember it in a cookie and drop it from the URL
                tok = q["token"][0]
                if not hmac.compare_digest(tok, app.token):
                    raise HttpError(401, "wrong token")
                self._send(303, b"", "text/plain", {
                    "Location": "/",
                    "Set-Cookie": f"openii_token={tok}; HttpOnly; SameSite=Strict; Path=/"})
                return
            p = app.static(urllib.parse.unquote(path))
            if p is None:
                p = app.static("index.html")  # SPA fallback
                if p is None:
                    raise HttpError(404, "web UI assets missing: build them with "
                                         "`npm --prefix webui ci && npm --prefix webui run build`")
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                ctype += "; charset=utf-8"
            cache = ("no-cache" if p.name == "index.html"
                     else "public, max-age=300")
            extra = {"Cache-Control": cache}
            body = None
            if (p.suffix in (".js", ".css", ".html", ".svg", ".json")
                    and "gzip" in (self.headers.get("Accept-Encoding") or "")):
                body = app.gzipped(p)
                extra["Content-Encoding"] = "gzip"
                extra["Vary"] = "Accept-Encoding"
            self._send(200, body if body is not None else p.read_bytes(), ctype, extra)

        def _api(self, method: str, route: str, q: dict):
            first = lambda k, d=None: (q.get(k) or [d])[0]  # noqa: E731
            if method == "GET":
                if route == "meta":
                    return self._json(app.meta())
                if route == "runs":
                    return self._json({"runs": data.list_runs(app.results, app.cache)})
                if route == "run":
                    return self._json(data.summary(app.results, self._run(q), app.cache,
                                                   full=True))
                if route == "run/status":
                    run = self._run(q)
                    cfg = data._safe_json(run / "run_config.json")
                    return self._json(data.run_status(run, cfg))
                if route == "run/log":
                    off = first("offset")
                    return self._json(data.read_log(self._run(q), first("path", ""),
                                                    int(off) if off else None))
                if route == "compare":
                    ids = [i for v in q.get("ids", []) for i in v.split(",") if i]
                    if len(ids) > 8:
                        raise HttpError(400, "compare at most 8 runs")
                    runs = [data.resolve_run(app.results, i) for i in ids]
                    return self._json(data.compare_runs(app.results, runs, app.cache))
                if route == "jobs":
                    return self._json({"jobs": app.jobs.list() if app.jobs else []})
                if route == "job":
                    self._writable()
                    return self._json(app.jobs.get(first("id", "")))
                if route == "job/log":
                    self._writable()
                    j = app.jobs.get(first("id", ""))
                    p = app.jobs.log_path(j["id"])
                    off = first("offset")
                    if not p.exists():
                        return self._json({"text": "", "offset": 0, "start": 0,
                                           "truncated": False})
                    return self._json(data.tail_file(p, int(off) if off else None))
                raise HttpError(404, f"no such endpoint: {route}")

            body = self._body()
            if route == "jobs":
                self._writable()
                names = [p.stem for p in app.profiles_dir.glob("*.yaml")]
                return self._json(app.jobs.submit(body, names), 201)
            if route == "job/cancel":
                self._writable()
                return self._json(app.jobs.cancel(str(body.get("id", ""))))
            if route == "run/rescore":
                self._writable()
                run = data.resolve_run(app.results, str(body.get("id", "")))
                return self._json(data.rescore(app.results, run, app.cache))
            raise HttpError(404, f"no such endpoint: {route}")

    return Handler


def serve(app: App, host: str, port: int) -> http.server.ThreadingHTTPServer:
    srv = http.server.ThreadingHTTPServer((host, port), make_handler(app))
    srv.daemon_threads = True
    return srv


def _is_loopback(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="webui", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default=os.environ.get("OPENII_WEBUI_TOKEN"),
                    help="require this token (open http://HOST:PORT/?token=...); "
                         "default: $OPENII_WEBUI_TOKEN")
    ap.add_argument("--no-token", action="store_true",
                    help="allow a non-loopback --host without a token (only when "
                         "something else restricts who can connect)")
    ap.add_argument("--allowed-host", action="append", default=[],
                    help="extra Host header name to accept without a token")
    ap.add_argument("--read-only", action="store_true",
                    help="browse and compare results only; no launching or cancelling runs")
    ap.add_argument("--max-parallel", type=int, default=1,
                    help="runs executed at the same time; more are queued (default 1)")
    ap.add_argument("--results", default=str(RESULTS_DIR), help="results directory")
    args = ap.parse_args(argv)

    if not _is_loopback(args.host) and not args.token and not args.no_token:
        print("error: listening on a non-loopback address can start runs for anyone "
              "who can reach it. Set --token (or OPENII_WEBUI_TOKEN), or pass "
              "--no-token if access is restricted some other way.", file=sys.stderr)
        return 2
    app = App(Path(args.results).resolve(), token=args.token, read_only=args.read_only,
              max_parallel=args.max_parallel, allowed_hosts=tuple(args.allowed_host))
    if app.static("index.html") is None:
        print("warning: web UI assets missing (openii/webui/static); the API still works",
              file=sys.stderr)
    srv = serve(app, args.host, args.port)
    shown = "localhost" if _is_loopback(args.host) or args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown}:{srv.server_address[1]}/"
    print(f"[openii] web UI: {url}" + (f"?token={args.token}" if args.token else ""))
    print(f"[openii] results: {app.results}" + ("  (read-only)" if args.read_only else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
