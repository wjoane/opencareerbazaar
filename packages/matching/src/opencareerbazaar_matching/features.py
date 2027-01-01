"""Feature extraction for per-profile match models.

Two layers behind one seam:

- :func:`compute_fit_features` — six pure, code-computed fit signals in
  ``[0, 1]``, one per :data:`opencareerbazaar_matching.contracts.DIMENSIONS`
  dimension, comparing a fixed :class:`ProfileDoc` against a :class:`JobDoc`.
  They rank language/education levels through the *shared* ``CEFR_ORDER`` /
  ``EDUCATION_ORDER`` so a model ranks exactly like the SQL cluster filters.
- :class:`TfidfStructuredExtractor` — the ``tfidf_structured_v1`` extractor:
  TF-IDF over ``title + "\\n" + description`` (word 1-2 grams + ``char_wb`` 3-5
  grams) horizontally stacked with the six dense fit-features.

The :class:`FeatureExtractor` Protocol is the swap point: an embeddings
extractor is a later drop-in with the same ``name`` / ``fit`` / ``transform``
shape (out of scope here).

Fit-feature conventions (all outputs are clamped to ``[0, 1]``):

- ``0.5`` is the neutral value returned when either side does not state the
  dimension (the job has no requirement, or the profile has no evidence). This
  mirrors the LLM judge's "``null`` when unstated" rule as a dense sentinel a
  regressor can consume without treating "unknown" as "zero".
- Each feature is monotonic in candidate fit: meeting or exceeding a stated
  requirement saturates at ``1.0``; overqualification is never penalized.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer

from opencareerbazaar_shared.enums import CEFR_ORDER, EDUCATION_ORDER, RemotePolicy

from .contracts import DIMENSIONS, JobDoc, ProfileDoc

FIT_FEATURE_NAMES: tuple[str, ...] = DIMENSIONS
"""The six fit-feature names, in the canonical subscore order."""

EXTRACTOR_NAME = "tfidf_structured_v1"

_NEUTRAL = 0.5


def _clip_unit(value: float) -> float:
    return max(0.0, min(1.0, value))


def _norm(token: str) -> str:
    return token.strip().lower()


def _skills_overlap(profile: ProfileDoc, job: JobDoc) -> float:
    job_skills = {_norm(s) for s in job.skills if s and s.strip()}
    if not job_skills:
        return _NEUTRAL
    profile_skills = {_norm(s) for s in profile.skills if s and s.strip()}
    if not profile_skills:
        return 0.0
    return len(job_skills & profile_skills) / len(job_skills)


def _experience_fit(profile: ProfileDoc, job: JobDoc) -> float:
    required = job.experience_min_years
    if required is None or profile.years_experience is None:
        return _NEUTRAL
    if required <= 0:
        return 1.0
    return _clip_unit(profile.years_experience / required)


def _language_fit(profile: ProfileDoc, job: JobDoc) -> float:
    if not job.languages:
        return _NEUTRAL
    candidate = {
        lang.language_iso639_1.lower(): lang.level
        for lang in profile.languages
        if lang.language_iso639_1
    }
    total = 0.0
    for required in job.languages:
        iso = required.language_iso639_1.lower()
        if iso not in candidate:
            continue
        if required.level is None:
            total += 1.0
            continue
        required_rank = CEFR_ORDER.index(required.level)
        if required_rank == 0:
            total += 1.0
            continue
        candidate_level = candidate[iso]
        candidate_rank = CEFR_ORDER.index(candidate_level) if candidate_level else 0
        total += _clip_unit(candidate_rank / required_rank)
    return total / len(job.languages)


def _location_remote_fit(profile: ProfileDoc, job: JobDoc) -> float:
    if job.remote_policy == RemotePolicy.REMOTE:
        return 1.0
    job_countries = {_norm(c) for c in job.country_iso2 if c}
    if job.remote_policy is None and not job_countries:
        return _NEUTRAL
    profile_countries = {_norm(c) for c in profile.country_iso2 if c}
    if job_countries and job_countries & profile_countries:
        return 1.0
    if job.remote_policy == RemotePolicy.HYBRID:
        return 0.5 if profile.open_to_remote else 0.0
    if not job_countries:
        return _NEUTRAL
    return 0.0


def _education_fit(profile: ProfileDoc, job: JobDoc) -> float:
    required = job.education_min
    if required is None or profile.education_level is None:
        return _NEUTRAL
    required_rank = EDUCATION_ORDER.index(required)
    if required_rank == 0:
        return 1.0
    candidate_rank = EDUCATION_ORDER.index(profile.education_level)
    return _clip_unit(candidate_rank / required_rank)


def _salary_fit(profile: ProfileDoc, job: JobDoc) -> float:
    offered = job.salary_max if job.salary_max is not None else job.salary_min
    wanted = profile.desired_salary_min
    if offered is None or wanted is None:
        return _NEUTRAL
    if wanted <= 0:
        return 1.0
    return _clip_unit(offered / wanted)


_FIT_FUNCTIONS = {
    "skills": _skills_overlap,
    "experience": _experience_fit,
    "languages": _language_fit,
    "location_remote": _location_remote_fit,
    "education": _education_fit,
    "salary_fit": _salary_fit,
}


def compute_fit_features(profile: ProfileDoc, job: JobDoc) -> dict[str, float]:
    """Return the six named fit-features for *job* against *profile*.

    Keys are :data:`FIT_FEATURE_NAMES`; every value is in ``[0, 1]``.
    """

    return {name: _FIT_FUNCTIONS[name](profile, job) for name in FIT_FEATURE_NAMES}


def fit_feature_vector(profile: ProfileDoc, job: JobDoc) -> list[float]:
    """Return the six fit-features as an ordered vector (dense-matrix column order)."""

    return [_FIT_FUNCTIONS[name](profile, job) for name in FIT_FEATURE_NAMES]


def _job_text(job: JobDoc) -> str:
    return f"{job.title}\n{job.description}"


@runtime_checkable
class FeatureExtractor(Protocol):
    """The swappable feature-extraction seam.

    Implementations are fit once against a fixed profile and its training jobs,
    then transform any batch of jobs into a sparse feature matrix whose row
    order matches the input order.
    """

    name: str

    def fit(self, profile: ProfileDoc, jobs: Sequence[JobDoc]) -> FeatureExtractor:
        ...

    def transform(self, jobs: Sequence[JobDoc]) -> csr_matrix:
        ...


class TfidfStructuredExtractor:
    """``tfidf_structured_v1``: TF-IDF text features + six dense fit-features.

    The word and char vectorizers are fit only on the training jobs (the caller
    passes the holdout jobs to :meth:`transform` afterward), so the vocabulary
    never leaks holdout text. The fixed profile is captured at :meth:`fit` time
    and reused for every :meth:`transform` call.
    """

    name = EXTRACTOR_NAME

    def __init__(self) -> None:
        self._word = TfidfVectorizer(ngram_range=(1, 2))
        self._char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        self._profile: ProfileDoc | None = None
        self._fitted = False

    @property
    def profile(self) -> ProfileDoc:
        if self._profile is None:
            raise RuntimeError("extractor is not fitted")
        return self._profile

    def fit(self, profile: ProfileDoc, jobs: Sequence[JobDoc]) -> TfidfStructuredExtractor:
        texts = [_job_text(job) for job in jobs]
        self._word.fit(texts)
        self._char.fit(texts)
        self._profile = profile
        self._fitted = True
        return self

    def transform(self, jobs: Sequence[JobDoc]) -> csr_matrix:
        if not self._fitted or self._profile is None:
            raise RuntimeError("call fit() before transform()")
        texts = [_job_text(job) for job in jobs]
        word = self._word.transform(texts)
        char = self._char.transform(texts)
        dense = np.array(
            [fit_feature_vector(self._profile, job) for job in jobs],
            dtype=float,
        ).reshape(len(jobs), len(FIT_FEATURE_NAMES))
        structured = csr_matrix(dense)
        return hstack([word, char, structured], format="csr")


__all__ = [
    "EXTRACTOR_NAME",
    "FIT_FEATURE_NAMES",
    "FeatureExtractor",
    "TfidfStructuredExtractor",
    "compute_fit_features",
    "fit_feature_vector",
]
