#!/usr/bin/env python3
"""Fetch Paul Graham essays from paulgraham.com into local corpus/ and public catalog/essays.jsonl.

Usage:
  python3 scripts/fetch_essays.py                  # fetch all essays (uses local cache if present)
  python3 scripts/fetch_essays.py --limit 10       # fetch first 10 essays for quick smoke test
  python3 scripts/fetch_essays.py --refresh        # re-fetch from network ignoring local HTML cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from pg_parser import (
    BASE_URL,
    parse_articles_index,
    parse_essay_html,
    parse_essay_text,
    render_essay_markdown,
)

ARTICLES_URL = BASE_URL + "articles.html"
USER_AGENT = "pg-open-context/0.1 (+https://github.com/pg-open-context; polite research archiver)"


def fetch_bytes(url: str, timeout: int = 20, retries: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def decode_html(data: bytes) -> str:
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="Limit number of essays fetched (0 = all)")
    parser.add_argument("--delay", type=float, default=0.25, help="Polite delay in seconds between network requests")
    parser.add_argument("--refresh", action="store_true", help="Ignore local raw HTML cache and re-fetch")
    parser.add_argument("--catalog-only", action="store_true", help="Rebuild catalog/essays.jsonl from cached HTML without writing corpus/")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cache_dir = ROOT / "data" / "raw_html"
    corpus_dir = ROOT / "corpus" / "essays"
    catalog_path = ROOT / "catalog" / "essays.jsonl"

    cache_dir.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)

    snapshot_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    index_cache = cache_dir / "_articles.html"
    if args.refresh or not index_cache.is_file():
        print(f"Fetching index: {ARTICLES_URL}", file=sys.stderr)
        index_bytes = fetch_bytes(ARTICLES_URL)
        index_cache.write_bytes(index_bytes)
    else:
        index_bytes = index_cache.read_bytes()

    entries = parse_articles_index(decode_html(index_bytes))
    if args.limit > 0:
        entries = entries[: args.limit]

    print(f"Discovered {len(entries)} essays from articles.html", file=sys.stderr)

    catalog_rows: list[dict] = []
    failures: list[tuple[str, str]] = []

    for idx, entry in enumerate(entries, 1):
        slug = entry["slug"]
        ext = "txt" if entry["format"] == "txt" else "html"
        raw_path = cache_dir / f"{slug}.{ext}"
        try:
            if args.refresh or not raw_path.is_file():
                raw_bytes = fetch_bytes(entry["source_url"])
                raw_path.write_bytes(raw_bytes)
                if args.delay > 0:
                    time.sleep(args.delay)
            else:
                raw_bytes = raw_path.read_bytes()

            source_snapshot_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            raw_text = decode_html(raw_bytes)

            if entry["format"] == "txt":
                parsed = parse_essay_text(
                    raw_text,
                    slug=slug,
                    title=entry["title"],
                    source_url=entry["source_url"],
                )
            else:
                parsed = parse_essay_html(
                    raw_text,
                    slug=slug,
                    title=entry["title"],
                    source_url=entry["source_url"],
                )

            meta = {
                "id": parsed["id"],
                "slug": slug,
                "source_family": parsed["id"],
                "source_type": "essay",
                "title": parsed["title"],
                "author": "Paul Graham",
                "speaker_id": "pg",
                "stance_weight": "direct",
                "data_layer": "raw",
                "source_url": parsed["source_url"],
                "published_at": parsed["published_at"],
                "published_at_precision": parsed["published_at_precision"],
                "snapshot_at": snapshot_at,
                "source_snapshot_sha256": source_snapshot_sha256,
                "content_sha256": parsed["content_sha256"],
                "word_count": parsed["word_count"],
                "footnote_count": parsed["footnote_count"],
                "license": "LicenseRef-Original-Rights-Retained",
            }

            if not args.catalog_only:
                md_text = render_essay_markdown(meta, parsed["body"], parsed["footnotes"])
                (corpus_dir / f"{slug}.md").write_text(md_text, encoding="utf-8")

            # Public catalog row: pure factual metadata, zero body text
            catalog_row = {
                **meta,
                "data_layer": "structured",
                "corpus_relpath": f"corpus/essays/{slug}.md",
            }
            catalog_rows.append(catalog_row)

            if idx % 25 == 0 or idx == len(entries):
                print(
                    f"[{idx}/{len(entries)}] {slug}: date={parsed['published_at'] or 'unknown'} "
                    f"words={parsed['word_count']} notes={parsed['footnote_count']}",
                    file=sys.stderr,
                )
        except Exception as exc:  # noqa: BLE001
            failures.append((slug, str(exc)))
            print(f"ERROR [{idx}/{len(entries)}] {slug}: {exc}", file=sys.stderr)

    # Write deterministic catalog sorted by published_at desc, then id asc
    catalog_rows.sort(key=lambda r: (r["published_at"] != "", r["published_at"], r["id"]), reverse=True)
    # Keep unknown dates at the end, sorted by id
    dated = [r for r in catalog_rows if r["published_at"]]
    undated = sorted((r for r in catalog_rows if not r["published_at"]), key=lambda r: r["id"])
    ordered = [*dated, *undated]

    catalog_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in ordered) + "\n",
        encoding="utf-8",
    )

    summary = {
        "total_discovered": len(entries),
        "succeeded": len(ordered),
        "failed": len(failures),
        "dated": len(dated),
        "undated": len(undated),
        "with_footnotes": sum(1 for r in ordered if r["footnote_count"] > 0),
        "total_words": sum(r["word_count"] for r in ordered),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
