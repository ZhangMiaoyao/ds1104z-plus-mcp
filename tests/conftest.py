from __future__ import annotations

from pathlib import Path

import pytest
from mock_scope import MockScope

from ds1104z_mcp.config import Settings
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.scpi import ScpiTransport
from ds1104z_mcp.storage import CaptureStore
from ds1104z_mcp.waveform import Waveform

MOCK_PORT = 15555


@pytest.fixture
def mock_scope():
    scope = MockScope(port=MOCK_PORT, points=300_000).start()
    try:
        yield scope
    finally:
        scope.stop()


@pytest.fixture
def transport(mock_scope):
    link = ScpiTransport("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        yield link
    finally:
        link.close()


@pytest.fixture
def scope(mock_scope):
    instrument = DS1104Z.connect("127.0.0.1", mock_scope.port, timeout=5.0)
    try:
        yield instrument
    finally:
        instrument.close()


@pytest.fixture
def store(tmp_path: Path):
    return CaptureStore(tmp_path / "captures")


@pytest.fixture(autouse=True)
def _socket_transport_for_mock(monkeypatch):
    # The mock speaks the raw 5555 protocol, not VXI-11.
    monkeypatch.setenv("SCOPE_TRANSPORT", "socket")


@pytest.fixture
def settings(tmp_path: Path):
    return Settings(
        host="127.0.0.1",
        port=MOCK_PORT,
        timeout=5.0,
        transport="socket",
        capture_dir=tmp_path / "captures",
        log_dir=tmp_path / "logs",
        log_level="INFO",
        auto_connect=True,
    )


def make_waveform(
    volts,
    *,
    sample_rate_hz: float = 1_000_000.0,
    channel: int = 1,
    x_origin: float = 0.0,
    y_increment: float = 0.01,
    y_origin: float = 0.0,
    y_reference: float = 0.0,
    codes=None,
) -> Waveform:
    import numpy as np

    values = np.asarray(volts, dtype=np.float64)
    preamble = {
        "format_code": 0,
        "type_code": 2,
        "points": int(values.size),
        "count": 1,
        "x_increment": 1.0 / sample_rate_hz,
        "x_origin": x_origin,
        "x_reference": 0.0,
        "y_increment": y_increment,
        "y_origin": y_origin,
        "y_reference": y_reference,
        "raw": "",
    }
    return Waveform(
        channel=channel,
        mode="RAW",
        data_format="BYTE",
        start_point=1,
        stop_point=int(values.size),
        preamble=preamble,
        volts=values,
        codes=codes,
    )


@pytest.fixture
def sine_waveform():
    import numpy as np

    count = 20_000
    sample_rate = 1_000_000.0
    index = np.arange(count)
    volts = np.sin(2 * np.pi * 1_000.0 * index / sample_rate)
    return make_waveform(volts, sample_rate_hz=sample_rate)


@pytest.fixture
def square_waveform():
    import numpy as np

    count = 20_000
    sample_rate = 1_000_000.0
    index = np.arange(count)
    volts = np.where((index % 1000) < 500, 1.0, -1.0)
    return make_waveform(volts, sample_rate_hz=sample_rate)
