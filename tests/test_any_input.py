"""STEP 4: unseen inputs of many shapes must not crash or lose facts."""
from __future__ import annotations

import pytest

from backend.core import humanizer
from backend.engine import humanize, sentences, validators

EMAIL = (
    "Subject: Ward rota for March\n\nHi Sana,\n\n"
    "I hope you are well. Furthermore, I wanted to leverage the shared calendar "
    "to streamline the March rota. Moreover, the duty nurse starts at 8:30 and "
    "the handover takes 20 minutes. Please confirm by Friday. Kind regards, Tom"
)
ESSAY = (
    "Reading habits among first-year students changed quickly after 2020. "
    "Furthermore, many students leverage phones to read notes between lectures. "
    "Moreover, library loans fell by 18% in one survey. "
    "It is crucial to teach students to check sources before quoting them."
)
CASUAL = "hey, btw the bus was late again. i'm getting food at six, don't wait up."
TECHNICAL = (
    "Run `pytest -q` before pushing. "
    "Furthermore, the endpoint at https://example.org/health returns 200 in 18 ms. "
    "Moreover, the parser does not delete files in /tmp/inbox."
)
BULLETS = (
    "- Check the rota for March\n"
    "- Leverage the shared calendar for 12 nurses\n"
    "- Furthermore, confirm swaps by 17:00\n"
    "- Call Sana"
)
HEADINGS = (
    "# Ward Notes\n\n## March Rota\n\n"
    "The team will leverage the shared calendar. Furthermore, nurses start at 8:30.\n\n"
    "## Handover\n\nSana confirms swaps by 17:00."
)
SHORT = "It is important to note that the plan works."
HUMAN = (
    "I took the bus home because my bike had a flat tyre. "
    "Mum rang at six and asked if I wanted tea. "
    "I said yes and got home by half past six."
)
BANGLA = (
    "à¦†à¦®à¦¿ à¦†à¦œ à¦¸à¦•à¦¾à¦²à§‡ à¦¬à¦¾à¦œà¦¾à¦°à§‡ à¦—à¦¿à¦¯à¦¼à§‡à¦›à¦¿à¦²à¦¾à¦®à¥¤ "
    "The market opens at 7:30 and the fishwives close at noon. "
    "Furthermore, Sana buys rice there every Monday."
)


def _rewrite(text: str) -> str:
    return humanize.rewrite(
        text, tone="casual", strength="medium", intensity="medium", variation=0
    )["text"]


def _grammar_ok(text: str) -> bool:
    return all(validators.grammar_sanity(part) for part in sentences.texts(text))


def test_email_keeps_names_times_and_plain_words() -> None:
    output = _rewrite(EMAIL)
    for anchor in ("Sana", "8:30", "20 minutes", "Friday", "Tom", "March"):
        assert anchor in output, output
    assert "leverage" not in output.lower()
    assert "Furthermore" not in output
    assert "Moreover" not in output


def test_essay_keeps_numbers_and_drops_stock_openers() -> None:
    output = _rewrite(ESSAY)
    assert "2020" in output
    assert "18%" in output
    assert "Furthermore" not in output
    assert "Moreover" not in output
    assert _grammar_ok(output)


def test_casual_text_is_held_unchanged() -> None:
    assert _rewrite(CASUAL) == CASUAL


def test_technical_text_keeps_code_url_and_negation() -> None:
    output = _rewrite(TECHNICAL)
    assert "`pytest -q`" in output
    assert "https://example.org/health" in output
    assert "200" in output
    assert "18 ms" in output
    assert "does not delete files in /tmp/inbox" in output
    assert _grammar_ok(output)


def test_bullet_list_keeps_lines_and_facts() -> None:
    output = _rewrite(BULLETS)
    lines = [line for line in output.splitlines() if line.strip()]
    assert len(lines) == 4, output
    assert "March" in output
    assert "12 nurses" in output
    assert "17:00" in output
    assert "Sana" in output
    assert "leverage" not in output.lower()


def test_headings_are_kept_and_body_is_rewritten() -> None:
    output = _rewrite(HEADINGS)
    assert "# Ward" in output
    assert "## March Rota" in output
    assert "## Handover" in output
    assert "leverage" not in output.lower()
    assert "8:30" in output
    assert "17:00" in output


def test_very_short_input() -> None:
    assert _rewrite(SHORT) == "The plan works."


def test_human_written_text_barely_changes() -> None:
    output = _rewrite(HUMAN)
    source_words = HUMAN.lower().replace(".", " ").split()
    output_words = output.lower().replace(".", " ").split()
    overlap = len(set(source_words) & set(output_words))
    assert overlap / max(len(set(source_words)), 1) >= 0.9, output
    assert _grammar_ok(output)


def test_mixed_bangla_english_keeps_bangla_exact() -> None:
    output = _rewrite(BANGLA)
    assert "à¦†à¦®à¦¿ à¦†à¦œ à¦¸à¦•à¦¾à¦²à§‡ à¦¬à¦¾à¦œà¦¾à¦°à§‡ à¦—à¦¿à¦¯à¦¼à§‡à¦›à¦¿à¦²à¦¾à¦®à¥¤" in output
    assert "7:30" in output
    assert "Monday" in output
    assert "Furthermore" not in output


def test_1500_word_input() -> None:
    source = " ".join(
        f"Sentence {i} mentions ward {i % 7} and {i} charts for March."
        for i in range(1, 151)
    )
    assert len(source.split()) == 1500
    output = _rewrite(source)
    assert "Sentence 150" in output or "150 charts" in output
    assert "March" in output
    assert len(output.split()) >= 1400


def test_empty_input_is_a_clear_error_not_a_crash() -> None:
    with pytest.raises(ValueError, match="Text is empty"):
        humanizer.humanize("")
    with pytest.raises(ValueError, match="Text is empty"):
        humanizer.humanize("   \n  ")


def test_over_limit_input_is_a_clear_error_not_a_crash() -> None:
    with pytest.raises(ValueError, match="5000 words"):
        humanizer.humanize(" ".join(["word"] * 5001))


def test_api_empty_and_over_limit_return_clear_messages(client) -> None:
    over = client.post(
        "/api/humanize", json={"text": " ".join(["word"] * 5001)}
    )
    assert over.status_code == 422
    assert "5000 words" in over.text

    blank = client.post("/api/humanize", json={"text": "   "})
    assert blank.status_code == 422
    assert "Text is empty" in blank.text
