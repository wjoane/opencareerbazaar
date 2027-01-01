"""Compose one enhancement prompt from per-field prompt specs + a scaffold.

The scaffold supplies the shared job content and the JSON output contract; each
field contributes a compact instruction line built from its own per-field
prompt YAML (loaded by the convention ``normalization/<field>``). No
normalization import: ``build`` takes plain mappings and returns a value object.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .model import PromptTemplate
from .registry import get_prompt


@dataclass(frozen=True, slots=True)
class ComposedPrompt:
    prompt: str
    version: int
    model: str | None
    expected_keys: tuple[str, ...]
    refusal_outputs: dict[str, str | None]
    """Per-field refusal token (``None`` for free-text fields).

    The consumer treats a returned value equal to a field's refusal token as a
    clean "unknown" (NULL), not a coercion error.
    """


class EnhancementPromptBuilder:
    """Assemble a single prompt asking for several fields as one JSON object."""

    def build(
        self,
        scaffold_key: str,
        field_keys: Sequence[str],
        content: Mapping[str, str],
    ) -> ComposedPrompt:
        scaffold = get_prompt(scaffold_key)
        specs: list[str] = []
        refusals: dict[str, str | None] = {}
        for field in field_keys:
            tmpl = get_prompt(f"normalization/{field}")
            refusals[field] = tmpl.refusal_output
            specs.append(self._field_line(field, tmpl))
        values = {**content, "field_specs": "\n".join(specs)}
        prompt = scaffold.render(values)
        return ComposedPrompt(
            prompt=prompt,
            version=scaffold.version,
            model=scaffold.model,
            expected_keys=tuple(field_keys),
            refusal_outputs=refusals,
        )

    @staticmethod
    def _field_line(field: str, tmpl: PromptTemplate) -> str:
        # The scaffold states the null/refusal convention once for all fields, so
        # each line only carries the field's instruction (+ its allowed values).
        if tmpl.allowed_outputs:
            options = ", ".join(
                v for v in tmpl.allowed_outputs if v != tmpl.refusal_output
            )
            return f"- {field}: {tmpl.description} Allowed values: {options}."
        return f"- {field}: {tmpl.description}"


__all__ = ["ComposedPrompt", "EnhancementPromptBuilder"]
