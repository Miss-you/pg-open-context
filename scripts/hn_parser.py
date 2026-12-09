#!/usr/bin/env python3
"""Parse, clean, filter, and render Hacker News comments from the Algolia API.

Zero third-party dependencies — Python 3.9+ standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILTER_CONFIG_PATH = ROOT / "config" / "hn_filter.json"
HN_ITEM_URL_PREFIX = "https://news.ycombinator.com/item?id="
WORD_RE = re.compile(r"\b\w+\b")
URL_RE = re.compile(r"https?://\S+")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")

DEFAULT_FILTER_CONFIG: dict = {
    "schema_version": 1,
    "min_words": 25,
    "min_chars": 120,
    "exclude_only_urls": True,
    "exclude_only_quotes": True,
    "boilerplate_phrases": [
        "thanks",
        "thank you",
        "fixed",
        "done",
        "good point",
        "good catch",
        "yes",
        "no",
        "agreed",
        "i agree",
        "sorry",
        "oops",
        "you're right",
        "that's right",
        "changed",
        "updated",
        "removed",
        "deleted",
        "restored",
        "reposted",
        "duplicate",
        "dupe",
    ],
}


def load_filter_config(path: Path = DEFAULT_FILTER_CONFIG_PATH) -> dict:
    """Load HN comment filter rules from config/hn_filter.json with safe defaults."""
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return {**DEFAULT_FILTER_CONFIG, **data}
    return dict(DEFAULT_FILTER_CONFIG)


class _HNHTMLConverter(HTMLParser):
    """Convert Hacker News comment HTML (<p>, <a>, <i>, <code>, <pre>) to clean Markdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []
        self.in_pre = False
        self.in_code = False
        self.link_stack: list[dict[str, str]] = []

    def _emit(self, text: str) -> None:
        if self.link_stack:
            self.link_stack[-1]["buf"] += text
        else:
            self.tokens.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag == "p":
            if self.tokens and not "".join(self.tokens).endswith("\n\n"):
                self.tokens.append("\n\n")
        elif tag == "br":
            self._emit("\n")
        elif tag == "pre":
            self.in_pre = True
            self.tokens.append("\n\n```\n")
        elif tag == "code":
            self.in_code = True
            if not self.in_pre:
                self._emit("`")
        elif tag in {"i", "em"}:
            self._emit("*")
        elif tag in {"b", "strong"}:
            self._emit("**")
        elif tag == "a":
            href = attr_map.get("href", "").strip()
            self.link_stack.append({"href": href, "buf": ""})

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "p":
            if self.tokens and not "".join(self.tokens).endswith("\n\n"):
                self.tokens.append("\n\n")
        elif tag == "pre":
            if self.in_pre:
                self.in_pre = False
                self.tokens.append("\n```\n\n")
        elif tag == "code":
            if self.in_code:
                self.in_code = False
                if not self.in_pre:
                    self._emit("`")
        elif tag in {"i", "em"}:
            self._emit("*")
        elif tag in {"b", "strong"}:
            self._emit("**")
        elif tag == "a" and self.link_stack:
            info = self.link_stack.pop()
            href = info["href"]
            label = info["buf"].strip()
            if not href:
                self._emit(label)
            elif not label or label == href:
                self._emit(href)
            elif label.endswith("...") and href.startswith(label[:-3]):
                # HN truncates long URL link labels with "..."
                self._emit(href)
            elif href.startswith(("http://", "https://")):
                self._emit(f"[{label}]({href})")
            else:
                self._emit(label)

    def handle_data(self, data: str) -> None:
        self._emit(data)


def clean_hn_html(raw_html: str) -> str:
    """Clean HN comment HTML into deterministic Markdown paragraphs."""
    if not raw_html or not raw_html.strip():
        return ""
    converter = _HNHTMLConverter()
    converter.feed(raw_html)
    converter.close()
    raw = "".join(converter.tokens).replace("\r\n", "\n").replace("\r", "\n")

    # Remove empty emphasis/code markers
    raw = re.sub(r"\*\*\s*\*\*", "", raw)
    raw = re.sub(r"(?<!\*)\*\s*\*(?!\*)", "", raw)
    raw = re.sub(r"(?<!`)`\s*`(?!`)", "", raw)

    blocks = re.split(r"\n\s*\n", raw)
    paragraphs: list[str] = []
    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        if stripped.startswith("```"):
            paragraphs.append(stripped)
            continue
        # Preserve explicit quote lines while normalizing normal paragraph spacing
        lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in stripped.splitlines()]
        lines = [line for line in lines if line]
        if not lines:
            continue
        if all(line.startswith(">") for line in lines):
            paragraphs.append("\n".join(lines))
        else:
            paragraphs.append(" ".join(lines))
    return "\n\n".join(paragraphs).strip()


