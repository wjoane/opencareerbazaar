"""Shared, non-fixture helpers for the matching integration tests (M27/M28).

Kept out of ``conftest`` (which is reserved for pytest fixtures and hooks) as a
plain importable module, mirroring ``apps/api/tests/_support.py``. Both the M27
pipeline e2e (``test_matching_e2e``) and the M28 feedback e2e
(``test_matching_feedback_e2e``) seed the same shape of rows — a finalized
profile with a stored filter and enhanced clusters — and drive the same
deterministic fake-LLM assessment, so those seed helpers and constants live here
once instead of being copy-pasted between the two modules.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

# A pre-computed argon2id hash; the value is never verified in these tests (auth
# is exercised via a session cookie, not a password login) so a static hash is
# sufficient and keeps seeding cheap.
PASSWORD_HASH = (
    "$argon2id$v=19$m=65540,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)

# skills 0.9 * 0.30 + experience 0.8 * 0.20 + location_remote 0.7 * 0.15
# = 0.535 over renormalized weight 0.65 => 0.823 (matches test_matching_tasks).
ASSESSMENT = json.dumps(
    {
        "subscores": {
            "skills": 0.9,
            "experience": 0.8,
            "languages": None,
            "location_remote": 0.7,
            "education": None,
            "salary_fit": None,
        },
        "rationale": "Strong skills and experience overlap.",
    }
)
EXPECTED_SCORE = Decimal("0.823")

PROFILE_DATA: dict[str, Any] = {
    "contact": {"name": "Ada Lovelace", "email": "ada@example.com", "location": "Berlin"},
    "summary": "Backend engineer.",
    "skills": ["python", "sql"],
}


def utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def make_cluster(title: str):
    """Build (unpersisted) a single-member job cluster with a unique fingerprint."""
    from app.models.cluster import JobCluster
    from opencareerbazaar_deduplication import MatchReason

    return JobCluster(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title=title,
        description_markdown="md",
        description_plain="Lead the backend team. Python and SQL required.",
        skills=["python", "sql"],
        member_count=1,
    )


def _new_user(s, *, email: str | None = None):
    from app.models.documents import User

    user = User(
        email=email or f"matching-e2e-{uuid.uuid4().hex}@example.com",
        password_hash=PASSWORD_HASH,
    )
    s.add(user)
    s.flush()
    return user


def _attach_profile(s, user, *, status, name: str):
    from app.models.documents import ProfileVersion, ProfileVersionSource, UserProfile
    from app.models.matching import ProfileMatchFilter

    profile = UserProfile(user_id=user.id, name=name, status=status)
    s.add(profile)
    s.flush()
    s.add(
        ProfileVersion(
            profile_id=profile.id,
            version=1,
            data=PROFILE_DATA,
            source=ProfileVersionSource.MANUAL_EDIT,
        )
    )
    s.add(ProfileMatchFilter(profile_id=profile.id, filters={}))
    return profile


def make_profile(s, *, status, name: str):
    """Seed a user + profile (version 1 + empty stored filter); return the profile."""
    return _attach_profile(s, _new_user(s), status=status, name=name)


def make_user_with_session(s, *, email: str) -> tuple[Any, str]:
    """Create a user with an active (14-day) session row; return ``(user, raw_token)``.

    The raw token is what a test sets as the ``ocb_session`` cookie so the real
    ``get_current_user`` dependency resolves the user against the throwaway db.
    """
    from app.models.auth import UserSession

    user = _new_user(s, email=email)
    raw_token = secrets.token_urlsafe(32)
    s.add(
        UserSession(
            user_id=user.id,
            token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
            expires_at=utcnow() + timedelta(days=14),
        )
    )
    s.flush()
    return user, raw_token


def make_owned_finalized_profile(
    s, *, email: str, name: str = "Main"
) -> tuple[uuid.UUID, str]:
    """Seed a finalized profile owned by a freshly-sessioned user.

    Returns ``(profile_id, raw_token)`` for driving the user-scoped matches and
    feedback HTTP endpoints end-to-end.
    """
    from app.models.documents import ProfileStatus

    user, token = make_user_with_session(s, email=email)
    profile = _attach_profile(s, user, status=ProfileStatus.FINALIZED, name=name)
    return profile.id, token
