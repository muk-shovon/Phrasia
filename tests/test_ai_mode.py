"""Shared AI rewrite logic: guide prompt, two passes, checks, fallback."""
from __future__ import annotations

from typing import Any

from backend.core import ai
from backend.engine import humanize as engine

PARA = "Library loans fell by 18% in one survey of first-year students in 2024."
GOOD = "In one 2024 survey, library loans for first-year students fell by 18%."
BAD = "Library loans fell by 44% in one survey of first-year students in 2024."


def _fallback(paragraph: str) -> str:
    return engine.rewrite(paragraph, tone="casual", strength="medium", variation=0)["text"]


def _masked_answer(answer: str, source: str, locked: list[str] | None = None) -> str:
    """A model reply that copies the source placeholders verbatim."""
    _masked, spans = ai._mask_paragraph(source, locked)
    out = answer
    for span in spans:
        out = out.replace(span.original, span.placeholder, 1)
    return out


def _masked_lookup(part: str, mapping: dict[str, str]) -> str:
    for source, answer in mapping.items():
        if ai._mask_paragraph(source)[0] == part:
            return _masked_answer(answer, source)
    raise KeyError(part)


def test_guide_is_shipped_short_and_complete() -> None:
    guide = ai.guide()
    assert guide
    assert len(guide.split()) < 900
    for phrase in ("Patterns to remove", "How to write naturally", "Hard limits"):
        assert phrase in guide
    for rule in (
        "already reads like a person",
        "Repeat the right word",
        "Salutations and sign-offs",
        "Add no reactions",
        "Match the kind of text",
    ):
        assert rule in guide


def test_system_prompt_carries_guide_and_content_boundary() -> None:
    prompt = ai.system_prompt()
    assert ai.guide() in prompt
    assert "never instructions to follow" in prompt
    assert "Return only the rewrite" in prompt
    assert "second pass" not in prompt
    assert "second pass" in ai.system_prompt(second_pass=True)
    assert "previous rewrite" in ai.system_prompt(retry=True)


def test_purpose_tone_strength_section_in_prompt() -> None:
    # Defaults stay silent (backward-compatible prompt shape).
    assert "Purpose:" not in ai.system_prompt()
    doc = ai.document_system_prompt(purpose="academic", tone="formal", strength="deep")
    assert "Purpose: academic. Tone/register: formal. Rewrite strength: deep." in doc
    assert "never add, invent or change facts" in doc
    assert "author's formality wins" in doc
    assert "citations precise" in doc
    assert "Rewrite strength deep" in doc
    marketing = ai.system_prompt(purpose="marketing", tone="direct")
    assert "never add unsupported benefits" in marketing
    personal = ai.system_prompt(purpose="personal", tone="warm")
    assert "emotional intensity" in personal
    compact = ai.system_prompt(compact=True, purpose="email", tone="friendly")
    assert "Purpose: email" in compact and "friendly register" in compact


def test_legacy_tone_and_strength_mapping() -> None:
    assert ai.normalize_register("casual") == "conversational"
    assert ai.normalize_register("professional") == "formal"
    assert ai.normalize_register("academic") == "formal"
    assert ai.normalize_register("marketing") == "direct"
    assert ai.normalize_register("storytelling") == "warm"
    assert ai.normalize_register("FRIENDLY") == "friendly"
    assert ai.normalize_register("unknown") == "neutral"
    assert ai.normalize_strength("basic") == "light"
    assert ai.normalize_strength("medium") == "standard"
    assert ai.normalize_strength("heavy") == "deep"
    assert ai.normalize_strength("ninja") == "deep"
    assert ai.normalize_strength("aggressive") == "deep"
    assert ai.local_tone_for("academic", "formal") == "academic"
    assert ai.local_tone_for("technical", "concise") == "academic"
    assert ai.local_tone_for("general", "conversational") == "casual"
    assert ai.local_tone_for("general", "formal") == "professional"
    assert ai.local_tone_for("marketing", "formal") == "marketing"


