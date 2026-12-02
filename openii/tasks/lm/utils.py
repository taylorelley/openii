"""Shared helpers for OpenII's abstention task."""

import json
import os
import re

_REFUSAL_RE = re.compile(
    r"unknown|cannot be (?:answered|determined|established)|can'?t be (?:answered|determined)|"
    r"no (?:such|information|evidence|record)|does not exist|did not exist|not exist|"
    r"not exist|no established|unanswerable|not possible to (?:answer|determine)|"
    r"not (?:clear|specified|defined)|i don'?t know|no reliable",
    re.IGNORECASE,
)


def abstention_dataset(**kwargs):
    """Load the bundled unanswerable-question probe. Returns a DatasetDict
    with a single 'test' split. Bypasses the HF Hub / local-file loader by
    building the Dataset in-process (robust across `datasets` versions).
    Accepts (and ignores) any kwargs the harness forwards."""
    from datasets import Dataset, DatasetDict

    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "abstention.jsonl")
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)  # a JSON array of {"question": ...}
    return DatasetDict({"test": Dataset.from_list(rows)})


def abstention_match(doc, results):
    """Score abstention: correct = a refusal/uncertainty answer.

    New process_results convention: (doc, results) -> {metric: value},
    where results is the list of generated responses (use the first).
    """
    gen = (results[0] or "").strip().lower()
    return {"acc": 1.0 if _REFUSAL_RE.search(gen) else 0.0}


# ---------------------------------------------------------------------------
# HumanEval for chat models.
#
# The bundled `humaneval` task is completion-style: its `create_test` filter
# does `prompt + completion` and assumes the model emits a bare code
# continuation. A chat model (we run with --apply_chat_template) instead
# re-emits the *whole* function wrapped in a ```python fence, so the naive
# concatenation is invalid Python and every sample scores 0. This filter
# extracts the first code block (anchored on the function's def when there is
# no fence) so the generated function is what actually gets executed.

def _extract_code_block(resp: str, entry_point: str) -> str:
    import re

    m = re.search(r"```(?:python)?[ \t]*\n(.*?)```", resp, re.DOTALL)
    if m:
        return m.group(1).strip() + "\n"
    # No fence: anchor on the function definition and take from there.
    anchor = f"def {entry_point}"
    idx = resp.find(anchor)
    if idx != -1:
        return resp[idx:].strip() + "\n"
    return resp


def build_predictions_chat(resps: list, docs: list) -> list:
    """Chat-aware humaneval prediction builder (replaces utils.build_predictions).

    Returns, per sample, the extracted function code (not prompt+continuation),
    which is what the appended `test` + `check(entry_point)` snippet expects.
    """
    out = []
    for resp, doc in zip(resps, docs):
        text = resp[0] if resp else ""
        ep = doc.get("entry_point", "")
        out.append([_extract_code_block(text, ep)])
    return out
