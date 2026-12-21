"""Final prose dash cleanup: no em/en dash survives a humanized rewrite.

The skill pass replaces dashes in sentences it sees, but a single dash in a
short sentence, a numeric range, or text coming back from the Groq path can
still reach the displayed rewrite. This module is the last line of defence:
when dash replacement is enabled it rewrites every prose em dash (—), en dash
(–) and spaced double hyphen, while leaving protected spans (code, quotes,
URLs, citations) byte-for-byte unchanged.
"""
from __future__ import annotations

import re

from backend.engine import protect

_DASH = re.compile(r"\s*(?:[\u2014\u2013]|(?<=\s)--(?=\s))\s*")
_NUMERIC_RANGE = re.compile(r"(?<=\d)\s*[\u2014\u2013]\s*(?=\d)")


def _replace_dashes(value: str) -> str:
    # Numeric ranges become a plain hyphen: 10–20 -> 10-20.
    result = _NUMERIC_RANGE.sub("-", value)
    cursor = 0
    while True:
        match = _DASH.search(result, cursor)
        if not match:
            break
        token = match.group(0)
        dash_offset = next(
            (i for i, char in enumerate(token) if char in "\u2014\u2013-"), 0
        )
        dash_at = match.start() + dash_offset
        before = result[dash_at - 1] if dash_at > 0 else ""
        after = result[dash_at + 1] if dash_at + 1 < len(result) else ""
        # Unspaced dash glued to a non-ASCII script (a CJK/Bangla word or a
        # corrupted byte sequence) is treated as part of that token, never as
        # an English prose connector.
        if any(
            neighbor and ord(neighbor) > 127 and not neighbor.isspace()
            for neighbor in (before, after)
        ):
            cursor = match.end()
            continue
        left = result[: match.start()].rstrip()
        right = result[match.end():].lstrip()
        if not right:
            replacement = ""
        elif re.match(r"^(?:for example|namely|including|such as|the following)\b", right, re.I):
            replacement = ": "
        elif re.match(r"^(?:I|We|You|He|She|They|It|This|That|The)\b", right) and re.search(
            r"\b(?:am|are|can|could|did|do|does|has|have|is|may|might|must|should|was|were|will|would)\b",
            right,
            re.I,
        ):
            replacement = ". "
        else:
            replacement = ", "
        result = left + replacement + right
        cursor = len(left) + len(replacement)
    # Tidy punctuation artefacts left by an edge-of-clause dash.
    result = re.sub(r"[ \t]+([,.;:!?])", r"\1", result)
    result = re.sub(r",\s*,+", ",", result)
    result = re.sub(r",\s*([.!?])", r"\1", result)
    result = re.sub(r"(^|\n)[ \t]*,[ \t]*", r"\1", result)
    return result


def has_dash(value: str) -> bool:
    """True when prose (outside protected spans) still has an em/en dash."""
    if not value:
        return False
    masked, _spans = protect.extract(value)
    return bool(_DASH.search(masked))


def sanitize_dashes(text: str) -> str:
    """Remove prose em/en dashes (and spaced --), preserving protected spans."""
    if not text:
        return text
    masked, spans = protect.extract(text)
    cleaned = _replace_dashes(masked)
    if cleaned == masked:
        return text
    restored = protect.restore(cleaned, spans)
    return restored if restored is not None else cleaned