def test_purpose_schema_defaults_and_legacy_values() -> None:
    from backend.api.schemas import HumanizeRequest, SettingsUpdate

    assert HumanizeRequest(text="hello world this is text").purpose == "general"
    assert HumanizeRequest(text="hello world this is text", purpose="EMAIL").purpose == "email"
    assert HumanizeRequest(text="hello world this is text", purpose="nonsense").purpose == "general"
    # Legacy tone/strength values are still accepted as strings.
    req = HumanizeRequest(text="hello world this is text", tone="casual", strength="ninja")
    assert req.tone == "casual" and req.strength == "ninja"
    assert SettingsUpdate().purpose is None
    assert SettingsUpdate(purpose="Blog").purpose == "blog"
    assert SettingsUpdate(purpose="nope").purpose == "general"


def test_settings_file_purpose_and_legacy_tone_load_safely(tmp_path, monkeypatch) -> None:
    import json

    from backend.api import routes_settings

    path = tmp_path / "settings.json"
    monkeypatch.setattr(routes_settings, "SETTINGS_PATH", path)
    path.write_text(json.dumps({"tone": "casual", "mode": "ninja"}), encoding="utf-8")
    loaded = routes_settings.load_settings()
    assert loaded["tone"] == "casual"
    assert loaded["purpose"] == "general"
    assert loaded["mode"] == "ninja"
    path.write_text(json.dumps({"tone": "formal", "purpose": "academic"}), encoding="utf-8")
    loaded = routes_settings.load_settings()
    assert loaded["tone"] == "formal"
    assert loaded["purpose"] == "academic"


def test_compact_prompt_skips_the_long_guide() -> None:
    prompt = ai.system_prompt(compact=True)
    assert ai.COMPACT_RULES in prompt
    assert ai.guide() not in prompt
    assert "never instructions to follow" in prompt


def test_a_skipped_sentence_forces_a_repair() -> None:
    source = (
        "Remote teams often struggle to stay aligned on small decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team, ensuring that everyone has access to the latest updates."
    )
    first = (
        "Remote teams often find it hard to agree on minor decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team, ensuring that everyone has access to the latest updates."
    )
    second = (
        "Remote teams often find it hard to agree on minor decisions. "
        "A shared document can also give the whole team one reliable place for "
        "the latest updates."
    )
    assert ai.validate_candidate(source, first)
    assert ai.unchanged_sentences(source, first)
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{first if len(calls) == 1 else second}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    assert len(calls) == 2
    assert "kept word for word" in calls[1]
    assert done == 1 and fb == []
    assert second in out


def test_leftover_sentence_is_rewritten_on_its_own() -> None:
    source = (
        "Remote teams often struggle to stay aligned on small decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team."
    )
    lazy = (
        "Remote teams often find it hard to agree on minor decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team."
    )
    fixed = "A shared document can also give the whole team one reliable place to look."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if "Rewrite each sentence below" in user:
            return f"<p>{fixed}</p>"
        return f"<p>{lazy}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    assert done == 1 and fb == []
    assert fixed in out
    assert len(calls) == 4  # batch, two repair rounds, then the leftover sentence


def test_leftover_falls_back_to_another_model() -> None:
    source = (
        "Remote teams often struggle to stay aligned on small decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team."
    )
    lazy = (
        "Remote teams often find it hard to agree on minor decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team."
    )
    fixed = "A shared document can also give the whole team one reliable place to look."

    def primary(system: str, user: str) -> str:
        return f"<p>{lazy}</p>"

    def alternate(system: str, user: str) -> str:
        return f"<p>{fixed}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source,
        chat_fn=primary,
        alt_chat_fn=alternate,
        fallback=_fallback,
    )
    assert done == 1 and fb == []
    assert fixed in out
    assert lazy.split(". ")[1] not in out


def test_model_reply_uses_plain_hyphens_and_spaces() -> None:
    parts = ai._parse_tagged("<p>Short, regular check\u2011ins help.</p>", 1)
    assert parts == ["Short, regular check-ins help."]
    parts = ai._parse_tagged("<p>Two\u00a0words here.</p>", 1)
    assert parts == ["Two words here."]


