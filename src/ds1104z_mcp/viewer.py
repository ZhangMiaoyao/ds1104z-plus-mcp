"""Self-contained interactive HTML waveform viewer.

Large captures are reduced to a per-bucket min/max envelope so a 24 Mpts
record can be opened in a browser without embedding hundreds of megabytes.
Each analog channel gets its own lane, V/div and vertical offset.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np

from .errors import ValidationError
from .storage import CaptureStore
from .waveform import DigitalWaveform, Waveform

_COLORS = [
    "#ffd400", "#00d7ff", "#ff4fd8", "#7cff5a",
    "#ff8a3d", "#9aa7ff", "#ff5c5c", "#48e0c0",
]


def _envelope(
    waveform: Waveform, max_points: int
) -> tuple[list[float], list[float], list[float]]:
    volts = np.asarray(waveform.volts, dtype=np.float64)
    count = int(volts.size)
    if count == 0:
        return [], [], []
    if count <= max_points:
        t = waveform.time_slice(0, count)
        return (
            [float(x) for x in t],
            [float(x) for x in volts],
            [float(x) for x in volts],
        )
    buckets = max(1, int(max_points) // 2)
    edges = np.linspace(0, count, buckets + 1, dtype=np.int64)
    t_centers: list[float] = []
    vmin: list[float] = []
    vmax: list[float] = []
    for index in range(buckets):
        start = int(edges[index])
        stop = int(edges[index + 1])
        if stop <= start:
            continue
        chunk = volts[start:stop]
        center = (start + stop - 1) // 2
        t_centers.append(waveform.time_at(center))
        vmin.append(float(chunk.min()))
        vmax.append(float(chunk.max()))
    return t_centers, vmin, vmax


def render_waveform_html(
    waveforms: list[Waveform],
    *,
    title: str = "DS1104Z-Plus waveform",
    max_points: int = 50_000,
) -> str:
    if not waveforms:
        raise ValidationError("至少需要一个模拟采集")
    max_points = int(max_points)
    if not 100 <= max_points <= 2_000_000:
        raise ValidationError("max_points 必须在 100..2000000")
    channels = []
    for index, waveform in enumerate(waveforms):
        t, vmin, vmax = _envelope(waveform, max_points)
        channels.append(
            {
                "name": f"CH{waveform.channel}",
                "color": _COLORS[index % len(_COLORS)],
                "t": t,
                "vmin": vmin,
                "vmax": vmax,
            }
        )
    payload = json.dumps({"title": title, "channels": channels}, ensure_ascii=False)
    payload = payload.replace("</", "<\\/")
    return (
        _HTML_TEMPLATE.replace("__DATA__", payload)
        .replace("__COLORS__", json.dumps(_COLORS))
        .replace("__TITLE__", html.escape(title))
    )


def _unique_capture_ids(
    capture_ids: list[str], limit: int, kind: str
) -> list[str]:
    unique = list(dict.fromkeys(str(capture_id) for capture_id in capture_ids))
    if len(unique) > limit:
        raise ValidationError(
            f"{kind} HTML 最多支持 {limit} 个不同采集，收到 {len(unique)} 个；"
            "请先合并通道或分批导出"
        )
    return unique


def export_waveform_html(
    store: CaptureStore,
    capture_ids: list[str],
    output_path: str | Path | None = None,
    *,
    title: str = "DS1104Z-Plus waveform",
    max_points: int = 50_000,
) -> dict:
    capture_ids = _unique_capture_ids(capture_ids, 4, "模拟")
    waveforms: list[Waveform] = []
    for capture_id in capture_ids:
        meta = store.get(capture_id)
        if meta.get("kind") not in (None, "analog"):
            raise ValidationError(
                f"{capture_id} 不是模拟采集（kind={meta.get('kind')}），HTML 查看器暂只支持模拟波形"
            )
        waveforms.append(store.load_waveform(capture_id))
    html_text = render_waveform_html(
        waveforms, title=title, max_points=max_points
    )
    if output_path is None:
        root = store.root
        output_path = root / f"waveform_{len(capture_ids)}ch.html"
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text, encoding="utf-8")
    return {
        "ok": True,
        "html": str(path),
        "bytes": path.stat().st_size,
        "captures": capture_ids,
        "channels": [f"CH{w.channel}" for w in waveforms],
        "points": [w.points for w in waveforms],
        "max_points": max_points,
    }


def _digital_series(
    waveform: DigitalWaveform, max_transitions: int
) -> dict:
    """Convert a digital capture to transitions-only data for the browser.

    A 24 Mpts capture is mostly redundant runs of the same byte. Sending one
    transition list per channel keeps the exported HTML small; the browser
    reconstructs levels from ``initial`` + ``changes``.
    """
    bitmap = np.asarray(waveform.bitmap)
    if bitmap.size == 0:
        raise ValidationError("数字采集没有采样点")
    base = waveform.group_base
    limit = max(1, int(max_transitions))
    channels: list[dict] = []
    for offset in range(8):
        bits = (bitmap >> offset) & 1
        changes = np.flatnonzero(bits[1:] != bits[:-1]) + 1
        name = f"D{base + offset}"
        if changes.size > limit:
            raise ValidationError(
                f"{name} 跳变 {changes.size} 次，超过 max_transitions={limit}；"
                "请改用 scope_digital_events，或截取更短片段后导出"
            )
        channels.append(
            {
                "name": name,
                "initial": int(bits[0]),
                "changes": changes.astype(np.int64).tolist(),
            }
        )
    bus_changes = np.flatnonzero(bitmap[1:] != bitmap[:-1]) + 1
    if bus_changes.size > limit:
        raise ValidationError(
            f"总线跳变 {bus_changes.size} 次，超过 max_transitions={limit}；"
            "请改用 scope_digital_events，或截取更短片段后导出"
        )
    bus = {
        "name": f"BUS D{base}..D{base + 7}",
        "initial": int(bitmap[0]),
        "changes": bus_changes.astype(np.int64).tolist(),
        "values": bitmap[bus_changes].astype(np.int64).tolist(),
    }
    return {
        "name": f"D{base}..D{base + 7}",
        "t0": waveform.time_at(0),
        "xinc": float(waveform.x_increment),
        "points": waveform.points,
        "duration_s": waveform.duration_s,
        "channels": channels,
        "bus": bus,
    }


def render_digital_html(
    waveforms: list[DigitalWaveform],
    *,
    title: str = "DS1104Z-Plus digital",
    max_transitions: int = 100_000,
) -> str:
    if not waveforms:
        raise ValidationError("至少需要一个数字采集")
    max_transitions = int(max_transitions)
    if not 100 <= max_transitions <= 1_000_000:
        raise ValidationError("max_transitions 必须在 100..1000000")
    captures = [_digital_series(waveform, max_transitions) for waveform in waveforms]
    payload = json.dumps(
        {"title": title, "captures": captures},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    return (
        _DIGITAL_HTML_TEMPLATE.replace("__DATA__", payload)
        .replace("__TITLE__", html.escape(title))
    )


def export_digital_html(
    store: CaptureStore,
    capture_ids: list[str],
    output_path: str | Path | None = None,
    *,
    title: str = "DS1104Z-Plus digital",
    max_transitions: int = 100_000,
) -> dict:
    capture_ids = _unique_capture_ids(capture_ids, 2, "数字")
    waveforms: list[DigitalWaveform] = []
    for capture_id in capture_ids:
        meta = store.get(capture_id)
        if meta.get("kind") != "digital":
            raise ValidationError(
                f"{capture_id} 不是数字采集（kind={meta.get('kind')}）"
            )
        waveforms.append(store.load_digital(capture_id))
    html_text = render_digital_html(
        waveforms, title=title, max_transitions=max_transitions
    )
    if output_path is None:
        output_path = store.root / f"digital_{len(capture_ids)}group.html"
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text, encoding="utf-8")
    return {
        "ok": True,
        "html": str(path),
        "bytes": path.stat().st_size,
        "captures": capture_ids,
        "groups": [f"D{w.group_base}..D{w.group_base + 7}" for w in waveforms],
        "channels": [f"D{w.group_base + i}" for w in waveforms for i in range(8)],
        "max_transitions": max_transitions,
    }


def render_mixed_html(
    analog_waveforms: list[Waveform],
    digital_waveforms: list[DigitalWaveform],
    *,
    title: str = "DS1104Z-Plus mixed",
    max_points: int = 50_000,
    max_transitions: int = 100_000,
) -> str:
    if not analog_waveforms or not digital_waveforms:
        raise ValidationError("混合查看器至少需要一个模拟和一个数字采集")
    max_points = int(max_points)
    max_transitions = int(max_transitions)
    if not 100 <= max_points <= 2_000_000:
        raise ValidationError("max_points 必须在 100..2000000")
    if not 100 <= max_transitions <= 1_000_000:
        raise ValidationError("max_transitions 必须在 100..1000000")
    analog = []
    for index, waveform in enumerate(analog_waveforms):
        t, vmin, vmax = _envelope(waveform, max_points)
        analog.append(
            {
                "name": f"CH{waveform.channel}",
                "color": _COLORS[index % len(_COLORS)],
                "t": t,
                "vmin": vmin,
                "vmax": vmax,
            }
        )
    digital = []
    for waveform in digital_waveforms:
        series = _digital_series(waveform, max_transitions)
        digital.append(
            {
                "group": series["name"],
                "t0": series["t0"],
                "xinc": series["xinc"],
                "points": series["points"],
                "channels": series["channels"],
            }
        )
    payload = json.dumps(
        {"title": title, "analog": analog, "digital": digital},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    return (
        _MIXED_HTML_TEMPLATE.replace("__DATA__", payload)
        .replace("__COLORS__", json.dumps(_COLORS))
        .replace("__TITLE__", html.escape(title))
    )


def export_capture_html(
    store: CaptureStore,
    capture_ids: list[str],
    output_path: str | Path | None = None,
    *,
    title: str = "DS1104Z-Plus waveform",
    max_points: int = 50_000,
    max_transitions: int = 100_000,
) -> dict:
    """Export analog, digital, or mixed captures, dispatching on kind."""
    if not capture_ids:
        raise ValidationError("至少指定一个 capture_id")
    capture_ids = _unique_capture_ids(capture_ids, 6, "混合")
    metas = [store.get(capture_id) for capture_id in capture_ids]
    kinds = [meta.get("kind") for meta in metas]
    analog_count = sum(kind in (None, "analog") for kind in kinds)
    digital_count = sum(kind == "digital" for kind in kinds)
    if analog_count > 4:
        raise ValidationError(
            f"混合 HTML 最多支持 4 个模拟采集，收到 {analog_count} 个"
        )
    if digital_count > 2:
        raise ValidationError(
            f"混合 HTML 最多支持 2 个数字采集组，收到 {digital_count} 个"
        )
    digital = [kind == "digital" for kind in kinds]
    if all(digital):
        return export_digital_html(
            store,
            capture_ids,
            output_path,
            title=title,
            max_transitions=max_transitions,
        )
    if not any(digital):
        return export_waveform_html(
            store,
            capture_ids,
            output_path,
            title=title,
            max_points=max_points,
        )

    analog_waveforms: list[Waveform] = []
    digital_waveforms: list[DigitalWaveform] = []
    for capture_id, kind in zip(capture_ids, kinds):
        if kind == "digital":
            digital_waveforms.append(store.load_digital(capture_id))
        elif kind in (None, "analog"):
            analog_waveforms.append(store.load_waveform(capture_id))
        else:
            raise ValidationError(
                f"{capture_id} 是 {kind}，不支持与模拟/数字普通采集混合导出"
            )
    html_text = render_mixed_html(
        analog_waveforms,
        digital_waveforms,
        title=title,
        max_points=max_points,
        max_transitions=max_transitions,
    )
    if output_path is None:
        output_path = (
            store.root
            / f"mixed_{len(analog_waveforms)}a_{len(digital_waveforms)}d.html"
        )
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text, encoding="utf-8")
    return {
        "ok": True,
        "mode": "mixed",
        "html": str(path),
        "bytes": path.stat().st_size,
        "captures": capture_ids,
        "analog_channels": [f"CH{w.channel}" for w in analog_waveforms],
        "digital_groups": [
            f"D{w.group_base}..D{w.group_base + 7}" for w in digital_waveforms
        ],
        "max_points": max_points,
        "max_transitions": max_transitions,
    }


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f131a; color: #e6edf3; font: 13px/1.4 system-ui, sans-serif; }
  header { padding: 10px 14px 4px; display: flex; gap: 18px; align-items: baseline; flex-wrap: wrap; }
  h1 { font-size: 15px; margin: 0 12px 0 0; font-weight: 600; }
  #legend { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .key { display: inline-flex; gap: 6px; align-items: center; background: #161c26; border: 1px solid #263041; border-radius: 5px; padding: 3px 6px; }
  .swatch { width: 10px; height: 10px; border-radius: 2px; display: inline-block; }
  .key select, .key input { background: #0f131a; color: #dbe4ef; border: 1px solid #334155; border-radius: 4px; font: inherit; font-size: 11px; padding: 1px 3px; }
  .key input { width: 62px; }
  #bar { display: flex; gap: 8px; padding: 4px 14px 8px; align-items: center; }
  button { background: #1c2634; color: #dbe4ef; border: 1px solid #334155; border-radius: 4px; padding: 3px 9px; font: inherit; cursor: pointer; }
  button:hover { background: #243247; }
  canvas { display: block; width: 100%; height: clamp(320px, calc(100vh - 190px), 720px); cursor: crosshair; }
  #readout { padding: 4px 14px; font-variant-numeric: tabular-nums; color: #b8c4d4; min-height: 20px; }
  #hint { color: #7f8da0; padding: 0 14px 12px; }
</style>
</head>
<body>
<header><h1 id="title"></h1><div id="legend"></div></header>
<div id="bar">
  <button id="fit">适应窗口</button>
  <button id="png">导出 PNG</button>
  <span id="info" style="color:#7f8da0"></span>
</div>
<canvas id="plot"></canvas>
<div id="readout">滚轮缩放，拖拽平移，双击复位；移动鼠标读取光标处数值。</div>
<div id="hint">每个通道独立 V/div 与偏移；大采集使用 min/max 包络抽取，完整采样点在 .npy/CSV 中。</div>
<script>
const DATA = __DATA__;
const colors = __COLORS__;
const canvas = document.getElementById('plot');
const ctx = canvas.getContext('2d');
const legend = document.getElementById('legend');
document.getElementById('title').textContent = DATA.title;
document.getElementById('info').textContent = DATA.channels.map(c => c.name + ':' + c.t.length + ' pts').join('  ');
let x0 = 0, x1 = 1, dragging = false, dragX = 0, dragView = null, mouseX = null;
const VDIVS = [0.001,0.002,0.005,0.01,0.02,0.05,0.1,0.2,0.5,1,2,5,10,20,50,100];
function niceVdiv(range) {
  const target = Math.max(1e-6, range / 6);
  for (const v of VDIVS) if (v >= target) return v;
  return VDIVS[VDIVS.length - 1];
}
function chMinMax(ch) {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < ch.vmin.length; i++) { lo = Math.min(lo, ch.vmin[i]); hi = Math.max(hi, ch.vmax[i]); }
  if (!isFinite(lo)) { lo = -1; hi = 1; }
  if (hi === lo) { hi = lo + 1; lo -= 1; }
  return [lo, hi];
}
const state = DATA.channels.map((ch, i) => {
  const [lo, hi] = chMinMax(ch);
  return { ...ch, visible: true, vdiv: niceVdiv(hi - lo), offset: (lo + hi) / 2, color: ch.color || colors[i % colors.length] };
});
function buildControls() {
  legend.innerHTML = '';
  for (const ch of state) {
    const el = document.createElement('span');
    el.className = 'key';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = ch.visible;
    cb.onchange = () => { ch.visible = cb.checked; draw(); };
    const sw = document.createElement('i'); sw.className = 'swatch'; sw.style.background = ch.color;
    const name = document.createElement('span'); name.textContent = ch.name; name.style.color = ch.color;
    const sel = document.createElement('select');
    for (const v of VDIVS) {
      const o = document.createElement('option'); o.value = v;
      o.textContent = (v >= 1 ? v + ' V' : (v * 1000) + ' mV');
      if (Math.abs(v - ch.vdiv) < 1e-12) o.selected = true;
      sel.appendChild(o);
    }
    sel.title = 'V/div'; sel.onchange = () => { ch.vdiv = parseFloat(sel.value); draw(); };
    const off = document.createElement('input'); off.type = 'number'; off.step = 'any'; off.value = ch.offset; off.title = '垂直偏移 V';
    off.onchange = () => { ch.offset = parseFloat(off.value); draw(); };
    el.append(cb, sw, name, sel, off);
    legend.appendChild(el);
  }
}
function fit() {
  let lo = Infinity, hi = -Infinity;
  for (const ch of state) for (const t of ch.t) { lo = Math.min(lo, t); hi = Math.max(hi, t); }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (hi <= lo) hi = lo + 1e-9;
  x0 = lo; x1 = hi; draw();
}
function fmtTime(t) {
  const a = Math.abs(t);
  if (a < 1e-6) return (t * 1e9).toFixed(2) + ' ns';
  if (a < 1e-3) return (t * 1e6).toFixed(3) + ' µs';
  if (a < 1) return (t * 1e3).toFixed(3) + ' ms';
  return t.toFixed(6) + ' s';
}
function fmtVolt(v) {
  const a = Math.abs(v);
  if (a < 1e-3) return (v * 1e6).toFixed(1) + ' µV';
  if (a < 1) return (v * 1e3).toFixed(2) + ' mV';
  return v.toFixed(4) + ' V';
}
function nearest(ch, t) {
  if (!ch.t.length) return null;
  let lo = 0, hi = ch.t.length - 1;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (ch.t[mid] < t) lo = mid + 1; else hi = mid; }
  return { i: Math.max(0, Math.min(ch.t.length - 1, lo)) };
}
function draw() {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = Math.max(1, w * dpr); canvas.height = Math.max(1, h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const rect = { x: 72, y: 14, w: w - 88, h: h - 50 };
  ctx.fillStyle = '#0f131a'; ctx.fillRect(0, 0, w, h);
  const visible = state.filter(c => c.visible);
  if (!visible.length) {
    ctx.fillStyle = '#7f8da0'; ctx.font = '13px system-ui'; ctx.fillText('所有通道已隐藏', rect.x, rect.y + 20); return;
  }
  const laneH = rect.h / visible.length;
  ctx.strokeStyle = '#263041'; ctx.lineWidth = 1;
  ctx.fillStyle = '#7f8da0'; ctx.font = '11px system-ui';
  for (let i = 0; i <= 10; i++) {
    const x = rect.x + rect.w * i / 10;
    ctx.beginPath(); ctx.moveTo(x, rect.y); ctx.lineTo(x, rect.y + rect.h); ctx.stroke();
    ctx.fillText(fmtTime(x0 + (x1 - x0) * i / 10), x - 18, rect.y + rect.h + 18);
  }
  visible.forEach((ch, lane) => {
    const top = rect.y + lane * laneH;
    const bottom = top + laneH;
    ctx.fillStyle = ch.color + '12';
    ctx.fillRect(rect.x, top, rect.w, laneH);
    for (let k = 0; k <= 8; k++) {
      const y = top + laneH * k / 8;
      ctx.strokeStyle = '#1b2430';
      ctx.beginPath(); ctx.moveTo(rect.x, y); ctx.lineTo(rect.x + rect.w, y); ctx.stroke();
      if (k % 2 === 0) {
        ctx.fillStyle = '#78879a';
        ctx.fillText(fmtVolt(ch.offset + ch.vdiv * (4 - k)), 4, y + 4);
      }
    }
    ctx.fillStyle = ch.color; ctx.font = '12px system-ui';
    ctx.fillText(ch.name + '  ' + (ch.vdiv >= 1 ? ch.vdiv + ' V/div' : (ch.vdiv * 1000) + ' mV/div'), rect.x + 6, top + 14);
    const yOf = v => bottom - ((v - (ch.offset - 4 * ch.vdiv)) / (8 * ch.vdiv)) * laneH;
    ctx.save(); ctx.beginPath(); ctx.rect(rect.x, top, rect.w, laneH); ctx.clip();
    ctx.strokeStyle = ch.color; ctx.lineWidth = 1.2;
    ctx.beginPath(); let started = false;
    for (let i = 0; i < ch.t.length; i++) {
      const t = ch.t[i]; if (t < x0 || t > x1) continue;
      const px = rect.x + (t - x0) / (x1 - x0) * rect.w;
      const py = yOf(ch.vmax[i]);
      if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
    }
    ctx.stroke();
    let hasBand = false;
    for (let i = 0; i < ch.t.length; i++) if (ch.vmin[i] !== ch.vmax[i]) { hasBand = true; break; }
    if (hasBand) {
      ctx.strokeStyle = ch.color + 'b0'; ctx.beginPath(); started = false;
      for (let i = 0; i < ch.t.length; i++) {
        const t = ch.t[i]; if (t < x0 || t > x1) continue;
        const px = rect.x + (t - x0) / (x1 - x0) * rect.w;
        const py = yOf(ch.vmin[i]);
        if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
      }
      ctx.stroke();
    }
    ctx.restore();
    ctx.strokeStyle = '#334155'; ctx.beginPath(); ctx.moveTo(rect.x, bottom); ctx.lineTo(rect.x + rect.w, bottom); ctx.stroke();
  });
  if (x0 <= 0 && 0 <= x1) {
    const tx = rect.x + (0 - x0) / (x1 - x0) * rect.w;
    ctx.strokeStyle = '#ff5c5c'; ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(tx, rect.y); ctx.lineTo(tx, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = '#ff5c5c'; ctx.font = '11px system-ui'; ctx.fillText('T', tx + 3, rect.y + 12);
  }
  if (mouseX !== null && mouseX >= rect.x && mouseX <= rect.x + rect.w) {
    ctx.strokeStyle = '#a8b3c4'; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(mouseX, rect.y); ctx.lineTo(mouseX, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
  }
}
function readoutAt(px) {
  const rect = { x: 72, y: 14, w: canvas.clientWidth - 88, h: canvas.clientHeight - 50 };
  const t = x0 + (px - rect.x) / rect.w * (x1 - x0);
  const parts = [];
  for (const ch of state) {
    if (!ch.visible) continue;
    const n = nearest(ch, t); if (!n) continue;
    const i = n.i;
    const v = (ch.vmin[i] + ch.vmax[i]) / 2;
    parts.push(ch.name + '=' + fmtVolt(v));
  }
  document.getElementById('readout').textContent = fmtTime(t) + '  ' + parts.join('   ');
}
canvas.addEventListener('mousemove', (e) => {
  const rect = { x: 72, y: 14, w: canvas.clientWidth - 88, h: canvas.clientHeight - 50 };
  mouseX = e.offsetX;
  if (dragging && dragView) {
    const dx = e.offsetX - dragX;
    const dt = dx / rect.w * (dragView.x1 - dragView.x0);
    x0 = dragView.x0 - dt; x1 = dragView.x1 - dt; draw(); readoutAt(e.offsetX); return;
  }
  draw(); readoutAt(e.offsetX);
});
canvas.addEventListener('mousedown', (e) => { dragging = true; dragX = e.offsetX; dragView = { x0, x1 }; });
window.addEventListener('mouseup', () => { dragging = false; dragView = null; });
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const rect = { x: 72, y: 14, w: canvas.clientWidth - 88, h: canvas.clientHeight - 50 };
  const t = x0 + (e.offsetX - rect.x) / rect.w * (x1 - x0);
  const factor = e.deltaY > 0 ? 1.25 : 0.8;
  x0 = t - (t - x0) * factor; x1 = t + (x1 - t) * factor; draw();
}, { passive: false });
canvas.addEventListener('dblclick', fit);
document.getElementById('fit').onclick = fit;
document.getElementById('png').onclick = () => {
  const a = document.createElement('a');
  a.download = (DATA.title || 'waveform').replace(/[^\w.-]+/g, '_') + '.png';
  a.href = canvas.toDataURL('image/png');
  a.click();
};
window.addEventListener('resize', draw);
buildControls();
fit();
</script>
</body>
</html>
"""


