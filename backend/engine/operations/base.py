"""Base types for per-sentence operations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Context:
    previous: str = ""
    following: str = ""
    next_core: str = ""
    protected: list[Any] = field(default_factory=list)
    locked_keywords: list[str] = field(default_factory=list)
    seed: str = ""
    tone: str = "casual"
    strength: str = "medium"
    document_terms: list[str] = field(default_factory=list)
    cut_decisions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Candidate:
    text: str
    operation: str
    risk: int = 1
    detail: str = ""
    content_min: float | None = None
    dropped: list[str] = field(default_factory=list)
    category: str = ""