def _strip_urls_for_word_count(text: str) -> str:
    no_md = MD_LINK_RE.sub(r"\1", text)
    return URL_RE.sub(" ", no_md)


def should_keep_comment(cleaned_text: str, config: dict | None = None) -> tuple[bool, str]:
    """Decide whether a cleaned HN comment meets quality thresholds.

    Returns (keep, reason) where reason is 'ok' or a machine-readable rejection code.
    """
    cfg = config if config is not None else DEFAULT_FILTER_CONFIG
    text = cleaned_text.strip()
    if not text:
        return False, "empty"

    normalized = re.sub(r"[.!?,;:\s]+$", "", text.lower()).strip()
    phrases = {str(p).strip().lower() for p in cfg.get("boilerplate_phrases", [])}
    if normalized in phrases:
        return False, "boilerplate"

    if cfg.get("exclude_only_quotes", True):
        non_empty_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if non_empty_lines and all(ln.startswith(">") for ln in non_empty_lines):
            return False, "only_quotes"

    non_url_text = _strip_urls_for_word_count(text)
    non_url_words = WORD_RE.findall(non_url_text)
    if cfg.get("exclude_only_urls", True) and len(non_url_words) == 0:
        return False, "only_urls"

    min_words = int(cfg.get("min_words", 25))
    min_chars = int(cfg.get("min_chars", 120))
    if len(non_url_words) < min_words:
        return False, "too_short_words"
    if len(text) < min_chars:
        return False, "too_short_chars"
    return True, "ok"


def _extract_published_date(hit: dict) -> str:
    created_at = str(hit.get("created_at") or "").strip()
    if len(created_at) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", created_at):
        return created_at[:10]
    created_at_i = hit.get("created_at_i")
    if isinstance(created_at_i, (int, float)):
        return datetime.fromtimestamp(int(created_at_i), tz=timezone.utc).strftime("%Y-%m-%d")
    return ""


def parse_hn_hit(hit: dict, *, snapshot_at: str) -> dict | None:
    """Parse a single HN Algolia comment hit into normalized metadata + cleaned body."""
    object_id = str(hit.get("objectID") or "").strip()
    raw_html = hit.get("comment_text")
    if not object_id or not isinstance(raw_html, str) or not raw_html.strip():
        return None

    body = clean_hn_html(raw_html)
    published_at = _extract_published_date(hit)
    if not published_at:
        return None

    story_title = str(hit.get("story_title") or "").strip()
    story_url = str(hit.get("story_url") or "").strip()
    story_id = hit.get("story_id")
    parent_id = hit.get("parent_id")

    source_id = f"pg-hn-{object_id}"
    title = f"Re: {story_title}" if story_title else f"HN Comment #{object_id}"
    source_url = f"{HN_ITEM_URL_PREFIX}{object_id}"
    canonical_hit = json.dumps(hit, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    source_snapshot_sha256 = hashlib.sha256(canonical_hit.encode("utf-8")).hexdigest()
    content_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
    word_count = len(WORD_RE.findall(body))
    year = published_at[:4]
    corpus_relpath = f"corpus/hn/{year}/{object_id}.md"

    meta = {
        "id": source_id,
        "slug": object_id,
        "source_family": source_id,
        "source_type": "hn-comment",
        "title": title,
        "author": "Paul Graham",
        "speaker_id": "pg",
        "stance_weight": "direct-reply",
        "data_layer": "raw",
        "source_url": source_url,
        "published_at": published_at,
        "published_at_precision": "day",
        "snapshot_at": snapshot_at,
        "source_snapshot_sha256": source_snapshot_sha256,
        "content_sha256": content_sha256,
        "word_count": word_count,
        "footnote_count": 0,
        "license": "LicenseRef-Original-Rights-Retained",
        "story_id": int(story_id) if story_id is not None and str(story_id).isdigit() else None,
        "story_title": story_title,
        "story_url": story_url,
        "parent_id": int(parent_id) if parent_id is not None and str(parent_id).isdigit() else None,
    }
    return {
        "meta": meta,
        "body": body,
        "corpus_relpath": corpus_relpath,
    }


def render_hn_markdown(meta: dict, body: str) -> str:
    """Render an HN comment to deterministic Markdown with JSON-compatible YAML front matter."""
    lines = ["---"]
    for key, value in meta.items():
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {meta['title']}")
    lines.append("")
    lines.append(body.strip())
    return "\n".join(lines).rstrip() + "\n"


def to_catalog_row(meta: dict, corpus_relpath: str) -> dict:
    """Build a public catalog/hn.jsonl row (pure factual metadata, zero body text)."""
    return {
        **meta,
        "data_layer": "structured",
        "corpus_relpath": corpus_relpath,
    }
