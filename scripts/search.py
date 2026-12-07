#!/usr/bin/env python3
"""Local CLI search over data/index.sqlite (SQLite FTS5 BM25)."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "index.sqlite"
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def build_fts_query(raw_query: str) -> str:
    """Sanitize a free-text query into a safe FTS5 MATCH expression."""
    tokens = TOKEN_RE.findall(raw_query.strip())
    if not tokens:
        return ""
    return " ".join(f'"{t}"' for t in tokens)


def search_sqlite(
    db_path: Path,
    query: str,
    *,
    layer: str = "raw",
    source_type: str = "all",
    after: str = "",
    before: str = "",
    top: int = 8,
    max_per_source: int = 2,
) -> list[dict]:
    fts_q = build_fts_query(query)
    if not fts_q:
        return []

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    where = ["chunks_fts MATCH ?"]
    params: list[object] = [fts_q]
    if layer != "all":
        where.append("c.data_layer = ?")
        params.append(layer)
    if source_type != "all":
        where.append("c.source_type = ?")
        params.append(source_type)
    if after:
        where.append("c.published_at != '' AND c.published_at >= ?")
        params.append(after)
    if before:
        where.append("c.published_at != '' AND c.published_at <= ?")
        params.append(before)

    sql = f"""
        SELECT
            c.chunk_id, c.source_id, c.data_layer, c.source_type, c.title, c.section,
            c.author, c.speaker_id, c.stance_weight, c.source_family, c.source_url,
            c.published_at, c.published_at_precision, c.snapshot_at,
            c.source_snapshot_sha256, c.license, c.para_start, c.para_end,
            c.word_count, c.footnote_ids,
            snippet(chunks_fts, 2, '[', ']', '...', 40) AS excerpt,
            bm25(chunks_fts, 3.0, 1.5, 1.0) AS bm25_score
        FROM chunks_fts
        JOIN chunks c ON c.rowid = chunks_fts.rowid
        WHERE {' AND '.join(where)}
        ORDER BY bm25_score ASC
        LIMIT ?
    """
    params.append(max(top * 4, 24))
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    results: list[dict] = []
    per_family: dict[str, int] = {}
    for row in rows:
        fam = row["source_family"] or row["source_id"]
        if per_family.get(fam, 0) >= max_per_source:
            continue
        per_family[fam] = per_family.get(fam, 0) + 1
        results.append({
            "chunk_id": row["chunk_id"],
            "source_id": row["source_id"],
            "title": row["title"],
            "section": row["section"],
            "data_layer": row["data_layer"],
            "source_type": row["source_type"],
            "author": row["author"],
            "speaker_id": row["speaker_id"],
            "stance_weight": row["stance_weight"],
            "source_family": fam,
            "source_url": row["source_url"],
            "published_at": row["published_at"],
            "published_at_precision": row["published_at_precision"],
            "snapshot_at": row["snapshot_at"],
            "source_snapshot_sha256": row["source_snapshot_sha256"],
            "license": row["license"],
            "para_start": row["para_start"],
            "para_end": row["para_end"],
            "word_count": row["word_count"],
            "footnote_ids": json.loads(row["footnote_ids"]),
            "relevance_score": round(-float(row["bm25_score"]), 3),
            "excerpt": row["excerpt"],
        })
        if len(results) >= top:
            break
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="Search query")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--layer", choices=["raw", "derived", "all"], default="raw")
    parser.add_argument("--type", dest="source_type", default="all")
    parser.add_argument("--after", default="", help="Filter published_at >= YYYY or YYYY-MM")
    parser.add_argument("--before", default="", help="Filter published_at <= YYYY or YYYY-MM")
    parser.add_argument("--top", type=int, default=8)
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.db.is_file():
        raise SystemExit(f"Index not found at {args.db}. Run scripts/build_search_index.py first.")
    results = search_sqlite(
        args.db,
        args.query,
        layer=args.layer,
        source_type=args.source_type,
        after=args.after,
        before=args.before,
        top=args.top,
    )
    if args.as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return
    if not results:
        print("No matching passages found.")
        return
    for i, r in enumerate(results, 1):
        date_str = r["published_at"] or "undated"
        print(f"{i}. {r['title']} ({date_str}) [{r['chunk_id']}] score={r['relevance_score']}")
        print(f"   url: {r['source_url']} | layer={r['data_layer']} | stance={r['stance_weight']}")
        print(f"   {r['excerpt']}\n")


if __name__ == "__main__":
    main()
