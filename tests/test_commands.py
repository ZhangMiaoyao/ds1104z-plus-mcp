from __future__ import annotations

from ds1104z_mcp import commands
from ds1104z_mcp.commands import (
    MeasureRequest,
    MeasureStatisticsRequest,
    SoftwareDecodeRequest,
    TriggerEdgeRequest,
    execute_capture,
    execute_measure,
    execute_measure_statistics,
    execute_software_decode,
    execute_trigger_edge,
)
from ds1104z_mcp.service import CaptureRequest


class _Scope:
    def __init__(self):
        self.calls = []

    def measure(self, *args, **kwargs):
        self.calls.append(("measure", args, kwargs))
        return {"ok": True}

    def measure_statistics(self, *args, **kwargs):
        self.calls.append(("measure_statistics", args, kwargs))
        return {"ok": True}

    def configure_edge_trigger(self, **kwargs):
        self.calls.append(("edge", (), kwargs))
        return {"ok": True}


def test_measure_and_trigger_requests_forward_options():
    scope = _Scope()
    assert execute_measure(
        scope, MeasureRequest(channel=2, items=["VPP"], channel_b=3)
    ) == {"ok": True}
    assert execute_measure_statistics(
        scope,
        MeasureStatisticsRequest(
            channel="D0", items=["FREQ"], stat_type="MIN", allow_acquire=False
        ),
    ) == {"ok": True}
    execute_trigger_edge(
        scope, TriggerEdgeRequest(source=4, level_v=0.5, slope="NEG")
    )
    assert scope.calls[0][1][0] == 2
    assert scope.calls[0][2]["channel_b"] == 3
    assert scope.calls[1][1][0] == "D0"
    assert scope.calls[1][2]["allow_acquire"] is False
    assert scope.calls[2][2] == {"source": 4, "level_v": 0.5, "slope": "NEG"}


def test_software_decode_request_maps_all_options(monkeypatch):
    recorded = {}

    def fake_decode(store, protocol, capture_ids, **kwargs):
        recorded.update(
            {
                "store": store,
                "protocol": protocol,
                "capture_ids": capture_ids,
                **kwargs,
            }
        )
        return {"ok": True}

    monkeypatch.setattr(commands, "decode_capture", fake_decode)
    store = object()
    request = SoftwareDecodeRequest(
        protocol="spi",
        capture_ids=["a", "b", "c"],
        spi_roles=["sclk", "cs", "mosi"],
        thresholds=[0.5, 4.5, 4.5],
        start=10,
        stop=200,
        max_events=123,
    )
    assert execute_software_decode(store, request) == {"ok": True}
    assert recorded["protocol"] == "spi"
    assert recorded["spi_roles"] == ["sclk", "cs", "mosi"]
    assert recorded["thresholds"] == [0.5, 4.5, 4.5]
    assert recorded["start"] == 10
    assert recorded["stop"] == 200
    assert recorded["max_events"] == 123


def test_capture_command_delegates(monkeypatch):
    recorded = {}

    def fake_capture(scope, store, request, *, log=None):
        recorded.update({"scope": scope, "store": store, "request": request, "log": log})
        return {"ok": True}

    monkeypatch.setattr(commands, "capture_channels", fake_capture)
    scope, store, log = object(), object(), object()
    request = CaptureRequest(channel=1, max_points=1000)
    assert execute_capture(scope, store, request, log=log) == {"ok": True}
    assert recorded["request"] is request
    assert recorded["log"] is log
