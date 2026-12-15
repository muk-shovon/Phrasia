"""The diagnostic trace CLI works without network or a model."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "The policy, which is announced today, starts Friday."


def test_trace_cli_returns_json_candidates_and_reasons() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "backend.engine.trace", SOURCE],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert set(payload) == {"sentences", "top_reject_reasons"}
    row = payload["sentences"][0]
    assert row["sentence"] == SOURCE
    assert any(
        candidate["operation"] == "split_participial"
        and candidate["candidate"] == "The policy starts Friday. It is announced today."
        for candidate in row["candidates_tried"]
    )
    assert isinstance(payload["top_reject_reasons"], list)
