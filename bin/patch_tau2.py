#!/usr/bin/env python3
"""Patch tau2-bench's NL-assertion judge to honour OpenII env overrides.

Upstream hardcodes the judge model and its args (an OpenAI model with
reasoning_effort=low). OpenII points all judge roles at the model endpoint
under test, so both must be overridable:

  TAU2_NL_JUDGE_MODEL  litellm model name
  TAU2_NL_JUDGE_ARGS   JSON object of litellm kwargs

Idempotent: each edit is applied once. Exits non-zero if the upstream code
no longer matches (re-check after bumping TAU2_COMMIT in setup.sh).
"""

import pathlib
import sys

EDITS = [
    ("model=DEFAULT_LLM_NL_ASSERTIONS,",
     'model=os.environ.get("TAU2_NL_JUDGE_MODEL", DEFAULT_LLM_NL_ASSERTIONS),'),
    ("**DEFAULT_LLM_NL_ASSERTIONS_ARGS,",
     '**(json.loads(os.environ["TAU2_NL_JUDGE_ARGS"])'
     ' if os.environ.get("TAU2_NL_JUDGE_ARGS") else DEFAULT_LLM_NL_ASSERTIONS_ARGS),'),
]


def patch(text: str) -> tuple[str, list[str]]:
    done = []
    for old, new in EDITS:
        if new in text:
            continue
        if old not in text:
            raise SystemExit(f"patch_tau2: upstream changed, cannot find {old!r}")
        text = text.replace(old, new, 1)
        done.append(old)
    lines = text.splitlines(keepends=True)
    for mod in ("json", "os"):
        if f"import {mod}\n" not in lines:
            text = f"import {mod}\n" + text
            lines = text.splitlines(keepends=True)
    return text, done


def main(root: str) -> None:
    p = pathlib.Path(root) / "src/tau2/evaluator/evaluator_nl_assertions.py"
    text, done = patch(p.read_text())
    if done:
        p.write_text(text)
        print(f"    patched {p.name}: {len(done)} edit(s)")
    else:
        print("    patch already applied")


if __name__ == "__main__":
    main(sys.argv[1])