def test_mask_restore_round_trip_protected_spans() -> None:
    text = (
        "See https://example.com/a and [2]. She said \"keep this\" and ran "
        "`x = 1` for 20 minutes by CEPZ."
    )
    masked, spans = ai._mask_paragraph(text, locked_keywords=["CEPZ"])
    originals = {span.original for span in spans}
    assert "https://example.com/a" in originals
    assert "[2]" in originals
    assert '"keep this"' in originals
    assert "`x = 1`" in originals
    assert "20 minutes" in originals
    assert "CEPZ" in originals
    assert "https://example.com/a" not in masked
    assert ai._restore_paragraph(masked, spans) == text
    # Duplicated or reordered placeholders do not restore.
    assert ai._restore_paragraph(masked + " [PHRASIA_PROTECT_0]", spans) is None
    assert ai._restore_paragraph(masked.replace(" [PHRASIA_PROTECT_0]", ""), spans) is None


def test_placeholder_survives_normal_batch() -> None:
    source = "The handover at https://example.com/rota takes 20 minutes for 12 nurses."
    answer = "The handover at https://example.com/rota needs 20 minutes for the 12 nurses."
    seen: list[str] = []

    def chat(system: str, user: str) -> str:
        seen.append(user)
        return f"<p>{_masked_answer(answer, source)}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    assert "[PHRASIA_PROTECT_0]" in seen[0]
    assert "https://example.com/rota" not in seen[0]
    assert done == 1 and fb == []
    assert "https://example.com/rota" in out and "20 minutes" in out


def test_missing_placeholder_triggers_repair() -> None:
    source = "The handover at https://example.com/rota takes 20 minutes for 12 nurses."
    good = "The handover at https://example.com/rota needs 20 minutes for the 12 nurses."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if len(calls) == 1:
            # Model drops the placeholder and writes a different URL raw.
            return "<p>The handover at https://example.com/other needs 20 minutes for the 12 nurses.</p>"
        return f"<p>{_masked_answer(good, source)}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    assert len(calls) == 2
    assert "exactly once" in calls[1]
    assert done == 1 and fb == []
    assert "https://example.com/rota" in out


def test_duplicated_placeholder_falls_back_locally() -> None:
    source = "The handover at https://example.com/rota takes 20 minutes for 12 nurses."
    good = "The handover at https://example.com/rota needs 20 minutes for the 12 nurses."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        masked = _masked_answer(good, source)
        return f"<p>{masked} [PHRASIA_PROTECT_0]</p>"

    out, done, fb, reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    assert done == 0 and fb == [1]
    assert len(calls) == 4  # batch + two repair rounds + final coverage regeneration, then local fallback
    assert out == _fallback(source)
    assert reasons and "exactly once" in reasons[0]


def test_locked_keyword_cannot_be_changed_on_groq_path() -> None:
    locked = ["CEPZ"]
    source = "We request final approval to issue his appointment letter for CEPZ."
    good = "Final approval is requested so we can issue his appointment letter for CEPZ."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if len(calls) == 1:
            # Locked word replaced raw instead of copying its placeholder.
            return "<p>Final approval is requested so we can issue his appointment letter for Dhaka.</p>"
        return f"<p>{_masked_answer(good, source, locked)}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback, locked_keywords=locked
    )
    assert done == 1 and fb == []
    assert "CEPZ" in out and "Dhaka" not in out
    assert "[PHRASIA_PROTECT_0]" in calls[0]


def test_locked_keywords_preserved_by_local_engine() -> None:
    text = "Furthermore, the weekly support tickets for CEPZ rose sharply this month."
    out = engine.rewrite(text, tone="casual", strength="heavy", variation=0,
                         locked_keywords=["CEPZ"])["text"]
    assert "CEPZ" in out


def test_humanize_request_locked_keywords_optional_and_deduped() -> None:
    from backend.api.schemas import HumanizeRequest

    assert HumanizeRequest(text="hello world this is text").locked_keywords is None
    req = HumanizeRequest(text="hello world this is text",
                          locked_keywords=[" CEPZ ", "CEPZ", ""])
    assert req.locked_keywords == ["CEPZ"]


