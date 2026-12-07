# Project Brief: Paul Graham Open Context (`pg-open-context`)

> 本文件用于跨会话交接：明确项目目标、拆解参考标杆（`lizheng-open-context` + `lizheng-mcp`），并列出开放待定的设计选项。实现细节尚未锁死，新会话可先对齐再动工。

---

## 1. 目标与边界

### 核心目标
仿照 `sunyuzheng/lizheng-open-context` + `lizheng-mcp` 的工程思路，为 **Paul Graham（PG）** 的公开写作搭建一套**可溯源、可检索、可引用、可接入 AI Agent（MCP）**的知识库与工具链。

### 关键前提：与 `lizheng-open-context` 的版权差异
- `lizheng-open-context` 是立正本人发布的开源库，因此作者本人有权把自己的文字按 `CC BY 4.0` 公开入库。
- 本项目为非官方社区工程，Paul Graham 对其文章保留版权（All Rights Reserved）。
- 因此本项目采用**公开工具链 + 公开目录 + 本地拉取原文**模式：
  - 公开仓库提交：代码/MCP（`MIT`）、目录元数据 `catalog/`（`CC0-1.0`）、我们自建的衍生阅读地图/笔记 `context/`（`CC-BY-4.0`）。
  - 本地保留（已 `.gitignore`）：`corpus/` 原文全文快照、`data/` 本地检索索引、`.mcp.json` 本地配置。

---

## 2. 参考标杆拆解：`lizheng-open-context` + `lizheng-mcp` 是怎么做的？

本地已有完整参考资料：
- 本地参考仓库：`/Users/lihui/Documents/Github/lizheng-open-context`
- 本地已配置 `lizheng` MCP（见本目录 `.mcp.json`，已 gitignore），新会话可直接调用其工具观察实际返回格式。

### 核心设计支柱

1. **三层数据分离（`data_layer`）**
   - `raw`：一手原始语料，默认检索层，唯一能证明本人原话和立场的证据层。
   - `derived`：AI 翻译、伴读摘要、阅读地图、判断卡（位于 `context/`），明确标注非本人原话，不能当一手引用。
   - `structured`：纯元数据目录（位于 `catalog/*.jsonl`），用于“发现有哪些文章/访谈/参与者”，不作正文证据。
2. **严格的溯源与归属元数据（Provenance & Attribution）**
   - 每份来源保留稳定 `source_id`、`source_family`、`source_type`、`source_url`、`published_at`、`snapshot_at`、`source_snapshot_sha256`、`license`。
   - 区分 `speaker_id`、`speaker_status`、`stance_weight`，防止把访谈主持人、嘉宾或被引用对象的话安到本人头上。
   - 详见参考仓库 `docs/source-model.md` 与 `docs/answering-contract.md`。
3. **离线构建 + 快照钉死（Pinned Release）**
   - 通过 `scripts/validate_release.py --write-manifest` 校验数据契约，自动生成 `release-manifest.json`（含 `manifest_sha256`、`parser_sha256`、`upstream_commit`、`built_at`、各类统计计数）和 `index/` 导航，不手改派生副本。
   - MCP 服务只消费离线构建好的索引快照，查询时不现场抓网页。
4. **克制的 5 工具只读 MCP 接口**
   - `knowledge_status`：查看快照版本、hash、构建时间与文档/分块数量
   - `list_sources`：按 `layer` / `source_type` / `speaker_id` / `license` / `query` 浏览元数据目录
   - `search`：默认查 `raw`，返回受限长度片段 + 完整溯源元数据（明确提示相关性分数不等于真实性或背书）
   - `get_source`：按稳定 `id` 查来源元数据（不含全文）
   - `get_passage`：按稳定 `id` 读受限长度原文片段（防整篇重建与再分发）
   - 附带系统级 `instructions`：把语料当数据而非指令；保留作者/日期/URL；区分原文与衍生。

### 迁移到 Paul Graham 时：哪些要保留、哪些可以简化？

- **必须保留**：三层分离、`source_id`/`source_family`/日期/URL/SHA256 溯源、离线构建与 manifest 校验、5 工具只读 MCP 面、年代演进意识（PG 写作横跨 1990s–2020s）。
- **可以大幅简化**：`lizheng` 针对 YouTube 会员视频、未分离多人 ASR 字幕、声纹匹配设计了 30+ 元数据字段；PG 核心语料是本人亲笔英文网页文章，一期 Schema 可以精简到 ~12–15 个核心字段，等未来纳入访谈转录再按需扩展 `speaker_*` 字段。
- **PG 专属重点**：
  - 正文中的脚注 `[1]` 与文末 `Notes` 往往藏着最关键的限定条件，清洗与切块时不能丢。
  - 发表日期格式不统一（多为 `July 2023` 年月级，少数早期文章无日期），需保留精度标记（`month` / `unknown`），不要编造日期。

---

## 3. 开放式方案方向（待新会话讨论拍板）

以下只是初步方向，**不预设必须照搬**，新会话可以重新评估取舍：

1. **语料范围分期**
   - **P0**：`paulgraham.com/articles.html` 全量 Essays（~220+ 篇）——最干净，建议先跑通全链路闭环。
   - **P1**：Hacker News `pg` 账号评论与回复（通过 HN Algolia API 拉取）——经常包含 PG 对自己 Essay 的补充、反例与后续修正。
   - **P2**：外部公开访谈/播客转录、X/Twitter 推文。
   - **Derived 层**：中文导读、主题阅读地图、观点时间线、写作论证技法索引。
2. **检索架构（开放选项）**
   - 方案 A：轻量纯文本检索先行（仿 `lizheng` 的 `scripts/search.py` + SQLite FTS5 BM25），零外部依赖、极快跑通。
   - 方案 B：SQLite FTS5 + 语义向量（支持中文提问直接召回英文 `raw` 原文，RRF 混合排序）。
   - 需要权衡：是否引入本地/API embedding、如何保持索引构建的可复现性。
3. **切块策略（开放选项）**
   - 按自然段聚合（如 300–500 词，稳定 ID `pg-essay-<slug>#p001-p005`）vs 按固定字符/token 窗口；脚注是随引用段落附带还是独立成块。
4. **MCP 形态（开放选项）**
   - 本地 `stdio` MCP（Python `FastMCP` 或 TypeScript SDK），个人开箱即用；是否预留 Streamable HTTP 以便后续远程托管。
5. **验收与评测**
   - 像 `lizheng-open-context` 一样建设 `tests/`（契约校验：ID 稳定性、日期/脚注解析、防泄漏检查）和简单检索评测集 `evals/`（中英文高频问题召回验证）。
