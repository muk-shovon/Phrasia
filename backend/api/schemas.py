"""Request models for the JSON API."""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from backend.config import MAX_INPUT_CHARS, PURPOSES


class HumanizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)
    intensity: str | None = Field(default=None, max_length=20)
    variation: int = Field(default=0, ge=0, le=1000000)
    clean_invisible: bool = True
    replace_dashes: bool = True
    straight_quotes: bool = True
    purpose: str = Field(default="general", max_length=40)
    # Explicit edit level 1-10. None keeps the legacy strength mapping.
    level: int | None = Field(default=None, ge=1, le=10)
    # Optional: None means "use the stored Settings list".
    locked_keywords: list[Annotated[str, Field(max_length=120)]] | None = Field(
        default=None, max_length=200
    )

    @field_validator("purpose")
    @classmethod
    def _normalise_purpose(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return text if text in PURPOSES else "general"

    @field_validator("locked_keywords")
    @classmethod
    def _dedupe_locked_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        seen: list[str] = []
        for item in value:
            text = item.strip()
            if text and text not in seen:
                seen.append(text)
        return seen


class ProofreadRequest(BaseModel):
    """Local proofread: compare a rewrite with its original. Never edits."""

    original: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    rewritten: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    purpose: str = Field(default="general", max_length=40)
    tone: str = Field(default="neutral", max_length=40)

    @field_validator("purpose")
    @classmethod
    def _normalise_purpose(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return text if text in PURPOSES else "general"

    @field_validator("tone")
    @classmethod
    def _normalise_tone(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return text or "neutral"


class SentenceRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)
    level: int | None = Field(default=None, ge=1, le=10)
    replace_dashes: bool = True
    straight_quotes: bool = True


class AlternativesRequest(BaseModel):
    """Alternatives are generated only when the user explicitly asks."""

    text: str = Field(min_length=1, max_length=2000)
    intent: str = Field(default="natural", max_length=20)
    tone: str = Field(default="casual", max_length=40)
    strength: str = Field(default="medium", max_length=20)
    purpose: str = Field(default="general", max_length=40)
    limit: int = Field(default=3, ge=1, le=5)
    locked_keywords: list[Annotated[str, Field(max_length=120)]] | None = Field(
        default=None, max_length=200
    )

    @field_validator("intent")
    @classmethod
    def _normalise_intent(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return text if text in {"conservative", "natural", "concise"} else "natural"

    @field_validator("purpose")
    @classmethod
    def _normalise_purpose(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return text if text in PURPOSES else "general"

    @field_validator("locked_keywords")
    @classmethod
    def _dedupe_locked_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        seen: list[str] = []
        for item in value:
            text = item.strip()
            if text and text not in seen:
                seen.append(text)
        return seen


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
    purpose: str | None = Field(default=None, max_length=40)
    variation_mode: str | None = Field(default=None, max_length=20)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    target_score: float | None = Field(default=None, ge=0, le=100)
    max_rounds: int | None = Field(default=None, ge=1, le=4)
    skip_extra_rounds_if_clean: bool | None = None
    keep_unchanged_percent: float | None = Field(default=None, ge=0, le=100)
    locked_keywords: list[Annotated[str, Field(max_length=120)]] | None = Field(default=None, max_length=200)
    groq_api_key: str | None = Field(default=None, max_length=200)
    engine_mode: str | None = Field(default=None, max_length=20)
    offline_ml_enabled: bool | None = None
    offline_ml_url: str | None = Field(default=None, max_length=300)
    offline_ml_model: str | None = Field(default=None, max_length=120)

    @field_validator("purpose")
    @classmethod
    def _normalise_settings_purpose(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip().lower()
        return text if text in PURPOSES else "general"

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


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class ConsentRequest(BaseModel):
    granted: bool


class CheckoutRequest(BaseModel):
    plan: str = Field(min_length=1, max_length=40)


class DeleteAccountRequest(BaseModel):
    confirm: bool = False
    password: str | None = Field(default=None, max_length=200)


class ReferenceRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
