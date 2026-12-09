#!/usr/bin/env python3
"""Deterministic, stdlib-only parser and filter for Hacker News Algolia `pg` comments."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILTER_CONFIG_PATH = ROOT / "config" / "hn_filter.json"
HN_ITEM_URL_TEMPLATE = "https://news.ycombinator.com/item?id={object_id}"

WORD_RE = re.compile(r"\b\w+\b")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
PUNCT_EDGE_RE = re.compile(r"^[\s.,!?;:\"'()\-]+|[\s.,!?;:\"'()\-]+$")


def load_filter_config(path: Path = DEFAULT_FILTER_CONFIG_PATH) -> dict:
    """Load HN comment quality filter configuration from JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "min_words": int(data.get("min_words", 30)),
        "min_chars": int(data.get("min_chars", 150)),
        "drop_exact_phrases": [str(p).strip().lower() for p in data.get("drop_exact_phrases", [])],
        "drop_url_only": bool(data.get("drop_url_only", True)),
    }


class _HNHTMLConverter(HTMLParser):
    """Convert Hacker News comment HTML (<p>, <a>, <i>, <code>, <pre>, entities) to Markdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []
        self.in_pre = False
        self.link_stack: list[dict[str, str]] = []

    def _emit(self, text: str) -> None:
        if not text:
            return
        if self.link_stack:
            self.link_stack[-1]["buf"] += text
        else:
            self.tokens.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag == "p":
            self.tokens.append("\n\n")
        elif tag == "br":
            self.tokens.append("\n")
        elif tag == "pre":
            self.in_pre = True
            self.tokens.append("\n\n```\n")
        elif tag == "code":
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
            self.tokens.append("\n\n")
        elif tag == "pre":
            self.in_pre = False
            self.tokens.append("\n```\n\n")
        elif tag == "code":
            if not self.in_pre:
                self._emit("`")
        elif tag in {"i", "em"}:
            self._emit("*")
        elif tag in {"b", "strong"}:
            self._emit("**")
        elif tag == "a" and self.link_stack:
            info = self.link_stack.pop()
            label = info["buf"].strip()
            href = html_lib.unescape(info["href"]).strip()
            if not href:
                self._emit(label)
                return
            if not label:
                self._emit(href)
                return
            # HN often truncates bare URL link text with "..."
            stripped_label = label.rstrip(".")
            if label == href or (
                stripped_label.lower().startswith(("http://", "https://"))
                and href.startswith(stripped_label)
            ):
                self._emit(href)
            else:
                self._emit(f"[{label}]({href})")

    def handle_data(self, data: str) -> None:
        self._emit(data)


def clean_hn_html(raw_html: str) -> str:
    """Clean HN Algolia comment_text HTML into normalized Markdown paragraphs."""
    if not raw_html:
        return ""
    conv = _HNHTMLConverter()
    conv.feed(raw_html)
    conv.close()

    text = "".join(conv.tokens).replace("\r\n", "\n").replace("\r", "\n")
    # Clean empty emphasis markers
    text = re.sub(r"\*\*\s+\*\*", " ", text)
    text = re.sub(r"\*\s+\*", " ", text)

    blocks = re.split(r"\n[ \t]*\n+", text)
    paragraphs: list[str] = []
    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        if stripped.startswith("```"):
            # Preserve internal newlines and indentation inside fenced code blocks
            paragraphs.append(stripped)
            continue
        lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in stripped.splitlines()]
        non_empty = [ln for ln in lines if ln]
        if not non_empty:
            continue
        # Keep quote lines (> ...) on separate lines, join normal wrapped lines
        if any(ln.startswith(">") for ln in non_empty):
            paragraphs.append("\n".join(non_empty))
        else:
            paragraphs.append(" ".join(non_empty))
    return "\n\n".join(paragraphs).strip()


def count_words(text: str) -> int:
    return len(WORD_RE.findall(text))


def should_keep_comment(cleaned_text: str, config: dict) -> bool:
    """Return True if a cleaned HN comment meets quality thresholds."""
    text = cleaned_text.strip()
    if not text:
        return False

    normalized_phrase = PUNCT_EDGE_RE.sub("", re.sub(r"\s+", " ", text).lower())
    if normalized_phrase in config.get("drop_exact_phrases", []):
        return False

    if config.get("drop_url_only", True):
        without_urls = URL_RE.sub("", text)
        if not WORD_RE.findall(without_urls):
            return False

    if len(text) < int(config.get("min_chars", 150)):
        return False
    if count_words(text) < int(config.get("min_words", 30)):
        return False
    return True


def _extract_published_date(hit: dict) -> tuple[str, str]:
    created_at = str(hit.get("created_at") or "").strip()
    if len(created_at) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", created_at):
        return created_at[:10], "day"
    created_at_i = hit.get("created_at_i")
    if isinstance(created_at_i, (int, float)) and created_at_i > 0:
        dt = datetime.fromtimestamp(int(created_at_i), tz=timezone.utc)
        return dt.strftime("%Y-%m-%d"), "day"
    return "", "unknown"


def _clean_single_line(value: object) -> str:
    if value is None:
        return ""
    text = html_lib.unescape(str(value))
    return re.sub(r"\s+", " ", text).strip()


def parse_hn_hit(hit: dict, *, snapshot_at: str) -> dict | None:
    """Parse a raw Algolia HN comment hit into normalized metadata and cleaned Markdown body."""
    object_id = str(hit.get("objectID") or "").strip()
    if not object_id:
        return None
    raw_comment = hit.get("comment_text")
    if not isinstance(raw_comment, str) or not raw_comment.strip():
        return None

    body = clean_hn_html(raw_comment)
    if not body:
        return None

    published_at, precision = _extract_published_date(hit)
    story_id = "" if hit.get("story_id") is None else str(hit.get("story_id")).strip()
    story_title = _clean_single_line(hit.get("story_title"))
    story_url = _clean_single_line(hit.get("story_url"))
    parent_id = "" if hit.get("parent_id") is None else str(hit.get("parent_id")).strip()

    source_id = f"pg-hn-{object_id}"
    source_family = f"pg-hn-story-{story_id}" if story_id else source_id
    title = f"Re: {story_title}" if story_title else f"HN Comment #{object_id}"

    canonical_hit = json.dumps(hit, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    source_snapshot_sha256 = hashlib.sha256(canonical_hit.encode("utf-8")).hexdigest()
    content_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()

    meta = {
        "id": source_id,
        "slug": object_id,
        "source_family": source_family,
        "source_type": "hn-comment",
        "title": title,
        "author": "Paul Graham",
        "speaker_id": "pg",
        "stance_weight": "direct-reply",
        "data_layer": "raw",
        "source_url": HN_ITEM_URL_TEMPLATE.format(object_id=object_id),
        "published_at": published_at,
        "published_at_precision": precision,
        "snapshot_at": snapshot_at,
        "source_snapshot_sha256": source_snapshot_sha256,
        "content_sha256": content_sha256,
        "word_count": count_words(body),
        "footnote_count": 0,
        "license": "LicenseRef-Original-Rights-Retained",
        "story_id": story_id,
        "story_title": story_title,
        "story_url": story_url,
        "parent_id": parent_id,
    }
    return {"meta": meta, "body": body}


def render_hn_markdown(meta: dict, body: str) -> str:
    """Render a single HN comment to deterministic Markdown with JSON-scalar YAML front matter."""
    lines = ["---"]
    for key, value in meta.items():
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {meta['title']}")
    lines.append("")
    lines.append(body.strip())
    return "\n".join(lines).rstrip() + "\n"
