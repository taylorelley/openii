#!/usr/bin/env bash
# One-time provisioning of OpenII engines. Idempotent: re-runs are no-ops
# where the pinned state already exists.
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
cd "$ROOT"
PY=3.12

# pinned upstreams (commits verified working with this suite on 2026-11-30)
HARNESS_REPO=https://github.com/eleutherai/lm-evaluation-harness
HARNESS_COMMIT=d6de81643928d653435c431bae19945d41d32520
TAU2_REPO=https://github.com/sierra-research/tau2-bench
TAU2_COMMIT=768f3d8fe8528b4f32a5096f9ed008ae50f48ead
SWEBENCH_VERSION=5.0.2
MINI_SWE_AGENT_VERSION=2.4.6

command -v uv >/dev/null || { echo "uv is required (https://docs.astral.sh/uv/)"; exit 1; }
command -v git >/dev/null || { echo "git is required"; exit 1; }
command -v docker >/dev/null && DOCKER=1 || { echo "WARNING: docker not found — SWE-bench eval and Terminal-Bench scoring will not work until it is."; DOCKER=0; }

echo "==> orchestrator venv"
uv venv --python "$PY" .venv
uv pip install -p .venv "pyyaml" "requests" "rich" "datasets"

pin_git_repo() { # $1 dir $2 url $3 commit
  local dir=$1 url=$2 commit=$3
  if [ -d "$dir/.git" ]; then
    (cd "$dir" && git fetch -q origin "$commit" && git checkout -q "$commit")
  else
    git clone -q --filter=blob:none "$url" "$dir"
    (cd "$dir" && git checkout -q "$commit")
  fi
}

echo "==> lm-evaluation-harness @ $HARNESS_COMMIT"
pin_git_repo vendor/lm-evaluation-harness "$HARNESS_REPO" "$HARNESS_COMMIT"
# extras: hf (hub datasets), api (local-chat-completions), math (minerva
# math_verify), ifeval (leaderboard_instruction_following), longbench
# (longbench_hotpotqa/2wikimqa scorers).
(cd vendor/lm-evaluation-harness && uv venv --python "$PY" .venv \
  && uv pip install -q -e ".[hf,api,math,ifeval,longbench]")

echo "==> tau2-bench @ $TAU2_COMMIT"
pin_git_repo vendor/tau2-bench "$TAU2_REPO" "$TAU2_COMMIT"
# local patch: make the hardcoded NL-assertion judge honor TAU2_NL_JUDGE_MODEL
.venv/bin/python - "$ROOT/vendor/tau2-bench" <<'EOF'
import pathlib, sys
p = pathlib.Path(sys.argv[1]) / "src/tau2/evaluator/evaluator_nl_assertions.py"
t = p.read_text()
if "TAU2_NL_JUDGE_MODEL" not in t:
    t = t.replace(
        "model=DEFAULT_LLM_NL_ASSERTIONS,",
        'model=os.environ.get("TAU2_NL_JUDGE_MODEL", DEFAULT_LLM_NL_ASSERTIONS),',
        1,
    )
    if "\nimport os\n" not in t.splitlines(keepends=True)[1:3].__str__() and t.startswith("import json\n"):
        t = t.replace("import json\n", "import json\nimport os\n", 1)
    p.write_text(t)
    print("    patched evaluator_nl_assertions.py (TAU2_NL_JUDGE_MODEL)")
else:
    print("    patch already applied")
EOF
(cd vendor/tau2-bench && uv sync)

echo "==> swe-bench ($SWEBENCH_VERSION) + mini-swe-agent ($MINI_SWE_AGENT_VERSION)"
uv venv --python "$PY" vendor/swe-bench/.venv
uv pip install -p vendor/swe-bench/.venv \
  "swebench==$SWEBENCH_VERSION" "mini-swe-agent==$MINI_SWE_AGENT_VERSION"

echo "==> terminal-bench"
uv venv --python "$PY" vendor/terminal-bench/.venv
uv pip install -p vendor/terminal-bench/.venv "terminal-bench==0.2.18"

echo "==> fixed SWE-bench instance list (committed; refresh if missing)"
vendor/swe-bench/.venv/bin/python -m openii.provision

echo
echo "setup complete."
[ "$DOCKER" = 1 ] || echo "(docker missing — see warning above)"
