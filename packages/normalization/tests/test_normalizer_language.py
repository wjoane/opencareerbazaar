from __future__ import annotations

from opencareerbazaar_shared.enums import CefrLevel, LanguageRequirement
from opencareerbazaar_normalization.normalizers.language import (
    _LANG_MAP,
    _requirement_from_hint,
    parse_actiris_languages_html,
)


def test_actiris_two_languages_with_cefr_breakdown() -> None:
    html = """
    <ul class="cl-no-padding">
      <li>
        <h4>Néérlandais (atout)</h4>
        <ul>
          <li>Comprendre : Expérimenté - (C1)</li>
          <li>Écrire : Expérimenté - (C1)</li>
          <li>Lire : Expérimenté - (C1)</li>
          <li>Parler : Expérimenté - (C1)</li>
        </ul>
      </li>
      <li>
        <h4>Anglais (atout)</h4>
        <ul>
          <li>Comprendre : Expérimenté - (C1)</li>
          <li>Écrire : Expérimenté - (B2)</li>
          <li>Lire : Expérimenté - (C1)</li>
          <li>Parler : Expérimenté - (C1)</li>
        </ul>
      </li>
    </ul>
    """
    langs = parse_actiris_languages_html(html)
    assert len(langs) == 2
    nl = next(language for language in langs if language.language_iso639_1 == "nl")
    assert nl.level == CefrLevel.C1
    assert nl.requirement == LanguageRequirement.PREFERRED
    assert nl.skills_breakdown == {"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"}

    en = next(language for language in langs if language.language_iso639_1 == "en")
    assert en.skills_breakdown == {"understand": "c1", "write": "b2", "read": "c1", "speak": "c1"}
    assert en.level == CefrLevel.B2


def test_empty_html_returns_empty() -> None:
    assert parse_actiris_languages_html("") == []
    assert parse_actiris_languages_html(None) == []


def test_lang_map_keys_are_accent_folded() -> None:
    for key in _LANG_MAP:
        assert key == key.encode("ascii", "ignore").decode("ascii"), (
            f"key {key!r} contains non-ASCII — accent folding not applied"
        )
    assert _LANG_MAP.get("francais") == "fr"


def test_requirement_hint_accent_insensitive() -> None:
    assert _requirement_from_hint("Préférable") == LanguageRequirement.PREFERRED
    assert _requirement_from_hint("preferable") == LanguageRequirement.PREFERRED
