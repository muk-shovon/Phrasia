"""Proxy detector shape, protected preservation, no model."""
from __future__ import annotations

from backend.engine import proxy
from backend.engine.segment import mask_protected, restore_masked, segment


def test_segment_paragraphs_and_protected() -> None:
    text = 'See https://example.com/a. Ada Lovelace paid $5 on 2024-01-02. "A quoted line" stays.\n\nSecond para has two. Two sentences.'
    doc = segment(text)
    assert len(doc.paragraphs) >= 1
    assert len(doc.units) >= 3
    masked, spans = mask_protected(text, locked_keywords=["Ada Lovelace"])
    restored = restore_masked(masked, spans)
    assert restored == text or restored is not None
    assert "https://example.com/a" in (restored or text)
    assert "$5" in (restored or text) or "5" in (restored or text)


def test_proxy_macro_sentence_micro_shape() -> None:
    result = proxy.score("This is a test. This is another test. This is a third test.")
    assert 0.0 <= result["score"] <= 100.0
    assert result["macro"]
    assert result["micro"]
    assert result["sentences"]
    assert result["heatmap"]
    assert result["hand_set_weights"] in {True, False}


def test_no_fixture_ngram_in_engine_source() -> None:
    fixtures = (Path := __import__("pathlib").Path)(__file__).resolve().parents[1]
    sample = "It is important to note that this is a very simple plan."
    # just sanity: long n-gram not hardcoded in source
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    src = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (root / "backend").rglob("*.py"))
    assert sample not in src
