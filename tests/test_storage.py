from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
from conftest import make_waveform

from ds1104z_mcp.errors import ValidationError
from ds1104z_mcp.waveform import DigitalWaveform


def test_save_get_list_read(store):
    waveform = make_waveform(np.linspace(-1, 1, 1000), sample_rate_hz=1_000_000.0)
    waveform.codes = np.arange(1000, dtype=np.uint8)
    record = store.save(waveform, group_id="G1", note="unit test")
    capture_id = record["capture_id"]

    assert Path(record["files"]["voltage_npy"]).exists()
    assert Path(record["files"]["codes_npy"]).exists()
    assert Path(record["files"]["metadata_json"]).exists()

    loaded = store.get(capture_id)
    assert loaded["points"] == 1000
    assert loaded["group_id"] == "G1"
    assert loaded["note"] == "unit test"

    listing = store.list()
    assert listing["count"] == 1
    assert listing["captures"][0]["capture_id"] == capture_id

    filtered = store.list(group_id="G1")
    assert filtered["count"] == 1
    assert store.list(group_id="OTHER")["count"] == 0

    snippet = store.read_slice(capture_id, start=10, count=20)
    assert snippet["count"] == 20
    assert snippet["total_points"] == 1000
    assert snippet["time_s"][0] == pytest.approx(10e-6)
    assert snippet["voltage_v"][0] == pytest.approx(float(waveform.volts[10]), abs=1e-6)
    assert snippet["code"][0] == 10

    restored = store.load_waveform(capture_id)
    assert restored.points == 1000
    assert np.allclose(restored.volts, waveform.volts, atol=1e-6)


def test_export_csv_and_analysis(store):
    waveform = make_waveform(np.sin(np.linspace(0, 6.28, 500)), sample_rate_hz=100_000.0)
    waveform.codes = np.arange(500, dtype=np.uint8)
    capture_id = store.save(waveform)["capture_id"]

    exported = store.export_csv(capture_id)
    assert Path(exported["csv"]).exists()
    assert exported["size_bytes"] > 0
    lines = Path(exported["csv"]).read_text(encoding="utf-8").splitlines()
    assert lines[0] == "index,time_s,voltage_v,code"
    assert len(lines) == 501

    second = store.export_csv(capture_id)
    assert second["generated"] is False

    analysis = {"frequency": {"ok": True, "frequency_hz": 1000.0}}
    path = store.save_analysis(capture_id, analysis)
    assert Path(path).exists()
    assert store.get_analysis(capture_id) == analysis


def test_index_rebuild(store):
    waveform = make_waveform(np.zeros(100), sample_rate_hz=1_000_000.0)
    capture_id = store.save(waveform)["capture_id"]
    index_path = store.root / "index.json"
    assert index_path.exists()
    index_path.unlink()

    listing = store.list()
    assert listing["count"] == 1
    assert listing["captures"][0]["capture_id"] == capture_id
    assert json.loads(index_path.read_text(encoding="utf-8"))["captures"][0]["capture_id"] == capture_id


def test_index_concurrent_processes(store):
    script = textwrap.dedent(
        """
        import sys

        import numpy as np

        from ds1104z_mcp.storage import CaptureStore
        from ds1104z_mcp.waveform import Waveform

        root, count = sys.argv[1], int(sys.argv[2])
        store = CaptureStore(root)
        preamble = {
            "x_increment": 1e-6,
            "x_origin": 0.0,
            "x_reference": 0.0,
            "y_increment": 0.01,
            "y_origin": 0.0,
            "y_reference": 0.0,
        }
        for _ in range(count):
            waveform = Waveform(
                channel=1,
                mode="RAW",
                data_format="BYTE",
                start_point=1,
                stop_point=16,
                preamble=preamble,
                volts=np.zeros(16),
                host="test",
            )
            store.save(waveform)
        """
    )
    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    workers, per_worker = 4, 5
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(store.root), str(per_worker)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for _ in range(workers)
    ]
    for process in processes:
        _stdout, stderr = process.communicate(timeout=180)
        assert process.returncode == 0, stderr.decode("utf-8", errors="replace")

    index = json.loads((store.root / "index.json").read_text(encoding="utf-8"))
    ids = [item["capture_id"] for item in index["captures"]]
    assert len(ids) == workers * per_worker
    assert len(set(ids)) == len(ids)
    assert len(list(store.root.glob("*/meta.json"))) == workers * per_worker


def test_capture_lease_is_reentrant_and_excludes_other_processes(store):
    capture_id, _directory, array = store.create_frame_stack(
        "D0", "digital-record", 2, 100, dtype="uint8"
    )
    array[0, 0] = 1
    array.flush()
    del array

    with store.lock_capture(capture_id), store.lock_capture(capture_id):
        pass

    script = textwrap.dedent(
        """
        import sys
        import time

        from ds1104z_mcp.storage import CaptureStore

        store = CaptureStore(sys.argv[1])
        with store.lock_capture(sys.argv[2]):
            print("locked", flush=True)
            time.sleep(float(sys.argv[3]))
        """
    )
    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(store.root), capture_id, "1.5"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "locked"
        with pytest.raises(ValidationError, match="锁超时"), store.lock_capture(
            capture_id, timeout=0.3
        ):
            pass
    finally:
        _stdout, stderr = process.communicate(timeout=20)
    assert process.returncode == 0, stderr

    with store.lock_capture(capture_id, timeout=2.0):
        pass


