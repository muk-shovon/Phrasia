"""Request models for the JSON API."""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from backend.config import MAX_INPUT_CHARS


class HumanizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)
    intensity: str | None = Field(default=None, max_length=20)
    variation: int = Field(default=0, ge=0, le=1000000)
    clean_invisible: bool = True
    replace_dashes: bool = True
    straight_quotes: bool = True


class SentenceRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)
    replace_dashes: bool = True
    straight_quotes: bool = True


class FeedbackRequest(BaseModel):
    action: str = Field(pattern="^(accepted|rejected|edited)$")
    version_id: int | None = Field(default=None, ge=1)
    sentence_idx: int | None = Field(default=None, ge=0)
    operation: str = Field(default="keep", max_length=40)
    source_text: str = Field(default="", max_length=4000)
    final_text: str = Field(default="", max_length=8000)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)


class SettingsUpdate(BaseModel):
    mode: str | None = Field(default=None, max_length=20)
    tone: str | None = Field(default=None, max_length=40)
    variation_mode: str | None = Field(default=None, max_length=20)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    target_score: float | None = Field(default=None, ge=0, le=100)
    max_rounds: int | None = Field(default=None, ge=1, le=4)
    skip_extra_rounds_if_clean: bool | None = None
    keep_unchanged_percent: float | None = Field(default=None, ge=0, le=100)
    locked_keywords: list[Annotated[str, Field(max_length=120)]] | None = Field(default=None, max_length=200)
    groq_api_key: str | None = Field(default=None, max_length=200)

    @field_validator("locked_keywords")
    @classmethod
    def _dedupe_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        seen: list[str] = []
        for item in value:
            text = item.strip()
            if text and text not in seen:
                seen.append(text)
        return seen


class CalibrationRequest(BaseModel):
    detector_name: str = Field(default="", max_length=120)
    external_percent: float = Field(default=0, ge=0, le=100)
    flagged_sentences: list[Annotated[str, Field(max_length=2000)]] = Field(
        default_factory=list, max_length=100
    )
    proxy_score: float = Field(default=0, ge=0, le=100)
    feature_snapshot: dict[
        Annotated[str, Field(max_length=120)],
        Annotated[str, Field(max_length=2000)] | float | int | bool,
    ] = Field(default_factory=dict, max_length=100)


class TextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)


class ExportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    title: str | None = Field(default=None, max_length=200)


class ReferenceRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
