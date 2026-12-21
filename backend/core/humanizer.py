"""Public humanize wrapper: Groq when configured, rule engine otherwise."""
from __future__ import annotations

import difflib
import os
from typing import Any, Callable

from backend import levels as level_table
from backend.config import MAX_WORDS_PER_REQUEST
from backend.core import ai as ai_engine
from backend.core import chunking
from backend.core import groq as groq_client
from backend.core import fact_ledger
from backend.core.rewrite_diff import meaning_flags
from backend.engine import humanize as engine
from backend.engine import dash_clean
from backend.engine import ml as ml_model
from backend.engine import sentences as engine_sentences
from backend.engine.skill import scan as skill_scan
from backend.engine.skill.apply import build_report

Progress = Callable[[str, int, int, str], None]


def _provider_label(provider: str) -> str:
    return {"groq": "Groq", "ml": "Local ML", "rule": "Rule engine"}.get(
        provider, provider.capitalize()
    )


def _ml_note(model: str, stats: dict[str, Any]) -> str:
    scored = int(stats.get("candidates_scored", 0) or 0)
    changed = int(stats.get("candidates_changed", 0) or 0)
    name = model or "ml-v1"
    return (
        f"In-process Python-trained ML model {name} scored {scored} rule candidate(s) "
        f"and changed {changed} selection decision(s). "
        f"No text left this machine; {name} is a statistical language model and "
        "reranker, not a generative LLM."
    )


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
            "operation_label": _provider_label(provider),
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
                "operation_label": "Rule engine" if engine_only else _provider_label(provider),
                "validator": "passed",
                "index": len(records) + 1,
                "_engine_text": engine_by_id.get(ids[0] if len(pairs) == 1 else ids[offset], src.strip()),
                "_paragraph": position,
            })
    return records


