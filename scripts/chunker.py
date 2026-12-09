#!/usr/bin/env python3
"""Deterministic paragraph-grouped chunker with inline footnote attachment."""

from __future__ import annotations

import re
from dataclasses import dataclass

FOOTNOTE_REF_RE = re.compile(r"\[(\d+)\]")
FOOTNOTE_DEF_RE = re.compile(r"^\[(\d+)\]\s*(.+)$", re.DOTALL)
WORD_RE = re.compile(r"\b\w+\b")


@dataclass
class Chunk:
    chunk_id: str
    source_id: str
    section: str
    chunk_index: int
    para_start: int
    para_end: int
    word_count: int
    footnote_ids: list[str]
    text: str


def count_words(text: str) -> int:
    return len(WORD_RE.findall(text))


def split_essay_sections(markdown_body: str) -> tuple[list[str], dict[str, str]]:
    """Split rendered essay Markdown body into body paragraphs and footnote map."""
    body = markdown_body.strip()
    # Strip leading H1 title if present
    lines = body.splitlines()
    if lines and lines[0].startswith("# "):
        body = "\n".join(lines[1:]).strip()

    notes_split = re.split(r"(?m)^##\s+Notes\s*$", body, maxsplit=1)
    main_text = notes_split[0].strip()
    notes_text = notes_split[1].strip() if len(notes_split) > 1 else ""

    body_paras = [p.strip() for p in re.split(r"\n\s*\n", main_text) if p.strip()]
    footnotes: dict[str, str] = {}
    if notes_text:
        current_num: str | None = None
        for para in [p.strip() for p in re.split(r"\n\s*\n", notes_text) if p.strip()]:
            m = FOOTNOTE_DEF_RE.match(para)
            if m:
                current_num = m.group(1)
                footnotes[current_num] = m.group(2).strip()
            elif current_num is not None:
                footnotes[current_num] = footnotes[current_num] + "\n\n" + para
    return body_paras, footnotes


def chunk_essay(
    source_id: str,
    markdown_body: str,
    *,
    target_words: int = 420,
    max_words: int = 560,
) -> list[Chunk]:
    """Group essay paragraphs into stable chunks and inline-attach referenced footnotes."""
    body_paras, footnotes = split_essay_sections(markdown_body)
    chunks: list[Chunk] = []
    chunk_idx = 0

    if body_paras:
        current_paras: list[tuple[int, str]] = []
        current_words = 0

        def flush() -> None:
            nonlocal chunk_idx, current_paras, current_words
            if not current_paras:
                return
            chunk_idx += 1
            p_start = current_paras[0][0]
            p_end = current_paras[-1][0]
            base_text = "\n\n".join(text for _, text in current_paras)
            # Find referenced footnote numbers in order of appearance
            seen_fn: list[str] = []
            for num in FOOTNOTE_REF_RE.findall(base_text):
                if num in footnotes and num not in seen_fn:
                    seen_fn.append(num)
            full_text = base_text
            if seen_fn:
                fn_lines = [f"[{num}] {footnotes[num]}" for num in seen_fn]
                full_text = (
                    base_text
                    + "\n\n[Footnotes referenced in this passage]\n"
                    + "\n\n".join(fn_lines)
                )
            chunks.append(
                Chunk(
                    chunk_id=f"{source_id}#p{p_start:03d}-p{p_end:03d}",
                    source_id=source_id,
                    section="Body",
                    chunk_index=chunk_idx,
                    para_start=p_start,
                    para_end=p_end,
                    word_count=count_words(full_text),
                    footnote_ids=seen_fn,
                    text=full_text,
                )
            )
            current_paras = []
            current_words = 0

        for p_idx, para in enumerate(body_paras, 1):
            p_words = count_words(para)
            if current_paras and (
                current_words >= target_words or current_words + p_words > max_words
            ):
                flush()
            current_paras.append((p_idx, para))
            current_words += p_words
        flush()

    # Also index Notes as standalone chunk(s) so direct footnote lookup works
    if footnotes:
        sorted_nums = sorted(footnotes, key=lambda k: int(k) if k.isdigit() else 999999)
        note_group: list[tuple[str, str]] = []
        note_words = 0
        note_part = 0

        def flush_notes() -> None:
            nonlocal chunk_idx, note_group, note_words, note_part
            if not note_group:
                return
            chunk_idx += 1
            note_part += 1
            ids = [n for n, _ in note_group]
            text = "\n\n".join(f"[{n}] {t}" for n, t in note_group)
            chunks.append(
                Chunk(
                    chunk_id=f"{source_id}#notes-{note_part:02d}",
                    source_id=source_id,
                    section="Notes",
                    chunk_index=chunk_idx,
                    para_start=0,
                    para_end=0,
                    word_count=count_words(text),
                    footnote_ids=ids,
                    text=text,
                )
            )
            note_group = []
            note_words = 0

        for num in sorted_nums:
            entry_text = footnotes[num]
            w = count_words(entry_text)
            if note_group and note_words + w > max_words:
                flush_notes()
            note_group.append((num, entry_text))
            note_words += w
        flush_notes()

    return chunks


