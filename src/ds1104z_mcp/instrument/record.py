"""Waveform record and playback configuration domain functions.

Elapsed-time tracking in ``record_status``/``record_control`` and the
``iter_recorded_*`` long-download coordination stay on the facade; this module
only owns the leaf configuration and playback commands.
"""

from __future__ import annotations

import time

from ..errors import ScopeError, ValidationError
from .context import InstrumentContext
from .helpers import _fmt, _onoff


def configure_record(
    ctx: InstrumentContext,
    *,
    frames: int | None = None,
    interval_s: float | None = None,
    prompt: bool | None = None,
    enable: bool | None = None,
) -> dict:
    commands: list[str] = []
    if enable is not None:
        if enable:
            mode = (ctx._safe(":TIM:MODE?") or "").strip().upper()
            scale = ctx._safe_float(":TIM:MAIN:SCALe?")
            if mode not in ("MAIN", "YT"):
                raise ValidationError("波形录制要求水平时基为 YT/MAIN")
            if scale is None or scale >= 0.2:
                raise ValidationError(
                    "波形录制要求时基快于 200 ms/div（即 scale < 200 ms/div）"
                )
        commands.append(f":FUNCtion:WRECord:ENABle {_onoff(bool(enable))}")
    if frames is not None:
        value = int(frames)
        fmax = ctx._safe_int(":FUNCtion:WRECord:FMAX?")
        if value < 1 or (fmax is not None and value > fmax):
            raise ValidationError(f"frames 必须在 1..{fmax or 'FMAX'}")
        commands.append(f":FUNCtion:WRECord:FEND {value}")
    if interval_s is not None:
        value = float(interval_s)
        if not 100e-9 <= value <= 10.0:
            raise ValidationError("录制间隔必须在 100 ns..10 s")
        commands.append(f":FUNCtion:WRECord:FINTerval {_fmt(value)}")
    if prompt is not None:
        commands.append(f":FUNCtion:WRECord:PROMpt {_onoff(bool(prompt))}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = ctx.record_status()
    result["commands"] = commands
    return result


def configure_playback(
    ctx: InstrumentContext,
    *,
    start_frame: int | None = None,
    end_frame: int | None = None,
    interval_s: float | None = None,
    mode: str | None = None,
    direction: str | None = None,
) -> dict:
    commands: list[str] = []
    if start_frame is not None:
        commands.append(f":FUNCtion:WREPlay:FSTart {int(start_frame)}")
    if end_frame is not None:
        commands.append(f":FUNCtion:WREPlay:FEND {int(end_frame)}")
    if interval_s is not None:
        value = float(interval_s)
        if not 100e-9 <= value <= 10.0:
            raise ValidationError("回放间隔必须在 100 ns..10 s")
        commands.append(f":FUNCtion:WREPlay:FINTerval {_fmt(value)}")
    if mode is not None:
        key = str(mode).strip().upper()
        canonical = {"SINGLE": "SING", "SING": "SING", "REPEAT": "REP", "REP": "REP"}
        if key not in canonical:
            raise ValidationError("回放模式只能是 SINGLE/SING/REPEAT/REP")
        commands.append(f":FUNCtion:WREPlay:MODE {canonical[key]}")
    if direction is not None:
        key = str(direction).strip().upper()
        canonical = {
            "FORWARD": "FORW", "FORW": "FORW",
            "BACKWARD": "BACK", "BACK": "BACK",
        }
        if key not in canonical:
            raise ValidationError("回放方向只能是 FORWARD/BACKWARD")
        commands.append(f":FUNCtion:WREPlay:DIRection {canonical[key]}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = ctx.record_status()
    result["commands"] = commands
    return result


def playback_control(ctx: InstrumentContext, action: str) -> dict:
    value = str(action).strip().upper()
    canonical = {"PLAY": "PLAY", "PAUSE": "PAUS", "PAUS": "PAUS", "STOP": "STOP"}
    if value not in canonical:
        raise ValidationError("回放控制只能是 PLAY/PAUSE/STOP")
    ctx.transport.write(f":FUNCtion:WREPlay:OPERate {canonical[value]}")
    time.sleep(0.1)
    return ctx.record_status()


def playback_frame(ctx: InstrumentContext, frame: int) -> dict:
    if not ctx._safe_bool(":FUNCtion:WRECord:ENABle?"):
        raise ScopeError(
            "回放前必须保持录制功能开启（WREC:ENABle ON），"
            "否则 FCUR 会返回“功能不可用”"
        )
    value = int(frame)
    if value < 1:
        raise ValidationError("帧号必须 >= 1")
    ctx.transport.write(f":FUNCtion:WREPlay:FCURrent {value}")
    time.sleep(0.15)
    result = ctx.record_status()
    result["requested_frame"] = value
    return result
