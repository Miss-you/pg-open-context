#!/usr/bin/env python3
"""Fetch Paul Graham (`pg`) Hacker News comments via Algolia API into corpus/hn/ and catalog/hn.jsonl.

Usage:
  python3 scripts/fetch_hn.py                        # fetch all pg comments (uses local cache if present)
  python3 scripts/fetch_hn.py --limit 500            # fetch at most 500 raw hits
  python3 scripts/fetch_hn.py --since 2020-01-01     # fetch comments on/after date (UTC)
  python3 scripts/fetch_hn.py --refresh              # ignore local cache and re-fetch from Algolia
  python3 scripts/fetch_hn.py --catalog-only         # rebuild catalog/hn.jsonl from cache without writing corpus/
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from hn_parser import (
    DEFAULT_FILTER_CONFIG_PATH,
    load_filter_config,
    parse_hn_hit,
    render_hn_markdown,
    should_keep_comment,
)

ALGOLIA_ENDPOINT = "https://hn.algolia.com/api/v1/search_by_date"
USER_AGENT = "pg-open-context/0.1 (+https://github.com/Miss-you/pg-open-context; polite research archiver)"
DEFAULT_HITS_PER_PAGE = 1000


def fetch_json(url: str, timeout: int = 30, retries: int = 4) -> dict:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def _date_to_unix(date_str: str, *, end_of_day: bool = False) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    ts = int(dt.timestamp())
    return ts + 86399 if end_of_day else ts


def build_algolia_url(
    *,
    hits_per_page: int = DEFAULT_HITS_PER_PAGE,
    created_gte: int | None = None,
    created_lte: int | None = None,
) -> str:
    params: dict[str, str] = {
        "tags": "comment,author_pg",
        "hitsPerPage": str(hits_per_page),
        "page": "0",
    }
    filters: list[str] = []
    if created_lte is not None:
        filters.append(f"created_at_i<={created_lte}")
    if created_gte is not None:
        filters.append(f"created_at_i>={created_gte}")
    if filters:
        params["numericFilters"] = ",".join(filters)
    return f"{ALGOLIA_ENDPOINT}?{urllib.parse.urlencode(params)}"


def fetch_all_hits(
    *,
    limit: int = 0,
    since_ts: int | None = None,
    until_ts: int | None = None,
    delay: float = 0.25,
    hits_per_page: int = DEFAULT_HITS_PER_PAGE,
    fetcher=fetch_json,
) -> list[dict]:
    """Paginate backwards through Algolia using a sliding created_at_i window."""
    seen: dict[str, dict] = {}
    cursor_lte: int | None = until_ts
    page_num = 0

    while True:
        page_num += 1
        url = build_algolia_url(
            hits_per_page=hits_per_page,
            created_lte=cursor_lte,
            created_gte=since_ts,
        )
        payload = fetcher(url)
        hits = payload.get("hits") or []
        nb_hits = int(payload.get("nbHits") or 0)
        if not hits:
            break

        min_ts: int | None = None
        new_count = 0
        for hit in hits:
            oid = str(hit.get("objectID") or "").strip()
            if oid and oid not in seen:
                seen[oid] = hit
                new_count += 1
            ts = hit.get("created_at_i")
            if isinstance(ts, (int, float)):
                ts_int = int(ts)
                if min_ts is None or ts_int < min_ts:
                    min_ts = ts_int

        print(
            f"[page {page_num}] fetched={len(hits)} new={new_count} total_unique={len(seen)} "
            f"remaining_nbHits={nb_hits} min_ts={min_ts}",
            file=sys.stderr,
        )

        if limit > 0 and len(seen) >= limit:
            break
        if nb_hits <= len(hits) or len(hits) < hits_per_page or min_ts is None:
            break
        if since_ts is not None and min_ts <= since_ts:
            break

        next_cursor = min_ts if (cursor_lte is None or min_ts < cursor_lte) else (min_ts - 1)
        if cursor_lte is not None and next_cursor >= cursor_lte:
            next_cursor = cursor_lte - 1
        cursor_lte = next_cursor
        if delay > 0:
            time.sleep(delay)

    ordered = sorted(
        seen.values(),
        key=lambda h: (int(h.get("created_at_i") or 0), str(h.get("objectID") or "")),
        reverse=True,
    )
    if limit > 0:
        ordered = ordered[:limit]
    return ordered


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="Maximum raw hits to fetch (0 = all)")
    parser.add_argument("--since", default="", help="Only fetch comments on/after YYYY-MM-DD (UTC)")
    parser.add_argument("--until", default="", help="Only fetch comments on/before YYYY-MM-DD (UTC)")
    parser.add_argument("--delay", type=float, default=0.25, help="Polite delay in seconds between requests")
    parser.add_argument("--refresh", action="store_true", help="Ignore local raw JSONL cache and re-fetch")
    parser.add_argument(
        "--catalog-only",
        action="store_true",
        help="Rebuild catalog/hn.jsonl without writing corpus/hn/",
    )
    parser.add_argument(
        "--filter-config",
        type=Path,
        default=DEFAULT_FILTER_CONFIG_PATH,
        help="Path to HN filter config JSON",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cache_path = ROOT / "data" / "raw_hn" / "comments.jsonl"
    corpus_dir = ROOT / "corpus" / "hn"
    catalog_path = ROOT / "catalog" / "hn.jsonl"

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)

    filter_cfg = load_filter_config(args.filter_config)
    snapshot_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    since_ts = _date_to_unix(args.since, end_of_day=False) if args.since else None
    until_ts = _date_to_unix(args.until, end_of_day=True) if args.until else None

    if args.refresh or not cache_path.is_file():
        hits = fetch_all_hits(
            limit=args.limit,
            since_ts=since_ts,
            until_ts=until_ts,
            delay=args.delay,
        )
        cache_path.write_text(
            "\n".join(json.dumps(h, ensure_ascii=False) for h in hits) + ("\n" if hits else ""),
            encoding="utf-8",
        )
    else:
        hits = [
            json.loads(line)
            for line in cache_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if since_ts is not None:
            hits = [h for h in hits if int(h.get("created_at_i") or 0) >= since_ts]
        if until_ts is not None:
            hits = [h for h in hits if int(h.get("created_at_i") or 0) <= until_ts]
        if args.limit > 0:
            hits = hits[: args.limit]

    catalog_rows: list[dict] = []
    skipped_empty = 0
    filtered_out = 0
    kept_object_ids: set[str] = set()

    for hit in hits:
        parsed = parse_hn_hit(hit, snapshot_at=snapshot_at)
        if parsed is None:
            skipped_empty += 1
            continue
        if not should_keep_comment(parsed["body"], filter_cfg):
            filtered_out += 1
            continue

        meta = parsed["meta"]
        oid = meta["slug"]
        kept_object_ids.add(oid)

        if not args.catalog_only:
            md_text = render_hn_markdown(meta, parsed["body"])
            (corpus_dir / f"{oid}.md").write_text(md_text, encoding="utf-8")

        catalog_rows.append(
            {
                **meta,
                "data_layer": "structured",
                "corpus_relpath": f"corpus/hn/{oid}.md",
            }
        )

    # Remove stale corpus/hn/*.md files that no longer match current filter
    if not args.catalog_only:
        for existing in corpus_dir.glob("*.md"):
            if existing.stem not in kept_object_ids:
                existing.unlink()

    # Deterministic sort: published_at desc, then id desc (newer HN IDs first within same day)
    dated = sorted(
        (r for r in catalog_rows if r["published_at"]),
        key=lambda r: (r["published_at"], int(r["slug"]) if r["slug"].isdigit() else 0, r["id"]),
        reverse=True,
    )
    undated = sorted((r for r in catalog_rows if not r["published_at"]), key=lambda r: r["id"])
    ordered = [*dated, *undated]

    catalog_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in ordered) + ("\n" if ordered else ""),
        encoding="utf-8",
    )

    summary = {
        "total_raw_hits": len(hits),
        "skipped_empty": skipped_empty,
        "filtered_out": filtered_out,
        "kept": len(ordered),
        "unique_stories": len({r["story_id"] for r in ordered if r.get("story_id")}),
        "total_words": sum(int(r["word_count"]) for r in ordered),
        "filter_config": filter_cfg,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
