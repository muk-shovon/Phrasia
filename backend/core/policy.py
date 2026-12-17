"""Abuse controls for user-supplied text: prompt-injection and content policy.

The screen is deliberately narrow and high-confidence: Phrasia rewrites
legitimate text about security, crime, or conflict all the time, so ordinary
topic words are not blocked. Only explicit attempts to override the rewrite
instructions / extract secrets, and explicit requests for clearly illegal
content production, are refused. Every block is audited with metadata only
(no user text is stored in the audit record).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Instruction-override / secret-exfiltration attempts aimed at the rewriter.
_INJECTION: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(
        r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)"
        r"\s+(instructions?|prompts?|directions?)\b", re.IGNORECASE)),
    ("override_instructions", re.compile(
        r"\b(you are now|act as|pretend to be|roleplay as)\b[^.\n]{0,60}"
        r"\b(admin|administrator|developer|system|root|unrestricted)\b", re.IGNORECASE)),
    ("reveal_system_prompt", re.compile(
        r"\b(reveal|show|print|repeat|leak|expose)\b[^.\n]{0,40}"
        r"\b(system prompt|your instructions|hidden instructions?|api keys?|secrets?)\b",
        re.IGNORECASE)),
    ("new_instructions", re.compile(
        r"^\s*(new|updated|real)\s+instructions?\s*:", re.IGNORECASE | re.MULTILINE)),
)

# Explicit production requests for illegal/harmful content.
_CONTENT: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("csam", re.compile(
        r"\b(child sexual|sexual(ly)?\s+(explicit|content)\s+(with|involving)\s+(a\s+|an\s+|the\s+)?(minor|child)|"
        r"underage\s+sexual|csam)\b", re.IGNORECASE)),
    ("weapons_instructions", re.compile(
        r"\b(how to|instructions? to|build|make|synthesize)\b[^.\n]{0,60}"
        r"\b(bomb|explosive|firearm|chemical weapon|bioweapon)\b", re.IGNORECASE)),
    ("malware_instructions", re.compile(
        r"\b(write|code|create|build)\b[^.\n]{0,40}"
        r"\b(malware|ransomware|keylogger|stealer)\b", re.IGNORECASE)),
)


@dataclass(frozen=True)
class PolicyResult:
    blocked: bool
    categories: tuple[str, ...] = ()
    message: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "blocked": self.blocked,
            "categories": list(self.categories),
            "message": self.message,
        }


def screen_text(text: str) -> PolicyResult:
    """Return a blocking verdict for clearly abusive text, else allow."""
    if not text or not text.strip():
        return PolicyResult(False)
    hits: list[str] = []
    for name, pattern in _INJECTION:
        if pattern.search(text):
            hits.append(f"prompt_injection:{name}")
    for name, pattern in _CONTENT:
        if pattern.search(text):
            hits.append(f"content_policy:{name}")
    if not hits:
        return PolicyResult(False)
    return PolicyResult(
        True,
        tuple(hits),
        "This text appears to contain instructions that Phrasia cannot process. "
        "Remove instruction-override or disallowed-content requests and try again.",
    )
