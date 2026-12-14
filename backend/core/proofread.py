"""Local proofread workflow (Phase 7).

Compares an original text with a rewrite and reports, without ever changing
anything: fact-ledger hard violations and soft warnings, exact changed
numbers/names/quotes/URLs/negations/quantifiers/modals, grammar and layout
warnings, skill-scan style tells, and the rewritten sentences that look
risky. When a purely mechanical grammar fix (repeated word, a/an agreement,
punctuation spacing, missing final period) is safe, the corrected text is
returned as a *suggestion* only; applying it is always the user's choice.

This is a local grammar/style/meaning check. It never calls a model and is
not a commercial detector score.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.core import fact_ledger
from backend.engine import meaning, proxy, sentences, validators
from backend.engine.lexicon import guess
from backend.engine.skill.scan import scan as scan_style_tells

_PROTECTED_KINDS = {"code", "fence", "url", "link", "quote", "citation"}
_REPEATED = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.IGNORECASE)
_REPEATED_OK = {"had", "that"}
_ARTICLE_BEFORE = re.compile(r"\b(a|an)\s+([A-Za-z][A-Za-z']*)", re.IGNORECASE)
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t]+([,.!?;:])")
_MISSING_SPACE = re.compile(r"([.!?])([A-Z])")
_DOUBLE_SPACE = re.compile(r"(?<=\S) {2,}(?=\S)")
_ABBREVIATIONS = {
    "dr", "mr", "mrs", "ms", "prof", "sr", "jr", "st", "vs", "etc", "fig",
    "no", "al",
}
_AN_PREFIXES = ("hour", "honest", "heir", "honor", "honour")
_A_PREFIXES = (
    "uni", "use", "usu", "eu", "one", "once", "ukulele", "ufo", "ubiquit",
)
_ORDER_CODES = {
    "possible_event_order_change", "possible_entity_order_change",
    "possible_temporal_order_change", "date_event_order_changed",
}
_DETAIL_STOP = {
    "the", "a", "an", "changed", "change", "went", "missing", "appears",
    "in", "original", "rewrite", "was", "added", "x", "of", "to", "and",
    "or", "number", "date", "time", "percentage", "currency", "amount",
    "measured", "value", "url", "email", "name", "quote", "citation",
    "code", "span", "a", "an", "fact", "check", "subject", "object",
    "appear", "swapped", "could", "not", "be", "matched", "who", "does",
    "what", "relation", "introduced", "words", "facts", "found",
    "drops", "content", "from", "order", "changed",
}


def _entry(code: str, detail: str, severity: str, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"code": code, "detail": detail, "severity": severity}
    entry.update(extra)
    return entry


def _issue_entry(issue: fact_ledger.FactViolation) -> dict[str, Any]:
    return {"code": issue.code, "detail": issue.detail, "severity": issue.severity}


def _counter_changes(
    label: str,
    code_missing: str,
    code_changed: str,
    source: Counter,
    candidate: Counter,
    *,
    kind: str = "",
    severity: str = "hard",
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for value in sorted(set(source) | set(candidate), key=str):
        src_n = int(source.get(value, 0))
        cand_n = int(candidate.get(value, 0))
        if src_n == cand_n:
            continue
        if src_n > cand_n:
            code = code_missing
            detail = f"{label} went missing: {value} ({src_n}x in original, {cand_n}x in rewrite)"
        else:
            code = code_changed
            detail = f"{label} changed or was added: {value} ({src_n}x in original, {cand_n}x in rewrite)"
        entries.append(_entry(
            code, detail, severity,
            kind=kind, value=str(value),
            original=str(value) if src_n else "",
            rewritten=str(value) if cand_n else "",
            original_count=src_n, rewritten_count=cand_n,
        ))
    return entries


def _article_for(word: str) -> str:
    """The grammatically expected article for the following word."""
    lowered = re.sub(r"[^a-z]", "", (word or "").lower())
    if not lowered:
        return "a"
    if lowered.startswith(_AN_PREFIXES):
        return "an"
    if lowered.startswith(_A_PREFIXES):
        return "a"
    return "an" if lowered[:1] in "aeiou" else "a"


def _sentence_offsets(text: str) -> list[tuple[int, int, str]]:
    """(start, end, sentence) for every non-empty piece of ``text``."""
    offsets: list[tuple[int, int, str]] = []
    cursor = 0
    for piece in sentences.split(text or ""):
        end = cursor + len(piece)
        stripped = piece.strip()
        if stripped:
            start = cursor + (len(piece) - len(piece.lstrip()))
            offsets.append((start, end, stripped))
        cursor = end
    return offsets


def _sentence_index_at(offsets: list[tuple[int, int, str]], pos: int) -> int | None:
    for index, (start, end, _sentence) in enumerate(offsets, start=1):
        if start <= pos < end:
            return index
    return None


def _inside(pos: int, intervals: list[tuple[int, int]]) -> bool:
    return any(start <= pos < end for start, end in intervals)


def _protected_intervals(text: str) -> list[tuple[int, int]]:
    spans = fact_ledger._protected_spans(text or "")
    return [
        (span.start, span.start + len(span.text))
        for span in spans
        if span.start >= 0 and span.kind in _PROTECTED_KINDS
    ]


def _grammar_warnings(rewritten: str) -> list[dict[str, Any]]:
    text = rewritten or ""
    warnings: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()

    def add(code: str, detail: str, sentence_index: int | None) -> None:
        if counts[code] >= 10:
            return
        counts[code] += 1
        warnings.append(_entry(
            code, detail, "soft", sentence_index=sentence_index,
        ))

    offsets = _sentence_offsets(text)
    intervals = _protected_intervals(text)

    # Balance checks on the whole text.
    if text.count('"') % 2:
        add("unbalanced_quotes", "double quotes are unbalanced", None)
    if text.count("“") != text.count("”"):
        add("unbalanced_quotes", "curly quotes are unbalanced", None)
    # Brackets inside code/URLs/links do not count towards balance.
    bracket_text = text
    for start, end in sorted(intervals, reverse=True):
        bracket_text = bracket_text[:start] + " " * (end - start) + bracket_text[end:]
    for opening, closing, label in (("(", ")", "parentheses"), ("[", "]", "square brackets"), ("{", "}", "braces")):
        if bracket_text.count(opening) != bracket_text.count(closing):
            add("unbalanced_brackets", f"{label} are unbalanced", None)

    for match in _REPEATED.finditer(text):
        word = match.group(1).lower()
        if word in _REPEATED_OK or _inside(match.start(), intervals):
            continue
        add(
            "repeated_word",
            f"repeated word: '{match.group(1)}'",
            _sentence_index_at(offsets, match.start()),
        )

    for match in _ARTICLE_BEFORE.finditer(text):
        if _inside(match.start(), intervals):
            continue
        found = match.group(1).lower()
        expected = _article_for(match.group(2))
        if found == expected or match.group(2).lower() in {"an", "a", "the"}:
            continue
        add(
            "a_an_agreement",
            f"'{match.group(1)} {match.group(2)}' should be '{expected} {match.group(2)}'",
            _sentence_index_at(offsets, match.start()),
        )

    for match in _SPACE_BEFORE_PUNCT.finditer(text):
        if _inside(match.start(), intervals):
            continue
        add(
            "punctuation_spacing",
            f"space before punctuation: '{match.group(0).strip()}'",
            _sentence_index_at(offsets, match.start()),
        )

    for match in _MISSING_SPACE.finditer(text):
        if _inside(match.start(), intervals):
            continue
        punct_at = match.start(1)
        # An initialism ("U.S.A") is not two sentences run together.
        if punct_at >= 1 and text[punct_at - 1].isupper() and (
            punct_at < 2 or text[punct_at - 2] in " \n([\"'“‘"
        ):
            continue
        add(
            "punctuation_spacing",
            f"missing space after punctuation: '{match.group(0)}'",
            _sentence_index_at(offsets, match.start()),
        )

    for match in _DOUBLE_SPACE.finditer(text):
        if _inside(match.start(), intervals):
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        if text[line_start:match.start()].lstrip().startswith("|"):
            continue  # table alignment is layout, not a spacing slip
        add(
            "punctuation_spacing",
            "multiple spaces between words",
            _sentence_index_at(offsets, match.start()),
        )

    for index, (start, _end, sentence) in enumerate(offsets, start=1):
        stripped = sentence.lstrip()
        if not stripped or stripped[:1] in "\"“'([{*#":
            continue
        if re.match(r"^(?:[-*•]|\d+[.)])\s+", stripped):
            continue  # a list item need not start capitalised-and-prose-like
        first = stripped[:1]
        if first.isalpha() and first.islower() and len(sentence.split()) >= 2:
            add(
                "lowercase_sentence_start",
                "sentence starts with a lowercase letter",
                index,
            )
        _ = start

    if offsets and not validators._TERMINAL.search(text.rstrip()):
        _start, _end, last = offsets[-1]
        last_line = ""
        for line in reversed(text.strip().splitlines()):
            if line.strip():
                last_line = line.strip()
                break
        ends_protected = any(
            end == len(text.rstrip())
            for _s, end in intervals
        )
        if (
            len(last.split()) >= 3
            and not last_line.startswith("#")
            and not re.match(r"^(?:[-*•]|\d+[.)])\s+", last_line)
            and not last_line.endswith(":")
            and not ends_protected
        ):
            add(
                "missing_terminal_punctuation",
                "the rewritten text does not end with terminal punctuation",
                len(offsets),
            )

    if not warnings and len(text.split()) >= 3 and not validators.grammar_sanity(text):
        add("grammar_sanity", "the rewritten text fails a basic grammar-sanity check", None)

    warnings.sort(key=lambda item: (
        item.get("sentence_index") is None,
        item.get("sentence_index") or 0,
        str(item.get("code", "")),
    ))
    return warnings


def _layout_warnings(
    source: fact_ledger.FactLedger, candidate: fact_ledger.FactLedger
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if source.paragraph_count != candidate.paragraph_count:
        warnings.append(_entry(
            "paragraph_count_changed",
            f"paragraph count changed: {source.paragraph_count} -> {candidate.paragraph_count}",
            "soft",
        ))
    if source.list_item_count != candidate.list_item_count:
        warnings.append(_entry(
            "list_item_count_changed",
            f"list item count changed: {source.list_item_count} -> {candidate.list_item_count}",
            "soft",
        ))
    return warnings


def _heading_count(text: str) -> int:
    return len(re.findall(r"(?m)^#{1,6}\s+\S", text or ""))


_MONTH_OR_WEEKDAY = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
    "monday", "tuesday", "wednesday", "thursday", "friday",
    "saturday", "sunday",
}
_TITLE_WORDS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "madam"}


def _proofread_names(
    original: str, rewritten: str, source: fact_ledger.FactLedger, candidate: fact_ledger.FactLedger
) -> tuple[set[str], set[str], dict[str, str], dict[str, str]]:
    """Ledger names plus cautious sentence-initial names (\"Ada approved...\").

    The ledger deliberately ignores sentence-initial capitalisation, which is
    right for a hard gate but too shy for a proofread report: an initial name
    swapped for another initial name would otherwise go unlisted. A
    sentence-initial word only counts when it is not a known sentence
    starter, is not a common word in the frequency asset, never appears
    lowercase in either text, and does not look like a derived noun/verb.
    """
    lowercase_words: set[str] = set()
    for text in (original or "", rewritten or ""):
        for match in re.finditer(r"[A-Za-z][A-Za-z']*", text):
            token = match.group(0)
            if token.islower():
                lowercase_words.add(token.lower())
    common_words = set(proxy.frequency())

    def collect(text: str, base: set[str]) -> tuple[set[str], dict[str, str]]:
        names = set(base)
        surface: dict[str, str] = {}
        for match in re.finditer(r"\b[A-Z][a-z]+\b", text or ""):
            surface.setdefault(match.group(0).lower(), match.group(0))
        for name in sorted(meaning._names(text or "")):
            surface.setdefault(name.lower(), name)
        for match in re.finditer(r"\b[A-Z][a-z]+\b", text or ""):
            word = match.group(0)
            lowered = word.lower()
            if word in validators._NAME_STOP or lowered in _TITLE_WORDS | _MONTH_OR_WEEKDAY:
                continue
            prefix = (text or "")[:match.start()].rstrip()
            if not meaning._opens_sentence(prefix):
                names.add(lowered)
                continue
            if lowered in lowercase_words or lowered in common_words:
                continue
            if guess(lowered) in {"noun", "verb", "adjective", "adverb"}:
                continue
            names.add(lowered)
        return names, surface

    src_names, src_surface = collect(original or "", set(source.names))
    cand_names, cand_surface = collect(rewritten or "", set(candidate.names))
    return src_names, cand_names, src_surface, cand_surface


def _span_changes(
    label: str,
    code_missing: str,
    code_changed: str,
    source_spans: list[fact_ledger.ProtectedSpan],
    candidate_spans: list[fact_ledger.ProtectedSpan],
    *,
    kind: str,
) -> list[dict[str, Any]]:
    def counter(spans: list[fact_ledger.ProtectedSpan]) -> Counter[str]:
        return Counter(fact_ledger._normalise_span(span.text) for span in spans)

    def surface(spans: list[fact_ledger.ProtectedSpan]) -> dict[str, str]:
        out: dict[str, str] = {}
        for span in spans:
            out.setdefault(fact_ledger._normalise_span(span.text), span.text.strip())
        return out

    src_counts, cand_counts = counter(source_spans), counter(candidate_spans)
    src_surface, cand_surface = surface(source_spans), surface(candidate_spans)
    entries: list[dict[str, Any]] = []
    for value in sorted(set(src_counts) | set(cand_counts)):
        src_n, cand_n = int(src_counts.get(value, 0)), int(cand_counts.get(value, 0))
        if src_n == cand_n:
            continue
        if src_n > cand_n:
            code = code_missing
            detail = f"{label} went missing: {src_surface.get(value, value)}"
        else:
            code = code_changed
            detail = f"{label} changed or was added: {cand_surface.get(value, value)}"
        entries.append(_entry(
            code, detail, "hard",
            kind=kind, value=value,
            original=src_surface.get(value, "") if src_n else "",
            rewritten=cand_surface.get(value, "") if cand_n else "",
            original_count=src_n, rewritten_count=cand_n,
        ))
    return entries


def _detail_candidates(detail: str) -> list[str]:
    # Quoted tokens ('not', 'must') are exact culprits even when they are
    # also ordinary stop words, so they bypass the stop-word filter below.
    quoted = re.findall(r"'([^']{1,60})'", detail or "")
    candidates: list[str] = []
    paren = re.search(r"\(([^)]+)\)", detail or "")
    if paren:
        candidates.extend(paren.group(1).split())
    if ": " in (detail or ""):
        tail = detail.rsplit(": ", 1)[-1]
        candidates.extend(part.strip() for part in tail.split(","))
    candidates.extend(re.findall(r"[A-Za-z][A-Za-z']*|\d+(?:[.,]\d+)?%?", detail or ""))
    out: list[str] = []
    for candidate in quoted:
        token = candidate.strip().strip("'\".,")
        if token and token not in out:
            out.append(token)
    for candidate in candidates:
        token = candidate.strip().strip("'\".,")
        lowered = token.lower()
        if not token or lowered in _DETAIL_STOP:
            continue
        if token.isalpha() and len(token) < 2:
            continue
        if token not in out:
            out.append(token)
    return out


def _find_sentence(
    text: str,
    offsets: list[tuple[int, int, str]],
    needle: str,
    *,
    substring: bool = False,
) -> int | None:
    if not needle:
        return None
    lowered = text.lower()
    target = needle.lower()
    if substring:
        pos = lowered.find(target)
    else:
        match = re.search(
            r"(?<![A-Za-z0-9])" + re.escape(target) + r"(?![A-Za-z0-9])",
            lowered,
        )
        pos = match.start() if match else -1
    if pos < 0:
        return None
    return _sentence_index_at(offsets, pos)


def _risky_sentences(
    original: str,
    rewritten: str,
    issues: list[fact_ledger.FactViolation],
    grammar_warnings: list[dict[str, Any]],
    style_tells: list[dict[str, Any]],
    changed_quotes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cand_offsets = _sentence_offsets(rewritten)
    src_offsets = _sentence_offsets(original)
    cand_texts = [sentence for _s, _e, sentence in cand_offsets]
    src_texts = [sentence for _s, _e, sentence in src_offsets]
    risky: dict[int, dict[str, Any]] = {}

    def add(
        index: int | None,
        code: str,
        detail: str,
        severity: str,
        *,
        source_index: int | None = None,
    ) -> None:
        if index is None or not cand_texts:
            return
        clamped = max(1, min(index, len(cand_texts)))
        row = risky.setdefault(clamped, {
            "index": clamped,
            "sentence": cand_texts[clamped - 1],
            "source": "",
            "severity": "soft",
            "codes": [],
            "issues": [],
        })
        if source_index is not None and 1 <= source_index <= len(src_texts):
            row["source"] = src_texts[source_index - 1]
        elif len(src_texts) == len(cand_texts):
            row["source"] = src_texts[clamped - 1]
        if severity == "hard":
            row["severity"] = "hard"
        if code and code not in row["codes"]:
            row["codes"].append(code)
        if detail and detail not in row["issues"]:
            row["issues"].append(detail)

    for warning in grammar_warnings:
        add(
            warning.get("sentence_index"),
            str(warning.get("code", "")),
            str(warning.get("detail", "")),
            "soft",
        )

    for tell in style_tells:
        span = tell.get("span") or [0, 0]
        try:
            start = int(span[0])
        except (TypeError, ValueError, IndexError):
            continue
        add(
            _sentence_index_at(cand_offsets, start),
            str(tell.get("id", "style_tell")),
            str(tell.get("hint") or tell.get("snippet") or "style tell"),
            "soft",
        )

    for issue in issues:
        placed = False
        for token in _detail_candidates(issue.detail):
            found = _find_sentence(rewritten, cand_offsets, token)
            if found is not None:
                add(found, issue.code, issue.detail, issue.severity)
                placed = True
                break
            found_src = _find_sentence(original, src_offsets, token)
            if found_src is not None:
                add(found_src, issue.code, issue.detail, issue.severity, source_index=found_src)
                placed = True
                break
        if placed:
            continue
        if issue.code == "changed_quote":
            for change in changed_quotes:
                needle = str(change.get("original") or "")
                found_src = _find_sentence(original, src_offsets, needle, substring=True)
                if found_src is not None:
                    add(found_src, issue.code, issue.detail, issue.severity, source_index=found_src)
                    placed = True
                    break
        if not placed and cand_texts:
            add(1, issue.code, issue.detail, issue.severity)

    return [risky[key] for key in sorted(risky)]


def _fix_repeated(text: str) -> tuple[str, bool]:
    current = text
    for _round in range(4):
        def replace(match: re.Match[str]) -> str:
            if match.group(1).lower() in _REPEATED_OK:
                return match.group(0)
            return match.group(1)

        updated = _REPEATED.sub(replace, current)
        if updated == current:
            break
        current = updated
    return current, current != text


def _fix_articles(text: str) -> tuple[str, bool]:
    def replace(match: re.Match[str]) -> str:
        article, word = match.group(1), match.group(2)
        if word.lower() in {"a", "an", "the"}:
            return match.group(0)
        expected = _article_for(word)
        if article.lower() == expected:
            return match.group(0)
        fixed = expected.capitalize() if article[:1].isupper() else expected
        return f"{fixed} {word}"

    updated = _ARTICLE_BEFORE.sub(replace, text)
    return updated, updated != text


def _fix_punctuation_spacing(text: str) -> tuple[str, bool]:
    updated = _SPACE_BEFORE_PUNCT.sub(r"\1", text)

    def replace_missing(match: re.Match[str]) -> str:
        punct_at = match.start(1)
        # Do not split an initialism such as "U.S.A".
        if punct_at >= 1 and updated[punct_at - 1].isupper() and (
            punct_at < 2 or updated[punct_at - 2] in " \n([\"'“‘"
        ):
            return match.group(0)
        return match.group(1) + " " + match.group(2)

    updated = _MISSING_SPACE.sub(replace_missing, updated)
    updated = _DOUBLE_SPACE.sub(" ", updated)
    return updated, updated != text


def _fix_sentence_capitals(text: str) -> tuple[str, bool]:
    pattern = re.compile(r"(^|[.!?][\"'”’)\]]*\s+|\n\s*)([a-z])")

    def replace(match: re.Match[str]) -> str:
        prefix = text[:match.start()]
        before = re.search(r"([A-Za-z]+)\.$", prefix.rstrip())
        if before and before.group(1).lower() in _ABBREVIATIONS:
            return match.group(0)
        return match.group(1) + match.group(2).upper()

    updated = pattern.sub(replace, text)
    return updated, updated != text


def _safe_corrections(text: str) -> tuple[str, list[str]]:
    """Mechanical fixes only, with protected spans masked out.

    Quotes, code, links, URLs and citations are never edited: they are
    replaced by placeholders while the fixes run, then restored verbatim.
    """
    spans = [
        span for span in fact_ledger._protected_spans(text or "")
        if span.start >= 0
    ]
    masked = text or ""
    placeholders: list[str] = []
    for index, span in enumerate(spans):
        placeholder = f"\ue000{index}\ue001"
        placeholders.append(placeholder)
        spans[index] = fact_ledger.ProtectedSpan(span.text, span.kind, span.start)
    # Replace back-to-front so earlier offsets stay valid.
    for index in range(len(spans) - 1, -1, -1):
        span = spans[index]
        masked = masked[:span.start] + placeholders[index] + masked[span.start + len(span.text):]

    applied: list[str] = []
    masked, changed = _fix_repeated(masked)
    if changed:
        applied.append("repeated_word")
    masked, changed = _fix_articles(masked)
    if changed:
        applied.append("a_an_agreement")
    masked, changed = _fix_punctuation_spacing(masked)
    if changed:
        applied.append("punctuation_spacing")
    masked, changed = _fix_sentence_capitals(masked)
    if changed:
        applied.append("lowercase_sentence_start")

    # Missing terminal punctuation, only where a prose sentence clearly
    # needs it (never on a heading, a list item, or a protected ending).
    stripped = masked.rstrip()
    if stripped and not validators._TERMINAL.search(stripped) and "\ue001" not in stripped[-2:]:
        pieces = sentences.texts(masked)
        last_line = ""
        for line in reversed(stripped.splitlines()):
            if line.strip():
                last_line = line.strip()
                break
        if (
            pieces
            and len(pieces[-1].split()) >= 3
            and not last_line.startswith("#")
            and not re.match(r"^(?:[-*•]|\d+[.)])\s+", last_line)
            and not last_line.endswith(":")
        ):
            suffix = masked[len(stripped):]
            masked = stripped + "." + suffix
            applied.append("missing_terminal_punctuation")

    corrected = masked
    for index in range(len(spans)):
        corrected = corrected.replace(placeholders[index], spans[index].text, 1)
    return corrected, applied


def proofread(
    original: str,
    rewritten: str,
    *,
    purpose: str = "general",
    tone: str = "neutral",
) -> dict[str, Any]:
    """Compare ``rewritten`` with ``original``; never modifies either text."""
    del purpose, tone  # local checks are register-independent by design
    source_text = original or ""
    candidate_text = rewritten or ""

    source = fact_ledger.build_fact_ledger(source_text)
    candidate = fact_ledger.build_fact_ledger(candidate_text)
    issues = fact_ledger.compare_fact_ledgers(
        source, candidate,
        source_text=source_text, candidate_text=candidate_text,
    )
    hard_violations = [_issue_entry(i) for i in issues if i.severity == "hard"]
    warnings = [_issue_entry(i) for i in issues if i.severity == "soft"]

    changed_numbers: list[dict[str, Any]] = []
    changed_numbers += _counter_changes(
        "number", "missing_number", "changed_number",
        Counter(source.numbers), Counter(candidate.numbers), kind="number",
    )
    changed_numbers += _counter_changes(
        "percentage", "missing_percentage", "changed_number",
        Counter(source.percentages), Counter(candidate.percentages), kind="percentage",
    )
    changed_numbers += _counter_changes(
        "currency amount", "changed_number", "changed_number",
        Counter(source.currencies), Counter(candidate.currencies), kind="currency",
    )
    changed_numbers += _counter_changes(
        "measured value", "missing_unit", "missing_unit",
        Counter(source.units), Counter(candidate.units), kind="unit",
    )
    changed_numbers += _counter_changes(
        "date", "changed_date", "changed_date",
        Counter(source.dates), Counter(candidate.dates), kind="date",
    )
    changed_numbers += _counter_changes(
        "time", "changed_date", "changed_date",
        Counter(source.times), Counter(candidate.times), kind="time",
    )
    changed_numbers += _counter_changes(
        "number word", "changed_number", "changed_number",
        source.word_numbers, candidate.word_numbers, kind="word_number", severity="soft",
    )

    src_name_set, cand_name_set, src_names, cand_names = _proofread_names(
        source_text, candidate_text, source, candidate
    )
    changed_names: list[dict[str, Any]] = []
    for name in sorted(src_name_set - cand_name_set):
        surface = src_names.get(name, name)
        changed_names.append(_entry(
            "missing_name", f"name went missing: {surface}", "hard",
            kind="name", value=name, original=surface, rewritten="",
            original_count=1, rewritten_count=0,
        ))
    for name in sorted(cand_name_set - src_name_set):
        surface = cand_names.get(name, name)
        changed_names.append(_entry(
            "added_name", f"name was added: {surface}", "soft",
            kind="name", value=name, original="", rewritten=surface,
            original_count=0, rewritten_count=1,
        ))

    changed_quotes: list[dict[str, Any]] = []
    changed_quotes += _span_changes(
        "quote", "changed_quote", "changed_quote",
        [s for s in source.protected_spans if s.kind == "quote"],
        [s for s in candidate.protected_spans if s.kind == "quote"],
        kind="quote",
    )
    changed_quotes += _span_changes(
        "citation", "changed_quote", "changed_quote",
        [s for s in source.protected_spans if s.kind == "citation"],
        [s for s in candidate.protected_spans if s.kind == "citation"],
        kind="citation",
    )

    changed_urls = _counter_changes(
        "URL/email", "missing_url", "changed_url",
        Counter(source.urls), Counter(candidate.urls), kind="url",
    )

    changed_negations = _counter_changes(
        "negation", "missing_negation", "changed_negation",
        source.negations, candidate.negations, kind="negation",
    )
    changed_quantifiers = _counter_changes(
        "quantifier", "missing_quantifier", "changed_quantifier",
        source.quantifiers, candidate.quantifiers, kind="quantifier",
    )
    changed_modals = _counter_changes(
        "modal", "missing_modal", "changed_modal",
        source.modals, candidate.modals, kind="modal",
    )
    for entry in changed_modals:
        if entry.get("value") in {"can", "could", "may", "might", "will", "would"}:
            entry["severity"] = "soft"

    possible_event_order_changes = [
        _issue_entry(i) for i in issues if i.code in _ORDER_CODES
    ]

    grammar_warnings = _grammar_warnings(candidate_text) if candidate_text.strip() else []
    layout_warnings = _layout_warnings(source, candidate)
    if _heading_count(source_text) != _heading_count(candidate_text):
        layout_warnings.append(_entry(
            "heading_count_changed",
            f"heading count changed: {_heading_count(source_text)} -> {_heading_count(candidate_text)}",
            "soft",
        ))

    try:
        style_tells = scan_style_tells(candidate_text)
    except Exception:
        style_tells = []

    risky_sentences = _risky_sentences(
        source_text, candidate_text, issues, grammar_warnings, style_tells, changed_quotes,
    )

    corrected_text: str | None = None
    correction_available = False
    if grammar_warnings and candidate_text.strip():
        corrected, applied = _safe_corrections(candidate_text)
        if applied and corrected != candidate_text and corrected.strip():
            rewritten_hard = {entry["code"] for entry in hard_violations}
            corrected_hard = {
                issue.code
                for issue in fact_ledger.validate(source_text, corrected)
                if issue.severity == "hard"
            }
            # A suggestion must never introduce a new hard fact problem.
            if corrected_hard <= rewritten_hard:
                corrected_text = corrected
                correction_available = True

    return {
        "meaning_preserved": not hard_violations,
        "hard_violations": hard_violations,
        "warnings": warnings,
        "risky_sentences": risky_sentences,
        "changed_numbers": changed_numbers,
        "changed_names": changed_names,
        "changed_quotes": changed_quotes,
        "changed_urls": changed_urls,
        "changed_negations": changed_negations,
        "changed_quantifiers": changed_quantifiers,
        "changed_modals": changed_modals,
        "possible_event_order_changes": possible_event_order_changes,
        "grammar_warnings": grammar_warnings,
        "layout_warnings": layout_warnings,
        "style_tells": style_tells,
        "corrected_text": corrected_text,
        "correction_available": correction_available,
    }
