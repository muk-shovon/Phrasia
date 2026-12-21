"""Clause reorder: `Because A, B` <-> `B because A`, and contrast equivalents.

`While/Although A, B` <-> `B while/although A` or `B, though A`; the reverse
`B, though A` can become `While A, B` or `Though A, B`. Handles a `while`
inside the fronted clause as part of A, not as a comma split. Every candidate
is checked for content retention, voice, meaning and new tells before it is
returned. Risk is 1; protected spans and fragments are refused.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import meaning, validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

_EMPTY = re.compile(r"\b(it is important to note that|it is worth noting that|as mentioned above|as noted above|in order to)\b\s*", re.I)
_MARKERS = (
    "because", "since", "although", "though", "while", "when", "where",
    "if", "unless", "until", "before", "after",
)
_CONTRAST = {"although", "while", "though"}
# Restrictive `where/when` after a noun ("an environment where employees...")
# is not a frontable adverbial clause: fronting changes the proposition.
_INTERNAL_COMMA_MARKERS = {"because", "since", "although", "though", "while"}
_PROTECTED = re.compile(r"\[PHRASIA_[A-Z_]+\d*\]|(?:https?://|www\.)|[\"“”`]")
_OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}
RISK = 1


def _top_comma_count(value: str) -> int:
    depth = 0
    in_quote = False
    count = 0
    for char in value:
        if char in "\"“":
            in_quote = True
        elif char in "\"”":
            in_quote = False
        elif not in_quote:
            if char in "([":
                depth += 1
            elif char in ")]":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                count += 1
    return count


def _split_top_comma(value: str) -> int | None:
    depth = 0
    in_quote = False
    for index, char in enumerate(value):
        if char in "\"“":
            in_quote = True
        elif char in "\"”":
            in_quote = False
        elif not in_quote:
            if char in "([":
                depth += 1
            elif char in ")]":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                return index
    return None


def _capitalise(value: str) -> str:
    return value[:1].upper() + value[1:] if value else value


def _lower_first(value: str) -> str:
    match = re.match(r"^([A-Za-z]+)(.*)$", value)
    if not match:
        return value
    word, rest = match.group(1), match.group(2)
    if word == "I":
        return value
    return word[:1].lower() + word[1:] + rest


def _marker_at_start(value: str) -> str | None:
    lowered = value.lower()
    return next((marker for marker in _MARKERS if lowered.startswith(marker + " ")), None)


def _marker_in_tail(value: str) -> tuple[str, str, int] | None:
    match = re.match(r"^(?P<main>.+?)\s+(?P<marker>because|since|although|though|while|when|where|if)\s+(?P<lead>.+)$", value, re.I)
    if not match:
        return None
    return match.group("marker").lower(), match.group("lead").strip(), match.start("marker")


def guard_reasons(text: str, context: Context | None = None) -> list[str]:
    """Return exact reasons this sentence may not be clause-reordered."""
    body = (text or "").strip().rstrip(".!?").strip()
    if not body:
        return ["empty_sentence"]
    if _PROTECTED.search(text or ""):
        return ["protected_token"]
    comma = _split_top_comma(body)
    if _marker_at_start(body):
        if comma is None:
            return ["missing_comma_in_fronted_clause"]
        lead = body[body.lower().find(" ") + 1:comma].strip()
        main = body[comma + 1:].strip()
    elif comma is not None:
        found = _marker_in_tail(body)
        if found and found[2] < comma:
            main = body[:found[2]].strip()
            lead = found[1]
        else:
            main = body[:comma].strip()
            lead = body[comma + 1:].strip()
    elif _marker_in_tail(body):
        main, _marker = body, ""
        lead = body
    else:
        return ["no_clause_marker"]
    if len(main.split()) < 2 or len(lead.split()) < 2:
        return ["short_clause"]
    return []


def _new_tell(text: str, candidate: str) -> bool:
    before = Counter(str(tell.get("id", "")) for tell in scanner.scan(text, _OPTIONS, gated=False))
    after = Counter(str(tell.get("id", "")) for tell in scanner.scan(candidate, _OPTIONS, gated=False))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def _safe(text: str, candidate: str) -> bool:
    ok, _reasons = validators.validate(text, candidate, content_min=0.9, length_max=1.3)
    if not ok or not validators.preserve_voice(text, candidate):
        return False
    if not meaning.check(text, candidate)[0]:
        return False
    return not _new_tell(text, candidate)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    out: list[Candidate] = []
    value = text.strip()
    body = value.rstrip(".!?").strip()
    stop = value[-1] if value[-1:] in ".!?" else "."

    raw: list[tuple[str, str]] = []

    # Fronted: `Because A while B, C` / `Because A, B`
    marker = _marker_at_start(body)
    top_commas = _top_comma_count(body)
    if marker and top_commas == 1:
        rest = body[len(marker):].lstrip()
        comma = _split_top_comma(rest)
        if comma is not None:
            lead = rest[:comma].strip()
            main = _capitalise(rest[comma + 1:].strip())
            if len(lead.split()) >= 2 and len(main.split()) >= 2:
                raw.append((f"{main} {marker} {lead}{stop}", f"fronted {marker} moved"))
                if marker in _CONTRAST:
                    raw.append((f"{main}, though {lead}{stop}", f"fronted {marker} -> though"))

    # Tail with comma: `B, because A` / `B, while A` / `B, though A`
    comma = _split_top_comma(body)
    found = _marker_in_tail(body)
    if comma is not None and found and found[2] < comma and found[0] in _INTERNAL_COMMA_MARKERS:
        # The marker comes before the first comma, and the subordinate clause
        # itself contains a relative clause / list comma:
        #   `B because A, which ..., and C.`  -> `Because A, which ..., and C, B.`
        tmark, lead, marker_index = found
        main = body[:marker_index].strip()
        if len(main.split()) >= 2 and len(lead.split()) >= 2:
            if tmark in _CONTRAST:
                front = "Although" if tmark == "although" else "While"
                raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"internal-comma tail {tmark} -> fronted"))
                raw.append((f"Though {lead}, {_lower_first(main)}{stop}", f"internal-comma tail {tmark} -> though fronted"))
            else:
                front = "Because" if tmark in {"because", "since"} else _capitalise(tmark)
                raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"internal-comma tail {tmark} -> fronted"))
    elif comma is not None:
        main = _capitalise(body[:comma].strip())
        tail = body[comma + 1:].strip()
        tmark = _marker_at_start(tail)
        if tmark and len(main.split()) >= 2 and len(tail.split()) >= 3:
            lead = tail[len(tmark):].strip()
            if tmark in _CONTRAST:
                raw.append((f"{main}, though {lead}{stop}", f"tail {tmark} -> though"))
                raw.append((f"{main} {tmark} {lead}{stop}", f"tail {tmark} moved"))
                front = "Although" if tmark == "although" else "While"
                raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"tail {tmark} -> fronted"))
                raw.append((f"Though {lead}, {_lower_first(main)}{stop}", f"tail {tmark} -> though fronted"))
            else:
                raw.append((f"{main} {tmark} {lead}{stop}", f"tail {tmark} moved"))
                front = "Because" if tmark in {"because", "since"} else _capitalise(tmark)
                raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"tail {tmark} -> fronted"))
    else:
        # no-comma `B because A` / `B while A` / `B though A`
        if found:
            tmark, lead, marker_index = found
            main = body[:marker_index].strip()
            if len(main.split()) >= 2 and len(lead.split()) >= 2:
                if tmark in _CONTRAST:
                    front = "Although" if tmark == "although" else "While"
                    raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"no-comma tail {tmark} -> fronted"))
                    raw.append((f"Though {lead}, {_lower_first(main)}{stop}", f"no-comma tail {tmark} -> though fronted"))
                else:
                    front = "Because" if tmark in {"because", "since"} else _capitalise(tmark)
                    raw.append((f"{front} {lead}, {_lower_first(main)}{stop}", f"no-comma tail {tmark} -> fronted"))

    if _PROTECTED.search(value):
        raw = []
    for candidate, detail in raw:
        if _safe(value, candidate):
            out.append(Candidate(text=candidate, operation="clause", risk=RISK, detail=detail))

    cleaned = _EMPTY.sub("", value).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    if cleaned != value and not _PROTECTED.search(value):
        out.append(Candidate(text=cleaned, operation="clause", risk=0, detail="empty filler dropped"))
    return out
