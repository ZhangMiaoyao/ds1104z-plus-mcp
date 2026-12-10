from __future__ import annotations

import json
from pathlib import Path

from ds1104z_mcp.cli import main

MOCK_PORT = 15561


def _json(output: str) -> dict:
    return json.loads(output[output.find("{") :])


def test_cli_status(tmp_path, capsys):
    from mock_scope import MockScope

    with MockScope(port=MOCK_PORT, points=300_000):
        code = main(
            [
                "status",
                "--host",
                "127.0.0.1",
                "--port",
                str(MOCK_PORT),
            ]
        )
    assert code == 0
    payload = _json(capsys.readouterr().out)
    assert "DS1104Z" in payload["device"]["raw"]
    assert payload["trigger_state"] == "STOP"


def test_cli_capture_and_storage(tmp_path, capsys):
    from mock_scope import MockScope

    with MockScope(port=MOCK_PORT, points=300_000):
        code = main(
            [
                "capture",
                "--host",
                "127.0.0.1",
                "--port",
                str(MOCK_PORT),
                "--channels",
                "1",
                "--max-points",
                "1000",
                "--preview",
                "--out",
                str(tmp_path / "captures"),
            ]
        )
        assert code == 0
        payload = _json(capsys.readouterr().out)
        capture = payload["captures"][0]
        capture_id = capture["capture_id"]
        assert capture["points"] == 1000
        assert Path(capture["files"]["voltage_npy"]).exists()

        code = main(["captures", "list", "--root", str(tmp_path / "captures")])
        assert code == 0
        listing = _json(capsys.readouterr().out)
        assert listing["count"] == 1

        code = main(
            [
                "captures",
                "read",
                "--root",
                str(tmp_path / "captures"),
                "--capture",
                capture_id,
                "--start",
                "10",
                "--count",
                "20",
            ]
        )
        assert code == 0
        snippet = _json(capsys.readouterr().out)
        assert snippet["count"] == 20

        code = main(
            [
                "captures",
                "analyze",
                "--root",
                str(tmp_path / "captures"),
                "--capture",
                capture_id,
                "--ops",
                "stats,frequency",
            ]
        )
        assert code == 0
        analysis = _json(capsys.readouterr().out)
        assert analysis["stats"]["points"] == 1000


def test_cli_measure_and_screenshot(tmp_path, capsys):
    from mock_scope import MockScope

    with MockScope(port=MOCK_PORT, points=300_000):
        code = main(
            [
                "measure",
                "--host",
                "127.0.0.1",
                "--port",
                str(MOCK_PORT),
                "--channel",
                "1",
                "--items",
                "VPP,FREQ",
            ]
        )
        assert code == 0
        measured = _json(capsys.readouterr().out)
        assert set(measured["items"]) == {"VPP", "FREQ"}

        shot = tmp_path / "shot.png"
        code = main(
            [
                "screenshot",
                "--host",
                "127.0.0.1",
                "--port",
                str(MOCK_PORT),
                "--out",
                str(shot),
            ]
        )
        assert code == 0
        assert shot.exists()
        _json(capsys.readouterr().out)


def test_cli_advanced_features(tmp_path, capsys):
    from mock_scope import MockScope

    base = ["--host", "127.0.0.1", "--port", str(MOCK_PORT)]
    with MockScope(port=MOCK_PORT, points=300_000):
        code = main(
            ["la-config", *base, "--state", "--pod1-threshold", "3.3"]
        )
        assert code == 0
        la = _json(capsys.readouterr().out)
        assert la["state"] is True
        assert la["pod1"]["threshold_v"] == 3.3

        code = main(
            ["digital-channel", *base, "--channels", "0,1", "--display", "--label", "CAL"]
        )
        assert code == 0
        channels = _json(capsys.readouterr().out)["channels"]
        assert [item["channel"] for item in channels] == ["D0", "D1"]
        assert channels[0]["label"] == "CAL"

        code = main(
            [
                "digital-capture", *base, "--source", "D0",
                "--max-points", "1000", "--out", str(tmp_path / "digital"),
            ]
        )
        assert code == 0
        capture = _json(capsys.readouterr().out)["capture"]
        assert capture["kind"] == "digital"
        assert capture["points"] == 1000

        code = main(
            [
                "mask-config", *base, "--enable", "--source", "CH1",
                "--x", "0.2", "--y", "1.0", "--create", "--operate", "RUN",
            ]
        )
        assert code == 0
        mask = _json(capsys.readouterr().out)
        assert mask["enabled"] is True
        assert mask["x_div"] == 0.2

        code = main(
            [
                "ref-config", *base, "--display", "--enable", "--source", "CH1",
                "--color", "GREEN", "--save",
            ]
        )
        assert code == 0
        ref = _json(capsys.readouterr().out)
        assert ref["display"] is True
        assert ref["references"][0]["color"] == "GREEn"

        code = main(["cursor-track", *base, "--source1", "CH1", "--ax", "100", "--bx", "300"])
        assert code == 0
        assert _json(capsys.readouterr().out)["bx"] == 300

        code = main(
            [
                "measurement-config", *base, "--source", "1",
                "--clear-items", "ALL", "--statistics-reset",
            ]
        )
        assert code == 0
        measurement = _json(capsys.readouterr().out)
        assert measurement["source"] == "CHAN1"

        code = main(
            [
                "trigger-params", *base, "--mode", "RUNT",
                "--params", '{"source":"CH1","when":"GREATER"}',
            ]
        )
        assert code == 0
        assert _json(capsys.readouterr().out)["status"]["params"]["when"] == "GREATER"

        code = main(
            [
                "decoder-config", *base, "--mode", "UART", "--display",
                "--params", '{"tx":"D0","baud":115200}',
            ]
        )
        assert code == 0
        decoder = _json(capsys.readouterr().out)
        assert decoder["display"] is True
        assert decoder["params"]["baud"] == "115200"

        code = main(["event-table-config", *base, "--display", "--format", "HEX"])
        assert code == 0
        event_table = _json(capsys.readouterr().out)
        assert event_table["display"] is True
        assert event_table["format"] == "HEX"

        code = main(["math-option-status", *base])
        assert code == 0
        assert _json(capsys.readouterr().out)["start"] == 0

        code = main(
            [
                "long-capture-start", *base, "--frames", "2",
                "--interval", "0.001", "--depth", "6000",
            ]
        )
        assert code == 0
        started = _json(capsys.readouterr().out)
        assert started["ok"] is True
        assert started["record"]["end_frame"] == 2

        code = main(
            [
                "long-capture-download", *base, "--start-frame", "1",
                "--end-frame", "2", "--max-points", "1000",
                "--out", str(tmp_path / "long"),
            ]
        )
        assert code == 0
        downloaded = _json(capsys.readouterr().out)
        assert downloaded["frames"] == 2
        assert Path(downloaded["files"]["frames_npy"]).exists()
