#!/usr/bin/env python3
"""Deterministic, stdlib-only parser for paulgraham.com essays, dates, and footnotes."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

BASE_URL = "https://paulgraham.com/"
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE_DAY_RE = re.compile(
    rf"^(?P<month>{MONTH_RE})\.?\s+(?P<day>\d{{1,2}}),?\s+(?P<year>(?:19|20)\d{{2}})\b",
    re.IGNORECASE,
)
DATE_MONTH_RE = re.compile(
    rf"^(?P<month>{MONTH_RE})\.?\s+(?P<year>(?:19|20)\d{{2}})\b",
    re.IGNORECASE,
)
DATE_YEAR_RE = re.compile(r"^(?P<year>(?:19|20)\d{2})\b")
REV_RE = re.compile(
    rf"(?:,\s*)?(?:\(?\s*rev\.?\s*(?:{MONTH_RE})\.?\s*(?:\d{{1,2}},?\s*)?(?:19|20)\d{{2}}\s*\)?)",
    re.IGNORECASE,
)
SLUG_CLEAN_RE = re.compile(r"[^a-z0-9-]+")


def slug_from_url(href: str) -> str:
    """Derive a stable lowercase slug from an essay href or URL."""
    path = urlsplit(href).path
    name = path.rsplit("/", 1)[-1]
    stem = re.sub(r"\.(?:html?|txt)$", "", name, flags=re.IGNORECASE).lower()
    slug = SLUG_CLEAN_RE.sub("-", stem).strip("-")
    if not slug:
        raise ValueError(f"Cannot derive slug from href: {href!r}")
    return slug


def parse_articles_index(index_html: str) -> list[dict[str, str]]:
    """Extract ordered essay list from paulgraham.com/articles.html."""
    cleaned = re.sub(r"<!--.*?-->", "", index_html, flags=re.DOTALL)
    # Match rows in the essay list table: each essay entry is preceded by the bullet gif
    # or is a plain <a href="...">Title</a> inside the main articles list (excluding nav/rss/featured <u> links).
    entries: list[dict[str, str]] = []
    seen_slugs: set[str] = set()

    # The essay list starts after the intro table ("If you're not sure which to read")
    # and ends before the RSS footer table.
    rss_pos = cleaned.lower().find('<a href="rss.html">')
    body = cleaned[:rss_pos] if rss_pos != -1 else cleaned

    # Find all links inside <font ...>...</font> blocks that do NOT wrap <u>...</u> (featured intro links)
    for match in re.finditer(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', body, flags=re.IGNORECASE | re.DOTALL):
        href = match.group(1).strip()
        raw_label = match.group(2)
        # Skip image links (banner/nav), featured intro links (wrapped in <u>), and index/rss
        if "<img" in raw_label.lower() or "<u>" in raw_label.lower():
            continue
        if href in {"index.html", "articles.html", "rss.html"}:
            continue
        title = re.sub(r"<[^>]+>", "", raw_label)
        title = html_lib.unescape(re.sub(r"\s+", " ", title)).strip()
        if not title:
            continue
        source_url = urljoin(BASE_URL, href)
        slug = slug_from_url(href)
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        entries.append({
            "id": f"pg-essay-{slug}",
            "slug": slug,
            "title": title,
            "source_url": source_url,
            "format": "txt" if urlsplit(source_url).path.lower().endswith(".txt") else "html",
        })
    return entries


def parse_date_line(line: str) -> tuple[str, str, str]:
    """Parse an opening date line into (published_at, precision, raw_date).

    Returns ("", "unknown", "") if the line is not a date header.
    """
    text = line.strip()
    if not text or len(text) > 120:
        return "", "unknown", ""

    # Strip trailing notes/revision clauses to test whether the whole line is a date header
    remainder = text
    m_day = DATE_DAY_RE.match(text)
    if m_day:
        month = MONTHS[m_day.group("month").lower()]
        day = int(m_day.group("day"))
        year = int(m_day.group("year"))
        remainder = text[m_day.end():].strip()
        if _is_valid_date_tail(remainder):
            return f"{year:04d}-{month:02d}-{day:02d}", "day", text
        return "", "unknown", ""

    m_month = DATE_MONTH_RE.match(text)
    if m_month:
        month = MONTHS[m_month.group("month").lower()]
        year = int(m_month.group("year"))
        remainder = text[m_month.end():].strip()
        if _is_valid_date_tail(remainder):
            return f"{year:04d}-{month:02d}", "month", text
        return "", "unknown", ""

    m_year = DATE_YEAR_RE.match(text)
    if m_year:
        year = int(m_year.group("year"))
        remainder = text[m_year.end():].strip()
        if _is_valid_date_tail(remainder):
            return f"{year:04d}", "year", text
        return "", "unknown", ""

    return "", "unknown", ""


def _is_valid_date_tail(tail: str) -> bool:
    """Allow empty tail or short revision/publication notes like ', rev. May 2002'."""
    if not tail:
        return True
    cleaned = REV_RE.sub("", tail)
    cleaned = re.sub(
        rf"(?:,\s*|/\s*|\s+and\s+)(?:{MONTH_RE})\.?\s*(?:\d{{1,2}},?\s*)?(?:19|20)\d{{2}}",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.strip(" ,.;()")
    if not cleaned:
        return True
    if len(cleaned) <= 60 and any(
        k in cleaned.lower()
        for k in ("rev", "corrected", "updated", "draft", "from ", "talk", "originally")
    ):
        return True
    return False


class _PGHTMLConverter(HTMLParser):
    """Convert paulgraham.com essay HTML into clean Markdown blocks."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.skip_depth = 0
        self.skip_tags = {"script", "style", "map", "head", "title"}
        self.in_pre = False
        self.link_stack: list[dict[str, str]] = []
        self.tokens: list[str] = []
        self.br_count = 0

    def _emit(self, text: str) -> None:
        if not text:
            return
        self.br_count = 0
        self.tokens.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag in self.skip_tags:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return

        if tag == "br":
            self.br_count += 1
            if self.br_count == 2:
                self.tokens.append("\n\n")
            elif self.br_count == 1:
                self.tokens.append("\n")
        elif tag in {"p", "div", "tr", "hr"}:
            self.br_count = 0
            self.tokens.append("\n\n")
        elif tag in {"h1", "h2", "h3", "h4"}:
            self.br_count = 0
            level = min(int(tag[1]), 4)
            self.tokens.append(f"\n\n{'#' * level} ")
        elif tag == "blockquote":
            self.br_count = 0
            self.tokens.append("\n\n> ")
        elif tag == "li":
            self.br_count = 0
            self.tokens.append("\n- ")
        elif tag == "pre":
            self.br_count = 0
            self.in_pre = True
            self.tokens.append("\n\n```\n")
        elif tag in {"b", "strong"}:
            self._emit("**")
        elif tag in {"i", "em"}:
            self._emit("*")
        elif tag == "a":
            href = attr_map.get("href", "").strip()
            name = attr_map.get("name", "").strip()
            self.link_stack.append({"href": href, "name": name, "buf": ""})

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.skip_tags:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return

        if tag in {"p", "div", "blockquote", "h1", "h2", "h3", "h4", "ul", "ol"}:
            self.br_count = 0
            self.tokens.append("\n\n")
        elif tag == "pre":
            self.in_pre = False
            self.tokens.append("\n```\n\n")
        elif tag in {"b", "strong"}:
            self._emit("**")
        elif tag in {"i", "em"}:
            self._emit("*")
        elif tag == "a" and self.link_stack:
            info = self.link_stack.pop()
            label = info["buf"].strip()
            href = info["href"]
            name = info["name"]
            if not label:
                return
            # Footnote reference (<a href="#f1n">1</a>) or definition (<a name="f1n">1</a>)
            if (href.startswith("#f") and label.isdigit()) or (name.startswith("f") and label.isdigit()):
                self._emit(label)
            elif href and not href.startswith("#") and not href.lower().startswith("javascript:"):
                full_url = urljoin(self.base_url, href)
                self._emit(f"[{label}]({full_url})")
            else:
                self._emit(label)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.link_stack:
            self.link_stack[-1]["buf"] += data
            return
        if self.in_pre:
            self._emit(data)
        else:
            self._emit(data)


