"""Persisted capture metadata contract (M1).

The on-disk format is still v1.  This module validates and interprets v1
metadata in memory; it never rewrites ``meta.json``, ``index.json`` or NPY
files.  Keeping the writer on v1 means a checkout of the baseline tag can
still read captures produced by the refactored code.
"""

from __future__ import annotations

from typing import Any, TypedDict

from .errors import ValidationError

SCHEMA_VERSION = 1
CAPTURE_KINDS = (None, "analog", "digital", "analog-record", "digital-record")


class WaveformPreamble(TypedDict, total=False):
    x_increment: float
    x_origin: float
    x_reference: float
    y_increment: float
    y_origin: float
    y_reference: float
    points: int
    format_code: int
    type_code: int


class ProgressState(TypedDict):
    next_frame: int


class CaptureMeta(TypedDict, total=False):
    schema_version: int
    kind: str | None
    capture_id: str
    family: str | None
    group_id: str | None
    created_at: str
    host: str
    idn: str | None
    source: str
    channel: int
    points: int
    start_point: int
    stop_point: int
    sample_rate_hz: float
    x_increment: float
    xinc_source: str
    data_format: str
    mode: str
    preamble: WaveformPreamble
    files: dict[str, str | None]
    progress: ProgressState
    complete: bool
    frame_count: int
    points_per_frame: int
    dtype: str
    start_frame: int
    end_frame: int
    stats: dict[str, Any]
    note: str | None


def _require_int(meta: dict, name: str, *, minimum: int = 1) -> int:
    value = meta.get(name)
    if type(value) is not int:
        raise ValidationError(f"meta.json 的 {name} 必须是整数")
    if value < minimum:
        raise ValidationError(f"meta.json 的 {name} 必须 >= {minimum}")
    return value


def _require_number(meta: dict, name: str, *, minimum: float = 0) -> float:
    value = meta.get(name)
    if type(value) not in (int, float):
        raise ValidationError(f"meta.json 的 {name} 必须是数字")
    if value <= minimum:
        raise ValidationError(f"meta.json 的 {name} 必须 > {minimum}")
    return float(value)


def _validate_preamble(meta: dict, *, keys: tuple[str, ...]) -> None:
    preamble = meta.get("preamble")
    if not isinstance(preamble, dict):
        raise ValidationError("meta.json 缺少 preamble")
    for key in keys:
        value = preamble.get(key)
        if value is None:
            raise ValidationError(f"preamble 缺少 {key}")
        if type(value) not in (int, float):
            raise ValidationError(f"preamble.{key} 必须是数字")


def _validate_progress(meta: dict, *, complete: bool | None) -> None:
    progress = meta.get("progress")
    if progress is not None:
        if not isinstance(progress, dict):
            raise ValidationError("meta.json 的 progress 必须是对象")
        next_frame = progress.get("next_frame")
        if type(next_frame) is not int:
            raise ValidationError("progress.next_frame 必须是整数")
        start = meta.get("start_frame")
        end = meta.get("end_frame")
        if type(start) is int and type(end) is int:
            if not start <= next_frame <= end + 1:
                raise ValidationError(
                    f"progress.next_frame={next_frame} 超出 "
                    f"{start}..{end + 1}"
                )
        elif next_frame < 1:
            raise ValidationError("progress.next_frame 必须 >= 1")
    if complete is not None and type(complete) is not bool:
        raise ValidationError("meta.json 的 complete 必须是布尔值")
    if complete and progress is not None:
        end = meta.get("end_frame")
        if type(end) is int and progress.get("next_frame") != end + 1:
            raise ValidationError(
                "已完成的帧栈 progress.next_frame 必须等于 end_frame+1"
            )


def normalize_meta(meta: Any, capture_id: str) -> CaptureMeta:
    """Validate a v1 metadata object and return it unchanged.

    This is deliberately a read-side codec: unknown fields are preserved and
    no file is created or rewritten.
    """
    if not isinstance(meta, dict):
        raise ValidationError("meta.json 不是对象")
    version = meta.get("schema_version", SCHEMA_VERSION)
    if type(version) is not int or version < 1:
        raise ValidationError("schema_version 必须是 >=1 的整数")
    if version > SCHEMA_VERSION:
        raise ValidationError(
            f"不支持的 schema_version={version}；请升级 ds1104z-mcp"
        )
    if meta.get("capture_id") != capture_id:
        raise ValidationError(
            f"meta.json 的 capture_id={meta.get('capture_id')!r} "
            f"与目录 {capture_id!r} 不一致"
        )
    kind = meta.get("kind")
    if kind not in CAPTURE_KINDS:
        raise ValidationError(f"未知采集类型: {kind!r}")
    files = meta.get("files")
    if not isinstance(files, dict):
        raise ValidationError("meta.json 缺少 files 对象")

    if kind in (None, "analog"):
        _require_int(meta, "points")
        _validate_preamble(meta, keys=("x_increment", "x_origin", "x_reference"))
        if not files.get("voltage_npy"):
            raise ValidationError("模拟采集缺少 voltage_npy")
    elif kind == "digital":
        _require_int(meta, "points")
        if not meta.get("source"):
            raise ValidationError("数字采集缺少 source")
        _validate_preamble(meta, keys=("x_origin", "x_reference"))
        _require_number(meta, "x_increment")
        if not files.get("bitmap_npy"):
            raise ValidationError("数字采集缺少 bitmap_npy")
    else:
        frame_count = _require_int(meta, "frame_count")
        _require_int(meta, "points_per_frame")
        if not isinstance(meta.get("dtype"), str):
            raise ValidationError("帧栈缺少 dtype")
        if not files.get("frames_npy"):
            raise ValidationError("帧栈缺少 frames_npy")
        start = meta.get("start_frame")
        end = meta.get("end_frame")
        if start is not None:
            _require_int(meta, "start_frame")
        if end is not None:
            _require_int(meta, "end_frame")
        if type(start) is int and type(end) is int:
            if end < start:
                raise ValidationError("帧栈 end_frame 不能小于 start_frame")
            if frame_count != end - start + 1:
                raise ValidationError(
                    f"frame_count={frame_count} 与 {start}..{end} 不一致"
                )
        _validate_progress(meta, complete=meta.get("complete"))
        if meta.get("complete"):
            _validate_preamble(
                meta, keys=("x_increment", "x_origin", "x_reference")
            )
    return meta  # type: ignore[return-value]


# Backward-compatible name used by CaptureStore.
validate_meta = normalize_meta
