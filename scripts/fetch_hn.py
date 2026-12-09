#!/usr/bin/env python3
"""Fetch Paul Graham (pg) Hacker News comments via Algolia API into local corpus/hn/ and public catalog/hn.jsonl.

Usage:
  python3 scripts/fetch_hn.py                  # fetch all pg comments (uses local cache if present)
  python3 scripts/fetch_hn.py --limit 100      # keep at most 100 filtered comments
  python3 scripts/fetch_hn.py --since 2020-01-01
  python3 scripts/fetch_hn.py --refresh        # re-fetch from Algolia API ignoring local cache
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
    to_catalog_row,
)

ALGOLIA_API_URL = "https://hn.algolia.com/api/v1/search_by_date"
USER_AGENT = "pg-open-context/0.1 (+https://github.com/Miss-you/pg-open-context; polite research archiver)"
HITS_PER_PAGE = 1000


def fetch_json(url: str, timeout: int = 30, retries: int = 3) -> dict:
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


def _date_to_ts(date_str: str, *, end_of_day: bool = False) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    ts = int(dt.timestamp())
    return ts + 86399 if end_of_day else ts


def fetch_all_hits(
    *,
    since: str = "",
    until: str = "",
    delay: float = 0.25,
) -> list[dict]:
    """Page backwards through Algolia search_by_date using created_at_i windows."""
    since_ts = _date_to_ts(since, end_of_day=False) if since else None
    cursor_ts = _date_to_ts(until, end_of_day=True) + 1 if until else None

    seen_ids: set[str] = set()
    all_hits: list[dict] = []
    page_num = 0

    while True:
        page_num += 1
        numeric_filters: list[str] = []
        if cursor_ts is not None:
            numeric_filters.append(f"created_at_i<={cursor_ts}")
        if since_ts is not None:
            numeric_filters.append(f"created_at_i>={since_ts}")

        params: dict[str, str | int] = {
            "tags": "comment,author_pg",
            "hitsPerPage": HITS_PER_PAGE,
        }
        if numeric_filters:
            params["numericFilters"] = ",".join(numeric_filters)

        url = f"{ALGOLIA_API_URL}?{urllib.parse.urlencode(params)}"
        payload = fetch_json(url)
        hits = payload.get("hits") or []
        if not hits:
            break

        new_count = 0
        min_ts: int | None = None
        for hit in hits:
            oid = str(hit.get("objectID") or "").strip()
            ts = hit.get("created_at_i")
            if isinstance(ts, (int, float)):
                ts_int = int(ts)
                if min_ts is None or ts_int < min_ts:
                    min_ts = ts_int
            if oid and oid not in seen_ids:
                seen_ids.add(oid)
                all_hits.append(hit)
                new_count += 1

        print(
            f"[page {page_num}] fetched={len(hits)} new={new_count} total={len(all_hits)}",
            file=sys.stderr,
        )

        if len(hits) < HITS_PER_PAGE or min_ts is None:
            break

        next_cursor = min_ts if (cursor_ts is None or min_ts < cursor_ts) else (cursor_ts - 1)
        if new_count == 0 and next_cursor == cursor_ts:
            next_cursor = cursor_ts - 1
        if since_ts is not None and next_cursor < since_ts:
            break
        cursor_ts = next_cursor

        if delay > 0:
            time.sleep(delay)

    return all_hits


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="Max kept comments to write (0 = all)")
    parser.add_argument("--since", default="", help="Inclusive start date YYYY-MM-DD")
    parser.add_argument("--until", default="", help="Inclusive end date YYYY-MM-DD")
    parser.add_argument("--delay", type=float, default=0.25, help="Polite delay in seconds between API pages")
    parser.add_argument("--refresh", action="store_true", help="Ignore local raw JSON cache and re-fetch")
    parser.add_argument("--catalog-only", action="store_true", help="Rebuild catalog/hn.jsonl without writing corpus/hn/")
    parser.add_argument("--filter-config", type=Path, default=DEFAULT_FILTER_CONFIG_PATH)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cache_path = ROOT / "data" / "raw_hn" / "hits.jsonl"
    corpus_dir = ROOT / "corpus" / "hn"
    catalog_path = ROOT / "catalog" / "hn.jsonl"

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    catalog_path.parent.mkdir(parents=True, exist_ok=True)

    filter_cfg = load_filter_config(args.filter_config)
    snapshot_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if args.refresh or not cache_path.is_file():
        print("Fetching pg comments from HN Algolia API...", file=sys.stderr)
        hits = fetch_all_hits(since=args.since, until=args.until, delay=args.delay)
        cache_path.write_text(
            "\n".join(json.dumps(h, ensure_ascii=False) for h in hits) + ("\n" if hits else ""),
            encoding="utf-8",
        )
    else:
        print(f"Loading cached hits from {cache_path}", file=sys.stderr)
        hits = [
            json.loads(line)
            for line in cache_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    kept_rows: list[tuple[dict, str, str]] = []
    filtered_by_reason: dict[str, int] = {}
    seen_ids: set[str] = set()

    for hit in hits:
        oid = str(hit.get("objectID") or "").strip()
        if not oid or oid in seen_ids:
            continue
        seen_ids.add(oid)

        parsed = parse_hn_hit(hit, snapshot_at=snapshot_at)
        if parsed is None:
            filtered_by_reason["unparseable"] = filtered_by_reason.get("unparseable", 0) + 1
            continue

        pub = parsed["meta"]["published_at"]
        if args.since and pub < args.since:
            continue
        if args.until and pub > args.until:
            continue

        keep, reason = should_keep_comment(parsed["body"], filter_cfg)
        if not keep:
            filtered_by_reason[reason] = filtered_by_reason.get(reason, 0) + 1
            continue

        kept_rows.append((parsed["meta"], parsed["body"], parsed["corpus_relpath"]))

    # Deterministic order: published_at desc, then numeric objectID desc
    kept_rows.sort(
        key=lambda item: (item[0]["published_at"], int(item[0]["slug"]) if item[0]["slug"].isdigit() else 0),
        reverse=True,
    )
    if args.limit > 0:
        kept_rows = kept_rows[: args.limit]

    catalog_rows: list[dict] = []
    for meta, body, relpath in kept_rows:
        if not args.catalog_only:
            out_path = ROOT / relpath
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(render_hn_markdown(meta, body), encoding="utf-8")
        catalog_rows.append(to_catalog_row(meta, relpath))

    catalog_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in catalog_rows) + ("\n" if catalog_rows else ""),
        encoding="utf-8",
    )

    summary = {
        "total_raw_hits": len(seen_ids),
        "kept": len(catalog_rows),
        "filtered_out": sum(filtered_by_reason.values()),
        "filtered_by_reason": filtered_by_reason,
        "total_words": sum(int(r["word_count"]) for r in catalog_rows),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
