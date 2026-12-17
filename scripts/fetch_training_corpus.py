"""Download the public-domain books used for local corpus/LM training.

    python -m scripts.fetch_training_corpus

Writes clean paragraph text to ``data/corpus/books/`` (git-ignored). It
reuses the Gutenberg cache in ``eval/data/cache/``. No user text and no
network at runtime: model training itself is local and optional.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval.build_dataset import TRAINING_BOOKS, _body, _clean_paragraphs, _fetch

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "corpus" / "books"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--no-network", action="store_true", help="Use only the local cache.")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for book in TRAINING_BOOKS:
        try:
            raw = _fetch(book, no_network=args.no_network)
        except Exception as exc:  # network errors are reported per book
            print(f"skip {book['key']}: {exc}", file=sys.stderr)
            continue
        paragraphs = _clean_paragraphs(_body(raw))
        if not paragraphs:
            print(f"skip {book['key']}: no clean paragraphs", file=sys.stderr)
            continue
        target = out_dir / f"{book['key']}.txt"
        target.write_text("\n\n".join(paragraphs) + "\n", encoding="utf-8")
        written += 1
        print(f"{book['key']}: {len(paragraphs)} paragraphs -> {target}")
    print(f"{written} book(s) written to {out_dir}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
