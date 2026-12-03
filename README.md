# OpenII: Open Intelligence Index

OpenII is a repeatable, open model evaluation suite.
One `git pull`, one profile, one command: a detailed report with a composite
Intelligence Index (Artificial Analysis-style, logit-normalised, geometric mean)
plus six industry capability indexes (Finance & Accounting, Strategy & Ops,
Legal, Healthcare & Medical, Engineering, Economics) using AA's published
component weightings with local, reproducible substitute benchmarks.

![OpenII web UI leaderboard comparing six example models on intelligence, output tokens and latency, with per-industry capability indexes](docs/images/webui-leaderboard.png)

<sub>The optional web UI (`bin/webui`), shown with example data.</sub>

> **Run it on a disposable host.** HumanEval executes model-written code
> (that is how the benchmark scores). SWE-bench agents and Terminal-Bench
> tasks run inside Docker containers. In the Docker setup below, the
> model-written code runs as an unprivileged user that cannot reach the Docker
> daemon; on a plain host install it runs as you. Either way it has network
> access and can see the model API key, so use a dedicated VM or container
> host with no access to anything you care about.

## Quick start

```bash
git clone <repo-url> openii && cd openii
bin/setup.sh                                  # one-time: engines, venvs, datasets (pinned)
cp profiles/example.yaml profiles/my-model.yaml   # then edit it (git-ignored)
export MY_MODEL_API_KEY=sk-...                # bearer token for the profile's model
bin/run --profile my-model --tier smoke       # sanity check + rough numbers
bin/run --profile my-model --tier standard    # the quoted number
bin/run --profile my-model --tier standard --reasoning on   # same, thinking enabled
bin/report                                    # re-score the newest run (no API calls)
bin/compare results/.../runA results/.../runB # side by side, with significance
bin/webui                                     # optional web UI: http://localhost:8765
```

Ad-hoc endpoint (no profile file needed):

```bash
bin/run --base-url http://10.0.0.5:8000/v1/chat/completions --model my-model \
        --api-key-env MY_KEY --label my-model --tier smoke
```

Leave out `--api-key-env` for an endpoint that needs no key. Ad-hoc runs also
take `--reasoning-style qwen|openai|none` and `--ca-bundle`.

Reports land in `results/<profile>/<tier>/<timestamp>_reasoning-<level>/`:
`report.md` (human), `index.json` (machine), `usage.json` (tokens/latency),
plus each engine's raw output and per-question logs.

## What the report contains

- **Indexes with 95% confidence intervals.** Each benchmark's standard error
  (from lm-eval and tau2, or an Agresti-Coull estimate for pass/fail
  benchmarks) feeds a seeded parametric bootstrap through the scoring curve
  and index formulas. Wide intervals mean the benchmark is too small to
  separate close results (Terminal-Bench has 10 tasks; AIME 25 questions).
- **Response health.** lm tasks log every question (`--log_samples`); the
  report lists tasks where replies had no content, were empty, or had no
  extractable answer. High rates usually mean a setup problem (token budget,
  reasoning output in the wrong field, answer format), not a knowledge gap.
- **Tokens and latency** per engine: requests, errors, input/output/reasoning
  tokens, latency p50/p95, wall time. Measured by a local relay that sits
  between the engines and your endpoint (`--no-meter` to bypass it).
