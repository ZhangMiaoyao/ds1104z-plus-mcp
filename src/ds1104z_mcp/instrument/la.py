"""Logic-analyzer configuration and status domain functions."""

from __future__ import annotations

import time

from ..errors import ValidationError
from ..waveform import normalize_digital_source
from .context import InstrumentContext
from .helpers import _fmt, _onoff


def la_status(ctx: InstrumentContext) -> dict:
    digital = []
    for number in range(16):
        digital.append(
            {
                "channel": f"D{number}",
                "display": ctx._digital_display(number),
                "label": ctx._safe(f":LA:DIGital{number}:LABel?"),
                "position": ctx._safe_int(f":LA:DIGital{number}:POSition?"),
            }
        )
    enabled = [item["channel"] for item in digital if item["display"]]
    return {
        "state": ctx._safe_bool(":LA:STATe?"),
        "size": ctx._safe(":LA:SIZE?"),
        "active": ctx._safe(":LA:ACTive?"),
        # :LA:AUTosort has no query form in the programming guide and
        # times out on 00.04.05.SP2, which would drop the whole link.
        "autosort": None,
        "tcal_s": ctx._safe_float(":LA:TCALibrate?"),
        "pod1": {
            "display": ctx._safe_bool(":LA:POD1:DISPlay?"),
            "threshold_v": ctx._safe_float(":LA:POD1:THReshold?"),
        },
        "pod2": {
            "display": ctx._safe_bool(":LA:POD2:DISPlay?"),
            "threshold_v": ctx._safe_float(":LA:POD2:THReshold?"),
        },
        "enabled_channels": enabled,
        "digital": digital,
    }


def configure_la(
    ctx: InstrumentContext,
    *,
    state: bool | None = None,
    size: str | None = None,
    autosort: bool | None = None,
    active: str | None = None,
    pod1_threshold_v: float | None = None,
    pod2_threshold_v: float | None = None,
    tcal_s: float | None = None,
) -> dict:
    commands: list[str] = []
    if state is not None:
        commands.append(f":LA:STATe {_onoff(bool(state))}")
    if size is not None:
        key = str(size).strip().upper()
        canonical = {"SMALL": "SMAL", "SMAL": "SMAL", "LARGE": "LARG", "LARG": "LARG"}
        if key not in canonical:
            raise ValidationError("LA size 只能是 SMALL/SMAL/LARGE/LARG")
        if canonical[key] == "LARG":
            enabled = sum(
                1 for number in range(16) if ctx._digital_display(number)
            )
            if enabled > 8:
                raise ValidationError(
                    f"LARGE 显示模式最多 8 路数字通道，当前已开启 {enabled} 路"
                )
        commands.append(f":LA:SIZE {canonical[key]}")
    if autosort is not None:
        commands.append(f":LA:AUTosort {1 if autosort else 0}")
    if active is not None:
        key = str(active).strip().upper()
        valid = {f"D{n}" for n in range(16)} | {
            "GROUP1", "GROUP2", "GROUP3", "GROUP4", "NONE"
        }
        if key not in valid:
            raise ValidationError("active 只能是 D0..D15、GROUP1..4 或 NONE")
        commands.append(f":LA:ACTive {key}")
    for name, value in (
        ("pod1", pod1_threshold_v),
        ("pod2", pod2_threshold_v),
    ):
        if value is not None:
            threshold = float(value)
            if not -15.0 <= threshold <= 15.0:
                raise ValidationError(f"{name} 阈值必须在 -15 V..+15 V")
            commands.append(f":LA:POD{name[-1]}:THReshold {_fmt(threshold)}")
    if tcal_s is not None:
        delay = float(tcal_s)
        if not -100e-9 <= delay <= 100e-9:
            raise ValidationError("tcal_s 必须在 -100 ns..+100 ns")
        commands.append(f":LA:TCALibrate {_fmt(delay)}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = la_status(ctx)
    if autosort is not None:
        result["autosort"] = 1 if autosort else 0
    result["commands"] = commands
    return result


def configure_digital_channel(
    ctx: InstrumentContext,
    channel: int | str,
    *,
    display: bool | None = None,
    label: str | None = None,
    position: int | None = None,
) -> dict:
    number = normalize_digital_source(channel)
    commands: list[str] = []
    if display is not None:
        commands.append(f":LA:DIGital{number}:DISPlay {_onoff(bool(display))}")
    if label is not None:
        text = str(label).strip().upper()
        if len(text) > 4 or not all(
            ch.isdigit() or "A" <= ch <= "Z" for ch in text
        ):
            raise ValidationError("数字通道标签最多 4 个字符，仅 A-Z/0-9")
        commands.append(f":LA:DIGital{number}:LABel {text}")
    if position is not None:
        value = int(position)
        if not 0 <= value <= 15:
            raise ValidationError("数字通道显示位置必须在 0..15")
        commands.append(f":LA:DIGital{number}:POSition {value}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.05)
    return {
        "channel": f"D{number}",
        "display": ctx._digital_display(number),
        "label": ctx._safe(f":LA:DIGital{number}:LABel?"),
        "position": ctx._safe_int(f":LA:DIGital{number}:POSition?"),
        "commands": commands,
    }
