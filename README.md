# OpenII: Open Intelligence Index

One `git pull`, one profile, one command: a detailed report with a composite
Intelligence Index (Artificial Analysis-style, logit-normalised, geometric mean)
plus six industry capability indexes (Finance & Accounting, Strategy & Ops,
Legal, Healthcare & Medical, Engineering, Economics) using AA's published
component weightings with local, reproducible substitute benchmarks.

> **Run it on a disposable host.** HumanEval executes model-written code
> in-process on the eval host (that is how the benchmark scores). SWE-bench
> agents and Terminal-Bench tasks run inside Docker containers, but they still
> need a working Docker daemon on the host. Use a dedicated VM or container
> host with no access to anything you care about.

## Quick start

```bash
git clone <repo-url> openii && cd openii
bin/setup.sh                                  # one-time: engines + venvs (pinned)
cp profiles/example.yaml profiles/my-model.yaml   # then edit it (git-ignored)
export MY_MODEL_API_KEY=sk-...                # bearer token for the profile's model
bin/run --profile my-model --tier smoke       # sanity check + rough numbers
bin/run --profile my-model --tier standard    # the quoted number
bin/run --profile my-model --tier standard --reasoning on   # same, thinking enabled
bin/report                                    # re-score the newest run (no API calls)
```

Ad-hoc endpoint (no profile file needed):

```bash
bin/run --base-url http://10.0.0.5:8000/v1/chat/completions --model my-model \
        --api-key-env MY_KEY --label my-model --tier smoke
```

Ad-hoc runs also take `--reasoning-style qwen|openai|none` and `--ca-bundle`.

Reports land in `results/<profile>/<tier>/<timestamp>_reasoning-<level>/`:
`report.md` (human), `index.json` (machine).

## Model profiles

`profiles/<name>.yaml` holds everything a model needs. Only
`profiles/example.yaml` is tracked in git; every other profile is ignored, so
endpoints, internal hostnames and keys stay out of the repository.

```yaml
name: my-model
label: my-model (27B, internal gateway)
base_url: https://host/v1/chat/completions   # FULL chat-completions URL
model: my-model
api_key_env: MY_MODEL_API_KEY      # env var holding the bearer token
ca_bundle: /path/to/root.pem       # optional; for MITM-inspected networks
reasoning:
  style: qwen                      # qwen | openai | none | custom
  default: off                     # level used when --reasoning is not given
  max_tokens: 16384                # lm-task generation budget when reasoning is on
concurrency: 4
gen_cap: 4096                      # optional; clamp generation (gateway timeouts)
```

Older profiles with `thinking_disable: {...}` still work (treated as a custom
style with only an `off` level).

## Reasoning levels

`--reasoning LEVEL` (or `reasoning.default` in the profile) sets how much the
model under test thinks. Levels: `off`, `on`, `minimal`, `low`, `medium`,
`high`. Which ones a model supports depends on the style:

| Style | Request fields sent | Levels |
|---|---|---|
| `qwen` | `chat_template_kwargs: {enable_thinking: true/false}` (vLLM, SGLang) | off, on |
| `openai` | `reasoning_effort: <level>` (OpenAI reasoning models, gpt-oss on vLLM) | on (= medium), minimal, low, medium, high |
| `none` | nothing | off |
| `custom` | whatever you list per level under `reasoning.levels` | the levels you list |

What changes when reasoning is on:

- **lm tasks**: every task gets `reasoning.max_tokens` as its generation budget
  (thinking tokens count against it, and task defaults of 128-1024 tokens would
  cut the answer off) and task stop sequences are dropped (servers apply them
  to the thinking text too). `gen_cap` still clamps the budget, and OpenII
  warns when it does. If the server returns thinking inline in `content`
  rather than in a separate field, set `reasoning.think_end_token: "</think>"`.
- **SWE-bench, Terminal-Bench, tau2 agent**: the reasoning fields are added to
  every request the agent makes.
- **tau2 user simulator and judges** always run with reasoning off (where the
  style supports it), so results at different levels differ only in the agent.

Reasoning runs take much longer and generate far more tokens. Gateways that
time out non-streamed responses (the reason `gen_cap` exists) will hit that
limit sooner. Scores at different reasoning levels are not directly
comparable; each level gets its own run directory.

## What runs

