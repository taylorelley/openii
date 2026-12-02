"""Tier definitions. Everything deterministic: fixed limits, fixed id lists."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LMSpec:
    task: str
    limit: int | None  # None = full split
    num_fewshot: int | None = None  # None = task default
    metric: str = "acc"  # metric to pull from lm-eval results
    cap_gen: bool = False  # apply profile.gen_cap (gateway timeout workaround)
    system: str | None = None  # optional --system_instruction (format steering)


# Qwen-class models, with thinking disabled, tend to write an explanatory
# sentence instead of the bare answer letter that the generative MMLU task
# scores (exact_match on the first line). A MCQ-specific system instruction
# makes them answer with the letter, which matches the benchmark's scoring.
# Applied only to multiple-choice tasks so it can't affect open-ended ones.
MCQ_SYSTEM = (
    "You are a precise multiple-choice examiner. When given a multiple-choice "
    "question with options, respond with ONLY the single letter (A, B, C, or D) "
    "of the correct option. No explanations, no extra text."
)

# The AIME tasks score by extracting the final answer from `$...$` or
# `\boxed{...}` in the response. Without a boxed final answer the extraction
# grabs garbage and correct solutions score 0. This instruction makes the
# model end with \boxed{answer}, which the scorer extracts reliably.
MATH_SYSTEM = (
    "You are a precise mathematics solver. Work step by step, then put your "
    "final answer in \\boxed{} on the last line."
)


@dataclass(frozen=True)
class Tier:
    name: str
    lm: list[LMSpec] = field(default_factory=list)
    swebench: int | None = None  # instances from the fixed standard list; None = skip
    swebench_eval: bool = False  # run docker eval (resolved %) or agent-only
    tau3: dict[str, int] = field(default_factory=dict)  # domain -> num tasks
    terminal_bench: list[str] = field(default_factory=list)

    def swe_ids_key(self) -> str:
        if self.swebench is None:
            return "none"
        return "standard" if self.swebench == 100 else f"n{self.swebench}"


MMLU_GEN = "exact_match"  # metric used by the bundled mmlu_generative tasks
# gpqa_*_cot_n_shot reports exact_match under two filters (strict-match needs
# the literal "The answer is" phrase; flexible-extract takes the last "(X)").
# Name the filter explicitly: the bare default ("acc") is ambiguous and fails.
GPQA_METRIC = "exact_match,flexible-extract"
# cap_gen=True: long-generation tasks; the runner clamps them to
# profile.gen_cap (gates whose API 504s non-streamed responses past ~60s).
# NOTE: `limit` is applied PER SUBTASK for group tasks (e.g. minerva_math's
# 7 subject groups), so group limit=N means up to N samples per subtask.

# Generative-MMLU subjects used for the domain-knowledge component
# (task name = f"mmlu_{subject}_generative"; limit = max samples per subject).
MMLU_GEN_SUBJECTS = [
    ("business_ethics", 150),
    ("management", 150),
    ("marketing", 150),
    ("professional_accounting", 150),
    ("professional_law", 150),
    ("international_law", 23),
    ("clinical_knowledge", 150),
    ("nutrition", 150),
    ("professional_medicine", 150),
    ("electrical_engineering", 150),
    ("college_computer_science", 150),
    ("high_school_computer_science", 150),
    ("high_school_macroeconomics", 150),
    ("high_school_microeconomics", 150),
]

LM_STANDARD = [
    LMSpec("aime24", 25, metric="exact_match", cap_gen=True, system=MATH_SYSTEM),
    LMSpec("aime25", 25, metric="exact_match", cap_gen=True, system=MATH_SYSTEM),
    LMSpec("minerva_math", 500, cap_gen=True, metric="math_verify"),
    LMSpec("gpqa_diamond_cot_n_shot", 198, metric=GPQA_METRIC, cap_gen=True),
    LMSpec("bbh_fewshot", 300, metric="exact_match", cap_gen=True),
    LMSpec("humaneval", 164, metric="pass@1"),
    LMSpec("leaderboard_instruction_following", 400, cap_gen=True,
           metric="prompt_level_strict_acc"),
    LMSpec("longbench_hotpotqa", 50, metric="score"),
    LMSpec("longbench_2wikimqa", 50, metric="score"),
    # domain knowledge: generative MMLU subjects (bundled mmlu/generative tasks)
    *[LMSpec(f"mmlu_{s}_generative", n, metric=MMLU_GEN, system=MCQ_SYSTEM)
      for s, n in MMLU_GEN_SUBJECTS],
    LMSpec("abstention", 48, metric="acc"),
]

TB_DATASET = "terminal-bench-core==0.1.1"  # pinned for determinism
TB_STANDARD = [
    # fixed, deterministic task list (ids from terminal-bench-core 0.1.1)
    "hello-world",
    "fix-permissions",
    "fix-git",
    "configure-git-webserver",
    "count-dataset-tokens",
    "cron-broken-network",
    "simple-web-scraper",
    "csv-to-parquet",
    "jupyter-notebook-server",
    "gpt2-codegolf",
]

TIERS: dict[str, Tier] = {
    "smoke": Tier(
        name="smoke",
        lm=[
            LMSpec("aime24", 5, metric="exact_match", cap_gen=True, system=MATH_SYSTEM),
            LMSpec("minerva_math", 20, cap_gen=True, metric="math_verify"),
            LMSpec("gpqa_diamond_cot_n_shot", 10, metric=GPQA_METRIC, cap_gen=True),
            LMSpec("bbh_fewshot", 20, metric="exact_match", cap_gen=True),
            LMSpec("humaneval", 20, metric="pass@1"),
            LMSpec("leaderboard_instruction_following", 20, cap_gen=True,
                   metric="prompt_level_strict_acc"),
            LMSpec("longbench_hotpotqa", 10, metric="score"),
            LMSpec("mmlu_management_generative", 20, metric=MMLU_GEN, system=MCQ_SYSTEM),
            LMSpec("mmlu_professional_law_generative", 20, metric=MMLU_GEN, system=MCQ_SYSTEM),
            LMSpec("abstention", 48, metric="acc"),
        ],
        swebench=1,
        swebench_eval=True,
        tau3={"retail": 2},
        terminal_bench=TB_STANDARD[:2],
    ),
    "standard": Tier(
        name="standard",
        lm=LM_STANDARD,
        swebench=100,
        swebench_eval=True,
        tau3={"airline": 50, "retail": 50},
        terminal_bench=TB_STANDARD,
    ),
    "full": Tier(
        name="full",
        lm=[
            LMSpec("aime24", 25, metric="exact_match", cap_gen=True, system=MATH_SYSTEM),
            LMSpec("aime25", 25, metric="exact_match", cap_gen=True, system=MATH_SYSTEM),
            LMSpec("minerva_math", 5000, cap_gen=True, metric="math_verify"),
            LMSpec("gpqa_diamond_cot_n_shot", 198, metric=GPQA_METRIC, cap_gen=True),
            LMSpec("bbh_fewshot", 300, metric="exact_match", cap_gen=True),
            LMSpec("humaneval", 164, metric="pass@1"),
            LMSpec("leaderboard_instruction_following", 400, cap_gen=True,
                   metric="prompt_level_strict_acc"),
            LMSpec("longbench_hotpotqa", 250, metric="score"),
            LMSpec("longbench_2wikimqa", 250, metric="score"),
            *[LMSpec(f"mmlu_{s}_generative", 1000, metric=MMLU_GEN, system=MCQ_SYSTEM)
              for s, _ in MMLU_GEN_SUBJECTS],
            LMSpec("abstention", 48, metric="acc"),
        ],
        swebench=300,
        swebench_eval=True,
        tau3={"airline": 50, "retail": 50, "telecom": 50},
        terminal_bench=TB_STANDARD,
    ),
}


def get_tier(name: str) -> Tier:
    if name not in TIERS:
        raise ValueError(f"unknown tier '{name}' (have: {sorted(TIERS)})")
    return TIERS[name]
