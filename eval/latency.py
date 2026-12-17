"""Measure real rewrite latency at 1k / 3k / 5k words.

    python -m eval.latency --provider local --out runs/latency

Documents are assembled deterministically from whole rows (and, only at the
tail, whole sentences) of the versioned eval corpus, then rewritten through
the same ``humanizer.humanize`` path the API uses. The provider is never
mocked: ``local`` explicitly disables Groq, ``groq`` refuses to start without
a configured key, and ``auto`` records the mode that actually ran.

Only numbers measured in this run are written. Nothing here estimates or
extrapolates a latency that was not timed.
"""

from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.engine import sentences as sentence_engine
from eval import provider
from eval.config import resolve_path, timestamp
from eval.dataset import load_dataset, word_count
from eval.meaning import ledger_metrics
from eval.scoring import percentile


def build_document(rows: list[dict[str, Any]], target_words: int) -> str:
    """Assemble a document of about ``target_words`` from corpus paragraphs."""
    if target_words <= 0:
        raise ValueError("target_words must be positive")
    if not rows:
        raise ValueError("no source rows")
    paragraphs: list[str] = []
    total = 0
    index = 0
    # At the product cap the document must never exceed 5,000 words; below it a
    # small overshoot is fine because the actual word count is reported.
    limit = target_words if target_words >= 5000 else target_words + 100
    while total < target_words and total < limit:
        row = rows[index % len(rows)]
        index += 1
        text = " ".join(str(row["text"]).split())
        size = word_count(text)
        if total + size <= limit or total == 0:
            paragraphs.append(text)
            total += size
            continue
        # Tail: whole sentences only, so the document never ends mid-sentence.
        tail: list[str] = []
        for piece in sentence_engine.texts(text):
            piece = piece.strip()
            if not piece:
                continue
            piece_words = word_count(piece)
            if total + piece_words > limit:
                break
            tail.append(piece)
            total += piece_words
            if total >= target_words:
                break
        if tail:
            paragraphs.append(" ".join(tail))
        else:
            break
    return "\n\n".join(paragraphs)


def _provider_config(mode: str, level: int) -> dict[str, Any]:
    return {
        "run": {
            "tone": "neutral",
            "strength": "standard",
            "variation": 0,
            "purpose": "general",
            "level": level,
            "allow_unshipped_level": False,
        },
        "provider": {"mode": mode},
        "rewrite": {"candidates": 1, "max_provider_calls": None, "rerank": None},
    }


def measure_document(
    document: str,
    *,
    mode: str,
    level: int,
    check_facts: bool = True,
) -> dict[str, Any]:
    """Time one real rewrite of ``document`` and describe the result."""
    config = _provider_config(mode, level)
    row = {"id": "latency-long-document", "text": document}
    outcome = provider.run_one(row, config)
    result = outcome["result"]
    meta = result.get("meta") or {}
    facts: dict[str, Any] = {}
    if check_facts:
        facts = ledger_metrics(document, str(result.get("text", "")))
    return {
        "latency_ms": round(float(outcome.get("latency_ms") or 0.0), 1),
        "actual_mode": (outcome.get("provider") or {}).get("actual_mode", "rule"),
        "models": (outcome.get("provider") or {}).get("models") or [],
        "output_words": word_count(str(result.get("text", ""))),
        "chunks": (meta.get("chunking") or {}).get("chunks"),
        "level": meta.get("level"),
        "fact_recall": facts.get("fact_recall"),
        "hard": facts.get("hard"),
        "soft": facts.get("soft"),
        "usage": outcome.get("usage") or {},
    }


def _write_report(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# Measured rewrite latency (real runs only)",
        "",
        f"- Measured at: {summary['run_at']}",
        f"- Provider requested: `{summary['provider_requested']}` "
        f"(actual modes: {sorted(summary['actual_modes'])}); level {summary['level']}.",
        f"- Corpus rows used: {summary['source_rows']} ({summary['split']} split).",
        "",
        "| Target | Actual words | Samples | Median | p95 | Chunks | Output words | Fact recall |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in summary["documents"]:
        def fmt(value: Any, digits: int = 0) -> str:
            return "n/a" if value is None else f"{float(value):,.{digits}f}"

        lines.append(
            f"| {entry['target_words']} | {entry['actual_words']} | "
            f"{len(entry['samples_ms'])} | {fmt(entry['median_ms'])} ms | "
            f"{fmt(entry['p95_ms'])} ms | {entry['chunks'] or 'n/a'} | "
            f"{entry['output_words'] or 'n/a'} | {fmt(entry['fact_recall'], 3)} |"
        )
    lines.extend([
        "",
        "These numbers come from the runs above on this machine and provider; they",
        "are not estimates for other hardware or for the Groq free plan. Re-run",
        "`python -m eval.latency` to reproduce them.",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Time Phrasia at 1k/3k/5k words")
    parser.add_argument("--dataset", default="eval/data/prompts.v1.jsonl")
    parser.add_argument("--provider", default="local", choices=["local", "groq", "auto"])
    parser.add_argument("--level", type=int, default=5)
    parser.add_argument("--sizes", default="1000,3000,5000")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--split", default="dev")
    parser.add_argument("--out", default="runs/latency")
    parser.add_argument("--no-facts", action="store_true", help="Skip fact-ledger checks after timing")
    args = parser.parse_args()

    rows = [
        row for row in load_dataset(resolve_path(args.dataset))
        if args.split == "all" or row["split"] == args.split
    ]
    if not rows:
        raise SystemExit(f"No rows in split {args.split!r}")
    sizes = [int(item) for item in args.sizes.split(",") if item.strip()]
    documents: list[dict[str, Any]] = []
    actual_modes: set[str] = set()
    for target in sizes:
        if target > 5000:
            raise SystemExit("Sizes above 5000 exceed the product cap")
        document = build_document(rows, target)
        actual_words = word_count(document)
        samples: list[dict[str, Any]] = []
        for repeat in range(1, args.repeats + 1):
            measured = measure_document(
                document, mode=args.provider, level=args.level,
                check_facts=not args.no_facts,
            )
            samples.append(measured)
            actual_modes.add(str(measured["actual_mode"]))
            print(
                f"{actual_words} words repeat {repeat}/{args.repeats}: "
                f"{measured['latency_ms']:.0f} ms mode={measured['actual_mode']} "
                f"chunks={measured['chunks']}",
                flush=True,
            )
        latencies = [float(sample["latency_ms"]) for sample in samples]
        last = samples[-1]
        documents.append({
            "target_words": target,
            "actual_words": actual_words,
            "samples_ms": latencies,
            "median_ms": round(statistics.median(latencies), 1) if latencies else None,
            "p95_ms": percentile(latencies, 0.95),
            "chunks": last.get("chunks"),
            "output_words": last.get("output_words"),
            "fact_recall": last.get("fact_recall"),
            "hard": last.get("hard"),
            "soft": last.get("soft"),
            "actual_mode": last.get("actual_mode"),
            "models": last.get("models") or [],
            "usage": last.get("usage") or {},
        })

    summary = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "provider_requested": args.provider,
        "actual_modes": sorted(actual_modes),
        "level": args.level,
        "split": args.split,
        "source_rows": len(rows),
        "documents": documents,
    }
    out = resolve_path(args.out)
    if out.exists() and any(out.iterdir()):
        out = out / timestamp()
    out.mkdir(parents=True, exist_ok=True)
    (out / "latency.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_report(out / "report.md", summary)
    print("\n" + (out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
