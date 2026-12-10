# 文档索引

DS1104Z-Plus MCP 的全部文档按用途分组。面向使用者的入口是根目录
[README.md](../README.md)，开发/维护约定见
[../CONTRIBUTING.md](../CONTRIBUTING.md)。

## 产品与需求

| 文档 | 内容 |
|---|---|
| [setup.md](setup.md) | 环境、依赖、LAN/USB 驱动、MCP 配置、排障 |
| [requirements.md](requirements.md) | 定位、目标/非目标、功能与非功能需求、验收标准 |
| [architecture.md](architecture.md) | 分层、数据流、关键设计 |
| [open-source-comparison.md](open-source-comparison.md) | 与社区 MCP 项目的覆盖度对比 |
| [release.md](release.md) | 公开发布物、验证范围、README 示例数据来源、发布校验清单 |

## 协议与硬件

| 文档 | 内容 |
|---|---|
| [scpi-coverage.md](scpi-coverage.md) | SCPI 命令覆盖表、手册页码映射、固件差异 |
| [hardware-checklist.md](hardware-checklist.md) | 真机联调清单与历史结果 |

## 契约与示例

| 位置 | 内容 |
|---|---|
| [notes/contracts/](notes/contracts/) | 公共 MCP/CLI/方法签名契约快照 |
| [examples/](examples/) | 可直接打开的查看器示例 |

## 本地参考资料（不随仓库分发）

| 目录 | 内容 |
|---|---|
| `vendor/` | RIGOL 官方编程/用户/数据手册及提取文本（版权归 RIGOL） |
| `research/` | 第三方项目的只读参考副本、机器可读配置片段 |

这两个目录已被 `.gitignore` 排除，公开发布时不包含其内容；需要手册请从
RIGOL 官网获取对应型号的最新版本。

## 本地内部记录（不随仓库分发）

| 位置 | 内容 |
|---|---|
| `notes/` | 重构、评审、真机矩阵等内部笔记；`notes/contracts/` 例外，随仓库公开 |
| `sessions/` | 每日实质性会话记录 |

这些内部记录默认被 `.gitignore` 排除，只在本地工作树中查看；公开文档中需要
引用时使用纯文本路径，不假设读者能访问本地文件。

## 维护约定

- 新增功能：同步更新 `requirements.md`（若需求变化）、README 工具表、
  `scpi-coverage.md`、`hardware-checklist.md`。
- 发布新版本：更新 `CHANGELOG.md` 和 `release.md`，记录发行物、验证范围、
  示例数据来源和已知限制。
- 文档中的路径使用仓库相对路径；命令尽量可直接复制执行。
- 不在文档中写入明文口令、密钥或第三方受版权保护的全文。
