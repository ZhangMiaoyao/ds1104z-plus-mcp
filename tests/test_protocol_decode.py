from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from conftest import make_waveform

from ds1104z_mcp.errors import ValidationError
from ds1104z_mcp.protocol_decode import (
    I2cConfig,
    SpiConfig,
    UartConfig,
    decode_i2c,
    decode_spi,
    decode_uart,
)
from ds1104z_mcp.service import decode_capture
from ds1104z_mcp.waveform import DigitalWaveform


def _uart_waveform(value: int, bit_samples: int = 10) -> np.ndarray:
    bits = [0] + [(value >> i) & 1 for i in range(8)] + [1]
    samples: list[float] = [1.0] * 20
    for bit in bits:
        samples.extend([1.0 if bit else 0.0] * bit_samples)
    samples.extend([1.0] * 20)
    return np.asarray(samples, dtype=np.float32)


def test_decode_uart_synthetic():
    samples = _uart_waveform(0xA5)
    result = decode_uart(samples, 1_000_000, UartConfig(baud=100_000))
    assert [frame["value"] for frame in result["frames"]] == [0xA5]
    assert result["frames"][0]["stop_ok"] is True


def test_decode_uart_even_parity_two_stop_back_to_back():
    value = 0x5A
    bits = [0] + [(value >> i) & 1 for i in range(8)]
    bits.append(sum(bits[1:]) % 2)  # even parity
    bits.extend([1, 1])
    samples: list[float] = [1.0] * 30
    for _ in range(3):  # back-to-back frames with a short idle gap
        for bit in bits:
            samples.extend([1.0 if bit else 0.0] * 10)
        samples.extend([1.0] * 8)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000, data_bits=8, parity="EVEN", stop_bits=2),
    )
    assert [frame["value"] for frame in result["frames"]] == [0x5A, 0x5A, 0x5A]
    assert all(frame["parity_ok"] and frame["stop_ok"] for frame in result["frames"])


