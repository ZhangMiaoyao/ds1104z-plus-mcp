"""Digital waveform analysis: runs, edges, bus values and edge comparison."""

from __future__ import annotations

from bisect import bisect_left, bisect_right

import numpy as np

from .errors import ValidationError
from .waveform import DigitalWaveform

EDGE_RISE = "RISE"
EDGE_FALL = "FALL"
# Aggregate ceiling for one digital-events response: channels plus bus, each
# capped at max_runs, must fit in this many Python run objects.
MAX_TOTAL_RUNS = 400_000


def _dedupe_channels(
    channels: list[int | str], group_base: int, *, keep_foreign: bool
) -> list[int]:
    from .waveform import normalize_digital_source

    if len(channels) > 16:
        raise ValidationError("channels 一次最多 16 路（D0..D15）")
    seen: list[int] = []
    for channel in channels:
        number = normalize_digital_source(channel)
        if keep_foreign and not group_base <= number < group_base + 8:
            continue
        if number not in seen:
            seen.append(number)
    return seen


def _check_run_budget(max_runs: int, outputs: int) -> None:
    budget = max(0, int(max_runs)) * max(0, int(outputs))
    if budget > MAX_TOTAL_RUNS:
        allowed = MAX_TOTAL_RUNS // max(1, int(outputs))
        raise ValidationError(
            f"max_runs={max_runs} × {outputs} 路输出超过总预算 "
            f"{MAX_TOTAL_RUNS} 个 run/edge；请把 max_runs 降到 {allowed} 或更小，"
            "或减少 channels/总线输出"
        )


def _time_of(waveform: DigitalWaveform, sample_index: int) -> float:
    return waveform.time_at(int(sample_index))


def channel_runs(
    waveform: DigitalWaveform,
    channel: int | str,
    *,
    max_runs: int = 20_000,
) -> dict:
    """Return level runs and edges for one digital channel."""
    number = int(waveform.group_base + _offset(waveform, channel))
    bits = ((waveform.bitmap >> _offset(waveform, channel)) & 1).astype(np.int8)
    total = int(bits.size)
    if total == 0:
        return {"channel": f"D{number}", "runs": [], "edges": [], "truncated": False}
    changes = np.flatnonzero(bits[1:] != bits[:-1]) + 1
    run_count = int(changes.size) + 1
    limit = max(0, int(max_runs))
    # Cap construction, not just the returned slice: a 24 Mpts toggling
    # signal can have millions of runs and would otherwise build a huge
    # Python list only to throw most of it away.
    runs = []
    for index in range(min(run_count, limit + 1)):
        start = 0 if index == 0 else int(changes[index - 1])
        stop = total if index == run_count - 1 else int(changes[index])
        runs.append(
            {
                "t_s": _time_of(waveform, start),
                "level": int(bits[start]),
                "duration_s": float((stop - start) * waveform.x_increment),
            }
        )
    edges = [
        {
            "t_s": _time_of(waveform, int(position)),
            "kind": EDGE_RISE if int(bits[int(position)]) else EDGE_FALL,
        }
        for position in changes[:limit]
    ]
    truncated = run_count > limit or int(changes.size) > limit
    return {
        "channel": f"D{number}",
        "runs": runs[:limit],
        "edges": edges,
        "truncated": truncated,
        "run_count": run_count,
        "edge_count": int(changes.size),
    }


def _offset(waveform: DigitalWaveform, channel: int | str) -> int:
    from .waveform import normalize_digital_source

    number = normalize_digital_source(channel)
    offset = number - waveform.group_base
    if not 0 <= offset < 8:
        raise ValidationError(
            f"{channel} 不在 {waveform.source} 所属的 8 路组内"
        )
    return offset


def bus_runs(
    waveform: DigitalWaveform,
    *,
    max_runs: int = 20_000,
) -> dict:
    """Return runs of the 8-bit group value (bit7..bit0)."""
    total = int(waveform.bitmap.size)
    if total == 0:
        return {"bus": waveform.group_sources, "runs": [], "truncated": False}
    values = waveform.bitmap.astype(np.uint8)
    changes = np.flatnonzero(values[1:] != values[:-1]) + 1
    run_count = int(changes.size) + 1
    limit = max(0, int(max_runs))
    runs = []
    for index in range(min(run_count, limit + 1)):
        start = 0 if index == 0 else int(changes[index - 1])
        stop = total if index == run_count - 1 else int(changes[index])
        runs.append(
            {
                "t_s": _time_of(waveform, start),
                "value": int(values[start]),
                "hex": f"{int(values[start]):02x}",
                "duration_s": float((stop - start) * waveform.x_increment),
            }
        )
    truncated = run_count > limit
    return {
        "bus": waveform.group_sources,
        "runs": runs[:limit],
        "truncated": truncated,
        "run_count": run_count,
    }


def digital_events(
    waveform: DigitalWaveform,
    *,
    channels: list[int | str] | None = None,
    max_runs: int = 20_000,
    include_bus: bool = True,
) -> dict:
    targets = _dedupe_channels(
        channels or list(waveform.group_sources),
        waveform.group_base,
        keep_foreign=False,
    )
    _check_run_budget(max_runs, len(targets) + (1 if include_bus else 0))
    result = {
        "capture_source": waveform.source,
        "group": waveform.group_sources,
        "sample_rate_hz": waveform.sample_rate_hz,
        "channels": [channel_runs(waveform, ch, max_runs=max_runs) for ch in targets],
    }
    if include_bus:
        result["bus"] = bus_runs(waveform, max_runs=max_runs)
    return result


