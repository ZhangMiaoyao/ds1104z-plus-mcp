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

## 仓库边界与内部记录

- 公开仓库是从脱敏工作树重建的干净历史；不要在提交中写入内网 IP、
  仪器序列号、Windows 用户路径、口令或密钥。
- `docs/notes/*.md`（`contracts/` 除外）和 `docs/sessions/` 是本地维护/评审
  记录，默认被 `.gitignore` 排除，不随公开仓库分发。
- `docs/vendor/` 和 `docs/research/` 是本地参考资料，不提交。
- README 的“当前状态”只描述产品能力、验证范围和限制；仓库维护、脱敏和
  内部记录边界写在本文件或 `docs/README.md`。

## 提交信息

使用祈使句、说明“为什么”而非只写“改了什么”。一个提交尽量只做一件事。
