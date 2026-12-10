# DS1104Z-Plus 全采样点 MCP

**中文 | [English](README.en.md)**

[![Release](https://img.shields.io/badge/release-v0.2.0-blue)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-82%20tools-6f42c1)](docs/setup.md)
[![Tests](https://img.shields.io/badge/tests-197%20passed-brightgreen)](tests)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey)](docs/setup.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

把 **Rigol DS1104Z-Plus** 通过网口接入 Claude Code：AI 可直接控制示波器，
以 RAW 模式读取深存储中的**每一个采样点**，保存完整波形，并做时域/频域分析。

> 环境、依赖、LAN/USB 驱动、MCP 客户端配置和故障排查见
> **[docs/setup.md](docs/setup.md)**。本文只保留常用摘要。

**定位：触发事件窗口 + 深存储全采样点抓取/分析。** 本型号没有流式采集：
RAW 读取必须先 STOP，读取期间示波器不再采样；单次连续窗口最长 2.4 s
（200 ms/div、24 Mpts、10 MSa/s）。更长时间跨度只能用波形录制（分段帧，
帧间有空洞）或多次触发采集，不能做到一个采样点都不丢的连续长录。

- 传输：默认 **VXI-11**（`TCPIP::<IP>::INSTR`，端口映射；Rigol Ultra Sigma 同款），
  可选 5555 原始 Socket（`SCOPE_TRANSPORT=socket`）。两者都不需要 NI-VISA / PyVISA / IVI 驱动。
  VXI-11 更稳：本机固件的 5555 原始 Socket 在查询超时后可能不再服务新连接，VXI-11 不受影响。
- 采集：单通道 24 Mpts、双通道 12 Mpts/通道、3~4 通道 6 Mpts/通道
- 分块：严格按官方单次上限 —— BYTE 250,000 点、WORD 125,000 点、ASCII 15,625 点
- 保存：完整电压 `.npy`（float32）、原始 ADC 码 `.npy`、元数据 JSON、按需 CSV
- 分析：统计、频率、占空比、边沿、上升/下降时间、过冲、FFT、直方图
- 仪器控制：通道/时基/触发/采集/37 项测量/统计/MATH/FFT/显示/光标（手动+TRACK/AUTO/XY）/
  MASK/REF/录制回放/串行解码
- 82 个 MCP 工具 + 独立 CLI；离线 mock 覆盖核心路径。VXI-11 断线、
  USB 异常等边界见 `docs/setup.md` 与 `docs/hardware-checklist.md`，不把
  mock 通过当作真机完整性证明。

## 当前状态（v0.2.0，2026-12-10）

- **82 个 MCP 工具 / 78 个 CLI 子命令 / 197 项 pytest**，ruff 无告警。
- LAN（VXI-11）与 USB（USBTMC）均已跑通 24 Mpts 单通道全量；USB 24M 实测
  5477 s（约 1 h 32 min），长采集时建议关闭蜂鸣器。
- 高级触发矩阵、录制/续传、LA、软件解码、架构审核 P1 修复均已真机验证。
- 重构后 USB 真机矩阵 73/73 通过（含 1.2M 点长采集）；LAN/VXI-11 矩阵
  75/75，MCP 82/82 工具、CLI 198/198 检查通过（含 24M 点采集）。
  24M 点采集已用 LAN/VXI-11 验证。
- **未验证**：示波器 PAR/SPI 硬件解码（命令已封装，缺接线）；数字帧栈离线
  查看器、Capture History Viewer 尚未实现。
- 架构重构 M0-M5 已完成：instrument 域拆分、持久化契约、strict mock、
  共享命令层、显式传输能力对象；M6 发布工程已具备干净 wheel/sdist 与 CI
  package job。
- 本仓库为脱敏后的公开源码树；内部会话/评审记录不随仓库分发。
- 公开仓库：<https://github.com/ZhangMiaoyao/ds1104z-plus-mcp>；首个公开版本
  tag 为 `v0.2.0`，发行物、验证范围与示例数据来源见
  [docs/release.md](docs/release.md)。

## 环境与依赖

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11（主支持） |
| Python | 3.11 / 3.12 |
| 运行时依赖 | `mcp>=1.28,<2`、`numpy>=2.0`、`python-vxi11>=0.9` |
| 开发依赖 | `build>=1.2`、`pytest>=8.0`、`ruff>=0.8` |
| USB（可选） | `python-usbtmc>=0.8`、`libusb-package>=1.0` + Zadig WinUSB |
| VISA | **不需要** NI-VISA / PyVISA / IVI |

> `mcp` 必须 `<2`；mcp 2.x 移除了 `mcp.server.fastmcp`。
> 详细安装、LAN/USB 驱动、Zadig、MCP JSON 配置、防火墙与排障见
> **[docs/setup.md](docs/setup.md)**。

## 实际采集示例

[![真实三通道 RAW 采集](docs/images/waveform-preview.png)](docs/images/waveform-preview.png)

同一组 RAW 采集数据：CH1/CH2 为 1 kHz 正交正弦，CH3 为 TTL 同步；
3,000 点/通道、500 kSa/s、6 ms 窗口。图中显示全部采样点，不是屏幕抽稀。

## 自包含 HTML 查看器

模拟通道显示 min/max 包络，数字通道用跳变 RLE 保留完整时间轴，两者可共享
同一时间轴。可直接打开
[`docs/examples/demo_120k_viewer.html`](docs/examples/demo_120k_viewer.html)；
截图见 [混合](docs/images/mixed-viewer.png)、
[16 路数字](docs/images/digital-16lane.png)、
[模拟通道](docs/images/analog-viewer.png)。

## 项目结构

```
ds1104z-plus-mcp/
├─ pyproject.toml              # 包定义与 console scripts
├─ requirements.txt
├─ .github/workflows/ci.yml    # Windows + Python 3.11/3.12
├─ README.md / README.en.md / LICENSE / CHANGELOG.md / CONTRIBUTING.md
├─ src/ds1104z_mcp/
│  ├─ scpi.py                  # TCP SCPI 传输：文本 + IEEE-488.2 二进制块
│  ├─ vxi11_transport.py       # VXI-11 传输（默认）
│  ├─ usbtmc_transport.py      # USBTMC 传输（实验性）
│  ├─ usb_link.py              # 软件切换 USB/LAN
│  ├─ transport_caps.py        # 显式传输能力对象（静态事实 + bench 覆盖）
│  ├─ instrument/              # facade + channel/trigger/LA/record 等域模块
│  ├─ waveform.py              # 模拟/数字 RAW 分块采集、前导解析、换算
│  ├─ analysis.py              # 时域/频域分析
│  ├─ digital_analysis.py      # 数字 runs/edges/bus/边沿对比
│  ├─ viewer.py                # 自包含 HTML 查看器（模拟/数字）
│  ├─ storage.py               # 每次采集一个目录 + index.json
│  ├─ service.py               # 采集工作流（MCP 与 CLI 共用）
│  ├─ session.py               # 全局会话与串行锁
│  ├─ server.py                # FastMCP stdio 服务（82 个工具）
│  ├─ cli.py                   # ds1104z-cli（78 个子命令）
│  ├─ discovery.py             # 网段扫描
│  └─ config.py / errors.py
├─ tests/                      # pytest；mock + 197 项测试
├─ docs/
│  ├─ README.md                # 文档索引
│  ├─ setup.md                 # 环境/依赖/驱动/配置/排障
│  ├─ requirements.md          # 需求文档
│  ├─ architecture.md          # 架构与数据流
│  ├─ scpi-coverage.md         # 命令覆盖表（对应官方手册章节）
│  ├─ hardware-checklist.md    # 真机联调清单
│  ├─ open-source-comparison.md # 开源 MCP 覆盖度对比
│  └─ notes/contracts/         # 公共 API/CLI/方法契约快照
├─ scripts/
│  ├─ start_mcp.cmd
│  └─ hw_digital_capture.py    # 数字通道硬件回归示例
├─ captures/                   # 波形输出（git 忽略）
└─ logs/                       # 服务日志（git 忽略）
```

## 安装

要求 Windows 10/11 + Python 3.11/3.12；推荐用 venv：

```powershell
cd <项目目录>
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

这会安装运行时依赖 `mcp>=1.28,<2`、`numpy>=2.0`、`python-vxi11>=0.9`，
以及开发依赖 `pytest`、`ruff`，并生成 `ds1104z-mcp` / `ds1104z-cli`
两个命令。部署时也可安装 `dist/ds1104z_mcp-0.2.0-py3-none-any.whl`。

> 完整环境/驱动/配置说明见 [docs/setup.md](docs/setup.md)。

## 示波器侧设置

1. 开机，按 `Utility → IO Setting → LAN Conf.`。
2. 选择 DHCP，或设置与电脑同网段的静态 IP（示例使用 `192.168.1.0/24`）。
3. 确认示波器 IP。默认 **VXI-11** 使用 portmapper **111 + 动态端口**；
   可选原始 Socket **5555**。两者都不需要 NI-VISA/PyVISA。
4. 防火墙需允许 Python 访问示波器；VXI-11 动态端口被拦截时，可临时允许
   Python 进程或改用原始 Socket 5555 测试。
5. 可选：浏览器打开 `http://<IP>` 查看 LXI 页面。注意本机的 LXI 欢迎页可能是
   **静态占位数据**（例如序列号 `DS1Z00000001`、IP `172.18.8.39`、固件 `00.04.04.SP4`），
   不要以它为准；型号/序列号/固件请用 `*IDN?` 或面板 `Utility → System → System Info`。

> 完整 LAN/USB 驱动与排障见 [docs/setup.md](docs/setup.md)；
> 真机联调前请按 `docs/hardware-checklist.md` 走一遍。

## 快速开始

```bash
# 1. 自动扫描主网段
ds1104z-cli discover

# 2. 读取设备信息和状态
ds1104z-cli info   --host 192.168.1.50
ds1104z-cli status --host 192.168.1.50

# 3. 采集 CH1 全部深存储点（RAW + BYTE）
ds1104z-cli capture --host 192.168.1.50 --channels 1 --analyze

# 4. 单次触发后采集 CH1/CH2，并生成 CSV
ds1104z-cli capture --host 192.168.1.50 --channels 1,2 --acquire --csv

# 5. 截屏
ds1104z-cli screenshot --host 192.168.1.50
```

## MCP 注册

注册示例（user scope，服务名 `ds1104z-plus`，按本机路径替换 `<项目目录>`）：

```bash
claude mcp add --scope user ds1104z-plus \
  -e "SCOPE_HOST=192.168.1.50" \
  -e "SCOPE_CAPTURE_DIR=<项目目录>\captures" \
  -e "SCOPE_LOG_DIR=<项目目录>\logs" \
  -- python -m ds1104z_mcp.server
```

通用 MCP 客户端 JSON：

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

新增/修改 MCP 服务后需要重启客户端/会话才会重新加载工具。完整配置说明见
[docs/setup.md](docs/setup.md)。

### 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `SCOPE_HOST` | 无 | 启动后自动连接的示波器 IP |
| `SCOPE_PORT` | `5555` | 原始 Socket 端口（VXI-11 模式忽略） |
| `SCOPE_TRANSPORT` | `vxi11` | `vxi11`（默认，推荐）、`socket`（5555）或 `usbtmc`（实验性 USB） |
| `SCOPE_TIMEOUT` | `10` | 文本 SCPI 超时秒数 |
| `SCOPE_CAPTURE_DIR` | `<项目>/captures` | 波形/截图/设置输出根目录 |
| `SCOPE_LOG_DIR` | `<项目>/logs` | 轮转日志目录 |
| `SCOPE_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |
| `SCOPE_AUTO_CONNECT` | `1` | 有 `SCOPE_HOST` 时是否自动连接 |

## MCP 工具（82 个）

### 连接与状态

| 工具 | 作用 |
|---|---|
| `scope_discover` | 扫描 CIDR/前缀，查找 5555 设备；默认同时探测 VXI-11 portmapper(111) |
| `scope_connect` / `scope_disconnect` | 建立/关闭连接 |
| `scope_help` | 项目定位、传输、关键限制、工作流、工具分组、文档入口 |
| `scope_device_info` | 型号、序列号、固件、系统状态 |
| `scope_status` | 触发/时基/采集/四通道/显示 |

### 采集控制

`scope_run`、`scope_stop`、`scope_single`、`scope_force_trigger`、
`scope_autoscale`、`scope_wait_trigger`

### 配置

| 工具 | 覆盖 |
|---|---|
| `scope_channel_config` | 显示、V/div、范围、偏移、耦合、探头、20 MHz 带宽限制、反相、单位、细调 |
| `scope_timebase_config` | MAIN/XY/ROLL、s/div、偏移、延迟扫描 |
| `scope_trigger_config` | 触发类型、扫描、耦合、释抑、噪声抑制 |
| `scope_trigger_edge` | 边沿：源（含 AC）、电平、POS/NEG/RFAL |
| `scope_trigger_pulse` | 脉宽：PGR/PLES/NGR/NLES/PGL/NGL、上下限 |
| `scope_trigger_slope` | 斜率：时间/上下限/窗口/双电平 |
| `scope_trigger_video` | 视频：极性、奇偶场/行/全行、制式、行号 |
| `scope_trigger_info` | 回读全局 + EDGE/PULSE/SLOPE/VIDEO 参数 |
| `scope_acquisition_config` | NORMAL/AVERAGE/PEAK/HIRES、平均次数、存储深度（按通道数校验） |

### 逻辑分析仪 / 数字通道（MSO）

| 工具 | 作用 |
|---|---|
| `scope_la_status` | LA 开关/大小/活动通道/POD 阈值/D0–D15 显示、标签、位置 |
| `scope_la_config` | 开关 LA、SMALL/LARGE、自动排序、POD1/POD2 阈值、TCAL |
| `scope_digital_channel_config` | 配置 D0–D15 的显示、标签（≤4 字符）、屏幕位置 |
| `scope_digital_capture` | **核心**：RAW 读取数字通道全部采样点；`sources=["D0","D8"]` 可在同一快照读两组（16 路），保存位图并统计占空比/边沿 |

> D0–D7 开启会自动关闭 CH4，D8–D15 开启会自动关闭 CH3（手册规定）。
> 数字 RAW 每字节代表 8 路：bit7..bit0 对应组内高 7 位..低 8 位。
> 16 路需要两组各读一次（D0-D7 + D8-D15），导出 HTML 时把两个
> capture_id 一起传入即可显示 16 个 lane；两组都开时存储深度最高 12 Mpts。
> 固件 `XINCREMENT` 对数字 RAW 返回固定的 5 µs（错误值），驱动改用
> `:ACQuire:SRATe?` 计算真实时间轴。

RPL1116 逻辑探头 / 数字通道指标（DS1000Z 数据手册 + RPL1116 用户指南）：

| 项目 | 指标 |
|---|---|
| 通道数 | 16（D0–D15，分 D0–D7 / D8–D15 两组，每组独立阈值） |
| 数字采样率 | 1 GSa/s（8 通道） / 500 MSa/s（16 通道） |
| 存储深度 | 24 Mpts（8 通道） / 12 Mpts（16 通道），与模拟共享 |
| 垂直分辨率 | 1 bit |
| 阈值范围 | ±15.0 V，10 mV 步进；支持 TTL/CMOS/ECL/PECL/LVDS 预设 |
| 阈值精度 | ±(100 mV + 3% × 设定值) |
| 输入阻抗 | 100 kΩ ±1% ‖ 8 pF ±3 pF |
| 最大输入 | CAT I 40 Vrms，瞬态 800 Vpk；动态范围 ±10 V + 阈值 |
| 最小信号摆幅 | 500 mVpp |
| 最小可检测脉宽 | 10 ns |
| 探头线缆 | 主缆约 90 cm，前端引线约 25 cm |

> 注意：数字通道输入端子**不支持热插拔**，插拔逻辑探头应在示波器断电时进行。

### 测量

| 工具 | 作用 |
|---|---|
| `scope_measurement_items` | 列出 37 个测量项 |
| `scope_measure` | 单项/双源测量（RDEL/FDEL/RPHA/FPHA） |
| `scope_measure_statistics` | MAX/MIN/CURR/AVER/DEV 统计 |
| `scope_measurement_config` | 测量源、全测量、统计、阈值、双源、频率计 |
| `scope_measurement_status` | 回读测量配置 |
| `scope_frequency_counter` | 频率计读数/切换源 |

### MATH / FFT / 显示 / 光标

`scope_math_config`、`scope_fft_config`、`scope_math_status`、
`scope_math_option_status`、`scope_math_option_config`、
`scope_display_config`、`scope_cursor_manual`、`scope_cursor_status`、
`scope_cursor_track`、`scope_cursor_auto`、`scope_cursor_xy`

> `scope_cursor_status` 同时返回手动、TRACK、AUTO、XY 四组状态。
> XY 光标只有时基模式为 XY 时才生效；工具会返回警告。

### MASK / REF / 录制回放 / 高级触发 / 解码

| 工具 | 作用 |
|---|---|
| `scope_mask_status` / `scope_mask_config` | 通过/失败模板测试：开关、源、X/Y、创建模板、运行、通过/失败计数、复位 |
| `scope_reference_status` / `scope_reference_config` | REF 1..10：显示/使能/源/垂直档位/偏移/颜色/保存/复位 |
| `scope_record_status` / `scope_record_config` / `scope_record_control` | 波形录制：帧数、间隔、提示音、开始/停止 |
| `scope_playback_config` / `scope_playback_control` / `scope_playback_frame` | 回放：起止帧、间隔、单次/循环、方向、当前帧 |
| `scope_read_recorded_frame` | 读取一个录制帧的深存储数据并保存（模拟或数字） |
| `scope_long_capture_start` | 分段长采集：设深度/时基（自动处理 LA 深度锁）、配置录制并启动 |
| `scope_long_capture_download` | 批量下载已录制帧为 `frames.npy`（帧 × 点）+ meta；`background=true` 走独立连接后台下载 |
| `scope_job_status` / `scope_job_list` / `scope_job_cancel` | 查询/取消后台下载任务（协作式取消，保留已下载帧） |
| `scope_trigger_params` / `scope_trigger_params_status` | 通用高级触发参数（RUNT/WINDOW/TIMEOUT/PATTERN/DURATION/DELAY/SETUPHOLD/NEDGE/RS232/IIC/SPI） |
| `scope_decoder_status` / `scope_decoder_config` | 串行解码 PAR/UART/IIC/SPI：模式、显示、格式、位置、协议参数；UART/IIC 已真机验证，PAR/SPI 硬件解码尚未验证 |
| `scope_software_decode` | 用 RAW 采样点软件解码 UART/I2C/SPI，不依赖示波器选件；支持模拟 RAW 与数字 bitmap（按 capture 的 Dn 提取）；SPI 可用 `spi_roles` 命名 SCLK/MOSI/MISO/CS；支持 `start/stop` 解码窗口与每信号 `thresholds` |
| `scope_event_table_status/config/data` | 解码事件表：显示/格式/视图/列/行/排序，读取 TMC 数据 |

> MASK 在 XY/ROLL、≥200 ms/div 慢扫描或波形录制期间无效，驱动会提前报错。
> 录制要求 YT/MAIN 且 <200 ms/div；回放时必须保持录制使能，否则 FCUR 会
> 返回“功能不可用”。LA 开启时示波器会忽略存储深度修改；`scope_acquisition_config`
> 会自动 LA OFF→设深度→LA ON，并恢复数字触发源。
>
> **分段长采集流程**（非连续，帧间有空洞）：
> `scope_long_capture_start(source="D0", frames=500, interval_s=0.01, memory_depth=12000)`
> → 等待 `scope_record_status()` 的 operate 变为 STOP
> → `scope_long_capture_download(source="D0")` 保存 `frames.npy`（帧 × 点）。
> 12k 深度最多 5197 帧、间隔最大 10 s，理论跨度可达十几小时。满容量
> 5197 帧已于 2026-12-08 验证：录制约 70 s（本次 elapsed 69.7 s），下载 45 min 5 s，
> 5167/5197 帧内容互异。录制与下载跨进程时，可用 `record_elapsed_s`
> 补充录制总耗时，便于估算帧周期/死区。下载中断时用
> `scope_long_capture_download(resume_capture_id="...")`（CLI
> `--resume-capture <capture_id>`）从 `meta.progress.next_frame` 继续，
> 不会覆盖已完成帧；该路径已于 2026-12-08 在真机完整验证：5197 帧下载到
> 第 20 帧取消，从第 21 帧续传至 5197 帧，44 min 55.8 s 完成，
> `complete=true`。大文件可加 `background=True`：工具用独立连接在后台
> 下载并立即返回 `job_id`，用 `scope_job_status` / `scope_job_list` 查询；
> 后台期间不要改触发/时基/录制或执行其他采集。
> 下载完先 `scope_record_config(enable=False)` 再 `scope_run`，否则 RUN 会继续录制模式。
>
> 高级触发参数按手册逐项校验常见枚举（如 RUNT 的 when 只接受
> NONE/GREATER/LESS/GLESS）；DURATION 的参数查询在该固件会超时，状态查询会自动跳过。

### 采集与数据

| 工具 | 作用 |
|---|---|
| `scope_capture` | **核心**：RAW 全采样点采集、保存、可选分析 |
| `scope_list_captures` / `scope_get_capture` | 采集列表/元数据 |
| `scope_read_capture` | 按 capture_id 读取任意一段逐点数据（单次 ≤10000 点） |
| `scope_analyze_capture` | stats/edges/frequency/duty_cycle/rise_fall/overshoot/fft/histogram |
| `scope_export_capture` | 按需生成 CSV |
| `scope_export_html` | 导出模拟/数字/混合采集为自包含 HTML（模拟包络、数字跳变 RLE、共享时间轴 overlay） |
| `scope_digital_events` | 数字采集转 runs / edges / bus_runs 事件流；`capture_ids` 可合并 D0–D15 两组 |
| `scope_compare_edges` | 参考边沿（RTL 仿真）与数字采集边沿对比 |
| `scope_screenshot` | 截屏并返回图片 |

### 系统与高级

`scope_system_status`、`scope_self_test`、`scope_error_queue`、
`scope_save_setup`、`scope_restore_setup`、`scope_scpi`

> `scope_scpi` 屏蔽了会返回二进制的命令（`:WAV:DATA?`、`:DISP:DATA?`、
> `:SYST:SETup?`），避免文本读取破坏二进制流。

## 全采样点是怎么拿到的

`scope_capture` 的默认流程严格按官方编程手册 2.216 节：

1. `:STOP`（RAW 只允许在停止状态读取）
2. `:WAV:SOUR CHAN<n>`、`:WAV:MODE RAW`、`:WAV:FORM BYTE`
3. `:WAV:PRE?` 读取 10 项前导：本次真实点数、`x_increment`、
   `y_increment`、`y_origin`、`y_reference` 等
4. 按 250,000 点一块循环 `:WAV:STAR` / `:WAV:STOP` / `:WAV:DATA?`
5. 拼接全部块，按 `volts = (code - y_origin - y_reference) * y_increment` 换算
6. 保存完整数组；返回统计、前 20 点、抽取预览

返回的是**深存储里的采集点**，不是屏幕抽稀后的约 1200 点。

排障时可用 `chunk_points` 把每块缩小（例如 50000），`retries` 控制块长度
不符时的重试次数；默认值已按官方上限设置，正常不需要改。

### 截图 vs 原始采样点

- `scope_capture` / `scope_read_capture`：**原始 ADC 采样点**，这是测量和文档数据的来源。
- `scope_screenshot`：只返回屏幕 PNG，用于文档插图/人工核对，**不参与数据采集**。
  两者独立，截图不能替代采样点。

### 长窗口 vs 连续流式采集

DS1104Z-Plus 是**分段存储示波器**：每次采集是一个内部 buffer，RAW 读取是快照；
24M 点读完约 54 秒，这期间不能重新采集。它**没有连续流式输出**，无法做到
“无间断、每秒 1G 点持续送到 PC”。

可以做的“长采集”是降低采样率换时间窗口：记忆深度固定，时长 = 点数 / 采样率。

- 已实测：`100 ms/div + 1.2 Mpts` → 1 MSa/s、**1.2 秒窗口**，1 kHz 信号正常。
- `1 s/div` 会进入 **Roll/慢扫描**，RAW 只返回屏幕速率（约 946 点、100 Sa/s），
  不是全存储，不能用于 1 kHz 以上的长记录。
- 更长观察可用波形录制/回放或多段重复采集，但段与段之间有死区。
- 想要更长时间且保持高采样率，需要更高带宽的流式采集设备，不是本型号能力。

### 传输块大小（VXI-11）

VXI-11 的波形缓冲约等于 **1 ms 采样**，驱动按采样率动态取块：

| 采样率 | BYTE 单块上限 |
|---|---|
| 1 GSa/s | 1,000,000 点 |
| 500 MSa/s | 500,000 点 |
| 250 MSa/s | 250,000 点 |

超过会返回空块，所以不要手动设置更大的 `chunk_points`。
ASCII 响应在真机上带 TMC 头（`#9xxxxxxxxx`），驱动已自动剥离。

### 格式与上限

| 格式 | 单次上限 | 每点 | 说明 |
|---|---|---|---|
| `BYTE` | 250,000 | 1 字节 | 最快，推荐 |
| `WORD` | 125,000 | 2 字节 | 16 位，低 8 位有效 |
| `ASCII` | 15,625 | 文本 | 最慢；直接返回电压值 |

### 数据量

- 24 Mpts × BYTE = 24 MB 原始数据；100 Mbps 网口通常需要**数十秒**
  - VXI-11（默认，1M 点/块）：实测约 **55 秒**
  - 5555 原始 Socket（250k 点/块）：约 **44 秒**，但该固件的 5555 服务较脆弱
- `.npy` 为 float32 电压：24 Mpts ≈ 96 MB
- CSV 24 M 行可达数百 MB，默认按需生成

FFT 默认从前 262,144 点开始；若边沿分析判断信号较低频，会自动扩展到至少
4 个周期（上限 8M 点），结果中的 `used_points` / `auto_expanded` 会说明实际用量，
避免“窗口不足一个周期”导致频谱峰失真。

## 采集文件布局

每次采集一个目录，索引写在 `captures/index.json`：

```
captures/
├─ index.json
├─ 20261207_153000_123_CH1/       # 模拟
│  ├─ voltage.npy         # float32 电压，每点一个值
│  ├─ codes.npy           # 原始 ADC 码（BYTE/WORD）
│  ├─ meta.json           # 前导、换算参数、统计、文件清单
│  ├─ waveform.csv        # 可选：index,time_s,voltage_v,code
│  └─ analysis.json       # 可选：分析结果
├─ 20261207_232226_623_D0/        # 数字（一组 8 路）
│  ├─ bitmap.npy          # uint8，每采样点 1 字节；bit7..bit0 = D15..D8/D7..D0
│  ├─ meta.json           # kind=digital、source、xinc=1/SRATe、8 路统计
│  └─ digital.csv         # 可选：index,time_s,D0..D7
└─ 20261208_010000_000_D0REC/      # 分段长采集（帧栈）
   ├─ frames.npy          # shape=(帧数, 每帧点数)；数字 uint8 位图或模拟 float32
   └─ meta.json           # kind=digital-record/analog-record、帧数、间隔、xinc
```

NumPy 读取：

```python
import json, numpy as np
base = r"captures\20261207_153000_123_CH1"
volts = np.load(base + r"\voltage.npy")          # 每个采样点的电压
meta = json.load(open(base + r"\meta.json", encoding="utf-8"))
```

## 命令行

`ds1104z-cli --help` 查看全部子命令。常用：

```bash
ds1104z-cli discover
ds1104z-cli info --host <IP>
ds1104z-cli status --host <IP>
ds1104z-cli channel --host <IP> --channel 1 --scale 0.5 --offset 0.1 --coupling DC
ds1104z-cli timebase --host <IP> --scale 0.001 --offset 0
ds1104z-cli trigger-edge --host <IP> --source 1 --level 0.5 --slope POS
ds1104z-cli acquisition --host <IP> --type AVERAGE --averages 64 --memory-depth 120000
ds1104z-cli measure --host <IP> --channel 1 --items VPP,FREQ,RTIM,FTIM
ds1104z-cli capture --host <IP> --channels 1,2 --acquire --analyze --csv
ds1104z-cli captures list
ds1104z-cli captures read --capture <ID> --start 0 --count 100
ds1104z-cli captures analyze --capture <ID> --ops stats,fft
ds1104z-cli scpi --host <IP> ":TRIG:STAT?"
# LA / 数字通道
ds1104z-cli la-status --host <IP>
ds1104z-cli la-config --host <IP> --state --pod1-threshold 3.3
ds1104z-cli digital-channel --host <IP> --channels 0,1 --display --label CAL
ds1104z-cli digital-capture --host <IP> --source D0 --max-points 1000 --out captures/digital
# MASK / REF / 光标
ds1104z-cli mask-config --host <IP> --enable --source CH1 --x 0.2 --y 1.0 --create --operate RUN
ds1104z-cli ref-config --host <IP> --display --enable --source CH1 --color GREEN --save
ds1104z-cli cursor-track --host <IP> --source1 CH1 --ax 100 --bx 300
ds1104z-cli cursor-advanced-status --host <IP>
# 高级触发 / 录制 / 长采集
ds1104z-cli trigger-params --host <IP> --mode RUNT --params '{"source":"CH1","when":"GREATER"}'
ds1104z-cli record-config --host <IP> --enable --frames 100 --interval 0.01
ds1104z-cli record-control --host <IP> --action RUN
ds1104z-cli long-capture-start --host <IP> --source D0 --frames 500 --interval 0.01 --depth 12000
ds1104z-cli long-capture-download --host <IP> --source D0 --out captures/long
ds1104z-cli record-config --host <IP> --no-enable
ds1104z-cli run --host <IP>
# 解码 / 事件表 / MATH 选项
ds1104z-cli decoder-config --host <IP> --mode UART --display --params '{"tx":"D0","baud":115200}'
ds1104z-cli software-decode --protocol i2c --captures <SCL_ID>,<SDA_ID>
ds1104z-cli software-decode --protocol uart --captures <TX_ID> --baud 115200
ds1104z-cli software-decode --protocol spi --captures <SCLK_ID>,<MOSI_ID>,<CS_ID> --spi-roles sclk,mosi,cs
ds1104z-cli software-decode --protocol i2c --captures <SCL_ID>,<SDA_ID> --start 100000 --stop 900000 --thresholds 1.65,2.4
ds1104z-cli event-table-config --host <IP> --display --format HEX
ds1104z-cli event-table-data --host <IP>
ds1104z-cli math-option-status --host <IP>
```

> CLI 与 MCP 共用同一套 `instrument/`/`service.py`，78 个子命令对应的功能
> 均有 CLI 子命令；参数名与 MCP 工具一致（`ds1104z-cli --help` 查看）。

## 测试

```bash
python -m pytest -q
python -m ruff check src tests
```

- 197 项 pytest：传输层、仪器 API、RAW 读取/换算、分析、存储、CLI、MCP 端到端、数字通道、
  跨进程索引锁、聚合资源预算、软件解码
- mock 模拟 TCP 5555、前导、分块二进制块，可注入分片/截断响应
- 当前全部通过；真机联调项见 `docs/hardware-checklist.md`

## USB 传输（实验性）

USB 是可选路径，默认仍用 VXI-11。需要 `pip install -e ".[usb]"`（python-usbtmc + libusb-package），
并用 Zadig 给 `VID_1AB1&PID_04CE` 绑定 WinUSB。示波器侧
`Utility → IO Setting → USB Device = Computer`。

```bash
ds1104z-cli info --transport usbtmc --host usb
ds1104z-cli capture --transport usbtmc --host usb --channel 1 --max-points 1000
ds1104z-cli usb-status
# 优先物理拔插 USB；usb-link 只在链路正常、且你能接触线缆时使用
ds1104z-cli usb-link --mode lan   # 禁用 USB，恢复 LAN SCPI
ds1104z-cli usb-link --mode usb   # 启用 USB，示波器切回 USB-only
ds1104z-cli usb-bench --transport usbtmc --host usb --source D0 \
  --sizes 480,488,489,490   # 分块上限诊断
# 注意：usb-recover 的 Disable→Enable 在 00.04.05.SP2 上可能使示波器死机，
# 2026-12-09 已实测；USB 卡死请直接物理拔插，不要用 usb-recover。
```

实测限制（本机 00.04.05.SP2）：

- 文本 SCPI、模拟/数字波形 RAW 可用；**截图、错误队列在 USB 下不可用**
  （`:DISP:DATA?`、`:SYST:ERR?` 超时，工具会直接拒绝并提示走 LAN）；
- 模拟和数字 RAW 每个 USBTMC 传输都受 512 字节包限制：BYTE 最多 **489 点**、
  WORD 最多 244 点。按 489 点分块可读，但 24M 全量约需 4.9 万次传输；2026-12-09 实测 5477 s（约 1 h 32 min），
  只适合小窗口/过夜备份；
- 失败事务后 USB 链路可能卡死，**禁止用 PnP Disable→Enable 恢复**（会冻住面板），
  只能物理拔插 USB；面板已冻结则只能断电重启。因此**不建议远程/正式采集走 USB**；
- 存储深度修改只在采集运行中生效，STOP 状态下写入会被忽略；
- 两根线都插时 USB 优先、LAN SCPI 关闭；恢复 LAN 首选**物理拔掉 USB**。
  `usb-link --mode lan` 会做 PnP Disable，只在链路正常且可接触线缆时使用；
  卡死恢复不要用它。

## 已知限制

- RAW 必须在 STOP 状态读取；`scope_capture` 会自动停止，`acquire=true` 先单次触发。
- 同一时刻只能传一个通道；多通道逐通道读取，但都来自同一次停止/触发数据。
- 改变通道/时基/触发/存储深度后，需要重新采集。
- 存储深度按启用通道数共享：1 通道 24 Mpts、2 通道 12 Mpts/通道、3~4 通道 6 Mpts/通道。
- **触发源也会占用通道名额**：触发源通道未显示时，示波器仍按额外通道计算深度。
  例如 CH4 显示、触发源 CH1 时 24 Mpts 会被静默忽略；把触发源改成 CH4 即可。
- 24 Mpts 的采样率由时基决定：想同时拿到 1 GSa/s，用 500 µs/div（记录 24 ms）。
- `:ACQuire:MDEPth` **只在采集运行中生效**；STOP 状态写入会被忽略，工具返回
  `pending: true`。请先 `RUN`、设深度、再 `STOP`。
- 查询超时后驱动会用 TCP RST 强制断开并丢弃会话；如果 5555 仍无响应但 LXI/VXI-11
  正常，说明仪器端残留了半关闭会话，重启 LAN 或断电即可恢复。
- 高级触发（RUNT/WINDOW/TIMEOUT/PATTERN/DURATION/DELAY/SETUPHOLD/NEDGE/
  RS232/IIC/SPI）统一由 `scope_trigger_params` 配置；EDGE/PULSE/SLOPE/VIDEO
  另有专用快捷工具。详见 `docs/scpi-coverage.md`。
- DS1000Z 的 5555 原始 Socket 服务在查询超时后可能卡住（面板、LXI、VXI-11 仍正常）；
  默认已切到 VXI-11，避免要求用户重启示波器。若必须用 5555，超时后驱动会 RST 断开。
- VXI-11 单次 `:WAV:DATA?` 实测 BYTE 最多 1M 点（1 GSa/s；500 MSa/s 时 500k）；
  请求 4M 会返回空块并可能触发面板“波形读取空间”提示。驱动按采样率动态限制。
- ASCII 真机响应带 TMC 头，驱动已剥离；首次读测量统计/频率计需要启用并等待门控，
  驱动已内置 0.6 s 稳定等待。
- 示波器蜂鸣器保持开启；提示音是用户可见的告警，不默认关闭。
- 触发模式 15 种都可切换；结构化参数工具覆盖 EDGE/PULSE/SLOPE/VIDEO，
  其余 11 种（RUNT/WINDOW/NEDGE/PATTERN/DELAY/TIMEOUT/DURATION/SETUPHOLD/
  RS232/IIC/SPI）用 `scope_trigger_config(mode=...)` 切换后，参数用 `scope_scpi` 设置。
- 光标结构化工具已覆盖手动 X/Y、TRACK、AUTO、XY；XY 需要 XY 时基。
- MASK、REFerence、波形录制/回放、串行解码（PAR/UART/IIC/SPI）均已封装；
  只剩校准和内置信号源（-S 型号）用 `scope_scpi`。
- **模拟通道 CH1–4 已完整覆盖**：显示/档位/偏移/耦合/探头/带宽限制/反相/
  单位/细调/TCAL、MATH FILTER 类型与 W1/W2、XY 时基与 XY 光标、
  模拟分段长采集（2×12k 帧）均已实现并验证。TCAL 在本固件写入后
  回读仍为 0，属固件忽略，不是驱动问题。
- **16 通道逻辑分析仪已实测**（RPL1116 探头 + MSO 升级）：LA 开关、D0–D15
  显示/标签/位置、POD 阈值、D0/D8 两组 RAW 读取均通过；8 通道 24 Mpts /
  1 GSa/s 全量采集约 59 秒；16 通道自动变为 12 Mpts / 500 MSa/s，两组各读
  1000 点正常。数字触发源可用（`:TRIG:EDG:SOUR D0` 实测）。
- LA 的 `:LA:AUTosort` 没有查询命令，固件上 `:LA:AUTosort?` 会超时；
  驱动不查询该值，只记录写入值。
- `scope_restore_setup`：保存可用；VXI-11 回传带/不带 TMC 头都被固件拒绝
  （Parameter error）。原始 Socket 复测时 5555 已被更早的超时会话卡住，
  未完成复测；目前该功能仍属实验性，日常用 `scope_acquisition_config`/
  `scope_channel_config` 等结构化工具恢复。

## 参考

> 以下官方手册与 `docs/research/` 的第三方参考副本仅保留在本地，已被
> `.gitignore` 排除，公开发布时不随仓库分发；需要手册请从 RIGOL 官网获取。

- `docs/vendor/DS1000Z_ProgrammingGuide_EN.pdf`（PGA19108-1110）
  - 这是 RIGOL 官网当前提供的**最新英文编程手册**（页面标注 2021-10-26；PDF 内软件版本
    00.04.03.SP2）。RIGOL 没有发布 00.04.05 固件专用新版手册。
- `docs/vendor/DS1000Z_ProgrammingGuide_CN.pdf`（PGA19710-1110，2019-05，
  同一 00.04.03.SP2 软件版本；中文文档修订号更旧，内容与英文版对应）
- `docs/vendor/DS1000Z_UserGuide_EN.pdf`
- `docs/vendor/DS1000Z_DataSheet_EN.pdf`
- `docs/vendor/DS1000Z_Firmware_ReleaseNotes.txt`（官方固件 v00.04.05 版本说明）
- 命令覆盖与手册页码映射：`docs/scpi-coverage.md`
- 本项目按“**最新官方手册 + 00.04.05.SP2 真机逐项验证**”实现；真机发现的差异
  （ASCII TMC 头、VXI-11 块大小、触发源计入存储深度、设置恢复限制等）都记录在
  `docs/scpi-coverage.md` 和 `docs/hardware-checklist.md`。

## 许可证

本项目采用 **MIT License**，见根目录 [`LICENSE`](LICENSE)。

`docs/vendor/` 与 `docs/research/` 的内容不属于本项目（RIGOL 手册/第三方参考），
不随仓库分发。
