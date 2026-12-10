# 环境、依赖、驱动与配置

本文是给第一次接触项目的开发者看的“从零可用”说明。README 只保留摘要，
完整环境配置以本文为准。

## 1. 支持范围

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11（主支持）；Linux/macOS 理论可用，但未做真机验证 |
| Python | 3.11 或 3.12（CI 覆盖）；不使用 NI-VISA / PyVISA |
| 仪器 | RIGOL DS1104Z-Plus（固件 `00.04.05.SP2` 验证）；同系列命令集可参考 |
| 网络 | 电脑与示波器同网段；VXI-11 默认，原始 Socket 5555 可选 |
| USB | 可选、实验性；需要 WinUSB 驱动 |

## 2. Python 依赖

| 依赖 | 用途 | 必需 |
|---|---|---|
| `mcp>=1.28,<2` | MCP 服务（FastMCP API） | 是 |
| `numpy>=2.0` | 波形换算与分析 | 是 |
| `python-vxi11>=0.9` | 默认 LAN VXI-11 传输 | 是 |
| `pytest>=8.0` / `ruff>=0.8` | 开发/CI | 开发 |
| `python-usbtmc>=0.8` + `libusb-package>=1.0` | 实验性 USB TMC | 可选 |

> **必须固定 `mcp<2`**。mcp 2.x 移除了 `mcp.server.fastmcp`，会出现
> `ModuleNotFoundError: No module named 'mcp.server.fastmcp'`。

## 3. 安装

### 3.1 可编辑安装（开发推荐）

```powershell
cd C:\path\to\20261207_DS1104Z_Plus_MCP
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

验证：

```powershell
ds1104z-cli --help
python -c "from ds1104z_mcp.server import build_server; print('ok')"
```

### 3.2 wheel 安装（部署）

```powershell
python -m pip install dist\ds1104z_mcp-0.2.0-py3-none-any.whl
```

wheel 只包含 `ds1104z_mcp` 包和 entry points，不包含手册、测试、采集数据。
如果从源码构建：

```powershell
python -m pip wheel . --no-deps -w dist
```

## 4. 示波器 LAN 设置

1. 示波器开机，接网线。
2. `Utility → IO Setting → LAN Conf.`：
   - DHCP，或设置与电脑同网段的静态 IP；
   - 记下 IP。
3. 在电脑确认网络：

```powershell
ping <SCOPE_IP>
```

4. 传输选择：

| 传输 | 端口 | 说明 |
|---|---|---|
| VXI-11（默认） | portmapper 111 + 动态端口 | 推荐；Rigol Ultra Sigma 同款；不需要 NI-VISA |
| 原始 Socket | TCP 5555 | 可选；超时后可能卡住服务，驱动会用 RST 断开 |
| USBTMC | USB | 实验性，见第 6 节 |

5. 不需要安装 NI-VISA、PyVISA、IVI 或 Rigol 驱动。VXI-11 由
   `python-vxi11` 直接实现。
6. 防火墙：确保 Python 进程可访问示波器；VXI-11 使用动态端口，若被拦截，
   临时允许 Python 或关闭对应防火墙规则测试。原始 Socket 需放行 5555。
7. 不要以 LXI 网页的序列号/IP/固件为准：本机固件可能返回静态占位数据。
   以 `*IDN?`、`ds1104z-cli info` 或面板 `Utility → System → System Info` 为准。

## 5. 首次连接

```powershell
ds1104z-cli discover --subnet 192.168.1.0/24
ds1104z-cli info   --host <SCOPE_IP>
ds1104z-cli status --host <SCOPE_IP>
```

MCP 客户端连接后先调 `scope_help`，它会返回定位、传输、关键限制和工作流。

## 6. USB 驱动（可选、实验性）

### 6.1 接线与仪器设置

1. 使用**数据线**（不是充电线）接示波器后面板 `USB Device` 口。
2. 示波器：`Utility → IO Setting → USB Device = Computer`。
3. 电脑设备管理器应出现 `DS1000Z Series` / `USB\VID_1AB1&PID_04CE`。

### 6.2 Zadig 绑定 WinUSB

1. 下载并运行 [Zadig](https://zadig.akeo.ie/)。
2. `Options → List All Devices`。
3. 选择 `DS1000Z Series`（VID `1AB1`，PID `04CE`）。
4. 目标驱动选 **WinUSB**，点 `Replace Driver`。
5. 验证：

```powershell
ds1104z-cli usb-status
ds1104z-cli info --transport usbtmc --host usb
```

### 6.3 USB / LAN 互斥

- 两根线都插时示波器优先 USB TMC，LAN SCPI 会关闭（ping 仍可能通）。
- 软件切换：

```powershell
# 优先物理拔插 USB；以下 PnP 切换仅在链路正常、可接触线缆时使用
ds1104z-cli usb-link --mode lan   # 禁用 USB，恢复 LAN SCPI
ds1104z-cli usb-link --mode usb   # 启用 USB，切回 USB-only
```

- 远程且无法拔插 USB 时**不要启用 USB**；失败事务可能卡死，最坏需要拔插。
- **不要用 `usb-recover` 的 Disable→Enable**：2026-12-09 实测会让示波器面板冻结，
  只能断电恢复。USB 卡死请直接拔插线。
- 模拟和数字 RAW 每个 USBTMC 传输上限都是 489 点（BYTE；WORD 244 点），
  512 字节包边界；24 M 全量约需 4.9 万次传输；2026-12-09 实测 5510 s（约 1 h 32 min）。
- USB 下截图（`:DISP:DATA?`）和错误队列（`:SYST:ERR?`）不可用，工具会直接拒绝；
  截图请走 LAN 或面板。
- 存储深度只在采集运行中接受修改：先 `:RUN`，设深度，再 `:STOP`。

## 7. MCP 客户端配置

### 7.1 Claude Code（user scope）

```powershell
claude mcp add --scope user ds1104z-plus `
  -e "SCOPE_HOST=<SCOPE_IP>" `
  -e "SCOPE_CAPTURE_DIR=C:\path\to\captures" `
  -e "SCOPE_LOG_DIR=C:\path\to\logs" `
  -- python -m ds1104z_mcp.server
