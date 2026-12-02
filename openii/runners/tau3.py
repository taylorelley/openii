"""tau2-bench (tau3) runner: agent + user + judge all on the profile endpoint."""

from __future__ import annotations

import json
from pathlib import Path

from ..common import ROOT, Profile, ensure_bin, read_json, sh, write_json

TAU2 = ROOT / "vendor" / "tau2-bench"
CLI = TAU2 / ".venv" / "bin" / "tau2"
SEED = 300  # tau2 default seed; fixed for reproducibility

NAME = "tau3"


def _env(profile: Profile) -> dict:
    env = profile.env()
    env["OPENAI_API_BASE"] = profile.base_root  # litellm root, not full URL
    env["OPENAI_BASE_URL"] = profile.base_root
    env["TAU2_NL_JUDGE_MODEL"] = profile.litellm_model
    return env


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


def run(profile: Profile, tier, out: Path) -> None:
    ensure_bin(CLI)
    env = _env(profile)
    by_domain: dict[str, dict] = {}
    all_rewards: list[float] = []
    for domain, n in tier.tau3.items():
        save_to = out / NAME / domain
        print(f"[tau3] domain={domain} tasks={n}")
        cmd = [
            str(CLI), "run",
            "--benchmark", "none",
            "--domain", domain,
            "--agent-llm", profile.litellm_model,
            "--user-llm", profile.litellm_model,
            "--communicate-judge", json.dumps({"model": profile.litellm_model}),
            "--num-tasks", str(n),
            "--seed", str(SEED),
            "--num-trials", "1",
            "--save-to", str(save_to),
        ]
        r = sh(cmd, cwd=TAU2, env=env, log=out / NAME / f"{domain}.log")
        if r.returncode != 0:
            raise RuntimeError(f"tau2 failed on {domain} (rc={r.returncode}); see {domain}.log")
        p1, n_sims, per_task = _pass1(read_json(save_to / "results.json"))
        by_domain[domain] = {"pass1": p1, "n": n_sims, "per_task": per_task}
        all_rewards.extend(t["reward"] for t in per_task)
        print(f"[tau3]   {domain}: Pass^1={p1:.3f} ({n_sims} sims)")

    value = sum(all_rewards) / len(all_rewards)
    write_json(out / f"{NAME}.json", {
        "engine": NAME,
        "benchmarks": {
            NAME: {
                "value": value,
                "n": len(all_rewards),
                "detail": {
                    "metric": "Pass^1 (mean task reward across domains)",
                    "by_domain": by_domain,
                    "seed": SEED,
                },
            }
        },
    })
