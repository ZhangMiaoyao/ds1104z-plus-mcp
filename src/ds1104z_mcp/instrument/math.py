"""Math, FFT and MATH-option domain functions."""

from __future__ import annotations

import time

from ..errors import ValidationError
from ..waveform import normalize_channel
from .context import InstrumentContext
from .helpers import _fmt, _lookup, _onoff, normalize_source
from .tables import FFT_MODES, FFT_UNITS, FFT_WINDOWS, MATH_LOGIC, MATH_OPERATORS


def math_status(ctx: InstrumentContext) -> dict:
    return {
        "display": ctx._safe_bool(":MATH:DISPlay?"),
        "operator": ctx._safe(":MATH:OPERator?"),
        "source1": ctx._safe(":MATH:SOURce1?"),
        "source2": ctx._safe(":MATH:SOURce2?"),
        "logic_source1": ctx._safe(":MATH:LSOUrce1?"),
        "logic_source2": ctx._safe(":MATH:LSOUrce2?"),
        "scale": ctx._safe_float(":MATH:SCALe?"),
        "offset": ctx._safe_float(":MATH:OFFSet?"),
        "invert": ctx._safe_bool(":MATH:INVert?"),
        "fft_source": ctx._safe(":MATH:FFT:SOURce?"),
        "fft_window": ctx._safe(":MATH:FFT:WINDow?"),
        "fft_split": ctx._safe_bool(":MATH:FFT:SPLit?"),
        "fft_unit": ctx._safe(":MATH:FFT:UNIT?"),
        "fft_hscale_hz": ctx._safe_float(":MATH:FFT:HSCale?"),
        "fft_hcenter_hz": ctx._safe_float(":MATH:FFT:HCENter?"),
        "fft_mode": ctx._safe(":MATH:FFT:MODE?"),
        "filter_type": ctx._safe(":MATH:FILTer:TYPE?"),
        "filter_w1_hz": ctx._safe_float(":MATH:FILTer:W1?"),
        "filter_w2_hz": ctx._safe_float(":MATH:FILTer:W2?"),
    }


