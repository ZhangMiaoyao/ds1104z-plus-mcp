"""Small pure helpers shared by instrument domain modules."""

from __future__ import annotations

import math

from ..errors import ValidationError


def _fmt(value: float) -> str:
    number = float(value)
    if not math.isfinite(number):
        raise ValidationError("数值必须是有限值（不接受 NaN/Inf）")
    return f"{number:.12g}"


def _scpi_token(value: object) -> str:
    """Reject separators that would turn one parameter into extra commands."""
    text = str(value).strip().upper()
    if not text or any(char in text for char in "\r\n;"):
        raise ValidationError("参数值不能为空或包含换行/分号")
    return text


def _onoff(value: bool) -> str:
    return "ON" if value else "OFF"


def _parse_bool(text: str | None) -> bool | None:
    if text is None:
        return None
    return text.strip().upper() in ("1", "ON", "TRUE")


def _lookup(table: dict[str, str], value: str, name: str) -> str:
    key = str(value).strip().upper()
    try:
        return table[key]
    except KeyError as exc:
        raise ValidationError(f"{name} 不支持: {value!r}") from exc


def normalize_source(
    value: int | str,
    *,
    allow_off: bool = False,
    allow_math: bool = True,
    allow_ac: bool = False,
    allow_digital: bool = True,
) -> str:
    """Normalize a channel source to CHANnel<n>, D<n>, MATH, OFF or AC."""
    if isinstance(value, int):
        if 1 <= value <= 4:
            return f"CHANnel{value}"
        raise ValidationError(f"源通道必须是 1..4 或 D0..D15: {value!r}")
    text = str(value).strip().upper()
    if allow_off and text == "OFF":
        return "OFF"
    if allow_ac and text == "AC":
        return "AC"
    if allow_math and text == "MATH":
        return "MATH"
    if text.startswith("CHANNEL"):
        text = "CH" + text[len("CHANNEL"):]
    if text.startswith("CHAN"):
        text = "CH" + text[len("CHAN"):]
    if text.startswith("CH"):
        try:
            number = int(text[2:])
        except ValueError as exc:
            raise ValidationError(f"无效通道源: {value!r}") from exc
        if 1 <= number <= 4:
            return f"CHANnel{number}"
        raise ValidationError(f"模拟通道必须是 1..4: {value!r}")
    if text.startswith("D"):
        if not allow_digital:
            raise ValidationError(f"该命令不支持数字通道源: {value!r}")
        try:
            number = int(text[1:])
        except ValueError as exc:
            raise ValidationError(f"无效数字源: {value!r}") from exc
        if 0 <= number <= 15:
            return f"D{number}"
        raise ValidationError(f"数字通道必须是 D0..D15: {value!r}")
    raise ValidationError(f"无效源: {value!r}")


def _measurement_item(value: object) -> str:
    text = str(value).strip().upper()
    if text not in {"ITEM1", "ITEM2", "ITEM3", "ITEM4", "ITEM5", "ALL"}:
        raise ValidationError("测量项只能是 ITEM1..ITEM5 或 ALL")
    return text


def _is_num(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        try:
            float(value)
        except ValueError:
            return False
        return True
    return False
