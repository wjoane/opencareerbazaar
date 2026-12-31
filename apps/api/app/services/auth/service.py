"""Authentication service for user registration, login, logout, and session resolution."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import LoginRateLimiter
from app.models._utils import _utcnow
from app.models.auth import UserRole, UserSession
from app.models.documents import User
from app.services.auth.passwords import PasswordHasher


def _as_aware(dt: datetime) -> datetime:
    """Coerce a naive datetime to UTC-aware.

    SQLite's DateTime(timezone=True) round-trips naive datetimes even though
    Postgres preserves the offset, so comparisons against an aware "now"
    would otherwise raise TypeError under the SQLite test backend.
    """
    from datetime import timezone

    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class UserAlreadyExists(Exception):
    """Raised when trying to register with an email that's already taken."""

    pass


class InvalidCredentials(Exception):
    """Raised when login fails due to an unknown email or wrong password."""

    pass


class RateLimited(Exception):
    """Raised when a (client_ip, email) pair has exceeded the login rate limit."""

    pass


class AuthService:
    """Service for authentication operations."""

    def __init__(
        self,
        session: Session,
        limiter: LoginRateLimiter,
        hasher: PasswordHasher,
    ) -> None:
        """Initialize auth service.

        Args:
            session: SQLAlchemy session.
            limiter: Rate limiter for login attempts.
            hasher: Password hasher.
        """
        self.session = session
        self.limiter = limiter
        self.hasher = hasher

    def register(
        self,
        email: str,
        password: str,
        client_ip: str,
        display_name: str | None = None,
    ) -> tuple[User, str]:
        """Register a new user and create an initial session.

        Args:
            email: User email (will be lowercased).
            password: Plaintext password.
            client_ip: Client IP address, for rate limiting.
            display_name: Optional display name.

        Returns:
            Tuple of (User, raw_session_token).

        Raises:
            RateLimited: If the (client_ip, email) pair is rate-limited.
            UserAlreadyExists: If email is already registered.
        """
        email_lower = email.lower()

        if not self.limiter.allow(client_ip, email_lower):
            raise RateLimited("too many attempts")

        existing = self.session.query(User).filter_by(email=email_lower).first()
        if existing:
            raise UserAlreadyExists(f"Email {email_lower} is already registered")

        password_hash = self.hasher.hash(password)

        user = User(
            email=email_lower,
            password_hash=password_hash,
            display_name=display_name,
            role=UserRole.USER,
        )
        self.session.add(user)

        raw_token = secrets.token_urlsafe(32)

        try:
            self.session.flush()
            session_row = self._create_session_row(user.id, raw_token)
            self.session.add(session_row)
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            raise UserAlreadyExists(f"Email {email_lower} is already registered")

        self.limiter.reset(client_ip, email_lower)
        return user, raw_token

    def login(
        self,
        email: str,
        password: str,
        client_ip: str,
    ) -> tuple[User, str]:
        """Log in a user and create a session.

        Args:
            email: User email.
            password: Plaintext password.
            client_ip: Client IP address, for rate limiting.

        Returns:
            Tuple of (User, raw_session_token).

        Raises:
            RateLimited: If the (client_ip, email) pair is rate-limited.
            InvalidCredentials: If the email is unknown or the password is wrong.
        """
        email_lower = email.lower()

        if not self.limiter.allow(client_ip, email_lower):
            raise RateLimited("too many attempts")

        user = self.session.query(User).filter_by(email=email_lower).first()

        # Always run the hasher, even for an unknown email, so response timing
        # does not reveal whether the account exists.
        dummy_hash = self.hasher.dummy_hash()
        password_matches = self.hasher.verify(
            user.password_hash if user else dummy_hash, password
        )

        if not user or not password_matches:
            raise InvalidCredentials("invalid email or password")

        if self.hasher.needs_rehash(user.password_hash):
            user.password_hash = self.hasher.hash(password)
            self.session.flush()

        self._prune_expired_sessions(user.id)

        raw_token = secrets.token_urlsafe(32)
        session_row = self._create_session_row(user.id, raw_token)
        self.session.add(session_row)
        self.session.commit()

        self.limiter.reset(client_ip, email_lower)
        return user, raw_token

    def change_password(
        self,
        user: User,
        *,
        current_password: str,
        new_password: str,
        client_ip: str,
        raw_token: str,
    ) -> None:
        """Replace the user's password and end all their other sessions.

        Args:
            user: The signed-in user.
            current_password: Plaintext password to confirm the user's identity.
            new_password: Plaintext replacement.
            client_ip: Client IP address, for rate limiting.
            raw_token: Token of the session to keep.

        Raises:
            RateLimited: If the (client_ip, email) pair is rate-limited.
            InvalidCredentials: If the current password is wrong.
        """
        if not self.limiter.allow(client_ip, user.email):
            raise RateLimited("too many attempts")
        if not self.hasher.verify(user.password_hash, current_password):
            raise InvalidCredentials("invalid password")

        user.password_hash = self.hasher.hash(new_password)
        self.session.query(UserSession).filter(
            UserSession.user_id == user.id,
            UserSession.token_hash != self._hash_token(raw_token),
        ).delete()
        self.session.commit()
        self.limiter.reset(client_ip, user.email)

    def logout(self, raw_token: str) -> None:
        """Log out a user by deleting their session.

        Args:
            raw_token: Raw session token.
        """
        token_hash = self._hash_token(raw_token)
        self.session.query(UserSession).filter_by(token_hash=token_hash).delete()
        self.session.commit()

    def resolve_session(self, raw_token: str) -> User | None:
        """Resolve a session token to the associated user.

        Checks expiry, bumps rolling expiry if < half TTL remains, and returns
        the user or None if session is invalid/expired.

        Args:
            raw_token: Raw session token (from cookie).

        Returns:
            User if session is valid, None otherwise.
        """
        token_hash = self._hash_token(raw_token)
        session_row = self.session.query(UserSession).filter_by(token_hash=token_hash).first()

        if not session_row:
            return None

        now = _utcnow()
        expires_at = _as_aware(session_row.expires_at)

        if expires_at < now:
            self.session.delete(session_row)
            self.session.commit()
            return None

        user = self.session.query(User).filter_by(id=session_row.user_id).first()
        if not user:
            self.session.delete(session_row)
            self.session.commit()
            return None

        ttl_seconds = settings.session_ttl_days * 86400
        remaining = (expires_at - now).total_seconds()

        if remaining < ttl_seconds / 2:
            session_row.expires_at = now + timedelta(seconds=ttl_seconds)
            self.session.commit()

        return user

    def _create_session_row(self, user_id: uuid.UUID, raw_token: str) -> UserSession:
        """Create a new session row.

        Args:
            user_id: User ID.
            raw_token: Raw session token.

        Returns:
            UserSession object (not yet committed).
        """
        now = _utcnow()
        ttl_seconds = settings.session_ttl_days * 86400

        return UserSession(
            user_id=user_id,
            token_hash=self._hash_token(raw_token),
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )

    def _prune_expired_sessions(self, user_id: uuid.UUID) -> None:
        """Delete expired sessions for a user.

        Args:
            user_id: User ID.
        """
        now = _utcnow()
        self.session.query(UserSession).filter(
            and_(
                UserSession.user_id == user_id,
                UserSession.expires_at < now,
            )
        ).delete()

    @staticmethod
    def _hash_token(raw_token: str) -> str:
        """Hash a raw token using SHA-256.

        Args:
            raw_token: Raw session token.

        Returns:
            Hex-encoded SHA-256 hash.
        """
        return hashlib.sha256(raw_token.encode()).hexdigest()
