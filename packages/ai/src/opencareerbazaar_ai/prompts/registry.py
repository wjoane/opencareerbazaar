"""Load + cache versioned prompt templates from the package library."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from .model import PromptError, PromptTemplate

_LIBRARY = Path(__file__).parent / "library"


@lru_cache(maxsize=None)
def get_prompt(key: str) -> PromptTemplate:
    """Return the validated :class:`PromptTemplate` for ``key`` (e.g. ``a/b``)."""
    path = _LIBRARY / f"{key}.yaml"
    if not path.is_file():
        raise PromptError(f"unknown prompt key {key!r} (looked for {path})")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PromptError(f"prompt {key!r}: invalid YAML: {exc!s}") from exc
    if not isinstance(data, dict):
        raise PromptError(f"prompt {key!r}: top-level YAML must be a mapping")
    try:
        tmpl = PromptTemplate.model_validate(data)
    except ValueError as exc:
        raise PromptError(f"prompt {key!r}: invalid template: {exc!s}") from exc
    if tmpl.key != key:
        raise PromptError(f"prompt file declares key {tmpl.key!r}, requested {key!r}")
    return tmpl


__all__ = ["get_prompt"]