def _i2c_waveforms(address_byte: int = 0xA0, data_byte: int = 0x5A) -> tuple[np.ndarray, np.ndarray]:
    bit = 20
    total = 500
    scl = np.ones(total, dtype=np.float32)
    sda = np.ones(total, dtype=np.float32)
    sda[5:bit] = 0.0  # start, held until the first clock-low phase
    bits = [(address_byte >> i) & 1 for i in range(7, -1, -1)] + [0]
    bits += [(data_byte >> i) & 1 for i in range(7, -1, -1)] + [0]
    pos = bit
    for value in bits:
        sda[pos + 5 : pos + bit] = float(value)
        scl[pos : pos + bit // 2] = 0.0
        pos += bit
    scl[pos : pos + bit // 2] = 0.0
    sda[pos : pos + bit // 2] = 0.0
    pos += bit // 2
    scl[pos : pos + bit // 2] = 1.0
    sda[pos : pos + 3] = 0.0
    sda[pos + 3 : pos + bit // 2] = 1.0
    return scl, sda


def test_decode_i2c_synthetic():
    scl, sda = _i2c_waveforms()
    result = decode_i2c(scl, sda, 1_000_000, I2cConfig(address_bits=7))
    assert len(result["transactions"]) == 1
    transaction = result["transactions"][0]
    assert transaction["address"] == 0x50
    assert transaction["rw"] == "WRITE"
    assert transaction["address_ack"] is True
    assert transaction["stop_index"] is not None
    assert not transaction.get("incomplete")
    assert [item["value"] for item in transaction["data"]] == [0x5A]
    assert transaction["data"][0]["ack"] is True


def test_decode_spi_synthetic():
    bits = [(0x5A >> i) & 1 for i in range(7, -1, -1)]
    half = 8
    sclk: list[float] = []
    mosi: list[float] = []
    for bit in bits:
        sclk.extend([0.0] * half + [1.0] * half)
        mosi.extend([float(bit)] * (2 * half))
    result = decode_spi(
        np.asarray(sclk),
        np.asarray(mosi),
        1_000_000,
        SpiConfig(cpol=0, cpha=0, word_bits=8),
    )
    assert [word["mosi"] for word in result["words"]] == [0x5A]


class _FakeStore:
    def __init__(self, waveforms, group_id: str = "G1"):
        self._waveforms = waveforms
        self._group_id = group_id

    def load_waveform(self, capture_id: str):
        return self._waveforms[capture_id]

    def get(self, capture_id: str):
        return {"group_id": self._group_id, "idn": "MOCK"}


def _wave(
    channel: int,
    values: np.ndarray,
    rate: float = 1_000_000,
    start: int = 1,
    x_origin: float = 0.0,
):
    return SimpleNamespace(
        channel=channel,
        volts=values,
        points=len(values),
        start_point=start,
        stop_point=start + len(values) - 1,
        sample_rate_hz=rate,
        idn="MOCK",
        preamble={
            "x_origin": x_origin,
            "x_reference": 0.0,
            "x_increment": 1.0 / rate,
        },
    )


def test_decode_capture_spi_named_roles():
    bits = [(0x5A >> i) & 1 for i in range(7, -1, -1)]
    sclk, mosi = _spi_arrays(bits)
    cs = np.zeros(len(sclk), dtype=float)
    store = _FakeStore(
        {
            "sclk": _wave(1, sclk),
            "cs": _wave(2, cs),
            "mosi": _wave(3, mosi),
        }
    )
    result = decode_capture(
        store,
        "spi",
        ["sclk", "cs", "mosi"],
        spi_roles=["sclk", "cs", "mosi"],
    )
    assert [word["mosi"] for word in result["words"]] == [0x5A]

    with pytest.raises(ValidationError, match="至少需要"):
        decode_capture(
            store,
            "spi",
            ["sclk", "cs", "mosi"],
            spi_roles=["sclk", "cs", "miso"],
        )
    with pytest.raises(ValidationError, match="只适用于"):
        decode_capture(
            _FakeStore({"u": _wave(1, _uart_waveform(0x55))}),
            "uart",
            ["u"],
            spi_roles=["sclk"],
        )


def test_decode_capture_service_uart_and_i2c():
    uart = _wave(1, _uart_waveform(0x3C))
    store = _FakeStore({"u": uart})
    result = decode_capture(store, "uart", ["u"], baud=100_000)
    assert result["frames"][0]["value"] == 0x3C

    scl, sda = _i2c_waveforms()
    store = _FakeStore({"scl": _wave(1, scl), "sda": _wave(2, sda)})
    result = decode_capture(store, "i2c", ["scl", "sda"])
    assert result["transactions"][0]["address"] == 0x50
    assert result["transactions"][0]["data"][0]["value"] == 0x5A


def test_decode_uart_checks_received_parity_bit():
    value = 0x5A
    bits = [0] + [(value >> i) & 1 for i in range(8)]
    bits.append(1)  # wrong even parity (0x5A has four ones -> 0 is correct)
    bits.extend([1, 1])
    samples: list[float] = [1.0] * 20
    for bit in bits:
        samples.extend([1.0 if bit else 0.0] * 10)
    samples.extend([1.0] * 20)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000, parity="EVEN", stop_bits=2),
    )
    assert len(result["frames"]) == 1
    assert result["frames"][0]["value"] == value
    assert result["frames"][0]["parity_ok"] is False


def test_decode_uart_back_to_back_without_idle_gap():
    value = 0x5A
    bits = [0] + [(value >> i) & 1 for i in range(8)]
    bits.append(0)  # even parity
    bits.extend([1, 1])
    samples: list[float] = [1.0] * 20
    for _ in range(3):
        for bit in bits:
            samples.extend([1.0 if bit else 0.0] * 10)
    samples.extend([1.0] * 20)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000, parity="EVEN", stop_bits=2),
    )
    assert [frame["value"] for frame in result["frames"]] == [value, value, value]


def _spi_arrays(bits: list[int]) -> tuple[np.ndarray, np.ndarray]:
    half = 8
    sclk: list[float] = []
    mosi: list[float] = []
    for bit in bits:
        sclk.extend([0.0] * half + [1.0] * half)
        mosi.extend([float(bit)] * (2 * half))
    return np.asarray(sclk), np.asarray(mosi)


def test_decode_spi_cs_gap_does_not_merge_words():
    bits = [(0x5A >> i) & 1 for i in range(7, -1, -1)]
    bits += [(0xA5 >> i) & 1 for i in range(7, -1, -1)]
    sclk, mosi = _spi_arrays(bits)
    # Active-low CS: active for the first 4 edges, inactive for the next 4,
    # active again for the final 8 edges.  A partial word must be discarded.
    cs = np.ones(len(sclk), dtype=float)
    edge_starts = [i for i in range(1, len(sclk)) if sclk[i] > 0.5 and sclk[i - 1] <= 0.5]
    cs[edge_starts[0] - 9 : edge_starts[3] + 4] = 0.0
    cs[edge_starts[8] - 9 : edge_starts[15] + 4] = 0.0
    result = decode_spi(
        sclk,
        mosi,
        1_000_000,
        SpiConfig(cpol=0, cpha=0, word_bits=8, cs_active_low=True),
        cs=cs,
    )
    assert [word["mosi"] for word in result["words"]] == [0xA5]


def test_decode_spi_constant_high_cs_is_inactive():
    bits = [(0x5A >> i) & 1 for i in range(7, -1, -1)]
    sclk, mosi = _spi_arrays(bits)
    cs = np.ones(len(sclk), dtype=float)
    result = decode_spi(
        sclk,
        mosi,
        1_000_000,
        SpiConfig(cpol=0, cpha=0, word_bits=8, cs_active_low=True),
        cs=cs,
    )
    assert result["words"] == []


def _i2c_bytes(byte_values: list[int]) -> tuple[np.ndarray, np.ndarray]:
    bit = 20
    total = 40 + bit * (9 * len(byte_values) + 2)
    scl = np.ones(total, dtype=np.float32)
    sda = np.ones(total, dtype=np.float32)
    sda[5:bit] = 0.0
    pos = bit
    for value in byte_values:
        bits = [(value >> i) & 1 for i in range(7, -1, -1)] + [0]
        for b in bits:
            sda[pos + 5 : pos + bit] = float(b)
            scl[pos : pos + bit // 2] = 0.0
            pos += bit
    scl[pos : pos + bit // 2] = 0.0
    sda[pos : pos + bit // 2] = 0.0
    pos += bit // 2
    scl[pos : pos + bit // 2] = 1.0
    sda[pos : pos + 3] = 0.0
    sda[pos + 3 : pos + bit // 2] = 1.0
    return scl, sda


def test_decode_i2c_10_bit_address():
    # 10-bit address 0x2A5, write: first byte 0xF4, second byte 0xA5,
    # then data 0x3C.
    scl, sda = _i2c_bytes([0xF4, 0xA5, 0x3C])
    result = decode_i2c(scl, sda, 1_000_000, I2cConfig(address_bits=10))
    assert len(result["transactions"]) == 1
    transaction = result["transactions"][0]
    assert transaction["address"] == 0x2A5
    assert transaction["rw"] == "WRITE"
    assert transaction["address_ack"] is True
    assert transaction["stop_index"] is not None
    assert not transaction.get("incomplete")
    assert [item["value"] for item in transaction["data"]] == [0x3C]


def test_decode_uart_ten_back_to_back_frames_at_low_sample_rate():
    rate = 1_000_000.0
    baud = 115200.0
    bit_time = 1.0 / baud
    frame_time = 12 * bit_time
    value = 0x5A
    frame_bits = [0] + [(value >> i) & 1 for i in range(8)] + [0, 1, 1]
    idle = 20
    total = idle + int(10 * frame_time * rate) + 40
    n = np.arange(total)
    t = (n - idle) / rate
    active = t >= 0
    frame_index = np.floor(np.where(active, t, 0) / frame_time).astype(int)
    pos = t - frame_index * frame_time
    bit_index = np.floor(pos / bit_time).astype(int)
    levels = np.ones(total, dtype=float)
    for k in range(10):
        for b, level in enumerate(frame_bits):
            mask = active & (frame_index == k) & (bit_index == b)
            levels[mask] = float(level)
    result = decode_uart(
        levels,
        rate,
        UartConfig(baud=baud, parity="EVEN", stop_bits=2),
    )
    assert [frame["value"] for frame in result["frames"]] == [value] * 10
    assert all(frame["parity_ok"] and frame["stop_ok"] for frame in result["frames"])


def test_decode_i2c_10_bit_read():
    # Same 10-bit address 0x2A5, read: first byte 0xF5, second 0xA5.
    scl, sda = _i2c_bytes([0xF5, 0xA5, 0x3C])
    result = decode_i2c(scl, sda, 1_000_000, I2cConfig(address_bits=10))
    assert len(result["transactions"]) == 1
    transaction = result["transactions"][0]
    assert transaction["address"] == 0x2A5
    assert transaction["rw"] == "READ"
    assert transaction["stop_index"] is not None
    assert [item["value"] for item in transaction["data"]] == [0x3C]


def _i2c_with_repeated_start(write_bytes: list[int], read_bytes: list[int]):
    bit = 20
    total = 120 + bit * 9 * (len(write_bytes) + len(read_bytes)) * 2
    scl = np.ones(total, dtype=np.float32)
    sda = np.ones(total, dtype=np.float32)
    pos = bit
    sda[5:bit] = 0.0
    for value in write_bytes:
        for b in [(value >> i) & 1 for i in range(7, -1, -1)] + [0]:
            sda[pos + 5 : pos + bit] = float(b)
            scl[pos : pos + bit // 2] = 0.0
            pos += bit
    # Repeated start: release SDA while SCL low, SCL high, SDA falls.
    scl[pos : pos + bit // 2] = 0.0
    sda[pos : pos + bit] = 1.0
    pos += bit // 2
    scl[pos : pos + bit // 2] = 1.0
    sda[pos + 5 : pos + bit] = 0.0
    pos += bit
    for value in read_bytes:
        for b in [(value >> i) & 1 for i in range(7, -1, -1)] + [0]:
            sda[pos + 5 : pos + bit] = float(b)
            scl[pos : pos + bit // 2] = 0.0
            pos += bit
    scl[pos : pos + bit // 2] = 0.0
    sda[pos : pos + bit // 2] = 0.0
    pos += bit // 2
    scl[pos : pos + bit // 2] = 1.0
    sda[pos : pos + 3] = 0.0
    sda[pos + 3 : pos + bit // 2] = 1.0
    return scl, sda


def test_decode_i2c_10_bit_repeated_start_read():
    scl, sda = _i2c_with_repeated_start([0xF4, 0xA5, 0x5A], [0xF5, 0x3C])
    result = decode_i2c(scl, sda, 1_000_000, I2cConfig(address_bits=10))
    assert len(result["transactions"]) == 2
    first, second = result["transactions"]
    assert first["address"] == 0x2A5 and first["rw"] == "WRITE"
    assert [d["value"] for d in first["data"]] == [0x5A]
    assert first["restart"] is True
    assert second["address"] == 0x2A5 and second["rw"] == "READ"
    assert [d["value"] for d in second["data"]] == [0x3C]
    assert second["stop_index"] is not None


def test_decode_capture_rejects_different_time_windows():
    scl, sda = _i2c_waveforms()
    store = _FakeStore({
        "scl": _wave(1, scl, start=1),
        "sda": _wave(2, sda, start=2),
    })
    with pytest.raises(ValidationError):
        decode_capture(store, "i2c", ["scl", "sda"])


def test_decode_uart_framing_error_does_not_resync_inside_frame():
    value = 0x55
    data_bits = [(value >> i) & 1 for i in range(8)]
    bad = [0] + data_bits + [0]   # corrupted stop bit
    good = [0] + data_bits + [1]
    samples: list[float] = [1.0] * 20
    for bit in bad:
        samples.extend([1.0 if bit else 0.0] * 10)
    samples.extend([1.0] * 10)  # idle gap lets the receiver resynchronize
    for bit in good:
        samples.extend([1.0 if bit else 0.0] * 10)
    samples.extend([1.0] * 20)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000),
    )
    assert [frame["value"] for frame in result["frames"]] == [value]
    assert len(result["framing_errors"]) == 1
    assert result["framing_errors"][0]["value"] == value
    assert all(frame["value"] != 0x95 for frame in result["frames"])


def test_decode_uart_5n1_5_stop_bits():
    value = 0x15
    bits = [0] + [(value >> i) & 1 for i in range(5)]
    samples: list[float] = [1.0] * 20
    for _ in range(3):
        for bit in bits:
            samples.extend([1.0 if bit else 0.0] * 10)
        samples.extend([1.0] * 15)  # 1.5 stop bits
    samples.extend([1.0] * 20)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000, data_bits=5, parity="NONE", stop_bits=1.5),
    )
    assert [frame["value"] for frame in result["frames"]] == [value] * 3
    assert all(frame["stop_ok"] for frame in result["frames"])


def test_decode_uart_frame_ends_at_capture_boundary():
    value = 0x55
    bits = [0] + [(value >> i) & 1 for i in range(8)] + [1]
    samples: list[float] = [1.0] * 10
    for bit in bits:
        samples.extend([1.0 if bit else 0.0] * 10)
    result = decode_uart(
        np.asarray(samples),
        1_000_000,
        UartConfig(baud=100_000),
    )
    assert [frame["value"] for frame in result["frames"]] == [value]


def test_decode_capture_rejects_different_groups():
    scl, sda = _i2c_waveforms()

    class _TwoGroups(_FakeStore):
        def get(self, capture_id: str):
            return {
                "group_id": "G1" if capture_id == "scl" else "G2",
                "idn": "MOCK",
            }

    store = _TwoGroups({"scl": _wave(1, scl), "sda": _wave(2, sda)})
    with pytest.raises(ValidationError):
        decode_capture(store, "i2c", ["scl", "sda"])


def test_decode_capture_rejects_different_time_origins():
    scl, sda = _i2c_waveforms()
    a = _wave(1, scl)
    b = _wave(2, sda)
    b.preamble = {"x_origin": 1e-3}
    store = _FakeStore({"scl": a, "sda": b})
    with pytest.raises(ValidationError):
        decode_capture(store, "i2c", ["scl", "sda"])


def test_decode_config_validation():
    samples = np.ones(100, dtype=float)
    with pytest.raises(ValidationError):
        decode_uart(samples, 1_000_000, UartConfig(baud=float("nan")))
    with pytest.raises(ValidationError):
        decode_uart(samples, 1_000_000, UartConfig(stop_bits=0))
    with pytest.raises(ValidationError):
        decode_uart(samples, 1_000_000, UartConfig(polarity="SIDEWAYS"))
    with pytest.raises(ValidationError):
        decode_uart(samples, 1_000_000, UartConfig(max_events=0))
    with pytest.raises(ValidationError):
        decode_uart(samples, 1_000_000, UartConfig(threshold=float("inf")))
    with pytest.raises(ValidationError):
        decode_i2c(samples, samples, 1_000_000, I2cConfig(max_events=0))
    with pytest.raises(ValidationError):
        decode_spi(samples, samples, 1_000_000, SpiConfig(max_events=0))
    with pytest.raises(ValidationError):
        decode_spi(samples, samples, 1_000_000, SpiConfig(bit_order="MIDDLE"))


def test_decode_uart_rejects_huge_stop_bits_before_allocation():
    samples = np.ones(2, dtype=float)
    with pytest.raises(ValidationError):
        decode_uart(
            samples,
            1_000_000,
            UartConfig(baud=100_000, stop_bits=1_000_000_000),
        )


def test_decode_i2c_reports_partial_byte_on_stop():
    bit = 20
    total = 40 + bit * 9 + bit * 3 + 40
    scl = np.ones(total, dtype=np.float32)
    sda = np.ones(total, dtype=np.float32)
    sda[5:bit] = 0.0
    pos = bit
    bits = [(0xA0 >> i) & 1 for i in range(7, -1, -1)] + [0]
    bits += [1, 0, 0]  # partial data byte (last bit low before stop)
    for b in bits:
        sda[pos + 5 : pos + bit] = float(b)
        scl[pos : pos + bit // 2] = 0.0
        pos += bit
    # SCL is already high after the last partial bit; stop = SDA rises
    # while SCL stays high (no extra clock edge).
    sda[pos : pos + 3] = 0.0
    sda[pos + 3 : pos + 6] = 1.0
    result = decode_i2c(scl, sda, 1_000_000, I2cConfig(address_bits=7))
    transaction = result["transactions"][0]
    assert transaction["address"] == 0x50
    assert transaction["data"] == []
    assert transaction["partial_bits"] == 3
    assert transaction["partial_reason"] == "stop"


def test_decode_capture_returns_absolute_capture_times():
    samples = _uart_waveform(0x55)
    store = _FakeStore({"u": _wave(1, samples, start=101, x_origin=-1e-3)})
    result = decode_capture(store, "uart", ["u"], baud=100_000)
    assert result["time_origin_s"] == pytest.approx(-0.0009)
    frame = result["frames"][0]
    expected = -1e-3 + (100 + frame["start_index"]) / 1_000_000
    assert frame["absolute_time_s"] == pytest.approx(expected)


def test_flat_signal_reports_threshold_uncertainty():
    samples = np.full(200, 1.8, dtype=np.float32)
    result = decode_uart(samples, 1_000_000, UartConfig(baud=100_000))
    assert result["frames"] == []
    assert any("恒定" in item and "threshold" in item for item in result["warnings"])

    explicit = decode_uart(
        samples, 1_000_000, UartConfig(baud=100_000, threshold=0.9)
    )
    assert explicit["warnings"] == []


def _digital_wave(bits, source: str = "D0", rate: float = 1_000_000):
    offset = int(source[1:]) % 8
    bitmap = (np.asarray(bits, dtype=np.uint8) & 1) << offset
    return DigitalWaveform(
        source=source,
        mode="RAW",
        data_format="BYTE",
        start_point=1,
        stop_point=len(bitmap),
        preamble={
            "x_increment": 1.0 / rate,
            "x_origin": 0.0,
            "x_reference": 0.0,
        },
        bitmap=bitmap,
        x_increment=1.0 / rate,
        host="MOCK",
        idn="MOCK",
    )


def test_decode_capture_from_digital_bitmaps(store):
    samples = _uart_waveform(0x55)
    uart = store.save_digital(
        _digital_wave(samples > 0.5, "D0"), group_id="Guart"
    )
    decoded = decode_capture(
        store, "uart", [uart["capture_id"]], baud=100_000
    )
    assert [frame["value"] for frame in decoded["frames"]] == [0x55]
    assert decoded["captures"][0]["kind"] == "digital"

    scl, sda = _i2c_bytes([0x50])
    scl_capture = store.save_digital(
        _digital_wave(scl > 0.5, "D0"), group_id="Gi2c"
    )
    sda_capture = store.save_digital(
        _digital_wave(sda > 0.5, "D1"), group_id="Gi2c"
    )
    decoded = decode_capture(
        store,
        "i2c",
        [scl_capture["capture_id"], sda_capture["capture_id"]],
    )
    assert decoded["transactions"][0]["address"] == 0x28

    analog = store.save(
        make_waveform(_uart_waveform(0x55)), group_id="Guart"
    )
    with pytest.raises(ValidationError, match="混合"):
        decode_capture(
            store,
            "i2c",
            [uart["capture_id"], analog["capture_id"]],
        )
    with pytest.raises(ValidationError, match="不需要 threshold"):
        decode_capture(
            store, "uart", [uart["capture_id"]], threshold=0.5
        )


def test_decode_capture_window_keeps_absolute_time():
    samples = _uart_waveform(0x55)
    store = _FakeStore({"u": _wave(1, samples, start=101, x_origin=-1e-3)})
    full = decode_capture(store, "uart", ["u"], baud=100_000)
    window = decode_capture(
        store,
        "uart",
        ["u"],
        baud=100_000,
        start=10,
        stop=len(samples) - 10,
    )
    assert window["decode_start"] == 10
    assert window["decode_stop"] == len(samples) - 10
    assert window["decode_points"] == len(samples) - 20
    assert [frame["value"] for frame in window["frames"]] == [0x55]
    assert (
        window["frames"][0]["absolute_time_s"]
        == full["frames"][0]["absolute_time_s"]
    )
    assert window["frames"][0]["start_index"] == full["frames"][0]["start_index"] - 10

    with pytest.raises(ValidationError, match="解码区间"):
        decode_capture(store, "uart", ["u"], start=len(samples), stop=len(samples))
    with pytest.raises(ValidationError, match="解码区间"):
        decode_capture(store, "uart", ["u"], start=-1)


def test_decode_capture_per_signal_thresholds():
    scl, sda = _i2c_bytes([0x50])
    store = _FakeStore(
        {
            "scl": _wave(1, scl),
            "sda": _wave(2, sda + 4.0),
        }
    )
    common = decode_capture(store, "i2c", ["scl", "sda"], threshold=0.5)
    assert common["transactions"] == []
    per_signal = decode_capture(
        store, "i2c", ["scl", "sda"], thresholds=[0.5, 4.5]
    )
    assert per_signal["transactions"][0]["address"] == 0x28

    bits = [(0x5A >> i) & 1 for i in range(7, -1, -1)]
    sclk, mosi = _spi_arrays(bits)
    store = _FakeStore(
        {"sclk": _wave(1, sclk), "mosi": _wave(2, mosi + 4.0)}
    )
    wrong = decode_capture(store, "spi", ["sclk", "mosi"], threshold=0.5)
    assert [word["mosi"] for word in wrong["words"]] == [0xFF]
    right = decode_capture(
        store, "spi", ["sclk", "mosi"], thresholds=[0.5, 4.5]
    )
    assert [word["mosi"] for word in right["words"]] == [0x5A]

    store = _FakeStore(
        {
            "sclk": _wave(1, sclk),
            "cs": _wave(2, np.full(len(sclk), 4.0)),
            "mosi": _wave(3, mosi + 4.0),
        }
    )
    named = decode_capture(
        store,
        "spi",
        ["sclk", "cs", "mosi"],
        spi_roles=["sclk", "cs", "mosi"],
        thresholds=[0.5, 4.5, 4.5],
    )
    assert [word["mosi"] for word in named["words"]] == [0x5A]
