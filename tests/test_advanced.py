from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ds1104z_mcp.errors import ScopeError, ValidationError
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.service import download_long_capture


def test_mask_round_trip(scope: DS1104Z):
    result = scope.configure_mask(
        enable=True,
        source=2,
        x_div=0.28,
        y_div=0.36,
        message_display=True,
        stop_on_fail=True,
        fail_beep=True,
        create=True,
        reset=True,
        operate="RUN",
    )
    assert result["enabled"] is True
    assert result["source"].upper() == "CHANNEL2"
    assert result["x_div"] == pytest.approx(0.28)
    assert result["y_div"] == pytest.approx(0.36)
    assert result["message_display"] is True
    assert result["stop_on_fail"] is True
    assert result["fail_beep"] is True
    assert result["operate"] == "RUN"

    with pytest.raises(ValidationError):
        scope.configure_mask(source="D0")
    with pytest.raises(ValidationError):
        scope.configure_mask(x_div=0.03)
    with pytest.raises(ValidationError):
        scope.configure_mask(y_div=0.05)
    with pytest.raises(ValidationError):
        scope.configure_mask(operate="START")


def test_reference_round_trip(scope: DS1104Z):
    result = scope.configure_reference(
        reference=2,
        display=True,
        enable=True,
        source="D3",
        vscale=2.0,
        voffset=0.5,
        color="GREEN",
        current=True,
        save=True,
        reset=True,
    )
    assert result["display"] is True
    ref = result["references"][0]
    assert ref["reference"] == 2
    assert ref["enabled"] is True
    assert ref["source"] == "D3"
    assert ref["vscale"] == pytest.approx(2.0)
    assert ref["voffset"] == pytest.approx(0.5)
    assert ref["color"] == "GREEn"

    with pytest.raises(ValidationError):
        scope.configure_reference(reference=11)
    with pytest.raises(ValidationError):
        scope.configure_reference(vscale=0)
    with pytest.raises(ValidationError):
        scope.configure_reference(color="PURPLE")


def test_cursor_track_auto_xy(scope: DS1104Z):
    track = scope.configure_cursor_track(
        source1=2, source2="MATH", ax=120, bx=240
    )
    assert track["source1"] == "CHANnel2"
    assert track["source2"] == "MATH"
    assert track["ax"] == 120
    assert track["bx"] == 240

    auto = scope.configure_cursor_auto(item="ITEM3")
    assert auto["item"] == "ITEM3"

    xy = scope.configure_cursor_xy(ax=100, bx=200, ay=150, by=250)
    assert xy["ax"] == 100
    assert xy["bx"] == 200
    assert xy["ay"] == 150
    assert xy["by"] == 250

    with pytest.raises(ValidationError):
        scope.configure_cursor_track(source1="D0")
    with pytest.raises(ValidationError):
        scope.configure_cursor_track(ax=1)
    with pytest.raises(ValidationError):
        scope.configure_cursor_auto(item="ITEM9")
    with pytest.raises(ValidationError):
        scope.configure_cursor_xy(ax=400)


def test_advanced_trigger_params(scope: DS1104Z):
    scope.configure_channel(2, display=True)
    result = scope.configure_trigger_params(
        "RUNT",
        {"source": 2, "polarity": "NEG", "when": "GREATER", "upper": 1e-3, "lower": 1e-6},
    )
    assert result["mode"] == "RUNT"
    assert result["status"]["params"]["source"] == "CHANnel2"
    assert result["status"]["params"]["polarity"] == "NEG"
    assert result["status"]["params"]["upper"] == "0.001"
    assert result["status"]["params"]["when"] == "GREATER"

    pattern = scope.configure_trigger_params("PATTERN", {"pattern": "h,l,x,x"})
    assert pattern["mode"] == "PATT"
    assert any("PATTern H,L,X,X" in cmd for cmd in pattern["commands"])

    with pytest.raises(ValidationError):
        scope.configure_trigger_params("EDGE", {"level": 1})
    window_rfal = scope.configure_trigger_params("WINDOW", {"slope": "RFAL"})
    assert any("WINDows:SLOPe RFAL" in cmd for cmd in window_rfal["commands"])
    timeout_rfal = scope.configure_trigger_params("TIMEOUT", {"slope": "RFAL"})
    assert any("TIMeout:SLOPe RFAL" in cmd for cmd in timeout_rfal["commands"])

    with pytest.raises(ValidationError):
        scope.configure_trigger_params("RUNT", {"bogus": 1})