def configure_math(
    ctx: InstrumentContext,
    *,
    display: bool | None = None,
    operator: str | None = None,
    source1: int | None = None,
    source2: int | None = None,
    scale: float | None = None,
    offset: float | None = None,
    invert: bool | None = None,
    filter_type: str | None = None,
    filter_w1_hz: float | None = None,
    filter_w2_hz: float | None = None,
) -> dict:
    commands: list[str] = []
    op = None
    if operator is not None:
        op = _lookup(MATH_OPERATORS, operator, "math operator")
        commands.append(f":MATH:OPERator {op}")
    effective_op = op or (ctx._safe(":MATH:OPERator?") or "").strip().upper()
    if display is not None:
        commands.append(f":MATH:DISPlay {_onoff(display)}")
    if source1 is not None:
        ch = normalize_channel(source1)
        if effective_op in MATH_LOGIC:
            commands.append(f":MATH:LSOUrce1 CHANnel{ch}")
        elif effective_op == "FFT":
            commands.append(f":MATH:FFT:SOURce CHANnel{ch}")
        else:
            commands.append(f":MATH:SOURce1 CHANnel{ch}")
    if source2 is not None:
        ch = normalize_channel(source2)
        if effective_op in MATH_LOGIC:
            commands.append(f":MATH:LSOUrce2 CHANnel{ch}")
        elif effective_op == "FFT":
            commands.append(f":MATH:FFT:SOURce CHANnel{ch}")
        else:
            commands.append(f":MATH:SOURce2 CHANnel{ch}")
    if scale is not None:
        commands.append(f":MATH:SCALe {_fmt(scale)}")
    if offset is not None:
        commands.append(f":MATH:OFFSet {_fmt(offset)}")
    if invert is not None:
        commands.append(f":MATH:INVert {_onoff(invert)}")
    if filter_type is not None:
        key = str(filter_type).strip().upper()
        mapping = {
            "LPASS": "LPASs", "LPAS": "LPASs", "LOWPASS": "LPASs",
            "HPASS": "HPASs", "HPAS": "HPASs", "HIGHPASS": "HPASs",
            "BPASS": "BPASs", "BPAS": "BPASs", "BANDPASS": "BPASs",
            "BSTOP": "BSTOP", "BANDSTOP": "BSTOP",
        }
        if key not in mapping:
            raise ValidationError("filter_type 只能是 LPASS/HPASS/BPASS/BSTOP")
        commands.append(f":MATH:FILTer:TYPE {mapping[key]}")
    for name, value in (("W1", filter_w1_hz), ("W2", filter_w2_hz)):
        if value is not None:
            freq = float(value)
            if freq <= 0:
                raise ValidationError(f"filter_{name.lower()}_hz 必须大于 0")
            commands.append(f":MATH:FILTer:{name} {_fmt(freq)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return math_status(ctx)


def configure_fft(
    ctx: InstrumentContext,
    *,
    source: int | None = None,
    window: str | None = None,
    split: bool | None = None,
    unit: str | None = None,
    hscale_hz: float | None = None,
    hcenter_hz: float | None = None,
    mode: str | None = None,
) -> dict:
    commands = [":MATH:OPERator FFT"]
    if source is not None:
        commands.append(f":MATH:FFT:SOURce CHANnel{normalize_channel(source)}")
    if window is not None:
        commands.append(f":MATH:FFT:WINDow {_lookup(FFT_WINDOWS, window, 'FFT window')}")
    if split is not None:
        commands.append(f":MATH:FFT:SPLit {_onoff(split)}")
    if unit is not None:
        commands.append(f":MATH:FFT:UNIT {_lookup(FFT_UNITS, unit, 'FFT unit')}")
    if hscale_hz is not None:
        commands.append(f":MATH:FFT:HSCale {_fmt(hscale_hz)}")
    if hcenter_hz is not None:
        commands.append(f":MATH:FFT:HCENter {_fmt(hcenter_hz)}")
    if mode is not None:
        commands.append(f":MATH:FFT:MODE {_lookup(FFT_MODES, mode, 'FFT mode')}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return math_status(ctx)


def math_option_status(ctx: InstrumentContext) -> dict:
    return {
        "start": ctx._safe_int(":MATH:OPTion:STARt?"),
        "end": ctx._safe_int(":MATH:OPTion:END?"),
        "invert": ctx._safe_bool(":MATH:OPTion:INVert?"),
        "sensitivity": ctx._safe_float(":MATH:OPTion:SENSitivity?"),
        "distance": ctx._safe_int(":MATH:OPTion:DIStance?"),
        "auto_scale": ctx._safe_bool(":MATH:OPTion:ASCale?"),
        "threshold1_v": ctx._safe_float(":MATH:OPTion:THReshold1?"),
        "threshold2_v": ctx._safe_float(":MATH:OPTion:THReshold2?"),
        "fx_source1": ctx._safe(":MATH:OPTion:FX:SOURce1?"),
        "fx_source2": ctx._safe(":MATH:OPTion:FX:SOURce2?"),
        "fx_operator": ctx._safe(":MATH:OPTion:FX:OPERator?"),
    }


def configure_math_option(
    ctx: InstrumentContext,
    *,
    start: int | None = None,
    end: int | None = None,
    invert: bool | None = None,
    sensitivity: float | None = None,
    distance: int | None = None,
    auto_scale: bool | None = None,
    threshold1_v: float | None = None,
    threshold2_v: float | None = None,
    fx_source1: int | str | None = None,
    fx_source2: int | str | None = None,
    fx_operator: str | None = None,
) -> dict:
    commands: list[str] = []
    if start is not None:
        value = int(start)
        if not 0 <= value <= 1198:
            raise ValidationError("MATH 起点必须在 0..1198")
        commands.append(f":MATH:OPTion:STARt {value}")
    if end is not None:
        value = int(end)
        if not 1 <= value <= 1199:
            raise ValidationError("MATH 终点必须在 1..1199")
        commands.append(f":MATH:OPTion:END {value}")
    if invert is not None:
        commands.append(f":MATH:OPTion:INVert {_onoff(bool(invert))}")
    if sensitivity is not None:
        value = float(sensitivity)
        steps = round(value / 0.08)
        if not 0 <= steps <= 12 or abs(steps * 0.08 - value) > 1e-6:
            raise ValidationError("逻辑运算灵敏度必须在 0..0.96 div，步进 0.08")
        commands.append(f":MATH:OPTion:SENSitivity {_fmt(value)}")
    if distance is not None:
        value = int(distance)
        if not 3 <= value <= 201:
            raise ValidationError("微分平滑窗口必须在 3..201")
        commands.append(f":MATH:OPTion:DIStance {value}")
    if auto_scale is not None:
        commands.append(f":MATH:OPTion:ASCale {_onoff(bool(auto_scale))}")
    if threshold1_v is not None:
        commands.append(f":MATH:OPTion:THReshold1 {_fmt(float(threshold1_v))}")
    if threshold2_v is not None:
        commands.append(f":MATH:OPTion:THReshold2 {_fmt(float(threshold2_v))}")
    if fx_source1 is not None:
        commands.append(
            f":MATH:OPTion:FX:SOURce1 {normalize_source(fx_source1)}"
        )
    if fx_source2 is not None:
        commands.append(
            f":MATH:OPTion:FX:SOURce2 {normalize_source(fx_source2)}"
        )
    if fx_operator is not None:
        key = str(fx_operator).strip().upper()
        canonical = {
            "ADD": "ADD", "SUBTRACT": "SUBT", "SUBT": "SUBT",
            "MULTIPLY": "MULT", "MULT": "MULT",
            "DIVISION": "DIV", "DIV": "DIV",
        }
        if key not in canonical:
            raise ValidationError("复合运算内层操作只能是 ADD/SUBTRACT/MULTIPLY/DIVISION")
        commands.append(f":MATH:OPTion:FX:OPERator {canonical[key]}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = math_option_status(ctx)
    result["commands"] = commands
    return result
