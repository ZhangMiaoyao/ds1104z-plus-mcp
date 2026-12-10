"""Pass/fail mask domain functions."""

from __future__ import annotations

import time

from ..errors import ValidationError
from .context import InstrumentContext
from .helpers import _fmt, _onoff, normalize_source


def mask_status(ctx: InstrumentContext) -> dict:
    return {
        "enabled": ctx._safe_bool(":MASK:ENABle?"),
        "source": ctx._safe(":MASK:SOURce?"),
        "operate": ctx._safe(":MASK:OPERate?"),
        "message_display": ctx._safe_bool(":MASK:MDISplay?"),
        "stop_on_fail": ctx._safe_bool(":MASK:SOOutput?"),
        "fail_beep": ctx._safe_bool(":MASK:OUTPut?"),
        "x_div": ctx._safe_float(":MASK:X?"),
        "y_div": ctx._safe_float(":MASK:Y?"),
        "passed": ctx._safe_int(":MASK:PASSed?"),
        "failed": ctx._safe_int(":MASK:FAILed?"),
        "total": ctx._safe_int(":MASK:TOTal?"),
    }


def configure_mask(
    ctx: InstrumentContext,
    *,
    enable: bool | None = None,
    source: int | str | None = None,
    operate: str | None = None,
    message_display: bool | None = None,
    stop_on_fail: bool | None = None,
    fail_beep: bool | None = None,
    x_div: float | None = None,
    y_div: float | None = None,
    create: bool = False,
    reset: bool = False,
) -> dict:
    if enable is True or str(operate or "").strip().upper() == "RUN":
        tb_mode = (ctx._safe(":TIM:MODE?") or "").strip().upper()
        tb_scale = ctx._safe_float(":TIM:MAIN:SCALe?")
        recording = ctx._safe_bool(":FUNCtion:WRECord:ENABle?")
        if tb_mode not in ("MAIN", "YT"):
            raise ValidationError("MASK 在 XY/ROLL 时基下无效，请先切回 YT/MAIN")
        if tb_scale is None or tb_scale >= 0.2:
            raise ValidationError("MASK 在 ≥200 ms/div 的慢扫描下无效，请把时基加快")
        if recording:
            raise ValidationError("波形录制期间不能启用 MASK，请先关闭录制")
    commands: list[str] = []
    if enable is not None:
        commands.append(f":MASK:ENABle {_onoff(bool(enable))}")
    if source is not None:
        text = normalize_source(source, allow_math=False)
        if not text.startswith("CHANnel"):
            raise ValidationError("MASK 源只能是 CH1..CH4（数字通道不支持）")
        commands.append(f":MASK:SOURce {text}")
    if x_div is not None:
        value = float(x_div)
        steps = round(value / 0.02)
        if not 1 <= steps <= 200 or abs(steps * 0.02 - value) > 1e-6:
            raise ValidationError("MASK X 必须在 0.02..4 div，步进 0.02")
        commands.append(f":MASK:X {_fmt(value)}")
    if y_div is not None:
        value = float(y_div)
        steps = round(value / 0.04)
        if not 1 <= steps <= 128 or abs(steps * 0.04 - value) > 1e-6:
            raise ValidationError("MASK Y 必须在 0.04..5.12 div，步进 0.04")
        commands.append(f":MASK:Y {_fmt(value)}")
    if message_display is not None:
        commands.append(f":MASK:MDISplay {_onoff(bool(message_display))}")
    if stop_on_fail is not None:
        commands.append(f":MASK:SOOutput {_onoff(bool(stop_on_fail))}")
    if fail_beep is not None:
        commands.append(f":MASK:OUTPut {_onoff(bool(fail_beep))}")
    if create:
        if enable is False:
            raise ValidationError("创建 MASK 前必须使能 MASK")
        if enable is None:
            commands.append(":MASK:ENABle ON")
        commands.append(":MASK:OPERate STOP")
        commands.append(":MASK:CREate")
    if reset:
        commands.append(":MASK:RESet")
    if operate is not None:
        action = str(operate).strip().upper()
        if action not in ("RUN", "STOP"):
            raise ValidationError("MASK operate 只能是 RUN/STOP")
        commands.append(f":MASK:OPERate {action}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = mask_status(ctx)
    result["commands"] = commands
    return result
