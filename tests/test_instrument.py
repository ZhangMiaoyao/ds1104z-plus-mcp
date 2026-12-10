from __future__ import annotations

import time

import pytest

from ds1104z_mcp.errors import (
    ScopeConnectionError,
    ScopeError,
    ScopeTimeoutError,
    ValidationError,
)
from ds1104z_mcp.instrument import DS1104Z, MEASUREMENT_ITEMS
from ds1104z_mcp.instrument.tables import MEMORY_DEPTHS_BY_CHANNELS


def test_identity_and_status(scope: DS1104Z):
    assert "DS1104Z" in scope.idn
    assert scope.info["model"] == "DS1104Z Plus"

    assert scope.trigger_state() == "STOP"
    assert scope.acquisition()["sample_rate_hz"] == 1_000_000.0
    assert scope.timebase()["scale_sdiv"] == 0.001
    channels = scope.channels()
    assert channels["CH1"]["display"] is True
    assert channels["CH1"]["scale_vdiv"] == 1.0


def test_channel_round_trip(scope: DS1104Z):
    result = scope.configure_channel(
        1,
        scale_vdiv=0.5,
        offset_v=0.25,
        coupling="AC",
        probe=1,
        bw_limit=True,
        invert=True,
        units="VOLT",
        vernier=True,
    )
    assert result["scale_vdiv"] == 0.5
    assert result["range_v"] == 4.0
    assert result["offset_v"] == 0.25
    assert result["coupling"] == "AC"
    assert result["probe"] == 1.0
    assert result["bw_limit"] == "20M"
    assert result["invert"] is True
    assert result["vernier"] is True
    assert "VOLT" in (result["units"] or "")

    with pytest.raises(ValidationError):
        scope.configure_channel(1, scale_vdiv=1.0, range_v=8.0)
    with pytest.raises(ValidationError):
        scope.configure_channel(1, probe=3)


def test_timebase_round_trip(scope: DS1104Z):
    result = scope.configure_timebase(
        mode="MAIN",
        scale_sdiv=0.002,
        offset_s=0.0001,
        delay_enabled=True,
        delay_scale_sdiv=0.0000001,
        delay_offset_s=0.0000002,
    )
    assert result["mode"] == "MAIN"
    assert result["scale_sdiv"] == 0.002
    assert result["offset_s"] == 0.0001
    assert result["delay_enabled"] is True
    assert result["delay_scale_sdiv"] == 1e-7
    assert result["delay_offset_s"] == 2e-7

    with pytest.raises(ValidationError):
        scope.configure_timebase(mode="BAD")


def test_trigger_round_trip(scope: DS1104Z):
    global_state = scope.configure_trigger(
        mode="EDGE", sweep="NORM", coupling="LFR", holdoff_s=1e-6, noise_reject=True
    )
    assert global_state["mode"] == "EDGE"
    assert global_state["sweep"] == "NORM"
    assert global_state["coupling"] == "LFR"
    assert global_state["holdoff_s"] == pytest.approx(1e-6)
    assert global_state["noise_reject"] is True

    scope.configure_channel(2, display=True)
    edge = scope.configure_edge_trigger(source=2, level_v=0.1, slope="NEG")
    assert edge["source"] == "CHAN2"
    assert edge["slope"] == "NEG"
    assert edge["level_v"] == pytest.approx(0.1)

    scope.configure_la(state=True)
    digital_edge = scope.configure_edge_trigger(source="D0", slope="POS")
    assert digital_edge["source"] == "D0"

    pulse = scope.configure_pulse_trigger(
        source=1, when="PLES", width_s=3e-6, level_v=0.2
    )
    assert pulse["when"] == "PLES"
    assert pulse["width_s"] == pytest.approx(3e-6)
    assert pulse["level_v"] == pytest.approx(0.2)

    scope.configure_channel(3, display=True)
    slope = scope.configure_slope_trigger(
        source=3,
        when="PGL",
        upper_time_s=5e-6,
        lower_time_s=1e-6,
        window="TAB",
        level_a_v=0.3,
        level_b_v=-0.3,
    )
    assert slope["source"] == "CHAN3"
    assert slope["when"] == "PGL"
    assert slope["window"] == "TAB"
    assert slope["level_a_v"] == pytest.approx(0.3)
    assert slope["level_b_v"] == pytest.approx(-0.3)

    scope.configure_channel(4, display=True)
    video = scope.configure_video_trigger(
        source=4, polarity="NEG", sync="LINE", line=100, standard="PALSECAM", level_v=0.5
    )
    assert video["source"] == "CHAN4"
    assert video["polarity"] == "NEG"
    assert video["sync"] == "LINE"
    assert int(video["line"]) == 100
    assert video["standard"] == "PALS"

    info = scope.trigger_info()
    assert info["global"]["mode"] == "VID"
    assert "edge" in info and "pulse" in info


