"""Raw TCP SCPI transport for the Rigol DS1000Z family.

The DS1104Z-Plus listens on TCP port 5555 and speaks SCPI with LF-terminated
text responses and IEEE-488.2 definite-length binary blocks for waveform,
screenshot, and setup transfers.  No VISA runtime is required.
"""

from __future__ import annotations

import socket
import struct
import threading
from collections.abc import Sequence
from typing import ClassVar, Protocol, Self

from .errors import (
    ScopeConnectionError,
    ScopeTimeoutError,
    ScpiProtocolError,
)
from .transport_caps import TransportCapabilities

DEFAULT_PORT = 5555
_READ_CHUNK = 65536


class ScpiTransportProtocol(Protocol):
    """Interface shared by the raw-socket and VXI-11 transports."""

    host: str
    timeout: float

    @property
    def capabilities(self) -> TransportCapabilities: ...

    @property
    def is_open(self) -> bool: ...

    def write(self, command: str) -> None: ...

    def query(self, command: str, timeout: float | None = None) -> str: ...

    def query_binary(
        self,
        command: str,
        timeout: float | None = None,
        max_length: int | None = None,
    ) -> bytes: ...

    def send_many(self, commands: Sequence[str]) -> None: ...

    def write_block(
        self,
        command: str,
        payload: bytes,
        *,
        include_header: bool = False,
    ) -> None: ...

    def close(self) -> None: ...

    def query_error(self) -> tuple[int, str]: ...

    def drain_errors(self, max_errors: int = 20) -> list[dict[str, object]]: ...


