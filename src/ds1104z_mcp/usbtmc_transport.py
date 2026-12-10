"""USBTMC transport for the DS1104Z-Plus (Windows WinUSB + libusb).

The scope's USBTMC implementation needs two workarounds:

* ``usbtmc.Instrument.clear()`` / ``get_capabilities()`` can block forever on
  this firmware, so :class:`_RigolInstrument` makes them no-ops.
* Binary replies carry the usual ``#9xxxxxxxxx`` TMC header; the transport
  strips it and returns the payload only.
"""

from __future__ import annotations

import os
import struct
import threading
import time
from typing import ClassVar, Self

from .errors import (
    ScopeConnectionError,
    ScopeTimeoutError,
    ScpiProtocolError,
)
from .transport_caps import TransportCapabilities

RIGOL_VID = 0x1AB1
RIGOL_PID = 0x04CE


def _prepare_libusb() -> None:
    try:
        import libusb_package

        dll = libusb_package.get_library_path()
        os.add_dll_directory(os.path.dirname(dll))
    except Exception as exc:
        raise ScopeConnectionError(
            "USB 传输需要 python-usbtmc、pyusb 和 libusb-package；"
            f"当前加载 libusb 失败: {exc}"
        ) from exc


def _strip_tmc_header(payload: bytes) -> bytes:
    if not payload.startswith(b"#") or len(payload) < 3:
        return payload
    try:
        digits = int(chr(payload[1]))
        if not 1 <= digits <= 9:
            return payload
        length = int(payload[2 : 2 + digits])
        body = payload[2 + digits : 2 + digits + length]
        return body if body else payload[2 + digits :]
    except (ValueError, IndexError):
        return payload


def _instrument_class():
    """Build the usbtmc.Instrument subclass after libusb is configured."""
    import usbtmc

    class RigolInstrument(usbtmc.Instrument):
        def clear(self) -> None:
            return None

        def get_capabilities(self) -> None:
            return None

    return RigolInstrument