def _merge_chunk_results(
    source_text: str,
    chunks: list[chunking.Chunk],
    results: list[dict[str, Any]],
    ledger: chunking.DocumentLedger,
    *,
    replace_dashes: bool,
    straight_quotes: bool,
) -> dict[str, Any]:
    options = {"replace_dashes": replace_dashes, "straight_quotes": straight_quotes}
    final_text = chunking.join_outputs([str(item.get("text", "")) for item in results])
    records: list[dict[str, Any]] = []
    alignment: list[dict[str, Any]] = []
    audit_sentences: list[dict[str, Any]] = []
    totals = {
        "sentences_total": 0,
        "sentences_restructured": 0,
        "sentences_lexical": 0,
        "sentences_unchanged": 0,
        "unchanged_sentences": 0,
        "low_change_sentences": 0,
    }
    similarity_sum = 0.0
    for result in results:
        for record in result.get("sentences", []):
            item = dict(record)
            item["index"] = len(records) + 1
            records.append(item)
        alignment.extend(result.get("alignment", []))
        audit = result.get("audit") or {}
        audit_sentences.extend(audit.get("sentences", []))
        summary = result.get("summary") or {}
        for key in totals:
            totals[key] += int(summary.get(key, 0) or 0)
        for record in result.get("sentences", []):
            similarity_sum += float(record.get("similarity", 1) or 1)
    totals["average_change_pct"] = round(
        100 * sum(1 - float(record.get("similarity", 1) or 1) for record in records)
        / max(len(records), 1)
    )
    found = skill_scan.scan(source_text, options)
    remaining = skill_scan.survivors(final_text, found, options)
    report = build_report(
        source_text,
        final_text,
        found,
        remaining,
        dropped_by_rule=[
            entry
            for result in results
            for entry in (result.get("report") or {}).get("dropped_by_rule", [])
        ],
    )
    base_meta = dict(results[-1].get("meta") or {}) if results else {}
    modes = {str((result.get("meta") or {}).get("ai_mode", "rule")) for result in results}
    ai_stats: dict[str, Any] = {}
    models: list[str] = []
    for result in results:
        stats = (result.get("meta") or {}).get("ai_stats") or {}
        for key, value in stats.items():
            if key in {"model", "models"}:
                values = value if isinstance(value, list) else ([value] if value else [])
                for model in values:
                    if model and model not in models:
                        models.append(model)
            elif isinstance(value, bool):
                continue
            elif isinstance(value, (int, float)):
                ai_stats[key] = ai_stats.get(key, 0) + value
    if ai_stats:
        ai_stats["models"] = models
        if models and not ai_stats.get("model"):
            ai_stats["model"] = models[0]
        ai_stats.setdefault("attempted", any(
            bool((result.get("meta") or {}).get("ai_stats", {}).get("attempted"))
            for result in results
        ))
        base_meta["ai_stats"] = ai_stats
    notes = [
        str((result.get("meta") or {}).get("ai_note", "")).strip()
        for result in results
        if str((result.get("meta") or {}).get("ai_note", "")).strip()
    ]
    if notes:
        base_meta["ai_note"] = " ".join(dict.fromkeys(notes))
    if "groq" in modes:
        merged_mode = "groq"
    elif "ml" in modes:
        merged_mode = "ml"
    else:
        merged_mode = "rule"
    base_meta["ai_mode"] = merged_mode
    if merged_mode == "ml" and ai_stats:
        base_meta["ai_note"] = _ml_note(
            str(ai_stats.get("model") or (models[0] if models else "")), ai_stats
        )
    coverage_rows = [
        (result.get("meta") or {}).get("changed_coverage")
        for result in results
        if (result.get("meta") or {}).get("changed_coverage")
    ]
    if coverage_rows:
        base_meta["changed_coverage"] = {
            "eligible": sum(int(row.get("eligible", 0) or 0) for row in coverage_rows),
            "changed": sum(int(row.get("changed", 0) or 0) for row in coverage_rows),
            "protected_spans": sum(int(row.get("protected_spans", 0) or 0) for row in coverage_rows),
            "unchanged": [item for row in coverage_rows for item in row.get("unchanged", [])][:10],
            "fake_changes": [item for row in coverage_rows for item in row.get("fake_changes", [])][:10],
            "hard_violations": sorted({
                item for row in coverage_rows for item in row.get("hard_violations", [])
            }),
            "fluency_breaks": sorted({
                item for row in coverage_rows for item in row.get("fluency_breaks", [])
            }),
            "retries": sum(int(row.get("retries", 0) or 0) for row in coverage_rows),
            "passed": all(bool(row.get("passed", True)) for row in coverage_rows),
        }
    base_meta["validation"] = _validation_summary(records)
    base_meta["chunking"] = {
        "enabled": True,
        "chunks": len(chunks),
        "max_words": max(chunk.words for chunk in chunks) if chunks else 0,
        "overlap_paragraphs": sum(1 for chunk in chunks if chunk.context),
        "shared_facts": ledger.as_dict(),
    }
    base_meta["level"] = (results[-1].get("meta") or {}).get("level") if results else None
    base_meta["level_label"] = (results[-1].get("meta") or {}).get("level_label") if results else ""
    base_meta["level_targets"] = (results[-1].get("meta") or {}).get("level_targets") if results else None
    audit = dict((results[-1].get("audit") or {})) if results else {}
    if audit_sentences:
        audit["sentences"] = audit_sentences
        audit["final"] = final_text
    return {
        "text": final_text,
        "sentences": records,
        "alignment": alignment,
        "summary": totals,
        "report": report,
        "audit": audit,
        "meta": base_meta,
    }


