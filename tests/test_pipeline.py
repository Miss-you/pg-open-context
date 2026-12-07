#!/usr/bin/env python3
"""End-to-end tests for chunker, SQLite FTS5 index builder, and search."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_search_index import build_index
from chunker import chunk_essay
from pg_parser import render_essay_markdown
from search import search_sqlite


class TestPipeline(unittest.TestCase):
    def test_chunk_essay_attaches_referenced_footnotes(self) -> None:
        md_body = (
            "# Sample Essay\n\n"
            + ("Word " * 200).strip()
            + " mousetrap [1].\n\n"
            + ("Another " * 260).strip()
            + " sales [2].\n\n"
            "## Notes\n\n"
            "[1] Emerson never mentioned mousetraps.\n\n"
            "[2] You have to do sales yourself initially.\n"
        )
        chunks = chunk_essay("pg-essay-sample", md_body, target_words=220, max_words=320)
        body_chunks = [c for c in chunks if c.section == "Body"]
        note_chunks = [c for c in chunks if c.section == "Notes"]
        self.assertEqual(len(body_chunks), 2)
        self.assertEqual(len(note_chunks), 1)
        self.assertEqual(body_chunks[0].chunk_id, "pg-essay-sample#p001-p001")
        self.assertEqual(body_chunks[0].footnote_ids, ["1"])
        self.assertIn("Emerson never mentioned mousetraps.", body_chunks[0].text)
        self.assertNotIn("do sales yourself", body_chunks[0].text)
        self.assertEqual(body_chunks[1].footnote_ids, ["2"])
        self.assertIn("do sales yourself", body_chunks[1].text)

    def test_build_index_and_search_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "corpus" / "essays").mkdir(parents=True)
            (tmp_root / "context").mkdir(parents=True)
            (tmp_root / "catalog").mkdir(parents=True)

            meta = {
                "id": "pg-essay-ds",
                "slug": "ds",
                "source_family": "pg-essay-ds",
                "source_type": "essay",
                "title": "Do Things that Don't Scale",
                "author": "Paul Graham",
                "speaker_id": "pg",
                "stance_weight": "direct",
                "data_layer": "raw",
                "source_url": "https://paulgraham.com/ds.html",
                "published_at": "2013-07",
                "published_at_precision": "month",
                "snapshot_at": "2026-12-07",
                "source_snapshot_sha256": "a" * 64,
                "content_sha256": "b" * 64,
                "word_count": 30,
                "footnote_count": 1,
                "license": "LicenseRef-Original-Rights-Retained",
            }
            md = render_essay_markdown(
                meta,
                "Startups take off because the founders make them take off [1].",
                {"1": "Emerson never mentioned mousetraps specifically."},
            )
            (tmp_root / "corpus" / "essays" / "ds.md").write_text(md, encoding="utf-8")
            (tmp_root / "catalog" / "essays.jsonl").write_text(
                json.dumps({**meta, "data_layer": "structured", "corpus_relpath": "corpus/essays/ds.md"}) + "\n",
                encoding="utf-8",
            )

            db_path = tmp_root / "data" / "index.sqlite"
            manifest_path = tmp_root / "data" / "local-index-manifest.json"
            manifest = build_index(root=tmp_root, db_path=db_path, manifest_path=manifest_path)
            self.assertEqual(manifest["counts"]["raw_sources"], 1)
            self.assertGreaterEqual(manifest["counts"]["chunks"], 2)

            hits = search_sqlite(db_path, "Emerson mousetraps", layer="raw")
            self.assertGreaterEqual(len(hits), 1)
            self.assertEqual(hits[0]["source_id"], "pg-essay-ds")
            self.assertEqual(hits[0]["published_at"], "2013-07")
            self.assertEqual(hits[0]["stance_weight"], "direct")


if __name__ == "__main__":
    unittest.main()
