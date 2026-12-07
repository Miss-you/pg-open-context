#!/usr/bin/env python3
"""Unit tests for scripts/pg_parser.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pg_parser import (
    parse_articles_index,
    parse_date_line,
    parse_essay_html,
    parse_markdown_front_matter,
    render_essay_markdown,
)


SAMPLE_INDEX_HTML = """
<html><body>
<table width="435"><tr><td><font size="2">If you're not sure which to read, try
<a href="greatwork.html"><u>How to Do Great Work</u></a>.
<!-- <a href="lies.html"><u>Lies We Tell Kids</u></a> -->
</font></td></tr></table>
<table width="435">
<tr><td><a href="greatwork.html">How to Do Great Work</a></td></tr>
<tr><td><a href="ds.html">Do Things that Don't Scale</a></td></tr>
<tr><td><a href="https://sep.turbifycdn.com/ty/cdn/paulgraham/acl1.txt?t=123">Chapter 1 of Ansi Common Lisp</a></td></tr>
</table>
<table><tr><td><a href="rss.html">RSS</a> feed</td></tr></table>
</body></html>
"""

SAMPLE_ESSAY_HTML = """
<html><head><title>Do Things that Don't Scale</title></head><body>
<table><tr><td><map name="m"></map><img src="nav.gif"></td><td>
<table><tr><td><font size=2><b>Want to start a startup?</b> Get funded by <a href="http://ycombinator.com/apply.html">Y Combinator</a>.</font></td></tr></table>
<p>
July 2013<br /><br />One of the most common types of advice we give at Y Combinator is
to do things that don't scale.<font color=#999999>[<a href="#f1n"><font color=#999999>1</font></a>]</font><br /><br />
Second paragraph with a <a href="greatwork.html">link</a>.<br /><br /><br /><br />
<b>Notes</b><br /><br />
[<a name="f1n"><font color=#000000>1</font></a>]
Actually Emerson never mentioned mousetraps specifically.<br /><br />
[<a name="f2n"><font color=#000000>2</font></a>]
Thanks to Sam Altman for suggesting I make this explicit.<br /><br />
Thanks to Trevor Blackwell for reading drafts of this.
</td></tr></table>
<script>var csell_env = 'ue1';</script>
</body></html>
"""


class TestPGParser(unittest.TestCase):
    def test_parse_articles_index(self) -> None:
        items = parse_articles_index(SAMPLE_INDEX_HTML)
        self.assertEqual([i["slug"] for i in items], ["greatwork", "ds", "acl1"])
        self.assertEqual(items[0]["id"], "pg-essay-greatwork")
        self.assertEqual(items[2]["format"], "txt")

    def test_parse_date_line_variants(self) -> None:
        self.assertEqual(parse_date_line("July 2023"), ("2023-07", "month", "July 2023"))
        self.assertEqual(parse_date_line("1993"), ("1993", "year", "1993"))
        self.assertEqual(parse_date_line("March 5, 2008"), ("2008-03-05", "day", "March 5, 2008"))
        self.assertEqual(
            parse_date_line("April 2003, rev. August 2004"),
            ("2003-04", "month", "April 2003, rev. August 2004"),
        )
        self.assertEqual(
            parse_date_line("November 2004, corrected June 2006"),
            ("2004-11", "month", "November 2004, corrected June 2006"),
        )
        self.assertEqual(
            parse_date_line("August 2006, rev. April 2007, September 2010"),
            ("2006-08", "month", "August 2006, rev. April 2007, September 2010"),
        )
        self.assertEqual(
            parse_date_line("One of the most common types of advice."),
            ("", "unknown", ""),
        )

    def test_parse_essay_html_strips_yc_banner_and_extracts_footnotes(self) -> None:
        parsed = parse_essay_html(
            SAMPLE_ESSAY_HTML,
            slug="ds",
            title="Do Things that Don't Scale",
            source_url="https://paulgraham.com/ds.html",
        )
        self.assertEqual(parsed["published_at"], "2013-07")
        self.assertEqual(parsed["published_at_precision"], "month")
        self.assertNotIn("Want to start a startup", parsed["body"])
        self.assertNotIn("csell_env", parsed["body"])
        self.assertIn("[1]", parsed["body"])
        self.assertIn("[link](https://paulgraham.com/greatwork.html)", parsed["body"])
        self.assertIn("Thanks to Trevor Blackwell", parsed["body"])
        self.assertEqual(parsed["footnote_count"], 2)
        self.assertIn("Emerson never mentioned mousetraps", parsed["footnotes"]["1"])
        self.assertIn("Sam Altman", parsed["footnotes"]["2"])

    def test_render_and_parse_front_matter_roundtrip(self) -> None:
        meta = {
            "id": "pg-essay-ds",
            "title": "Do Things that Don't Scale",
            "published_at": "2013-07",
            "word_count": 42,
        }
        md = render_essay_markdown(meta, "Hello world [1].", {"1": "A footnote."})
        parsed_meta, body = parse_markdown_front_matter(md)
        self.assertEqual(parsed_meta, meta)
        self.assertIn("## Notes", body)
        self.assertIn("[1] A footnote.", body)


if __name__ == "__main__":
    unittest.main()
