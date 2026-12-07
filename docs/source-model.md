# Source Model (`pg-open-context`)

本项目的核心数据模型采用三层分离（`raw` / `derived` / `structured`）与严格溯源字段，确保检索、引用与回答可核查。

## 三层数据

| 层级 (`data_layer`) | 存储位置 | 是否入库 | 用途与权限 |
| --- | --- | --- | --- |
| `raw` | `corpus/`（本地 `.gitignore`） | 否 | 一手原始文本（PG Essays、后续 HN 评论与访谈）。**默认检索层**，唯一可证明 PG 原话与立场的证据层。 |
| `derived` | `context/` | 是（`CC BY 4.0`） | 社区/AI 维护的阅读地图、主题索引与导读笔记。`stance_weight` 固定为 `secondary-only`，不得冒充本人原话。 |
| `structured` | `catalog/*.jsonl`、`index/*.md` | 是（`CC0 1.0`） | 纯事实性目录元数据（标题、URL、发表日期、字数、脚注数、SHA256），用于发现与溯源，不含正文。 |

## 核心字段契约

每个来源（`sources`）与切块（`chunks`）携带以下核心溯源字段：

- **身份与定位**：`id`（如 `pg-essay-ds`）、`chunk_id`（如 `pg-essay-ds#p001-p005`）、`source_family`、`source_type`（`essay` / `hn-comment` / `interview` / `context`）、`source_url`、`title`
- **归属与立场**：`author`、`speaker_id`（`pg` / `unknown` / `""`）、`stance_weight`（`direct` / `direct-reply` / `secondary-only` / `not-evidence`）、`data_layer`
- **时间与版本**：`published_at`（`YYYY-MM-DD` / `YYYY-MM` / `YYYY` / `""`）、`published_at_precision`（`day` / `month` / `year` / `unknown`）、`snapshot_at`、`source_snapshot_sha256`、`content_sha256`、`license`

## 脚注与切块规则

- 正文按自然段聚合成块（目标 ~420 词，上限 ~560 词），块 ID 稳定为 `<source_id>#p<start>-p<end>`。
- 若正文段落中引用了 `[n]` 脚注，建索引时自动将对应脚注文本内联附在块尾（同时保留 `## Notes` 独立块 `<source_id>#notes-01`），防止检索命中正文时丢失关键限定条件。
