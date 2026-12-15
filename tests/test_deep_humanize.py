"""Deep humanization: rebuild AI-like sentences, never upgrade ordinary words.

Regression coverage for the synonym-cycling failure mode: the guide and
prompts used to force every sentence to change, and acceptance rejected any
word-for-word sentence. Now natural sentences may stay, copied sentences
with a pattern tell still go to repair, and a fact-valid but synonym-heavy
candidate is treated as over-edited instead of being accepted outright.
"""
from __future__ import annotations

from backend.core import ai, quality

SOURCE = (
    "Remote teams often struggle to stay aligned on small decisions. "
    "Furthermore, a shared document can serve as a single source of truth for "
    "the whole team, ensuring that everyone has access to the latest updates."
)
NATURAL = (
    "Remote teams often find it hard to agree on minor decisions. "
    "A shared document can also give the whole team one reliable place to look."
)
KEPT_CLEAN = (
    "Remote teams often struggle to stay aligned on small decisions. "
    "A shared document can also give the whole team one reliable place to look."
)
KEPT_TELL = (
    "Remote teams often find it hard to agree on minor decisions. "
    "Furthermore, a shared document can serve as a single source of truth for "
    "the whole team, ensuring that everyone has access to the latest updates."
)
OVER_EDITED = (
    "People who work apart regularly struggle to settle tiny choices, and "
    "that slows everything down. Meanwhile, one common document acts as a "
    "dependable reference the entire group trusts."
)


def test_guide_prefers_natural_sentences_and_plain_words() -> None:
    guide = ai.guide()
    flat = " ".join(guide.split())
    assert "already reads like a person" in flat
    assert "milk stays milk" in flat
    assert "rarer synonym" in flat
    assert "Read aloud" in flat
    # The old force-a-rewrite instructions are gone.
    assert "gets restructured" not in flat
    assert "Every passage gets a real rewrite" not in flat


def test_prompts_no_longer_force_every_sentence_to_change() -> None:
    compact = " ".join(ai.COMPACT_RULES.split())
    assert "Every eligible prose sentence must change" in compact
    assert "rarer synonyms" in compact
    assert "Rebuild every sentence" not in ai.COMPACT_RULES
    doc = " ".join(ai._DOC_INSTRUCTIONS.split())
    assert "must be rewritten naturally" in doc
    assert "may stay exact" in doc
    assert "Not one sentence may come back word for word" not in doc


def test_strict_accept_rejects_any_unchanged_eligible_sentence() -> None:
    assert ai.validate_candidate(SOURCE, KEPT_CLEAN)
    # Even with no tell, an unchanged eligible sentence must be rewritten.
    assert ai._strict_accept(SOURCE, KEPT_CLEAN) is None
    assert ai.validate_candidate(SOURCE, KEPT_TELL)
    assert ai._strict_accept(SOURCE, KEPT_TELL) is None


def test_strict_accept_rejects_unchanged_list_sentence() -> None:
    source = (
        "Furthermore, a shared document can serve as a single source of truth "
        "for the whole team. As herbivores, they mainly graze on grass, hay, "
        "leaves, straw, and various grains."
    )
    candidate = (
        "A shared document can also give the whole team one reliable place "
        "to look. As herbivores, they mainly graze on grass, hay, leaves, "
        "straw, and various grains."
    )
    # Real list or not, an eligible prose sentence may not return unchanged;
    # it needs a natural structural change, not a word-for-word copy.
    assert ai._strict_accept(source, candidate) is None


def test_synonym_heavy_candidate_scores_more_over_edited() -> None:
    source = "Cows graze on grass and hay in fields. Their milk is turned into butter and cheese."
    natural = "Cows eat grass and hay in fields. Their milk is made into butter and cheese."
    synonym_heavy = (
        "Creatures ruminate upon pasture vegetation and dried fodder across "
        "meadows. Their nutritious secretion undergoes processing into dairy "
        "spreads and cured products."
    )
    natural_signals = quality.signals(source, natural)
    heavy_signals = quality.signals(source, synonym_heavy)
    assert heavy_signals.over_edit_score > natural_signals.over_edit_score
    assert heavy_signals.over_edit_score > 35.0


def test_final_audit_catches_introduced_copula_dodge() -> None:
    dodged = (
        "Remote teams often find it hard to agree on minor decisions. "
        "A shared document serves as one reliable place for the whole team "
        "to check the latest updates."
    )
    hint = ai._final_audit_hint(SOURCE, dodged)
    assert hint is not None and "final audit" in hint and "serves" in hint
    assert ai._final_audit_hint(SOURCE, NATURAL) is None
    lower_hint = ai._final_audit_hint(SOURCE, "cow is a gentle domestic animal found worldwide.")
    assert lower_hint is not None and "capital letter" in lower_hint


def test_candidate_with_introduced_tell_goes_to_repair() -> None:
    dodged = (
        "Remote teams often find it hard to agree on minor decisions. "
        "A shared document serves as one reliable place for the whole team "
        "to check the latest updates."
    )
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{dodged if len(calls) == 1 else NATURAL}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        SOURCE, chat_fn=chat, fallback=lambda paragraph: paragraph
    )
    assert len(calls) == 2
    assert "final audit" in calls[1]
    assert done == 1 and fb == []
    assert NATURAL in out


def test_final_audit_flags_retained_ai_vocabulary_from_source() -> None:
    source = "Their nutritious milk is processed into butter, cheese, curd and ghee."
    hint = ai._final_audit_hint(source, source)
    assert hint is not None and "AI vocabulary" in hint
    assert "nutritious" in hint and "processed" in hint
    # Precise technical contexts may legitimately need such terms: the vocab
    # flag is exempt there (the unchanged-coverage flag still applies).
    technical_hint = ai._final_audit_hint(source, source, purpose="technical")
    assert technical_hint is None or "AI vocabulary" not in technical_hint


def test_purpose_guidance_is_context_specific() -> None:
    technical = ai.system_prompt(purpose="technical", tone="formal")
    assert "API, version and term names exact" in technical
    email = ai.system_prompt(purpose="email", tone="conversational")
    assert "Get to the point" in email
    blog = ai.system_prompt(purpose="blog", tone="neutral")
    assert "scannable" in blog


def test_over_edited_candidate_is_sent_to_repair_not_accepted() -> None:
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{OVER_EDITED if len(calls) == 1 else NATURAL}</p>"

    def fallback(paragraph: str) -> str:
        return paragraph

    out, done, fb, _reasons = ai.rewrite_document(
        SOURCE, chat_fn=chat, fallback=fallback
    )
    assert len(calls) == 2
    assert "over-edited" in calls[1]
    assert done == 1 and fb == []
    assert NATURAL in out
