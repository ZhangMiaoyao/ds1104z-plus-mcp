"""Capture storage: one directory per capture plus an atomic JSON index.

Layout::

    captures/
      index.json
      20261207_153000_123_CH1/
        voltage.npy        float32 volts, one value per sample
        codes.npy          original ADC codes (BYTE or WORD), if applicable
        meta.json          preamble, scaling, stats, paths
        waveform.csv       optional, generated on demand
        analysis.json      optional analysis result
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Any

import numpy as np

from .errors import ValidationError
from .storage_schema import normalize_meta
from .waveform import DigitalWaveform, Waveform

_CAPTURE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


def _atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}."
        f"{uuid.uuid4().hex[:8]}.tmp"
    )
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, path)


def _synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class CaptureStore:
    """Persist and retrieve full-resolution captures."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._index_path = self.root / "index.json"
        self._index_lock_path = self.root / ".index.lock"
        self._lock = threading.RLock()
        self._file_lock_depth = threading.local()
        # Leases held across several calls (new frame-stack download).
        self._capture_leases: dict[str, ExitStack] = {}

    # -- paths -------------------------------------------------------------

    def capture_dir(self, capture_id: str) -> Path:
        if not _CAPTURE_ID.match(capture_id or ""):
            raise ValidationError(f"非法 capture_id: {capture_id!r}")
        path = (self.root / capture_id).resolve()
        if path.parent != self.root:
            raise ValidationError(f"capture_id 越界: {capture_id!r}")
        return path

    # -- index -------------------------------------------------------------

    @_synchronized
    def _read_index(self) -> dict:
        with self._index_file_lock():
            if self._index_path.exists():
                try:
                    data = json.loads(self._index_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and isinstance(data.get("captures"), list):
                        return data
                except (OSError, json.JSONDecodeError):
                    pass
            return self.rebuild_index()

    @contextmanager
    def _file_lock(self, path: Path, key: str, timeout: float = 10.0):
        try:
            timeout = float(timeout)
        except (TypeError, ValueError) as exc:
            raise ValidationError("文件锁 timeout 必须是数字") from exc
        if not math.isfinite(timeout) or timeout < 0:
            raise ValidationError("文件锁 timeout 必须是非负有限值")
        depths = getattr(self._file_lock_depth, "depths", None)
        if depths is None:
            depths = {}
            self._file_lock_depth.depths = depths
        depth = depths.get(key, 0)
        if depth:
            depths[key] = depth + 1
            try:
                yield
            finally:
                depths[key] -= 1
            return
        with open(path, "a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    deadline = time.monotonic() + timeout
                    while True:
                        try:
                            handle.seek(0)
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                            break
                        except OSError:
                            if time.monotonic() > deadline:
                                raise ValidationError(f"{key} 文件锁超时")
                            time.sleep(0.05)
                else:
                    import fcntl

                    deadline = time.monotonic() + timeout
                    while True:
                        try:
                            fcntl.flock(
                                handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB
                            )
                            break
                        except OSError:
                            if time.monotonic() > deadline:
                                raise ValidationError(f"{key} 文件锁超时")
                            time.sleep(0.05)
                depths[key] = 1
                yield
            finally:
                depths[key] = 0
                try:
                    if os.name == "nt":
                        import msvcrt

                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass

    @contextmanager
    def _index_file_lock(self):
        with self._file_lock(self._index_lock_path, "索引"):
            yield

    def lock_capture(self, capture_id: str, timeout: float = 10.0):
        """Exclusive cross-process lease for one capture directory.

        Used by long-capture resume/download so two processes cannot write the
        same ``frames.npy`` or checkpoint concurrently.  Reentrant within one
        thread; readers of the index are not blocked.
        """
        try:
            timeout = float(timeout)
        except (TypeError, ValueError) as exc:
            raise ValidationError("capture lease timeout 必须是数字") from exc
        if not math.isfinite(timeout) or timeout < 0:
            raise ValidationError("capture lease timeout 必须是非负有限值")
        directory = self.capture_dir(capture_id)
        if not directory.is_dir():
            raise ValidationError(f"采集目录不存在: {capture_id!r}")
        return self._file_lock(
            directory / ".capture.lock", f"采集 {capture_id}", timeout=timeout
        )

    def hold_capture_lease(self, capture_id: str) -> None:
        """Acquire a capture lease and keep it until release_capture_lease."""
        if capture_id in self._capture_leases:
            return
        stack = ExitStack()
        try:
            stack.enter_context(self.lock_capture(capture_id))
        except Exception:
            stack.close()
            raise
        self._capture_leases[capture_id] = stack

    def held_capture_leases(self) -> set[str]:
        return set(self._capture_leases)

    def release_capture_lease(self, capture_id: str) -> None:
        stack = self._capture_leases.pop(capture_id, None)
        if stack is not None:
            stack.close()

    @_synchronized
    def rebuild_index(self) -> dict:
        with self._index_file_lock():
            captures: list[dict] = []
            for meta_path in self.root.glob("*/meta.json"):
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                captures.append(self._index_entry(meta))
            captures.sort(key=lambda item: item.get("created_at") or "", reverse=True)
            index = {
                "version": 1,
                "updated_at": datetime.now().isoformat(),
                "captures": captures,
            }
            _atomic_json(self._index_path, index)
            return index

    @staticmethod
    def _index_entry(meta: dict) -> dict:
        return {
            "capture_id": meta.get("capture_id"),
            "created_at": meta.get("created_at"),
            "kind": meta.get("kind", "analog"),
            "source": meta.get("source") or (
                f"CH{meta.get('channel')}" if meta.get("channel") else None
            ),
            "channel": meta.get("channel"),
            "points": meta.get("points"),
            "group_id": meta.get("group_id"),
            "note": meta.get("note"),
            "stats": meta.get("stats"),
            "directory": meta.get("capture_id"),
        }

    def _append_index(self, meta: dict) -> None:
        with self._index_file_lock():
            index = self._read_index()
            captures = [
                item
                for item in index.get("captures", [])
                if item.get("capture_id") != meta.get("capture_id")
            ]
            captures.append(self._index_entry(meta))
            captures.sort(key=lambda item: item.get("created_at") or "", reverse=True)
            index["captures"] = captures
            index["updated_at"] = datetime.now().isoformat()
            _atomic_json(self._index_path, index)

    # -- save --------------------------------------------------------------

    def _new_capture_id(self, channel: int | str, timestamp: datetime) -> str:
        stamp = timestamp.strftime("%Y%m%d_%H%M%S_%f")[:-3]
        if isinstance(channel, str):
            label = channel.strip().upper()
        else:
            label = f"CH{int(channel)}"
        if not label or not re.fullmatch(r"[A-Z0-9]+", label):
            raise ValidationError(f"非法采集标签: {channel!r}")
        base = f"{stamp}_{label}"
        candidate = base
        suffix = 1
        while (self.root / candidate).exists():
            suffix += 1
            candidate = f"{base}_{suffix}"
        return candidate

    def _reserve_capture_dir(
        self, channel: int | str, timestamp: datetime
    ) -> tuple[str, Path]:
        for _ in range(100):
            capture_id = self._new_capture_id(channel, timestamp)
            directory = self.capture_dir(capture_id)
            try:
                directory.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                continue
            return capture_id, directory
        raise ValidationError("无法分配唯一采集目录")

    def save(
        self,
        waveform: Waveform,
        *,
        group_id: str | None = None,
        note: str | None = None,
        save_csv: bool = False,
        save_codes: bool = True,
    ) -> dict:
        with self._lock:
            capture_id, directory = self._reserve_capture_dir(
                waveform.channel, waveform.captured_at
            )

            voltage_path = directory / "voltage.npy"
            np.save(voltage_path, waveform.volts.astype(np.float32))

            codes_name = None
            if save_codes and waveform.codes is not None:
                codes_name = "codes.npy"
                np.save(directory / codes_name, waveform.codes)

            csv_name = None
            if save_csv:
                csv_name = "waveform.csv"
                self._write_csv(directory / csv_name, waveform)

            meta = {
                "schema_version": 1,
                "capture_id": capture_id,
                "group_id": group_id,
                "created_at": waveform.captured_at.isoformat(timespec="milliseconds"),
                "host": waveform.host,
                "idn": waveform.idn,
                "channel": waveform.channel,
                "mode": waveform.mode,
                "data_format": waveform.data_format,
                "start_point": waveform.start_point,
                "stop_point": waveform.stop_point,
                "points": waveform.points,
                "preamble": waveform.preamble,
                "stats": waveform.stats(),
                "scaling": {
                    "voltage": "volts = (code - y_origin - y_reference) * y_increment",
                    "time": "t = x_origin + (zero_based_index - x_reference) * x_increment",
                },
                "files": {
                    "voltage_npy": "voltage.npy",
                    "codes_npy": codes_name,
                    "csv": csv_name,
                    "metadata_json": "meta.json",
                },
                "note": note,
            }
            _atomic_json(directory / "meta.json", meta)
            self._append_index(meta)
            return self._decorate(meta)

    def save_digital(
        self,
        waveform: DigitalWaveform,
        *,
        group_id: str | None = None,
        note: str | None = None,
        save_csv: bool = False,
    ) -> dict:
        """Persist a digital RAW capture (one byte per sample, 8 channels)."""
        with self._lock:
            capture_id, directory = self._reserve_capture_dir(
                waveform.source, waveform.captured_at
            )

            np.save(directory / "bitmap.npy", waveform.bitmap)
            csv_name = None
            if save_csv:
                csv_name = "digital.csv"
                self._write_digital_csv(directory / csv_name, waveform)

            meta = {
                "schema_version": 1,
                "kind": "digital",
                "capture_id": capture_id,
                "group_id": group_id,
                "created_at": waveform.captured_at.isoformat(timespec="milliseconds"),
                "host": waveform.host,
                "idn": waveform.idn,
                "source": waveform.source,
                "channel": waveform.channel_number,
                "group_base": waveform.group_base,
                "group": waveform.group_sources,
                "mode": waveform.mode,
                "data_format": waveform.data_format,
                "start_point": waveform.start_point,
                "stop_point": waveform.stop_point,
                "points": waveform.points,
                "sample_rate_hz": waveform.sample_rate_hz,
                "x_increment": waveform.x_increment,
                "xinc_source": waveform.xinc_source,
                "preamble": waveform.preamble,
                "stats": {
                    "kind": "digital",
                    "channels": waveform.channel_states(),
                },
                "scaling": {
                    "bitmap": "one byte per sample; bit7..bit0 = group high..low",
                    "time": "t = x_origin + (zero_based_index - x_reference) * x_increment",
                },
                "files": {
                    "bitmap_npy": "bitmap.npy",
                    "csv": csv_name,
                    "metadata_json": "meta.json",
                },
                "note": note,
            }
            _atomic_json(directory / "meta.json", meta)
            self._append_index(meta)
            return self._decorate(meta)

    def create_frame_stack(
        self,
        source: str,
        kind: str,
        frame_count: int,
        points_per_frame: int,
        *,
        dtype: str = "float32",
        group_id: str | None = None,
        note: str | None = None,
        start_frame: int = 1,
        end_frame: int | None = None,
        lease: bool = False,
    ) -> tuple[str, Path, np.ndarray]:
        """Create a frame-stack .npy and return (capture_id, directory, memmap).

        ``lease=True`` acquires ``.capture.lock`` before the partial capture is
        published in the index, and keeps it until
        ``release_capture_lease(capture_id)``.  A new download must use this so
        another process cannot discover and resume the half-written stack.
        """
        if frame_count < 1 or points_per_frame < 1:
            raise ValidationError("frame_count / points_per_frame 必须大于 0")
        with self._lock:
            capture_id, directory = self._reserve_capture_dir(
                f"{source}REC", datetime.now()
            )
            lease_stack: ExitStack | None = None
            if lease:
                lease_stack = ExitStack()
                try:
                    lease_stack.enter_context(self.lock_capture(capture_id))
                except Exception:
                    lease_stack.close()
                    raise
            try:
                path = directory / "frames.npy"
                array = np.lib.format.open_memmap(
                    path,
                    mode="w+",
                    dtype=np.dtype(dtype),
                    shape=(int(frame_count), int(points_per_frame)),
                )
                meta = {
                    "schema_version": 1,
                    "kind": kind,
                    "capture_id": capture_id,
                    "group_id": group_id,
                    "created_at": datetime.now().isoformat(timespec="milliseconds"),
                    "source": source,
                    "mode": "RECORD",
                    "frame_count": int(frame_count),
                    "points_per_frame": int(points_per_frame),
                    "dtype": str(np.dtype(dtype)),
                    "start_frame": int(start_frame),
                    "end_frame": (
                        int(end_frame)
                        if end_frame is not None
                        else int(start_frame) + int(frame_count) - 1
                    ),
                    "complete": False,
                    "progress": {"next_frame": int(start_frame)},
                    "files": {
                        "frames_npy": "frames.npy",
                        "metadata_json": "meta.json",
                    },
                    "note": note,
                }
                _atomic_json(directory / "meta.json", meta)
                # Register the partial capture immediately so it can be found
                # (and resumed) even if the download process is interrupted.
                # finalize_frame_stack replaces this index entry.
                self._append_index(meta)
            except Exception:
                if lease_stack is not None:
                    lease_stack.close()
                raise
            if lease_stack is not None:
                self._capture_leases[capture_id] = lease_stack
            return capture_id, directory, array

    def update_frame_metadata(
        self,
        capture_id: str,
        *,
        interval_s: float | None = None,
        sample_rate_hz: float | None = None,
        x_increment: float | None = None,
        preamble: dict | None = None,
        host: str | None = None,
        idn: str | None = None,
    ) -> dict:
        """Persist the acquisition signature as soon as the first frame is read.

        Resume relies on interval/sample-rate/preamble being present even when
        the download is interrupted before finalize.
        """
        with self._lock:
            directory = self.capture_dir(capture_id)
            meta_path = directory / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if interval_s is not None:
                meta["interval_s"] = float(interval_s)
            if sample_rate_hz is not None:
                meta["sample_rate_hz"] = float(sample_rate_hz)
            if x_increment is not None:
                meta["x_increment"] = float(x_increment)
            if preamble is not None:
                meta["preamble"] = preamble
            if host is not None:
                meta["host"] = host
            if idn is not None:
                meta["idn"] = idn
            _atomic_json(meta_path, meta)
            return meta

    @_synchronized
    def finalize_frame_stack(
        self,
        capture_id: str,
        *,
        interval_s: float | None,
        frame_period_est_s: float | None,
        record_elapsed_s: float | None,
        x_increment: float | None,
        x_origin: float | None,
        x_reference: float | None,
        preamble: dict | None,
        host: str = "",
        idn: str | None = None,
        stats: dict | None = None,
    ) -> dict:
        directory = self.capture_dir(capture_id)
        meta_path = directory / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.update(
            {
                "interval_s": interval_s,
                "frame_period_est_s": frame_period_est_s,
                "record_elapsed_s": record_elapsed_s,
                "sample_rate_hz": (1.0 / x_increment) if x_increment else None,
                "x_increment": x_increment,
                "x_origin": x_origin,
                "x_reference": x_reference,
                "preamble": preamble,
                "host": host,
                "idn": idn,
                "stats": stats,
                "complete": True,
                "progress": {
                    "next_frame": int(meta.get("start_frame") or 1)
                    + int(meta.get("frame_count") or 0)
                },
            }
        )
        _atomic_json(meta_path, meta)
        self._append_index(meta)
        return self._decorate(meta)

    @_synchronized
    def update_frame_progress(self, capture_id: str, next_frame: int) -> dict:
        """Persist the next frame to fetch so an interrupted download can resume."""
        with self._lock:
            directory = self.capture_dir(capture_id)
            meta_path = directory / "meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["progress"] = {"next_frame": int(next_frame)}
            _atomic_json(meta_path, meta)
            return meta

    def open_frame_stack(self, capture_id: str) -> np.ndarray:
        """Open an existing frames.npy in read/write memmap mode."""
        directory = self.capture_dir(capture_id)
        path = directory / "frames.npy"
        if not path.exists():
            raise ValidationError(f"采集没有帧栈文件: {capture_id}")
        return np.load(path, mmap_mode="r+")

    # -- read --------------------------------------------------------------

    def _decorate(self, meta: dict) -> dict:
        capture_id = meta.get("capture_id")
        directory = self.capture_dir(str(capture_id)) if capture_id else self.root
        files = meta.get("files") or {}
        absolute = {
            key: (str(directory / name) if name else None)
            for key, name in files.items()
        }
        return {
            **meta,
            "directory": str(directory),
            "files": absolute,
        }

    @staticmethod
    def _validate_meta(meta: dict, capture_id: str) -> None:
        """Compatibility wrapper around the read-side v1 codec."""
        normalize_meta(meta, capture_id)

    def get(self, capture_id: str) -> dict:
        directory = self.capture_dir(capture_id)
        meta_path = directory / "meta.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"采集不存在: {capture_id}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        normalize_meta(meta, capture_id)
        return self._decorate(meta)

    def list(self, *, limit: int = 50, group_id: str | None = None) -> dict:
        limit = int(limit)
        if not 0 <= limit <= 1000:
            raise ValidationError("limit 必须在 0..1000")
        index = self._read_index()
        captures = index.get("captures", [])
        if group_id:
            captures = [item for item in captures if item.get("group_id") == group_id]
        total = len(captures)
        return {
            "directory": str(self.root),
            "count": total,
            "captures": captures[:limit],
        }

    def load_waveform(self, capture_id: str) -> Waveform:
        meta = self.get(capture_id)
        voltage_path = Path(meta["files"]["voltage_npy"])
        if not voltage_path.exists():
            raise FileNotFoundError(f"电压数据不存在: {voltage_path}")
        volts = np.load(voltage_path, mmap_mode="r")
        if volts.ndim != 1 or int(volts.size) != int(meta["points"]):
            raise ValidationError(
                f"voltage.npy 形状 {volts.shape} 与 meta.points {meta['points']} 不一致"
            )
        codes = None
        codes_name = meta["files"].get("codes_npy")
        if codes_name and Path(codes_name).exists():
            codes = np.load(codes_name, mmap_mode="r")
            if codes.shape != volts.shape:
                raise ValidationError(
                    f"codes.npy 形状 {codes.shape} 与 voltage.npy {volts.shape} 不一致"
                )
        return Waveform(
            channel=int(meta["channel"]),
            mode=str(meta["mode"]),
            data_format=str(meta["data_format"]),
            start_point=int(meta["start_point"]),
            stop_point=int(meta["stop_point"]),
            preamble=meta["preamble"],
            volts=volts,
            codes=codes,
            host=meta.get("host") or "",
            idn=meta.get("idn"),
            captured_at=datetime.fromisoformat(meta["created_at"]),
        )

    def read_slice(
        self,
        capture_id: str,
        *,
        start: int = 0,
        count: int = 100,
        include_time: bool = True,
        include_codes: bool = True,
    ) -> dict:
        meta = self.get(capture_id)
        if meta.get("kind") in ("digital-record", "analog-record"):
            raise ValidationError(
                "帧栈请用 scope_read_recorded_frame 或直接读取 frames.npy"
            )
        if meta.get("kind") == "digital":
            return self._read_digital_slice(
                meta,
                capture_id,
                start=start,
                count=count,
                include_time=include_time,
                include_codes=include_codes,
            )
        data = np.load(meta["files"]["voltage_npy"], mmap_mode="r")
        if data.ndim != 1 or int(data.size) != int(meta["points"]):
            raise ValidationError(
                f"voltage.npy 形状 {data.shape} 与 meta.points {meta['points']} 不一致"
            )
        total = int(data.size)
        first = max(0, int(start))
        amount = min(max(0, int(count)), max(0, total - first))
        result: dict = {
            "capture_id": capture_id,
            "total_points": total,
            "start": first,
            "count": amount,
            "stats": meta.get("stats"),
        }
        if include_time:
            preamble = meta["preamble"]
            indices = np.arange(
                int(meta["start_point"]) - 1 + first,
                int(meta["start_point"]) - 1 + first + amount,
                dtype=np.float64,
            )
            times = (
                float(preamble["x_origin"])
                + (indices - float(preamble["x_reference"]))
                * float(preamble["x_increment"])
            )
            result["time_s"] = [float(value) for value in times]
        result["voltage_v"] = [float(value) for value in data[first : first + amount]]
        if include_codes:
            codes_name = meta["files"].get("codes_npy")
            if codes_name and Path(codes_name).exists():
                codes = np.load(codes_name, mmap_mode="r")
                if codes.shape != data.shape:
                    raise ValidationError(
                        f"codes.npy 形状 {codes.shape} 与 voltage.npy {data.shape} 不一致"
                    )
                result["code"] = [int(value) for value in codes[first : first + amount]]
        return result

    @staticmethod
    def _read_digital_slice(
        meta: dict,
        capture_id: str,
        *,
        start: int,
        count: int,
        include_time: bool,
        include_codes: bool,
    ) -> dict:
        bitmap = np.load(meta["files"]["bitmap_npy"], mmap_mode="r")
        if bitmap.ndim != 1 or int(bitmap.size) != int(meta["points"]):
            raise ValidationError(
                f"bitmap.npy 形状 {bitmap.shape} 与 meta.points {meta['points']} 不一致"
            )
        total = int(bitmap.size)
        first = max(0, int(start))
        amount = min(max(0, int(count)), max(0, total - first))
        chunk = bitmap[first : first + amount]
        preamble = meta["preamble"]
        x_increment = float(meta["x_increment"])
        result: dict = {
            "capture_id": capture_id,
            "kind": "digital",
            "source": meta.get("source"),
            "group": meta.get("group"),
            "total_points": total,
            "start": first,
            "count": amount,
            "stats": meta.get("stats"),
        }
        if include_time:
            indices = np.arange(
                int(meta["start_point"]) - 1 + first,
                int(meta["start_point"]) - 1 + first + amount,
                dtype=np.float64,
            )
            times = (
                float(preamble["x_origin"])
                + (indices - float(preamble["x_reference"])) * x_increment
            )
            result["time_s"] = [float(value) for value in times]
        result["bitmap_hex"] = [f"{int(value):02x}" for value in chunk]
        group = meta.get("group") or [meta.get("source")]
        if include_codes and amount:
            if amount <= 2000:
                result["channels"] = {
                    name: [int(value) for value in ((chunk >> offset) & 1)]
                    for offset, name in enumerate(group)
                }
            else:
                result["channels_note"] = (
                    "单次解码最多返回 2000 点；更多请读取 bitmap.npy 或导出 CSV"
                )
        return result

    def load_digital(self, capture_id: str) -> DigitalWaveform:
        meta = self.get(capture_id)
        if meta.get("kind") != "digital":
            raise ValidationError(f"{capture_id} 不是数字通道采集")
        bitmap = np.load(meta["files"]["bitmap_npy"], mmap_mode="r")
        if bitmap.ndim != 1 or int(bitmap.size) != int(meta["points"]):
            raise ValidationError(
                f"bitmap.npy 形状 {bitmap.shape} 与 meta.points {meta['points']} 不一致"
            )
        return DigitalWaveform(
            source=str(meta["source"]),
            mode=str(meta["mode"]),
            data_format="BYTE",
            start_point=int(meta["start_point"]),
            stop_point=int(meta["stop_point"]),
            preamble=meta["preamble"],
            bitmap=bitmap,
            x_increment=float(meta["x_increment"]),
            host=meta.get("host") or "",
            idn=meta.get("idn"),
            captured_at=datetime.fromisoformat(meta["created_at"]),
            xinc_source=str(meta.get("xinc_source") or "acq_srate"),
        )

    # -- CSV ---------------------------------------------------------------

    @staticmethod
    def _write_csv(path: Path, waveform: Waveform, chunk_rows: int = 50_000) -> None:
        count = waveform.points
        with path.open("w", encoding="utf-8", newline="", buffering=1024 * 1024) as handle:
            if waveform.codes is not None:
                handle.write("index,time_s,voltage_v,code\n")
            else:
                handle.write("index,time_s,voltage_v\n")
            for offset in range(0, count, chunk_rows):
                amount = min(chunk_rows, count - offset)
                index = np.arange(offset, offset + amount, dtype=np.int64)
                times = waveform.time_slice(offset, amount)
                volts = waveform.volts[offset : offset + amount]
                if waveform.codes is not None:
                    codes = waveform.codes[offset : offset + amount]
                    table = np.column_stack(
                        (index, times, volts, codes.astype(np.float64))
                    )
                    fmt = ["%d", "%.12g", "%.9g", "%d"]
                else:
                    table = np.column_stack((index, times, volts))
                    fmt = ["%d", "%.12g", "%.9g"]
                np.savetxt(handle, table, delimiter=",", fmt=fmt)

    @staticmethod
    def _write_digital_csv(
        path: Path, waveform: DigitalWaveform, chunk_rows: int = 50_000
    ) -> None:
        names = waveform.group_sources
        with path.open("w", encoding="utf-8", newline="", buffering=1024 * 1024) as handle:
            handle.write("index,time_s," + ",".join(names) + "\n")
            for offset in range(0, waveform.points, chunk_rows):
                amount = min(chunk_rows, waveform.points - offset)
                index = np.arange(offset, offset + amount, dtype=np.int64)
                times = waveform.time_slice(offset, amount)
                chunk = waveform.bitmap[offset : offset + amount]
                columns = [index.astype(np.float64), times]
                for bit in range(8):
                    columns.append(((chunk >> bit) & 1).astype(np.float64))
                table = np.column_stack(columns)
                fmt = ["%d", "%.12g"] + ["%d"] * 8
                np.savetxt(handle, table, delimiter=",", fmt=fmt)

    @_synchronized
    def export_csv(self, capture_id: str) -> dict:
        meta = self.get(capture_id)
        if meta.get("kind") in ("digital-record", "analog-record"):
            raise ValidationError(
                "帧栈不支持单文件 CSV；请逐帧用 scope_read_recorded_frame"
            )
        existing = meta["files"].get("csv")
        if existing and Path(existing).exists():
            return {
                "capture_id": capture_id,
                "csv": str(existing),
                "size_bytes": Path(existing).stat().st_size,
                "generated": False,
            }
        is_digital = meta.get("kind") == "digital"
        path = self.capture_dir(capture_id) / (
            "digital.csv" if is_digital else "waveform.csv"
        )
        if is_digital:
            self._write_digital_csv(path, self.load_digital(capture_id))
        else:
            self._write_csv(path, self.load_waveform(capture_id))
        meta_path = self.capture_dir(capture_id) / "meta.json"
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        raw.setdefault("files", {})["csv"] = path.name
        _atomic_json(meta_path, raw)
        self._append_index(raw)
        return {
            "capture_id": capture_id,
            "csv": str(path),
            "size_bytes": path.stat().st_size,
            "generated": True,
        }

    # -- analysis ----------------------------------------------------------

    @_synchronized
    def save_analysis(self, capture_id: str, analysis: dict) -> str:
        directory = self.capture_dir(capture_id)
        path = directory / "analysis.json"
        _atomic_json(path, analysis)
        meta_path = directory / "meta.json"
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        raw.setdefault("files", {})["analysis_json"] = "analysis.json"
        _atomic_json(meta_path, raw)
        return str(path)

    def get_analysis(self, capture_id: str) -> dict | None:
        path = self.capture_dir(capture_id) / "analysis.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
