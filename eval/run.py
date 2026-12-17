"""Run the evaluation harness.

    python -m eval.run --config configs/baseline.yaml --out runs/<timestamp>/

The provider is never mocked. ``provider.mode=local`` explicitly disables
Groq; ``groq`` refuses to start without a configured key; ``auto`` uses
whatever the app would use and records the mode that actually ran.

Each run writes:

- ``results.jsonl``: one JSON object per prompt, appended as it completes
- ``summary.json``: aggregates, bootstrap CIs, run metadata
- ``report.md``: readable report
- ``run.meta.json``: identity used to guard ``--resume`` against config drift
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from eval import provider
from eval.config import (
    ROOT,
    load_config,
    resolve_path,
    run_metadata,
    timestamp,
)
from eval.dataset import load_dataset, select_rows
from eval.scoring import aggregate, error_row, row_metrics, write_outputs


def _apply_overrides(config: dict[str, Any], args: argparse.Namespace) -> None:
    run = config.setdefault("run", {})
    if args.label:
        run["label"] = args.label
    if args.limit is not None:
        run["limit"] = args.limit
    if args.split:
        run["split"] = args.split
    if args.provider:
        config["provider"]["mode"] = args.provider
    if args.ids:
        run["ids"] = [item.strip() for item in args.ids.split(",") if item.strip()]
    if args.tone:
        run["tone"] = args.tone
    if args.strength:
        run["strength"] = args.strength
    if args.purpose:
        run["purpose"] = args.purpose


def _read_results(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _write_meta(path: Path, meta: dict[str, Any], ids: list[str]) -> None:
    path.write_text(
        json.dumps({"meta": meta, "ids": ids}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _check_resume(path: Path, meta: dict[str, Any]) -> None:
    if not path.is_file():
        return
    previous = json.loads(path.read_text(encoding="utf-8")).get("meta", {})
    for key in ("config_sha256", "dataset_sha256"):
        if previous.get(key) != meta.get(key):
            raise SystemExit(
                f"--resume refused: {key} changed since this run started "
                f"({previous.get(key)} != {meta.get(key)}). Start a new run."
            )


def run(
    config: dict[str, Any],
    out_dir: Path,
    *,
    resume: bool = False,
    reuse: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    dataset_path = resolve_path(str(config["dataset"]))
    all_rows = load_dataset(dataset_path)
    selected = select_rows(all_rows, config["run"])
    ids = [str(row["id"]) for row in selected]
    meta = run_metadata(config, dataset_path)
    meta["provider_available"] = provider.availability()

    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    meta_path = out_dir / "run.meta.json"
    if reuse:
        if not results_path.is_file():
            raise SystemExit(f"--reuse needs an existing {results_path}")
    elif results_path.is_file() and not resume and not force:
        raise SystemExit(
            f"{results_path} already exists. Pass --resume to continue it, "
            "--reuse to rebuild the summary, or --force to replace it."
        )
    if resume:
        _check_resume(meta_path, meta)
    elif results_path.is_file() and not reuse:
        results_path.unlink()

    _write_meta(meta_path, meta, ids)

    done: dict[str, dict[str, Any]] = {}
    if resume or reuse:
        done = {
            str(row["id"]): row
            for row in _read_results(results_path)
            if str(row.get("id")) in set(ids)
        }
    if reuse:
        missing = [entry_id for entry_id in ids if entry_id not in done]
        if missing:
            raise SystemExit(
                f"--reuse is missing {len(missing)} row(s), e.g. {missing[0]}. "
                "Use --resume to finish the run."
            )

    random.seed(int(config["run"]["seed"]))
    progress_every = int(config["run"].get("progress_every", 10) or 0)
    started = time.perf_counter()
    if not reuse:
        handle = results_path.open("a", encoding="utf-8", newline="\n")
        try:
            for number, row in enumerate(selected, start=1):
                entry_id = str(row["id"])
                if entry_id in done:
                    if progress_every and number % progress_every == 0:
                        print(f"[{number}/{len(selected)}] {entry_id} (resumed)", file=sys.stderr)
                    continue
                row_started = time.perf_counter()
                try:
                    run_data = provider.run_one(row, config)
                    entry = row_metrics(row, run_data, config)
                except Exception as exc:  # one bad row must not kill the run
                    elapsed = (time.perf_counter() - row_started) * 1000.0
                    entry = error_row(
                        row,
                        f"{type(exc).__name__}: {exc}"[:500],
                        elapsed,
                    )
                    if progress_every:
                        print(
                            f"[{number}/{len(selected)}] {entry_id} ERROR {exc}",
                            file=sys.stderr,
                        )
                else:
                    if progress_every and (
                        number % progress_every == 0 or number == len(selected)
                    ):
                        print(
                            f"[{number}/{len(selected)}] {entry_id} "
                            f"{entry['latency_ms']:.0f} ms",
                            file=sys.stderr,
                        )
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                handle.flush()
                done[entry_id] = entry
        finally:
            handle.close()

    ordered = [done[entry_id] for entry_id in ids if entry_id in done]
    meta["duration_seconds"] = round(time.perf_counter() - started, 3)
    meta["finished_at"] = timestamp()
    summary = aggregate(ordered, config, meta=meta)
    write_outputs(out_dir, ordered, summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Phrasia evaluation harness.")
    parser.add_argument("--config", default="configs/baseline.yaml")
    parser.add_argument(
        "--out",
        default=None,
        help="Output directory (default: runs/<utc timestamp>)",
    )
    parser.add_argument("--label", default=None, help="Override run.label")
    parser.add_argument("--limit", type=int, default=None, help="First N selected rows")
    parser.add_argument("--split", choices=["all", "dev", "heldout"], default=None)
    parser.add_argument("--ids", default=None, help="Comma-separated ids")
    parser.add_argument(
        "--provider",
        choices=["local", "rule", "groq", "api", "ml", "offline", "auto"],
        default=None,
    )
    parser.add_argument("--tone", default=None)
    parser.add_argument("--strength", default=None)
    parser.add_argument("--purpose", default=None)
    parser.add_argument("--resume", action="store_true", help="Continue a partial run")
    parser.add_argument(
        "--reuse",
        action="store_true",
        help="Rebuild summary/report from an existing results.jsonl",
    )
    parser.add_argument("--force", action="store_true", help="Replace an existing run")
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit 2 when any row errored",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)
    _apply_overrides(config, args)
    out_dir = Path(args.out) if args.out else ROOT / "runs" / timestamp()
    try:
        summary = run(
            config,
            out_dir,
            resume=args.resume,
            reuse=args.reuse,
            force=args.force,
        )
    except KeyboardInterrupt:
        print("interrupted; completed rows are stored in results.jsonl", file=sys.stderr)
        return 130
    except RuntimeError as exc:
        # Provider misconfiguration (e.g. groq mode without a key).
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception:  # pragma: no cover - unexpected harness failure
        traceback.print_exc()
        return 2

    errors = int(summary["status"]["error"])
    print(
        f"{summary['counts']['total']} rows, {errors} error(s), "
        f"{summary['meta']['duration_seconds']}s -> {out_dir}"
    )
    print(f"report: {out_dir / 'report.md'}")
    if errors and args.fail_on_error:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
