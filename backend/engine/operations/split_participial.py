"""Split a long sentence at a safe participial tail or non-restrictive relative tail.

`X, playing a ... by ...` -> `X. They play a ... by ...`.
`X, which is ...` -> `X. It is ...`.

Preconditions:
- the first part is an independent clause (pronoun + finite verb, finite
  auxiliary/copula, or regular past tense);
- the tail refers back to that clause's subject and keeps every content word;
- no protected span, quote, colon, semicolon or dash pair is crossed;
- `that` is rejected: after a comma it is normally restrictive or a complement,
  so splitting it can change reference;
- the module only produces candidates; validation, meaning and tell guards run
  in `humanize._apply_structural` before anything is accepted.
"""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

RISK = 1
_PROTECTED = re.compile(r"\[PHRASIA_PROTECT_\d+\]", re.I)
_PARTICIPIAL = re.compile(
    r"^(?P<main>.+?),\s*(?P<gerund>[A-Za-z]+ing)\b"
    r"(?P<tail>\s+(?:a|an|the|its|their|his|her|our|your)\b[^.!?:;&]*?\bby\b[^.!?:;&]*?)"
    r"(?P<stop>[.!?])?$",
    re.I,
)
_RELATIVE = re.compile(
    r"^(?P<before>.+?),\s*(?P<marker>which|that)\s+(?P<rel>[^,!?;]+?)"
    r"(?:,\s*(?P<after>[^!?;]+?))?(?P<stop>[.!?])?$",
    re.I,
)
_FINITE = {
    "am", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did",
    "can", "could", "will", "would", "shall", "should", "may", "might", "must",
}
_PRONOUN = re.compile(r"\b(?P<p>I|you|we|they|he|she|it)\b\s+(?P<verb>[A-Za-z]+)\b", re.I)
_DETERMINER = {"the", "a", "an", "this", "that", "these", "those", "many", "several", "our", "their", "its", "his", "her"}
_IRREGULAR = {
    "be": {"I": "am", "They": "are", "It": "is"},
    "do": {"It": "does"},
    "go": {"It": "goes"},
    "have": {"It": "has"},
}


_BAD_CLAUSE_START = {
    "because", "since", "although", "though", "while", "when", "where",
    "if", "unless", "until", "before", "after", "as", "which", "who",
    "whom", "whose", "that",
}


def _clause_can_stand(value: str) -> bool:
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", value)
    if not words or words[0].lower() in _BAD_CLAUSE_START:
        return False
    return _independent_clause(value)


def _subject_phrase_ok(value: str) -> bool:
    """True for a plain subject NP such as "The policy" or "The policies"."""
    if "," in value or not _independent_clause(value + " is here"):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", value)
    if not 1 <= len(words) <= 8:
        return False
    if words[0].lower() in _BAD_CLAUSE_START:
        return False
    if any(word.lower() in _FINITE for word in words):
        return False
    if any(len(word) > 4 and word.lower().endswith("ed") for word in words):
        return False
    return True


def _independent_clause(part: str) -> bool:
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", part)
    if len(words) < 3:
        return False
    lowered = {word.lower() for word in words}
    if lowered & _FINITE or re.search(r"\b[A-Za-z]{3,}ed\b", part):
        return True
    if _PRONOUN.search(part):
        return True  # pronoun + verb is finite in either number
    for index, word in enumerate(words):
        if len(word) > 3 and word.lower().endswith("s"):
            previous = words[index - 1].lower() if index else ""
            if previous not in _DETERMINER:
                return True  # lexical third-person singular: `the plan starts`
            if index + 1 < len(words) and not words[index + 1].lower().endswith("s"):
                return True  # plural subject + bare verb: `the plans change`
    return False


def _subject_for(main: str) -> str:
    """Resolve the tail subject from grammar, never from a topic word list."""
    match = _PRONOUN.search(main)
    if match:
        pronoun = match.group("p").lower()
        return {
            "i": "I", "you": "You", "we": "We", "they": "They",
            "he": "He", "she": "She", "it": "It",
        }[pronoun]
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", main)}
    if words & {"are", "were", "have", "do"}:
        return "They"
    if words & {"is", "was", "has", "does"}:
        return "It"
    return "It"