def chunk_derived_markdown(
    source_id: str,
    markdown_body: str,
    *,
    target_words: int = 420,
    max_words: int = 560,
) -> list[Chunk]:
    """Chunk derived context/*.md documents by ## headings and paragraphs."""
    sections = [s.strip() for s in re.split(r"(?m)(?=^##\s+)", markdown_body.strip()) if s.strip()]
    chunks: list[Chunk] = []
    chunk_idx = 0
    for sec in sections:
        heading_m = re.match(r"^##\s+(.+)$", sec.splitlines()[0])
        sec_name = heading_m.group(1).strip() if heading_m else "Overview"
        paras = [p.strip() for p in re.split(r"\n\s*\n", sec) if p.strip()]
        buf: list[str] = []
        words = 0
        for p in paras:
            pw = count_words(p)
            if buf and (words >= target_words or words + pw > max_words):
                chunk_idx += 1
                text = "\n\n".join(buf)
                chunks.append(
                    Chunk(
                        chunk_id=f"{source_id}#c{chunk_idx:03d}",
                        source_id=source_id,
                        section=sec_name,
                        chunk_index=chunk_idx,
                        para_start=0,
                        para_end=0,
                        word_count=count_words(text),
                        footnote_ids=[],
                        text=text,
                    )
                )
                buf = []
                words = 0
            buf.append(p)
            words += pw
        if buf:
            chunk_idx += 1
            text = "\n\n".join(buf)
            chunks.append(
                Chunk(
                    chunk_id=f"{source_id}#c{chunk_idx:03d}",
                    source_id=source_id,
                    section=sec_name,
                    chunk_index=chunk_idx,
                    para_start=0,
                    para_end=0,
                    word_count=count_words(text),
                    footnote_ids=[],
                    text=text,
                )
            )
    return chunks


def chunk_hn_comment(
    source_id: str,
    markdown_body: str,
    *,
    section: str = "Comment",
    target_words: int = 420,
    max_words: int = 560,
) -> list[Chunk]:
    """Chunk an HN comment on demand: single chunk for short comments, paragraph-grouped for long ones."""
    body = markdown_body.strip()
    lines = body.splitlines()
    if lines and lines[0].startswith("# "):
        body = "\n".join(lines[1:]).strip()

    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    if not paras:
        return []

    sec_label = section.strip() or "Comment"
    total_words = sum(count_words(p) for p in paras)
    if total_words <= max_words:
        full_text = "\n\n".join(paras)
        return [
            Chunk(
                chunk_id=f"{source_id}#p001-p{len(paras):03d}",
                source_id=source_id,
                section=sec_label,
                chunk_index=1,
                para_start=1,
                para_end=len(paras),
                word_count=count_words(full_text),
                footnote_ids=[],
                text=full_text,
            )
        ]

    chunks: list[Chunk] = []
    chunk_idx = 0
    current_paras: list[tuple[int, str]] = []
    current_words = 0

    def flush() -> None:
        nonlocal chunk_idx, current_paras, current_words
        if not current_paras:
            return
        chunk_idx += 1
        p_start = current_paras[0][0]
        p_end = current_paras[-1][0]
        full_text = "\n\n".join(text for _, text in current_paras)
        chunks.append(
            Chunk(
                chunk_id=f"{source_id}#p{p_start:03d}-p{p_end:03d}",
                source_id=source_id,
                section=sec_label,
                chunk_index=chunk_idx,
                para_start=p_start,
                para_end=p_end,
                word_count=count_words(full_text),
                footnote_ids=[],
                text=full_text,
            )
        )
        current_paras = []
        current_words = 0

    for p_idx, para in enumerate(paras, 1):
        p_words = count_words(para)
        if current_paras and (
            current_words >= target_words or current_words + p_words > max_words
        ):
            flush()
        current_paras.append((p_idx, para))
        current_words += p_words
    flush()
    return chunks
