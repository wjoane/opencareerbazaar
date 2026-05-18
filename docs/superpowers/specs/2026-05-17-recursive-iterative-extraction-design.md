# Recursive & Iterative Extraction — Design

**Date:** 2026-05-17
**Component:** `packages/normalization`
**Status:** Implemented (2026-05-18). See `docs/components/normalization/README.md` for the M2.1 status table.
**Author:** brainstormed via superpowers:brainstorming
**Upstream spec:** [`2026-05-16-extraction-normalization-mvp-design.md`](2026-05-16-extraction-normalization-mvp-design.md) — this spec extends the MVP without changing any of its data contracts.

---

## 1. Context

The MVP normalization pipeline ([`packages/normalization`](../../../packages/normalization)) extracts canonical fields from raw portal envelopes via a per-portal YAML config. Each field declares one or more strategies; today the pipeline tries them in order and stops at the first that returns `found=True` (see `pipeline.py:207`).

Two limitations surface in practice:

1. **Every strategy reads from `raw.*`.** There is no way to chain — e.g. extract `description_html` from `raw.description`, derive a plain-text version, then run a `regex` against that plain text for `salary_min_raw`. Today the only chained transformation is the hard-coded HTML→markdown step inside `_assemble` (`pipeline.py:239-250`).
2. **Fall-through is too strict.** `found=True` with an empty/whitespace string or empty list still wins. Authors cannot configure "try jsonpath first; if it returned `""`, try regex instead".

This spec adds **recursive extraction** (a strategy can read from previously-extracted fields) and **iterative extraction** with a richer miss-condition (`None` / blank string / empty collection all fall through).

## 2. Objective

Let per-portal YAML configs express extraction chains and proper fallbacks without enlarging the public surface of the package. Specifically:

- Configs can write `path: extracted.<field>[.subpath]` and the resolver finds it.
- Configs can rely on iterative fall-through when a prior strategy returns blank, not just when it returns nothing.
- Provenance in `extraction_metadata` records every attempt, not only the winner.
- The seven existing portal configs produce byte-identical `NormalizedJobVersion` output (regression-guarded).

**Non-goals (see §10):** topological / DAG ordering, validator-driven fall-through, refactoring the hard-coded HTML→markdown step in `_assemble`, new extractors beyond `html_to_text`.

## 3. Decisions

| # | Decision | Rationale |
|---|---|---|
| 1 | Path syntax: new `extracted.<field>[.subpath]` prefix | Reuses the existing dot-path mental model; zero new keys on `FieldStrategy`. |
| 2 | Execution order: declaration order in YAML | YAML and Python `dict` both preserve order. Transparent; no hidden DAG. A clear error fires if `extracted.X` is referenced before `X` is declared. |
| 3 | Iterative fall-through triggers: `not found`, `None`, empty/whitespace string, empty list/dict/set | Confirmed during brainstorming (Q1). Covers the practical cases without requiring per-field validator config. |
| 4 | Provenance: per-field `attempts: list[dict]` inside `extraction_metadata[field]` | Existing meta keeps only the winning strategy. The new key records every try (`strategy`, `source_path`, `outcome`, `error`). Closed by the winner so the trail is complete on its own. |
| 5 | Add `html_to_text` as a first-class strategy | Mirrors the existing `html_to_markdown` extractor. Enables the canonical example (`description_plain ← extracted.description_html`) end-to-end. |
| 6 | `ExtractorContext.extracted` is a mutable `dict[str, Any]` populated in place during the field loop | Smallest delta from today. The same dict is already kept locally in `pipeline.run`; we surface it on the context object so extractors can read it. |
| 7 | No structural change to `FieldStrategy` / `FieldMappingConfig` | Existing portal configs keep working untouched. |

## 4. Config & path syntax

YAML shape is unchanged. The new `extracted.*` prefix is a path namespace alongside the existing `raw.*` / `envelope.*`.

```yaml
fields:
  description_html:
    - {strategy: jsonpath, path: raw.description}

  description_plain:
    - {strategy: jsonpath, path: raw.description_plain}                # if portal exposes it
    - {strategy: html_to_text, path: extracted.description_html}       # else derive

  salary_min_raw:
    - {strategy: regex, path: extracted.description_plain,
       pattern: 'salary[:\s]+\$?([0-9,]+)'}
    - {strategy: regex, path: raw.body_text,
       pattern: '€\s*([\d.,]+)\s*/\s*u'}
```

