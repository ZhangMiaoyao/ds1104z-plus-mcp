from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from conftest import make_waveform

from ds1104z_mcp.digital_analysis import (
    bus_runs,
    channel_runs,
    compare_edges,
    digital_events,
    digital_events_multi,
)
from ds1104z_mcp.errors import ValidationError
from ds1104z_mcp.viewer import (
    export_capture_html,
    export_waveform_html,
    render_digital_html,
    render_waveform_html,
)
from ds1104z_mcp.waveform import DigitalWaveform


def _digital_waveform() -> DigitalWaveform:
    bitmap = np.zeros(1000, dtype=np.uint8)
    bitmap[100:300] = 1  # D0 high from sample 100..299
    bitmap[500:700] = 2  # D1 high from sample 500..699
    preamble = {
        "format_code": 0,
        "type_code": 2,
        "points": 1000,
        "count": 1,
        "x_increment": 1e-6,
        "x_origin": 0.0,
        "x_reference": 0.0,
        "y_increment": 0.0,
        "y_origin": 0.0,
        "y_reference": 0.0,
        "raw": "",
    }
    return DigitalWaveform(
        source="D0",
        mode="RAW",
        data_format="BYTE",
        start_point=1,
        stop_point=1000,
        preamble=preamble,
        bitmap=bitmap,
        x_increment=1e-6,
        host="mock",
        idn="mock",
    )


def test_digital_runs_edges_and_bus():
    waveform = _digital_waveform()
    d0 = channel_runs(waveform, "D0")
    assert d0["run_count"] == 3
    assert d0["edge_count"] == 2
    assert [run["level"] for run in d0["runs"]] == [0, 1, 0]
    assert [run["duration_s"] for run in d0["runs"]] == pytest.approx(
        [100e-6, 200e-6, 700e-6]
    )
    assert d0["edges"][0]["kind"] == "RISE"
    assert d0["edges"][0]["t_s"] == pytest.approx(100e-6)
    assert d0["edges"][1]["kind"] == "FALL"

    bus = bus_runs(waveform)
    assert [run["value"] for run in bus["runs"]] == [0, 1, 0, 2, 0]
    assert [run["hex"] for run in bus["runs"]] == ["00", "01", "00", "02", "00"]

    events = digital_events(waveform, channels=["D0"], include_bus=True)
    assert events["channels"][0]["channel"] == "D0"
    assert events["bus"]["run_count"] == 5


def test_compare_edges():
    waveform = _digital_waveform()
    hw = channel_runs(waveform, "D0")["edges"]
    reference = [
        {"t_us": 100.0, "kind": "RISE"},
        {"t_us": 300.0, "kind": "FALL"},
    ]
    result = compare_edges(reference, hw, tolerance_s=1e-6)
    assert result["matched_count"] == 2
    assert result["missing_count"] == 0
    assert result["added_count"] == 0
    assert result["first_divergence_s"] is None

    shifted = compare_edges(
        [{"t_us": 101.0, "kind": "RISE"}], hw, tolerance_s=2e-6
    )
    assert shifted["matched_count"] == 1
    assert shifted["shifted_count"] == 1
    assert shifted["shifted"][0]["delta_s"] == pytest.approx(-1e-6)

    missing = compare_edges([{"t_us": 900.0, "kind": "RISE"}], hw)
    assert missing["missing_count"] == 1


def test_html_viewer(tmp_path: Path, store):
    waveform = make_waveform(
        np.sin(np.linspace(0, 20 * np.pi, 5000)), sample_rate_hz=1_000_000
    )
    html = render_waveform_html([waveform], title="viewer-test", max_points=1000)
    assert "<canvas" in html
    assert "viewer-test" in html
    assert "__DATA__" not in html
    record = store.save(waveform)
    exported = export_waveform_html(
        store, [record["capture_id"]], tmp_path / "viewer.html", max_points=1000
    )
    assert Path(exported["html"]).exists()
    assert Path(exported["html"]).stat().st_size > 1000