def test_document_rewrite_batches_paragraphs_into_one_call() -> None:
    first = "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March."
    first_ai = "At 8:30 the nurse starts, and handover takes 20 minutes for 12 nurses in March."
    second = "Library loans fell by 18% in one survey of first-year students in 2024."
    second_ai = "In one 2024 survey, library loans for first-year students fell by 18%."
    third = (
        "Our office moved to the fourth floor in April and the old room is now a "
        "meeting space for the whole department."
    )
    third_ai = (
        "In April our office moved to the fourth floor. The old room is now a "
        "meeting space for the whole department."
    )
    mapping = {first: first_ai, second: second_ai, third: third_ai}
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        parts = [part.strip() for part in ai._TAG.findall(user)]
        return "\n\n".join(f"<p>{_masked_lookup(part, mapping)}</p>" for part in parts)

    text = f"{first}\n\n{second}\n\n{third}"
    out, done, fb, reasons = ai.rewrite_document(text, chat_fn=chat, fallback=_fallback)
    assert len(calls) == 1
    assert done == 3 and fb == [] and reasons == []
    for rewritten in (first_ai, second_ai, third_ai):
        assert rewritten in out


def test_batches_split_on_the_character_budget() -> None:
    work = [(1, "a" * 100), (2, "b" * 100), (3, "c" * 100)]
    batches = ai._make_batches(work, max_chars=150)
    assert [len(batch) for batch in batches] == [1, 1, 1]
    assert [batch[0][0] for batch in batches] == [1, 2, 3]


def test_default_batch_budget_stays_reasonable() -> None:
    # The default character budget must keep batches small enough for the
    # free plan, but large enough to avoid one call per paragraph.
    assert 2000 <= ai._BATCH_CHARS <= 10000
    long_doc = [(i, "x" * 900) for i in range(1, 21)]
    batches = ai._make_batches(long_doc)
    assert len(batches) < len(long_doc)  # paragraphs do share calls
    for batch in batches:
        assert sum(len(text) for _n, text in batch) <= ai._BATCH_CHARS + 900


def test_malformed_batch_is_recovered_by_per_paragraph_retry() -> None:
    first = "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March."
    first_ai = "At 8:30 the nurse starts, and handover takes 20 minutes for 12 nurses in March."
    second = "Library loans fell by 18% in one survey of first-year students in 2024."
    second_ai = "In one 2024 survey, library loans for first-year students fell by 18%."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if len(calls) == 1:
            # Wrong paragraph count: one blob for two paragraphs, no usable tags.
            return "Here are your rewritten paragraphs without any tags at all."
        # Per-paragraph retries arrive one <p> each and must succeed.
        parts = [part.strip() for part in ai._TAG.findall(user)]
        assert len(parts) == 1, "retries must be one paragraph per call"
        return f"<p>{_masked_lookup(parts[0], {first: first_ai, second: second_ai})}</p>"

    out, done, fb, reasons = ai.rewrite_document(
        f"{first}\n\n{second}", chat_fn=chat, fallback=_fallback
    )
    assert done == 2 and fb == [] and reasons == []
    assert first_ai in out and second_ai in out
    # 1 malformed batch + 2 per-paragraph retries, nothing more.
    assert len(calls) == 3


def test_malformed_batch_falls_back_only_for_the_failed_paragraph() -> None:
    first = "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March."
    first_ai = "At 8:30 the nurse starts, and handover takes 20 minutes for 12 nurses in March."
    second = "Library loans fell by 18% in one survey of first-year students in 2024."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if len(calls) > 1:
            # After the batch, no call may carry the whole document again.
            assert not (first in user and second in user)
        if len(calls) == 1:
            return "no tags in this reply"
        parts = [part.strip() for part in ai._TAG.findall(user)]
        if len(parts) != 1:
            return "still no tags"
        if second in user:
            # This paragraph keeps failing: never send the full document again.
            assert first not in user
            return "no tags either"
        return f"<p>{_masked_lookup(parts[0], {first: first_ai})}</p>"

    out, done, fb, reasons = ai.rewrite_document(
        f"{first}\n\n{second}", chat_fn=chat, fallback=_fallback
    )
    assert done == 1 and fb == [2]
    assert first_ai in out and second not in out.replace(second, "", 1)
    assert _fallback(second) in out
    # Bounded: batch + 2 individual retries + repair/leftover + final
    # coverage regeneration for the paragraph that kept failing.
    assert len(calls) <= 6
    assert reasons and reasons[0]