Rules:

- **Path namespaces:** `raw.*` and `envelope.*` resolve against the raw scraper envelope (today's behavior, via `jobfitengine_ingestion.mapping.extract`). `extracted.<field>[.subpath]` resolves against the per-run dict of already-extracted values.
- **Execution order:** the order of keys under `fields:` in the YAML. Authors place derived fields after their sources.
- **Forward references:** referencing `extracted.X` before `X` is declared — or for a field whose extraction failed — resolves to `None`. The dependent strategy then returns `found=False` (jsonpath / enum_mapping path) or a typed error (regex / css_selector / html_to_markdown / html_to_text / heuristic — they already return errors when the path doesn't resolve to the expected type). Either way, the iterative loop falls through to the next strategy.
- **Self-reference:** `Y` referencing `extracted.Y` is safe — `ctx.extracted[Y]` is not yet populated at the moment `Y`'s strategies run, so it's just a miss. No infinite loop is possible because the pipeline walks fields exactly once.

## 5. Runtime data flow

```text
NormalizationPipeline.run(envelope, config)
  │
  ├─ ctx = ExtractorContext(raw=envelope.raw, envelope=envelope, extracted={})
  │                                                              └─ new, mutable
  │
  └─ for field, strategies in config.fields.items():           # declaration order
       result, attempts = _try_strategies(field, strategies, ctx, ...)
       meta[field] = {strategy, source_path, validation_status,
                      attempts: [...],                          # new — every try
                      raw_value, processed_at}
       if result.found:
           ctx.extracted[field] = result.raw_value              # serves both roles:
                                                                #  (1) read by later fields via `extracted.<...>`
                                                                #  (2) consumed by _assemble downstream
       else:
           errors.append(ExtractionError(field, strategies_attempted=[...], reason=...))
  │
  └─ _assemble(envelope, ctx.extracted) → _validate(...) → NormalizedJobVersion
```

Two invariants:

1. **`ctx.extracted` holds raw extraction output** — the same dict that today's `pipeline.run` keeps as a local. The new design surfaces it on the context object so the two roles (recursive reads + `_assemble` input) share one source of truth. It is *not* the post-`_assemble` normalized value.
2. **`_assemble` and `_validate` are unchanged.** Recursive extraction happens entirely inside the field loop. Downstream stages see the same `extracted` dict shape as today.

## 6. Components & file-level changes

| File | Change |
|---|---|
| `extractors/base.py` | Add mutable `extracted: dict[str, Any]` field to `ExtractorContext` with `field(default_factory=dict)`; drop `frozen=True` on that dataclass. Add `_resolve_path(path, ctx)` helper that dispatches `extracted.<...>` paths to a small dot-walker and everything else to `jobfitengine_ingestion.mapping.extract`. |
| `extractors/jsonpath.py`, `regex.py`, `html_to_markdown.py`, `css_selector.py`, `enum_mapping.py`, `heuristic.py` | Switch import: read paths via `_resolve_path` instead of `_extract_path`. No logic changes inside any extractor. `literal.py` doesn't read paths, unchanged. `llm.py` is a stub, unchanged. |
| `extractors/html_to_text.py` *(new)* | New `HtmlToTextExtractor` class, structured identically to `HtmlToMarkdownExtractor`: drop unsafe subtrees (`<script>` / `<style>` / `<iframe>` / `<object>` / `<embed>` / `<noscript>`), sanitize via the same bleach allow-list, then `BeautifulSoup.get_text(" ", strip=True)` and whitespace collapse. Uses `_resolve_path` from the start (so it works with both `raw.*` and `extracted.*`). Output is intended for the `description_plain` column when a portal exposes only HTML. |
| `extractors/__init__.py` | Re-export `HtmlToTextExtractor` if the existing module follows that pattern (matches `html_to_markdown`). |
| `enums.py` | Add `HTML_TO_TEXT = "html_to_text"` to `ExtractionStrategy` so config validation accepts it. |
| `pipeline.py` | Construct `ExtractorContext(..., extracted={})`. Register `"html_to_text": HtmlToTextExtractor()` in `NormalizationPipeline._strategies`. After each successful field, set `ctx.extracted[field] = result.raw_value`. Replace `_try_strategies` body with the blank-check fall-through + attempts accumulator (see §7). Store `attempts` in `meta[field]`. |
| `config.py` | No structural change. `FieldStrategy`'s strategy-name validation already runs against `ExtractionStrategy` and will accept `html_to_text` once the enum entry is added. |

Path-resolver helper (in `extractors/base.py`):

```python
def _resolve_path(path: str, ctx: ExtractorContext) -> Any:
    if path.startswith("extracted."):
        rest = path[len("extracted."):]
        if not rest:
            return None
        node: Any = ctx.extracted
        for segment in rest.split("."):
            if not isinstance(node, dict) or segment not in node:
                return None
            node = node[segment]
        return node
    return _ingestion_extract(ctx.envelope, path)
```

Returning `None` for missing / forward-reference paths produces the same downstream behavior every extractor already handles. The pipeline-level fall-through message comes from the `_try_strategies` attempt log, not from the resolver.

## 7. Iterative fallback semantics

Today's `_try_strategies` (`pipeline.py:207-229`):

```python
for spec in strategies:
    res = extractor.extract(spec, ctx)
    if res.found:
        return res
    last = res
return last
```

Becomes:

```python
attempts: list[dict[str, Any]] = []
for spec in strategies:
    extractor = ...
    res = extractor.extract(spec, ctx)
    outcome = _classify(res)            # "ok" | "miss" | "blank" | "error"
    attempts.append({
        "strategy": spec.strategy,
        "source_path": res.source_path,
        "outcome": outcome,
        "error": res.error,
    })
    if outcome == "ok":
        return res, attempts
    last = res
return last, attempts
```

with:

```python
def _classify(res: ExtractionResult) -> str:
    if res.error and not res.found:
        return "error"
    if not res.found:
        return "miss"
    if _is_blank(res.raw_value):
        return "blank"
    return "ok"

def _is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and not v.strip():
        return True
    if isinstance(v, (list, tuple, dict, set)) and len(v) == 0:
        return True
    return False
```

Behavior table:

| Outcome | Meaning | Effect |
|---|---|---|
| `ok` | `found=True` and value is not blank | Use this value; stop iterating. |
| `miss` | `found=False`, no error | Fall through to next strategy. |
| `blank` | `found=True` but value is `None` / blank string / empty collection | Fall through to next strategy. |
| `error` | Extractor returned `error` and `found=False` | Fall through to next strategy. |

If every strategy fails, the loop returns the last attempt (matches today's behavior for the downstream `ExtractionError` emission). `ExtractionError.strategies_attempted` continues to list every strategy tried.

Provenance shape in `extraction_metadata`:

```jsonc
"salary_min_raw": {
  "strategy": "regex",
  "source_path": "regex:salary[:\\s]+\\$?([0-9,]+) on extracted.description_plain",
  "validation_status": "valid",
  "attempts": [
    {"strategy": "regex",
     "source_path": "regex:... on extracted.description_plain",
     "outcome": "miss",  "error": null},
    {"strategy": "regex",
     "source_path": "regex:... on raw.body_text",
     "outcome": "ok",    "error": null}
  ],
  "raw_value": "45000",
  "normalized_value": 45000,
  "processed_at": "..."
}
```

`attempts` always includes the winning attempt as its last entry, so the trail is self-contained.

## 8. Edge cases

| Case | Expected behavior |
|---|---|
| `description_plain` derives from `extracted.description_html` via `html_to_text` | Works; declaration order makes it deterministic. |
| Strategy A returns `""`, Strategy B returns `"X"` | A counted as `blank` → fall through → B wins; meta shows both attempts. |
| Strategy A returns `[]` (css `#texts` with no matches), Strategy B returns `["a", "b"]` | A counted as `blank` → fall through → B wins. **This is an observable behavior change** versus today (`found=True` with `[]` would have won). None of the seven current portal configs use `css_selector` with `#texts`, so the byte-identical regression sweep is unaffected; the change becomes relevant the first time a config does. |
| Strategy A errors (e.g. regex against a dict), Strategy B succeeds | A counted as `error` → fall through → B wins. |
| `regex` against `extracted.salary_ashby` (a dict, not str) | Extractor returns its existing "did not resolve to a string" error → `error` outcome. |
| Field references `extracted.missing_field` | Resolver returns `None` → strategy is a miss/error → all attempts fail → `ExtractionError` with field name. |
| Self-reference: `Y` references `extracted.Y` | `ctx.extracted[Y]` not yet set → miss. No infinite loop (single-pass field walk). |

## 9. Testing

Files added under `packages/normalization/tests`:

1. **`test_pipeline_recursive_extraction.py`** — end-to-end: a config that chains `description_html ← jsonpath(raw.description)`, `description_plain ← html_to_text(extracted.description_html)`, `salary_min_raw ← regex(extracted.description_plain, ...)`. Asserts final values, the `attempts` trail, and that the metadata records `source_path` referencing the recursive `extracted.*` paths.
2. **`test_pipeline_iterative_fallback.py`** — fall-through on `miss`, `blank` string, empty list, and extractor `error`. Each test asserts the winning strategy and that `attempts` contains every prior try with the right outcome label.
3. **`test_pipeline_forward_reference.py`** — referencing an undeclared field, or one whose extraction failed, produces a clean `ExtractionError` (no crash, no infinite loop).
4. **`test_extractor_html_to_text.py`** — mirrors `test_extractor_html_to_markdown.py`: script/style stripping, whitespace collapse, missing path, non-string input, end-to-end recursive usage with `path: extracted.description_html`.
5. **Path-resolver unit tests** in `tests/test_extractors_path.py` *(new)*: `extracted.foo` / `extracted.foo.bar` / `extracted.missing` / `extracted.` / fall-through to envelope paths.
6. **Regression sweep** in the existing `test_pipeline_per_portal.py`: re-run the seven portal fixtures and assert the canonical `NormalizedJobVersion` output is byte-identical (excluding `extraction_metadata.<field>.attempts`, which is new). Adjust existing assertions to whitelist or ignore the new `attempts` key.

## 10. Out of scope / deferred

Explicitly **not** in this iteration. Each is a natural follow-up to the machinery shipped here.

- **Validator-driven fall-through.** A strategy entry could declare conditions under which a found result still counts as a miss — e.g. `require: { is_iso_currency: true }`, `require: { matches: '^\\d+$' }`, or a named validator from `validators/`. Implementation would extend `_classify` with a `"rejected"` outcome and record the failing validator in `attempts`. Deferred because it requires designing the validator-config surface and is not blocking the two requirements on this spec. Tracked for the next iteration of this component.
- **New strategies beyond `html_to_text`.** This spec adds exactly one new extractor strategy (`html_to_text`) to unblock the canonical example end-to-end. Other strategies that have come up informally — `markdown_to_text`, `json_decode`, `xpath`, `jmespath` (the latter two already have enum entries but no implementation) — remain deferred. Each should be motivated by a concrete portal need and added in its own change.
- **Refactor the hard-coded HTML→markdown step in `_assemble`** (`pipeline.py:239-250`). With the new recursive mechanism, `description_markdown` could be expressed in YAML as `{strategy: html_to_markdown, path: extracted.description_html}`. Out of scope here to keep the change additive and the seven portal regressions trivial. Worth doing in a follow-up that updates the seven portal configs in one sweep.
- **Topological / DAG-based field ordering.** Declaration order in YAML is the contract. A DAG would let authors write fields in any order and let the pipeline derive the order from `extracted.*` references. Rejected during brainstorming as too magical for this iteration.

## 11. Docs touched

Per AGENTS.md "Documentation requirements":

- `docs/components/normalization/README.md` — add a short subsection "Recursive extraction (`extracted.*` paths)" and "Iterative fallback semantics" near the existing "Extractor strategies" table; add `html_to_text` to that table.
- `config/portals.example.yml` — one comment block on an existing portal showing an `extracted.*` example. No behavior change to existing portal configs.
- `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md` — short "Update — 2026-05-17" pointer at the top linking to this spec.
- This spec's implementation plan will live at `docs/superpowers/plans/2026-05-17-recursive-iterative-extraction.md`.

## 12. Definition of done

Aligned with AGENTS.md:

- Recursive extraction works end-to-end via `path: extracted.<field>` for every extractor that today reads a path.
- Iterative fall-through covers `miss`, `blank`, and `error` outcomes; every attempt is recorded in `extraction_metadata.<field>.attempts`.
- `html_to_text` extractor implemented, registered, and exercised by tests.
- All existing tests pass. The seven portal regressions produce byte-identical `NormalizedJobVersion` output (modulo the new `attempts` key).
- New tests added per §9.
- Docs updated per §11.
- No new package dependencies. No schema or migration changes. No changes to `NormalizedJobVersion` / `ExtractionError` Pydantic contracts.
