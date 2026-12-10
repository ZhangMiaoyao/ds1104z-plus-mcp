from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from mock_scope import MockScope

from ds1104z_mcp.digital_analysis import bus_runs, channel_runs
from ds1104z_mcp.errors import ScopeError, ValidationError
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.service import (
    CaptureRequest,
    DigitalCaptureRequest,
    capture_channels,
    capture_digital,
)
from ds1104z_mcp.storage import CaptureStore
from ds1104z_mcp.waveform import DigitalWaveform


def _run_waveform() -> DigitalWaveform:
    bitmap = np.zeros(1000, dtype=np.uint8)
    bitmap[100:300] = 1
    bitmap[500:700] = 2
    preamble = {
        "format_code": 0,
        "type_code": 2,
        "points": 1000,
        "count": 1,
        "x_increment": 1e-6,
        "x_origin": 0.0,
        "x_reference": 0.0,
        "y_increment": 0.0,
        "y_origin": 0.0,
        "y_reference": 0.0,
        "raw": "",
    }
    return DigitalWaveform(
        source="D0",
        mode="RAW",
        data_format="BYTE",
        start_point=1,
        stop_point=1000,
        preamble=preamble,
        bitmap=bitmap,
        x_increment=1e-6,
    )


def test_la_status_and_config(scope: DS1104Z):
    status = scope.la_status()
    assert status["state"] is False
    assert status["size"] == "SMAL"
    assert len(status["digital"]) == 16
    assert status["digital"][0]["display"] is True
    assert status["digital"][8]["display"] is False

    result = scope.configure_la(
        state=True,
        size="LARGE",
        autosort=False,
        pod1_threshold_v=3.3,
        pod2_threshold_v=2.5,
        tcal_s=20e-9,
    )
    assert result["state"] is True
    assert result["size"] == "LARG"
    assert result["autosort"] == 0
    assert result["pod1"]["threshold_v"] == pytest.approx(3.3)
    assert result["pod2"]["threshold_v"] == pytest.approx(2.5)
    assert result["tcal_s"] == pytest.approx(20e-9)

    with pytest.raises(ValidationError):
        scope.configure_la(pod1_threshold_v=20.0)
    with pytest.raises(ValidationError):
        scope.configure_la(size="huge")


def test_digital_channel_config(scope: DS1104Z):
    scope.configure_la(state=True)
    result = scope.configure_digital_channel(
        3, display=True, label="ack", position=7
    )
    assert result["channel"] == "D3"
    assert result["display"] is True
    assert result["label"] == "ACK"
    assert result["position"] == 7

    with pytest.raises(ValidationError):
        scope.configure_digital_channel(16)
    with pytest.raises(ValidationError):
        scope.configure_digital_channel(1, label="TOOLONG")
    with pytest.raises(ValidationError):
        scope.configure_digital_channel(1, position=16)


def test_digital_capture_bitmap_and_xinc(scope: DS1104Z, mock_scope: MockScope):
    scope.configure_la(state=True)
    waveform = scope.digital_capture("D0", start=1, stop=20_000)

    assert waveform.source == "D0"
    assert waveform.group_base == 0
    assert waveform.points == 20_000
    # Mock preamble deliberately reports the firmware's bogus 5 us; the
    # driver must resolve the real rate from :ACQuire:SRATe?.
    assert waveform.preamble["x_increment"] == pytest.approx(5e-6)
    assert waveform.x_increment == pytest.approx(1e-6)
    assert waveform.sample_rate_hz == pytest.approx(1_000_000.0)
    assert waveform.xinc_source == "acq_srate"

    bits = waveform.channel_bits("D0")
    assert bits.dtype == bool
    assert bits.size == 20_000
    state = waveform.channel_state(0)
    assert state["channel"] == "D0"
    assert state["high"] + state["low"] == 20_000
    assert state["edges"] >= 2
    # First half-period of the mock D0 is 500 samples.
    first_edges = np.flatnonzero(bits[1:] != bits[:-1])
    assert int(first_edges[0]) + 1 == 500

    states = waveform.channel_states()
    assert list(states) == [f"D{n}" for n in range(8)]
    summary = waveform.summary(first_samples=5, preview_points=10)
    assert summary["kind"] == "digital"
    assert summary["first_samples"]["bitmap_hex"][0] == "00"
    assert summary["channels"]["D0"]["edges"] == state["edges"]

    # A D8 source must select the upper group.
    scope.configure_digital_channel(8, display=True)
    upper = scope.digital_capture("D8", start=1, stop=1000)
    assert upper.group_base == 8
    assert upper.group_sources[0] == "D8"
    with pytest.raises(ValidationError):
        upper.channel_bits("D0")


