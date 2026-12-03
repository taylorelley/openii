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
uv venv --allow-existing --python "$PY" .venv
uv pip install -p .venv -e ".[test]"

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
# extras: api (local-chat-completions), math (minerva math_verify), ifeval
# (leaderboard_instruction_following), longbench (longbench_hotpotqa/2wikimqa
# scorers). No `hf` extra: OpenII only calls models over an API (chat
# completions use no local tokenizer), and `hf` pulls torch + CUDA (~5 GB).
(cd vendor/lm-evaluation-harness && uv venv --allow-existing --python "$PY" .venv \
  && uv pip install -q -e ".[api,math,ifeval,longbench]")

echo "==> tau2-bench @ $TAU2_COMMIT"
pin_git_repo vendor/tau2-bench "$TAU2_REPO" "$TAU2_COMMIT"
# local patch: make the hardcoded NL-assertion judge honor TAU2_NL_JUDGE_MODEL
# and TAU2_NL_JUDGE_ARGS (JSON litellm kwargs; upstream sends OpenAI-only
# {"reasoning_effort": "low"}). Each edit is applied once, independently.
.venv/bin/python bin/patch_tau2.py "$ROOT/vendor/tau2-bench"
(cd vendor/tau2-bench && uv sync)

echo "==> swe-bench ($SWEBENCH_VERSION) + mini-swe-agent ($MINI_SWE_AGENT_VERSION)"
uv venv --allow-existing --python "$PY" vendor/swe-bench/.venv
uv pip install -p vendor/swe-bench/.venv \
  "swebench==$SWEBENCH_VERSION" "mini-swe-agent==$MINI_SWE_AGENT_VERSION"

echo "==> terminal-bench"
uv venv --allow-existing --python "$PY" vendor/terminal-bench/.venv
uv pip install -p vendor/terminal-bench/.venv "terminal-bench==0.2.18"

echo "==> fixed SWE-bench instance list (committed; refresh if missing)"
vendor/swe-bench/.venv/bin/python -m openii.provision

# ---------------------------------------------------------------------------
# Hugging Face token: GPQA Diamond is a gated dataset. The token is saved
# where the hub looks for it (~/.cache/huggingface/token, mode 0600); runs
# pass it to the engines as HF_TOKEN. An exported HF_TOKEN takes precedence.
# Non-interactive setups (Docker build, CI, OPENII_SETUP_NONINTERACTIVE=1)
# skip the prompt.
echo "==> Hugging Face token (gated GPQA Diamond dataset)"
HFPY=vendor/lm-evaluation-harness/.venv/bin/python
hf_rc=0; "$HFPY" bin/hf_token.py check || hf_rc=$?
if [ "$hf_rc" = 3 ] || [ "$hf_rc" = 2 ]; then
  if [ -t 0 ] && [ -z "${OPENII_SETUP_NONINTERACTIVE:-}" ]; then
    cat <<'EOF'
  GPQA Diamond is gated on Hugging Face. To include it in runs:
    1. Sign in at https://huggingface.co and accept the dataset's terms at
       https://huggingface.co/datasets/Idavidrein/gpqa
    2. Create a "Read" token at https://huggingface.co/settings/tokens
  Paste the token below (input is hidden), or press Enter to skip.
EOF
    hf_tok=""
    read -rsp "  Hugging Face token: " hf_tok || hf_tok=""
    echo
    if [ -n "$hf_tok" ]; then
      save_rc=0
      OPENII_HF_TOKEN_INPUT="$hf_tok" "$HFPY" bin/hf_token.py save || save_rc=$?
      # An exported HF_TOKEN takes precedence over the saved one. If it was
      # the rejected token, drop it for the rest of setup (so prefetch uses
      # the replacement) and tell the user to fix their shell.
      if [ "$save_rc" != 2 ] && [ -n "${HF_TOKEN:-}" ]; then
        unset HF_TOKEN
        echo "  NOTE: your shell exports a rejected HF_TOKEN, which overrides the saved"
        echo "  token. Run 'unset HF_TOKEN' (and remove it from your shell profile), or"
        echo "  set it to the new token, before running bin/run or bin/webui."
      fi
    else
      echo "  skipped: GPQA Diamond will fail until a token is set (re-run bin/setup.sh)."
    fi
    unset hf_tok
  else
    echo "  no token found and no terminal to ask for one: skipped."
    echo "  GPQA Diamond needs HF_TOKEN set, or re-run bin/setup.sh in a terminal."
  fi
fi

# ---------------------------------------------------------------------------
# Prefetch: download every dataset now, so runs do not stall or time out on
# downloads. The full tier's tasks include every smaller tier's. SWE-bench
# images are pulled for the smoke tier only by default: the standard tier's
# 100 images need tens of GB (OPENII_PREFETCH_SWE_IMAGES=standard|full|none).
# OPENII_SKIP_PREFETCH=1 skips this step (the Docker image build does, as it
# has no Docker daemon and its caches are runtime volumes).
prefetch_ok=1
if [ -n "${OPENII_SKIP_PREFETCH:-}" ]; then
  echo "==> prefetch skipped (OPENII_SKIP_PREFETCH is set)"
else
  PREFETCH_TIER=${OPENII_PREFETCH_TIER:-full}
  echo "==> prefetch datasets for tier '$PREFETCH_TIER'"
  .venv/bin/python -m openii.cli prefetch --tier "$PREFETCH_TIER" || prefetch_ok=0

  SWE_IMAGES=${OPENII_PREFETCH_SWE_IMAGES:-smoke}
  if [ "$SWE_IMAGES" != none ]; then
    if [ "$DOCKER" = 1 ] && docker info >/dev/null 2>&1; then
      echo "==> SWE-bench Docker images for tier '$SWE_IMAGES'"
      .venv/bin/python -m openii.cli prefetch --tier "$SWE_IMAGES" --only swe --swe-images \
        || prefetch_ok=0
    else
      echo "==> SWE-bench Docker images skipped (Docker daemon not reachable)"
    fi
  fi
fi

echo
echo "setup complete."
[ "$DOCKER" = 1 ] || echo "(docker missing — see warning above)"
if [ "$prefetch_ok" = 0 ]; then
  echo "WARNING: some downloads failed (see [prefetch] FAILED above). Runs will"
  echo "retry them; fix the cause and re-run bin/setup.sh or bin/prefetch."
fi