def digital_events_multi(
    waveforms: list[DigitalWaveform],
    *,
    channels: list[int | str] | None = None,
    max_runs: int = 20_000,
    include_bus: bool = True,
) -> dict:
    """Merge channel runs from one or two 8-channel groups (D0-D15)."""
    if not waveforms:
        raise ValidationError("至少需要一个数字采集")
    bases = [waveform.group_base for waveform in waveforms]
    if len(set(bases)) != len(bases):
        raise ValidationError("capture_ids 中包含重复的数字组，请去重后再合并")
    if channels is not None and len(channels) > 16:
        raise ValidationError("channels 一次最多 16 路（D0..D15）")
    selected: list[tuple[DigitalWaveform, list[int]]] = []
    for waveform in waveforms:
        targets = channels if channels is not None else list(waveform.group_sources)
        selected.append(
            (
                waveform,
                _dedupe_channels(
                    targets, waveform.group_base, keep_foreign=True
                ),
            )
        )
    _check_run_budget(
        max_runs,
        sum(len(targets) for _, targets in selected)
        + (len(waveforms) if include_bus else 0),
    )
    all_channels: list[dict] = []
    buses: list[dict] = []
    rates: list[float] = []
    for waveform, targets in selected:
        rates.append(float(waveform.sample_rate_hz))
        for channel in targets:
            all_channels.append(channel_runs(waveform, channel, max_runs=max_runs))
        if include_bus:
            buses.append(bus_runs(waveform, max_runs=max_runs))
    unique_rates = sorted({round(rate, 6) for rate in rates})
    return {
        "capture_sources": [waveform.source for waveform in waveforms],
        "groups": [
            f"D{waveform.group_base}..D{waveform.group_base + 7}"
            for waveform in waveforms
        ],
        "sample_rate_hz": (
            unique_rates[0] if len(unique_rates) == 1 else unique_rates
        ),
        "channels": all_channels,
        "buses": buses,
        "bus": buses[0] if len(buses) == 1 else None,
    }


def _edge_time(item: dict) -> float:
    if "t_s" in item:
        return float(item["t_s"])
    if "time_s" in item:
        return float(item["time_s"])
    if "t_us" in item:
        return float(item["t_us"]) * 1e-6
    if "t" in item:
        return float(item["t"])
    raise ValidationError(f"边沿缺少时间字段（t_s/t_us/t）: {item!r}")


def _edge_kind(item: dict) -> str:
    text = str(item.get("kind") or item.get("edge") or item.get("type") or "").upper()
    if text in ("R", "RISE", "RISING", "+", "1"):
        return EDGE_RISE
    if text in ("F", "FALL", "FALLING", "-", "0"):
        return EDGE_FALL
    return "ANY"


def compare_edges(
    reference: list[dict],
    hardware: list[dict],
    *,
    tolerance_s: float = 50e-9,
) -> dict:
    """Match reference edges against hardware edges within a tolerance."""
    ref = sorted(
        ({"t_s": _edge_time(item), "kind": _edge_kind(item)} for item in reference),
        key=lambda item: item["t_s"],
    )
    hw = sorted(
        ({"t_s": _edge_time(item), "kind": _edge_kind(item)} for item in hardware),
        key=lambda item: item["t_s"],
    )
    used = [False] * len(hw)
    hw_times = [edge["t_s"] for edge in hw]
    matched: list[dict] = []
    shifted: list[dict] = []
    missing: list[dict] = []
    # Bound the total candidate scans.  A huge tolerance over dense captures
    # would otherwise degrade to O(reference x hardware) despite bisect.
    scan_budget = 2_000_000
    scans = 0
    for ref_edge in ref:
        best = None
        best_delta = None
        # Only edges inside the tolerance window can match; bisect avoids the
        # old O(reference x hardware) scan on dense captures.
        left = bisect_left(hw_times, ref_edge["t_s"] - tolerance_s)
        right = bisect_right(hw_times, ref_edge["t_s"] + tolerance_s)
        scans += right - left
        if scans > scan_budget:
            raise ValidationError(
                f"容差窗口内候选边沿超过 {scan_budget} 次扫描；"
                "请减小 tolerance_s 或缩短采集窗口"
            )
        for index in range(left, right):
            if used[index]:
                continue
            hw_edge = hw[index]
            if (
                ref_edge["kind"] != "ANY"
                and hw_edge["kind"] != "ANY"
                and ref_edge["kind"] != hw_edge["kind"]
            ):
                continue
            delta = hw_edge["t_s"] - ref_edge["t_s"]
            if abs(delta) <= tolerance_s and (
                best_delta is None or abs(delta) < abs(best_delta)
            ):
                best = index
                best_delta = delta
        if best is None:
            missing.append(ref_edge)
        else:
            used[best] = True
            entry = {
                "ref_t_s": ref_edge["t_s"],
                "hw_t_s": hw[best]["t_s"],
                "kind": ref_edge["kind"],
                "delta_s": best_delta,
            }
            matched.append(entry)
            if abs(best_delta) > 0:
                shifted.append(entry)
    added = [edge for index, edge in enumerate(hw) if not used[index]]
    divergence = None
    candidates = (
        [item["t_s"] for item in missing]
        + [item["t_s"] for item in added]
        + [item["ref_t_s"] for item in shifted]
    )
    if candidates:
        divergence = min(candidates)
    return {
        "matched_count": len(matched),
        "missing_count": len(missing),
        "added_count": len(added),
        "shifted_count": len(shifted),
        "matched": matched[:200],
        "missing": missing[:200],
        "added": added[:200],
        "shifted": shifted[:200],
        "first_divergence_s": divergence,
        "tolerance_s": tolerance_s,
    }
