"""Contact-info redaction applied before a profile leaves for an LLM provider.

Matching sends a candidate's profile to external providers via the
``free-llm-pool`` route. Direct contact identifiers (name, email, phone,
links) are stripped; ``contact.location`` is kept because it feeds the
location/remote fit dimension. Everything else in the profile is passed
through unchanged.
"""

from __future__ import annotations

from typing import Any

from opencareerbazaar_documents import ProfileData

_REDACTED_CONTACT_FIELDS = ("name", "email", "phone", "links")


def redact_profile(data: ProfileData) -> dict[str, Any]:
    """Dump ``data`` to a JSON-mode dict with contact identifiers removed.

    ``contact.name``, ``contact.email``, ``contact.phone`` and
    ``contact.links`` are dropped; ``contact.location`` and every non-contact
    field are preserved exactly as ``model_dump(mode="json")`` produces them.
    """

    dumped: dict[str, Any] = data.model_dump(mode="json")
    contact = dumped.get("contact")
    if isinstance(contact, dict):
        for field in _REDACTED_CONTACT_FIELDS:
            contact.pop(field, None)
    return dumped


__all__ = ["redact_profile"]