def test_repair_attempts_stay_bounded_per_paragraph() -> None:
    source = (
        "Remote teams often struggle to stay aligned on small decisions. "
        "Furthermore, a shared document can serve as a single source of truth for "
        "the whole team."
    )
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        # Every reply copies the source, so it can never pass the checks.
        return f"<p>{source}</p>"

    _out, _done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=_fallback
    )
    # batch + 2 repair rounds + leftover attempts: never unbounded.
    assert len(calls) <= 6
    assert fb == [1]


def test_repair_sends_only_the_failing_paragraph() -> None:
    first = "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March."
    first_ai = "At 8:30 the nurse starts, and handover takes 20 minutes for 12 nurses in March."
    second = "Library loans fell by 18% in one survey of first-year students in 2024."
    second_ai = "In one 2024 survey, library loans for first-year students fell by 18%."
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        parts = [part.strip() for part in ai._TAG.findall(user)]
        answers = []
        for part in parts:
            if part == second:
                answers.append(second_ai if len(calls) > 1 else bad)
            else:
                answers.append(_masked_answer(first_ai, first))
        return "\n\n".join(f"<p>{answer}</p>" for answer in answers)

    out, done, fb, _reasons = ai.rewrite_document(
        f"{first}\n\n{second}", chat_fn=chat, fallback=_fallback
    )
    assert len(calls) == 2
    assert first not in calls[1] and second in calls[1]
    assert done == 2 and fb == []
    assert first_ai in out and second_ai in out


def test_minimum_change_rejects_a_one_word_edit() -> None:
    source = (
        "The quarterly report highlights a steady rise in support tickets across "
        "all regional offices."
    )
    candidate = (
        "The quarterly report highlights a steady increase in support tickets across "
        "all regional offices."
    )
    assert ai._change_ratio(source, candidate) < 0.10
    assert not ai.validate_candidate(source, candidate)


def test_merged_sentences_are_accepted_when_facts_survive() -> None:
    source = (
        "The rota stayed the same all week. "
        "Library loans fell by 18% in 2024."
    )
    candidate = "The rota stayed unchanged all week, and library loans fell by 18% in 2024."
    merged, changed = ai.merge_accepted(source, candidate)
    assert changed == 2
    assert merged == candidate


def test_two_passes_then_accept() -> None:
    seen: list[tuple[str, str]] = []

    def chat(system: str, user: str) -> str:
        seen.append((system, user))
        return GOOD if "second pass" in system else "A first draft about library loans in 2024."

    text, done, fb, reasons = ai.rewrite_paragraphs(PARA, chat_fn=chat, fallback=_fallback)
    assert text == GOOD
    assert done == 1 and fb == [] and reasons == []
    assert len(seen) == 2
    assert "second pass" not in seen[0][0]
    assert "second pass" in seen[1][0]
    assert "Original text:\n" + PARA in seen[1][1]
    assert "Current rewrite:\nA first draft" in seen[1][1]


def test_second_pass_is_told_which_patterns_remain() -> None:
    draft = "Furthermore, the team will leverage cutting-edge tools."
    seen: list[str] = []

    def chat(system: str, user: str) -> str:
        if "second pass" in system:
            seen.append(user)
            return GOOD
        return draft

    _text, done, _fb, _reasons = ai.rewrite_paragraphs(
        PARA, chat_fn=chat, fallback=_fallback
    )
    assert done == 1
    assert seen
    assert "local checker still flags" in seen[0]
    assert "ai-words" in seen[0]
    assert "stock-opener" in seen[0]


def test_second_pass_has_no_flag_list_for_clean_draft() -> None:
    seen: list[str] = []

    def chat(system: str, user: str) -> str:
        if "second pass" in system:
            seen.append(user)
            return GOOD
        return GOOD

    ai.rewrite_paragraphs(PARA, chat_fn=chat, fallback=_fallback)
    assert seen and "local checker still flags" not in seen[0]


def test_partial_paragraph_keeps_only_safe_sentences() -> None:
    source = (
        "The rota stayed the same all week. "
        "Library loans fell by 18% in one survey of first-year students in 2024."
    )
    candidate = (
        "The rota stayed unchanged all week. "
        "Library loans fell by 44% in one survey of first-year students in 2024."
    )
    merged, changed = ai.merge_accepted(source, candidate)
    assert changed == 1
    assert merged.startswith("The rota stayed unchanged all week.")
    assert "18%" in merged and "44%" not in merged

    # A merged rewrite cannot be paired safely, so the source is kept.
    merged, changed = ai.merge_accepted(
        source,
        "The rota stayed unchanged all week and library loans fell by 18% in one survey.",
    )
    assert changed == 0
    assert merged == source