def test_setup_hold_trigger_type_values(scope: DS1104Z):
    result = scope.configure_trigger_params("SETUPHOLD", {"type": "HOLD"})
    assert any("SHOLd:TYPe HOLD" in command for command in result["commands"])
    result = scope.configure_trigger_params("SETUPHOLD", {"type": "SETHOLD"})
    assert any("SHOLd:TYPe SETHOLD" in command for command in result["commands"])
    with pytest.raises(ValidationError, match="不支持"):
        scope.configure_trigger_params("SETUPHOLD", {"type": "GREATER"})


def test_record_playback(scope: DS1104Z):
    status = scope.configure_record(
        enable=True, frames=2, interval_s=0.001, prompt=False
    )
    assert status["record"]["enabled"] is True
    assert status["record"]["end_frame"] == 2
    assert status["record"]["interval_s"] == pytest.approx(0.001)
    assert status["record"]["prompt"] is False

    running = scope.record_control("RUN")
    assert running["record"]["operate"] == "RUN"

    playback = scope.configure_playback(
        start_frame=1,
        end_frame=2,
        interval_s=0.002,
        mode="SINGLE",
        direction="FORWARD",
    )
    assert playback["playback"]["start_frame"] == 1
    assert playback["playback"]["end_frame"] == 2
    assert playback["playback"]["mode"] == "SING"
    assert playback["playback"]["direction"] == "FORW"

    frame = scope.playback_frame(1)
    assert frame["playback"]["current_frame"] == 1

    with pytest.raises(ValidationError):
        scope.configure_record(interval_s=0.01 * 0 + 1e-12)
    with pytest.raises(ValidationError):
        scope.configure_playback(mode="LOOP")
    with pytest.raises(ValidationError):
        scope.record_control("PAUSE")

    scope.configure_record(enable=False)
    with pytest.raises(ScopeError):
        scope.record_control("RUN")
    with pytest.raises(ScopeError):
        scope.playback_frame(1)


def test_decoder_round_trip(scope: DS1104Z):
    result = scope.configure_decoder(
        1,
        mode="UART",
        display=True,
        format="HEX",
        position=100,
        params={"tx": "D0", "rx": "D1", "baud": 115200, "parity": "NONE", "stop": 1},
    )
    assert result["mode"] == "UART"
    assert result["display"] is True
    assert result["format"] == "HEX"
    assert result["position"] == 100
    assert result["params"]["tx"] == "D0"
    assert result["params"]["rx"] == "D1"
    assert result["params"]["baud"] == "115200"
    assert result["params"]["parity"] == "NONE"

    with pytest.raises(ValidationError):
        scope.configure_decoder(3)
    with pytest.raises(ValidationError):
        scope.configure_decoder(1, mode="CAN")
    with pytest.raises(ValidationError):
        scope.configure_decoder(1, mode="UART", position=10)
    with pytest.raises(ValidationError):
        scope.configure_decoder(1, mode="UART", params={"scl": "D0"})


def test_long_capture_start_and_download(scope: DS1104Z, store):
    import numpy as np

    from ds1104z_mcp.service import (
        LongCaptureRequest,
        download_long_capture,
        start_long_capture,
    )

    scope.configure_la(state=True)
    started = start_long_capture(
        scope,
        LongCaptureRequest(source="D0", frames=2, interval_s=0.001, prompt=False),
    )
    assert started["ok"] is True
    assert started["record"]["enabled"] is True

    result = download_long_capture(
        scope, store, "D0", start_frame=1, end_frame=2, max_points=1000
    )
    assert result["ok"] is True
    assert result["kind"] == "digital-record"
    assert result["frames"] == 2
    assert result["points_per_frame"] == 1000
    array = np.load(result["files"]["frames_npy"])
    assert array.shape == (2, 1000)
    assert array.dtype == np.uint8

    listed = store.list(limit=1)["captures"][0]
    assert listed["kind"] == "digital-record"
    assert listed["source"] == "D0"

    analog = download_long_capture(
        scope,
        store,
        "CH1",
        start_frame=1,
        end_frame=2,
        max_points=500,
        record_elapsed_s=0.012,
    )
    analog_array = np.load(analog["files"]["frames_npy"])
    assert analog["kind"] == "analog-record"
    assert analog_array.shape == (2, 500)
    assert analog_array.dtype == np.float32
    meta = store.get(analog["capture_id"])
    assert meta["record_elapsed_s"] == pytest.approx(0.012)
    assert meta["stats"]["record_elapsed_s"] == pytest.approx(0.012)
    assert meta["sample_rate_hz"] == pytest.approx(1_000_000)


