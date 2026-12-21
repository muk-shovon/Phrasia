"""Operation registry. The planner only emits these operations."""
from __future__ import annotations

from backend.engine.operations.base import Candidate, Context
from backend.engine.operations import (
    appositive, clause_reorder, cut_empty_filler, dash_appositive, drop_initial_adverbial,
    front_phrase, generic, keep, list_reshaping, opener, participial, plain_writing,
    repeated_opening, shallow_ing, split_merge, split_participial, split_restrictive,
    synonym, triad_reshape,
)

OPERATIONS = (
    "generic", "synonym", "clause", "appositive", "participial",
    "split", "split_participial", "split_restrictive", "merge", "list", "opening",
    "plain_writing", "keep",
    "cut_empty_filler", "drop_initial_adverbial", "move_initial_adverbial",
    "dash_appositive", "triad_reshape", "repeated_opening", "shallow_ing",
    "front_phrase",
)

# Legacy names map onto the current operation set.
ALIASES = {
    "synonym": "synonym",
    "clause_reorder": "clause",
    "appositive": "appositive",
    "participial": "participial",
    "split": "split",
    "split_participial": "split_participial",
    "merge": "merge",
    "list_reshaping": "list",
    "triad_reshape": "triad_reshape",
    "drop_initial_adverbial": "drop_initial_adverbial",
    "move_initial_adverbial": "move_initial_adverbial",
    "dash_appositive": "dash_appositive",
    "opening": "opening",
    "opener": "opening",
    "repeated_opening": "repeated_opening",
    "vary_opening": "repeated_opening",
    "shallow_ing": "shallow_ing",
    "plain_writing": "plain_writing",
    "keep": "keep",
    "nearly_unchanged": "keep",
    "generic": "generic",
    "cut_empty_filler": "cut_empty_filler",
    "cut": "cut_empty_filler",
    "punchy": "plain_writing",
    "shorter": "plain_writing",
}


def apply_operation(name: str, text: str, context: Context | None = None) -> list[Candidate]:
    ctx = context or Context()
    op = ALIASES.get(name, name)
    if op == "keep":
        return keep.apply(text, ctx)
    if op == "generic":
        return generic.apply(text, ctx)
    if op == "synonym":
        return synonym.apply(text, ctx)
    if op == "clause":
        return clause_reorder.apply(text, ctx)
    if op == "appositive":
        return appositive.apply(text, ctx)
    if op == "participial":
        return participial.apply(text, ctx)
    if op == "split":
        return split_merge.split(text, ctx)
    if op == "split_participial":
        return split_participial.apply(text, ctx)
    if op == "split_restrictive":
        return split_restrictive.apply(text, ctx)
    if op == "front_phrase":
        return front_phrase.apply(text, ctx)
    if op == "merge":
        return split_merge.merge(text, ctx)
    if op == "list":
        return list_reshaping.apply(text, ctx)
    if op in {"drop_initial_adverbial", "move_initial_adverbial"}:
        return drop_initial_adverbial.apply(text, ctx)
    if op == "dash_appositive":
        return dash_appositive.apply(text, ctx)
    if op == "triad_reshape":
        return triad_reshape.apply(text, ctx)
    if op == "opening":
        return opener.apply(text, ctx)
    if op == "repeated_opening":
        return repeated_opening.apply(text, ctx)
    if op == "shallow_ing":
        return shallow_ing.apply(text, ctx)
    if op == "plain_writing":
        return plain_writing.apply(text, ctx)
    if op == "cut_empty_filler":
        return cut_empty_filler.apply(text, ctx)
    return []


def candidates(text: str, context: Context | None = None) -> list[Candidate]:
    """All safe operations, including generic patterns, for a sentence."""
    ctx = context or Context()
    out: list[Candidate] = []
    for op in ("generic", "synonym", "clause", "appositive", "participial",
               "split", "split_participial", "split_restrictive", "merge", "list", "opening",
               "plain_writing", "cut_empty_filler", "drop_initial_adverbial",
               "move_initial_adverbial", "dash_appositive", "triad_reshape",
               "repeated_opening", "shallow_ing", "front_phrase"):
        out.extend(apply_operation(op, text, ctx))
    return out