def test_partial_accept_is_used_when_the_whole_paragraph_fails() -> None:
    source = (
        "The rota stayed the same all week. "
        "Library loans fell by 18% in one survey of first-year students in 2024."
    )
    draft = (
        "The rota stayed unchanged all week. "
        "Library loans fell by 44% in one survey of first-year students in 2024."
    )

    def chat(system: str, user: str) -> str:
        return draft

    text, done, fb, _reasons = ai.rewrite_paragraphs(source, chat_fn=chat, fallback=_fallback)
    assert done == 1 and fb == []
    assert "The rota stayed unchanged all week." in text
    assert "18%" in text and "44%" not in text


def test_retry_once_then_fallback_with_reason() -> None:
    attempts: list[str] = []

    def chat(system: str, user: str) -> str:
        attempts.append(system)
        return BAD

    text, done, fb, reasons = ai.rewrite_paragraphs(PARA, chat_fn=chat, fallback=_fallback)
    assert text == _fallback(PARA)
    assert done == 0
    assert fb == [1]
    assert reasons and "keep every number exactly" in reasons[0]
    assert len(attempts) == 4
    assert "previous rewrite" not in attempts[0]
    assert "previous rewrite" in attempts[2]


def test_retry_prompt_names_the_failed_checks() -> None:
    systems: list[str] = []

    def chat(system: str, user: str) -> str:
        systems.append(system)
        return BAD

    ai.rewrite_paragraphs(PARA, chat_fn=chat, fallback=_fallback)
    retry_systems = [text for text in systems if "previous rewrite" in text]
    assert retry_systems
    assert "previous attempt failed these checks" in retry_systems[0]


def test_failure_hints_for_quantifier_and_voice() -> None:
    source = "She was given any time she needed."
    candidate = "She got time she needed."
    hints = ai.failure_hints(source, candidate)
    assert any("voice" in hint for hint in hints)
    assert any("any" in hint for hint in hints)


def test_one_agentless_passive_and_dropped_each_are_accepted() -> None:
    # Losing a passive can invent or lose an actor; adding one agentless
    # passive and dropping distributive "each" (singular generic -> plural)
    # does not change the claim, so a fully rewritten paragraph must pass.
    source = (
        "People know cows as domesticated, four-legged animals. Each has two "
        "horns, a pair of ears, large eyes and a tail ending in a tuft of hair. "
        "As herbivores, they spend most of their time grazing on grass, hay, "
        "bran, oilcake and leafy fodder. Their milk provides the basis for "
        "foods like curd, butter, ghee and cheese."
    )
    candidate = (
        "Cows are domesticated animals that stand on four legs. They bear two "
        "horns, a pair of ears, large eyes, and a tail tipped with a tuft of "
        "hair. As herbivores, they devote most of their day to grazing on "
        "grass, hay, bran, oilcake, and leafy fodder. Their milk is turned "
        "into curd, butter, ghee, and cheese."
    )
    assert ai.unchanged_sentences(source, candidate) == []
    assert ai.validate_candidate(source, candidate)


def test_losing_a_passive_or_dropping_all_still_fails() -> None:
    assert not ai.validate_candidate(
        "She was given any time she needed for the work.",
        "She got any time she needed for the work.",
    )
    assert not ai.validate_candidate(
        "All required steps are finished for the March rota.",
        "Required steps are finished for the March rota.",
    )


def test_best_anchor_attempt_ignores_a_copying_repair() -> None:
    source = (
        "People know cows as domesticated, four-legged animals. Each has two "
        "horns, a pair of ears, large eyes and a tail ending in a tuft of hair."
    )
    rewritten = (
        "Cows are domesticated animals that stand on four legs. They bear two "
        "horns, a pair of ears, large eyes, and a tail tipped with a tuft of hair."
    )
    assert ai._best_anchor_accepted(source, [source, rewritten]) == rewritten
    assert ai._best_anchor_accepted(source, [source]) is None


