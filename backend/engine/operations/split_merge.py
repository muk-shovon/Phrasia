"""Split long sentences; merge short adjacent pairs sharing a subject."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import lexicon, validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

_SPLIT = re.compile(r"^(?P<a>.+?)\s+(?:and|but|yet|while|although|because|so)\s+(?P<b>.+?)([.!?])?$", re.I)
_FINITE = {
    "am", "is", "are", "was", "were", "be", "been", "have", "has", "had",
    "do", "does", "did", "can", "could", "will", "would", "shall", "should",
    "may", "might", "must",
}
_PAST = {"got", "went", "said", "took", "made", "came", "saw", "knew", "felt", "thought", "put", "kept", "left", "found", "gave", "held", "wrote"}
_PRONOUN = {"i", "you", "we", "they", "he", "she", "it"}
# Common base forms used only to tell a finite -s verb from a plural noun.
_BASE_VERBS = {
    "affect", "answer", "ask", "build", "buy", "change", "cite", "close", "contribute",
    "cover", "cut", "emphasize", "expand", "fall", "follow", "give", "grow",
    "help", "highlight", "improve", "include", "increase",
    "join", "keep", "launch", "lead", "leave", "like", "make", "meet",
    "move", "need", "offer", "open", "pass", "pay", "plan", "provide",
    "foster", "streamline", "integrate", "maintain", "deliver", "create",
    "enable", "unlock", "elevate", "raise",
    "reach", "read", "reduce", "remain", "rest", "review", "rise", "run",
    "save", "sell", "share", "ship", "show", "speak", "start", "support",
    "take", "tell", "test", "use", "want", "work", "write",
}
_PROTECTED = re.compile(r"\[PHRASIA_[A-Z_]+\d*\]|(?:https?://|www\.)|[\"“”`]")
_SENSITIVE = {
    "not", "no", "never", "none", "may", "might", "could", "can", "should",
    "must", "often", "usually", "sometimes", "perhaps", "probably",
    "all", "always", "any", "both", "each", "every", "few", "many", "much",
    "several", "some", "usually", "various", "very",
}
_OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}


def _words(value: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", value or "")]


def _verb_initial(word: str) -> bool:
    if word in _BASE_VERBS:
        return True
    if word.endswith("ed") and word[:-2] in _BASE_VERBS:
        return True
    return word.endswith("s") and (word[:-1] in _BASE_VERBS or word[:-2] in _BASE_VERBS)


_SUBORDINATE_START = {
    "because", "since", "although", "though", "while", "when", "where",
    "if", "unless", "until", "before", "after", "as", "which", "who",
    "whom", "whose", "that", "whereas",
}


def _is_clause(value: str, *, head_only: bool = False) -> bool:
    words = _words(value[:160] if head_only else value)
    if len(words) < (2 if head_only else 3):
        return False
    if words[0] in _SUBORDINATE_START:
        # A subordinate/relative fragment is not an independent clause.
        return False
    if head_only and re.match(r"^\s*[A-Za-z][\w'-]*\s*,", value):
        # A lone list item followed by a comma ("ghee, cows are ...") is not
        # a clause head.
        return False
    window = words[:5] if head_only else words
    finite = next(
        (index for index, word in enumerate(window) if word in _FINITE or word in _PAST),
        None,
    )
    if finite is not None:
        if head_only and finite == 0:
            # "Has a battery" is a predicate fragment, not an independent clause.
            return False
        return True
    if words[0] in _PRONOUN and len(words) >= 2:
        return True
    if head_only and _verb_initial(words[0]):
        # "Foster collaboration", "Raises morale", "Showed her findings"
        # begin with a verb, so they are fragments, not independent clauses.
        return False
    if re.search(r"\b[A-Za-z]{3,}ed\b", value[:160] if head_only else value):
        return True
    return any(len(word) > 3 and word.endswith("s") for word in window)


def split(text: str, context: Context | None = None) -> list[Candidate]:
    """Split only where BOTH sides are clauses; never cut a list or noun phrase."""
    match = _SPLIT.match(text.strip())
    if not match:
        return []
    a = match.group("a").strip()
    a = a.rstrip(",")
    b = match.group("b").strip()
    stop = match.group(3) or "."
    # An Oxford-comma list ("milk, cheese, yogurt, and ghee, cows ...") is not
    # a clause boundary even when both sides contain finite-looking words.
    if match.group("a").rstrip().endswith(",") and match.group("a").rstrip().count(",") >= 2:
        return []
    if len(a.split()) < 4 or len(b.split()) < 4:
        return []
    if not _is_clause(a) or not _is_clause(b, head_only=True):
        return []
    if not a.endswith((".", "!", "?")):
        a += "."
    b = b[0].upper() + b[1:]
    return [Candidate(text=f"{a} {b}{stop}".replace("..", "."), operation="split", risk=1, detail="independent clause split")]


def _looks_verb(raw: str, following: str = "") -> bool:
    if raw in _FINITE or raw in _PAST or raw in _BASE_VERBS or lexicon.guess(raw) == "verb":
        return True
    if (
        len(raw) > 3 and raw.endswith("s") and not raw.endswith("ss")
        and not raw.endswith("us")
    ):
        next_raw = following.lower().rstrip(".!?,")
        if next_raw in _FINITE | set(lexicon.AUXILIARIES) | set(lexicon.MODALS):
            # "The plans are clear" has a plural noun, not a finite -s verb.
            return False
        if raw in {"goes", "does"}:
            stem = raw[:-2]
        elif raw.endswith("es") and raw[:-2].endswith(("s", "x", "z", "ch", "sh")):
            stem = raw[:-2]
        else:
            stem = raw[:-1]
        return stem in _BASE_VERBS or lexicon.guess(stem) == "verb"
    return False


def subject_predicate(sentence: str) -> tuple[str, str] | None:
    """Return the shared subject and predicate of a short finite sentence."""
    body = (sentence or "").strip().rstrip(".!?")
    words = body.split()
    if len(words) < 2 or len(words) > 14:
        return None
    for index in range(1, len(words)):
        raw = words[index].lower()
        if raw.endswith("'s"):
            raw = raw[:-2]
        following = words[index + 1] if index + 1 < len(words) else ""
        if _looks_verb(raw, following):
            return " ".join(words[:index]), " ".join(words[index:])
    return None


def merged_text(first: str, second: str) -> str | None:
    """Merge two short sentences with the same subject, keeping that subject once."""
    pair = subject_predicate(first)
    follow = subject_predicate(second)
    if pair is None or follow is None:
        return None
    subject, first_pred = pair
    second_subject, second_pred = follow
    if subject.lower() != second_subject.lower():
        return None
    leading = first_pred.split()[0].lower()
    if leading in _FINITE and second_pred.lower().startswith(leading + " "):
        second_pred = second_pred.split(None, 1)[1]
    return f"{subject} {first_pred} and {second_pred}.".replace("  ", " ")


def guard_reasons(first: str, second: str, context: Context | None = None) -> list[str]:
    """Return why an adjacent pair may not be merged."""
    following = (second or "").strip()
    if not following:
        return ["missing_adjacent_sentence"]
    reasons: list[str] = []
    if _PROTECTED.search((first or "") + following):
        reasons.append("protected_token")
    if first.rstrip().endswith("?") or following.rstrip().endswith("?"):
        reasons.append("question")
    if set(_words(first)) & _SENSITIVE or set(_words(following)) & _SENSITIVE:
        reasons.append("meaning_sensitive")
    pair = subject_predicate(first)
    follow = subject_predicate(following)
    if pair is None or follow is None:
        reasons.append("no_shared_subject")
    elif pair[0].lower() != follow[0].lower():
        reasons.append("different_subject")
    return list(dict.fromkeys(reasons))


def _new_tell(text: str, candidate: str) -> bool:
    before = Counter(str(tell.get("id", "")) for tell in scanner.scan(text, _OPTIONS, gated=False))
    after = Counter(str(tell.get("id", "")) for tell in scanner.scan(candidate, _OPTIONS, gated=False))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def merge(text: str, context: Context | None = None) -> list[Candidate]:
    ctx = context or Context()
    following = (ctx.following or ctx.next_core or "").strip()
    reasons = guard_reasons(text, following, ctx)
    if reasons:
        return []
    combined = merged_text(text, following)
    if not combined:
        return []
    source = f"{text.strip()} {following}"
    # Joining two short sentences is a deliberate subject deletion, so the
    # candidate is legitimately shorter than a one-sentence rewrite.
    ok, _validation = validators.validate(
        source, combined, content_min=0.75, length_min=0.6, length_max=1.2
    )
    if not ok or not validators.preserve_voice(source, combined):
        return []
    from backend.engine import meaning

    if not meaning.check(source, combined)[0]:
        return []
    if _new_tell(source, combined):
        return []
    return [Candidate(text=combined, operation="merge", risk=1, detail="shared subject")]


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    return split(text, context) + merge(text, context)