def test_digital_html_viewer(tmp_path: Path, store):
    waveform = _digital_waveform()
    html = render_digital_html(
        [waveform], title="digital-viewer-test", max_transitions=1000
    )
    assert "<canvas" in html
    assert "digital-viewer-test" in html
    assert "D0" in html
    assert "BUS D0..D7" in html
    assert "__DATA__" not in html

    record = store.save_digital(waveform)
    exported = export_capture_html(
        store, [record["capture_id"]], tmp_path / "digital.html"
    )
    assert exported["groups"] == ["D0..D7"]
    assert len(exported["channels"]) == 8
    assert Path(exported["html"]).exists()
    assert Path(exported["html"]).stat().st_size > 1000


def test_digital_html_transition_limit():
    with pytest.raises(ValidationError, match="max_transitions"):
        render_digital_html([_digital_waveform()], max_transitions=1)


def test_digital_events_multi_groups():
    from dataclasses import replace

    low = _digital_waveform()
    high = replace(low, source="D8")
    events = digital_events_multi([low, high])
    assert events["groups"] == ["D0..D7", "D8..D15"]
    assert len(events["channels"]) == 16
    assert len(events["buses"]) == 2
    assert events["channels"][0]["channel"] == "D0"
    assert events["channels"][-1]["channel"] == "D15"


def test_digital_viewer_two_groups():
    from dataclasses import replace

    low = _digital_waveform()
    high = replace(low, source="D8")
    html = render_digital_html([low, high], title="16-lane-test", max_transitions=1000)
    assert "D0..D7" in html
    assert "D8..D15" in html
    assert "D15" in html


def test_viewer_rejects_oversized_limits():
    waveform = make_waveform(
        np.sin(np.linspace(0, 20 * np.pi, 1000)), sample_rate_hz=1_000_000
    )
    with pytest.raises(ValidationError):
        render_waveform_html([waveform], max_points=99)
    with pytest.raises(ValidationError):
        render_digital_html([_digital_waveform()], max_transitions=99)


def test_export_html_mixed(tmp_path: Path, store):
    analog = store.save(
        make_waveform(
            np.sin(np.linspace(0, 20 * np.pi, 1000)), sample_rate_hz=1_000_000
        )
    )
    digital = store.save_digital(_digital_waveform())
    exported = export_capture_html(
        store,
        [analog["capture_id"], digital["capture_id"]],
        tmp_path / "mixed.html",
    )
    assert exported["mode"] == "mixed"
    assert Path(exported["html"]).exists()
    html = Path(exported["html"]).read_text(encoding="utf-8")
    assert "CH1" in html
    assert "D0" in html
    assert "__DATA__" not in html


def test_digital_events_dedupes_and_caps_budget():
    waveform = _digital_waveform()
    events = digital_events(waveform, channels=["D0", "D0", "D1"], include_bus=False)
    assert [item["channel"] for item in events["channels"]] == ["D0", "D1"]

    with pytest.raises(ValidationError, match="总预算"):
        digital_events(waveform, max_runs=1_000_000)
    with pytest.raises(ValidationError, match="最多 16"):
        digital_events(waveform, channels=["D0"] * 17)
    with pytest.raises(ValidationError, match="重复的数字组"):
        digital_events_multi([waveform, waveform])


def test_html_export_caps_capture_count(tmp_path: Path, store):
    capture_ids = [
        store.save(
            make_waveform(np.zeros(100), sample_rate_hz=1_000_000, channel=1)
        )["capture_id"]
        for _ in range(5)
    ]
    with pytest.raises(ValidationError, match="最多支持 4"):
        export_waveform_html(store, capture_ids, tmp_path / "too-many.html")

    deduped = export_waveform_html(
        store, [capture_ids[0], capture_ids[0]], tmp_path / "deduped.html"
    )
    assert deduped["captures"] == [capture_ids[0]]


def test_compare_edges_scan_budget():
    hardware = [{"t_s": index * 1e-6, "kind": "RISE"} for index in range(20_000)]
    reference = [{"t_s": index * 1e-6, "kind": "RISE"} for index in range(101)]
    with pytest.raises(ValidationError, match="候选边沿超过"):
        compare_edges(reference, hardware, tolerance_s=1.0)
