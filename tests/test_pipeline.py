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
from hn_parser import parse_hn_hit, render_hn_markdown, to_catalog_row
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
        short_body = "# Re: Founder Mode\n\nParagraph one about founders.\n\nParagraph two about delegation."
        short_chunks = chunk_hn_comment("pg-hn-100", short_body, section="Founder Mode")
        self.assertEqual(len(short_chunks), 1)
        self.assertEqual(short_chunks[0].chunk_id, "pg-hn-100#p001-p002")
        self.assertEqual(short_chunks[0].section, "Founder Mode")

        long_body = (
            "# Re: Long Thread\n\n"
            + ("alpha " * 300).strip()
            + "\n\n"
            + ("beta " * 300).strip()
        )
        long_chunks = chunk_hn_comment("pg-hn-200", long_body, section="Long Thread", target_words=280, max_words=400)
        self.assertEqual(len(long_chunks), 2)
        self.assertEqual(long_chunks[0].chunk_id, "pg-hn-200#p001-p001")
        self.assertEqual(long_chunks[1].chunk_id, "pg-hn-200#p002-p002")
        self.assertEqual(long_chunks[1].section, "Long Thread")

    def test_hn_index_search_and_validation_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "corpus" / "essays").mkdir(parents=True)
            (tmp_root / "corpus" / "hn" / "2024").mkdir(parents=True)
            (tmp_root / "context").mkdir(parents=True)
            (tmp_root / "catalog").mkdir(parents=True)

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
                "word_count": 12,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
            }
            (tmp_root / "corpus" / "essays" / "ds.md").write_text(
                render_essay_markdown(essay_meta, "Startups take off because founders recruit users manually.", {}),
                encoding="utf-8",
            )
            (tmp_root / "catalog" / "essays.jsonl").write_text(
                json.dumps({**essay_meta, "data_layer": "structured", "corpus_relpath": "corpus/essays/ds.md"}) + "\n",
                encoding="utf-8",
            )

            hit = {
                "objectID": "39912345",
                "author": "pg",
                "created_at": "2024-04-02T18:22:10Z",
                "created_at_i": 1712082130,
                "story_id": 39910000,
                "story_title": "Founder Mode Discussion",
                "story_url": "https://paulgraham.com/foundermode.html",
                "parent_id": 39912000,
                "comment_text": (
                    "Skip-level meetings are one concrete example of how founders stay close to "
                    "the actual product work instead of relying solely on filtered status reports."
                ),
            }
            parsed = parse_hn_hit(hit, snapshot_at="2026-12-09")
            assert parsed is not None
            hn_md_path = tmp_root / parsed["corpus_relpath"]
            hn_md_path.write_text(render_hn_markdown(parsed["meta"], parsed["body"]), encoding="utf-8")
            hn_cat_row = to_catalog_row(parsed["meta"], parsed["corpus_relpath"])
            (tmp_root / "catalog" / "hn.jsonl").write_text(
                json.dumps(hn_cat_row) + "\n",
                encoding="utf-8",
            )

            # Build search index & verify coexistence + filtering + section FTS5 match
            db_path = tmp_root / "data" / "index.sqlite"
            manifest_path = tmp_root / "data" / "local-index-manifest.json"
            manifest = build_index(root=tmp_root, db_path=db_path, manifest_path=manifest_path)
            self.assertEqual(manifest["counts"]["raw_sources"], 2)

            hn_hits = search_sqlite(db_path, "Founder Mode Discussion", layer="raw", source_type="hn-comment")
            self.assertEqual(len(hn_hits), 1)
            self.assertEqual(hn_hits[0]["source_id"], "pg-hn-39912345")
            self.assertEqual(hn_hits[0]["source_type"], "hn-comment")
            self.assertEqual(hn_hits[0]["stance_weight"], "direct-reply")
            self.assertEqual(hn_hits[0]["section"], "Founder Mode Discussion")

            essay_only = search_sqlite(db_path, "skip level", layer="raw", source_type="essay")
            self.assertEqual(len(essay_only), 0)

            # Build index pages
            pages = expected_pages(tmp_root)
            self.assertIn("index/hn.md", pages)
            self.assertIn("Founder Mode Discussion", pages["index/hn.md"])
            self.assertNotIn("filtered status reports", pages["index/hn.md"])
            self.assertIn("index/hn.md", pages["INDEX.md"])

            # Validate catalog (pass)
            errors: list[str] = []
            counts = validate_catalog(errors, tmp_root)
            self.assertEqual(errors, [])
            self.assertEqual(counts["hn_catalog"], 1)
            self.assertGreater(counts["hn_total_words"], 0)

            # Validate catalog (fail on forbidden comment_text)
            bad_row = {**hn_cat_row, "comment_text": "leaked body"}
            (tmp_root / "catalog" / "hn.jsonl").write_text(json.dumps(bad_row) + "\n", encoding="utf-8")
            bad_errors: list[str] = []
            validate_catalog(bad_errors, tmp_root)
            self.assertTrue(any("forbidden full-text keys" in e for e in bad_errors))


if __name__ == "__main__":
    unittest.main()
