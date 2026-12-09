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
MAX_FTS_TOKENS = 32
MAX_CJK_TERMS = 12
VALID_SEARCH_LAYERS = {"", "raw", "derived", "all"}
ENGLISH_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "don",
    "for", "from", "how", "i", "in", "is", "it", "of", "on", "or",
    "s", "should", "t", "that", "the", "to", "what", "when", "where",
    "who", "why", "with", "without", "you", "your",
})


def normalize_before_bound(value: str) -> str:
    """Expand YYYY / YYYY-MM upper bounds so lexicographic <= includes that year/month."""
    s = value.strip()
    if len(s) == 4:
        return f"{s}-12-31"
    if len(s) == 7:
        return f"{s}-31"
    return s


def extract_fts_tokens(raw_query: str) -> list[str]:
    """Extract lowercase deduplicated ASCII/alphanumeric tokens, capped at MAX_FTS_TOKENS."""
    seen: set[str] = set()
    tokens: list[str] = []
    for match in TOKEN_RE.findall(raw_query.strip()):
        tok = match.lower()
        if tok in seen:
            continue
        seen.add(tok)
        tokens.append(tok)
        if len(tokens) >= MAX_FTS_TOKENS:
            break
    return tokens


def build_fts_queries(raw_query: str) -> tuple[str, str]:
    """Return (and_query, or_query) FTS5 MATCH expressions."""
    tokens = extract_fts_tokens(raw_query)
    if not tokens:
        return "", ""
    and_query = " ".join(f'"{t}"' for t in tokens)
    filtered = [t for t in tokens if len(t) > 1 and t not in ENGLISH_STOPWORDS]
    if not filtered:
        filtered = tokens
    or_query = " OR ".join(f'"{t}"' for t in filtered)
    return and_query, or_query


def build_fts_query(raw_query: str) -> str:
    """Sanitize a free-text query into a safe FTS5 MATCH expression."""
    and_query, _ = build_fts_queries(raw_query)
    return and_query


def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return 0x3400 <= cp <= 0x9FFF


def extract_cjk_terms(raw_query: str) -> list[str]:
    """Extract unique CJK bigrams (or single char for 1-char runs), capped at MAX_CJK_TERMS."""
    runs: list[str] = []
    cur: list[str] = []
    for ch in raw_query:
        if _is_cjk(ch):
            cur.append(ch)
        elif cur:
            runs.append("".join(cur))
            cur = []
    if cur:
        runs.append("".join(cur))

    seen: set[str] = set()
    terms: list[str] = []
    for run in runs:
        candidates = [run] if len(run) == 1 else [run[i : i + 2] for i in range(len(run) - 1)]
        for term in candidates:
            if term in seen:
                continue
            seen.add(term)
            terms.append(term)
            if len(terms) >= MAX_CJK_TERMS:
                return terms
    return terms


def _build_cjk_excerpt(text: str, terms: list[str], max_chars: int = 220) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean
    match_idx = -1
    for term in terms:
        idx = clean.find(term)
        if idx >= 0 and (match_idx < 0 or idx < match_idx):
            match_idx = idx
    start = max(0, match_idx - max_chars // 4) if match_idx > 0 else 0
    end = min(len(clean), start + max_chars)
    if end - start < max_chars:
        start = max(0, end - max_chars)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


def _format_hits(
    rows: list[sqlite3.Row],
    *,
    top: int,
    max_per_source: int,
    cjk_terms: list[str] | None = None,
) -> list[dict]:
    results: list[dict] = []
    per_family: dict[str, int] = {}
    for row in rows:
        fam = row["source_family"] or row["source_id"]
        if per_family.get(fam, 0) >= max_per_source:
            continue
        per_family[fam] = per_family.get(fam, 0) + 1
        if cjk_terms is not None:
            score = float(row["match_score"])
            excerpt = _build_cjk_excerpt(row["text"], cjk_terms)
        else:
            score = round(-float(row["bm25_score"]), 3)
            excerpt = row["excerpt"]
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
            "relevance_score": score,
            "excerpt": excerpt,
        })
        if len(results) >= top:
            break
    return results