```

### 7.2 通用 MCP JSON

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

修改 MCP 配置后需要重启客户端/会话才会重新加载工具。

## 8. 配置项（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `SCOPE_HOST` | 无 | 启动后自动连接的示波器 IP |
| `SCOPE_PORT` | `5555` | 原始 Socket 端口；VXI-11/USB 模式忽略 |
| `SCOPE_TRANSPORT` | `vxi11` | `vxi11` / `socket` / `usbtmc` |
| `SCOPE_TIMEOUT` | `10` | 文本 SCPI 超时秒数 |
| `SCOPE_CAPTURE_DIR` | `<项目>/captures` | 波形/截图/设置输出根目录 |
| `SCOPE_LOG_DIR` | `<项目>/logs` | 日志目录 |
| `SCOPE_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |
| `SCOPE_AUTO_CONNECT` | `1` | 有 `SCOPE_HOST` 时是否自动连接 |

## 9. 常见问题

| 现象 | 处理 |
|---|---|
| `无法通过 VXI-11 连接` | 检查 IP/ping；确认 111/portmapper 未被防火墙拦截；改用 `--transport socket` 试 5555 |
| `Connection refused` / 5555 卡住 | 优先用 VXI-11；5555 超时后驱动会 RST，必要时重新 `scope_connect`；不要靠重启示波器 |
| `ModuleNotFoundError: mcp.server.fastmcp` | 安装了 mcp 2.x；执行 `pip install "mcp>=1.28,<2"` |
| USB Code 43 / 未知设备 | 换数据线；Zadig 绑定 WinUSB；确认 USB Device=Computer |
| USB 事务卡死 | 物理拔插 USB；**不要**用 `usb-recover`（PnP Disable→Enable 可能冻住面板） |
| LXI 页面信息不对 | 静态占位页不可信；用 `*IDN?`/`info` |
| 存储深度不生效 | 00.04.05.SP2 只在采集运行中接受修改：先 `:RUN`、设深度、再 `:STOP`；LA 开启时先关 LA |
| 慢时基 RAW 0 点 | 100/200 ms/div 模拟慢扫描不能当深存储读取 |

## 10. 安全边界

- `scope_scpi` 可执行任意 SCPI；MCP 只适合本地/可信客户端，不要直接暴露到不可信网络。
- 截图/设置/HTML 的 `output_path` 可写本地任意路径，按本地工具设计接受。
- 不要用本项目做校准、固件升级或选项授权安装；这些操作不封装。