class ScpiTransport:
    """A thread-safe text + binary SCPI channel."""

    CAPABILITIES: ClassVar[TransportCapabilities] = TransportCapabilities(
        name="socket",
        notes=("Rigol raw TCP socket on port 5555",),
    )

    def __init__(self, host: str, port: int = DEFAULT_PORT, timeout: float = 10.0):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self._lock = threading.RLock()
        self._buf = bytearray()
        self._closed = False
        try:
            self._sock = socket.create_connection((host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise ScopeConnectionError(
                f"无法连接 {host}:{port} ({exc})。请确认示波器已开机、"
                "Utility → IO Setting 中 LAN 已启用，且电脑与示波器同网段。"
            ) from exc
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock.settimeout(self.timeout)

    # -- lifecycle ---------------------------------------------------------

    @property
    def capabilities(self) -> TransportCapabilities:
        return self.CAPABILITIES

    @property
    def is_open(self) -> bool:
        return not self._closed

    def _abort(self) -> None:
        """Force a TCP RST so the instrument releases its SCPI session.

        A graceful FIN can leave the DS1000Z raw-socket server half-open and
        unwilling to serve new connections, especially after a timeout.  A
        zero-linger close sends RST instead.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._sock.setsockopt(
                    socket.SOL_SOCKET,
                    socket.SO_LINGER,
                    struct.pack("ii", 1, 0),
                )
            except OSError:
                pass
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass

    def close(self) -> None:
        self._abort()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- low level ---------------------------------------------------------

    def _require_open(self) -> None:
        if self._closed:
            raise ScopeConnectionError("SCPI 连接已关闭")

    def _set_timeout(self, timeout: float | None) -> None:
        self._sock.settimeout(self.timeout if timeout is None else float(timeout))

    def _recv(self) -> None:
        try:
            chunk = self._sock.recv(_READ_CHUNK)
        except TimeoutError as exc:
            raise ScopeTimeoutError("等待示波器响应超时") from exc
        except OSError as exc:
            raise ScopeConnectionError(f"读取 SCPI 响应失败: {exc}") from exc
        if not chunk:
            raise ScopeConnectionError("示波器关闭了 TCP 连接")
        self._buf += chunk

    def _read_exact(self, count: int) -> bytes:
        while len(self._buf) < count:
            self._recv()
        data = bytes(self._buf[:count])
        del self._buf[:count]
        return data

    def _read_line(self) -> bytes:
        # Skip stray empty lines left by an earlier binary terminator.
        while True:
            pos = self._buf.find(b"\n")
            if pos >= 0:
                line = bytes(self._buf[:pos]).rstrip(b"\r")
                del self._buf[: pos + 1]
                if line:
                    return line
                continue
            self._recv()

    def _discard_terminator(self) -> None:
        """Consume the optional LF / CRLF after an IEEE-488.2 block."""
        if self._buf:
            if self._buf.startswith(b"\r\n"):
                del self._buf[:2]
            elif self._buf.startswith(b"\n"):
                del self._buf[:1]
            return
        old_timeout = self._sock.gettimeout()
        try:
            self._sock.settimeout(0.05)
            byte = self._sock.recv(1)
            if byte and byte != b"\n":
                if byte == b"\r":
                    try:
                        nxt = self._sock.recv(1)
                        if nxt != b"\n":
                            self._buf = bytearray(byte + nxt) + self._buf
                    except TimeoutError:
                        self._buf = bytearray(byte) + self._buf
                else:
                    self._buf = bytearray(byte) + self._buf
        except TimeoutError:
            pass
        except OSError as exc:
            raise ScopeConnectionError(f"读取二进制块终止符失败: {exc}") from exc
        finally:
            try:
                self._sock.settimeout(old_timeout)
            except OSError:
                pass

    # -- text I/O ----------------------------------------------------------

    def write(self, command: str) -> None:
        """Send a command that produces no response."""
        self._require_open()
        payload = command.strip("\r\n") + "\n"
        with self._lock:
            try:
                self._sock.sendall(payload.encode("ascii", "strict"))
            except OSError as exc:
                self._abort()
                raise ScopeConnectionError(f"发送 SCPI 命令失败: {exc}") from exc

    def query(self, command: str, timeout: float | None = None) -> str:
        """Send a query and return one LF-terminated text response."""
        self._require_open()
        payload = command.strip("\r\n") + "\n"
        with self._lock:
            self._set_timeout(timeout)
            try:
                self._sock.sendall(payload.encode("ascii", "strict"))
                line = self._read_line()
            except ScopeTimeoutError as exc:
                self._abort()
                raise ScopeTimeoutError(f"SCPI 查询超时: {command!r}") from exc
            finally:
                if not self._closed:
                    try:
                        self._set_timeout(self.timeout)
                    except OSError:
                        pass
        return line.decode("ascii", "replace").strip()

    def query_lines(self, command: str, count: int, timeout: float | None = None) -> list[str]:
        """Read ``count`` text lines (rarely needed; used by error/status helpers)."""
        self._require_open()
        payload = command.strip("\r\n") + "\n"
        lines: list[str] = []
        with self._lock:
            self._set_timeout(timeout)
            try:
                self._sock.sendall(payload.encode("ascii", "strict"))
                for _ in range(count):
                    lines.append(self._read_line().decode("ascii", "replace").strip())
            except ScopeTimeoutError as exc:
                self._abort()
                raise ScopeTimeoutError(f"SCPI 查询超时: {command!r}") from exc
            finally:
                if not self._closed:
                    try:
                        self._set_timeout(self.timeout)
                    except OSError:
                        pass
        return lines

    def send_many(self, commands: Sequence[str]) -> None:
        """Send several commands in one TCP write, preserving order."""
        if not commands:
            return
        payload = "".join(command.strip("\r\n") + "\n" for command in commands)
        self._require_open()
        with self._lock:
            try:
                self._sock.sendall(payload.encode("ascii", "strict"))
            except OSError as exc:
                self._abort()
                raise ScopeConnectionError(f"批量发送 SCPI 失败: {exc}") from exc

    # -- binary I/O --------------------------------------------------------

    def query_binary(
        self,
        command: str,
        timeout: float | None = None,
        max_length: int | None = None,
    ) -> bytes:
        """Send a query returning an IEEE-488.2 definite-length block."""
        self._require_open()
        payload = command.strip("\r\n") + "\n"
        with self._lock:
            self._set_timeout(timeout)
            try:
                self._sock.sendall(payload.encode("ascii", "strict"))
                while True:
                    first = self._read_exact(1)
                    if first == b"#":
                        break
                    if first in (b"\r", b"\n"):
                        continue
                    raise ScpiProtocolError(
                        f"二进制响应头无效（首字节 {first!r}）: {command!r}"
                    )
                digits_text = self._read_exact(1)
                try:
                    digits = int(digits_text.decode("ascii"))
                except ValueError as exc:
                    raise ScpiProtocolError(f"无效的 TMC 长度位数: {digits_text!r}") from exc
                if not 1 <= digits <= 9:
                    raise ScpiProtocolError(f"不支持的 TMC 长度位数: {digits}")
                try:
                    length = int(self._read_exact(digits).decode("ascii"))
                except ValueError as exc:
                    raise ScpiProtocolError("无效的 TMC 数据长度") from exc
                if max_length is not None and length > int(max_length):
                    raise ScpiProtocolError(
                        f"TMC 块过大：{length} 字节 > 上限 {max_length}"
                    )
                data = self._read_exact(length)
                self._discard_terminator()
                return data
            except ScopeTimeoutError as exc:
                self._abort()
                raise ScopeTimeoutError(f"二进制查询超时: {command!r}") from exc
            except ScpiProtocolError:
                # A malformed/oversized block can leave unread bytes behind.
                self._abort()
                raise
            finally:
                if not self._closed:
                    try:
                        self._set_timeout(self.timeout)
                    except OSError:
                        pass

    def write_block(
        self,
        command: str,
        payload: bytes,
        *,
        include_header: bool = False,
    ) -> None:
        """Send ``command <block>`` (used by :SYSTem:SETup restore)."""
        self._require_open()
        block = payload
        if not include_header:
            block = f"#9{len(payload):09d}".encode("ascii") + payload
        message = command.strip("\r\n").encode("ascii") + b" " + block + b"\n"
        with self._lock:
            try:
                self._sock.sendall(message)
            except OSError as exc:
                raise ScopeConnectionError(f"发送二进制命令失败: {exc}") from exc

    # -- helpers -----------------------------------------------------------

    def query_error(self) -> tuple[int, str]:
        """Read and delete one entry from the instrument error queue."""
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