def test_long_capture_resume(scope: DS1104Z, store):
    import numpy as np

    from ds1104z_mcp.service import download_long_capture

    scope.configure_record(enable=True, frames=2, interval_s=0.001)
    _, _, first_meta = next(
        scope.iter_recorded_frame_arrays("D0", 1, 1, max_points=1000)
    )
    capture_id, _directory, array = store.create_frame_stack(
        "D0",
        "digital-record",
        2,
        1000,
        dtype="uint8",
        group_id="Gresume",
        note="partial",
        start_frame=1,
        end_frame=2,
    )
    array[0] = np.ones(1000, dtype=np.uint8)
    array.flush()
    store.update_frame_metadata(
        capture_id,
        interval_s=0.001,
        sample_rate_hz=first_meta["sample_rate_hz"],
        x_increment=first_meta["x_increment"],
        preamble=first_meta["preamble"],
        idn=scope.idn,
        host="mock",
    )
    store.update_frame_progress(capture_id, 2)
    del array

    result = download_long_capture(
        scope,
        store,
        "D0",
        start_frame=1,
        end_frame=2,
        max_points=1000,
        resume_capture_id=capture_id,
    )
    assert result["ok"] is True
    assert result["resumed"] is True
    assert result["resume_from_frame"] == 2
    frames = np.load(result["files"]["frames_npy"])
    assert frames.shape == (2, 1000)
    assert frames[0, 0] == 1
    meta = store.get(capture_id)
    assert meta["complete"] is True
    assert meta["progress"]["next_frame"] == 3


def test_measurement_digital_source(scope: DS1104Z):
    measured = scope.measure("D0", ["FREQ"])
    assert measured["source"] == "D0"
    assert measured["channel"] is None
    assert measured["items"]["FREQ"]["value"] == pytest.approx(1.234)

    stats = scope.measure_statistics("D3", ["VPP"])
    assert stats["source"] == "D3"
    assert stats["items"]["VPP"]["value"] == pytest.approx(0.912)

    scope.configure_measurement(source="D5", counter_source="D6")
    status = scope.measurement_status()
    assert status["source"] == "D5"
    assert status["counter_source"] == "D6"

    with pytest.raises(ValidationError):
        scope.measure("D0", ["RDEL"], channel_b=1)


def test_event_table(scope: DS1104Z):
    status = scope.configure_event_table(
        1,
        display=True,
        format="DEC",
        view="DETAIL",
        column="DATA",
        row=2,
        sort="DESCEND",
    )
    assert status["display"] is True
    assert status["format"] == "DEC"
    assert status["view"] == "DET"
    assert status["column"] == "DATA"
    assert status["row"] == 2
    assert status["sort"] == "DESC"

    data = scope.event_table_data(1)
    assert data["bytes"] == len(b"1,0.001,DATA\n")
    assert "DATA" in data["text"]

    with pytest.raises(ValidationError):
        scope.configure_event_table(3)
    with pytest.raises(ValidationError):
        scope.configure_event_table(1, view="CHART")
    with pytest.raises(ValidationError):
        scope.configure_event_table(1, row=0)


def test_math_option(scope: DS1104Z):
    status = scope.configure_math_option(
        start=50,
        end=200,
        invert=True,
        sensitivity=0.24,
        distance=25,
        auto_scale=True,
        threshold1_v=0.8,
        threshold2_v=-0.4,
        fx_source1=2,
        fx_source2="MATH",
        fx_operator="SUBTRACT",
    )
    assert status["start"] == 50
    assert status["end"] == 200
    assert status["invert"] is True
    assert status["sensitivity"] == pytest.approx(0.24)
    assert status["distance"] == 25
    assert status["auto_scale"] is True
    assert status["threshold1_v"] == pytest.approx(0.8)
    assert status["threshold2_v"] == pytest.approx(-0.4)
    assert status["fx_source1"] == "CHANnel2"
    assert status["fx_source2"] == "MATH"
    assert status["fx_operator"] == "SUBT"

    with pytest.raises(ValidationError):
        scope.configure_math_option(start=1200)
    with pytest.raises(ValidationError):
        scope.configure_math_option(end=0)
    with pytest.raises(ValidationError):
        scope.configure_math_option(sensitivity=0.1)
    with pytest.raises(ValidationError):
        scope.configure_math_option(distance=2)
    with pytest.raises(ValidationError):
        scope.configure_math_option(fx_operator="XOR")


