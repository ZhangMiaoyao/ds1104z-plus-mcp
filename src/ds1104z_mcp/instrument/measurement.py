"""Measurement domain functions for the DS1104Z-Plus."""

from __future__ import annotations

import time
from collections.abc import Sequence

from ..errors import ScopeError, ValidationError
from ..waveform import normalize_channel
from .context import InstrumentContext
from .helpers import _lookup, _measurement_item, _onoff, normalize_source
from .tables import (
    MEASUREMENT_ITEMS,
    MEASUREMENT_SCPI_NAMES,
    MEASUREMENT_STATS,
    TWO_SOURCE_ITEMS,
)

# -- measurements ------------------------------------------------------

def measure(ctx: InstrumentContext, channel: int | str = 1, items: Sequence[str] = (), channel_b: int | str | None = None) -> dict:
    source_text = normalize_source(channel)
    ch = (
        int(source_text[7:])
        if source_text.startswith("CHANnel")
        else None
    )
    ch_b = normalize_channel(channel_b) if channel_b is not None else None
    result: dict[str, dict] = {}
    for item in items:
        canonical = _lookup(MEASUREMENT_ITEMS, item, "measurement item")
        wire_item = MEASUREMENT_SCPI_NAMES.get(canonical, canonical)
        if canonical in TWO_SOURCE_ITEMS:
            if ch is None or ch_b is None:
                raise ValidationError(
                    f"{canonical} 需要两个模拟源 CH1..CH4"
                )
            # Two-source items (RDEL/RPHA/FDEL/FPHA) can take >15 s to
            # compute on 00.04.05.SP2 and would otherwise drop the link.
            raw = ctx.transport.query(
                f":MEASure:ITEM? {wire_item},CHANnel{ch},CHANnel{ch_b}",
                timeout=30.0,
            )
        else:
            raw = ctx.transport.query(
                f":MEASure:ITEM? {wire_item},{source_text}", timeout=15.0
            )
        try:
            value = float(raw)
        except ValueError:
            value = None
        result[canonical] = {"raw": raw, "value": value}
        # The measurement engine needs a moment before the next item,
        # otherwise back-to-back two-source queries can time out.
        time.sleep(0.2)
    return {
        "channel": ch,
        "source": source_text,
        "channel_b": ch_b,
        "items": result,
    }

def measure_statistics(
    ctx: InstrumentContext,
    channel: int | str = 1,
    items: Sequence[str] = (),
    stat_type: str = "MAX",
    *,
    allow_acquire: bool = True,
) -> dict:
    source_text = normalize_source(channel)
    ch = (
        int(source_text[7:])
        if source_text.startswith("CHANnel")
        else None
    )
    stat = _lookup(MEASUREMENT_STATS, stat_type, "statistics type")
    canonical_items = [
        _lookup(MEASUREMENT_ITEMS, item, "measurement item") for item in items
    ]
    for canonical in canonical_items:
        if canonical in TWO_SOURCE_ITEMS:
            raise ValidationError(
                f"{canonical} 需要两个源，统计测量暂不支持；"
                "请用 measure(channel_b=...) 查询瞬时值"
            )
    wire_items = [
        MEASUREMENT_SCPI_NAMES.get(canonical, canonical)
        for canonical in canonical_items
    ]
    try:
        was_running = ctx.trigger_state().strip().upper() not in ("STOP", "TD")
    except Exception:  # noqa: BLE001 - unknown state: leave it alone
        was_running = True
    if not was_running:
        if not allow_acquire:
            raise ScopeError(
                "示波器处于 STOP；统计需要 RUN 累计，已拒绝隐式重新采集。"
                "请先 scope_run，或设置 allow_acquire=true"
            )
        if ctx._safe_bool(":FUNCtion:WRECord:ENABle?"):
            raise ScopeError(
                "波形录制已开启；统计的隐式 RUN 会破坏录制。"
                "请先停止录制，或先 scope_run 再查询"
            )
        # Statistics only accumulate while the scope is acquiring.
        ctx.transport.write(":RUN")
        time.sleep(0.4)
    try:
        if canonical_items:
            # The scope needs the statistic display and the measurement
            # item enabled; otherwise the first query returns 9.9E37.
            ctx.transport.send_many(
                [":MEASure:STATistic:DISPlay ON"]
                + [
                    f":MEASure:ITEM {wire},{source_text}"
                    for wire in wire_items
                ]
            )
            time.sleep(1.2)
        result: dict[str, dict] = {}
        for canonical, wire in zip(canonical_items, wire_items):
            raw = ctx.transport.query(
                f":MEASure:STATistic:ITEM? {stat},{wire},{source_text}",
                timeout=5.0,
            )
            try:
                value = float(raw)
            except ValueError:
                value = None
            result[canonical] = {"raw": raw, "value": value}
        return {
            "channel": ch,
            "source": source_text,
            "stat_type": stat,
            "items": result,
        }
    finally:
        if not was_running:
            try:
                ctx.transport.write(":STOP")
                time.sleep(0.1)
            except Exception:  # noqa: BLE001, S110 - best effort restore
                pass