def _humanize_chunked(
    text: str,
    *,
    chunk_words: int,
    overlap_paragraphs: int,
    on_progress: Progress | None,
    on_partial: Callable[[str], None] | None,
    **kwargs: Any,
) -> dict[str, Any]:
    chunks = chunking.split_document(
        text, max_words=chunk_words, overlap_paragraphs=overlap_paragraphs
    )
    if len(chunks) <= 1:
        return humanize(text, _no_chunk=True, **kwargs)
    ledger = chunking.DocumentLedger()
    base_locked = list(kwargs.pop("locked_keywords", None) or [])
    results: list[dict[str, Any]] = []
    partials: list[str] = []
    for position, chunk in enumerate(chunks, start=1):
        ledger.observe(chunk.text)
        if on_progress is not None:
            on_progress(
                "chunk",
                position - 1,
                len(chunks),
                f"Rewriting chunk {position} of {len(chunks)} ({chunk.words} words)",
            )
        result = humanize(
            chunk.text,
            _no_chunk=True,
            locked_keywords=list(dict.fromkeys(base_locked + ledger.locked_keywords())),
            **kwargs,
        )
        results.append(result)
        partials.append(str(result.get("text", "")))
        if on_partial is not None:
            on_partial(chunking.join_outputs(partials))
    if on_progress is not None:
        on_progress("chunk", len(chunks), len(chunks), "All chunks rewritten")
    return _merge_chunk_results(
        text,
        chunks,
        results,
        ledger,
        replace_dashes=bool(kwargs.get("replace_dashes", True)),
        straight_quotes=bool(kwargs.get("straight_quotes", True)),
    )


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
    n_candidates: int = 1,
    rerank_weights: dict | None = None,
    max_provider_calls: int | None = None,
    level: int | None = None,
    allow_unshipped_level: bool = False,
    on_partial: Callable[[str], None] | None = None,
    chunk_words: int | None = None,
    chunk_overlap_paragraphs: int = 1,
    engine_mode: str = "auto",
    _no_chunk: bool = False,
) -> dict[str, Any]:
    """Rewrite text and return engine sentences plus API-shaped alignment."""
    if not text or not text.strip():
        raise ValueError("Text is empty.")
    words = len(text.split())
    if words > MAX_WORDS_PER_REQUEST:
        raise ValueError(
            f"This text is {words} words. The limit is {MAX_WORDS_PER_REQUEST} words per request."
        )

    level_spec = level_table.get(level) if level is not None else None
    if level_spec is not None and not level_spec.shipped and not allow_unshipped_level:
        raise ValueError(
            f"Level {level_spec.level} ({level_spec.label}) is not shipped yet. "
            "It is still being measured for meaning safety."
        )

    # Long documents are chunked with a shared fact ledger. The local engine
    # has no context window, but the same path keeps terminology consistent and
    # gives the job queue paragraph-level partial results.
    effective_chunk_words = (
        int(chunk_words)
        if chunk_words is not None
        else max(50, int(os.environ.get("PHRASIA_CHUNK_WORDS", "1200")))
    )
    if not _no_chunk and words > effective_chunk_words:
        return _humanize_chunked(
            text,
            chunk_words=effective_chunk_words,
            overlap_paragraphs=max(0, int(chunk_overlap_paragraphs)),
            on_progress=on_progress,
            on_partial=on_partial,
            tone=tone,
            strength=strength,
            variation=variation,
            clean_invisible=clean_invisible,
            replace_dashes=replace_dashes,
            straight_quotes=straight_quotes,
            intensity=intensity,
            locked_keywords=locked_keywords,
            purpose=purpose,
            n_candidates=n_candidates,
            rerank_weights=rerank_weights,
            max_provider_calls=max_provider_calls,
            level=level,
            allow_unshipped_level=allow_unshipped_level,
        )

    # Canonical purpose/register/strength; legacy values map safely.
    purpose_name = ai_engine.normalize_purpose(purpose)
    register = ai_engine.normalize_register(tone)
    strength_name = (
        level_spec.ai_strength
        if level_spec is not None
        else ai_engine.normalize_strength(intensity or strength)
    )
    local_tone = ai_engine.local_tone_for(purpose_name, register)
    local_strength = {"light": "light", "standard": "medium", "deep": "heavy"}[strength_name]
    level_arg = level_spec.level if level_spec is not None else None

    # Engine selector. ``offline`` is the legacy name for the in-process ML
    # engine; it normalizes to ``ml`` and is never sent to an external server.
    mode = str(engine_mode or "auto").strip().lower()
    if mode == "offline":
        mode = "ml"
    if mode not in {"auto", "api", "ml", "rule"}:
        mode = "auto"
    groq_ready = groq_client.configured()
    ml_ready = ml_model.available()
    if mode == "rule":
        provider = "rule"
    elif mode == "api":
        provider = "groq" if groq_ready else "rule"
    elif mode == "ml":
        provider = "ml" if ml_ready else "rule"
    else:
        provider = "groq" if groq_ready else ("ml" if ml_ready else "rule")
    ml_selected = provider == "ml"
    if ml_selected:
        ml_model.reset_usage()

    # Local N-best (eval/ablation only): independent deterministic variations,
    # then the same hard-filter + weighted rerank used on the Groq path. The
    # default is one round, so the product path is unchanged.
    local_rounds = (
        max(1, int(n_candidates))
        if n_candidates and int(n_candidates) > 1 and provider != "groq"
        else 1
    )
    local_nbest: dict[str, Any] | None = None
    local_results = [
        engine.rewrite(
            text,
            tone=local_tone,
            strength=local_strength,
            variation=variation + round_index,
            preserve_formatting=True,
            clean_invisible=clean_invisible,
            replace_dashes=replace_dashes,
            straight_quotes=straight_quotes,
            intensity=local_strength,
            locked_keywords=locked_keywords,
            on_progress=on_progress if round_index == 0 else None,
            level=level_arg,
            use_ml=ml_selected,
        )
        for round_index in range(local_rounds)
    ]
    result = local_results[0]
    if local_rounds > 1:
        from backend.core import rerank as rerank_module

        outcome = rerank_module.rerank(
            text,
            [item["text"] for item in local_results],
            weights=rerank_module.RerankWeights.from_dict(rerank_weights or {}),
            purpose=purpose_name,
            register=register,
            strength=strength_name,
        )
        if outcome.best is not None:
            result = next(
                item for item in local_results if item["text"] == outcome.best.text
            )
        local_nbest = {
            "candidates": local_rounds,
            "scores": [round(item.score, 3) for item in outcome.kept],
            "chosen": local_results.index(result),
            "hard_dropped": len(outcome.dropped),
            "weights": rerank_module.RerankWeights.from_dict(
                rerank_weights or {}
            ).as_dict(),
        }
    records = result["records"]
    final_text = result["text"]
    summary = result["summary"]
    report = result["report"]
    audit = result.get("audit", {})
    meta = dict(result.get("meta", {"mode": "offline"}))
    meta["purpose"] = purpose_name
    meta["register"] = register
    meta["strength"] = strength_name
    if level_spec is not None:
        meta["level"] = level_spec.level
        meta["level_label"] = level_spec.label
        meta["level_targets"] = level_spec.as_dict()
    if local_nbest is not None:
        meta["local_nbest"] = local_nbest
    meta["engine_mode"] = mode
    model = groq_client.model_name()
    meta["groq_model"] = model
    ai_attempted = provider != "rule"
    limit_reason = ""
    if not ai_attempted:
        meta["ai_mode"] = "rule"
        if mode == "ml":
            meta["ai_note"] = (
                "The local ML model is not trained or installed, so the local rule engine "
                "was used. Run python -m backend.engine.train after fetching the books."
            )
        elif mode == "rule":
            meta["ai_note"] = "Rule engine selected, so the local deterministic engine was used."
        elif mode == "api":
            meta["ai_note"] = "No Groq API key is set, so the local rule engine was used."
        else:
            meta["ai_note"] = (
                "No Groq API key is set and the local ML model is not trained, "
                "so the local rule engine was used."
            )
    elif provider == "ml":
        ml_info = ml_model.info()
        ml_name = str(ml_info.get("model") or "ml-v1")
        ml_model.mark_document()
        usage = ml_model.usage()
        ml_stats = {
            "candidates_scored": int(usage.get("candidates_scored", 0)),
            "candidates_changed": int(usage.get("candidates_changed", 0)),
            "documents": max(1, int(usage.get("documents", 1))),
            "model": ml_name,
            "models": [ml_name],
            "attempted": True,
        }
        meta["ai_stats"] = ml_stats
        meta["ai_mode"] = "ml"
        meta["engine_model"] = ml_name
        meta["ai_note"] = _ml_note(ml_name, ml_stats)
        if mode == "auto" and not groq_ready:
            meta["ai_note"] += " No Groq API key is set, so the local ML engine was used."
    else:
        # Groq API path: the only route that sends text off this machine.
        client = groq_client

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
                level=level_arg,
            )["text"]

        def _alt_chat(system: str, user: str) -> str:
            return client.chat(system, user, model=client.alternate_model())

        client.reset_call_models()
        client.reset_usage()
        ai_text, ai_done, fb_indexes, fb_reasons = ai_engine.rewrite_document(
            text,
            chat_fn=client.chat,
            fallback=_fallback,
            on_progress=on_progress,
            alt_chat_fn=_alt_chat,
            locked_keywords=locked_keywords,
            purpose=purpose_name,
            tone=register,
            strength=strength_name,
            n_candidates=n_candidates,
            rerank_weights=rerank_weights,
            max_provider_calls=max_provider_calls,
            level=level_arg,
        )
        ai_stats = ai_engine.last_stats()
        ai_stats.update(client.usage())
        # Prose dashes from the model are never shown in a humanized result.
        # Protected spans (quotes, code, URLs) stay byte-exact; when the user
        # deliberately turns replacement off, their dashes are respected.
        if replace_dashes and ai_done > 0:
            ai_text = dash_clean.sanitize_dashes(ai_text)
        ai_stats["dash_clean"] = bool(replace_dashes)
        ai_stats["attempted"] = True
        meta["ai_stats"] = ai_stats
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
            models_used = client.last_models() or [client.last_model()]
            model = models_used[0]
            meta["engine_model"] = model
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
    if provider == "groq":
        # Hard final gate for the Groq API path: every eligible prose sentence
        # in every attempted paragraph must be genuinely changed. A partial
        # rewrite is a controlled error, never a fake success. The in-process
        # ML reranker and the deterministic rule engine keep safe unchanged
        # sentences instead of failing when no safe edit exists.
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
    level: int | None = None,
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
        level=level,
    )
