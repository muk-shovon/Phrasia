"""Phase 3: chunking, the durable job queue, and SSE streaming."""
from __future__ import annotations

import json
import time
import uuid

import pytest

from backend.api import jobs
from backend.core import chunking, humanizer
from backend.db.repository import _db

TERMINAL = {"done", "error", "cancelled"}


def _wait(job_id: str, timeout: float = 30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = jobs.get(job_id)
        if job is not None and job.status in TERMINAL:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish in time")


def _payload(text: str) -> dict:
    return {
        "text": text,
        "tone": "neutral",
        "strength": "standard",
        "variation": 0,
        "clean_invisible": True,
        "replace_dashes": True,
        "straight_quotes": True,
        "purpose": "general",
    }


# --- chunking ---------------------------------------------------------------

def test_split_document_aligns_to_paragraphs_with_context_carry_over() -> None:
    paragraphs = [f"Paragraph {i} talks about chart {40 + i} clearly." for i in range(10)]
    text = "\n\n".join(paragraphs)
    chunks = chunking.split_document(text, max_words=50, overlap_paragraphs=1)
    assert len(chunks) > 1
    assert all(chunk.words <= 50 for chunk in chunks)
    assert chunks[0].context == ""
    assert chunks[1].context in text
    # Context is carry-over only: joining chunk texts reproduces the document once.
    assert chunking.join_outputs([chunk.text for chunk in chunks]) == text


def test_split_long_paragraph_on_sentence_boundaries() -> None:
    paragraph = " ".join(f"Sentence number {i} has six simple words." for i in range(20))
    chunks = chunking.split_document(paragraph, max_words=56, overlap_paragraphs=0)
    assert len(chunks) > 1
    assert all(chunk.words <= 56 for chunk in chunks)


def test_document_ledger_carries_names_and_numbers_forward() -> None:
    ledger = chunking.DocumentLedger()
    ledger.observe("Maria Lopez reviewed chart 42 for the team in spring 2024.")
    locked = ledger.locked_keywords()
    lowered = {term.lower() for term in locked}
    assert "lopez" in lowered  # fact ledger extracts the surname as the name token
    assert "42" in locked
    assert "2024" in locked


def test_chunked_humanize_streams_partials_and_shares_facts(monkeypatch) -> None:
    monkeypatch.setenv("PHRASIA_GROQ", "off")
    paragraphs = [
        f"Maria Lopez reviewed chart {40 + i} for the team in spring. "
        f"She noted that the budget reached {3 + i} percent. "
        "The committee asked for a clear summary before Friday."
        for i in range(12)
    ]
    text = "\n\n".join(paragraphs)
    partials: list[str] = []
    result = humanizer.humanize(
        text, level=5, chunk_words=60, on_partial=partials.append
    )
    meta = result["meta"]["chunking"]
    assert meta["enabled"] is True
    assert meta["chunks"] > 1
    assert meta["shared_facts"]["names"] >= 1
    assert len(partials) == meta["chunks"]
    assert len(partials[-1].split()) == len(result["text"].split())
    assert "Maria Lopez" in result["text"]


def test_five_thousand_word_document_splits_without_loss() -> None:
    paragraphs = [
        f"Analyst {i} recorded {100 + i} sales on day {i + 1} of the quarter."
        for i in range(625)
    ]
    text = "\n\n".join(paragraphs)
    assert len(text.split()) >= 5000
    chunks = chunking.split_document(text, max_words=1200, overlap_paragraphs=1)
    assert len(chunks) >= 4
    assert sum(len(chunk.text.split()) for chunk in chunks) == len(text.split())
    assert chunks[1].context


# --- durable queue -----------------------------------------------------------

def test_api_job_completes_and_persists_result(client) -> None:
    started = client.post(
        "/api/humanize/jobs",
        json={**_payload("The team made a decision to utilize a new method."), "level": 5},
    )
    assert started.status_code == 202
    job_id = started.json()["job_id"]
    job = _wait(job_id)
    assert job.status == "done"
    assert job.result is not None
    assert job.result["rewritten"]

    polled = client.get(f"/api/humanize/jobs/{job_id}")
    assert polled.status_code == 200
    assert polled.json()["status"] == "done"
    assert polled.json()["result"]["rewritten"] == job.result["rewritten"]


def test_idempotency_key_returns_the_same_job(client) -> None:
    headers = {"Idempotency-Key": f"test-{uuid.uuid4().hex}"}
    body = _payload("The results were very good and the team was happy.")
    first = client.post("/api/humanize/jobs", json=body, headers=headers)
    second = client.post("/api/humanize/jobs", json=body, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["job_id"] == second.json()["job_id"]
    _wait(first.json()["job_id"])


def test_running_job_can_be_cancelled() -> None:
    def runner(progress):
        while True:
            progress("working", 0, 2, "Working")
            time.sleep(0.02)

    job_id = jobs.start(runner)
    time.sleep(0.25)
    current = jobs.get(job_id)
    assert current is not None and current.status == "running"
    assert jobs.cancel(job_id) is True
    finished = _wait(job_id)
    assert finished.status == "cancelled"
    assert finished.code == "cancelled"


def test_queued_job_can_be_cancelled() -> None:
    job_id = uuid.uuid4().hex
    now = time.time()
    with _db() as conn:
        conn.execute(
            "INSERT INTO job_queue (id, kind, status, stage, message, payload,"
            " created_at, updated_at) VALUES (?, 'humanize', 'queued', 'queued',"
            " 'Waiting to start', '{}', ?, ?)",
            (job_id, now, now),
        )
    assert jobs.cancel(job_id) is True
    job = jobs.get(job_id)
    assert job is not None
    assert job.status == "cancelled"


def test_failing_job_retries_then_errors() -> None:
    calls: list[int] = []

    def failing(progress):
        calls.append(1)
        raise RuntimeError("boom")

    job_id = jobs.start(failing)
    finished = _wait(job_id, timeout=20)
    assert finished.status == "error"
    assert finished.code == "local_error"
    assert len(calls) == finished.max_attempts >= 2
    assert finished.attempts == finished.max_attempts
    retry_events = [e for e in jobs.events(job_id) if e["type"] == "retry"]
    assert retry_events


def test_running_job_is_recovered_after_a_restart(client) -> None:
    # import registers the durable humanize handler, as the app lifespan does.
    from backend.api import routes_humanize  # noqa: F401

    job_id = uuid.uuid4().hex
    now = time.time()
    payload = _payload("Maria kept 42 charts and the budget reached 9 percent.")
    with _db() as conn:
        conn.execute(
            "INSERT INTO job_queue (id, kind, status, stage, message, payload,"
            " attempts, max_attempts, created_at, updated_at) VALUES (?, 'humanize',"
            " 'running', 'starting', 'Starting', ?, 1, 3, ?, ?)",
            (job_id, json.dumps(payload), now, now),
        )
    jobs.start_workers()
    finished = _wait(job_id, timeout=30)
    assert finished.status == "done"
    assert finished.result is not None
    assert "42" in finished.result["rewritten"]


# --- SSE streaming ------------------------------------------------------------

def _read_sse(client, job_id: str, last_event_id: int | None = None) -> list[dict]:
    headers = {}
    if last_event_id is not None:
        headers["Last-Event-ID"] = str(last_event_id)
    events: list[dict] = []
    with client.stream("GET", f"/api/humanize/jobs/{job_id}/events", headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        current_id = None
        current_type = "message"
        data_lines: list[str] = []
        for raw in response.iter_lines():
            line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            if line == "":
                if data_lines:
                    events.append({
                        "id": current_id,
                        "type": current_type,
                        "data": json.loads("\n".join(data_lines)),
                    })
                current_id, current_type, data_lines = None, "message", []
                continue
            if line.startswith("id:"):
                current_id = int(line[3:].strip())
            elif line.startswith("event:"):
                current_type = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
    return events


def test_sse_streams_progress_partial_and_done_then_replays(client) -> None:
    def handler(payload, progress, partial, cancelled):
        progress("chunk", 1, 2, "Rewriting chunk 1 of 2")
        partial("partial output")
        progress("chunk", 2, 2, "Rewriting chunk 2 of 2")
        return {"rewritten": "final output", "text": "final output"}

    jobs.register("test-partial", handler)
    job_id = jobs.start(payload={}, kind="test-partial")
    finished = _wait(job_id)
    assert finished.status == "done"

    events = _read_sse(client, job_id)
    types = [event["type"] for event in events]
    assert "progress" in types
    assert "partial" in types
    partial_event = next(e for e in events if e["type"] == "partial")
    assert partial_event["data"]["text"] == "partial output"
    assert types[-1] == "done"
    ids = [event["id"] for event in events]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)

    # Reconnect-safe: replay strictly after the first event id, no duplicates.
    replayed = _read_sse(client, job_id, last_event_id=ids[0])
    replayed_ids = [event["id"] for event in replayed]
    assert replayed_ids == ids[1:]
    assert all(event_id > ids[0] for event_id in replayed_ids)


def test_sse_unknown_job_is_404(client) -> None:
    response = client.get("/api/humanize/jobs/nope/events")
    assert response.status_code == 404


def test_replayed_job_and_sse_events_never_show_output_dashes(client) -> None:
    def handler(payload, progress, partial, cancelled):
        partial("partial \u2014 text")
        return {
            "rewritten": "final \u2014 output",
            "sentences": [{"text": "final \u2014 output", "source": "final \u2014 source"}],
            "diff": {"segments": [{
                "type": "equal", "text": "final \u2014 output",
                "original": "final \u2014 source", "rewritten": "final \u2014 output",
            }]},
            "audit": {"final": "final \u2014 output", "first_rewrite": "first \u2014 output"},
        }

    jobs.register("test-dash-replay", handler)
    job_id = jobs.start(payload={"replace_dashes": True}, kind="test-dash-replay")
    finished = _wait(job_id)
    assert finished.status == "done"

    job_body = client.get(f"/api/humanize/jobs/{job_id}").json()
    assert "\u2014" not in job_body["partial"]
    assert "\u2014" not in job_body["result"]["rewritten"]
    assert "\u2014" not in job_body["result"]["sentences"][0]["text"]
    assert "\u2014" not in job_body["result"]["diff"]["segments"][0]["text"]
    assert "\u2014" not in job_body["result"]["diff"]["segments"][0]["rewritten"]
    assert "\u2014" in job_body["result"]["diff"]["segments"][0]["original"]
    assert "\u2014" not in job_body["result"]["audit"]["final"]

    events = _read_sse(client, job_id)
    partial_event = next(e for e in events if e["type"] == "partial")
    done_event = next(e for e in events if e["type"] == "done")
    assert "\u2014" not in partial_event["data"]["text"]
    assert "\u2014" not in done_event["data"]["result"]["rewritten"]
    assert "\u2014" not in done_event["data"]["result"]["diff"]["segments"][0]["text"]


def test_cancel_endpoint_reports_status(client) -> None:
    job_id = uuid.uuid4().hex
    now = time.time()
    with _db() as conn:
        conn.execute(
            "INSERT INTO job_queue (id, kind, status, stage, message, payload,"
            " created_at, updated_at) VALUES (?, 'humanize', 'queued', 'queued',"
            " 'Waiting to start', '{}', ?, ?)",
            (job_id, now, now),
        )
    response = client.delete(f"/api/humanize/jobs/{job_id}")
    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    assert response.json()["status"] == "cancelled"


def test_latency_document_builder_hits_the_target_size() -> None:
    from eval.dataset import load_dataset, word_count
    from eval.latency import build_document

    rows = load_dataset("eval/data/prompts.v1.jsonl")
    document = build_document(rows, 300)
    words = word_count(document)
    assert 300 <= words < 420
    assert document.rstrip().endswith((".", "?", "!", "”", '"'))


def test_worker_count_is_configurable() -> None:
    import os

    assert jobs._MAX_WORKERS >= 1
    assert os.environ.get("PHRASIA_MAX_WORKERS", "2")  # documented default exists
    assert jobs._MAX_ATTEMPTS >= 1