- **SWE-bench infrastructure failures** (environment problems, not the
  model's fault) are listed in `swe.json` and printed as warnings.

## Comparing runs

`bin/compare RUN_A RUN_B [--out FILE]` re-scores both runs and shows indexes
and benchmarks side by side. A difference is marked significant when it is
larger than 1.96 times the combined standard error; with many rows, about
one in 20 is flagged by chance. It warns when the runs used different tiers
or sample sizes.

## Web UI (optional)

```bash
bin/webui                         # http://localhost:8765 (127.0.0.1 only)
bin/webui --read-only             # browse and compare only; no launching
bin/openii-docker webui          # same, in Docker (port published on 127.0.0.1)
```

A browser front end over `results/`, in the spirit of the Artificial Analysis
leaderboards:

- **Leaderboard:** Intelligence Index and the six capability indexes, ranked,
  with 95% confidence intervals; filter by tier and reasoning level, latest
  run per model or every run.
- **Analysis:** intelligence against output tokens, total tokens, latency or
  wall time (which setups give the most capability per token); a
  model-by-benchmark heatmap; each model setup's index over time, to catch
  regressions.
- **Compare:** up to six runs against a baseline, with the same
  significance test as `bin/compare`, a capability radar and per-benchmark
  differences.
- **Run detail:** every benchmark with its interval and chance floor,
  response health, tokens and latency per engine, engine logs and `report.md`.
- **New run and Monitor:** start runs (profile or ad-hoc endpoint, tier,
  reasoning level, engines, resume an unfinished run) and watch them: progress
  per engine, the step that is running, live token counts and a live log.
  Runs started with `bin/run` show up too (every run now writes
  `status.json` with a heartbeat). Runs execute one at a time and the rest
  queue (`--max-parallel N` to change); cancelling stops the running engine
  and keeps what has finished, so the run can be resumed.

Every run is re-scored with the current `weights.yaml` when shown, so old and
new runs are comparable.

How it works and what it trusts:

- The server is the Python standard library (no extra packages). The page is
  a React app prebuilt into `openii/webui/static`, so no Node is needed to
  run it. Sources are in `webui/`; after changing them, rebuild with
  `npm --prefix webui ci && npm --prefix webui run build` and commit the
  output (CI checks it is up to date). `npm --prefix webui run dev` serves a
  hot-reloading copy that talks to a running `bin/webui`.
- Design tokens live at the top of `webui/src/index.css`. The UI uses
  Instrument Serif headings, Inter for the interface,
  JetBrains Mono for figures (all SIL OFL, bundled so the UI works offline),
  one blue highlight, light and dark themes.
- A launched run is `python -m openii.cli run ...` with validated arguments,
  never a shell. Profiles name an environment variable for their key (set it
  before starting the UI); the page only shows whether it is set. An ad-hoc
  run takes the key typed into the form, or none for an unprotected
  endpoint. That key is held in memory only and reaches the CLI through its
  environment, never its arguments or a file, so it must be typed again to
  resume the run. Over plain HTTP the key crosses the network unencrypted,
  even with `--token` (it authenticates, it does not encrypt); keep the UI
  on 127.0.0.1 or put it behind HTTPS.
- The UI can start runs that execute model-written code, so it listens on
  127.0.0.1 by default. To serve it to others, use `--host 0.0.0.0 --token
  SECRET` (or `OPENII_WEBUI_TOKEN`; open `http://host:8765/?token=SECRET`
  once) and consider `--read-only`. Without a token it accepts only loopback
  `Host` headers, and every write needs a custom header, which blocks
  cross-site requests from other pages in the same browser.
- Job records and console logs are kept in `results/.webui/jobs/`.
  `--results DIR` points the UI (and the runs it starts) at another results
  directory.

## Running in Docker (Docker-in-Docker)

Everything can run in containers: an `openii` image with all engines
pre-installed, plus a private Docker-in-Docker daemon for the SWE-bench and
Terminal-Bench containers. The host needs only Docker with Compose v2.24 or
later, and must allow privileged containers (Docker-in-Docker requires it).

```bash
bin/openii-docker build                                   # once; runs setup.sh in the image
cp profiles/example.yaml profiles/my-model.yaml            # edit it
export MY_MODEL_API_KEY=sk-...
bin/openii-docker run --profile my-model --tier smoke     # results in ./results
bin/openii-docker run --profile my-model --tier smoke --reasoning on
bin/openii-docker report                                  # re-score newest run
bin/openii-docker compare results/A results/B             # compare two runs
bin/openii-docker prefetch --tier standard                # download datasets ahead
bin/openii-docker selftest                                # check the whole setup
bin/openii-docker webui                                   # web UI on http://localhost:8765
bin/openii-docker down -v                                 # stop daemon, drop its images
```

Using a published image instead of building (see `.github/workflows/publish.yml`):

```bash
export OPENII_IMAGE=ghcr.io/<owner>/openii:latest
bin/openii-docker pull
```

- `selftest` runs the unit tests, end-to-end engine tests against a fake
  model server (lm engine through the meter, a real tau2 simulation), the
  Docker plumbing each engine relies on, and the credential-isolation
  checks. It needs one small image (`alpine:3.20`) in the daemon. CI runs it
  on every push.
- **Isolation:** lm-eval (which executes HumanEval's model-written code)
  runs as the unprivileged `nobody` user with no-new-privileges. The Docker
  client certificates are mounted under `/root`, which that user cannot
  enter, so generated code cannot drive the privileged Docker-in-Docker
  daemon; the daemon's CA key is not mounted into the OpenII container at
  all. The model API key is still visible to that process (lm-eval needs
  it), and it has network access.

- `bin/openii-docker` wraps `docker compose run`. It passes through the env
  vars named by the profile's `api_key_env` and `hf_token_env` (or ad-hoc
  `--api-key-env`), so keys never go into a file. A git-ignored `.env` file
  next to `docker-compose.yml` also works.
- `./profiles` is mounted read-only and `./results` read-write. The daemon's
  images and the dataset caches live in named volumes, so later runs skip
  the downloads. SWE-bench images are large: allow tens of GB for the
  `dind-data` volume.
- Corporate TLS inspection: put the CA certificate(s) as `*.crt` in
  `docker/certs/` **before building**. They are trusted when the image is
  built, inside the OpenII container, by the Docker-in-Docker daemon (image
  pulls), and in Terminal-Bench task containers. Inside the container they
  replace the profile's `ca_bundle` path, which is a host path. They are
  also mounted at run time, so a published image built without your CA
  still trusts it.
  `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` from your shell are passed to
  the build and to both containers (`*.crt` files there are git-ignored).
- If the proxy only listens on the host (e.g. `127.0.0.1:3128`), build with
  `OPENII_BUILD_NETWORK=host bin/openii-docker build`. The build needs
  GitHub and PyPI only (no OS package mirror). At run time the containers
  must reach the proxy by an address other than `127.0.0.1`.
- Base images are pinned by digest as well as tag (`docker/Dockerfile`,
  `docker-compose.yml`), so rebuilds start from identical bases.
- The image is about 2.6 GB. It is built in two stages (engines are
  provisioned in the full Python image, then copied into the slim one without
  git or uv); packages shared by the four engine environments are stored
  once (hard links); git metadata, tau2's published leaderboard results
  and tau2's non-English language packs are dropped (tau2's English pack is
  kept: every run loads it). The lm-eval environment omits the `hf` extra: OpenII only
  calls models over an API, and that extra pulls PyTorch with CUDA (about
  5 GB). Host installs via `bin/setup.sh` skip it too.
