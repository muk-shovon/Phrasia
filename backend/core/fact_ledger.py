"""Fact ledger: structured meaning/fact checks for AI rewrites.

Conservative, standard-library-only extraction from a source text, plus a
comparison that returns typed violations. Severity "hard" rejects a
candidate in the AI validator; "soft" is advisory only (repair hint or
warning) and is used whenever the extraction is uncertain, so safe
synonyms and restructurings are never rejected merely because a word
changed. This module never calls a model and never logs text.

Backward compatibility: ``build_ledger``, ``validate`` and
``hard_issues`` remain, and ``Issue``/``Ledger`` are aliases of
``FactViolation``/``FactLedger`` (``FactViolation.kind`` is the code).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from backend.engine import meaning, morphology, sentences, validators
from backend.engine.lexicon import HEDGES, MODALS, NEGATIONS, guess

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "madam"}
_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
)
_DATE_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})\b(?:\s+\d{{4}})?"
    rf"|\b(?:{_MONTHS})\s*,?\s+\d{{4}}\b"
    rf"|\b(?:{_MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\b(?:first|second|third|fourth|fifth)\s+of\s+(?:{_MONTHS})\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_PERCENT_RE = re.compile(r"\d+(?:[.,]\d+)?\s*%")
_CURRENCY_RE = re.compile(
    r"(?:[$€£]\s?\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s*(?:USD|EUR|GBP|dollars?|euros?|pounds?)\b)",
    re.IGNORECASE,
)
_UNIT_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:kg|km|cm|mm|ms|sec|secs|seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|metres?|meters?|grams?|litres?|liters?|miles?|feet|inches)\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"')]+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\(\S+?\)")
_FENCE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_QUOTE_RE = re.compile(r"\"[^\"\n]+\"|“[^”\n]+”")
_CITATION_RE = re.compile(r"\[\d+[\d,\s]*(?:;[\d,\s]*)*\]")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")
_UNIT_CANONICAL = {
    "sec": "s", "secs": "s", "second": "s", "seconds": "s",
    "min": "min", "mins": "min", "minute": "min", "minutes": "min",
    "hour": "h", "hours": "h", "hr": "h", "hrs": "h",
    "day": "day", "days": "day", "week": "week", "weeks": "week",
    "month": "month", "months": "month", "year": "year", "years": "year",
    "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "gram": "g", "grams": "g", "litre": "l", "litres": "l",
    "liter": "l", "liters": "l", "mile": "mile", "miles": "mile",
    "foot": "ft", "feet": "ft", "inch": "in", "inches": "in",
}
_WORD_NUMBERS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18",
    "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40",
    "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
}
_HARD_QUANTIFIERS = {"all", "both", "some", "none", "only"}
_HARD_MODALS = ({"must"}, {"should"}, {"shall"})
_SOFT_MODAL_GROUPS = ({"may", "might"}, {"can", "could"}, {"will", "would"})
_CERTAINTY = {
    "clearly", "certainly", "undoubtedly", "definitely", "necessarily",
    "obviously", "presumably", "likely", "unlikely",
}
_TEMPORAL = {
    "before", "after", "during", "earlier", "later", "first", "then",
    "finally", "previously", "subsequently", "meanwhile", "once",
}
# Proposition relations (cause/contrast/condition). Equivalent markers stay
# in the same group, so "because" -> "since" is not a proposition change;
# losing the relation entirely is a soft warning for review, never hard.
_PROPOSITION_GROUPS = {
    "cause": {"because", "since"},
    "contrast": {"although", "though", "however", "but", "yet", "whereas"},
    "condition": {"if", "unless"},
}
_SUBJECT_WORDS = {"i", "you", "he", "she", "it", "we", "they"}
_OBJECT_WORDS = {"me", "him", "her", "us", "them", "it"}
_NAME_SKIP = {"the", "a", "an", "this", "that", "these", "those"}

ACTION_WORDS = {
    "resign", "resigned", "resigns", "resigning",
    "hire", "hired", "hires", "hiring",
    "approve", "approved", "approves", "approving",
    "reject", "rejected", "rejects", "rejecting",
    "terminate", "terminated", "terminates",
    "promote", "promoted", "promotes",
    "transfer", "transferred", "transfers",
    "sign", "signed", "signs", "signing",
    "cancel", "cancelled", "canceled", "cancels",
}

# Verbs used only for conservative subject/action/object extraction. They
# never become hard "missing action" requirements, so adding a verb here can
# only ever produce a soft warning. Ditransitive verbs may take two objects
# ("Ada gave Bob the book"), which is what makes an active role swap obvious.
_DITRANSITIVE = {
    "give", "gives", "giving", "gave", "given",
    "send", "sends", "sending", "sent",
    "offer", "offers", "offering", "offered",
    "hand", "hands", "handing", "handed",
    "show", "shows", "showing", "showed", "shown",
    "tell", "tells", "telling", "told",
    "bring", "brings", "bringing", "brought",
    "pay", "pays", "paying", "paid",
    "sell", "sells", "selling", "sold",
    "lend", "lends", "lending", "lent",
    "award", "awards", "awarding", "awarded",
    "assign", "assigns", "assigning", "assigned",
    "deliver", "delivers", "delivering", "delivered",
    "promise", "promises", "promising", "promised",
    "recommend", "recommends", "recommending", "recommended",
    "teach", "teaches", "teaching", "taught",
    "write", "writes", "writing", "wrote", "written",
    "buy", "buys", "buying", "bought",
    "mail", "mails", "mailing", "mailed",
    "forward", "forwards", "forwarding", "forwarded",
    "grant", "grants", "granting", "granted",
    "owe", "owes", "owing", "owed",
}
_RELATION_VERBS = ACTION_WORDS | _DITRANSITIVE
_RELATION_STOP = {
    "and", "but", "or", "yet", "so", "because", "although", "though", "while",
    "when", "if", "unless", "until", "that", "which", "who", "whom", "whose",
}
_OBJECT_DETERMINERS = {
    "a", "an", "the", "this", "that", "these", "those", "my", "your", "his",
    "her", "its", "our", "their", "some", "any", "each", "every", "no",
}
# Irregular action inflections that should still count as the same action when
# comparing role relations (gave/given/give -> give).
_ACTION_CANONICAL = {
    "gave": "give", "given": "give", "gives": "give", "giving": "give",
    "sent": "send", "sends": "send", "sending": "send",
    "shown": "show", "showed": "show",
    "told": "tell", "teaches": "teach", "taught": "teach",
    "brought": "bring", "paid": "pay", "sold": "sell", "lent": "lend",
    "wrote": "write", "written": "write", "bought": "buy",
}


@dataclass(frozen=True)
class FactViolation:
    code: str
    severity: str  # "hard" | "soft"
    detail: str

    @property
    def kind(self) -> str:
        return self.code


# Backward-compatible alias (older callers/tests use Issue.kind).
Issue = FactViolation


@dataclass(frozen=True)
class ProtectedSpan:
    text: str
    kind: str  # quote | code | fence | citation | url | link
    start: int = -1


@dataclass(frozen=True)
class FactItem:
    kind: str  # number | percentage | currency | unit | date | time | url
    value: str


@dataclass(frozen=True)
class ActionFact:
    word: str

    @property
    def stem(self) -> str:
        return self.word[:4]


@dataclass(frozen=True)
class RelationFact:
    subject: str
    action: str
    object: str
    confidence: str = "high"
    sentence_index: int = 0
    subject_kind: str = ""  # name | pronoun | determiner-noun | ""
    object_kind: str = ""


@dataclass(frozen=True)
class FactLedger:
    numbers: list[str] = field(default_factory=list)
    percentages: list[str] = field(default_factory=list)
    currencies: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    times: list[str] = field(default_factory=list)
    word_numbers: Counter = field(default_factory=Counter)
    urls: list[str] = field(default_factory=list)
    protected_spans: list[ProtectedSpan] = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    items: list[FactItem] = field(default_factory=list)
    negations: Counter = field(default_factory=Counter)
    modals: Counter = field(default_factory=Counter)
    quantifiers: Counter = field(default_factory=Counter)
    hedges: Counter = field(default_factory=Counter)
    action_facts: list[ActionFact] = field(default_factory=list)
    temporal_markers: list[str] = field(default_factory=list)
    relations: list[RelationFact] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)
    paragraph_count: int = 1
    list_item_count: int = 0
    # Phase 6 order snapshots. They are ordered lists: the comparison below
    # only turns a *different* order into a warning, and only high-confidence
    # date/action pairings become hard rejections.
    entity_sequence: list[str] = field(default_factory=list)
    temporal_sequence: list[str] = field(default_factory=list)
    date_action_pairs: list[tuple[str, str]] = field(default_factory=list)

    @property
    def protected(self) -> list[str]:
        return [_normalise_span(span.text) for span in self.protected_spans]

    @property
    def actions(self) -> set[str]:
        return {fact.word for fact in self.action_facts}


def _normalise_span(text: str) -> str:
    return " ".join(text.replace("“", '"').replace("”", '"').split())


def _normalise_date(text: str) -> str:
    value = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text.lower())
    value = re.sub(r"[^a-z0-9 ]+", " ", value)
    parts = value.split()
    if parts and parts[0].isdigit() and len(parts) > 1 and parts[1] not in parts[0]:
        # "13 december 2026" and "december 13 2026" normalise to the same key.
        parts = [parts[1], parts[0], *parts[2:]]
    return " ".join(parts)


def _normalise_number(value: str) -> str:
    value = value.replace(" ", "")
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", value)


def _normalise_unit(text: str) -> str:
    match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([A-Za-z]+)", text.strip())
    if not match:
        return " ".join(text.lower().split())
    number, unit = match.group(1), match.group(2).lower()
    return f"{_normalise_number(number)} {_UNIT_CANONICAL.get(unit, unit)}"


def _names(text: str) -> set[str]:
    out: set[str] = set()
    for name in meaning._names(text):
        lowered = name.lower()
        if lowered in _TITLES:
            continue
        if len(name) <= 5 and sum(ch.isupper() for ch in name) >= 2 and any(
            ch.islower() for ch in name
        ):
            continue
        out.add(lowered)
    return out


def _protected_spans(text: str) -> list[ProtectedSpan]:
    occupied: list[tuple[int, int]] = []
    spans: list[ProtectedSpan] = []

    def free(match: re.Match[str]) -> bool:
        return all(match.end() <= start or match.start() >= end for start, end in occupied)

    for pattern, kind in (
        (_FENCE_RE, "fence"),
        (_INLINE_CODE_RE, "code"),
        (_MARKDOWN_LINK_RE, "link"),
        (_URL_RE, "url"),
        (_CITATION_RE, "citation"),
        (_QUOTE_RE, "quote"),
    ):
        for match in pattern.finditer(text or ""):
            if free(match):
                occupied.append((match.start(), match.end()))
                spans.append(ProtectedSpan(match.group(0), kind, match.start()))
    spans.sort(key=lambda span: span.start)
    return spans


def _extract_items(text: str, spans: list[ProtectedSpan]) -> list[FactItem]:
    occupied = [(span.start, span.start + len(span.text)) for span in spans if span.start >= 0]
    items: list[FactItem] = []

    def free(match: re.Match[str]) -> bool:
        return all(match.end() <= start or match.start() >= end for start, end in occupied)

    def take(pattern: re.Pattern[str], kind: str, normalise) -> None:
        for match in pattern.finditer(text or ""):
            if free(match):
                occupied.append((match.start(), match.end()))
                items.append(FactItem(kind, normalise(match.group(0))))

    take(_DATE_RE, "date", _normalise_date)
    take(_TIME_RE, "time", lambda v: v.replace(" ", ""))
    take(_PERCENT_RE, "percentage", lambda v: _normalise_number(v))
    take(_CURRENCY_RE, "currency", lambda v: " ".join(v.lower().split()))
    take(_UNIT_RE, "unit", _normalise_unit)
    take(_NUMBER_RE, "number", _normalise_number)
    return items


def _action_stem(word: str) -> str:
    """Comparable action key: irregular canonical form, else first four letters."""
    lowered = (word or "").lower()
    canonical = _ACTION_CANONICAL.get(lowered)
    return canonical if canonical else lowered[:4]


def _verb_like(lowered: list[str], index: int) -> bool:
    """Reject a noun that happens to share a verb spelling ("the order")."""
    if index <= 0:
        return True
    previous = lowered[index - 1]
    if previous in _OBJECT_DETERMINERS or previous in {"my", "your", "his", "her", "its", "our", "their"}:
        return False
    return True


def _relation_subject(words: list[str], lowered: list[str], action_at: int) -> tuple[str, str]:
    """Nearest clear subject before the action, or ("", "").

    Only pronouns and capitalised names are accepted. A lowercase common noun
    ("the committee approved ...") is deliberately skipped: extracting it
    reliably needs a parser we do not have, and a wrong subject would create
    role warnings that are worse than the missing check.
    """
    # Cleft: "It was Ada who gave Bob the book." The relative pronoun would
    # otherwise stop the backward scan before reaching the real subject.
    if action_at >= 2 and lowered[action_at - 1] in {"who", "that", "which"}:
        for k in range(action_at - 2, max(-1, action_at - 6), -1):
            word, low = words[k], lowered[k]
            if low in _SUBJECT_WORDS:
                return low, "pronoun"
            if word[:1].isupper() and low not in _NAME_SKIP and low not in _TITLES:
                return low, "name"
    for i in range(action_at - 1, max(-1, action_at - 6), -1):
        word, low = words[i], lowered[i]
        if low in _RELATION_STOP:
            break
        if low in _SUBJECT_WORDS:
            return low, "pronoun"
        if word[:1].isupper() and low not in _NAME_SKIP and low not in _TITLES:
            return low, "name"
    # "The committee approved ..." is still a clear determiner+noun subject.
    if action_at >= 2 and lowered[action_at - 2] in _OBJECT_DETERMINERS:
        candidate = lowered[action_at - 1]
        if guess(candidate) in {"noun", "content"} and candidate not in _SUBJECT_WORDS:
            return candidate, "determiner-noun"
    return "", ""


def _relation_objects(
    words: list[str], lowered: list[str], action_at: int, limit: int
) -> list[tuple[str, str]]:
    """Clear objects after the action, in order. Stops at a clause boundary."""
    found: list[tuple[str, str]] = []
    for i in range(action_at + 1, min(len(words), action_at + 10)):
        word, low = words[i], lowered[i]
        if low in _RELATION_STOP:
            break
        if low in _OBJECT_WORDS:
            found.append((low, "pronoun"))
            if len(found) >= limit:
                break
            continue
        if word[:1].isupper() and low not in _NAME_SKIP and low not in _TITLES:
            found.append((low, "name"))
            if len(found) >= limit:
                break
            continue
        if low in _OBJECT_DETERMINERS:
            for j in range(i + 1, min(len(words), i + 5)):
                nxt, next_low = words[j], lowered[j]
                if next_low in _OBJECT_DETERMINERS or next_low in _RELATION_STOP:
                    break
                if next_low in _WORD_NUMBERS:
                    continue
                if guess(next_low) in {"noun", "content", "adjective"} and next_low not in _SUBJECT_WORDS:
                    found.append((next_low, "determiner-noun"))
                    break
            if len(found) >= limit:
                break
            continue
        if low in {"in", "on", "at", "by", "for", "with", "from", "to", "of", "about",
                   "into", "over", "under", "between", "during", "after", "before"}:
            break
    return found


def _relations(text: str) -> list[RelationFact]:
    """High-confidence active-voice relations only.

    Passive sentences are skipped on purpose: a passive paraphrase ("The
    budget was approved by Ada") preserves meaning, so it must not look like a
    role swap. The existing soft "could not be matched" warning still covers
    it, but no hard role-swap rejection can be triggered by a passive.
    """
    relations: list[RelationFact] = []
    seen: set[tuple[str, str, str]] = set()
    for sentence_index, sentence in enumerate(sentences.texts(text or "")):
        if validators._PASSIVE_VOICE.search(sentence):
            continue
        words = _WORD_RE.findall(sentence)
        lowered = [word.lower() for word in words]
        for action_at, action in enumerate(lowered):
            if action not in _RELATION_VERBS or not _verb_like(lowered, action_at):
                continue
            subject, subject_kind = _relation_subject(words, lowered, action_at)
            if not subject:
                continue
            limit = 2 if action in _DITRANSITIVE else 1
            objects = _relation_objects(words, lowered, action_at, limit)
            for obj, object_kind in objects:
                if not obj or obj == subject:
                    continue
                # Pronoun -> pronoun is too ambiguous to call a role pattern.
                if subject_kind == "pronoun" and object_kind == "pronoun":
                    continue
                confidence = "high" if subject_kind in {"name", "pronoun", "determiner-noun"} and \
                    object_kind in {"name", "determiner-noun"} else "medium"
                key = (subject, _action_stem(action), obj)
                if key in seen:
                    continue
                seen.add(key)
                relations.append(RelationFact(
                    subject, action, obj, confidence, sentence_index,
                    subject_kind, object_kind,
                ))
    return relations


_CLAUSE_SPLIT = re.compile(
    r"[,;:]\s*|\s+(?:then|and|but|so|because|although|though|while|when|"
    r"after|before)\s+",
    re.IGNORECASE,
)


def _date_action_pairs(text: str) -> list[tuple[str, str]]:
    """Pair each date/time with the action in its clause, across the whole text.

    Clauses (comma/semicolon and common connectors) are used instead of raw
    character distance, because "then she signed" is often closer in raw
    characters than the longer clause that owns the date. Working globally
    (not per sentence) is what lets a safe merge or split keep the pairings.
    Ambiguous pairings are skipped, so they never trigger a hard rejection.
    """
    raw = text or ""
    words = list(_WORD_RE.finditer(raw))
    lowered = [match.group(0).lower() for match in words]
    actions: list[tuple[int, str]] = [
        (match.start(), _action_stem(match.group(0)))
        for index, match in enumerate(words)
        if lowered[index] in _RELATION_VERBS and _verb_like(lowered, index)
    ]
    if not actions:
        return []
    spans: list[tuple[int, int]] = []
    start = 0
    for boundary in _CLAUSE_SPLIT.finditer(raw):
        spans.append((start, boundary.start()))
        start = boundary.end()
    spans.append((start, len(raw)))
    spans = [(left, right) for left, right in spans if raw[left:right].strip()]
    pairs: list[tuple[str, str]] = []
    for pattern, normalise in ((_DATE_RE, _normalise_date), (_TIME_RE, lambda v: v.replace(" ", ""))):
        for match in pattern.finditer(raw):
            pos = match.start()
            clause = next(
                ((left, right) for left, right in spans if left <= pos < right),
                (0, len(raw)),
            )
            local = [item for item in actions if clause[0] <= item[0] < clause[1]]
            pool = local or actions
            ranked = sorted(pool, key=lambda item: abs(item[0] - pos))
            best = ranked[0]
            if len(ranked) > 1 and abs(ranked[1][0] - pos) == abs(best[0] - pos):
                continue
            if abs(best[0] - pos) > 220:
                continue
            pairs.append((best[1], normalise(match.group(0))))
    return pairs


def _entity_sequence(text: str) -> list[str]:
    """Names in first-appearance order, for a soft entity-order warning."""
    sequence: list[str] = []
    for match in re.finditer(r"\b[A-Z][a-zA-Z]+\b", text or ""):
        word = match.group(0)
        if word in validators._NAME_STOP:
            continue
        prefix = (text or "")[:match.start()].rstrip()
        if not meaning._opens_sentence(prefix):
            lowered = word.lower()
            if lowered not in sequence:
                sequence.append(lowered)
    return sequence


def _temporal_sequence(text: str) -> list[str]:
    tokens = meaning._tokens(text)
    return [
        word for word in tokens
        if word in {"before", "after", "first", "then", "finally", "previously",
                    "subsequently", "meanwhile", "once"}
    ]


def build_fact_ledger(text: str) -> FactLedger:
    text = text or ""
    tokens = meaning._tokens(text)
    spans = _protected_spans(text)
    items = _extract_items(text, spans)
    urls = [span.text for span in spans if span.kind in {"url", "link"}]
    urls += [m.group(0) for m in _URL_RE.finditer(text) if m.group(0) not in urls]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return FactLedger(
        numbers=[i.value for i in items if i.kind == "number"],
        percentages=[i.value for i in items if i.kind == "percentage"],
        currencies=[i.value for i in items if i.kind == "currency"],
        units=[i.value for i in items if i.kind == "unit"],
        dates=[i.value for i in items if i.kind == "date"],
        times=[i.value for i in items if i.kind == "time"],
        word_numbers=Counter(_WORD_NUMBERS[w] for w in tokens if w in _WORD_NUMBERS),
        urls=urls,
        protected_spans=spans,
        names=_names(text),
        items=items,
        negations=Counter(w for w in tokens if w in NEGATIONS),
        modals=Counter(w for w in tokens if w in MODALS),
        quantifiers=Counter(w for w in tokens if w in _HARD_QUANTIFIERS),
        hedges=Counter(w for w in tokens if w in HEDGES or w in _CERTAINTY),
        action_facts=[ActionFact(w) for w in tokens if w in ACTION_WORDS],
        temporal_markers=[w for w in tokens if w in _TEMPORAL],
        relations=_relations(text),
        tokens=tokens,
        paragraph_count=max(1, len([p for p in re.split(r"\n\s*\n", text) if p.strip()])),
        list_item_count=sum(
            1 for line in lines if re.match(r"^(?:[-*•]|\d+[.)])\s+", line)
        ),
        entity_sequence=_entity_sequence(text),
        temporal_sequence=_temporal_sequence(text),
        date_action_pairs=_date_action_pairs(text),
    )


# Backward-compatible alias.
Ledger = FactLedger


def build_ledger(text: str) -> FactLedger:
    return build_fact_ledger(text)


def _counter_issues(
    code_missing: str,
    code_changed: str,
    src_values: list[str],
    cand_values: list[str],
    severity: str,
    label: str,
) -> list[FactViolation]:
    issues: list[FactViolation] = []
    src_counts, cand_counts = Counter(src_values), Counter(cand_values)
    for value in sorted(set(src_counts) | set(cand_counts)):
        if src_counts[value] > cand_counts[value]:
            issues.append(FactViolation(
                code_missing, severity, f"{label} went missing: {value}"
            ))
        elif cand_counts[value] > src_counts[value]:
            issues.append(FactViolation(
                code_changed, severity, f"{label} changed or was added: {value}"
            ))
    return issues


def _count_mismatch(
    code_missing: str,
    code_changed: str,
    words: set[str],
    src_tokens: list[str],
    cand_tokens: list[str],
    severity: str,
) -> list[FactViolation]:
    issues: list[FactViolation] = []
    src_set, cand_set = set(src_tokens), set(cand_tokens)
    def equivalent_present(token_set: set[str]) -> bool:
        # Equivalent *other* words only: the word itself being present on the
        # other side must not excuse an added/removed occurrence.
        equivalents = (morphology.family(word) | meaning._equivalence().get(word, set())) - {word}
        return bool(equivalents & token_set)

    for word in sorted(words):
        src_n, cand_n = src_tokens.count(word), cand_tokens.count(word)
        if src_n == cand_n:
            continue
        # Safe synonym/equivalent in either direction is not a violation.
        if src_n > cand_n and equivalent_present(cand_set):
            continue
        if cand_n > src_n and equivalent_present(src_set):
            continue
        if src_n > cand_n:
            issues.append(FactViolation(
                code_missing, severity,
                f"'{word}' appears {src_n}x in the original and {cand_n}x in the rewrite",
            ))
        else:
            issues.append(FactViolation(
                code_changed, severity,
                f"'{word}' was added in the rewrite ({src_n}x -> {cand_n}x)",
            ))
    return issues


def _relation_key(rel: RelationFact) -> tuple[str, str, str]:
    return (rel.subject, _action_stem(rel.action), rel.object)


def _date_action_order_changed(source: FactLedger, candidate: FactLedger) -> bool:
    """True only when every date survives but two actions swap their dates.

    A merge or split keeps the action/date pairings, so it is not flagged. A
    changed verb or a missing date disables this high-confidence check; those
    cases stay on the soft order warning above.
    """
    src = source.date_action_pairs
    cand = candidate.date_action_pairs
    if len(src) < 2 or len(cand) < 2:
        return False
    src_dates = [date for _, date in src]
    cand_dates = [date for _, date in cand]
    if len(set(src_dates)) < 2 or Counter(src_dates) != Counter(cand_dates):
        return False
    src_actions = {action for action, _ in src}
    cand_actions = {action for action, _ in cand}
    if src_actions != cand_actions or len(src_actions) < 2:
        return False
    if len(src) != len(set(src)) or len(cand) != len(set(cand)):
        return False
    return set(src) != set(cand)


def _new_content_words(source: str, candidate: str) -> list[str]:
    src_tokens = set(meaning._tokens(source))
    src_actions = {_action_stem(word) for word in src_tokens if word in _RELATION_VERBS}
    src_tokens |= meaning._equivalence_sets(src_tokens)
    out: list[str] = []
    for word in meaning._content(candidate):
        if word in meaning._FILLER or word in src_tokens:
            continue
        # Pronouns, auxiliaries and other closed-class words are not claims;
        # a coordinated rewrite may legitimately drop a repeated "she".
        if guess(word) not in {"content", "noun", "verb", "adjective", "adverb"}:
            continue
        if word in meaning._equivalence_sets(src_tokens):
            continue
        # Inflected action forms (gave -> given) are the same action.
        if word in _RELATION_VERBS and _action_stem(word) in src_actions:
            continue
        if word.rstrip("'s") in src_tokens or word + "s" in src_tokens \
                or word.rstrip("s") in src_tokens:
            continue
        out.append(word)
    return sorted(set(out))


def _dropped_content_words(source: str, candidate: str) -> list[str]:
    cand_tokens = set(meaning._tokens(candidate))
    cand_actions = {_action_stem(word) for word in cand_tokens if word in _RELATION_VERBS}
    out: list[str] = []
    for word in meaning._content(source):
        if word in meaning._FILLER:
            continue
        if guess(word) not in {"content", "noun", "verb", "adjective", "adverb"}:
            continue
        if meaning._set_match(word, cand_tokens):
            continue
        if word in _RELATION_VERBS and _action_stem(word) in cand_actions:
            continue
        out.append(word)
    return sorted(set(out))


def compare_fact_ledgers(
    source: FactLedger, candidate: FactLedger,
    *, source_text: str = "", candidate_text: str = "",
) -> list[FactViolation]:
    """Compare two ledgers; return typed violations (hard rejects, soft warns)."""
    issues: list[FactViolation] = []

    issues += _counter_issues(
        "missing_number", "changed_number", source.numbers, candidate.numbers, "hard", "number"
    )
    issues += _counter_issues(
        "missing_percentage", "changed_number",
        source.percentages, candidate.percentages, "hard", "percentage",
    )
    issues += _counter_issues(
        "changed_number", "changed_number",
        source.currencies, candidate.currencies, "hard", "currency amount",
    )
    issues += _counter_issues(
        "missing_unit", "missing_unit", source.units, candidate.units, "hard", "measured value"
    )
    issues += _counter_issues(
        "changed_date", "changed_date", source.dates, candidate.dates, "hard", "date"
    )
    issues += _counter_issues(
        "changed_date", "changed_date", source.times, candidate.times, "hard", "time"
    )
    issues += _counter_issues(
        "missing_url", "changed_url", source.urls, candidate.urls, "hard", "URL/email"
    )
    if source.word_numbers != candidate.word_numbers:
        issues.append(FactViolation(
            "changed_number", "soft", "a number written as a word changed"
        ))

    for kind, code in (("quote", "changed_quote"), ("citation", "changed_quote"),
                       ("code", "changed_code"), ("fence", "changed_code")):
        src_texts = [_normalise_span(s.text) for s in source.protected_spans if s.kind == kind]
        cand_texts = [_normalise_span(s.text) for s in candidate.protected_spans if s.kind == kind]
        if src_texts != cand_texts:
            label = "quote/citation" if code == "changed_quote" else "code span"
            issues.append(FactViolation(code, "hard", f"a {label} changed"))

    cand_words = set(candidate.tokens)
    # Names must survive somewhere (case-insensitive token presence), as before.
    # A curly apostrophe splits the source token ("Reuben’s" -> "reuben"),
    # while the cleaned candidate keeps "reuben's"; both mean the name is there.
    cand_raw_words = set(cand_words)
    for name in sorted(source.names - cand_raw_words):
        if f"{name}'s" in cand_raw_words or f"{name}s'" in cand_raw_words:
            continue
        issues.append(FactViolation("missing_name", "hard", f"name went missing: {name}"))

    issues += _count_mismatch(
        "missing_negation", "changed_negation", set(NEGATIONS),
        source.tokens, candidate.tokens, "hard",
    )
    issues += _count_mismatch(
        "missing_quantifier", "changed_quantifier", _HARD_QUANTIFIERS,
        source.tokens, candidate.tokens, "hard",
    )
    for group in _HARD_MODALS:
        issues += _count_mismatch(
            "missing_modal", "changed_modal", group,
            source.tokens, candidate.tokens, "hard",
        )
    for group in _SOFT_MODAL_GROUPS:
        src_n = sum(source.tokens.count(w) for w in group)
        cand_n = sum(candidate.tokens.count(w) for w in group)
        if src_n != cand_n:
            issues.append(FactViolation(
                "changed_modal", "soft",
                f"modal strength changed ({'/'.join(sorted(group))}: {src_n}x -> {cand_n}x)",
            ))
    if source.hedges != candidate.hedges:
        issues.append(FactViolation(
            "hedge_change", "soft", "hedging/certainty markers changed"
        ))

    cand_stems = {fact.stem for fact in candidate.action_facts}
    cand_action_words = {fact.word for fact in candidate.action_facts}
    for fact in source.action_facts:
        if fact.stem not in cand_stems:
            issues.append(FactViolation(
                "missing_action", "hard",
                f"exact action went missing: {fact.word}",
            ))
    added_actions = sorted(cand_action_words - {f.word for f in source.action_facts})
    for word in added_actions:
        issues.append(FactViolation(
            "changed_action", "soft", f"new action verb added: {word}"
        ))

    # Ordering is warned about, never a hard failure, except for the two
    # high-confidence cases below. Legitimate clause reordering, merges and
    # splits change sequences without changing meaning.
    if source.numbers == candidate.numbers and source.dates == candidate.dates \
            and source.times == candidate.times:
        pass
    elif Counter(source.numbers) == Counter(candidate.numbers) and \
            Counter(source.dates) == Counter(candidate.dates) and \
            Counter(source.times) == Counter(candidate.times):
        issues.append(FactViolation(
            "possible_event_order_change", "soft", "the order of numbers/dates changed"
        ))

    # Entity order: soft only. A rewrite may legitimately reorder two names.
    if len(source.entity_sequence) >= 2 and \
            Counter(source.entity_sequence) == Counter(candidate.entity_sequence) and \
            source.entity_sequence != candidate.entity_sequence:
        issues.append(FactViolation(
            "possible_entity_order_change", "soft", "the order of entities changed"
        ))

    # Temporal order (before/after/first/then/finally): soft only, plus the
    # existing broad temporal-marker warning for presence changes.
    if source.temporal_markers != candidate.temporal_markers:
        issues.append(FactViolation(
            "possible_event_order_change", "soft", "temporal markers changed order or presence"
        ))
    if source.temporal_sequence != candidate.temporal_sequence and \
            (source.temporal_sequence or candidate.temporal_sequence):
        if Counter(source.temporal_sequence) == Counter(candidate.temporal_sequence):
            detail = "temporal markers (before/after/first/then/finally) changed order"
        else:
            detail = "temporal markers (before/after/first/then/finally) changed"
        issues.append(FactViolation(
            "possible_temporal_order_change", "soft", detail,
        ))

    # High confidence: the same dates/times are each attached to a different
    # action. A safe merge or split keeps the pairing, so it is not rejected.
    if _date_action_order_changed(source, candidate):
        issues.append(FactViolation(
            "date_event_order_changed", "hard",
            "a date or time was moved to a different action",
        ))

    cand_relations = {_relation_key(r): r for r in candidate.relations}
    relation_issues = 0
    for rel in source.relations:
        if _relation_key(rel) in cand_relations:
            continue
        swapped = (rel.object, _action_stem(rel.action), rel.subject)
        other = cand_relations.get(swapped)
        if other is not None:
            detail = "subject and object appear swapped"
            if rel.subject_kind == "name" and rel.object_kind == "name" \
                    and other.subject_kind == "name" and other.object_kind == "name":
                issues.append(FactViolation(
                    "role_swap", "hard",
                    f"subject and object swapped ({rel.subject} {rel.action} {rel.object})",
                ))
        else:
            detail = "a who-does-what relation could not be matched"
        issues.append(FactViolation(
            "possible_subject_object_change", "soft",
            f"{detail} ({rel.subject} {rel.action} {rel.object})",
        ))
        relation_issues += 1
        if relation_issues >= 2:
            break

    # Clear action/object pairing: same action kept, a different clear object.
    cand_objects: dict[tuple[str, str], set[str]] = {}
    for rel in candidate.relations:
        cand_objects.setdefault((rel.subject, _action_stem(rel.action)), set()).add(rel.object)
    for rel in source.relations:
        if rel.confidence != "high":
            continue
        objects = cand_objects.get((rel.subject, _action_stem(rel.action)))
        if objects and rel.object not in objects and len(objects) == 1:
            issues.append(FactViolation(
                "possible_action_object_change", "soft",
                f"the object of '{rel.action}' changed",
            ))
            break

    for group, words in _PROPOSITION_GROUPS.items():
        src_has = any(word in source.tokens for word in words)
        cand_has = any(word in candidate.tokens for word in words)
        if src_has != cand_has:
            issues.append(FactViolation(
                "possible_proposition_change", "soft",
                f"the {group} relation "
                + ("was dropped" if src_has else "was added")
            ))
            break

    if source.paragraph_count != candidate.paragraph_count or \
            source.list_item_count != candidate.list_item_count:
        issues.append(FactViolation(
            "layout_change", "soft", "paragraph or list structure changed"
        ))

    if source_text and candidate_text:
        added = _new_content_words(source_text, candidate_text)
        if added:
            issues.append(FactViolation(
                "added_claim", "soft",
                "the rewrite introduces words/facts not found in the original: "
                + ", ".join(added[:6]),
            ))
        dropped = _dropped_content_words(source_text, candidate_text)
        if dropped:
            issues.append(FactViolation(
                "content_dropped", "soft",
                "the rewrite drops content from the original: "
                + ", ".join(dropped[:6]),
            ))

    seen: set[tuple[str, str, str]] = set()
    unique: list[FactViolation] = []
    for issue in issues:
        key = (issue.code, issue.severity, issue.detail)
        if key not in seen:
            seen.add(key)
            unique.append(issue)
    return unique


def validate(source: str, candidate: str) -> list[FactViolation]:
    """Typed fact/meaning issues of candidate against source ([] = clean)."""
    if not source or not candidate:
        return [FactViolation("empty", "hard", "source or rewrite is empty")]
    return compare_fact_ledgers(
        build_fact_ledger(source), build_fact_ledger(candidate),
        source_text=source, candidate_text=candidate,
    )


def hard_issues(source: str, candidate: str) -> list[FactViolation]:
    return [issue for issue in validate(source, candidate) if issue.severity == "hard"]


def warnings(source: str, candidate: str) -> list[FactViolation]:
    """Soft, advisory issues only (role/order/content), for the UI/report."""
    return [issue for issue in validate(source, candidate) if issue.severity == "soft"]


# Backward-friendly alias for callers that prefer the clearer name.
soft_issues = warnings
