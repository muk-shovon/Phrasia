"""Build meaning-safe SFT/preference data from reranker winners and losers.

    python -m eval.finetune_data --out-dir eval/data/finetune

Candidates come from the local alternatives engine with ``use_groq=False``
(no user text leaves the machine and no provider terms are involved), are
scored with the shipped reranker weights, and only candidates with **zero
hard fact-ledger violations** (and fact recall at or above the threshold,
when facts exist) may become a chosen or rejected example. Labels are
reranker proxy scores, not human preferences; the summary says so.

Sources are restricted to the dev split of the versioned eval corpus
(public-domain Project Gutenberg windows, project-owned repository fixtures
and project-authored rows). Held-out rows and any user data are excluded by
construction; adding user text would require explicit consent and a new
dataset version, which this builder cannot do.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from backend.core import rerank
from eval.config import file_hash, resolve_path
from eval.dataset import load_dataset
from eval.meaning import ledger_metrics

BUILDER_VERSION = "finetune-data/1.0.0"
ALLOWED_PROVENANCE = {"public_domain", "repository_fixture", "authored_to_spec"}

CandidateFn = Callable[[str, str], list[dict[str, Any]]]


def license_basis(row: dict[str, Any]) -> str:
    provenance = str(row.get("provenance") or "")
    if provenance == "public_domain":
        return (
            "Public domain (US) Project Gutenberg text; redistribution terms "
            "in eval/data/prompts.v1.manifest.json"
        )
    if provenance in {"repository_fixture", "authored_to_spec"}:
        return "Project-owned text under the MIT License (see LICENSE)"
    return ""


def consent_basis() -> str:
    return (
        "No user data: source is a dev-split eval-corpus row only. No user "
        "documents, saved texts, or provider requests are included. User text "
        "may only be added under a future dataset version with explicit consent."
    )


def rewrite_prompt(source: str) -> str:
    return (
        "Rewrite the passage below so it reads naturally, preserving its "
        "meaning exactly. Keep every fact, name, number, negation, quote and "
        "protected span unchanged; do not add or drop content.\n\n"
        f"Passage:\n{source}"
    )


def _default_candidates(source: str, intent: str) -> list[dict[str, Any]]:
    from backend.core import alternatives

    generated = alternatives.generate(
        source, intent=intent, use_groq=False, limit=3
    )["alternatives"]
    return [
        {"text": item["text"], "provider": item.get("provider", "local"),
         "intent": intent}
        for item in generated
    ]


def _score(source: str, item: dict[str, Any]) -> dict[str, Any]:
    scored = rerank.score_candidate(
        source,
        str(item["text"]),
        weights=rerank.RerankWeights(),
        purpose="general",
        register="neutral",
        strength="standard",
    )
    return {
        "text": scored.text,
        "provider": str(item.get("provider") or "local"),
        "intent": str(item.get("intent") or "natural"),
        "score": round(float(scored.score), 3),
        "components": {
            key: round(float(value), 3)
            for key, value in scored.components.items()
        },
        "hard_codes": list(scored.hard_codes),
        "soft_codes": list(scored.soft_codes),
    }


def _meaning_safe(source: str, scored: dict[str, Any], min_fact_recall: float) -> bool:
    if scored["hard_codes"]:
        return False
    if " ".join(scored["text"].split()) == " ".join(source.split()):
        return False
    recall = ledger_metrics(source, scored["text"]).get("fact_recall")
    scored["fact_recall"] = recall
    return recall is None or float(recall) >= min_fact_recall


def select_pairs(
    row: dict[str, Any],
    scored: list[dict[str, Any]],
    *,
    min_margin: float = 1.0,
    min_fact_recall: float = 0.98,
    dataset_sha256: str = "",
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Pick the reranker winner and its meaning-safe losers for one row.

    Returns ``(sft_example, preference_pairs)``. The SFT example is present
    whenever at least one meaning-safe candidate exists; preference pairs
    additionally require the winner to beat the loser by ``min_margin``
    composite points. ``scored`` items must already carry fact recall when
    produced by :func:`build_dataset`; pure callers may preset it.
    """
    source = str(row["text"])
    licence = license_basis(row)
    if not licence:
        return None, []

    # Deduplicate identical texts, keeping the best-scoring copy and merging
    # the intents that produced it.
    by_text: dict[str, dict[str, Any]] = {}
    for item in scored:
        if item.get("hard_codes"):
            continue
        recall = item.get("fact_recall")
        if recall is not None and float(recall) < min_fact_recall:
            continue
        key = " ".join(str(item["text"]).split())
        if not key or key == " ".join(source.split()):
            continue
        existing = by_text.get(key)
        if existing is None:
            copied = dict(item)
            copied["intents"] = [str(item.get("intent") or "natural")]
            by_text[key] = copied
        elif str(item.get("intent") or "natural") not in existing["intents"]:
            existing["intents"].append(str(item.get("intent") or "natural"))
    survivors = sorted(
        by_text.values(), key=lambda item: (-float(item["score"]), item["text"])
    )
    if not survivors:
        return None, []

    def metadata(chosen: dict[str, Any], rejected: dict[str, Any] | None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "source_id": str(row.get("id") or ""),
            "split": "dev",
            "source_type": str(row.get("source_type") or ""),
            "provenance": str(row.get("provenance") or ""),
            "license_basis": licence,
            "consent_basis": consent_basis(),
            "label_source": "reranker proxy score (not a human preference)",
            "generator": "local alternatives engine (use_groq=False)",
            "dataset_sha256": dataset_sha256,
            "builder_version": BUILDER_VERSION,
            "chosen": {
                "score": chosen["score"],
                "components": chosen.get("components") or {},
                "hard_codes": chosen.get("hard_codes") or [],
                "soft_codes": chosen.get("soft_codes") or [],
                "fact_recall": chosen.get("fact_recall"),
                "intents": chosen.get("intents") or [],
            },
        }
        if rejected is not None:
            body["rejected"] = {
                "score": rejected["score"],
                "components": rejected.get("components") or {},
                "hard_codes": rejected.get("hard_codes") or [],
                "soft_codes": rejected.get("soft_codes") or [],
                "fact_recall": rejected.get("fact_recall"),
                "intents": rejected.get("intents") or [],
            }
            body["margin"] = round(float(chosen["score"]) - float(rejected["score"]), 3)
        return body

    winner = survivors[0]
    sft = {
        "messages": [
            {
                "role": "system",
                "content": (
                    "You rewrite text naturally while preserving every fact "
                    "exactly. Never invent, drop or alter names, numbers, "
                    "negations, quotes or protected spans."
                ),
            },
            {"role": "user", "content": rewrite_prompt(source)},
            {"role": "assistant", "content": winner["text"]},
        ],
        "metadata": metadata(winner, None),
    }
    pairs: list[dict[str, Any]] = []
    for loser in survivors[1:]:
        margin = float(winner["score"]) - float(loser["score"])
        if margin < min_margin:
            continue
        pairs.append({
            "prompt": rewrite_prompt(source),
            "chosen": winner["text"],
            "rejected": loser["text"],
            "metadata": metadata(winner, loser),
        })
    return sft, pairs


