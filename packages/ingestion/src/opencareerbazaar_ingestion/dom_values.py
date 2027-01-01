"""Helpers for reading values from parsed HTML/XML elements.

Mirrors the role of :mod:`opencareerbazaar_shared.mapping` for the
DOM/BeautifulSoup side. Shared between RSS discovery (in the
discovery service) and the RSS scraper driver so both interpret the
``value`` mode strings (``text``, ``attr:<name>``) identically.
"""

from __future__ import annotations

from typing import Any


def read_element_value(element: Any, value_mode: str) -> str | None:
    """Return the configured text or attribute value off a bs4 Tag.

    ``element`` is ``None``-safe (returns ``None``). ``value_mode``
    must be ``"text"`` or ``"attr:<name>"``; anything else raises
    ``ValueError`` so config typos surface at parse time rather than
    silently dropping data.
    """

    if element is None:
        return None
    if value_mode == "text":
        text = element.get_text(strip=True)
        return text or None
    if value_mode.startswith("attr:"):
        attr_name = value_mode.split(":", 1)[1]
        raw = element.get(attr_name)
        if isinstance(raw, list):
            raw = " ".join(str(v) for v in raw)
        return str(raw).strip() if raw not in (None, "") else None
    raise ValueError(f"Unsupported element value mode: {value_mode!r}")
