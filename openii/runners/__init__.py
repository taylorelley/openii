"""Runner registry."""

from __future__ import annotations

from . import lm, swebench, tau3, terminalbench

RUNNERS = {
    "lm": lm,
    "swe": swebench,
    "tau3": tau3,
    "terminal": terminalbench,
}
