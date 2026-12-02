"""CLI: bin/run run|report|profiles."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .common import (
    RESULTS_DIR,
    ConfigError,
    Profile,
    read_json,
    run_dir_for,
    write_json,
)
from .tiers import TIERS, get_tier
from . import report as report_mod
from .runners import RUNNERS


def latest_run_dir() -> Path | None:
    runs = [p for p in RESULTS_DIR.glob("*/*/*") if p.is_dir()]
    return max(runs, key=lambda p: p.stat().st_mtime) if runs else None


def cmd_run(args) -> int:
    tier = get_tier(args.tier)

    if args.profile:
        prof = Profile.load(args.profile)
    elif args.base_url and args.model:
        prof = Profile.adhoc(args.label or args.model, args.base_url, args.model, args.api_key_env)
    else:
        print("error: give --profile NAME or --base-url/--model/--api-key-env", file=sys.stderr)
        return 2

    out = run_dir_for(prof.name, tier.name)
    engines = ["lm", "swe", "tau3", "terminal"]
    if args.only:
        wanted = {e.strip() for e in args.only.split(",") if e.strip()}
        bad = wanted - set(engines)
        if bad:
            print(f"error: unknown engines {sorted(bad)} (have: {engines})", file=sys.stderr)
            return 2
        engines = [e for e in engines if e in wanted]

    cfg = {
        "profile": prof.name,
        "label": prof.label,
        "base_url": prof.base_url,
        "model": prof.model,
        "tier": tier.name,
        "engines": engines,
        "concurrency": prof.concurrency,
        "notes": prof.notes,
    }
    write_json(out / "run_config.json", cfg)
    print(f"[openii] run dir: {out}")

    failures: list[str] = []
    for name in engines:
        runner = RUNNERS[name]
        print(f"\n[openii] === {name} ===")
        try:
            runner.run(prof, tier, out)
        except Exception as e:  # keep going; report marks what's missing
            failures.append(f"{name}: {e}")
            print(f"[openii] {name} FAILED: {e}", file=sys.stderr)

    data = report_mod.compute(out)
    rp = report_mod.write_report(out, prof.label, tier.name, data, cfg)
    write_json(out / "index.json", data)
    print(f"\n[openii] report: {rp}")
    if failures:
        print("[openii] warnings:", *failures, sep="\n  ")
        return 1
    return 0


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
    for k, v in data["indices"].items():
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
    r.add_argument("--api-key-env", help="ad-hoc: env var holding the API key")
    r.add_argument("--label", help="ad-hoc: display name for the run")
    r.add_argument("--tier", default="standard", choices=sorted(TIERS))
    r.add_argument("--only", help="comma list of engines: lm,swe,tau3,terminal")
    r.set_defaults(fn=cmd_run)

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
