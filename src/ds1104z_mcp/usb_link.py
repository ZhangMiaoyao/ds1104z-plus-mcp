"""Enable/disable the scope's USB PnP device to switch between USB and LAN.

The DS1000Z gives the USB Device interface precedence over LAN.  Disabling the
WinUSB PnP device on the PC makes the scope see USB disconnect and re-enable
LAN SCPI; enabling it switches back.  This is useful when the operator is
remote and cannot unplug the cable.
"""

from __future__ import annotations

import math
import os
import re
import subprocess

from .errors import ScopeError

# A public checkout must not carry one bench unit's serial number.  Leave a
# wildcard fallback so the single connected DS1000Z can still be targeted, and
# let the operator pin an exact instance ID via the environment.
DEFAULT_INSTANCE_ID = os.environ.get(
    "DS1104Z_USB_INSTANCE_ID", r"USB\VID_1AB1&PID_04CE\*"
)
_INSTANCE_ID = re.compile(r"^[A-Za-z0-9\\&_.*-]+$")


def _checked_instance_id(instance_id: str) -> str:
    """Reject characters that could break out of the PowerShell single quote."""
    if not _INSTANCE_ID.fullmatch(instance_id or ""):
        raise ScopeError(
            "非法的 USB InstanceId；只允许字母、数字、反斜杠、&、_、.、-"
        )
    return instance_id


def _powershell(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def scope_usb_status(instance_id: str = DEFAULT_INSTANCE_ID) -> dict:
    instance_id = _checked_instance_id(instance_id)
    script = (
        f"$d = Get-PnpDevice -InstanceId '{instance_id}' -ErrorAction Stop; "
        "$d | Select-Object Status,Problem,FriendlyName,InstanceId | "
        "ConvertTo-Json -Compress"
    )
    result = _powershell(script)
    if result.returncode != 0:
        raise ScopeError(f"读取 USB 设备状态失败: {result.stderr.strip()}")
    return {"raw": result.stdout.strip()}


def restart_scope_usb(
    instance_id: str = DEFAULT_INSTANCE_ID,
    *,
    wait_s: float = 1.0,
) -> dict:
    """Restart the WinUSB PnP device (Disable → wait → Enable), UNSAFE.

    **Known-bad on 00.04.05.SP2 (2026-12-09):** disabling the USB device while
    the scope's USBTMC stack is wedged left the PnP node phantom and froze the
    instrument's front panel; recovery required a power cycle.  Prefer a
    physical USB replug.  This toggles USB/LAN, so LAN SCPI is unavailable
    while USB is enabled; run it only with physical access to the cable.
    """
    _checked_instance_id(instance_id)
    wait_s = float(wait_s)
    if not math.isfinite(wait_s) or not 0.0 <= wait_s <= 30.0:
        raise ScopeError("wait_s 必须在 0..30 秒")
    raise ScopeError(
        "usb-recover 已禁用：00.04.05.SP2 上 Disable→Enable 会冻结示波器面板，"
        "只能断电恢复。USB 卡死请物理拔插 USB 线；不要用本命令。"
    )


def set_scope_usb_enabled(
    enabled: bool,
    instance_id: str = DEFAULT_INSTANCE_ID,
) -> dict:
    instance_id = _checked_instance_id(instance_id)
    action = "Enable-PnpDevice" if enabled else "Disable-PnpDevice"
    script = (
        f"$d = Get-PnpDevice -InstanceId '{instance_id}' -ErrorAction Stop; "
        f"$d | {action} -Confirm:$false -ErrorAction Stop; "
        "Start-Sleep -Milliseconds 800; "
        "$d = Get-PnpDevice -InstanceId "
        f"'{instance_id}' -ErrorAction Stop; "
        "$d | Select-Object Status,Problem,FriendlyName,InstanceId | "
        "ConvertTo-Json -Compress"
    )
    result = _powershell(script)
    if result.returncode != 0:
        raise ScopeError(
            f"切换 USB 设备失败（{action}）: {result.stderr.strip()}"
        )
    mode = "usb" if enabled else "lan"
    return {
        "ok": True,
        "mode": mode,
        "action": action,
        "device": result.stdout.strip(),
        "note": (
            "USB TMC 已启用，示波器会关闭 LAN SCPI；远程访问请确认不依赖仪器的 LAN 控制。"
            if enabled
            else "USB 已禁用，示波器应恢复 LAN SCPI；可用 scope_discover/scope_connect 重连。"
        ),
    }
