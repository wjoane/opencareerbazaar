"""StrEnum mirrors of every Postgres native ENUM type used by the canonical schema.

Single source of truth for valid values: Pydantic contracts (this package),
SQLAlchemy ``Enum`` column definitions (``apps/api/app/models/canonical.py``),
and Alembic migrations (``apps/api/alembic/versions/0002_canonical_schema.py``)
must all import from here.

NULL is the only "unknown / missing" value - no enum carries an
``unspecified`` sentinel.
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    POSSIBLY_INACTIVE = "possibly_inactive"
    INACTIVE = "inactive"
    CLOSED = "closed"


class NormalizationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    FREELANCE = "freelance"
    VOLUNTEER = "volunteer"


class ContractTerm(StrEnum):
    PERMANENT = "permanent"
    FIXED_TERM = "fixed_term"
    TEMPORARY = "temporary"
    SEASONAL = "seasonal"
    APPRENTICESHIP = "apprenticeship"


class Seniority(StrEnum):
    INTERN = "intern"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    PRINCIPAL = "principal"
    STAFF = "staff"
    DIRECTOR = "director"
    EXECUTIVE = "executive"


class RemotePolicy(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class WfaPolicy(StrEnum):
    NONE = "none"
    UNLIMITED = "unlimited"
    CAPPED = "capped"


class VisaSponsorship(StrEnum):
    OFFERED = "offered"
    NOT_OFFERED = "not_offered"
    CASE_BY_CASE = "case_by_case"


class SalaryPeriod(StrEnum):
    YEARLY = "yearly"
    MONTHLY = "monthly"
    WEEKLY = "weekly"
    DAILY = "daily"
    HOURLY = "hourly"
    ONE_TIME = "one_time"


class EducationLevel(StrEnum):
    NONE = "none"
    HIGH_SCHOOL = "high_school"
    ASSOCIATE = "associate"
    BACHELOR = "bachelor"
    MASTER = "master"
    PHD = "phd"


class CefrLevel(StrEnum):
    A1 = "a1"
    A2 = "a2"
    B1 = "b1"
    B2 = "b2"
    C1 = "c1"
    C2 = "c2"
    NATIVE = "native"


class LanguageRequirement(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"
    NICE_TO_HAVE = "nice_to_have"


class CompanySize(StrEnum):
    XS = "1-10"
    S = "11-50"
    M = "51-200"
    L = "201-500"
    XL = "501-1000"
    XXL = "1001-5000"
    XXXL = "5001+"


class CompanyType(StrEnum):
    STARTUP = "startup"
    SCALEUP = "scaleup"
    ENTERPRISE = "enterprise"
    AGENCY = "agency"
    NON_PROFIT = "non_profit"
    GOVERNMENT = "government"
    EDUCATIONAL = "educational"


class ExtractionStrategy(StrEnum):
    JSONPATH = "jsonpath"
    JMESPATH = "jmespath"
    HTML_TO_MARKDOWN = "html_to_markdown"
    HTML_TO_TEXT = "html_to_text"
    REGEX = "regex"
    CSS_SELECTOR = "css_selector"
    XPATH = "xpath"
    ENUM_MAPPING = "enum_mapping"
    HEURISTIC = "heuristic"
    LLM = "llm"
    LITERAL = "literal"


class ValidationStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    MISSING = "missing"
    SKIPPED = "skipped"
