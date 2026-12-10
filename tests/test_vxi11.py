from __future__ import annotations

import threading

import pytest
from vxi11.vxi11 import Vxi11Exception

from ds1104z_mcp.errors import (
    ScopeConnectionError,
    ScopeTimeoutError,
    ScpiProtocolError,
)
from ds1104z_mcp.vxi11_transport import Vxi11Transport


class _FakeInstrument:
    def __init__(self, raw: bytes, error: Exception | None = None):
        self.raw = raw
        self.written: list[str] = []
        self.error = error

    def write(self, command: str) -> None:
        if self.error is not None:
            raise self.error
        self.written.append(command)

    def ask(self, command: str) -> str:
        if self.error is not None:
            raise self.error
        return ""

    def read_raw(self, num: int = -1) -> bytes:
        return self.raw if num <= 0 else self.raw[:num]

    def abort(self) -> None:
        pass

    def close(self) -> None:
        pass


def _transport(raw: bytes) -> tuple[Vxi11Transport, _FakeInstrument]:
    fake = _FakeInstrument(raw)
    transport = Vxi11Transport.__new__(Vxi11Transport)
    transport.host = "fake"
    transport.port = 5555
    transport.timeout = 5.0
    transport._lock = threading.RLock()
    transport._closed = False
    transport._instr = fake
    return transport, fake


def test_vxi11_binary_block_parse():
    transport, fake = _transport(b"#9000000004abcd\n")
    assert transport.query_binary(":WAVeform:DATA?") == b"abcd"
    assert fake.written == [":WAVeform:DATA?"]


def test_vxi11_binary_block_truncated():
    transport, _ = _transport(b"#9000000010abcd")
    with pytest.raises(ScpiProtocolError):
        transport.query_binary(":WAVeform:DATA?")


def test_vxi11_bad_header():
    transport, _ = _transport(b"not-a-block")
    with pytest.raises(ScpiProtocolError):
        transport.query_binary(":WAVeform:DATA?")


def test_vxi11_query_oserror_closes_link():
    fake = _FakeInstrument(b"", error=OSError("connection reset"))
    transport = Vxi11Transport.__new__(Vxi11Transport)
    transport.host = "fake"
    transport.port = 5555
    transport.timeout = 5.0
    transport._lock = threading.RLock()
    transport._closed = False
    transport._instr = fake
    with pytest.raises(ScopeConnectionError):
        transport.query("*IDN?")
    assert transport.is_open is False


def test_vxi11_query_timeout_closes_link():
    fake = _FakeInstrument(b"", error=Vxi11Exception(15, "io timeout"))
    transport = Vxi11Transport.__new__(Vxi11Transport)
    transport.host = "fake"
    transport.port = 5555
    transport.timeout = 5.0
    transport._lock = threading.RLock()
    transport._closed = False
    transport._instr = fake
    with pytest.raises(ScopeTimeoutError):
        transport.query("*IDN?")
    assert transport.is_open is False