| Component | Engine | Standard tier (samples) |
|---|---|---|
| Math | aime24, aime25, minerva_math | 25 + 25 + up to 500 per subject (7 subjects, so up to 3,500) |
| Expert knowledge | gpqa_diamond_cot_n_shot | 198 |
| Reasoning | bbh_fewshot | up to 300 per subtask (27 subtasks: several thousand samples) |
| Coding | humaneval | 164 |
| Instruction following | ifeval (leaderboard_instruction_following) | 400 |
| Agentic coding | SWE-bench Lite (mini-swe-agent in per-instance Docker) | 100 (fixed id list) |
| Tool use / agentic | tau2-bench (tau3) airline + retail | 50 + 50 |
| Terminal agency | Terminal-Bench (terminus-2) | 10 (fixed task list) |
| Domain knowledge | generative MMLU subjects (business, law, health, engineering, economics) | up to 150 each |
| Non-hallucination | abstention probe (custom: 24 made-up + 24 answerable questions) | 48 |
| Long context | longbench (hotpotqa + 2wikimqa, generative F1) | 50 + 50 |

`limit` in `openii/tiers.py` applies per subtask for group tasks
(minerva_math, bbh_fewshot), so group totals are larger than the limit.

Industry indexes apply AA's published weights (see `weights.yaml`, source:
https://artificialanalysis.ai/methodology/capability-indexes) over the
components above. AA's proprietary component benchmarks are substituted 1:1
with the equivalents listed in `weights.yaml` (documented per component).

### Abstention probe

Half the questions refer to things that do not exist (the model should answer
`unknown`); half are well-established facts (the model should answer, and
correctly). The score is balanced accuracy, so a model that always says
`unknown` scores 50%, and 50% is the scoring floor for this benchmark.

## Index math

Per benchmark, accuracy `p` is mapped to 0-100 on a logit scale between a
floor (0 points) and an anchor (100 points):

    score = clip(100 * (logit(p) - logit(floor)) / (logit(anchor) - logit(floor)), 0, 100)

- anchor = 0.99 (`score_anchor`).
- floor = chance level for multiple-choice benchmarks (25% for GPQA and MMLU,
  50% for the balanced abstention probe), else `score_floor` (1%).

Intelligence Index = geometric mean of its components. Industry index =
weighted mean of its components with AA weights (re-normalised over the
components actually run).

AA's own formula, `clip(logit(p) / logit(0.99))`, is the special case
floor = 50%: every accuracy at or below 50% scores 0, and because the index is
a geometric mean, one weak component (AIME, SWE-bench or Terminal-Bench on a
mid-size model) pulls the whole index to about 0. To reproduce it anyway, set
`score_floor: 0.5` and remove the `chance` block in `weights.yaml`.
`score_mode: linear` gives a straight-line scale with the same floors.

## Re-running and resuming

- `bin/run --only lm,tau3` runs a subset of engines (into a new run dir).
- `bin/run ... --run-dir results/<profile>/<tier>/<run>` adds to an existing
  run instead: finished lm tasks, tau2 domains and SWE-bench instances are
  kept and only what is missing runs. Profile, model, tier and reasoning level
  must match the original run. Delete `<run>/<engine>.json` to redo an engine
  from scratch.
- `bin/report [run_dir]` re-scores from raw outputs with no API calls (the
  newest run by default).

## Notes

- Chat-completions-only endpoints are first-class: every lm-eval component is
  a generative task (loglikelihood/MCQ tasks need logprobs, which such
  endpoints don't expose).
- Reproducible inputs: fixed sample limits, fixed SWE-bench id list, fixed
  Terminal-Bench task list, tau2 seed 300, temperature 0 in every engine
  (lm-eval, mini-swe-agent, tau2 agent/user/judges, terminus-2). Server-side
  batching can still cause small run-to-run differences.
- SWE-bench agents run through `mini-extra swebench`: each instance runs in
  its official SWE-bench Docker image (the same environment the evaluation
  uses), with a 100-step limit. The images are pulled from Docker Hub.
- The tau2-bench NL-assertion judge honours `TAU2_NL_JUDGE_MODEL` and
  `TAU2_NL_JUDGE_ARGS` (a local patch, `bin/patch_tau2.py`, applied by
  `setup.sh`) so all judge roles run on the profile's endpoint.
- Terminal-Bench runs terminus-2 through a small subclass
  (`openii/tb_agent.py`) that adds the reasoning fields to its requests.

## Tests

Offline unit tests for scoring, result parsers, command construction and the
CLI (no endpoint, no Docker):

```bash
uv run --no-project --with pytest --with pyyaml --with datasets pytest -q
```

Lint: `uvx ruff check .`. CI runs both on every push
(`.github/workflows/tests.yml`).
