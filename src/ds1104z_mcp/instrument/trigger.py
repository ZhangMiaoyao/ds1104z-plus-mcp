"""Trigger domain functions.

Global, edge, pulse, slope, video and generic advanced-trigger parameter
configuration live here.  Source accounting, LA toggling around memory-depth
changes and run/stop coordination stay on the facade because they touch several
domains at once.
"""

from __future__ import annotations

import time

from ..errors import ValidationError
from ..waveform import normalize_channel, normalize_digital_source
from .context import InstrumentContext
from .helpers import _fmt, _is_num, _lookup, _onoff, _scpi_token, normalize_source
from .tables import (
    EDGE_SLOPES,
    PULSE_WHEN,
    SLOPE_WHEN,
    SLOPE_WINDOWS,
    TRIGGER_COUPLINGS,
    TRIGGER_MODES,
    TRIGGER_PARAM_NAMES,
    TRIGGER_PARAM_PREFIX,
    TRIGGER_PARAM_QUERY_SKIP,
    TRIGGER_SOURCE_PARAM_NAMES,
    TRIGGER_SWEEPS,
    TRIGGER_VALUE_ALIASES,
    VIDEO_POLARITIES,
    VIDEO_STANDARDS,
    VIDEO_SYNCS,
)

ADVANCED_TRIGGER_MODES = frozenset(
    {
        "RUNT", "WIND", "TIM", "PATT", "DUR", "DEL", "SHOL", "NEDG",
        "RS232", "IIC", "SPI",
    }
)


def trigger_global(ctx: InstrumentContext) -> dict:
    return {
        "mode": ctx._safe(":TRIGger:MODE?"),
        "sweep": ctx._safe(":TRIGger:SWEep?"),
        "coupling": ctx._safe(":TRIGger:COUPling?"),
        "holdoff_s": ctx._safe_float(":TRIGger:HOLDoff?"),
        "noise_reject": ctx._safe_bool(":TRIGger:NREJect?"),
        "state": ctx._safe(":TRIGger:STATus?"),
        "position": ctx._safe(":TRIGger:POSition?"),
    }


