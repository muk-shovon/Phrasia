"""HTTP API tests against the real app."""
from __future__ import annotations


def test_health(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_removed_routes_are_gone(client) -> None:
    assert client.get("/api/meta").status_code == 404
    assert client.post("/api/diff", json={"original": "a", "rewritten": "b"}).status_code in {404, 405}
    assert client.get("/api/jobs").status_code == 404
    assert client.get("/api/settings").status_code == 200


def test_humanize_response_shape(client) -> None:
    response = client.post(
        "/api/humanize",
        json={
            "text": "Through digital tools, employees can share updates with their teams.",
            "tone": "casual",
            "strength": "medium",
            "variation": 0,
            "clean_invisible": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "rewritten", "sentences", "diff", "style_check", "report", "audit",
        "meta", "document_id", "version_id",
    }
    assert body["rewritten"]
    assert body["sentences"]
    assert body["meta"]["mode"] == "offline"
    assert body["version_id"] > 0
    assert "segments" in body["diff"]
    check = body["style_check"]
    assert set(check) == {
        "sentences_restructured", "sentences_total", "words_changed_pct",
    }
    assert check["sentences_total"] == 1
    report = body["report"]
    assert set(report) == {
        "found", "fixed", "survived", "sections", "review", "dropped_by_rule", "reason",
        "cut_decisions",
    }
    assert report["found"] == report["fixed"] + report["survived"]
    audit = body["audit"]
    assert set(audit) == {
        "first_rewrite", "final", "held", "next_round_targets",
        "next_round_sentences", "second_round_changes", "sentences",
    }
    assert audit["final"] == body["rewritten"]


def test_humanize_validation(client) -> None:
    assert client.post("/api/humanize", json={"text": ""}).status_code == 422
    assert client.post("/api/humanize", json={"text": "   "}).status_code == 422
    assert client.post("/api/humanize", json={"text": "Hello.", "variation": -1}).status_code == 422


def test_humanize_style_options(client) -> None:
    dashed = "The policy \u2014 announced today \u2014 starts Friday."
    held = client.post(
        "/api/humanize",
        json={"text": dashed, "replace_dashes": False},
    ).json()
    assert held["rewritten"] == dashed

    quoted = "He said \u201cyes\u201d. It could potentially work. The report is high-quality."
    held_quotes = client.post(
        "/api/humanize",
        json={"text": quoted, "straight_quotes": False},
    ).json()
    assert "\u201c" in held_quotes["rewritten"]
    straight = client.post("/api/humanize", json={"text": quoted}).json()
    assert "\u201c" not in straight["rewritten"]


def test_humanize_output_and_history_replay_are_dash_free(client) -> None:
    from backend.db import repository

    dashed = "The policy \u2014 announced today \u2014 starts Friday at 10\u201320 percent."
    body = client.post("/api/humanize", json={"text": dashed}).json()
    assert "\u2014" not in body["rewritten"] and "\u2013" not in body["rewritten"]
    assert all(
        "\u2014" not in sentence.get("text", "") and "\u2013" not in sentence.get("text", "")
        for sentence in body["sentences"]
    )
    assert all(
        "\u2014" not in str(segment.get("rewritten", ""))
        and "\u2014" not in str(segment.get("text", ""))
        for segment in body["diff"]["segments"]
    )

    # An older saved humanized version may still contain a dash. Replaying it
    # from History sanitizes the humanized side but keeps the source exact.
    document_id = repository.create_document("Old draft")
    repository.add_version(document_id, "source", dashed)
    repository.add_version(document_id, "humanized", "The policy \u2014 old output \u2014 starts Friday.")
    listed = next(
        doc for doc in client.get("/api/documents").json()["documents"]
        if doc["id"] == document_id
    )
    assert "\u2014" not in listed["latest_excerpt"]
    detail = client.get(f"/api/documents/{document_id}").json()
    assert "\u2014" in detail["versions"][0]["content"]  # source stays untouched
    assert "\u2014" not in detail["versions"][1]["content"]
    assert "\u2014" not in detail["content"]


def test_export_is_plain_utf8_and_docx(client) -> None:
    txt = client.post("/api/export", json={"text": "Cafe naive resume", "title": "Cafe"})
    assert txt.status_code == 200
    assert txt.content.decode("utf-8") == "Cafe naive resume"
    assert "attachment" in txt.headers["content-disposition"]

    docx = client.post("/api/export/docx", json={"text": "Hello world.", "title": "Hello"})
    assert docx.status_code == 200
    assert docx.content[:2] == b"PK"


def test_reference_library_and_plagiarism(client) -> None:
    reference = (
        "Remote work changed how teams communicate. Managers traded hallway chats "
        "for written updates, which exposed missing context. The best teams wrote "
        "more, not less, and made decisions visible to everyone who was not in the room."
    )
    created = client.post("/api/plagiarism/references", json={"title": "Earlier essay", "text": reference})
    assert created.status_code == 201
    reference_id = created.json()["id"]
    assert client.get("/api/plagiarism/references").json()["references"][0]["title"] == "Earlier essay"

    report = client.post("/api/plagiarism/check", json={"text": reference}).json()
    assert report["local_only"] is True
    assert report["coverage_percent"] >= 50
    assert report["matches"]
    assert "web" not in report

    assert client.delete(f"/api/plagiarism/references/{reference_id}").status_code == 200
    assert client.delete(f"/api/plagiarism/references/{reference_id}").status_code == 404


def test_detector_is_a_pattern_signal(client) -> None:
    response = client.post("/api/detector/check", json={"text": "Furthermore, this is a great question."})
    assert response.status_code == 200
    body = response.json()
    assert "not proof of authorship" in body["disclaimer"].lower()
    assert isinstance(body["patterns"], list)
    signal = body["style_signal"]
    assert 0.0 < signal["p_ai"] < 1.0
    assert "likelihood of AI-like style" in signal["headline"]
    assert "passed" not in signal and "verdict" not in signal


def test_unknown_api_path_is_404(client) -> None:
    assert client.get("/api/does-not-exist").status_code == 404