def test_duration_trigger_pattern(scope: DS1104Z):
    result = scope.configure_trigger_params(
        "DURATION",
        {"source": "CH1", "type": "H,L,X,X", "when": "GREATER", "lower": 1e-6},
    )
    assert result["mode"] == "DUR"
    joined = " ".join(result["commands"])
    assert "DURATion:TYPe H,L,X,X" in joined
    assert "DURATion:WHEN GREATER" in joined
    assert result["status"]["skipped"] == [
        "source", "type", "when", "upper", "lower"
    ]


def test_channel_tcal_and_math_filter(scope: DS1104Z):
    channel = scope.configure_channel(1, tcal_s=20e-9)
    assert channel["tcal_s"] == pytest.approx(20e-9)

    math = scope.configure_math(
        operator="FILTER",
        filter_type="BPASS",
        filter_w1_hz=1000,
        filter_w2_hz=2000,
    )
    assert math["filter_type"] == "BPASs"
    assert math["filter_w1_hz"] == pytest.approx(1000)
    assert math["filter_w2_hz"] == pytest.approx(2000)

    with pytest.raises(ValidationError):
        scope.configure_channel(1, tcal_s=200e-9)
    with pytest.raises(ValidationError):
        scope.configure_math(filter_type="BOGUS")
    with pytest.raises(ValidationError):
        scope.configure_math(filter_w1_hz=-1)


class _FakeRecordScope:
    def __init__(
        self,
        frames: dict[int, np.ndarray],
        *,
        interval_s: float = 0.001,
        sample_rate_hz: float = 1_000_000.0,
        fail_at: int | None = None,
        y_increment: float | None = None,
    ):
        self.frames = frames
        self.interval_s = interval_s
        self.sample_rate_hz = sample_rate_hz
        self.fail_at = fail_at
        self.y_increment = y_increment
        self.idn = "MOCK"
        self.transport = SimpleNamespace(host="mock")
        self._record_elapsed_s = None

    def record_status(self):
        return {
            "record": {"interval_s": self.interval_s},
            "playback": {"max_frames": len(self.frames)},
        }

    def iter_recorded_frame_arrays(
        self, source, first, last, max_points=None, cancel=None
    ):
        for number in range(first, last + 1):
            if cancel is not None and cancel():
                raise ScopeError("下载已取消")
            if self.fail_at == number:
                raise RuntimeError("simulated interruption")
            values = np.asarray(self.frames[number], dtype=np.uint8)
            preamble = {
                "x_increment": 1.0 / self.sample_rate_hz,
                "x_origin": 0.0,
                "x_reference": 0.0,
            }
            if self.y_increment is not None:
                preamble["y_increment"] = self.y_increment
            yield number, values, {
                "digital": True,
                "sample_rate_hz": self.sample_rate_hz,
                "x_increment": 1.0 / self.sample_rate_hz,
                "preamble": preamble,
            }


def _prepare_stack(store, frames: dict[int, np.ndarray], progress: int):
    count = len(frames)
    points = len(next(iter(frames.values())))
    capture_id, _directory, array = store.create_frame_stack(
        "D0",
        "digital-record",
        count,
        points,
        dtype="uint8",
        group_id="Gfault",
        start_frame=1,
        end_frame=count,
    )
    for index, number in enumerate(sorted(frames)):
        array[index] = frames[number]
    array.flush()
    del array
    store.update_frame_metadata(
        capture_id,
        interval_s=0.001,
        sample_rate_hz=1_000_000.0,
        x_increment=1e-6,
        preamble={
            "x_increment": 1e-6,
            "x_origin": 0.0,
            "x_reference": 0.0,
            "y_increment": 0.01,
        },
        idn="MOCK",
    )
    store.update_frame_progress(capture_id, progress)
    return capture_id