def configure_trigger(
    ctx: InstrumentContext,
    *,
    mode: str | None = None,
    sweep: str | None = None,
    coupling: str | None = None,
    holdoff_s: float | None = None,
    noise_reject: bool | None = None,
) -> dict:
    commands: list[str] = []
    if mode is not None:
        commands.append(f":TRIGger:MODE {_lookup(TRIGGER_MODES, mode, 'trigger mode')}")
    if sweep is not None:
        commands.append(f":TRIGger:SWEep {_lookup(TRIGGER_SWEEPS, sweep, 'sweep')}")
    if coupling is not None:
        commands.append(f":TRIGger:COUPling {_lookup(TRIGGER_COUPLINGS, coupling, 'trigger coupling')}")
    if holdoff_s is not None:
        value = float(holdoff_s)
        if not 16e-9 <= value <= 10.0:
            raise ValidationError("触发释抑必须在 16ns..10s")
        commands.append(f":TRIGger:HOLDoff {_fmt(value)}")
    if noise_reject is not None:
        commands.append(f":TRIGger:NREJect {_onoff(noise_reject)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return trigger_global(ctx)


def _require_trigger_source_displayed(
    ctx: InstrumentContext, source: int | str
) -> None:
    """Reject sources the firmware would silently ignore.

    On 00.04.05.SP2 a channel that is not displayed cannot be selected as an
    analog trigger source: the write returns normally but the query still shows
    the old source.  Digital sources additionally require LA and that Dn itself
    to be displayed.
    """
    text = str(source).strip().upper()
    if text.startswith("D"):
        number = normalize_digital_source(source)
        if not ctx._safe_bool(":LA:STATe?"):
            raise ValidationError("数字触发源要求 LA 已开启")
        if not ctx._digital_display(number):
            raise ValidationError(f"D{number} 未显示，不能作为触发源")
        return
    channel = normalize_channel(source)
    if not ctx._safe_bool(f":CHAN{channel}:DISPlay?"):
        raise ValidationError(
            f"CH{channel} 未显示；该固件会静默忽略未显示通道的触发源设置。"
            "请先开启该通道显示，或改用已显示通道。"
        )


def edge_trigger(ctx: InstrumentContext) -> dict:
    return {
        "source": ctx._safe(":TRIGger:EDGe:SOURce?"),
        "slope": ctx._safe(":TRIGger:EDGe:SLOPe?"),
        "level_v": ctx._safe_float(":TRIGger:EDGe:LEVel?"),
    }


def configure_edge_trigger(
    ctx: InstrumentContext,
    *,
    source: int | str | None = None,
    level_v: float | None = None,
    slope: str | None = None,
) -> dict:
    commands = [":TRIGger:MODE EDGE"]
    if source is not None:
        text = str(source).strip().upper()
        if text == "AC":
            source_text = "AC"
        elif text.startswith("D"):
            _require_trigger_source_displayed(ctx, source)
            source_text = f"D{normalize_digital_source(source)}"
        else:
            _require_trigger_source_displayed(ctx, source)
            source_text = f"CHANnel{normalize_channel(source)}"
        commands.append(f":TRIGger:EDGe:SOURce {source_text}")
    if level_v is not None:
        commands.append(f":TRIGger:EDGe:LEVel {_fmt(level_v)}")
    if slope is not None:
        commands.append(f":TRIGger:EDGe:SLOPe {_lookup(EDGE_SLOPES, slope, 'edge slope')}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return edge_trigger(ctx)


def pulse_trigger(ctx: InstrumentContext) -> dict:
    return {
        "source": ctx._safe(":TRIGger:PULSe:SOURce?"),
        "when": ctx._safe(":TRIGger:PULSe:WHEN?"),
        "width_s": ctx._safe_float(":TRIGger:PULSe:WIDTh?"),
        "upper_width_s": ctx._safe_float(":TRIGger:PULSe:UWIDth?"),
        "lower_width_s": ctx._safe_float(":TRIGger:PULSe:LWIDth?"),
        "level_v": ctx._safe_float(":TRIGger:PULSe:LEVel?"),
    }


def configure_pulse_trigger(
    ctx: InstrumentContext,
    *,
    source: int | None = None,
    when: str | None = None,
    width_s: float | None = None,
    upper_width_s: float | None = None,
    lower_width_s: float | None = None,
    level_v: float | None = None,
) -> dict:
    commands = [":TRIGger:MODE PULSe"]
    if source is not None:
        _require_trigger_source_displayed(ctx, source)
        commands.append(f":TRIGger:PULSe:SOURce CHANnel{normalize_channel(source)}")
    if when is not None:
        commands.append(f":TRIGger:PULSe:WHEN {_lookup(PULSE_WHEN, when, 'pulse when')}")
    if width_s is not None:
        if float(width_s) <= 0:
            raise ValidationError("width_s 必须大于 0")
        commands.append(f":TRIGger:PULSe:WIDTh {_fmt(width_s)}")
    if upper_width_s is not None:
        commands.append(f":TRIGger:PULSe:UWIDth {_fmt(upper_width_s)}")
    if lower_width_s is not None:
        commands.append(f":TRIGger:PULSe:LWIDth {_fmt(lower_width_s)}")
    if level_v is not None:
        commands.append(f":TRIGger:PULSe:LEVel {_fmt(level_v)}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return pulse_trigger(ctx)


def slope_trigger(ctx: InstrumentContext) -> dict:
    return {
        "source": ctx._safe(":TRIGger:SLOPe:SOURce?"),
        "when": ctx._safe(":TRIGger:SLOPe:WHEN?"),
        "time_s": ctx._safe_float(":TRIGger:SLOPe:TIME?"),
        "upper_time_s": ctx._safe_float(":TRIGger:SLOPe:TUPPer?"),
        "lower_time_s": ctx._safe_float(":TRIGger:SLOPe:TLOWer?"),
        "window": ctx._safe(":TRIGger:SLOPe:WINDow?"),
        "level_a_v": ctx._safe_float(":TRIGger:SLOPe:ALEVel?"),
        "level_b_v": ctx._safe_float(":TRIGger:SLOPe:BLEVel?"),
    }


def configure_slope_trigger(
    ctx: InstrumentContext,
    *,
    source: int | None = None,
    when: str | None = None,
    time_s: float | None = None,
    upper_time_s: float | None = None,
    lower_time_s: float | None = None,
    window: str | None = None,
    level_a_v: float | None = None,
    level_b_v: float | None = None,
) -> dict:
    commands = [":TRIGger:MODE SLOPe"]
    if source is not None:
        _require_trigger_source_displayed(ctx, source)
        commands.append(f":TRIGger:SLOPe:SOURce CHANnel{normalize_channel(source)}")
    if when is not None:
        commands.append(f":TRIGger:SLOPe:WHEN {_lookup(SLOPE_WHEN, when, 'slope when')}")
    if time_s is not None:
        commands.append(f":TRIGger:SLOPe:TIME {_fmt(time_s)}")
    if upper_time_s is not None:
        commands.append(f":TRIGger:SLOPe:TUPPer {_fmt(upper_time_s)}")
    if lower_time_s is not None:
        commands.append(f":TRIGger:SLOPe:TLOWer {_fmt(lower_time_s)}")
    if window is not None:
        commands.append(f":TRIGger:SLOPe:WINDow {_lookup(SLOPE_WINDOWS, window, 'slope window')}")
    if level_a_v is not None:
        commands.append(f":TRIGger:SLOPe:ALEVel {_fmt(level_a_v)}")
    if level_b_v is not None:
        commands.append(f":TRIGger:SLOPe:BLEVel {_fmt(level_b_v)}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return slope_trigger(ctx)


def video_trigger(ctx: InstrumentContext) -> dict:
    return {
        "source": ctx._safe(":TRIGger:VIDeo:SOURce?"),
        "polarity": ctx._safe(":TRIGger:VIDeo:POLarity?"),
        "sync": ctx._safe(":TRIGger:VIDeo:MODE?"),
        "line": ctx._safe(":TRIGger:VIDeo:LINE?"),
        "standard": ctx._safe(":TRIGger:VIDeo:STANdard?"),
        "level_v": ctx._safe_float(":TRIGger:VIDeo:LEVel?"),
    }


def configure_video_trigger(
    ctx: InstrumentContext,
    *,
    source: int | None = None,
    polarity: str | None = None,
    sync: str | None = None,
    line: int | None = None,
    standard: str | None = None,
    level_v: float | None = None,
) -> dict:
    commands = [":TRIGger:MODE VIDeo"]
    if source is not None:
        _require_trigger_source_displayed(ctx, source)
        commands.append(f":TRIGger:VIDeo:SOURce CHANnel{normalize_channel(source)}")
    if polarity is not None:
        commands.append(f":TRIGger:VIDeo:POLarity {_lookup(VIDEO_POLARITIES, polarity, 'video polarity')}")
    if sync is not None:
        commands.append(f":TRIGger:VIDeo:MODE {_lookup(VIDEO_SYNCS, sync, 'video sync')}")
    if line is not None:
        value = int(line)
        if not 1 <= value <= 625:
            raise ValidationError("video line 必须在 1..625")
        commands.append(f":TRIGger:VIDeo:LINE {value}")
    if standard is not None:
        commands.append(f":TRIGger:VIDeo:STANdard {_lookup(VIDEO_STANDARDS, standard, 'video standard')}")
    if level_v is not None:
        commands.append(f":TRIGger:VIDeo:LEVel {_fmt(level_v)}")
    ctx.transport.send_many(commands)
    time.sleep(0.05)
    return video_trigger(ctx)


def trigger_info(ctx: InstrumentContext) -> dict:
    return {
        "global": ctx.trigger_global(),
        "edge": ctx.edge_trigger(),
        "pulse": ctx.pulse_trigger(),
        "slope": ctx.slope_trigger(),
        "video": ctx.video_trigger(),
    }


def _advanced_trigger_key(mode: str) -> str:
    key = _lookup(TRIGGER_MODES, mode, "trigger mode")
    if key not in ADVANCED_TRIGGER_MODES:
        raise ValidationError(
            f"{mode} 不是高级触发模式；EDGE/PULSE/SLOPE/VIDEO 请用专用工具"
        )
    return key


def _advanced_trigger_value(key: str, name: str, value: object) -> str:
    aliases = TRIGGER_VALUE_ALIASES.get((key, name))
    if aliases is None:
        return _trigger_param_value(name, value)
    text = str(value).strip().upper()
    if text not in aliases:
        raise ValidationError(
            f"{key} 的 {name} 不支持 {value!r}；可选: {sorted(set(aliases.values()))}"
        )
    return aliases[text]


def _trigger_param_value(name: str, value: object) -> str:
    if name in TRIGGER_SOURCE_PARAM_NAMES:
        return normalize_source(value, allow_math=False)
    if name == "pattern":
        return _scpi_token(value)
    if _is_num(value):
        return _fmt(float(value))  # type: ignore[arg-type]
    return _scpi_token(value)


def trigger_params_status(ctx: InstrumentContext, mode: str) -> dict:
    key = _advanced_trigger_key(mode)
    params: dict[str, str | None] = {}
    skipped: list[str] = []
    for name, suffix in TRIGGER_PARAM_NAMES[key].items():
        if (key, name) in TRIGGER_PARAM_QUERY_SKIP:
            skipped.append(name)
            continue
        params[name] = ctx._safe(f"{TRIGGER_PARAM_PREFIX[key]}:{suffix}?")
    return {
        "mode": key,
        "params": params,
        "skipped": skipped,
        "note": (
            "DURATION 的参数查询和 PATTERN:LEVel 在该固件上会超时，已跳过"
            if skipped
            else None
        ),
    }


def configure_trigger_params(
    ctx: InstrumentContext, mode: str, params: dict
) -> dict:
    key = _advanced_trigger_key(mode)
    names = TRIGGER_PARAM_NAMES[key]
    commands: list[str] = []
    for name, value in params.items():
        suffix = names.get(str(name).strip().lower())
        if suffix is None:
            raise ValidationError(
                f"{key} 不支持参数 {name!r}；可用: {sorted(names)}"
            )
        field = str(name).strip().lower()
        if field in TRIGGER_SOURCE_PARAM_NAMES:
            _require_trigger_source_displayed(ctx, value)  # type: ignore[arg-type]
        text = _advanced_trigger_value(key, field, value)
        commands.append(f"{TRIGGER_PARAM_PREFIX[key]}:{suffix} {text}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    return {
        "mode": key,
        "commands": commands,
        "status": ctx.trigger_params_status(key),
    }
