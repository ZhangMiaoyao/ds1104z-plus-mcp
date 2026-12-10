from __future__ import annotations

import numpy as np
import pytest
from conftest import make_waveform

from ds1104z_mcp.analysis import (
    analyze_waveform,
    duty_cycle_analysis,
    edge_summary,
    fft_analysis,
    frequency_analysis,
    histogram_analysis,
    overshoot_analysis,
    parse_operations,
    rise_fall_analysis,
    schmitt_edges,
)


def test_sine_frequency(sine_waveform):
    result = frequency_analysis(sine_waveform)
    assert result["ok"] is True
    assert result["frequency_hz"] == pytest.approx(1000.0, rel=1e-3)
    assert result["period_s"] == pytest.approx(0.001, rel=1e-3)
    assert result["edge_count"] >= 19


def test_sine_duty(sine_waveform):
    result = duty_cycle_analysis(sine_waveform)
    assert result["ok"] is True
    assert result["duty_high_percent"] == pytest.approx(50.0, abs=1.0)
    assert result["duty_low_percent"] == pytest.approx(50.0, abs=1.0)


def test_square_duty(square_waveform):
    result = duty_cycle_analysis(square_waveform)
    assert result["ok"] is True
    assert result["duty_high_percent"] == pytest.approx(50.0, abs=0.1)


def test_rise_fall_times():
    sample_rate = 1_000_000.0
    period = 1000
    ramp = 100
    count = 20_000
    volts = np.empty(count)
    for index in range(count):
        phase = index % period
        if phase < ramp:
            volts[index] = -1.0 + 2.0 * phase / ramp
        elif phase < ramp + 400:
            volts[index] = 1.0
        elif phase < 2 * ramp + 400:
            volts[index] = 1.0 - 2.0 * (phase - ramp - 400) / ramp
        else:
            volts[index] = -1.0
    waveform = make_waveform(volts, sample_rate_hz=sample_rate)
    result = rise_fall_analysis(waveform)
    assert result["ok"] is True
    assert result["rise"]["ok"] is True
    assert result["fall"]["ok"] is True
    # 10%..90% of a 100-sample ramp is 80 samples.
    assert result["rise"]["mean_s"] == pytest.approx(80e-6, rel=0.1)
    assert result["fall"]["mean_s"] == pytest.approx(80e-6, rel=0.1)


def test_rise_fall_ignores_top_ringing():
    count = 20_000
    sample_rate = 1_000_000.0
    index = np.arange(count)
    base = np.where((index % 1000) < 500, 1.0, -1.0)
    ringing = 0.08 * np.sin(2 * np.pi * index / 7.0)
    waveform = make_waveform(base + ringing, sample_rate_hz=sample_rate)
    result = rise_fall_analysis(waveform)
    assert result["ok"] is True
    assert result["rise"]["count"] <= 21
    assert result["fall"]["count"] <= 21


def test_overshoot():
    count = 20_000
    index = np.arange(count)
    volts = np.where((index % 1000) < 500, 1.0, -1.0).astype(np.float64)
    for position in (100, 1100, 2100, 3100, 4100):
        volts[position] = 1.2
    waveform = make_waveform(volts, sample_rate_hz=1_000_000.0)
    result = overshoot_analysis(waveform)
    assert result["ok"] is True
    assert result["overshoot_percent"] > 5.0
    assert result["preshoot_percent"] == pytest.approx(0.0, abs=1e-9)


def test_fft_peak(sine_waveform):
    result = fft_analysis(sine_waveform, fft_points=10_000, max_peaks=3)
    assert result["ok"] is True
    assert result["fundamental_hz"] == pytest.approx(1000.0, rel=0.02)
    assert result["peaks"][0]["amplitude_v"] == pytest.approx(1.0, rel=0.1)


def test_histogram(sine_waveform):
    result = histogram_analysis(sine_waveform, bins=50)
    assert result["ok"] is True
    assert sum(result["counts"]) == sine_waveform.points


def test_constant_signal():
    waveform = make_waveform(np.ones(1000), sample_rate_hz=1_000_000.0)
    assert frequency_analysis(waveform)["ok"] is False
    assert duty_cycle_analysis(waveform)["ok"] is False
    assert rise_fall_analysis(waveform)["ok"] is False
    assert overshoot_analysis(waveform)["ok"] is False


def test_edge_summary(square_waveform):
    result = edge_summary(square_waveform)
    assert result["ok"] is True
    assert result["rising_edges"] in (19, 20)
    assert result["falling_edges"] in (19, 20)


def test_analyze_waveform_operations(sine_waveform):
    result = analyze_waveform(sine_waveform, "stats,frequency,duty_cycle,fft")
    assert result["points"] == 20_000
    assert result["stats"]["points"] == 20_000
    assert result["frequency"]["ok"] is True
    assert result["duty_cycle"]["ok"] is True
    assert result["fft"]["ok"] is True


def test_parse_operations_validation():
    assert parse_operations("stats,fft") == ["stats", "fft"]
    with pytest.raises(ValueError):
        parse_operations("not-a-real-operation")


def test_schmitt_cap_counts_runs_not_samples(monkeypatch):
    from ds1104z_mcp import analysis

    monkeypatch.setattr(analysis, "MAX_SCHMITT_CANDIDATES", 10)
    volts = np.concatenate(
        [np.zeros(500), np.ones(500), np.zeros(500)]
    )
    rising, falling, low, high = schmitt_edges(volts)
    assert len(rising) == 1
    assert len(falling) == 1
    assert low < high


def test_rise_fall_single_sample_step_does_not_pair_next_period():
    # 1 kHz square at 1 MSa/s: both 10% and 90% crossings fall in the same
    # sample interval.  The old code paired the upper crossing with the next
    # period and reported ~1 ms.
    volts = np.concatenate(
        [
            np.zeros(500),
            np.ones(500),
            np.zeros(500),
            np.ones(500),
        ]
    )
    waveform = make_waveform(volts, sample_rate_hz=1_000_000)
    result = rise_fall_analysis(waveform)
    assert result["rise"]["ok"] is True
    assert result["fall"]["ok"] is True
    assert result["rise"]["mean_s"] < 5e-6
    assert result["fall"]["mean_s"] < 5e-6
