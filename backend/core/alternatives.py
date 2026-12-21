"""Ranked sentence alternatives, generated only on explicit request.

The main humanize path never generates more than one rewrite per paragraph.
This module fills the "show me other options" card: it reuses safe local
operations and, only when a key is configured, one Groq call. Every option
passes the same fact ledger as the main path, so an unsafe alternative is
never offered.
"""
from __future__ import annotations

import re
from typing import Any

from backend.core import ai as ai_engine
from backend.core import fact_ledger
from backend.core import groq as groq_client
from backend.core import quality
from backend.engine import dash_clean, humanize as engine
from backend.engine import meaning, operations, rules
from backend.engine.operations.base import Context

_CONNECTOR_THEN_CLAUSE = re.compile(
    r"^(?:also|still|then|thus|hence|however|meanwhile|moreover|furthermore|"
    r"additionally|overall|instead)\s*,\s+(?:although|though|while|because|"
    r"since|when|if|unless|before|after)\b",
    re.IGNORECASE,
)

INTENTS = ("conservative", "natural", "concise")
_DEFAULT_INTENT = "natural"

_INTENT_PROMPT = {
    "conservative": (
        "Change as little as possible: keep the clause order and most of the "
        "wording, and fix only what reads awkwardly."
    ),
    "natural": (
        "Rewrite the sentence so it reads like a careful person wrote it. "
        "Use new wording and structure."
    ),
    "concise": (
        "Tighten the sentence: cut filler and wordiness while keeping every "
        "fact and the same meaning."
    ),
}
_ENGINE_STRENGTH = {"conservative": "light", "natural": "medium", "concise": "heavy"}


def normalize_intent(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if text in INTENTS else _DEFAULT_INTENT


def _looks_sane(text: str) -> bool:
    value = (text or "").strip()
    if not value:
        return False
    first = value[0]
    if first.isalpha() and not first.isupper():
        return False
    if value[-1] not in ".!?…\"')]}":
        return False
    if _CONNECTOR_THEN_CLAUSE.match(value):
        return False
    return True


def _safe(source: str, candidate: str, locked_keywords: list[str] | None) -> bool:
    text = (candidate or "").strip()
    if not text or text == source.strip():
        return False
    if not _looks_sane(text):
        return False
    if ai_engine._words_lower(source) == ai_engine._words_lower(text):
        return False
    if not ai_engine.validate_candidate(source, text):
        return False
    if fact_ledger.hard_issues(source, text):
        return False
    if not meaning.locked_preserved(source, text, locked_keywords or []):
        return False
    return True


def _local_candidates(
    text: str,
    *,
    tone: str,
    purpose: str,
    intent: str,
    locked_keywords: list[str] | None,
) -> list[str]:
    local_tone = ai_engine.local_tone_for(purpose, tone)
    context = Context(
        locked_keywords=[kw for kw in (locked_keywords or []) if kw.strip()],
        tone=local_tone,
        strength=_ENGINE_STRENGTH[intent],
        seed=f"alternatives:{intent}",
    )
    out: list[str] = []
    try:
        out.extend(candidate.text for candidate in operations.candidates(text, context))
    except Exception:
        pass
    # The deterministic transform library covers clause moves, splits and
    # contractions that the operation set does not; each rule is filtered by
    # the intent's strength and the tone before it runs.
    try:
        available = rules.available(strength=context.strength, tone=local_tone)
    except Exception:
        available = []
    for rule in available:
        try:
            out.extend(
                rules.apply(
                    rule, text, tone=local_tone, strength=context.strength,
                    seed=f"alternatives:{intent}:{rule.get('id', '')}", next="",
                )
            )
        except Exception:
            continue
    # One engine rewrite gives the intents a clearly conservative or tight option.
    try:
        rewritten = engine.rewrite_sentence(
            text,
            tone=local_tone,
            strength=_ENGINE_STRENGTH[intent],
        )["text"]
        if rewritten:
            out.append(str(rewritten))
    except Exception:
        pass
    return out


def _groq_candidate(
    text: str,
    *,
    intent: str,
    tone: str,
    strength: str,
    purpose: str,
    locked_keywords: list[str] | None,
) -> str | None:
    """One explicit Groq alternative. Never retried, never generated eagerly."""
    if not groq_client.configured():
        return None
    masked, spans = ai_engine._mask_paragraph(text, locked_keywords)
    system = ai_engine.system_prompt(
        compact=True, purpose=purpose, tone=tone, strength=strength
    )
    user = (
        "Give exactly one alternative for the sentence below. "
        + _INTENT_PROMPT[intent]
        + " Keep every name, number, date, quote and URL exactly. Copy any "
        "placeholder like [PHRASIA_PROTECT_0] exactly once, in the same order. "
        "Wrap the result in <p>...</p> and return nothing else.\n\n<p>"
        + masked
        + "</p>"
    )
    try:
        reply = groq_client.chat(system, user)
    except ai_engine.AiRewriteFailed:
        return None
    parts = ai_engine._parse_tagged(reply, 1)
    if not parts:
        return None
    return ai_engine._restore_paragraph(parts[0], spans)


def generate(
    text: str,
    *,
    tone: str = "casual",
    strength: str = "medium",
    purpose: str = "general",
    locked_keywords: list[str] | None = None,
    intent: object = _DEFAULT_INTENT,
    limit: int = 3,
    use_groq: bool = True,
) -> dict[str, Any]:
    """Return ranked valid alternatives, best first (never unsafe ones)."""
    source = (text or "").strip()
    if not source:
        raise ValueError("Text is empty.")
    if len(source.split()) > 200:
        raise ValueError("Alternatives work on one sentence or a short passage.")
    intent_name = normalize_intent(intent)
    limit = max(1, min(int(limit or 3), 5))
    purpose_name = ai_engine.normalize_purpose(purpose)
    register = ai_engine.normalize_register(tone)
    strength_name = ai_engine.normalize_strength(strength)

    pool: list[tuple[str, str]] = [
        (candidate, "local")
        for candidate in _local_candidates(
            source,
            tone=register,
            purpose=purpose_name,
            intent=intent_name,
            locked_keywords=locked_keywords,
        )
    ]
    if use_groq:
        groq_text = _groq_candidate(
            source,
            intent=intent_name,
            tone=register,
            strength=strength_name,
            purpose=purpose_name,
            locked_keywords=locked_keywords,
        )
        if groq_text:
            pool.append((groq_text, "ai"))

    safe = [
        (cleaned, provider)
        for candidate, provider in pool
        if (cleaned := dash_clean.sanitize_dashes(candidate or ""))
        and _safe(source, cleaned, locked_keywords)
    ]
    ranked = quality.rank(
        source,
        safe,
        strength=strength_name,
        purpose=purpose_name,
        register=register,
        intent=intent_name,
    )
    alternatives: list[dict[str, Any]] = []
    for item in ranked[:limit]:
        alternatives.append({
            "text": item.text,
            "provider": item.provider,
            "intent": intent_name,
            "quality": item.signals.as_dict(),
            "score": item.score,
            "change_ratio": round(quality.change_ratio(source, item.text), 3),
            "length_ratio": round(quality.length_ratio(source, item.text), 3),
        })
    return {
        "intent": intent_name,
        "count": len(alternatives),
        "alternatives": alternatives,
    }
