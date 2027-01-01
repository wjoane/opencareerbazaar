"""Canonical job-domain enum vocabulary, shared across OpenCareerBazaar packages.

StrEnum mirrors of the Postgres native ENUM types used by the canonical
schema. Single source of truth for valid values: the normalization Pydantic
contracts, the deduplication contracts, the SQLAlchemy ``Enum`` column
definitions (``apps/api/app/models/canonical.py``), and Alembic migrations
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


CEFR_ORDER: tuple[CefrLevel, ...] = (
    CefrLevel.A1,
    CefrLevel.A2,
    CefrLevel.B1,
    CefrLevel.B2,
    CefrLevel.C1,
    CefrLevel.C2,
    CefrLevel.NATIVE,
)
"""CEFR proficiency levels ordered lowest to highest.

Single source of truth for ranking ``CefrLevel`` values, shared by the
cluster language filter (``apps/api/app/services/clusters``) and the
``packages/matching`` fit-features. ``NATIVE`` ranks above ``C2``.
"""


EDUCATION_ORDER: tuple[EducationLevel, ...] = (
    EducationLevel.NONE,
    EducationLevel.HIGH_SCHOOL,
    EducationLevel.ASSOCIATE,
    EducationLevel.BACHELOR,
    EducationLevel.MASTER,
    EducationLevel.PHD,
)
"""Education attainment levels ordered lowest to highest.

Single source of truth for ranking ``EducationLevel`` values, shared by the
cluster ``education_min`` filter (``apps/api/app/services/clusters``) and the
``packages/matching`` education fit-feature. Keeping one order guarantees the
SQL filter and the fit-feature rank levels identically.
"""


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
