# 贡献指南

## 开发环境

- Windows 10+ / Python 3.11+
- 安装：`python -m pip install -e ".[dev]"`
- 无硬件也可运行 mock 测试。

## 提交前检查

```bash
python -m pytest -q
python -m ruff check src tests
```

## 修改约定

- **协议/命令**：先对照 RIGOL 官方编程手册核对语法、参数范围和回读值，再改
  `src/ds1104z_mcp/instrument/`；同步更新 `docs/scpi-coverage.md`。
- **真机行为差异**：记录到 `docs/scpi-coverage.md` 与
  `docs/hardware-checklist.md`。
- **新增 MCP 工具**：同时补 CLI 子命令、README 工具表、测试；
  工具 docstring 写清前提条件与限制。
- **数据格式**：采集目录、`meta.json`、`index.json` 的兼容性优先；
  改变 schema 时提升 `schema_version` 并写迁移说明。
- **安全**：不要封装校准、固件升级等高风险写操作；不要要求用户重启/断电
  示波器来恢复连接（客户端 RST/重连优先）。
- **第三方内容**：`docs/vendor/`、`docs/research/` 仅本地参考，不提交。

## 提交信息

使用祈使句、说明“为什么”而非只写“改了什么”。一个提交尽量只做一件事。
