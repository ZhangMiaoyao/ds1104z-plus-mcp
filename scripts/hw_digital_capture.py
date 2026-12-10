"""Hardware regression: full-depth RAW digital capture + storage."""

from __future__ import annotations

import json
import sys
import time

from ds1104z_mcp.config import Settings
from ds1104z_mcp.instrument import DS1104Z
from ds1104z_mcp.service import DigitalCaptureRequest, capture_digital
from ds1104z_mcp.storage import CaptureStore

HOST = sys.argv[1] if len(sys.argv) > 1 else "192.168.1.50"
POINTS = int(sys.argv[2]) if len(sys.argv) > 2 else 0

settings = Settings.from_env()
scope = DS1104Z.connect(HOST, transport="vxi11", timeout=15.0)
try:
    status = scope.la_status()
    print(
        "LA:", status["state"], status["size"], status["enabled_channels"],
        "POD1 threshold:", status["pod1"]["threshold_v"],
    )
    request = DigitalCaptureRequest(
        source="D0",
        max_points=POINTS or None,
        include_preview=True,
        preview_points=20,
        note="hardware digital regression",
    )
    store = CaptureStore(settings.capture_dir)
    started = time.time()
    result = capture_digital(scope, store, request, log=print)
    elapsed = time.time() - started
    capture = result["capture"]
    print(f"elapsed={elapsed:.2f}s points={capture['points']} "
          f"rate={capture['sample_rate_hz']:.3g} xinc_src={capture['xinc_source']}")
    for name, state in capture["channels"].items():
        print(
            f"{name}: high={state['duty_high'] * 100:.2f}% "
            f"edges={state['edges']} first_edge_t={state['first_edge_time_s']}"
        )
    print("capture_id:", capture["capture_id"])
    print("files:", json.dumps(capture["files"], ensure_ascii=False, indent=2))
finally:
    scope.close()
