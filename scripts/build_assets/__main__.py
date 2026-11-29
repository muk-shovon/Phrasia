"""Build static, permissively licensed local assets. No runtime network.

No scraping. No calls to detector/humanizer websites. No training on their
outputs. Sources: existing Phrasia files, user-supplied samples in
data/human_samples/ and data/ai_samples/, and built-in permissive word lists.
Weights are hand-set; held-out accuracy is not claimed if no data is present.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "backend" / "engine" / "data"
ASSETS = ROOT / "backend" / "engine" / "assets"
OUT_SOURCES = ROOT / "docs" / "DATA_SOURCES.md"
MAX_TOTAL = 10 * 1024 * 1024
MAX_PER_FILE = 3 * 1024 * 1024

_WORD = re.compile(r"[a-z][a-z']+")

HAND_WEIGHTS = {
    "macro": {"burstiness": 0.16, "diversity": 0.10, "commonness": 0.10,
              "uniformity": 0.08, "connector": 0.08, "triad": 0.06,
              "punctuation": 0.05, "lexicon": 0.12},
    "sentence": {"length": 0.08, "opener": 0.06, "lexicon": 0.14,
                 "triad": 0.05, "predictability": 0.12, "negative_parallel": 0.04,
                 "similarity": 0.06},
    "micro": {"function": 0.05, "ngrams": 0.05, "hedge_quantifier": 0.04,
              "start_diversity": 0.05, "punctuation": 0.04},
    "hand_set": True,
    "note": "Hand-set weights. No labeled training data shipped; held-out accuracy not measured.",
}


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _load_sources() -> str:
    parts: list[str] = []
    for path in [ROOT / "README.md", ROOT / "SUMMARY.md", DATA, ROOT / "docs" / "reference"]:
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.is_file() and child.suffix in {".json", ".md", ".txt"}:
                    parts.append(child.read_text(encoding="utf-8", errors="replace"))
    for folder in ("human_samples", "ai_samples"):
        sample_dir = ROOT / "data" / folder
        if sample_dir.is_dir():
            for child in sample_dir.iterdir():
                if child.is_file():
                    parts.append(child.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def build() -> dict[str, object]:
    ASSETS.mkdir(parents=True, exist_ok=True)
    source = _load_sources()
    tokens = _tokens(source)
    word_counts = Counter(tokens)
    bigrams = Counter(" ".join(tokens[i:i + 2]) for i in range(max(len(tokens) - 1, 0)))
    trigrams = Counter(" ".join(tokens[i:i + 3]) for i in range(max(len(tokens) - 2, 0)))

    # Pattern catalog: keep existing 26 + sections 27-28.
    patterns = json.loads((DATA / "ai_patterns.json").read_text(encoding="utf-8"))
    (ASSETS / "ai_patterns.json").write_text(json.dumps(patterns, indent=2, ensure_ascii=False), encoding="utf-8")

    word_frequency = {word: count for word, count in word_counts.most_common(20000) if len(word) > 1}
    (ASSETS / "word_frequency.json").write_text(json.dumps(word_frequency, indent=0, sort_keys=True), encoding="utf-8")
    (ASSETS / "common_bigrams.json").write_text(json.dumps(sorted(w for w, _ in bigrams.most_common(5000))), encoding="utf-8")
    (ASSETS / "common_trigrams.json").write_text(json.dumps(sorted(w for w, _ in trigrams.most_common(5000))), encoding="utf-8")

    substitutions = _substitutions()
    (ASSETS / "substitutions.json").write_text(json.dumps(substitutions, indent=2, ensure_ascii=False), encoding="utf-8")
    (ASSETS / "weights.json").write_text(json.dumps(HAND_WEIGHTS, indent=2), encoding="utf-8")

    # Also keep source patterns available for compatibility.
    shutil.copyfile(DATA / "ai_patterns.json", ASSETS / "ai_patterns_source.json")

    files = sorted(p for p in ASSETS.glob("*.json") if p.name not in {"checksums.json", "manifest.json"})
    checksums: dict[str, str] = {}
    total = 0
    for path in files:
        raw = path.read_bytes()
        total += len(raw)
        checksums[path.name] = hashlib.sha256(raw).hexdigest()
    if total > MAX_TOTAL:
        raise SystemExit(f"Assets exceed 10 MB total: {total}")
    for path in files:
        if path.stat().st_size > MAX_PER_FILE:
            raise SystemExit(f"Asset exceeds 3 MB: {path.name}")
    (ASSETS / "checksums.json").write_text(json.dumps(checksums, indent=2, sort_keys=True), encoding="utf-8")
    manifest = {"version": 1, "files": sorted(checksums), "total_bytes": total, "source_words": len(tokens),
                "max_total_bytes": MAX_TOTAL, "max_per_file": MAX_PER_FILE}
    (ASSETS / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_data_sources(len(word_frequency), len(substitutions))
    return manifest


def _substitutions() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    words = json.loads((DATA / "words.json").read_text(encoding="utf-8")) if (DATA / "words.json").is_file() else []
    for row in words:
        word = str(row.get("word", "")); replacement = str(row.get("replacement", ""))
        if not word or not replacement:
            continue
        out.append({
            "word": word, "replacement": replacement,
            "pos": row.get("part_of_speech", "any"), "context": "word",
            "risk": 1, "meaning_equivalence": True, "register": "any",
            "frequency_delta": 0,
        })
    curated = [
        ("utilize", "use", 1), ("leverage", "use", 1), ("facilitate", "help", 1),
        ("demonstrate", "show", 1), ("commence", "start", 1), ("terminate", "end", 1),
        ("individuals", "people", 1), ("numerous", "many", 1), ("in order to", "to", 0),
        ("due to the fact that", "because", 0), ("at this point in time", "now", 0),
        ("serves as", "is", 0), ("stands as", "is", 0), ("functions as", "is", 0),
    ]
    for word, replacement, risk in curated:
        out.append({"word": word, "replacement": replacement, "pos": "any", "context": "phrase",
                    "risk": risk, "meaning_equivalence": True, "register": "any", "frequency_delta": 0})
    return out


def _write_data_sources(word_count: int, sub_count: int) -> None:
    OUT_SOURCES.write_text(f"""# Data sources

