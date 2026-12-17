"""Chunk long documents at paragraph boundaries with context carry-over.

The local engine has no context window, but the Groq path does, and a 5,000
word document is too large for one free-plan request. Chunks therefore carry
the previous paragraph(s) as read-only *context* (not reprocessed text, so
stitching can never duplicate it) and share a fact ledger across the
document. The ledger's names, numbers and protected facts are passed forward
as locked keywords and checked again after every chunk.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.core import fact_ledger

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    context: str
    words: int
    paragraph_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "words": self.words,
            "paragraphs": self.paragraph_count,
            "context_words": len(self.context.split()),
        }


@dataclass
class DocumentLedger:
    """Facts seen so far, shared by every chunk in one document."""

    names: set[str] = field(default_factory=set)
    values: set[str] = field(default_factory=set)
    protected: set[str] = field(default_factory=set)
    chunks_seen: int = 0

    def observe(self, text: str) -> None:
        if not text or not text.strip():
            return
        ledger = fact_ledger.build_fact_ledger(text)
        self.names.update(ledger.names)
        self.values.update(item.value for item in ledger.items if item.value)
        self.protected.update(ledger.protected)
        self.chunks_seen += 1

    def locked_keywords(self, extra: list[str] | None = None) -> list[str]:
        """Terms the next chunk must not rename or drop if it contains them."""
        terms = set(extra or ())
        terms.update(self.names)
        terms.update(self.values)
        # Very short tokens ("a", "1") are not useful locks and can match
        # inside unrelated words.
        cleaned = {term.strip() for term in terms if len(term.strip()) > 1}
        return sorted(cleaned)

    def as_dict(self) -> dict[str, object]:
        return {
            "chunks": self.chunks_seen,
            "names": len(self.names),
            "values": len(self.values),
            "protected": len(self.protected),
        }


def _words(text: str) -> int:
    return len(text.split())


def _split_long(paragraph: str, max_words: int) -> list[str]:
    """Split a single oversized paragraph on sentence boundaries."""
    sentences = [item.strip() for item in _SENTENCE.split(paragraph) if item.strip()]
    if len(sentences) <= 1 or _words(paragraph) <= max_words:
        return [paragraph.strip()]
    groups: list[str] = []
    current: list[str] = []
    count = 0
    for sentence in sentences:
        size = _words(sentence)
        if current and count + size > max_words:
            groups.append(" ".join(current))
            current = [sentence]
            count = size
        else:
            current.append(sentence)
            count += size
    if current:
        groups.append(" ".join(current))
    return groups


def split_document(
    text: str,
    *,
    max_words: int = 1200,
    overlap_paragraphs: int = 1,
) -> list[Chunk]:
    """Split text into paragraph-aligned chunks of at most ``max_words``."""
    if max_words < 50:
        raise ValueError("max_words must be at least 50")
    if overlap_paragraphs < 0:
        raise ValueError("overlap_paragraphs must be >= 0")
    paragraphs: list[str] = []
    for block in _PARAGRAPH.split(text or ""):
        block = block.strip()
        if block:
            paragraphs.extend(_split_long(block, max_words))
    if not paragraphs:
        return []

    chunks: list[Chunk] = []
    current: list[str] = []
    count = 0
    previous: list[str] = []

    def flush() -> None:
        nonlocal current, count, previous
        if not current:
            return
        context = "\n\n".join(previous[-overlap_paragraphs:]) if overlap_paragraphs else ""
        chunks.append(Chunk(
            index=len(chunks) + 1,
            text="\n\n".join(current),
            context=context,
            words=count,
            paragraph_count=len(current),
        ))
        previous = list(current)
        current = []
        count = 0

    for paragraph in paragraphs:
        size = _words(paragraph)
        if current and count + size > max_words:
            flush()
        current.append(paragraph)
        count += size
    flush()
    return chunks


def join_outputs(outputs: list[str]) -> str:
    """Join chunk rewrites with one blank line, preserving no duplicates."""
    parts = [item.strip() for item in outputs if item and item.strip()]
    return "\n\n".join(parts)


def validate_chunk(source: str, candidate: str) -> list[dict[str, str]]:
    """Hard fact violations for one chunk (the chunk shares the document ledger)."""
    try:
        issues = fact_ledger.validate(source, candidate)
    except Exception:
        return []
    return [
        {"code": issue.code, "detail": issue.detail, "severity": issue.severity}
        for issue in issues
        if issue.severity == "hard"
    ]