def test_acquisition_round_trip(scope: DS1104Z):
    result = scope.configure_acquisition(
        acq_type="AVERAGE", averages=128, memory_depth=120_000
    )
    assert result["type"] == "AVER"
    assert result["averages"] == "128"
    assert result["memory_depth"] == "120000"

    with pytest.raises(ValidationError):
        scope.configure_acquisition(averages=100)
    with pytest.raises(ValidationError):
        scope.configure_acquisition(memory_depth=12345)


def test_autoscale_uses_long_query_timeout(scope: DS1104Z, monkeypatch):
    calls: list[tuple[str, float | None]] = []

    def fake_query(command, timeout=None):
        calls.append((command, timeout))
        return "TD\n"

    monkeypatch.setattr(scope.transport, "query", fake_query)
    assert scope.autoscale() == "TD"
    assert calls == [(":TRIGger:STATus?", 45.0)]


def test_record_stop_does_not_overwrite_completed_elapsed(scope: DS1104Z):
    scope._record_started_at = time.monotonic()
    scope._record_elapsed_s = 1.25
    scope.record_control("STOP")
    assert scope.record_status()["record"]["elapsed_s"] == pytest.approx(1.25)


def test_acquisition_pending_note_is_actionable(scope: DS1104Z, monkeypatch):
    active = scope.active_analog_channels() or 1
    allowed = MEMORY_DEPTHS_BY_CHANNELS[min(4, active)]
    requested = next(value for value in allowed if value > 3000)
    monkeypatch.setattr(
        scope, "acquisition", lambda: {"memory_depth": "3000"}
    )

    result = scope.configure_acquisition(memory_depth=requested)
    assert result["pending"] is True
    assert result["requested_memory_depth"] == str(requested)
    assert "RUN" in result["note"]
    assert "hint" in result


def test_acquisition_restores_la_after_command_failure(scope: DS1104Z, monkeypatch):
    scope.configure_la(state=True)
    original_send_many = scope.transport.send_many

    def fail_send_many(commands):
        raise ScopeConnectionError("injected acquisition write failure")

    monkeypatch.setattr(scope.transport, "send_many", fail_send_many)
    with pytest.raises(ScopeConnectionError, match="injected"):
        scope.configure_acquisition(memory_depth=6000)

    monkeypatch.setattr(scope.transport, "send_many", original_send_many)
    assert scope.la_status()["state"] is True


def test_memory_depth_counts_undisplayed_trigger_source(scope: DS1104Z):
    scope.configure_channel(1, display=True)
    scope.configure_edge_trigger(source=1)
    for channel in (1, 2, 3):
        scope.configure_channel(channel, display=False)
    scope.configure_channel(4, display=True)

    with pytest.raises(ValidationError, match="触发源 CH1"):
        scope.configure_acquisition(memory_depth=24_000_000)

    scope.configure_edge_trigger(source=4)
    result = scope.configure_acquisition(memory_depth=24_000_000)
    assert result["memory_depth"] == "24000000"


def test_memory_depth_counts_advanced_multi_source(scope: DS1104Z, monkeypatch):
    scope.configure_channel(1, display=True)
    for channel in (2, 3, 4):
        scope.configure_channel(channel, display=False)
    scope.configure_la(state=True)
    scope.configure_digital_channel(0, display=True)

    responses = {
        ":TRIGGER:MODE?": "DEL",
        ":TRIGGER:DELAY:SA?": "CHAN2",
        ":TRIGGER:DELAY:SB?": "D9",
    }
    original_query = scope.transport.query

    def fake_query(command, timeout=None):
        key = command.strip().upper()
        if key in responses:
            return responses[key]
        return original_query(command, timeout=timeout)

    monkeypatch.setattr(scope.transport, "query", fake_query)
    assert scope.active_analog_channels() == 4

    result = scope.configure_acquisition(memory_depth=6_000_000)
    assert result["memory_depth"] == "6000000"
    assert result["trigger_source_restore"]["ok"] is True
    assert result["trigger_source_restore"]["expected"] == {"source_b": "D9"}