Build-time assets are generated by `python -m scripts.build_assets` (`make assets`). Runtime needs no network. No scraping. No calls to detector or humanizer websites. No training on their outputs. No neural/ML model. No data from commercial humanizers/detectors.

## Sources

- Existing Phrasia `backend/engine/data/ai_patterns.json` (26 sections + added 27/28). Project-original. `blader/humanizer` MIT reference in `docs/THIRD_PARTY.md`. Hermes port patterns 27-34 reference only.
- Existing `words.json`, `phrases.json`, `rules.json`. Project-original.
- `README.md`, `SUMMARY.md`, `docs/reference/*`, and optional user-supplied `data/human_samples/`, `data/ai_samples/`. Permissive/public-domain or user-supplied. Only these are used for frequency/n-gram stats.
- `docs/reference/humanizer-SKILL.md` `blader/humanizer` MIT; `rudra496/StealthHumanizer` MIT; `gencharitaci/humanize-skills` CC BY 4.0 attribution in `docs/THIRD_PARTY.md`. References only, no copying.

## Assets

`backend/engine/assets/`: `ai_patterns.json`, `word_frequency.json`, `common_bigrams.json`, `common_trigrams.json`, `substitutions.json`, `weights.json`, `checksums.json`, `manifest.json`, `ai_patterns_source.json`.

## Size

Per-file <= 3 MB; total <= 10 MB. Word frequency entries: {word_count}. Substitution entries: {sub_count}. Loaded into SQLite `assets` on first run.

## Weights

Hand-set `weights.json`. **No labeled human-vs-AI training data shipped.** Held-out accuracy is not measured and not claimed. If data is missing, hand-set weights are used and this is stated. The proxy score is not any detector's score. Calibration log + `python -m scripts.build_assets` do not fetch anything.

## Missing data

No large licensed corpus is shipped. Frequency tables are built from shipped Phrasia text + optional user samples; say so. No faking.
""", encoding="utf-8")


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
