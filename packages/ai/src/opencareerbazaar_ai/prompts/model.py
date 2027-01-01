"""Versioned prompt template contract.

A prompt is a contract-bearing artifact: it declares its input variables,
optionally its allowed outputs and refusal output, and a template whose
``{placeholder}`` tokens must match the declared inputs exactly. The model
knows nothing about how values are resolved — ``render`` takes a plain dict.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][\w.]*)\}")


class PromptError(Exception):
    """Raised when a prompt is invalid or cannot be rendered."""


class PromptTemplate(BaseModel):
    """One versioned prompt. Validated on construction."""

    model_config = ConfigDict(frozen=True)

    key: str
    version: int
    description: str
    input_vars: tuple[str, ...]
    allowed_outputs: tuple[str, ...] | None = None
    refusal_output: str | None = None
    model: str | None = None
    template: str

    @field_validator("version")
    @classmethod
    def _version_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("version must be >= 1")
        return v

    @model_validator(mode="after")
    def _placeholders_match_input_vars(self) -> "PromptTemplate":
        found = set(_PLACEHOLDER_RE.findall(self.template))
        declared = set(self.input_vars)
        if found != declared:
            raise ValueError(
                f"prompt {self.key!r}: template placeholders {sorted(found)} must equal "
                f"input_vars {sorted(declared)} "
                f"(undeclared in template: {sorted(found - declared)}; "
                f"declared but unused: {sorted(declared - found)})"
            )
        return self

    def render(self, values: dict[str, str]) -> str:
        def _sub(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in values:
                raise PromptError(f"prompt {self.key!r}: missing value for {name!r}")
            return values[name]

        return _PLACEHOLDER_RE.sub(_sub, self.template)


__all__ = ["PromptError", "PromptTemplate"]
