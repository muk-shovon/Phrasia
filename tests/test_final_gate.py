"""Hard final changed-coverage gate at the API boundary (backend code)."""
from __future__ import annotations

import pytest

from backend.core import ai, groq, humanizer

SOURCE = (
    "The library opens on Sundays. "
    "Students return their books before the desk closes at six. "
    "The reading room stays quiet after lunch."
)
FULL = (
    "On Sundays, the library opens. "
    "Before the desk closes at six, students return their books. "
    "After lunch, the reading room stays quiet."
)
PARTIAL = (
    "On Sundays, the library opens. "
    "Students return their books before the desk closes at six. "
    "The reading room stays quiet after lunch."
)


def test_gate_rejects_partial_coverage_with_diagnostics() -> None:
    diag = ai.final_changed_gate(SOURCE, PARTIAL)
    assert diag["passed"] is False
    assert diag["eligible"] == 3
    assert diag["changed"] == 1
    assert len(diag["unchanged"]) == 2  # type: ignore[arg-type]


def test_gate_accepts_full_coverage() -> None:
    diag = ai.final_changed_gate(SOURCE, FULL)
    assert diag["passed"] is True
    assert diag["eligible"] == 3 and diag["changed"] == 3


def test_cosmetic_sentence_is_regenerated_by_leftover_pass() -> None:
    source = (
        "The library opens on Sundays. "
        "It gives us milk, which is a nourishing food."
    )
    cosmetic = (
        "On Sundays, the library opens. "
        "It provides milk, which is a nourishing food."
    )
    restructured = "Cows produce nourishing milk for us."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        if "Rewrite each sentence below" in user:
            return f"<p>{restructured}</p>"
        return f"<p>{cosmetic}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=lambda paragraph: paragraph
    )
    assert done == 1 and fb == []
    assert restructured in out
    assert "provides milk" not in out
    assert ai.final_changed_gate(source, out)["passed"]


def test_assembly_combines_best_sentences_from_candidates() -> None:
    source = (
        "The library opens on Sundays. "
        "It gives us milk, which is a nourishing food."
    )
    cand_a = "On Sundays, the library opens. It gives us milk, which is a nourishing food."
    cand_b = "The library opens on Sundays. Cows produce nourishing milk for us."
    assembled = ai._assemble_best_sentences(source, [cand_a, cand_b])
    assert assembled == "On Sundays, the library opens. Cows produce nourishing milk for us."
    assert ai.final_changed_gate(source, assembled)["passed"]


def test_gate_rejects_deletion_only_fake_change() -> None:
    source = "The cow is a very useful domestic animal. It has four legs and a long tail."
    candidate = "The cow is a useful domestic animal. It has four legs and a long tail."
    diag = ai.final_changed_gate(source, candidate)
    assert diag["passed"] is False
    assert diag["changed"] == 0


def test_gate_rejects_also_insertion_as_only_change() -> None:
    source = "The inn is quiet. It may be brown."
    candidate = "The inn is quiet. Also, it may be brown."
    diag = ai.final_changed_gate(source, candidate)
    assert diag["passed"] is False


def test_gate_rejects_weak_deletion_of_nourishing() -> None:
    source = "It gives us milk, which is a nourishing food."
    weak = "It gives us milk, which is a food."
    diag = ai.final_changed_gate(source, weak)
    assert diag["passed"] is False


def test_protected_only_sentence_is_exempt() -> None:
    source = "Use `$A$1`."
    diag = ai.final_changed_gate(source, source)
    assert diag["eligible"] == 0
    assert diag["passed"] is True
    assert diag["protected_spans"] >= 1


def test_job_surfaces_gate_message_instead_of_generic_local_error() -> None:
    import time

    from fastapi import HTTPException

    from backend.api import jobs

    def runner(progress):
        raise HTTPException(
            status_code=422,
            detail={"error": {
                "code": "invalid_input",
                "message": "Humanization could not produce a valid changed result; please retry",
            }},
        )

    job_id = jobs.start(runner)
    job = None
    for _ in range(100):
        job = jobs.get(job_id)
        if job is not None and job.status == "error":
            break
        time.sleep(0.05)
    assert job is not None and job.status == "error"
    assert job.error == "Humanization could not produce a valid changed result; please retry"
    assert job.code == "invalid_input"


def test_humanize_raises_controlled_error_on_partial_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(groq, "configured", lambda: True)
    monkeypatch.setattr(
        ai, "rewrite_document",
        lambda text, **kwargs: (text, 1, [], []),
    )
    with pytest.raises(ValueError, match="could not produce a valid changed result"):
        humanizer.humanize(SOURCE)


def test_humanize_success_carries_coverage_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(groq, "configured", lambda: True)
    monkeypatch.setattr(
        ai, "rewrite_document",
        lambda text, **kwargs: (FULL, 1, [], []),
    )
    result = humanizer.humanize(SOURCE)
    coverage = result["meta"]["changed_coverage"]
    assert coverage["passed"] is True
    assert coverage["eligible"] == 3
    assert coverage["changed"] == 3
    assert coverage["protected_spans"] == 0
    assert result["meta"]["ai_mode"] == "groq"