def test_invalid_capture_id(store):
    with pytest.raises(ValidationError):
        store.get("../outside")
    with pytest.raises(ValidationError):
        store.get("with/slash")


def test_frame_stack_progress_roundtrip(store):
    capture_id, _directory, array = store.create_frame_stack(
        "D0", "digital-record", 2, 100, dtype="uint8", group_id="Gprog",
        start_frame=1, end_frame=2,
    )
    array[0] = 7
    array.flush()
    del array

    store.update_frame_progress(capture_id, 2)
    meta = store.get(capture_id)
    assert meta["complete"] is False
    assert meta["progress"]["next_frame"] == 2
    reopened = store.open_frame_stack(capture_id)
    assert reopened.shape == (2, 100)
    assert reopened[0, 0] == 7


def test_frame_stack_rejects_slice_and_csv(store):
    capture_id, _directory, array = store.create_frame_stack(
        "D0", "digital-record", 2, 100, dtype="uint8", group_id="Gframe"
    )
    array[0] = 1
    array.flush()
    del array

    with pytest.raises(ValidationError):
        store.read_slice(capture_id)
    with pytest.raises(ValidationError):
        store.export_csv(capture_id)


def test_meta_validation_and_array_size_checks(store, tmp_path):
    waveform = make_waveform(np.zeros(100), sample_rate_hz=1_000_000.0)
    capture_id = store.save(waveform)["capture_id"]
    meta_path = store.capture_dir(capture_id) / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    meta["capture_id"] = "NOT_THIS_DIR"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValidationError, match="不一致"):
        store.get(capture_id)

    meta["capture_id"] = capture_id
    meta["schema_version"] = 99
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValidationError, match="schema_version"):
        store.get(capture_id)

    meta["schema_version"] = 1
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    np.save(store.capture_dir(capture_id) / "voltage.npy", np.zeros(50))
    with pytest.raises(ValidationError, match="voltage.npy"):
        store.load_waveform(capture_id)

    digital = DigitalWaveform(
        source="D0",
        mode="RAW",
        data_format="BYTE",
        start_point=1,
        stop_point=100,
        preamble={
            "x_increment": 1e-6,
            "x_origin": 0.0,
            "x_reference": 0.0,
        },
        bitmap=np.zeros(100, dtype=np.uint8),
        x_increment=1e-6,
        host="MOCK",
        idn="MOCK",
    )
    digital_id = store.save_digital(digital)["capture_id"]
    np.save(store.capture_dir(digital_id) / "bitmap.npy", np.zeros(50, dtype=np.uint8))
    with pytest.raises(ValidationError, match="bitmap.npy"):
        store.load_digital(digital_id)


def test_load_and_slice_reject_wrong_shapes_and_codes(store):
    waveform = make_waveform(
        np.zeros(100),
        sample_rate_hz=1_000_000.0,
        codes=np.arange(100, dtype=np.uint8),
    )
    capture_id = store.save(waveform)["capture_id"]
    directory = store.capture_dir(capture_id)

    np.save(directory / "codes.npy", np.zeros(50, dtype=np.uint8))
    with pytest.raises(ValidationError, match="codes.npy"):
        store.load_waveform(capture_id)

    np.save(directory / "voltage.npy", np.zeros((50, 2), dtype=np.float32))
    with pytest.raises(ValidationError, match="voltage.npy"):
        store.load_waveform(capture_id)
    with pytest.raises(ValidationError, match="voltage.npy"):
        store.read_slice(capture_id)


def test_schema_v1_legacy_read_is_non_destructive(store):
    waveform = make_waveform(np.zeros(50), sample_rate_hz=1_000_000.0)
    capture_id = store.save(waveform)["capture_id"]
    meta_path = store.capture_dir(capture_id) / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.pop("schema_version", None)
    meta.pop("kind", None)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    before = meta_path.read_bytes()

    loaded = store.get(capture_id)
    assert loaded["points"] == 50
    assert meta_path.read_bytes() == before
    store.load_waveform(capture_id)
    assert meta_path.read_bytes() == before

    meta["schema_version"] = True
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValidationError, match="schema_version"):
        store.get(capture_id)


def test_frame_stack_progress_and_complete_contract(store):
    capture_id, _directory, array = store.create_frame_stack(
        "D0", "digital-record", 2, 100, dtype="uint8"
    )
    array[0] = 1
    array.flush()
    del array
    store.update_frame_progress(capture_id, 2)
    assert store.get(capture_id)["progress"]["next_frame"] == 2

    meta_path = store.capture_dir(capture_id) / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["progress"]["next_frame"] = 99
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValidationError, match="progress.next_frame"):
        store.get(capture_id)

    meta["progress"]["next_frame"] = 3
    meta["complete"] = True
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValidationError, match="preamble"):
        store.get(capture_id)
