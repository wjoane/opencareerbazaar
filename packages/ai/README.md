# opencareerbazaar_ai

The application-AI layer. Today it owns **versioned prompts**; RAG, agents, and
evaluators are planned siblings. Depends on `pydantic` + `PyYAML`. It does **not**
import domain packages — `PromptTemplate.render` takes a plain dict.

## Prompts

Prompts are versioned YAML under `src/opencareerbazaar_ai/prompts/library/<key>.yaml`
and loaded via `get_prompt(key)`. Per AGENTS.md, every prompt declares an input
contract, an output schema, and a refusal condition:

```yaml
key: normalization/work_from_anywhere
version: 1
description: Classify whether a job allows work-from-anywhere.
input_vars: ["extracted.description_plain"]
allowed_outputs: ["Cannot tell", "No it does not", "Yes unrestricted", "Yes with restrictions"]
refusal_output: "Cannot tell"
template: |
  ... {extracted.description_plain}
```

**Validation:** the `{placeholder}` tokens in `template` must exactly equal
`input_vars` (checked on load). `render(values)` substitutes them; a missing
value raises `PromptError`.

**Adding a prompt:** create the YAML file, choose a stable `key` matching its path,
start at `version: 1`, and bump `version` on meaningful wording changes (git is the
history). Reference it from portal config via `prompt_key`.

## Enhancement prompt composition

`EnhancementPromptBuilder` assembles a single prompt that asks for several
fields at once (the bulk post-normalization enhancement step), returning a
`ComposedPrompt(prompt, version, model, expected_keys, refusal_outputs)`:

```python
from opencareerbazaar_ai.prompts import EnhancementPromptBuilder

composed = EnhancementPromptBuilder().build(
    "enhancement/default",                       # scaffold prompt key
    ["seniority", "remote_policy"],              # fields to fill
    {"title": "...", "description_plain": "..."},  # shared job content
)
```

A **scaffold** prompt lives under `prompts/library/enhancement/` (e.g.
`enhancement/default`). It declares the shared content `input_vars` plus a
`field_specs` placeholder and owns the JSON output contract. The builder draws
each field's instruction line — its description and allowed values — from the
matching per-field `normalization/<field>` prompt, so the per-field prompts stay
the single source of truth for both the per-field `llm` strategy and the bulk
enhancement call. The refusal token of each per-field prompt is excluded from
the surfaced allowed values (the scaffold instructs the model to use `null`) and
is returned in `refusal_outputs` so the consumer can treat a returned refusal as
a clean NULL rather than a coercion error.
