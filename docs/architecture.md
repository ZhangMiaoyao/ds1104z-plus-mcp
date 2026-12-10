# 架构说明

## 目标

1. 用最少的依赖（纯 socket + NumPy + MCP SDK）把 DS1104Z-Plus 接入 MCP。
2. 读取深存储中的**每一个采样点**，并保证分块、换算、落盘可复现。
3. 把“仪器控制”“波形采集”“分析”“存储”“MCP 展示”分层，便于测试和扩展。
4. mock 与真机走同一条代码路径；没有硬件也能回归。

非目标：不做通用示波器抽象、不做 NI-VISA 后端、不替代仪器面板的校准/固件升级。

## 分层

```
┌────────────────────────────────────────────────────────────┐
│  server.py (FastMCP, 82 tools)      cli.py (argparse)      │
│         └──────────────┬────────────────────┘              │
│                    service.py                              │
│         （采集工作流：停止/触发/逐通道/保存/分析）          │
├────────────────────────────────────────────────────────────┤
│  instrument/（facade + 域模块；system/捕获/跨域协调留 core） │
│  waveform.py（模拟/数字 RAW 读取、前导、换算）               │
│  analysis.py（统计/频率/占空比/边沿/升降/过冲/FFT/直方图）  │
│  protocol_decode.py（模拟/数字采样的 UART/I2C/SPI 软件解码） │
├────────────────────────────────────────────────────────────┤
│  scpi.py（可选 raw socket） / transport_caps.py（能力对象） │
│  vxi11_transport.py（默认）/ usbtmc_transport.py（实验性）  │
│  usb_link.py（USB/LAN 切换）/ discovery.py（/24 扫描）      │
├────────────────────────────────────────────────────────────┤
│  storage.py（每次采集一个目录 + 原子 index.json）           │
│  session.py（单连接 + RLock）                               │
│  config.py / errors.py                                      │
└────────────────────────────────────────────────────────────┘
```

### 各模块职责

| 模块 | 职责 | 不做什么 |
|---|---|---|
| `scpi.py` | 连接、超时、文本行、TMC 块、错误队列 | 不懂仪器语义 |
| `instrument/` | 官方 SCPI 命令、参数校验、回读；`tables.py` 静态表，`helpers.py` 纯函数，`channel.py`/`trigger.py`/`measurement.py`/`display.py`/`decoder.py`/`la.py`/`record.py`/`math.py`/`mask.py`/`reference.py` 域实现；`core.py` 保留 facade、system/capture 与跨域协调 | 不碰文件/分析 |
| `waveform.py` | 模拟/数字 RAW 分块、前导、换算、`Waveform`/`DigitalWaveform` 容器 | 不决定保存位置 |
| `analysis.py` | 从采样点计算统计/频域 | 不访问仪器 |
| `digital_analysis.py` | 数字 runs/edges/bus、参考边沿对比 | 不访问仪器 |
| `protocol_decode.py` | 从模拟 RAW 或数字 bitmap 解码 UART/I2C/SPI；窗口、阈值、SPI 角色 | 不访问仪器 |
| `viewer.py` | 自包含交互式 HTML 查看器（模拟包络 / 数字跳变 RLE） | 不访问仪器 |
| `storage.py` | 目录布局、NPY/CSV/meta、索引 | 不访问仪器 |
| `storage_schema.py` | v1 meta 的 TypedDict/校验/只读兼容 codec | 不改写历史文件 |
| `service.py` | 一次采集的完整流程 | 不做 MCP/CLI 参数解析 |
| `commands.py` | MCP/CLI 共享的 request + execute（高频 workflow） | 不依赖 FastMCP/argparse |
| `usbtmc_transport.py` | 实验性 USBTMC 传输（WinUSB） | 不做仪器语义 |
| `transport_caps.py` | 显式传输能力对象（静态事实 + bench 覆盖），供分块/能力检查 | 不做动态探测或 PnP |
| `usb_link.py` | 软件禁用/启用 USB 设备以切换 USB/LAN | 不访问 SCPI |
| `session.py` | 进程级连接和串行锁 | 不缓存波形 |
| `server.py` | MCP 工具、返回结构、截图内容 | 不实现协议细节 |
| `cli.py` | 命令行参数和 JSON 输出 | 不重复采集逻辑 |

### 传输能力对象

三个传输都提供 `transport.capabilities`（`TransportCapabilities`）：

- `socket`：官方 `WAV_CHUNK_LIMIT`（BYTE 250k / WORD 125k / ASC 15.6k），
  支持截图和错误队列；
- `vxi11`：BYTE 1M（再按采样率应用约 1 ms 的动态上限），支持截图/错误队列；
- `usbtmc`：BYTE/WORD/ASC = 489/244/32，数字 489，截图/错误队列不支持，
  支持超时后重开句柄。

动态有效块大小仍由 `waveform._effective_chunk_limit` 计算；能力对象只表达
已验证事实，不做主动探测。`usb-bench` 的实例级覆盖会反映在
`UsbTmcTransport.capabilities`，不污染其他实例。

## 一次 `scope_capture` 的时序

```
MCP client
  │ scope_capture(channels=[1,2], mode=RAW, acquire=false)
  ▼
server.scope_capture
  │ CaptureRequest
  ▼
service.capture_channels
  │ 1. scope.stop() + 250 ms（RAW 必须 STOP）
  │ 2. group_id = GYYYYMMDD_HHMMSS_mmm
  ├─► scope.capture(CH1)
  │     ├─ write :WAV:SOUR CHAN1 / :WAV:MODE RAW / :WAV:FORM BYTE
  │     ├─ query :WAV:PRE?  → points, xinc, yinc, yorigin, yref
  │     ├─ loop :WAV:STAR / :WAV:STOP / :WAV:DATA?
  │     │    BYTE ≤250k, WORD ≤125k, ASCII ≤15.6k 点/块
  │     └─ 拼接 + 换算 → Waveform
  ├─► store.save(Waveform) → captures/<id>/voltage.npy + codes.npy + meta.json
  ├─► waveform.summary() → stats / first_samples / preview
  └─► 可选 analyze_waveform → analysis.json
  ▼
返回 {capture_id, group_id, files, stats, preview, analysis?}
```

