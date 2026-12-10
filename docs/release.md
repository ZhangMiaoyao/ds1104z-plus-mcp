# 发布记录

本文件记录公开发布物、验证范围、README 示例数据来源和发布校验方法。
使用说明见根目录 [README.md](../README.md)，环境与驱动见
[setup.md](setup.md)，真机联调见 [hardware-checklist.md](hardware-checklist.md)。

## v0.2.0 — 2026-12-10

首个公开版本。功能代码基线为 `cffb9d9`；`v0.2.0` tag 还包含本文件、
README 和 `CONTRIBUTING.md` 等文档更新，功能代码与该基线一致。

| 项目 | 值 |
|---|---|
| 仓库 | <https://github.com/ZhangMiaoyao/ds1104z-plus-mcp> |
| Release | <https://github.com/ZhangMiaoyao/ds1104z-plus-mcp/releases/tag/v0.2.0> |
| 版本 | `0.2.0` |
| Python | 3.11 / 3.12 |
| 许可证 | MIT |
| 设备基线 | Rigol DS1104Z-Plus，固件 `00.04.05.SP2` |

### 发行物

| 文件 | 内容 |
|---|---|
| `ds1104z_mcp-0.2.0-py3-none-any.whl` | Python wheel，含 `ds1104z_mcp` 包和两个入口 |
| `ds1104z_mcp-0.2.0.tar.gz` | sdist，含源码、测试和 README 文本 |
| GitHub “Source code (zip/tar.gz)” | 按 tag 自动生成的完整仓库快照 |

GitHub 源码归档包含根 README、`docs/` 和 `docs/images/waveform-preview.png`。
sdist 是 Python 分发件，按 setuptools 规则包含 README 文本和源码，不包含
`docs/` 图片；需要完整文档时请使用源码归档或仓库本身。

### 验证结果

- **测试**：197 项 pytest 通过，ruff 无告警；公共 API/CLI/方法契约检查通过。
- **CI**：`main` 与 `v0.2.0` tag 的 Windows CI 均通过，覆盖 Python 3.11、
  Python 3.12 和 package job（wheel/sdist 分别安装并检查入口）。
- **隔离安装**：在全新 venv 中安装 wheel 后，版本为 `0.2.0`；
  `ds1104z_mcp.instrument` 导入为包路径；`DS1104Z`、`build_server` 和
  `ds1104z-cli --help` 均正常。
- **产物校验**：Release 下载的 wheel/sdist 与本地构建文件 SHA256 一致；
  源码归档已核对包含最新 README 章节和波形主图。
- **真机矩阵**：LAN/VXI-11 核心矩阵 75/75；MCP 82/82 工具（152 次调用）；
  CLI 198/198 检查；USB 重构后矩阵 73/73。均含 24 Mpts 单通道采集。
- **USB 24M**：24,000,000 点、1 GSa/s、24 ms，实测约 5477 s（约 1 h 32 min）；
  USB 仍是实验性传输，正式采集建议 LAN。

完整的真机矩阵记录保留在内部文档 `docs/notes/hw-refactor-matrix-20261210.md`，
不随公开仓库分发。这里只声明上述设备/固件范围内的结果，不扩展为全部
DS1000Z 型号、固件或数据格式的保证。

### README 主图来源

`docs/images/waveform-preview.png` 由一组同一采集会话的真实 RAW 数据生成，
不是屏幕截图，也不是插值示意：

| 通道 | capture_id | 波形 | 说明 |
|---|---|---|---|
| CH1 | `20261210_030512_253_CH1` | 1 kHz 正弦，0° | 5.16 Vpp |
| CH2 | `20261210_030513_327_CH2` | 1 kHz 正弦，90° | 5.12 Vpp |
| CH3 | `20261210_030514_427_CH3` | TTL 同步 | 3.53 Vpp |

- 同组 `group_id`：`G20261210_030511_040`
- 每通道 3,000 点，500 kSa/s，6 ms 窗口
- 图中绘制全部采样点，没有做屏幕抽稀；CH1/CH2 使用 100× 探头
- 输出为 2001 × 1125 PNG，三通道共享时间轴，`t = 0` 为触发参考

如需复核数据，可读取对应目录的 `meta.json` 和 `voltage.npy`：

```python
import json
from pathlib import Path

import numpy as np

base = Path("captures") / "20261210_030512_253_CH1"
volts = np.load(base / "voltage.npy")
meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
print(volts.size, meta["preamble"]["x_increment"])
```

### 发布校验清单

后续版本发布时按以下顺序执行：

1. `python -m pytest -q` 和 `python -m ruff check src tests scripts`。
2. 清理 `build/` 后执行 `python -m build`，避免旧构建目录把重构前的文件带进
   wheel；本次重打包即发现旧 wheel 残留过 `ds1104z_mcp/instrument.py`。
3. 在全新 venv 中安装 wheel，检查版本、`instrument` 包路径、公共导入和
   `ds1104z-cli --help`；再用 sdist 重复一次。
4. 创建 tag 和 GitHub Release，上传 wheel/sdist。
5. 下载 Release 资产核对 SHA256；下载源码归档，核对 README、图片和
   `docs/release.md` 是否存在。
6. 确认 `main` 与 tag 的 CI 均通过，且工作区干净。

### 已知限制

- 不支持连续无死区流式采集；RAW 读取必须先 STOP。
- 波形录制帧之间有空洞，不是连续记录。
- USB 为实验性传输：截图/错误队列不可用，失败优先物理拔插；不要使用
  PnP Disable→Enable 恢复。
- PAR/SPI 硬件解码命令已封装，但尚未完成真实总线验证；软件
  UART/I2C/SPI 解码已验证。
- 数字帧栈离线查看器 / Capture History Viewer 尚未实现。