_DIGITAL_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f131a; color: #e6edf3; font: 13px/1.4 system-ui, sans-serif; }
  header { padding: 10px 14px 4px; display: flex; gap: 14px; align-items: baseline; flex-wrap: wrap; }
  h1 { font-size: 15px; margin: 0 10px 0 0; font-weight: 600; }
  #legend { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .key { display: inline-flex; gap: 5px; align-items: center; background: #161c26; border: 1px solid #263041; border-radius: 5px; padding: 2px 5px; }
  .key input { margin: 0; }
  .swatch { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
  .group { color: #7f8da0; font-size: 11px; margin-left: 8px; }
  #bar { display: flex; gap: 8px; padding: 4px 14px 8px; align-items: center; }
  button { background: #1c2634; color: #dbe4ef; border: 1px solid #334155; border-radius: 4px; padding: 3px 9px; font: inherit; cursor: pointer; }
  button:hover { background: #243247; }
  canvas { display: block; width: 100%; height: clamp(360px, calc(100vh - 210px), 820px); cursor: crosshair; }
  #readout { padding: 4px 14px; font-variant-numeric: tabular-nums; color: #b8c4d4; min-height: 20px; }
  #hint { color: #7f8da0; padding: 0 14px 12px; }
</style>
</head>
<body>
<header><h1 id="title"></h1><div id="legend"></div></header>
<div id="bar">
  <button id="fit">适应窗口</button>
  <button id="png">导出 PNG</button>
  <span id="info" style="color:#7f8da0"></span>
</div>
<canvas id="plot"></canvas>
<div id="readout">滚轮缩放，拖拽平移，双击复位；移动鼠标读取光标处各通道电平。</div>
<div id="hint">数字波形按跳变（RLE）嵌入；总线 lane 为组内 8 路按位组合，bit7 为组内最高通道。完整位图在 bitmap.npy 中。</div>
<script>
const DATA = __DATA__;
const canvas = document.getElementById('plot');
const ctx = canvas.getContext('2d');
const legend = document.getElementById('legend');
document.getElementById('title').textContent = DATA.title;
document.getElementById('info').textContent = DATA.captures.map(c => c.name + ':' + c.points + ' pts').join('  ');
const COLORS = ['#ffd400','#00d7ff','#ff4fd8','#7cff5a','#ff8a3d','#9aa7ff','#ff5c5c','#48e0c0'];
const state = [];
DATA.captures.forEach((cap, ci) => {
  cap.channels.forEach((ch, i) => {
    state.push({
      name: ch.name, initial: ch.initial, changes: ch.changes, kind: 'bit',
      group: cap.name, t0: cap.t0, xinc: cap.xinc, points: cap.points,
      color: COLORS[(ci * 8 + i) % COLORS.length], visible: true
    });
  });
  state.push({
    name: cap.bus.name, initial: cap.bus.initial, changes: cap.bus.changes,
    values: cap.bus.values, kind: 'bus', group: cap.name, t0: cap.t0,
    xinc: cap.xinc, points: cap.points, color: '#c7d2fe', visible: true
  });
});
let x0 = 0, x1 = 1, dragging = false, dragX = 0, dragView = null, mouseX = null;

function upperBound(arr, v) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] <= v) lo = mid + 1; else hi = mid; }
  return lo;
}
function fmtTime(t) {
  const a = Math.abs(t);
  if (a < 1e-6) return (t * 1e9).toFixed(2) + ' ns';
  if (a < 1e-3) return (t * 1e6).toFixed(3) + ' µs';
  if (a < 1) return (t * 1e3).toFixed(3) + ' ms';
  return t.toFixed(6) + ' s';
}
function levelAt(lane, t) {
  const idx = Math.round((t - lane.t0) / lane.xinc);
  const pos = upperBound(lane.changes, idx);
  if (lane.kind === 'bit') return lane.initial ^ (pos & 1);
  return pos > 0 ? lane.values[pos - 1] : lane.initial;
}
function buildControls() {
  legend.innerHTML = '';
  let lastGroup = null;
  for (const lane of state) {
    if (lane.group !== lastGroup) {
      const g = document.createElement('span');
      g.className = 'group'; g.textContent = lane.group;
      legend.appendChild(g); lastGroup = lane.group;
    }
    const el = document.createElement('span'); el.className = 'key';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = lane.visible;
    cb.onchange = () => { lane.visible = cb.checked; draw(); };
    const sw = document.createElement('i'); sw.className = 'swatch'; sw.style.background = lane.color;
    const name = document.createElement('span'); name.textContent = lane.name; name.style.color = lane.color;
    el.append(cb, sw, name); legend.appendChild(el);
  }
}
function fit() {
  let lo = Infinity, hi = -Infinity;
  for (const lane of state) {
    const end = lane.t0 + Math.max(0, lane.points - 1) * lane.xinc;
    lo = Math.min(lo, lane.t0); hi = Math.max(hi, end);
  }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (hi <= lo) hi = lo + 1e-9;
  x0 = lo; x1 = hi; draw();
}
function drawBit(lane, rect, top, h) {
  const yHigh = top + h * 0.25, yLow = top + h * 0.75;
  const startT = Math.max(x0, lane.t0);
  const endT = Math.min(x1, lane.t0 + (lane.points - 1) * lane.xinc);
  if (endT < startT) return;
  const startIdx = Math.max(0, Math.floor((startT - lane.t0) / lane.xinc));
  const pos = upperBound(lane.changes, startIdx);
  let level = lane.initial ^ (pos & 1);
  const px = rect.x + (startT - x0) / (x1 - x0) * rect.w;
  ctx.beginPath(); ctx.moveTo(px, level ? yHigh : yLow);
  for (let k = pos; k < lane.changes.length; k++) {
    const t = lane.t0 + lane.changes[k] * lane.xinc;
    if (t > x1) break;
    const x = rect.x + (t - x0) / (x1 - x0) * rect.w;
    ctx.lineTo(x, level ? yHigh : yLow);
    level ^= 1;
    ctx.lineTo(x, level ? yHigh : yLow);
  }
  const ex = rect.x + (endT - x0) / (x1 - x0) * rect.w;
  ctx.lineTo(ex, level ? yHigh : yLow);
  ctx.stroke();
}
function drawBus(lane, rect, top, h) {
  const yMid = top + h / 2;
  ctx.beginPath(); ctx.moveTo(rect.x, yMid); ctx.lineTo(rect.x + rect.w, yMid); ctx.stroke();
  const startT = Math.max(x0, lane.t0);
  const endT = Math.min(x1, lane.t0 + (lane.points - 1) * lane.xinc);
  if (endT < startT) return;
  const startIdx = Math.max(0, Math.floor((startT - lane.t0) / lane.xinc));
  const pos = upperBound(lane.changes, startIdx);
  ctx.beginPath();
  for (let k = pos; k < lane.changes.length; k++) {
    const t = lane.t0 + lane.changes[k] * lane.xinc;
    if (t > x1) break;
    const x = rect.x + (t - x0) / (x1 - x0) * rect.w;
    ctx.moveTo(x, yMid - h * 0.18); ctx.lineTo(x, yMid + h * 0.18);
  }
  ctx.stroke();
  const segIndex = pos - 1;
  let segStart = segIndex >= 0 ? lane.t0 + lane.changes[segIndex] * lane.xinc : lane.t0;
  let value = segIndex >= 0 ? lane.values[segIndex] : lane.initial;
  let k = segIndex + 1;
  ctx.font = '10px ui-monospace, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  while (true) {
    const segEnd = k < lane.changes.length ? lane.t0 + lane.changes[k] * lane.xinc : lane.t0 + (lane.points - 1) * lane.xinc;
    const a = Math.max(segStart, x0), b = Math.min(segEnd, x1);
    if (b > a) {
      const ax = rect.x + (a - x0) / (x1 - x0) * rect.w;
      const bx = rect.x + (b - x0) / (x1 - x0) * rect.w;
      if (bx - ax > 22) {
        ctx.fillStyle = lane.color;
        ctx.fillText('0x' + value.toString(16).toUpperCase().padStart(2, '0'), (ax + bx) / 2, yMid);
      }
    }
    if (segEnd >= x1 || k >= lane.changes.length) break;
    segStart = segEnd; value = lane.values[k]; k++;
  }
  ctx.textAlign = 'start'; ctx.textBaseline = 'alphabetic';
}
function draw() {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = Math.max(1, w * dpr); canvas.height = Math.max(1, h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const rect = { x: 64, y: 12, w: w - 78, h: h - 42 };
  ctx.fillStyle = '#0f131a'; ctx.fillRect(0, 0, w, h);
  const visible = state.filter(l => l.visible);
  if (!visible.length) {
    ctx.fillStyle = '#7f8da0'; ctx.font = '13px system-ui';
    ctx.fillText('所有通道已隐藏', rect.x, rect.y + 20); return;
  }
  const laneH = rect.h / visible.length;
  ctx.font = '11px system-ui';
  visible.forEach((lane, i) => {
    const top = rect.y + i * laneH, bottom = top + laneH;
    ctx.fillStyle = i % 2 ? '#121924' : '#0f151e';
    ctx.fillRect(rect.x, top, rect.w, laneH);
    ctx.strokeStyle = '#263041'; ctx.lineWidth = 1;
    for (let k = 0; k <= 10; k++) {
      const x = rect.x + rect.w * k / 10;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
    }
    ctx.fillStyle = lane.color;
    ctx.fillText(lane.name, rect.x + 5, top + 12);
    ctx.strokeStyle = lane.color; ctx.lineWidth = 1.2;
    if (lane.kind === 'bit') drawBit(lane, rect, top, laneH);
    else drawBus(lane, rect, top, laneH);
    ctx.strokeStyle = '#334155'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(rect.x, bottom); ctx.lineTo(rect.x + rect.w, bottom); ctx.stroke();
  });
  ctx.fillStyle = '#7f8da0'; ctx.font = '11px system-ui';
  for (let k = 0; k <= 10; k++) {
    const x = rect.x + rect.w * k / 10;
    ctx.fillText(fmtTime(x0 + (x1 - x0) * k / 10), x - 18, rect.y + rect.h + 18);
  }
  if (x0 <= 0 && 0 <= x1) {
    const tx = rect.x + (0 - x0) / (x1 - x0) * rect.w;
    ctx.strokeStyle = '#ff5c5c'; ctx.setLineDash([5, 4]);
    ctx.beginPath(); ctx.moveTo(tx, rect.y); ctx.lineTo(tx, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = '#ff5c5c'; ctx.font = '11px system-ui'; ctx.fillText('T', tx + 3, rect.y + 12);
  }
  if (mouseX !== null && mouseX >= rect.x && mouseX <= rect.x + rect.w) {
    ctx.strokeStyle = '#a8b3c4'; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(mouseX, rect.y); ctx.lineTo(mouseX, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
  }
}
function readoutAt(px) {
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  const t = x0 + (px - rect.x) / rect.w * (x1 - x0);
  const parts = [];
  for (const lane of state) {
    if (!lane.visible) continue;
    const v = levelAt(lane, t);
    parts.push(lane.name + '=' + (lane.kind === 'bit' ? v : '0x' + v.toString(16).toUpperCase().padStart(2, '0')));
  }
  document.getElementById('readout').textContent = fmtTime(t) + '  ' + parts.join('  ');
}
canvas.addEventListener('mousemove', (e) => {
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  mouseX = e.offsetX;
  if (dragging && dragView) {
    const dx = e.offsetX - dragX;
    const dt = dx / rect.w * (dragView.x1 - dragView.x0);
    x0 = dragView.x0 - dt; x1 = dragView.x1 - dt;
    draw(); readoutAt(e.offsetX); return;
  }
  draw(); readoutAt(e.offsetX);
});
canvas.addEventListener('mousedown', (e) => { dragging = true; dragX = e.offsetX; dragView = { x0, x1 }; });
window.addEventListener('mouseup', () => { dragging = false; dragView = null; });
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  const t = x0 + (e.offsetX - rect.x) / rect.w * (x1 - x0);
  const factor = e.deltaY > 0 ? 1.25 : 0.8;
  x0 = t - (t - x0) * factor; x1 = t + (x1 - t) * factor; draw();
}, { passive: false });
canvas.addEventListener('dblclick', fit);
document.getElementById('fit').onclick = fit;
document.getElementById('png').onclick = () => {
  const a = document.createElement('a');
  a.download = (DATA.title || 'digital').replace(/[^\w.-]+/g, '_') + '.png';
  a.href = canvas.toDataURL('image/png');
  a.click();
};
window.addEventListener('resize', draw);
buildControls();
fit();
</script>
</body>
</html>
"""


_MIXED_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f131a; color: #e6edf3; font: 13px/1.4 system-ui, sans-serif; }
  header { padding: 10px 14px 4px; display: flex; gap: 14px; align-items: baseline; flex-wrap: wrap; }
  h1 { font-size: 15px; margin: 0 10px 0 0; font-weight: 600; }
  #legend { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .key { display: inline-flex; gap: 5px; align-items: center; background: #161c26; border: 1px solid #263041; border-radius: 5px; padding: 2px 5px; }
  .key input { margin: 0; }
  .swatch { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
  .group { color: #7f8da0; font-size: 11px; margin-left: 8px; }
  #bar { display: flex; gap: 8px; padding: 4px 14px 8px; align-items: center; }
  button { background: #1c2634; color: #dbe4ef; border: 1px solid #334155; border-radius: 4px; padding: 3px 9px; font: inherit; cursor: pointer; }
  button:hover { background: #243247; }
  canvas { display: block; width: 100%; height: clamp(420px, calc(100vh - 210px), 900px); cursor: crosshair; }
  #readout { padding: 4px 14px; font-variant-numeric: tabular-nums; color: #b8c4d4; min-height: 20px; }
  #hint { color: #7f8da0; padding: 0 14px 12px; }
</style>
</head>
<body>
<header><h1 id="title"></h1><div id="legend"></div></header>
<div id="bar">
  <button id="fit">适应窗口</button>
  <button id="png">导出 PNG</button>
  <span id="info" style="color:#7f8da0"></span>
</div>
<canvas id="plot"></canvas>
<div id="readout">滚轮缩放，拖拽平移，双击复位；移动鼠标读取光标处模拟/数字值。</div>
<div id="hint">模拟通道自动垂直缩放；数字通道按跳变 RLE 嵌入；模拟与数字共享同一时间轴。</div>
<script>
const DATA = __DATA__;
const COLORS = __COLORS__;
const canvas = document.getElementById('plot');
const ctx = canvas.getContext('2d');
const legend = document.getElementById('legend');
document.getElementById('title').textContent = DATA.title;
document.getElementById('info').textContent =
  DATA.analog.length + ' analog + ' + DATA.digital.reduce((n, c) => n + c.channels.length, 0) + ' digital';
const state = [];
DATA.analog.forEach((ch, i) => state.push({
  ...ch, kind: 'analog', group: 'ANALOG',
  color: ch.color || COLORS[i % COLORS.length], visible: true
}));
DATA.digital.forEach((cap, gi) => cap.channels.forEach((ch, i) => state.push({
  ...ch, kind: 'digital', group: cap.group, t0: cap.t0, xinc: cap.xinc,
  points: cap.points, color: COLORS[(gi * 8 + i) % COLORS.length], visible: true
})));
let x0 = 0, x1 = 1, dragging = false, dragX = 0, dragView = null, mouseX = null;

function lowerBound(arr, v) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] < v) lo = mid + 1; else hi = mid; }
  return lo;
}
function upperBound(arr, v) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] <= v) lo = mid + 1; else hi = mid; }
  return lo;
}
function fmtTime(t) {
  const a = Math.abs(t);
  if (a < 1e-6) return (t * 1e9).toFixed(2) + ' ns';
  if (a < 1e-3) return (t * 1e6).toFixed(3) + ' µs';
  if (a < 1) return (t * 1e3).toFixed(3) + ' ms';
  return t.toFixed(6) + ' s';
}
function fmtVolt(v) {
  const a = Math.abs(v);
  if (a < 1e-3) return (v * 1e6).toFixed(1) + ' µV';
  if (a < 1) return (v * 1e3).toFixed(2) + ' mV';
  return v.toFixed(4) + ' V';
}
function levelAt(lane, t) {
  const idx = Math.round((t - lane.t0) / lane.xinc);
  const pos = upperBound(lane.changes, idx);
  return lane.initial ^ (pos & 1);
}
function fit() {
  let lo = Infinity, hi = -Infinity;
  for (const lane of state) {
    if (lane.kind === 'analog') {
      if (lane.t.length) { lo = Math.min(lo, lane.t[0]); hi = Math.max(hi, lane.t[lane.t.length - 1]); }
    } else {
      lo = Math.min(lo, lane.t0);
      hi = Math.max(hi, lane.t0 + Math.max(0, lane.points - 1) * lane.xinc);
    }
  }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (hi <= lo) hi = lo + 1e-9;
  x0 = lo; x1 = hi; draw();
}
function analogRange(ch) {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < ch.vmin.length; i++) { lo = Math.min(lo, ch.vmin[i]); hi = Math.max(hi, ch.vmax[i]); }
  if (!isFinite(lo)) { lo = -1; hi = 1; }
  const pad = (hi - lo) * 0.05 || 1;
  return [lo - pad, hi + pad];
}
function buildControls() {
  legend.innerHTML = '';
  let lastGroup = null;
  for (const lane of state) {
    if (lane.group !== lastGroup) {
      const g = document.createElement('span');
      g.className = 'group'; g.textContent = lane.group;
      legend.appendChild(g); lastGroup = lane.group;
    }
    const el = document.createElement('span'); el.className = 'key';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = lane.visible;
    cb.onchange = () => { lane.visible = cb.checked; draw(); };
    const sw = document.createElement('i'); sw.className = 'swatch'; sw.style.background = lane.color;
    const name = document.createElement('span'); name.textContent = lane.name; name.style.color = lane.color;
    el.append(cb, sw, name); legend.appendChild(el);
  }
}
function drawAnalog(lane, rect, top, h) {
  const [lo, hi] = analogRange(lane);
  const yOf = value => top + h - ((value - lo) / (hi - lo)) * h;
  ctx.strokeStyle = '#1b2430'; ctx.lineWidth = 1;
  for (let k = 0; k <= 8; k++) {
    const y = top + h * k / 8;
    ctx.beginPath(); ctx.moveTo(rect.x, y); ctx.lineTo(rect.x + rect.w, y); ctx.stroke();
    if (k % 2 === 0) {
      ctx.fillStyle = '#78879a';
      ctx.fillText(fmtVolt(hi - (hi - lo) * k / 8), 4, y + 4);
    }
  }
  ctx.strokeStyle = lane.color; ctx.lineWidth = 1.2;
  ctx.beginPath(); let started = false;
  for (let i = 0; i < lane.t.length; i++) {
    const t = lane.t[i]; if (t < x0 || t > x1) continue;
    const px = rect.x + (t - x0) / (x1 - x0) * rect.w;
    const py = yOf(lane.vmax[i]);
    if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
  }
  ctx.stroke();
  let hasBand = false;
  for (let i = 0; i < lane.t.length; i++) if (lane.vmin[i] !== lane.vmax[i]) { hasBand = true; break; }
  if (hasBand) {
    ctx.strokeStyle = lane.color + 'b0'; ctx.beginPath(); started = false;
    for (let i = 0; i < lane.t.length; i++) {
      const t = lane.t[i]; if (t < x0 || t > x1) continue;
      const px = rect.x + (t - x0) / (x1 - x0) * rect.w;
      const py = yOf(lane.vmin[i]);
      if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
    }
    ctx.stroke();
  }
}
function drawBit(lane, rect, top, h) {
  const yHigh = top + h * 0.25, yLow = top + h * 0.75;
  const startT = Math.max(x0, lane.t0);
  const endT = Math.min(x1, lane.t0 + (lane.points - 1) * lane.xinc);
  if (endT < startT) return;
  const startIdx = Math.max(0, Math.floor((startT - lane.t0) / lane.xinc));
  const pos = upperBound(lane.changes, startIdx);
  let level = lane.initial ^ (pos & 1);
  const px = rect.x + (startT - x0) / (x1 - x0) * rect.w;
  ctx.beginPath(); ctx.moveTo(px, level ? yHigh : yLow);
  for (let k = pos; k < lane.changes.length; k++) {
    const t = lane.t0 + lane.changes[k] * lane.xinc;
    if (t > x1) break;
    const x = rect.x + (t - x0) / (x1 - x0) * rect.w;
    ctx.lineTo(x, level ? yHigh : yLow);
    level ^= 1;
    ctx.lineTo(x, level ? yHigh : yLow);
  }
  const ex = rect.x + (endT - x0) / (x1 - x0) * rect.w;
  ctx.lineTo(ex, level ? yHigh : yLow);
  ctx.stroke();
}
function draw() {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = Math.max(1, w * dpr); canvas.height = Math.max(1, h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const rect = { x: 64, y: 12, w: w - 78, h: h - 42 };
  ctx.fillStyle = '#0f131a'; ctx.fillRect(0, 0, w, h);
  const visible = state.filter(l => l.visible);
  if (!visible.length) {
    ctx.fillStyle = '#7f8da0'; ctx.font = '13px system-ui';
    ctx.fillText('所有通道已隐藏', rect.x, rect.y + 20); return;
  }
  const laneH = rect.h / visible.length;
  ctx.font = '11px system-ui';
  visible.forEach((lane, i) => {
    const top = rect.y + i * laneH, bottom = top + laneH;
    ctx.fillStyle = i % 2 ? '#121924' : '#0f151e';
    ctx.fillRect(rect.x, top, rect.w, laneH);
    ctx.strokeStyle = '#263041'; ctx.lineWidth = 1;
    for (let k = 0; k <= 10; k++) {
      const x = rect.x + rect.w * k / 10;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
    }
    ctx.fillStyle = lane.color;
    ctx.fillText(lane.name, rect.x + 5, top + 12);
    ctx.strokeStyle = lane.color; ctx.lineWidth = 1.2;
    if (lane.kind === 'analog') drawAnalog(lane, rect, top, laneH);
    else drawBit(lane, rect, top, laneH);
    ctx.strokeStyle = '#334155'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(rect.x, bottom); ctx.lineTo(rect.x + rect.w, bottom); ctx.stroke();
  });
  ctx.fillStyle = '#7f8da0'; ctx.font = '11px system-ui';
  for (let k = 0; k <= 10; k++) {
    const x = rect.x + rect.w * k / 10;
    ctx.fillText(fmtTime(x0 + (x1 - x0) * k / 10), x - 18, rect.y + rect.h + 18);
  }
  if (x0 <= 0 && 0 <= x1) {
    const tx = rect.x + (0 - x0) / (x1 - x0) * rect.w;
    ctx.strokeStyle = '#ff5c5c'; ctx.setLineDash([5, 4]);
    ctx.beginPath(); ctx.moveTo(tx, rect.y); ctx.lineTo(tx, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = '#ff5c5c'; ctx.font = '11px system-ui'; ctx.fillText('T', tx + 3, rect.y + 12);
  }
  if (mouseX !== null && mouseX >= rect.x && mouseX <= rect.x + rect.w) {
    ctx.strokeStyle = '#a8b3c4'; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(mouseX, rect.y); ctx.lineTo(mouseX, rect.y + rect.h); ctx.stroke(); ctx.setLineDash([]);
  }
}
function readoutAt(px) {
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  const t = x0 + (px - rect.x) / rect.w * (x1 - x0);
  const parts = [];
  for (const lane of state) {
    if (!lane.visible) continue;
    if (lane.kind === 'analog') {
      if (!lane.t.length) continue;
      let idx = lowerBound(lane.t, t);
      if (idx >= lane.t.length) idx = lane.t.length - 1;
      if (idx > 0 && Math.abs(lane.t[idx - 1] - t) < Math.abs(lane.t[idx] - t)) idx--;
      const v = (lane.vmin[idx] + lane.vmax[idx]) / 2;
      parts.push(lane.name + '=' + fmtVolt(v));
    } else {
      parts.push(lane.name + '=' + levelAt(lane, t));
    }
  }
  document.getElementById('readout').textContent = fmtTime(t) + '  ' + parts.join('  ');
}
canvas.addEventListener('mousemove', (e) => {
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  mouseX = e.offsetX;
  if (dragging && dragView) {
    const dx = e.offsetX - dragX;
    const dt = dx / rect.w * (dragView.x1 - dragView.x0);
    x0 = dragView.x0 - dt; x1 = dragView.x1 - dt;
    draw(); readoutAt(e.offsetX); return;
  }
  draw(); readoutAt(e.offsetX);
});
canvas.addEventListener('mousedown', (e) => { dragging = true; dragX = e.offsetX; dragView = { x0, x1 }; });
window.addEventListener('mouseup', () => { dragging = false; dragView = null; });
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const rect = { x: 64, y: 12, w: canvas.clientWidth - 78, h: canvas.clientHeight - 42 };
  const t = x0 + (e.offsetX - rect.x) / rect.w * (x1 - x0);
  const factor = e.deltaY > 0 ? 1.25 : 0.8;
  x0 = t - (t - x0) * factor; x1 = t + (x1 - t) * factor; draw();
}, { passive: false });
canvas.addEventListener('dblclick', fit);
document.getElementById('fit').onclick = fit;
document.getElementById('png').onclick = () => {
  const a = document.createElement('a');
  a.download = (DATA.title || 'mixed').replace(/[^\w.-]+/g, '_') + '.png';
  a.href = canvas.toDataURL('image/png');
  a.click();
};
window.addEventListener('resize', draw);
buildControls();
fit();
</script>
</body>
</html>
"""
