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

from build_index import (
    ESSAY_HN_FOLLOWUPS_REL,
    expected_pages,
    match_hn_comments_to_essays,
    render_essay_hn_followups,
    validate_pages,
    write_pages,
)
from build_search_index import build_index
from chunker import chunk_essay, chunk_hn_comment
from hn_parser import render_hn_markdown
from pg_parser import parse_markdown_front_matter, render_essay_markdown
from search import build_fts_queries, extract_cjk_terms, normalize_before_bound, search_sqlite
from validate_release import validate_catalog, validate_context_files, validate_evals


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

    def test_render_essay_hn_followups_deterministic_and_body_free(self) -> None:
        essays = [
            {
                "id": "pg-essay-ds",
                "slug": "ds",
                "title": "Do Things that Don't Scale",
                "published_at": "2013-07",
                "snapshot_at": "2026-12-08",
                "source_url": "https://paulgraham.com/ds.html",
            },
            {
                "id": "pg-essay-foundermode",
                "slug": "foundermode",
                "title": "Founder Mode",
                "published_at": "2024-09",
                "snapshot_at": "2026-12-08",
                "source_url": "https://paulgraham.com/foundermode.html",
            },
        ]
        hn_comments = [
            {
                "id": "pg-hn-202",
                "story_url": "https://www.paulgraham.com/foundermode.HTML",
                "story_title": "Founder Mode",
                "published_at": "2024-09-03",
                "snapshot_at": "2026-12-09",
                "word_count": 55,
                "source_url": "https://news.ycombinator.com/item?id=202",
            },
            {
                "id": "pg-hn-201",
                "story_url": "https://paulgraham.com/foundermode.html",
                "story_title": "Founder Mode",
                "published_at": "2024-09-02",
                "snapshot_at": "2026-12-09",
                "word_count": 40,
                "source_url": "https://news.ycombinator.com/item?id=201",
            },
            {
                "id": "pg-hn-101",
                "story_url": "https://paulgraham.com/ds.html",
                "story_title": "Do Things that Don't Scale",
                "published_at": "2013-07-10",
                "snapshot_at": "2026-12-09",
                "word_count": 62,
                "source_url": "https://news.ycombinator.com/item?id=101",
            },
            {
                "id": "pg-hn-999",
                "story_url": "https://example.com/unrelated.html",
                "story_title": "Unrelated",
                "published_at": "2024-01-01",
                "snapshot_at": "2026-12-09",
                "word_count": 50,
                "source_url": "https://news.ycombinator.com/item?id=999",
            },
        ]

        groups = match_hn_comments_to_essays(essays, hn_comments)
        self.assertEqual([g[0]["id"] for g in groups], ["pg-essay-foundermode", "pg-essay-ds"])
        self.assertEqual([c["id"] for c in groups[0][1]], ["pg-hn-201", "pg-hn-202"])

        rendered = render_essay_hn_followups(essays, hn_comments)
        meta, body = parse_markdown_front_matter(rendered)
        self.assertEqual(meta["id"], "pg-context-essay-hn-followups")
        self.assertEqual(meta["data_layer"], "derived")
        self.assertEqual(meta["stance_weight"], "secondary-only")
        self.assertEqual(meta["license"], "CC-BY-4.0")
        self.assertEqual(meta["snapshot_at"], "2026-12-09")
        self.assertTrue(meta["attribution_note"])
        self.assertIn("<!-- provenance:start -->", body)
        self.assertIn("`pg-hn-201`", body)
        self.assertIn("`pg-hn-101`", body)
        self.assertNotIn("pg-hn-999", body)

    def test_expected_pages_and_validate_context_under_tmp_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "catalog").mkdir(parents=True)
            (tmp_root / "context").mkdir(parents=True)

            essay_row = {
                "id": "pg-essay-ds",
                "slug": "ds",
                "source_family": "pg-essay-ds",
                "source_type": "essay",
                "title": "Do Things that Don't Scale",
                "author": "Paul Graham",
                "speaker_id": "pg",
                "stance_weight": "direct",
                "data_layer": "structured",
                "source_url": "https://paulgraham.com/ds.html",
                "published_at": "2013-07",
                "published_at_precision": "month",
                "snapshot_at": "2026-12-09",
                "source_snapshot_sha256": "a" * 64,
                "content_sha256": "b" * 64,
                "word_count": 30,
                "footnote_count": 1,
                "license": "LicenseRef-Original-Rights-Retained",
            }
            hn_row = {
                "id": "pg-hn-101",
                "slug": "101",
                "source_family": "pg-hn-story-100",
                "source_type": "hn-comment",
                "title": "Re: Do Things that Don't Scale",
                "author": "Paul Graham",
                "speaker_id": "pg",
                "stance_weight": "direct-reply",
                "data_layer": "structured",
                "source_url": "https://news.ycombinator.com/item?id=101",
                "published_at": "2013-07-10",
                "published_at_precision": "day",
                "snapshot_at": "2026-12-09",
                "source_snapshot_sha256": "c" * 64,
                "content_sha256": "d" * 64,
                "word_count": 45,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
                "story_id": "100",
                "story_title": "Do Things that Don't Scale",
                "story_url": "https://paulgraham.com/ds.html",
                "parent_id": "100",
            }
            (tmp_root / "catalog" / "essays.jsonl").write_text(json.dumps(essay_row) + "\n", encoding="utf-8")
            (tmp_root / "catalog" / "hn.jsonl").write_text(json.dumps(hn_row) + "\n", encoding="utf-8")

            valid_context = (
                "---\n"
                'id: "pg-context-reading-map"\n'
                'title: "Custom Reading Map Title"\n'
                'author: "Community / AI"\n'
                'speaker_id: ""\n'
                'source_family: "pg-context-reading-map"\n'
                'source_type: "context"\n'
                'data_layer: "derived"\n'
                'stance_weight: "secondary-only"\n'
                'license: "CC-BY-4.0"\n'
                'published_at: "2026-12-10"\n'
                'published_at_precision: "day"\n'
                'snapshot_at: "2026-12-10"\n'
                'source_url: "https://github.com/Miss-you/pg-open-context/blob/main/context/reading-map.md"\n'
                'attribution_note: "Secondary reading aid (CC-BY-4.0)."\n'
                "---\n\n"
                "<!-- provenance:start -->\n"
                "> Secondary note.\n"
                "<!-- provenance:end -->\n\n"
                "## Startups\n\n"
                "- `pg-essay-ds` and `pg-hn-101`\n"
            )
            (tmp_root / "context" / "reading-map.md").write_text(valid_context, encoding="utf-8")

            # expected_pages must work on non-default tmp_root with context/*.md present
            pages = expected_pages(tmp_root)
            self.assertIn(ESSAY_HN_FOLLOWUPS_REL, pages)
            self.assertIn("- [Custom Reading Map Title](context/reading-map.md)", pages["INDEX.md"])
            self.assertIn(f"({ESSAY_HN_FOLLOWUPS_REL})", pages["INDEX.md"])

            # Single-pass write_pages should immediately satisfy validate_pages
            write_pages(tmp_root)
            page_errors: list[str] = []
            validate_pages(page_errors, tmp_root)
            self.assertEqual(page_errors, [])

            # validate_context_files passes on both reading-map.md and generated essay-hn-followups.md
            ctx_errors: list[str] = []
            ctx_count = validate_context_files(ctx_errors, tmp_root)
            self.assertEqual(ctx_errors, [])
            self.assertEqual(ctx_count, 2)

            # build_search_index indexes derived context files cleanly
            db_path = tmp_root / "data" / "index.sqlite"
            manifest_path = tmp_root / "data" / "local-index-manifest.json"
            manifest = build_index(root=tmp_root, db_path=db_path, manifest_path=manifest_path)
            self.assertEqual(manifest["counts"]["derived_sources"], 2)

            # Stale generated followups file is caught by validate_pages
            (tmp_root / ESSAY_HN_FOLLOWUPS_REL).write_text("stale\n", encoding="utf-8")
            stale_errors: list[str] = []
            validate_pages(stale_errors, tmp_root)
            self.assertTrue(any(ESSAY_HN_FOLLOWUPS_REL in e for e in stale_errors))

            # Invalid context front matter and unknown essay reference are caught
            bad_context = (
                "---\n"
                'id: "pg-context-bad"\n'
                'title: "Bad Context"\n'
                'source_type: "context"\n'
                'data_layer: "raw"\n'
                'stance_weight: "direct"\n'
                'license: "MIT"\n'
                'published_at: "2026-12-10"\n'
                'snapshot_at: "2026-12-10"\n'
                'source_url: "https://example.com/bad"\n'
                'attribution_note: ""\n'
                'body: "forbidden"\n'
                "---\n\n"
                "Missing provenance and unknown `pg-essay-doesnotexist`.\n"
            )
            (tmp_root / "context" / "bad.md").write_text(bad_context, encoding="utf-8")
            bad_errors: list[str] = []
            validate_context_files(bad_errors, tmp_root)
            joined = "\n".join(bad_errors)
            self.assertIn("data_layer must be 'derived'", joined)
            self.assertIn("stance_weight must be 'secondary-only'", joined)
            self.assertIn("license must be 'CC-BY-4.0'", joined)
            self.assertIn("missing or empty required front-matter field 'attribution_note'", joined)
            self.assertIn("forbidden full-text keys in front matter", joined)
            self.assertIn("missing provenance banner", joined)
            self.assertIn("unknown essay id 'pg-essay-doesnotexist'", joined)

    def test_search_or_fallback_date_bounds_cjk_and_layer_validation(self) -> None:
        self.assertEqual(normalize_before_bound("2010"), "2010-12-31")
        self.assertEqual(normalize_before_bound("2024-09"), "2024-09-31")
        self.assertEqual(normalize_before_bound("2024-09-02"), "2024-09-02")

        and_q, or_q = build_fts_queries("how should startups get initial users without scaling")
        self.assertIn('"how"', and_q)
        self.assertNotIn('"how"', or_q)
        self.assertIn('"startups" OR', or_q)

        self.assertEqual(extract_cjk_terms("创业初期怎么找用户")[:3], ["创业", "业初", "初期"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "corpus" / "essays").mkdir(parents=True)
            (tmp_root / "corpus" / "hn").mkdir(parents=True)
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
                "word_count": 20,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
            }
            (tmp_root / "corpus" / "essays" / "ds.md").write_text(
                render_essay_markdown(essay_meta, "Startups take off because the founders make them take off.", {}),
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
                "word_count": 15,
                "footnote_count": 0,
                "license": "LicenseRef-Original-Rights-Retained",
                "story_id": "41425000",
                "story_title": "Founder Mode",
                "story_url": "https://paulgraham.com/foundermode.html",
                "parent_id": "41425800",
            }
            (tmp_root / "corpus" / "hn" / "41425910.md").write_text(
                render_hn_markdown(hn_meta, "Founders stay close to engineering without micromanaging."),
                encoding="utf-8",
            )
            (tmp_root / "catalog" / "hn.jsonl").write_text(
                json.dumps({**hn_meta, "data_layer": "structured", "corpus_relpath": "corpus/hn/41425910.md"}) + "\n",
                encoding="utf-8",
            )

            derived_md = (
                "---\n"
                'id: "pg-context-reading-map"\n'
                'title: "Paul Graham 阅读地图 / Reading Map"\n'
                'author: "Community / AI"\n'
                'speaker_id: ""\n'
                'source_family: "pg-context-reading-map"\n'
                'source_type: "context"\n'
                'data_layer: "derived"\n'
                'stance_weight: "secondary-only"\n'
                'license: "CC-BY-4.0"\n'
                'published_at: "2026-12-10"\n'
                'published_at_precision: "day"\n'
                'snapshot_at: "2026-12-10"\n'
                'source_url: "https://github.com/Miss-you/pg-open-context/blob/main/context/reading-map.md"\n'
                'attribution_note: "Secondary reading aid (CC-BY-4.0)."\n'
                "---\n\n"
                "<!-- provenance:start -->\n> Secondary note.\n<!-- provenance:end -->\n\n"
                "## 创业与早期用户\n\n"
                "创业初期如何手动找到第一批早期用户，详见 `pg-essay-ds`。\n"
            )
            (tmp_root / "context" / "reading-map.md").write_text(derived_md, encoding="utf-8")

            db_path = tmp_root / "data" / "index.sqlite"
            manifest_path = tmp_root / "data" / "local-index-manifest.json"
            build_index(root=tmp_root, db_path=db_path, manifest_path=manifest_path)

            # 1. Natural-language multi-word query succeeds via OR fallback
            or_hits = search_sqlite(db_path, "how should startups get initial users without scaling", layer="raw")
            self.assertGreaterEqual(len(or_hits), 1)
            self.assertEqual(or_hits[0]["source_id"], "pg-essay-ds")

            # 2. before="2013" includes 2013-07 and excludes 2024-09-02
            yr_hits = search_sqlite(db_path, "founders", layer="raw", before="2013")
            self.assertEqual([h["source_id"] for h in yr_hits], ["pg-essay-ds"])

            # before="2024-09" includes 2024-09-02
            mo_hits = search_sqlite(db_path, "micromanaging", layer="raw", before="2024-09")
            self.assertEqual([h["source_id"] for h in mo_hits], ["pg-hn-41425910"])

            # 3. CJK bigram fallback retrieves derived reading map
            cjk_hits = search_sqlite(db_path, "创业初期怎么找用户", layer="derived")
            self.assertEqual(len(cjk_hits), 1)
            self.assertEqual(cjk_hits[0]["source_id"], "pg-context-reading-map")
            self.assertGreaterEqual(cjk_hits[0]["relevance_score"], 2.0)

            # 4. Invalid layer raises ValueError
            with self.assertRaises(ValueError):
                search_sqlite(db_path, "startups", layer="typo")

    def test_validate_evals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "evals").mkdir(parents=True)
            valid_row = {
                "id": "q1",
                "question": "What does PG say?",
                "language": "en",
                "expected_source_types": ["essay"],
                "must_use": ["pg-essay-ds"],
                "must_do": ["cite published_at"],
                "must_not": ["fabricate quotes"],
            }
            (tmp_root / "evals" / "questions.jsonl").write_text(json.dumps(valid_row) + "\n", encoding="utf-8")
            errors: list[str] = []
            count = validate_evals(errors, tmp_root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 1)

            bad_row = {"id": "q1", "question": "", "language": "en", "expected_source_types": "essay"}
            (tmp_root / "evals" / "questions.jsonl").write_text(
                json.dumps(valid_row) + "\n" + json.dumps(bad_row) + "\n",
                encoding="utf-8",
            )
            bad_errors: list[str] = []
            validate_evals(bad_errors, tmp_root)
            joined = "\n".join(bad_errors)
            self.assertIn("duplicate id 'q1'", joined)
            self.assertIn("empty question", joined)
            self.assertIn("must be a list of strings", joined)


if __name__ == "__main__":
    unittest.main()