def _run_fts_query(
    conn: sqlite3.Connection,
    fts_q: str,
    *,
    layer: str,
    source_type: str,
    after: str,
    before: str,
    fetch_limit: int,
) -> list[sqlite3.Row]:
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
        params.append(after.strip())
    if before:
        where.append("c.published_at != '' AND c.published_at <= ?")
        params.append(normalize_before_bound(before))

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
    params.append(fetch_limit)
    return conn.execute(sql, params).fetchall()


def _run_cjk_query(
    conn: sqlite3.Connection,
    terms: list[str],
    *,
    layer: str,
    source_type: str,
    after: str,
    before: str,
    fetch_limit: int,
) -> list[sqlite3.Row]:
    score_exprs = []
    match_exprs = []
    score_params: list[object] = []
    match_params: list[object] = []
    for term in terms:
        pat = f"%{term}%"
        score_exprs.append("(CASE WHEN c.title LIKE ? OR c.section LIKE ? OR c.text LIKE ? THEN 1 ELSE 0 END)")
        match_exprs.append("(c.title LIKE ? OR c.section LIKE ? OR c.text LIKE ?)")
        score_params.extend([pat, pat, pat])
        match_params.extend([pat, pat, pat])

    where = [f"({' OR '.join(match_exprs)})"]
    params: list[object] = [*score_params, *match_params]
    if layer != "all":
        where.append("c.data_layer = ?")
        params.append(layer)
    if source_type != "all":
        where.append("c.source_type = ?")
        params.append(source_type)
    if after:
        where.append("c.published_at != '' AND c.published_at >= ?")
        params.append(after.strip())
    if before:
        where.append("c.published_at != '' AND c.published_at <= ?")
        params.append(normalize_before_bound(before))

    sql = f"""
        SELECT
            c.chunk_id, c.source_id, c.data_layer, c.source_type, c.title, c.section,
            c.author, c.speaker_id, c.stance_weight, c.source_family, c.source_url,
            c.published_at, c.published_at_precision, c.snapshot_at,
            c.source_snapshot_sha256, c.license, c.para_start, c.para_end,
            c.word_count, c.footnote_ids, c.text,
            ({' + '.join(score_exprs)}) AS match_score
        FROM chunks c
        WHERE {' AND '.join(where)}
        ORDER BY match_score DESC, c.published_at DESC, c.chunk_id ASC
        LIMIT ?
    """
    params.append(fetch_limit)
    return conn.execute(sql, params).fetchall()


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
    if layer not in VALID_SEARCH_LAYERS:
        raise ValueError(f"invalid layer {layer!r}: expected raw, derived, or all")
    effective_layer = layer or "raw"
    fetch_limit = max(top * 8, 64)

    and_q, or_q = build_fts_queries(query)
    if not and_q:
        cjk_terms = extract_cjk_terms(query)
        if not cjk_terms:
            return []
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            rows = _run_cjk_query(
                conn,
                cjk_terms,
                layer=effective_layer,
                source_type=source_type,
                after=after,
                before=before,
                fetch_limit=fetch_limit,
            )
        finally:
            conn.close()
        return _format_hits(rows, top=top, max_per_source=max_per_source, cjk_terms=cjk_terms)

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = _run_fts_query(
            conn,
            and_q,
            layer=effective_layer,
            source_type=source_type,
            after=after,
            before=before,
            fetch_limit=fetch_limit,
        )
        if not rows and or_q and or_q != and_q:
            rows = _run_fts_query(
                conn,
                or_q,
                layer=effective_layer,
                source_type=source_type,
                after=after,
                before=before,
                fetch_limit=fetch_limit,
            )
    finally:
        conn.close()

    return _format_hits(rows, top=top, max_per_source=max_per_source)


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
