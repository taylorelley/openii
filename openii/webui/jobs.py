"""Runs started from the web UI: a small queue of `openii.cli run`
subprocesses, each with a console log, persisted under results/.webui/jobs/.

Jobs only ever run the openii CLI with validated arguments; nothing from the
browser reaches a shell.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..common import REASONING_LEVELS, ROOT, ConfigError, Profile, read_json, write_json
from ..tiers import TIERS
from . import data

ENGINES = ["lm", "swe", "tau3", "terminal"]
# An ad-hoc key typed into the web UI reaches the CLI through this variable in
# the child's environment only: never argv (visible in ps), never a file.
ADHOC_KEY_ENV = "OPENII_ADHOC_API_KEY"
_RUN_DIR_LINE = re.compile(r"^\[openii\] run dir: (.+)$")
_RESUME_LINE = re.compile(r"^\[openii\] resuming in (.+?) \(")
ACTIVE = ("queued", "running", "cancelling")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobError(ValueError):
    pass


def build_argv(req: dict, results_root: Path,
               profiles: list[str]) -> tuple[list[str], dict, dict[str, str]]:
    """Validate a launch request and turn it into `openii.cli run` arguments.
    Returns (argv after `run`, a cleaned copy of the request, secret env vars
    for the CLI). The cleaned request and argv never hold a key."""
    clean: dict = {}
    args: list[str] = []
    secrets: dict[str, str] = {}
    tier = req.get("tier", "smoke")
    if tier not in TIERS:
        raise JobError(f"unknown tier {tier!r}")
    clean["tier"] = tier

    mode = req.get("mode", "profile")
    if mode == "profile":
        name = req.get("profile")
        if name not in profiles:
            raise JobError(f"unknown profile {name!r}")
        try:
            Profile.load(name)  # fails early on a missing API key env var
        except ConfigError as e:
            raise JobError(str(e)) from None
        args += ["--profile", name]
        clean |= {"mode": "profile", "profile": name}
    elif mode == "adhoc":
        base_url = str(req.get("base_url") or "").strip()
        model = str(req.get("model") or "").strip()
        api_key = req.get("api_key") or ""
        label = str(req.get("label") or "").strip() or model
        if not re.match(r"^https?://", base_url):
            raise JobError("base URL must start with http:// or https://")
        if not model or len(model) > 200:
            raise JobError("model id is required")
        if re.match(r"^[a-z][a-z0-9+.-]*://", model, re.I):
            raise JobError("model must be the model id the server expects (as listed by "
                           "GET <base>/v1/models), not a URL")
        if not isinstance(api_key, str) or len(api_key) > 4096 or any(
                c in api_key for c in "\r\n\0"):
            raise JobError("API key must be a single line of text")
        api_key = api_key.strip()
        args += ["--base-url", base_url, "--model", model]
        if api_key:  # blank: an unprotected endpoint
            args += ["--api-key-env", ADHOC_KEY_ENV]
            secrets[ADHOC_KEY_ENV] = api_key
        args += ["--label", label[:120]]
        style = req.get("reasoning_style")
        if style:
            if style not in ("qwen", "openai", "none"):
                raise JobError(f"unknown reasoning style {style!r}")
            args += ["--reasoning-style", style]
        clean |= {"mode": "adhoc", "base_url": base_url, "model": model,
                  "api_key_set": bool(api_key), "label": label[:120], "reasoning_style": style}
    else:
        raise JobError(f"unknown mode {mode!r}")
    args += ["--tier", tier]

    lvl = req.get("reasoning")
    if lvl:
        if lvl not in REASONING_LEVELS:
            raise JobError(f"unknown reasoning level {lvl!r}")
        args += ["--reasoning", lvl]
        clean["reasoning"] = lvl

    only = req.get("only") or []
    if only:
        if not isinstance(only, list) or set(only) - set(ENGINES):
            raise JobError(f"engines must be a subset of {ENGINES}")
        only = [e for e in ENGINES if e in only]
        if len(only) < len(ENGINES):
            args += ["--only", ",".join(only)]
        clean["only"] = only

    if req.get("run_dir"):
        try:
            rd = data.resolve_run(results_root, str(req["run_dir"]))
        except data.NotFound as e:
            raise JobError(str(e)) from None
        args += ["--run-dir", str(rd)]
        clean["run_dir"] = data.run_id(results_root, rd)

    scale = req.get("timeout_scale")
    if scale not in (None, "", 1, 1.0):
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            raise JobError("timeout scale must be a number") from None
        if not 0.1 <= scale <= 50:
            raise JobError("timeout scale must be between 0.1 and 50")
        args += ["--timeout-scale", f"{scale:g}"]
        clean["timeout_scale"] = scale
    for flag in ("offline", "no_meter"):
        if req.get(flag):
            args.append("--" + flag.replace("_", "-"))
            clean[flag] = True
    return args, clean, secrets


class JobManager:
    def __init__(self, results_root: Path, max_parallel: int = 1,
                 python: str = sys.executable, cancel_grace: float = 30.0):
        self.root = results_root
        self.dir = results_root / ".webui" / "jobs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_parallel = max(1, max_parallel)
        self.python = python
        self.cancel_grace = cancel_grace
        self._lock = threading.RLock()
        self._jobs: dict[str, dict] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._secrets: dict[str, dict[str, str]] = {}  # in memory only, until started
        self._load()

    # -- persistence -----------------------------------------------------------

    def _load(self) -> None:
        for f in self.dir.glob("*.json"):
            try:
                j = read_json(f)
            except (OSError, ValueError):
                continue
            if j.get("state") in ACTIVE:
                # the server restarted: a running CLI may still be going (it
                # runs in its own session); its run's status.json says so
                j["state"] = "detached" if j.get("state") != "queued" else "cancelled"
                j["note"] = "web UI restarted while this job was active"
                if not j.get("run_id") and j.get("id"):
                    j["run_id"] = self.run_id_from_log(j["id"])  # the CLI kept logging
                write_json(f, j)
            self._jobs[j["id"]] = j

    def _save(self, j: dict) -> None:
        write_json(self.dir / f"{j['id']}.json", j)

    def log_path(self, job_id: str) -> Path:
        return self.dir / f"{job_id}.log"

    # -- public ------------------------------------------------------------------

    def list(self) -> list[dict]:
        with self._lock:
            jobs = [dict(j) for j in self._jobs.values()]
        jobs.sort(key=lambda j: j["created_utc"], reverse=True)
        return jobs

    def get(self, job_id: str) -> dict:
        with self._lock:
            if job_id not in self._jobs:
                raise data.NotFound(f"no such job: {job_id}")
            return dict(self._jobs[job_id])

    def submit(self, req: dict, profiles: list[str]) -> dict:
        args, clean, secrets = build_argv(req, self.root, profiles)
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        j = {"id": job_id, "state": "queued", "request": clean,
             "argv": ["openii", "run", *args], "created_utc": _now(),
             "started_utc": None, "finished_utc": None, "returncode": None,
             "run_id": clean.get("run_dir"), "pid": None}
        with self._lock:
            self._jobs[job_id] = j
            if secrets:
                self._secrets[job_id] = secrets
            self._save(j)
            self._schedule()
            return dict(self._jobs[job_id])

    def cancel(self, job_id: str) -> dict:
        with self._lock:
            j = self._jobs.get(job_id)
            if j is None:
                raise data.NotFound(f"no such job: {job_id}")
            if j["state"] == "queued":
                self._secrets.pop(job_id, None)
                j.update(state="cancelled", finished_utc=_now())
                self._save(j)
            elif j["state"] == "running":
                j["state"] = "cancelling"
                self._save(j)
                proc = self._procs.get(job_id)
                if proc:
                    threading.Thread(target=self._stop, args=(proc,), daemon=True).start()
            return dict(j)

    def shutdown(self) -> None:
        """Server stopping: leave running CLIs alone (they finish on their own
        and their run dirs keep status.json up to date)."""

    # -- internals ---------------------------------------------------------------

    def _schedule(self) -> None:
        running = sum(1 for j in self._jobs.values() if j["state"] in ("running", "cancelling"))
        for j in sorted(self._jobs.values(), key=lambda j: j["created_utc"]):
            if running >= self.max_parallel:
                break
            if j["state"] == "queued":
                self._start(j)
                running += 1

    def _start(self, j: dict) -> None:
        cmd = [self.python, "-u", "-m", "openii.cli", *j["argv"][1:]]
        env = os.environ.copy()
        if j["request"].get("mode") == "adhoc":
            env.pop(ADHOC_KEY_ENV, None)  # only ever this job's own key (or none)
        # kept until the CLI has started, so a failed launch can be retried
        env.update(self._secrets.get(j["id"], {}))
        env["PYTHONUNBUFFERED"] = "1"
        env["OPENII_RESULTS_DIR"] = str(self.root.resolve())
        # The CLI writes straight to the log file, not to a pipe this server
        # reads: if the web UI stops mid-run, the CLI (in its own session)
        # keeps a writable stdout and finishes on its own.
        with open(self.log_path(j["id"]), "ab") as log:
            try:
                proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        start_new_session=True)
            except OSError as e:
                self._secrets.pop(j["id"], None)
                log.write(f"[webui] could not start: {e}\n".encode())
                j.update(state="failed", finished_utc=_now(), error=str(e))
                self._save(j)
                return
        self._secrets.pop(j["id"], None)
        self._procs[j["id"]] = proc
        j.update(state="running", started_utc=_now(), pid=proc.pid)
        self._save(j)
        threading.Thread(target=self._watch, args=(j["id"], proc), daemon=True).start()

    def run_id_from_log(self, job_id: str) -> str | None:
        """The run dir the CLI announced on its console ("run dir: ..." or
        "resuming in ..."), as a run id under the results root."""
        try:
            with open(self.log_path(job_id), "rb") as fh:
                head = fh.read(256_000).decode("utf-8", errors="replace")
        except OSError:
            return None
        for line in head.splitlines():
            m = _RUN_DIR_LINE.match(line) or _RESUME_LINE.match(line)
            if m:
                try:
                    return data.run_id(self.root, Path(m.group(1).strip()))
                except ValueError:
                    return None
        return None

    def _watch(self, job_id: str, proc: subprocess.Popen, poll: float = 0.5) -> None:
        """Pick up the run id from the log as soon as the CLI prints it, then
        record how the CLI exited."""
        while True:
            try:
                rc = proc.wait(timeout=poll)
                break
            except subprocess.TimeoutExpired:
                rc = None
            with self._lock:
                need = self._jobs[job_id].get("run_id") is None
            if need and (rid := self.run_id_from_log(job_id)):
                with self._lock:
                    self._jobs[job_id]["run_id"] = rid
                    self._save(self._jobs[job_id])
        with self._lock:
            j = self._jobs[job_id]
            self._procs.pop(job_id, None)
            if j.get("run_id") is None:
                j["run_id"] = self.run_id_from_log(job_id)
            if j["state"] == "cancelling":
                state = "cancelled"
            else:
                # rc 1 = finished with engine warnings; the report still exists
                state = "done" if rc == 0 else ("done_with_errors" if rc == 1 else "failed")
            j.update(state=state, returncode=rc, finished_utc=_now())
            self._save(j)
            self._schedule()

    def _stop(self, proc: subprocess.Popen) -> None:
        """SIGINT first: the CLI kills the engine it is running (its own
        process group), writes usage and status, then exits."""
        for sig, wait in ((signal.SIGINT, self.cancel_grace), (signal.SIGTERM, 10),
                          (signal.SIGKILL, 5)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                return
            try:
                proc.wait(timeout=wait)
                return
            except subprocess.TimeoutExpired:
                continue
