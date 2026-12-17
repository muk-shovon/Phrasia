"""Training corpus book list stays separate from the frozen v1 eval dataset."""
from __future__ import annotations

from eval.build_dataset import BOOKS, TRAINING_BOOKS


def test_training_books_extend_the_eval_books_with_new_public_domain_titles() -> None:
    eval_keys = [book["key"] for book in BOOKS]
    assert eval_keys == ["sherlock", "pride", "origin", "wealth", "federalist", "souls"]
    keys = [book["key"] for book in TRAINING_BOOKS]
    assert len(keys) == len(set(keys))
    assert len(keys) >= 12
    assert {"huckfinn", "callwild", "greengables", "douglass", "walden", "jungle"} <= set(keys)
    for book in TRAINING_BOOKS:
        assert book["gutenberg"] > 0
        assert book["url"].startswith("https://www.gutenberg.org/")
        assert book["title"] and book["author"]
