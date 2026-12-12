"""Small, dependency-free English inflection helpers for meaning guards."""
from __future__ import annotations

import re

_IRREGULAR = {
    "be": {"It": "is", "They": "are"},
    "do": {"It": "does"},
    "go": {"It": "goes"},
    "have": {"It": "has"},
}


def infinitive(gerund: str) -> str:
    value = (gerund or "").lower()
    if value.endswith("ying"):
        stem = value[:-3]
        if len(stem) == 2 and stem.endswith("y"):
            return stem[0] + "ie"  # lying -> lie, dying -> die
    if not value.endswith("ing") or len(value) < 5:
        return value
    stem = value[:-3]
    if len(stem) >= 5 and stem.endswith(("nc", "rc")):
        return stem + "e"  # enhancing -> enhance, advancing -> advance
    if len(stem) >= 2 and stem[-1] == stem[-2] and stem[-1] not in "aeiouwxy":
        return stem[:-1]  # running -> run
    if stem.endswith("e"):
        return stem + "e"  # seeing -> see
    if re.search(r"[^aeiouy]$", stem) and re.search(r"[aeiou][^aeiouy]$", stem):
        return stem + "e"  # shaping -> shape, making -> make
    return stem  # playing -> play, working -> work


def present(gerund: str, subject: str) -> str:
    base = infinitive(gerund)
    singular = _IRREGULAR.get(base, {}).get("It")
    if singular is None:
        if re.search(r"[^aeiou]y$", base):
            singular = base[:-1] + "ies"
        elif re.search(r"(?:s|x|z|ch|sh)$", base):
            singular = base + "es"
        else:
            singular = base + "s"
    return base if subject != "It" else singular


def family(word: str) -> set[str]:
    """Regular inflection family only; used to recognise safe re-inflection."""
    value = (word or "").lower()
    out = {value}
    if value.endswith("ing") and len(value) > 4:
        out.add(infinitive(value))
        out.add(present(value, "It"))
    elif value.endswith("s") and len(value) > 3 and not value.endswith("ss"):
        base = value[:-2] if value.endswith("es") else value[:-1]
        if len(base) >= 2:
            out.add(base)
            out.add(base + "ing")
    return {item for item in out if item}
