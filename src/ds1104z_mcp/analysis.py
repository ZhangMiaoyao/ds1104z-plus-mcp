"""Post-acquisition analysis of captured samples.

Everything here is computed from the saved sample array, not from the
oscilloscope's on-screen measurement engine.  The oscilloscope's own
measurements are available separately through :meth:`DS1104Z.measure`.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable

import numpy as np

from .errors import ValidationError
from .waveform import Waveform

DEFAULT_OPERATIONS = (
    "stats",
    "frequency",
    "duty_cycle",
    "rise_fall",
    "overshoot",
    "edges",
)

ALL_OPERATIONS = DEFAULT_OPERATIONS + ("fft", "histogram")

# Safety caps for pathological captures (e.g. a 24 Mpts full-rate toggle).
# They prevent the pure-Python edge lists from exhausting memory; normal
# 1 kHz..MHz signals are far below these limits.
MAX_SCHMITT_CANDIDATES = 4_000_000
MAX_CROSSINGS = 1_000_000


# ---------------------------------------------------------------------------
# Level / edge helpers
# ---------------------------------------------------------------------------


def _levels(volts: np.ndarray, low_pct: float = 30.0, high_pct: float = 70.0):
    vmin = float(np.min(volts))
    vmax = float(np.max(volts))
    span = vmax - vmin
    return vmin, vmax, vmin + span * low_pct / 100.0, vmin + span * high_pct / 100.0


def _crossings(waveform: Waveform, volts: np.ndarray, level: float) -> list[dict]:
    """All threshold crossings with linear interpolation, vectorised."""
    diff = volts - level
    sign = np.signbit(diff)
    idx = np.where(sign[:-1] != sign[1:])[0]
    if idx.size == 0:
        return []
    if idx.size > MAX_CROSSINGS:
        raise ValidationError(
            f"边沿数 {idx.size} 超过分析上限 {MAX_CROSSINGS}；"
            "请缩短采集或只分析一段数据"
        )
    v0 = volts[idx]
    v1 = volts[idx + 1]
    t0 = waveform.time_for_offsets(idx)
    t1 = waveform.time_for_offsets(idx + 1)
    denominator = v1 - v0
    with np.errstate(divide="ignore", invalid="ignore"):
        fraction = np.where(denominator != 0, (level - v0) / denominator, 0.0)
    crossing_times = t0 + fraction * (t1 - t0)
    rising = v1 > v0
    return [
        {
            "index": int(index),
            "time_s": float(time),
            "rising": bool(is_rising),
        }
        for index, time, is_rising in zip(idx, crossing_times, rising)
    ]


def schmitt_edges(
    volts: np.ndarray,
    *,
    low_pct: float = 30.0,
    high_pct: float = 70.0,
) -> tuple[list[int], list[int], float, float]:
    """Return (rising, falling) sample indices using a Schmitt trigger.

    The hysteresis band (default 30%/70% of the peak-to-peak range) prevents
    noise around a single threshold from producing extra edges.  Only samples
    that cross one of the two thresholds are visited, so this stays fast on
    24 Mpts captures.
    """
    vmin, vmax, low, high = _levels(volts, low_pct, high_pct)
    if vmax <= vmin:
        return [], [], low, high
    high_mask = volts >= high
    low_mask = volts <= low
    # Only the first sample of each contiguous high/low run matters.  Counting
    # every sample inside the runs made a normal square wave hit the cap even
    # though it has very few edges.
    prev_high = np.empty_like(high_mask)
    prev_high[0] = False
    prev_high[1:] = high_mask[:-1]
    prev_low = np.empty_like(low_mask)
    prev_low[0] = False
    prev_low[1:] = low_mask[:-1]
    candidates = np.concatenate(
        [
            np.flatnonzero(high_mask & ~prev_high),
            np.flatnonzero(low_mask & ~prev_low),
        ]
    )
    candidates.sort()
    if candidates.size > MAX_SCHMITT_CANDIDATES:
        raise ValidationError(
            f"阈值候选点 {candidates.size} 超过分析上限 "
            f"{MAX_SCHMITT_CANDIDATES}；请缩短采集或只分析一段数据"
        )
    state: str | None = None
    rising: list[int] = []
    falling: list[int] = []
    for index in candidates.tolist():
        if high_mask[index]:
            if state == "low":
                rising.append(index)
            state = "high"
        elif state == "high":
            falling.append(index)
            state = "low"
        else:
            state = "low"
    return rising, falling, low, high


def _percentile(values: Iterable[float], percentile: float) -> float | None:
    array = np.asarray(list(values), dtype=np.float64)
    if array.size == 0:
        return None
    return float(np.percentile(array, percentile))


# ---------------------------------------------------------------------------
# Individual analyses
# ---------------------------------------------------------------------------


def edge_summary(waveform: Waveform) -> dict:
    volts = waveform.volts
    if waveform.points < 2:
        return {"rising": 0, "falling": 0, "ok": False, "error": "点数不足"}
    rising, falling, low, high = schmitt_edges(volts)
    return {
        "ok": True,
        "rising_edges": len(rising),
        "falling_edges": len(falling),
        "schmitt_low_v": low,
        "schmitt_high_v": high,
        "first_rising_s": waveform.time_at(rising[0]) if rising else None,
        "last_rising_s": waveform.time_at(rising[-1]) if rising else None,
    }


def frequency_analysis(waveform: Waveform) -> dict:
    volts = waveform.volts
    if waveform.points < 4:
        return {"ok": False, "error": "点数不足"}
    rising, _, _, _ = schmitt_edges(volts)
    if len(rising) < 2:
        return {"ok": False, "error": "没有找到两个上升沿"}
    rising_times = waveform.time_for_offsets(np.asarray(rising, dtype=np.int64))
    periods = np.diff(rising_times)
    mean_period = float(np.mean(periods))
    if mean_period <= 0:
        return {"ok": False, "error": "周期为零"}
    jitter = float(np.std(periods))
    return {
        "ok": True,
        "frequency_hz": 1.0 / mean_period,
        "period_s": mean_period,
        "period_min_s": float(np.min(periods)),
        "period_max_s": float(np.max(periods)),
        "period_std_s": jitter,
        "jitter_percent": (jitter / mean_period * 100.0) if mean_period else None,
        "edge_count": len(rising),
    }


def duty_cycle_analysis(waveform: Waveform) -> dict:
    volts = waveform.volts
    if waveform.points < 4:
        return {"ok": False, "error": "点数不足"}
    rising, falling, _, _ = schmitt_edges(volts)
    if not rising or not falling:
        return {"ok": False, "error": "正负边沿不完整"}
    rising_times = waveform.time_for_offsets(np.asarray(rising, dtype=np.int64))
    falling_times = waveform.time_for_offsets(np.asarray(falling, dtype=np.int64))

    high_widths: list[float] = []
    for index, edge in enumerate(rising):
        position = bisect_right(falling, edge)
        if position < len(falling):
            high_widths.append(float(falling_times[position] - rising_times[index]))
    low_widths: list[float] = []
    for index, edge in enumerate(falling):
        position = bisect_right(rising, edge)
        if position < len(rising):
            low_widths.append(float(rising_times[position] - falling_times[index]))

    if not high_widths or not low_widths:
        return {"ok": False, "error": "无法配对高/低电平宽度"}
    high_mean = float(np.mean(high_widths))
    low_mean = float(np.mean(low_widths))
    total = high_mean + low_mean
    return {
        "ok": True,
        "duty_high_percent": high_mean / total * 100.0 if total else None,
        "duty_low_percent": low_mean / total * 100.0 if total else None,
        "high_width_s": high_mean,
        "low_width_s": low_mean,
        "pulse_count": min(len(high_widths), len(low_widths)),
    }


def rise_fall_analysis(waveform: Waveform) -> dict:
    volts = waveform.volts
    if waveform.points < 8:
        return {"ok": False, "error": "点数不足"}
    vmin = float(np.min(volts))
    vmax = float(np.max(volts))
    span = vmax - vmin
    if span <= 0:
        return {"ok": False, "error": "信号无幅度变化"}
    low_level = vmin + span * 0.10
    high_level = vmin + span * 0.90

    low_cross = sorted(
        _crossings(waveform, volts, low_level), key=lambda item: item["index"]
    )
    high_cross = sorted(
        _crossings(waveform, volts, high_level), key=lambda item: item["index"]
    )
    low_indices = [item["index"] for item in low_cross]
    high_indices = [item["index"] for item in high_cross]
    rising_edges, falling_edges, _, _ = schmitt_edges(volts)

    rise_times: list[float] = []
    fall_times: list[float] = []
    for edge in rising_edges:
        position = bisect_right(low_indices, edge) - 1
        if position < 0 or not low_cross[position]["rising"]:
            continue
        low_index = low_cross[position]["index"]
        # The high crossing can be in the same sample interval as the low
        # crossing (e.g. a single-sample step), so search from low_index.
        # Bound it by the next falling edge to avoid pairing across a period.
        fall_position = bisect_right(falling_edges, edge)
        upper_bound = (
            falling_edges[fall_position]
            if fall_position < len(falling_edges)
            else len(volts)
        )
        upper_position = bisect_left(high_indices, low_index)
        while (
            upper_position < len(high_cross)
            and not high_cross[upper_position]["rising"]
        ):
            upper_position += 1
        if (
            upper_position < len(high_cross)
            and high_cross[upper_position]["index"] <= upper_bound
        ):
            rise_times.append(
                high_cross[upper_position]["time_s"] - low_cross[position]["time_s"]
            )
    for edge in falling_edges:
        position = bisect_right(high_indices, edge) - 1
        if position < 0 or high_cross[position]["rising"]:
            continue
        high_index = high_cross[position]["index"]
        rise_position = bisect_right(rising_edges, edge)
        lower_bound = (
            rising_edges[rise_position]
            if rise_position < len(rising_edges)
            else len(volts)
        )
        lower_position = bisect_left(low_indices, high_index)
        while lower_position < len(low_cross) and low_cross[lower_position]["rising"]:
            lower_position += 1
        if (
            lower_position < len(low_cross)
            and low_cross[lower_position]["index"] <= lower_bound
        ):
            fall_times.append(
                low_cross[lower_position]["time_s"] - high_cross[position]["time_s"]
            )

    def summarise(values: list[float], name: str) -> dict:
        if not values:
            return {"ok": False, "error": f"没有找到{name}沿"}
        array = np.asarray(values, dtype=np.float64)
        return {
            "ok": True,
            "count": int(array.size),
            "mean_s": float(np.mean(array)),
            "median_s": float(np.median(array)),
            "min_s": float(np.min(array)),
            "max_s": float(np.max(array)),
        }

    return {
        "ok": bool(rise_times or fall_times),
        "low_level_v": low_level,
        "high_level_v": high_level,
        "rise": summarise(rise_times, "上升"),
        "fall": summarise(fall_times, "下降"),
    }


def overshoot_analysis(waveform: Waveform) -> dict:
    volts = waveform.volts
    if waveform.points < 10:
        return {"ok": False, "error": "点数不足"}
    vmin = float(np.min(volts))
    vmax = float(np.max(volts))
    span = vmax - vmin
    if span <= 0:
        return {"ok": False, "error": "信号无幅度变化"}
    top = float(np.percentile(volts, 99.9))
    base = float(np.percentile(volts, 0.1))
    return {
        "ok": True,
        "vmax": vmax,
        "vmin": vmin,
        "vtop_p999": top,
        "vbase_p001": base,
        "overshoot_percent": max(0.0, (vmax - top) / span * 100.0),
        "preshoot_percent": max(0.0, (base - vmin) / span * 100.0),
    }


def fft_analysis(
    waveform: Waveform,
    *,
    fft_points: int = 262_144,
    max_peaks: int = 5,
    window: str = "hann",
    min_freq_hz: float | None = None,
    max_auto_points: int = 8_000_000,
) -> dict:
    volts = waveform.volts
    if waveform.points < 16:
        return {"ok": False, "error": "点数不足"}
    sample_rate = waveform.sample_rate_hz
    if sample_rate <= 0:
        return {"ok": False, "error": "采样率无效"}

    requested = min(max(16, int(fft_points)), waveform.points)
    count = requested
    auto_expanded = False
    dominant_estimate = None
    estimated = frequency_analysis(waveform)
    if estimated.get("ok"):
        dominant_estimate = estimated.get("frequency_hz")
        if dominant_estimate and dominant_estimate > 0:
            # A short window (< a few cycles) makes the FFT peak meaningless.
            desired = int(4.0 * sample_rate / dominant_estimate)
            if desired > count:
                count = min(
                    waveform.points,
                    max(count, min(desired, int(max_auto_points))),
                )
                auto_expanded = count > requested

    data = volts[:count].astype(np.float64)
    data = data - np.mean(data)

    window_name = window.strip().lower()
    if window_name in ("hann", "hanning"):
        weights = np.hanning(count)
    elif window_name == "hamming":
        weights = np.hamming(count)
    elif window_name == "blackman":
        weights = np.blackman(count)
    elif window_name in ("rect", "rectangle", "none"):
        weights = np.ones(count)
    else:
        return {"ok": False, "error": f"不支持的窗函数: {window}"}

    spectrum = np.fft.rfft(data * weights)
    amplitude = np.abs(spectrum) / (count * np.mean(weights))
    amplitude[1:-1] *= 2.0
    frequencies = np.fft.rfftfreq(count, d=1.0 / sample_rate)
    amplitude[0] = 0.0

    if min_freq_hz is None:
        min_freq_hz = 2.0 * sample_rate / count
    mask = frequencies >= min_freq_hz
    if not np.any(mask):
        return {"ok": False, "error": "频率轴为空"}
    candidate_indices = np.where(mask)[0]
    # Local maxima only.
    peak_indices: list[int] = []
    for index in candidate_indices:
        if index == 0:
            continue
        if amplitude[index] >= amplitude[index - 1] and (
            index + 1 >= amplitude.size or amplitude[index] >= amplitude[index + 1]
        ):
            peak_indices.append(int(index))
    peak_indices.sort(key=lambda i: amplitude[i], reverse=True)
    top = peak_indices[: max(1, int(max_peaks))]
    max_amplitude = float(amplitude[top[0]]) if top else 0.0
    peaks = [
        {
            "frequency_hz": float(frequencies[index]),
            "amplitude_v": float(amplitude[index]),
            "relative_db": (
                20.0 * float(np.log10(amplitude[index] / max_amplitude))
                if max_amplitude > 0 and amplitude[index] > 0
                else None
            ),
        }
        for index in top
    ]
    return {
        "ok": True,
        "used_points": count,
        "requested_points": requested,
        "auto_expanded": auto_expanded,
        "dominant_frequency_estimate_hz": dominant_estimate,
        "window": window_name,
        "bin_width_hz": sample_rate / count,
        "nyquist_hz": sample_rate / 2.0,
        "fundamental_hz": peaks[0]["frequency_hz"] if peaks else None,
        "peaks": peaks,
    }


def histogram_analysis(waveform: Waveform, bins: int = 100) -> dict:
    volts = waveform.volts
    if volts.size < 2:
        return {"ok": False, "error": "点数不足"}
    counts, edges = np.histogram(volts, bins=max(2, min(int(bins), 1000)))
    centers = (edges[:-1] + edges[1:]) / 2.0
    return {
        "ok": True,
        "bins": int(counts.size),
        "centers_v": [float(value) for value in centers],
        "counts": [int(value) for value in counts],
    }


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def parse_operations(operations: str | Iterable[str] | None) -> list[str]:
    if operations is None:
        return list(DEFAULT_OPERATIONS)
    if isinstance(operations, str):
        requested = [item.strip().lower() for item in operations.split(",") if item.strip()]
    else:
        requested = [str(item).strip().lower() for item in operations if str(item).strip()]
    if not requested:
        return list(DEFAULT_OPERATIONS)
    unknown = [item for item in requested if item not in ALL_OPERATIONS]
    if unknown:
        raise ValueError(
            f"未知分析项: {', '.join(unknown)}；支持: {', '.join(ALL_OPERATIONS)}"
        )
    return requested


def analyze_waveform(
    waveform: Waveform,
    operations: str | Iterable[str] | None = None,
    *,
    fft_points: int = 262_144,
    max_peaks: int = 5,
) -> dict:
    requested = parse_operations(operations)
    result: dict = {
        "channel": waveform.channel,
        "points": waveform.points,
        "sample_rate_hz": waveform.sample_rate_hz,
        "duration_s": waveform.duration_s,
        "start_point": waveform.start_point,
        "stop_point": waveform.stop_point,
        "operations": requested,
    }
    for operation in requested:
        try:
            if operation == "stats":
                result["stats"] = waveform.stats()
            elif operation == "edges":
                result["edges"] = edge_summary(waveform)
            elif operation == "frequency":
                result["frequency"] = frequency_analysis(waveform)
            elif operation == "duty_cycle":
                result["duty_cycle"] = duty_cycle_analysis(waveform)
            elif operation == "rise_fall":
                result["rise_fall"] = rise_fall_analysis(waveform)
            elif operation == "overshoot":
                result["overshoot"] = overshoot_analysis(waveform)
            elif operation == "fft":
                result["fft"] = fft_analysis(
                    waveform, fft_points=fft_points, max_peaks=max_peaks
                )
            elif operation == "histogram":
                result["histogram"] = histogram_analysis(waveform)
        except Exception as exc:  # noqa: BLE001 - analysis must never take down a capture
            result[operation] = {"ok": False, "error": str(exc)}
    return result
