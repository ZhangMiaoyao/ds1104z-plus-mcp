from __future__ import annotations

import pytest

from ds1104z_mcp.discovery import discover, normalize_subnet
from ds1104z_mcp.errors import ScopeError, ValidationError
from ds1104z_mcp.usb_link import scope_usb_status


def test_discovery_rejects_oversized_subnet():
    with pytest.raises(ValidationError):
        normalize_subnet("10.0.0.0/8")
    with pytest.raises(ValidationError):
        normalize_subnet("not-a-subnet")


def test_discovery_accepts_24():
    assert str(normalize_subnet("192.168.1.0/24")) == "192.168.1.0/24"


def test_discovery_rejects_bad_port_and_timeout():
    with pytest.raises(ValidationError):
        discover(subnet="192.168.1.0/24", port=0)
    with pytest.raises(ValidationError):
        discover(subnet="192.168.1.0/24", timeout=0)


def test_usb_instance_id_rejects_powershell_injection():
    with pytest.raises(ScopeError):
        scope_usb_status(r"USB\VID_1AB1&PID_04CE\x'; Start-Process calc; '")


def test_numeric_parameters_reject_nan_and_inf(scope):
    with pytest.raises(ValidationError):
        scope.configure_timebase(scale_sdiv=float("nan"))
    with pytest.raises(ValidationError):
        scope.configure_edge_trigger(level_v=float("inf"))


def test_trigger_params_reject_scpi_separator(scope):
    with pytest.raises(ValidationError):
        scope.configure_trigger_params("PATTERN", {"pattern": "H;RUN"})
