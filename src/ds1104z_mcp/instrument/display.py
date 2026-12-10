"""Display and cursor domain functions for the DS1104Z-Plus."""

from __future__ import annotations

import time

from ..errors import ValidationError
from ..waveform import normalize_channel
from .context import InstrumentContext
from .helpers import _lookup, normalize_source
from .tables import (
    CURSOR_AUTO_ITEMS,
    CURSOR_MODES,
    CURSOR_TYPES,
    CURSOR_X_UNITS,
    CURSOR_Y_UNITS,
    DISPLAY_GRIDS,
    DISPLAY_TYPES,
    PERSISTENCE,
)


def display_status(ctx: InstrumentContext) -> dict:
    return {
        "type": ctx._safe(":DISPlay:TYPE?"),
        "grid": ctx._safe(":DISPlay:GRID?"),
        "persistence": ctx._safe(":DISPlay:GRADing:TIME?"),
        "wave_brightness": ctx._safe(":DISPlay:WBRightness?"),
        "grid_brightness": ctx._safe(":DISPlay:GBRightness?"),
    }

def configure_display(
    ctx: InstrumentContext,
    *,
    type: str | None = None,
    grid: str | None = None,
    persistence: str | None = None,
    wave_brightness: int | None = None,
    grid_brightness: int | None = None,
    clear: bool = False,
) -> dict:
    commands: list[str] = []
    if type is not None:
        commands.append(f":DISPlay:TYPE {_lookup(DISPLAY_TYPES, type, 'display type')}")
    if grid is not None:
        commands.append(f":DISPlay:GRID {_lookup(DISPLAY_GRIDS, grid, 'display grid')}")
    if persistence is not None:
        commands.append(f":DISPlay:GRADing:TIME {_lookup(PERSISTENCE, persistence, 'persistence')}")
    if wave_brightness is not None:
        value = int(wave_brightness)
        if not 0 <= value <= 100:
            raise ValidationError("wave_brightness 必须在 0..100")
        commands.append(f":DISPlay:WBRightness {value}")
    if grid_brightness is not None:
        value = int(grid_brightness)
        if not 0 <= value <= 100:
            raise ValidationError("grid_brightness 必须在 0..100")
        commands.append(f":DISPlay:GBRightness {value}")
    if clear:
        commands.append(":DISPlay:CLEar")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return ctx.display_status()
def cursor_status(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":CURSor:MODE?"),
        "type": ctx._safe(":CURSor:MANual:TYPE?"),
        "source": ctx._safe(":CURSor:MANual:SOURce?"),
        "x_unit": ctx._safe(":CURSor:MANual:TUNit?"),
        "y_unit": ctx._safe(":CURSor:MANual:VUNit?"),
        "ax": ctx._safe(":CURSor:MANual:AX?"),
        "bx": ctx._safe(":CURSor:MANual:BX?"),
        "ay": ctx._safe(":CURSor:MANual:AY?"),
        "by": ctx._safe(":CURSor:MANual:BY?"),
        "ax_value": ctx._safe_float(":CURSor:MANual:AXValue?"),
        "ay_value": ctx._safe_float(":CURSor:MANual:AYValue?"),
        "bx_value": ctx._safe_float(":CURSor:MANual:BXValue?"),
        "by_value": ctx._safe_float(":CURSor:MANual:BYValue?"),
        "x_delta": ctx._safe_float(":CURSor:MANual:XDELta?"),
        "x_delta_inverse": ctx._safe_float(":CURSor:MANual:IXDELta?"),
        "y_delta": ctx._safe_float(":CURSor:MANual:YDELta?"),
    }

def configure_manual_cursor(
    ctx: InstrumentContext,
    *,
    mode: str | None = None,
    cursor_type: str | None = None,
    source: int | None = None,
    x_unit: str | None = None,
    y_unit: str | None = None,
    ax: int | None = None,
    bx: int | None = None,
    ay: int | None = None,
    by: int | None = None,
) -> dict:
    commands: list[str] = []
    if mode is not None:
        commands.append(f":CURSor:MODE {_lookup(CURSOR_MODES, mode, 'cursor mode')}")
    if cursor_type is not None:
        commands.append(f":CURSor:MANual:TYPE {_lookup(CURSOR_TYPES, cursor_type, 'cursor type')}")
    if source is not None:
        commands.append(f":CURSor:MANual:SOURce CHANnel{normalize_channel(source)}")
    if x_unit is not None:
        commands.append(f":CURSor:MANual:TUNit {_lookup(CURSOR_X_UNITS, x_unit, 'cursor x unit')}")
    if y_unit is not None:
        commands.append(f":CURSor:MANual:VUNit {_lookup(CURSOR_Y_UNITS, y_unit, 'cursor y unit')}")
    for name, value, low, high in (("ax", ax, 5, 594), ("bx", bx, 5, 594), ("ay", ay, 5, 394), ("by", by, 5, 394)):
        if value is not None:
            if not low <= int(value) <= high:
                raise ValidationError(f"{name} 必须在 {low}..{high} 像素")
            commands.append(f":CURSor:MANual:{name.upper()} {int(value)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return ctx.cursor_status()
def cursor_track_status(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":CURSor:MODE?"),
        "source1": ctx._safe(":CURSor:TRACk:SOURce1?"),
        "source2": ctx._safe(":CURSor:TRACk:SOURce2?"),
        "ax": ctx._safe_int(":CURSor:TRACk:AX?"),
        "bx": ctx._safe_int(":CURSor:TRACk:BX?"),
        "ay": ctx._safe_int(":CURSor:TRACk:AY?"),
        "by": ctx._safe_int(":CURSor:TRACk:BY?"),
        "ax_value": ctx._safe_float(":CURSor:TRACk:AXValue?"),
        "ay_value": ctx._safe_float(":CURSor:TRACk:AYValue?"),
        "bx_value": ctx._safe_float(":CURSor:TRACk:BXValue?"),
        "by_value": ctx._safe_float(":CURSor:TRACk:BYValue?"),
        "x_delta": ctx._safe_float(":CURSor:TRACk:XDELta?"),
        "x_delta_inverse": ctx._safe_float(":CURSor:TRACk:IXDELTA?"),
        "y_delta": ctx._safe_float(":CURSor:TRACk:YDELta?"),
    }

