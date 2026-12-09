#!/usr/bin/env python3
"""Build the local SQLite FTS5 search index (data/index.sqlite) and data/local-index-manifest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from chunker import chunk_derived_markdown, chunk_essay, chunk_hn_comment
from pg_parser import parse_markdown_front_matter

SCHEMA_VERSION = 1

DDL = """
PRAGMA journal_mode = DELETE;
PRAGMA synchronous = NORMAL;

CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE sources (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    source_family TEXT NOT NULL,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    speaker_id TEXT NOT NULL,
    stance_weight TEXT NOT NULL,
    data_layer TEXT NOT NULL,
    source_url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    published_at_precision TEXT NOT NULL,
    snapshot_at TEXT NOT NULL,
    source_snapshot_sha256 TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    footnote_count INTEGER NOT NULL,
    license TEXT NOT NULL,
    corpus_relpath TEXT NOT NULL
);

CREATE TABLE chunks (
    rowid INTEGER PRIMARY KEY AUTOINCREMENT,
    chunk_id TEXT UNIQUE NOT NULL,
    source_id TEXT NOT NULL,
    data_layer TEXT NOT NULL,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    section TEXT NOT NULL,
    author TEXT NOT NULL,
    speaker_id TEXT NOT NULL,
    stance_weight TEXT NOT NULL,
    source_family TEXT NOT NULL,
    source_url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    published_at_precision TEXT NOT NULL,
    snapshot_at TEXT NOT NULL,
    source_snapshot_sha256 TEXT NOT NULL,
    license TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    para_start INTEGER NOT NULL,
    para_end INTEGER NOT NULL,
    word_count INTEGER NOT NULL,
    footnote_ids TEXT NOT NULL,
    text TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES sources(id)
);

