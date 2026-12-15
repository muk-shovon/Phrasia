"""Hard grammar/fluency gate: cosmetic edits and broken lists never ship."""
from __future__ import annotations

import re

from backend.core import ai, quality
from backend.engine import validators


def test_shoes_bags_boundary_break_is_rejected() -> None:
    source = "The shop sells shoes and bags for farmers."
    broken = "The shop sells shoes. Bags, belts and wallets are sold for farmers."
    assert "broken_coordination" in validators.fluency_breaks(source, broken)
    ok, reasons = validators.validate(source, broken)
    assert not ok and "fluency" in reasons
    hint = ai._final_audit_hint(source, broken)
    assert hint is not None and "fluency break" in hint


def test_list_fragment_split_is_rejected() -> None:
    source = "It has four legs, two horns, two eyes, two ears and a long tail."
    broken = "It has four legs and two horns. Two eyes, two ears and a long tail."
    assert "fragment_sentence" in validators.fluency_breaks(source, broken)
    ok, reasons = validators.validate(source, broken)
    assert not ok and "fluency" in reasons


def test_local_engine_does_not_fragment_the_shoes_sentence() -> None:
    from backend.engine import humanize as engine

    source = (
        "The cow is a very useful domestic animal. It has four legs, two horns, two eyes, "
        "two ears and a long tail. It may be black, white, red or of mixed colours. "
        "The hide of a cow is used to make shoes and bags, and its bones are used to make "
        "buttons and other things."
    )
    out = engine.rewrite(source, tone="professional", strength="medium", variation=0)["text"]
    assert validators.fluency_breaks(source, out) == []
    assert "shoes and bags" in out.lower()


def test_appositive_fragment_split_is_rejected() -> None:
    source = "A cow, a four-legged mammal, carries a bulky frame."
    broken = "A cow and a four-legged mammal. Carries a bulky frame."
    assert "broken_coordination" in validators.fluency_breaks(source, broken)


def test_plus_inserted_into_list_is_rejected() -> None:
    source = "They feed on grass and straw."
    broken = "They feed on grass and straw, plus husks."
    assert "plus_list_insertion" in validators.fluency_breaks(source, broken)


def test_formulaic_also_opener_insertion_is_cosmetic() -> None:
    source = "The inn is quiet. It may be brown."
    broken = "The inn is quiet. Also, it may be brown."
    # Paragraph-level cosmetic detection catches it; the sentence-level
    # fluency gate deliberately does not (targeted repeated-opening fixes
    # legitimately insert "Also,").
    assert quality.cosmetic_only(source, broken)
    hint = ai._final_audit_hint(source, broken)
    assert hint is not None and "cosmetic" in hint


def test_cosmetic_synonym_only_edit_is_detected() -> None:
    source = "The quarterly report highlights a steady rise in support tickets across all regional offices."
    synonym_only = "The quarterly report highlights a steady increase in support tickets across all regional offices."
    assert quality.cosmetic_only(source, synonym_only)


def test_tell_fixing_word_swap_is_not_cosmetic() -> None:
    source = "Teams utilize shared documents to collaborate."
    minimal = "Teams use shared documents to collaborate."
    assert not quality.cosmetic_only(source, minimal)


def test_fluency_broken_candidate_ranks_below_clean_candidate() -> None:
    source = "The shop sells shoes and bags for farmers. The farmers work in the fields."
    broken = "The shop sells shoes. Bags, belts and wallets are sold for farmers. The farmers work in the fields."
    clean = "The shop sells shoes and bags to farmers. Farmers work in the fields."
    ranked = quality.rank(source, [(broken, "ai"), (clean, "ai")])
    assert ranked[0].text == clean


def test_all_rewrites_awkward_falls_back_to_original() -> None:
    source = "The shop sells shoes and bags for farmers."
    broken = "The shop sells shoes. Bags, belts and wallets are sold for farmers."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{broken}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=lambda paragraph: broken
    )
    assert out == source
    assert done == 0 and fb == [1]
    assert len(calls) <= 5


def test_cow_minimal_output_has_no_list_breaks_or_cosmetic_connectors() -> None:
    import json
    from pathlib import Path

    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "cow_regression.json").read_text(encoding="utf-8")
    )
    out = fixture["minimal"]
    assert validators.fluency_breaks(fixture["source"], out) == []
    assert not re.search(r"(^|[.!?]\s+)Also,", out)
    assert ", plus" not in out.lower()