def test_long_capture_resume_after_mid_download_failure(store):
    frames = {
        1: np.full(10, 1, dtype=np.uint8),
        2: np.full(10, 2, dtype=np.uint8),
        3: np.full(10, 3, dtype=np.uint8),
        4: np.full(10, 4, dtype=np.uint8),
    }
    capture_id = _prepare_stack(store, frames, progress=1)
    failing = _FakeRecordScope(frames, fail_at=3)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        download_long_capture(
            failing,
            store,
            "D0",
            start_frame=1,
            end_frame=4,
            max_points=10,
            resume_capture_id=capture_id,
        )

    resumed = download_long_capture(
        _FakeRecordScope(frames),
        store,
        "D0",
        start_frame=1,
        end_frame=4,
        max_points=10,
        resume_capture_id=capture_id,
    )
    assert resumed["ok"] is True
    assert resumed["resumed"] is True
    assert store.get(capture_id)["complete"] is True
    saved = np.load(resumed["files"]["frames_npy"])
    for index, number in enumerate(sorted(frames)):
        assert np.all(saved[index] == number)


def test_long_capture_resume_all_frames_checkpointed(store):
    frames = {
        1: np.full(10, 1, dtype=np.uint8),
        2: np.full(10, 2, dtype=np.uint8),
        3: np.full(10, 3, dtype=np.uint8),
    }
    capture_id = _prepare_stack(store, frames, progress=4)
    scope = _FakeRecordScope(frames)
    result = download_long_capture(
        scope,
        store,
        "D0",
        start_frame=1,
        end_frame=3,
        max_points=10,
        resume_capture_id=capture_id,
    )
    assert result["ok"] is True
    assert store.get(capture_id)["complete"] is True
    assert result["sample_rate_hz"] == pytest.approx(1_000_000.0)

    again = download_long_capture(
        scope,
        store,
        "D0",
        start_frame=1,
        end_frame=3,
        max_points=10,
        resume_capture_id=capture_id,
    )
    assert again["already_complete"] is True


