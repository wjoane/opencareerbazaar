"""Tests for the Argon2id password hashing wrapper (M25)."""

from __future__ import annotations

from app.services.auth.passwords import PasswordHasher


def test_hash_produces_argon2id_phc_string() -> None:
    """hash() returns an Argon2id PHC-formatted string."""
    hasher = PasswordHasher()
    hashed = hasher.hash("correct horse battery staple")
    assert hashed.startswith("$argon2id$")


def test_verify_accepts_correct_password() -> None:
    """verify() returns True for the password that produced the hash."""
    hasher = PasswordHasher()
    hashed = hasher.hash("correct horse battery staple")
    assert hasher.verify(hashed, "correct horse battery staple") is True


def test_verify_rejects_wrong_password() -> None:
    """verify() returns False for a non-matching password."""
    hasher = PasswordHasher()
    hashed = hasher.hash("correct horse battery staple")
    assert hasher.verify(hashed, "wrong password") is False


def test_verify_rejects_malformed_hash() -> None:
    """verify() returns False (not raise) for a hash string it can't parse."""
    hasher = PasswordHasher()
    assert hasher.verify("not-a-valid-hash", "anything") is False


def test_needs_rehash_false_for_current_parameters() -> None:
    """A hash produced with current defaults does not need a rehash."""
    hasher = PasswordHasher()
    hashed = hasher.hash("correct horse battery staple")
    assert hasher.needs_rehash(hashed) is False


def test_needs_rehash_true_for_malformed_hash() -> None:
    """An unparsable hash is treated as needing a rehash rather than raising."""
    hasher = PasswordHasher()
    assert hasher.needs_rehash("not-a-valid-hash") is True


def test_dummy_hash_is_stable_and_unverifiable() -> None:
    """dummy_hash() returns the same value across calls and matches no password.

    Login uses this to run the same Argon2 cost for unknown emails as for
    known ones, so response timing doesn't reveal account existence.
    """
    hasher = PasswordHasher()
    dummy = hasher.dummy_hash()

    assert dummy == hasher.dummy_hash()
    assert dummy.startswith("$argon2id$")
    assert hasher.verify(dummy, "any password") is False
