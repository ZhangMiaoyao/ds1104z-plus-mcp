"""Acquisition status domain functions.

Changing memory depth also has to toggle the LA and restore trigger sources, so
``DS1104Z.configure_acquisition`` intentionally stays on the facade; only the
read-only acquisition status lives here.
"""

from __future__ import annotations

from .context import InstrumentContext


def read_acquisition(ctx: InstrumentContext) -> dict:
    return {
        "type": ctx._safe(":ACQuire:TYPE?"),
        "averages": ctx._safe(":ACQuire:AVERages?"),
        "memory_depth": ctx._safe(":ACQuire:MDEPth?"),
        "sample_rate_hz": ctx._safe_float(":ACQuire:SRATe?"),
    }
