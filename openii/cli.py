"""CLI: bin/run run|report|profiles."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import report as report_mod
from .common import (
    REASONING_LEVELS,
    RESULTS_DIR,
    ConfigError,
    Profile,
    read_json,
    run_dir_for,
    write_json,
)
from .prefetch import prefetch, recorded_revisions
from .runners import RUNNERS
from .tiers import TIERS, get_tier


def latest_run_dir() -> Path | None:
    runs = [p for p in RESULTS_DIR.glob("*/*/*") if p.is_dir()]
    return max(runs, key=lambda p: p.stat().st_mtime) if runs else None


ENGINES = ["lm", "swe", "tau3", "terminal"]

HEARTBEAT_SECONDS = 15


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunStatus:
    """<run>/status.json: state, current engine, live token counts and a
    heartbeat, so the web UI (or anyone) can monitor a run in progress, even
    one started from the command line."""

    def __init__(self, out: Path, engines: list[str], meter=None):
        self.path = out / "status.json"
        self.meter = meter
        self.d = {"state": "running", "engines": engines, "engine": None,
                  "engines_done": [], "engines_failed": {}, "pid": os.getpid(),
                  "started_utc": _now(), "finished_utc": None}
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def write(self, **kw) -> None:
        with self._lock:
            self.d.update(kw)
            self.d["updated_utc"] = _now()
            if self.meter is not None:
                self.d["usage"] = self.meter.summary()
            try:
                write_json(self.path, self.d)
            except OSError:
                pass  # monitoring must never break a run

    def start(self) -> RunStatus:
        self.write()

        def beat():
            while not self._stop.wait(HEARTBEAT_SECONDS):
                self.write()
        threading.Thread(target=beat, daemon=True).start()
        return self

    def finish(self, state: str) -> None:
        self._stop.set()
        self.write(state=state, engine=None, finished_utc=_now())


def _resume_dir(path: str, prof: Profile, tier_name: str) -> tuple[Path, dict]:
    """An existing run dir to add to; its profile/tier/reasoning must match."""
    out = Path(path).expanduser().resolve()
    cfgp = out / "run_config.json"
    if not cfgp.exists():
        raise ConfigError(f"--run-dir {out}: no run_config.json (not an OpenII run dir)")
    old = read_json(cfgp)
    want = {"profile": prof.name, "model": prof.model, "tier": tier_name,
            "reasoning": prof.reasoning.describe()}
    have = {k: old.get(k) for k in want}
    if have["reasoning"] is None and not prof.reasoning.on:
        have["reasoning"] = want["reasoning"]  # pre-reasoning runs were "off"
    diff = {k: (have[k], want[k]) for k in want if have[k] != want[k]}
    if diff:
        raise ConfigError(
            f"--run-dir {out} was made with different settings "
            f"(run dir vs now): {diff}"
        )
    return out, old


def cmd_run(args) -> int:
    tier = get_tier(args.tier)

    if args.profile:
        prof = Profile.load(args.profile)
    elif args.base_url and args.model:
        prof = Profile.adhoc(args.label or args.model, args.base_url, args.model,
                             args.api_key_env, args.reasoning_style, args.ca_bundle)
    else:
        print("error: give --profile NAME or --base-url/--model [--api-key-env]", file=sys.stderr)
        return 2
    prof.with_reasoning(args.reasoning)
    prof.timeout_scale = args.timeout_scale
    prof.offline = args.offline

    engines = list(ENGINES)
    if args.only:
        wanted = {e.strip() for e in args.only.split(",") if e.strip()}
        bad = wanted - set(engines)
        if bad:
            print(f"error: unknown engines {sorted(bad)} (have: {engines})", file=sys.stderr)
            return 2
        engines = [e for e in engines if e in wanted]

    if args.run_dir:
        out, old_cfg = _resume_dir(args.run_dir, prof, tier.name)
        all_engines = [e for e in ENGINES if e in set(old_cfg.get("engines", [])) | set(engines)]
        print(f"[openii] resuming in {out} (finished tasks/domains are kept)")
    else:
        out = run_dir_for(prof.name, tier.name, prof.reasoning.level)
        all_engines = engines

    cfg = {
        "profile": prof.name,
        "label": prof.label,
        "base_url": prof.base_url,
        "model": prof.model,
        "tier": tier.name,
        "reasoning": prof.reasoning.describe(),
        "reasoning_request_fields": prof.reasoning.extra(),
        "reasoning_style": prof.reasoning.style,
        # the variable's name only (never the key), so a resume can reuse it
        "api_key_env": prof.api_key_env,
        "engines": all_engines,
        "concurrency": prof.concurrency,
        "notes": prof.notes,
        "offline": prof.offline,
        "datasets": recorded_revisions(),
    }
    write_json(out / "run_config.json", cfg)
    print(f"[openii] run dir: {out}")
    print(f"[openii] reasoning: {prof.reasoning.describe()}")

    meter = None
    if not args.no_meter:
        from .common import _merged_ca_bundle
        from .meter import Meter
        meter = Meter(prof.base_root,
                      _merged_ca_bundle(prof.ca_bundle) if prof.ca_bundle else None,
                      timeout=max(prof.timeout(k) for k in ("lm_task", "tau3_domain"))).start()
        print(f"[openii] metering tokens/latency via 127.0.0.1:{meter.port}")

    failures: list[str] = []
    wall: dict[str, float] = {}
    status = RunStatus(out, engines, meter).start()
    final_state = "cancelled"
    try:
        for name in engines:
            runner = RUNNERS[name]
            print(f"\n[openii] === {name} ===")
            status.write(engine=name)
            t0 = time.monotonic()
            try:
                runner.run(prof.via(meter.url(name)) if meter else prof, tier, out)
                status.d["engines_done"].append(name)
            except Exception as e:  # keep going; report marks what's missing
                failures.append(f"{name}: {e}")
                status.d["engines_failed"][name] = str(e)
                print(f"[openii] {name} FAILED: {e}", file=sys.stderr)
            wall[name] = time.monotonic() - t0
        final_state = "done_with_errors" if failures else "done"
    finally:
        if meter:
            meter.save(out, wall)
            meter.stop()
        status.meter = None
        status.finish(final_state)

    data = report_mod.compute(out)
    rp = report_mod.write_report(out, prof.label, tier.name, data, cfg)
    write_json(out / "index.json", data)
    print(f"\n[openii] report: {rp}")
    if failures:
        print("[openii] warnings:", *failures, sep="\n  ")
        return 1
    return 0


def cmd_prefetch(args) -> int:
    tier = get_tier(args.tier)
    prof = Profile.load(args.profile) if args.profile else None
    engines = [e.strip() for e in args.only.split(",")] if args.only else list(ENGINES)
    res = prefetch(tier, prof, engines, args.swe_images)
    return 1 if res["failures"] else 0


def cmd_report(args) -> int:
    if args.run_dir:
        out = Path(args.run_dir).expanduser().resolve()
    else:
        out = latest_run_dir()
        if out is None:
            print("no runs found under", RESULTS_DIR, file=sys.stderr)
            return 1
    cfg = read_json(out / "run_config.json") if (out / "run_config.json").exists() else {}
    label = cfg.get("label", out.parts[-3] if len(out.parts) >= 3 else out.name)
    tier = cfg.get("tier", out.parts[-2] if len(out.parts) >= 2 else "?")
    data = report_mod.compute(out)
    rp = report_mod.write_report(out, label, tier, data, cfg)
    write_json(out / "index.json", data)
    print(f"[openii] re-scored: {rp}")
    ii = data["intelligence_index"]
    if ii is not None:
        print(f"[openii] Intelligence Index: {ii}")
    for v in data["indices"].values():
        if v["score"] is not None:
            print(f"[openii] {v['label']}: {v['score']}")
    return 0


def cmd_profiles(args) -> int:
    import yaml

    from .common import PROFILES_DIR
    for p in sorted(PROFILES_DIR.glob("*.yaml")):
        d = yaml.safe_load(p.read_text())
        print(f"{p.stem:20s} {d.get('label', '')}  (model: {d.get('model')})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="openii", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run a tier against a model endpoint")
    r.add_argument("--profile", help="profile name (profiles/<name>.yaml)")
    r.add_argument("--base-url", help="ad-hoc: FULL chat-completions URL")
    r.add_argument("--model", help="ad-hoc: model id at the endpoint")
    r.add_argument("--api-key-env", help="ad-hoc: env var holding the API key "
                   "(omit for an endpoint that needs none)")
    r.add_argument("--label", help="ad-hoc: display name for the run")
    r.add_argument("--tier", default="standard", choices=sorted(TIERS))
    r.add_argument("--only", help="comma list of engines: lm,swe,tau3,terminal")
    r.add_argument("--reasoning", choices=REASONING_LEVELS,
                   help="reasoning level for the model under test (default: "
                        "the profile's reasoning.default, else off)")
    r.add_argument("--run-dir",
                   help="add to an existing run dir instead of starting a new one "
                        "(re-runs only what is missing; same profile/tier/reasoning)")
    r.add_argument("--reasoning-style", choices=["qwen", "openai", "none"],
                   help="ad-hoc: how the endpoint switches reasoning "
                        "(default: qwen if the model id contains 'qwen', else none)")
    r.add_argument("--ca-bundle", help="ad-hoc: extra CA certificate (PEM) to trust")
    r.add_argument("--offline", action="store_true",
                   help="use only locally cached HuggingFace data (run bin/prefetch first)")
    r.add_argument("--no-meter", action="store_true",
                   help="call the endpoint directly (no token/latency accounting)")
    r.add_argument("--timeout-scale", type=float, default=1.0,
                   help="multiply every engine time limit (e.g. 3 for a slow endpoint)")
    r.set_defaults(fn=cmd_run)

    pf = sub.add_parser("prefetch", help="download a tier's datasets ahead of a run")
    pf.add_argument("--tier", default="standard", choices=sorted(TIERS))
    pf.add_argument("--profile", help="profile for HF token / CA bundle (optional)")
    pf.add_argument("--only", help="comma list of engines: lm,swe,tau3,terminal")
    pf.add_argument("--swe-images", action="store_true",
                    help="also pull the tier's SWE-bench Docker images (large)")
    pf.set_defaults(fn=cmd_prefetch)

    p = sub.add_parser("report", help="re-score a finished run (no API calls)")
    p.add_argument("run_dir", nargs="?", help="run dir (default: most recent)")
    p.set_defaults(fn=cmd_report)

    pl = sub.add_parser("profiles", help="list available profiles")
    pl.set_defaults(fn=cmd_profiles)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