def test_first_download_persists_signature_before_failure(store):
    frames = {
        1: np.full(10, 1, dtype=np.uint8),
        2: np.full(10, 2, dtype=np.uint8),
        3: np.full(10, 3, dtype=np.uint8),
    }
    with pytest.raises(RuntimeError, match="simulated interruption"):
        download_long_capture(
            _FakeRecordScope(frames, fail_at=3),
            store,
            "D0",
            start_frame=1,
            end_frame=3,
            max_points=10,
        )
    captures = store.list()["captures"]
    assert len(captures) == 1
    capture_id = captures[0]["capture_id"]
    meta = store.get(capture_id)
    assert meta["idn"] == "MOCK"
    assert meta["sample_rate_hz"] == pytest.approx(1_000_000.0)
    assert meta["preamble"]["x_increment"] == pytest.approx(1e-6)
    assert meta["progress"]["next_frame"] >= 2

    with pytest.raises(ValidationError, match="采样率"):
        download_long_capture(
            _FakeRecordScope(frames, sample_rate_hz=2_000_000.0),
            store,
            "D0",
            start_frame=1,
            end_frame=3,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_all_checkpointed_resume_rejects_signature_change(store):
    frames = {
        1: np.full(10, 1, dtype=np.uint8),
        2: np.full(10, 2, dtype=np.uint8),
        3: np.full(10, 3, dtype=np.uint8),
    }
    capture_id = _prepare_stack(store, frames, progress=4)
    with pytest.raises(ValidationError, match="采样率"):
        download_long_capture(
            _FakeRecordScope(frames, sample_rate_hz=2_000_000.0),
            store,
            "D0",
            start_frame=1,
            end_frame=3,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_resume_rejects_partial_without_signature(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id, _directory, array = store.create_frame_stack(
        "D0",
        "digital-record",
        2,
        10,
        dtype="uint8",
        group_id="Glegacy",
        start_frame=1,
        end_frame=2,
    )
    array[0] = frames[1]
    array.flush()
    del array
    store.update_frame_progress(capture_id, 2)
    with pytest.raises(ValidationError, match="缺少采集签名"):
        download_long_capture(
            _FakeRecordScope(frames),
            store,
            "D0",
            start_frame=1,
            end_frame=2,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_download_cancel_stops_between_chunks_or_frames(store):
    frames = {
        1: np.full(10, 1, dtype=np.uint8),
        2: np.full(10, 2, dtype=np.uint8),
        3: np.full(10, 3, dtype=np.uint8),
        4: np.full(10, 4, dtype=np.uint8),
    }
    checks = 0

    def cancel():
        nonlocal checks
        checks += 1
        return checks >= 2

    with pytest.raises(ScopeError, match="下载已取消"):
        download_long_capture(
            _FakeRecordScope(frames),
            store,
            "D0",
            start_frame=1,
            end_frame=4,
            max_points=10,
            cancel=cancel,
        )
    assert checks >= 2


def test_resume_download_holds_capture_lease(store, monkeypatch):
    from contextlib import contextmanager

    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id = _prepare_stack(store, frames, progress=2)
    events: list[str] = []
    original = store.lock_capture

    @contextmanager
    def tracked(capture_id, timeout=10.0):
        events.append("enter")
        with original(capture_id, timeout=timeout):
            yield
        events.append("exit")

    monkeypatch.setattr(store, "lock_capture", tracked)
    download_long_capture(
        _FakeRecordScope(frames),
        store,
        "D0",
        start_frame=1,
        end_frame=2,
        max_points=10,
        resume_capture_id=capture_id,
    )
    assert events == ["enter", "exit"]


def test_long_capture_resume_rejects_interval_mismatch(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id = _prepare_stack(store, frames, progress=2)
    with pytest.raises(ValidationError, match="帧间隔"):
        download_long_capture(
            _FakeRecordScope(frames, interval_s=0.002),
            store,
            "D0",
            start_frame=1,
            end_frame=2,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_long_capture_resume_rejects_sample_rate_mismatch(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id = _prepare_stack(store, frames, progress=2)
    with pytest.raises(ValidationError, match="采样率"):
        download_long_capture(
            _FakeRecordScope(frames, sample_rate_hz=2_000_000.0),
            store,
            "D0",
            start_frame=1,
            end_frame=2,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_long_capture_resume_rejects_device_mismatch(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id = _prepare_stack(store, frames, progress=2)
    store.update_frame_metadata(capture_id, idn="SCOPE-A")
    with pytest.raises(ValidationError, match="不同设备"):
        download_long_capture(
            _FakeRecordScope(frames),
            store,
            "D0",
            start_frame=1,
            end_frame=2,
            max_points=10,
            resume_capture_id=capture_id,
        )


def test_long_capture_resume_rejects_scaling_change(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.ones(10, dtype=np.uint8)}
    capture_id = _prepare_stack(store, frames, progress=2)
    with pytest.raises(ValidationError, match="垂直缩放"):
        download_long_capture(
            _FakeRecordScope(frames, y_increment=0.02),
            store,
            "D0",
            start_frame=1,
            end_frame=2,
            max_points=10,
            resume_capture_id=capture_id,
        )


class _BlockingRecordScope(_FakeRecordScope):
    def __init__(self, frames, first_done: threading.Event, release: threading.Event):
        super().__init__(frames)
        self.first_done = first_done
        self.release = release

    def iter_recorded_frame_arrays(
        self, source, first, last, max_points=None, cancel=None
    ):
        for number in range(first, last + 1):
            if number == 2:
                self.first_done.set()
                if not self.release.wait(5):
                    raise RuntimeError("test release timeout")
            values = np.asarray(self.frames[number], dtype=np.uint8)
            yield number, values, {
                "digital": True,
                "sample_rate_hz": self.sample_rate_hz,
                "x_increment": 1.0 / self.sample_rate_hz,
                "preamble": {
                    "x_increment": 1.0 / self.sample_rate_hz,
                    "x_origin": 0.0,
                    "x_reference": 0.0,
                },
            }


def test_first_download_holds_capture_lease(store):
    frames = {1: np.ones(10, dtype=np.uint8), 2: np.full(10, 2, dtype=np.uint8)}
    first_done = threading.Event()
    release = threading.Event()
    result: dict = {}

    def run() -> None:
        try:
            result["value"] = download_long_capture(
                _BlockingRecordScope(frames, first_done, release),
                store,
                "D0",
                start_frame=1,
                end_frame=2,
                max_points=10,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced by assertion
            result["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert first_done.wait(5)
        held = store.held_capture_leases()
        assert len(held) == 1
        capture_id = next(iter(held))
        script = textwrap.dedent(
            """
            import sys

            from ds1104z_mcp.storage import CaptureStore

            store = CaptureStore(sys.argv[1])
            try:
                with store.lock_capture(sys.argv[2], timeout=0.3):
                    print("LOCKED")
            except Exception as exc:
                print(type(exc).__name__, exc)
                raise SystemExit(3)
            """
        )
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[1] / "src")
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        child = subprocess.run(
            [sys.executable, "-c", script, str(store.root), capture_id],
            check=False,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        assert child.returncode == 3, child.stdout + child.stderr
    finally:
        release.set()
        thread.join(10)
    assert "error" not in result, result.get("error")
    assert result["value"]["ok"] is True
    assert store.held_capture_leases() == set()
