"""Sentence segmentation with protected-span masking.

Paragraph boundaries, bullets, headings, abbreviations, decimals, quotes and
citations are preserved. URLs, emails, code, citations, quoted lines, numbers,
units, proper names and locked keywords are masked before any rewrite.

Legacy path: the production local engine masks with protect.py per
sentence; this module is kept for tests and possible reuse when protected
spans are masked before Groq calls (Phase 2). Do not delete without
checking test_proxy_segment coverage.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.engine import blocks, protect, sentences

_NUMBER = re.compile(r"\b\d+(?:[.,:]\d+)*\b")
_UNIT = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:%|kg|km|cm|mm|ms|s|m|h|min|hr|hrs|GB|MB|KB|TB|USD|EUR|GBP|\$|€|£)\b",
    re.IGNORECASE,
)
_NAME = re.compile(r"\b[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*\b")
_SENT_START = re.compile(r"(?:^|[.!?]\s+|\n)")


@dataclass
class Span:
    placeholder: str
    original: str
    kind: str = "protected"


@dataclass
class SentenceUnit:
    index: int
    text: str
    block_index: int
    piece_index: int
    trailing: str
    paragraph: str


@dataclass
class SegmentedDocument:
    original: str
    paragraphs: list[str]
    units: list[SentenceUnit] = field(default_factory=list)


def mask_protected(
    text: str, locked_keywords: list[str] | None = None
) -> tuple[str, list[Span]]:
    """Mask protected spans; restore with :func:`restore_masked`."""
    masked, base = protect.extract(text or "")
    spans: list[Span] = [Span(s.placeholder, s.original, "protect") for s in base]
    next_id = len(spans)

    def add(match: re.Match[str], kind: str) -> str:
        nonlocal next_id
        original = match.group(0)
        if "PHRASIA_PROTECT_" in original:
            return original
        placeholder = f"[PHRASIA_PROTECT_{next_id}]"
        next_id += 1
        spans.append(Span(placeholder, original, kind))
        return placeholder

    for pattern, kind in ((_UNIT, "unit"), (_NUMBER, "number")):
        masked = pattern.sub(lambda m: add(m, kind), masked)
    # Proper names; avoid sentence-initial common capitalization.
    def name_sub(match: re.Match[str]) -> str:
        value = match.group(0)
        if _SENT_START.search(masked[max(0, match.start() - 3):match.start()]) and value.split()[0].lower() in _COMMON_STARTS:
            return value
        if value.lower() in _COMMON_STARTS:
            return value
        return add(match, "name")
    masked = _NAME.sub(name_sub, masked)
    for keyword in locked_keywords or []:
        if not keyword:
            continue
        pattern = re.compile(re.escape(keyword), re.IGNORECASE)
        masked = pattern.sub(lambda m: add(m, "locked"), masked)
    return masked, spans


_COMMON_STARTS = {
    "a", "an", "the", "this", "that", "these", "those", "it", "is", "are",
    "was", "were", "we", "you", "they", "he", "she", "in", "on", "at", "for",
    "and", "but", "or", "so", "to", "of", "as", "if", "when", "while", "no",
}


def restore_masked(masked: str, spans: list[Span]) -> str | None:
    result = masked
    for span in spans:
        if result.count(span.placeholder) != 1:
            return None
        result = result.replace(span.placeholder, span.original)
    if any(span.placeholder in result for span in spans):
        return None
    return result


def segment(text: str) -> SegmentedDocument:
    original = text or ""
    parsed = blocks.parse(original)
    paragraphs: list[str] = []
    units: list[SentenceUnit] = []
    index = 0
    for block_index, block in enumerate(parsed):
        working = block.body if block.label and block.body else block.text
        if block.kind not in {"heading", "empty"} and working.strip():
            paragraphs.append(working)
        if block.kind in {"heading", "empty"} or not working.strip():
            continue
        for piece_index, piece in enumerate(sentences.split(working)):
            core = piece.rstrip()
            trailing = piece[len(core):]
            if core.strip():
                index += 1
                units.append(
                    SentenceUnit(
                        index=index,
                        text=core.strip(),
                        block_index=block_index,
                        piece_index=piece_index,
                        trailing=trailing,
                        paragraph=working,
                    )
                )
    return SegmentedDocument(original=original, paragraphs=paragraphs, units=units)
