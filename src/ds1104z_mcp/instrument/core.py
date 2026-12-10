"""High-level DS1104Z-Plus instrument API.

Command syntax and parameter ranges are taken from the official
MSO1000Z/DS1000Z Programming Guide (PGA19108-1110), sections 2.2-2.226.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

import numpy as np

from ..errors import (
    ScopeConnectionError,
    ScopeError,
    ScopeTimeoutError,
    ScpiProtocolError,
    ValidationError,
)
from ..scpi import ScpiTransport, ScpiTransportProtocol
from ..transport_caps import capabilities_of
from ..waveform import (
    DigitalWaveform,
    Waveform,
    _digital_chunk_limit,
    _effective_chunk_limit,
    _read_chunk_binary,
    normalize_channel,
    normalize_digital_source,
    parse_preamble,
    read_digital_waveform,
    read_waveform,
)
from . import acquisition as _acquisition_domain
from . import channel as _channel_domain
from . import decoder as _decoder_domain
from . import display as _display_domain
from . import la as _la_domain
from . import mask as _mask_domain
from . import math as _math_domain
from . import measurement as _measurement_domain
from . import record as _record_domain
from . import reference as _reference_domain
from . import trigger as _trigger_domain
from .helpers import (
    _lookup,
    _onoff,
    _parse_bool,
)

# ---------------------------------------------------------------------------
# Enumerations / validation tables (from the programming guide)
# ---------------------------------------------------------------------------
from .tables import *
from .tables import __all__ as _tables_all

# ---------------------------------------------------------------------------
# Instrument
# ---------------------------------------------------------------------------


class DS1104Z:
    """High-level driver for one DS1104Z-Plus."""

    def __init__(self, transport: ScpiTransportProtocol):
        self.transport = transport
        try:
            self._idn = transport.query("*IDN?")
        except Exception:
            transport.close()
            raise
        self._idn_parsed = self._parse_idn(self._idn)
        self._record_started_at: float | None = None
        self._record_elapsed_s: float | None = None
        self._optional_warnings: list[dict] = []

    @classmethod
    def connect(
        cls,
        host: str,
        port: int = 5555,
        timeout: float = 10.0,
        transport: str = "socket",
    ) -> DS1104Z:
        name = transport.strip().lower()
        if name == "vxi11":
            from ..vxi11_transport import Vxi11Transport

            return cls(Vxi11Transport(host, port=port, timeout=timeout))
        if name in ("usbtmc", "usb"):
            from ..usbtmc_transport import UsbTmcTransport

            return cls(UsbTmcTransport(host=host or "usb", timeout=timeout))
        if name not in ("socket", "raw", "scpi"):
            raise ValidationError("transport 只能是 vxi11、socket 或 usbtmc")
        return cls(ScpiTransport(host, port=port, timeout=timeout))

    def close(self) -> None:
        self.transport.close()

    @property
    def idn(self) -> str:
        return self._idn

    @property
    def info(self) -> dict:
        return dict(self._idn_parsed)

    @staticmethod
    def _parse_idn(idn: str) -> dict:
        parts = [part.strip() for part in idn.split(",")]
        return {
            "manufacturer": parts[0] if len(parts) > 0 else None,
            "model": parts[1] if len(parts) > 1 else None,
            "serial": parts[2] if len(parts) > 2 else None,
            "firmware": parts[3] if len(parts) > 3 else None,
            "raw": idn,
        }

    # -- safe helpers ------------------------------------------------------

    def _safe(
        self,
        command: str,
        timeout: float = 2.0,
        *,
        optional: bool = False,
    ) -> str | None:
        """Query a value, distinguishing optional misses from link failure.

        ``optional=True`` is only for commands that are known to be absent on
        some firmware/options.  Connection and protocol errors are always
        raised; a timeout on an optional command is recorded as a warning and
        returns ``None``.
        """
        try:
            return self.transport.query(command, timeout=timeout)
        except (ScopeConnectionError, ScpiProtocolError):
            raise
        except ScopeTimeoutError as exc:
            if not optional:
                raise
            self._record_optional(command, exc)
            return None
        except ScopeError as exc:
            if not optional:
                raise
            self._record_optional(command, exc)
            return None

    def _record_optional(self, command: str, exc: Exception) -> None:
        self._optional_warnings.append(
            {"command": command, "error": str(exc)}
        )
        if len(self._optional_warnings) > 100:
            del self._optional_warnings[:-100]

    def optional_warnings(self) -> list[dict]:
        return list(self._optional_warnings)

    def _safe_float(
        self, command: str, timeout: float = 2.0, *, optional: bool = False
    ) -> float | None:
        value = self._safe(command, timeout=timeout, optional=optional)
        if value is None:
            return None
        try:
            return float(value)
        except ValueError:
            return None

    def _safe_bool(
        self, command: str, timeout: float = 2.0, *, optional: bool = False
    ) -> bool | None:
        return _parse_bool(
            self._safe(command, timeout=timeout, optional=optional)
        )

    def _safe_int(
        self, command: str, timeout: float = 2.0, *, optional: bool = False
    ) -> int | None:
        value = self._safe(command, timeout=timeout, optional=optional)
        if value is None:
            return None
        try:
            return int(float(value))
        except ValueError:
            return None

    # -- device / system ---------------------------------------------------

    def refresh_idn(self) -> str:
        self._idn = self.transport.query("*IDN?")
        self._idn_parsed = self._parse_idn(self._idn)
        self._record_started_at: float | None = None
        self._record_elapsed_s: float | None = None
        self._optional_warnings: list[dict] = []
        return self._idn

    def system_status(self) -> dict:
        self._optional_warnings = []
        result = {
            "idn": self.info,
            "event_status": self._safe("*ESR?"),
            "status_byte": self._safe("*STB?"),
            "operation_complete": self._safe("*OPC?"),
        }
        optional = (
            ("power_on_recall", ":SYSTem:PON?", False),
            ("analog_channel_count", ":SYSTem:RAM?", False),
            ("horizontal_grids", ":SYSTem:GAM?", False),
            ("keyboard_locked", ":SYSTem:LOCKed?", True),
            ("auto_key_enabled", ":SYSTem:AUToscale?", True),
            ("beeper", ":SYSTem:BEEPer?", True),
            ("language", ":SYSTem:LANGuage?", False),
        )
        for name, _command, _boolean in optional:
            result[name] = None
        incomplete = False
        for name, command, boolean in optional:
            if not getattr(self.transport, "is_open", True):
                result[name] = None
                incomplete = True
                break
            result[name] = (
                self._safe_bool(command, optional=True)
                if boolean
                else self._safe(command, optional=True)
            )
            if not getattr(self.transport, "is_open", True):
                incomplete = True
                break
        warnings = self.optional_warnings()
        result["warnings"] = warnings
        result["degraded"] = bool(warnings) or incomplete
        result["incomplete"] = incomplete
        return result

    def self_test(self) -> dict:
        raw = self.transport.query("*TST?")
        try:
            value = int(float(raw))
        except ValueError:
            value = None
        return {"raw": raw, "passed": value == 0}

    def clear_status(self) -> None:
        self.transport.write("*CLS")

    def error_queue(self, max_errors: int = 20) -> dict:
        if not capabilities_of(self.transport).supports_error_queue:
            raise ScopeError(
                "USB TMC 固件不支持 :SYSTem:ERRor?（会超时并可能卡死链路）；"
                "请改用 LAN/VXI-11 查询错误队列。"
            )
        return {"errors": self.transport.drain_errors(max_errors)}

    # -- run control -------------------------------------------------------

    def run(self) -> str:
        self.transport.write(":RUN")
        return self.trigger_state()

    def stop(self) -> str:
        self.transport.write(":STOP")
        return self.trigger_state()

    def single(self) -> str:
        self.transport.write(":SINGle")
        return self.trigger_state()

    def force_trigger(self) -> str:
        self.transport.write(":TFORce")
        return self.trigger_state()

    def autoscale(self) -> str:
        self.transport.write(":AUToscale")
        # The DS1000Z recalculates ranges synchronously and can hold SCPI for
        # ~20 s (measured on 00.04.05.SP2); the default 15 s timeout aborts the
        # VXI-11 link.  Wait for the command to finish, then read the state.
        return self.transport.query(
            ":TRIGger:STATus?", timeout=45.0
        ).strip().upper()

    def clear_display(self) -> None:
        self.transport.write(":CLEar")

    def trigger_state(self) -> str:
        return self.transport.query(":TRIGger:STATus?").strip().upper()

    def wait_for_stop(self, timeout: float = 10.0, poll: float = 0.2) -> str:
        deadline = time.monotonic() + float(timeout)
        last = ""
        while time.monotonic() < deadline:
            last = self.trigger_state()
            if last in ("STOP", "TD"):
                return last
            time.sleep(poll)
        raise ScopeTimeoutError(
            f"等待触发超时（{timeout:g}s，最后状态 {last or '未知'}）。"
            "请检查触发源、触发电平和信号是否存在。"
        )

    # -- channels ----------------------------------------------------------

    def channel(self, channel: int | str = 1) -> dict:
        return _channel_domain.read_channel(self, channel)

    def channels(self) -> dict:
        return _channel_domain.read_channels(self)

    def configure_channel(
        self,
        channel: int | str = 1,
        *,
        display: bool | None = None,
        scale_vdiv: float | None = None,
        range_v: float | None = None,
        offset_v: float | None = None,
        coupling: str | None = None,
        probe: float | None = None,
        bw_limit: bool | None = None,
        invert: bool | None = None,
        units: str | None = None,
        vernier: bool | None = None,
        tcal_s: float | None = None,
    ) -> dict:
        return _channel_domain.configure_channel(
            self,
            channel,
            display=display,
            scale_vdiv=scale_vdiv,
            range_v=range_v,
            offset_v=offset_v,
            coupling=coupling,
            probe=probe,
            bw_limit=bw_limit,
            invert=invert,
            units=units,
            vernier=vernier,
            tcal_s=tcal_s,
        )

    # -- timebase ----------------------------------------------------------

    def timebase(self) -> dict:
        return _channel_domain.read_timebase(self)

    def configure_timebase(
        self,
        *,
        mode: str | None = None,
        scale_sdiv: float | None = None,
        offset_s: float | None = None,
        delay_enabled: bool | None = None,
        delay_scale_sdiv: float | None = None,
        delay_offset_s: float | None = None,
    ) -> dict:
        return _channel_domain.configure_timebase(
            self,
            mode=mode,
            scale_sdiv=scale_sdiv,
            offset_s=offset_s,
            delay_enabled=delay_enabled,
            delay_scale_sdiv=delay_scale_sdiv,
            delay_offset_s=delay_offset_s,
        )

    # -- trigger -----------------------------------------------------------

    def trigger_global(self) -> dict:
        return _trigger_domain.trigger_global(self)

    def configure_trigger(
        self,
        *,
        mode: str | None = None,
        sweep: str | None = None,
        coupling: str | None = None,
        holdoff_s: float | None = None,
        noise_reject: bool | None = None,
    ) -> dict:
        return _trigger_domain.configure_trigger(
            self,
            mode=mode,
            sweep=sweep,
            coupling=coupling,
            holdoff_s=holdoff_s,
            noise_reject=noise_reject,
        )

    def edge_trigger(self) -> dict:
        return _trigger_domain.edge_trigger(self)

    def configure_edge_trigger(
        self,
        *,
        source: int | str | None = None,
        level_v: float | None = None,
        slope: str | None = None,
    ) -> dict:
        return _trigger_domain.configure_edge_trigger(
            self, source=source, level_v=level_v, slope=slope
        )

    def pulse_trigger(self) -> dict:
        return _trigger_domain.pulse_trigger(self)

    def configure_pulse_trigger(
        self,
        *,
        source: int | None = None,
        when: str | None = None,
        width_s: float | None = None,
        upper_width_s: float | None = None,
        lower_width_s: float | None = None,
        level_v: float | None = None,
    ) -> dict:
        return _trigger_domain.configure_pulse_trigger(
            self,
            source=source,
            when=when,
            width_s=width_s,
            upper_width_s=upper_width_s,
            lower_width_s=lower_width_s,
            level_v=level_v,
        )

    def slope_trigger(self) -> dict:
        return _trigger_domain.slope_trigger(self)

    def configure_slope_trigger(
        self,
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
        return _trigger_domain.configure_slope_trigger(
            self,
            source=source,
            when=when,
            time_s=time_s,
            upper_time_s=upper_time_s,
            lower_time_s=lower_time_s,
            window=window,
            level_a_v=level_a_v,
            level_b_v=level_b_v,
        )

    def video_trigger(self) -> dict:
        return _trigger_domain.video_trigger(self)

    def configure_video_trigger(
        self,
        *,
        source: int | None = None,
        polarity: str | None = None,
        sync: str | None = None,
        line: int | None = None,
        standard: str | None = None,
        level_v: float | None = None,
    ) -> dict:
        return _trigger_domain.configure_video_trigger(
            self,
            source=source,
            polarity=polarity,
            sync=sync,
            line=line,
            standard=standard,
            level_v=level_v,
        )

    def trigger_info(self) -> dict:
        return _trigger_domain.trigger_info(self)

    # -- acquisition -------------------------------------------------------

    def acquisition(self) -> dict:
        return _acquisition_domain.read_acquisition(self)

    def _trigger_source_fields(self) -> dict | None:
        """Raw trigger-source fields for the current mode, or None.

        ``None`` means the mode (for example DURATION) or one of its queries
        cannot be read reliably on this firmware.
        """
        mode = (self._safe(":TRIGger:MODE?") or "").strip().upper()
        queries = TRIGGER_SOURCE_QUERIES.get(mode)
        if not queries:
            return None
        fields: dict[str, str] = {}
        for name, command in queries.items():
            raw = self._safe(command)
            text = (raw or "").strip().upper()
            if not text:
                return None
            fields[name] = text
        return {"mode": mode, "fields": fields, "queries": queries}

    @staticmethod
    def _parse_trigger_source(text: str) -> tuple[str, int] | None:
        text = text.strip().upper()
        if text.startswith("CHANNEL"):
            text = "CHAN" + text[7:]
        if text.startswith("CHAN"):
            try:
                channel = int(text[4:])
            except ValueError:
                return None
            return ("analog", channel) if channel in CHANNEL_NUMBERS else None
        if text.startswith("D"):
            try:
                number = int(text[1:])
            except ValueError:
                return None
            if 0 <= number <= 15:
                return ("digital", number)
        # AC line trigger does not add a channel slot.
        if text in ("AC", "LINE"):
            return ("line", 0)
        return None

    @classmethod
    def _parse_pattern(
        cls, pattern: str
    ) -> tuple[set[int], set[int]] | None:
        parts = [part.strip().upper() for part in pattern.split(",") if part.strip()]
        if len(parts) not in (4, 20):
            return None
        if any(part not in PATTERN_STATES for part in parts):
            return None
        analog = {index + 1 for index, part in enumerate(parts[:4]) if part != "X"}
        groups: set[int] = set()
        for index, part in enumerate(parts[4:20]):
            if part != "X":
                groups.add(0 if index < 8 else 8)
        return analog, groups

    def _trigger_sources(self) -> dict | None:
        """Distinct analog channels and digital groups used for triggering.

        Returns ``None`` when the set cannot be determined reliably.
        """
        state = self._trigger_source_fields()
        if state is None:
            return None
        analog: set[int] = set()
        groups: set[int] = set()
        for name, text in state["fields"].items():
            if name == "pattern":
                parsed = self._parse_pattern(text)
                if parsed is None:
                    return None
                pattern_analog, pattern_groups = parsed
                analog |= pattern_analog
                groups |= pattern_groups
                continue
            parsed_source = self._parse_trigger_source(text)
            if parsed_source is None:
                return None
            kind, number = parsed_source
            if kind == "analog":
                analog.add(number)
            elif kind == "digital":
                groups.add(0 if number < 8 else 8)
        return {"mode": state["mode"], "analog": analog, "groups": groups}

    def _restore_trigger_sources(self, state: dict) -> dict:
        """Restore digital trigger sources after an LA off/on cycle."""
        commands: list[str] = []
        expected: dict[str, str] = {}
        for name, value in state["fields"].items():
            if name == "pattern":
                parts = [part.strip().upper() for part in value.split(",")]
                if len(parts) <= 4:
                    continue
                commands.append(f":TRIGger:PATTern:PATTern {','.join(parts)}")
                expected[name] = value
            elif value.startswith("D"):
                query = state["queries"][name]
                commands.append(f"{query[:-1]} {value}")
                expected[name] = value
        if not commands:
            return {"needed": False, "ok": True}
        self.transport.send_many(commands)
        time.sleep(0.3)
        actual_state = self._trigger_source_fields()
        actual = actual_state["fields"] if actual_state else {}
        mismatched = {
            name: {"expected": value, "actual": actual.get(name)}
            for name, value in expected.items()
            if actual.get(name) != value
        }
        return {
            "needed": True,
            "ok": not mismatched,
            "commands": commands,
            "expected": expected,
            "actual": {name: actual.get(name) for name in expected},
            "mismatched": mismatched,
        }

    def active_digital_groups(self) -> tuple[int, int]:
        """(POD1 on?, POD2 on?) with LA enabled; ignores stale DISPlay bits."""
        if not self._safe_bool(":LA:STATe?"):
            return (0, 0)
        pod1 = any(self._safe_bool(f":LA:DIGital{n}:DISPlay?") for n in range(8))
        pod2 = any(self._safe_bool(f":LA:DIGital{n}:DISPlay?") for n in range(8, 16))
        return (1 if pod1 else 0, 1 if pod2 else 0)

    def active_analog_channels(self) -> int | None:
        """Channel quota that limits memory depth, or None if unknown.

        Analog channels are counted per displayed channel, plus every analog
        trigger source (edge, window, pattern, I2C/SPI clock/data lines ...)
        that is not displayed, plus one slot for each enabled digital group
        (D0-D7 and D8-D15).  The DS1000Z counts trigger sources even when
        those channels are hidden, so a CH1 trigger with only CH4 displayed
        behaves like a two-channel configuration (12 Mpts max).
        """
        displayed = {
            ch for ch in CHANNEL_NUMBERS if self._safe_bool(f":CHAN{ch}:DISPlay?")
        }
        la_on = bool(self._safe_bool(":LA:STATe?"))
        pod1, pod2 = self.active_digital_groups() if la_on else (0, 0)
        count = len(displayed) + pod1 + pod2
        # The depth table saturates at 4 slots.  Once four slots are already
        # visible, hidden trigger sources cannot change the allowed depth set,
        # so avoid querying modes such as DURATION whose source is unreadable.
        if count >= 4:
            return count
        sources = self._trigger_sources()
        if sources is None:
            return None
        for channel in sources["analog"]:
            if channel not in displayed:
                displayed.add(channel)
                count += 1
        if la_on:
            if 0 in sources["groups"] and not pod1:
                count += 1
            if 8 in sources["groups"] and not pod2:
                count += 1
        return max(1, count)

    def configure_acquisition(
        self,
        *,
        acq_type: str | None = None,
        averages: int | None = None,
        memory_depth: str | int | None = None,
    ) -> dict:
        commands: list[str] = []
        if acq_type is not None:
            commands.append(f":ACQuire:TYPE {_lookup(ACQ_TYPES, acq_type, 'acquisition type')}")
        if averages is not None:
            value = int(averages)
            if value < 2 or value > 1024 or value & (value - 1):
                raise ValidationError("averages 必须是 2..1024 的 2 的幂")
            commands.append(f":ACQuire:AVERages {value}")
        if memory_depth is not None:
            text = str(memory_depth).strip().upper()
            if text == "AUTO":
                commands.append(":ACQuire:MDEPth AUTO")
            else:
                value = int(memory_depth)
                active = self.active_analog_channels()
                if active is None:
                    mode = (self._safe(":TRIGger:MODE?") or "").strip().upper()
                    raise ValidationError(
                        f"当前触发模式 {mode or '未知'} 的触发源无法可靠查询，"
                        "不能判断存储深度上限。请显式指定一个可查询的触发模式，"
                        "或先用 memory_depth=AUTO。"
                    )
                allowed = MEMORY_DEPTHS_BY_CHANNELS[min(4, active)]
                if value not in allowed:
                    sources = self._trigger_sources() or {"analog": set()}
                    hidden = [
                        channel
                        for channel in sorted(sources["analog"])
                        if not self._safe_bool(f":CHAN{channel}:DISPlay?")
                    ]
                    hint = ""
                    if hidden:
                        names = "、".join(f"CH{channel}" for channel in hidden)
                        hint = (
                            f"；触发源 {names} 未显示，但示波器仍按额外通道"
                            "计算存储深度。可把触发源改为已显示通道（如 CH4），"
                            "或降低存储深度。"
                        )
                    raise ValidationError(
                        f"{active} 个通道启用时 memory_depth 只能是 AUTO 或 "
                        f"{allowed}{hint}"
                    )
                commands.append(f":ACQuire:MDEPth {value}")
        # The DS1000Z ignores :ACQuire:MDEPth while the LA is enabled.
        # Toggle LA off around the write, then restore LA and every digital
        # trigger source (digital sources revert to CH1 while LA is off).
        la_on = self._safe_bool(":LA:STATe?")
        source_state = None
        if memory_depth is not None and la_on:
            source_state = self._trigger_source_fields()
            if source_state is None:
                mode = (self._safe(":TRIGger:MODE?") or "").strip().upper()
                raise ValidationError(
                    f"LA 开启且触发模式为 {mode or '未知'} 时无法查询并恢复"
                    "数字触发源（如 DURATION 的源查询会超时）；"
                    "请先切换到可查询的触发模式，或用 memory_depth=AUTO。"
                )
            self.transport.write(":LA:STATe OFF")
            time.sleep(0.6)
        restore = None
        restore_error: Exception | None = None
        try:
            if commands:
                self.transport.send_many(commands)
                time.sleep(0.6 if memory_depth is not None else 0.1)
        except Exception as exc:
            # Never leave LA off (and digital trigger sources reverted to CH1)
            # just because the memory-depth write failed.
            if memory_depth is not None and la_on:
                try:
                    self.transport.write(":LA:STATe ON")
                    time.sleep(0.8)
                    self._restore_trigger_sources(source_state)
                except Exception as restore_exc:  # noqa: BLE001 - best-effort restore
                    exc.add_note(f"LA/数字触发源恢复失败: {restore_exc}")
            raise
        if memory_depth is not None and la_on:
            try:
                self.transport.write(":LA:STATe ON")
                time.sleep(0.8)
                restore = self._restore_trigger_sources(source_state)
            except Exception as exc:  # noqa: BLE001 - report restore failure
                restore_error = exc
        try:
            result = self.acquisition()
        except Exception as exc:
            if restore_error is not None:
                exc.add_note(f"LA/数字触发源恢复失败: {restore_error}")
            raise
        if restore is not None:
            result["trigger_source_restore"] = restore
            if not restore["ok"]:
                result["warning"] = (
                    "LA 重新开启后部分数字触发源与切换前不一致，"
                    "请检查触发设置后再采集。"
                )
        if restore_error is not None:
            result["restore_error"] = str(restore_error)
            result["warning"] = (
                "LA/数字触发源恢复失败；请检查 LA 状态和触发源后再采集。"
            )
        if memory_depth is not None and result.get("memory_depth") is not None:
            requested = str(memory_depth).strip().upper()
            actual = str(result["memory_depth"]).strip().upper()
            if requested != actual:
                result["requested_memory_depth"] = requested
                result["pending"] = True
                result["note"] = (
                    "存储深度在 STOP 下写入可能只是排队；下一次 RUN 也可能"
                    "仍采用较小档位。请在 RUN 状态下重新设置，停止后用 "
                    "acquisition() 回读确认。"
                )
                result["hint"] = (
                    "scope.run() -> scope.configure_acquisition("
                    "memory_depth=...) -> scope.stop()"
                )
        return result

    # -- measurements ------------------------------------------------------

    def measure(
        self,
        channel: int | str = 1,
        items: Sequence[str] = (),
        channel_b: int | str | None = None,
    ) -> dict:
        return _measurement_domain.measure(
            self, channel, items, channel_b=channel_b
        )

    def measure_statistics(
        self,
        channel: int | str = 1,
        items: Sequence[str] = (),
        stat_type: str = "MAX",
        *,
        allow_acquire: bool = True,
    ) -> dict:
        return _measurement_domain.measure_statistics(
            self,
            channel,
            items,
            stat_type=stat_type,
            allow_acquire=allow_acquire,
        )

    def measurement_status(self) -> dict:
        return _measurement_domain.measurement_status(self)

    def configure_measurement(
        self,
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
        return _measurement_domain.configure_measurement(
            self,
            source=source,
            all_display=all_display,
            all_sources=all_sources,
            statistics_display=statistics_display,
            statistics_mode=statistics_mode,
            threshold_upper=threshold_upper,
            threshold_middle=threshold_middle,
            threshold_lower=threshold_lower,
            delay_source_a=delay_source_a,
            delay_source_b=delay_source_b,
            phase_source_a=phase_source_a,
            phase_source_b=phase_source_b,
            counter_source=counter_source,
            clear_items=clear_items,
            recover_items=recover_items,
            statistics_reset=statistics_reset,
        )

    def frequency_counter(self, *, allow_acquire: bool = True) -> dict:
        return _measurement_domain.frequency_counter(
            self, allow_acquire=allow_acquire
        )

    # -- math / FFT --------------------------------------------------------

    def math_status(self) -> dict:
        return _math_domain.math_status(self)

    def configure_math(
        self,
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
        return _math_domain.configure_math(
            self,
            display=display,
            operator=operator,
            source1=source1,
            source2=source2,
            scale=scale,
            offset=offset,
            invert=invert,
            filter_type=filter_type,
            filter_w1_hz=filter_w1_hz,
            filter_w2_hz=filter_w2_hz,
        )

    def configure_fft(
        self,
        *,
        source: int | None = None,
        window: str | None = None,
        split: bool | None = None,
        unit: str | None = None,
        hscale_hz: float | None = None,
        hcenter_hz: float | None = None,
        mode: str | None = None,
    ) -> dict:
        return _math_domain.configure_fft(
            self,
            source=source,
            window=window,
            split=split,
            unit=unit,
            hscale_hz=hscale_hz,
            hcenter_hz=hcenter_hz,
            mode=mode,
        )

    # -- display -----------------------------------------------------------

    def display_status(self) -> dict:
        return _display_domain.display_status(self)

    def configure_display(
        self,
        *,
        type: str | None = None,
        grid: str | None = None,
        persistence: str | None = None,
        wave_brightness: int | None = None,
        grid_brightness: int | None = None,
        clear: bool = False,
    ) -> dict:
        return _display_domain.configure_display(
            self,
            type=type,
            grid=grid,
            persistence=persistence,
            wave_brightness=wave_brightness,
            grid_brightness=grid_brightness,
            clear=clear,
        )

    def screenshot(
        self,
        *,
        image_format: str = "PNG",
        color: bool = True,
        invert: bool = False,
    ) -> bytes:
        fmt = image_format.strip().upper()
        if fmt not in ("BMP24", "BMP8", "PNG", "JPEG", "TIFF"):
            raise ValidationError("image_format 只能是 PNG/BMP24/BMP8/JPEG/TIFF")
        if not capabilities_of(self.transport).supports_screenshot:
            raise ScopeError(
                "USB TMC 固件不支持 :DISPlay:DATA?（截图会超时并可能卡死链路）；"
                "请改用 LAN/VXI-11 或面板截图。"
            )
        command = (
            f":DISPlay:DATA? {_onoff(color)},{'ON' if invert else 'OFF'},{fmt}"
        )
        # PNG/JPEG are small, but BMP24 is ~1.2 MB for 800x480; allow 2 MB.
        return self.transport.query_binary(
            command, timeout=30.0, max_length=2_000_000
        )

    # -- cursors -----------------------------------------------------------

    def cursor_status(self) -> dict:
        return _display_domain.cursor_status(self)

    def configure_manual_cursor(
        self,
        *,
        mode: str | None = None,
        cursor_type: str | None = None,
        source: int | None = None,
        x_unit: str | None = None,
        y_unit: str | None = None,
        ax: int | None = None,
        bx: int | None = None,
        ay: int | None = None,
        by: int | None = None,
    ) -> dict:
        return _display_domain.configure_manual_cursor(
            self,
            mode=mode,
            cursor_type=cursor_type,
            source=source,
            x_unit=x_unit,
            y_unit=y_unit,
            ax=ax,
            bx=bx,
            ay=ay,
            by=by,
        )

    # -- pass/fail mask ----------------------------------------------------

    def mask_status(self) -> dict:
        return _mask_domain.mask_status(self)

    def configure_mask(
        self,
        *,
        enable: bool | None = None,
        source: int | str | None = None,
        operate: str | None = None,
        message_display: bool | None = None,
        stop_on_fail: bool | None = None,
        fail_beep: bool | None = None,
        x_div: float | None = None,
        y_div: float | None = None,
        create: bool = False,
        reset: bool = False,
    ) -> dict:
        return _mask_domain.configure_mask(
            self,
            enable=enable,
            source=source,
            operate=operate,
            message_display=message_display,
            stop_on_fail=stop_on_fail,
            fail_beep=fail_beep,
            x_div=x_div,
            y_div=y_div,
            create=create,
            reset=reset,
        )

    # -- reference waveforms ----------------------------------------------

    def reference_status(self, reference: int | None = None) -> dict:
        return _reference_domain.reference_status(self, reference)

    def configure_reference(
        self,
        *,
        reference: int = 1,
        display: bool | None = None,
        enable: bool | None = None,
        source: int | str | None = None,
        vscale: float | None = None,
        voffset: float | None = None,
        color: str | None = None,
        save: bool = False,
        reset: bool = False,
        current: bool = False,
    ) -> dict:
        return _reference_domain.configure_reference(
            self,
            reference=reference,
            display=display,
            enable=enable,
            source=source,
            vscale=vscale,
            voffset=voffset,
            color=color,
            save=save,
            reset=reset,
            current=current,
        )

    # -- track / auto / XY cursors ----------------------------------------

    def cursor_track_status(self) -> dict:
        return _display_domain.cursor_track_status(self)

    def configure_cursor_track(
        self,
        *,
        source1: int | str | None = None,
        source2: int | str | None = None,
        ax: int | None = None,
        bx: int | None = None,
    ) -> dict:
        return _display_domain.configure_cursor_track(
            self,
            source1=source1,
            source2=source2,
            ax=ax,
            bx=bx,
        )

    def cursor_auto_status(self) -> dict:
        return _display_domain.cursor_auto_status(self)

    def configure_cursor_auto(self, *, item: str | None = None) -> dict:
        return _display_domain.configure_cursor_auto(self, item=item)

    def cursor_xy_status(self) -> dict:
        return _display_domain.cursor_xy_status(self)

    def configure_cursor_xy(
        self,
        *,
        ax: int | None = None,
        bx: int | None = None,
        ay: int | None = None,
        by: int | None = None,
    ) -> dict:
        return _display_domain.configure_cursor_xy(
            self, ax=ax, bx=bx, ay=ay, by=by
        )

    # -- generic advanced trigger parameters ------------------------------

    def trigger_params_status(self, mode: str) -> dict:
        return _trigger_domain.trigger_params_status(self, mode)

    def configure_trigger_params(self, mode: str, params: dict) -> dict:
        return _trigger_domain.configure_trigger_params(self, mode, params)

    # -- waveform record / playback ---------------------------------------

    def record_status(self) -> dict:
        if (
            self._record_elapsed_s is None
            and self._record_started_at is not None
            and self._safe(":FUNCtion:WRECord:OPERate?") == "STOP"
        ):
            self._record_elapsed_s = time.monotonic() - self._record_started_at
        return {
            "record": {
                "end_frame": self._safe_int(":FUNCtion:WRECord:FEND?"),
                "max_frames": self._safe_int(":FUNCtion:WRECord:FMAX?"),
                "interval_s": self._safe_float(":FUNCtion:WRECord:FINTerval?"),
                "prompt": self._safe_bool(":FUNCtion:WRECord:PROMpt?"),
                "operate": self._safe(":FUNCtion:WRECord:OPERate?"),
                "enabled": self._safe_bool(":FUNCtion:WRECord:ENABle?"),
                "elapsed_s": self._record_elapsed_s,
            },
            "playback": {
                "start_frame": self._safe_int(":FUNCtion:WREPlay:FSTart?"),
                "end_frame": self._safe_int(":FUNCtion:WREPlay:FEND?"),
                "max_frames": self._safe_int(":FUNCtion:WREPlay:FMAX?"),
                "interval_s": self._safe_float(":FUNCtion:WREPlay:FINTerval?"),
                "mode": self._safe(":FUNCtion:WREPlay:MODE?"),
                "direction": self._safe(":FUNCtion:WREPlay:DIRection?"),
                "operate": self._safe(":FUNCtion:WREPlay:OPERate?"),
                "current_frame": self._safe_int(":FUNCtion:WREPlay:FCURrent?"),
            },
        }

    def configure_record(
        self,
        *,
        frames: int | None = None,
        interval_s: float | None = None,
        prompt: bool | None = None,
        enable: bool | None = None,
    ) -> dict:
        return _record_domain.configure_record(
            self,
            frames=frames,
            interval_s=interval_s,
            prompt=prompt,
            enable=enable,
        )

    def record_control(self, action: str) -> dict:
        value = str(action).strip().upper()
        if value not in ("RUN", "STOP"):
            raise ValidationError("录制控制只能是 RUN/STOP")
        if value == "RUN" and not self._safe_bool(":FUNCtion:WRECord:ENABle?"):
            raise ScopeError("请先 scope_record_config(enable=true) 再开始录制")
        if value == "RUN":
            self._record_started_at = time.monotonic()
            self._record_elapsed_s = None
        elif (
            self._record_started_at is not None
            and self._record_elapsed_s is None
            and (self._safe(":FUNCtion:WRECord:OPERate?") or "").strip().upper()
            == "RUN"
        ):
            # Only timestamp an explicit RUN -> STOP transition.  If recording
            # already stopped automatically, leave elapsed alone (or unknown)
            # instead of moving the completion time to the later manual STOP.
            self._record_elapsed_s = time.monotonic() - self._record_started_at
        self.transport.write(f":FUNCtion:WRECord:OPERate {value}")
        time.sleep(0.1)
        return self.record_status()

    def configure_playback(
        self,
        *,
        start_frame: int | None = None,
        end_frame: int | None = None,
        interval_s: float | None = None,
        mode: str | None = None,
        direction: str | None = None,
    ) -> dict:
        return _record_domain.configure_playback(
            self,
            start_frame=start_frame,
            end_frame=end_frame,
            interval_s=interval_s,
            mode=mode,
            direction=direction,
        )

    def playback_control(self, action: str) -> dict:
        return _record_domain.playback_control(self, action)

    def playback_frame(self, frame: int) -> dict:
        return _record_domain.playback_frame(self, frame)

    def read_recorded_frame(
        self,
        source: int | str = 1,
        frame: int = 1,
        *,
        start: int | None = None,
        stop: int | None = None,
        max_points: int | None = None,
        chunk_points: int | None = None,
        retries: int = 2,
        log=None,
    ) -> Waveform | DigitalWaveform:
        """Select a recorded frame and read its deep memory over SCPI."""
        self.playback_frame(frame)
        self.transport.write(":FUNCtion:WREPlay:OPERate STOP")
        time.sleep(0.1)
        text = str(source).strip().upper()
        if text.startswith("D"):
            rate = self._safe_float(":ACQuire:SRATe?")
            return read_digital_waveform(
                self.transport,
                normalize_digital_source(source),
                start=start,
                stop=stop,
                max_points=max_points,
                force_stop=False,
                chunk_points=chunk_points,
                retries=retries,
                sample_rate_hz=rate,
                log=log,
                idn=self._idn,
            )
        return read_waveform(
            self.transport,
            normalize_channel(source),
            start=start,
            stop=stop,
            max_points=max_points,
            force_stop=False,
            chunk_points=chunk_points,
            retries=retries,
            log=log,
            idn=self._idn,
        )

    # -- MATH option (waveform math window / logic levels) -----------------

    def math_option_status(self) -> dict:
        return _math_domain.math_option_status(self)

    def configure_math_option(
        self,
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
        return _math_domain.configure_math_option(
            self,
            start=start,
            end=end,
            invert=invert,
            sensitivity=sensitivity,
            distance=distance,
            auto_scale=auto_scale,
            threshold1_v=threshold1_v,
            threshold2_v=threshold2_v,
            fx_source1=fx_source1,
            fx_source2=fx_source2,
            fx_operator=fx_operator,
        )

    # -- serial decoding ---------------------------------------------------

    def decoder_status(self, decoder: int = 1) -> dict:
        return _decoder_domain.decoder_status(self, decoder)

    def configure_decoder(
        self,
        decoder: int = 1,
        *,
        mode: str | None = None,
        display: bool | None = None,
        format: str | None = None,
        position: int | None = None,
        threshold_auto: bool | None = None,
        params: dict | None = None,
    ) -> dict:
        return _decoder_domain.configure_decoder(
            self,
            decoder,
            mode=mode,
            display=display,
            format=format,
            position=position,
            threshold_auto=threshold_auto,
            params=params,
        )

    def iter_recorded_frames(
        self,
        source: int | str = 1,
        start_frame: int = 1,
        end_frame: int | None = None,
        *,
        max_points: int | None = None,
        chunk_points: int | None = None,
        retries: int = 2,
        sleep_s: float = 0.08,
        progress=None,
        log=None,
    ):
        """Yield (frame_number, waveform) for a recorded frame range.

        The recording function must stay enabled; this method does not call
        ``record_status`` per frame (only once) to keep large downloads fast.
        """
        if not self._safe_bool(":FUNCtion:WRECord:ENABle?"):
            raise ScopeError(
                "下载录制帧前必须保持录制功能开启（WREC:ENABle ON）"
            )
        status = self.record_status()
        max_frames = status["playback"]["max_frames"] or 0
        first = max(1, int(start_frame))
        last = max_frames if end_frame is None else min(max_frames, int(end_frame))
        if first > last:
            raise ValidationError(
                f"帧范围无效: start={first}, end={last}, 已录制={max_frames}"
            )
        self.transport.write(":FUNCtion:WREPlay:OPERate STOP")
        time.sleep(0.1)
        text = str(source).strip().upper()
        digital = text.startswith("D")
        rate = self._safe_float(":ACQuire:SRATe?") if digital else None
        for frame in range(first, last + 1):
            self.transport.write(f":FUNCtion:WREPlay:FCURrent {frame}")
            time.sleep(max(0.0, float(sleep_s)))
            if digital:
                waveform = read_digital_waveform(
                    self.transport,
                    normalize_digital_source(source),
                    start=None,
                    stop=None,
                    max_points=max_points,
                    force_stop=False,
                    chunk_points=chunk_points,
                    retries=retries,
                    sample_rate_hz=rate,
                    log=log,
                    idn=self._idn,
                )
            else:
                waveform = read_waveform(
                    self.transport,
                    normalize_channel(source),
                    start=None,
                    stop=None,
                    max_points=max_points,
                    force_stop=False,
                    chunk_points=chunk_points,
                    retries=retries,
                    log=log,
                    idn=self._idn,
                )
            if progress is not None:
                progress(frame, last, waveform)
            yield frame, waveform

    def iter_recorded_frame_arrays(
        self,
        source: int | str = 1,
        start_frame: int = 1,
        end_frame: int | None = None,
        *,
        max_points: int | None = None,
        chunk_points: int | None = None,
        sleep_s: float = 0.02,
        progress=None,
        cancel=None,
    ):
        """Fast frame iterator yielding (frame, values, meta).

        Source, format and preamble are configured once; each frame only
        switches FCUR and reads the data block. Used by bulk long-capture
        downloads to avoid re-querying the preamble per frame.
        """
        if not self._safe_bool(":FUNCtion:WRECord:ENABle?"):
            raise ScopeError(
                "下载录制帧前必须保持录制功能开启（WREC:ENABle ON）"
            )
        status = self.record_status()
        max_frames = status["playback"]["max_frames"] or 0
        first = max(1, int(start_frame))
        last = max_frames if end_frame is None else min(max_frames, int(end_frame))
        if first > last:
            raise ValidationError(
                f"帧范围无效: start={first}, end={last}, 已录制={max_frames}"
            )
        text = str(source).strip().upper()
        digital = text.startswith("D")
        source_name = (
            f"D{normalize_digital_source(source)}"
            if digital
            else f"CHANnel{normalize_channel(source)}"
        )
        if digital:
            self.transport.write(f":LA:ACTive {source_name}")
        self.transport.write(":FUNCtion:WREPlay:OPERate STOP")
        time.sleep(0.05)
        self.transport.write(f":FUNCtion:WREPlay:FCURrent {first}")
        time.sleep(0.1)
        self.transport.send_many(
            [
                f":WAVeform:SOURce {source_name}",
                ":WAVeform:MODE RAW",
                ":WAVeform:FORMat BYTE",
            ]
        )
        time.sleep(0.05)
        preamble = parse_preamble(self.transport.query(":WAV:PREamble?"))
        total = int(preamble["points"])
        if total <= 0:
            raise ScopeError("录制帧前导返回 0 点")
        last_point = total
        if max_points is not None and int(max_points) > 0:
            last_point = min(total, int(max_points))
        if digital:
            sample_rate = self._safe_float(":ACQuire:SRATe?")
            x_increment = (
                1.0 / sample_rate if sample_rate and sample_rate > 0
                else float(preamble["x_increment"])
            )
        else:
            x_increment = float(preamble["x_increment"])
            sample_rate = 1.0 / x_increment if x_increment else 0.0
        limit = _effective_chunk_limit(self.transport, "BYTE", float(sample_rate or 0))
        if digital:
            digital_limit = _digital_chunk_limit(self.transport)
            if digital_limit:
                limit = min(limit, digital_limit)
        if chunk_points is not None:
            limit = max(1, min(int(chunk_points), limit))
        y_origin = float(preamble["y_origin"])
        y_reference = float(preamble["y_reference"])
        y_increment = float(preamble["y_increment"])
        single_chunk = last_point <= limit
        if single_chunk:
            self.transport.send_many(
                [":WAVeform:STARt 1", f":WAVeform:STOP {last_point}"]
            )
        for frame in range(first, last + 1):
            if cancel is not None and cancel():
                raise ScopeError("下载已取消")
            self.transport.write(f":FUNCtion:WREPlay:FCURrent {frame}")
            time.sleep(max(0.0, float(sleep_s)))
            pieces: list[np.ndarray] = []
            index = 1
            while index <= last_point:
                if cancel is not None and cancel():
                    raise ScopeError("下载已取消")
                stop = min(index + limit - 1, last_point)
                if not single_chunk:
                    self.transport.send_many(
                        [f":WAVeform:STARt {index}", f":WAVeform:STOP {stop}"]
                    )
                last_error: Exception | None = None
                piece = None
                for attempt in range(3):
                    try:
                        piece = _read_chunk_binary(
                            self.transport,
                            "BYTE",
                            stop - index + 1,
                            timeout=max(30.0, self.transport.timeout),
                        )
                        last_error = None
                        break
                    except (
                        ScpiProtocolError,
                        ScopeTimeoutError,
                        ScopeConnectionError,
                    ) as exc:
                        last_error = exc
                        recover = getattr(self.transport, "recover", None)
                        if recover is not None:
                            try:
                                recover()
                            except ScopeConnectionError as recover_exc:
                                last_error = ScopeConnectionError(
                                    f"{exc}；USBTMC 自动恢复失败: {recover_exc}"
                                )
                                break
                        time.sleep(0.1 * (attempt + 1))
                if piece is None:
                    raise ScpiProtocolError(
                        f"读取录制帧 {frame} 点 {index}..{stop} 失败：{last_error}"
                    ) from last_error
                pieces.append(piece)
                index = stop + 1
            codes = (
                np.concatenate(pieces)
                if pieces
                else np.asarray([], dtype=np.uint8)
            )
            if digital:
                values = codes
            else:
                values = (
                    (codes.astype(np.float64) - y_origin - y_reference)
                    * y_increment
                ).astype(np.float32)
            meta = {
                "digital": digital,
                "points": int(codes.size),
                "x_increment": x_increment,
                "sample_rate_hz": sample_rate,
                "preamble": preamble,
            }
            if progress is not None:
                progress(frame, last)
            yield frame, values, meta

    # -- decoder event table -----------------------------------------------

    def event_table_status(self, decoder: int = 1) -> dict:
        return _decoder_domain.event_table_status(self, decoder)

    def configure_event_table(
        self,
        decoder: int = 1,
        *,
        display: bool | None = None,
        format: str | None = None,
        view: str | None = None,
        column: str | None = None,
        row: int | None = None,
        sort: str | None = None,
    ) -> dict:
        return _decoder_domain.configure_event_table(
            self,
            decoder,
            display=display,
            format=format,
            view=view,
            column=column,
            row=row,
            sort=sort,
        )

    def event_table_data(self, decoder: int = 1) -> dict:
        return _decoder_domain.event_table_data(self, decoder)

    # -- logic analyzer (LA / digital channels) ----------------------------

    def _digital_display(self, number: int) -> bool | None:
        return self._safe_bool(f":LA:DIGital{number}:DISPlay?")

    def la_status(self) -> dict:
        return _la_domain.la_status(self)

    def configure_la(
        self,
        *,
        state: bool | None = None,
        size: str | None = None,
        autosort: bool | None = None,
        active: str | None = None,
        pod1_threshold_v: float | None = None,
        pod2_threshold_v: float | None = None,
        tcal_s: float | None = None,
    ) -> dict:
        return _la_domain.configure_la(
            self,
            state=state,
            size=size,
            autosort=autosort,
            active=active,
            pod1_threshold_v=pod1_threshold_v,
            pod2_threshold_v=pod2_threshold_v,
            tcal_s=tcal_s,
        )

    def configure_digital_channel(
        self,
        channel: int | str,
        *,
        display: bool | None = None,
        label: str | None = None,
        position: int | None = None,
    ) -> dict:
        return _la_domain.configure_digital_channel(
            self,
            channel,
            display=display,
            label=label,
            position=position,
        )

    def digital_capture(
        self,
        source: int | str = 0,
        *,
        start: int | None = None,
        stop: int | None = None,
        max_points: int | None = None,
        force_stop: bool = True,
        chunk_points: int | None = None,
        retries: int = 2,
        log=None,
    ) -> DigitalWaveform:
        number = normalize_digital_source(source)
        if not self._safe_bool(":LA:STATe?"):
            raise ScopeError("LA 未开启：请先 scope_la_config(state=true)")
        if not self._digital_display(number):
            raise ScopeError(
                f"D{number} 未显示：请先 scope_digital_channel_config("
                f"channels=[{number}], display=true)，"
                "并注意 D0-D7 开启会自动关闭 CH4、D8-D15 会自动关闭 CH3"
            )
        rate = self._safe_float(":ACQuire:SRATe?")
        return read_digital_waveform(
            self.transport,
            number,
            start=start,
            stop=stop,
            max_points=max_points,
            force_stop=force_stop,
            chunk_points=chunk_points,
            retries=retries,
            sample_rate_hz=rate,
            log=log,
            idn=self._idn,
        )

    # -- setup save / recall ----------------------------------------------

    def setup_stream(self) -> bytes:
        """Return the binary setup stream from :SYSTem:SETup?."""
        return self.transport.query_binary(
            ":SYSTem:SETup?", timeout=30.0, max_length=16_384
        )

    def restore_setup(self, payload: bytes, *, include_header: bool = False) -> None:
        """Restore a stream previously returned by :meth:`setup_stream`."""
        self.transport.write_block(":SYSTem:SETup", payload, include_header=include_header)

    # -- waveform capture --------------------------------------------------

    def capture(
        self,
        channel: int | str = 1,
        *,
        mode: str = "RAW",
        data_format: str = "BYTE",
        start: int | None = None,
        stop: int | None = None,
        max_points: int | None = None,
        force_stop: bool = True,
        chunk_points: int | None = None,
        retries: int = 2,
        log=None,
    ) -> Waveform:
        return read_waveform(
            self.transport,
            channel,
            mode=mode,
            data_format=data_format,
            start=start,
            stop=stop,
            max_points=max_points,
            force_stop=force_stop,
            chunk_points=chunk_points,
            retries=retries,
            log=log,
            idn=self._idn,
        )


__all__ = list(_tables_all)
__all__.append("DS1104Z")