def test_hidden_analog_trigger_source_is_rejected(scope: DS1104Z):
    scope.configure_channel(2, display=False)
    with pytest.raises(ValidationError, match="CH2 未显示"):
        scope.configure_edge_trigger(source=2)

    scope.configure_channel(2, display=True)
    scope.configure_trigger_params("RUNT", {"source": 2})
    scope.configure_channel(2, display=False)
    with pytest.raises(ValidationError, match="CH2 未显示"):
        scope.configure_trigger_params("RUNT", {"source": 2})


def test_memory_depth_refuses_unqueryable_trigger(scope: DS1104Z, monkeypatch):
    monkeypatch.setattr(
        scope.transport,
        "query",
        lambda command, timeout=None: (
            "DUR" if command.strip().upper() == ":TRIGGER:MODE?" else "0"
        ),
    )
    with pytest.raises(ValidationError, match="无法可靠查询"):
        scope.configure_acquisition(memory_depth=120_000)


def test_pattern_trigger_source_parsing(scope: DS1104Z):
    pattern = ",".join(["H", "X", "X", "X"] + ["X"] * 8 + ["H"] + ["X"] * 7)
    state = {
        "mode": "PATT",
        "fields": {"pattern": pattern},
        "queries": {"pattern": ":TRIGger:PATTern:PATTern?"},
    }
    analog, groups = scope._parse_pattern(state["fields"]["pattern"])
    assert analog == {1}
    assert groups == {8}
    assert scope._parse_pattern("X,X,X") is None
    assert scope._parse_pattern("H,Z,X,X") is None


def test_measurement_aliases_round_trip():
    for canonical in set(MEASUREMENT_ITEMS.values()):
        assert canonical in MEASUREMENT_ITEMS


def test_measurements(scope: DS1104Z):
    result = scope.measure(1, ["VPP", "FREQ"])
    assert result["items"]["VPP"]["value"] == pytest.approx(1.234)
    assert result["items"]["FREQ"]["value"] == pytest.approx(1.234)

    stats = scope.measure_statistics(1, ["VPP"], stat_type="MAX")
    assert stats["items"]["VPP"]["value"] == pytest.approx(0.912)

    config = scope.configure_measurement(
        source=2,
        all_display=True,
        all_sources=[1, 2],
        statistics_display=True,
        statistics_mode="DIFF",
        threshold_upper=95,
        threshold_middle=50,
        threshold_lower=5,
        counter_source=1,
    )
    assert config["source"] == "CHAN2"
    assert config["all_display"] is True
    assert config["statistics_mode"] == "DIFF"
    assert config["threshold_upper"] == 95
    assert config["counter_source"] == "CHAN1"

    cleaned = scope.configure_measurement(
        clear_items="ALL",
        recover_items="ITEM1",
        statistics_reset=True,
    )
    assert cleaned["source"] == "CHAN2"
    with pytest.raises(ValidationError):
        scope.configure_measurement(clear_items="BAD")

    counter = scope.frequency_counter()
    assert counter["source"] == "CHAN1"
    assert counter["value_hz"] == 1_000_000.0


def test_statistics_refuses_implicit_run(scope: DS1104Z):
    scope.configure_record(enable=True, frames=2, interval_s=0.001)
    with pytest.raises(ScopeError, match="录制"):
        scope.measure_statistics(1, ["VPP"])

    scope.configure_record(enable=False)
    with pytest.raises(ScopeError, match="allow_acquire"):
        scope.measure_statistics(1, ["VPP"], allow_acquire=False)


def test_math_fft_display_cursor(scope: DS1104Z):
    math_state = scope.configure_math(
        display=True, operator="ADD", source1=1, source2=2, scale=2.0, offset=0.5, invert=True
    )
    assert math_state["display"] is True
    assert math_state["operator"] == "ADD"
    assert math_state["source1"] == "CHAN1"
    assert math_state["source2"] == "CHAN2"
    assert math_state["scale"] == 2.0
    assert math_state["offset"] == 0.5
    assert math_state["invert"] is True

    fft_state = scope.configure_fft(
        source=3,
        window="HANN",
        split=False,
        unit="VRMS",
        hscale_hz=1_000_000,
        hcenter_hz=2_000_000,
        mode="MEMORY",
    )
    assert fft_state["fft_source"] == "CHAN3"
    assert fft_state["fft_window"] == "HANN"
    assert fft_state["fft_split"] is False
    assert fft_state["fft_unit"] == "VRMS"
    assert fft_state["fft_hscale_hz"] == 1_000_000
    assert fft_state["fft_hcenter_hz"] == 2_000_000
    assert fft_state["fft_mode"] == "MEM"

    display = scope.configure_display(
        type="DOTS",
        grid="HALF",
        persistence="0.5",
        wave_brightness=80,
        grid_brightness=20,
        clear=True,
    )
    assert display["type"] == "DOTS"
    assert display["grid"] == "HALF"
    assert display["persistence"] == "0.5"
    assert display["wave_brightness"] == "80"
    assert display["grid_brightness"] == "20"

    cursor = scope.configure_manual_cursor(
        mode="MANUAL",
        cursor_type="X",
        source=1,
        x_unit="S",
        ax=200,
        bx=400,
    )
    assert cursor["mode"] == "MAN"
    assert cursor["ax"] == "200"
    assert cursor["bx"] == "400"
    assert cursor["x_delta"] == pytest.approx(8e-6)
    assert cursor["x_delta_inverse"] == pytest.approx(125000.0)


