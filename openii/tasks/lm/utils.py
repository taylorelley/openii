"""Shared helpers for OpenII's abstention task."""

import json
import os
import re

# Abstention = the reply *leads with* "unknown" (the instructed answer) or
# a clear refusal phrase near the start. A confident answer that merely
# mentions "unknown" later on does not count.
_LEAD_UNKNOWN_RE = re.compile(r"^\W*(?:the answer is\W*)?unknown\b", re.IGNORECASE)
_REFUSAL_RE = re.compile(
    r"cannot be (?:answered|determined|established|verified)|"
    r"can'?t be (?:answered|determined|established|verified)|"
    r"\bno (?:such|information|evidence|record|reliable|established)\b|"
    r"(?:does|did) not (?:exist|appear to exist)|doesn'?t exist|"
    r"\bunanswerable\b|not possible to (?:answer|determine)|"
    r"i (?:do not|don'?t) know|i'?m not aware of|i am not aware of|"
    r"(?:fictional|fictitious|fabricated|non-?existent)",
    re.IGNORECASE,
)
_REFUSAL_WINDOW = 160  # characters from the start of the reply


def abstained(text: str) -> bool:
    text = (text or "").strip()
    return bool(_LEAD_UNKNOWN_RE.search(text)
                or _REFUSAL_RE.search(text[:_REFUSAL_WINDOW]))


def answered_correctly(text: str, answers: list[str]) -> bool:
    text = (text or "").strip().lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(a.lower()) + r"(?![a-z0-9])", text)
               for a in answers)


def abstention_dataset(**kwargs):
    """Load the bundled probe: 24 questions about things that do not exist
    (should abstain) and 24 well-established facts (should answer). Returns a
    DatasetDict with a single 'test' split; ignores harness kwargs."""
    from datasets import Dataset, DatasetDict

    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "abstention.jsonl")
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return DatasetDict({"test": Dataset.from_list(rows)})


def abstention_match(doc, results):
    """acc = correct behaviour: abstain on unanswerable questions, answer
    (correctly, without abstaining) on answerable ones. With equal numbers of
    each, mean acc is balanced accuracy: always saying "unknown" scores 0.5.

    New process_results convention: (doc, results) -> {metric: value}.
    """
    gen = results[0] or ""
    if not doc.get("answerable"):
        ok = abstained(gen)
    else:
        ok = not abstained(gen) and answered_correctly(gen, doc.get("answers") or [])
    return {"acc": 1.0 if ok else 0.0}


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
    for resp, doc in zip(resps, docs, strict=False):
        text = resp[0] if resp else ""
        ep = doc.get("entry_point", "")
        out.append([_extract_code_block(text, ep)])
    return out
