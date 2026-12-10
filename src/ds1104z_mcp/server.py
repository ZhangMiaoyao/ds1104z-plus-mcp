"""FastMCP server exposing the DS1104Z-Plus over stdio.

Design rules:
* stdout belongs to the MCP protocol; all logging goes to stderr and a file.
* Every instrument operation runs under one process-wide lock.
* Tool responses stay small: full sample arrays are written to disk and the
  tool returns statistics, the first samples and a decimated preview.
"""

from __future__ import annotations

import copy
import logging
import math
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import TextContent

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
from .digital_analysis import (
    channel_runs,
    compare_edges,
    digital_events,
    digital_events_multi,
)
from .discovery import discover
from .errors import ScopeError, ValidationError
from .instrument import DS1104Z, MEASUREMENT_ITEMS
from .service import (
    CaptureRequest,
    DigitalCaptureRequest,
    LongCaptureRequest,
    capture_digital,
    download_long_capture,
    start_long_capture,
)
from .session import ScopeSession
from .storage import CaptureStore
from .viewer import export_capture_html
from .waveform import DigitalWaveform

logger = logging.getLogger("ds1104z_mcp")

_INSTRUCTIONS = """通过网口（默认 VXI-11，TCPIP::<IP>::INSTR）控制 Rigol DS1104Z-Plus。
首次使用先调用 scope_help 获取完整限制与工作流。

定位：触发事件窗口 + 深存储全采样点抓取/分析；不支持连续流式采集。

典型流程：
1. scope_discover / scope_connect 建立连接；
2. scope_status / scope_channel_config / scope_timebase_config / scope_trigger_* 配置；
3. scope_capture 以 RAW 读取深存储每个采样点（默认全部），保存 .npy，可选 CSV；
4. scope_read_capture 读取片段；scope_analyze_capture 分析；scope_export_capture 导出 CSV；
5. 数字通道用 scope_digital_capture（先 scope_la_config state=true），
   长跨度用 scope_long_capture_start → scope_long_capture_download。

关键限制（详见 scope_help）：
- RAW 必须 STOP；24M 全量读取通常数十秒；单次连续窗口上限 2.4 s。
- 录制/长采集是分段帧，帧间有死区，不是连续流；回放时必须保持录制使能。
- D0-D7 自动关 CH4，D8-D15 自动关 CH3；数字 RAW 需要 :LA:ACTive Dn。
- MASK 在 XY/ROLL、≥200 ms/div、录制期间无效。
- USB 为实验性传输；远程/正式采集请用 LAN。
- 多通道采集逐通道传输，但都来自同一次停止/触发数据。
"""


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_LOGGING_READY = False


