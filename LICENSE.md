# 版权与许可 / Copyright and Licenses

本仓库采用分层许可（参考 `lizheng-open-context` 的做法），区分**代码**、**目录元数据**、**衍生阅读笔记**与**原作者保留权利的原文**：

| 类别 | 范围 | 许可 / 标记 | 说明 |
|---|---|---|---|
| 代码、脚本、MCP 服务与文档 | `scripts/` `mcp_server/` `tests/` `docs/` `README.md` | [MIT](LICENSES/MIT.txt) | 可自由使用、修改与分发，保留版权声明 |
| 结构化目录与索引元数据 | `catalog/` `config/` `index/` | [CC0 1.0](LICENSES/CC0-1.0.txt) | 纯事实性目录数据（标题、URL、日期、哈希），可自由使用 |
| 本仓库维护的衍生笔记与导读 | `context/` | [CC BY 4.0](LICENSES/CC-BY-4.0.txt) | 阅读地图、主题索引与 AI/人工导读；非 PG 本人原话，使用时请署名并回指原文 |
| Paul Graham 原文与第三方内容 | 本地拉取的 `corpus/`（已 `.gitignore`，不随公开仓库分发） | [Original Rights Retained](LICENSES/LicenseRef-Original-Rights-Retained.md) | 版权归 Paul Graham 及相应原作者所有；仅限本地自行拉取阅读、检索与合理短引用 |

## 共同约束

1. **注明出处**：引用 PG 原文时保留作者（Paul Graham）、文章标题、发表时间（`published_at`）和原始链接（`source_url`）。
2. **不冒充、不背书**：本项目为非官方社区工程，与 Paul Graham 或 Y Combinator 无关联，也不代表其背书。
3. **区分原话与衍生**：`context/` 下的导读、翻译或总结不是 Paul Graham 的原话，不得直接当作其原文引用。
