#!/usr/bin/env python3
"""Unit tests for HN Algolia JSON parsing, HTML cleaning, filtering, and rendering."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from hn_parser import (
    clean_hn_html,
    load_filter_config,
    parse_hn_hit,
    render_hn_markdown,
    should_keep_comment,
    to_catalog_row,
)
from pg_parser import parse_markdown_front_matter


class TestHNParser(unittest.TestCase):
    def test_clean_hn_html_tags_and_entities(self) -> None:
        raw = (
            "It&#x27;s a <i>classic</i> mistake to optimize too early."
            "<p>Check out <a href=\"https://paulgraham.com/ds.html\">https://paulgraham.com/ds.html</a> "
            "and <a href=\"https://example.com/very/long/path/to/article\">https://example.com/very/long...</a> "
            "or <a href=\"https://ycombinator.com\">YC</a>."
            "<p>Use <code>make</code> &amp; keep it simple."
            "<p><pre><code>(defun foo (x)\n  (+ x 1))</code></pre>"
        )
        cleaned = clean_hn_html(raw)
        self.assertIn("It's a *classic* mistake to optimize too early.", cleaned)
        self.assertIn("https://paulgraham.com/ds.html", cleaned)
        self.assertIn("https://example.com/very/long/path/to/article", cleaned)
        self.assertIn("[YC](https://ycombinator.com)", cleaned)
        self.assertIn("Use `make` & keep it simple.", cleaned)
        self.assertIn("```\n(defun foo (x)\n  (+ x 1))\n```", cleaned)

    def test_filter_rejects_short_and_boilerplate(self) -> None:
        cfg = load_filter_config()
        for text, expected_reason in [
            ("", "empty"),
            ("Thanks!", "boilerplate"),
            ("Fixed.", "boilerplate"),
            ("Good point.", "boilerplate"),
            ("> This is just a quoted line from someone else.", "only_quotes"),
            ("https://paulgraham.com/ds.html", "only_urls"),
            ("Short reply with only ten words here right now.", "too_short_words"),
        ]:
            keep, reason = should_keep_comment(text, cfg)
            self.assertFalse(keep, f"Expected reject for: {text!r}")
            self.assertEqual(reason, expected_reason)

    def test_filter_keeps_substantive_comment(self) -> None:
        cfg = load_filter_config()
        text = (
            "The reason startups fail is usually not because they picked the wrong technology, "
            "but because they built something nobody actually wanted. Talk to users early and often."
        )
        keep, reason = should_keep_comment(text, cfg)
        self.assertTrue(keep)
        self.assertEqual(reason, "ok")

    def test_parse_hn_hit_and_render_roundtrip(self) -> None:
        hit = {
            "objectID": "39912345",
            "author": "pg",
            "created_at": "2024-04-02T18:22:10Z",
            "created_at_i": 1712082130,
            "story_id": 39910000,
            "story_title": "Founder Mode",
            "story_url": "https://paulgraham.com/foundermode.html",
            "parent_id": 39912000,
            "comment_text": (
                "Founders don&#x27;t have to manage the way professional managers do. "
                "There is a whole mode of running a company that business schools never teach, "
                "and it scales much further than people think."
            ),
        }
        parsed = parse_hn_hit(hit, snapshot_at="2026-12-09")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        meta = parsed["meta"]
        self.assertEqual(meta["id"], "pg-hn-39912345")
        self.assertEqual(meta["source_type"], "hn-comment")
        self.assertEqual(meta["author"], "Paul Graham")
        self.assertEqual(meta["speaker_id"], "pg")
        self.assertEqual(meta["stance_weight"], "direct-reply")
        self.assertEqual(meta["data_layer"], "raw")
        self.assertEqual(meta["published_at"], "2024-04-02")
        self.assertEqual(meta["published_at_precision"], "day")
        self.assertEqual(meta["source_url"], "https://news.ycombinator.com/item?id=39912345")
        self.assertEqual(meta["story_id"], 39910000)
        self.assertEqual(meta["story_title"], "Founder Mode")
        self.assertEqual(meta["story_url"], "https://paulgraham.com/foundermode.html")
        self.assertEqual(meta["parent_id"], 39912000)
        self.assertEqual(meta["license"], "LicenseRef-Original-Rights-Retained")
        self.assertEqual(meta["title"], "Re: Founder Mode")
        self.assertEqual(parsed["corpus_relpath"], "corpus/hn/2024/39912345.md")

        md = render_hn_markdown(meta, parsed["body"])
        parsed_meta, parsed_body = parse_markdown_front_matter(md)
        self.assertEqual(parsed_meta["id"], "pg-hn-39912345")
        self.assertEqual(parsed_meta["story_title"], "Founder Mode")
        self.assertIn("business schools never teach", parsed_body)

        cat = to_catalog_row(meta, parsed["corpus_relpath"])
        self.assertEqual(cat["data_layer"], "structured")
        for forbidden in ("body", "text", "comment_text", "full_text", "snippet", "excerpt"):
            self.assertNotIn(forbidden, cat)

    def test_parse_hn_hit_missing_story_title_fallback(self) -> None:
        hit = {
            "objectID": "1001",
            "created_at_i": 1700000000,
            "comment_text": "A standalone comment without a story title.",
        }
        parsed = parse_hn_hit(hit, snapshot_at="2026-12-09")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["meta"]["title"], "HN Comment #1001")
        self.assertEqual(parsed["meta"]["published_at"], "2023-11-14")


if __name__ == "__main__":
    unittest.main()
