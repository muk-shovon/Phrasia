"""ONE structural operation: split at a participial or non-restrictive relative tail."""
from __future__ import annotations

from backend.engine import humanize, meaning, validators
from backend.engine.operations import apply_operation
from backend.engine.operations.base import Context
from backend.engine.operations.split_participial import apply


def _texts() -> tuple[str, str]:
    participial = (
        "Living in close-knit matriarchal herds led by the oldest female, they display "
        "remarkable memory, empathy, and communication through low-frequency rumbles, "
        'playing a crucial role as "ecosystem engineers" by shaping habitats and '
        "dispersing seeds across the landscapes they roam."
    )
    relative = "The policy, which is announced today, starts Friday."
    return participial, relative


def test_positive_participial_tail_split_preserves_every_fact() -> None:
    source, _ = _texts()
    candidates = apply(source, Context())
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.operation == "split_participial"
    assert candidate.risk == 1
    assert candidate.text == (
        "Living in close-knit matriarchal herds led by the oldest female, they display "
        "remarkable memory, empathy, and communication through low-frequency rumbles. "
        'They play a crucial role as "ecosystem engineers" by shaping habitats and '
        "dispersing seeds across the landscapes they roam."
    )
    # General guards: nothing dropped, grammar and meaning survive.
    assert validators.validate(source, candidate.text)[0]
    assert meaning.check(source, candidate.text)[0]
    assert not humanize._introduces_tell(source, candidate.text, {"replace_dashes": True, "straight_quotes": True})


def test_positive_non_restrictive_relative_split() -> None:
    _, source = _texts()
    candidates = apply(source, Context())
    assert len(candidates) == 1
    assert candidates[0].text == "The policy starts Friday. It is announced today."
    assert validators.validate(source, candidates[0].text)[0]
    assert meaning.check(source, candidates[0].text)[0]


def test_positive_plural_relative_uses_plural_subject() -> None:
    source = "The policies, which are announced today, start Friday."
    candidate = apply(source, Context())[0]
    assert candidate.text == "The policies start Friday. They are announced today."


def test_negative_short_or_non_clause_or_protected() -> None:
    assert apply("Short clause, playing.", Context()) == []
    assert apply("The plan is clear.", Context()) == []
    assert apply("The team, playing a role by helper, works here.", Context()) == []
    assert apply("The team works, playing a role by [PHRASIA_PROTECT_0].", Context()) == []
    assert apply("The team works, playing a role by the river—today.", Context()) == []


def test_relative_inside_fronted_clause_with_list_is_not_mangled() -> None:
    source = (
        "Cows are important to humans because they give us nutritious milk, "
        "which is used to make butter, cheese, yogurt, and ghee."
    )
    assert apply(source, Context()) == []
    result = humanize.rewrite(source, tone="casual", strength="heavy", variation=0)
    assert "Ghee," not in result["text"]
    assert "cheese, yogurt, and ghee" in result["text"]
    assert result["text"].count(".") == 1
    fronted = (
        "Because they give us nutritious milk, which is used to make butter, "
        "cheese, yogurt, and ghee, cows are important to humans."
    )
    assert apply(fronted, Context()) == []
    rewritten = humanize.rewrite(fronted, tone="casual", strength="heavy", variation=0)
    assert "Ghee," not in rewritten["text"]
    assert "cheese, yogurt, and ghee" in rewritten["text"]


def test_negative_restrictive_that_is_not_split() -> None:
    assert apply("Elephants are herbivores, that consume grass by grazing daily.", Context()) == []
    assert apply("Elephants are herbivores that consume grass by grazing daily.", Context()) == []


def test_registered_operation_name() -> None:
    source, _ = _texts()
    assert apply_operation("split_participial", source, Context())[0].text.startswith(
        "Living in close-knit matriarchal herds"
    )
