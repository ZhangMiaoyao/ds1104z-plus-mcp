# DS1104Z-Plus Full-Memory MCP

**English | [中文](README.md)**

[![Release](https://img.shields.io/badge/release-v0.2.0-blue)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-82%20tools-6f42c1)](docs/setup.md)
[![Tests](https://img.shields.io/badge/tests-197%20passed-brightgreen)](tests)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey)](docs/setup.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

MCP server, Python driver and CLI for the **RIGOL DS1104Z-Plus** oscilloscope.
It lets an AI client or a script control the scope over LAN and read **every ADC
sample point** from deep memory in RAW mode, save the complete waveform, and run
time/frequency-domain analysis.

**Positioning:** trigger-event-window capture plus deep-memory full-sample
acquisition/analysis. This instrument cannot stream continuously: RAW reads
require STOP, the acquisition is stopped while data is transferred, and the
longest single uninterrupted window is about **2.4 s** (200 ms/div, 24 Mpts,
10 MSa/s). Longer spans require segmented waveform recording (frames with gaps)
or repeated triggers; they are not gap-free continuous recordings.

- Transports: **VXI-11 by default** (`TCPIP::<IP>::INSTR`, portmapper),
  optional raw TCP **5555**, experimental USBTMC.
- No NI-VISA, PyVISA, IVI or vendor driver is required for LAN operation.
- Memory: 24 Mpts single channel, 12 Mpts/channel dual, 6 Mpts/channel for 3–4.
- Storage: full voltage `.npy` (float32), raw ADC codes `.npy`, metadata JSON,
  optional CSV.
- Analysis: statistics, frequency, duty cycle, edges, rise/fall, overshoot,
  FFT, histogram.
- Instrument control: channels, timebase, trigger, acquisition, 37 measurements,
  statistics, MATH/FFT, display, cursors (manual/TRACK/AUTO/XY), MASK, REF,
  record/playback, serial decoding.
- 82 MCP tools and a standalone CLI (`ds1104z-cli`, 78 subcommands).
- Offline mock tests cover the main paths; 197 pytest tests pass.
- Public repository: <https://github.com/ZhangMiaoyao/ds1104z-plus-mcp>. The first
  public release is `v0.2.0`; see [docs/release.md](docs/release.md) for artifacts,
  validation scope and the source of the README example capture.

## Real capture example

[![Real three-channel RAW capture](docs/images/waveform-preview.png)](docs/images/waveform-preview.png)

One RAW acquisition set: CH1/CH2 are 1 kHz quadrature sine waves and CH3 is a
TTL sync signal; 3,000 points per channel, 500 kSa/s, 6 ms window. Every sample
is plotted, not the decimated screen trace.

## Self-contained HTML viewer

Analog traces use min/max envelopes; digital lanes use transition RLE while
preserving the full time axis; analog and digital views can share one time axis.
Open
[`docs/examples/demo_120k_viewer.html`](docs/examples/demo_120k_viewer.html)
directly; screenshots:
[mixed](docs/images/mixed-viewer.png),
[16 digital lanes](docs/images/digital-16lane.png),
[analog](docs/images/analog-viewer.png).

## Requirements

| Item | Requirement |
|---|---|
| OS | Windows 10/11 (primary; Linux/macOS not hardware-verified) |
| Python | 3.11 or 3.12 |
| Runtime deps | `mcp>=1.28,<2`, `numpy>=2.0`, `python-vxi11>=0.9` |
| Dev deps | `build>=1.2`, `pytest>=8.0`, `ruff>=0.8` |
| USB (optional) | `python-usbtmc>=0.8`, `libusb-package>=1.0`, Zadig WinUSB |
| VISA | **not required** |

> **Pin `mcp<2`.** mcp 2.x removed `mcp.server.fastmcp`; an unconstrained install
> fails with `ModuleNotFoundError: No module named 'mcp.server.fastmcp'`.

## Installation

```powershell
cd C:\path\to\20261207_DS1104Z_Plus_MCP
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

Verify:

```powershell
ds1104z-cli --help
python -c "from ds1104z_mcp.server import build_server; print('ok')"
```

For deployment, install the wheel:

```powershell
python -m pip install dist\ds1104z_mcp-0.2.0-py3-none-any.whl
```

The wheel contains only the `ds1104z_mcp` package and entry points; it does not
bundle manuals, vendor material, tests or capture data.

## Oscilloscope network setup

1. Power on the scope and connect an Ethernet cable.
2. `Utility → IO Setting → LAN Conf.`: use DHCP or a static IP in the same
   subnet as the PC; note the IP.
3. Verify connectivity: `ping <SCOPE_IP>`.
4. Transport:

| Transport | Port | Notes |
|---|---|---|
| VXI-11 (default) | portmapper 111 + dynamic port | Recommended; no NI-VISA needed |
| Raw Socket | TCP 5555 | Optional; may wedge after a timeout, client uses RST |
| USBTMC | USB | Experimental; see below |

5. Allow Python through the Windows firewall. VXI-11 uses a dynamic port; if it
   is blocked, temporarily allow the Python process or test with raw 5555.
6. Do not trust the LXI welcome page for identity: some firmware serves static
   placeholder values. Use `*IDN?`, `ds1104z-cli info`, or
   `Utility → System → System Info`.

## Quick start

```powershell
# Discover devices on the local subnet (probes 5555 and VXI-11 port 111)
ds1104z-cli discover --subnet 192.168.1.0/24

# Read identity/status
ds1104z-cli info   --host 192.168.1.50
ds1104z-cli status --host 192.168.1.50

# Capture every deep-memory point of CH1 (RAW + BYTE)
ds1104z-cli capture --host 192.168.1.50 --channels 1 --analyze

# Single trigger, capture CH1/CH2, write CSV
ds1104z-cli capture --host 192.168.1.50 --channels 1,2 --acquire --csv

# Screenshot
ds1104z-cli screenshot --host 192.168.1.50
```

## MCP registration

Claude Code (user scope; replace paths/IP):

```powershell
claude mcp add --scope user ds1104z-plus `
  -e "SCOPE_HOST=192.168.1.50" `
  -e "SCOPE_CAPTURE_DIR=C:\path\to\captures" `
  -e "SCOPE_LOG_DIR=C:\path\to\logs" `
  -- python -m ds1104z_mcp.server
```

Generic MCP client JSON:

```json
{
  "mcpServers": {
    "ds1104z-plus": {
      "command": "python",
      "args": ["-m", "ds1104z_mcp.server"],
      "env": {
        "SCOPE_HOST": "192.168.1.50",
        "SCOPE_TRANSPORT": "vxi11",
        "SCOPE_CAPTURE_DIR": "C:\\path\\to\\captures",
        "SCOPE_LOG_DIR": "C:\\path\\to\\logs"
      }
    }
  }
}
```

Restart the client after changing MCP configuration. In a new session, call
`scope_help` first: it returns positioning, transports, key limits, workflows,
tool groups and documentation links.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `SCOPE_HOST` | none | Auto-connect to this scope IP at startup |
| `SCOPE_PORT` | `5555` | Raw Socket port (ignored for VXI-11/USB) |
| `SCOPE_TRANSPORT` | `vxi11` | `vxi11`, `socket`, or `usbtmc` (experimental) |
| `SCOPE_TIMEOUT` | `10` | Text SCPI timeout in seconds |
| `SCOPE_CAPTURE_DIR` | `<project>/captures` | Waveform/screenshot/setup output root |
| `SCOPE_LOG_DIR` | `<project>/logs` | Rotating log directory |
| `SCOPE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` |
| `SCOPE_AUTO_CONNECT` | `1` | Auto-connect when `SCOPE_HOST` is set |

## MCP tool coverage

| Area | Tools |
|---|---|
| Connection/system | `scope_discover`, `scope_connect`, `scope_disconnect`, `scope_help`, `scope_device_info`, `scope_status`, `scope_system_status`, `scope_self_test`, `scope_error_queue`, `scope_save_setup`, `scope_restore_setup`, `scope_scpi` |
| Run/acquisition | `scope_run`, `scope_stop`, `scope_single`, `scope_force_trigger`, `scope_autoscale`, `scope_wait_trigger`, `scope_acquisition_config`, `scope_timebase_config` |
| Analog channels | `scope_channel_config` |
| Trigger | `scope_trigger_config`, `scope_trigger_edge`, `scope_trigger_pulse`, `scope_trigger_slope`, `scope_trigger_video`, `scope_trigger_info`, `scope_trigger_params`, `scope_trigger_params_status` |
| Measurements | `scope_measurement_items`, `scope_measure`, `scope_measure_statistics`, `scope_measurement_config/status`, `scope_frequency_counter` |
| MATH/display/cursors | `scope_math_config`, `scope_fft_config`, `scope_math_status`, `scope_math_option_*`, `scope_display_config`, `scope_cursor_manual/status/track/auto/xy` |
| MASK/REF | `scope_mask_*`, `scope_reference_*` |
| Record/playback | `scope_record_*`, `scope_playback_*`, `scope_read_recorded_frame` |
| Long capture | `scope_long_capture_start/download`, `scope_job_status/list/cancel` |
| LA/digital | `scope_la_*`, `scope_digital_channel_config`, `scope_digital_capture` |
| Decoder/event table | `scope_decoder_*`, `scope_event_table_*` |
| Software decode | `scope_software_decode`: UART/I2C/SPI from RAW samples (no hardware option needed); `start/stop` window, per-signal `thresholds`, SPI `spi_roles` |
| Data/analysis | `scope_capture`, `scope_list/get/read/analyze/export_capture`, `scope_export_html`, `scope_digital_events`, `scope_compare_edges` |
| Screenshot | `scope_screenshot` (PNG/BMP/JPEG/TIFF) |

## Data layout

```
captures/
  index.json
  YYYYMMDD_HHMMSS_mmm_CH1/
    voltage.npy       float32 volts, one value per sample
    codes.npy         raw ADC codes, when available
    meta.json         preamble, scaling, stats, file paths
    waveform.csv      optional, generated on demand
    analysis.json     optional
  YYYYMMDD_HHMMSS_mmm_D0/
    bitmap.npy        one byte per sample; bit7..0 = group high..low
    digital.csv       optional
    meta.json
  YYYYMMDD_HHMMSS_mmm_D0REC/
    frames.npy        frame stack (frames x points)
    meta.json         frame count, interval, progress, timing
```

`scope_list_captures` lists captures; `scope_read_capture` returns a bounded
slice (max 10,000 points per request); full data stays in `.npy`/CSV.

## CLI

`ds1104z-cli` mirrors the instrument feature set. It connects per invocation, so
no `disconnect` command is needed. Highlights:

```powershell
ds1104z-cli la-status --host <IP>
ds1104z-cli digital-capture --host <IP> --sources D0,D8 --max-points 10000
ds1104z-cli digital-events --captures <D0_ID>,<D8_ID>
ds1104z-cli measurement-config --host <IP> --statistics-reset
ds1104z-cli export-html --captures <CH1_ID>,<D0_ID> --out mixed.html
ds1104z-cli long-capture-download --host <IP> --source D0 --resume-capture <ID>
```

MCP-only commands such as `scope_help`, `scope_disconnect` and the background
`scope_job_*` family have no direct CLI equivalent; CLI-only `serve`,
`usb-link/status/recover/bench` are process/transport maintenance commands.

## Tests

```powershell
python -m pytest -q
python -m ruff check src tests
```

197 tests cover mock instrument paths, storage, waveform reading, analysis,
viewers, discovery, session reconnect, background jobs and MCP end-to-end calls.
The real-instrument checklist is in `docs/hardware-checklist.md`.

## USB (experimental)

1. Use a **data** USB cable to the rear `USB Device` port.
2. Scope: `Utility → IO Setting → USB Device = Computer`.
3. Install [Zadig](https://zadig.akeo.ie/), enable
   `Options → List All Devices`, select `DS1000Z Series`
   (VID `1AB1`, PID `04CE`), choose **WinUSB**, and click `Replace Driver`.
4. Verify:

```powershell
ds1104z-cli usb-status
ds1104z-cli info --transport usbtmc --host usb
```

Both cables connected: USB TMC takes precedence and LAN SCPI is disabled.
To return to LAN, physically unplug USB first; the `usb-link` PnP switch is
experimental and must not be used to recover a wedged link.
Switch with:

```powershell
ds1104z-cli usb-link --mode lan
ds1104z-cli usb-link --mode usb
```

**Do not use `usb-recover` (PnP Disable→Enable)** on firmware 00.04.05.SP2:
a real test on 2026-12-09 left the device phantom and froze the front panel;
only a power cycle recovered it. If USB wedges, unplug/replug the cable.

USB limitations: both analog and digital RAW are limited to **489 BYTE points
per transfer** (one 512-byte USBTMC packet: 12-byte header + 10-byte `#9`
block header + payload ≤ 511 bytes; 489 verified, 490 times out; WORD max 244).
A 24 M-point capture needs about 49k transfers; measured on 2026-12-09 at
5477 s (~1 h 32 min). With BEEPer enabled, each 489-point block can trigger
a scope prompt/beep, so keep it off for long USB captures. Screenshots
(`:DISP:DATA?`) and the error queue (`:SYST:ERR?`) never answer over USBTMC on
this firmware and are rejected by the tools; use LAN for those. Changing memory
depth only takes effect while the acquisition is running. Use LAN for
production and do not enable USB on a remote machine that cannot be physically
accessed.

## Known limitations

- No continuous gap-free streaming; RAW requires STOP and the maximum single
  window is about 2.4 s at 10 MSa/s.
- Segmented recording has gaps between frames; no per-frame hardware timestamp.
- 5555 raw Socket can wedge after a query timeout; VXI-11 is the default.
- Some advanced trigger/decoder options depend on installed options and real
  signals; DURATION parameter queries time out on this firmware.
- LA is auxiliary: 16 channels, 24 Mpts (8ch) / 12 Mpts (16ch); long logic
  capture should use a standalone logic analyzer.
- Trigger Out/Aux Out has no SCPI control; configure it from the front panel.
- Calibration, firmware upgrade, option installation and USB storage are not
  exposed by design.

## Troubleshooting

| Symptom | Fix |
|---|---|
| VXI-11 connect fails | Check IP/ping, portmapper 111 and firewall; try `--transport socket` on 5555 |
| 5555 refuses/hangs after timeout | Use VXI-11; client sends RST on timeout; reconnect instead of rebooting the scope |
| `mcp.server.fastmcp` missing | mcp 2.x installed; run `pip install "mcp>=1.28,<2"` |
| USB Code 43/unknown device | Replace cable, bind WinUSB with Zadig, set USB Device=Computer |
| USB transaction wedged | Physically replug USB; do **not** use `usb-recover` (PnP Disable→Enable can freeze the scope) |
| Wrong LXI page identity | Placeholder page; use `*IDN?`/`info` |
| Memory depth ignored | On 00.04.05.SP2 depth only applies while running: `:RUN`, set depth, then `:STOP`; turn LA off first if needed |
| Slow timebase RAW returns 0 points | 100/200 ms/div analog slow scan is not a deep-memory record |

## Documentation

- Chinese detailed setup: [`docs/setup.md`](docs/setup.md)
- Documentation index: [`docs/README.md`](docs/README.md)
- Requirements: [`docs/requirements.md`](docs/requirements.md)
- Architecture: [`docs/architecture.md`](docs/architecture.md)
- SCPI coverage: [`docs/scpi-coverage.md`](docs/scpi-coverage.md)
- Hardware checklist: [`docs/hardware-checklist.md`](docs/hardware-checklist.md)
- Contracts: [`docs/notes/contracts/README.md`](docs/notes/contracts/README.md)

## License

This project is released under the **MIT License**; see [`LICENSE`](LICENSE).

`docs/vendor/` and `docs/research/` are local reference material (RIGOL manuals
and third-party notes) and are not part of the project or its distribution.
