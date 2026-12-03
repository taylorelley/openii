"""One-time provisioning: fixed SWE-bench Lite instance list (deterministic).

Run with the swe-bench venv's python (needs `datasets`):
  vendor/swe-bench/.venv/bin/python -m openii.provision
"""

from __future__ import annotations

import json
from pathlib import Path

IDS_PATH = Path(__file__).resolve().parent / "tasks" / "swe_ids_lite.json"
DATASET = "SWE-bench/SWE-bench_Lite"  # keep in sync with runners/swebench.py


def main() -> None:
    if IDS_PATH.exists():
        print(f"provision: {IDS_PATH} already exists, skipping (delete to regenerate)")
        return
    import datasets

    ds = datasets.load_dataset(DATASET, split="test")
    ids = sorted(r["instance_id"] for r in ds)
    IDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    IDS_PATH.write_text(json.dumps(ids, indent=2) + "\n")
    print(f"provision: wrote {len(ids)} SWE-bench Lite instance ids (sorted) -> {IDS_PATH}")
    print("  standard tier uses the first 100; full tier uses all 300")


if __name__ == "__main__":
    main()
