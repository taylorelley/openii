# openii — repeatable model evaluation suite

One `git pull`, one profile, one command → a detailed report with a composite
Intelligence Index (Artificial Analysis–style, logit-normalized, geometric mean)
plus six industry capability indexes (Finance & Accounting, Strategy & Ops,
Legal, Healthcare & Medical, Engineering, Economics) using AA's published
component weightings with local, reproducible substitute benchmarks.

## Quick start

```bash
git clone <repo-url> openii && cd openii
bin/setup.sh                              # one-time: engines + venvs (pinned)
export MY_MODEL_API_KEY=sk-...             # bearer token for the profile's model
bin/run --profile my-model --tier smoke    # ~1-2 h; sanity + rough numbers
bin/run --profile my-model --tier standard # the quoted number
bin/report                               # re-score any finished run (free)
```

Ad-hoc endpoint (no profile file needed):

```bash
bin/run --base-url http://10.0.0.5:8000/v1/chat/completions --model my-model \
        --api-key-env MY_KEY --label my-model --tier smoke
```

Reports land in `results/<profile>/<tier>/<timestamp>/` — `report.md` (human),
`index.json` (machine).

## Model profiles

`profiles/<name>.yaml` — everything a model needs:

```yaml
name: my-model
label: my-model (27B, internal gateway)
base_url: https://host/openai/chat/completions   # FULL chat-completions URL
model: my-model
api_key_env: MY_MODEL_API_KEY        # env var holding the bearer token
# api_key: literal-token           # (inline alternative; prefer env)
ca_bundle: /path/to/root.pem       # optional; for MITM-inspected networks
thinking_disable:
  chat_template_kwargs: {enable_thinking: false}   # qwen3-style; sent as extra_body
concurrency: 4
```

## What runs

| Component | Engine | Standard tier |
|---|---|---|
| Math | aime24, aime25, minerva_math | 25 + 25 + 500 |
| Expert knowledge | gpqa_diamond_cot_n_shot | 198 |
| Reasoning | bbh_fewshot | 300 |
| Coding | humaneval | 164 |
| Instruction following | ifeval (leaderboard_instruction_following) | ~400 |
| Agentic coding | SWE-bench Lite | 100 (fixed id list) |
| Tool use / agentic | tau2-bench (tau3) airline + retail | 50 + 50 |
| Terminal agency | Terminal-Bench | 10 (fixed task list) |
| Domain knowledge | generative MMLU-Pro subsets (business, law, health, engineering, economics) | 150 each |
| Non-hallucination | abstention probe (custom, 24 Q) | 24 |
| Long context | longbench (hotpotqa + 2wikimqa, generative F1) | 50 + 50 |

Industry indexes apply AA's published weights (see `weights.yaml`, source:
https://artificialanalysis.ai/methodology/capability-indexes) over the
components above. AA's proprietary component benchmarks are substituted 1:1
with the equivalents listed in `weights.yaml` (documented per component).

## Index math

Per benchmark: score = clip(logit(p) / logit(0.99), 0, 100) (99% accuracy → 100).
Intelligence Index = geometric mean of its components.
Industry index = weighted mean of its components with AA weights
(re-normalized over the components actually run).

## Notes

- Chat-completions-only endpoints are first-class: every lm-eval component is a
  generative task (loglikelihood/MCQ tasks need logprobs, which such
  endpoints don't expose).
- Everything is deterministic: fixed seeds (tau2 seed 300, lm-eval default),
  fixed SWE-bench id list, fixed Terminal-Bench task list, greedy decoding.
- The tau2-bench NL-assertion judge honors `TAU2_NL_JUDGE_MODEL` (a local
  patch applied by `setup.sh`) so all judge roles can run on the same endpoint.
- Logit mode scores any benchmark at or below 50% accuracy as 0, and the
  Intelligence Index is a geometric mean, so a single weak component (common
  for AIME, SWE-bench or Terminal-Bench on mid-size models) pulls the index
  close to 0. Set `score_mode: linear` in `weights.yaml` for a gentler scale.
- `bin/run --only <engines>` re-runs a subset; `bin/report` recomputes scores
  from existing raw outputs with no API calls.

## Tests

Offline unit tests for scoring, result parsers and CLI (no endpoint, no
docker):

```bash
uv run --no-project --with pytest --with pyyaml --with datasets pytest -q
```