- `acquire=true` 时把第 1 步换成 `:SINGle` + 轮询 `:TRIG:STAT?` 直到 `STOP/TD`。
- 多通道在同一 STOP/触发下逐通道传输；每通道单独保存、共享 `group_id`。

## 并发与错误模型

- FastMCP 可能并发调用工具。`ScopeSession.lock` 是 `RLock`，所有仪器操作串行，
  防止 SCPI 响应交错。
- 后台下载由 `JobManager` 管理：任务返回 `queued` 前就持有仪器租约，
  前台 `call()` 在整个 queued/running/cancelling 期间被拒绝，worker 退出
  （含取消、异常、线程启动失败）才释放。
- 采集存储的 `index.json` 有跨进程文件锁（`.index.lock`）；帧栈续传/下载
  额外持有 `<capture>/.capture.lock`，覆盖 open→写帧→checkpoint→finalize。
  但**仪器本身仍是进程内单连接**，多个 MCP/CLI 进程同时访问同一台示波器
  不在保护范围内，推荐只由一个进程持有仪器。
- 连接失败抛 `ScopeConnectionError`；会话层会关闭并清空连接，下次调用可重连。
- 查询超时后传输层立即用 **TCP RST**（`SO_LINGER=0`）关闭 socket，并由会话层丢弃连接；
  这避免 DS1000Z 的 5555 服务因半关闭会话卡死。
- 超时抛 `ScopeTimeoutError`；协议/块长度错误抛 `ScpiProtocolError`；
  参数越界抛 `ValidationError`。工具层把这些转成 MCP 错误文本。
- `_safe()` 默认**不吞**连接/超时/协议错误；只有明确标记 `optional=True`
  的已知可选命令（如部分 `:SYSTem:*`）才把超时记入 `warnings`，
  `system_status.degraded` 标出降级状态。
- 波形块读取带重试（默认 2 次）：长度不符时重新发 `STAR/STOP/DATA?`。
- 分析函数对单通道异常隔离：某一项失败只写 `{"ok": false, "error": ...}`，
  不影响采集落盘。

## 存储

```
captures/
  index.json                 # {"version":1,"updated_at":...,"captures":[...]}
  <capture_id>/
    voltage.npy              # float32，每点一个电压
    codes.npy                # uint8/uint16 原始码
    meta.json                # 前导、换算、统计、文件清单、group_id/note
    waveform.csv             # 按需生成
    analysis.json            # 按需生成
```

- `capture_id = YYYYmmdd_HHMMSS_mmm_CHn`，冲突时加 `_2`。
- `index.json` 原子写（临时文件 + `os.replace`）；缺失时扫描 `*/meta.json` 重建。
- `capture_id` 只允许 `[A-Za-z0-9_.-]`，并校验解析后的父目录，防路径穿越。
- `meta.json` 读取时校验 `schema_version`、`capture_id`、kind、必填字段和
  NPY 实际长度；遇到未来版本直接拒绝，避免静默误读。

## 测试策略

- `tests/mock_scope.py`：TCP SCPI mock，默认 strict（未知命令/通道子项失败），
  覆盖通道/时基/触发/采集/测量/MATH/显示/光标/系统/波形块；支持分片响应、
  一次截断、响应延迟；`commands` 日志用于 transcript 断言。
- 197 项 pytest（含数字通道/高级功能、跨进程索引锁与聚合资源预算）：
  - 传输：文本、二进制、分片、超时、连接失败、错误队列
  - 仪器：各子系统 round-trip、参数校验
  - 波形：300k 全量、块边界、窗口、max_points、WORD/ASCII、NORMAL、自定义块、截断重试、RAW 运行态拒绝
  - 分析：正弦/方波/梯形/过冲/常数信号/FFT/直方图
  - 存储：保存/读取/切片/CSV/index 重建/路径校验
  - CLI 与 MCP 端到端（真实 stdio 服务 + mock）
- `ruff check src tests` 必须通过。

## 关键设计决策

1. **VXI-11 默认、原始 socket 可选，不走 PyVISA**：少一层驱动安装；
   该固件的 5555 服务在查询超时后可能卡死，VXI-11 更稳，raw socket 保留用于
   对比和诊断。
2. **RAW 分块用官方上限**：不冒险用大于 250k 的块；块大小可调小便于测试。
3. **完整数据落盘、MCP 只回摘要**：24 M 点无法放进模型上下文；文件路径 + 切片工具
   让任意点可查。
4. **每次采集独立目录**：避免同名覆盖，便于按 group_id 关联多通道。
5. **MCP/CLI 共用 service**：参数解析不同，采集语义只有一份。
6. **分析基于保存的采样点**：与仪器内置测量互为校验；FFT 默认取前 262,144 点。

## 扩展点

- 新触发类型：在 `instrument/trigger.py` 增加域函数，在 `core.py` 加同签名 wrapper，在 `server.py` 注册工具，
  在 `docs/scpi-coverage.md` 登记，在 mock 中补命令。
- 新分析：在 `analysis.py` 增加函数并加入 `ALL_OPERATIONS`。
- 新存储格式：`storage.py` 的 `save/load_waveform` 是唯一入口。
- 其他型号：当前刻意只做 DS1104Z-Plus；若要扩展，先抽象 `instrument/` 的命令方言。
