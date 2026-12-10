"""VXI-11 SCPI transport (Ethernet, portmapper + RPC).

The DS1000Z raw-socket server on port 5555 has been observed to stop serving
new connections after a client timeout / settings conflict, while VXI-11
(``TCPIP::<ip>::INSTR``) stays responsive.  VXI-11 is also what Rigol's own
Ultra Sigma uses, so it is the default transport for this project.

The class mirrors the small interface of :class:`ds1104z_mcp.scpi.ScpiTransport`
so the waveform reader and instrument API are transport-agnostic.
"""

from __future__ import annotations

import threading
from typing import ClassVar, Self

from vxi11.vxi11 import Instrument as Vxi11Instrument
from vxi11.vxi11 import Vxi11Exception

from .errors import (
    ScopeConnectionError,
    ScopeTimeoutError,
    ScpiProtocolError,
)
from .transport_caps import TransportCapabilities

DEFAULT_PORT = 5555
_IO_TIMEOUT = 15


class Vxi11Transport:
    """A thread-safe text + binary SCPI channel over VXI-11."""

    # The scope advertises a 1500-byte VXI-11 receive size but accepts 1 MB
    # RPC reads; a 1M-point BYTE waveform block was verified on hardware.
    waveform_chunk_limit: ClassVar[dict[str, int]] = {"BYTE": 1_000_000}
    CAPABILITIES: ClassVar[TransportCapabilities] = TransportCapabilities(
        name="vxi11",
        waveform_chunk_limit={"BYTE": 1_000_000},
        notes=("VXI-11 TCPIP::<ip>::INSTR; default transport",),
    )

    def __init__(self, host: str, port: int = DEFAULT_PORT, timeout: float = 10.0):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self._lock = threading.RLock()
        self._closed = False
        try:
            self._instr = Vxi11Instrument(host)
            self._instr.timeout = self.timeout
            self._instr.open()
            # Work around the DS1000Z's tiny advertised receive size.
            self._instr.max_recv_size = 2 * 1024 * 1024
        except Exception as exc:
            raise ScopeConnectionError(
                f"无法通过 VXI-11 连接 {host} ({exc})。请确认示波器 LAN 已启用、"
                "端口 111/端口映射可用，且电脑与示波器同网段。"
            ) from exc

    # -- lifecycle ---------------------------------------------------------

    @property
    def capabilities(self) -> TransportCapabilities:
        # Reflect a per-instance diagnostic override while keeping the
        # verified class-level facts as the default.
        return TransportCapabilities(
            name=self.CAPABILITIES.name,
            waveform_chunk_limit=dict(self.waveform_chunk_limit),
            digital_chunk_limit=self.CAPABILITIES.digital_chunk_limit,
            supports_screenshot=self.CAPABILITIES.supports_screenshot,
            supports_error_queue=self.CAPABILITIES.supports_error_queue,
            supports_recover=self.CAPABILITIES.supports_recover,
            notes=self.CAPABILITIES.notes,
        )

    @property
    def is_open(self) -> bool:
        return not self._closed

    def _abort_link(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._instr.abort()
            except Exception:  # noqa: BLE001, S110 - best-effort abort
                pass
            try:
                self._instr.close()
            except Exception:  # noqa: BLE001, S110 - best-effort close
                pass

    def close(self) -> None:
        self._abort_link()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- low level ---------------------------------------------------------

    def _require_open(self) -> None:
        if self._closed:
            raise ScopeConnectionError("VXI-11 连接已关闭")

    def _set_timeout(self, timeout: float | None) -> None:
        self._instr.timeout = self.timeout if timeout is None else float(timeout)

    @staticmethod
    def _translate(exc: Exception, command: str) -> Exception:
        note = f"{command!r}"
        if isinstance(exc, Vxi11Exception):
            if exc.err == _IO_TIMEOUT:
                return ScopeTimeoutError(f"VXI-11 查询超时: {note}")
            if exc.err == 23:  # abort
                return ScopeConnectionError(f"VXI-11 会话被中止: {note}")
            return ScopeConnectionError(f"VXI-11 通讯失败 ({exc}): {note}")
        # python-vxi11 can leak socket/EOF errors instead of Vxi11Exception.
        return ScopeConnectionError(f"VXI-11 底层通讯失败: {note} ({exc})")

    # -- text I/O ----------------------------------------------------------

    def write(self, command: str) -> None:
        self._require_open()
        with self._lock:
            try:
                self._instr.write(command.strip())
            except (Vxi11Exception, OSError, EOFError) as exc:
                self._abort_link()
                raise self._translate(exc, command) from exc

    def query(self, command: str, timeout: float | None = None) -> str:
        self._require_open()
        with self._lock:
            self._set_timeout(timeout)
            try:
                return self._instr.ask(command.strip())
            except (Vxi11Exception, OSError, EOFError) as exc:
                self._abort_link()
                raise self._translate(exc, command) from exc
            finally:
                if not self._closed:
                    self._set_timeout(self.timeout)

    def query_lines(self, command: str, count: int, timeout: float | None = None) -> list[str]:
        # VXI-11 ask() reads one message; error-queue helpers only need one line.
        return [self.query(command, timeout=timeout) for _ in range(count)]

    def send_many(self, commands: list[str]) -> None:
        if not commands:
            return
        self._require_open()
        with self._lock:
            try:
                for command in commands:
                    self._instr.write(command.strip())
            except (Vxi11Exception, OSError, EOFError) as exc:
                self._abort_link()
                raise self._translate(exc, "; ".join(commands)) from exc

    # -- binary I/O --------------------------------------------------------

    def query_binary(
        self,
        command: str,
        timeout: float | None = None,
        max_length: int | None = None,
    ) -> bytes:
        self._require_open()
        with self._lock:
            self._set_timeout(timeout)
            try:
                self._instr.write(command.strip())
                read_limit = -1 if max_length is None else int(max_length) + 64
                raw = self._instr.read_raw(read_limit)
                if max_length is not None and len(raw) >= read_limit:
                    self._abort_link()
                    raise ScpiProtocolError(
                        f"VXI-11 响应超过 max_length={max_length}: {command!r}"
                    )
            except (Vxi11Exception, OSError, EOFError) as exc:
                self._abort_link()
                raise self._translate(exc, command) from exc
            finally:
                if not self._closed:
                    self._set_timeout(self.timeout)
        if not raw.startswith(b"#"):
            self._abort_link()
            raise ScpiProtocolError(
                f"VXI-11 二进制响应头无效: {raw[:16]!r} ({command!r})"
            )
        try:
            digits = int(raw[1:2])
            length = int(raw[2 : 2 + digits])
        except (ValueError, IndexError) as exc:
            self._abort_link()
            raise ScpiProtocolError(f"无效的 TMC 头: {raw[:16]!r}") from exc
        if max_length is not None and length > int(max_length):
            self._abort_link()
            raise ScpiProtocolError(
                f"TMC 块过大：{length} 字节 > 上限 {max_length}"
            )
        payload = raw[2 + digits : 2 + digits + length]
        if len(payload) != length:
            self._abort_link()
            raise ScpiProtocolError(
                f"TMC 块截断：期望 {length} 字节，实际 {len(payload)} 字节"
            )
        return payload

    def write_block(
        self,
        command: str,
        payload: bytes,
        *,
        include_header: bool = False,
    ) -> None:
        self._require_open()
        block = payload
        if not include_header:
            block = f"#9{len(payload):09d}".encode("ascii") + payload
        # VXI-11 device_write already marks message end; no trailing LF.
        message = command.strip().encode("ascii") + b" " + block
        with self._lock:
            try:
                self._instr.write_raw(message)
            except (Vxi11Exception, OSError, EOFError) as exc:
                self._abort_link()
                raise self._translate(exc, command) from exc

    # -- helpers -----------------------------------------------------------

    def query_error(self) -> tuple[int, str]:
        response = self.query(":SYSTem:ERRor?")
        code_text, _, message = response.partition(",")
        try:
            code = int(code_text.strip())
        except ValueError:
            code = 0
        return code, message.strip().strip('"')

    def drain_errors(self, max_errors: int = 20) -> list[dict[str, object]]:
        errors: list[dict[str, object]] = []
        for _ in range(max_errors):
            code, message = self.query_error()
            if code == 0 and message.lower() == "no error":
                break
            errors.append({"code": code, "message": message})
        return errors