def configure_cursor_track(
    ctx: InstrumentContext,
    *,
    source1: int | str | None = None,
    source2: int | str | None = None,
    ax: int | None = None,
    bx: int | None = None,
) -> dict:
    commands = [":CURSor:MODE TRAC"]
    if source1 is not None:
        commands.append(
            f":CURSor:TRACk:SOURce1 "
            f"{normalize_source(source1, allow_off=True, allow_digital=False)}"
        )
    if source2 is not None:
        commands.append(
            f":CURSor:TRACk:SOURce2 "
            f"{normalize_source(source2, allow_off=True, allow_digital=False)}"
        )
    for name, value in (("AX", ax), ("BX", bx)):
        if value is not None:
            pixel = int(value)
            if not 5 <= pixel <= 594:
                raise ValidationError(f"TRACK {name} 必须在 5..594 像素")
            commands.append(f":CURSor:TRACk:{name} {pixel}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return ctx.cursor_track_status()

def cursor_auto_status(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":CURSor:MODE?"),
        "item": ctx._safe(":CURSor:AUTO:ITEM?"),
        "ax": ctx._safe_int(":CURSor:AUTO:AX?"),
        "bx": ctx._safe_int(":CURSor:AUTO:BX?"),
        "ay": ctx._safe_int(":CURSor:AUTO:AY?"),
        "by": ctx._safe_int(":CURSor:AUTO:BY?"),
        "ax_value": ctx._safe_float(":CURSor:AUTO:AXValue?"),
        "ay_value": ctx._safe_float(":CURSor:AUTO:AYValue?"),
        "bx_value": ctx._safe_float(":CURSor:AUTO:BXValue?"),
        "by_value": ctx._safe_float(":CURSor:AUTO:BYValue?"),
    }

def configure_cursor_auto(ctx: InstrumentContext, *, item: str | None = None) -> dict:
    commands = [":CURSor:MODE AUTO"]
    if item is not None:
        commands.append(
            f":CURSor:AUTO:ITEM {_lookup(CURSOR_AUTO_ITEMS, item, 'auto cursor item')}"
        )
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return ctx.cursor_auto_status()

def cursor_xy_status(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":CURSor:MODE?"),
        "ax": ctx._safe_int(":CURSor:XY:AX?"),
        "bx": ctx._safe_int(":CURSor:XY:BX?"),
        "ay": ctx._safe_int(":CURSor:XY:AY?"),
        "by": ctx._safe_int(":CURSor:XY:BY?"),
        "ax_value": ctx._safe_float(":CURSor:XY:AXValue?"),
        "ay_value": ctx._safe_float(":CURSor:XY:AYValue?"),
        "bx_value": ctx._safe_float(":CURSor:XY:BXValue?"),
        "by_value": ctx._safe_float(":CURSor:XY:BYValue?"),
    }

def configure_cursor_xy(
    ctx: InstrumentContext,
    *,
    ax: int | None = None,
    bx: int | None = None,
    ay: int | None = None,
    by: int | None = None,
) -> dict:
    commands = [":CURSor:MODE XY"]
    for name, value in (("AX", ax), ("BX", bx), ("AY", ay), ("BY", by)):
        if value is not None:
            pixel = int(value)
            if not 5 <= pixel <= 394:
                raise ValidationError(f"XY {name} 必须在 5..394 像素")
            commands.append(f":CURSor:XY:{name} {pixel}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    result = ctx.cursor_xy_status()
    if (ctx._safe(":TIM:MODE?") or "").strip().upper() not in ("XY",):
        result["warning"] = (
            "XY 光标只有时基模式为 XY 时才生效；当前不是 XY，"
            "CURSor:MODE 可能仍停留在其它模式"
        )
    return result