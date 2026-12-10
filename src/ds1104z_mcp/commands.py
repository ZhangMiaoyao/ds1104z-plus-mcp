"""Application command layer shared by MCP and CLI adapters (M3).

This module owns request normalization and execution for the workflows that
were previously wired twice.  It deliberately knows nothing about FastMCP,
argparse, images or terminal output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .instrument import DS1104Z
from .service import (
    CaptureRequest,
    capture_channels,
    decode_capture,
)
from .storage import CaptureStore


@dataclass
class SoftwareDecodeRequest:
    protocol: str
    capture_ids: list[str]
    baud: float = 115200.0
    data_bits: int = 8
    parity: str = "NONE"
    stop_bits: float = 1.0
    polarity: str = "NORMAL"
    address_bits: int = 7
    cpol: int = 0
    cpha: int = 0
    bit_order: str = "MSB"
    word_bits: int = 8
    cs_active_low: bool = True
    threshold: float | None = None
    max_events: int = 100_000
    spi_roles: list[str] | None = None
    thresholds: list[float | None] | None = None
    start: int | None = None
    stop: int | None = None


def execute_software_decode(
    store: CaptureStore, request: SoftwareDecodeRequest
) -> dict:
    return decode_capture(
        store,
        request.protocol,
        request.capture_ids,
        baud=request.baud,
        data_bits=request.data_bits,
        parity=request.parity,
        stop_bits=request.stop_bits,
        polarity=request.polarity,
        address_bits=request.address_bits,
        cpol=request.cpol,
        cpha=request.cpha,
        bit_order=request.bit_order,
        word_bits=request.word_bits,
        cs_active_low=request.cs_active_low,
        threshold=request.threshold,
        max_events=request.max_events,
        spi_roles=request.spi_roles,
        thresholds=request.thresholds,
        start=request.start,
        stop=request.stop,
    )


@dataclass
class MeasureRequest:
    channel: int | str = 1
    items: list[str] = field(default_factory=list)
    channel_b: int | str | None = None


def execute_measure(scope: DS1104Z, request: MeasureRequest) -> dict:
    return scope.measure(
        request.channel,
        request.items,
        channel_b=request.channel_b,
    )


@dataclass
class MeasureStatisticsRequest:
    channel: int | str = 1
    items: list[str] = field(default_factory=list)
    stat_type: str = "MAX"
    allow_acquire: bool = True


def execute_measure_statistics(
    scope: DS1104Z, request: MeasureStatisticsRequest
) -> dict:
    return scope.measure_statistics(
        request.channel,
        request.items,
        stat_type=request.stat_type,
        allow_acquire=request.allow_acquire,
    )


@dataclass
class TriggerEdgeRequest:
    source: int | str | None = None
    level_v: float | None = None
    slope: str | None = None


def execute_trigger_edge(scope: DS1104Z, request: TriggerEdgeRequest) -> dict:
    return scope.configure_edge_trigger(
        source=request.source,
        level_v=request.level_v,
        slope=request.slope,
    )


def execute_capture(
    scope: DS1104Z,
    store: CaptureStore,
    request: CaptureRequest,
    *,
    log: Any = None,
) -> dict:
    return capture_channels(scope, store, request, log=log)