def _strip_yc_banner_and_chrome(raw_html: str) -> str:
    """Remove HTML comments, Turbify scripts, and the legacy YC apply promo table."""
    cleaned = re.sub(r"<!--.*?-->", "", raw_html, flags=re.DOTALL)
    # Remove the YC promo box table ("Want to start a startup? Get funded by Y Combinator.")
    cleaned = re.sub(
        r"<table[^>]*>\s*<tr[^>]*>\s*<td[^>]*>.*?Want to start a startup\?.*?</table>",
        "",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    # Remove trailing "You'll find this essay and ... in Hackers & Painters" or translation footers?
    # Keep them out of main body only if they are pure nav/promo tables at the very bottom.
    return cleaned


def _normalize_paragraphs(raw_text: str) -> list[str]:
    """Normalize converted text into clean Markdown paragraphs."""
    # Fix bold/italic markers wrapping only whitespace
    text = re.sub(r"\*\*\s+\*\*", " ", raw_text)
    text = re.sub(r"\*\s+\*", " ", text)
    # Collapse single newlines inside normal paragraphs while preserving code blocks & lists
    raw_blocks = re.split(r"\n\s*\n", text)
    paragraphs: list[str] = []
    for block in raw_blocks:
        stripped = block.strip()
        if not stripped:
            continue
        if stripped.startswith("```") or stripped.startswith("- "):
            paragraphs.append(stripped)
            continue
        # Join wrapped lines inside a paragraph
        joined = re.sub(r"[ \t]*\n[ \t]*", " ", stripped)
        joined = re.sub(r"[ \t]{2,}", " ", joined).strip()
        # Clean stray empty emphasis markers
        joined = re.sub(r"^\*{1,2}$", "", joined).strip()
        if not joined:
            continue
        # Normalize footnote brackets with stray spaces: "[ 1 ]" -> "[1]"
        joined = re.sub(r"\[\s*(\d+)\s*\]", r"[\1]", joined)
        # Skip legacy site footer lines composed solely of translation links
        if re.fullmatch(r"(?:\[[^\]]*Translation[^\]]*\]\([^)]+\)\s*)+", joined, flags=re.IGNORECASE):
            continue
        if joined.lower().startswith("you'll find this essay and ") and "hackers & painters" in joined.lower():
            continue
        if joined.lower() in {"comment on this essay.", "comment on this essay"}:
            continue
        paragraphs.append(joined)
    return paragraphs


FOOTNOTE_DEF_RE = re.compile(r"^\[(\d+)\]\s*(.+)$", re.DOTALL)
NOTES_HEADING_RE = re.compile(r"^(?:\*\*|#{1,4}\s*)?Notes(?:\*\*)?:?$", re.IGNORECASE)


def _split_body_and_footnotes(paragraphs: list[str]) -> tuple[list[str], dict[str, str]]:
    """Separate essay body paragraphs from the Notes section and extract numbered footnotes."""
    notes_idx = None
    for idx, para in enumerate(paragraphs):
        if NOTES_HEADING_RE.match(para.strip()):
            notes_idx = idx
            break

    if notes_idx is None:
        return paragraphs, {}

    body_paras = paragraphs[:notes_idx]
    notes_paras = paragraphs[notes_idx + 1:]

    footnotes: dict[str, str] = {}
    current_num: str | None = None
    trailing_body: list[str] = []

    for para in notes_paras:
        m = FOOTNOTE_DEF_RE.match(para)
        if m:
            current_num = m.group(1)
            footnotes[current_num] = m.group(2).strip()
        elif current_num is not None:
            # Acknowledgments like "Thanks to ..." at the very end belong after notes, not inside the last footnote
            if para.startswith("Thanks to ") or para.startswith("**Thanks**"):
                current_num = None
                trailing_body.append(para)
            else:
                footnotes[current_num] = footnotes[current_num] + "\n\n" + para
        else:
            trailing_body.append(para)

    if trailing_body:
        body_paras = [*body_paras, *trailing_body]

    return body_paras, footnotes


def parse_essay_html(
    raw_html: str,
    *,
    slug: str,
    title: str,
    source_url: str,
) -> dict:
    """Parse a paulgraham.com essay HTML page into structured metadata, body, and footnotes."""
    cleaned = _strip_yc_banner_and_chrome(raw_html)
    converter = _PGHTMLConverter(base_url=source_url)
    converter.feed(cleaned)
    converter.close()

    paragraphs = _normalize_paragraphs("".join(converter.tokens))

    # Extract publication date from the opening paragraphs (handles epigraphs before the date)
    published_at, precision, published_at_raw = "", "unknown", ""
    for probe_idx in range(min(3, len(paragraphs))):
        p_date, p_prec, p_raw = parse_date_line(paragraphs[probe_idx])
        if p_prec != "unknown":
            published_at, precision, published_at_raw = p_date, p_prec, p_raw
            paragraphs = [*paragraphs[:probe_idx], *paragraphs[probe_idx + 1:]]
            break

    body_paras, footnotes = _split_body_and_footnotes(paragraphs)
    body = "\n\n".join(body_paras).strip()
    word_count = len(re.findall(r"\b\w+\b", body + " " + " ".join(footnotes.values())))
    canonical_text = body + ("\n\n" + "\n".join(f"[{k}] {v}" for k, v in footnotes.items()) if footnotes else "")
    content_sha256 = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()

    return {
        "id": f"pg-essay-{slug}",
        "slug": slug,
        "title": title,
        "source_url": source_url,
        "published_at": published_at,
        "published_at_precision": precision,
        "published_at_raw": published_at_raw,
        "body": body,
        "footnotes": footnotes,
        "word_count": word_count,
        "footnote_count": len(footnotes),
        "content_sha256": content_sha256,
    }


def parse_essay_text(
    raw_text: str,
    *,
    slug: str,
    title: str,
    source_url: str,
) -> dict:
    """Parse a plain-text essay/chapter (e.g., acl1.txt, acl2.txt)."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    body = "\n\n".join(paragraphs)
    word_count = len(re.findall(r"\b\w+\b", body))
    content_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return {
        "id": f"pg-essay-{slug}",
        "slug": slug,
        "title": title,
        "source_url": source_url,
        "published_at": "",
        "published_at_precision": "unknown",
        "published_at_raw": "",
        "body": body,
        "footnotes": {},
        "word_count": word_count,
        "footnote_count": 0,
        "content_sha256": content_sha256,
    }


def render_essay_markdown(meta: dict, body: str, footnotes: dict[str, str]) -> str:
    """Render an essay to deterministic Markdown with JSON-compatible YAML front matter."""
    lines = ["---"]
    for key, value in meta.items():
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {meta['title']}")
    lines.append("")
    lines.append(body.strip())
    if footnotes:
        lines.append("")
        lines.append("## Notes")
        lines.append("")
        for num in sorted(footnotes, key=lambda k: int(k) if k.isdigit() else 999999):
            lines.append(f"[{num}] {footnotes[num].strip()}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


FRONT_MATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def parse_markdown_front_matter(text: str) -> tuple[dict, str]:
    """Parse JSON-scalar YAML front matter and return (meta, body)."""
    match = FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    meta: dict = {}
    for line in match.group(1).splitlines():
        if not line.strip():
            continue
        key, sep, raw_val = line.partition(":")
        if not sep:
            continue
        val = raw_val.strip()
        try:
            meta[key.strip()] = json.loads(val)
        except json.JSONDecodeError:
            meta[key.strip()] = val
    return meta, text[match.end():].lstrip("\n")
