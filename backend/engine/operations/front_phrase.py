"""Front a trailing prepositional phrase: `S V ... in X` -> `In X, S V ...`.

Real prose often ends a clause with a locative / manner / instrument phrase
("Their dung is also used as natural fertilizer ... in many rural areas").
Moving that phrase to the front changes the sentence opening and rhythm while
keeping every word and every fact, which is exactly what the meaning guard and
the fluency checks can verify without a generative model.

Preconditions (any candidate that fails them is dropped before validation):

- single sentence, no quotes / protected tokens crossed;
- the main clause (everything before the moved phrase) reads as an independent
  clause and does not end on a dangling preposition, determiner or subordinator;
- the moved tail is a plain phrase: it carries no finite verb, no subordinator /
  relative marker (except a relative clause inside a `with ...` phrase), and no
  comma-introduced clause;
- the fronted tail starts with a preposition that is safe sentence-initially
  (never `as`, `since`, `before`, `after`, `for`, `until` -- the grammar gate
  treats sentence-initial subordinators/coordinators as a break);
- the rest of the sentence is lowercased only when the first word is a common
  word (pronoun/determiner or a regular plural), never `I` or a proper name.

This module only proposes candidates; ``humanize._apply_structural`` runs the
validators, meaning guard and tell check before anything is accepted.
"""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context
from backend.engine.operations.split_participial import _independent_clause

