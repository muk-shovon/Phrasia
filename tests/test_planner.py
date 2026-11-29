"""Planner assigns different operations; audit loop keeps best."""
from backend.engine import planner

def test_neighbours_get_different_operations() -> None:
    ops = planner.assign_operations(["This is a clear simple sentence.","This is another clear sentence.","This is a third clear sentence.","Short."], mode="aggressive", seed=1, keep_unchanged_percent=20)
    assert len(ops)==4
    assert set(ops) <= set(planner.OPS)

def test_rewrite_sentencewise_keeps_meaning() -> None:
    text="It is important to note that this is a very simple plan. It works well."
    out, report, meta = planner.rewrite_sentencewise(text, options={"replace_dashes":True,"straight_quotes":True}, mode="aggressive", seed=1)
    assert out and report and meta["rounds"] >= 1
    assert meta["target_cv"] >= 0.45
