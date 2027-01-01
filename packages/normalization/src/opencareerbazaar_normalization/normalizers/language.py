"""Language normalizer.

The MVP only knows how to parse the Actiris CEFR block (the one portal
that exposes structured per-skill levels). Other portals leave
``job_languages`` empty; enhancement fills the merged cluster's languages.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from opencareerbazaar_shared.enums import CefrLevel, LanguageRequirement
from opencareerbazaar_shared.text import normalize_for_match

from ..contracts import NormalizedLanguage

_LANG_MAP = {
    normalize_for_match(k): v
    for k, v in {
        "francais": "fr",
        "neerlandais": "nl",
        "anglais": "en",
        "allemand": "de",
        "espagnol": "es",
        "italien": "it",
        "portugais": "pt",
        "french": "fr",
        "dutch": "nl",
        "english": "en",
        "german": "de",
        "spanish": "es",
        "italian": "it",
        "portuguese": "pt",
    }.items()
}
_SKILL_MAP = {
    normalize_for_match(k): v
    for k, v in {
        "comprendre": "understand",
        "ecrire": "write",
        "lire": "read",
        "parler": "speak",
        "understand": "understand",
        "write": "write",
        "read": "read",
        "speak": "speak",
    }.items()
}
_CEFR_RE = re.compile(r"\b(A1|A2|B1|B2|C1|C2)\b", re.IGNORECASE)
_REQUIREMENT_HINT_RE = re.compile(r"\(([^)]+)\)")


def _min_cefr(levels: list[CefrLevel]) -> CefrLevel | None:
    order = [CefrLevel.A1, CefrLevel.A2, CefrLevel.B1, CefrLevel.B2, CefrLevel.C1, CefrLevel.C2]
    present = [level for level in order if level in levels]
    return present[0] if present else None


def _requirement_from_hint(hint: str) -> LanguageRequirement:
    h = normalize_for_match(hint)
    if h in {"atout", "preferable", "preferred", "nice"}:
        return LanguageRequirement.PREFERRED
    if h in {"obligatoire", "required"}:
        return LanguageRequirement.REQUIRED
    return LanguageRequirement.NICE_TO_HAVE


def parse_actiris_languages_html(html: str | None) -> list[NormalizedLanguage]:
    if not html or not html.strip():
        return []
    soup = BeautifulSoup(html, "lxml")
    out: list[NormalizedLanguage] = []

    for h4 in soup.find_all("h4"):
        title = h4.get_text(" ", strip=True)
        hint_match = _REQUIREMENT_HINT_RE.search(title)
        hint = hint_match.group(1) if hint_match else ""
        name = normalize_for_match(_REQUIREMENT_HINT_RE.sub("", title))
        iso = _LANG_MAP.get(name)
        if not iso:
            continue
        skills_breakdown: dict[str, str] = {}
        sibling_ul = h4.find_next("ul")
        if sibling_ul is not None:
            for li in sibling_ul.find_all("li"):
                txt = li.get_text(" ", strip=True)
                parts = txt.split(":", 1)
                if len(parts) != 2:
                    continue
                skill_key = _SKILL_MAP.get(normalize_for_match(parts[0]))
                cefr_match = _CEFR_RE.search(parts[1])
                if skill_key and cefr_match:
                    skills_breakdown[skill_key] = cefr_match.group(1).lower()
        levels = [CefrLevel(v) for v in skills_breakdown.values()]
        overall = _min_cefr(levels)
        out.append(
            NormalizedLanguage(
                language_iso639_1=iso,
                level=overall,
                requirement=_requirement_from_hint(hint),
                skills_breakdown=skills_breakdown or None,
                raw_text=title,
            )
        )
    return out
