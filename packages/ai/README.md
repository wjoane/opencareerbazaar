# jobfitengine_ai

The application-AI layer. Today it owns **versioned prompts**; RAG, agents, and
evaluators are planned siblings. Depends on `pydantic` + `PyYAML`. It does **not**
import domain packages — `PromptTemplate.render` takes a plain dict.

## Prompts

Prompts are versioned YAML under `src/jobfitengine_ai/prompts/library/<key>.yaml`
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
