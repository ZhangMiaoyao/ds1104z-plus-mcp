from __future__ import annotations

from typing import ClassVar

import numpy as np
import pytest
from mock_scope import MockScope

from ds1104z_mcp.errors import ScopeError, ValidationError
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.scpi import ScpiTransport
from ds1104z_mcp.waveform import (
    _effective_chunk_limit,
    _strip_tmc_header_text,
    read_waveform,
)


def _expected_codes(points: int) -> np.ndarray:
    return np.clip(
        128 + np.round(100.0 * np.sin(2.0 * np.pi * np.arange(points) / 1000.0)),
        0,
        255,
    ).astype(np.uint8)


def _expected_volts(points: int) -> np.ndarray:
    codes = _expected_codes(points)
    return (codes.astype(np.float64) - (-10.0) - 128.0) * 0.01


def test_raw_full_memory(scope: DS1104Z):
    waveform = scope.capture(1, mode="RAW", data_format="BYTE")
    assert waveform.points == 300_000
    assert waveform.mode == "RAW"
    assert waveform.start_point == 1
    assert waveform.stop_point == 300_000

    expected_codes = _expected_codes(300_000)
    expected_volts = _expected_volts(300_000)
    assert np.array_equal(waveform.codes, expected_codes)
    assert np.allclose(waveform.volts, expected_volts, atol=1e-12)

    # Chunk boundary (chunk size is 250000 for BYTE).
    assert waveform.codes[249_999] == expected_codes[249_999]
    assert waveform.codes[250_000] == expected_codes[250_000]

    assert waveform.sample_rate_hz == pytest.approx(1_000_000.0)
    assert waveform.duration_s == pytest.approx(0.299999)
    assert waveform.time_at(0) == pytest.approx(-0.0003)
    stats = waveform.stats()
    assert stats["points"] == 300_000
    assert stats["vpp"] > 1.9


def test_window_and_max_points(scope: DS1104Z):
    window = scope.capture(1, start=1001, stop=2000)
    assert window.points == 1000
    assert np.array_equal(window.codes, _expected_codes(300_000)[1000:2000])
    assert window.time_at(0) == pytest.approx(-0.0003 + 1000e-6)

    limited = scope.capture(1, max_points=1234)
    assert limited.points == 1234

    with pytest.raises(ValidationError):
        scope.capture(1, start=0)
    with pytest.raises(ValidationError):
        scope.capture(1, start=2000, stop=1000)


def test_word_and_ascii(scope: DS1104Z):
    word = scope.capture(1, data_format="WORD", max_points=1000)
    assert word.points == 1000
    assert np.array_equal(word.codes, _expected_codes(1000))
    assert np.allclose(word.volts, _expected_volts(1000))

    ascii_wave = scope.capture(1, data_format="ASCII", max_points=1000)
    assert ascii_wave.points == 1000
    assert ascii_wave.codes is None
    assert np.allclose(ascii_wave.volts, _expected_volts(1000))


def test_normal_mode(scope: DS1104Z):
    normal = scope.capture(1, mode="NORMAL")
    assert normal.points == 1200
    assert normal.mode == "NORM"


def test_custom_chunk_size(scope: DS1104Z):
    waveform = scope.capture(1, max_points=2500, chunk_points=1000)
    assert waveform.points == 2500
    assert np.array_equal(waveform.codes, _expected_codes(2500))


def test_truncated_block_is_retried():
    with MockScope(port=15559, points=5000, truncate_waveform_once=True) as mock:
        scope = DS1104Z.connect("127.0.0.1", mock.port, timeout=5.0)
        try:
            waveform = scope.capture(1, max_points=3000)
            assert waveform.points == 3000
            assert np.array_equal(waveform.codes, _expected_codes(3000))
        finally:
            scope.close()


class _ChunkTransport:
    waveform_chunk_limit: ClassVar[dict[str, int]] = {"BYTE": 1_000_000}


def test_vxi11_chunk_limit_scales_with_sample_rate():
    transport = _ChunkTransport()
    assert _effective_chunk_limit(transport, "BYTE", 1e9) == 1_000_000
    assert _effective_chunk_limit(transport, "BYTE", 5e8) == 500_000
    assert _effective_chunk_limit(transport, "BYTE", 2.5e8) == 250_000
    assert _effective_chunk_limit(transport, "BYTE", 1e5) == 250_000


def test_ascii_tmc_header_is_stripped():
    assert _strip_tmc_header_text("#90000000051,2,3") == "1,2,3"
    assert _strip_tmc_header_text("1,2,3") == "1,2,3"


def test_raw_requires_stop(mock_scope):
    mock_scope.trigger_state = "RUN"
    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        with pytest.raises(ScopeError, match="STOP"):
            read_waveform(transport, 1, mode="RAW", force_stop=False)
    finally:
        transport.close()


def test_capture_range_entirely_after_end_is_rejected(scope):
    with pytest.raises(ValidationError):
        scope.capture(1, start=10_000_000, stop=10_000_100)
