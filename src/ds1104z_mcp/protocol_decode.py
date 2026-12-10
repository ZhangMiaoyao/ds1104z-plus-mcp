"""Software protocol decoders for RAW analog captures.

These decoders work on the sampled voltages saved by ``scope_capture`` and do
not depend on the oscilloscope's optional hardware decoders.  They are meant
for verification and for instruments whose IIC/SPI decode option is not
available.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .errors import ValidationError

MAX_EVENTS_DEFAULT = 100_000


def _crossings(high: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rising = np.flatnonzero(~high[:-1] & high[1:]) + 1
    falling = np.flatnonzero(high[:-1] & ~high[1:]) + 1
    return rising, falling


def _threshold(
    values: np.ndarray, threshold: float | None, label: str = "该"
) -> tuple[float, str | None]:
    if threshold is not None and np.isfinite(threshold):
        return float(threshold), None
    lo = float(np.nanmin(values))
    hi = float(np.nanmax(values))
    if not np.isfinite(lo) or not np.isfinite(hi):
        raise ValidationError("信号不包含有限采样值")
    if hi - lo < 1e-12:
        # A constant-high bus must still read as high; a constant-low bus as
        # low.  Midpoint would put the threshold exactly on the level.  The
        # inferred level is ambiguous for biased logic, so say so instead of
        # silently trusting it.
        value = hi / 2.0 if abs(hi) > 1e-12 else 0.0
        level = "高" if hi > 0 else "低"
        warning = (
            f"{label}信号恒定在 {hi:.6g} V，没有可测的逻辑摆幅；"
            f"阈值暂按{level}电平取 {value:.6g} V，带偏置的逻辑电平可能误判。"
            "请显式提供 threshold。"
        )
        return value, warning
    return (hi + lo) / 2.0, None


def _specific_threshold(value: float | None, fallback: float | None) -> float | None:
    return value if value is not None else fallback


def _finite_or_none(value: float | None) -> bool:
    return value is None or bool(np.isfinite(value))


# ---------------------------------------------------------------------------
# UART
# ---------------------------------------------------------------------------


@dataclass
class UartConfig:
    baud: float = 115200.0
    data_bits: int = 8
    parity: str = "NONE"  # NONE / ODD / EVEN
    stop_bits: float = 1.0
    polarity: str = "NORMAL"  # NORMAL / INVERTED
    threshold: float | None = None
    max_events: int = MAX_EVENTS_DEFAULT


def decode_uart(samples: Sequence[float], sample_rate_hz: float, config: UartConfig) -> dict:
    x = np.asarray(samples, dtype=float)
    if x.size < 2 or not np.isfinite(sample_rate_hz) or sample_rate_hz <= 0:
        raise ValidationError("UART 解码需要有效采样点和采样率")
    if not np.isfinite(config.baud) or config.baud <= 0:
        raise ValidationError("baud 必须是大于 0 的有限值")
    if not np.isfinite(config.stop_bits) or not 0 < config.stop_bits <= 4:
        raise ValidationError("UART stop_bits 必须是 (0, 4] 内的有限值")
    polarity = config.polarity.strip().upper()
    if polarity not in ("NORMAL", "INVERTED", "INV"):
        raise ValidationError("UART polarity 只能是 NORMAL/INVERTED")
    if int(config.max_events) < 1:
        raise ValidationError("max_events 必须 >= 1")
    if config.threshold is not None and not np.isfinite(config.threshold):
        raise ValidationError("threshold 必须是有限值")
    bit = float(sample_rate_hz) / float(config.baud)
    if bit < 4:
        raise ValidationError(
            f"采样率不足：每比特只有 {bit:.1f} 点，UART 解码至少需要 4 点/位"
        )
    thr, thr_warning = _threshold(x, config.threshold)
    warnings = [thr_warning] if thr_warning else []
    high = x > thr
    if polarity.startswith("INV"):
        high = ~high
    parity = config.parity.strip().upper()
    if parity not in ("NONE", "ODD", "EVEN"):
        raise ValidationError("UART parity 只能是 NONE/ODD/EVEN")
    if not 5 <= int(config.data_bits) <= 8:
        raise ValidationError("UART data_bits 必须在 5..8")
    has_parity = parity != "NONE"
    frame_bits = 1 + int(config.data_bits) + (1 if has_parity else 0)
    total_bits = frame_bits + float(config.stop_bits)
    stop_offsets: list[float] = []
    full_stop = int(np.floor(config.stop_bits))
    for k in range(full_stop):
        stop_offsets.append(k + 0.5)
    if config.stop_bits > full_stop:
        # Sample the fractional stop bit in its middle, not at its right edge
        # (which may already be the next start bit).
        stop_offsets.append(full_stop + (config.stop_bits - full_stop) / 2.0)
    # A falling edge is a candidate start if at least 0.75 bit of high level
    # precedes it.  True frames are then validated by the stop bit(s), and
    # data-bit edges inside an accepted frame are skipped via next_allowed.
    candidates: list[int] = []
    for i in range(1, len(high)):
        if high[i - 1] and not high[i]:
            j = i - 1
            while j > 0 and high[j]:
                j -= 1
            if i - 1 - j >= 0.75 * bit:
                candidates.append(i)
    frames: list[dict] = []
    framing_errors: list[dict] = []
    next_allowed = 0.0
    for start in candidates:
        if start < next_allowed:
            continue
        # Check the actual samples we will visit, not total_bits*bit; this
        # keeps a frame that ends exactly at the capture boundary.
        last_idx = round(start + (frame_bits + stop_offsets[-1]) * bit)
        if last_idx >= len(x):
            break
        if len(frames) + len(framing_errors) >= config.max_events:
            break
        bits = [
            1 if high[round(start + (k + 0.5) * bit)] else 0
            for k in range(frame_bits)
        ]
        if bits[0] != 0:
            continue
        data = bits[1 : 1 + config.data_bits]
        value = sum(b << k for k, b in enumerate(data))
        parity_ok = True
        parity_bit: int | None = None
        if has_parity:
            parity_bit = bits[1 + config.data_bits]
            ones = sum(data)
            expected = ones % 2 if parity == "EVEN" else 1 - (ones % 2)
            parity_ok = parity_bit == expected
        stop_ok = True
        for offset in stop_offsets:
            idx = round(start + (frame_bits + offset) * bit)
            if idx >= len(x) or not high[idx]:
                stop_ok = False
                break
        end = start + total_bits * bit
        if not stop_ok:
            # A framing error must advance past this frame; otherwise a data
            # edge inside the damaged frame can masquerade as a new start.
            framing_errors.append(
                {
                    "start_index": int(start),
                    "time_s": start / float(sample_rate_hz),
                    "value": value,
                    "stop_ok": False,
                    "reason": "stop_bit",
                }
            )
            next_allowed = end - 0.5 * bit
            continue
        frames.append(
            {
                "start_index": int(start),
                "time_s": start / float(sample_rate_hz),
                "value": value,
                "hex": f"0x{value:02X}",
                "bits": "".join(str(b) for b in data),
                "start_bit": 0,
                "parity_bit": parity_bit,
                "parity_ok": parity_ok,
                "stop_ok": stop_ok,
            }
        )
        next_allowed = end - 0.5 * bit
    return {
        "protocol": "uart",
        "sample_rate_hz": float(sample_rate_hz),
        "baud": float(config.baud),
        "samples_per_bit": round(bit, 3),
        "threshold_v": thr,
        "frames": frames,
        "framing_errors": framing_errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# I2C
# ---------------------------------------------------------------------------


@dataclass
class I2cConfig:
    address_bits: int = 7
    threshold: float | None = None
    scl_threshold: float | None = None
    sda_threshold: float | None = None
    max_events: int = MAX_EVENTS_DEFAULT


def decode_i2c(
    scl: Sequence[float],
    sda: Sequence[float],
    sample_rate_hz: float,
    config: I2cConfig,
) -> dict:
    a = np.asarray(scl, dtype=float)
    b = np.asarray(sda, dtype=float)
    if a.size != b.size or a.size < 2 or not np.isfinite(sample_rate_hz) or sample_rate_hz <= 0:
        raise ValidationError("I2C 解码需要等长的 SCL/SDA 采样点和采样率")
    if int(config.max_events) < 1:
        raise ValidationError("max_events 必须 >= 1")
    for value in (config.threshold, config.scl_threshold, config.sda_threshold):
        if not _finite_or_none(value):
            raise ValidationError("threshold 必须是有限值")
    if config.address_bits not in (7, 10):
        raise ValidationError("I2C address_bits 只能是 7 或 10")
    thr_scl, scl_warning = _threshold(
        a, _specific_threshold(config.scl_threshold, config.threshold), "SCL "
    )
    thr_sda, sda_warning = _threshold(
        b, _specific_threshold(config.sda_threshold, config.threshold), "SDA "
    )
    warnings = [item for item in (scl_warning, sda_warning) if item]
    scl_h = a > thr_scl
    sda_h = b > thr_sda
    events: list[dict] = []
    transactions: list[dict] = []
    current: dict | None = None
    bits: list[int] = []
    bit_start = 0
    data_count = 0

    def finish_byte() -> None:
        nonlocal bits, bit_start, data_count
        if not bits or current is None:
            bits = []
            return
        if len(bits) < 9:
            bits = []
            return
        value = 0
        for bit_value in bits[:8]:
            value = (value << 1) | bit_value
        ack = bits[8]
        phase = current["phase"]
        if phase == "address":
            if config.address_bits == 10:
                previous_low = current.get("previous_low_byte")
                if (value & 1) and previous_low is not None:
                    # Repeated START read: only the 11110xxR header is sent;
                    # the low address byte from the previous write is reused.
                    current["address"] = ((value & 0x06) << 7) | int(previous_low)
                    current["rw"] = "READ"
                    current["address_ack"] = bool(not ack)
                    current["address_byte"] = value
                    current["address_low_byte"] = int(previous_low)
                    current["phase"] = "data"
                else:
                    current["address_high"] = value
                    current["address_ack"] = bool(not ack)
                    current["phase"] = "address2"
            else:
                current["address"] = value >> 1
                current["rw"] = "READ" if (value & 1) else "WRITE"
                current["address_ack"] = bool(not ack)
                current["address_byte"] = value
                current["phase"] = "data"
        elif phase == "address2":
            high = int(current.get("address_high") or 0)
            current["address"] = ((high & 0x06) << 7) | value
            current["rw"] = "READ" if (high & 1) else "WRITE"
            current["address_ack"] = bool(current.get("address_ack")) and bool(not ack)
            current["address_byte"] = high
            current["address_low_byte"] = value
            current["phase"] = "data"
        else:
            if data_count >= config.max_events:
                current["truncated"] = True
                bits = []
                return
            current["data"].append(
                {
                    "value": value,
                    "hex": f"0x{value:02X}",
                    "ack": bool(not ack),
                    "index": int(bit_start),
                    "time_s": bit_start / float(sample_rate_hz),
                }
            )
            data_count += 1
        bits = []

    for idx in range(1, len(a)):
        if len(events) >= config.max_events or len(transactions) >= config.max_events:
            break
        # Start / repeated start: SDA falls while SCL is high.
        if scl_h[idx - 1] and scl_h[idx] and sda_h[idx - 1] and not sda_h[idx]:
            previous_low = current.get("address_low_byte") if current else None
            if current is not None:
                if bits:
                    current["partial_bits"] = len(bits)
                    current["partial_values"] = "".join(str(b) for b in bits)
                    current["partial_reason"] = "restart"
                events.append(
                    {"type": "restart", "index": idx, "time_s": idx / sample_rate_hz}
                )
                current["restart"] = True
                transactions.append(current)
            current = {
                "start_index": idx,
                "start_time_s": idx / sample_rate_hz,
                "phase": "address",
                "address": None,
                "rw": None,
                "data": [],
                "address_ack": None,
                "address_byte": None,
                "restart": False,
                "previous_low_byte": previous_low,
            }
            events.append(
                {"type": "start", "index": idx, "time_s": idx / sample_rate_hz}
            )
            bits = []
            continue
        # Stop: SDA rises while SCL is high.
        if scl_h[idx - 1] and scl_h[idx] and not sda_h[idx - 1] and sda_h[idx]:
            if current is not None:
                if bits:
                    current["partial_bits"] = len(bits)
                    current["partial_values"] = "".join(str(b) for b in bits)
                    current["partial_reason"] = "stop"
                current["stop_index"] = idx
                current["stop_time_s"] = idx / sample_rate_hz
                transactions.append(current)
                events.append(
                    {"type": "stop", "index": idx, "time_s": idx / sample_rate_hz}
                )
                current = None
            bits = []
            continue
        # Sample data on SCL rising edge while a transaction is active.
        if scl_h[idx] and not scl_h[idx - 1] and current is not None:
            if not bits:
                bit_start = idx
            bits.append(1 if sda_h[idx] else 0)
            if len(bits) == 9:
                finish_byte()
                if current is not None and current.get("truncated"):
                    break
        if len(events) >= config.max_events:
            break
    if current is not None:
        current["stop_index"] = None
        current["stop_time_s"] = None
        current["incomplete"] = True
        transactions.append(current)
    return {
        "protocol": "i2c",
        "sample_rate_hz": float(sample_rate_hz),
        "scl_threshold_v": thr_scl,
        "sda_threshold_v": thr_sda,
        "address_bits": int(config.address_bits),
        "events": events,
        "transactions": transactions,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# SPI
# ---------------------------------------------------------------------------


@dataclass
class SpiConfig:
    cpol: int = 0
    cpha: int = 0
    bit_order: str = "MSB"  # MSB / LSB
    word_bits: int = 8
    cs_active_low: bool = True
    threshold: float | None = None
    sclk_threshold: float | None = None
    mosi_threshold: float | None = None
    miso_threshold: float | None = None
    cs_threshold: float | None = None
    max_events: int = MAX_EVENTS_DEFAULT


def decode_spi(
    sclk: Sequence[float],
    mosi: Sequence[float],
    sample_rate_hz: float,
    config: SpiConfig,
    miso: Sequence[float] | None = None,
    cs: Sequence[float] | None = None,
) -> dict:
    clk = np.asarray(sclk, dtype=float)
    data = np.asarray(mosi, dtype=float)
    if clk.size != data.size or clk.size < 2 or not np.isfinite(sample_rate_hz) or sample_rate_hz <= 0:
        raise ValidationError("SPI 解码需要等长的 SCLK/MOSI 采样点和采样率")
    if int(config.max_events) < 1:
        raise ValidationError("max_events 必须 >= 1")
    for value in (
        config.threshold,
        config.sclk_threshold,
        config.mosi_threshold,
        config.miso_threshold,
        config.cs_threshold,
    ):
        if not _finite_or_none(value):
            raise ValidationError("threshold 必须是有限值")
    if str(config.bit_order).strip().upper() not in ("MSB", "LSB"):
        raise ValidationError("SPI bit_order 只能是 MSB/LSB")
    if config.word_bits < 1 or config.word_bits > 32:
        raise ValidationError("SPI word_bits 必须在 1..32")
    if config.cpol not in (0, 1) or config.cpha not in (0, 1):
        raise ValidationError("SPI cpol/cpha 只能是 0 或 1")
    thr_clk, clk_warning = _threshold(
        clk, _specific_threshold(config.sclk_threshold, config.threshold), "SCLK "
    )
    thr_mosi, mosi_warning = _threshold(
        data, _specific_threshold(config.mosi_threshold, config.threshold), "MOSI "
    )
    warnings = [item for item in (clk_warning, mosi_warning) if item]
    clk_h = clk > thr_clk
    mosi_h = data > thr_mosi
    miso_h = None
    if miso is not None:
        m = np.asarray(miso, dtype=float)
        if m.size != clk.size:
            raise ValidationError("SPI MISO 长度与 SCLK 不一致")
        thr_miso, miso_warning = _threshold(
            m, _specific_threshold(config.miso_threshold, config.threshold), "MISO "
        )
        if miso_warning:
            warnings.append(miso_warning)
        miso_h = m > thr_miso
    cs_h = None
    if cs is not None:
        c = np.asarray(cs, dtype=float)
        if c.size != clk.size:
            raise ValidationError("SPI CS 长度与 SCLK 不一致")
        thr_cs, cs_warning = _threshold(
            c, _specific_threshold(config.cs_threshold, config.threshold), "CS "
        )
        if cs_warning:
            warnings.append(cs_warning)
        cs_raw = c > thr_cs
        cs_h = ~cs_raw if config.cs_active_low else cs_raw
    rising, falling = _crossings(clk_h)
    # CPOL=0 leading=rising; CPOL=1 leading=falling.
    leading = rising if config.cpol == 0 else falling
    trailing = falling if config.cpol == 0 else rising
    sample_edges = leading if config.cpha == 0 else trailing
    if cs_h is None:
        segments = [(0, clk.size)]
    else:
        segments = []
        seg_start = None
        for i, active in enumerate(cs_h):
            if active and seg_start is None:
                seg_start = i
            elif not active and seg_start is not None:
                segments.append((seg_start, i))
                seg_start = None
        if seg_start is not None:
            segments.append((seg_start, clk.size))
    words: list[dict] = []
    seg_index = 0
    active_segment: int | None = None
    value_mosi = 0
    value_miso = 0
    bit_count = 0
    word_start = None
    for idx in sample_edges:
        while seg_index < len(segments) and idx >= segments[seg_index][1]:
            seg_index += 1
        if seg_index >= len(segments):
            break
        seg_start, _seg_end = segments[seg_index]
        if idx < seg_start:
            continue
        if active_segment != seg_index:
            active_segment = seg_index
            value_mosi = 0
            value_miso = 0
            bit_count = 0
            word_start = None
        if word_start is None:
            word_start = idx
        bit = 1 if mosi_h[idx] else 0
        mbit = 1 if (miso_h is not None and miso_h[idx]) else 0
        if config.bit_order.upper() == "LSB":
            value_mosi |= bit << bit_count
            value_miso |= mbit << bit_count
        else:
            value_mosi = (value_mosi << 1) | bit
            value_miso = (value_miso << 1) | mbit
        bit_count += 1
        if bit_count == config.word_bits:
            words.append(
                {
                    "index": int(word_start),
                    "time_s": word_start / float(sample_rate_hz),
                    "mosi": value_mosi,
                    "mosi_hex": f"0x{value_mosi:0{max(2, (config.word_bits + 3) // 4)}X}",
                    "miso": value_miso if miso_h is not None else None,
                    "miso_hex": (
                        f"0x{value_miso:0{max(2, (config.word_bits + 3) // 4)}X}"
                        if miso_h is not None
                        else None
                    ),
                }
            )
            bit_count = 0
            value_mosi = value_miso = 0
            word_start = None
            if len(words) >= config.max_events:
                break
    return {
        "protocol": "spi",
        "sample_rate_hz": float(sample_rate_hz),
        "cpol": config.cpol,
        "cpha": config.cpha,
        "bit_order": config.bit_order.upper(),
        "word_bits": config.word_bits,
        "words": words,
        "warnings": warnings,
    }
