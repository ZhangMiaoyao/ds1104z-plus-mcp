from __future__ import annotations

import pytest
from mock_scope import MockScope

from ds1104z_mcp.errors import ScopeConnectionError, ScopeTimeoutError
from ds1104z_mcp.scpi import ScpiTransport


def test_text_query_and_write(transport):
    assert "DS1104Z" in transport.query("*IDN?")
    transport.write(":RUN")
    assert transport.query(":TRIG:STAT?").strip() == "RUN"
    transport.write(":STOP")
    assert transport.query(":TRIG:STAT?").strip() == "STOP"


def test_binary_block(transport):
    payload = transport.query_binary(":DISP:DATA? ON,OFF,PNG")
    assert payload.startswith(b"\x89PNG")
    assert len(payload) > 0


def test_fragmented_responses():
    with MockScope(port=15557, points=1000, fragment_size=3):
        transport = ScpiTransport("127.0.0.1", 15557, timeout=5.0)
        try:
            assert "DS1104Z" in transport.query("*IDN?")
            payload = transport.query_binary(":DISP:DATA? ON,OFF,PNG")
            assert payload.startswith(b"\x89PNG")
        finally:
            transport.close()


def test_connection_refused():
    with pytest.raises(ScopeConnectionError):
        ScpiTransport("127.0.0.1", 15999, timeout=0.3)


def test_query_timeout_closes_transport():
    with MockScope(port=15558, points=1000, response_delay=0.5):
        transport = ScpiTransport("127.0.0.1", 15558, timeout=0.15)
        try:
            with pytest.raises(ScopeTimeoutError):
                transport.query("*IDN?")
            assert transport.is_open is False
            with pytest.raises(ScopeConnectionError):
                transport.query("*IDN?")
        finally:
            transport.close()


def test_error_queue_empty(transport):
    assert transport.drain_errors() == []


def test_strict_mock_rejects_unknown_query_and_write(mock_scope):
    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        with pytest.raises(ScopeConnectionError):
            transport.query(":NOT:A:REAL:QUERY?")
    finally:
        transport.close()
    assert any(":NOT:A:REAL:QUERY?" in cmd for cmd in mock_scope.unknown_commands)

    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        transport.write(":NOT:A:REAL:COMMAND 1")
        with pytest.raises(ScopeConnectionError):
            transport.query("*IDN?")
    finally:
        transport.close()
    assert any(":NOT:A:REAL:COMMAND" in cmd for cmd in mock_scope.unknown_commands)

    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        with pytest.raises(ScopeConnectionError):
            transport.query(":CHAN1:BOGUS?")
    finally:
        transport.close()
    assert any(":CHAN1:BOGUS?" in cmd for cmd in mock_scope.unknown_commands)


def test_strict_mock_rejects_unknown_register_suffix(mock_scope):
    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        with pytest.raises(ScopeConnectionError):
            transport.query(":MASK:BOGUS?")
    finally:
        transport.close()
    assert any(":MASK:BOGUS?" in cmd for cmd in mock_scope.unknown_commands)

    transport = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        with pytest.raises(ScopeConnectionError):
            transport.query(":TRIGger:RUNT:BOGUS?")
    finally:
        transport.close()
    assert any(":TRIGger:RUNT:BOGUS?" in cmd for cmd in mock_scope.unknown_commands)


def test_capture_command_transcript(scope, mock_scope):
    scope.capture(1, mode="RAW", data_format="BYTE", max_points=1000, force_stop=False)
    commands = mock_scope.commands
    assert any(cmd.startswith(":WAVeform:SOURce CHANnel1") for cmd in commands)
    assert any(cmd.startswith(":WAVeform:MODE RAW") for cmd in commands)
    assert any(cmd.startswith(":WAVeform:FORMat BYTE") for cmd in commands)
    assert any(cmd.startswith(":WAVeform:STARt") for cmd in commands)
    assert any(cmd.startswith(":WAVeform:STOP") for cmd in commands)
    assert any(cmd.startswith(":WAV:DATA?") for cmd in commands)
