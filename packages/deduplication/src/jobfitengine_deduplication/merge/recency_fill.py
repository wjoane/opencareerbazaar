"""Default merge: most-recent-non-null wins per field; older fills NULLs."""

from __future__ import annotations

from typing import Any, ClassVar

from jobfitengine_shared.logging import get_logger

from ..contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    MergedCluster,
)
from ..enums import MatchReason

_log = get_logger("deduplication", "general")


_SCALAR_FIELDS = (
    "title",
    "description_markdown",
    "description_plain",
    "posted_at",
    "valid_through",
    "language_of_listing",
    "employment_type",
    "contract_term",
    "seniority",
    "category",
    "job_team",
    "job_department",
    "remote_policy",
    "work_from_anywhere",
    "wfa_days_per_year",
    "timezone_overlap_hours",
    "relocation_offered",
    "visa_sponsorship",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "salary_equity",
    "salary_commission",
    "experience_min_years",
    "experience_max_years",
    "education_min",
)


class RecencyFillStrategy:
    name: ClassVar[str] = "recency-fill-v1"

    def merge(
        self,
        members: list[ClusterMember],
        *,
        match_reason: MatchReason,
    ) -> MergedCluster:
        if not members:
            raise ValueError("RecencyFillStrategy.merge requires at least one member")

        _log.debug("merge started", member_count=len(members), match_reason=match_reason.value)

        ordered = sorted(members, key=lambda m: (m.normalized_at, str(m.job_id)), reverse=True)

        scalar_kwargs: dict[str, Any] = {}
        for field in _SCALAR_FIELDS:
            scalar_kwargs[field] = self._first_non_null(ordered, field)

        scalar_kwargs["title"] = scalar_kwargs.get("title") or ordered[0].view.title
        scalar_kwargs["description_markdown"] = (
            scalar_kwargs.get("description_markdown") or ordered[0].view.description_markdown
        )

        scalar_kwargs["skills"] = self._union_skills(ordered)

        canonical_view = ClusterCanonicalView(**scalar_kwargs)
        locations = self._merge_locations(ordered)
        languages = self._merge_languages(ordered)

        result = MergedCluster(
            canonical=canonical_view,
            locations=locations,
            languages=languages,
            match_reason=match_reason,
        )
        _log.debug(
            "merge complete",
            member_count=len(members),
            skills_count=len(result.canonical.skills or []),
            locations_count=len(result.locations),
            languages_count=len(result.languages),
        )
        return result

    @staticmethod
    def _first_non_null(ordered: list[ClusterMember], field: str) -> Any:
        for m in ordered:
            value = getattr(m.view, field)
            if value is not None:
                return value
        return None

    @staticmethod
    def _union_skills(ordered: list[ClusterMember]) -> list[str] | None:
        seen_lower: set[str] = set()
        out: list[str] = []
        for m in ordered:
            if not m.view.skills:
                continue
            for skill in m.view.skills:
                key = skill.lower()
                if key in seen_lower:
                    continue
                seen_lower.add(key)
                out.append(skill)
        return out or None

    _CEFR_ORDER: ClassVar[tuple[str, ...]] = (
        "a1",
        "a2",
        "b1",
        "b2",
        "c1",
        "c2",
        "native",
    )
    _REQUIREMENT_ORDER: ClassVar[dict[str, int]] = {
        "required": 2,
        "preferred": 1,
        "nice_to_have": 0,
    }

    @classmethod
    def _merge_locations(
        cls,
        ordered: list[ClusterMember],
    ) -> list[ClusterLocationRow]:
        seen: dict[tuple[str | None, str | None, str | None], ClusterLocationRow] = {}
        for m in ordered:
            for loc in m.locations:
                key = (loc.country_iso2, loc.region, loc.city)
                seen.setdefault(key, loc)

        if not seen:
            return []

        newest_primary_key: tuple[str | None, str | None, str | None] | None = None
        if ordered[0].locations:
            for loc in ordered[0].locations:
                if loc.is_primary:
                    newest_primary_key = (loc.country_iso2, loc.region, loc.city)
                    break

        ordered_keys = sorted(
            seen.keys(),
            key=lambda k: (
                k[0] is None,
                k[0] or "",
                k[1] is None,
                k[1] or "",
                k[2] is None,
                k[2] or "",
            ),
        )
        out: list[ClusterLocationRow] = []
        for key in ordered_keys:
            row = seen[key]
            is_primary = key == newest_primary_key
            out.append(
                ClusterLocationRow(
                    raw_text=row.raw_text,
                    country_iso2=row.country_iso2,
                    region=row.region,
                    city=row.city,
                    is_primary=is_primary,
                )
            )
        return out

    @classmethod
    def _merge_languages(
        cls,
        ordered: list[ClusterMember],
    ) -> list[ClusterLanguageRow]:
        per_lang: dict[str, list[tuple[int, ClusterLanguageRow]]] = {}
        for idx, m in enumerate(ordered):
            for lang in m.languages:
                per_lang.setdefault(lang.language_iso639_1, []).append((idx, lang))

        out: list[ClusterLanguageRow] = []
        for lang_code in sorted(per_lang.keys()):
            entries = per_lang[lang_code]
            level = cls._most_restrictive_level([e[1].level for e in entries])
            requirement = cls._most_restrictive_requirement([e[1].requirement for e in entries])
            newest = min(entries, key=lambda e: e[0])[1]
            out.append(
                ClusterLanguageRow(
                    language_iso639_1=lang_code,
                    requirement=requirement,
                    level=level,
                    skills_breakdown=newest.skills_breakdown,
                    raw_text=newest.raw_text,
                )
            )
        return out

    @classmethod
    def _most_restrictive_level(cls, levels: list[Any]) -> Any:
        ranked = [lvl for lvl in levels if lvl is not None]
        if not ranked:
            return None
        return max(ranked, key=lambda lvl: cls._CEFR_ORDER.index(lvl.value))

    @classmethod
    def _most_restrictive_requirement(cls, reqs: list[Any]) -> Any:
        ranked = [r for r in reqs if r is not None]
        if not ranked:
            return None
        return max(ranked, key=lambda r: cls._REQUIREMENT_ORDER[r.value])