CREATE INDEX idx_chunks_source_id ON chunks(source_id);
CREATE INDEX idx_chunks_layer_type ON chunks(data_layer, source_type);
CREATE INDEX idx_chunks_published_at ON chunks(published_at);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    title,
    section,
    text,
    content='chunks',
    content_rowid='rowid',
    tokenize='porter unicode61'
);
"""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_index(
    root: Path = ROOT,
    db_path: Path | None = None,
    manifest_path: Path | None = None,
) -> dict:
    db_path = db_path or (root / "data" / "index.sqlite")
    manifest_path = manifest_path or (root / "data" / "local-index-manifest.json")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_db = db_path.with_suffix(".sqlite.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(str(tmp_db))
    conn.executescript(DDL)

    raw_sources = 0
    derived_sources = 0
    structured_sources = 0
    total_chunks = 0
    corpus_hasher = hashlib.sha256()

    # 1. Index raw essays from corpus/essays/*.md
    essays_dir = root / "corpus" / "essays"
    essay_files = sorted(essays_dir.glob("*.md")) if essays_dir.is_dir() else []
    for path in essay_files:
        raw_text = path.read_text(encoding="utf-8")
        corpus_hasher.update(path.name.encode("utf-8"))
        corpus_hasher.update(hashlib.sha256(raw_text.encode("utf-8")).digest())
        meta, body = parse_markdown_front_matter(raw_text)
        source_id = meta["id"]
        relpath = path.relative_to(root).as_posix()

        conn.execute(
            """
            INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                source_id,
                meta.get("slug", path.stem),
                meta.get("source_family", source_id),
                meta.get("source_type", "essay"),
                meta["title"],
                meta.get("author", "Paul Graham"),
                meta.get("speaker_id", "pg"),
                meta.get("stance_weight", "direct"),
                "raw",
                meta.get("source_url", ""),
                meta.get("published_at", ""),
                meta.get("published_at_precision", "unknown"),
                meta.get("snapshot_at", ""),
                meta.get("source_snapshot_sha256", ""),
                meta.get("content_sha256", ""),
                int(meta.get("word_count", 0)),
                int(meta.get("footnote_count", 0)),
                meta.get("license", "LicenseRef-Original-Rights-Retained"),
                relpath,
            ),
        )
        raw_sources += 1

        for chunk in chunk_essay(source_id, body):
            conn.execute(
                """
                INSERT INTO chunks (
                    chunk_id, source_id, data_layer, source_type, title, section,
                    author, speaker_id, stance_weight, source_family, source_url,
                    published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
                    license, chunk_index, para_start, para_end, word_count, footnote_ids, text
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    chunk.chunk_id,
                    source_id,
                    "raw",
                    meta.get("source_type", "essay"),
                    meta["title"],
                    chunk.section,
                    meta.get("author", "Paul Graham"),
                    meta.get("speaker_id", "pg"),
                    meta.get("stance_weight", "direct"),
                    meta.get("source_family", source_id),
                    meta.get("source_url", ""),
                    meta.get("published_at", ""),
                    meta.get("published_at_precision", "unknown"),
                    meta.get("snapshot_at", ""),
                    meta.get("source_snapshot_sha256", ""),
                    meta.get("license", "LicenseRef-Original-Rights-Retained"),
                    chunk.chunk_index,
                    chunk.para_start,
                    chunk.para_end,
                    chunk.word_count,
                    json.dumps(chunk.footnote_ids),
                    chunk.text,
                ),
            )
            total_chunks += 1

    # 1b. Index raw HN comments from corpus/hn/*.md
    hn_dir = root / "corpus" / "hn"
    hn_files = sorted(hn_dir.glob("*.md")) if hn_dir.is_dir() else []
    for path in hn_files:
        raw_text = path.read_text(encoding="utf-8")
        corpus_hasher.update(f"hn/{path.name}".encode("utf-8"))
        corpus_hasher.update(hashlib.sha256(raw_text.encode("utf-8")).digest())
        meta, body = parse_markdown_front_matter(raw_text)
        source_id = meta["id"]
        relpath = path.relative_to(root).as_posix()

        conn.execute(
            """
            INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                source_id,
                meta.get("slug", path.stem),
                meta.get("source_family", source_id),
                meta.get("source_type", "hn-comment"),
                meta["title"],
                meta.get("author", "Paul Graham"),
                meta.get("speaker_id", "pg"),
                meta.get("stance_weight", "direct-reply"),
                "raw",
                meta.get("source_url", ""),
                meta.get("published_at", ""),
                meta.get("published_at_precision", "day"),
                meta.get("snapshot_at", ""),
                meta.get("source_snapshot_sha256", ""),
                meta.get("content_sha256", ""),
                int(meta.get("word_count", 0)),
                int(meta.get("footnote_count", 0)),
                meta.get("license", "LicenseRef-Original-Rights-Retained"),
                relpath,
            ),
        )
        raw_sources += 1

        story_section = str(meta.get("story_title") or "").strip() or "Comment"
        for chunk in chunk_hn_comment(source_id, body, section=story_section):
            conn.execute(
                """
                INSERT INTO chunks (
                    chunk_id, source_id, data_layer, source_type, title, section,
                    author, speaker_id, stance_weight, source_family, source_url,
                    published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
                    license, chunk_index, para_start, para_end, word_count, footnote_ids, text
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    chunk.chunk_id,
                    source_id,
                    "raw",
                    meta.get("source_type", "hn-comment"),
                    meta["title"],
                    chunk.section,
                    meta.get("author", "Paul Graham"),
                    meta.get("speaker_id", "pg"),
                    meta.get("stance_weight", "direct-reply"),
                    meta.get("source_family", source_id),
                    meta.get("source_url", ""),
                    meta.get("published_at", ""),
                    meta.get("published_at_precision", "day"),
                    meta.get("snapshot_at", ""),
                    meta.get("source_snapshot_sha256", ""),
                    meta.get("license", "LicenseRef-Original-Rights-Retained"),
                    chunk.chunk_index,
                    chunk.para_start,
                    chunk.para_end,
                    chunk.word_count,
                    json.dumps(chunk.footnote_ids),
                    chunk.text,
                ),
            )
            total_chunks += 1

    # 2. Index derived notes from context/*.md (if any)
    context_dir = root / "context"
    context_files = sorted(context_dir.glob("*.md")) if context_dir.is_dir() else []
    for path in context_files:
        raw_text = path.read_text(encoding="utf-8")
        meta, body = parse_markdown_front_matter(raw_text)
        source_id = meta.get("id") or f"pg-context-{path.stem}"
        title = meta.get("title") or path.stem
        relpath = path.relative_to(root).as_posix()
        content_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()

        conn.execute(
            """
            INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                source_id,
                path.stem,
                meta.get("source_family", source_id),
                meta.get("source_type", "context"),
                title,
                meta.get("author", "Community / AI"),
                meta.get("speaker_id", ""),
                meta.get("stance_weight", "secondary-only"),
                "derived",
                meta.get("source_url", ""),
                meta.get("published_at", ""),
                meta.get("published_at_precision", "unknown"),
                meta.get("snapshot_at", ""),
                content_sha,
                content_sha,
                len(body.split()),
                0,
                meta.get("license", "CC-BY-4.0"),
                relpath,
            ),
        )
        derived_sources += 1

        for chunk in chunk_derived_markdown(source_id, body):
            conn.execute(
                """
                INSERT INTO chunks (
                    chunk_id, source_id, data_layer, source_type, title, section,
                    author, speaker_id, stance_weight, source_family, source_url,
                    published_at, published_at_precision, snapshot_at, source_snapshot_sha256,
                    license, chunk_index, para_start, para_end, word_count, footnote_ids, text
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    chunk.chunk_id,
                    source_id,
                    "derived",
                    meta.get("source_type", "context"),
                    title,
                    chunk.section,
                    meta.get("author", "Community / AI"),
                    meta.get("speaker_id", ""),
                    meta.get("stance_weight", "secondary-only"),
                    meta.get("source_family", source_id),
                    meta.get("source_url", ""),
                    meta.get("published_at", ""),
                    meta.get("published_at_precision", "unknown"),
                    meta.get("snapshot_at", ""),
                    content_sha,
                    meta.get("license", "CC-BY-4.0"),
                    chunk.chunk_index,
                    0,
                    0,
                    chunk.word_count,
                    "[]",
                    chunk.text,
                ),
            )
            total_chunks += 1

    # 3. Index structured catalog entries if no raw source exists for them (discovery fallback)
    catalog_paths = [
        p for p in (root / "catalog" / "essays.jsonl", root / "catalog" / "hn.jsonl") if p.is_file()
    ]
    if len(catalog_paths) == 1:
        catalog_sha256 = sha256_file(catalog_paths[0])
    elif catalog_paths:
        cat_hasher = hashlib.sha256()
        for cp in catalog_paths:
            cat_hasher.update(cp.name.encode("utf-8"))
            cat_hasher.update(hashlib.sha256(cp.read_bytes()).digest())
        catalog_sha256 = cat_hasher.hexdigest()
    else:
        catalog_sha256 = ""

    if catalog_paths:
        existing_ids = {row[0] for row in conn.execute("SELECT id FROM sources").fetchall()}
        for catalog_path in catalog_paths:
            for line in catalog_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if row["id"] in existing_ids:
                    continue
                existing_ids.add(row["id"])
                conn.execute(
                    """
                    INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        row["id"],
                        row["slug"],
                        row.get("source_family", row["id"]),
                        row.get("source_type", "essay"),
                        row["title"],
                        row.get("author", "Paul Graham"),
                        "",
                        "not-evidence",
                        "structured",
                        row.get("source_url", ""),
                        row.get("published_at", ""),
                        row.get("published_at_precision", "unknown"),
                        row.get("snapshot_at", ""),
                        row.get("source_snapshot_sha256", ""),
                        row.get("content_sha256", ""),
                        int(row.get("word_count", 0)),
                        int(row.get("footnote_count", 0)),
                        "CC0-1.0",
                        row.get("corpus_relpath", ""),
                    ),
                )
                structured_sources += 1

    # Rebuild FTS5 index from chunks table
    conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")
    conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize')")

    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    corpus_sha256 = corpus_hasher.hexdigest()
    meta_kv = {
        "schema_version": str(SCHEMA_VERSION),
        "built_at": built_at,
        "corpus_sha256": corpus_sha256,
        "catalog_sha256": catalog_sha256,
        "raw_source_count": str(raw_sources),
        "derived_source_count": str(derived_sources),
        "structured_source_count": str(structured_sources),
        "source_count": str(raw_sources + derived_sources + structured_sources),
        "chunk_count": str(total_chunks),
        "tokenizer": "porter unicode61",
    }
    conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", meta_kv.items())
    conn.commit()
    conn.close()

    tmp_db.replace(db_path)

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "built_at": built_at,
        "db_path": db_path.relative_to(root).as_posix() if db_path.is_relative_to(root) else str(db_path),
        "db_sha256": sha256_file(db_path),
        "corpus_sha256": corpus_sha256,
        "catalog_sha256": catalog_sha256,
        "counts": {
            "raw_sources": raw_sources,
            "derived_sources": derived_sources,
            "structured_sources": structured_sources,
            "total_sources": raw_sources + derived_sources + structured_sources,
            "chunks": total_chunks,
        },
        "tokenizer": "porter unicode61",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="Output SQLite DB path")
    args = parser.parse_args()
    manifest = build_index(db_path=args.db)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
