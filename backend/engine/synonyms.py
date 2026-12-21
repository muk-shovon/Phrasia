"""Curated POS-safe synonym replacement with density caps."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from backend.engine import inflect, sentences

DATA = Path(__file__).resolve().parent / "data" / "synonyms.json"
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


@lru_cache(maxsize=1)
def data() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


def _choice(options: list[str], seed: str) -> str:
    return options[int(sha256(seed.encode("utf-8")).hexdigest(), 16) % len(options)]


def _lemma_forms(word: str, pos: str) -> list[str]:
    """Candidate base forms for a regular inflected surface word.

    Only forms matching the entry's part of speech are tried; in particular
    -ing forms are not mapped to verbs (``building`` / ``including`` are not
    safe gerund substitutions)."""
    lowered = word.lower()
    kind = (pos or "").lower()
    candidates: list[str] = []
    if kind == "noun":
        if lowered.endswith("ies") and len(lowered) > 3:
            candidates.append(lowered[:-3] + "y")
        if lowered.endswith("es") and len(lowered) > 2:
            candidates.append(lowered[:-2])
        if lowered.endswith("s") and not lowered.endswith(("ss", "us", "is")) and len(lowered) > 2:
            candidates.append(lowered[:-1])
    elif kind == "verb":
        if lowered.endswith("ies") and len(lowered) > 3:
            candidates.append(lowered[:-3] + "y")
        if lowered.endswith("es") and len(lowered) > 2:
            candidates.append(lowered[:-2])
        if lowered.endswith("s") and not lowered.endswith(("ss", "us", "is")) and len(lowered) > 2:
            candidates.append(lowered[:-1])
        if lowered.endswith("ied") and len(lowered) > 3:
            candidates.append(lowered[:-3] + "y")
        if lowered.endswith("ed") and len(lowered) > 3:
            candidates.append(lowered[:-2])
            candidates.append(lowered[:-1])
    seen: set[str] = set()
    return [item for item in candidates if not (item in seen or seen.add(item))]


def _entry_for(word: str, entries: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    lowered = word.lower()
    if lowered in entries:
        return entries[lowered], lowered
    # Noun and verb entries can share a surface lemma prefix; try each kind.
    for kind in ("noun", "verb"):
        for candidate in _lemma_forms(lowered, kind):
            entry = entries.get(candidate)
            if entry and str(entry.get("pos", "")).lower() == kind:
                return entry, candidate
    return None, lowered


def replace_sentence(sentence: str, seed: str) -> str:
    config = data()
    cap = int(config["density_cap_per_sentence"])
    used = 0

    def sub(match: re.Match[str]) -> str:
        nonlocal used
        word = match.group(0)
        if used >= cap:
            return word
        entry, _lemma = _entry_for(word, config["entries"])
        if not entry:
            return word
        if str(entry.get("pos", "")).lower() == "verb":
            before_words = re.findall(r"[A-Za-z]+", sentence[:match.start()])
            if before_words and before_words[-1].lower() in {
                "the", "a", "an", "this", "that", "these", "those", "his", "her",
                "its", "their", "our", "your", "my", "some", "any", "many", "few",
                "several", "both", "all", "no",
            }:
                # A determiner marks a noun use (`the change`, `a support`).
                return word
        options = list(entry["replacements"])
        if not options:
            return word
        # Frame/POS safety: reject substitutions invalid in this grammatical frame.
        from backend.engine.substitution_guard import frame_ok, grammar_ok, replaced_collocation_ok

        start = int(sha256((seed + word.lower()).encode("utf-8")).hexdigest(), 16) % len(options)
        for offset in range(len(options)):
            chosen = options[(start + offset) % len(options)]
            replacement = inflect.form_of(chosen, word, str(entry.get("pos", "adjective")))
            if word[:1].isupper():
                replacement = replacement[:1].upper() + replacement[1:]
            entry_check = {"replacement": replacement, "pos": entry.get("pos", "adjective"),
                           "frame_precondition": entry.get("frame_precondition", entry.get("pos", "")),
                           "risk": int(entry.get("risk", 1))}
            before = sentence[max(0, match.start() - 45):match.start()]
            after = sentence[match.end():match.end() + 45]
            if not frame_ok(entry_check, word, before, after):
                continue
            candidate = sentence[:match.start()] + replacement + sentence[match.end():]
            if not grammar_ok(candidate) or not replaced_collocation_ok(sentence, candidate):
                continue
            used += 1
            return replacement
        return word

    return _WORD.sub(sub, sentence)


def replace(text: str, seed: str) -> str:
    """Replace at most the per-paragraph cap across each paragraph."""
    config = data()
    paragraph_cap = int(config["density_cap_per_paragraph"])
    result: list[str] = []
    for paragraph in re.split(r"(\n\s*\n)", text):
        if not paragraph.strip():
            result.append(paragraph)
            continue
        parts = sentences.split(paragraph)
        total = 0
        rewritten: list[str] = []
        for index, part in enumerate(parts):
            candidate = replace_sentence(part, f"{seed}:{index}")
            added = sum(1 for a, b in zip(_WORD.findall(part), _WORD.findall(candidate)) if a.lower() != b.lower())
            if total + added > paragraph_cap:
                rewritten.append(part)
            else:
                total += added
                rewritten.append(candidate)
        result.append("".join(rewritten))
    return "".join(result)
