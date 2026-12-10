from __future__ import annotations

import subprocess

import pytest

from ds1104z_mcp import usb_link
from ds1104z_mcp.errors import ScopeError


def test_usb_link_builds_enable_disable_commands(monkeypatch):
    scripts: list[str] = []

    def fake_powershell(script: str):
        scripts.append(script)
        return subprocess.CompletedProcess(
            args=["powershell.exe"],
            returncode=0,
            stdout='{"Status":"OK","Problem":0}',
            stderr="",
        )

    monkeypatch.setattr(usb_link, "_powershell", fake_powershell)

    enabled = usb_link.set_scope_usb_enabled(True)
    assert enabled["mode"] == "usb"
    assert "Enable-PnpDevice" in scripts[-1]
    assert usb_link.DEFAULT_INSTANCE_ID in scripts[-1]

    disabled = usb_link.set_scope_usb_enabled(False)
    assert disabled["mode"] == "lan"
    assert "Disable-PnpDevice" in scripts[-1]

    status = usb_link.scope_usb_status()
    assert "Status" in status["raw"]


def test_restart_scope_usb_sequence(monkeypatch):
    calls: list[tuple[bool, str]] = []

    def fake_set(enabled: bool, instance_id: str = usb_link.DEFAULT_INSTANCE_ID):
        calls.append((enabled, instance_id))
        return {"ok": True, "mode": "usb" if enabled else "lan"}

    monkeypatch.setattr(usb_link, "set_scope_usb_enabled", fake_set)
    with pytest.raises(ScopeError):
        usb_link.restart_scope_usb(wait_s=0)
    assert calls == []


def test_restart_scope_usb_rejects_bad_wait():
    with pytest.raises(ScopeError):
        usb_link.restart_scope_usb(wait_s=-1)


def test_usb_transport_default_chunk_limits():
    from ds1104z_mcp.usbtmc_transport import UsbTmcTransport

    assert UsbTmcTransport.digital_chunk_limit == 489
    assert UsbTmcTransport.waveform_chunk_limit == {
        "BYTE": 489,
        "WORD": 244,
        "ASC": 32,
    }
    assert UsbTmcTransport.binary_read_mode == "custom"
