"""Waveform capture, scaling and in-memory representation.

Implements the reading procedure from the official MSO1000Z/DS1000Z
Programming Guide, section 2.216 (:WAVeform Commands):

* RAW mode is only valid while the instrument is stopped.
* A single :WAV:DATA? transfer is limited to 250000 points (BYTE),
  125000 points (WORD), or 15625 points (ASCII).
* Deep memory is therefore read in contiguous [:WAV:STAR, :WAV:STOP] chunks
  and concatenated.
* Voltage scaling is (code - yorigin - yreference) * yincrement.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from .errors import (
    ScopeConnectionError,
    ScopeError,
    ScopeTimeoutError,
    ScpiProtocolError,
    ValidationError,
)
from .scpi import ScpiTransportProtocol
from .transport_caps import capabilities_of

# Official per-transfer limits, DS1000Z Programming Guide 2-219.
WAV_CHUNK_LIMIT: dict[str, int] = {
    "BYTE": 250_000,
    "WORD": 125_000,
    "ASC": 15_625,
}

WAV_FORMAT_ALIASES: dict[str, str] = {
    "BYTE": "BYTE",
    "WORD": "WORD",
    "ASCII": "ASC",
    "ASC": "ASC",
}

WAV_MODE_ALIASES: dict[str, str] = {
    "RAW": "RAW",
    "NORMAL": "NORM",
    "NORM": "NORM",
    "MAX": "MAX",
    "MAXIMUM": "MAX",
}

_LOG = Callable[[str], None]


def normalize_channel(channel: int | str) -> int:
    if isinstance(channel, str):
        text = channel.strip().upper()
        if text.startswith("CHAN"):
            text = text[4:]
        elif text.startswith("CH"):
            text = text[2:]
        try:
            channel = int(text)
        except ValueError as exc:
            raise ValidationError(f"无效通道: {channel!r}") from exc
    value = int(channel)
    if not 1 <= value <= 4:
        raise ValidationError("通道必须是 1..4")
    return value


def normalize_digital_source(source: int | str) -> int:
    """Return the digital channel number 0..15 for ``D0``..``D15``."""
    if isinstance(source, str):
        text = source.strip().upper().removeprefix("D")
        try:
            source = int(text)
        except ValueError as exc:
            raise ValidationError(f"无效数字通道: {source!r}") from exc
    value = int(source)
    if not 0 <= value <= 15:
        raise ValidationError("数字通道必须是 0..15 (D0..D15)")
    return value


def normalize_mode(mode: str) -> str:
    try:
        return WAV_MODE_ALIASES[mode.strip().upper()]
    except KeyError as exc:
        raise ValidationError("mode 只能是 RAW / NORMAL / MAX") from exc


def normalize_format(data_format: str) -> str:
    try:
        return WAV_FORMAT_ALIASES[data_format.strip().upper()]
    except KeyError as exc:
        raise ValidationError("data_format 只能是 BYTE / WORD / ASCII") from exc


def parse_preamble(reply: str) -> dict:
    fields = [field.strip() for field in reply.split(",")]
    if len(fields) != 10:
        raise ScpiProtocolError(f"无法解析 :WAV:PRE? 响应: {reply!r}")
    try:
        return {
            "format_code": int(fields[0]),
            "type_code": int(fields[1]),
            "points": int(fields[2]),
            "count": int(fields[3]),
            "x_increment": float(fields[4]),
            "x_origin": float(fields[5]),
            "x_reference": float(fields[6]),
            "y_increment": float(fields[7]),
            "y_origin": float(fields[8]),
            "y_reference": float(fields[9]),
            "raw": reply,
        }
    except ValueError as exc:
        raise ScpiProtocolError(f"无法解析 :WAV:PRE? 响应: {reply!r}") from exc


@dataclass
class Waveform:
    """One captured channel with every requested sample point."""

    channel: int
    mode: str
    data_format: str
    start_point: int
    stop_point: int
    preamble: dict
    volts: np.ndarray
    codes: np.ndarray | None = None
    host: str = ""
    idn: str | None = None
    captured_at: datetime = field(default_factory=datetime.now)

    # -- basic geometry ----------------------------------------------------

    @property
    def points(self) -> int:
        return int(self.volts.size)

    @property
    def x_increment(self) -> float:
        return float(self.preamble["x_increment"])

    @property
    def sample_rate_hz(self) -> float:
        increment = self.x_increment
        return 1.0 / increment if increment else 0.0

    @property
    def duration_s(self) -> float:
        return max(0, self.points - 1) * self.x_increment

    def time_at(self, offset: int) -> float:
        index = self.start_point - 1 + offset
        return float(
            self.preamble["x_origin"]
            + (index - self.preamble["x_reference"]) * self.x_increment
        )

    def time_for_offsets(self, offsets: np.ndarray) -> np.ndarray:
        """Time values for arbitrary 0-based offsets into this capture."""
        indices = self.start_point - 1 + np.asarray(offsets, dtype=np.float64)
        return (
            float(self.preamble["x_origin"])
            + (indices - float(self.preamble["x_reference"])) * self.x_increment
        )

    def time_slice(self, offset: int, count: int) -> np.ndarray:
        return self.time_for_offsets(np.arange(offset, offset + count, dtype=np.int64))

    # -- summaries ---------------------------------------------------------

    def stats(self) -> dict:
        volts = self.volts
        if volts.size == 0:
            return {"points": 0}
        imin = int(np.argmin(volts))
        imax = int(np.argmax(volts))
        vmin = float(volts[imin])
        vmax = float(volts[imax])
        return {
            "points": int(volts.size),
            "duration_s": self.duration_s,
            "sample_rate_hz": self.sample_rate_hz,
            "vmin": vmin,
            "vmax": vmax,
            "vpp": vmax - vmin,
            "vmean": float(np.mean(volts)),
            "vrms": float(np.sqrt(np.mean(np.square(volts)))),
            "vstd": float(np.std(volts)),
            "vmedian": float(np.median(volts)),
            "vmin_index": imin,
            "vmax_index": imax,
            "vmin_time_s": self.time_at(imin),
            "vmax_time_s": self.time_at(imax),
        }

    def preview(self, max_points: int = 500) -> dict:
        count = self.points
        if count <= 0:
            return {"stride": 1, "points": 0, "time_s": [], "voltage_v": []}
        max_points = max(1, min(int(max_points), 20_000))
        stride = max(1, int(np.ceil(count / max_points)))
        offsets = np.arange(0, count, stride, dtype=np.int64)
        times = self.time_for_offsets(offsets)
        values = self.volts[offsets]
        return {
            "stride": stride,
            "points": int(offsets.size),
            "time_s": [float(value) for value in times],
            "voltage_v": [float(value) for value in values],
        }

    def first_samples(self, count: int = 20) -> dict:
        amount = min(int(count), self.points)
        result: dict[str, list] = {
            "index": list(range(amount)),
            "time_s": [float(value) for value in self.time_slice(0, amount)],
            "voltage_v": [float(value) for value in self.volts[:amount]],
        }
        if self.codes is not None:
            result["code"] = [int(value) for value in self.codes[:amount]]
        return result

    def summary(
        self,
        *,
        include_preview: bool = True,
        preview_points: int = 500,
        first_samples: int = 20,
    ) -> dict:
        result = {
            "channel": self.channel,
            "mode": self.mode,
            "data_format": self.data_format,
            "start_point": self.start_point,
            "stop_point": self.stop_point,
            "points": self.points,
            "host": self.host,
            "idn": self.idn,
            "captured_at": self.captured_at.isoformat(timespec="milliseconds"),
            "stats": self.stats(),
            "preamble": self.preamble,
            "first_samples": self.first_samples(first_samples),
        }
        if include_preview:
            result["preview"] = self.preview(preview_points)
        return result


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------


def _effective_chunk_limit(
    transport: ScpiTransportProtocol,
    format_key: str,
    sample_rate_hz: float,
) -> int:
    """Per-transfer point limit for the active transport.

    Raw socket uses Rigol's official caps.  VXI-11 on the DS1000Z has an
    internal waveform buffer of about 1 ms of samples: 1M points at 1 GSa/s,
    500k at 500 MSa/s, 250k at 250 MSa/s.  Exceeding it returns an empty block.
    """
    base = WAV_CHUNK_LIMIT[format_key]
    override = capabilities_of(transport).waveform_chunk_limit
    value = int(override.get(format_key, base))
    if format_key == "BYTE" and sample_rate_hz > 0:
        # At least the official 250k block at low sample rates; above that,
        # the DS1000Z VXI-11 buffer behaves like ~1 ms of samples.
        value = min(value, max(base, int(sample_rate_hz * 1e-3)))
    return max(1, value)


def _digital_chunk_limit(transport: ScpiTransportProtocol) -> int | None:
    """Transport-specific digital bitmap limit, if one was verified."""
    value = capabilities_of(transport).digital_chunk_limit
    return int(value) if value else None


def _recover_if_possible(
    transport: ScpiTransportProtocol, exc: Exception
) -> Exception | None:
    """Reopen a recoverable transport (USBTMC); return an error if it fails."""
    recover = getattr(transport, "recover", None)
    if recover is None:
        return None
    try:
        recover()
    except ScopeConnectionError as recover_exc:
        return ScopeConnectionError(
            f"{exc}；USBTMC 自动恢复失败: {recover_exc}"
        )
    return None


def _read_chunk_binary(
    transport: ScpiTransportProtocol,
    data_format: str,
    expected: int,
    timeout: float,
) -> np.ndarray:
    item_size = 1 if data_format == "BYTE" else 2
    expected_bytes = expected * item_size
    payload = transport.query_binary(
        ":WAV:DATA?", timeout=timeout, max_length=expected_bytes + 64
    )
    if len(payload) != expected_bytes:
        raise ScpiProtocolError(
            f"波形块长度不符：期望 {expected_bytes} 字节，实际 {len(payload)} 字节"
        )
    dtype = np.uint8 if data_format == "BYTE" else np.dtype("<u2")
    return np.frombuffer(payload, dtype=dtype).copy()


def _strip_tmc_header_text(text: str) -> str:
    """Strip a TMC header from an ASCII response.

    Real DS1104Z firmware returns ASCII waveform data as
    ``#90000002591.598446e+00,...`` — the 9-digit length is followed
    immediately by the first comma-separated voltage.  Mocks / some
    transports may return plain text, which is passed through unchanged.
    """
    raw = text.strip()
    if not raw.startswith("#") or len(raw) < 2:
        return raw
    try:
        digits = int(raw[1])
        if not 1 <= digits <= 9:
            return raw
        length = int(raw[2 : 2 + digits])
        start = 2 + digits
        body = raw[start : start + length]
        return body if body else raw
    except (ValueError, IndexError):
        return raw


def _read_chunk_ascii(
    transport: ScpiTransportProtocol,
    expected: int,
    timeout: float,
) -> np.ndarray:
    text = transport.query(":WAV:DATA?", timeout=timeout)
    body = _strip_tmc_header_text(text).replace("\r", "").replace("\n", "").strip()
    try:
        values = np.asarray(
            [float(token) for token in body.split(",") if token.strip()],
            dtype=np.float64,
        )
    except ValueError as exc:
        raise ScpiProtocolError("ASCII 波形数据包含非数字内容") from exc
    if values.size != expected:
        raise ScpiProtocolError(
            f"ASCII 数据点数量不符：期望 {expected}，实际 {values.size}"
        )
    return values


@dataclass
class DigitalWaveform:
    """Raw digital-channel capture.

    The DS1000Z returns the status of one 8-channel group per sample in RAW
    mode: one byte per sample, bit 7..0 = D15..D8 (POD2) or D7..D0 (POD1).
    The firmware's RAW preamble reports a bogus ``XINCREMENT`` for digital
    sources (5 us on 00.04.05.SP2 while running at 1 GSa/s), so the real
    sample interval is resolved from ``:ACQuire:SRATe?`` at read time.
    """

    source: str
    mode: str
    data_format: str
    start_point: int
    stop_point: int
    preamble: dict
    bitmap: np.ndarray
    x_increment: float
    host: str = ""
    idn: str | None = None
    captured_at: datetime = field(default_factory=datetime.now)
    xinc_source: str = "acq_srate"

    @property
    def channel_number(self) -> int:
        return int(self.source[1:])

    @property
    def group_base(self) -> int:
        return 0 if self.channel_number < 8 else 8

    @property
    def group_sources(self) -> list[str]:
        base = self.group_base
        return [f"D{base + offset}" for offset in range(8)]

    @property
    def points(self) -> int:
        return int(self.bitmap.size)

    @property
    def sample_rate_hz(self) -> float:
        return 1.0 / self.x_increment if self.x_increment else 0.0

    @property
    def duration_s(self) -> float:
        return max(0, self.points - 1) * self.x_increment

    # -- time axis ---------------------------------------------------------

    def time_at(self, offset: int) -> float:
        index = self.start_point - 1 + offset
        return float(
            self.preamble["x_origin"]
            + (index - self.preamble["x_reference"]) * self.x_increment
        )

    def time_for_offsets(self, offsets: np.ndarray) -> np.ndarray:
        indices = self.start_point - 1 + np.asarray(offsets, dtype=np.float64)
        return (
            float(self.preamble["x_origin"])
            + (indices - float(self.preamble["x_reference"])) * self.x_increment
        )

    def time_slice(self, offset: int, count: int) -> np.ndarray:
        return self.time_for_offsets(np.arange(offset, offset + count, dtype=np.int64))

    # -- decoding ----------------------------------------------------------

    def channel_bits(self, channel: int | str) -> np.ndarray:
        number = normalize_digital_source(channel)
        offset = number - self.group_base
        if not 0 <= offset < 8:
            raise ValidationError(
                f"{channel} 不在 {self.source} 所属的 8 路组 "
                f"({self.group_sources[0]}..{self.group_sources[-1]}) 内"
            )
        return ((self.bitmap >> offset) & 1).astype(bool)

    def channel_state(self, channel: int | str) -> dict:
        bits = self.channel_bits(channel)
        high = int(np.count_nonzero(bits))
        total = int(bits.size)
        edges = int(np.count_nonzero(bits[1:] != bits[:-1])) if total > 1 else 0
        first_edge = None
        if edges:
            positions = np.flatnonzero(bits[1:] != bits[:-1])
            first_edge = self.time_at(int(positions[0]) + 1)
        return {
            "channel": f"D{normalize_digital_source(channel)}",
            "high": high,
            "low": total - high,
            "duty_high": (high / total) if total else 0.0,
            "edges": edges,
            "first_edge_time_s": first_edge,
        }

    def channel_states(self) -> dict[str, dict]:
        return {name: self.channel_state(name) for name in self.group_sources}

    # -- summaries ---------------------------------------------------------

    def first_samples(self, count: int = 20) -> dict:
        amount = min(int(count), self.points)
        head = self.bitmap[:amount]
        result: dict = {
            "index": list(range(amount)),
            "time_s": [float(value) for value in self.time_slice(0, amount)],
            "bitmap_hex": [f"{int(value):02x}" for value in head],
        }
        result["channels"] = {
            name: [int(value) for value in ((head >> offset) & 1)]
            for offset, name in enumerate(self.group_sources)
        }
        return result

    def preview(self, max_points: int = 500) -> dict:
        if self.points <= 0:
            return {"stride": 1, "points": 0, "time_s": [], "bitmap_hex": []}
        max_points = max(1, min(int(max_points), 20_000))
        stride = max(1, int(np.ceil(self.points / max_points)))
        offsets = np.arange(0, self.points, stride, dtype=np.int64)
        return {
            "stride": stride,
            "points": int(offsets.size),
            "time_s": [float(value) for value in self.time_for_offsets(offsets)],
            "bitmap_hex": [f"{int(value):02x}" for value in self.bitmap[offsets]],
        }

    def summary(
        self,
        *,
        include_preview: bool = True,
        preview_points: int = 500,
        first_samples: int = 20,
    ) -> dict:
        result = {
            "kind": "digital",
            "source": self.source,
            "group": self.group_sources,
            "mode": self.mode,
            "data_format": self.data_format,
            "start_point": self.start_point,
            "stop_point": self.stop_point,
            "points": self.points,
            "sample_rate_hz": self.sample_rate_hz,
            "duration_s": self.duration_s,
            "x_increment": self.x_increment,
            "xinc_source": self.xinc_source,
            "host": self.host,
            "idn": self.idn,
            "captured_at": self.captured_at.isoformat(timespec="milliseconds"),
            "preamble": self.preamble,
            "channels": self.channel_states(),
            "first_samples": self.first_samples(first_samples),
        }
        if include_preview:
            result["preview"] = self.preview(preview_points)
        return result


def read_digital_waveform(
    transport: ScpiTransportProtocol,
    source: int | str = 0,
    *,
    mode: str = "RAW",
    start: int | None = None,
    stop: int | None = None,
    max_points: int | None = None,
    force_stop: bool = True,
    chunk_points: int | None = None,
    retries: int = 2,
    sample_rate_hz: float | None = None,
    log: _LOG | None = None,
    idn: str | None = None,
) -> DigitalWaveform:
    """Read every requested point of one digital channel group from RAW memory."""
    number = normalize_digital_source(source)
    source_name = f"D{number}"
    mode_key = normalize_mode(mode)
    if mode_key != "RAW":
        raise ValidationError(
            "数字通道目前仅支持 RAW 模式读取深存储位图；"
            "NORMAL 只返回屏幕上单路 0/1，不适用于全采样点采集"
        )

    if force_stop:
        transport.write(":STOP")
        time.sleep(0.25)
    else:
        state = transport.query(":TRIGger:STATus?").strip().upper()
        if state not in ("STOP", "TD"):
            raise ScopeError(
                f"RAW 波形只能在 STOP 状态读取，当前触发状态为 {state}。"
                "请先 scope_stop，或使用 acquire=true。"
            )

    # The USBTMC path only returns digital data for the active LA channel.
    transport.write(f":LA:ACTive D{number}")
    transport.send_many(
        [
            f":WAVeform:SOURce {source_name}",
            ":WAVeform:MODE RAW",
            ":WAVeform:FORMat BYTE",
        ]
    )
    time.sleep(0.08)

    preamble = parse_preamble(transport.query(":WAV:PREamble?"))
    total = int(preamble["points"])
    if total <= 0:
        raise ScopeError("数字波形前导返回 0 点，示波器可能没有采集数据")

    if sample_rate_hz is None or sample_rate_hz <= 0:
        try:
            sample_rate_hz = float(transport.query(":ACQuire:SRATe?"))
        except (ValueError, ScopeTimeoutError):
            sample_rate_hz = 0.0
    if sample_rate_hz and sample_rate_hz > 0:
        x_increment = 1.0 / sample_rate_hz
        xinc_source = "acq_srate"
    else:
        x_increment = float(preamble["x_increment"])
        xinc_source = "preamble"
        if x_increment <= 0:
            raise ScpiProtocolError("无法确定数字通道采样间隔（采样率为 0）")

    first = 1 if start is None else int(start)
    last = total if stop is None else int(stop)
    if first < 1 or last < first:
        raise ValidationError(
            f"采样点范围无效: start={first}, stop={last}, 可用点数={total}"
        )
    last = min(last, total)
    if max_points is not None and int(max_points) > 0:
        last = min(last, first + int(max_points) - 1)
    if first > last:
        raise ValidationError(
            f"采样点范围超出可用点数: start={first}, 可用点数={total}"
        )
    requested = last - first + 1

    limit = _effective_chunk_limit(transport, "BYTE", float(sample_rate_hz or 0.0))
    digital_limit = _digital_chunk_limit(transport)
    if digital_limit:
        limit = min(limit, digital_limit)
    if chunk_points is not None:
        chunk_size = int(chunk_points)
        if chunk_size < 1:
            raise ValidationError("chunk_points 必须大于 0")
        chunk_size = min(chunk_size, limit)
    else:
        chunk_size = limit

    pieces: list[np.ndarray] = []
    done = 0
    index = first
    while index <= last:
        chunk_stop = min(index + chunk_size - 1, last)
        expected = chunk_stop - index + 1
        last_error: Exception | None = None
        for attempt in range(max(1, int(retries) + 1)):
            try:
                transport.send_many(
                    [f":WAVeform:STARt {index}", f":WAVeform:STOP {chunk_stop}"]
                )
                time.sleep(0.02)
                piece = _read_chunk_binary(
                    transport, "BYTE", expected, timeout=max(30.0, transport.timeout)
                )
                pieces.append(piece)
                last_error = None
                break
            except (
                ScpiProtocolError,
                ScopeTimeoutError,
                ScopeConnectionError,
            ) as exc:
                last_error = exc
                if log:
                    log(
                        f"{source_name} chunk {index}-{chunk_stop} attempt "
                        f"{attempt + 1} failed: {exc}"
                    )
                recovery_error = _recover_if_possible(transport, exc)
                if recovery_error is not None:
                    last_error = recovery_error
                    break
                time.sleep(0.1 * (attempt + 1))
        if last_error is not None:
            raise ScpiProtocolError(
                f"读取 {source_name} 点 {index}..{chunk_stop} 失败（已重试 "
                f"{retries} 次）：{last_error}"
            ) from last_error

        done += expected
        index = chunk_stop + 1
        if log:
            log(f"{source_name} read {done}/{requested} points")

    bitmap = (
        np.concatenate(pieces) if pieces else np.asarray([], dtype=np.uint8)
    )
    return DigitalWaveform(
        source=source_name,
        mode=mode_key,
        data_format="BYTE",
        start_point=first,
        stop_point=first + len(bitmap) - 1,
        preamble=preamble,
        bitmap=bitmap,
        x_increment=x_increment,
        host=transport.host,
        idn=idn,
        captured_at=datetime.now(),
        xinc_source=xinc_source,
    )


def read_waveform(
    transport: ScpiTransportProtocol,
    channel: int | str = 1,
    *,
    mode: str = "RAW",
    data_format: str = "BYTE",
    start: int | None = None,
    stop: int | None = None,
    max_points: int | None = None,
    force_stop: bool = True,
    chunk_points: int | None = None,
    retries: int = 2,
    log: _LOG | None = None,
    idn: str | None = None,
) -> Waveform:
    """Read every requested point from the scope's acquisition memory."""
    ch = normalize_channel(channel)
    mode_key = normalize_mode(mode)
    format_key = normalize_format(data_format)

    if mode_key == "RAW":
        if force_stop:
            transport.write(":STOP")
            time.sleep(0.25)
        else:
            state = transport.query(":TRIGger:STATus?").strip().upper()
            if state not in ("STOP", "TD"):
                raise ScopeError(
                    f"RAW 波形只能在 STOP 状态读取，当前触发状态为 {state}。"
                    "请先 scope_stop，或使用 acquire=true。"
                )

    transport.send_many(
        [
            f":WAVeform:SOURce CHANnel{ch}",
            f":WAVeform:MODE {mode_key}",
            f":WAVeform:FORMat {format_key}",
        ]
    )
    time.sleep(0.08)

    preamble = parse_preamble(transport.query(":WAV:PREamble?"))
    total = int(preamble["points"])
    if total <= 0:
        depth = transport.query(":ACQuire:MDEPth?")
        if depth.strip().upper() == "AUTO":
            raise ScopeError("波形前导返回 0 点，且存储深度为 AUTO")
        total = int(float(depth))
    if total <= 0:
        raise ScopeError("波形前导返回 0 点，示波器可能没有采集数据")

    first = 1 if start is None else int(start)
    last = total if stop is None else int(stop)
    if first < 1 or last < first:
        raise ValidationError(
            f"采样点范围无效: start={first}, stop={last}, 可用点数={total}"
        )
    last = min(last, total)
    if max_points is not None and int(max_points) > 0:
        last = min(last, first + int(max_points) - 1)
    if first > last:
        raise ValidationError(
            f"采样点范围超出可用点数: start={first}, 可用点数={total}"
        )
    requested = last - first + 1

    sample_rate_hz = 1.0 / float(preamble["x_increment"]) if preamble["x_increment"] else 0.0
    limit = _effective_chunk_limit(transport, format_key, sample_rate_hz)
    if chunk_points is not None:
        chunk_size = int(chunk_points)
        if chunk_size < 1:
            raise ValidationError("chunk_points 必须大于 0")
        chunk_size = min(chunk_size, limit)
    else:
        chunk_size = limit

    pieces: list[np.ndarray] = []
    done = 0
    index = first
    while index <= last:
        chunk_stop = min(index + chunk_size - 1, last)
        expected = chunk_stop - index + 1
        last_error: Exception | None = None
        for attempt in range(max(1, int(retries) + 1)):
            try:
                transport.send_many(
                    [f":WAVeform:STARt {index}", f":WAVeform:STOP {chunk_stop}"]
                )
                time.sleep(0.02)
                if format_key == "ASC":
                    piece = _read_chunk_ascii(
                        transport, expected, timeout=max(30.0, transport.timeout)
                    )
                else:
                    piece = _read_chunk_binary(
                        transport,
                        format_key,
                        expected,
                        timeout=max(30.0, transport.timeout),
                    )
                pieces.append(piece)
                last_error = None
                break
            except (
                ScpiProtocolError,
                ScopeTimeoutError,
                ScopeConnectionError,
            ) as exc:
                last_error = exc
                if log:
                    log(
                        f"CH{ch} chunk {index}-{chunk_stop} attempt "
                        f"{attempt + 1} failed: {exc}"
                    )
                recovery_error = _recover_if_possible(transport, exc)
                if recovery_error is not None:
                    last_error = recovery_error
                    break
                time.sleep(0.1 * (attempt + 1))
        if last_error is not None:
            raise ScpiProtocolError(
                f"读取 CH{ch} 点 {index}..{chunk_stop} 失败（已重试 "
                f"{retries} 次）：{last_error}"
            ) from last_error

        done += expected
        index = chunk_stop + 1
        if log:
            log(f"CH{ch} read {done}/{requested} points")

    if format_key == "ASC":
        values = np.concatenate(pieces) if pieces else np.asarray([], dtype=np.float64)
        codes = None
        volts = values.astype(np.float64)
    else:
        codes = (
            np.concatenate(pieces)
            if pieces
            else np.asarray([], dtype=np.uint8 if format_key == "BYTE" else np.uint16)
        )
        volts = (
            codes.astype(np.float64)
            - float(preamble["y_origin"])
            - float(preamble["y_reference"])
        ) * float(preamble["y_increment"])

    return Waveform(
        channel=ch,
        mode=mode_key,
        data_format=format_key,
        start_point=first,
        stop_point=first + len(volts) - 1,
        preamble=preamble,
        volts=volts,
        codes=codes,
        host=transport.host,
        idn=idn,
        captured_at=datetime.now(),
    )
