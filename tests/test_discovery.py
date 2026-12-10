from __future__ import annotations

import socket

from ds1104z_mcp import discovery


def test_probe_host_reports_vxi11_only(monkeypatch):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    vxi11_port = listener.getsockname()[1]
    monkeypatch.setattr(discovery, "VXI11_PORT", vxi11_port)
    try:
        result = discovery.probe_host(
            "127.0.0.1",
            port=1,
            timeout=0.05,
            idn_timeout=0.05,
            probe_vxi11=True,
        )
        assert result is not None
        assert result["transport"] == "vxi11"
        assert result["vxi11"] is True
        assert result["vxi11_port"] == vxi11_port
        assert result["idn"] is None
    finally:
        listener.close()


def test_probe_host_can_skip_vxi11(monkeypatch):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    vxi11_port = listener.getsockname()[1]
    monkeypatch.setattr(discovery, "VXI11_PORT", vxi11_port)
    try:
        assert (
            discovery.probe_host(
                "127.0.0.1",
                port=1,
                timeout=0.05,
                idn_timeout=0.05,
                probe_vxi11=False,
            )
            is None
        )
    finally:
        listener.close()
