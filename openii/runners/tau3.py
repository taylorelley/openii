"""tau2-bench (tau3) runner: agent + user + judge all on the profile endpoint."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ..common import ROOT, Profile, ensure_bin, read_json, sh, timeout_msg, write_json

TAU2 = ROOT / "vendor" / "tau2-bench"
CLI = TAU2 / ".venv" / "bin" / "tau2"
SEED = 300  # tau2 default seed; fixed for reproducibility

NAME = "tau3"


def _llm_args(extra: dict) -> dict:
    """litellm kwargs: greedy decoding + reasoning fields as extra_body."""
    args: dict = {"temperature": 0.0}
    if extra:
        args["extra_body"] = extra
    return args


def _env(profile: Profile) -> dict:
    env = profile.env()
    env["OPENAI_API_BASE"] = profile.base_root  # litellm root, not full URL
    env["OPENAI_BASE_URL"] = profile.base_root
    # NL-assertion judge (setup.sh patch): same endpoint, reasoning off. Its
    # upstream default args ({"reasoning_effort": "low"}) target OpenAI.
    env["TAU2_NL_JUDGE_MODEL"] = profile.litellm_model
    env["TAU2_NL_JUDGE_ARGS"] = json.dumps(_llm_args(profile.reasoning.aux_extra()))
    return env


def _cmd(profile: Profile, domain: str, n: int, save_to: Path) -> list[str]:
    """Only the agent under test gets the run's reasoning level; the user
    simulator and judges run with reasoning off so scores across reasoning
    levels differ only in the agent."""
    aux = _llm_args(profile.reasoning.aux_extra())
    return [
        str(CLI), "run",
        "--benchmark", "none",
        "--domain", domain,
        "--agent-llm", profile.litellm_model,
        "--agent-llm-args", json.dumps(_llm_args(profile.reasoning.extra())),
        "--user-llm", profile.litellm_model,
        "--user-llm-args", json.dumps(aux),
        "--communicate-judge", json.dumps({"model": profile.litellm_model,
                                           "model_args": aux}),
        "--num-tasks", str(n),
        "--seed", str(SEED),
        "--num-trials", "1",
        "--save-to", str(save_to),
    ]


def _pass1(results: dict) -> tuple[float, int, list]:
    sims = results.get("simulations", [])
    if not sims:
        raise RuntimeError("tau2 results.json has no simulations")
    # A simulation with no reward (crash, early termination) counts as 0 and
    # stays paired with its own task id.
    per_task = []
    for s in sims:
        r = (s.get("reward_info") or {}).get("reward")
        per_task.append({
            "task": s.get("task_id"),
            "reward": float(r) if r is not None else 0.0,
            "reward_missing": r is None,
            "termination": s.get("termination_reason"),
        })
    rewards = [t["reward"] for t in per_task]
    return sum(rewards) / len(rewards), len(rewards), per_task


def _stderr(xs: list[float]) -> float | None:
    """Standard error of the mean task reward (rewards can be fractional)."""
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return (var / len(xs)) ** 0.5


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(CLI)
    if not tier.tau3:
        return
    env = _env(profile)
    # Resume: keep domains already scored in <run>/tau3.json.
    prev = out / f"{NAME}.json"
    by_domain: dict[str, dict] = {}
    if prev.exists():
        old = read_json(prev).get("benchmarks", {}).get(NAME, {})
        by_domain = {d: v for d, v in old.get("detail", {}).get("by_domain", {}).items()
                     if d in tier.tau3}
    failures: list[str] = []
    for domain, n in tier.tau3.items():
        if domain in by_domain:
            print(f"[tau3] domain={domain}: already done, skipping")
            continue
        save_to = out / NAME / domain
        print(f"[tau3] domain={domain} tasks={n}")
        limit = profile.timeout("tau3_domain")
        r = sh(_cmd(profile, domain, n, save_to), cwd=TAU2, env=env,
               log=out / NAME / f"{domain}.log", timeout=limit)
        try:
            if r.returncode != 0:
                raise RuntimeError(f"{timeout_msg(r, limit)}; see {domain}.log")
            p1, n_sims, per_task = _pass1(read_json(save_to / "results.json"))
        except (RuntimeError, FileNotFoundError) as e:
            failures.append(f"{domain}: {e}")
            print(f"[tau3]   {domain} FAILED: {e}", file=sys.stderr)
            continue
        by_domain[domain] = {"pass1": p1, "n": n_sims, "per_task": per_task}
        print(f"[tau3]   {domain}: Pass^1={p1:.3f} ({n_sims} sims)")

    if by_domain:
        all_rewards = [t["reward"] for d in by_domain.values() for t in d["per_task"]]
        write_json(prev, {
            "engine": NAME,
            "benchmarks": {
                NAME: {
                    "value": sum(all_rewards) / len(all_rewards),
                    "n": len(all_rewards),
                    "stderr": _stderr(all_rewards),
                    "detail": {
                        "metric": "Pass^1 (mean task reward across domains)",
                        "by_domain": by_domain,
                        "domains_missing": sorted(set(tier.tau3) - set(by_domain)),
                        "seed": SEED,
                    },
                }
            },
        })
    if failures:
        raise RuntimeError(f"tau2 failed on {len(failures)} domain(s): {failures}")
