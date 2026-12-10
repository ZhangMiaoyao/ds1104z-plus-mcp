# 辅助脚本

这些是开发/真机回归用的辅助脚本，不属于 `ds1104z_mcp` 包，也不会被安装为
console script。运行前先 `python -m pip install -e ".[dev]"`。

| 脚本 | 用途 |
|---|---|
| `start_mcp.cmd` | 从源码目录启动 MCP stdio 服务（自动设置 captures/logs 目录） |
| `hw_digital_capture.py` | 数字通道全深度 RAW 采集 + 存储的真机回归 |
| `probes/probe_digital.py` | 直接读一段数字 RAW，打印前导、唯一字节、占空比/跳变统计 |
| `probes/probe_la_queries.py` | 在独立 VXI-11 链接上逐条探测 LA 查询，定位超时命令 |

`probes/` 下的脚本是排障用的一次性工具，可能随固件差异失效；正式功能以
`src/ds1104z_mcp/` 与 MCP/CLI 为准。
