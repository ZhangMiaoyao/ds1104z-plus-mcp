"""Channel and timebase domain functions.

Methods keep their public wrappers on DS1104Z; this module only implements the
SCPI behavior against the live facade context.
"""

from __future__ import annotations

import time

from ..errors import ValidationError
from ..waveform import normalize_channel
from .context import InstrumentContext
from .helpers import _fmt, _onoff
from .tables import CHANNEL_NUMBERS, PROBE_RATIOS


def read_channel(ctx: InstrumentContext, channel: int | str = 1) -> dict:
    ch = normalize_channel(channel)
    return {
        "channel": ch,
        "display": ctx._safe_bool(f":CHAN{ch}:DISPlay?"),
        "scale_vdiv": ctx._safe_float(f":CHAN{ch}:SCALe?"),
        "range_v": ctx._safe_float(f":CHAN{ch}:RANGe?"),
        "offset_v": ctx._safe_float(f":CHAN{ch}:OFFSet?"),
        "coupling": ctx._safe(f":CHAN{ch}:COUPling?"),
        "probe": ctx._safe_float(f":CHAN{ch}:PROBe?"),
        "bw_limit": ctx._safe(f":CHAN{ch}:BWLimit?"),
        "invert": ctx._safe_bool(f":CHAN{ch}:INVert?"),
        "units": ctx._safe(f":CHAN{ch}:UNITs?"),
        "vernier": ctx._safe_bool(f":CHAN{ch}:VERNier?"),
        "tcal_s": ctx._safe_float(f":CHAN{ch}:TCAL?"),
    }

def read_channels(ctx: InstrumentContext) -> dict:
    return {f"CH{ch}": ctx.channel(ch) for ch in CHANNEL_NUMBERS}

def configure_channel(
    ctx: InstrumentContext,
    channel: int | str = 1,
    *,
    display: bool | None = None,
    scale_vdiv: float | None = None,
    range_v: float | None = None,
    offset_v: float | None = None,
    coupling: str | None = None,
    probe: float | None = None,
    bw_limit: bool | None = None,
    invert: bool | None = None,
    units: str | None = None,
    vernier: bool | None = None,
    tcal_s: float | None = None,
) -> dict:
    ch = normalize_channel(channel)
    if scale_vdiv is not None and range_v is not None:
        raise ValidationError("scale_vdiv 与 range_v 只能指定一个")
    commands: list[str] = []
    if display is not None:
        commands.append(f":CHAN{ch}:DISPlay {_onoff(display)}")
    if scale_vdiv is not None:
        if float(scale_vdiv) <= 0:
            raise ValidationError("scale_vdiv 必须大于 0")
        commands.append(f":CHAN{ch}:SCALe {_fmt(scale_vdiv)}")
    if range_v is not None:
        if float(range_v) <= 0:
            raise ValidationError("range_v 必须大于 0")
        commands.append(f":CHAN{ch}:RANGe {_fmt(range_v)}")
    if offset_v is not None:
        commands.append(f":CHAN{ch}:OFFSet {_fmt(offset_v)}")
    if coupling is not None:
        value = coupling.strip().upper()
        if value not in ("AC", "DC", "GND"):
            raise ValidationError("coupling 只能是 AC/DC/GND")
        commands.append(f":CHAN{ch}:COUPling {value}")
    if probe is not None:
        value = float(probe)
        if value not in PROBE_RATIOS:
            raise ValidationError(f"probe 必须是 {PROBE_RATIOS}")
        commands.append(f":CHAN{ch}:PROBe {_fmt(value)}")
    if bw_limit is not None:
        commands.append(f":CHAN{ch}:BWLimit {'20M' if bw_limit else 'OFF'}")
    if invert is not None:
        commands.append(f":CHAN{ch}:INVert {_onoff(invert)}")
    if units is not None:
        value = units.strip().upper()
        mapping = {"VOLT": "VOLTage", "VOLTAGE": "VOLTage", "WATT": "WATT", "AMP": "AMPere", "AMPERE": "AMPere", "UNKNOWN": "UNKNown", "UNKN": "UNKNown"}
        try:
            commands.append(f":CHAN{ch}:UNITs {mapping[value]}")
        except KeyError as exc:
            raise ValidationError("units 只能是 VOLT/WATT/AMP/UNKNOWN") from exc
    if vernier is not None:
        commands.append(f":CHAN{ch}:VERNier {_onoff(vernier)}")
    if tcal_s is not None:
        value = float(tcal_s)
        if not -100e-9 <= value <= 100e-9:
            raise ValidationError("tcal_s 必须在 -100 ns..+100 ns")
        commands.append(f":CHAN{ch}:TCAL {_fmt(value)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return ctx.channel(ch)

# -- timebase ----------------------------------------------------------

def read_timebase(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":TIM:MODE?"),
        "scale_sdiv": ctx._safe_float(":TIM:MAIN:SCALe?"),
        "offset_s": ctx._safe_float(":TIM:MAIN:OFFSet?"),
        "delay_enabled": ctx._safe_bool(":TIM:DEL:ENABle?"),
        "delay_scale_sdiv": ctx._safe_float(":TIM:DEL:SCALe?"),
        "delay_offset_s": ctx._safe_float(":TIM:DEL:OFFSet?"),
    }

def configure_timebase(
    ctx: InstrumentContext,
    *,
    mode: str | None = None,
    scale_sdiv: float | None = None,
    offset_s: float | None = None,
    delay_enabled: bool | None = None,
    delay_scale_sdiv: float | None = None,
    delay_offset_s: float | None = None,
) -> dict:
    commands: list[str] = []
    if mode is not None:
        value = mode.strip().upper()
        if value in ("YT", "MAIN"):
            value = "MAIN"
        if value not in ("MAIN", "XY", "ROLL"):
            raise ValidationError("mode 只能是 MAIN/XY/ROLL")
        commands.append(f":TIM:MODE {value}")
    if scale_sdiv is not None:
        if float(scale_sdiv) <= 0:
            raise ValidationError("scale_sdiv 必须大于 0")
        commands.append(f":TIM:MAIN:SCALe {_fmt(scale_sdiv)}")
    if offset_s is not None:
        commands.append(f":TIM:MAIN:OFFSet {_fmt(offset_s)}")
    if delay_enabled is not None:
        commands.append(f":TIM:DEL:ENABle {_onoff(delay_enabled)}")
    if delay_scale_sdiv is not None:
        if float(delay_scale_sdiv) <= 0:
            raise ValidationError("delay_scale_sdiv 必须大于 0")
        commands.append(f":TIM:DEL:SCALe {_fmt(delay_scale_sdiv)}")
    if delay_offset_s is not None:
        commands.append(f":TIM:DEL:OFFSet {_fmt(delay_offset_s)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return ctx.timebase()