def build_dataset(
    rows: list[dict[str, Any]],
    *,
    candidate_fn: CandidateFn | None = None,
    intents: tuple[str, ...] = ("natural", "conservative", "concise"),
    min_margin: float = 1.0,
    min_fact_recall: float = 0.98,
    max_words: int = 200,
    dataset_sha256: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Generate SFT examples and preference pairs for eligible dev rows."""
    generate = candidate_fn or _default_candidates
    sft: list[dict[str, Any]] = []
    preferences: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for row in rows:
        counts["rows_seen"] += 1
        if str(row.get("split") or "") != "dev":
            counts["skipped_not_dev"] += 1
            continue
        if str(row.get("provenance") or "") not in ALLOWED_PROVENANCE:
            counts["skipped_provenance"] += 1
            continue
        source = " ".join(str(row.get("text") or "").split())
        if not source or len(source.split()) > max_words:
            counts["skipped_length"] += 1
            continue
        counts["rows_eligible"] += 1
        raw: list[dict[str, Any]] = []
        seen: set[str] = set()
        for intent in intents:
            try:
                for item in generate(source, intent):
                    text = " ".join(str(item.get("text") or "").split())
                    if text and text not in seen:
                        seen.add(text)
                        raw.append({**item, "text": text})
            except Exception:
                counts["candidate_errors"] += 1
        if not raw:
            counts["rows_no_candidates"] += 1
            continue
        scored = [_score(source, item) for item in raw]
        safe = [
            item for item in scored
            if _meaning_safe(source, item, min_fact_recall)
        ]
        counts["candidates_hard_rejected"] += len(scored) - len(safe)
        if not safe:
            counts["rows_no_meaning_safe_candidates"] += 1
            continue
        counts["rows_with_meaning_safe_candidates"] += 1
        local_sft, local_pairs = select_pairs(
            {**row, "text": source}, safe,
            min_margin=min_margin, min_fact_recall=min_fact_recall,
            dataset_sha256=dataset_sha256,
        )
        if local_sft is not None:
            sft.append(local_sft)
        preferences.extend(local_pairs)
        if local_pairs:
            counts["rows_with_preference_pairs"] += 1

    by_provenance: Counter[str] = Counter()
    for pair in preferences:
        by_provenance[str(pair["metadata"]["provenance"])] += 1
    summary = {
        "builder_version": BUILDER_VERSION,
        "generator": "local alternatives engine (use_groq=False)",
        "label_source": "reranker proxy scores, not human preferences",
        "split_policy": "dev rows only; held-out rows are never read",
        "privacy": consent_basis(),
        "licensing": {
            "public_domain": license_basis({"provenance": "public_domain"}),
            "repository_fixture": license_basis({"provenance": "repository_fixture"}),
            "authored_to_spec": license_basis({"provenance": "authored_to_spec"}),
        },
        "config": {
            "intents": list(intents),
            "min_margin_points": min_margin,
            "min_fact_recall": min_fact_recall,
            "max_words": max_words,
            "dataset_sha256": dataset_sha256,
        },
        "counts": dict(sorted(counts.items())),
        "totals": {
            "sft_examples": len(sft),
            "preference_pairs": len(preferences),
            "preference_prompts": len(
                {pair["metadata"]["source_id"] for pair in preferences}
            ),
            "pairs_by_provenance": dict(sorted(by_provenance.items())),
        },
        "caveats": [
            "Chosen/rejected labels come from the shipped reranker, so training "
            "on them optimizes the same proxy used for selection; do not judge "
            "the result with that proxy alone.",
            "Candidates with any hard fact-ledger violation are excluded.",
            "Rows over the alternatives length limit are excluded.",
        ],
    }
    return sft, preferences, summary


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build meaning-safe SFT/preference data from reranker winners/losers"
    )
    parser.add_argument("--dataset", default="eval/data/prompts.v1.jsonl")
    parser.add_argument("--out-dir", default="eval/data/finetune")
    parser.add_argument("--intents", default="natural,conservative,concise")
    parser.add_argument("--min-margin", type=float, default=1.0)
    parser.add_argument("--min-fact-recall", type=float, default=0.98)
    parser.add_argument("--max-words", type=int, default=200)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true", help="Overwrite existing outputs")
    args = parser.parse_args()

    dataset_path = resolve_path(args.dataset)
    rows = load_dataset(dataset_path)
    if args.limit:
        rows = rows[: args.limit]
    intents = tuple(item.strip() for item in args.intents.split(",") if item.strip())
    sft, preferences, summary = build_dataset(
        rows,
        intents=intents,
        min_margin=args.min_margin,
        min_fact_recall=args.min_fact_recall,
        max_words=args.max_words,
        dataset_sha256=file_hash(dataset_path),
    )
    out = resolve_path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    targets = {
        "sft.v1.jsonl": sft,
        "preferences.v1.jsonl": preferences,
    }
    summary_path = out / "summary.json"
    if not args.force and (summary_path.exists() or any(
        (out / name).exists() for name in targets
    )):
        raise SystemExit(f"{out} already contains outputs. Pass --force to replace them.")
    for name, data in targets.items():
        _write_jsonl(out / name, data)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary["totals"], indent=2))
    print(f"counts: {summary['counts']}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
