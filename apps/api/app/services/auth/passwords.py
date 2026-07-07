"""Password hashing using Argon2id.

Wraps argon2-cffi with OWASP-recommended defaults.
"""

from __future__ import annotations

import secrets

from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import InvalidHash, VerifyMismatchError, VerificationError


class PasswordHasher:
    """Wrapper around Argon2id for password hashing."""

    _dummy_hash: str | None = None

    def __init__(self) -> None:
        """Initialize with Argon2id defaults."""
        self._hasher = Argon2PasswordHasher()

    def dummy_hash(self) -> str:
        """Return a stable Argon2id hash that no password will match.

        Callers should verify against this when a lookup (e.g. by email)
        finds no user, so a login attempt against an unknown account costs
        the same as one against a known account and doesn't leak account
        existence through response timing.
        """
        if PasswordHasher._dummy_hash is None:
            PasswordHasher._dummy_hash = self._hasher.hash(secrets.token_urlsafe(32))
        return PasswordHasher._dummy_hash

    def hash(self, password: str) -> str:
        """Hash a password.

        Args:
            password: Plaintext password.

        Returns:
            Argon2id PHC-formatted hash string.
        """
        return self._hasher.hash(password)

    def verify(self, hash_str: str, password: str) -> bool:
        """Verify a password against a hash.

        Args:
            hash_str: Argon2id PHC-formatted hash.
            password: Plaintext password to check.

        Returns:
            True if password matches, False otherwise.
        """
        try:
            self._hasher.verify(hash_str, password)
            return True
        except (VerifyMismatchError, VerificationError, InvalidHash):
            return False

    def needs_rehash(self, hash_str: str) -> bool:
        """Check if a hash needs to be recomputed due to parameter changes.

        Args:
            hash_str: Argon2id PHC-formatted hash.

        Returns:
            True if the hash should be recomputed with current parameters.
        """
        try:
            return self._hasher.check_needs_rehash(hash_str)
        except (InvalidHash, VerificationError):
            return True
