"""Resume parsing and structured candidate-profile extraction.

Public surface: the ``ProfileData`` contract family, the file parsers, and
the single-call extraction pipeline. SQLAlchemy-free; persistence, the
upload API, and the Celery task live in ``apps/api``.
"""

from __future__ import annotations

from .contracts import (
    Certification,
    ContactInfo,
    EducationEntry,
    LanguageSkill,
    ProfileData,
    WorkExperience,
)
from .extraction import PROMPT_KEY, ProfileExtractionPipeline, ProfileExtractionResult
from .parsing import (
    DOCX_CONTENT_TYPE,
    PDF_CONTENT_TYPE,
    ResumeParseError,
    parse_resume,
    supported_content_types,
)

__all__ = [
    "Certification",
    "ContactInfo",
    "DOCX_CONTENT_TYPE",
    "EducationEntry",
    "LanguageSkill",
    "PDF_CONTENT_TYPE",
    "PROMPT_KEY",
    "ProfileData",
    "ProfileExtractionPipeline",
    "ProfileExtractionResult",
    "ResumeParseError",
    "WorkExperience",
    "parse_resume",
    "supported_content_types",
]