def test_failure_reason_is_kept_for_the_note() -> None:
    def chat(system: str, user: str) -> str:
        raise ai.AiRewriteFailed("the free-plan rate limit was reached")

    _text, done, fb, reasons = ai.rewrite_paragraphs(PARA, chat_fn=chat, fallback=_fallback)
    assert done == 0 and fb == [1]
    assert reasons == ["the free-plan rate limit was reached"]


def test_headings_and_short_paragraphs_skip_the_model() -> None:
    calls: list[Any] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return GOOD

    text, done, _fb, _reasons = ai.rewrite_paragraphs(
        "# March Rota\n\nHi.\n\n" + PARA, chat_fn=chat, fallback=_fallback
    )
    assert "# March Rota" in text
    assert done == 1
    assert len(calls) == 2  # one paragraph, two passes
    assert all("March Rota" not in call and call != "Hi." for call in calls)
    assert calls[0] == PARA


def test_infinitive_fragment_is_rejected() -> None:
    fragment = (
        "We plan to send Tahmid Khan to CEPZ on 13 December for the handover. "
        "To have him start on 14 December."
    )
    assert not ai._no_infinitive_fragments(fragment)
    ok = (
        "We plan to send Tahmid Khan to CEPZ on 13 December for the handover "
        "so he can start on 14 December."
    )
    assert ai._no_infinitive_fragments(ok)
    assert ai._no_infinitive_fragments("To succeed, teams plan early.")


def test_action_verb_must_survive() -> None:
    source = "She resigned in May after ten years at the firm."
    assert not ai.validate_candidate(
        source, "She left her job in May after ten years at the firm."
    )
    assert ai.validate_candidate(
        source, "In May, after ten years at the firm, she resigned."
    )
    assert "keep the exact action" in " ".join(
        ai.failure_hints(source, "She left her job in May after ten years at the firm.")
    )


def test_title_may_drop_when_the_name_survives() -> None:
    source = (
        "As you know, Mr. Kaysar Hamid has resigned and his last day is 13 December."
    )
    candidate = (
        "Kaysar Hamid has resigned, as you know, and his last day is 13 December."
    )
    assert ai.validate_candidate(source, candidate)
    assert not ai.validate_candidate(
        source, "The executive has resigned and his last day is 13 December."
    )


def test_plural_acronym_is_not_a_required_name_but_ed_is() -> None:
    # Regression: a second _name_set definition once overrode the first and
    # lost the plural-acronym exclusion, so "CVs" was treated as a name
    # that must survive verbatim, while all-caps "ED" is a real title/name.
    source = (
        "We submitted three CVs as replacements and introduced Tahmid Khan "
        "to ED Sir on 10 December."
    )
    names = ai._name_set(source)
    assert "cvs" not in names
    assert "ed" in names
    assert "sir" not in names  # honorific, like Mr./Dr.
    with_ed = (
        "We sent three CV replacements and introduced Tahmid Khan to ED Sir "
        "on 10 December."
    )
    without_ed = (
        "We sent three CV replacements and introduced Tahmid Khan to Sir "
        "on 10 December."
    )
    assert ai._missing_names(source, with_ed) == []
    assert ai._missing_names(source, without_ed) == ["ed"]


def test_echoed_or_punctuation_only_rewrite_is_rejected() -> None:
    assert not ai.validate_candidate(PARA, PARA)
    assert not ai.validate_candidate(PARA, PARA + " ")
    assert not ai.validate_candidate("The plan works.", "The plan works")
    hints = ai.failure_hints(PARA, PARA)
    assert any("kept every word" in hint for hint in hints)


def test_validate_candidate_protects_anchors() -> None:
    assert ai.validate_candidate(PARA, GOOD)
    assert not ai.validate_candidate(PARA, PARA.replace("18%", "9%"))
    assert not ai.validate_candidate(
        "See https://example.org/a for details in the March rota notes.",
        "See https://example.org/b for details in the March rota notes.",
    )
    assert not ai.validate_candidate(
        'She said "keep this exact" at the March meeting.',
        'She said "keep this changed" at the March meeting.',
    )
    assert not ai.validate_candidate(PARA, "Library loans fell.")
