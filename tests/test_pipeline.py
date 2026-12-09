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

from build_index import expected_pages
from build_search_index import build_index
from chunker import chunk_essay, chunk_hn_comment
from hn_parser import render_hn_markdown
from pg_parser import render_essay_markdown
from search import search_sqlite
from validate_release import validate_catalog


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

    def test_chunk_hn_comment_short_and_long(self) -> None:
        short_md = "# Re: Lisp\n\nLisp is worth learning for the profound enlightenment experience."
        short_chunks = chunk_hn_comment("pg-hn-100", short_md, section="Beating the Averages")
        self.assertEqual(len(short_chunks), 1)
        self.assertEqual(short_chunks[0].chunk_id, "pg-hn-100#p001-p001")
        self.assertEqual(short_chunks[0].section, "Beating the Averages")

        long_md = (
            "# Re: Long Thread\n\n"
            + ("startup " * 250).strip()
            + "\n\n"
            + ("founder " * 250).strip()
        )
        long_chunks = chunk_hn_comment(
            "pg-hn-200", long_md, section="Founder Mode", target_words=220, max_words=320
        )
        self.assertEqual(len(long_chunks), 2)
        self.assertEqual(long_chunks[0].chunk_id, "pg-hn-200#p001-p001")
        self.assertEqual(long_chunks[1].chunk_id, "pg-hn-200#p002-p002")
        self.assertEqual(long_chunks[0].section, "Founder Mode")

    def test_hn_index_search_and_validate_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "corpus" / "essays").mkdir(parents=True)
            (tmp_root / "corpus" / "hn").mkdir(parents=True)
            (tmp_root / "context").mkdir(parents=True)
            (tmp_root / "catalog").mkdir(parents=True)
            (tmp_root / "config").mkdir(parents=True)

            (tmp_root / "config" / "hn_filter.json").write_text(
                json.dumps({"min_words": 30, "min_chars": 150, "drop_exact_phrases": ["thanks"], "drop_url_only": True}),
                encoding="utf-8",
            )

            essay_meta = {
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
                "snapshot_at": "2026-12-09",
                "source_snapshot_sha256": "a" * 64,
                "content_sha256": "b" * 64,
                "word_count": 15,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
            }
            (tmp_root / "corpus" / "essays" / "ds.md").write_text(
                render_essay_markdown(essay_meta, "Startups take off when founders recruit users manually.", {}),
                encoding="utf-8",
            )
            (tmp_root / "catalog" / "essays.jsonl").write_text(
                json.dumps({**essay_meta, "data_layer": "structured", "corpus_relpath": "corpus/essays/ds.md"}) + "\n",
                encoding="utf-8",
            )

            hn_meta = {
                "id": "pg-hn-41425910",
                "slug": "41425910",
                "source_family": "pg-hn-story-41425000",
                "source_type": "hn-comment",
                "title": "Re: Founder Mode",
                "author": "Paul Graham",
                "speaker_id": "pg",
                "stance_weight": "direct-reply",
                "data_layer": "raw",
                "source_url": "https://news.ycombinator.com/item?id=41425910",
                "published_at": "2024-09-02",
                "published_at_precision": "day",
                "snapshot_at": "2026-12-09",
                "source_snapshot_sha256": "c" * 64,
                "content_sha256": "d" * 64,
                "word_count": 40,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
                "story_id": "41425000",
                "story_title": "Founder Mode",
                "story_url": "https://paulgraham.com/foundermode.html",
                "parent_id": "41425800",
            }
            (tmp_root / "corpus" / "hn" / "41425910.md").write_text(
                render_hn_markdown(
                    hn_meta,
                    "Skip-level meetings let founders stay connected to the actual engineering work without micromanaging everyone.",
                ),
                encoding="utf-8",
            )
            (tmp_root / "catalog" / "hn.jsonl").write_text(
                json.dumps({**hn_meta, "data_layer": "structured", "corpus_relpath": "corpus/hn/41425910.md"}) + "\n",
                encoding="utf-8",
            )

            db_path = tmp_root / "data" / "index.sqlite"
            manifest_path = tmp_root / "data" / "local-index-manifest.json"
            manifest = build_index(root=tmp_root, db_path=db_path, manifest_path=manifest_path)
            self.assertEqual(manifest["counts"]["raw_sources"], 2)

            # Search filtering by source_type="hn-comment" and matching story_title in section
            hn_hits = search_sqlite(db_path, "Founder Mode", layer="raw", source_type="hn-comment")
            self.assertEqual(len(hn_hits), 1)
            self.assertEqual(hn_hits[0]["source_id"], "pg-hn-41425910")
            self.assertEqual(hn_hits[0]["source_type"], "hn-comment")
            self.assertEqual(hn_hits[0]["stance_weight"], "direct-reply")
            self.assertEqual(hn_hits[0]["section"], "Founder Mode")

            # build_index.expected_pages includes index/hn.md and INDEX.md
            pages = expected_pages(tmp_root)
            self.assertIn("index/hn.md", pages)
            self.assertIn("pg-hn-41425910", pages["index/hn.md"])
            self.assertIn("catalog/hn.jsonl", pages["INDEX.md"])

            # validate_catalog succeeds on clean catalog and catches forbidden comment_text
            errors: list[str] = []
            counts = validate_catalog(errors, tmp_root)
            self.assertEqual(errors, [])
            self.assertEqual(counts["hn_catalog"], 1)
            self.assertEqual(counts["hn_stories"], 1)

            (tmp_root / "catalog" / "hn.jsonl").write_text(
                json.dumps({**hn_meta, "data_layer": "structured", "comment_text": "leaked body"}) + "\n",
                encoding="utf-8",
            )
            bad_errors: list[str] = []
            validate_catalog(bad_errors, tmp_root)
            self.assertTrue(any("forbidden full-text keys" in e for e in bad_errors))


if __name__ == "__main__":
    unittest.main()
