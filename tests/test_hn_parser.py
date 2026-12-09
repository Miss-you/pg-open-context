#!/usr/bin/env python3
"""Unit tests for HN Algolia comment parsing, HTML cleaning, filtering, and rendering."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_hn import fetch_all_hits
from hn_parser import (
    clean_hn_html,
    load_filter_config,
    parse_hn_hit,
    render_hn_markdown,
    should_keep_comment,
)
from pg_parser import parse_markdown_front_matter


class TestHNParser(unittest.TestCase):
    def test_clean_hn_html_paragraphs_links_italics_code_entities(self) -> None:
        raw_html = (
            "That&#x27;s a <i>subtle</i> point about startups &amp; founders."
            "<p>See <a href=\"https://paulgraham.com/ds.html\" rel=\"nofollow\">Do Things that Don&#x27;t Scale</a> "
            "and <a href=\"https://example.com/very/long/path\" rel=\"nofollow\">https:&#x2F;&#x2F;example.com&#x2F;very&#x2F;long...</a>."
            "<p>Inline <code>(defun foo (x) (+ x 1))</code> works too."
            "<p><pre><code>(car &#x27;(a b c))\n(cdr &#x27;(a b c))</code></pre>"
        )
        cleaned = clean_hn_html(raw_html)
        self.assertIn("That's a *subtle* point about startups & founders.", cleaned)
        self.assertIn("[Do Things that Don't Scale](https://paulgraham.com/ds.html)", cleaned)
        self.assertIn("https://example.com/very/long/path", cleaned)
        self.assertNotIn("long...", cleaned)
        self.assertIn("Inline `(defun foo (x) (+ x 1))` works too.", cleaned)
        self.assertIn("```\n(car '(a b c))\n(cdr '(a b c))\n```", cleaned)
        # Paragraphs separated by blank lines
        self.assertGreaterEqual(len(cleaned.split("\n\n")), 4)

    def test_filter_drops_short_and_pleasantries(self) -> None:
        cfg = load_filter_config(ROOT / "config" / "hn_filter.json")
        self.assertEqual(cfg["min_words"], 30)
        self.assertEqual(cfg["min_chars"], 150)

        self.assertFalse(should_keep_comment("Thanks!", cfg))
        self.assertFalse(should_keep_comment("Fixed.", cfg))
        self.assertFalse(should_keep_comment("Good point, thanks for flagging.", cfg))
        self.assertFalse(
            should_keep_comment(
                "https://paulgraham.com/ds.html https://paulgraham.com/startupideas.html",
                cfg,
            )
        )
        long_comment = (
            "The reason startups need to do things that don't scale in the beginning is that "
            "you don't yet know what users actually want, and recruiting them manually forces "
            "you to talk to them directly and learn fast enough to build something people truly need."
        )
        self.assertTrue(should_keep_comment(long_comment, cfg))

    def test_parse_hn_hit_and_markdown_roundtrip(self) -> None:
        hit = {
            "objectID": "39123456",
            "author": "pg",
            "created_at": "2024-01-25T18:30:00Z",
            "created_at_i": 1706207400,
            "story_id": 39120000,
            "story_title": "Founder Mode &amp; Startups",
            "story_url": "https://paulgraham.com/foundermode.html",
            "parent_id": 39123400,
            "comment_text": (
                "What people miss about founder mode is that it is not micromanagement."
                "<p>It means staying close enough to the details of the product and organization "
                "that you can tell when something is broken before the metrics even show it."
            ),
        }
        parsed = parse_hn_hit(hit, snapshot_at="2026-12-09")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        meta = parsed["meta"]
        self.assertEqual(meta["id"], "pg-hn-39123456")
        self.assertEqual(meta["slug"], "39123456")
        self.assertEqual(meta["source_family"], "pg-hn-story-39120000")
        self.assertEqual(meta["source_type"], "hn-comment")
        self.assertEqual(meta["title"], "Re: Founder Mode & Startups")
        self.assertEqual(meta["author"], "Paul Graham")
        self.assertEqual(meta["speaker_id"], "pg")
        self.assertEqual(meta["stance_weight"], "direct-reply")
        self.assertEqual(meta["data_layer"], "raw")
        self.assertEqual(meta["published_at"], "2024-01-25")
        self.assertEqual(meta["published_at_precision"], "day")
        self.assertEqual(meta["source_url"], "https://news.ycombinator.com/item?id=39123456")
        self.assertEqual(meta["story_id"], "39120000")
        self.assertEqual(meta["story_title"], "Founder Mode & Startups")
        self.assertEqual(meta["story_url"], "https://paulgraham.com/foundermode.html")
        self.assertEqual(meta["parent_id"], "39123400")
        self.assertEqual(meta["license"], "LicenseRef-Original-Rights-Retained")
        self.assertEqual(len(meta["source_snapshot_sha256"]), 64)
        self.assertEqual(len(meta["content_sha256"]), 64)

        md = render_hn_markdown(meta, parsed["body"])
        loaded_meta, loaded_body = parse_markdown_front_matter(md)
        self.assertEqual(loaded_meta["id"], "pg-hn-39123456")
        self.assertEqual(loaded_meta["stance_weight"], "direct-reply")
        self.assertEqual(loaded_meta["story_title"], "Founder Mode & Startups")
        self.assertIn("not micromanagement", loaded_body)

    def test_parse_hn_hit_missing_story_metadata_fallbacks(self) -> None:
        hit = {
            "objectID": "12345",
            "author": "pg",
            "created_at_i": 1200000000,
            "story_id": None,
            "story_title": None,
            "story_url": None,
            "parent_id": None,
            "comment_text": "This is a standalone comment with enough substance to parse.",
        }
        parsed = parse_hn_hit(hit, snapshot_at="2026-12-09")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        meta = parsed["meta"]
        self.assertEqual(meta["source_family"], "pg-hn-12345")
        self.assertEqual(meta["title"], "HN Comment #12345")
        self.assertEqual(meta["story_id"], "")
        self.assertEqual(meta["story_title"], "")
        self.assertEqual(meta["published_at"], "2008-01-10")

    def test_fetch_all_hits_sliding_window_deduplicates(self) -> None:
        pages = [
            {
                "nbHits": 4,
                "hits": [
                    {"objectID": "4", "created_at_i": 400},
                    {"objectID": "3", "created_at_i": 300},
                ],
            },
            {
                "nbHits": 3,
                "hits": [
                    {"objectID": "3", "created_at_i": 300},
                    {"objectID": "2", "created_at_i": 200},
                ],
            },
            {
                "nbHits": 2,
                "hits": [
                    {"objectID": "2", "created_at_i": 200},
                    {"objectID": "1", "created_at_i": 100},
                ],
            },
        ]
        calls: list[str] = []

        def fake_fetcher(url: str) -> dict:
            calls.append(url)
            return pages[len(calls) - 1]

        hits = fetch_all_hits(hits_per_page=2, delay=0, fetcher=fake_fetcher)
        self.assertEqual([h["objectID"] for h in hits], ["4", "3", "2", "1"])
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
