"""Property-style invariants for the fact ledger (seeded, deterministic).

Example-based tests in test_fact_ledger.py pin specific cases; these tests
generate many source texts from templates and assert the invariants hold for
every generated case: identity and sentence reordering are hard-clean, and
mutating a number, date, name, negation, quantifier, modal, quote, or URL is
always caught as a hard violation. The month-year date form ("March 2024")
is included explicitly — it once truncated to "march 20" and let a year
change pass silently.
"""
from __future__ import annotations

import random

from backend.core import fact_ledger
from eval.meaning import ledger_metrics

NAMES = ["Ada Lovelace", "Maria Lopez", "James Carter", "Priya Nair"]
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
_ = MONTHS  # template months below draw from this list


def _hard(source: str, candidate: str) -> set[str]:
    return {
        issue.code
        for issue in fact_ledger.validate(source, candidate)
        if issue.severity == "hard"
    }


def _date_forms(rng: random.Random) -> list[tuple[str, str, str]]:
    """(rendered, mutated_month, mutated_year) triples for one random date."""
    month = rng.choice(MONTHS)
    other_month = rng.choice([m for m in MONTHS if m != month])
    day = rng.randint(1, 28)
    year = rng.randint(2019, 2026)
    forms = [
        (f"{day} {month} {year}", f"{day} {other_month} {year}", f"{day} {month} {year + 3}"),
        (f"{month} {day}, {year}", f"{other_month} {day}, {year}", f"{month} {day}, {year + 3}"),
        (f"{month} {year}", f"{other_month} {year}", f"{month} {year + 3}"),
        (f"{year}-{MONTHS.index(month) + 1:02d}-{day:02d}",
         f"{year}-{MONTHS.index(other_month) + 1:02d}-{day:02d}",
         f"{year + 3}-{MONTHS.index(month) + 1:02d}-{day:02d}"),
    ]
    return forms


def test_identity_and_reorder_are_hard_clean_for_generated_texts() -> None:
    rng = random.Random(20261217)
    for _ in range(60):
        name = rng.choice(NAMES)
        number = rng.randint(2, 97)
        date, _m, _y = rng.choice(_date_forms(rng))
        first = f"{name} said the budget reached {number} percent on {date}."
        second = "The committee did not miss the deadline and requested the full report."
        source = f"{first} {second}"
        assert _hard(source, source) == set()
        assert _hard(source, f"{second} {first}") == set()
        metrics = ledger_metrics(source, f"{second} {first}")
        assert metrics["fact_recall"] == 1.0


def test_number_and_date_mutations_are_always_hard() -> None:
    rng = random.Random(4242)
    for _ in range(60):
        name = rng.choice(NAMES)
        number = rng.randint(2, 90)
        date, month_mutant, year_mutant = rng.choice(_date_forms(rng))
        source = f"{name} said the budget reached {number} percent on {date}."
        assert {"changed_number", "missing_number"} & _hard(
            source, source.replace(f"{number} percent", f"{number + 7} percent")
        )
        assert "changed_date" in _hard(source, source.replace(date, month_mutant))
        assert "changed_date" in _hard(source, source.replace(date, year_mutant))


def test_name_negation_quantifier_and_modal_mutations_are_always_hard() -> None:
    rng = random.Random(777)
    for _ in range(40):
        name = rng.choice(NAMES)
        date, _m, _y = rng.choice(_date_forms(rng))
        source = (
            f"{name} said the committee did not approve all plans on {date}. "
            "The team must submit the report on Friday."
        )
        assert "missing_name" in _hard(
            source, source.replace(name, "The analyst")
        )
        assert {"missing_negation", "changed_negation"} & _hard(
            source, source.replace("did not approve", "approved")
        )
        assert {"missing_quantifier", "changed_quantifier"} & _hard(
            source, source.replace("all plans", "the plans")
        )
        assert {"missing_modal", "changed_modal"} & _hard(
            source, source.replace("must submit", "submit")
        )


def test_quote_url_and_code_mutations_are_always_hard() -> None:
    rng = random.Random(99)
    for _ in range(30):
        host = rng.choice(["example.org", "example.com", "docs.example.net"])
        other_host = rng.choice([h for h in ("example.org", "example.com", "docs.example.net") if h != host])
        source = (
            f'Ada Lovelace wrote "the deadline is Friday" and linked '
            f"https://{host}/report plus `total = 4` in the notes."
        )
        assert "changed_quote" in _hard(
            source, source.replace("Friday", "Monday")
        )
        assert {"changed_url", "missing_url"} & _hard(
            source, source.replace(host, other_host)
        )
        assert "changed_code" in _hard(source, _code_mutant(source))


def _code_mutant(text: str) -> str:
    return text.replace("total = 4", "total = 9")


def test_protected_spans_survive_identity_and_reorder() -> None:
    rng = random.Random(7)
    for _ in range(20):
        name = rng.choice(NAMES)
        source = (
            f'{name} wrote "keep this exact phrase" and ran `calc = 12` '
            "for https://example.org/report in March 2024."
        )
        ledger = fact_ledger.build_fact_ledger(source)
        protected = {span.text.strip('"') for span in ledger.protected_spans}
        assert protected  # generated text really contains protected spans
        for span_text in protected:
            assert span_text in source
        assert _hard(source, source) == set()
