"""Edit levels 1-10: explicit targets shared by the engine, prompt and eval.

The table lives in ``configs/levels.yaml`` so product code, docs and the
evaluator read one source. The local engine applies the rule/operation lists;
the Groq prompt receives the same targets as a brief. The evaluator measures
the restructured and lexical rates and the meaning-safety curve.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
LEVELS_PATH = ROOT / "configs" / "levels.yaml"
RULES_PATH = ROOT / "backend" / "engine" / "data" / "rules.json"

_KNOWN_OPS = {
    "cut_empty_filler", "split_participial", "split_restrictive", "shallow_ing",
    "repeated_opening", "clause", "drop_initial_adverbial", "move_initial_adverbial",
    "appositive", "dash_appositive", "participial", "list", "triad_reshape", "split",
    "merge", "front_phrase",
}
_KNOWN_CLAUSE = {"none", "limited", "allowed"}


@dataclass(frozen=True)
class LevelSpec:
    level: int
    label: str
    description: str
    engine_strength: str
    ai_strength: str
    allow_skill_fixes: bool
    max_sentences_restructured_pct: float
    lexical_substitution_rate: float
    clause_reordering: str
    burstiness_target_cv: float
    restructure_bias: float
    allowed_rules: tuple[str, ...] = field(default_factory=tuple)
    allowed_structural_ops: tuple[str, ...] = field(default_factory=tuple)
    forbidden: tuple[str, ...] = field(default_factory=tuple)
    meaning_damage_threshold: float = 0.03
    min_fact_recall: float = 0.96
    shipped: bool = False
    unshipped_reason: str = ""

    @property
    def allows_rule(self) -> bool:
        """An empty list means "no rule-level edits" for levels 1-10."""
        return bool(self.allowed_rules)

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "label": self.label,
            "description": self.description,
            "engine_strength": self.engine_strength,
            "ai_strength": self.ai_strength,
            "allow_skill_fixes": self.allow_skill_fixes,
            "max_sentences_restructured_pct": self.max_sentences_restructured_pct,
            "lexical_substitution_rate": self.lexical_substitution_rate,
            "clause_reordering": self.clause_reordering,
            "burstiness_target_cv": self.burstiness_target_cv,
            "restructure_bias": self.restructure_bias,
            "allowed_rules": list(self.allowed_rules),
            "allowed_structural_ops": list(self.allowed_structural_ops),
            "forbidden": list(self.forbidden),
            "meaning_damage_threshold": self.meaning_damage_threshold,
            "min_fact_recall": self.min_fact_recall,
            "shipped": self.shipped,
            "unshipped_reason": self.unshipped_reason,
        }

    def prompt_brief(self) -> str:
        """Concrete numbers for the Groq prompt, never a vague adjective."""
        forbidden = ", ".join(self.forbidden) if self.forbidden else "none"
        return (
            f"Edit level {self.level}/10 ({self.label}): restructure at most "
            f"{self.max_sentences_restructured_pct:g}% of sentences; lexical "
            f"substitution target {self.lexical_substitution_rate:.0%}; clause "
            f"reordering {self.clause_reordering}; target sentence-length "
            f"variation CV {self.burstiness_target_cv:.2f}. Forbidden: {forbidden}. "
            "Facts, names, numbers and protected spans always win over these targets."
        )


def _spec_from_dict(level: int, data: dict[str, Any]) -> LevelSpec:
    return LevelSpec(
        level=level,
        label=str(data.get("label") or f"Level {level}"),
        description=str(data.get("description") or ""),
        engine_strength=str(data.get("engine_strength") or "medium"),
        ai_strength=str(data.get("ai_strength") or "standard"),
        allow_skill_fixes=bool(data.get("allow_skill_fixes", True)),
        max_sentences_restructured_pct=float(
            data.get("max_sentences_restructured_pct", 0)
        ),
        lexical_substitution_rate=float(data.get("lexical_substitution_rate", 0)),
        clause_reordering=str(data.get("clause_reordering") or "none"),
        burstiness_target_cv=float(data.get("burstiness_target_cv", 0)),
        restructure_bias=float(data.get("restructure_bias", 0)),
        allowed_rules=tuple(str(item) for item in data.get("allowed_rules") or ()),
        allowed_structural_ops=tuple(
            str(item) for item in data.get("allowed_structural_ops") or ()
        ),
        forbidden=tuple(str(item) for item in data.get("forbidden") or ()),
        meaning_damage_threshold=float(data.get("meaning_damage_threshold", 0.03)),
        min_fact_recall=float(data.get("min_fact_recall", 0.96)),
        shipped=bool(data.get("shipped", False)),
        unshipped_reason=str(data.get("unshipped_reason") or ""),
    )


@lru_cache(maxsize=1)
def _config() -> dict[str, Any]:
    raw = yaml.safe_load(LEVELS_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("configs/levels.yaml must be a mapping")
    return raw


@lru_cache(maxsize=1)
def all_levels() -> dict[int, LevelSpec]:
    raw = _config()
    entries = raw.get("levels")
    if not isinstance(entries, dict):
        raise ValueError("configs/levels.yaml needs a levels mapping")
    levels: dict[int, LevelSpec] = {}
    for key, value in entries.items():
        try:
            number = int(key)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"level key {key!r} is not an integer") from exc
        if not isinstance(value, dict):
            raise ValueError(f"level {number} must be a mapping")
        levels[number] = _spec_from_dict(number, value)
    expected = set(range(1, 11))
    missing = expected - set(levels)
    if missing:
        raise ValueError(f"levels.yaml is missing levels: {sorted(missing)}")
    _validate(levels)
    return dict(sorted(levels.items()))


def _validate(levels: dict[int, LevelSpec]) -> None:
    known_rules = {str(item["id"]) for item in json.loads(RULES_PATH.read_text(encoding="utf-8"))}
    previous = None
    for number, spec in levels.items():
        if spec.engine_strength not in {"light", "medium", "heavy"}:
            raise ValueError(f"level {number}: invalid engine_strength")
        if spec.ai_strength not in {"light", "standard", "deep"}:
            raise ValueError(f"level {number}: invalid ai_strength")
        if spec.clause_reordering not in _KNOWN_CLAUSE:
            raise ValueError(f"level {number}: invalid clause_reordering")
        unknown = set(spec.allowed_rules) - known_rules
        if unknown:
            raise ValueError(f"level {number}: unknown rules {sorted(unknown)}")
        unknown_ops = set(spec.allowed_structural_ops) - _KNOWN_OPS
        if unknown_ops:
            raise ValueError(f"level {number}: unknown structural ops {sorted(unknown_ops)}")
        if not 0 <= spec.max_sentences_restructured_pct <= 100:
            raise ValueError(f"level {number}: restructure percent out of range")
        if not 0 <= spec.lexical_substitution_rate <= 1:
            raise ValueError(f"level {number}: lexical rate out of range")
        if spec.burstiness_target_cv < 0:
            raise ValueError(f"level {number}: burstiness target must be >= 0")
        if spec.shipped and not 0 <= spec.meaning_damage_threshold <= 1:
            raise ValueError(f"level {number}: meaning_damage_threshold out of range")
        if previous is not None:
            if spec.max_sentences_restructured_pct < previous.max_sentences_restructured_pct:
                raise ValueError(f"level {number}: restructure target must not fall")
            if spec.lexical_substitution_rate < previous.lexical_substitution_rate:
                raise ValueError(f"level {number}: lexical target must not fall")
            if len(spec.allowed_structural_ops) < len(previous.allowed_structural_ops):
                raise ValueError(f"level {number}: structural op set may not shrink")
        previous = spec


def get(level: int | str | None) -> LevelSpec | None:
    if level is None or level == "":
        return None
    try:
        number = int(level)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid level: {level!r}") from exc
    levels = all_levels()
    if number not in levels:
        raise ValueError(f"Level must be between 1 and 10, got {number}")
    return levels[number]


def default_level() -> int:
    scale = _config().get("scale") or {}
    try:
        return int(scale.get("default", 5))
    except (TypeError, ValueError):
        return 5


def shipped() -> dict[int, LevelSpec]:
    return {number: spec for number, spec in all_levels().items() if spec.shipped}


def for_strength(strength: str | None) -> LevelSpec:
    """Legacy strength -> the closest level (keeps old callers stable)."""
    name = (strength or "standard").strip().lower()
    mapping = {"light": 2, "basic": 2, "medium": 5, "standard": 5,
               "heavy": 8, "aggressive": 8, "deep": 8, "enhanced": 8, "ninja": 8}
    return all_levels()[mapping.get(name, default_level())]


def validate() -> dict[str, Any]:
    levels = all_levels()
    return {
        "version": _config().get("version", 1),
        "default": default_level(),
        "levels": [spec.as_dict() for spec in levels.values()],
        "shipped": [number for number, spec in levels.items() if spec.shipped],
        "unshipped": [number for number, spec in levels.items() if not spec.shipped],
    }
