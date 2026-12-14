"""Final acceptance criteria: proposition safety, contexts, no voice/proofread UI."""
from __future__ import annotations

from pathlib import Path

from backend.core import ai, fact_ledger, quality
from backend.engine import humanize as engine
from backend.engine import validators

ROOT = Path(__file__).resolve().parents[1]


def test_natural_sentence_unchanged_is_accepted() -> None:
    source = "The library opens on Sundays. Students return their books before the desk closes at six."
    assert ai._strict_accept(source, source) is not None
    tell_source = (
        "Furthermore, a shared document can serve as a single source of truth "
        "for the whole team, ensuring that everyone has access to the latest updates."
    )
    assert ai._strict_accept(tell_source, tell_source) is None


def test_ordinary_words_not_upgraded_without_reason() -> None:
    source = "Their milk is turned into butter and cheese."
    embellished = "The nutritious fluid they produce undergoes processing into dairy products and edible spreads."
    assert quality.signals(source, embellished).over_edit_score > quality.signals(
        source, "Their milk is made into butter and cheese."
    ).over_edit_score
    assert "over-edited" in ai._overedit_hint(source, embellished) or "final audit" in (
        ai._final_audit_hint(source, embellished) or ""
    )


def test_no_unsupported_detail_or_purpose_added() -> None:
    source = "The tail helps the flies."
    embellished = "The long tail is used to swat away flies for comfort."
    hint = ai._final_audit_hint(source, embellished)
    assert hint is not None and "embellishment" in hint
    codes = {issue.code: issue.severity for issue in fact_ledger.validate(source, embellished)}
    assert codes.get("added_claim") == "soft"


def test_new_adjective_does_not_change_claim_score() -> None:
    source = "The milk is turned into butter."
    with_adjective = "The nutritious milk is turned into butter."
    assert quality.signals(source, with_adjective).over_edit_score > quality.signals(
        source, source
    ).over_edit_score


def test_proposition_roles_order_and_facts_survive_together() -> None:
    source = (
        "On 13 December, Ada approved the budget, and she must not sign it before Friday. "
        "See https://example.com/rota and [2]. The note says \"keep this\" in `code_x`."
    )
    candidate = (
        "Ada approved the budget on 13 December, and she must not sign it before Friday. "
        "See https://example.com/rota and [2]. The note says \"keep this\" in `code_x`."
    )
    assert fact_ledger.hard_issues(source, candidate) == []
    swapped = candidate.replace("Ada approved", "Bob approved")
    assert fact_ledger.hard_issues(source, swapped)


def test_technical_terms_code_and_urls_survive_local_engine() -> None:
    source = (
        "The service uses Kafka 3.7 as the message backbone. "
        "Call `publishEvent(topic)` with the schema version in the payload, "
        "for example `$A$1`. See https://example.com/docs#publish."
    )
    out = engine.rewrite(source, tone="professional", strength="medium", variation=0)["text"]
    assert "`publishEvent(topic)`" in out
    assert "`$A$1`" in out
    assert "https://example.com/docs#publish" in out
    assert "Kafka 3.7" in out


def test_contexts_use_distinct_rules() -> None:
    expectations = {
        "readme": "install/usage steps exactly",
        "email": "Get to the point",
        "code_comment": "never invent implementation behavior",
        "slack": "corporate prose",
        "technical": "API, version and term names exact",
        "academic": "citations precise",
        "design_doc": "changes responsibility",
    }
    for purpose, phrase in expectations.items():
        prompt = ai.system_prompt(purpose=purpose, tone="direct")
        assert phrase in prompt, (purpose, phrase)


def test_no_voice_feature_surface() -> None:
    frontend = ROOT / "frontend" / "src"
    blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in frontend.rglob("*.ts")
    ).lower()
    for phrase in ("voice profile", "voice calibration", "style sample", "voice matching", "writer profile"):
        assert phrase not in blob, phrase
    api_sources = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (ROOT / "backend" / "api").glob("*.py")
    )
    assert "style-profiles" not in api_sources
    assert "voice" not in api_sources.lower().replace("grammatical voice", "")


def test_no_guaranteed_detector_claims_in_frontend() -> None:
    frontend = ROOT / "frontend" / "src"
    blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in frontend.rglob("*.ts")
    ).lower()
    for phrase in ("undetectable", "bypass", "100% human", "guaranteed human", "detector-proof"):
        assert phrase not in blob, phrase


def test_groq_validation_and_local_fallback_still_work() -> None:
    source = "Library loans fell by 18% in one survey of first-year students in 2024."
    good = "In one 2024 survey, library loans for first-year students fell by 18%."
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    assert ai.validate_candidate(source, good)
    assert not ai.validate_candidate(source, bad)
    out = engine.rewrite(
        "Furthermore, a shared document can serve as a single source of truth for the whole team.",
        tone="casual", strength="medium", variation=0,
    )["text"]
    ok, _reasons = validators.validate(
        "Furthermore, a shared document can serve as a single source of truth for the whole team.", out
    )
    assert ok


def test_free_plan_call_budget_stays_bounded() -> None:
    source = "Library loans fell by 18% in one survey of first-year students in 2024."
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{bad}</p>"

    _out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=lambda paragraph: paragraph
    )
    assert len(calls) <= 5
    assert done == 0 and fb == [1]
