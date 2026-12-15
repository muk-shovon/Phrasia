"""Safe-minimal-beats-aggressive ranking policy.

Ranking order: hard gates, unsupported new details, meaning, grammar,
naturalness, context fit, moderate structure, minimal unnecessary changes,
AI-pattern score last as a supporting signal. Changing more words is never
itself a reward.
"""
from __future__ import annotations

from backend.core import ai, quality
from backend.engine import ranker

SOURCE = (
    "Remote teams often find it hard to agree on minor decisions. "
    "Furthermore, a shared document can serve as a single source of truth "
    "for the whole team."
)
MINIMAL = (
    "Remote teams often find it hard to agree on small choices. "
    "A shared document can also give the whole team one reliable place to look."
)
AGGRESSIVE = (
    "People who work apart regularly struggle to settle tiny choices, and "
    "that slows everything down. Meanwhile, one common document acts as a "
    "dependable reference the entire group trusts."
)


def test_minimal_candidate_outranks_aggressive_candidate() -> None:
    ranked = quality.rank(SOURCE, [(AGGRESSIVE, "ai"), (MINIMAL, "ai")])
    assert ranked[0].text == MINIMAL


def test_embellishment_candidate_loses_despite_low_pattern_score() -> None:
    source = "Their milk is turned into butter and cheese."
    minimal = "Their milk is made into butter and cheese."
    embellished = (
        "The nutritious fluid they produce undergoes processing into "
        "dairy products and edible spreads."
    )
    assert quality._unsupported_new_details(source, embellished)
    assert not quality._unsupported_new_details(source, minimal)
    ranked = quality.rank(source, [(embellished, "ai"), (minimal, "ai")])
    assert ranked[0].text == minimal


def test_appositive_and_connector_inflate_over_edit() -> None:
    base = quality.signals(SOURCE, MINIMAL)
    appositive = quality.signals(
        SOURCE, MINIMAL.replace("A shared document", "A shared document, a central team resource,")
    )
    assert appositive.over_edit_score > base.over_edit_score
    connectors = quality.signals(
        SOURCE,
        "Additionally, remote teams often find it hard to agree on minor decisions. "
        "Moreover, a shared document can also give the whole team one reliable place to look. Furthermore, it helps.",
    )
    assert connectors.over_edit_score > base.over_edit_score


def test_local_ranker_prefers_minimal_tell_fix_over_wholesale_rewrite() -> None:
    source = "Teams utilize shared documents to collaborate."
    minimal = "Teams use shared documents to collaborate."
    aggressive = (
        "People operating remotely employ communal digital records "
        "for cooperative interaction."
    )
    assert ranker.score(source, minimal) > ranker.score(source, aggressive)


def test_rank_pool_local_minimal_tell_fix_competes_and_wins() -> None:
    natural = [
        "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March.",
        "Library loans fell by 18% in one survey of first-year students in 2024.",
        "The rota stayed the same all week despite the extra shifts in the ward.",
        "Our office moved to the fourth floor in April and the old room is now a meeting space.",
        "The committee approved the budget after a long discussion on Monday afternoon.",
        "She signed the letter and sent a copy to the regional office on Friday.",
        "The train arrived late because of heavy rain near the river crossing north.",
        "Students returned the books before the library closed early that evening.",
    ]
    tell = (
        "Furthermore, a shared document can serve as a single source of truth "
        "for the whole team, ensuring that everyone has access to the latest updates."
    )
    tell_fixed = (
        "A shared document can also give the whole team one reliable place "
        "to look for the latest updates."
    )
    source = " ".join(natural + [tell])
    local_minimal = " ".join(natural + [tell_fixed])
    ai_wholesale = " ".join([
        "At 8:30 the nurse begins duty and the shift handover requires 20 minutes for 12 nurses in March.",
        "In a 2024 survey, borrowing from libraries dropped 18% among first-year students.",
        "The schedule remained identical throughout the week even with additional ward shifts.",
        "In April the office relocated to level four, leaving the former room as a departmental meeting area.",
        "Following extensive Monday afternoon deliberation, the committee approved the budget.",
        "On Friday she signed the correspondence and forwarded a copy to the regional office.",
        "Heavy rain near the northern river crossing delayed the train's arrival.",
        "Before the library shut early that evening, students gave back their books.",
        "One shared document provides a dependable central reference that the whole group can trust for the latest updates.",
    ])
    assert quality.change_ratio(source, local_minimal) < 0.10
    ranked = ai._rank_pool(
        source, [(ai_wholesale, "ai"), (local_minimal, "local")], strength="standard"
    )
    assert any(item.provider == "local" for item in ranked)
    assert ranked[0].provider == "local"
    assert ranked[0].text == local_minimal
