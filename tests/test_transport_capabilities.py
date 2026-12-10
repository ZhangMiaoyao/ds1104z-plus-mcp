from __future__ import annotations

import pytest

from ds1104z_mcp.errors import ScopeError
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.scpi import ScpiTransport
from ds1104z_mcp.transport_caps import TransportCapabilities, capabilities_of
from ds1104z_mcp.usbtmc_transport import UsbTmcTransport
from ds1104z_mcp.vxi11_transport import Vxi11Transport
from ds1104z_mcp.waveform import _digital_chunk_limit, _effective_chunk_limit


def _socket_transport() -> ScpiTransport:
    return object.__new__(ScpiTransport)


def _vxi_transport() -> Vxi11Transport:
    return object.__new__(Vxi11Transport)


def _usb_transport() -> UsbTmcTransport:
    return object.__new__(UsbTmcTransport)


def test_three_transports_expose_explicit_capabilities():
    socket = _socket_transport()
    vxi = _vxi_transport()
    usb = _usb_transport()

    assert socket.capabilities.name == "socket"
    assert socket.capabilities.waveform_chunk_limit == {}
    assert socket.capabilities.supports_screenshot is True
    assert socket.capabilities.supports_error_queue is True

    assert vxi.capabilities.name == "vxi11"
    assert vxi.capabilities.waveform_chunk_limit == {"BYTE": 1_000_000}
    assert vxi.capabilities.supports_error_queue is True

    assert usb.capabilities.name == "usbtmc"
    assert usb.capabilities.waveform_chunk_limit == {
        "BYTE": 489,
        "WORD": 244,
        "ASC": 32,
    }
    assert usb.capabilities.digital_chunk_limit == 489
    assert usb.capabilities.supports_screenshot is False
    assert usb.capabilities.supports_error_queue is False
    assert usb.capabilities.supports_recover is True


def test_vxi_instance_chunk_override_is_reflected(monkeypatch):
    first = _vxi_transport()
    second = _vxi_transport()
    first.waveform_chunk_limit = {"BYTE": 123}

    assert first.capabilities.waveform_chunk_limit == {"BYTE": 123}
    assert _effective_chunk_limit(first, "BYTE", 1e9) == 123
    assert second.capabilities.waveform_chunk_limit == {"BYTE": 1_000_000}
    assert Vxi11Transport.waveform_chunk_limit == {"BYTE": 1_000_000}


def test_capability_mapping_is_immutable():
    caps = TransportCapabilities(
        name="test", waveform_chunk_limit={"BYTE": 123}
    )
    with pytest.raises(TypeError):
        caps.waveform_chunk_limit["BYTE"] = 456  # type: ignore[index]
    assert caps.as_dict()["waveform_chunk_limit"] == {"BYTE": 123}


def test_effective_chunk_limits_for_all_formats():
    socket = _socket_transport()
    vxi = _vxi_transport()
    usb = _usb_transport()

    assert _effective_chunk_limit(socket, "BYTE", 1e9) == 250_000
    assert _effective_chunk_limit(socket, "WORD", 1e9) == 125_000
    assert _effective_chunk_limit(socket, "ASC", 1e9) == 15_625

    assert _effective_chunk_limit(vxi, "BYTE", 1e9) == 1_000_000
    assert _effective_chunk_limit(vxi, "BYTE", 5e8) == 500_000
    assert _effective_chunk_limit(vxi, "WORD", 1e9) == 125_000
    assert _effective_chunk_limit(vxi, "ASC", 1e9) == 15_625

    assert _effective_chunk_limit(usb, "BYTE", 1e9) == 489
    assert _effective_chunk_limit(usb, "WORD", 1e9) == 244
    assert _effective_chunk_limit(usb, "ASC", 1e9) == 32


def test_digital_chunk_limit_contract():
    assert _digital_chunk_limit(_socket_transport()) is None
    assert _digital_chunk_limit(_vxi_transport()) is None
    assert _digital_chunk_limit(_usb_transport()) == 489


def test_usb_capabilities_reflect_instance_bench_override_only():
    first = _usb_transport()
    second = _usb_transport()
    first.digital_chunk_limit = 123
    first.binary_read_mode = "library"

    assert first.capabilities.digital_chunk_limit == 123
    assert second.capabilities.digital_chunk_limit == 489
    assert UsbTmcTransport.digital_chunk_limit == 489
    assert second.binary_read_mode == "custom"
    assert UsbTmcTransport.binary_read_mode == "custom"


def test_usb_rejects_screenshot_and_error_queue_before_io():
    transport = _usb_transport()
    scope = object.__new__(DS1104Z)
    scope.transport = transport

    assert capabilities_of(transport).supports_screenshot is False
    with pytest.raises(ScopeError, match="不支持"):
        scope.screenshot()
    with pytest.raises(ScopeError, match="不支持"):
        scope.error_queue()
