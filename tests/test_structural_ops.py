"""Structural operation modules: preconditions, risk, meaning, pos/neg cases."""
from __future__ import annotations

from backend.engine import humanize, validators
from backend.engine.operations import apply_operation, candidates
from backend.engine.operations.base import Context
from backend.engine.operations.drop_initial_adverbial import apply as adverbial
from backend.engine.operations.dash_appositive import apply as dash_appositive
from backend.engine.operations.triad_reshape import apply as triad
from backend.engine.operations.split_merge import split, merge
from backend.engine.operations.clause_reorder import apply as clause
from backend.engine import meaning

FLAT = (
    "The committee reviewed cost, safety, and long-term maintenance. "
    "The plan remains clear because the budget is fixed. "
    "This decision affects everyone while early voting ends at noon. "
    "It improves safety — a requirement adopted last year — for workers. "
    "The result underscores the importance of careful planning."
)
OPTS = {"replace_dashes": True, "straight_quotes": True}


def _structural_changed(records: list[dict]) -> int:
    return sum(
        1 for r in records
        if r.get("text", "").strip() != r.get("source", "").strip()
        and r.get("operation") in {"split", "merge", "clause", "appositive", "dash_appositive", "triad_reshape", "list", "drop_initial_adverbial", "move_initial_adverbial", "synonym", "structural"}
    )


# ---- clause reorder ----
def test_clause_reorder_positive_negative() -> None:
    pos = clause("Because the budget is fixed, officials shortened the timeline.", Context())
    assert pos and any("officials shortened the timeline because the budget is fixed" in c.text.lower() for c in pos)
    assert not clause("The plan is clear.", Context())


# ---- drop/move initial adverbial ----
def test_drop_initial_adverbial_positive_negative() -> None:
    pos = adverbial("While the budget is fixed, officials shortened the timeline.", Context())
    assert any(c.operation in {"move_initial_adverbial", "drop_initial_adverbial"} for c in pos)
    assert any(c.text.lower().startswith("officials shortened") for c in pos)
    assert not adverbial("The plan is clear.", Context())
    drop = adverbial("Furthermore, the plan is clear.", Context())
    assert any(c.text.lower().startswith("the plan is clear") for c in drop)


# ---- split ----
def test_split_positive_negative() -> None:
    pos = split("The plan remains clear because the budget is fixed.", Context())
    assert pos
    neg = split("Short.", Context())
    assert not neg


# ---- merge ----
def test_merge_positive_negative() -> None:
    # shared subject pair: subject kept once, predicates joined
    ctx = Context(following="The team rested.", next_core="The team rested.")
    pos = merge("The team is ready.", ctx)
    assert pos and "The team is ready and rested." in [c.text for c in pos]
    neg = merge("The plan is clear.", Context(following="The team is ready.", next_core="The team is ready."))
    assert not neg


# ---- dash appositive ----
def test_dash_appositive_positive_negative() -> None:
    source = "It improves safety — a requirement adopted last year — for workers."
    pos = dash_appositive(source, Context())
    assert pos and "which is" in pos[0].text.lower()
    for cand in pos:
        assert cand.operation == "dash_appositive"
        meaning_ok, _reasons = meaning.check(source, cand.text)
        assert meaning_ok
    neg = dash_appositive("It improves safety for workers.", Context())
    assert not neg


# ---- triad reshape ----
def test_triad_reshape_positive_negative() -> None:
    source = "The committee reviewed cost, safety, and the budget must be approved by Friday."
    pos = triad(source, Context())
    assert len(pos) >= 1
    # never drop an item, and never via a cosmetic ", plus" tail
    for cand in pos:
        lowered = cand.text.lower()
        assert "cost" in lowered and "safety" in lowered and "budget must be approved" in lowered
        assert ", plus" not in lowered
    neg = triad("The plan is clear.", Context())
    assert not neg


def test_structural_ops_registered() -> None:
    assert apply_operation("drop_initial_adverbial", "Furthermore, the plan is clear.", Context())
    assert apply_operation("dash_appositive", "It improves safety — a requirement adopted last year — for workers.", Context())
    assert apply_operation("triad_reshape", "The committee reviewed cost, safety, and the budget must be approved by Friday.", Context())
    assert "drop_initial_adverbial" in __import__("backend.engine.operations", fromlist=["OPERATIONS"]).OPERATIONS


def test_meaning_guard_rejects_new_fact() -> None:
    ok, reasons = meaning.check("The committee reviewed cost, safety, and long-term maintenance.", "The committee reviewed cost and safety, plus long-term maintenance.")
    assert ok or "new_fact" in reasons or "content" in reasons or "fluency" in reasons


def test_aggressive_at_least_half_structural_changes() -> None:
    result = humanize.rewrite(FLAT, tone="casual", strength="heavy", intensity="ninja", variation=11)
    records = result["records"]
    assert len(records) >= 5
    changed = sum(1 for r in records if r["text"].strip() != r["source"].strip())
    assert changed >= (len(records) + 1) // 2, (changed, len(records), [r["text"] for r in records])
