# Paul Graham · Open Context

面向人类与 AI Agent 的 Paul Graham 公开写作溯源知识库与检索工具链（架构灵感来自 [`sunyuzheng/lizheng-open-context`](https://github.com/sunyuzheng/lizheng-open-context)）。

本仓库旨在通过**三层数据分离（`raw` / `derived` / `structured`）**、**严格溯源元数据**、**离线钉死快照**与**克制的只读 MCP 接口**，让检索和引用 Paul Graham 的文章、观点演进与写作方法做到可核查、不幻觉、不越权。

> **非官方说明与版权边界**：本项目与 Paul Graham / Y Combinator 无关。Paul Graham 的文章版权归其本人所有（All Rights Reserved），本公开仓库**不直接分发全文**，而是提供结构化目录、抓取清洗脚本、本地索引构建器与 MCP Server，由使用者在本地拉取并构建自己的检索库。详见 [LICENSE.md](LICENSE.md)。

## 目录结构

| 目录 | 数据层 | 是否入库 | 用途 |
|---|---|---|---|
| `catalog/` | `structured` | 是 | 文章、HN 评论、外部访谈等结构化目录（`.jsonl`），仅作发现与溯源 |
| `corpus/` | `raw` | **否（`.gitignore`）** | 本地拉取清洗后的原始 Markdown 语料（保留发表日期、原文链接与脚注） |
| `context/` | `derived` | 是 | 衍生阅读地图、主题索引、观点时间线与写作技法卡片（非本人原话） |
| `index/` | `structured` | 是 | 按时间、主题生成的导航索引 |
| `scripts/` | — | 是 | 抓取、清洗、校验、建索引与本地 CLI 检索脚本 |
| `mcp_server/` | — | 是 | 暴露 `knowledge_status` / `list_sources` / `search` / `get_source` / `get_passage` 的只读 MCP 服务 |
| `data/` | — | **否（`.gitignore`）** | 本地构建的 SQLite FTS5 / 向量混合检索索引与快照 |
| `docs/` | — | 是 | 数据模型、引用协议与接入说明 |

## 规划路线

- [x] Phase 0：初始化公开仓库、分层目录与多许可规范
- [ ] Phase 1：抓取 `paulgraham.com/articles.html` 全量 Essays，解析发表日期与脚注，生成 `catalog/essays.jsonl` 与本地 `corpus/essays/`
- [ ] Phase 2：构建本地离线混合检索索引（SQLite FTS5 + 语义向量）与 `release-manifest.json`
- [ ] Phase 3：实现只读 MCP Server（5 个核心工具）与本地 CLI 检索验证
- [ ] Phase 4：扩展 Hacker News `pg` 账号评论与 `context/` 衍生阅读地图

## 许可

- 代码与文档：`MIT`（见 [LICENSE](LICENSE)）
- 目录元数据：`CC0 1.0`
- 衍生阅读笔记：`CC BY 4.0`
- Paul Graham 原文：原作者保留权利（`LicenseRef-Original-Rights-Retained`），仅本地拉取，不随本仓库分发

详情见 [LICENSE.md](LICENSE.md)。