class UsbTmcTransport:
    """Text + binary SCPI over USBTMC, mirroring the socket transports."""

    # This firmware returns at most one 512-byte USBTMC bulk packet per
    # :WAV:DATA? transfer, for analog and digital alike: 12-byte USBTMC
    # header + 10-byte "#9" block header + payload <= 511 bytes.  Real
    # hardware (2026-12-08/09): BYTE 489 points OK and 490 times out; WORD
    # therefore tops out at 244 points.  ASCII values are variable length,
    # so 32 points stays well inside the packet.
    waveform_chunk_limit: ClassVar[dict[str, int]] = {
        "BYTE": 489,
        "WORD": 244,
        "ASC": 32,
    }
    # Digital bitmap reads use the same 512-byte packet budget.
    digital_chunk_limit: ClassVar[int] = 489
    # 00.04.05.SP2 never answers these queries over USBTMC (they time out and
    # can wedge the link / freeze the instrument); use LAN instead.
    supports_screenshot: ClassVar[bool] = False
    supports_error_queue: ClassVar[bool] = False
    # "custom" = our multi-packet reader; "library" = python-usbtmc's
    # rigol_quirk-aware read_raw(), kept for A/B diagnosis.
    binary_read_mode: ClassVar[str] = "custom"
    CAPABILITIES: ClassVar[TransportCapabilities] = TransportCapabilities(
        name="usbtmc",
        waveform_chunk_limit={"BYTE": 489, "WORD": 244, "ASC": 32},
        digital_chunk_limit=489,
        supports_screenshot=False,
        supports_error_queue=False,
        supports_recover=True,
        notes=("Experimental USB TMC; 512-byte bulk packet firmware limit",),
    )

    def __init__(
        self,
        host: str = "usb",
        port: int = 0,
        timeout: float = 10.0,
    ):
        self.host = host or "usb"
        self.port = port
        self.timeout = float(timeout)
        self._lock = threading.RLock()
        self._closed = True
        _prepare_libusb()
        try:
            self._open_instrument()
        except ScopeConnectionError:
            raise
        except Exception as exc:
            raise ScopeConnectionError(
                "无法通过 USBTMC 打开示波器。请确认："
                "① USB 线接在示波器后面板 USB Device 口；"
                "② Utility → IO Setting → USB Device = Computer；"
                "③ Windows 已用 Zadig 给 VID_1AB1&PID_04CE 绑定 WinUSB；"
                f"④ python-usbtmc/libusb 可用。错误: {exc}"
            ) from exc

    def _open_instrument(self) -> None:
        import usb.core  # noqa: F401 - ensures pyusb imports after DLL path

        instrument_cls = _instrument_class()
        inst = instrument_cls(RIGOL_VID, RIGOL_PID)
        inst.timeout = self.timeout
        inst.max_transfer_size = 500_000 + 64
        inst.open()
        inst.timeout = self.timeout
        self._inst = inst
        self._closed = False
        self._tag = 1

    # -- lifecycle ---------------------------------------------------------

    @property
    def capabilities(self) -> TransportCapabilities:
        # Reflect the per-instance diagnostic overrides used by usb-bench.
        return TransportCapabilities(
            name=self.CAPABILITIES.name,
            waveform_chunk_limit=dict(self.waveform_chunk_limit),
            digital_chunk_limit=(
                int(self.digital_chunk_limit)
                if self.digital_chunk_limit is not None
                else None
            ),
            supports_screenshot=bool(self.supports_screenshot),
            supports_error_queue=bool(self.supports_error_queue),
            supports_recover=bool(self.CAPABILITIES.supports_recover),
            notes=self.CAPABILITIES.notes,
        )

    @property
    def is_open(self) -> bool:
        return not self._closed

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._inst.close()
            except Exception:  # noqa: BLE001, S110 - best effort
                pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- helpers -----------------------------------------------------------

    def _require_open(self) -> None:
        if self._closed:
            raise ScopeConnectionError("USBTMC 连接已关闭")

    def _translate(self, exc: Exception, command: str) -> Exception:
        text = str(exc)
        if "timeout" in text.lower() or "timed out" in text.lower():
            return ScopeTimeoutError(f"USBTMC 查询超时: {command!r} ({exc})")
        return ScopeConnectionError(f"USBTMC 通讯失败: {command!r} ({exc})")

    def _abort(self) -> None:
        inst = getattr(self, "_inst", None)
        if inst is not None:
            try:
                inst.close()
            except Exception:  # noqa: BLE001, S110
                pass
        self._closed = True

    def recover(self, attempts: int = 6, delay_s: float = 1.0) -> None:
        """Reopen the USBTMC handle after a timeout, keeping scope state.

        Acquisition memory lives in the oscilloscope, not in the USB session,
        so a chunked RAW read can continue from the failed chunk after the
        handle is reopened.  A plain re-open is tried first; if that fails,
        one USB device reset is attempted as a last software resort.  If both
        fail, physically replug the USB cable.  Do **not** use the PnP
        Disable→Enable path (``usb-recover``): on 00.04.05.SP2 it can freeze
        the instrument's front panel (observed 2026-12-09).
        """
        with self._lock:
            self._abort()
            last_exc: Exception | None = None
            for attempt in range(max(1, int(attempts))):
                try:
                    self._open_instrument()
                    return
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    time.sleep(max(0.0, float(delay_s)) * (attempt + 1))
            try:
                import usb.core

                device = usb.core.find(idVendor=RIGOL_VID, idProduct=RIGOL_PID)
                if device is not None:
                    device.reset()
                    time.sleep(1.0)
                    self._open_instrument()
                    return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
            raise ScopeConnectionError(
                "USBTMC 自动恢复失败，请物理拔插示波器 USB 线"
                "（不要用 usb-recover 的 Disable→Enable，可能死机）。"
                f"最后错误: {last_exc}"
            ) from last_exc

    # -- text I/O ----------------------------------------------------------

    def write(self, command: str) -> None:
        self._require_open()
        with self._lock:
            try:
                self._inst.write(command.strip())
            except Exception as exc:
                self._abort()
                raise self._translate(exc, command) from exc

    def query(self, command: str, timeout: float | None = None) -> str:
        self._require_open()
        with self._lock:
            previous = self._inst.timeout
            self._inst.timeout = self.timeout if timeout is None else float(timeout)
            try:
                return self._inst.ask(command.strip())
            except Exception as exc:
                self._abort()
                raise self._translate(exc, command) from exc
            finally:
                if not self._closed:
                    self._inst.timeout = previous

    def query_binary(
        self,
        command: str,
        timeout: float | None = None,
        max_length: int | None = None,
    ) -> bytes:
        self._require_open()
        with self._lock:
            previous = self._inst.timeout
            self._inst.timeout = self.timeout if timeout is None else float(timeout)
            try:
                self._inst.write(command.strip())
                if getattr(self, "binary_read_mode", "custom") == "library":
                    payload = self._inst.read_raw(
                        -1 if max_length is None else int(max_length)
                    )
                    return _strip_tmc_header(bytes(payload))
                payload = self._bulk_binary_read(
                    request_size=max(256, int(max_length or 200_000)),
                    timeout=timeout,
                )
                if max_length is not None and len(payload) > int(max_length):
                    self._abort()
                    raise ScpiProtocolError(
                        f"USBTMC 响应超过 max_length={max_length}: {command!r}"
                    )
                return payload
            except Exception as exc:
                self._abort()
                raise self._translate(exc, command) from exc
            finally:
                if not self._closed:
                    self._inst.timeout = previous

    def _next_tag(self) -> int:
        self._tag = (self._tag % 255) + 1
        return self._tag

    def _bulk_binary_read(
        self,
        request_size: int = 200_000,
        timeout: float | None = None,
    ) -> bytes:
        """Read a USBTMC bulk-in reply, working around the Rigol quirks.

        The scope accepts a large request but returns at most ~500 kB per
        transfer; the first packet carries the 12-byte USBTMC header, later
        packets are headerless.  The TMC ``#N`` header gives the real length.
        """
        request_size = max(256, int(request_size))
        read_timeout = self.timeout if timeout is None else float(timeout)
        tag = self._next_tag()
        request = struct.pack(
            "<BBBBIBB2x", 2, tag, 255 - tag, 0, request_size, 0, 0
        )
        self._inst.bulk_out_ep.write(
            request, timeout=int(read_timeout * 1000)
        )
        payload = b""
        expected: int | None = None
        for packet_index in range(64):
            response = bytes(
                self._inst.bulk_in_ep.read(
                    request_size + 64, timeout=int(read_timeout * 1000)
                )
            )
            if not response:
                break
            if packet_index == 0:
                if len(response) >= 12:
                    _msgid, _rtag, _inv, _res, _tsize, attr, _term = (
                        struct.unpack("<BBBBIBB2x", response[:12])
                    )
                    payload += response[12:]
                    eom = bool(attr & 1)
                else:
                    payload += response
                    eom = True
            else:
                payload += response
                eom = False
            if expected is None and payload.startswith(b"#") and len(payload) >= 3:
                try:
                    digits = int(chr(payload[1]))
                    if 1 <= digits <= 9:
                        expected = 2 + digits + int(payload[2 : 2 + digits])
                except (ValueError, IndexError):
                    expected = None
            if expected is not None and len(payload) >= expected:
                payload = payload[:expected]
                break
            if eom and expected is None:
                break
        return _strip_tmc_header(payload)

    def query_lines(
        self, command: str, count: int, timeout: float | None = None
    ) -> list[str]:
        return [self.query(command, timeout=timeout) for _ in range(count)]

    def send_many(self, commands: list[str]) -> None:
        if not commands:
            return
        self._require_open()
        with self._lock:
            try:
                for command in commands:
                    self._inst.write(command.strip())
            except Exception as exc:
                self._abort()
                raise self._translate(exc, "; ".join(commands)) from exc

    def write_block(
        self,
        command: str,
        payload: bytes,
        *,
        include_header: bool = False,
    ) -> None:
        block = payload
        if not include_header:
            block = f"#9{len(payload):09d}".encode("ascii") + payload
        self._require_open()
        with self._lock:
            try:
                self._inst.write_raw(command.strip().encode("ascii") + b" " + block)
            except Exception as exc:
                self._abort()
                raise self._translate(exc, command) from exc

    # -- error queue -------------------------------------------------------

    def query_error(self) -> tuple[int, str]:
        text = self.query(":SYSTem:ERRor?")
        parts = text.split(",", 1)
        try:
            code = int(parts[0].strip())
        except ValueError as exc:
            raise ScpiProtocolError(f"无法解析错误队列: {text!r}") from exc
        message = parts[1].strip().strip('"') if len(parts) > 1 else ""
        return code, message

    def drain_errors(self, max_errors: int = 20) -> list[dict[str, object]]:
        errors: list[dict[str, object]] = []
        for _ in range(max(1, int(max_errors))):
            code, message = self.query_error()
            errors.append({"code": code, "message": message})
            if code == 0:
                break
            time.sleep(0.01)
        return errors
