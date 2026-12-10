"""Command-line interface for the DS1104Z-Plus driver.

Examples::

    ds1104z-cli discover
    ds1104z-cli status --host 192.168.1.50
    ds1104z-cli capture --host 192.168.1.50 --channels 1,2 --analyze
    ds1104z-cli captures list
    ds1104z-cli captures read --capture 20261207_..._CH1 --start 0 --count 50
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from .analysis import DEFAULT_OPERATIONS, analyze_waveform
from .commands import (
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
from .config import Settings
from .discovery import discover
from .instrument import DS1104Z, MEASUREMENT_ITEMS
from .service import (
    CaptureRequest,
    DigitalCaptureRequest,
    LongCaptureRequest,
    capture_digital,
    download_long_capture,
    start_long_capture,
)
from .storage import CaptureStore
from .waveform import DigitalWaveform


def _print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _add_connection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", help="示波器 IP（也可用 SCOPE_HOST 环境变量）")
    parser.add_argument("--port", type=int, help="原始 Socket 端口（默认 5555）")
    parser.add_argument("--timeout", type=float, help="SCPI 超时秒数")
    parser.add_argument(
        "--transport",
        choices=["vxi11", "socket", "usbtmc"],
        help="传输方式；默认 vxi11（也可用 SCOPE_TRANSPORT）",
    )


def _open_scope(args: argparse.Namespace, settings: Settings) -> DS1104Z:
    transport = (args.transport or settings.transport).lower()
    host = args.host or settings.host
    if transport in ("usbtmc", "usb"):
        host = host or "usb"
    elif not host:
        raise SystemExit("需要 --host 或 SCOPE_HOST 环境变量")
    return DS1104Z.connect(
        host,
        port=args.port or settings.port,
        timeout=args.timeout or settings.timeout,
        transport=transport,
    )


def _parse_channels(text: str) -> list[int]:
    values: list[int] = []
    for token in text.replace(" ", "").split(","):
        if token:
            values.append(int(token))
    return values


def _parse_sources(text: str) -> list[int | str]:
    values: list[int | str] = []
    for token in text.replace(" ", "").split(","):
        if token:
            values.append(int(token) if token.isdigit() else token)
    return values


def _source_value(value: str):
    return int(value) if value.isdigit() else value


def _parse_json_dict(text: str | None) -> dict | None:
    if not text:
        return None
    value = json.loads(text)
    if not isinstance(value, dict):
        raise SystemExit("--params 必须是 JSON 对象")
    return value


def _source_arg(value: str | None) -> int | str | None:
    if value is None:
        return None
    return int(value) if str(value).isdigit() else value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Rigol DS1104Z-Plus LAN SCPI 命令行工具"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("discover", help="扫描局域网查找示波器")
    p.add_argument("--subnet", help="CIDR 或前缀，例如 192.168.1.0/24")
    p.add_argument("--timeout", type=float, default=0.25)
    p.add_argument("--port", type=int, default=5555)
    p.add_argument("--probe-vxi11", action=argparse.BooleanOptionalAction,
                   default=True, help="同时探测 VXI-11 portmapper(111)")

    p = sub.add_parser("info", help="设备标识与系统状态")
    _add_connection(p)

    p = sub.add_parser("status", help="时基/采集/通道/显示状态")
    _add_connection(p)

    for name, help_text in (
        ("run", "开始连续采集"),
        ("stop", "停止采集"),
        ("single", "启动单次触发"),
        ("force", "强制触发"),
        ("autoscale", "自动量程"),
    ):
        p = sub.add_parser(name, help=help_text)
        _add_connection(p)

    p = sub.add_parser("wait-trigger", help="等待单次触发完成")
    _add_connection(p)
    p.add_argument("--wait-timeout", type=float, default=10.0)

    p = sub.add_parser("channel", help="设置并回读通道")
    _add_connection(p)
    p.add_argument("--channel", type=int, required=True)
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--scale", type=float, help="V/div")
    p.add_argument("--range", type=float, help="V")
    p.add_argument("--offset", type=float, help="V")
    p.add_argument("--coupling", choices=["AC", "DC", "GND"])
    p.add_argument("--probe", type=float)
    p.add_argument("--bw-limit", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--invert", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--units", choices=["VOLT", "WATT", "AMP", "UNKNOWN"])
    p.add_argument("--vernier", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--tcal", type=float, help="通道延迟校准秒，-1e-7..1e-7")

    p = sub.add_parser("timebase", help="设置并回读时基")
    _add_connection(p)
    p.add_argument("--mode", choices=["MAIN", "YT", "XY", "ROLL"])
    p.add_argument("--scale", type=float, help="s/div")
    p.add_argument("--offset", type=float, help="s")
    p.add_argument("--delay", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--delay-scale", type=float)
    p.add_argument("--delay-offset", type=float)

    p = sub.add_parser("trigger", help="触发全局设置")
    _add_connection(p)
    p.add_argument("--mode")
    p.add_argument("--sweep", choices=["AUTO", "NORM", "SING"])
    p.add_argument("--coupling", choices=["AC", "DC", "LFREJECT", "HFREJECT"])
    p.add_argument("--holdoff", type=float, help="s")
    p.add_argument("--noise-reject", action=argparse.BooleanOptionalAction, default=None)

    p = sub.add_parser("trigger-edge", help="边沿触发")
    _add_connection(p)
    p.add_argument("--source", help="1..4、D0..D15 或 AC")
    p.add_argument("--level", type=float, help="V")
    p.add_argument("--slope", choices=["POS", "NEG", "RFAL"])

    p = sub.add_parser("trigger-pulse", help="脉宽触发")
    _add_connection(p)
    p.add_argument("--source", type=int, choices=[1, 2, 3, 4])
    p.add_argument("--when", choices=["PGR", "PLES", "NGR", "NLES", "PGL", "NGL"])
    p.add_argument("--width", type=float)
    p.add_argument("--upper-width", type=float)
    p.add_argument("--lower-width", type=float)
    p.add_argument("--level", type=float)

    p = sub.add_parser("trigger-slope", help="斜率触发")
    _add_connection(p)
    p.add_argument("--source", type=int, choices=[1, 2, 3, 4])
    p.add_argument("--when", choices=["PGR", "PLES", "NGR", "NLES", "PGL", "NGL"])
    p.add_argument("--time", type=float)
    p.add_argument("--upper-time", type=float)
    p.add_argument("--lower-time", type=float)
    p.add_argument("--window", choices=["TA", "TB", "TAB"])
    p.add_argument("--level-a", type=float)
    p.add_argument("--level-b", type=float)

    p = sub.add_parser("trigger-video", help="视频触发")
    _add_connection(p)
    p.add_argument("--source", type=int, choices=[1, 2, 3, 4])
    p.add_argument("--polarity", choices=["POS", "NEG"])
    p.add_argument("--sync", choices=["ODDF", "EVEN", "LINE", "ALLINES"])
    p.add_argument("--line", type=int)
    p.add_argument("--standard", choices=["PALSECAM", "NTSC", "480P", "576P"])
    p.add_argument("--level", type=float)

    p = sub.add_parser("trigger-info", help="回读全部触发参数")
    _add_connection(p)

    p = sub.add_parser("acquisition", help="采集类型/平均/存储深度")
    _add_connection(p)
    p.add_argument("--type", choices=["NORMAL", "AVERAGE", "PEAK", "HIGH_RESOLUTION"])
    p.add_argument("--averages", type=int)
    p.add_argument("--memory-depth", help="AUTO 或点数")

    p = sub.add_parser("measure", help="自动测量")
    _add_connection(p)
    p.add_argument("--channel", type=_source_value, default=1)
    p.add_argument("--channel-b", type=int)
    p.add_argument("--items", default="VPP,VMAX,VMIN,VAVG,VRMS,FREQ,PER")

    p = sub.add_parser("measure-stats", help="测量统计")
    _add_connection(p)
    p.add_argument("--channel", type=_source_value, default=1)
    p.add_argument("--items", default="VPP,FREQ")
    p.add_argument("--stat", default="MAX", choices=["MAX", "MIN", "CURR", "AVER", "DEV"])

    p = sub.add_parser("measurement-items", help="列出 37 个测量项")
    _add_connection(p)

    p = sub.add_parser("measurement-status", help="回读测量配置")
    _add_connection(p)

    p = sub.add_parser("measurement-config", help="配置测量源/统计/双源/清除")
    _add_connection(p)
    p.add_argument("--source", type=_source_value, help="1..4/D0..D15/MATH")
    p.add_argument("--all-display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--all-sources", help="逗号分隔，如 1,2,D0")
    p.add_argument("--statistics-display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--statistics-mode", choices=["DIFF", "EXTR"])
    p.add_argument("--threshold-upper", type=int)
    p.add_argument("--threshold-middle", type=int)
    p.add_argument("--threshold-lower", type=int)
    p.add_argument("--delay-source-a", type=int)
    p.add_argument("--delay-source-b", type=int)
    p.add_argument("--phase-source-a", type=int)
    p.add_argument("--phase-source-b", type=int)
    p.add_argument("--counter-source", type=_source_value, help="1..4/D0..D15/OFF")
    p.add_argument("--clear-items", choices=["ITEM1", "ITEM2", "ITEM3", "ITEM4", "ITEM5", "ALL"])
    p.add_argument("--recover-items", choices=["ITEM1", "ITEM2", "ITEM3", "ITEM4", "ITEM5", "ALL"])
    p.add_argument("--statistics-reset", action="store_true")

    p = sub.add_parser("frequency-counter", help="频率计")
    _add_connection(p)
    p.add_argument("--source", type=_source_value, help="1..4 或 OFF")

    p = sub.add_parser("math", help="MATH 运算")
    _add_connection(p)
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--operator")
    p.add_argument("--source1", type=int)
    p.add_argument("--source2", type=int)
    p.add_argument("--scale", type=float)
    p.add_argument("--offset", type=float)
    p.add_argument("--invert", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--filter-type")
    p.add_argument("--filter-w1", type=float)
    p.add_argument("--filter-w2", type=float)

    p = sub.add_parser("fft", help="MATH FFT")
    _add_connection(p)
    p.add_argument("--source", type=int)
    p.add_argument("--window", choices=["RECT", "BLACKMAN", "HANN", "HAMMING", "FLATTOP", "TRIANGLE"])
    p.add_argument("--split", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--unit", choices=["VRMS", "DB"])
    p.add_argument("--hscale", type=float)
    p.add_argument("--hcenter", type=float)
    p.add_argument("--mode", choices=["TRACE", "MEMORY"])

    p = sub.add_parser("math-status", help="回读 MATH/FFT")
    _add_connection(p)

    p = sub.add_parser("display", help="显示设置")
    _add_connection(p)
    p.add_argument("--type", choices=["VECTORS", "DOTS"])
    p.add_argument("--grid", choices=["FULL", "HALF", "NONE"])
    p.add_argument("--persistence", choices=["MIN", "0.1", "0.2", "0.5", "1", "5", "10", "INFINITE"])
    p.add_argument("--wave-brightness", type=int)
    p.add_argument("--grid-brightness", type=int)
    p.add_argument("--clear", action="store_true")

    p = sub.add_parser("cursor", help="手动光标")
    _add_connection(p)
    p.add_argument("--mode", choices=["OFF", "MANUAL", "TRACK", "AUTO", "XY"])
    p.add_argument("--type", choices=["X", "Y"])
    p.add_argument("--source", type=int)
    p.add_argument("--x-unit", choices=["S", "HZ", "DEGREE", "PERCENT"])
    p.add_argument("--y-unit", choices=["SOURCE", "PERCENT"])
    p.add_argument("--ax", type=int)
    p.add_argument("--bx", type=int)
    p.add_argument("--ay", type=int)
    p.add_argument("--by", type=int)

    p = sub.add_parser("cursor-status", help="回读光标")
    _add_connection(p)

    p = sub.add_parser("capture", help="采集波形并保存每个采样点")
    _add_connection(p)
    p.add_argument("--channels", default="1", help="例如 1,2")
    p.add_argument("--mode", default="RAW", choices=["RAW", "NORMAL", "MAX"])
    p.add_argument("--format", dest="data_format", default="BYTE", choices=["BYTE", "WORD", "ASCII"])
    p.add_argument("--start", type=int)
    p.add_argument("--stop", type=int)
    p.add_argument("--max-points", type=int)
    p.add_argument("--chunk-points", type=int)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--acquire", action="store_true")
    p.add_argument("--wait-timeout", type=float, default=10.0)
    p.add_argument("--csv", action="store_true")
    p.add_argument("--analyze", action="store_true")
    p.add_argument("--ops", default=",".join(DEFAULT_OPERATIONS))
    p.add_argument("--preview", action="store_true")
    p.add_argument("--note")
    p.add_argument("--out", help="captures 根目录")

    p = sub.add_parser("captures", help="管理已保存的采集")
    caps = p.add_subparsers(dest="captures_command", required=True)
    c = caps.add_parser("list")
    c.add_argument("--limit", type=int, default=50)
    c.add_argument("--group-id")
    c.add_argument("--root")
    c = caps.add_parser("get")
    c.add_argument("--capture", required=True)
    c.add_argument("--root")
    c = caps.add_parser("read")
    c.add_argument("--capture", required=True)
    c.add_argument("--start", type=int, default=0)
    c.add_argument("--count", type=int, default=100)
    c.add_argument("--no-codes", action="store_true")
    c.add_argument("--root")
    c = caps.add_parser("analyze")
    c.add_argument("--capture", required=True)
    c.add_argument("--ops", default=",".join(DEFAULT_OPERATIONS))
    c.add_argument("--fft-points", type=int, default=262_144)
    c.add_argument("--max-peaks", type=int, default=5)
    c.add_argument("--root")
    c = caps.add_parser("export")
    c.add_argument("--capture", required=True)
    c.add_argument("--root")

    p = sub.add_parser("screenshot", help="截屏")
    _add_connection(p)
    p.add_argument("--out")
    p.add_argument("--format", dest="image_format", default="PNG", choices=["PNG", "BMP24", "BMP8", "JPEG", "TIFF"])
    p.add_argument("--no-color", action="store_true")
    p.add_argument("--invert", action="store_true")

    p = sub.add_parser("system-status", help="IEEE-488 状态和系统信息")
    _add_connection(p)

    p = sub.add_parser("self-test", help="*TST? 自检")
    _add_connection(p)

    p = sub.add_parser("errors", help="读取并清空错误队列")
    _add_connection(p)
    p.add_argument("--max-errors", type=int, default=20)

    p = sub.add_parser("scpi", help="发送任意文本 SCPI")
    _add_connection(p)
    p.add_argument("scpi_command", metavar="COMMAND")
    p.add_argument("--cmd-timeout", type=float, default=5.0)

    p = sub.add_parser("save-setup", help="保存当前设置")
    _add_connection(p)
    p.add_argument("--out")

    p = sub.add_parser("restore-setup", help="恢复设置")
    _add_connection(p)
    p.add_argument("path")

    # -- logic analyzer / digital channels ---------------------------------

    p = sub.add_parser("la-status", help="读取逻辑分析仪状态")
    _add_connection(p)

    p = sub.add_parser("la-config", help="配置逻辑分析仪")
    _add_connection(p)
    p.add_argument("--state", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--size", help="SMALL/LARGE")
    p.add_argument("--autosort", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--active", help="D0..D15/GROUP1..4/NONE")
    p.add_argument("--pod1-threshold", type=float)
    p.add_argument("--pod2-threshold", type=float)
    p.add_argument("--tcal", type=float, help="ns? 直接传秒，例如 2e-8")

    p = sub.add_parser("digital-channel", help="配置数字通道显示/标签/位置")
    _add_connection(p)
    p.add_argument("--channels", required=True, help="逗号分隔 0..15，例如 0,1,3")
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--label")
    p.add_argument("--position", type=int)

    p = sub.add_parser("digital-capture", help="RAW 采集数字通道位图并保存")
    _add_connection(p)
    p.add_argument("--source", default="D0")
    p.add_argument("--sources", help="逗号分隔，如 D0,D8；一次读两组 16 路")
    p.add_argument("--start", type=int)
    p.add_argument("--stop", type=int)
    p.add_argument("--max-points", type=int)
    p.add_argument("--acquire", action="store_true")
    p.add_argument("--save-csv", action="store_true")
    p.add_argument("--note")
    p.add_argument("--out", help="采集输出根目录")

    p = sub.add_parser("usb-bench", help="USB 数字 RAW 分块大小基准（实验）")
    _add_connection(p)
    p.add_argument("--source", default="D0")
    p.add_argument("--sizes", default="480,488,489,490,1024,12000",
                   help="逗号分隔的分块点数，按升序测试")
    p.add_argument("--read-mode", choices=["custom", "library"], default="custom",
                   help="custom=自定义多包读取；library=python-usbtmc read_raw")
    p.add_argument("--stop-after-error", action=argparse.BooleanOptionalAction,
                   default=True, help="首次失败后停止（失败可能卡死 USB）")

    # -- mask / reference --------------------------------------------------

    p = sub.add_parser("mask-status", help="读取 MASK 通过/失败状态")
    _add_connection(p)

    p = sub.add_parser("mask-config", help="配置 MASK")
    _add_connection(p)
    p.add_argument("--enable", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--source")
    p.add_argument("--operate", choices=["RUN", "STOP"])
    p.add_argument("--message-display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--stop-on-fail", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--fail-beep", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--x", type=float, dest="x_div")
    p.add_argument("--y", type=float, dest="y_div")
    p.add_argument("--create", action="store_true")
    p.add_argument("--reset", action="store_true")

    p = sub.add_parser("ref-status", help="读取参考波形状态")
    _add_connection(p)
    p.add_argument("--reference", type=int)

    p = sub.add_parser("ref-config", help="配置参考波形")
    _add_connection(p)
    p.add_argument("--reference", type=int, default=1)
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--enable", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--source")
    p.add_argument("--vscale", type=float)
    p.add_argument("--voffset", type=float)
    p.add_argument("--color")
    p.add_argument("--save", action="store_true")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--current", action="store_true")

    # -- advanced cursors --------------------------------------------------

    p = sub.add_parser("cursor-track", help="配置 TRACK 光标")
    _add_connection(p)
    p.add_argument("--source1")
    p.add_argument("--source2")
    p.add_argument("--ax", type=int)
    p.add_argument("--bx", type=int)

    p = sub.add_parser("cursor-auto", help="配置 AUTO 光标")
    _add_connection(p)
    p.add_argument("--item")

    p = sub.add_parser("cursor-xy", help="配置 XY 光标")
    _add_connection(p)
    p.add_argument("--ax", type=int)
    p.add_argument("--bx", type=int)
    p.add_argument("--ay", type=int)
    p.add_argument("--by", type=int)

    p = sub.add_parser("cursor-advanced-status", help="读取 TRACK/AUTO/XY 光标状态")
    _add_connection(p)

    # -- advanced trigger parameters --------------------------------------

    p = sub.add_parser("trigger-params", help="设置高级触发参数（JSON）")
    _add_connection(p)
    p.add_argument("--mode", required=True)
    p.add_argument("--params", required=True, help='JSON，例如 \'{"source":"CH1","when":"GREATER"}\'')

    p = sub.add_parser("trigger-params-status", help="读取高级触发参数")
    _add_connection(p)
    p.add_argument("--mode", required=True)

    # -- waveform record / playback ---------------------------------------

    p = sub.add_parser("record-status", help="读取录制/回放状态")
    _add_connection(p)

    p = sub.add_parser("record-config", help="配置波形录制")
    _add_connection(p)
    p.add_argument("--frames", type=int)
    p.add_argument("--interval", type=float, help="秒")
    p.add_argument("--prompt", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--enable", action=argparse.BooleanOptionalAction, default=None)

    p = sub.add_parser("record-control", help="开始/停止录制")
    _add_connection(p)
    p.add_argument("--action", choices=["RUN", "STOP"], required=True)

    p = sub.add_parser("playback-config", help="配置回放")
    _add_connection(p)
    p.add_argument("--start-frame", type=int)
    p.add_argument("--end-frame", type=int)
    p.add_argument("--interval", type=float)
    p.add_argument("--mode")
    p.add_argument("--direction")

    p = sub.add_parser("playback-control", help="控制回放")
    _add_connection(p)
    p.add_argument("--action", choices=["PLAY", "PAUSE", "STOP"], required=True)

    p = sub.add_parser("playback-frame", help="跳到指定录制帧")
    _add_connection(p)
    p.add_argument("--frame", type=int, required=True)

    p = sub.add_parser("read-recorded-frame", help="读取并保存一个录制帧")
    _add_connection(p)
    p.add_argument("--source", default="CH1")
    p.add_argument("--frame", type=int, default=1)
    p.add_argument("--max-points", type=int)
    p.add_argument("--save-csv", action="store_true")
    p.add_argument("--note")
    p.add_argument("--out", help="采集输出根目录")

    p = sub.add_parser("long-capture-start", help="启动分段长采集")
    _add_connection(p)
    p.add_argument("--source", default="D0")
    p.add_argument("--frames", type=int)
    p.add_argument("--interval", type=float, default=0.01)
    p.add_argument("--depth")
    p.add_argument("--timebase", type=float)
    p.add_argument("--prompt", action="store_true")
    p.add_argument("--note")

    p = sub.add_parser("long-capture-download", help="批量下载录制帧")
    _add_connection(p)
    p.add_argument("--source", default="D0")
    p.add_argument("--start-frame", type=int, default=1)
    p.add_argument("--end-frame", type=int)
    p.add_argument("--max-points", type=int)
    p.add_argument("--record-elapsed", type=float,
                   help="录制总耗时（秒），用于帧周期/死区元数据；跨进程下载时填入")
    p.add_argument("--resume-capture", metavar="CAPTURE_ID",
                   help="续传一个中断的帧栈（读取 meta.progress.next_frame）")
    p.add_argument("--note")
    p.add_argument("--out", help="采集输出根目录")

    # -- decoder / event table --------------------------------------------

    p = sub.add_parser("decoder-status", help="读取解码器状态")
    _add_connection(p)
    p.add_argument("--decoder", type=int, default=1)

    p = sub.add_parser(
        "decoder-config",
        help="配置串行解码（PAR/SPI 硬件解码未验证）",
    )
    _add_connection(p)
    p.add_argument("--decoder", type=int, default=1)
    p.add_argument("--mode")
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--format")
    p.add_argument("--position", type=int)
    p.add_argument("--threshold-auto", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--params", help="JSON 协议参数")

    p = sub.add_parser("event-table-status", help="读取解码事件表状态")
    _add_connection(p)
    p.add_argument("--decoder", type=int, default=1)

    p = sub.add_parser("event-table-config", help="配置解码事件表")
    _add_connection(p)
    p.add_argument("--decoder", type=int, default=1)
    p.add_argument("--display", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--format")
    p.add_argument("--view")
    p.add_argument("--column")
    p.add_argument("--row", type=int)
    p.add_argument("--sort")

    p = sub.add_parser("event-table-data", help="读取解码事件表数据")
    _add_connection(p)
    p.add_argument("--decoder", type=int, default=1)

    # -- MATH option -------------------------------------------------------

    p = sub.add_parser("math-option-status", help="读取 MATH 运算选项")
    _add_connection(p)

    p = sub.add_parser("math-option-config", help="配置 MATH 运算选项")
    _add_connection(p)
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--invert", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--sensitivity", type=float)
    p.add_argument("--distance", type=int)
    p.add_argument("--auto-scale", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--threshold1", type=float)
    p.add_argument("--threshold2", type=float)
    p.add_argument("--fx-source1")
    p.add_argument("--fx-source2")
    p.add_argument("--fx-operator")

    p = sub.add_parser("export-html", help="把模拟或数字采集导出为交互式 HTML")
    p.add_argument("--captures", required=True, help="逗号分隔的 capture_id（同类型）")
    p.add_argument("--out")
    p.add_argument("--title", default="DS1104Z-Plus waveform")
    p.add_argument("--max-points", type=int, default=50_000)
    p.add_argument("--max-transitions", type=int, default=100_000,
                   help="数字导出时每个通道允许的最大跳变数")
    p.add_argument("--root")

    p = sub.add_parser(
        "software-decode",
        help="用 RAW 采样点软件解码 UART/I2C/SPI（不依赖示波器选件）",
    )
    p.add_argument("--protocol", required=True, choices=["uart", "i2c", "spi"])
    p.add_argument(
        "--captures",
        required=True,
        help="逗号分隔 capture_id；UART:TX，I2C:SCL,SDA，SPI:SCLK,MOSI[,MISO[,CS]]",
    )
    p.add_argument("--baud", type=float, default=115200)
    p.add_argument("--data-bits", type=int, default=8)
    p.add_argument("--parity", default="NONE")
    p.add_argument("--stop-bits", type=float, default=1.0)
    p.add_argument("--polarity", default="NORMAL")
    p.add_argument("--address-bits", type=int, default=7)
    p.add_argument("--cpol", type=int, default=0)
    p.add_argument("--cpha", type=int, default=0)
    p.add_argument("--bit-order", default="MSB")
    p.add_argument("--word-bits", type=int, default=8)
    p.add_argument("--cs-active-low", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--threshold", type=float)
    p.add_argument("--max-events", type=int, default=100_000)
    p.add_argument(
        "--spi-roles",
        help="逗号分隔的 SPI 角色（SCLK,MOSI[,MISO][,CS]），与 --captures 一一对应",
    )
    p.add_argument(
        "--thresholds",
        help="逗号分隔的每信号阈值，与 --captures 一一对应；省略则自动",
    )
    p.add_argument("--start", type=int, help="解码起始采样点（0 基）")
    p.add_argument("--stop", type=int, help="解码结束采样点（不含）")
    p.add_argument("--root")

    p = sub.add_parser("digital-events", help="数字采集的 runs/edges/bus 事件流")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--capture")
    source.add_argument("--captures", help="逗号分隔两个 capture_id，如 D0,D8")
    p.add_argument("--channels", help="逗号分隔 D0..D15 或 0..15")
    p.add_argument("--max-runs", type=int, default=20_000)
    p.add_argument("--no-bus", action="store_true")
    p.add_argument("--root")

    p = sub.add_parser("compare-edges", help="参考边沿 vs 数字采集边沿")
    p.add_argument("--capture", required=True)
    p.add_argument("--channel", default="D0")
    p.add_argument("--reference", required=True, help="JSON 文件路径或 JSON 字符串")
    p.add_argument("--tolerance", type=float, default=50e-9)
    p.add_argument("--root")

    p = sub.add_parser("usb-link", help="启用/禁用示波器 USB 设备以切换 USB/LAN")
    p.add_argument("--mode", choices=["usb", "lan"], required=True)
    p.add_argument("--instance-id", default=None)

    p = sub.add_parser("usb-status", help="读取示波器 USB 设备状态")

    p = sub.add_parser(
        "usb-recover",
        help="重启 USB 设备（Disable→Enable；危险：可能死机，优先拔插线）",
    )
    p.add_argument("--instance-id", default=None)
    p.add_argument("--wait", type=float, default=1.0, help="禁用与启用之间的等待秒数")

    p = sub.add_parser("serve", help="以 stdio 启动 MCP 服务")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--transport", choices=["vxi11", "socket", "usbtmc"])
    p.add_argument("--capture-dir")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()

    if args.command == "discover":
        _print(
            discover(
                subnet=args.subnet,
                timeout=args.timeout,
                port=args.port,
                probe_vxi11=args.probe_vxi11,
            )
        )
        return 0

    if args.command == "serve":
        from .server import build_server

        if any(
            value is not None
            for value in (args.host, args.port, args.transport, args.capture_dir)
        ):
            settings = Settings(
                host=args.host or settings.host,
                port=args.port or settings.port,
                timeout=settings.timeout,
                transport=args.transport or settings.transport,
                capture_dir=(
                    Path(args.capture_dir)
                    if args.capture_dir
                    else settings.capture_dir
                ),
                log_dir=settings.log_dir,
                log_level=settings.log_level,
                auto_connect=settings.auto_connect,
            )
        build_server(settings).run()
        return 0

    if args.command in ("usb-link", "usb-status", "usb-recover"):
        from .usb_link import (
            restart_scope_usb,
            scope_usb_status,
            set_scope_usb_enabled,
        )

        if args.command == "usb-status":
            _print(scope_usb_status())
        elif args.command == "usb-recover":
            kwargs = {}
            if getattr(args, "instance_id", None):
                kwargs["instance_id"] = args.instance_id
            _print(restart_scope_usb(wait_s=args.wait, **kwargs))
        else:
            kwargs = {}
            if getattr(args, "instance_id", None):
                kwargs["instance_id"] = args.instance_id
            _print(set_scope_usb_enabled(args.mode == "usb", **kwargs))
        return 0

    if args.command == "software-decode":
        root = Path(args.root) if args.root else settings.capture_dir
        store = CaptureStore(root)
        capture_ids = [item.strip() for item in args.captures.split(",") if item.strip()]
        _print(
            execute_software_decode(
                store,
                SoftwareDecodeRequest(
                    protocol=args.protocol,
                    capture_ids=capture_ids,
                    baud=args.baud,
                    data_bits=args.data_bits,
                    parity=args.parity,
                    stop_bits=args.stop_bits,
                    polarity=args.polarity,
                    address_bits=args.address_bits,
                    cpol=args.cpol,
                    cpha=args.cpha,
                    bit_order=args.bit_order,
                    word_bits=args.word_bits,
                    cs_active_low=args.cs_active_low,
                    threshold=args.threshold,
                    max_events=args.max_events,
                    spi_roles=(
                        [item.strip() for item in args.spi_roles.split(",") if item.strip()]
                        if args.spi_roles
                        else None
                    ),
                    thresholds=(
                        [
                            float(item.strip())
                            for item in args.thresholds.split(",")
                            if item.strip()
                        ]
                        if args.thresholds
                        else None
                    ),
                    start=args.start,
                    stop=args.stop,
                ),
            )
        )
        return 0

    if args.command == "export-html":
        from .viewer import export_capture_html

        root = Path(args.root) if getattr(args, "root", None) else settings.capture_dir
        store = CaptureStore(root)
        capture_ids = [item.strip() for item in args.captures.split(",") if item.strip()]
        _print(
            export_capture_html(
                store,
                capture_ids,
                args.out,
                title=args.title,
                max_points=args.max_points,
                max_transitions=args.max_transitions,
            )
        )
        return 0

    if args.command == "digital-events":
        from .digital_analysis import digital_events, digital_events_multi

        root = Path(args.root) if args.root else settings.capture_dir
        store = CaptureStore(root)
        channels = _parse_sources(args.channels) if args.channels else None
        if args.captures:
            capture_ids = [
                item.strip() for item in args.captures.split(",") if item.strip()
            ]
            result = digital_events_multi(
                [store.load_digital(cid) for cid in capture_ids],
                channels=channels,
                max_runs=args.max_runs,
                include_bus=not args.no_bus,
            )
        else:
            result = digital_events(
                store.load_digital(args.capture),
                channels=channels,
                max_runs=args.max_runs,
                include_bus=not args.no_bus,
            )
        _print(result)
        return 0

    if args.command == "compare-edges":
        from .digital_analysis import channel_runs, compare_edges

        root = Path(args.root) if args.root else settings.capture_dir
        store = CaptureStore(root)
        reference_path = Path(args.reference)
        if reference_path.exists():
            reference = json.loads(reference_path.read_text(encoding="utf-8"))
        else:
            reference = json.loads(args.reference)
        if not isinstance(reference, list):
            raise SystemExit("--reference 必须是 JSON 数组")
        events = channel_runs(store.load_digital(args.capture), args.channel)
        result = compare_edges(
            reference, events["edges"], tolerance_s=args.tolerance
        )
        if events.get("truncated"):
            result["truncated"] = True
            result["complete"] = False
            result["note"] = (
                "硬件边沿被 max_runs 截断，比较结果可能不完整；"
                "请提高 max_runs 或缩小采集窗口"
            )
        else:
            result["complete"] = True
        _print(result)
        return 0

    if args.command == "captures":
        root = Path(args.root) if args.root else settings.capture_dir
        store = CaptureStore(root)
        if args.captures_command == "list":
            _print(store.list(limit=args.limit, group_id=args.group_id))
        elif args.captures_command == "get":
            _print(store.get(args.capture))
        elif args.captures_command == "read":
            _print(
                store.read_slice(
                    args.capture,
                    start=args.start,
                    count=args.count,
                    include_codes=not args.no_codes,
                )
            )
        elif args.captures_command == "analyze":
            waveform = store.load_waveform(args.capture)
            result = analyze_waveform(
                waveform,
                args.ops,
                fft_points=args.fft_points,
                max_peaks=args.max_peaks,
            )
            result["analysis_json"] = store.save_analysis(args.capture, result)
            _print(result)
        elif args.captures_command == "export":
            _print(store.export_csv(args.capture))
        return 0

    scope = _open_scope(args, settings)
    try:
        if args.command == "info":
            _print({"device": scope.info, "system": scope.system_status()})
        elif args.command == "status":
            _print(
                {
                    "device": scope.info,
                    "trigger_state": scope.trigger_state(),
                    "trigger": scope.trigger_global(),
                    "timebase": scope.timebase(),
                    "acquisition": scope.acquisition(),
                    "channels": scope.channels(),
                    "display": scope.display_status(),
                }
            )
        elif args.command == "run":
            _print({"trigger_state": scope.run()})
        elif args.command == "stop":
            _print({"trigger_state": scope.stop()})
        elif args.command == "single":
            _print({"trigger_state": scope.single()})
        elif args.command == "force":
            _print({"trigger_state": scope.force_trigger()})
        elif args.command == "autoscale":
            _print({"trigger_state": scope.autoscale()})
        elif args.command == "wait-trigger":
            _print({"trigger_state": scope.wait_for_stop(args.wait_timeout)})
        elif args.command == "channel":
            _print(
                scope.configure_channel(
                    args.channel,
                    display=args.display,
                    scale_vdiv=args.scale,
                    range_v=args.range,
                    offset_v=args.offset,
                    coupling=args.coupling,
                    probe=args.probe,
                    bw_limit=args.bw_limit,
                    invert=args.invert,
                    units=args.units,
                    vernier=args.vernier,
                    tcal_s=args.tcal,
                )
            )
        elif args.command == "timebase":
            _print(
                scope.configure_timebase(
                    mode=args.mode,
                    scale_sdiv=args.scale,
                    offset_s=args.offset,
                    delay_enabled=args.delay,
                    delay_scale_sdiv=args.delay_scale,
                    delay_offset_s=args.delay_offset,
                )
            )
        elif args.command == "trigger":
            _print(
                scope.configure_trigger(
                    mode=args.mode,
                    sweep=args.sweep,
                    coupling=args.coupling,
                    holdoff_s=args.holdoff,
                    noise_reject=args.noise_reject,
                )
            )
        elif args.command == "trigger-edge":
            source: int | str | None = args.source
            if isinstance(source, str) and source.isdigit():
                source = int(source)
            _print(
                execute_trigger_edge(
                    scope,
                    TriggerEdgeRequest(
                        source=source, level_v=args.level, slope=args.slope
                    ),
                )
            )
        elif args.command == "trigger-pulse":
            _print(
                scope.configure_pulse_trigger(
                    source=args.source,
                    when=args.when,
                    width_s=args.width,
                    upper_width_s=args.upper_width,
                    lower_width_s=args.lower_width,
                    level_v=args.level,
                )
            )
        elif args.command == "trigger-slope":
            _print(
                scope.configure_slope_trigger(
                    source=args.source,
                    when=args.when,
                    time_s=args.time,
                    upper_time_s=args.upper_time,
                    lower_time_s=args.lower_time,
                    window=args.window,
                    level_a_v=args.level_a,
                    level_b_v=args.level_b,
                )
            )
        elif args.command == "trigger-video":
            _print(
                scope.configure_video_trigger(
                    source=args.source,
                    polarity=args.polarity,
                    sync=args.sync,
                    line=args.line,
                    standard=args.standard,
                    level_v=args.level,
                )
            )
        elif args.command == "trigger-info":
            _print(scope.trigger_info())
        elif args.command == "acquisition":
            _print(
                scope.configure_acquisition(
                    acq_type=args.type,
                    averages=args.averages,
                    memory_depth=args.memory_depth,
                )
            )
        elif args.command == "measure":
            _print(
                execute_measure(
                    scope,
                    MeasureRequest(
                        channel=args.channel,
                        items=[
                            item for item in args.items.split(",") if item.strip()
                        ],
                        channel_b=args.channel_b,
                    ),
                )
            )
        elif args.command == "measure-stats":
            _print(
                execute_measure_statistics(
                    scope,
                    MeasureStatisticsRequest(
                        channel=args.channel,
                        items=[
                            item for item in args.items.split(",") if item.strip()
                        ],
                        stat_type=args.stat,
                    ),
                )
            )
        elif args.command == "measurement-items":
            _print({"items": sorted(MEASUREMENT_ITEMS)})
        elif args.command == "measurement-status":
            _print(scope.measurement_status())
        elif args.command == "measurement-config":
            all_sources = (
                _parse_sources(args.all_sources) if args.all_sources else None
            )
            _print(
                scope.configure_measurement(
                    source=_source_arg(args.source),
                    all_display=args.all_display,
                    all_sources=all_sources,
                    statistics_display=args.statistics_display,
                    statistics_mode=args.statistics_mode,
                    threshold_upper=args.threshold_upper,
                    threshold_middle=args.threshold_middle,
                    threshold_lower=args.threshold_lower,
                    delay_source_a=args.delay_source_a,
                    delay_source_b=args.delay_source_b,
                    phase_source_a=args.phase_source_a,
                    phase_source_b=args.phase_source_b,
                    counter_source=args.counter_source,
                    clear_items=args.clear_items,
                    recover_items=args.recover_items,
                    statistics_reset=args.statistics_reset,
                )
            )
        elif args.command == "frequency-counter":
            if args.source is not None:
                scope.configure_measurement(counter_source=args.source)
            _print(scope.frequency_counter())
        elif args.command == "math":
            _print(
                scope.configure_math(
                    display=args.display,
                    operator=args.operator,
                    source1=args.source1,
                    source2=args.source2,
                    scale=args.scale,
                    offset=args.offset,
                    invert=args.invert,
                    filter_type=args.filter_type,
                    filter_w1_hz=args.filter_w1,
                    filter_w2_hz=args.filter_w2,
                )
            )
        elif args.command == "fft":
            _print(
                scope.configure_fft(
                    source=args.source,
                    window=args.window,
                    split=args.split,
                    unit=args.unit,
                    hscale_hz=args.hscale,
                    hcenter_hz=args.hcenter,
                    mode=args.mode,
                )
            )
        elif args.command == "math-status":
            _print(scope.math_status())
        elif args.command == "display":
            _print(
                scope.configure_display(
                    type=args.type,
                    grid=args.grid,
                    persistence=args.persistence,
                    wave_brightness=args.wave_brightness,
                    grid_brightness=args.grid_brightness,
                    clear=args.clear,
                )
            )
        elif args.command == "cursor":
            _print(
                scope.configure_manual_cursor(
                    mode=args.mode,
                    cursor_type=args.type,
                    source=args.source,
                    x_unit=args.x_unit,
                    y_unit=args.y_unit,
                    ax=args.ax,
                    bx=args.bx,
                    ay=args.ay,
                    by=args.by,
                )
            )
        elif args.command == "cursor-status":
            _print(scope.cursor_status())
        elif args.command == "capture":
            store = CaptureStore(Path(args.out) if args.out else settings.capture_dir)
            request = CaptureRequest(
                channels=_parse_channels(args.channels),
                mode=args.mode,
                data_format=args.data_format,
                start=args.start,
                stop=args.stop,
                max_points=args.max_points,
                chunk_points=args.chunk_points,
                retries=args.retries,
                acquire=args.acquire,
                wait_timeout=args.wait_timeout,
                save_csv=args.csv,
                analyze=args.analyze,
                analysis_operations=args.ops,
                include_preview=args.preview,
                note=args.note,
            )
            _print(
                execute_capture(
                    scope,
                    store,
                    request,
                    log=lambda message: print(message, file=sys.stderr),
                )
            )
        elif args.command == "screenshot":
            data = scope.screenshot(
                image_format=args.image_format,
                color=not args.no_color,
                invert=args.invert,
            )
            if args.out:
                path = Path(args.out).expanduser().resolve()
            else:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                extension = {"JPEG": "jpg", "TIFF": "tif"}.get(
                    args.image_format, args.image_format.lower()
                )
                path = settings.capture_dir / "screenshots" / f"screenshot_{stamp}.{extension}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            _print({"saved": True, "path": str(path), "bytes": len(data)})
        elif args.command == "system-status":
            _print(scope.system_status())
        elif args.command == "self-test":
            _print(scope.self_test())
        elif args.command == "errors":
            _print(scope.error_queue(max_errors=args.max_errors))
        elif args.command == "scpi":
            text = args.scpi_command.strip()
            if "?" in text:
                _print(
                    {
                        "command": text,
                        "response": scope.transport.query(text, timeout=args.cmd_timeout),
                    }
                )
            else:
                scope.transport.write(text)
                _print({"command": text, "response": None})
        elif args.command == "save-setup":
            data = scope.setup_stream()
            if args.out:
                path = Path(args.out).expanduser().resolve()
            else:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                path = settings.capture_dir / "setups" / f"setup_{stamp}.bin"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            _print({"saved": True, "path": str(path), "bytes": len(data)})
        elif args.command == "restore-setup":
            path = Path(args.path).expanduser().resolve()
            scope.restore_setup(path.read_bytes())
            _print({"restored": True, "path": str(path)})
        elif args.command == "la-status":
            _print(scope.la_status())
        elif args.command == "la-config":
            _print(
                scope.configure_la(
                    state=args.state,
                    size=args.size,
                    autosort=args.autosort,
                    active=args.active,
                    pod1_threshold_v=args.pod1_threshold,
                    pod2_threshold_v=args.pod2_threshold,
                    tcal_s=args.tcal,
                )
            )
        elif args.command == "digital-channel":
            results = [
                scope.configure_digital_channel(
                    number,
                    display=args.display,
                    label=args.label,
                    position=args.position,
                )
                for number in _parse_channels(args.channels)
            ]
            _print({"ok": True, "channels": results})
        elif args.command == "digital-capture":
            store = CaptureStore(
                Path(args.out) if args.out else settings.capture_dir
            )
            request = DigitalCaptureRequest(
                source=args.source,
                sources=_parse_sources(args.sources) if args.sources else None,
                start=args.start,
                stop=args.stop,
                max_points=args.max_points,
                acquire=args.acquire,
                save_csv=args.save_csv,
                note=args.note,
            )
            _print(capture_digital(scope, store, request))
        elif args.command == "usb-bench":
            if not hasattr(scope.transport, "digital_chunk_limit"):
                _print({"ok": False, "error": "usb-bench 需要 --transport usbtmc"})
                return 2
            sizes = [int(item) for item in args.sizes.split(",") if item.strip()]
            scope.stop()
            time.sleep(0.25)
            original = scope.transport.digital_chunk_limit
            original_mode = getattr(scope.transport, "binary_read_mode", "custom")
            scope.transport.binary_read_mode = args.read_mode
            results: list[dict] = []
            for size in sizes:
                scope.transport.digital_chunk_limit = size
                started = time.perf_counter()
                try:
                    waveform = scope.digital_capture(
                        args.source,
                        start=1,
                        stop=size,
                        max_points=size,
                        chunk_points=size,
                        retries=0,
                        force_stop=False,
                    )
                    elapsed = time.perf_counter() - started
                    results.append(
                        {
                            "size": size,
                            "ok": True,
                            "points": waveform.points,
                            "elapsed_s": round(elapsed, 4),
                            "points_per_s": (
                                round(waveform.points / elapsed, 1) if elapsed else None
                            ),
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - report per-size failure
                    results.append({"size": size, "ok": False, "error": str(exc)})
                    if args.stop_after_error:
                        break
            scope.transport.digital_chunk_limit = original
            scope.transport.binary_read_mode = original_mode
            _print(
                {
                    "ok": all(item["ok"] for item in results),
                    "source": args.source,
                    "read_mode": args.read_mode,
                    "results": results,
                }
            )
        elif args.command == "mask-status":
            _print(scope.mask_status())
        elif args.command == "mask-config":
            _print(
                scope.configure_mask(
                    enable=args.enable,
                    source=_source_arg(args.source),
                    operate=args.operate,
                    message_display=args.message_display,
                    stop_on_fail=args.stop_on_fail,
                    fail_beep=args.fail_beep,
                    x_div=args.x_div,
                    y_div=args.y_div,
                    create=args.create,
                    reset=args.reset,
                )
            )
        elif args.command == "ref-status":
            _print(scope.reference_status(args.reference))
        elif args.command == "ref-config":
            _print(
                scope.configure_reference(
                    reference=args.reference,
                    display=args.display,
                    enable=args.enable,
                    source=_source_arg(args.source),
                    vscale=args.vscale,
                    voffset=args.voffset,
                    color=args.color,
                    save=args.save,
                    reset=args.reset,
                    current=args.current,
                )
            )
        elif args.command == "cursor-track":
            _print(
                scope.configure_cursor_track(
                    source1=_source_arg(args.source1),
                    source2=_source_arg(args.source2),
                    ax=args.ax,
                    bx=args.bx,
                )
            )
        elif args.command == "cursor-auto":
            _print(scope.configure_cursor_auto(item=args.item))
        elif args.command == "cursor-xy":
            _print(
                scope.configure_cursor_xy(
                    ax=args.ax, bx=args.bx, ay=args.ay, by=args.by
                )
            )
        elif args.command == "cursor-advanced-status":
            _print(
                {
                    "track": scope.cursor_track_status(),
                    "auto": scope.cursor_auto_status(),
                    "xy": scope.cursor_xy_status(),
                }
            )
        elif args.command == "trigger-params":
            _print(
                scope.configure_trigger_params(
                    args.mode, _parse_json_dict(args.params) or {}
                )
            )
        elif args.command == "trigger-params-status":
            _print(scope.trigger_params_status(args.mode))
        elif args.command == "record-status":
            _print(scope.record_status())
        elif args.command == "record-config":
            _print(
                scope.configure_record(
                    frames=args.frames,
                    interval_s=args.interval,
                    prompt=args.prompt,
                    enable=args.enable,
                )
            )
        elif args.command == "record-control":
            _print(scope.record_control(args.action))
        elif args.command == "playback-config":
            _print(
                scope.configure_playback(
                    start_frame=args.start_frame,
                    end_frame=args.end_frame,
                    interval_s=args.interval,
                    mode=args.mode,
                    direction=args.direction,
                )
            )
        elif args.command == "playback-control":
            _print(scope.playback_control(args.action))
        elif args.command == "playback-frame":
            _print(scope.playback_frame(args.frame))
        elif args.command == "read-recorded-frame":
            store = CaptureStore(
                Path(args.out) if args.out else settings.capture_dir
            )
            waveform = scope.read_recorded_frame(
                args.source, args.frame, max_points=args.max_points
            )
            group_id = datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
            if isinstance(waveform, DigitalWaveform):
                record = store.save_digital(
                    waveform, group_id=group_id, note=args.note,
                    save_csv=args.save_csv,
                )
            else:
                record = store.save(
                    waveform, group_id=group_id, note=args.note,
                    save_csv=args.save_csv,
                )
            result = waveform.summary()
            result["capture_id"] = record["capture_id"]
            result["group_id"] = group_id
            result["frame"] = args.frame
            result["files"] = record["files"]
            _print(result)
        elif args.command == "long-capture-start":
            depth = args.depth
            if depth is not None and str(depth).isdigit():
                depth = int(depth)
            _print(
                start_long_capture(
                    scope,
                    LongCaptureRequest(
                        source=args.source,
                        frames=args.frames,
                        interval_s=args.interval,
                        memory_depth=depth,
                        timebase_sdiv=args.timebase,
                        prompt=args.prompt,
                        note=args.note,
                    ),
                )
            )
        elif args.command == "long-capture-download":
            store = CaptureStore(
                Path(args.out) if args.out else settings.capture_dir
            )

            def _progress(done: int, total: int) -> None:
                if done == 1 or done == total or done % 100 == 0:
                    print(
                        f"download {done}/{total} frames",
                        file=sys.stderr,
                        flush=True,
                    )

            _print(
                download_long_capture(
                    scope,
                    store,
                    args.source,
                    start_frame=args.start_frame,
                    end_frame=args.end_frame,
                    max_points=args.max_points,
                    note=args.note,
                    record_elapsed_s=args.record_elapsed,
                    resume_capture_id=args.resume_capture,
                    progress=_progress,
                )
            )
        elif args.command == "decoder-status":
            _print(scope.decoder_status(args.decoder))
        elif args.command == "decoder-config":
            _print(
                scope.configure_decoder(
                    args.decoder,
                    mode=args.mode,
                    display=args.display,
                    format=args.format,
                    position=args.position,
                    threshold_auto=args.threshold_auto,
                    params=_parse_json_dict(args.params),
                )
            )
        elif args.command == "event-table-status":
            _print(scope.event_table_status(args.decoder))
        elif args.command == "event-table-config":
            _print(
                scope.configure_event_table(
                    args.decoder,
                    display=args.display,
                    format=args.format,
                    view=args.view,
                    column=args.column,
                    row=args.row,
                    sort=args.sort,
                )
            )
        elif args.command == "event-table-data":
            _print(scope.event_table_data(args.decoder))
        elif args.command == "math-option-status":
            _print(scope.math_option_status())
        elif args.command == "math-option-config":
            _print(
                scope.configure_math_option(
                    start=args.start,
                    end=args.end,
                    invert=args.invert,
                    sensitivity=args.sensitivity,
                    distance=args.distance,
                    auto_scale=args.auto_scale,
                    threshold1_v=args.threshold1,
                    threshold2_v=args.threshold2,
                    fx_source1=_source_arg(args.fx_source1),
                    fx_source2=_source_arg(args.fx_source2),
                    fx_operator=args.fx_operator,
                )
            )
        elif args.command == "serve":
            raise AssertionError("serve handled above")
        else:  # pragma: no cover
            raise SystemExit(f"unknown command: {args.command}")
    finally:
        scope.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
