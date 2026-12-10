from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mock_scope import MockScope

MOCK_PORT = 15560


def _json_payload(result) -> dict:
    if getattr(result, "structuredContent", None):
        content = result.structuredContent
        if isinstance(content, dict) and set(content) == {"result"}:
            return content["result"]
        return content
    text = "".join(
        block.text for block in result.content if getattr(block, "type", "") == "text"
    )
    return json.loads(text)


async def _exercise(params: StdioServerParameters, errlog, tmp_path: Path) -> None:
    async with stdio_client(params, errlog=errlog) as (read, write):  # noqa: SIM117
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            expected = {
                "scope_discover",
                "scope_connect",
                "scope_disconnect",
                "scope_device_info",
                "scope_status",
                "scope_run",
                "scope_stop",
                "scope_single",
                "scope_force_trigger",
                "scope_autoscale",
                "scope_wait_trigger",
                "scope_channel_config",
                "scope_timebase_config",
                "scope_trigger_config",
                "scope_trigger_edge",
                "scope_trigger_pulse",
                "scope_trigger_slope",
                "scope_trigger_video",
                "scope_trigger_info",
                "scope_acquisition_config",
                "scope_measurement_items",
                "scope_measure",
                "scope_measure_statistics",
                "scope_measurement_config",
                "scope_measurement_status",
                "scope_frequency_counter",
                "scope_math_config",
                "scope_fft_config",
                "scope_math_status",
                "scope_math_option_status",
                "scope_math_option_config",
                "scope_display_config",
                "scope_cursor_manual",
                "scope_cursor_status",
                "scope_la_status",
                "scope_la_config",
                "scope_digital_channel_config",
                "scope_digital_capture",
                "scope_capture",
                "scope_list_captures",
                "scope_get_capture",
                "scope_read_capture",
                "scope_analyze_capture",
                "scope_export_capture",
                "scope_export_html",
                "scope_digital_events",
                "scope_compare_edges",
                "scope_screenshot",
                "scope_system_status",
                "scope_self_test",
                "scope_error_queue",
                "scope_save_setup",
                "scope_restore_setup",
                "scope_trigger_params",
                "scope_trigger_params_status",
                "scope_record_status",
                "scope_record_config",
                "scope_record_control",
                "scope_playback_config",
                "scope_playback_control",
                "scope_playback_frame",
                "scope_read_recorded_frame",
                "scope_long_capture_start",
                "scope_long_capture_download",
                "scope_job_status",
                "scope_job_list",
                "scope_job_cancel",
                "scope_cursor_track",
                "scope_cursor_auto",
                "scope_cursor_xy",
                "scope_mask_status",
                "scope_mask_config",
                "scope_reference_status",
                "scope_reference_config",
                "scope_decoder_status",
                "scope_decoder_config",
                "scope_event_table_status",
                "scope_event_table_config",
                "scope_event_table_data",
                "scope_software_decode",
                "scope_scpi",
            }
            missing = expected - names
            assert not missing, f"missing tools: {missing}"
            assert len(names) == 82
            schemas = {tool.name: tool.inputSchema for tool in tools.tools}
            for tool in tools.tools:
                assert tool.description
                assert schemas[tool.name]["type"] == "object"
            assert "background" in schemas["scope_long_capture_download"]["properties"]
            assert "capture_ids" in schemas["scope_digital_events"]["properties"]
            assert "sources" in schemas["scope_digital_capture"]["properties"]
            assert "statistics_reset" in schemas["scope_measurement_config"]["properties"]
            assert "protocol" in schemas["scope_software_decode"]["properties"]
            assert "capture_ids" in schemas["scope_software_decode"]["properties"]

            result = await session.call_tool("scope_help", {})
            assert not result.isError, result.content
            help_payload = _json_payload(result)
            assert "positioning" in help_payload
            assert "key_limits" in help_payload
            assert "tool_groups" in help_payload

            result = await session.call_tool(
                "scope_connect", {"host": "127.0.0.1", "port": MOCK_PORT}
            )
            assert not result.isError, result.content
            connected = _json_payload(result)
            assert connected["connected"] is True
            assert "DS1104Z" in connected["idn"]

            result = await session.call_tool("scope_job_list", {})
            assert not result.isError, result.content
            jobs = _json_payload(result)
            assert jobs["count"] == 0

            result = await session.call_tool(
                "scope_job_cancel", {"job_id": "missing"}
            )
            assert result.isError

            result = await session.call_tool(
                "scope_record_config",
                {"enable": True, "frames": 2, "interval_s": 0.001},
            )
            assert not result.isError, result.content

            result = await session.call_tool(
                "scope_long_capture_download",
                {
                    "source": "D0",
                    "start_frame": 1,
                    "end_frame": 2,
                    "max_points": 1000,
                    "background": True,
                },
            )
            assert not result.isError, result.content
            job = _json_payload(result)
            assert job["status"] in ("queued", "running")
            job_id = job["job_id"]
            for _ in range(100):
                result = await session.call_tool(
                    "scope_job_status", {"job_id": job_id}
                )
                assert not result.isError, result.content
                job_status = _json_payload(result)
                if job_status["status"] in ("completed", "failed"):
                    break
                await asyncio.sleep(0.1)
            assert job_status["status"] == "completed", job_status
            assert job_status["result"]["frames"] == 2
            job_capture_id = job_status["result"]["capture_id"]

            result = await session.call_tool(
                "scope_record_config", {"enable": False}
            )
            assert not result.isError, result.content

            result = await session.call_tool("scope_status", {})
            assert not result.isError, result.content
            status = _json_payload(result)
            assert status["trigger_state"] == "STOP"
            assert status["channels"]["CH1"]["scale_vdiv"] == 1.0

            result = await session.call_tool(
                "scope_channel_config",
                {"channel": 1, "scale_vdiv": 0.5, "offset_v": 0.25, "coupling": "AC"},
            )
            assert not result.isError, result.content
            channel = _json_payload(result)
            assert channel["scale_vdiv"] == 0.5
            assert channel["coupling"] == "AC"

            result = await session.call_tool(
                "scope_mask_config",
                {"enable": True, "source": 1, "x_div": 0.2, "y_div": 1.0},
            )
            assert not result.isError, result.content
            mask = _json_payload(result)
            assert mask["enabled"] is True
            assert mask["x_div"] == 0.2

            result = await session.call_tool(
                "scope_trigger_params",
                {"mode": "RUNT", "params": {"source": 1, "polarity": "NEG"}},
            )
            assert not result.isError, result.content
            runt = _json_payload(result)
            assert runt["status"]["params"]["polarity"] == "NEG"

            result = await session.call_tool(
                "scope_decoder_config",
                {"decoder": 1, "mode": "UART", "params": {"tx": "D0", "baud": 115200}},
            )
            assert not result.isError, result.content
            decoder = _json_payload(result)
            assert decoder["mode"] == "UART"
            assert decoder["params"]["baud"] == "115200"

            result = await session.call_tool("scope_record_status", {})
            assert not result.isError, result.content
            record = _json_payload(result)
            assert "record" in record and "playback" in record

            result = await session.call_tool(
                "scope_cursor_track", {"source1": 1, "ax": 100, "bx": 300}
            )
            assert not result.isError, result.content
            assert _json_payload(result)["bx"] == 300

            result = await session.call_tool(
                "scope_trigger_edge", {"source": 1, "level_v": 0.1, "slope": "NEG"}
            )
            assert not result.isError, result.content
            assert _json_payload(result)["slope"] == "NEG"

            result = await session.call_tool(
                "scope_measure", {"channel": 1, "items": "VPP,FREQ"}
            )
            assert not result.isError, result.content
            measured = _json_payload(result)
            assert set(measured["items"]) == {"VPP", "FREQ"}

            result = await session.call_tool(
                "scope_capture",
                {
                    "channels": [1],
                    "max_points": 5000,
                    "analyze": True,
                    "analysis_operations": "stats,frequency,duty_cycle",
                    "preview_points": 100,
                    "include_preview": True,
                    "note": "mcp test",
                },
            )
            assert not result.isError, result.content
            captured = _json_payload(result)
            assert captured["ok"] is True
            cap = captured["captures"][0]
            capture_id = cap["capture_id"]
            assert cap["points"] == 5000
            assert cap["stats"]["points"] == 5000
            assert len(cap["first_samples"]["voltage_v"]) == 20
            assert cap["preview"]["points"] <= 100
            assert cap["analysis"]["frequency"]["ok"] is True
            assert Path(cap["files"]["voltage_npy"]).exists()

            result = await session.call_tool(
                "scope_export_html",
                {
                    "capture_ids": [capture_id],
                    "output_path": str(tmp_path / "viewer.html"),
                    "max_points": 1000,
                },
            )
            assert not result.isError, result.content
            assert Path(_json_payload(result)["html"]).exists()

            result = await session.call_tool(
                "scope_read_capture",
                {"capture_id": capture_id, "start": 100, "count": 50},
            )
            assert not result.isError, result.content
            snippet = _json_payload(result)
            assert snippet["count"] == 50
            assert len(snippet["time_s"]) == 50
            assert len(snippet["voltage_v"]) == 50
            assert len(snippet["code"]) == 50

            result = await session.call_tool(
                "scope_analyze_capture",
                {"capture_id": capture_id, "operations": "stats,fft"},
            )
            assert not result.isError, result.content
            analysis = _json_payload(result)
            assert analysis["stats"]["points"] == 5000
            assert analysis["fft"]["ok"] is True

            result = await session.call_tool(
                "scope_la_config", {"state": True, "pod1_threshold_v": 3.3}
            )
            assert not result.isError, result.content
            la = _json_payload(result)
            assert la["state"] is True
            assert la["pod1"]["threshold_v"] == 3.3

            result = await session.call_tool(
                "scope_digital_channel_config",
                {"channels": [3], "display": True, "label": "ACK"},
            )
            assert not result.isError, result.content
            digital = _json_payload(result)["channels"][0]
            assert digital["channel"] == "D3"
            assert digital["label"] == "ACK"

            result = await session.call_tool(
                "scope_digital_capture",
                {"source": "D0", "max_points": 2000, "preview_points": 20},
            )
            assert not result.isError, result.content
            dcap = _json_payload(result)["capture"]
            digital_id = dcap["capture_id"]
            assert dcap["kind"] == "digital"
            assert dcap["points"] == 2000
            assert dcap["xinc_source"] == "acq_srate"
            assert Path(dcap["files"]["bitmap_npy"]).exists()

            result = await session.call_tool(
                "scope_read_capture",
                {"capture_id": digital_id, "start": 0, "count": 10},
            )
            assert not result.isError, result.content
            dslice = _json_payload(result)
            assert dslice["kind"] == "digital"
            assert len(dslice["channels"]["D0"]) == 10

            result = await session.call_tool(
                "scope_digital_events",
                {"capture_id": digital_id, "channels": ["D0"], "max_runs": 1000},
            )
            assert not result.isError, result.content
            events = _json_payload(result)
            assert events["channels"][0]["channel"] == "D0"

            edges = events["channels"][0]["edges"][:2]
            result = await session.call_tool(
                "scope_compare_edges",
                {
                    "capture_id": digital_id,
                    "channel": "D0",
                    "reference": edges,
                    "tolerance_s": 1e-9,
                },
            )
            assert not result.isError, result.content
            assert _json_payload(result)["missing_count"] == 0

            result = await session.call_tool("scope_list_captures", {})
            assert not result.isError, result.content
            listing = _json_payload(result)
            assert listing["count"] == 3
            assert {item["capture_id"] for item in listing["captures"]} == {
                capture_id,
                digital_id,
                job_capture_id,
            }

            result = await session.call_tool("scope_export_capture", {"capture_id": capture_id})
            assert not result.isError, result.content
            assert Path(_json_payload(result)["csv"]).exists()

            result = await session.call_tool("scope_screenshot", {})
            assert not result.isError, result.content
            kinds = [block.type for block in result.content]
            assert "image" in kinds
            assert "text" in kinds

            result = await session.call_tool("scope_scpi", {"command": "*IDN?"})
            assert not result.isError, result.content
            assert "DS1104Z" in _json_payload(result)["response"]

            result = await session.call_tool("scope_error_queue", {})
            assert not result.isError, result.content
            assert _json_payload(result)["errors"] == []

            result = await session.call_tool("scope_self_test", {})
            assert not result.isError, result.content
            assert _json_payload(result)["passed"] is True


def test_mcp_end_to_end(tmp_path: Path):
    with MockScope(port=MOCK_PORT, points=300_000) as _mock:
        env = dict(os.environ)
        env.update(
            {
                "SCOPE_HOST": "127.0.0.1",
                "SCOPE_PORT": str(MOCK_PORT),
                "SCOPE_TRANSPORT": "socket",
                "SCOPE_CAPTURE_DIR": str(tmp_path / "captures"),
                "SCOPE_LOG_DIR": str(tmp_path / "logs"),
                "SCOPE_AUTO_CONNECT": "1",
            }
        )
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "ds1104z_mcp.server"],
            env=env,
            cwd=str(tmp_path),
        )
        log_path = tmp_path / "server.log"
        with log_path.open("w", encoding="utf-8") as errlog:
            asyncio.run(_exercise(params, errlog, tmp_path))
