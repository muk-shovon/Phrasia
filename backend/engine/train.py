"""Train the local pure-Python ML model from public-domain text.

The model combines a pruned interpolated trigram language model with a
standardized logistic-regression naturalness classifier. Training is local,
deterministic for a given corpus, and uses only the Python standard library.

    python -m scripts.fetch_training_corpus
    python -m scripts.fetch_wiki_corpus
    python -m backend.engine.train --corpus data/corpus --extra data/wiki_corpus \
        --output backend/engine/data/ml_model.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from backend.engine import ml as ml_engine

_WORD = re.compile(r"[A-Za-z0-9']+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_DEFAULT_OUTPUT = ml_engine.MODEL_PATH
_FEATURES = list(ml_engine.FEATURES)

_TELL_PHRASES = (
    "It is important to note that",
    "It is worth noting that",
    "Furthermore,",
    "Moreover,",
    "In today's fast-paced world,",
    "At the end of the day,",
    "a testament to",
    "delve into",
    "leverage",
    "showcase",
    "underscores",
    "robust",
    "seamless",
    "comprehensive",
    "in order to",
    "pivotal",
    "foster",
)


def collect(corpus: Path) -> list[str]:
    paths = sorted(corpus.rglob("*.txt")) if corpus.is_dir() else [corpus]
    words: list[str] = []
    for path in paths:
        if not path.is_file():
            continue
        words.extend(
            word.lower()
            for word in _WORD.findall(path.read_text(encoding="utf-8", errors="replace"))
        )
    return words


def _files(corpus: Path) -> list[Path]:
    if corpus.is_dir():
        return sorted(path for path in corpus.rglob("*.txt") if path.is_file())
    return [corpus] if corpus.is_file() else []


def _sentences_from(paths: list[Path]) -> list[str]:
    out: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        for paragraph in text.split("\n"):
            for raw in _SENTENCE_SPLIT.split(paragraph.strip()):
                sentence = " ".join(raw.split())
                words = sentence.split()
                if not (6 <= len(words) <= 35):
                    continue
                if not any(ch.isalpha() for ch in sentence):
                    continue
                out.append(sentence)
    return out


def _sample_sentences(paths: list[Path], limit: int) -> list[str]:
    sentences = _sentences_from(paths)
    if limit <= 0 or len(sentences) <= limit:
        return sentences
    step = len(sentences) / float(limit)
    return [sentences[int(index * step)] for index in range(limit)]


def _build_lm(paths: list[Path]) -> dict[str, Any]:
    words: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        words.extend(word.lower() for word in _WORD.findall(text))
    total = len(words)
    uni = Counter(words)
    bi = Counter(zip(words, words[1:]))
    tri = Counter(zip(words, words[1:], words[2:]))
    vocab_limit = 12000 if total >= 20000 else max(len(uni), 1)
    top = {word for word, _ in uni.most_common(vocab_limit)}
    min_bi = 3 if total >= 100000 else 1
    min_tri = 2 if total >= 100000 else 1
    unigrams = {word: int(uni[word]) for word in sorted(top)}
    bigrams = {
        f"{a} {b}": int(count)
        for (a, b), count in bi.items()
        if count >= min_bi and a in top and b in top
    }
    trigrams = {
        f"{a} {b} {c}": int(count)
        for (a, b, c), count in tri.items()
        if count >= min_tri and a in top and b in top and c in top
    }
    return {
        "total": int(total),
        "vocab_size": len(unigrams),
        "unigrams": unigrams,
        "bigrams": bigrams,
        "trigrams": trigrams,
    }


def _seed(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:12], 16)


def _inject_pattern(sentence: str) -> str:
    seed = _seed(sentence)
    phrase = _TELL_PHRASES[seed % len(_TELL_PHRASES)]
    if phrase.endswith(",") or phrase.endswith("that"):
        return f"{phrase} {sentence[0].lower() + sentence[1:]}"
    words = sentence.split()
    position = 1 + (seed // 7) % max(len(words) - 1, 1)
    words.insert(position, phrase)
    return " ".join(words)


def _corrupt(sentence: str) -> str:
    seed = _seed(sentence)
    words = sentence.split()
    if len(words) < 4:
        return sentence + " " + sentence
    mode = (seed // 11) % 4
    if mode == 0:
        del words[1 + (seed // 13) % (len(words) - 2)]
    elif mode == 1:
        position = 1 + (seed // 13) % (len(words) - 1)
        words.insert(position, words[position])
    elif mode == 2:
        position = 1 + (seed // 13) % (len(words) - 2)
        words[position], words[position + 1] = words[position + 1], words[position]
    else:
        words.append(words[0].lower())
    return " ".join(words)


_FANCY = {
    "use": "utilize",
    "used": "utilized",
    "show": "showcase",
    "shows": "showcases",
    "important": "pivotal",
    "help": "facilitate",
    "many": "numerous",
    "good": "robust",
    "make": "foster",
    "made": "fostered",
    "start": "commence",
    "end": "conclude",
    "big": "comprehensive",
    "think": "delve into",
    "look": "examine",
}

_CONNECTORS = ("Moreover,", "Furthermore,", "In addition,", "Notably,")


def _ai_polish(sentence: str) -> str:
    """Stack AI-style tells: a formal connector plus inflated word choices."""
    seed = _seed(sentence)
    words = sentence.split()
    swapped = [_FANCY.get(word.lower().rstrip(",."), word) for word in words]
    return f"{_CONNECTORS[seed % len(_CONNECTORS)]} {' '.join(swapped)}"


def _feature_vector(source: str, candidate: str, model: dict[str, Any]) -> list[float]:
    raw = ml_engine.features(source, candidate, model=model)
    return [float(raw.get(name, 0.0)) for name in _FEATURES]


def _examples(sentences: list[str], model: dict[str, Any]) -> tuple[list[list[float]], list[int]]:
    rows: list[list[float]] = []
    labels: list[int] = []
    for sentence in sentences:
        rows.append(_feature_vector(sentence, sentence, model))
        labels.append(1)
        for negative in (_inject_pattern(sentence), _corrupt(sentence), _ai_polish(sentence)):
            rows.append(_feature_vector(sentence, negative, model))
            labels.append(0)
    return rows, labels


def _sigmoid(value: float) -> float:
    value = max(-40.0, min(40.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _train_logistic(
    rows: list[list[float]],
    labels: list[int],
    *,
    epochs: int = 220,
    learning_rate: float = 0.25,
    l2: float = 1e-3,
) -> dict[str, Any]:
    if not rows:
        return {
            "features": _FEATURES,
            "mean": [0.0] * len(_FEATURES),
            "std": [1.0] * len(_FEATURES),
            "weights": [0.0] * len(_FEATURES),
            "bias": 0.0,
        }
    n = len(rows)
    d = len(_FEATURES)
    mean = [sum(row[j] for row in rows) / n for j in range(d)]
    std = []
    for j in range(d):
        variance = sum((row[j] - mean[j]) ** 2 for row in rows) / n
        std.append(math.sqrt(variance) if variance > 1e-12 else 1.0)
    scaled = [
        [(row[j] - mean[j]) / std[j] for j in range(d)]
        for row in rows
    ]
    weights = [0.0] * d
    bias = 0.0
    positive = sum(labels)
    negative = n - positive
    weight_pos = n / (2.0 * positive) if positive else 1.0
    weight_neg = n / (2.0 * negative) if negative else 1.0
    for _ in range(epochs):
        grad_w = [0.0] * d
        grad_b = 0.0
        for x, label in zip(scaled, labels):
            z = bias + sum(weights[j] * x[j] for j in range(d))
            error = (_sigmoid(z) - label) * (weight_pos if label else weight_neg)
            grad_b += error
            for j in range(d):
                grad_w[j] += error * x[j]
        for j in range(d):
            weights[j] -= learning_rate * (grad_w[j] / n + l2 * weights[j])
        bias -= learning_rate * grad_b / n
    return {
        "features": _FEATURES,
        "mean": [round(value, 6) for value in mean],
        "std": [round(value, 6) for value in std],
        "weights": [round(value, 6) for value in weights],
        "bias": round(bias, 6),
    }


def _predict(row: list[float], classifier: dict[str, Any]) -> float:
    mean = classifier["mean"]
    std = classifier["std"]
    weights = classifier["weights"]
    z = float(classifier["bias"])
    for index, value in enumerate(row):
        z += weights[index] * ((value - mean[index]) / (std[index] or 1.0))
    return _sigmoid(z)


def _auroc(scores: list[float], labels: list[int]) -> float:
    positives = sum(1 for label in labels if label == 1)
    negatives = len(labels) - positives
    if not positives or not negatives:
        return 0.0
    ordered = sorted(zip(scores, labels), key=lambda item: item[0])
    rank_sum = 0.0
    index = 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and ordered[end][0] == ordered[index][0]:
            end += 1
        average_rank = (index + 1 + end) / 2.0
        for position in range(index, end):
            if ordered[position][1] == 1:
                rank_sum += average_rank
        index = end
    return round(
        (rank_sum - positives * (positives + 1) / 2.0) / (positives * negatives), 4
    )


def _metrics(
    rows: list[list[float]], labels: list[int], classifier: dict[str, Any]
) -> dict[str, Any]:
    if not rows:
        return {"examples": 0, "accuracy": None, "auroc": None}
    scores = [_predict(row, classifier) for row in rows]
    correct = sum(
        1 for score, label in zip(scores, labels)
        if (score >= 0.5) == (label == 1)
    )
    return {
        "examples": len(rows),
        "accuracy": round(correct / len(rows), 4),
        "auroc": _auroc(scores, labels),
    }


def _perplexity(sentences: list[str], model: dict[str, Any]) -> float | None:
    if not sentences:
        return None
    total_words = 0
    total_log = 0.0
    for sentence in sentences[:400]:
        words = len(ml_engine.tokenize(sentence))
        if not words:
            continue
        total_log += ml_engine.lm_logprob(sentence, model) * words
        total_words += words
    if not total_words:
        return None
    return round(math.exp(-total_log / total_words), 3)


def build(
    corpus: Path,
    *,
    extra: Path | None = None,
    heldout_books: int = 3,
    max_sentences: int = 3000,
) -> dict[str, Any]:
    """Train the LM + logistic reranker from local text files.

    ``corpus`` keeps its book split: the last ``heldout_books`` files are held
    out for honest metrics. ``extra`` (for example Wikipedia extracts) only
    feeds the LM and the classifier training set; it is never held out.
    """
    paths = _files(corpus)
    if not paths:
        raise FileNotFoundError(f"No .txt corpus files found at {corpus}")
    extra_paths = _files(extra) if extra is not None else []
    if len(paths) >= 5 and heldout_books > 0:
        heldout_paths = paths[-heldout_books:]
        train_paths = paths[:-heldout_books]
    else:
        heldout_paths = []
        train_paths = paths
    lm = _build_lm(train_paths + extra_paths)
    model: dict[str, Any] = {
        "version": "ml-v1",
        "trained_at": date.today().isoformat(),
        "corpus": {
            "books": len(paths),
            "train_books": len(train_paths),
            "heldout_books": len(heldout_paths),
            "extra_files": len(extra_paths),
            "train_tokens": lm["total"],
            "vocab_size": lm["vocab_size"],
            "unigrams": len(lm["unigrams"]),
            "bigrams": len(lm["bigrams"]),
            "trigrams": len(lm["trigrams"]),
        },
        "lm": lm,
    }
    train_sentences = _sample_sentences(train_paths + extra_paths, max_sentences)
    heldout_sentences = (
        _sample_sentences(heldout_paths, max(100, max_sentences // 2))
        if heldout_paths else []
    )
    train_rows, train_labels = _examples(train_sentences, model)
    heldout_rows, heldout_labels = _examples(heldout_sentences, model)
    if heldout_rows:
        # Keep the held-out books out of the shipped classifier so the reported
        # held-out metrics describe exactly the model that ships.
        final_rows, final_labels = train_rows, train_labels
        probe = _train_logistic(final_rows, final_labels)
        heldout_metrics = _metrics(heldout_rows, heldout_labels, probe)
    else:
        split = max(1, int(len(train_rows) * 0.8))
        final_rows, final_labels = train_rows[:split], train_labels[:split]
        probe = _train_logistic(final_rows, final_labels)
        heldout_metrics = _metrics(train_rows[split:], train_labels[split:], probe)
    classifier = _train_logistic(final_rows, final_labels)
    model["classifier"] = classifier
    model["metrics"] = {
        **heldout_metrics,
        "train_examples": len(final_rows),
        "lm_heldout_perplexity": _perplexity(heldout_sentences, model),
        "corpus_sentences": len(train_sentences) + len(heldout_sentences),
    }
    model["tokens"] = lm["total"]
    return model


def save(model: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix == ".gz":
        with open(output, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
                handle.write(
                    json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                )
    else:
        output.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the local pure-Python ML model.")
    parser.add_argument("--corpus", default="data/corpus", help="Directory or file of UTF-8 text.")
    parser.add_argument("--extra", default=None, help="Optional extra training text (never held out).")
    parser.add_argument("--output", default=str(_DEFAULT_OUTPUT), help="Where to write the model artifact (.gz or .json).")
    parser.add_argument("--max-sentences", type=int, default=3000)
    args = parser.parse_args(argv)
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"Corpus not found: {corpus}")
        return 1
    extra = Path(args.extra) if args.extra else None
    model = build(corpus, extra=extra, max_sentences=max(1, args.max_sentences))
    output = Path(args.output)
    save(model, output)
    try:
        size_mb = output.stat().st_size / 1e6
    except OSError:
        size_mb = 0.0
    metrics = model.get("metrics") or {}
    print(
        f"Wrote {output} ({size_mb:.2f} MB) | tokens={model['tokens']} "
        f"heldout_acc={metrics.get('accuracy')} heldout_auroc={metrics.get('auroc')} "
        f"lm_ppl={metrics.get('lm_heldout_perplexity')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
