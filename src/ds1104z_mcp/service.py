"""Shared capture workflow used by both the MCP server and the CLI."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .analysis import DEFAULT_OPERATIONS, analyze_waveform, parse_operations
from .errors import ValidationError
from .instrument import DS1104Z
from .protocol_decode import (
    I2cConfig,
    SpiConfig,
    UartConfig,
    decode_i2c,
    decode_spi,
    decode_uart,
)
from .storage import CaptureStore
from .waveform import normalize_channel, normalize_digital_source


@dataclass
class CaptureRequest:
    channels: list[int] | None = None
    channel: int = 1
    mode: str = "RAW"
    data_format: str = "BYTE"
    start: int | None = None
    stop: int | None = None
    max_points: int | None = None
    chunk_points: int | None = None
    retries: int = 2
    acquire: bool = False
    wait_timeout: float = 10.0
    save_csv: bool = False
    analyze: bool = False
    analysis_operations: str = ",".join(DEFAULT_OPERATIONS)
    preview_points: int = 500
    include_preview: bool = True
    note: str | None = None

    def target_channels(self) -> list[int]:
        values = self.channels if self.channels else [self.channel]
        targets: list[int] = []
        for value in values:
            channel = normalize_channel(value)
            if channel not in targets:
                targets.append(channel)
        if not targets:
            raise ValidationError("至少指定一个通道")
        return targets


@dataclass
class DigitalCaptureRequest:
    source: str = "D0"
    sources: list[str] | None = None
    start: int | None = None
    stop: int | None = None
    max_points: int | None = None
    chunk_points: int | None = None
    retries: int = 2
    acquire: bool = False
    wait_timeout: float = 10.0
    save_csv: bool = False
    preview_points: int = 500
    include_preview: bool = True
    note: str | None = None

    def target_sources(self) -> list[str]:
        """Return one source per 8-channel group (D0-D7 / D8-D15)."""
        values = self.sources if self.sources else [self.source]
        targets: list[str] = []
        groups: set[int] = set()
        for value in values:
            number = normalize_digital_source(value)
            group = 0 if number < 8 else 8
            if group in groups:
                raise ValidationError(
                    "每个 8 路数字组只能选一个源（D0-D7 或 D8-D15）"
                )
            groups.add(group)
            targets.append(f"D{number}")
        if not targets:
            raise ValidationError("至少指定一个数字通道")
        if len(targets) > 2:
            raise ValidationError("数字通道最多两组（D0-D7、D8-D15）")
        return targets

    def target_source(self) -> str:
        return self.target_sources()[0]


@dataclass
class LongCaptureRequest:
    source: str = "D0"
    frames: int | None = None
    interval_s: float = 0.01
    memory_depth: str | int | None = None
    timebase_sdiv: float | None = None
    prompt: bool = False
    note: str | None = None


def _require_resume_signature(meta: dict) -> None:
    """Reject legacy partial stacks that cannot prove their acquisition context."""
    missing = [
        key
        for key in ("idn", "sample_rate_hz", "preamble")
        if not meta.get(key)
    ]
    if missing:
        raise ValidationError(
            "恢复失败：partial capture 缺少采集签名 "
            f"{missing}；无法确认设备/采样率/缩放，拒绝自动续传"
        )


def _same_number(expected: object, actual: object, *, tolerance: float) -> bool:
    if expected is None or actual is None:
        return True
    return abs(float(expected) - float(actual)) <= max(
        tolerance, abs(float(expected)) * 1e-3
    )


def _validate_frame_signature(
    existing: dict,
    frame_meta: dict,
    points: int,
    *,
    require: bool = False,
) -> None:
    """Compare a resumed frame against the signature saved with the first frame."""
    if require:
        _require_resume_signature(existing)
    expected_points = existing.get("points_per_frame")
    if expected_points is not None and int(expected_points) != int(points):
        raise ValidationError(
            f"恢复失败：当前帧点数 {points} 与采集 {expected_points} 不一致"
        )

    expected_rate = existing.get("sample_rate_hz")
    actual_rate = frame_meta.get("sample_rate_hz")
    if expected_rate is not None and actual_rate is None and require:
        raise ValidationError("恢复失败：当前帧缺少采样率，无法验证采集签名")
    if not _same_number(expected_rate, actual_rate, tolerance=1e-6):
        raise ValidationError(
            "恢复失败：当前录制采样率 "
            f"{actual_rate} 与采集 {expected_rate} 不一致；"
            "示波器里的录制缓冲很可能已被重新录制"
        )

    expected_preamble = existing.get("preamble") or {}
    actual_preamble = frame_meta.get("preamble") or {}
    # Digital frames do not carry a meaningful vertical conversion; require
    # those fields only for analog frames, but still compare them when both
    # sides provide a value (covers an explicit digital fixture mismatch).
    for key in ("x_increment", "y_increment", "y_origin", "y_reference"):
        expected_value = expected_preamble.get(key)
        actual_value = actual_preamble.get(key)
        if actual_value is None:
            if require and not frame_meta.get("digital"):
                raise ValidationError(
                    f"恢复失败：当前帧缺少 {key}，无法验证采集签名"
                )
            continue
        if not _same_number(expected_value, actual_value, tolerance=1e-12):
            raise ValidationError(
                f"恢复失败：当前帧 {key}={actual_value} 与采集 "
                f"{expected_value} 不一致；垂直缩放/偏移已改变"
            )


def start_long_capture(
    scope: DS1104Z,
    request: LongCaptureRequest,
    *,
    log: Callable[[str], None] | None = None,
) -> dict:
    """Prepare depth/timebase (LA-safe) and start the scopes waveform recorder."""
    source_text = str(request.source).strip().upper()
    if source_text.startswith("D"):
        la = scope.la_status()
        channel = f"D{normalize_digital_source(request.source)}"
        if not la.get("state"):
            raise ValidationError("数字源长采集要求 LA 已开启")
        if not any(
            item.get("channel") == channel and item.get("display")
            for item in la.get("digital") or []
        ):
            raise ValidationError(
                f"{channel} 未显示；请先 scope_digital_channel_config("
                f"channels=[{channel}], display=true)"
            )
    if request.memory_depth is not None:
        acquisition = scope.configure_acquisition(
            memory_depth=request.memory_depth
        )
        if acquisition.get("pending"):
            raise ValidationError(
                f"存储深度 {request.memory_depth} 未生效（当前 "
                f"{acquisition.get('memory_depth')}）；请先 RUN 后设置深度，"
                "或检查 LA/触发源占用"
            )
        time.sleep(0.5)
    if request.timebase_sdiv is not None:
        scope.configure_timebase(scale_sdiv=request.timebase_sdiv)
        time.sleep(0.3)
    scope.configure_record(
        enable=True,
        frames=request.frames,
        interval_s=request.interval_s,
        prompt=request.prompt,
    )
    scope.record_control("RUN")
    if log:
        log(
            f"record start source={request.source} frames={request.frames} "
            f"interval={request.interval_s}s depth={request.memory_depth}"
        )
    result = scope.record_status()
    result.update(
        {
            "ok": True,
            "source": request.source,
            "memory_depth": scope.acquisition()["memory_depth"],
            "sample_rate_hz": scope.acquisition()["sample_rate_hz"],
            "timebase_sdiv": scope.timebase()["scale_sdiv"],
            "note": request.note,
        }
    )
    return result


def download_long_capture(
    scope: DS1104Z,
    store: CaptureStore,
    source: str,
    *,
    start_frame: int = 1,
    end_frame: int | None = None,
    max_points: int | None = None,
    note: str | None = None,
    record_elapsed_s: float | None = None,
    resume_capture_id: str | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> dict:
    """Download frames under an exclusive capture lease.

    Resume takes the lease before opening the existing stack.  A new stack
    takes it inside ``create_frame_stack(lease=True)`` *before* the partial
    capture is published in the index, so another process cannot discover it
    and start a competing resume.  Both paths cover open -> frame writes ->
    checkpoint -> finalize.
    """
    before = store.held_capture_leases()
    try:
        if resume_capture_id is None:
            return _download_long_capture_impl(
                scope,
                store,
                source,
                start_frame=start_frame,
                end_frame=end_frame,
                max_points=max_points,
                note=note,
                record_elapsed_s=record_elapsed_s,
                log=log,
                progress=progress,
                cancel=cancel,
            )
        store.get(resume_capture_id)
        if log:
            log(f"acquire capture lease {resume_capture_id}")
        with store.lock_capture(resume_capture_id):
            return _download_long_capture_impl(
                scope,
                store,
                source,
                start_frame=start_frame,
                end_frame=end_frame,
                max_points=max_points,
                note=note,
                record_elapsed_s=record_elapsed_s,
                resume_capture_id=resume_capture_id,
                log=log,
                progress=progress,
                cancel=cancel,
            )
    finally:
        for capture_id in store.held_capture_leases() - before:
            store.release_capture_lease(capture_id)


def _download_long_capture_impl(
    scope: DS1104Z,
    store: CaptureStore,
    source: str,
    *,
    start_frame: int = 1,
    end_frame: int | None = None,
    max_points: int | None = None,
    note: str | None = None,
    record_elapsed_s: float | None = None,
    resume_capture_id: str | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> dict:
    """Download a recorded frame range into a 2D frames.npy + meta.json.

    ``resume_capture_id`` continues an interrupted download: the existing
    frames.npy is opened in r+ mode and fetching starts at the checkpoint in
    meta["progress"]["next_frame"] (or the first frame if absent).
    """
    status = scope.record_status()
    max_frames = status["playback"]["max_frames"] or 0
    first = max(1, int(start_frame))
    last = max_frames if end_frame is None else min(max_frames, int(end_frame))
    if first > last:
        raise ValidationError(
            f"帧范围无效: start={first}, end={last}, 已录制={max_frames}"
        )
    frame_count = last - first + 1
    if log:
        log(f"download frames {first}..{last} source={source}")

    digital: bool | None = None
    points: int | None = None
    meta: dict | None = None
    existing_meta: dict | None = None
    resume_from = first
    capture_id: str
    group_id: str
    array: np.ndarray

    if resume_capture_id is not None:
        existing = store.get(resume_capture_id)
        kind = existing.get("kind")
        if kind not in ("digital-record", "analog-record"):
            raise ValidationError(
                f"{resume_capture_id} 不是录制帧栈（kind={kind}）"
            )
        digital = kind == "digital-record"
        expected_source = (
            f"D{normalize_digital_source(source)}"
            if digital
            else f"CH{normalize_channel(source)}"
        )
        if existing.get("source") != expected_source:
            raise ValidationError(
                f"恢复源不匹配: 采集是 {existing.get('source')}，请求 {expected_source}"
            )
        existing_idn = existing.get("idn")
        current_idn = getattr(scope, "idn", None)
        if existing_idn and current_idn and str(existing_idn) != str(current_idn):
            raise ValidationError(
                f"恢复失败：采集来自 {existing_idn}，当前仪器是 {current_idn}；"
                "不同设备/固件的录制缓冲不能混合续传"
            )
        if int(existing.get("frame_count") or 0) != frame_count:
            raise ValidationError(
                f"恢复帧数不匹配: 采集 {existing.get('frame_count')}，请求 {frame_count}"
            )
        existing_first = int(existing.get("start_frame") or first)
        existing_last = int(
            existing.get("end_frame") or existing_first + frame_count - 1
        )
        if existing_first != first or existing_last != last:
            raise ValidationError(
                f"恢复范围不匹配: 采集 {existing_first}..{existing_last}，"
                f"请求 {first}..{last}"
            )
        if existing.get("complete") or (
            "complete" not in existing and existing.get("x_increment") is not None
        ):
            return {
                "ok": True,
                "already_complete": True,
                "capture_id": resume_capture_id,
                "group_id": existing.get("group_id"),
                "source": existing.get("source"),
                "kind": kind,
                "start_frame": existing_first,
                "end_frame": existing_last,
                "frames": frame_count,
                "points_per_frame": existing.get("points_per_frame"),
                "interval_s": existing.get("interval_s"),
                "sample_rate_hz": existing.get("sample_rate_hz"),
                "files": existing.get("files"),
            }
        _require_resume_signature(existing)
        array = store.open_frame_stack(resume_capture_id)
        if array.ndim != 2 or array.shape[0] != frame_count:
            raise ValidationError(
                f"帧栈形状异常: {array.shape}，期望 ({frame_count}, N)"
            )
        points = int(array.shape[1])
        capture_id = resume_capture_id
        group_id = str(
            existing.get("group_id")
            or datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
        )
        resume_from = max(
            first,
            int((existing.get("progress") or {}).get("next_frame") or first),
        )
        if resume_from > last + 1:
            raise ValidationError(
                f"progress.next_frame={resume_from} 超出帧范围 {first}..{last}"
            )
        existing_meta = existing
        expected_interval = existing.get("interval_s")
        actual_interval = status["record"].get("interval_s")
        if (
            expected_interval is not None
            and actual_interval is not None
            and abs(float(expected_interval) - float(actual_interval))
            > max(1e-9, abs(float(expected_interval)) * 1e-3)
        ):
            raise ValidationError(
                "恢复失败：当前录制帧间隔 "
                f"{actual_interval}s 与采集 {expected_interval}s 不一致；"
                "示波器里的录制缓冲很可能已被重新录制"
            )
        if log:
            log(f"resume {capture_id} from frame {resume_from}")
        done = max(0, resume_from - first)
        if progress:
            progress(done, frame_count)
        if resume_from <= last:
            iterator = scope.iter_recorded_frame_arrays(
                source,
                resume_from,
                last,
                max_points=max_points,
                cancel=cancel,
            )
            for frame_no, values, frame_meta in iterator:
                if int(values.size) != points:
                    raise ValidationError(
                        f"第 {frame_no} 帧点数 {values.size} 与首帧 {points} 不一致"
                    )
                if meta is None:
                    _validate_frame_signature(
                        existing, frame_meta, points, require=True
                    )
                    store.update_frame_metadata(
                        capture_id,
                        interval_s=status["record"].get("interval_s"),
                        sample_rate_hz=frame_meta.get("sample_rate_hz"),
                        x_increment=frame_meta.get("x_increment"),
                        preamble=frame_meta.get("preamble"),
                        host=getattr(scope.transport, "host", None),
                        idn=getattr(scope, "idn", None),
                    )
                    meta = frame_meta
                array[frame_no - first] = values
                done = frame_no - first + 1
                if progress:
                    progress(done, frame_count)
                if done % 10 == 0:
                    array.flush()
                    store.update_frame_progress(capture_id, frame_no + 1)
        if meta is None:
            # All frames were already checkpointed before finalize.  Re-read
            # frame `first` once and verify it against the persisted signature;
            # otherwise stale frames could be finalized under new scaling.
            probe = scope.iter_recorded_frame_arrays(
                source,
                first,
                first,
                max_points=points,
                cancel=cancel,
            )
            try:
                _, probe_values, meta = next(probe)
            except StopIteration as exc:
                raise ValidationError(
                    "恢复失败：无法读取首帧来验证采集签名，拒绝 finalize"
                ) from exc
            if int(probe_values.size) != points:
                raise ValidationError(
                    f"恢复失败：当前首帧点数 {probe_values.size} 与采集 {points} 不一致"
                )
            _validate_frame_signature(existing_meta, meta, points, require=True)
        if array.shape[0] and done < frame_count:
            raise ValidationError(
                f"恢复未完成: 已下载 {done}/{frame_count} 帧"
            )
    else:
        iterator = scope.iter_recorded_frame_arrays(
            source,
            first,
            last,
            max_points=max_points,
            cancel=cancel,
        )
        try:
            _frame_no, first_values, meta = next(iterator)
        except StopIteration as exc:
            raise ValidationError("没有可下载的录制帧") from exc
        points = int(first_values.size)
        if points <= 0:
            raise ValidationError("首帧没有采样点")
        digital = bool(meta["digital"])
        group_id = datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
        source_label = (
            f"D{normalize_digital_source(source)}"
            if digital
            else f"CH{normalize_channel(source)}"
        )
        capture_id, _directory, array = store.create_frame_stack(
            source_label,
            "digital-record" if digital else "analog-record",
            frame_count,
            points,
            dtype="uint8" if digital else "float32",
            group_id=group_id,
            note=note,
            start_frame=first,
            end_frame=last,
            lease=True,
        )
        array[0] = first_values
        # Persist the full acquisition signature before publishing progress;
        # a resumed download must be able to prove device/rate/scaling even if
        # the process dies immediately after this point.
        store.update_frame_metadata(
            capture_id,
            interval_s=status["record"].get("interval_s"),
            sample_rate_hz=meta.get("sample_rate_hz"),
            x_increment=meta.get("x_increment"),
            preamble=meta.get("preamble"),
            host=getattr(scope.transport, "host", None),
            idn=getattr(scope, "idn", None),
        )
        done = 1
        if progress:
            progress(done, frame_count)
        store.update_frame_progress(capture_id, first + 1)
        for frame_no, values, frame_meta in iterator:
            if int(values.size) != points:
                raise ValidationError(
                    f"第 {frame_no} 帧点数 {values.size} 与首帧 {points} 不一致"
                )
            array[frame_no - first] = values
            done = frame_no - first + 1
            if progress:
                progress(done, frame_count)
            if done % 10 == 0:
                array.flush()
                store.update_frame_progress(capture_id, frame_no + 1)

    array.flush()
    first_values = np.asarray(array[0])
    del array
    if digital is None or points is None or meta is None:
        raise ValidationError("帧栈元数据不完整，无法完成下载")
    if digital:
        stats = {"kind": "digital", "frames": frame_count, "points": points}
    else:
        stats = {
            "kind": "analog",
            "frames": frame_count,
            "points": points,
            "first_frame_vmin": float(first_values.min()),
            "first_frame_vmax": float(first_values.max()),
            "first_frame_vmean": float(first_values.mean()),
        }
    try:
        x_increment = float(meta["x_increment"])
        preamble = meta["preamble"]
    except (KeyError, TypeError) as exc:
        raise ValidationError(
            "帧栈缺少 preamble/x_increment，无法完成 finalize"
        ) from exc
    elapsed = (
        record_elapsed_s
        if record_elapsed_s is not None
        else getattr(scope, "_record_elapsed_s", None)
    )
    if elapsed is None and existing_meta is not None:
        elapsed = existing_meta.get("record_elapsed_s")
    total_recorded = int(
        status.get("playback", {}).get("max_frames")
        or status.get("record", {}).get("end_frame")
        or frame_count
    )
    # elapsed is the whole recording's elapsed time; a partial range download
    # must divide by the total recorded frames, not by frame_count.
    frame_period = (
        float(elapsed) / total_recorded
        if elapsed and total_recorded > 0
        else None
    )
    frame_duration = points * x_increment
    stats["frame_duration_s"] = frame_duration
    stats["frame_period_est_s"] = frame_period
    stats["recorded_frames"] = total_recorded
    stats["downloaded_frames"] = frame_count
    stats["dead_time_s"] = (
        max(0.0, frame_period - frame_duration) if frame_period is not None else None
    )
    stats["record_elapsed_s"] = elapsed
    record = store.finalize_frame_stack(
        capture_id,
        interval_s=status["record"]["interval_s"],
        frame_period_est_s=frame_period,
        record_elapsed_s=elapsed,
        x_increment=x_increment,
        x_origin=float(preamble["x_origin"]),
        x_reference=float(preamble["x_reference"]),
        preamble=preamble,
        host=scope.transport.host,
        idn=scope.idn,
        stats=stats,
    )
    return {
        "ok": True,
        "group_id": group_id,
        "capture_id": capture_id,
        "source": source,
        "kind": "digital-record" if digital else "analog-record",
        "start_frame": first,
        "end_frame": last,
        "frames": frame_count,
        "points_per_frame": points,
        "interval_s": status["record"]["interval_s"],
        "sample_rate_hz": (1.0 / x_increment) if x_increment else None,
        "files": record["files"],
        "resumed": resume_capture_id is not None,
        "resume_from_frame": resume_from,
    }

def capture_digital(
    scope: DS1104Z,
    store: CaptureStore,
    request: DigitalCaptureRequest,
    *,
    log: Callable[[str], None] | None = None,
) -> dict:
    """Capture one or two digital groups from the same stopped snapshot."""
    sources = request.target_sources()
    if int(request.retries) < 0:
        raise ValidationError("retries 必须 >= 0")
    if not math.isfinite(float(request.wait_timeout)) or request.wait_timeout <= 0:
        raise ValidationError("wait_timeout 必须是正数")
    if request.chunk_points is not None and int(request.chunk_points) < 1:
        raise ValidationError("chunk_points 必须 > 0")
    la = scope.la_status()
    if not la.get("state"):
        raise ValidationError("数字采集要求 LA 已开启")
    displayed = {
        item.get("channel")
        for item in la.get("digital") or []
        if item.get("display")
    }
    missing = [source for source in sources if source not in displayed]
    if missing:
        raise ValidationError(
            f"数字通道未显示: {', '.join(missing)}；请先 "
            "scope_digital_channel_config(display=true)"
        )
    if request.acquire:
        scope.single()
        state = scope.wait_for_stop(request.wait_timeout)
        if log:
            log(f"trigger complete: {state}")
    else:
        scope.stop()
        time.sleep(0.25)

    group_id = datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
    captures: list[dict] = []
    for source in sources:
        if log:
            log(
                f"capture {group_id} {source} RAW max_points={request.max_points}"
            )
        waveform = scope.digital_capture(
            source,
            start=request.start,
            stop=request.stop,
            max_points=request.max_points,
            chunk_points=request.chunk_points,
            retries=request.retries,
            force_stop=False,
            log=log,
        )
        record = store.save_digital(
            waveform,
            group_id=group_id,
            note=request.note,
            save_csv=request.save_csv,
        )
        summary = waveform.summary(
            include_preview=request.include_preview,
            preview_points=request.preview_points,
        )
        summary["capture_id"] = record["capture_id"]
        summary["group_id"] = group_id
        summary["files"] = record["files"]
        captures.append(summary)

    result: dict = {
        "ok": True,
        "group_id": group_id,
        "trigger_state": scope.trigger_state(),
        "captures": captures,
    }
    if len(captures) == 1:
        result["capture"] = captures[0]
    return result


def capture_channels(
    scope: DS1104Z,
    store: CaptureStore,
    request: CaptureRequest,
    *,
    log: Callable[[str], None] | None = None,
) -> dict:
    """Capture one or more channels, save all samples, optionally analyze."""
    if int(request.retries) < 0:
        raise ValidationError("retries 必须 >= 0")
    if not math.isfinite(float(request.wait_timeout)) or request.wait_timeout <= 0:
        raise ValidationError("wait_timeout 必须是正数")
    if request.chunk_points is not None and int(request.chunk_points) < 1:
        raise ValidationError("chunk_points 必须 > 0")
    targets = request.target_channels()
    operations = parse_operations(request.analysis_operations) if request.analyze else []
    mode_text = request.mode.strip().upper()

    if request.acquire:
        scope.single()
        state = scope.wait_for_stop(request.wait_timeout)
        if log:
            log(f"trigger complete: {state}")
    elif mode_text == "RAW":
        # RAW reads are only valid on stopped data; stop once for the group.
        scope.stop()
        time.sleep(0.25)

    group_id = datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
    captures: list[dict] = []
    for channel in targets:
        if log:
            log(
                f"capture {group_id} CH{channel} mode={request.mode} "
                f"format={request.data_format} max_points={request.max_points}"
            )
        waveform = scope.capture(
            channel,
            mode=request.mode,
            data_format=request.data_format,
            start=request.start,
            stop=request.stop,
            max_points=request.max_points,
            chunk_points=request.chunk_points,
            retries=request.retries,
            force_stop=False,
            log=log,
        )
        record = store.save(
            waveform,
            group_id=group_id,
            note=request.note,
            save_csv=request.save_csv,
        )
        summary = waveform.summary(
            include_preview=request.include_preview,
            preview_points=request.preview_points,
        )
        summary["capture_id"] = record["capture_id"]
        summary["group_id"] = group_id
        summary["files"] = record["files"]
        if request.analyze:
            analysis = analyze_waveform(waveform, operations)
            analysis_path = store.save_analysis(record["capture_id"], analysis)
            summary["analysis"] = analysis
            summary["files"]["analysis_json"] = analysis_path
        captures.append(summary)

    raw_snapshot = request.mode.strip().upper() == "RAW"
    return {
        "ok": True,
        "group_id": group_id,
        "trigger_state": scope.trigger_state(),
        "snapshot": raw_snapshot,
        "snapshot_note": (
            "RAW 多通道来自同一停止/触发快照"
            if raw_snapshot
            else "NORMAL/MAX 多通道逐通道读取，不保证同一次快照"
        ),
        "captures": captures,
    }


_SPI_ROLE_ALIASES = {
    "sclk": "sclk",
    "clk": "sclk",
    "clock": "sclk",
    "mosi": "mosi",
    "data": "mosi",
    "miso": "miso",
    "cs": "cs",
    "ss": "cs",
    "select": "cs",
}


def _normalize_spi_roles(roles: list[str], count: int) -> list[str]:
    if len(roles) != count:
        raise ValidationError(
            f"spi_roles 数量必须与 capture_ids 一致（{count} 个）"
        )
    normalized: list[str] = []
    for role in roles:
        key = _SPI_ROLE_ALIASES.get(str(role).strip().lower())
        if key is None:
            raise ValidationError(
                "spi_roles 只能是 SCLK/MOSI/MISO/CS"
            )
        normalized.append(key)
    if len(set(normalized)) != len(normalized):
        raise ValidationError("spi_roles 不能重复")
    if "sclk" not in normalized or "mosi" not in normalized:
        raise ValidationError("spi_roles 至少需要 SCLK 和 MOSI")
    return normalized


def decode_capture(
    store: CaptureStore,
    protocol: str,
    capture_ids: list[str],
    *,
    baud: float = 115200.0,
    data_bits: int = 8,
    parity: str = "NONE",
    stop_bits: float = 1.0,
    polarity: str = "NORMAL",
    address_bits: int = 7,
    cpol: int = 0,
    cpha: int = 0,
    bit_order: str = "MSB",
    word_bits: int = 8,
    cs_active_low: bool = True,
    threshold: float | None = None,
    max_events: int = 100_000,
    spi_roles: list[str] | None = None,
    thresholds: list[float | None] | None = None,
    start: int | None = None,
    stop: int | None = None,
) -> dict:
    """Decode UART/I2C/SPI from saved RAW analog captures, in software."""
    name = str(protocol).strip().lower()
    if name in ("uart", "rs232"):
        expected = 1
    elif name in ("i2c", "iic"):
        expected = 2
    elif name == "spi":
        expected = 2
        if len(capture_ids) not in (2, 3, 4):
            raise ValidationError(
                "SPI 需要 2..4 个 capture：SCLK、MOSI、可选 MISO、可选 CS"
            )
    else:
        raise ValidationError("protocol 只能是 uart/i2c/spi")
    if spi_roles is not None and name != "spi":
        raise ValidationError("spi_roles 只适用于 SPI 解码")
    if name in ("uart", "rs232", "i2c", "iic") and len(capture_ids) != expected:
        raise ValidationError(f"{name} 需要 {expected} 个 capture")
    if thresholds is not None and len(thresholds) != len(capture_ids):
        raise ValidationError(
            "thresholds 数量必须与 capture_ids 一致；None 表示自动阈值"
        )
    getter = getattr(store, "get", None)
    metas = (
        [getter(capture_id) for capture_id in capture_ids]
        if getter is not None
        else None
    )
    kinds = [
        (meta or {}).get("kind") if meta is not None else None
        for meta in (metas or [])
    ]
    digital_flags = [kind == "digital" for kind in kinds]
    digital = bool(digital_flags) and all(digital_flags)
    if any(digital_flags) and not digital:
        raise ValidationError("不能在同一次软件解码中混合模拟与数字采集")
    if digital:
        if threshold is not None or (
            thresholds is not None and any(value is not None for value in thresholds)
        ):
            raise ValidationError(
                "数字采集本身就是逻辑电平，不需要 threshold/thresholds"
            )
        loader = getattr(store, "load_digital", None)
        if loader is None:
            raise ValidationError("当前存储不支持读取数字采集")
        waveforms = [loader(capture_id) for capture_id in capture_ids]
    else:
        waveforms = [store.load_waveform(capture_id) for capture_id in capture_ids]
    points = {waveform.points for waveform in waveforms}
    if len(points) != 1:
        raise ValidationError("参与解码的 capture 点数不一致")
    starts = {waveform.start_point for waveform in waveforms}
    stops = {waveform.stop_point for waveform in waveforms}
    if len(starts) != 1 or len(stops) != 1:
        raise ValidationError(
            "参与解码的 capture 时间窗口不一致；请使用同一次多通道采集"
        )
    rates = {round(waveform.sample_rate_hz, 6) for waveform in waveforms}
    if len(rates) != 1:
        raise ValidationError("参与解码的 capture 采样率不一致")
    if len(waveforms) > 1:
        if metas is None:
            raise ValidationError("无法验证多通道同步：store 不支持元数据查询")
        groups = [meta.get("group_id") for meta in metas]
        if any(group is None for group in groups) or len(set(groups)) != 1:
            raise ValidationError(
                "参与解码的 capture 必须来自同一采集组（group_id 缺失或不一致）"
            )
        idns = {meta.get("idn") for meta in metas if meta.get("idn")}
        if len(idns) > 1:
            raise ValidationError("参与解码的 capture 来自不同仪器")
        origins = [
            waveform.preamble.get("x_origin") for waveform in waveforms
        ]
        if any(origin is None for origin in origins):
            raise ValidationError("参与解码的 capture 缺少时间原点 x_origin")
        if max(float(o) for o in origins) - min(float(o) for o in origins) > 1e-9:
            raise ValidationError(
                "参与解码的 capture 时间原点不一致；请使用同一次多通道采集"
            )
    rate = waveforms[0].sample_rate_hz
    if rate <= 0:
        raise ValidationError("capture 采样率无效")

    total_points = waveforms[0].points
    start_index = 0 if start is None else int(start)
    stop_index = total_points if stop is None else int(stop)
    if start_index < 0 or stop_index > total_points or start_index >= stop_index:
        raise ValidationError(
            f"解码区间必须在 0..{total_points} 且 start < stop"
        )

    def signal(waveform) -> np.ndarray:
        if digital:
            bits = waveform.channel_bits(waveform.channel_number)
            return np.asarray(bits, dtype=float)[start_index:stop_index]
        return waveform.volts[start_index:stop_index]

    if name in ("uart", "rs232"):
        uart_threshold = (
            0.5
            if digital
            else (thresholds[0] if thresholds is not None else threshold)
        )
        decoded = decode_uart(
            signal(waveforms[0]),
            rate,
            UartConfig(
                baud=baud,
                data_bits=data_bits,
                parity=parity,
                stop_bits=stop_bits,
                polarity=polarity,
                threshold=uart_threshold,
                max_events=max_events,
            ),
        )
    elif name in ("i2c", "iic"):
        decoded = decode_i2c(
            signal(waveforms[0]),
            signal(waveforms[1]),
            rate,
            I2cConfig(
                address_bits=address_bits,
                threshold=0.5 if digital else threshold,
                scl_threshold=(
                    None
                    if digital
                    else (thresholds[0] if thresholds is not None else None)
                ),
                sda_threshold=(
                    None
                    if digital
                    else (thresholds[1] if thresholds is not None else None)
                ),
                max_events=max_events,
            ),
        )
    else:
        if spi_roles is None:
            roles = ["sclk", "mosi"]
            if len(waveforms) >= 3:
                roles.append("miso")
            if len(waveforms) >= 4:
                roles.append("cs")
        else:
            roles = _normalize_spi_roles(spi_roles, len(waveforms))
        by_role = {
            role: (waveform, index)
            for index, (role, waveform) in enumerate(zip(roles, waveforms))
        }

        def role_signal(role: str) -> np.ndarray:
            return signal(by_role[role][0])

        def role_threshold(role: str) -> float | None:
            if digital or thresholds is None:
                return None
            return thresholds[by_role[role][1]]

        decoded = decode_spi(
            role_signal("sclk"),
            role_signal("mosi"),
            rate,
            SpiConfig(
                cpol=cpol,
                cpha=cpha,
                bit_order=bit_order,
                word_bits=word_bits,
                cs_active_low=cs_active_low,
                threshold=0.5 if digital else threshold,
                sclk_threshold=role_threshold("sclk"),
                mosi_threshold=role_threshold("mosi"),
                miso_threshold=(
                    role_threshold("miso") if "miso" in by_role else None
                ),
                cs_threshold=role_threshold("cs") if "cs" in by_role else None,
                max_events=max_events,
            ),
            miso=role_signal("miso") if "miso" in by_role else None,
            cs=role_signal("cs") if "cs" in by_role else None,
        )
    first = waveforms[0]
    preamble = first.preamble
    x_origin = float(preamble.get("x_origin") or 0.0)
    x_reference = float(preamble.get("x_reference") or 0.0)
    x_increment = float(
        getattr(first, "x_increment", 0.0)
        or preamble.get("x_increment")
        or 0.0
    )

    def absolute_time(index: int) -> float:
        return x_origin + (
            first.start_point - 1 + start_index + int(index) - x_reference
        ) * x_increment

    decoded["time_origin_s"] = absolute_time(0)
    decoded["time_basis"] = "relative_to_first_sample"
    decoded["decode_start"] = start_index
    decoded["decode_stop"] = stop_index
    decoded["decode_points"] = stop_index - start_index
    for frame in decoded.get("frames", []):
        frame["absolute_time_s"] = absolute_time(frame["start_index"])
    for event in decoded.get("events", []):
        event["absolute_time_s"] = absolute_time(event["index"])
    for transaction in decoded.get("transactions", []):
        if transaction.get("start_index") is not None:
            transaction["absolute_start_time_s"] = absolute_time(
                transaction["start_index"]
            )
        if transaction.get("stop_index") is not None:
            transaction["absolute_stop_time_s"] = absolute_time(
                transaction["stop_index"]
            )
        for item in transaction.get("data", []):
            if item.get("index") is not None:
                item["absolute_time_s"] = absolute_time(item["index"])
    for word in decoded.get("words", []):
        word["absolute_time_s"] = absolute_time(word["index"])
    decoded["captures"] = [
        {
            "capture_id": capture_id,
            "kind": "digital" if digital else "analog",
            "source": getattr(waveform, "source", None),
            "channel": getattr(waveform, "channel", None),
            "points": waveform.points,
            "sample_rate_hz": waveform.sample_rate_hz,
        }
        for capture_id, waveform in zip(capture_ids, waveforms)
    ]
    return decoded
