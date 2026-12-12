"""STEP 3 research groups: AI verbs, -ing tails, puffery, closing openers."""
from __future__ import annotations

from backend.engine import humanize, sentences, validators
from backend.engine.operations import participial, shallow_ing
from backend.engine.operations.base import Context


def _rewrite(text: str) -> str:
    return humanize.rewrite(
        text, tone="casual", strength="medium", intensity="medium", variation=0
    )["text"]


def _assert_grammar(text: str) -> None:
    assert all(validators.grammar_sanity(part) for part in sentences.texts(text)), text


def test_ai_verb_families_become_plain_words() -> None:
    source = (
        "The programme fosters collaboration across the ward. "
        "The plan elevates morale during busy weeks. "
        "It will streamline admissions for older patients. "
        "A seamless and multifaceted plan helps nurses utilize shared notes well. "
        "Delving into the files uncovered a gap."
    )
    output = _rewrite(source)
    lowered = output.lower()
    for gone in ("fosters", "elevates", "streamline", "seamless", "multifaceted", "utilize", "delving"):
        assert gone not in lowered, output
    assert "support" in lowered
    assert "raise" in lowered
    assert "simplify" in lowered
    assert "smooth" in lowered
    assert "complex" in lowered
    assert "use shared notes" in lowered
    _assert_grammar(output)


def test_literal_foster_and_highlight_nouns_do_not_change() -> None:
    source = (
        "The foster care home welcomed six children in 2024. "
        "The report lists the highlights of the tour."
    )
    output = _rewrite(source)
    assert "foster care" in output
    assert "highlights of the tour" in output
    assert "six children" in output
    assert "2024" in output


def test_elevator_is_not_treated_as_elevate() -> None:
    output = _rewrite("The elevator stopped at floor 3 in 2024.")
    assert "elevator" in output
    assert "floor 3" in output


def test_shallow_enhancing_and_emphasising_tails_are_offered() -> None:
    enhancing = shallow_ing.apply(
        "The policy cuts costs, enhancing a 2024 gap.", Context()
    )
    assert any(
        candidate.text == "The policy cuts costs. The policy enhances a 2024 gap."
        for candidate in enhancing
    )
    emphasising = shallow_ing.apply(
        "The grants expand access, emphasising a 2024 gap.", Context()
    )
    assert any("emphasise a 2024 gap" in candidate.text for candidate in emphasising)
    assert any("2024" in candidate.text for candidate in enhancing + emphasising)


def test_shallow_ing_refuses_passive_main() -> None:
    source = "The rule was changed, enhancing a 2024 gap."
    assert shallow_ing.apply(source, Context()) == []
    assert participial.apply(source, Context()) == []


def test_puffery_adjectives_become_plain() -> None:
    source = (
        "The cutting-edge toolkit helps nurses chart notes during busy ward rounds. "
        "The innovative rota helps nurses plan shifts during busy ward rounds. "
        "The revolutionary method failed during the 2024 winter trial at the clinic. "
        "The design is iconic and nurses praise it during busy ward rounds every day."
    )
    output = _rewrite(source)
    lowered = output.lower()
    for gone in ("cutting-edge", "innovative", "revolutionary", "iconic"):
        assert gone not in lowered, output
    assert "2024" in output
    _assert_grammar(output)


def test_puffery_in_quotes_does_not_change() -> None:
    output = _rewrite('She said "cutting-edge" during the meeting.')
    assert '"cutting-edge"' in output


def test_in_conclusion_dropped_from_long_sentence() -> None:
    source = (
        "The rota stayed the same all week. "
        "In conclusion, the team kept the old hours during the busy winter rota."
    )
    output = _rewrite(source)
    assert "in conclusion" not in output.lower()
    assert "old hours" in output
    _assert_grammar(output)


def test_in_conclusion_kept_in_very_short_sentence() -> None:
    output = _rewrite("In conclusion, it worked.")
    assert "in conclusion" in output.lower()


def test_in_conclusion_inside_quotes_does_not_change() -> None:
    output = _rewrite('She said "In conclusion, we won" at the meeting.')
    assert '"In conclusion, we won"' in output