def measurement_status(ctx: InstrumentContext) -> dict:
    return {
        "source": ctx._safe(":MEASure:SOURce?"),
        "all_display": ctx._safe_bool(":MEASure:ADISplay?"),
        "all_sources": ctx._safe(":MEASure:AMSource?"),
        "statistics_display": ctx._safe_bool(":MEASure:STATistic:DISPlay?"),
        "statistics_mode": ctx._safe(":MEASure:STATistic:MODE?"),
        "threshold_upper": ctx._safe_float(":MEASure:SETup:MAX?"),
        "threshold_middle": ctx._safe_float(":MEASure:SETup:MID?"),
        "threshold_lower": ctx._safe_float(":MEASure:SETup:MIN?"),
        "delay_source_a": ctx._safe(":MEASure:SETup:DSA?"),
        "delay_source_b": ctx._safe(":MEASure:SETup:DSB?"),
        "phase_source_a": ctx._safe(":MEASure:SETup:PSA?"),
        "phase_source_b": ctx._safe(":MEASure:SETup:PSB?"),
        "counter_source": ctx._safe(":MEASure:COUNter:SOURce?"),
        "counter_value_hz": ctx._safe_float(":MEASure:COUNter:VALue?"),
    }

def configure_measurement(
    ctx: InstrumentContext,
    *,
    source: int | str | None = None,
    all_display: bool | None = None,
    all_sources: Sequence[int | str] | None = None,
    statistics_display: bool | None = None,
    statistics_mode: str | None = None,
    threshold_upper: int | None = None,
    threshold_middle: int | None = None,
    threshold_lower: int | None = None,
    delay_source_a: int | None = None,
    delay_source_b: int | None = None,
    phase_source_a: int | None = None,
    phase_source_b: int | None = None,
    counter_source: int | str | None = None,
    clear_items: str | None = None,
    recover_items: str | None = None,
    statistics_reset: bool = False,
) -> dict:
    commands: list[str] = []
    if source is not None:
        commands.append(f":MEASure:SOURce {normalize_source(source)}")
    if all_display is not None:
        commands.append(f":MEASure:ADISplay {_onoff(all_display)}")
    if all_sources:
        channels = ",".join(normalize_source(ch) for ch in all_sources)
        commands.append(f":MEASure:AMSource {channels}")
    if statistics_display is not None:
        commands.append(f":MEASure:STATistic:DISPlay {_onoff(statistics_display)}")
    if statistics_mode is not None:
        value = statistics_mode.strip().upper()
        if value in ("DIFFERENCE", "DIFF"):
            value = "DIFF"
        elif value in ("EXTREMUM", "EXTREMUM", "EXTR"):
            value = "EXTR"
        else:
            raise ValidationError("statistics_mode 只能是 DIFF/EXTR")
        commands.append(f":MEASure:STATistic:MODE {value}")
    for name, value, low, high in (
        ("threshold_upper", threshold_upper, 7, 95),
        ("threshold_middle", threshold_middle, 6, 94),
        ("threshold_lower", threshold_lower, 5, 93),
    ):
        if value is not None:
            if not low <= int(value) <= high:
                raise ValidationError(f"{name} 必须在 {low}..{high}")
            suffix = {"threshold_upper": "MAX", "threshold_middle": "MID", "threshold_lower": "MIN"}[name]
            commands.append(f":MEASure:SETup:{suffix} {int(value)}")
    if delay_source_a is not None:
        commands.append(f":MEASure:SETup:DSA CHANnel{normalize_channel(delay_source_a)}")
    if delay_source_b is not None:
        commands.append(f":MEASure:SETup:DSB CHANnel{normalize_channel(delay_source_b)}")
    if phase_source_a is not None:
        commands.append(f":MEASure:SETup:PSA CHANnel{normalize_channel(phase_source_a)}")
    if phase_source_b is not None:
        commands.append(f":MEASure:SETup:PSB CHANnel{normalize_channel(phase_source_b)}")
    if counter_source is not None:
        text = str(counter_source).strip().upper()
        if text == "OFF":
            commands.append(":MEASure:COUNter:SOURce OFF")
        else:
            commands.append(
                f":MEASure:COUNter:SOURce {normalize_source(counter_source)}"
            )
    if clear_items is not None:
        commands.append(f":MEASure:CLEar {_measurement_item(clear_items)}")
    if recover_items is not None:
        commands.append(f":MEASure:RECover {_measurement_item(recover_items)}")
    if statistics_reset:
        commands.append(":MEASure:STATistic:RESet")
    if commands:
        ctx.transport.send_many(commands)
        # The frequency counter needs one gate period to settle; without
        # this the first read can be a stale 43 Hz instead of 1 kHz.
        time.sleep(0.6 if counter_source is not None else 0.05)
    return ctx.measurement_status()

def frequency_counter(ctx: InstrumentContext, *, allow_acquire: bool = True) -> dict:
    try:
        was_running = ctx.trigger_state().strip().upper() not in ("STOP", "TD")
    except Exception:  # noqa: BLE001 - unknown state: leave it alone
        was_running = True
    if not was_running:
        if not allow_acquire:
            raise ScopeError(
                "示波器处于 STOP；频率计需要 RUN 采样，已拒绝隐式重新采集"
            )
        if ctx._safe_bool(":FUNCtion:WRECord:ENABle?"):
            raise ScopeError(
                "波形录制已开启；频率计的隐式 RUN 会破坏录制"
            )
        # The counter reports 0 while the scope is stopped.
        ctx.transport.write(":RUN")
        time.sleep(0.8)
    try:
        return {
            "source": ctx._safe(":MEASure:COUNter:SOURce?"),
            "value_hz": ctx._safe_float(":MEASure:COUNter:VALue?"),
        }
    finally:
        if not was_running:
            try:
                ctx.transport.write(":STOP")
                time.sleep(0.1)
            except Exception:  # noqa: BLE001, S110 - best effort restore
                pass
