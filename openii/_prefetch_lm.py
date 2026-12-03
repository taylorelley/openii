"""Run with the lm-evaluation-harness venv: download every dataset, scorer
script and tokenizer resource the given lm tasks need, then print their
HuggingFace dataset revisions on one line prefixed OPENII_REVISIONS.

Building a task object downloads its dataset; resolving its YAML functions
imports helpers that fetch the rest (HumanEval's code_eval script, IFEval's
nltk punkt_tab).
"""

import json
import sys

from lm_eval.tasks import TaskManager


def main(tasks: list[str]) -> int:
    tm = TaskManager(include_path="openii/tasks/lm")
    # one task at a time: a dataset that cannot be fetched (GPQA without an
    # HF token) must not stop the others from downloading
    loaded: dict = {}
    failed: list[str] = []
    for t in tasks:
        try:
            loaded.update(tm.load([t])["tasks"])
        except Exception as e:  # noqa: BLE001 - report and carry on
            print(f"[prefetch] lm: {t} FAILED: {type(e).__name__}: {e}", file=sys.stderr,
                  flush=True)
            failed.append(t)
    revs = {}
    for name, task in sorted(loaded.items()):
        path = getattr(task, "DATASET_PATH", None)
        if not path:
            continue  # bundled data (abstention)
        try:
            from huggingface_hub import HfApi
            sha = HfApi().dataset_info(path).sha
        except Exception:
            sha = None
        revs[name] = {"dataset": path, "config": getattr(task, "DATASET_NAME", None),
                      "revision": sha}
    print("OPENII_REVISIONS " + json.dumps(revs), flush=True)
    if failed:
        print(f"[prefetch] lm: {len(failed)} task(s) failed: {', '.join(failed)}",
              file=sys.stderr, flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
