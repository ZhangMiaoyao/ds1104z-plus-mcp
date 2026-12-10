"""Reference-waveform domain functions."""

from __future__ import annotations

import time

from ..errors import ValidationError
from .context import InstrumentContext
from .helpers import _fmt, _lookup, _onoff, normalize_source
from .tables import REF_COLORS


def reference_status(
    ctx: InstrumentContext, reference: int | None = None
) -> dict:
    numbers = [int(reference)] if reference is not None else list(range(1, 11))
    for number in numbers:
        if not 1 <= number <= 10:
            raise ValidationError("参考通道编号必须是 1..10")
    items = []
    for number in numbers:
        items.append(
            {
                "reference": number,
                "enabled": ctx._safe_bool(f":REFerence{number}:ENABle?"),
                "source": ctx._safe(f":REFerence{number}:SOURce?"),
                "vscale": ctx._safe_float(f":REFerence{number}:VSCale?"),
                "voffset": ctx._safe_float(f":REFerence{number}:VOFFset?"),
                "color": ctx._safe(f":REFerence{number}:COLor?"),
            }
        )
    return {
        "display": ctx._safe_bool(":REFerence:DISPlay?"),
        "references": items,
    }


def configure_reference(
    ctx: InstrumentContext,
    *,
    reference: int = 1,
    display: bool | None = None,
    enable: bool | None = None,
    source: int | str | None = None,
    vscale: float | None = None,
    voffset: float | None = None,
    color: str | None = None,
    save: bool = False,
    reset: bool = False,
    current: bool = False,
) -> dict:
    number = int(reference)
    if not 1 <= number <= 10:
        raise ValidationError("参考通道编号必须是 1..10")
    commands: list[str] = []
    if display is not None:
        commands.append(f":REFerence:DISPlay {_onoff(bool(display))}")
    if current:
        commands.append(f":REFerence{number}:CURRent")
    if enable is not None:
        commands.append(f":REFerence{number}:ENABle {_onoff(bool(enable))}")
    if source is not None:
        commands.append(f":REFerence{number}:SOURce {normalize_source(source)}")
    if vscale is not None:
        value = float(vscale)
        if value <= 0:
            raise ValidationError("参考波形 VScale 必须大于 0")
        commands.append(f":REFerence{number}:VSCale {_fmt(value)}")
    if voffset is not None:
        commands.append(f":REFerence{number}:VOFFset {_fmt(float(voffset))}")
    if color is not None:
        commands.append(
            f":REFerence{number}:COLor {_lookup(REF_COLORS, color, 'reference color')}"
        )
    if save:
        commands.append(f":REFerence{number}:SAVe")
    if reset:
        commands.append(f":REFerence{number}:RESet")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = reference_status(ctx, number)
    result["commands"] = commands
    return result
