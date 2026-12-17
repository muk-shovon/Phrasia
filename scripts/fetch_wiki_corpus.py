"""Download plain-text Wikipedia extracts for local ML corpus training.

    python -m scripts.fetch_wiki_corpus

Writes article text to ``data/corpus/wiki/`` (git-ignored). This is training
data only: no user text and no network at runtime. Wikipedia text is
CC BY-SA; it is used locally to broaden the natural-prose corpus.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "wiki_corpus"
API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "Phrasia-local-training/1.0 (offline ML corpus; contact: local user)"

TOPICS = (
    "History of Bangladesh",
    "Bengali language",
    "Quantum mechanics",
    "Coffee",
    "Roman Empire",
    "Machine learning",
    "Photosynthesis",
    "Jazz",
    "Microscope",
    "Climate of Antarctica",
    "Silk Road",
    "Volcano",
    "Chess",
    "Bicycle",
    "Renaissance",
    "Tea",
    "Electric battery",
    "Bird migration",
    "Ancient Egypt",
    "Typography",
    "Solar System",
    "Economics",
    "Sushi",
    "Photography",
    "Lighthouse",
    "Garden",
    "Printing press",
    "Sailing ship",
    "Honey bee",
    "Pottery",
    "Himalaya",
    "Sundarbans",
    "Padma River",
    "Dublin",
    "Oscar Wilde",
    "Jane Austen",
    "Mark Twain",
    "Charles Darwin",
    "Isaac Newton",
    "Ada Lovelace",
    "Library",
    "Museum",
    "Railway",
    "Bridge",
    "Castle",
    "Desert",
    "Rainforest",
    "Coral reef",
    "Glacier",
    "Wind turbine",
)


def _fetch(title: str) -> tuple[str, str]:
    """Return (resolved title, plain text) for one article.

    Full-text extracts are one page per request (the API limit), so callers
    loop over titles. Rate limits (HTTP 429) are retried with backoff.
    """
    last: Exception | None = None
    for attempt, wait in enumerate((0, 5, 15, 30, 30)):
        if wait:
            time.sleep(wait)
        try:
            return _fetch_once(title)
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code != 429:
                raise
        except Exception as exc:
            last = exc
    raise RuntimeError(str(last) if last else "fetch failed")


def _fetch_once(title: str) -> tuple[str, str]:
    params = {
        "action": "query",
        "prop": "extracts",
        "explaintext": "1",
        "exlimit": "1",
        "redirects": "1",
        "format": "json",
        "formatversion": "2",
        "titles": title,
    }
    url = API + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    if payload.get("error"):
        raise RuntimeError(str(payload["error"]))
    for page in (payload.get("query") or {}).get("pages") or []:
        resolved = str(page.get("title") or title)
        text = str(page.get("extract") or "")
        if text and not page.get("missing"):
            return resolved, text
    raise RuntimeError("no extract returned")


def _slug(title: str) -> str:
    keep = [ch.lower() if ch.isalnum() else "_" for ch in title]
    slug = "".join(keep)
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug.strip("_") or "article"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds between requests.")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for title in TOPICS:
        target = out_dir / f"{_slug(title)}.txt"
        if target.exists() and target.stat().st_size > 0:
            written += 1
            continue
        try:
            resolved, text = _fetch(title)
        except Exception as exc:  # network errors are reported per title
            print(f"skip {title}: {exc}", file=sys.stderr)
            continue
        target.write_text(text + "\n", encoding="utf-8")
        written += 1
        print(f"{resolved}: {len(text)} chars -> {target}", flush=True)
        time.sleep(max(0.0, args.delay))
    print(f"{written} article(s) in {out_dir}")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())
