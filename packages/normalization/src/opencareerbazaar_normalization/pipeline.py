"""NormalizationPipeline: orchestrates extractors + transformers + normalizers.

The pipeline is SQLAlchemy-free. The caller (NormalizationService in
``apps/api``) is responsible for upserting the resulting
``NormalizedJobVersion`` into Postgres.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import FieldMappingConfig, FieldStrategy
from .contracts import (
    ExtractionError,
    NormalizedCompany,
    NormalizedJobVersion,
)
from .enums import NormalizationStatus, ValidationStatus
from .extractors import ExtractionResult, ExtractorContext, ExtractorStrategy
from .extractors.css_selector import CssSelectorExtractor
from .extractors.enum_fuzzy import EnumFuzzyDefaults, EnumFuzzyMatcher
from .extractors.enum_mapping import EnumMappingExtractor
from .extractors.heuristic import HeuristicExtractor
from .extractors.html_to_markdown import HtmlToMarkdownExtractor
from .extractors.html_to_text import HtmlToTextExtractor
from .extractors.jsonpath import JsonPathExtractor
from .extractors.literal import LiteralExtractor
from .extractors.llm import LLMExtractor
from .extractors.regex import RegexExtractor
from .fingerprint import compute_fingerprint, compute_loose_fingerprint
from .normalizers.coerce import CANONICAL_FIELD_COERCERS, to_skill_list
from .normalizers.date import normalize_date
from .normalizers.language import parse_actiris_languages_html
from .normalizers.location import normalize_locations
from .normalizers.salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)
from .transformers.string_cleanup import clean_string
from .transformers.url_normalize import normalize_url
from .validators.format_check import is_iso_currency, is_valid_url
from .valueutils import is_blank as _is_blank, shorten as _shorten
from opencareerbazaar_llm_gateway import CompletionClient
from opencareerbazaar_shared.enums import ContractTerm, EmploymentType, RemotePolicy
from opencareerbazaar_shared.logging import get_logger, portal_log_scope

log = get_logger("normalization")


_URL_FIELDS = frozenset({"company_logo", "apply_url"})
_CURRENCY_FIELDS = frozenset({"salary_currency"})

# Canonical fields produced by _assemble() from another extracted
# field rather than a direct extraction. They get a synthetic meta
# entry so the validation pass can flag bad values (e.g. a malformed
# currency emitted by the Ashby salary normalizer) the same way it
# flags directly-extracted ones.
_DERIVED_VALIDATED_FIELDS = frozenset({"salary_currency"})

# Which extracted field a derived canonical field traces back to.
# Used purely for provenance in extraction_metadata.
_DERIVED_SOURCES: dict[str, tuple[str, ...]] = {
    "salary_currency": ("salary_ashby", "salary_min_raw"),
}


class NormalizationPipeline:
    """Stateless orchestrator. Construct once, run many."""

    def __init__(
        self,
        *,
        normalizer_version: str,
        enum_fuzzy_defaults: EnumFuzzyDefaults | None = None,
        completion_client: CompletionClient | None = None,
        completion_model: str | None = None,
    ) -> None:
        self._version = normalizer_version
        self._enum_defaults = enum_fuzzy_defaults or EnumFuzzyDefaults()
        self._strategies: dict[str, ExtractorStrategy] = {
            "jsonpath": JsonPathExtractor(),
            "regex": RegexExtractor(),
            "html_to_markdown": HtmlToMarkdownExtractor(),
            "html_to_text": HtmlToTextExtractor(),
            "css_selector": CssSelectorExtractor(),
            "literal": LiteralExtractor(),
            "heuristic": HeuristicExtractor(),
            "llm": LLMExtractor(completion_client, completion_model),
        }

    def run(
        self,
        *,
        envelope: dict[str, Any],
        config: FieldMappingConfig,
        company_name: str | None = None,
    ) -> NormalizedJobVersion:
        """Normalize one listing; all its log lines go to the listing's portal.

        ``company_name`` is the name already registered for the listing's company
        and replaces the extracted one. ATS boards often return only a URL slug,
        which would give the job a different fingerprint than its aggregator copy.
        """
        with portal_log_scope(envelope["portal_id"]):
            return self._normalize(envelope=envelope, config=config, company_name=company_name)

    def _normalize(
        self,
        *,
        envelope: dict[str, Any],
        config: FieldMappingConfig,
        company_name: str | None,
    ) -> NormalizedJobVersion:
        raw = envelope.get("raw") or {}
        extracted: dict[str, Any] = {}
        # Single shared dict: extractors read it via `extracted.<field>`,
        # _assemble consumes it downstream. Avoids drift between two copies.
        ctx = ExtractorContext(raw=raw, envelope=envelope, extracted=extracted)
        meta: dict[str, Any] = {}
        errors: list[ExtractionError] = []

        matchers: dict[str, EnumFuzzyMatcher] = {
            field: EnumFuzzyMatcher(mapping, self._enum_defaults)
            for field, mapping in config.enum_mappings.items()
        }
        enum_mapping_per_field: dict[str, EnumMappingExtractor] = {
            field: EnumMappingExtractor(matcher) for field, matcher in matchers.items()
        }

        for field, strategies in config.fields.items():
            result, attempts = self._try_strategies(
                field,
                strategies,
                ctx,
                enum_mapping_per_field,
            )
            meta[field] = {
                "strategy": result.strategy,
                "raw_value": _shorten(result.raw_value),
                "source_path": result.source_path,
                "validation_status": ValidationStatus.VALID.value
                if result.found
                else ValidationStatus.MISSING.value,
                "attempts": attempts,
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }
            if result.found:
                extracted[field] = result.raw_value
            else:
                errors.append(
                    ExtractionError(
                        field=field,
                        strategies_attempted=[s.strategy for s in strategies],
                        reason=result.error or "no strategy matched",
                    )
                )

        meta["_meta"] = {"normalizer_version": self._version}

        assembled = self._assemble(
            envelope=envelope, extracted=extracted, company_name=company_name
        )
        self._validate(
            meta=meta, assembled=assembled, errors=errors, extracted=extracted, config=config
        )
        partial = bool(errors)

        nv = NormalizedJobVersion(
            portal_id=envelope["portal_id"],
            external_id=envelope["external_id"],
            canonical_url=envelope["canonical_url"],
            content_hash=envelope.get("content_hash") or "sha256:unknown",
            normalizer_version=self._version,
            normalization_status=(
                NormalizationStatus.COMPLETED if assembled["title"] else NormalizationStatus.FAILED
            ),
            normalized_at=datetime.now(tz=timezone.utc),
            title=assembled["title"] or "(missing title)",
            description_markdown=assembled["description_markdown"],
            description_plain=assembled["description_plain"],
            apply_url=assembled["apply_url"],
            posted_at=assembled["posted_at"],
            valid_through=assembled["valid_through"],
            source_url=envelope.get("canonical_url", ""),
            employment_type=assembled["employment_type"],
            contract_term=assembled["contract_term"],
            remote_policy=assembled["remote_policy"],
            language_of_listing=assembled["language_of_listing"],
            seniority=assembled["seniority"],
            work_from_anywhere=assembled["work_from_anywhere"],
            wfa_days_per_year=assembled["wfa_days_per_year"],
            timezone_overlap_hours=assembled["timezone_overlap_hours"],
            relocation_offered=assembled["relocation_offered"],
            visa_sponsorship=assembled["visa_sponsorship"],
            experience_min_years=assembled["experience_min_years"],
            experience_max_years=assembled["experience_max_years"],
            education_min=assembled["education_min"],
            skills=assembled["skills"],
            category=assembled["category"],
            job_team=assembled["job_team"],
            job_department=assembled["job_department"],
            salary_min=assembled["salary_min"],
            salary_max=assembled["salary_max"],
            salary_currency=assembled["salary_currency"],
            salary_period=assembled["salary_period"],
            salary_equity=assembled["salary_equity"],
            salary_commission=assembled["salary_commission"],
            salary_tiers_raw=assembled["salary_tiers_raw"],
            skills_raw=assembled["skills_raw"],
            company=NormalizedCompany(
                name=assembled["company_name"] or "Unknown",
                logo_url=assembled["company_logo"],
            ),
            locations=assembled["locations"],
            languages=assembled["languages"],
            extraction_metadata=meta,
            extraction_errors=errors,
            partial=partial,
            fingerprint_hash=compute_fingerprint(
                title=assembled["title"],
                company_name=assembled["company_name"],
                primary_country=(
                    assembled["locations"][0].country_iso2 if assembled["locations"] else None
                ),
                primary_city=(assembled["locations"][0].city if assembled["locations"] else None),
                salary_min=assembled["salary_min"],
                salary_max=assembled["salary_max"],
                salary_currency=assembled["salary_currency"],
            ),
            fingerprint_loose=compute_loose_fingerprint(
                title=assembled["title"],
                company_name=assembled["company_name"],
                primary_country=(
                    assembled["locations"][0].country_iso2 if assembled["locations"] else None
                ),
                primary_city=(assembled["locations"][0].city if assembled["locations"] else None),
            ),
        )

        if errors:
            log.warn(
                "normalization partial or failed",
                portal_id=envelope["portal_id"],
                external_id=envelope["external_id"],
                fields_failed=len(errors),
                failed_fields=[e.field for e in errors],
                status=nv.normalization_status.value,
            )
        else:
            fields_ok = sum(
                1
                for v in meta.values()
                if isinstance(v, dict)
                and v.get("validation_status") == ValidationStatus.VALID.value
            )
            log.info(
                "normalization complete",
                portal_id=envelope["portal_id"],
                external_id=envelope["external_id"],
                fields_ok=fields_ok,
                fields_failed=0,
                status=nv.normalization_status.value,
            )
        return nv

    def _try_strategies(
        self,
        field: str,
        strategies: list[FieldStrategy],
        ctx: ExtractorContext,
        enum_mapping_per_field: dict[str, EnumMappingExtractor],
    ) -> tuple[ExtractionResult, list[dict[str, Any]]]:
        last: ExtractionResult = ExtractionResult(found=False, strategy="(none)")
        attempts: list[dict[str, Any]] = []
        for spec in strategies:
            extractor = (
                enum_mapping_per_field[field]
                if spec.strategy == "enum_mapping" and field in enum_mapping_per_field
                else self._strategies.get(spec.strategy)
            )
            if extractor is None:
                res = ExtractionResult(
                    found=False, strategy=spec.strategy, error=f"unknown strategy {spec.strategy!r}"
                )
            else:
                res = extractor.extract(spec, ctx)
            outcome = _classify(res)
            log.trace(
                "field extraction attempt", field=field, strategy=spec.strategy, outcome=outcome
            )
            attempts.append(
                {
                    "strategy": spec.strategy,
                    "source_path": res.source_path,
                    "outcome": outcome,
                    "error": res.error,
                }
            )
            if outcome == "ok":
                return res, attempts
            last = res
        if last.found:
            last = ExtractionResult(
                found=False,
                raw_value=last.raw_value,
                strategy=last.strategy,
                source_path=last.source_path,
                error="no strategy produced a non-blank value",
            )
        return last, attempts

    def _assemble(
        self,
        *,
        envelope: dict[str, Any],
        extracted: dict[str, Any],
        company_name: str | None,
    ) -> dict[str, Any]:
        """Apply transformers + normalizers, return the dict consumed by the contract."""
        raw_company_name = company_name or extracted.get("company_name") or extracted.get("company")
        raw_locations = extracted.get("primary_location")
        country_hint = "BE" if envelope.get("portal_id") == "actiris-brussels" else None

        description_html = extracted.get("description_html")
        description_md = ""
        if description_html:
            md_res = HtmlToMarkdownExtractor().extract(
                FieldStrategy(strategy="html_to_markdown", path="raw.__inline__"),
                ExtractorContext(
                    raw={"__inline__": description_html},
                    envelope={"raw": {"__inline__": description_html}},
                ),
            )
            if md_res.found:
                description_md = md_res.raw_value

        salary_data: NormalizedSalary = NormalizedSalary()
        if "salary_ashby" in extracted and isinstance(extracted["salary_ashby"], dict):
            salary_data = normalize_salary_from_ashby_compensation(extracted["salary_ashby"])
        elif extracted.get("salary_min_raw"):
            salary_data = normalize_salary_from_regex(
                raw_min=extracted.get("salary_min_raw"),
                raw_max=extracted.get("salary_max_raw"),
                currency_code=extracted.get("salary_currency_raw"),
                currency_symbol="€" if envelope.get("portal_id") == "actiris-brussels" else None,
                period_hint=extracted.get("salary_period_raw")
                or ("hourly" if envelope.get("portal_id") == "actiris-brussels" else None),
            )

        languages = []
        if extracted.get("languages_html"):
            languages = parse_actiris_languages_html(extracted["languages_html"])

        emp_type = extracted.get("employment_type")
        emp_enum = (
            EmploymentType(emp_type) if emp_type in {e.value for e in EmploymentType} else None
        )
        ct_value = extracted.get("contract_term")
        contract_term = (
            ContractTerm(ct_value) if ct_value in {c.value for c in ContractTerm} else None
        )

        assembled: dict[str, Any] = {
            "title": clean_string(extracted.get("title")),
            "company_name": clean_string(raw_company_name),
            "company_logo": normalize_url(extracted.get("company_logo")),
            "description_markdown": description_md or "",
            "description_plain": clean_string(extracted.get("description_plain")),
            "apply_url": normalize_url(extracted.get("apply_url")),
            "posted_at": normalize_date(
                extracted.get("posted_at"),
                locale_hint="fr" if envelope.get("portal_id") == "actiris-brussels" else None,
            ),
            "valid_through": normalize_date(extracted.get("valid_through")),
            "employment_type": emp_enum,
            "contract_term": contract_term,
            "remote_policy": _maybe_remote_policy(extracted.get("remote_policy")),
            "category": clean_string(extracted.get("category")),
            "job_team": clean_string(extracted.get("job_team")),
            "job_department": clean_string(extracted.get("job_department")),
            "salary_min": salary_data.salary_min,
            "salary_max": salary_data.salary_max,
            "salary_currency": salary_data.salary_currency,
            "salary_period": salary_data.salary_period,
            "salary_equity": salary_data.salary_equity,
            "salary_commission": salary_data.salary_commission,
            "salary_tiers_raw": salary_data.salary_tiers_raw,
            "skills_raw": clean_string(extracted.get("skills_raw")),
            "locations": normalize_locations(raw_locations, country_hint=country_hint),
            "languages": languages,
        }
        for field, coerce in CANONICAL_FIELD_COERCERS.items():
            assembled[field] = coerce(extracted.get(field))
        if assembled["skills"] is None:
            assembled["skills"] = to_skill_list(assembled["skills_raw"])
        return assembled

    def _validate(  # noqa: PLR0913
        self,
        *,
        meta: dict[str, Any],
        assembled: dict[str, Any],
        errors: list[ExtractionError],
        extracted: dict[str, Any],
        config: FieldMappingConfig,
    ) -> None:
        """Run format validators on normalized values; mutate meta + errors.

        Records the post-normalization value under ``normalized_value``
        per spec §9. Flips VALID → INVALID when:

        - a URL field's normalizer returned None (raw was malformed); or
        - a URL field's value fails ``is_valid_url``; or
        - a currency field's value isn't a known ISO 4217 code.

        Canonical fields that ``_assemble`` derives from another
        extracted field (e.g. ``salary_currency`` from the Ashby
        compensation block) get a synthetic meta entry first so the
        same validator surface catches them.
        """

        self._ensure_derived_meta(meta=meta, assembled=assembled, extracted=extracted)

        for field, normalized in assembled.items():
            if field not in meta:
                continue
            meta[field]["normalized_value"] = _jsonable(normalized)
            if meta[field]["validation_status"] != ValidationStatus.VALID.value:
                continue

            invalid_reason: str | None = None
            if field in _URL_FIELDS:
                if normalized is None or not is_valid_url(normalized):
                    invalid_reason = "url did not parse as http(s)"
            elif field in _CURRENCY_FIELDS:
                if normalized is not None and not is_iso_currency(normalized):
                    invalid_reason = "not a known ISO 4217 currency"
            elif field in CANONICAL_FIELD_COERCERS:
                if normalized is None and not _is_blank(extracted.get(field)):
                    invalid_reason = "value could not be coerced to the canonical type"

            if invalid_reason is not None:
                meta[field]["validation_status"] = ValidationStatus.INVALID.value
                strategies = config.fields.get(field, [])
                errors.append(
                    ExtractionError(
                        field=field,
                        strategies_attempted=[s.strategy for s in strategies]
                        or [meta[field].get("strategy", "(none)")],
                        reason=invalid_reason,
                    )
                )

    @staticmethod
    def _ensure_derived_meta(
        *,
        meta: dict[str, Any],
        assembled: dict[str, Any],
        extracted: dict[str, Any],
    ) -> None:
        """Create meta entries for derived canonical fields needing validation.

        ``salary_currency`` is the motivating case: portals like Ashby
        emit a structured compensation block (``salary_ashby``), which
        the salary normalizer decomposes into currency / period / min /
        max. The currency value never appears as a directly-extracted
        field, so without this pass the validator would skip it and
        non-ISO codes could slip into the canonical column.
        """
        for field in _DERIVED_VALIDATED_FIELDS:
            if field in meta:
                continue
            if assembled.get(field) is None:
                continue
            source = next(
                (src for src in _DERIVED_SOURCES.get(field, ()) if src in extracted),
                None,
            )
            meta[field] = {
                "strategy": f"derived[{source}]" if source else "derived",
                "raw_value": None,
                "source_path": source,
                "validation_status": ValidationStatus.VALID.value,
                "attempts": [],
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }


def _jsonable(v: Any) -> Any:
    """Make a normalized value JSON-serialisable for extraction_metadata."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if hasattr(v, "isoformat"):  # datetime/date
        return v.isoformat()
    if hasattr(v, "value"):  # StrEnum and friends
        return v.value
    return _shorten(str(v))


def _maybe_remote_policy(v: str | None) -> RemotePolicy | None:
    if v in {"remote", "hybrid", "onsite"}:
        return RemotePolicy(v)
    return None


def _classify(res: ExtractionResult) -> str:
    """Bucket an ExtractionResult so the iterative loop can decide fall-through.

    Returns one of: "ok", "miss", "blank", "error".
    """
    if res.error and not res.found:
        return "error"
    if not res.found:
        return "miss"
    if _is_blank(res.raw_value):
        return "blank"
    return "ok"
