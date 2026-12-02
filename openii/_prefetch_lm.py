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


def main(tasks: list[str]) -> None:
    tm = TaskManager(include_path="openii/tasks/lm")
    loaded = tm.load(tasks)
    revs = {}
    for name, task in sorted(loaded["tasks"].items()):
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


if __name__ == "__main__":
    main(sys.argv[1:])
