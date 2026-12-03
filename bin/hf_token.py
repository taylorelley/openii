"""Check or save the Hugging Face token that gated datasets (GPQA Diamond)
need. Used by bin/setup.sh; run with the lm-evaluation-harness venv, which
has huggingface_hub.

  hf_token.py check   use HF_TOKEN or the saved token; report GPQA access
  hf_token.py save    validate OPENII_HF_TOKEN_INPUT, then save it where the
                      hub looks for it (HF_TOKEN_PATH, default
                      ~/.cache/huggingface/token, mode 0600)

The token is read from the environment, never the command line (which other
users can see in the process list), and never printed.

Exit codes: 0 access OK, 1 token valid but no GPQA access (or the check
could not be completed), 2 token rejected, 3 no token found.
"""

import os
import sys
import tempfile
from pathlib import Path

from huggingface_hub import auth_check, whoami
from huggingface_hub.constants import HF_TOKEN_PATH
from huggingface_hub.errors import GatedRepoError, HfHubHTTPError

GPQA = "Idavidrein/gpqa"
GPQA_URL = f"https://huggingface.co/datasets/{GPQA}"


def _saved() -> str | None:
    try:
        return Path(HF_TOKEN_PATH).read_text().strip() or None
    except OSError:
        return None


def _status(e: Exception) -> int | None:
    """HTTP status carried by an exception, whatever its type (older
    huggingface_hub releases raise requests.HTTPError rather than
    HfHubHTTPError for a 401 from whoami)."""
    return getattr(getattr(e, "response", None), "status_code", None)


def _access(tok: str) -> int:
    try:
        user = whoami(token=tok)["name"]
    except Exception as e:  # noqa: BLE001 - HTTP, network, proxy, TLS
        if _status(e) == 401:
            print("  Hugging Face rejected this token (invalid or revoked).")
            return 2
        if isinstance(e, HfHubHTTPError) or _status(e) is not None:
            print(f"  could not verify the token ({type(e).__name__}); keeping it anyway.")
        else:
            print(f"  could not reach Hugging Face ({type(e).__name__}); keeping the token "
                  "unverified.")
        return 1
    try:
        auth_check(GPQA, repo_type="dataset", token=tok)
    except GatedRepoError:
        print(f"  signed in as {user}, but this account has not been granted GPQA access.\n"
              f"  Accept the dataset's terms at {GPQA_URL}, then re-run bin/setup.sh.")
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"  signed in as {user}; could not check GPQA access ({type(e).__name__}).")
        return 1
    print(f"  signed in as {user}; GPQA Diamond access OK.")
    return 0


def _save(tok: str) -> None:
    """Write to a 0600 temp file beside the target, then rename it into
    place, so a failed write never destroys a previously saved token."""
    path = Path(HF_TOKEN_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".token-", text=True)  # mode 0600
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(tok)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    print(f"  token saved to {path}")


def main(mode: str) -> int:
    if mode == "check":
        tok = os.environ.get("HF_TOKEN") or _saved()
        if not tok:
            return 3
        src = "HF_TOKEN" if os.environ.get("HF_TOKEN") else HF_TOKEN_PATH
        print(f"  using the token from {src}")
        return _access(tok)
    if mode == "save":
        tok = os.environ.get("OPENII_HF_TOKEN_INPUT", "").strip()
        if not tok:
            return 3
        rc = _access(tok)
        if rc != 2:
            _save(tok)
        return rc
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