RISK = 1
_PROTECTED = re.compile(r"\[PHRASIA_PROTECT_\d+\]", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_FINITE = {
    "am", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did",
    "can", "could", "will", "would", "shall", "should", "may", "might", "must",
}
_SUBORDINATORS = {
    "because", "although", "though", "while", "when", "where", "if", "unless",
    "until", "since", "as", "that", "which", "who", "whom", "whose",
    "so", "yet", "whereas", "whether",
}
# Prepositions safe as the first word of a fronted phrase. Excluded: `as`,
# `since`, `before`, `after`, `until` (sentence-initial subordinators), `for`
# (a coordinator for the grammar gate), and `of`/`by`/`about` (usually
# noun/verb complements: "the highlights of the tour", "fell by 44%").
_FRONTABLE = {
    "in", "at", "on", "with", "from", "during", "under", "across", "around",
    "through", "over", "near", "inside", "outside", "within", "without",
    "behind", "beyond", "into", "onto", "despite",
}
# `between`/`among` usually complete a noun ("a balance between A and B"):
# fronting them changes what the phrase attaches to.
_CLOSED = {
    "the", "a", "an", "this", "that", "these", "those", "and", "or", "but",
    "of", "to", "in", "on", "at", "for", "with", "by", "from", "as", "than",
    "because", "since", "while", "although", "though", "if", "when", "where",
    "not", "no", "very", "is", "are", "was", "were", "be", "been", "being",
    "has", "have", "had", "do", "does", "did", "will", "would", "can", "could",
}
# Words that cannot end the main clause before a fronted phrase.
_BAD_MAIN_END = _CLOSED | {"very", "more", "most", "such", "many", "much"}
# Adjectives after a linking verb leave the main clause dangling:
# `Their dung is also used as natural` (before "for farming ...").
_ADJECTIVE_SUFFIXES = (
    "al", "ful", "ous", "ive", "able", "ible", "ic", "ish", "ary", "less",
    "ent", "ant",
)
_LOWER_SAFE = {
    "the", "a", "an", "this", "that", "these", "those", "it", "he", "she",
    "they", "we", "you", "there", "here", "their", "his", "her", "its", "our",
    "your", "my", "many", "most", "some", "all", "each", "every", "such",
    "people", "children", "farmers", "students", "workers", "cows", "animals",
    "water", "food", "milk", "birds", "plants", "trees", "cities", "countries",
}


def _words(body: str) -> list[re.Match[str]]:
    return list(_WORD.finditer(body))


def _lower_first(text: str) -> str:
    word = text.split(None, 1)[0] if text.split() else ""
    if not word or word == "I":
        return text
    lowered = word.lower()
    if lowered in _LOWER_SAFE:
        return text[:1].lower() + text[1:]
    # A plural common noun ("Cows", "Farmers") only lowers next to a plural
    # verb; a singular verb with an -s subject ("James is") is a proper name.
    if lowered.endswith("s") and not lowered.endswith(("ss", "us", "is", "ous")):
        if re.search(r"\b(?:are|were|have|do)\b", text[:80]):
            return text[:1].lower() + text[1:]
    return text


def _tail_has_finite(tail: str) -> bool:
    for token in _words(tail):
        if token.group(0).lower() in _FINITE:
            return True
    return False


def _tail_has_subordinator(tail: str, *, allow_relative: bool) -> bool:
    for token in _words(tail):
        word = token.group(0).lower()
        if word in _SUBORDINATORS:
            if allow_relative and word in {"that", "which", "who", "whom", "whose"}:
                continue
            return True
    return False


def _looks_like_new_clause(tail: str) -> bool:
    # `, including ...` is a supplement inside the phrase, not a new clause.
    return bool(re.search(
        r",\s+(?!(?:including|excluding|regarding|concerning|following)\b)"
        r"[A-Za-z]+(?:ed|ing)\b",
        tail,
        re.I,
    ))


def _main_dangles(main: str) -> bool:
    tokens = [token.group(0).lower() for token in _words(main)]
    if not tokens:
        return True
    last = tokens[-1]
    if last in _BAD_MAIN_END:
        return True
    if last.endswith(_ADJECTIVE_SUFFIXES) and len(tokens) > 1 and tokens[-2] in {
        "as", "is", "are", "was", "were", "be", "been", "being", "very", "more", "most", "so", "too",
    }:
        return True
    return False


def _starts_with_phrase_opener(main: str) -> bool:
    """`Slowly but surely, S V ...` / `In 2024, S V ...`: comma opener.

    Fronting a later phrase ahead of an already-fronted adverbial leaves a
    capitalized phrase stranded mid-sentence and changes the scope order.
    """
    comma = main.find(",")
    if comma < 0:
        return False
    prefix = main[:comma]
    if len(prefix.split()) > 8:
        return False
    return not any(token.group(0).lower() in _FINITE for token in _words(prefix))
_SENTENCE_BOUNDARY = re.compile(r"[.!?]\s+\S")


def _candidates(value: str) -> list[str]:
    body = value.rstrip(".!?").strip()
    stop = value[-1] if value[-1:] in ".!?" else "."
    if "\n" in body or _SENTENCE_BOUNDARY.search(body):
        return []
    tokens = _words(body)
    if len(tokens) < 7:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for index, match in enumerate(tokens):
        prep = match.group(0).lower()
        if prep not in _FRONTABLE:
            continue
        if index < 3 or len(tokens) - index < 2:
            continue
        main = body[: match.start()].rstrip(" ,;:")
        tail = body[match.start():].strip()
        if not main or not tail:
            continue
        if _starts_with_phrase_opener(main):
            continue
        if not _independent_clause(main) or _main_dangles(main):
            continue
        main_words = [token.group(0).lower() for token in _words(main)]
        if (
            prep == "with"
            and len(main_words) >= 2
            and main_words[-2] in {"is", "are", "was", "were", "be", "been", "being", "seems", "appears"}
            and main_words[-1].endswith(("ed", "ing"))
        ):
            # `He is associated with X` is a participial complement, not a
            # trailing adverbial; fronting it reads as archaic/ungrammatical.
            continue
        tail_words = [token.group(0) for token in _words(tail)]
        allow_relative = prep == "with"
        limit = 22 if allow_relative else 13
        if len(tail_words) < 2 or len(tail_words) > limit:
            continue
        if _tail_has_finite(tail):
            continue
        if _tail_has_subordinator(tail, allow_relative=allow_relative):
            continue
        if _looks_like_new_clause(tail):
            continue
        second = tail_words[1].lower() if len(tail_words) > 1 else ""
        if second in {"and", "or", "but"}:
            continue
        candidate = f"{tail[:1].upper() + tail[1:]}, {_lower_first(main)}{stop}"
        if candidate not in seen:
            seen.add(candidate)
            out.append(candidate)
        if len(out) >= 3:
            break
    return out


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    value = (text or "").strip()
    if not value or _PROTECTED.search(value):
        return []
    if "—" in value or "–" in value or ";" in value:
        return []
    return [
        Candidate(
            text=candidate,
            operation="front_phrase",
            risk=RISK,
            detail="trailing prepositional phrase fronted",
        )
        for candidate in _candidates(value)
    ]
