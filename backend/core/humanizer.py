"""Public humanize wrapper: Groq when configured, rule engine otherwise."""
from __future__ import annotations

import difflib
from typing import Any, Callable

from backend.config import MAX_WORDS_PER_REQUEST
from backend.core import ai as ai_engine
from backend.core import groq as groq_client
from backend.core import fact_ledger
from backend.core.rewrite_diff import meaning_flags
from backend.engine import humanize as engine
from backend.engine import sentences as engine_sentences
from backend.engine.skill import scan as skill_scan
from backend.engine.skill.apply import build_report

Progress = Callable[[str, int, int, str], None]

def _fact_warnings(source: str, candidate: str) -> list[dict[str, str]]:
    """Soft fact/meaning findings for the UI; never contains a hard reject."""
    if not source or not candidate:
        return []
    try:
        issues = fact_ledger.validate(source, candidate)
    except Exception:
        return []
    return [
        {"code": issue.code, "detail": issue.detail, "severity": issue.severity}
        for issue in issues
        if issue.severity == "soft"
    ]


def _validation_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Additive meaning-safety summary under ``meta`` (no old field changes).

    Re-validates each record so hard codes keep their severity (some codes,
    e.g. ``changed_number``, exist as both hard and soft issues).
    """
    hard_violations: list[dict[str, Any]] = []
    hard_codes: set[str] = set()
    warning_count = 0
    for position, record in enumerate(records, start=1):
        source = str(record.get("source", "") or "").strip()
        text = str(record.get("text", "") or "").strip()
        if not source or not text:
            continue
        try:
            issues = fact_ledger.validate(source, text)
        except Exception:
            continue
        sentence = record.get("index", position)
        for issue in issues:
            if issue.severity == "hard":
                hard_codes.add(issue.code)
                if len(hard_violations) < 20:
                    hard_violations.append({
                        "code": issue.code,
                        "detail": issue.detail,
                        "severity": issue.severity,
                        "sentence": sentence,
                    })
            elif issue.severity == "soft":
                warning_count += 1
    return {
        "meaning_preserved": not hard_codes,
        "hard_violations": hard_violations,
        "hard_issue_codes": sorted(hard_codes),
        "warning_count": warning_count,
        "sentences_reviewed": len(records),
    }


def _ai_records(
    source_text: str,
    ai_text: str,
    engine_result: dict[str, Any],
    *,
    provider: str = "groq",
) -> list[dict[str, Any]]:
    source_parts = [chunk for chunk, is_para in ai_engine.paragraph_parts(source_text) if is_para]
    ai_parts = [chunk for chunk, is_para in ai_engine.paragraph_parts(ai_text) if is_para]
    engine_by_id: dict[int, str] = {}
    for record in engine_result.get("records", []):
        for source_id in record.get("source_ids", []):
            engine_by_id.setdefault(int(source_id), str(record.get("text", "")))
    records: list[dict[str, Any]] = []
    next_id = 1
    if len(source_parts) != len(ai_parts):
        issues = fact_ledger.validate(source_text.strip(), ai_text.strip())
        return [{
            "source_ids": list(range(1, len(engine_sentences.texts(source_text)) + 1)),
            "source": source_text.strip(),
            "text": ai_text.strip(),
            "rules": [provider],
            "similarity": round(difflib.SequenceMatcher(None, source_text.split(), ai_text.split()).ratio(), 3),
            "status": "restructured",
            "restructured": True,
            "flags": meaning_flags(source_text, ai_text),
            "fact_issues": [issue.kind for issue in issues],
            "warnings": [
                {"code": issue.code, "detail": issue.detail, "severity": issue.severity}
                for issue in issues if issue.severity == "soft"
            ],
            "allowed_drop": False,
            "operation": provider,
            "operation_label": provider.capitalize(),
            "validator": "passed",
            "index": 1,
        }]
    for position, (source_para, ai_para) in enumerate(zip(source_parts, ai_parts), start=1):
        source_sents = engine_sentences.texts(source_para)
        ai_sents = engine_sentences.texts(ai_para)
        ids = list(range(next_id, next_id + max(len(source_sents), 1)))
        next_id += max(len(source_sents), 1)
        engine_only = ai_engine.is_engine_only(source_para)
        pairs = (
            list(zip(source_sents, ai_sents))
            if len(source_sents) == len(ai_sents) and source_sents
            else [(source_para.strip(), ai_para.strip())]
        )
        for offset, (src, out) in enumerate(pairs):
            similarity = round(
                difflib.SequenceMatcher(None, src.split(), out.split()).ratio(), 3
            )
            status = "unchanged" if src.strip() == out.strip() else (
                "restructured" if similarity < 0.9 or len(pairs) == 1 and len(source_sents) > 1 else "lexical"
            )
            issues = fact_ledger.validate(src.strip(), out.strip())
            records.append({
                "source_ids": ids if len(pairs) == 1 else [ids[offset]],
                "source": src.strip(),
                "text": out.strip(),
                "rules": [] if engine_only else [provider],
                "similarity": similarity,
                "status": status,
                "restructured": status == "restructured",
                "flags": meaning_flags(src, out),
                "fact_issues": [issue.kind for issue in issues],
                "warnings": [
                    {"code": issue.code, "detail": issue.detail, "severity": issue.severity}
                    for issue in issues if issue.severity == "soft"
                ],
                "allowed_drop": False,
                "operation": "rule" if engine_only else provider,
                "operation_label": "Rule engine" if engine_only else provider.capitalize(),
                "validator": "passed",
                "index": len(records) + 1,
                "_engine_text": engine_by_id.get(ids[0] if len(pairs) == 1 else ids[offset], src.strip()),
                "_paragraph": position,
            })
    return records


def humanize(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    variation: int = 0,
    clean_invisible: bool = True,
    replace_dashes: bool = True,
    straight_quotes: bool = True,
    intensity: str | None = None,
    locked_keywords: list[str] | None = None,
    purpose: str | None = None,
    on_progress: Progress | None = None,
) -> dict[str, Any]:
    """Rewrite text and return engine sentences plus API-shaped alignment."""
    if not text or not text.strip():
        raise ValueError("Text is empty.")
    words = len(text.split())
    if words > MAX_WORDS_PER_REQUEST:
        raise ValueError(
            f"This text is {words} words. The limit is {MAX_WORDS_PER_REQUEST} words per request."
        )

    # Canonical purpose/register/strength; legacy values map safely.
    purpose_name = ai_engine.normalize_purpose(purpose)
    register = ai_engine.normalize_register(tone)
    strength_name = ai_engine.normalize_strength(intensity or strength)
    local_tone = ai_engine.local_tone_for(purpose_name, register)
    local_strength = {"light": "light", "standard": "medium", "deep": "heavy"}[strength_name]

    result = engine.rewrite(
        text,
        tone=local_tone,
        strength=local_strength,
        variation=variation,
        preserve_formatting=True,
        clean_invisible=clean_invisible,
        replace_dashes=replace_dashes,
        straight_quotes=straight_quotes,
        intensity=local_strength,
        locked_keywords=locked_keywords,
        on_progress=on_progress,
    )
    records = result["records"]
    final_text = result["text"]
    summary = result["summary"]
    report = result["report"]
    audit = result.get("audit", {})
    meta = dict(result.get("meta", {"mode": "offline"}))
    meta["purpose"] = purpose_name
    meta["register"] = register
    meta["strength"] = strength_name
    model = groq_client.model_name()
    meta["groq_model"] = model
    groq_attempted = groq_client.configured()
    limit_reason = ""
    if not groq_attempted:
        meta["ai_mode"] = "rule"
        meta["ai_note"] = "No Groq API key is set, so the local rule engine was used."
    else:
        def _fallback(paragraph: str) -> str:
            return engine.rewrite(
                paragraph,
                tone=local_tone,
                strength=local_strength,
                variation=0,
                preserve_formatting=True,
                clean_invisible=clean_invisible,
                replace_dashes=replace_dashes,
                straight_quotes=straight_quotes,
                intensity=local_strength,
                locked_keywords=locked_keywords,
            )["text"]

        def _alt_chat(system: str, user: str) -> str:
            return groq_client.chat(system, user, model=groq_client.alternate_model())

        groq_client.reset_call_models()
        ai_text, ai_done, fb_indexes, fb_reasons = ai_engine.rewrite_document(
            text,
            chat_fn=groq_client.chat,
            fallback=_fallback,
            on_progress=on_progress,
            alt_chat_fn=_alt_chat,
            locked_keywords=locked_keywords,
            purpose=purpose_name,
            tone=register,
            strength=strength_name,
        )
        limit_reason = next(
            (
                reason for reason in fb_reasons
                if "rate limit" in reason or "daily limit" in reason
            ),
            "",
        )
        if ai_done == 0:
            meta["ai_mode"] = "rule"
            reason = limit_reason or (fb_reasons[0] if fb_reasons else "the rewrite failed its checks")
            meta["ai_note"] = (
                f"Groq could not rewrite this text ({reason}), "
                "so the local rule engine was used."
            )
        else:
            final_text = ai_text.strip()
            records = _ai_records(text, ai_text, result, provider="groq")
            options = {
                "replace_dashes": replace_dashes,
                "straight_quotes": straight_quotes,
            }
            found = skill_scan.scan(text, options)
            remaining = skill_scan.survivors(ai_text, found, options)
            report = build_report(
                text,
                ai_text,
                found,
                remaining,
                dropped_by_rule=result["report"].get("dropped_by_rule", []),
            )
            audit_sentences = []
            for record in records:
                tells = skill_scan.scan(record["text"], options, gated=False)
                audit_sentences.append({
                    "source_ids": record["source_ids"],
                    "source": record["source"],
                    "first": record.get("_engine_text", record["source"]),
                    "final": record["text"],
                    "surviving_tells": [
                        {
                            "id": str(tell["id"]),
                            "section": int(tell["section"]),
                            "name": str(tell["name"]),
                            "snippet": str(tell["snippet"]),
                            "span": [int(tell["span"][0]), int(tell["span"][1])],
                        }
                        for tell in tells
                    ],
                })
            audit = {**audit, "final": final_text, "sentences": audit_sentences}
            summary = {
                "sentences_restructured": sum(
                    1 for record in records if record["status"] == "restructured"
                ),
                "sentences_total": len(records),
            }
            meta["ai_mode"] = "groq"
            # Batch, repair and leftover calls may use different models
            # (429 fallback, alternate model). groq_model stays the scalar
            # primary (back-compatible); groq_models lists every model that
            # answered this document, in first-use order.
            models_used = groq_client.last_models() or [groq_client.last_model()]
            model = models_used[0]
            meta["groq_model"] = model
            meta["groq_models"] = models_used
            if len(models_used) > 1:
                model_label = f"{model} (+ fallback: {', '.join(models_used[1:])})"
            else:
                model_label = model
            note = (
                f"Groq ({model_label}) rewrote {ai_done} paragraph(s). "
                "Your text was sent to Groq for AI rewriting."
            )
            if fb_indexes:
                why = limit_reason or (fb_reasons[0] if fb_reasons else "the rewrite failed its checks")
                note += (
                    " The rule engine handled paragraph(s) "
                    + ", ".join(str(index) for index in fb_indexes)
                    + f" because {why}."
                )
            meta["ai_note"] = note

    public_records: list[dict[str, Any]] = []
    for record in records:
        clean = {key: value for key, value in record.items() if not key.startswith("_")}
        # Additive: every record carries soft fact/meaning warnings, including
        # local-engine records that never went through the AI validator.
        if "warnings" not in clean:
            clean["warnings"] = _fact_warnings(clean.get("source", ""), clean.get("text", ""))
        public_records.append(clean)
    alignment: list[dict[str, Any]] = []
    for record in public_records:
        flags = [flag for flag in record.get("flags", []) if flag in {"number", "meaning"}]
        alignment.append({
            "source_indices": record["source_ids"],
            "source_text": record["source"],
            "output_text": record["text"],
            "risk_flags": flags,
            "warnings": record.get("warnings", []),
            "fact_issues": record.get("fact_issues", []),
            "low_change": "low-change" in record.get("flags", []),
            "restructured": record["restructured"],
            "unchanged": record["status"] == "unchanged",
            "similarity": record["similarity"],
            "allowed_drop": bool(record.get("allowed_drop", False)),
        })
    meta["validation"] = _validation_summary(public_records)
    if groq_attempted:
        # Hard final gate: every eligible prose sentence in every attempted
        # paragraph must be genuinely changed. A partial rewrite is a
        # controlled error, never a fake success.
        src_paras = [chunk.strip() for chunk, is_para in ai_engine.paragraph_parts(text) if is_para]
        out_paras = [chunk.strip() for chunk, is_para in ai_engine.paragraph_parts(final_text) if is_para]
        aggregate: dict[str, Any] = {
            "eligible": 0, "changed": 0, "protected_spans": 0,
            "unchanged": [], "fake_changes": [], "hard_violations": [],
            "fluency_breaks": [], "retries": int(getattr(ai_engine, "_LAST_RETRY_COUNT", 0)),
            "passed": True,
        }
        if len(src_paras) != len(out_paras):
            aggregate["passed"] = False
        for src_para, out_para in zip(src_paras, out_paras):
            if ai_engine.is_engine_only(src_para):
                continue
            diag = ai_engine.final_changed_gate(
                src_para, out_para, locked_keywords=tuple(locked_keywords or ())
            )
            aggregate["eligible"] += int(diag["eligible"])  # type: ignore[arg-type]
            aggregate["changed"] += int(diag["changed"])  # type: ignore[arg-type]
            aggregate["protected_spans"] += int(diag["protected_spans"])  # type: ignore[arg-type]
            aggregate["unchanged"].extend(diag["unchanged"])  # type: ignore[arg-type]
            aggregate["fake_changes"].extend(diag["fake_changes"])  # type: ignore[arg-type]
            for code in diag["hard_violations"]:  # type: ignore[union-attr]
                if code not in aggregate["hard_violations"]:
                    aggregate["hard_violations"].append(code)
            for code in diag["fluency_breaks"]:  # type: ignore[union-attr]
                if code not in aggregate["fluency_breaks"]:
                    aggregate["fluency_breaks"].append(code)
            if not diag["passed"]:
                aggregate["passed"] = False
        aggregate["unchanged"] = aggregate["unchanged"][:10]
        aggregate["fake_changes"] = aggregate["fake_changes"][:10]
        meta["changed_coverage"] = aggregate
        if not aggregate["passed"]:
            if limit_reason:
                # The provider stopped answering mid-document (free-plan cap):
                # name that cause instead of blaming the rewrite checks.
                raise ValueError(f"Groq could not finish this text: {limit_reason}")
            raise ValueError(
                "Humanization could not produce a valid changed result; please retry"
            )
    return {
        "text": final_text,
        "sentences": public_records,
        "alignment": alignment,
        "summary": summary,
        "report": report,
        "audit": audit,
        "meta": meta,
    }


def humanize_sentence(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    replace_dashes: bool = True,
    straight_quotes: bool = True,
) -> dict[str, Any]:
    """Re-humanize one flagged sentence with the local engine."""
    if not text or not text.strip():
        raise ValueError("Text is empty.")
    if len(text.split()) > 200:
        raise ValueError("Re-humanize works on one sentence or a short passage.")
    return engine.rewrite_sentence(
        text,
        tone=ai_engine.local_tone_for("general", tone),
        strength=strength,
        replace_dashes=replace_dashes,
        straight_quotes=straight_quotes,
    )