def test_digital_capture_requires_la(scope: DS1104Z):
    with pytest.raises(ScopeError):
        scope.digital_capture("D0")
    scope.configure_la(state=True)
    scope.configure_digital_channel(2, display=False)
    with pytest.raises(ScopeError):
        scope.digital_capture("D2")


def test_digital_chunked_read_is_contiguous(scope: DS1104Z, mock_scope: MockScope):
    scope.configure_la(state=True)
    whole = scope.digital_capture("D0", start=1, stop=600_000)
    chunked = scope.digital_capture(
        "D0", start=1, stop=600_000, chunk_points=100_000
    )
    assert chunked.points == whole.points
    assert np.array_equal(chunked.bitmap, whole.bitmap)


def test_digital_storage_and_slice(scope: DS1104Z, store: CaptureStore):
    scope.configure_la(state=True)
    waveform = scope.digital_capture("D0", start=1, stop=5_000)
    record = store.save_digital(waveform, note="unit-test")
    capture_id = record["capture_id"]
    assert capture_id.endswith("_D0")
    assert Path(record["files"]["bitmap_npy"]).exists()

    loaded = store.load_digital(capture_id)
    assert loaded.points == 5_000
    assert loaded.x_increment == pytest.approx(1e-6)
    assert np.array_equal(loaded.bitmap, waveform.bitmap)

    slice_data = store.read_slice(capture_id, start=100, count=20)
    assert slice_data["kind"] == "digital"
    assert slice_data["count"] == 20
    assert slice_data["bitmap_hex"][0] == f"{int(waveform.bitmap[100]):02x}"
    assert len(slice_data["channels"]["D0"]) == 20

    wide = store.read_slice(capture_id, start=0, count=3_000)
    assert "channels" not in wide
    assert "channels_note" in wide

    exported = store.export_csv(capture_id)
    assert Path(exported["csv"]).exists()
    header = Path(exported["csv"]).read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("index,time_s,D0,D1,D2,D3,D4,D5,D6,D7")

    listed = store.list()
    entry = listed["captures"][0]
    assert entry["kind"] == "digital"
    assert entry["source"] == "D0"


def test_capture_digital_service(scope: DS1104Z, store: CaptureStore):
    scope.configure_la(state=True)
    request = DigitalCaptureRequest(source="D0", stop=2_000, note="service")
    result = capture_digital(scope, store, request)
    assert result["ok"] is True
    capture = result["capture"]
    assert capture["kind"] == "digital"
    assert capture["points"] == 2_000
    assert Path(capture["files"]["bitmap_npy"]).exists()


def test_capture_digital_two_groups(scope: DS1104Z, store: CaptureStore):
    scope.configure_la(state=True)
    scope.configure_digital_channel(8, display=True)
    request = DigitalCaptureRequest(
        sources=["D0", "D8"],
        stop=2_000,
        include_preview=False,
        note="two groups",
    )
    result = capture_digital(scope, store, request)
    assert result["ok"] is True
    assert "capture" not in result
    assert [capture["source"] for capture in result["captures"]] == ["D0", "D8"]
    assert all(capture["points"] == 2_000 for capture in result["captures"])
    assert all(
        Path(capture["files"]["bitmap_npy"]).exists()
        for capture in result["captures"]
    )
    assert result["captures"][0]["group_id"] == result["captures"][1]["group_id"]


def test_digital_runs_respect_max_runs():
    waveform = _run_waveform()
    result = channel_runs(waveform, "D0", max_runs=1)
    assert result["truncated"] is True
    assert result["run_count"] == 3
    assert len(result["runs"]) == 1
    assert len(result["edges"]) == 1

    bus = bus_runs(waveform, max_runs=2)
    assert bus["truncated"] is True
    assert bus["run_count"] == 5
    assert len(bus["runs"]) == 2


def test_capture_requests_reject_invalid_retries(scope: DS1104Z, store: CaptureStore):
    with pytest.raises(ValidationError):
        capture_channels(scope, store, CaptureRequest(retries=-1))
    with pytest.raises(ValidationError):
        capture_digital(scope, store, DigitalCaptureRequest(retries=-1))


def test_digital_request_rejects_same_group():
    with pytest.raises(ValidationError):
        DigitalCaptureRequest(sources=["D0", "D1"]).target_sources()
    with pytest.raises(ValidationError):
        DigitalCaptureRequest(sources=["D0", "D8", "D9"]).target_sources()
