# Paul Graham · Open Context

面向人类与 AI Agent 的 Paul Graham 公开写作溯源知识库与检索工具链（架构灵感来自 [`sunyuzheng/lizheng-open-context`](https://github.com/sunyuzheng/lizheng-open-context)）。

本项目通过**三层数据分离（`raw` / `derived` / `structured`）**、**严格溯源元数据**、**离线钉死快照**与**克制的只读 Go MCP 服务**，让检索和引用 Paul Graham 的文章、脚注与跨年代观点演进做到可核查、不幻觉、不越权。

> **非官方说明与版权边界**：本项目与 Paul Graham / Y Combinator 无关。Paul Graham 的文章版权归其本人所有（All Rights Reserved），本公开仓库**不分发原文全文**，仅提供结构化目录、抓取清洗脚本、本地 SQLite FTS5 索引构建器与 Go MCP Server，由使用者在本地拉取并构建自己的检索库。详见 [LICENSE.md](LICENSE.md)。

## 快速开始

整个数据管道使用 Python 3.9+ 标准库（零第三方依赖），MCP Server 使用纯 Go（零 CGO）。

```bash
# 1. 本地拉取 Paul Graham Essays 与 Hacker News `pg` 评论到 corpus/（.gitignore），并更新 catalog/
python3 scripts/fetch_essays.py
python3 scripts/fetch_hn.py

# 2. 生成离线 SQLite FTS5 检索索引（data/index.sqlite）
python3 scripts/build_search_index.py

# 3. 本地 CLI 验证检索（支持英文 AND->OR 回退、年代过滤与中文衍生阅读地图检索）
python3 scripts/search.py "do things that don't scale" --layer raw --type essay --top 5
python3 scripts/search.py "创业初期怎么找用户" --layer derived --top 5

# 4. 生成导航索引、Essay↔HN 关联与 release-manifest.json，并运行全量验证门禁
python3 scripts/validate_release.py --write-manifest
./scripts/verify.sh

# 5. 编译并运行只读 Go MCP Server（默认 stdio 模式）
cd mcp_server
go build -o ../data/pg-open-context-mcp .
../data/pg-open-context-mcp --db ../data/index.sqlite
```

### MCP 客户端配置示例（`stdio`）

```json
{
  "mcpServers": {
    "pg-open-context": {
      "command": "/path/to/pg-open-context/data/pg-open-context-mcp",
      "args": ["--db", "/path/to/pg-open-context/data/index.sqlite"]
    }
  }
}
```

也支持无状态 Streamable HTTP 模式（暴露 `POST /mcp` 与 `GET /healthz`）：

```bash
./data/pg-open-context-mcp --db ./data/index.sqlite --transport streamable-http --addr 127.0.0.1:8080
```

### 检索与引用行为说明

- **SQLite FTS5 BM25（`porter unicode61`）**：默认先执行精确 `AND` 匹配；若自然语言多词查询返回 0 条，则自动去除英文停用词后回退到 `OR` 查询（最多 32 个词项），并按 `source_family` 限流去重。
- **中文衍生层检索**：当查询不含 ASCII 词项且包含中文字符时，自动提取中文二元组（bigram）回退匹配 `context/` 下的双语阅读地图（`layer="derived"`），便于先定位 `pg-essay-*` ID，再回到 `layer="raw"` 核查原文。
- **语料分层与权重**：查询正式长文观点建议使用 `source_type="essay"`（`stance_weight="direct"`）；查阅 HN 追问与补充讨论使用 `source_type="hn-comment"`（`stance_weight="direct-reply"`），并保留原帖上下文与发表日期（`before="YYYY"` / `"YYYY-MM"` 均包含该整年/整月）。

## 目录结构

| 目录 | 数据层 | 是否入库 | 用途 |
| --- | --- | --- | --- |
| `catalog/` | `structured` | 是（CC0 1.0） | Essays（`essays.jsonl`）与 HN 评论（`hn.jsonl`）结构化目录，纯事实元数据，不含正文 |
| `corpus/` | `raw` | **否（`.gitignore`）** | 本地拉取清洗后的原始 Markdown 语料（Essays 与 HN 评论，保留发表日期、原文链接与脚注） |
| `context/` | `derived` | 是（CC BY 4.0） | 双语衍生阅读地图（`reading-map.md`）与脚本生成的 Essay↔HN 追问关联（`essay-hn-followups.md`，非本人原话） |
| `index/` | `structured` | 是（CC0 1.0） | 脚本自动生成的按年代/来源导航索引（见 [INDEX.md](INDEX.md)） |
| `evals/` | — | 是（MIT） | 检索与引用协议评测题集（`evals/questions.jsonl`） |
| `scripts/` | — | 是（MIT） | 抓取、清洗、切块、SQLite FTS5 建索引、CLI 检索、发布校验与统一门禁脚本（`verify.sh`） |
| `mcp_server/` | — | 是（MIT） | Go 只读 MCP 服务（5 工具：`knowledge_status` / `list_sources` / `search` / `get_source` / `get_passage`，支持 `stdio` 与无状态 `streamable-http`） |
| `data/` | — | **否（`.gitignore`）** | 本地构建的 `index.sqlite`、`local-index-manifest.json`、原始 HTML/JSON 缓存与编译产物 |
| `docs/` | — | 是（MIT） | [数据模型](docs/source-model.md)、[回答与引用协议](docs/answering-contract.md) |
| `tests/` | — | 是（MIT） | 解析器、索引管道、检索回退与发布校验单元测试 |

## 规划路线

- [x] Phase 0：初始化公开仓库、分层目录与多许可规范
- [x] Phase 1：抓取 `paulgraham.com/articles.html` 全量 Essays，解析发表日期与脚注，生成 `catalog/essays.jsonl` 与本地 `corpus/essays/`
- [x] Phase 2：构建离线 SQLite FTS5 索引（含脚注内联附带）、本地 CLI 检索与 `validate_release.py` + `release-manifest.json`
- [x] Phase 3：实现 Go 只读 MCP Server（5 个核心工具，`stdio` + 无状态 `streamable-http`）与端到端测试
- [x] Phase 4：扩展 Hacker News `pg` 账号评论、`context/` 双语阅读地图与 Essay↔HN 关联、`evals/questions.jsonl` 与检索回退优化

## 许可

- 代码与文档：`MIT`（见 [LICENSE](LICENSE)）
- 目录元数据：`CC0 1.0`
- 衍生阅读笔记：`CC BY 4.0`
- Paul Graham 原文：原作者保留权利（`LicenseRef-Original-Rights-Retained`），仅本地拉取，不随本仓库分发

详情见 [LICENSE.md](LICENSE.md)。