- Files in `./results` are handed back to your user when a command finishes
  (`bin/openii-docker` passes your UID/GID).
- Why the shared results mount: Terminal-Bench bind-mounts log directories
  from the run folder into its task containers, and the daemon resolves those
  paths on its own filesystem. `docker-compose.yml` therefore mounts
  `./results` at the same path in both containers.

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
| Coding | HumanEval+ (EvalPlus: HumanEval with far more tests per problem) | 164 |
| Instruction following | ifeval (leaderboard_instruction_following) | 400 |
| Agentic coding | SWE-bench Lite (mini-swe-agent in per-instance Docker) | 100 (fixed id list) |
| Tool use / agentic | tau2-bench (tau3) airline + retail | 50 + 50 |
| Terminal agency | Terminal-Bench (terminus-2) | 10 (fixed task list) |
| Domain knowledge | MMLU-Pro (business, law, health, engineering, computer science, economics; 10 options, chain of thought) | up to 150 each |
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
- floor = chance level for multiple-choice benchmarks (25% for GPQA, 10% for
  MMLU-Pro, 50% for the balanced abstention probe), else `score_floor` (1%).

Intelligence Index = geometric mean of its components. Industry index =
weighted mean of its components with AA weights (re-normalised over the
components actually run).

AA's own formula, `clip(logit(p) / logit(0.99))`, is the special case
floor = 50%: every accuracy at or below 50% scores 0, and because the index is
a geometric mean, one weak component (AIME, SWE-bench or Terminal-Bench on a
mid-size model) pulls the whole index to about 0. To reproduce it anyway, set
`score_floor: 0.5` and remove the `chance` block in `weights.yaml`.
`score_mode: linear` gives a straight-line scale with the same floors.

## Time limits

Each engine step has a wall-clock limit; a hung step is killed (with its
whole process tree) and reported as failed, and the run continues.

