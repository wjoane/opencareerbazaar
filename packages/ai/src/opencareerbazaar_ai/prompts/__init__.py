"""Versioned prompt artifacts for opencareerbazaar.

Prompts are contract-bearing: each declares its input variables, optional
allowed outputs, and a refusal output. They live as YAML under ``library/``
and are loaded + validated by :func:`get_prompt`.
"""

from __future__ import annotations

from .compose import ComposedPrompt, EnhancementPromptBuilder
from .model import PromptError, PromptTemplate
from .registry import get_prompt

__all__ = [
    "ComposedPrompt",
    "EnhancementPromptBuilder",
    "PromptError",
    "PromptTemplate",
    "get_prompt",
]
