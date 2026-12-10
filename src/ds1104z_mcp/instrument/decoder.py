"""Serial decoder and event-table domain functions."""

from __future__ import annotations

import time

from ..errors import ValidationError
from .context import InstrumentContext
from .helpers import _fmt, _is_num, _lookup, _onoff, _scpi_token, normalize_source
from .tables import DECODER_MODES, DECODER_PARAM_NAMES


def decoder_status(ctx: InstrumentContext, decoder: int = 1) -> dict:
    number = int(decoder)
    if number not in (1, 2):
        raise ValidationError("解码器编号必须是 1 或 2")
    mode = (ctx._safe(f":DECoder{number}:MODE?") or "").strip().upper()
    result = {
        "decoder": number,
        "mode": mode,
        "display": ctx._safe_bool(f":DECoder{number}:DISPlay?"),
        "format": ctx._safe(f":DECoder{number}:FORMat?"),
        "position": ctx._safe_int(f":DECoder{number}:POSition?"),
        "threshold_auto": ctx._safe_bool(f":DECoder{number}:THREshold:AUTO?"),
        "params": {},
    }
    names = DECODER_PARAM_NAMES.get(mode)
    if names:
        for name, suffix in names.items():
            result["params"][name] = ctx._safe(
                f":DECoder{number}:{mode}:{suffix}?"
            )
    return result

def configure_decoder(
    ctx: InstrumentContext,
    decoder: int = 1,
    *,
    mode: str | None = None,
    display: bool | None = None,
    format: str | None = None,
    position: int | None = None,
    threshold_auto: bool | None = None,
    params: dict | None = None,
) -> dict:
    number = int(decoder)
    if number not in (1, 2):
        raise ValidationError("解码器编号必须是 1 或 2")
    commands: list[str] = []
    active_mode = mode
    if mode is not None:
        canonical = _lookup(DECODER_MODES, mode, "decoder mode")
        commands.append(f":DECoder{number}:MODE {canonical}")
        active_mode = canonical
    else:
        active_mode = (ctx._safe(f":DECoder{number}:MODE?") or "").strip().upper()
    if display is not None:
        commands.append(f":DECoder{number}:DISPlay {_onoff(bool(display))}")
    if format is not None:
        key = str(format).strip().upper()
        canonical = {
            "HEX": "HEX", "ASC": "ASC", "ASCII": "ASC", "DEC": "DEC",
            "BIN": "BIN", "LINE": "LINE",
        }
        if key not in canonical:
            raise ValidationError("解码格式只能是 HEX/ASC/DEC/BIN/LINE")
        commands.append(f":DECoder{number}:FORMat {canonical[key]}")
    if position is not None:
        value = int(position)
        if not 50 <= value <= 350:
            raise ValidationError("解码总线位置必须在 50..350")
        commands.append(f":DECoder{number}:POSition {value}")
    if threshold_auto is not None:
        commands.append(
            f":DECoder{number}:THREshold:AUTO {_onoff(bool(threshold_auto))}"
        )
    if params:
        names = DECODER_PARAM_NAMES.get(active_mode)
        if not names:
            raise ValidationError(f"解码模式 {active_mode} 不支持参数配置")
        for name, value in params.items():
            key = str(name).strip().lower()
            suffix = names.get(key)
            if suffix is None:
                raise ValidationError(
                    f"{active_mode} 解码不支持参数 {name!r}；可用: {sorted(names)}"
                )
            if key in {"tx", "rx", "clk", "data", "miso", "mosi", "cs", "source"}:
                text = normalize_source(value, allow_off=True)
            elif _is_num(value):
                text = _fmt(float(value))
            else:
                text = _scpi_token(value)
            commands.append(f":DECoder{number}:{active_mode}:{suffix} {text}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = ctx.decoder_status(number)
    result["commands"] = commands
    return result
def event_table_status(ctx: InstrumentContext, decoder: int = 1) -> dict:
    number = int(decoder)
    if number not in (1, 2):
        raise ValidationError("解码器编号必须是 1 或 2")
    return {
        "decoder": number,
        "display": ctx._safe_bool(f":ETABle{number}:DISP?"),
        "format": ctx._safe(f":ETABle{number}:FORMat?"),
        "view": ctx._safe(f":ETABle{number}:VIEW?"),
        "column": ctx._safe(f":ETABle{number}:COLumn?"),
        "row": ctx._safe_int(f":ETABle{number}:ROW?"),
        "sort": ctx._safe(f":ETABle{number}:SORT?"),
    }

def configure_event_table(
    ctx: InstrumentContext,
    decoder: int = 1,
    *,
    display: bool | None = None,
    format: str | None = None,
    view: str | None = None,
    column: str | None = None,
    row: int | None = None,
    sort: str | None = None,
) -> dict:
    number = int(decoder)
    if number not in (1, 2):
        raise ValidationError("解码器编号必须是 1 或 2")
    commands: list[str] = []
    if display is not None:
        commands.append(f":ETABle{number}:DISP {_onoff(bool(display))}")
    if format is not None:
        key = str(format).strip().upper()
        canonical = {"HEX": "HEX", "ASC": "ASC", "ASCII": "ASC", "DEC": "DEC"}
        if key not in canonical:
            raise ValidationError("事件表格式只能是 HEX/ASC/DEC")
        commands.append(f":ETABle{number}:FORMat {canonical[key]}")
    if view is not None:
        key = str(view).strip().upper()
        canonical = {
            "PACKAGE": "PACK", "PACK": "PACK",
            "DETAIL": "DET", "DET": "DET",
            "PAYLOAD": "PAYL", "PAYL": "PAYL",
        }
        if key not in canonical:
            raise ValidationError("事件表视图只能是 PACKAGE/DETAIL/PAYLOAD")
        commands.append(f":ETABle{number}:VIEW {canonical[key]}")
    if column is not None:
        key = str(column).strip().upper()
        if key not in ("DATA", "TX", "RX", "MISO", "MOSI"):
            raise ValidationError("事件表列只能是 DATA/TX/RX/MISO/MOSI")
        commands.append(f":ETABle{number}:COLumn {key}")
    if row is not None:
        value = int(row)
        if value < 1:
            raise ValidationError("事件表行号必须 >= 1")
        commands.append(f":ETABle{number}:ROW {value}")
    if sort is not None:
        key = str(sort).strip().upper()
        canonical = {
            "ASCEND": "ASC", "ASC": "ASC",
            "DESCEND": "DESC", "DESC": "DESC",
        }
        if key not in canonical:
            raise ValidationError("事件表排序只能是 ASCEND/DESCEND")
        commands.append(f":ETABle{number}:SORT {canonical[key]}")
    if commands:
        ctx.transport.send_many(commands)
        time.sleep(0.1)
    result = ctx.event_table_status(number)
    result["commands"] = commands
    return result

def event_table_data(ctx: InstrumentContext, decoder: int = 1) -> dict:
    number = int(decoder)
    if number not in (1, 2):
        raise ValidationError("解码器编号必须是 1 或 2")
    payload = ctx.transport.query_binary(
        f":ETABle{number}:DATA?", timeout=20.0
    )
    text = payload.decode("utf-8", errors="replace")
    return {
        "decoder": number,
        "bytes": len(payload),
        "text": text,
        "hex_preview": payload[:512].hex(" "),
    }