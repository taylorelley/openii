"""terminus-2 with extra request-body fields (reasoning controls).

terminus-2 exposes no way to add fields to its chat-completions requests, so
OpenII loads this subclass via `terminal-bench run --agent-import-path
openii.tb_agent:OpenIITerminus2`. The fields come from the
OPENII_EXTRA_BODY env var (a JSON object) and are sent as litellm
`extra_body`. Imported inside the terminal-bench venv only.
"""

from __future__ import annotations

import functools
import json
import os

from terminal_bench.agents.terminus_2.terminus_2 import Terminus2

ENV_VAR = "OPENII_EXTRA_BODY"


def extra_body_from_env() -> dict:
    raw = os.environ.get(ENV_VAR, "")
    return json.loads(raw) if raw else {}


class OpenIITerminus2(Terminus2):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        extra = extra_body_from_env()
        if extra:
            # LiteLLM.call(**kwargs) forwards unknown kwargs to litellm.completion
            self._llm.call = functools.partial(self._llm.call, extra_body=extra)
