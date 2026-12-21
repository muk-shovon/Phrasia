"""Deterministic sentence rewriting using our own rules and ranker."""
from __future__ import annotations

import difflib
import logging
import re
from collections import Counter
from hashlib import sha256
from typing import Any

from backend.engine import assemble, blocks, clean, dash_clean, meaning, operations, plan, protect, proxy, ranker, rules, sentences, validators
from backend.engine import ml as ml_model
from backend.engine.operations.base import Context as OperationContext
from backend.engine.skill import apply_skill
from backend.engine.skill import scan as skill_scan
from backend.engine.skill.apply import build_report
from backend import levels as level_table

_WORD = re.compile(r"[A-Za-z0-9']+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_HEDGE = re.compile(r"\b(may|might|can|could|should|must|would|not|no|never)\b", re.IGNORECASE)
_LEXICAL_SAFETY = {"low"}
_LEXICAL_SUB_RULES = {"synonym", "phrase-swap"}
_LOG = logging.getLogger(__name__)
_AGGRESSIVE = {"heavy", "ninja", "aggressive", "enhanced", "ninja"}


def _protected_originals(text: str) -> list[str]:
    _masked, spans = protect.extract(text or "")
    return [
        " ".join(
            span.original.replace("“", '"').replace("”", '"')
            .replace("‘", "'").replace("’", "'").split()
        )
        for span in spans
    ]


def _protected_changed(source: str, candidate: str) -> bool:
    """True when a protected span (code, quote, URL, citation, measure) differs."""
    return _protected_originals(source) != _protected_originals(candidate)


def _locked_lost(source: str, candidate: str, locked: list[str]) -> bool:
    source_low = (source or "").lower()
    candidate_low = (candidate or "").lower()
    return any(
        kw.strip() and kw.strip().lower() in source_low
        and kw.strip().lower() not in candidate_low
        for kw in locked
    )


def _flags(source: str, candidate: str, similarity: float) -> list[str]:
    flags: list[str] = []
    if _NUMBER.findall(source) != _NUMBER.findall(candidate):
        flags.append("number")
    source_hedges = sorted(match.lower() for match in _HEDGE.findall(validators._normalise(source)))
    candidate_hedges = sorted(match.lower() for match in _HEDGE.findall(validators._normalise(candidate)))
    if source_hedges != candidate_hedges:
        flags.append("meaning")
    if similarity > 0.60:
        flags.append("low-change")
    return flags



def _rule_content_min(rule_id: str) -> float:
    if rule_id in {"synonym", "ai-words", "connective", "phrase-swap", "noun-phrase-verb", "contraction", "opener", "skill-contrast-restatement", "not-only", "qualifier-stack"}:
        return 0.55
    if rule_id in {"merge-shared-subject", "merge"}:
        return 0.75
    return 0.9

def _status(safety: str, rule_id: str) -> str:
    if safety in _LEXICAL_SAFETY and rule_id not in {"front-adverb", "move-lead-to-end"}:
        return "lexical"
    return "restructured"


def _introduces_tell(source: str, candidate: str, options: dict[str, Any]) -> bool:
    before = Counter(tell["id"] for tell in skill_scan.scan(source, options))
    after = Counter(tell["id"] for tell in skill_scan.scan(candidate, options))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def _removes_review_only_tell(source: str, candidate: str, options: dict[str, Any]) -> bool:
    """True when a rewrite claims to fix a tier-C pattern that is review-only.

    Tier-C tells (aphorisms, borrowed authority, vague links, ...) are flagged
    for a human, never auto-fixed. A synonym swap may happen to change the
    wording that matched one, which must not silently "fix" the review item.
    """
    before = Counter(tell["id"] for tell in skill_scan.scan(source, options))
    after = Counter(tell["id"] for tell in skill_scan.scan(candidate, options))
    entries = skill_scan.entries()
    for tell_id, count in before.items():
        if after.get(tell_id, 0) >= count:
            continue
        entry = entries.get(tell_id, {})
        if (
            str(entry.get("handler", "")) == "review-only"
            or int(entry.get("meaning_risk", 0) or 0) >= 3
        ):
            return True
    return False


def _validation_source(rule_id: str, source: str) -> str:
    if rule_id != "skill-contrast-restatement":
        return source
    match = re.search(
        r"[,;]\s*((?:it|this|that)(?:'s| is)\s+[^.!?]{2,90}[.!?])$",
        source,
        re.IGNORECASE,
    )
    if not match:
        return source
    value = match.group(1)
    return value[:1].upper() + value[1:]


def _sentence_key(value: str) -> str:
    return " ".join(word.lower() for word in _WORD.findall(value))


def _pieces(text: str) -> list[str]:
    """Sentence contents in block order, without bullet markers or labels."""
    out: list[str] = []
    for block in blocks.parse(text):
        body = block.body if block.label and block.body else block.text
        out.extend(sentences.texts(body))
    return out


def _group_pairs(left: list[str], right: list[str]) -> list[tuple[list[tuple[int, str]], str]]:
    matcher = difflib.SequenceMatcher(
        None, [_sentence_key(item) for item in left], [_sentence_key(item) for item in right],
        autojunk=False,
    )
    groups: list[tuple[list[tuple[int, str]], str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            groups.extend(
                ([(i1 + k + 1, left[i1 + k])], right[j1 + k]) for k in range(i2 - i1)
            )
            continue
        sources = list(enumerate(left[i1:i2], start=i1 + 1))
        outputs = right[j1:j2]
        if not outputs:
            groups.append((sources, ""))
        elif not sources:
            groups.extend(([], output) for output in outputs)
        elif len(sources) == 1:
            # One source split into several sentences: keep them on one record.
            groups.append((sources, " ".join(outputs)))
        elif len(outputs) == 1:
            groups.append((sources, outputs[0]))
        else:
            # A split can create more outputs than sources. Assign each output to
            # the source sharing the most content words instead of zipping by
            # position, which would steal a split tail for the next sentence.
            assigned: dict[int, list[str]] = {}
            for output in outputs:
                out_words = set(_sentence_key(output).split())
                scored = [
                    (len(out_words & set(_sentence_key(source).split())), -offset)
                    for offset, (_index, source) in enumerate(sources)
                ]
                winner = sources[max(range(len(sources)), key=lambda k: scored[k])][0]
                assigned.setdefault(winner, []).append(output)
            for index, source in sources:
                groups.append(([(index, source)], " ".join(assigned.get(index, []))))

    merged: list[tuple[list[tuple[int, str]], str]] = []
    for sources, output in groups:
        if not sources and output and merged:
            previous_sources, previous_output = merged[-1]
            merged[-1] = (previous_sources, f"{previous_output} {output}".strip())
            continue
        merged.append((sources, output))
    return merged


def _level_allows(source_text: str, level_spec: level_table.LevelSpec, variation: int) -> bool:
    """Deterministic sentence selector so higher levels are strict supersets."""
    allowance = level_spec.max_sentences_restructured_pct / 100.0
    if allowance >= 1.0:
        return True
    if allowance <= 0.0:
        return False
    digest = sha256(
        f"{variation}|{' '.join(source_text.split()).lower()}".encode("utf-8")
    ).digest()
    value = int.from_bytes(digest[:8], "big") / float(1 << 64)
    return value < allowance


def _enforce_level_budget(
    source: str,
    candidate: str,
    level_spec: level_table.LevelSpec | None,
    variation: int,
) -> str:
    """Revert sentences the level does not allow, keeping punctuation-only fixes.

    The local engine can rewrite every sentence it sees. The level contract says
    "at most N% restructured", so sentences outside the deterministic budget go
    back to their source wording. A record whose word tokens are unchanged is a
    punctuation/formatting fix (dashes, quotes, spacing) and survives every
    level, including level 1.
    """
    if level_spec is None:
        return candidate
    records = _realign(source, candidate)
    parts: list[str] = []
    for record in records:
        original = str(record.get("source") or "").strip()
        rewritten = str(record.get("text") or "").strip()
        if not original:
            if rewritten:
                parts.append(rewritten)
            continue
        if (
            _level_allows(original, level_spec, variation)
            or _tokens(original) == _tokens(rewritten)
        ):
            parts.append(rewritten or original)
        else:
            parts.append(original)
    return " ".join(part for part in parts if part)


def _tokens(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def _realign(
    source: str,
    final: str,
    dropped_by_rule: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Pair source sentences with the final sentences they became."""
    left = _pieces(source)
    right = _pieces(final)
    dropped = {" ".join(str(item["snippet"]).split()) for item in (dropped_by_rule or [])}
    records: list[dict[str, Any]] = []
    for sources, output in _group_pairs(left, right):
        output = output.strip()
        source_text = " ".join(item.strip() for _index, item in sources if item.strip())
        ids = [index for index, item in sources if item.strip()]
        similarity = ranker.similarity(source_text, output) if source_text and output else 0.0
        status = "unchanged" if not source_text or source_text == output else "restructured"
        allowed_drop = not output and " ".join(source_text.split()) in dropped
        operation = (
            "cut_empty_filler" if allowed_drop else
            "keep" if source_text == output else
            ("split" if len(output.split()) > len(source_text.split()) else "synonym")
        )
        records.append({
            "source_ids": ids or [len(records) + 1],
            "source": source_text,
            "text": output,
            "rules": [],
            "similarity": similarity,
            "status": status,
            "restructured": status == "restructured",
            "flags": _flags(source_text, output, similarity) if source_text else [],
            "allowed_drop": allowed_drop,
            "operation": operation,
            "operation_label": "Nearly unchanged" if source_text == output else "Local rule",
            "validator": "passed",
            "remaining_flags": [tell.get("id", "") for tell in skill_scan.scan(output, {"replace_dashes": True, "straight_quotes": True}, gated=False)][:4],
        })
    return records


def _summarise(records: list[dict[str, Any]]) -> dict[str, int]:
    restructured = sum(1 for record in records if record["status"] == "restructured")
    lexical = sum(1 for record in records if record["status"] == "lexical")
    unchanged = sum(1 for record in records if record["status"] == "unchanged")
    scores = [float(record["similarity"]) for record in records]
    return {
        "sentences_total": len(records),
        "sentences_restructured": restructured,
        "sentences_lexical": lexical,
        "sentences_unchanged": unchanged,
        "unchanged_sentences": unchanged,
        "low_change_sentences": sum(1 for record in records if "low-change" in record["flags"]),
        "average_change_pct": round(100 * sum(1 - score for score in scores) / max(len(scores), 1)),
    }


def _sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Piece boundaries that can be rejoined to reproduce ``text`` exactly."""
    pieces = sentences.split(text)
    spans: list[tuple[int, int, str]] = []
    offset = 0
    for piece in pieces:
        spans.append((offset, offset + len(piece), piece))
        offset += len(piece)
    return spans


def _targeted_sentence_indices(
    text: str,
    tells: list[dict[str, Any]],
) -> tuple[list[tuple[int, int, str]], set[int]]:
    spans = _sentence_spans(text)
    indices: set[int] = set()
    for tell in tells:
        try:
            start = int(tell.get("span", [0])[0])
        except (IndexError, TypeError, ValueError):
            continue
        for index, (begin, end, _piece) in enumerate(spans):
            if begin <= start < end:
                indices.add(index)
                break
    return spans, indices


def _tell_counts(tells: list[dict[str, Any]]) -> Counter[str]:
    return Counter(str(tell.get("id", "")) for tell in tells)


def _targeted_second_pass(
    text: str,
    tells: list[dict[str, Any]],
    options: dict[str, Any],
    *,
    locked: list[str],
    tone: str,
    seed: str,
) -> tuple[str, list[str]]:
    """Retry only sentences with surviving tells; keep a candidate only if it removes one."""
    spans, indices = _targeted_sentence_indices(text, tells)
    targets: dict[int, Counter[str]] = {}
    for tell in tells:
        _tell_spans, tell_indices = _targeted_sentence_indices(text, [tell])
        for index in tell_indices:
            targets.setdefault(index, Counter())[str(tell.get("id", ""))] += 1
    pieces = [piece for _begin, _end, piece in spans]
    changed: list[str] = []
    for index in sorted(indices):
        piece = pieces[index]
        core = piece.rstrip()
        trailing = piece[len(core):]
        wanted = targets.get(index, Counter())
        if not wanted:
            continue
        before = _tell_counts(skill_scan.scan(core, options, gated=False))
        context = OperationContext(
            previous=pieces[index - 1].rstrip() if index > 0 else "",
            following=pieces[index + 1].rstrip() if index + 1 < len(pieces) else "",
            next_core=pieces[index + 1].rstrip() if index + 1 < len(pieces) else "",
            locked_keywords=locked,
            tone=tone,
            seed=f"{seed}:round2:{index + 1}",
        )
        entries = skill_scan.entries()
        review_only = {
            tell_id for tell_id in wanted
            if str(entries.get(tell_id, {}).get("handler", "")) == "review-only"
            or int(entries.get(tell_id, {}).get("meaning_risk", 0) or 0) >= 3
        }
        best: tuple[tuple[int, int], str] | None = None
        for candidate in operations.candidates(core, context):
            if candidate.operation == "cut_empty_filler":
                continue
            if candidate.operation == "dash_appositive" and not options.get("replace_dashes", True):
                continue
            rewritten = candidate.text.strip()
            if not rewritten or rewritten == core.strip():
                continue
            if not options.get("replace_dashes", True) and "—" in rewritten and "—" not in core:
                continue
            ok, _reasons = validators.validate(core, rewritten, content_min=0.55, length_max=1.4)
            if not ok or _locked_lost(core, rewritten, locked) or not meaning.check(core, rewritten)[0]:
                continue
            after = _tell_counts(skill_scan.scan(rewritten, options, gated=False))
            if any(after[tell_id] > before.get(tell_id, 0) for tell_id in after):
                continue
            removed_ids = [
                tell_id for tell_id in wanted
                if after.get(tell_id, 0) < before.get(tell_id, 0)
            ]
            if any(tell_id in review_only for tell_id in removed_ids):
                continue
            removed = len(removed_ids)
            if removed <= 0:
                continue
            score = (removed, -len(rewritten.split()))
            if best is None or score > best[0]:
                best = (score, rewritten)
        if best is not None:
            pieces[index] = best[1] + trailing
            changed.append(str(best[1]))
    return "".join(pieces), changed


def _audit_entry(tell: dict[str, Any]) -> dict[str, Any]:
    start, end = (int(value) for value in tell.get("span", [0, 0])[:2])
    return {
        "id": str(tell.get("id", "")),
        "section": int(tell.get("section", 0)),
        "name": str(tell.get("name", "")),
        "snippet": str(tell.get("snippet", "")),
        "span": [start, end],
    }


def _build_audit(
    source: str,
    first: str,
    final: str,
    first_tells: list[dict[str, Any]],
    remaining: list[dict[str, Any]],
    changed: list[str],
    *,
    dropped_by_rule: list[dict[str, Any]],
    held: bool,
) -> dict[str, Any]:
    first_by_ids = {
        tuple(record["source_ids"]): record["text"]
        for record in _realign(source, first, dropped_by_rule)
    }
    sentences_out: list[dict[str, Any]] = []
    for record in _realign(source, final, dropped_by_rule):
        key = tuple(record["source_ids"])
        sentences_out.append({
            "source_ids": record["source_ids"],
            "source": record["source"],
            "first": first_by_ids.get(key, record["text"]),
            "final": record["text"],
            "surviving_tells": [],
        })

    # Use the tells found in the whole final text. Rescanning an isolated
    # sentence would invent end-anchored tells the paragraph never had.
    final_spans = _sentence_spans(final)
    for tell in remaining:
        try:
            start = int(tell.get("span", [0])[0])
        except (IndexError, TypeError, ValueError):
            continue
        for index, (begin, end, piece) in enumerate(final_spans):
            if not (begin <= start < end):
                continue
            piece_key = _sentence_key(piece)
            if not piece_key:
                break
            candidates = [
                record for record in sentences_out
                if piece_key in _sentence_key(record["final"])
            ] or [
                record for record in sentences_out
                if _sentence_key(record["final"]) in piece_key
            ]
            if candidates:
                candidates[0]["surviving_tells"].append(_audit_entry(tell))
            break

    _spans, targeted = _targeted_sentence_indices(first, first_tells)
    return {
        "first_rewrite": first,
        "final": final,
        "held": held,
        "next_round_targets": [_audit_entry(tell) for tell in first_tells],
        "next_round_sentences": sorted(index + 1 for index in targeted),
        "second_round_changes": changed,
        "sentences": sentences_out,
    }


_STRUCTURAL_OPS = {
    "split_participial", "split_restrictive",
    "clause", "appositive", "participial", "split", "merge", "list",
    "drop_initial_adverbial", "move_initial_adverbial", "dash_appositive", "triad_reshape",
    "repeated_opening", "shallow_ing", "front_phrase",
}


def _apply_structural(
    core: str,
    current: str,
    options: dict[str, Any],
    next_core: str = "",
    context: OperationContext | None = None,
    allowed_ops: tuple[str, ...] | None = None,
) -> tuple[str, str]:
    """Try safe structural operations; roll back on validation or meaning loss."""
    ctx = context or OperationContext(following=next_core, next_core=next_core, tone="casual")
    permitted = set(allowed_ops) if allowed_ops is not None else None
    # Empty-filler cuts use their own guard and per-category content threshold.
    if permitted is None or "cut_empty_filler" in permitted:
        cut = operations.cut_empty_filler.best(current, ctx)
        if cut is not None:
            candidate = cut.text.strip()
            # ``best`` already applied the dedicated deletion guard (per-category
            # content threshold, dropped-token exemption, critical/voice/new-tell
            # checks). Re-running the generic meaning guard here would reject the
            # removal of whitelisted filler such as "very", so trust the cut guard.
            if not candidate:
                return "", "cut_empty_filler"
            return candidate, "cut_empty_filler"
    # The targeted split runs before the generic splitter so a participial or
    # non-restrictive relative tail is never cut at an internal conjunction.
    for op in (
        "split_participial", "split_restrictive", "shallow_ing", "repeated_opening",
        "clause", "front_phrase", "drop_initial_adverbial", "move_initial_adverbial",
        "appositive", "dash_appositive", "participial", "list", "triad_reshape",
        "split", "merge",
    ):
        if permitted is not None and op not in permitted:
            continue
        for cand in operations.apply_operation(op, current, ctx):
            candidate = cand.text.strip()
            if not candidate or candidate == current.strip():
                continue
            validation_source = f"{core} {next_core}".strip() if op == "merge" and next_core else core
            if op == "merge":
                ok, _reasons = validators.validate(
                    validation_source,
                    candidate,
                    content_min=0.75,
                    length_min=0.6,
                    length_max=1.2,
                )
            else:
                ok, _reasons = validators.validate(
                    core,
                    candidate,
                    content_min=0.55,
                    length_max=1.4 if op in {"repeated_opening", "triad_reshape"} else 1.2,
                    allow_also_opener=op == "repeated_opening",
                )
            if not ok:
                continue
            meaning_ok, _mreasons = meaning.check(validation_source, candidate)
            if not meaning_ok:
                continue
            if _introduces_tell(validation_source, candidate, options):
                continue
            if _removes_review_only_tell(validation_source, candidate, options):
                continue
            return candidate, op
    return current, ""

def _rewrite_offline(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    variation: int = 0,
    preserve_formatting: bool = True,
    clean_invisible: bool = True,
    replace_dashes: bool = True,
    straight_quotes: bool = True,
    locked_keywords: list[str] | None = None,
    level_spec: level_table.LevelSpec | None = None,
    use_ml: bool = False,
) -> dict[str, Any]:
    """Rewrite text locally, returning the result and per-sentence records."""
    raw = text or ""
    source_text = clean.clean(raw) if clean_invisible else raw
    if not source_text.strip():
        raise ValueError("Text is empty.")
    seed = sha256(f"{source_text}|{variation}".encode("utf-8")).hexdigest()
    locked: list[str] = [kw.strip() for kw in (locked_keywords or []) if kw and kw.strip()]
    options = {"replace_dashes": replace_dashes, "straight_quotes": straight_quotes}
    found = skill_scan.scan(source_text, options)
    source_blocks = blocks.parse(source_text)
    if level_spec is not None and not level_spec.allow_skill_fixes:
        # Levels 1-2 keep the author's pattern choices: the proofread target is
        # "no restructuring", so the skill pre-pass must not remove tells.
        prepared = source_text
        skill_report: dict[str, Any] = {
            "reason": "level holds pattern fixes",
            "dropped_by_rule": [],
        }
    else:
        prepared, skill_report = apply_skill(
            assemble.assemble(source_blocks), options, found=found
        )
    if _protected_changed(source_text, prepared):
        # A skill edit touched a protected span (code, quote, URL...):
        # discard the prepared edits and work from the untouched source.
        prepared = source_text
    if skill_report["reason"] == "informal register":
        held_text = source_text
        remaining = skill_scan.survivors(held_text, found, options)
        report = build_report(
            source_text, held_text, found, remaining, reason=skill_report["reason"]
        )
        report["cut_decisions"] = []
        records = _realign(source_text, held_text, [])
        audit = _build_audit(
            source_text, held_text, held_text, remaining, remaining, [],
            dropped_by_rule=[], held=True,
        )
        before = proxy.score(source_text, options)
        after = proxy.score(held_text, options)
        return {
            "text": held_text,
            "records": records,
            "report": report,
            "summary": _summarise(records),
            "meta": {
                "mode": "offline",
                "rounds": 0,
                "cache_hits": 0,
                "kept_chunks": 0,
                "density_before": len(found) * 100 / max(len(source_text.split()), 1),
                "density_after": len(remaining) * 100 / max(len(held_text.split()), 1),
                "proxy_before": before,
                "proxy_after": after,
                "surviving_tells": sorted({str(tell.get("id", "")) for tell in remaining}),
                "cut_decisions": [],
                "cut_content_min": dict(operations.cut_empty_filler.CONTENT_MIN),
                "fallback_used": False,
                "errors": [],
                "level": level_spec.level if level_spec else None,
                "level_label": level_spec.label if level_spec else "",
                "level_targets": level_spec.as_dict() if level_spec else None,
            },
            "audit": audit,
        }

    parsed = blocks.parse(prepared)
    available = rules.available(strength=strength, tone=tone)
    if level_spec is not None:
        permitted_rules = set(level_spec.allowed_rules)
        available = [rule for rule in available if rule["id"] in permitted_rules]
    prepared_ids = {tell["id"] for tell in found} | {
        tell["id"] for tell in skill_scan.scan(prepared, options)
    }
    available = [
        rule for rule in available
        if not (
            (rule["id"] == "skill-triad" and "triad-sentence" not in prepared_ids)
            or (rule["id"] == "skill-passive-needed" and "passive-needed" not in prepared_ids)
            or (rule["id"] == "skill-contrast-restatement" and "contrast-restatement" not in prepared_ids)
            or (rule["id"] == "passive-active" and "passive-by" not in prepared_ids)
        )
    ]
    records: list[dict[str, Any]] = []
    block_texts: list[str] = []
    cut_decisions: list[dict[str, Any]] = []

    for position, block in enumerate(parsed):
        working = block.body if block.label else block.text
        if not working.strip():
            block_texts.append(block.text)
            continue
        # The level budget must revert to the *original* sentences. ``prepared``
        # already contains the skill pre-pass, so comparing against it would let
        # every skill edit survive at level 1.
        source_block = (
            source_blocks[position]
            if len(source_blocks) == len(parsed)
            else None
        )
        original_working = (
            (source_block.body if source_block.label else source_block.text)
            if source_block is not None
            else working
        )
        pieces = sentences.split(working)
        original_pieces = (
            sentences.split(original_working)
            if original_working.strip() != working.strip()
            else []
        )
        pieces_align = len(original_pieces) == len(pieces)
        plain = [piece.strip() for piece in pieces if piece.strip()]
        targets = plan.targets(plain) if preserve_formatting else [11] * len(pieces)
        rewritten_pieces: list[str] = []
        skipped: set[int] = set()

        for index, piece in enumerate(pieces):
            core = piece.rstrip()
            trailing = piece[len(core):]
            original_core = (
                original_pieces[index].rstrip() if pieces_align else core
            )
            if index in skipped:
                rewritten_pieces.append(trailing)
                continue
            if not core.strip():
                rewritten_pieces.append(piece)
                continue

            source_ids = [len(records) + 1]
            masked, spans = protect.extract(core)
            next_masked = ""
            next_core = ""
            if index + 1 < len(pieces):
                next_core = pieces[index + 1].rstrip()
                next_masked, _ = protect.extract(next_core)
            op_ctx = OperationContext(
                previous=records[-1]["source"] if records else "",
                following=next_core,
                next_core=next_core,
                locked_keywords=locked,
                tone=tone,
                seed=f"{seed}:{source_ids[0]}",
            )
            joined_preview = f"{core} {next_core}" if next_core else core
            previous_word = records[-1]["text"].split()[:1] if records else []
            previous = previous_word[0].lower() if previous_word else ""
            target = targets[min(index, len(targets) - 1)] if targets else 11
            # When the user turns off dash replacement, dashes are a deliberate
            # style choice: leave prose that contains them untouched.
            freeze_dash = (
                not options.get("replace_dashes", True)
                and ("\u2014" in core or "\u2013" in core)
            )

            candidates: list[tuple[str, str, str, str]] = []
            for rule in ([] if freeze_dash else available):
                for candidate in rules.apply(
                    rule,
                    masked,
                    seed=f"{seed}:{source_ids[0]}:{rule['id']}",
                    tone=tone,
                    next=next_masked,
                ):
                    restored = protect.restore(candidate, spans)
                    if restored is None:
                        continue
                    validation_source = joined_preview if rule["id"] == "merge-shared-subject" else core
                    validation_source = _validation_source(str(rule["id"]), validation_source)
                    dropped: tuple[str, ...] = ()
                    if str(rule["id"]) in _LEXICAL_SUB_RULES:
                        # A curated POS/frame-checked substitution legitimately
                        # replaces a content word; do not count the replaced
                        # word as dropped content.
                        source_words = set(_tokens(validation_source))
                        candidate_words = set(_tokens(restored))
                        dropped = tuple(sorted(source_words - candidate_words))
                    ok, _reasons = validators.validate(
                        validation_source,
                        restored,
                        dropped_by_rule=dropped,
                        length_min=0.6 if rule["id"] == "merge-shared-subject" else validators._LENGTH_MIN,
                        length_max=1.8 if rule["id"] == "skill-passive-needed" else 1.2,
                        content_min=_rule_content_min(str(rule["id"])),
                        allow_also_opener=str(rule["id"]) == "repeated_opening",
                    )
                    if (
                        not ok
                        or _locked_lost(validation_source, restored, locked)
                        or _introduces_tell(validation_source, restored, options)
                        or _removes_review_only_tell(validation_source, restored, options)
                    ):
                        continue
                    status = _status(str(rule["safety"]), str(rule["id"]))
                    candidates.append((restored, str(rule["id"]), status, validation_source))
                    if len(candidates) >= 5:
                        break
                if len(candidates) >= 5:
                    break

            best_text = core
            best_rule = "unchanged"
            best_status = "unchanged"
            base_score_unchanged = ranker.score(
                core, core, target=target, previous=previous, safety="low", restructured=False
            )
            base_best_rule = "unchanged"
            base_best_score = base_score_unchanged
            best_score = base_score_unchanged
            best_similarity = 1.0
            ml_enabled = bool(use_ml and ml_model.available())
            had_ml_change = False
            skill_scored = 0
            if ml_enabled and original_core.strip() != core.strip():
                # The skill pre-pass is a deterministic candidate generator too;
                # let the trained model confirm (or weigh) its edit before the
                # rule-candidate loop below picks among alternatives.
                ml_model.score_delta(original_core, core)
                skill_scored = 1
            for candidate, rule_id, status, validation_source in candidates:
                # Rank against the full sentence, not the shortened validation
                # clause: a contrast fix must get credit for removing the tell.
                score_source = core if rule_id == "skill-contrast-restatement" else validation_source
                base_score = ranker.score(
                    score_source,
                    candidate,
                    target=target,
                    previous=previous,
                    safety=next(
                        (str(item["safety"]) for item in available if item["id"] == rule_id),
                        "low",
                    ),
                    restructured=status == "restructured",
                )
                score = base_score
                if ml_enabled:
                    score += 0.5 * ml_model.score_delta(score_source, candidate)
                if level_spec is not None and status == "restructured":
                    # Higher levels prefer a genuine structural candidate over a
                    # synonym swap; the hard validators still run first.
                    score += level_spec.restructure_bias
                if base_score > base_best_score + 0.0001:
                    base_best_score = base_score
                    base_best_rule = rule_id
                candidate_similarity = ranker.similarity(core, candidate)
                better = score > best_score + 0.0001
                if ml_enabled and not better and abs(score - best_score) <= 0.0001:
                    # On a tie, prefer the candidate that actually changed more,
                    # so stronger rewrites win over near-copies.
                    better = candidate_similarity < best_similarity - 0.0001
                if better:
                    best_score = max(score, best_score)
                    best_similarity = candidate_similarity
                    best_text = candidate
                    best_rule = rule_id
                    best_status = status
                    had_ml_change = ml_enabled
            if ml_enabled:
                ml_model.record_candidates(
                    len(candidates) + skill_scored,
                    1 if (had_ml_change and best_rule != base_best_rule) else 0,
                )

            final_text = best_text
            applied_rules = [] if best_rule == "unchanged" else [best_rule]
            if freeze_dash:
                structural, structural_op = final_text, ""
            else:
                structural, structural_op = _apply_structural(
                    core, final_text, options, next_core=next_core, context=op_ctx,
                    allowed_ops=level_spec.allowed_structural_ops if level_spec else None,
                )
            cut_decisions.extend(op_ctx.cut_decisions)
            if structural != final_text:
                final_text = structural
                applied_rules = (applied_rules or []) + [structural_op or "structural"]
                if structural_op == "merge":
                    best_status = "restructured"
            if best_rule == "merge-shared-subject" and structural_op == "merge":
                # One sentence pair is merged at most once. The structural pass
                # saw the already-merged text, so discard its duplicate.
                final_text = best_text
                structural_op = ""
                applied_rules = [rule for rule in applied_rules if rule != "merge"]

            joined_source = core
            if (
                structural_op == "merge" or best_rule == "merge-shared-subject"
            ) and index + 1 < len(pieces):
                following = pieces[index + 1]
                next_core = following.rstrip()
                joined_source = f"{core} {next_core}"
                source_ids.append(source_ids[0] + 1)
                skipped.add(index + 1)
                trailing = following[len(next_core):]
            cut_applied = structural_op == "cut_empty_filler" and any(
                bool(decision.get("accepted")) for decision in op_ctx.cut_decisions
            )
            whole_cut = cut_applied and not final_text
            merged = structural_op == "merge" or best_rule == "merge-shared-subject"
            validation_rule = "merge-shared-subject" if merged else best_rule
            if not cut_applied and (
                _locked_lost(joined_source, final_text, locked)
                or _protected_changed(joined_source, final_text)
                or not validators.validate(
                _validation_source(validation_rule, joined_source),
                final_text,
                length_min=0.6 if merged else validators._LENGTH_MIN,
                length_max=1.8 if validation_rule == "skill-passive-needed" else 1.2,
                content_min=_rule_content_min(validation_rule),
                )[0]
            ):
                joined_source = core
                source_ids = source_ids[:1]
                skipped.discard(index + 1)
                final_text = core
                applied_rules = []
                best_status = "unchanged"
                structural_op = ""

            similarity = ranker.similarity(joined_source, final_text)
            records.append({
                "source_ids": source_ids,
                "source": joined_source,
                "text": final_text,
                "rules": applied_rules,
                "similarity": similarity,
                "status": best_status,
                "restructured": best_status == "restructured",
                "flags": _flags(joined_source, final_text, similarity),
            })
            rewritten_pieces.append(final_text + trailing if final_text else "")

        new_working = "".join(rewritten_pieces)
        new_working = _enforce_level_budget(
            original_working, new_working, level_spec, variation
        )
        if block.label and block.body:
            block_texts.append(block.text.replace(block.body, new_working, 1))
        else:
            block_texts.append(new_working)

    catalog_by_id = skill_scan.entries()
    for decision in cut_decisions:
        if not decision.get("accepted"):
            continue
        entry = catalog_by_id.get(str(decision.get("rule")), {})
        skill_report["dropped_by_rule"].append({
            "section": int(entry.get("section", 0)),
            "id": str(decision.get("rule")),
            "snippet": str(decision.get("snippet", "")),
        })
    first_text = assemble.assemble(parsed, block_texts)
    if options.get("replace_dashes", True):
        first_text = dash_clean.sanitize_dashes(first_text)
    first_tells = skill_scan.survivors(first_text, found, options)
    if level_spec is not None:
        # The level budget owns the final shape; a second pass would rewrite
        # sentences outside the allowance and break the stated target.
        final_text, second_changes = first_text, []
    else:
        final_text, second_changes = _targeted_second_pass(
            first_text,
            first_tells,
            options,
            locked=locked,
            tone=tone,
            seed=seed,
        )
    if options.get("replace_dashes", True):
        final_text = dash_clean.sanitize_dashes(final_text)
    remaining = skill_scan.survivors(final_text, found, options)
    proxy_before = proxy.score(source_text, options)
    proxy_after = proxy.score(final_text, options)
    report = build_report(
        source_text,
        final_text,
        found,
        remaining,
        dropped_by_rule=skill_report["dropped_by_rule"],
        reason=skill_report["reason"],
    )
    report["cut_decisions"] = cut_decisions
    records = _realign(source_text, final_text, skill_report["dropped_by_rule"])
    audit = _build_audit(
        source_text,
        first_text,
        final_text,
        first_tells,
        remaining,
        second_changes,
        dropped_by_rule=skill_report["dropped_by_rule"],
        held=False,
    )
    return {
        "text": final_text,
        "records": records,
        "report": report,
        "summary": _summarise(records),
        "audit": audit,
        "meta": {
            "mode": "offline",
            "rounds": 2 if first_tells else 1,
            "cache_hits": 0,
            "kept_chunks": 0,
            "density_before": len(found) * 100 / max(len(source_text.split()), 1),
            "density_after": len(remaining) * 100 / max(len(final_text.split()), 1),
            "proxy_before": proxy_before,
            "proxy_after": proxy_after,
            "surviving_tells": sorted({tell.get("id", "") for tell in remaining}),
            "cut_decisions": cut_decisions,
            "cut_content_min": dict(operations.cut_empty_filler.CONTENT_MIN),
            "fallback_used": False,
            "errors": [],
            "level": level_spec.level if level_spec else None,
            "level_label": level_spec.label if level_spec else "",
            "level_targets": level_spec.as_dict() if level_spec else None,
        },
    }




def _noop_alarm(result: dict[str, Any], source: str, level: str) -> None:
    """At Aggressive+, warn instead of silently returning identical/sparse text."""
    if level not in _AGGRESSIVE:
        return
    records = result.get("records", [])
    total = len(records)
    changed = sum(1 for r in records if str(r.get("text", "")).strip() != str(r.get("source", "")).strip())
    identical = result.get("text", "").strip() == source.strip()
    if total and (identical or changed < total / 2):
        reasons: list[str] = []
        if identical:
            reasons.append("output equals input")
        if changed < total / 2:
            reasons.append(f"only {changed} of {total} sentences changed")
        thresholds = operations.cut_empty_filler.CONTENT_MIN
        reasons.extend([
            "meaning_guard", "content_retention", "_introduces_tell", "no safe precondition",
            "per_operation_content_thresholds:" + ",".join(
                f"{name}={value}" for name, value in sorted(thresholds.items())
            ),
        ])
        report = result.get("report", {})
        reasons.extend(["surviving_tells:" + str(sorted({str(t.get('id','')) for t in report.get('review', [])})[:5])])
        unique = list(dict.fromkeys([r for r in reasons if r]))
        _LOG.warning("NO-OP ALARM at Aggressive+: %s", "; ".join(unique))
        result["meta"] = {**result.get("meta", {}),
                          "noop_alarm": True,
                          "few_edits_safe": True,
                          "warning": "Few edits were safe. Reasons: " + "; ".join(unique[:6]),
                          "noop_reasons": unique}
        result["warnings"] = [result["meta"]["warning"]]

def rewrite(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    variation: int = 0,
    preserve_formatting: bool = True,
    clean_invisible: bool = True,
    replace_dashes: bool = True,
    straight_quotes: bool = True,
    intensity: str | None = None,
    locked_keywords: list[str] | None = None,
    on_progress: Any = None,
    level: int | None = None,
    use_ml: bool = False,
    **_ignored: Any,
) -> dict[str, Any]:
    """Rewrite text locally and deterministically (optional trained ML reranker)."""
    level_spec = level_table.get(level) if level is not None else None
    level_name = (intensity or strength or "medium").strip().lower()
    if level_name not in {"light", "basic", "medium", "aggressive", "heavy", "enhanced", "ninja"}:
        level_name = "medium"
    offline_strength = strength if strength in {"light", "medium", "heavy"} else "medium"
    if level_name in {"aggressive", "heavy"}:
        offline_strength = "heavy"
    elif level_name in {"ninja", "enhanced"}:
        offline_strength = "heavy"
    elif level_name == "light" or level_name == "basic":
        offline_strength = "light"
    if level_spec is not None:
        offline_strength = level_spec.engine_strength

    def emit(stage: str, current: int, total: int, message: str) -> None:
        if on_progress is None:
            return
        try:
            on_progress(stage, current, total, message)
        except Exception:
            pass

    emit("rewrite", 0, 1, "Local ML engine" if use_ml else "Local rule engine")
    result = _rewrite_offline(
        text,
        tone=tone,
        strength=offline_strength,
        variation=variation,
        preserve_formatting=preserve_formatting,
        clean_invisible=clean_invisible,
        replace_dashes=replace_dashes,
        straight_quotes=straight_quotes,
        locked_keywords=locked_keywords,
        level_spec=level_spec,
        use_ml=use_ml,
    )
    emit("done", 1, 1, "Done")
    _noop_alarm(result, text or "", level_name)
    return result


def rewrite_sentence(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    replace_dashes: bool = True,
    straight_quotes: bool = True,
    level: int | None = None,
    **_ignored: Any,
) -> dict[str, Any]:
    """Rewrite one sentence with the local rule engine only."""
    source = (text or "").strip()
    if not source:
        raise ValueError("Text is empty.")
    offline_strength = strength if strength in {"light", "medium", "heavy"} else "medium"
    level_spec = level_table.get(level) if level is not None else None
    if level_spec is not None:
        offline_strength = level_spec.engine_strength
    result = _rewrite_offline(
        source,
        tone=tone,
        strength=offline_strength,
        variation=0,
        preserve_formatting=True,
        clean_invisible=True,
        replace_dashes=replace_dashes,
        straight_quotes=straight_quotes,
        level_spec=level_spec,
    )
    return {
        "text": result["text"],
        "report": result["report"],
        "meta": result["meta"],
    }