def configure_logging(settings: Settings) -> None:
    global _LOGGING_READY
    logger.setLevel(getattr(logging, settings.log_level, logging.INFO))
    logger.propagate = False
    if _LOGGING_READY:
        return
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        from logging.handlers import RotatingFileHandler

        file_handler = RotatingFileHandler(
            settings.log_dir / "ds1104z_mcp.log",
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        logger.warning("无法创建日志目录 %s，仅输出到 stderr", settings.log_dir)
    _LOGGING_READY = True


# ---------------------------------------------------------------------------
# Server context
# ---------------------------------------------------------------------------


class _JobCancelled(Exception):
    """Internal cooperative-cancel signal for a background download."""


class JobManager:
    """Background download jobs plus the instrument lease they hold.

    The lease is acquired *before* ``start`` returns the queued job, so a
    foreground tool cannot slip into the queued-to-running window.  It is
    released only when the worker exits, including early cancellation,
    exceptions, and thread-start failure.
    """

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.busy = threading.Event()
        self._active = 0

    @staticmethod
    def _snapshot(job: dict) -> dict:
        return {key: value for key, value in job.items() if not key.startswith("_")}

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="milliseconds")

    def get(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValidationError(f"任务不存在: {job_id}")
            return job

    def status(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValidationError(f"任务不存在: {job_id}")
            return copy.deepcopy(self._snapshot(job))

    def list(self, limit: int = 20) -> dict:
        limit = int(limit)
        if not 0 <= limit <= 1000:
            raise ValidationError("limit 必须在 0..1000")
        with self.lock:
            jobs = sorted(
                self.jobs.values(),
                key=lambda item: item.get("created_at") or "",
                reverse=True,
            )
            return {
                "count": len(jobs),
                "jobs": [self._snapshot(job) for job in jobs[:limit]],
            }

    def update(self, job_id: str, **fields: Any) -> None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return
            job.update(fields)
            if fields.get("status") in ("completed", "failed", "cancelled"):
                job.setdefault("finished_at", self._now())

    def cancel_requested(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
            event = job.get("_cancel_event") if job else None
            return bool(event and event.is_set())

    def cancel(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValidationError(f"任务不存在: {job_id}")
            if job.get("status") in ("completed", "failed", "cancelled"):
                return self._snapshot(job)
            job["cancel_requested"] = True
            job["status"] = "cancelling"
            event = job.get("_cancel_event")
            if event is not None:
                event.set()
            return self._snapshot(job)

    def start(self, target, *, args: tuple = (), **metadata: Any) -> dict:
        with self.lock:
            if self._active:
                raise ValidationError("已有后台下载任务在运行")
            job_id = (
                "J"
                + datetime.now().strftime("%Y%m%d_%H%M%S")
                + "_"
                + uuid.uuid4().hex[:6]
            )
            job = {
                "job_id": job_id,
                "status": "queued",
                "created_at": self._now(),
                "progress": {"done": 0, "total": None, "percent": None},
                "cancel_requested": False,
                "_cancel_event": threading.Event(),
            }
            job.update(metadata)
            self.jobs[job_id] = job
            self._active += 1
            self.busy.set()
        try:
            thread = threading.Thread(
                target=self._run,
                args=(job_id, target, args),
                daemon=True,
                name=f"scope-download-{job_id}",
            )
            thread.start()
        except Exception as exc:
            with self.lock:
                self._active = max(0, self._active - 1)
                if not self._active:
                    self.busy.clear()
            self.update(job_id, status="failed", error=f"无法启动后台线程: {exc}")
            raise
        return self._snapshot(job)

    def _run(self, job_id: str, target, args: tuple) -> None:
        try:
            with self.lock:
                job = self.jobs.get(job_id)
                if job is None:
                    return
                if job["_cancel_event"].is_set():
                    job.update(
                        status="cancelled",
                        error="cancelled before start",
                        finished_at=self._now(),
                    )
                    return
                job.update(status="running", started_at=self._now())
            result = target(job_id, *args)
            with self.lock:
                job = self.jobs.get(job_id)
                if job is not None:
                    job["status"] = "completed"
                    job["result"] = result
                    job["finished_at"] = self._now()
                    if isinstance(result, dict) and result.get("capture_id"):
                        job["capture_id"] = result["capture_id"]
        except _JobCancelled:
            self.update(job_id, status="cancelled", error="cancelled by user")
        except Exception as exc:  # noqa: BLE001 - job failure is reported in the job
            if self.cancel_requested(job_id):
                self.update(
                    job_id,
                    status="cancelled",
                    error=f"cancelled by user (last error: {exc})",
                )
            else:
                self.update(job_id, status="failed", error=str(exc))
        finally:
            with self.lock:
                self._active = max(0, self._active - 1)
                if not self._active:
                    self.busy.clear()


class ServerContext:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.session = ScopeSession(settings)
        self.store = CaptureStore(settings.capture_dir)
        # While a background download owns the instrument, foreground tools
        # must not change acquisition/playback state under it.
        self.jobs = JobManager()


def _safe_filename(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value)


# ---------------------------------------------------------------------------
# build_server
# ---------------------------------------------------------------------------


def build_server(settings: Settings | None = None) -> FastMCP:
    settings = settings or Settings.from_env()
    configure_logging(settings)
    context = ServerContext(settings)

    mcp = FastMCP("Rigol DS1104Z-Plus", instructions=_INSTRUCTIONS)

    def _refuse_if_busy() -> None:
        if context.jobs.busy.is_set():
            raise ScopeError(
                "后台下载任务正在使用示波器；请等待完成或先 scope_job_cancel，"
                "避免前台操作改变正在下载的帧/源"
            )

    def call(function):
        # Check inside the session lock: a foreground caller that was already
        # waiting for session.lock must not slip past a lease acquired while
        # it waited (queued background job).
        with context.session.lock:
            _refuse_if_busy()
            return context.session.call(function)

    # -- background download jobs ------------------------------------------

    def _progress_for(job_id: str):
        def progress(done: int, total: int) -> None:
            if context.jobs.cancel_requested(job_id):
                raise _JobCancelled()
            percent = round(done / total * 100.0, 2) if total else None
            context.jobs.update(
                job_id,
                progress={"done": int(done), "total": int(total), "percent": percent},
            )

        return progress

    def _run_download_job(
        job_id: str,
        host: str,
        port: int,
        transport_name: str,
        kwargs: dict,
    ) -> dict:
        if context.jobs.cancel_requested(job_id):
            raise _JobCancelled()
        worker: DS1104Z | None = None
        try:
            worker = DS1104Z.connect(
                host,
                port=port,
                timeout=context.settings.timeout,
                transport=transport_name,
            )
            return download_long_capture(
                worker,
                context.store,
                kwargs["source"],
                start_frame=kwargs["start_frame"],
                end_frame=kwargs["end_frame"],
                max_points=kwargs["max_points"],
                note=kwargs["note"],
                record_elapsed_s=kwargs["record_elapsed_s"],
                resume_capture_id=kwargs["resume_capture_id"],
                log=logger.info,
                progress=_progress_for(job_id),
                cancel=lambda: context.jobs.cancel_requested(job_id),
            )
        except _JobCancelled:
            logger.info("background download job %s cancelled", job_id)
            raise
        except Exception:
            logger.exception("background download job %s failed", job_id)
            raise
        finally:
            if worker is not None:
                worker.close()

    # -- discovery / connection -------------------------------------------

    @mcp.tool()
    def scope_discover(
        subnet: str | None = None,
        timeout: float = 0.25,
        port: int = 5555,
        probe_vxi11: bool = True,
    ) -> dict:
        """扫描局域网，查找监听 SCPI/VXI-11 端口的主机。

        Args:
            subnet: CIDR 或前缀，例如 "192.168.1.0/24"、"192.168.1."。
                    不填则自动使用本机主网卡的 /24；最多 /20，避免超大扫描。
            timeout: 每个地址的 TCP 连接超时（秒）。
            port: SCPI 原始 Socket 端口，DS1000Z 系列默认为 5555。
            probe_vxi11: 同时探测 VXI-11 portmapper(111)；VXI-11-only 主机
                         会以 transport="vxi11" 返回。
        """
        return discover(
            subnet=subnet,
            timeout=timeout,
            port=port,
            probe_vxi11=probe_vxi11,
        )

    @mcp.tool()
    def scope_connect(
        host: str | None = None,
        port: int = 5555,
        transport: str | None = None,
    ) -> dict:
        """连接 DS1104Z-Plus。

        默认使用 VXI-11（与 Ultra Sigma 相同，端口映射）；可用
        SCOPE_TRANSPORT=socket 切回 5555 原始 Socket，或 transport="usbtmc"
        走 USB TMC（需先用 Zadig 装 WinUSB，host 可填 "usb"）。

        Args:
            host: 示波器 IP；USB 模式下可省略或填 "usb"。
            port: 原始 Socket 端口；VXI-11/USB 模式下忽略。
            transport: vxi11 / socket / usbtmc；为空时用环境变量/默认值。
        """
        target = host
        if target is None and (transport or settings.transport).lower() in ("usbtmc", "usb"):
            target = "usb"
        with context.session.lock:
            _refuse_if_busy()
            scope = context.session.connect(target, port, transport=transport)
        return {
            "connected": True,
            "host": scope.transport.host,
            "port": int(port),
            "transport": type(scope.transport).__name__,
            "idn": scope.idn,
            "device": scope.info,
            "trigger_state": scope.trigger_state(),
            "timebase": scope.timebase(),
            "acquisition": scope.acquisition(),
        }

    @mcp.tool()
    def scope_help() -> dict:
        """首次使用建议先调用：返回定位、连接方式、关键限制和推荐工作流。"""
        return {
            "positioning": (
                "触发事件窗口 + 深存储全采样点抓取/分析；不支持连续流式采集。"
                "长跨度只能分段录制（帧间有空洞）。"
            ),
            "transports": {
                "vxi11": "默认，LAN TCPIP::<IP>::INSTR；推荐远程/日常使用",
                "socket": "5555 原始 Socket；超时后可能卡死，需 RST",
                "usbtmc": "实验性 USB；数字单块上限 489 点（512 字节 USBTMC 包边界），失败后可能需拔插，远程不建议",
            },
            "key_limits": [
                "RAW 读取必须先 STOP；24M 全量读取通常数十秒。",
                "单次连续窗口上限 2.4 s（200 ms/div、24 Mpts、10 MSa/s）。",
                "示波器录制是分段帧：12k 深度最多 5197 帧，帧间有死区，非连续。",
                "D0-D7 开启自动关 CH4；D8-D15 自动关 CH3；数字 RAW 需 :LA:ACTive Dn。",
                "MASK 在 XY/ROLL、≥200 ms/div、录制期间无效。",
                "回放时必须保持录制使能；下载完先 record_config(enable=false) 再 run。",
                "LA 开启时存储深度修改需先关 LA；驱动会自动处理并恢复数字触发源。",
                "USB 与 LAN 不能同时用于 SCPI；两线都插时 USB 优先，LAN SCPI 关闭。",
            ],
            "workflows": {
                "event_capture": "scope_connect → 配置触发/通道 → scope_capture(acquire=true)",
                "digital": "scope_la_config(state=true) → scope_digital_capture(source=D0，或 sources=[D0,D8]) → scope_digital_events(capture_ids=[...]) / scope_export_html",
                "long_segmented": "scope_long_capture_start → 等 record_status STOP → scope_long_capture_download（大文件可 background=true，用 scope_job_status 查进度）→ record_config(enable=false) → run",
                "analysis": "scope_capture → scope_analyze_capture / scope_export_html / scope_digital_events",
            },
            "tool_groups": {
                "connection": ["scope_discover", "scope_connect", "scope_help", "scope_status"],
                "capture": ["scope_capture", "scope_digital_capture", "scope_long_capture_*", "scope_job_*"],
                "LA": ["scope_la_*", "scope_digital_channel_config"],
                "trigger": ["scope_trigger_*", "scope_trigger_params*"],
                "measurement": ["scope_measure*", "scope_frequency_counter"],
                "display": ["scope_math*", "scope_cursor*", "scope_display_config", "scope_screenshot"],
                "extras": ["scope_mask_*", "scope_reference_*", "scope_record_*", "scope_playback_*", "scope_decoder_*", "scope_event_table_*"],
                "data": ["scope_list_captures", "scope_read_capture", "scope_analyze_capture", "scope_export_capture", "scope_export_html", "scope_digital_events", "scope_compare_edges"],
            },
            "connected": context.session.connected,
            "docs": [
                "README.md",
                "docs/README.md",
                "docs/requirements.md",
                "docs/scpi-coverage.md",
                "docs/open-source-comparison.md",
                "docs/sessions/",
            ],
        }

    @mcp.tool()
    def scope_disconnect() -> dict:
        """断开当前示波器连接。"""
        with context.session.lock:
            _refuse_if_busy()
            context.session.disconnect()
        return {"connected": False}

    @mcp.tool()
    def scope_device_info() -> dict:
        """读取设备标识、序列号、固件版本和系统状态。"""
        return call(lambda scope: {"device": scope.info, "system": scope.system_status()})

    @mcp.tool()
    def scope_status() -> dict:
        """读取时基、采集、四通道和显示状态。"""
        def operation(scope: DS1104Z) -> dict:
            return {
                "device": scope.info,
                "trigger_state": scope.trigger_state(),
                "trigger": scope.trigger_global(),
                "timebase": scope.timebase(),
                "acquisition": scope.acquisition(),
                "channels": scope.channels(),
                "display": scope.display_status(),
            }

        return call(operation)

    # -- run control -------------------------------------------------------

    @mcp.tool()
    def scope_run() -> dict:
        """开始连续采集。"""
        return call(lambda scope: {"trigger_state": scope.run()})

    @mcp.tool()
    def scope_stop() -> dict:
        """停止采集并冻结当前波形。"""
        return call(lambda scope: {"trigger_state": scope.stop()})

    @mcp.tool()
    def scope_single() -> dict:
        """启动单次触发（立即返回，不等待触发完成）。"""
        return call(lambda scope: {"trigger_state": scope.single()})

    @mcp.tool()
    def scope_force_trigger() -> dict:
        """强制产生一次触发（等价于示波器 FORCE 键）。"""
        return call(lambda scope: {"trigger_state": scope.force_trigger()})

    @mcp.tool()
    def scope_autoscale() -> dict:
        """执行自动量程。"""
        return call(lambda scope: {"trigger_state": scope.autoscale()})

    @mcp.tool()
    def scope_wait_trigger(timeout: float = 10.0) -> dict:
        """等待单次采集完成（触发状态变为 STOP/TD）。

        Args:
            timeout: 最长等待秒数。
        """
        return call(lambda scope: {"trigger_state": scope.wait_for_stop(timeout)})

    # -- channel / timebase ------------------------------------------------

    @mcp.tool()
    def scope_channel_config(
        channel: int,
        display: bool | None = None,
        scale_vdiv: float | None = None,
        range_v: float | None = None,
        offset_v: float | None = None,
        coupling: str | None = None,
        probe: float | None = None,
        bw_limit: bool | None = None,
        invert: bool | None = None,
        units: str | None = None,
        vernier: bool | None = None,
        tcal_s: float | None = None,
    ) -> dict:
        """设置并回读一个模拟通道。

        Args:
            channel: 1..4 或 D0..D15。
            display: 是否显示。
            scale_vdiv: 垂直档位 V/div。
            range_v: 垂直范围 V（与 scale_vdiv 二选一）。
            offset_v: 垂直偏移 V。
            coupling: AC / DC / GND。
            probe: 探头衰减比，例如 1、10、100。
            bw_limit: 是否开启 20 MHz 带宽限制。
            invert: 是否反相显示。
            units: VOLT / WATT / AMP / UNKNOWN。
            vernier: 是否开启垂直细调。
            tcal_s: 通道延迟校准 -100..100 ns。
        """
        return call(
            lambda scope: scope.configure_channel(
                channel,
                display=display,
                scale_vdiv=scale_vdiv,
                range_v=range_v,
                offset_v=offset_v,
                coupling=coupling,
                probe=probe,
                bw_limit=bw_limit,
                invert=invert,
                units=units,
                vernier=vernier,
                tcal_s=tcal_s,
            )
        )

    @mcp.tool()
    def scope_timebase_config(
        mode: str | None = None,
        scale_sdiv: float | None = None,
        offset_s: float | None = None,
        delay_enabled: bool | None = None,
        delay_scale_sdiv: float | None = None,
        delay_offset_s: float | None = None,
    ) -> dict:
        """设置并回读水平时基。

        Args:
            mode: MAIN（YT）/ XY / ROLL。
            scale_sdiv: 时基档位 s/div。
            offset_s: 水平偏移 s。
            delay_enabled: 是否开启延迟扫描。
            delay_scale_sdiv: 延迟时基 s/div。
            delay_offset_s: 延迟偏移 s。
        """
        return call(
            lambda scope: scope.configure_timebase(
                mode=mode,
                scale_sdiv=scale_sdiv,
                offset_s=offset_s,
                delay_enabled=delay_enabled,
                delay_scale_sdiv=delay_scale_sdiv,
                delay_offset_s=delay_offset_s,
            )
        )

    # -- trigger -----------------------------------------------------------

    @mcp.tool()
    def scope_trigger_config(
        mode: str | None = None,
        sweep: str | None = None,
        coupling: str | None = None,
        holdoff_s: float | None = None,
        noise_reject: bool | None = None,
    ) -> dict:
        """设置触发类型、扫描方式、耦合、释抑和噪声抑制。

        Args:
            mode: EDGE/PULSE/SLOPE/VIDEO/RUNT/WINDOW/NEDGE/PATTERN/DURATION/TIMEOUT/DELAY/SETUPHOLD/RS232/I2C/SPI。
            sweep: AUTO / NORM / SING。
            coupling: AC / DC / LFREJECT / HFREJECT（边沿触发模拟源）。
            holdoff_s: 触发释抑，16ns..10s。
            noise_reject: 是否开启噪声抑制。
        """
        return call(
            lambda scope: scope.configure_trigger(
                mode=mode,
                sweep=sweep,
                coupling=coupling,
                holdoff_s=holdoff_s,
                noise_reject=noise_reject,
            )
        )

    @mcp.tool()
    def scope_trigger_edge(
        source: int | str | None = None,
        level_v: float | None = None,
        slope: str | None = None,
    ) -> dict:
        """设置边沿触发并回读。

        Args:
            source: 1..4、D0..D15，或 "AC"（市电线触发）。
            level_v: 触发电平 V。
            slope: POS / NEG / RFAL（上升/下降/任意沿）。
        """
        return call(
            lambda scope: execute_trigger_edge(
                scope,
                TriggerEdgeRequest(
                    source=source, level_v=level_v, slope=slope
                ),
            )
        )

    @mcp.tool()
    def scope_trigger_pulse(
        source: int | None = None,
        when: str | None = None,
        width_s: float | None = None,
        upper_width_s: float | None = None,
        lower_width_s: float | None = None,
        level_v: float | None = None,
    ) -> dict:
        """设置脉宽触发并回读。

        Args:
            source: 1..4。
            when: PGR/PLES/NGR/NLES/PGL/NGL（正/负脉宽大于/小于/区间）。
            width_s: 脉宽阈值 s。
            upper_width_s: 区间上限 s。
            lower_width_s: 区间下限 s。
            level_v: 触发电平 V。
        """
        return call(
            lambda scope: scope.configure_pulse_trigger(
                source=source,
                when=when,
                width_s=width_s,
                upper_width_s=upper_width_s,
                lower_width_s=lower_width_s,
                level_v=level_v,
            )
        )

    @mcp.tool()
    def scope_trigger_slope(
        source: int | None = None,
        when: str | None = None,
        time_s: float | None = None,
        upper_time_s: float | None = None,
        lower_time_s: float | None = None,
        window: str | None = None,
        level_a_v: float | None = None,
        level_b_v: float | None = None,
    ) -> dict:
        """设置斜率触发并回读。

        Args:
            source: 1..4。
            when: PGR/PLES/NGR/NLES/PGL/NGL。
            time_s: 斜率时间阈值 s。
            upper_time_s: 区间上限 s。
            lower_time_s: 区间下限 s。
            window: TA/TB/TAB（只调上/下限或同时调）。
            level_a_v: 触发上限电平 V。
            level_b_v: 触发下限电平 V。
        """
        return call(
            lambda scope: scope.configure_slope_trigger(
                source=source,
                when=when,
                time_s=time_s,
                upper_time_s=upper_time_s,
                lower_time_s=lower_time_s,
                window=window,
                level_a_v=level_a_v,
                level_b_v=level_b_v,
            )
        )

    @mcp.tool()
    def scope_trigger_video(
        source: int | None = None,
        polarity: str | None = None,
        sync: str | None = None,
        line: int | None = None,
        standard: str | None = None,
        level_v: float | None = None,
    ) -> dict:
        """设置视频触发并回读。

        Args:
            source: 1..4。
            polarity: POS / NEG。
            sync: ODDF/EVEN/LINE/ALLINES。
            line: 行号 1..625（sync=LINE 时有效）。
            standard: PALSECAM / NTSC / 480P / 576P。
            level_v: 触发电平 V。
        """
        return call(
            lambda scope: scope.configure_video_trigger(
                source=source,
                polarity=polarity,
                sync=sync,
                line=line,
                standard=standard,
                level_v=level_v,
            )
        )

    @mcp.tool()
    def scope_trigger_info() -> dict:
        """回读触发全局状态和边沿/脉宽/斜率/视频参数。"""
        return call(lambda scope: scope.trigger_info())

    @mcp.tool()
    def scope_trigger_params(mode: str, params: dict) -> dict:
        """设置高级触发参数（通用）。

        mode: RUNT/WINDOW/TIMEOUT/PATTERN/DURATION/DELAY/SETUPHOLD/NEDGE/
              RS232/IIC/SPI。
        params: 参数名 -> 值。例如：
          {"source": "CH1", "polarity": "POS", "when": "PGR", "upper": 1e-3, "lower": 1e-6}
        可用参数名见 scope_trigger_params_status 或 docs/scpi-coverage.md。
        """
        return call(lambda scope: scope.configure_trigger_params(mode, params))

    @mcp.tool()
    def scope_trigger_params_status(mode: str) -> dict:
        """回读某高级触发模式的全部可查询参数。

        注意：DURATION 的参数查询在该固件会超时，已自动跳过；
        PATTERN:LEVel 不在查询表中。
        """
        return call(lambda scope: scope.trigger_params_status(mode))

    # -- waveform record / playback ---------------------------------------

    @mcp.tool()
    def scope_record_status() -> dict:
        """读取波形录制/回放状态（FEND/FMAX/间隔/开关/当前帧）。"""
        return call(lambda scope: scope.record_status())

    @mcp.tool()
    def scope_record_config(
        frames: int | None = None,
        interval_s: float | None = None,
        prompt: bool | None = None,
        enable: bool | None = None,
    ) -> dict:
        """配置波形录制：帧数、帧间隔、完成提示音、开关。

        录制要求水平时基为 YT/MAIN 且 <200 ms/div。
        注意：LA 开启时示波器会忽略存储深度修改；需要低深度时先关 LA、
        设好 :ACQuire:MDEPth 再开 LA。
        """
        return call(
            lambda scope: scope.configure_record(
                frames=frames,
                interval_s=interval_s,
                prompt=prompt,
                enable=enable,
            )
        )

    @mcp.tool()
    def scope_record_control(action: str) -> dict:
        """开始/停止波形录制；action=RUN/STOP。"""
        return call(lambda scope: scope.record_control(action))

    @mcp.tool()
    def scope_playback_config(
        start_frame: int | None = None,
        end_frame: int | None = None,
        interval_s: float | None = None,
        mode: str | None = None,
        direction: str | None = None,
    ) -> dict:
        """配置回放：起止帧、间隔、SINGLE/REPEAT、FORWARD/BACKWARD。"""
        return call(
            lambda scope: scope.configure_playback(
                start_frame=start_frame,
                end_frame=end_frame,
                interval_s=interval_s,
                mode=mode,
                direction=direction,
            )
        )

    @mcp.tool()
    def scope_playback_control(action: str) -> dict:
        """控制回放：PLAY/PAUSE/STOP。"""
        return call(lambda scope: scope.playback_control(action))

    @mcp.tool()
    def scope_playback_frame(frame: int) -> dict:
        """跳到指定录制帧（要求录制功能保持开启，否则会“功能不可用”）。"""
        return call(lambda scope: scope.playback_frame(frame))

    @mcp.tool()
    def scope_read_recorded_frame(
        source: str = "CH1",
        frame: int = 1,
        max_points: int | None = None,
        save_csv: bool = False,
        preview_points: int = 500,
        include_preview: bool = True,
        note: str | None = None,
    ) -> dict:
        """读取一个录制帧的深存储数据并保存。

        source 可为 CH1..CH4 或 D0..D15；数字帧按 8 路位图保存。
        注意：回放期间必须保持 REC 使能；本工具会先切到指定帧再读 RAW。
        """
        def operation(scope: DS1104Z) -> dict:
            waveform = scope.read_recorded_frame(
                source, frame, max_points=max_points
            )
            group_id = datetime.now().strftime("G%Y%m%d_%H%M%S_%f")[:-3]
            if isinstance(waveform, DigitalWaveform):
                record = context.store.save_digital(
                    waveform, group_id=group_id, note=note, save_csv=save_csv
                )
            else:
                record = context.store.save(
                    waveform, group_id=group_id, note=note, save_csv=save_csv
                )
            summary = waveform.summary(
                include_preview=include_preview,
                preview_points=preview_points,
            )
            summary["capture_id"] = record["capture_id"]
            summary["group_id"] = group_id
            summary["frame"] = frame
            summary["files"] = record["files"]
            return {
                "ok": True,
                "group_id": group_id,
                "capture": summary,
            }

        return call(operation)

    # -- long segmented capture -------------------------------------------

    @mcp.tool()
    def scope_long_capture_start(
        source: str = "D0",
        frames: int | None = None,
        interval_s: float = 0.01,
        memory_depth: str | int | None = None,
        timebase_sdiv: float | None = None,
        prompt: bool = False,
        note: str | None = None,
    ) -> dict:
        """启动分段长采集（示波器内部波形录制，帧间有空洞，非连续）。

        为了多录帧，通常先给一个较小的 memory_depth（如 12000）。
        如果 LA 开着，工具会自动 LA OFF → 设深度 → LA ON。
        录制要求时基 YT/MAIN 且 <200 ms/div。

        Args:
            source: 后续下载用的源（CH1..4 或 D0..D15），仅作记录。
            frames: 录制帧数；默认使用当前深度允许的 FMAX。
            interval_s: 帧间隔，100 ns..10 s。
            memory_depth: 目标存储深度；为空则不改。
            timebase_sdiv: 目标时基；为空则不改。
            prompt: 录制完成是否蜂鸣提示。
            note: 备注。
        """
        request = LongCaptureRequest(
            source=source,
            frames=frames,
            interval_s=interval_s,
            memory_depth=memory_depth,
            timebase_sdiv=timebase_sdiv,
            prompt=prompt,
            note=note,
        )
        return call(
            lambda scope: start_long_capture(scope, request, log=logger.info)
        )

    @mcp.tool()
    def scope_long_capture_download(
        source: str = "D0",
        start_frame: int = 1,
        end_frame: int | None = None,
        max_points: int | None = None,
        note: str | None = None,
        record_elapsed_s: float | None = None,
        resume_capture_id: str | None = None,
        background: bool = False,
    ) -> dict:
        """把已录制的帧批量下载为 frames.npy（帧 × 点）+ meta.json。

        每帧都是该帧的 RAW 深存储数据；数字源保存 8 路位图 uint8，
        模拟源保存 float32 电压。下载期间必须保持录制使能。
        大数据量（如 5197×12000）会持续较长时间，请勿中断。
        record_elapsed_s 可填入录制总耗时（秒），用于估算帧周期/死区；
        跨进程下载（录制和下载不是同一个 MCP 会话）时建议提供。
        resume_capture_id 用于续传中断的下载：读取已有 frames.npy 的
        meta.progress.next_frame，从断点继续，不覆盖已完成帧。
        下载完成后如需恢复正常采集，先 scope_record_config(enable=false)，
        再 scope_run；否则 :RUN 会继续按录制模式运行。

        background=True 时使用**独立连接**在后台线程下载，立即返回 job_id，
        不再占用 MCP 会话锁；用 scope_job_status/list 查询进度。后台下载期间
        不要同时改触发/时基/录制或执行其他采集，否则会干扰 :WREP:FCUR。
        """
        if background:
            def prepare(scope: DS1104Z) -> dict:
                transport_name = {
                    "Vxi11Transport": "vxi11",
                    "ScpiTransport": "socket",
                    "UsbTmcTransport": "usbtmc",
                }.get(type(scope.transport).__name__, context.settings.transport)
                host = getattr(scope.transport, "host", context.settings.host) or "usb"
                port = int(getattr(scope.transport, "port", context.settings.port))
                kwargs = {
                    "source": source,
                    "start_frame": start_frame,
                    "end_frame": end_frame,
                    "max_points": max_points,
                    "note": note,
                    "record_elapsed_s": record_elapsed_s,
                    "resume_capture_id": resume_capture_id,
                }
                job = context.jobs.start(
                    _run_download_job,
                    args=(host, port, transport_name, kwargs),
                    source=source,
                    start_frame=int(start_frame),
                    end_frame=end_frame,
                    resume_capture_id=resume_capture_id,
                    host=host,
                    transport=transport_name,
                )
                return {
                    "ok": True,
                    "job_id": job["job_id"],
                    "status": job["status"],
                    "job": job,
                }

            return call(prepare)

        return call(
            lambda scope: download_long_capture(
                scope,
                context.store,
                source,
                start_frame=start_frame,
                end_frame=end_frame,
                max_points=max_points,
                note=note,
                record_elapsed_s=record_elapsed_s,
                resume_capture_id=resume_capture_id,
                log=logger.info,
            )
        )

    @mcp.tool()
    def scope_job_status(job_id: str) -> dict:
        """查询后台下载任务的状态/进度/结果（内存态，服务重启后丢失）。"""
        return context.jobs.status(job_id)

    @mcp.tool()
    def scope_job_list(limit: int = 20) -> dict:
        """列出后台下载任务（按创建时间倒序）。"""
        return context.jobs.list(limit)

    @mcp.tool()
    def scope_job_cancel(job_id: str) -> dict:
        """请求取消后台下载任务（协作式，保留已下载帧，可稍后 resume）。"""
        return context.jobs.cancel(job_id)

    # -- acquisition -------------------------------------------------------

    @mcp.tool()
    def scope_acquisition_config(
        acq_type: str | None = None,
        averages: int | None = None,
        memory_depth: str | int | None = None,
    ) -> dict:
        """设置采集类型、平均次数和存储深度。

        Args:
            acq_type: NORMAL / AVERAGE / PEAK / HIGH_RESOLUTION。
            averages: 2..1024 的 2 的幂。
            memory_depth: "AUTO" 或点数。单通道最大 24 Mpts，双通道 12 Mpts/通道，
                          3~4 通道 6 Mpts/通道。触发源（含未显示的模拟通道和
                          数字组）也占通道名额；未显示通道不能设为触发源，
                          需先显示再设。DURATION 触发源无法查询，改深度会被拒绝，
                          请改用别的触发模式或 AUTO。STOP 下写入可能只排队；
                          若返回 pending=true，请在 RUN 中重设并停止后回读。
        """
        return call(
            lambda scope: scope.configure_acquisition(
                acq_type=acq_type, averages=averages, memory_depth=memory_depth
            )
        )

    # -- measurement -------------------------------------------------------

    @mcp.tool()
    def scope_measurement_items() -> dict:
        """列出 37 个可用自动测量项。"""
        return {
            "items": sorted(MEASUREMENT_ITEMS),
            "canonical": sorted(set(MEASUREMENT_ITEMS.values())),
            "two_source_items": ["RDEL", "FDEL", "RPHA", "FPHA"],
        }

    @mcp.tool()
    def scope_measure(
        channel: int | str = 1,
        items: str = "VPP,VMAX,VMIN,VAVG,VRMS,FREQ,PER",
        channel_b: int | str | None = None,
    ) -> dict:
        """读取示波器内置自动测量值。

        Args:
            channel: 主通道 1..4 或数字通道 D0..D15。
            items: 逗号分隔测量项，例如 VPP,FREQ,RTIM,FTIM,PDUT。
                   完整列表见 scope_measurement_items。
            channel_b: 第二通道，仅 RDEL/FDEL/RPHA/FPHA 需要（必须是 CH1..4）。
        """
        parsed = [item for item in items.split(",") if item.strip()]
        return call(
            lambda scope: execute_measure(
                scope,
                MeasureRequest(
                    channel=channel, items=parsed, channel_b=channel_b
                ),
            )
        )

    @mcp.tool()
    def scope_measure_statistics(
        channel: int | str = 1,
        items: str = "VPP,FREQ",
        stat_type: str = "MAX",
        allow_acquire: bool = True,
    ) -> dict:
        """读取测量统计值。

        Args:
            channel: 1..4 或 D0..D15。
            items: 逗号分隔测量项。
            stat_type: MAX / MIN / CURR / AVER / DEV。
        """
        parsed = [item for item in items.split(",") if item.strip()]
        return call(
            lambda scope: execute_measure_statistics(
                scope,
                MeasureStatisticsRequest(
                    channel=channel,
                    items=parsed,
                    stat_type=stat_type,
                    allow_acquire=allow_acquire,
                ),
            )
        )

    @mcp.tool()
    def scope_measurement_config(
        source: int | str | None = None,
        all_display: bool | None = None,
        all_sources: list[int | str] | None = None,
        statistics_display: bool | None = None,
        statistics_mode: str | None = None,
        threshold_upper: int | None = None,
        threshold_middle: int | None = None,
        threshold_lower: int | None = None,
        delay_source_a: int | None = None,
        delay_source_b: int | None = None,
        phase_source_a: int | None = None,
        phase_source_b: int | None = None,
        counter_source: int | str | None = None,
        clear_items: str | None = None,
        recover_items: str | None = None,
        statistics_reset: bool = False,
    ) -> dict:
        """配置测量源、全测量、统计、阈值、双源测量和频率计。

        clear_items/recover_items 用于清除/恢复最近 5 个测量显示项
        （ITEM1..ITEM5 或 ALL）；statistics_reset 清零统计结果。
        """
        return call(
            lambda scope: scope.configure_measurement(
                source=source,
                all_display=all_display,
                all_sources=all_sources,
                statistics_display=statistics_display,
                statistics_mode=statistics_mode,
                threshold_upper=threshold_upper,
                threshold_middle=threshold_middle,
                threshold_lower=threshold_lower,
                delay_source_a=delay_source_a,
                delay_source_b=delay_source_b,
                phase_source_a=phase_source_a,
                phase_source_b=phase_source_b,
                counter_source=counter_source,
                clear_items=clear_items,
                recover_items=recover_items,
                statistics_reset=statistics_reset,
            )
        )

    @mcp.tool()
    def scope_measurement_status() -> dict:
        """回读测量源、全测量、统计、阈值和频率计状态。"""
        return call(lambda scope: scope.measurement_status())

    @mcp.tool()
    def scope_frequency_counter(
        counter_source: int | str | None = None,
        allow_acquire: bool = True,
    ) -> dict:
        """读取频率计；给出 counter_source 时先切换源（1..4 或 OFF）。"""
        def operation(scope: DS1104Z) -> dict:
            if counter_source is not None:
                scope.configure_measurement(counter_source=counter_source)
            return scope.frequency_counter(allow_acquire=allow_acquire)

        return call(operation)

    # -- math / FFT --------------------------------------------------------

    @mcp.tool()
    def scope_math_config(
        display: bool | None = None,
        operator: str | None = None,
        source1: int | None = None,
        source2: int | None = None,
        scale: float | None = None,
        offset: float | None = None,
        invert: bool | None = None,
        filter_type: str | None = None,
        filter_w1_hz: float | None = None,
        filter_w2_hz: float | None = None,
    ) -> dict:
        """配置 MATH 运算（代数/逻辑/FFT/函数/滤波）。

        Args:
            display: 是否显示 MATH。
            operator: ADD/SUBTRACT/MULTIPLY/DIVISION/AND/OR/XOR/NOT/FFT/INTG/DIFF/SQRT/LOG/LN/EXP/ABS/FILTER。
            source1: 源 A 或函数源 1..4。
            source2: 源 B 1..4（双源运算）。
            scale / offset: MATH 显示比例和偏移。
            invert: MATH 反相显示。
            filter_type: FILTER 类型 LPASS/HPASS/BPASS/BSTOP。
            filter_w1_hz / filter_w2_hz: 滤波截止频率 1/2（Hz）。
        """
        return call(
            lambda scope: scope.configure_math(
                display=display,
                operator=operator,
                source1=source1,
                source2=source2,
                scale=scale,
                offset=offset,
                invert=invert,
                filter_type=filter_type,
                filter_w1_hz=filter_w1_hz,
                filter_w2_hz=filter_w2_hz,
            )
        )

    @mcp.tool()
    def scope_fft_config(
        source: int | None = None,
        window: str | None = None,
        split: bool | None = None,
        unit: str | None = None,
        hscale_hz: float | None = None,
        hcenter_hz: float | None = None,
        mode: str | None = None,
    ) -> dict:
        """配置 MATH FFT。

        Args:
            source: 1..4。
            window: RECT/BLACKMAN/HANN/HAMMING/FLATTOP/TRIANGLE。
            split: 是否半屏显示。
            unit: VRMS / DB。
            hscale_hz: 频率轴档位 Hz。
            hcenter_hz: 中心频率 Hz。
            mode: TRACE / MEMORY。
        """
        return call(
            lambda scope: scope.configure_fft(
                source=source,
                window=window,
                split=split,
                unit=unit,
                hscale_hz=hscale_hz,
                hcenter_hz=hcenter_hz,
                mode=mode,
            )
        )

    @mcp.tool()
    def scope_math_status() -> dict:
        """回读 MATH 和 FFT 全部设置。"""
        return call(lambda scope: scope.math_status())

    @mcp.tool()
    def scope_math_option_status() -> dict:
        """读取 MATH 运算窗口、逻辑灵敏度、阈值和复合运算内层参数。"""
        return call(lambda scope: scope.math_option_status())

    @mcp.tool()
    def scope_math_option_config(
        start: int | None = None,
        end: int | None = None,
        invert: bool | None = None,
        sensitivity: float | None = None,
        distance: int | None = None,
        auto_scale: bool | None = None,
        threshold1_v: float | None = None,
        threshold2_v: float | None = None,
        fx_source1: int | str | None = None,
        fx_source2: int | str | None = None,
        fx_operator: str | None = None,
    ) -> dict:
        """配置 MATH 运算窗口（0..1199）、逻辑灵敏度（0..0.96 div）、
        微分窗口（3..201）、自动缩放、逻辑阈值和复合运算内层 ADD/SUBT/MULT/DIV。"""
        return call(
            lambda scope: scope.configure_math_option(
                start=start,
                end=end,
                invert=invert,
                sensitivity=sensitivity,
                distance=distance,
                auto_scale=auto_scale,
                threshold1_v=threshold1_v,
                threshold2_v=threshold2_v,
                fx_source1=fx_source1,
                fx_source2=fx_source2,
                fx_operator=fx_operator,
            )
        )

    # -- display / cursor --------------------------------------------------

    @mcp.tool()
    def scope_display_config(
        type: str | None = None,
        grid: str | None = None,
        persistence: str | None = None,
        wave_brightness: int | None = None,
        grid_brightness: int | None = None,
        clear: bool = False,
    ) -> dict:
        """配置显示方式、网格、余晖、亮度和清屏。"""
        return call(
            lambda scope: scope.configure_display(
                type=type,
                grid=grid,
                persistence=persistence,
                wave_brightness=wave_brightness,
                grid_brightness=grid_brightness,
                clear=clear,
            )
        )

    @mcp.tool()
    def scope_cursor_manual(
        mode: str | None = None,
        cursor_type: str | None = None,
        source: int | None = None,
        x_unit: str | None = None,
        y_unit: str | None = None,
        ax: int | None = None,
        bx: int | None = None,
        ay: int | None = None,
        by: int | None = None,
    ) -> dict:
        """设置手动光标并回读测量值。

        Args:
            mode: OFF/MANUAL/TRACK/AUTO/XY。
            cursor_type: X / Y。
            source: 1..4。
            x_unit: S / HZ / DEGREE / PERCENT。
            y_unit: SOURCE / PERCENT。
            ax/bx: 光标 A/B 的水平像素 5..594。
            ay/by: 光标 A/B 的垂直像素 5..394。
        """
        return call(
            lambda scope: scope.configure_manual_cursor(
                mode=mode,
                cursor_type=cursor_type,
                source=source,
                x_unit=x_unit,
                y_unit=y_unit,
                ax=ax,
                bx=bx,
                ay=ay,
                by=by,
            )
        )

    @mcp.tool()
    def scope_cursor_status() -> dict:
        """回读手动/TRACK/AUTO/XY 光标状态与测量值。"""
        def operation(scope: DS1104Z) -> dict:
            result = scope.cursor_status()
            result["track"] = scope.cursor_track_status()
            result["auto"] = scope.cursor_auto_status()
            result["xy"] = scope.cursor_xy_status()
            return result

        return call(operation)

    @mcp.tool()
    def scope_cursor_track(
        source1: int | str | None = None,
        source2: int | str | None = None,
        ax: int | None = None,
        bx: int | None = None,
    ) -> dict:
        """TRACK 光标：设置 A/B 光标源与水平位置（5..594 像素）。"""
        return call(
            lambda scope: scope.configure_cursor_track(
                source1=source1, source2=source2, ax=ax, bx=bx
            )
        )

    @mcp.tool()
    def scope_cursor_auto(item: str | None = None) -> dict:
        """AUTO 光标：选择测量项 OFF/ITEM1..ITEM5（CURSOR:MODE 会切到 AUTO）。"""
        return call(lambda scope: scope.configure_cursor_auto(item=item))

    @mcp.tool()
    def scope_cursor_xy(
        ax: int | None = None,
        bx: int | None = None,
        ay: int | None = None,
        by: int | None = None,
    ) -> dict:
        """XY 光标：设置 A/B 光标位置（5..394 像素，需 XY 时基）。"""
        return call(
            lambda scope: scope.configure_cursor_xy(ax=ax, bx=bx, ay=ay, by=by)
        )

    # -- mask / reference --------------------------------------------------

    @mcp.tool()
    def scope_mask_status() -> dict:
        """读取通过/失败模板测试状态与通过、失败、总帧数。"""
        return call(lambda scope: scope.mask_status())

    @mcp.tool()
    def scope_mask_config(
        enable: bool | None = None,
        source: int | str | None = None,
        operate: str | None = None,
        message_display: bool | None = None,
        stop_on_fail: bool | None = None,
        fail_beep: bool | None = None,
        x_div: float | None = None,
        y_div: float | None = None,
        create: bool = False,
        reset: bool = False,
    ) -> dict:
        """配置 MASK 通过/失败测试。

        x_div 0.02..4 step 0.02；y_div 0.04..5.12 step 0.04；
        create 用当前 X/Y 生成模板；reset 清零通过/失败计数。
        """
        return call(
            lambda scope: scope.configure_mask(
                enable=enable,
                source=source,
                operate=operate,
                message_display=message_display,
                stop_on_fail=stop_on_fail,
                fail_beep=fail_beep,
                x_div=x_div,
                y_div=y_div,
                create=create,
                reset=reset,
            )
        )

    @mcp.tool()
    def scope_reference_status(reference: int | None = None) -> dict:
        """读取 REF 参考波形状态；reference 为空时读 1..10 全部。"""
        return call(lambda scope: scope.reference_status(reference))

    @mcp.tool()
    def scope_reference_config(
        reference: int = 1,
        display: bool | None = None,
        enable: bool | None = None,
        source: int | str | None = None,
        vscale: float | None = None,
        voffset: float | None = None,
        color: str | None = None,
        save: bool = False,
        reset: bool = False,
        current: bool = False,
    ) -> dict:
        """配置 REF 参考波形：显示/使能/源/垂直档位/偏移/颜色/保存/复位。"""
        return call(
            lambda scope: scope.configure_reference(
                reference=reference,
                display=display,
                enable=enable,
                source=source,
                vscale=vscale,
                voffset=voffset,
                color=color,
                save=save,
                reset=reset,
                current=current,
            )
        )

    # -- capture / storage -------------------------------------------------

    # -- logic analyzer / digital channels ---------------------------------

    @mcp.tool()
    def scope_la_status() -> dict:
        """读取逻辑分析仪 (LA) 状态。

        返回 LA 开关、显示大小、活动通道、POD1/POD2 阈值、D0..D15
        的显示/标签/位置。D0-D7 与 CH4 互斥，D8-D15 与 CH3 互斥。
        """
        return call(lambda scope: scope.la_status())

    @mcp.tool()
    def scope_la_config(
        state: bool | None = None,
        size: str | None = None,
        autosort: bool | None = None,
        active: str | None = None,
        pod1_threshold_v: float | None = None,
        pod2_threshold_v: float | None = None,
        tcal_s: float | None = None,
    ) -> dict:
        """配置逻辑分析仪。

        Args:
            state: 开/关 LA。
            size: SMALL（最多 16 路）或 LARGE（最多 8 路）。
            autosort: True=D0..D15 从上到下，False=D15..D0。
            active: 当前活动通道 D0..D15、GROUP1..4 或 NONE。
            pod1_threshold_v: D0-D7 阈值，-15..15 V。
            pod2_threshold_v: D8-D15 阈值，-15..15 V。
            tcal_s: 数字通道延迟校准，-100..100 ns。
        """
        return call(
            lambda scope: scope.configure_la(
                state=state,
                size=size,
                autosort=autosort,
                active=active,
                pod1_threshold_v=pod1_threshold_v,
                pod2_threshold_v=pod2_threshold_v,
                tcal_s=tcal_s,
            )
        )

    @mcp.tool()
    def scope_digital_channel_config(
        channels: list[int] | None = None,
        display: bool | None = None,
        label: str | None = None,
        position: int | None = None,
    ) -> dict:
        """配置数字通道（D0..D15）。

        channels 为 0..15 列表；同时设置所有列出的通道。
        注意：开启 D0-D7 会自动关闭 CH4，开启 D8-D15 会自动关闭 CH3。
        """
        targets = channels if channels else list(range(16))
        results = call(
            lambda scope: [
                scope.configure_digital_channel(
                    number,
                    display=display,
                    label=label,
                    position=position,
                )
                for number in targets
            ]
        )
        return {"ok": True, "channels": results}

    @mcp.tool()
    def scope_digital_capture(
        source: str = "D0",
        sources: list[str] | None = None,
        start: int | None = None,
        stop: int | None = None,
        max_points: int | None = None,
        chunk_points: int | None = None,
        acquire: bool = False,
        wait_timeout: float = 10.0,
        save_csv: bool = False,
        preview_points: int = 500,
        include_preview: bool = True,
        note: str | None = None,
    ) -> dict:
        """采集数字通道深存储（RAW），每个采样点 8 路位图。

        RPL1116 的 16 路分成两组：D0-D7（POD1）和 D8-D15（POD2），
        一次 RAW 传输只能返回当前组的一个字节/采样点，因此：
        - 默认 `source="D0"` 只读 D0-D7 组；
        - 传 `sources=["D0","D8"]` 可在同一次 STOP/触发快照中先后读两组，
          返回两个 capture（各 8 路）；两组都开时存储深度最高 12 Mpts。
        完整位图保存为 bitmap.npy，返回各通道占空比/边沿统计、前 20 点
        和抽取预览。导出 HTML 时把两个 capture_id 一起传入即可看到 16 lane。

        Args:
            source: D0..D15；单独读取时决定读哪一组。
            sources: 可选，最多两个源，每组一个；例如 ["D0","D8"]。
            start/stop/max_points/chunk_points: 同 scope_capture。
            acquire: 是否先单次触发再读；否则直接停止当前采集。
            save_csv: 是否生成逐点 CSV（时间 + 8 路 0/1）。
            note: 元数据备注。
        """
        request = DigitalCaptureRequest(
            source=source,
            sources=sources,
            start=start,
            stop=stop,
            max_points=max_points,
            chunk_points=chunk_points,
            acquire=acquire,
            wait_timeout=wait_timeout,
            save_csv=save_csv,
            preview_points=preview_points,
            include_preview=include_preview,
            note=note,
        )
        return call(
            lambda scope: capture_digital(
                scope, context.store, request, log=logger.info
            )
        )

    # -- serial decoding ---------------------------------------------------

    @mcp.tool()
    def scope_decoder_status(decoder: int = 1) -> dict:
        """读取解码器 1/2 的模式、显示、格式、位置和当前协议参数。"""
        return call(lambda scope: scope.decoder_status(decoder))

    @mcp.tool()
    def scope_decoder_config(
        decoder: int = 1,
        mode: str | None = None,
        display: bool | None = None,
        format: str | None = None,
        position: int | None = None,
        threshold_auto: bool | None = None,
        params: dict | None = None,
    ) -> dict:
        """配置串行解码（PAR/UART/IIC/SPI）。

        命令封装完整；UART/IIC 硬件解码已真机验证，PAR/SPI 硬件解码
        暂标记为未验证（需要并行总线或 CS/MISO 接线）。

        params 示例：
          UART: {"tx":"D0","rx":"D1","baud":115200,"parity":"NONE","stop":1,"width":8}
          IIC:  {"clk":"D0","data":"D1","address":80}
          SPI:  {"clk":"D0","miso":"D1","mosi":"D2","cs":"D3","mode":"CS","width":8}
          PAR:  {"clk":"D0","edge":"POS","width":8,"source":"D1"}
        """
        return call(
            lambda scope: scope.configure_decoder(
                decoder,
                mode=mode,
                display=display,
                format=format,
                position=position,
                threshold_auto=threshold_auto,
                params=params,
            )
        )

    @mcp.tool()
    def scope_event_table_status(decoder: int = 1) -> dict:
        """读取解码事件表状态（显示/格式/视图/列/行/排序）。"""
        return call(lambda scope: scope.event_table_status(decoder))

    @mcp.tool()
    def scope_event_table_config(
        decoder: int = 1,
        display: bool | None = None,
        format: str | None = None,
        view: str | None = None,
        column: str | None = None,
        row: int | None = None,
        sort: str | None = None,
    ) -> dict:
        """配置解码事件表；需要对应解码器已开启。"""
        return call(
            lambda scope: scope.configure_event_table(
                decoder,
                display=display,
                format=format,
                view=view,
                column=column,
                row=row,
                sort=sort,
            )
        )

    @mcp.tool()
    def scope_event_table_data(decoder: int = 1) -> dict:
        """读取事件表 TMC 数据块，返回文本与十六进制预览。"""
        return call(lambda scope: scope.event_table_data(decoder))

    @mcp.tool()
    def scope_software_decode(
        protocol: str,
        capture_ids: list[str],
        baud: float = 115200.0,
        data_bits: int = 8,
        parity: str = "NONE",
        stop_bits: float = 1.0,
        polarity: str = "NORMAL",
        address_bits: int = 7,
        cpol: int = 0,
        cpha: int = 0,
        bit_order: str = "MSB",
        word_bits: int = 8,
        cs_active_low: bool = True,
        threshold: float | None = None,
        max_events: int = 100_000,
        spi_roles: list[str] | None = None,
        thresholds: list[float] | None = None,
        start: int | None = None,
        stop: int | None = None,
    ) -> dict:
        """用 RAW 采样点在软件里解码 UART/I2C/SPI，不依赖示波器选件。

        capture_ids：UART 1 个（TX）；I2C 2 个（SCL,SDA）；SPI 2..4 个
        （SCLK,MOSI[,MISO[,CS]]）。这些 capture 应来自同一次多通道采集。
        也支持数字采集：每个 capture 按其 source（Dn）提取 0/1 逻辑电平，
        不能与模拟采集混用；数字采集不需要 threshold/thresholds。
        SPI 可用 spi_roles 显式命名每个 capture（SCLK/MOSI/MISO/CS），
        例如三通道 SCLK,MOSI,CS 时避免被当成 MISO。
        thresholds 与 capture_ids 一一对应，可给每个信号独立阈值；
        start/stop 是 0 基采样点区间（stop 不含），用于只解深存储的一段。
        """
        return execute_software_decode(
            context.store,
            SoftwareDecodeRequest(
                protocol=protocol,
                capture_ids=capture_ids,
                baud=baud,
                data_bits=data_bits,
                parity=parity,
                stop_bits=stop_bits,
                polarity=polarity,
                address_bits=address_bits,
                cpol=cpol,
                cpha=cpha,
                bit_order=bit_order,
                word_bits=word_bits,
                cs_active_low=cs_active_low,
                threshold=threshold,
                max_events=max_events,
                spi_roles=spi_roles,
                thresholds=thresholds,
                start=start,
                stop=stop,
            ),
        )

    @mcp.tool()
    def scope_capture(
        channels: list[int] | None = None,
        channel: int = 1,
        mode: str = "RAW",
        data_format: str = "BYTE",
        start: int | None = None,
        stop: int | None = None,
        max_points: int | None = None,
        chunk_points: int | None = None,
        retries: int = 2,
        acquire: bool = False,
        wait_timeout: float = 10.0,
        save_csv: bool = False,
        analyze: bool = False,
        analysis_operations: str = ",".join(DEFAULT_OPERATIONS),
        preview_points: int = 500,
        include_preview: bool = True,
        note: str | None = None,
    ) -> dict:
        """采集波形并保存每一个采样点。

        默认 RAW 模式读取当前存储深度的全部点。单通道 24 Mpts 时 BYTE
        完整传输通常需要数十秒。RAW 读取会自动停止采集；acquire=true
        时先发 :SING 并等待触发完成。

        Args:
            channels: 通道列表，例如 [1,2]；给出时覆盖 channel。
            channel: 单通道号 1..4。
            mode: RAW（深存储）/ NORMAL（屏幕 1200 点）/ MAX。
            data_format: BYTE（8 位，最快）/ WORD / ASCII。
            start: 起始点（1 基），默认 1。
            stop: 结束点（含），默认当前存储深度。
            max_points: 最多读取点数，默认全部。
            chunk_points: 每块点数；默认按官方上限（BYTE 250k/WORD 125k/ASCII 15.6k）。
                          仅用于排障，设置过大会被自动截到上限。
            retries: 单块长度不符时的重试次数。
            acquire: 是否先单次触发并等待完成。
            wait_timeout: 等待触发秒数。
            save_csv: 是否立即生成 CSV（大文件较慢）。
            analyze: 是否对每个通道运行分析。
            analysis_operations: 逗号分隔分析项；见 scope_analyze_capture。
            preview_points: 预览点数上限。
            include_preview: 是否返回抽取预览。
            note: 写入元数据的备注。

        Returns:
            {"ok": true, "group_id": "...", "captures": [{capture_id, stats,
             first_samples, preview, files, analysis?}...]}
        """
        request = CaptureRequest(
            channels=channels,
            channel=channel,
            mode=mode,
            data_format=data_format,
            start=start,
            stop=stop,
            max_points=max_points,
            chunk_points=chunk_points,
            retries=retries,
            acquire=acquire,
            wait_timeout=wait_timeout,
            save_csv=save_csv,
            analyze=analyze,
            analysis_operations=analysis_operations,
            preview_points=preview_points,
            include_preview=include_preview,
            note=note,
        )
        return call(
            lambda scope: execute_capture(
                scope, context.store, request, log=logger.info
            )
        )

    @mcp.tool()
    def scope_list_captures(limit: int = 50, group_id: str | None = None) -> dict:
        """列出已保存的采集（按时间倒序）。"""
        return context.store.list(limit=limit, group_id=group_id)

    @mcp.tool()
    def scope_get_capture(capture_id: str) -> dict:
        """读取一次采集的元数据、统计量和文件路径。"""
        return context.store.get(capture_id)

    @mcp.tool()
    def scope_read_capture(
        capture_id: str,
        start: int = 0,
        count: int = 100,
        include_time: bool = True,
        include_codes: bool = True,
    ) -> dict:
        """从已保存的采集读取任意一段逐点数据。

        Args:
            capture_id: scope_capture 返回的 capture_id。
            start: 0 基偏移。
            count: 点数，单次最多 10000；完整数据在 .npy/CSV 中。
            include_time: 是否返回时间轴。
            include_codes: 是否返回原始 ADC 码。
        """
        if count < 1:
            raise ValidationError("count 必须大于 0")
        if count > 10_000:
            raise ValidationError("单次最多返回 10000 点；完整数据请读取 .npy 或 CSV")
        return context.store.read_slice(
            capture_id,
            start=start,
            count=count,
            include_time=include_time,
            include_codes=include_codes,
        )

    @mcp.tool()
    def scope_analyze_capture(
        capture_id: str,
        operations: str = ",".join(DEFAULT_OPERATIONS),
        fft_points: int = 262_144,
        max_peaks: int = 5,
    ) -> dict:
        """对已保存的采集做时域/频域分析。

        Args:
            capture_id: 采集 ID。
            operations: 逗号分隔，支持 stats/edges/frequency/duty_cycle/
                        rise_fall/overshoot/fft/histogram。
            fft_points: FFT 使用的样本数（从开头取）。
            max_peaks: FFT 返回的峰值数量。
        """
        meta = context.store.get(capture_id)
        if meta.get("kind") in ("digital-record", "analog-record"):
            raise ValidationError(
                "帧栈请用 scope_read_recorded_frame；scope_analyze_capture "
                "只分析单次模拟采集"
            )
        if meta.get("kind") == "digital":
            raise ValidationError(
                "数字采集请用 scope_digital_events / scope_compare_edges；"
                "scope_analyze_capture 只分析模拟波形"
            )
        waveform = context.store.load_waveform(capture_id)
        analysis = analyze_waveform(
            waveform,
            operations,
            fft_points=fft_points,
            max_peaks=max_peaks,
        )
        path = context.store.save_analysis(capture_id, analysis)
        analysis["analysis_json"] = path
        return analysis

    @mcp.tool()
    def scope_export_capture(capture_id: str) -> dict:
        """把采集导出为 CSV（列：index,time_s,voltage_v,code）。"""
        return context.store.export_csv(capture_id)

    @mcp.tool()
    def scope_export_html(
        capture_ids: list[str],
        output_path: str | None = None,
        title: str = "DS1104Z-Plus waveform",
        max_points: int = 50_000,
        max_transitions: int = 100_000,
    ) -> dict:
        """把模拟或数字采集导出为自包含交互式 HTML。

        模拟：缩放/平移/光标/min-max 包络；数字：跳变 RLE、D0..D15 与总线 lane；
        模拟+数字混合：自动生成共享时间轴的 overlay 查看器。
        单次最多模拟 4 个、数字 2 个、混合 6 个不同 capture；重复 id 自动去重。
        """
        return export_capture_html(
            context.store,
            capture_ids,
            output_path,
            title=title,
            max_points=max_points,
            max_transitions=max_transitions,
        )

    @mcp.tool()
    def scope_digital_events(
        capture_id: str | None = None,
        capture_ids: list[str] | None = None,
        channels: list[int | str] | None = None,
        max_runs: int = 20_000,
        include_bus: bool = True,
    ) -> dict:
        """把数字采集转换为 runs/edges/bus_runs 事件流。

        单个 capture_id 返回 `channels` + `bus`；传 capture_ids
        （例如 [D0 capture_id, D8 capture_id]）可一次合并 D0-D15
        十六路，返回 `channels` + `buses`。channels 最多 16 路且自动去重，
        capture_ids 最多 2 组；一次响应的通道+总线合计 run 数上限 400000，
        超过会要求降低 max_runs。
        """
        if not 1 <= int(max_runs) <= 1_000_000:
            raise ValidationError("max_runs 必须在 1..1000000")
        if channels is not None and len(channels) > 16:
            raise ValidationError("channels 一次最多 16 路（D0..D15）")
        if capture_ids:
            unique_ids = list(dict.fromkeys(str(cid) for cid in capture_ids))
            if len(unique_ids) > 2:
                raise ValidationError(
                    "digital_events 一次最多合并 2 个数字组（D0-D7/D8-D15）"
                )
            waveforms = [context.store.load_digital(cid) for cid in unique_ids]
            return digital_events_multi(
                waveforms,
                channels=channels,
                max_runs=max_runs,
                include_bus=include_bus,
            )
        if not capture_id:
            raise ValidationError("需要 capture_id 或 capture_ids")
        waveform = context.store.load_digital(capture_id)
        return digital_events(
            waveform,
            channels=channels,
            max_runs=max_runs,
            include_bus=include_bus,
        )

    @mcp.tool()
    def scope_compare_edges(
        capture_id: str,
        channel: int | str = "D0",
        reference: list[dict] | None = None,
        tolerance_s: float = 50e-9,
    ) -> dict:
        """把参考边沿序列（RTL 仿真）与数字采集的边沿做匹配比较。

        reference 元素示例：{"t_us": 12.5, "kind": "RISE"} 或
        {"t_s": 1.25e-5, "edge": "FALL"}。
        """
        if not reference:
            raise ValidationError("reference 不能为空")
        if len(reference) > 20_000:
            raise ValidationError("reference 最多 20000 个边沿")
        if not math.isfinite(float(tolerance_s)) or tolerance_s < 0:
            raise ValidationError("tolerance_s 必须是有限的非负数")
        waveform = context.store.load_digital(capture_id)
        events = channel_runs(waveform, channel)
        result = compare_edges(
            reference, events["edges"], tolerance_s=tolerance_s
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
        return result

    @mcp.tool()
    def scope_screenshot(
        output_path: str | None = None,
        image_format: str = "PNG",
        color: bool = True,
        invert: bool = False,
    ) -> Any:
        """截取示波器屏幕并返回图片。

        Args:
            output_path: 可选保存路径；默认 captures/screenshots/。
            image_format: PNG / BMP24 / BMP8 / JPEG / TIFF。
            color: True 彩色，False 灰度。
            invert: 是否反色。
        """
        data = call(
            lambda scope: scope.screenshot(
                image_format=image_format, color=color, invert=invert
            )
        )
        fmt = image_format.strip().upper()
        extension = {"JPEG": "jpg", "TIFF": "tif"}.get(fmt, fmt.lower())
        if output_path:
            path = Path(output_path).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            path = context.settings.capture_dir / "screenshots" / f"screenshot_{stamp}.{extension}"
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        logger.info("screenshot saved: %s (%d bytes)", path, len(data))
        content: list = [TextContent(type="text", text=f"截图已保存: {path} ({len(data)} bytes)")]
        if fmt in ("PNG", "JPEG"):
            content.append(Image(data=data, format="png" if fmt == "PNG" else "jpeg"))
        return content

    # -- system / advanced -------------------------------------------------

    @mcp.tool()
    def scope_system_status() -> dict:
        """读取 IEEE-488 状态字节、系统信息和语言等。"""
        return call(lambda scope: scope.system_status())

    @mcp.tool()
    def scope_self_test() -> dict:
        """执行 *TST? 自检。"""
        return call(lambda scope: scope.self_test())

    @mcp.tool()
    def scope_error_queue(max_errors: int = 20) -> dict:
        """读取并清空示波器 SCPI 错误队列。"""
        return call(lambda scope: scope.error_queue(max_errors=max_errors))

    @mcp.tool()
    def scope_save_setup(output_path: str | None = None) -> dict:
        """把当前设置保存为 .bin（来自 :SYSTem:SETup?）。"""
        def operation(scope: DS1104Z) -> dict:
            data = scope.setup_stream()
            if output_path:
                path = Path(output_path).expanduser().resolve()
                path.parent.mkdir(parents=True, exist_ok=True)
            else:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
                path = context.settings.capture_dir / "setups" / f"setup_{stamp}.bin"
                path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return {"saved": True, "path": str(path), "bytes": len(data)}

        return call(operation)

    @mcp.tool()
    def scope_restore_setup(path: str) -> dict:
        """恢复由 scope_save_setup 保存的设置。

        注意：该功能需在真机上确认固件接受回传的 setup 流。
        """
        def operation(scope: DS1104Z) -> dict:
            setup_path = Path(path).expanduser().resolve()
            data = setup_path.read_bytes()
            scope.restore_setup(data)
            return {"restored": True, "path": str(setup_path), "bytes": len(data)}

        return call(operation)

    @mcp.tool()
    def scope_scpi(command: str, timeout: float = 5.0) -> dict:
        """发送任意文本 SCPI 命令（高级用法）。

        命令头（参数前）包含 "?" 时按查询处理并返回文本；否则只发送不等待响应。
        二进制命令（:WAV:DATA?、:DISP:DATA?、:SYST:SETup?）请使用专用工具。
        """
        text = command.strip()
        upper = text.upper()
        for prefix in (
            ":WAV:DATA?",
            ":WAVEFORM:DATA?",
            ":DISP:DATA?",
            ":DISPLAY:DATA?",
            ":SYST:SETUP?",
            ":SYSTEM:SETUP?",
        ):
            if prefix in upper:
                raise ValidationError(
                    f"{prefix} 返回二进制数据，请使用 scope_capture / scope_screenshot / scope_save_setup"
                )
        return call(
            lambda scope: {
                "command": text,
                "response": (
                    scope.transport.query(text, timeout=timeout)
                    if "?" in text
                    else (scope.transport.write(text) or None)
                ),
            }
        )

    return mcp


def main() -> None:
    settings = Settings.from_env()
    server = build_server(settings)
    server.run()


if __name__ == "__main__":
    main()
