#!/usr/bin/env python3
"""Fail-closed validator for pg-open-context public repo integrity, rights, and release-manifest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_index
from pg_parser import parse_markdown_front_matter

MANIFEST_PATH = ROOT / "release-manifest.json"
ESSAY_ID_REF_RE = re.compile(r"`(pg-essay-[a-z0-9_-]+)`")
HN_ID_REF_RE = re.compile(r"`(pg-hn-[0-9]+)`")
REQUIRED_CONTEXT_FIELDS = (
    "id",
    "title",
    "source_type",
    "data_layer",
    "stance_weight",
    "license",
    "published_at",
    "snapshot_at",
    "source_url",
    "attribution_note",
)
REQUIRED_CATALOG_FIELDS = (
    "id",
    "slug",
    "source_family",
    "source_type",
    "title",
    "author",
    "speaker_id",
    "stance_weight",
    "data_layer",
    "source_url",
    "published_at",
    "published_at_precision",
    "snapshot_at",
    "source_snapshot_sha256",
    "content_sha256",
    "word_count",
    "footnote_count",
    "license",
)
FORBIDDEN_CATALOG_KEYS = {"body", "text", "full_text", "snippet", "excerpt", "footnotes", "comment_text"}
REQUIRED_HN_EXTRA_FIELDS = ("story_id", "story_title", "story_url", "parent_id")
VALID_PRECISIONS = {"day", "month", "year", "unknown"}
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

SECRET_PATTERNS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    "GitHub token": re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}"),
    "Bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    "generic secret": re.compile(
        r"(?i)(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*['\"][^'\"]{8,}"
    ),
}

FORBIDDEN_TRACKED_PREFIXES = ("corpus/", "data/", "output/")
FORBIDDEN_TRACKED_FILES = {".mcp.json", ".mcp.local.json", ".env"}

PUBLIC_SCAN_DIRS = (".agents", ".githooks", "catalog", "config", "context", "docs", "evals", "index", "scripts", "mcp_server", "tests", "LICENSES")
PUBLIC_ROOT_FILES = ("README.md", "INDEX.md", "LICENSE", "LICENSE.md", "AGENTS.md", "CLAUDE.md", ".gitignore")
REQUIRED_EVAL_FIELDS = ("id", "question", "language", "expected_source_types", "must_use", "must_do", "must_not")
EVAL_LIST_FIELDS = ("expected_source_types", "must_use", "must_do", "must_not")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def license_for_path(rel: str) -> str:
    if rel.startswith(("catalog/", "config/", "index/")) or rel == "INDEX.md":
        return "CC0-1.0"
    if rel.startswith("context/"):
        return "CC-BY-4.0"
    return "MIT"


def public_files(root: Path = ROOT) -> list[str]:
    found: set[str] = set()
    for name in PUBLIC_ROOT_FILES:
        if (root / name).is_file():
            found.add(name)
    for folder in PUBLIC_SCAN_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if "__pycache__" in rel or rel.endswith((".pyc", ".pyo", ".DS_Store")):
                continue
            found.add(rel)
    return sorted(found)


def validate_git_red_lines(errors: list[str], root: Path = ROOT) -> None:
    if not (root / ".git").exists():
        return
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        errors.append(f"git ls-files failed: {proc.stderr.strip()}")
        return
    for rel in proc.stdout.splitlines():
        if rel in FORBIDDEN_TRACKED_FILES or rel.startswith(FORBIDDEN_TRACKED_PREFIXES):
            errors.append(f"RED LINE VIOLATION: forbidden local/copyrighted file is git-tracked: {rel}")


def validate_secrets(files: list[str], errors: list[str], root: Path = ROOT) -> None:
    for rel in files:
        if rel == "scripts/validate_release.py":
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                errors.append(f"{rel}: matched potential secret ({label})")


def _validate_jsonl_catalog(
    relpath: str,
    errors: list[str],
    seen_ids: set[str],
    root: Path,
    *,
    extra_required_fields: tuple[str, ...] = (),
    expected_source_type: str = "",
    expected_stance_weight: str = "",
) -> list[dict]:
    catalog_path = root / relpath
    if not catalog_path.is_file():
        errors.append(f"{relpath} is missing")
        return []

    rows: list[dict] = []
    for lineno, line in enumerate(catalog_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{relpath}:{lineno}: invalid JSON ({exc})")
            continue
        rows.append(row)

        for key in (*REQUIRED_CATALOG_FIELDS, *extra_required_fields):
            if key not in row:
                errors.append(f"{relpath}:{lineno}: missing required field '{key}'")
        forbidden = FORBIDDEN_CATALOG_KEYS.intersection(row)
        if forbidden:
            errors.append(f"{relpath}:{lineno}: forbidden full-text keys present: {sorted(forbidden)}")

        rid = str(row.get("id", ""))
        if rid in seen_ids:
            errors.append(f"{relpath}:{lineno}: duplicate id '{rid}'")
        seen_ids.add(rid)

        if row.get("data_layer") != "structured":
            errors.append(f"{rid}: catalog row data_layer must be 'structured'")
        if expected_source_type and row.get("source_type") != expected_source_type:
            errors.append(f"{rid}: catalog row source_type must be '{expected_source_type}'")
        if expected_stance_weight and row.get("stance_weight") != expected_stance_weight:
            errors.append(f"{rid}: catalog row stance_weight must be '{expected_stance_weight}'")
        if row.get("published_at_precision") not in VALID_PRECISIONS:
            errors.append(f"{rid}: invalid published_at_precision '{row.get('published_at_precision')}'")
        if not SHA256_RE.match(str(row.get("source_snapshot_sha256", ""))):
            errors.append(f"{rid}: invalid source_snapshot_sha256")
        if not SHA256_RE.match(str(row.get("content_sha256", ""))):
            errors.append(f"{rid}: invalid content_sha256")
        if not str(row.get("source_url", "")).startswith(("https://", "http://")):
            errors.append(f"{rid}: invalid source_url")
    return rows


def validate_catalog(errors: list[str], root: Path = ROOT) -> dict[str, int]:
    seen_ids: set[str] = set()
    essay_rows = _validate_jsonl_catalog(
        "catalog/essays.jsonl",
        errors,
        seen_ids,
        root,
        expected_source_type="essay",
        expected_stance_weight="direct",
    )
    hn_rows = _validate_jsonl_catalog(
        "catalog/hn.jsonl",
        errors,
        seen_ids,
        root,
        extra_required_fields=REQUIRED_HN_EXTRA_FIELDS,
        expected_source_type="hn-comment",
        expected_stance_weight="direct-reply",
    )

    counts: dict[str, int] = {
        "essays_catalog": len(essay_rows),
        "essays_dated": sum(1 for r in essay_rows if r.get("published_at")),
        "essays_with_footnotes": sum(1 for r in essay_rows if (r.get("footnote_count") or 0) > 0),
        "essays_total_words": sum(int(r.get("word_count") or 0) for r in essay_rows),
        "hn_catalog": len(hn_rows),
        "hn_stories": len({r.get("story_id") for r in hn_rows if r.get("story_id")}),
        "hn_total_words": sum(int(r.get("word_count") or 0) for r in hn_rows),
    }

    filter_cfg_path = root / "config" / "hn_filter.json"
    if filter_cfg_path.is_file():
        try:
            cfg = json.loads(filter_cfg_path.read_text(encoding="utf-8"))
            counts["hn_filter_min_words"] = int(cfg["min_words"])
            counts["hn_filter_min_chars"] = int(cfg["min_chars"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            errors.append(f"config/hn_filter.json: invalid filter config ({exc})")
    else:
        errors.append("config/hn_filter.json is missing")

    return counts


def validate_context_files(errors: list[str], root: Path = ROOT) -> int:
    context_dir = root / "context"
    context_files = sorted(context_dir.glob("*.md")) if context_dir.is_dir() else []
    if not context_files:
        return 0

    essay_ids = {
        str(row.get("id") or "")
        for row in build_index.read_jsonl(root / "catalog" / "essays.jsonl")
        if row.get("id")
    }
    hn_ids = {
        str(row.get("id") or "")
        for row in build_index.read_jsonl(root / "catalog" / "hn.jsonl")
        if row.get("id")
    }

    seen_ids: set[str] = set()
    for path in context_files:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        meta, body = parse_markdown_front_matter(text)
        if not meta:
            errors.append(f"{rel}: missing or invalid single-line JSON-scalar YAML front matter")
            continue

        for key in REQUIRED_CONTEXT_FIELDS:
            if not str(meta.get(key) or "").strip():
                errors.append(f"{rel}: missing or empty required front-matter field '{key}'")

        forbidden = FORBIDDEN_CATALOG_KEYS.intersection(meta)
        if forbidden:
            errors.append(f"{rel}: forbidden full-text keys in front matter: {sorted(forbidden)}")

        cid = str(meta.get("id") or "").strip()
        if cid:
            if cid in seen_ids:
                errors.append(f"{rel}: duplicate context id '{cid}'")
            seen_ids.add(cid)

        if meta.get("data_layer") != "derived":
            errors.append(f"{rel}: data_layer must be 'derived'")
        if meta.get("stance_weight") != "secondary-only":
            errors.append(f"{rel}: stance_weight must be 'secondary-only'")
        if meta.get("license") != "CC-BY-4.0":
            errors.append(f"{rel}: license must be 'CC-BY-4.0'")
        if meta.get("source_type") != "context":
            errors.append(f"{rel}: source_type must be 'context'")
        if not str(meta.get("source_url") or "").startswith(("https://", "http://")):
            errors.append(f"{rel}: invalid source_url")

        if "<!-- provenance:start -->" not in body or "<!-- provenance:end -->" not in body:
            errors.append(f"{rel}: missing provenance banner (<!-- provenance:start --> ... <!-- provenance:end -->)")

        if essay_ids:
            for ref_id in sorted(set(ESSAY_ID_REF_RE.findall(body))):
                if ref_id not in essay_ids:
                    errors.append(f"{rel}: references unknown essay id '{ref_id}'")
        if hn_ids:
            for ref_id in sorted(set(HN_ID_REF_RE.findall(body))):
                if ref_id not in hn_ids:
                    errors.append(f"{rel}: references unknown HN comment id '{ref_id}'")

    return len(context_files)


def validate_evals(errors: list[str], root: Path = ROOT) -> int:
    eval_path = root / "evals" / "questions.jsonl"
    if not eval_path.is_file():
        errors.append("evals/questions.jsonl is missing")
        return 0

    seen_ids: set[str] = set()
    count = 0
    for lineno, line in enumerate(eval_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"evals/questions.jsonl:{lineno}: invalid JSON ({exc})")
            continue
        if not isinstance(row, dict):
            errors.append(f"evals/questions.jsonl:{lineno}: expected JSON object")
            continue
        count += 1

        for key in REQUIRED_EVAL_FIELDS:
            if key not in row:
                errors.append(f"evals/questions.jsonl:{lineno}: missing required field '{key}'")
        forbidden = FORBIDDEN_CATALOG_KEYS.intersection(row)
        if forbidden:
            errors.append(f"evals/questions.jsonl:{lineno}: forbidden full-text keys present: {sorted(forbidden)}")

        qid = str(row.get("id") or "").strip()
        if not qid:
            errors.append(f"evals/questions.jsonl:{lineno}: empty id")
        elif qid in seen_ids:
            errors.append(f"evals/questions.jsonl:{lineno}: duplicate id '{qid}'")
        else:
            seen_ids.add(qid)

        if not str(row.get("question") or "").strip():
            errors.append(f"evals/questions.jsonl:{lineno}: empty question")
        if not str(row.get("language") or "").strip():
            errors.append(f"evals/questions.jsonl:{lineno}: empty language")

        for field in EVAL_LIST_FIELDS:
            val = row.get(field)
            if val is not None and (not isinstance(val, list) or not all(isinstance(x, str) for x in val)):
                errors.append(f"evals/questions.jsonl:{lineno}: field '{field}' must be a list of strings")

    if count == 0:
        errors.append("evals/questions.jsonl has no evaluation questions")
    return count


def build_manifest(files: list[str], counts: dict[str, int], root: Path = ROOT) -> dict:
    license_counts: dict[str, int] = {}
    file_entries = []
    for rel in files:
        lic = license_for_path(rel)
        license_counts[lic] = license_counts.get(lic, 0) + 1
        file_entries.append({
            "path": rel,
            "bytes": (root / rel).stat().st_size,
            "sha256": sha256_file(root / rel),
            "license": lic,
        })
    return {
        "schema_version": 1,
        "repository": "pg-open-context",
        "intended_visibility": "public",
        "copyright_boundary": "Full texts in corpus/ and local indexes in data/ are strictly gitignored and excluded from this public release.",
        "counts": counts,
        "licenses": license_counts,
        "files": file_entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-manifest",
        action="store_true",
        help="Regenerate index pages and release-manifest.json",
    )
    args = parser.parse_args()

    errors: list[str] = []
    if args.write_manifest:
        build_index.write_pages(ROOT)

    validate_git_red_lines(errors, ROOT)
    counts = validate_catalog(errors, ROOT)
    counts["context_notes"] = validate_context_files(errors, ROOT)
    counts["eval_questions"] = validate_evals(errors, ROOT)
    build_index.validate_pages(errors, ROOT)

    files = public_files(ROOT)
    validate_secrets(files, errors, ROOT)

    expected = build_manifest(files, counts, ROOT)
    if args.write_manifest and not errors:
        MANIFEST_PATH.write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        if not MANIFEST_PATH.is_file():
            errors.append("release-manifest.json is missing; run with --write-manifest")
        else:
            actual = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            if actual != expected:
                errors.append("release-manifest.json is stale; rerun with --write-manifest")

    if errors:
        print("Release validation failed:", file=sys.stderr)
        for err in errors:
            print(f"- {err}", file=sys.stderr)
        raise SystemExit(1)

    print(json.dumps({"status": "ok", "counts": counts, "public_files": len(files)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