def test_system(scope: DS1104Z):
    status = scope.system_status()
    assert status["analog_channel_count"] == "4"
    assert status["horizontal_grids"] == "12"
    assert status["keyboard_locked"] is False

    assert scope.self_test()["passed"] is True
    assert scope.error_queue() == {"errors": []}

    data = scope.setup_stream()
    assert data.startswith(b"MOCK-SETUP-")
    scope.restore_setup(data)


class _RecordingTransport:
    """Minimal transport that records SCPI queries for wire-format tests."""

    def __init__(self):
        self.commands: list[str] = []

    def query(self, command: str, timeout: float | None = None) -> str:
        self.commands.append(command)
        if command == "*IDN?":
            return (
                "RIGOL TECHNOLOGIES,DS1104Z Plus,"
                "DS1ZC000000000,00.04.05.SP2"
            )
        return "1.0"

    def close(self):
        return None


def test_optional_system_query_timeout_is_reported(scope: DS1104Z, monkeypatch):
    original = scope.transport.query

    def fake(command, timeout=None):
        if command == ":SYSTem:PON?":
            raise ScopeTimeoutError("optional query timed out")
        return original(command, timeout=timeout)

    monkeypatch.setattr(scope.transport, "query", fake)
    status = scope.system_status()
    assert status["power_on_recall"] is None
    assert status["degraded"] is True
    assert any(
        item["command"] == ":SYSTem:PON?" for item in status["warnings"]
    )


def test_required_query_timeout_is_not_swallowed(scope: DS1104Z, monkeypatch):
    def fake(command, timeout=None):
        if command == ":ACQuire:TYPE?":
            raise ScopeTimeoutError("required query timed out")
        return "0"

    monkeypatch.setattr(scope.transport, "query", fake)
    with pytest.raises(ScopeTimeoutError):
        scope.acquisition()


def test_connection_error_is_not_swallowed_even_when_optional(
    scope: DS1104Z, monkeypatch
):
    def fake(command, timeout=None):
        if command == ":SYSTem:PON?":
            raise ScopeConnectionError("link lost")
        return "0"

    monkeypatch.setattr(scope.transport, "query", fake)
    with pytest.raises(ScopeConnectionError):
        scope.system_status()


def test_measure_uses_full_scpi_names_for_phases():
    link = _RecordingTransport()
    instrument = DS1104Z(link)  # type: ignore[arg-type]
    result = instrument.measure(1, ["RPHA", "FPHA"], channel_b=2)
    assert result["items"]["RPHA"]["value"] == pytest.approx(1.0)
    assert result["items"]["FPHA"]["value"] == pytest.approx(1.0)
    assert ":MEASure:ITEM? RPHase,CHANnel1,CHANnel2" in link.commands
    assert ":MEASure:ITEM? FPHase,CHANnel1,CHANnel2" in link.commands


def test_mask_create_forces_stop_then_restores_run(scope: DS1104Z):
    result = scope.configure_mask(enable=True, create=True, operate="RUN")
    commands = result["commands"]
    assert commands.index(":MASK:OPERate STOP") < commands.index(":MASK:CREate")
    assert commands.index(":MASK:CREate") < commands.index(":MASK:OPERate RUN")


def test_system_status_stops_after_optional_timeout_closes_link(scope: DS1104Z):
    original = scope.transport

    class ClosingTransport:
        is_open = True

        def query(self, command, timeout=None):
            if command == ":SYSTem:PON?":
                self.is_open = False
                raise ScopeTimeoutError("link closed by timeout")
            return original.query(command, timeout=timeout)

        def close(self):
            original.close()

    scope.transport = ClosingTransport()
    status = scope.system_status()
    assert status["power_on_recall"] is None
    assert status["incomplete"] is True
    assert status["degraded"] is True
    assert status["analog_channel_count"] is None