def _infinitive(gerund: str) -> str:
    value = gerund.lower()
    if value.endswith("ying"):
        stem = value[:-3]
        if len(stem) == 2 and stem.endswith("y"):
            return stem[0] + "ie"  # lying -> lie, tying -> tie, dying -> die
    if not value.endswith("ing"):
        return value
    stem = value[:-3]
    if len(stem) >= 2 and stem[-1] == stem[-2] and stem[-1] not in "aeiouwxy":
        return stem[:-1]  # running -> run, stopping -> stop
    if stem.endswith("e"):
        return stem + "e"  # seeing -> see, being -> be
    if re.search(r"[^aeiouy]$", stem) and re.search(r"[aeiou][^aeiouy]$", stem):
        return stem + "e"  # shaping -> shape, making -> make, using -> use
    return stem  # playing -> play, working -> work, displaying -> display


def _present(gerund: str, subject: str) -> str:
    base = _infinitive(gerund)
    singular = _IRREGULAR.get(base, {}).get("It")
    if singular is None:
        if re.search(r"[^aeiou]y$", base):
            singular = base[:-1] + "ies"
        elif re.search(r"(?:s|x|z|ch|sh)$", base):
            singular = base + "es"
        else:
            singular = base + "s"
    return base if subject != "It" else singular


def _relative_subject(clause: str) -> str | None:
    first = re.match(r"[A-Za-z]+", clause)
    if not first:
        return None
    verb = first.group(0).lower()
    if verb in {"are", "were", "have", "do", "go"}:
        return "They"
    if verb in {"is", "was", "has", "does"}:
        return "It"
    return "It"  # third-person singular lexical verb


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    value = text.strip()
    if len(value.split()) < 8 or _PROTECTED.search(value):
        return []
    if "—" in value or "–" in value or re.search(r"\s--\s", value):
        return []
    stop = value[-1] if value[-1:] in ".!?" else "."
    body = value.rstrip(".!?").strip()
    out: list[Candidate] = []

    match = _PARTICIPIAL.match(body)
    if match:
        main = match.group("main").strip()
        gerund = match.group("gerund")
        tail = (match.group("tail") or "").strip()
        if (
            _independent_clause(main)
            and len(main.split()) >= 5
            and len(tail.split()) >= 4
            and not _PROTECTED.search(main + tail)
        ):
            subject = _subject_for(main)
            verb = _present(gerund, subject)
            candidate = f"{main}{stop} {subject} {verb} {tail}{stop}"
            out.append(Candidate(
                text=candidate,
                operation="split_participial",
                risk=RISK,
                detail="participial tail -> separate independent clause",
            ))

    match = _RELATIVE.match(body)
    if match:
        before = match.group("before").strip()
        marker = match.group("marker").lower()
        rel = match.group("rel").strip()
        after = (match.group("after") or "").strip()
        # `, that` is restrictive/complemental after a comma; splitting changes
        # which noun the clause modifies, so it is rejected by this precondition.
        # A comma inside the relative clause's own list ("make butter, cheese,
        # yogurt, and ghee") is not the clause-closing comma: when an `after`
        # part is present it must resume the main clause without list commas
        # and the pre-relative part must be a plain subject phrase (not a
        # subordinate clause or an object inside one).
        frame = f"{before} {after}".strip() if after else before
        if (
            marker == "which"
            and _independent_clause(frame)
            and len(rel.split()) >= 2
            and (
                (not after and _clause_can_stand(before))
                or (after and _subject_phrase_ok(before) and "," not in after)
            )
        ):
            subject = _relative_subject(rel)
            if subject and not _PROTECTED.search(before + rel + after):
                if after:
                    # Keep the list/coordination punctuation the relative
                    # clause sat inside ("milk, which ... , cheese" must not
                    # collapse to "milk cheese").
                    joiner = ", " if (
                        re.match(r"[a-z][\w'-]*\s*,", after)
                        or re.match(r"(?:and|but|or)\b", after, re.I)
                    ) else " "
                    head = f"{before}{joiner}{after}"
                else:
                    head = before
                out.append(Candidate(
                    text=f"{head}{stop} {subject} {rel}{stop}",
                    operation="split_participial",
                    risk=RISK,
                    detail="non-restrictive relative tail -> separate sentence",
                ))
    return out