| Step | Default |
|---|---|
| one lm task | 4 h |
| one tau2 domain | 8 h |
| SWE-bench agent batch | 24 h |
| SWE-bench evaluation | 8 h |
| Terminal-Bench run | 8 h |

Defaults double when reasoning is on. Override per profile with
`timeouts: {lm_task: 7200, ...}` (seconds), or scale them all with
`bin/run ... --timeout-scale 3`.

## Offline runs and dataset versions

```bash
bin/prefetch --tier standard --profile my-model   # profile only for HF token / CA
bin/prefetch --tier standard --swe-images         # also the SWE-bench images (large)
bin/run --profile my-model --tier standard --offline
```

`prefetch` downloads the lm tasks' datasets and scorer files, the SWE-bench
Lite and Terminal-Bench datasets, and records each Hugging Face dataset's
exact revision. Every run copies those revisions into `run_config.json`, so a
result can be traced to the data it used. `--offline` stops the engines from
contacting the Hugging Face Hub at all.

`bin/setup.sh` runs prefetch for you as its last step: every tier's datasets
(it prefetches the `full` tier, whose tasks include the smaller tiers'), and
the smoke tier's SWE-bench image when a Docker daemon is reachable, so a
first smoke run does not time out pulling it. Pulling the standard tier's
100 images takes tens of GB, so that is opt-in. Environment variables:

| Variable | Effect |
|---|---|
| `OPENII_PREFETCH_TIER` | tier whose datasets to download (default `full`) |
| `OPENII_PREFETCH_SWE_IMAGES` | `smoke` (default), `standard`, `full` or `none` |
| `OPENII_SKIP_PREFETCH=1` | skip prefetch entirely (the Docker image build does) |
| `OPENII_SETUP_NONINTERACTIVE=1` | never prompt (CI, scripted installs) |

Failed downloads are reported but do not fail setup; runs retry them.

### Hugging Face token (GPQA Diamond)

GPQA Diamond is a gated dataset. When no token is found, `bin/setup.sh`
asks for one (hidden input; press Enter to skip), checks that the account
has been granted access to `Idavidrein/gpqa`, and saves it where the
Hugging Face hub looks for it (`~/.cache/huggingface/token`, mode 0600, or
`$HF_TOKEN_PATH`). Before pasting it, accept the dataset's terms at
<https://huggingface.co/datasets/Idavidrein/gpqa> and create a Read token at
<https://huggingface.co/settings/tokens>. Runs, including those started from
the web UI, pass the saved token to the engines as `HF_TOKEN`; an exported
`HF_TOKEN`, or a profile's `hf_token_env`, takes precedence. Re-run
`bin/setup.sh` to replace a rejected token. Like the model API key, the
token is visible to the processes that run model-written code, so use a
read-only token. In Docker, pass it with `HF_TOKEN` in `.env` or a profile's
`hf_token_env` instead; the image build does not prompt.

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
  Agent and evaluation both use `SWE-bench/SWE-bench_Lite` (`swebench eval
  SWE-bench/SWE-bench_Lite`): swebench 5.x needs its `image`, `eval_script`
  and `log_parser` columns, which `princeton-nlp/SWE-bench_Lite` lacks.
- The tau2-bench NL-assertion judge honours `TAU2_NL_JUDGE_MODEL` and
  `TAU2_NL_JUDGE_ARGS` (a local patch, `bin/patch_tau2.py`, applied by
  `setup.sh`) so all judge roles run on the profile's endpoint.
- Terminal-Bench runs terminus-2 through a small subclass
  (`openii/tb_agent.py`) that adds the reasoning fields to its requests.

## Tests

Offline unit tests for scoring, result parsers, command construction, the
meter and the CLI (no endpoint, no Docker):

```bash
uv run --no-project --with pytest --with pyyaml --with datasets pytest -q
```

`tests/integration/` runs the engines end to end against a fake model
server; those tests skip unless the engines are installed (after
`bin/setup.sh`, or inside the image via `bin/openii-docker selftest`).

Lint: `uvx ruff check .`. Web UI type-check and build: `npm --prefix webui ci && npm
--prefix webui run build`. CI (`.github/workflows/tests.yml`) runs lint and
tests on Python 3.12 and 3.13, validates the Docker files, and builds the
image and runs the self-test. `.github/workflows/publish.yml` publishes the
image to GitHub Container Registry on pushes to `main` and version tags.
