# 覆盖度对比与差距分析（2026-12-08）

## 官方 MCP？

**没有找到 RIGOL 官方（第一方）MCP 服务器。** 检索到的都是社区/第三方项目：

- `labmcp-rigol-scope` 出现在 “Official MCP Registry”，但该 Registry 是
  Model Context Protocol 项目的服务器目录，**不是 RIGOL 官方登记**；
  项目作者是 K-Dense-AI，且只对 SCPI 模拟器做过测试。
- RIGOL 自己的软件仍是 Ultra Sigma / Ultra Scope 等传统上位机，没有 MCP 产品。

## 社区项目能力对比

| 能力 | 本项目 | erebusnz/rigol-mcp | masahiro-999/oscilloscope-mcp | labmcp-rigol-scope | scopebench-mcp |
|---|---|---|---|---|---|
| 传输 | **VXI-11（默认）/ 5555 raw / USBTMC 实验性** | LAN raw + **USB** | LAN raw | USB-TMC + LAN | USB VISA + LAN |
| 远程 HTTP | ❌（stdio） | ✅ Streamable HTTP | ❌ | ❌ | ✅ Docker/HTTP |
| 多型号 | ❌（仅 DS1104Z-Plus） | ✅ DS1000Z/DHO/MHO… | ✅ DS1000Z 家族 | ✅ 多系列 | DHO800/900 |
| 模拟 4 通道全控制 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 全内存 RAW 每点落盘 | ✅ **24M 默认** | ✅ export_acquisition | ✅ RAW（但输出 RLE/事件流） | 部分 | ✅ acquire_memory |
| 16 路 LA / D0–D15 | ✅ | ❌ | ❌ | ❌ | ❌ |
| MASK / REF / 录制回放 | ✅ | ❌ | ❌ | ❌ | ❌ |
| 高级触发 15 类 | ✅ 通用参数（部分枚举校验） | 仅 EDGE + 选项 | ✅ **~95 参数 profile 校验** | 部分 | 部分 |
| 串行解码 / 事件表 | ✅ PAR/UART/IIC/SPI + 事件表 | ❌ | ❌ | ❌ | ❌ |
| MATH / FFT / MATH 选项 | ✅ | ❌ | ❌ | ❌ | ❌ |
| 光标 | ✅ 手动/TRACK/AUTO/XY | ✅ 手动 | ✅ 测量/截图标注 | ✅ | ✅ |
| 分段长采集（帧下载） | ✅ | ❌ | ❌ | ❌ | ❌ |
| HTML 交互波形查看器 | ✅ 模拟包络 + **数字跳变 RLE** | ❌ | ✅ | ❌ | ✅ |
| RLE/边沿/总线流分析 | ✅ runs/edges/bus | ❌ | ✅ | ❌ | ❌ |
| Sim-vs-HW 边沿对比 | ✅ compare_edges | ❌ | ✅ | ❌ | ❌ |
| 截图光标/通道标注 | ❌ | ❌ | ✅ | ❌ | ✅ |
| 安全分级 / caveats | 部分 | check_error | ✅ caveats[] | command log | 部分 |
| 自动化测试 | 183 pytest + 真机 | 模拟 VISA 套件 | **~560 单测 + 真机** | 模拟器 | 未知 |

## 我们的优势

- DS1000Z-Plus 上覆盖最深：LA、MASK、REF、录制/回放、分段长采集、
  解码/事件表、MATH 选项，这些社区项目基本都没有。
- 全内存 RAW 默认逐点落盘（24M/12M/6M），不是屏幕 1200 点或 RLE 摘要。
- VXI-11 默认 + 超时 RST/重连，避免 5555 服务被半关闭会话卡死。
- 模拟/数字双查看器与数字事件流：模拟用 min/max 包络，数字用跳变 RLE +
  总线 lane；24M 数字采集导出约 13 KB，可直接在浏览器缩放/读数。
- 真机验证范围广：24M、4 通道、LA、MASK、REF、录制、解码、长采集等。

## 可进一步改进的点

1. **帧下载进一步加速**：已从约 0.83 s/帧降到 0.504 s/帧（100 帧 × 12k）；
   示波器侧首帧 DATA 读取约 0.6 s 是主要开销，剩余空间有限。
2. **触发参数 profile 全覆盖**：把 15 类触发 ~95 个参数做成机器可读能力表，
   逐项范围/枚举校验（当前是通用表 + 常见枚举校验）。
3. **多型号 / HTTP 传输**：如需多机共享或远程 MCP，可加 Streamable HTTP；
   当前 LAN + stdio 已满足本机使用。
4. **截图标注**：在截图上叠加光标/通道标签，便于文档。
5. **测试扩充**：183 项仍少于 masahiro 的 ~560 项，已补触发参数矩阵/API schema/USB mock，解码
   协议、长采集边界做成参数化测试。
6. **真实信号补测**：IIC/SPI 解码、串行触发、双源测量（5197 帧长采集已跑通）。

## 500 帧录制压力测试结果

- 12k 深度、D0、10 ms 间隔、触发源 CH1（相位漂移）：录制 **500 帧用 7.24 s**
  （实际约 14.5 ms/帧，含 6 ms 帧窗口 + 死区）。
- 下载 500×12,000 = **6,000,000 点**（uint8）耗时 **414.8 s**（约 0.83 s/帧，
  约 14.5 KB/s）；481/500 帧内容互异。
- **满容量实测（2026-12-08）**：12k 深度、10 ms 间隔，5197 帧录制完成（轮询
  观察约 70 s）；下载 5197×12,000 = 62,364,000 点用 **45 min 5 s**
  （约 0.52 s/帧），5167/5197 帧内容互异。
- 瓶颈是每帧的 SCPI 切换/前导查询，不是网络带宽；优化空间见上。

## 参考

- erebusnz/rigol-mcp: https://github.com/erebusnz/rigol-mcp
- masahiro-999/oscilloscope-mcp: https://github.com/masahiro-999/oscilloscope-mcp
- K-Dense-AI/labmcp-rigol-scope: https://pypi.org/project/labmcp-rigol-scope/
- scopebench-mcp: https://github.com/davehe929/scopebench-mcp
- HardwareMCP 示波器列表: https://hardwaremcp.khanex.ai/devices/oscilloscope
