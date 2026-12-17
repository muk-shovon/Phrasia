"""Versioned JSONL dataset loading and validation."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable

from eval.config import ROOT, resolve_path

REQUIRED = ("id", "text", "source_type", "domain", "length_bucket", "split", "notes")
SOURCE_TYPES = {"human", "ai"}
LENGTH_BUCKETS = {"short", "medium", "long"}
SPLITS = {"dev", "heldout"}
MAX_WORDS = 5000  # the product's per-request cap
_WORD = re.compile(r"[A-Za-z0-9']+")


def word_count(text: str) -> int:
    return len(_WORD.findall(text or ""))


def load_dataset(path: str | Path) -> list[dict[str, Any]]:
    file = resolve_path(path)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    with file.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{file}:{number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{file}:{number}: expected a JSON object")
            missing = [key for key in REQUIRED if key not in row]
            if missing:
                raise ValueError(f"{file}:{number}: missing {', '.join(missing)}")
            entry_id = str(row["id"]).strip()
            if not entry_id:
                raise ValueError(f"{file}:{number}: empty id")
            if entry_id in seen:
                raise ValueError(f"{file}:{number}: duplicate id {entry_id!r}")
            seen.add(entry_id)
            if row["source_type"] not in SOURCE_TYPES:
                raise ValueError(f"{file}:{number}: source_type must be human or ai")
            if row["length_bucket"] not in LENGTH_BUCKETS:
                raise ValueError(f"{file}:{number}: invalid length_bucket")
            if row["split"] not in SPLITS:
                raise ValueError(f"{file}:{number}: split must be dev or heldout")
            text = " ".join(str(row["text"]).split())
            if not text:
                raise ValueError(f"{file}:{number}: empty text")
            if word_count(text) > MAX_WORDS:
                raise ValueError(
                    f"{file}:{number}: {word_count(text)} words exceeds {MAX_WORDS}"
                )
            row["text"] = text
            row["word_count"] = word_count(text)
            rows.append(row)
    if not rows:
        raise ValueError(f"{file}: no rows")
    return rows


def select_rows(rows: Iterable[dict[str, Any]], run: dict[str, Any]) -> list[dict[str, Any]]:
    split = str(run.get("split", "all"))
    selected = [row for row in rows if split == "all" or row["split"] == split]
    subset = run.get("subset")
    if subset in {"smoke", "heldout"}:
        if subset == "heldout":
            selected = [row for row in selected if row["split"] == "heldout"]
        else:
            smoke = [str(item) for item in run.get("smoke_ids") or []]
            if not smoke:
                raise ValueError("run.subset=smoke requires run.smoke_ids")
            wanted = set(smoke)
            selected = [row for row in selected if row["id"] in wanted]
            missing = wanted - {row["id"] for row in selected}
            if missing:
                raise ValueError(
                    "smoke ids missing from the selected split: "
                    + ", ".join(sorted(missing)[:5])
                )
    ids = [str(item) for item in run.get("ids") or []]
    if ids:
        wanted = set(ids)
        selected = [row for row in selected if row["id"] in wanted]
    limit = run.get("limit")
    if limit is not None:
        selected = selected[: max(0, int(limit))]
    if not selected:
        raise ValueError("No dataset rows selected")
    return selected


def counts(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    def tally(key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in rows:
            value = str(row.get(key) or "none")
            out[value] = out.get(value, 0) + 1
        return dict(sorted(out.items()))

    rows = list(rows)
    words = 0
    for row in rows:
        recorded = row.get("word_count")
        words += int(recorded) if recorded is not None else word_count(str(row.get("text", "")))
    return {
        "total": len(rows),
        "by_source_type": tally("source_type"),
        "by_domain": tally("domain"),
        "by_length_bucket": tally("length_bucket"),
        "by_split": tally("split"),
        "words": words,
    }


def validate_dataset(path: str | Path, *, minimum: int = 200) -> dict[str, Any]:
    rows = load_dataset(path)
    if len(rows) < minimum:
        raise ValueError(f"Dataset has {len(rows)} rows; minimum is {minimum}")
    if not any(row["source_type"] == "human" for row in rows):
        raise ValueError("Dataset has no human controls")
    if not any(row["source_type"] == "ai" for row in rows):
        raise ValueError("Dataset has no AI inputs")
    if not any(row["split"] == "heldout" for row in rows):
        raise ValueError("Dataset has no frozen held-out rows")
    return counts(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the eval dataset.")
    parser.add_argument(
        "path", nargs="?", default=str(ROOT / "eval/data/prompts.v1.jsonl")
    )
    parser.add_argument("--minimum", type=int, default=200)
    args = parser.parse_args(argv)
    try:
        summary = validate_dataset(args.path, minimum=args.minimum)
    except (OSError, ValueError) as exc:
        print(f"invalid dataset: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
