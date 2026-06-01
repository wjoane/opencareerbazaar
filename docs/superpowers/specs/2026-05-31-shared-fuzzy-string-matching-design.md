# Shared Fuzzy String Matching + String-Normalization Consolidation — Design

Status: Accepted (2026-05-31).

**Date:** 2026-05-31

**Components:** `packages/shared` (new), `packages/deduplication`,
`packages/normalization`, `apps/api`

Supersedes the normalization section of
`2026-05-18-fuzzy-enum-matching-design.md`, which deferred accent
folding to "a shared helper" if non-ASCII sources appeared. This is
that shared helper, plus a sweep that routes the codebase's scattered
string-identity normalization through it.

## 1. Context

### 1.1 Fuzzy matching (two implementations)

- `packages/deduplication/.../fuzzy_title.py` — `title_fuzzy_ratio`
  (score, 0–100 int) and `title_fuzzy_match` (bool), on `rapidfuzz`
  `Levenshtein.normalized_similarity`. Normalization: `lower + strip +
  collapse-whitespace`. Default threshold `90`. Consumed by
  `apps/api/.../deduplication/matchers.py` (`FuzzyTitleTier`, which
  applies the threshold itself).
- `packages/normalization/.../extractors/enum_fuzzy.py` —
  `EnumFuzzyMatcher`, a config-driven engine (case-insensitive exact
  lookup, then length-gated fuzzy via `Levenshtein.distance` with a
  `score_cutoff`), per-field/per-key overrides, rich `MatchResult`.
  Normalization: `lower + strip` (no whitespace collapse, no accents).
  Defaults `max_l_dist=1`, `min_length=5` via `EnumFuzzyDefaults`,
  wired from `apps/api/app/core/config.py`.

`rapidfuzz` is imported in exactly these two files.

### 1.2 String-identity normalization (scattered)

The same "produce a canonical key for comparison/lookup" operation —
some variant of `strip + lower (+ collapse-whitespace) (+ fold
accents)` — is reimplemented inline across the codebase:

| # | Site | Current op | Vocab |
|---|------|-----------|-------|
| 1 | `normalization/fingerprint._norm` | strip+lower+collapse | n/a (hashed) |
| 2 | `deduplication/fuzzy_title.normalize_title` | strip+lower+collapse | n/a |
| 3 | `normalization/extractors/enum_fuzzy` (key + input) | strip+lower | ASCII keys |
| 4 | `normalization/normalizers/salary._interval_to_period` | strip+lower | ASCII keys |
| 5 | `normalization/normalizers/language._requirement_from_hint` | strip+lower | **accented** keys |
| 6 | `normalization/normalizers/language` `_LANG_MAP` lookup (`name`) | strip+lower | **accented** keys |
| 7 | `normalization/normalizers/language` `_SKILL_MAP` lookup | strip+lower | **accented** keys |
| 8 | `normalization/normalizers/boolean.normalize_boolean` | strip+lower | ASCII set |
| 9 | `apps/api/.../normalization/service._upsert_company` (`name_canonical`) | strip+lower | DB key |

`language.py` already hand-maintains accent variants as separate keys
(`néerlandais` / `neerlandais` / `néérlandais`), which a shared
accent-folding normalizer subsumes.

### 1.3 Whitespace / block cleaners (partial duplication)

Three multi-line cleaners share structure:

| Site | blank-lines `\n{3,}→\n\n` | per-line horizontal-WS collapse |
|------|--------------------------|---------------------------------|
| `normalization/transformers/string_cleanup` | identical | `[ \t ]+` (3-char) |
| `normalization/extractors/html_to_text` | identical | `[ ​  \t ]+` (6-char) |
| `normalization/extractors/html_to_markdown` | identical | same 6-char |

The two HTML classes are byte-identical; `string_cleanup`'s is a
3-char subset. `html_to_markdown` additionally has a markdown-specific
`[ \t]+\n → \n` rule (stays local).

### 1.4 Packaging

`packages/shared` is a stub (`README.md` "Planned" + `src/.gitkeep`,
no `pyproject.toml`), referenced by the Makefile install list. No root
`pyproject.toml` / uv workspace: packages are editable-installed
(`pip install -e packages/<x>[dev]`, setuptools, `src/` layout) into
one shared venv. Dependency edges today:
`deduplication → normalization → ingestion`; `apps/api` depends on
deduplication + normalization (so it has `rapidfuzz` transitively).

## 2. Goals

- One implementation of fuzzy string matching, in the shared package,
  with a clear score-vs-decision API split, centrally-defined defaults,
  and component overrides via presets/config.
- One string-identity normalizer (`normalize_for_match`) reused by all
  of §1.2; remove the inline reimplementations.
- One home for the shareable whitespace helpers in §1.3.
- Component public APIs preserved where there are real consumers; test-only
  exports cleaned up in the dead-code sweep (see §5.4 for `fuzzy_title.py`
  breaking changes).

## 3. Non-goals / deliberately out of scope

The task asks to consolidate "the remaining ~15 sites." Several grep
hits are **not** the same operation and are intentionally excluded
(consolidating them would be over-abstraction or a cross-package
dependency for marginal gain):

- `ingestion/crawler_policy._env_bool` — env-var truthy parse. Excluded
  to avoid adding a `jobfitengine-shared` (rapidfuzz-carrying)
  dependency to the upstream ingestion package for one helper. Noted as
  follow-up.
- `salary._to_decimal` (`strip().replace(" ","")`), salary Ashby inline
  `.lower()` comparisons (`== "salary"`, `.startswith("equity")`),
  `salary_currency.upper()` — numeric/one-off parsing, not
  identity-for-lookup.
- `config._normalize_shorthand` (YAML-shape rewrite), `location._*`,
  `date._normalize_string_date`, `workers.normalize_listing*` — matched
  on the word "normalize" only; unrelated domain logic.
- `html_to_markdown._WHITESPACE_RE` (`[ \t]+\n`) — markdown-specific;
  stays local.

No change to the canonical schema, the `EnumFuzzyMatcher` public API,
matcher behavior on ASCII input, or environment variables. No data
migration (see §6). `fuzzy_title.py` did lose `DEFAULT_THRESHOLD` and
`title_fuzzy_match` post-implementation (see §5.4).

## 4. Decisions (chosen with the maintainer)

1. **Location + dependency.** Bootstrap `jobfitengine-shared` as a real
   package; matcher lives there with `rapidfuzz` as a hard dependency.
   `rapidfuzz` is isolated to one module (`fuzzy.py`); normalization
   helpers live in stdlib-only `text.py`. Only packages that already
   carry `rapidfuzz` (deduplication, normalization, and transitively
   apps/api) take the new `jobfitengine-shared` dependency.
2. **Consolidation depth.** A unified `FuzzyStringMatcher` with presets
   is the single matching surface. `fuzzy_title.py` becomes a thin
   adapter. `EnumFuzzyMatcher` delegates its matching primitives
   (normalize + bounded distance) to shared while keeping its
   orchestration (config resolution, exact-first, overrides, tie-break).
3. **Normalization.** One normalizer: `strip + lower +
   collapse-whitespace + fold-accents`, accent folding **on by
   default**. Adopted by every §1.2 site. Intentional, documented
   behavior change for accented / oddly spaced inputs; ASCII unaffected.
4. **Fingerprint.** `fingerprint._norm` adopts the same normalizer
   (keeps its `None`/`Decimal` handling). Hashes change for accented
   inputs; no migration — prototype data regenerates.
5. **Accented vocab (language, salary).** Fold **both** input and
   table keys (build accent-folded lookup dicts at module load).
   `rémunération` and `remuneration` both resolve. More matches;
   intentional.
6. **Company key (apps/api).** `name_canonical` folds accents
   (`Nestlé` == `Nestle` for company dedup). No migration.
7. **Block cleaners.** Extract `collapse_blank_lines()` and
   `collapse_inline_whitespace()` to shared; adopt the 6-char
   horizontal-WS class everywhere. `string_cleanup` additionally folds
   U+2028/U+2029 (minor, accepted).

## 5. Design

### 5.1 New package layout

```
packages/shared/
  pyproject.toml                # setuptools, src layout, jobfitengine-shared
  README.md
  src/jobfitengine_shared/
    __init__.py
    text.py                     # stdlib only
    fuzzy.py                    # text + rapidfuzz
  tests/
    test_text.py
    test_fuzzy.py
```

`pyproject.toml` mirrors `packages/deduplication` (Python ≥3.12, ruff
line-length 100, mypy strict, pylint R-only, setuptools find under
`src`). Runtime dep: `rapidfuzz>=3.9.0`. Dev extras: pytest, ruff,
mypy, pylint.

### 5.2 `text.py` (stdlib only)

```python
_WS_RE = re.compile(r"\s+")
# Unified horizontal-WS class: space, tab, NBSP, ZWSP, LS, PS.
_INLINE_WS_RE = re.compile("[ \t ​  ]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")

def collapse_whitespace(value: str) -> str
    # _WS_RE.sub(" ", value).strip()  — all runs -> single space

def strip_accents(value: str) -> str
    # NFKD, drop unicodedata category "Mn"

def normalize_for_match(
    value: str, *,
    case_sensitive: bool = False,
    fold_accents: bool = True,
    collapse_ws: bool = True,
) -> str
    # strip -> lower (unless case_sensitive) -> strip_accents? -> collapse_ws?
    # Idempotent. The single canonical identity normalizer.

def collapse_inline_whitespace(text: str) -> str
    # "\n".join(_INLINE_WS_RE.sub(" ", line).strip() for line in text.split("\n"))
    # Preserves newlines; collapses intra-line horizontal whitespace.

def collapse_blank_lines(text: str) -> str
    # _BLANK_LINES_RE.sub("\n\n", text)
```

### 5.3 `fuzzy.py` (rapidfuzz)

Canonical defaults (single source of truth):

```python
DEFAULT_SIMILARITY_THRESHOLD = 90   # 0–100 (dedup spec §6.1)
DEFAULT_MAX_EDIT_DISTANCE = 1       # enum design 2026-05-18
DEFAULT_MIN_LENGTH = 5
```

Config + presets:

```python
@dataclass(frozen=True, slots=True)
class FuzzyConfig:
    threshold: int = DEFAULT_SIMILARITY_THRESHOLD   # similarity cutoff
    max_edit_distance: int | None = None            # set -> distance mode
    min_length: int = 0                            # below -> no fuzzy
    case_sensitive: bool = False
    fold_accents: bool = True
    collapse_ws: bool = True
    # __post_init__: 0<=threshold<=100, distances>=0, min_length>=0

DEFAULT_FUZZY_CONFIG = FuzzyConfig()
TITLE_FUZZY_CONFIG = FuzzyConfig(threshold=DEFAULT_SIMILARITY_THRESHOLD, min_length=0)
ENUM_FUZZY_CONFIG  = FuzzyConfig(max_edit_distance=DEFAULT_MAX_EDIT_DISTANCE,
                                 min_length=DEFAULT_MIN_LENGTH)
```

Pure module functions (assume already-normalized input; used by the hot
enum loop to avoid re-normalizing per candidate):

```python
def similarity_score(left: str, right: str) -> int
    # int(round(100 * Levenshtein.normalized_similarity(left, right)))

def bounded_distance(left: str, right: str, *, max_distance: int | None = None) -> int
    # Levenshtein.distance(left, right, score_cutoff=max_distance+1) when set
```

Matcher (unified surface + presets):

```python
class FuzzyStringMatcher:
    def __init__(self, config: FuzzyConfig = DEFAULT_FUZZY_CONFIG)
    def normalize(self, value: str) -> str        # text.normalize_for_match(config)
    def similarity(self, left, right) -> int       # SCORE
    def distance(self, left, right, *, max_distance=None) -> int
    def matches(self, left, right) -> bool         # DECISION
        # normalize both; empty -> False; min_length gate (either side);
        # max_edit_distance set -> distance <= it; else similarity >= threshold
```

### 5.4 Refactor: `fuzzy_title.py` (**breaking API changes**)

- `_MATCHER = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)`.
- `normalize_title` → `_MATCHER.normalize` (now folds accents).
- `title_fuzzy_ratio` → `_MATCHER.similarity` (no empty guard; keeps
  `100` for two empties).
- Remove direct `rapidfuzz` import and local `_WS_RE`.
- **Removed:** `DEFAULT_THRESHOLD` (pure re-export alias of
  `DEFAULT_SIMILARITY_THRESHOLD`; callers import the source directly)
  and `title_fuzzy_match` (used only in tests; callers use
  `title_fuzzy_ratio` or `FuzzyStringMatcher.matches`). Removed in the
  dead-code sweep following M8 implementation.

### 5.5 Refactor: `enum_fuzzy.py` (public API unchanged)

- Keep `EnumFuzzyDefaults`, `EnumFuzzyMatcher`, `MatchResult`,
  `_ResolvedRule`, and resolve / exact-first / min-length / tie-break.
- `EnumFuzzyDefaults` defaults reference `DEFAULT_MAX_EDIT_DISTANCE` /
  `DEFAULT_MIN_LENGTH`.
- `_MATCHER = FuzzyStringMatcher(ENUM_FUZZY_CONFIG)`.
- `_resolve_rules`: `source.strip().lower()` → `_MATCHER.normalize`
  (rename `_ResolvedRule.source_lower` → `source_normalized`).
- `match`: `raw.strip().lower()` → `_MATCHER.normalize`.
- `_best_fuzzy`: inline `Levenshtein.distance(...)` →
  `bounded_distance(candidate, rule.source_normalized,
  max_distance=rule.max_l_dist)` (both already normalized).
- Remove the lazy `rapidfuzz` import. Canonical keys are ASCII, so
  folding is a no-op on them; folding a non-ASCII *input* only helps it
  reach the ASCII keys.

### 5.6 Refactor: `fingerprint.py`

`_norm` keeps `None`/`Decimal` handling; the string branch →
`text.normalize_for_match(str(s))`. ASCII output unchanged; accented
output now folded.

### 5.7 Refactor: `salary.py`, `language.py`, `boolean.py`

- `salary._interval_to_period`: `interval.strip().lower()` →
  `normalize_for_match(interval)`; build `_PERIOD_HINTS` folded once
  (ASCII → unchanged). The `.replace(" ","_")` fallback stays.
- `language`: build accent-folded `_LANG_MAP` / `_SKILL_MAP` lookup
  dicts at module load; `_requirement_from_hint` and the `name` /
  `skill_key` lookups normalize input via `normalize_for_match`. The
  hand-written accent variants collapse into one folded key each
  (same value — harmless).
- `boolean.normalize_boolean`: `value.strip().lower()` →
  `normalize_for_match(value)` before set membership (ASCII sets →
  unchanged; accent fold harmless).

### 5.8 Refactor: `service.py` (apps/api)

`_upsert_company`: `nv.company.name.strip().lower()` →
`normalize_for_match(nv.company.name)`. Company dedup becomes
accent-insensitive.

### 5.9 Refactor: block cleaners (Group 6)

- `string_cleanup.clean_string`: keep `NFC` + invisible-char strip +
  CRLF handling; replace the local per-line collapse with
  `collapse_inline_whitespace`, and `_BLANK_LINES_RE.sub` with
  `collapse_blank_lines`. Drop local `_INLINE_WS_RE` / `_BLANK_LINES_RE`.
- `html_to_text._to_plain_text` and `html_to_markdown._clean`: same two
  swaps; drop their local `_HORIZONTAL_WS_RE` / `_BLANK_LINES_RE`.
  `html_to_markdown` keeps its local `_WHITESPACE_RE`.

### 5.10 Dependencies & build

- `packages/shared/pyproject.toml`: add `rapidfuzz>=3.9.0`.
- `deduplication` + `normalization` pyproject: remove
  `rapidfuzz>=3.9.0`, add `jobfitengine-shared`.
- `apps/api` already depends on both (rapidfuzz transitive); no
  rapidfuzz import there.
- `apps/api/Dockerfile` (the authoritative install site; there is no
  CI). Its `RUN pip install` block installs the packages in
  dependency order (ingestion → normalization → deduplication) so pip
  never reaches PyPI for an in-repo package. Add
  `pip install -e /packages/shared` **first** (it is the new base of
  the chain), before ingestion. Update the explanatory comment to
  mention shared.
- Makefile: add `test-shared` / `lint-shared` targets (mirroring the
  three existing package targets), prepend `test-shared` to
  `test-packages` and `lint-shared` to `lint-packages`, and add both to
  `.PHONY` + the `help` text.
- Host testing (the `.venv` that `LOCAL_PY` points at) must also have
  `pip install -e packages/shared[dev]` run for `make test-shared` /
  `test-normalization` to import `jobfitengine_shared`.

## 6. Behavior changes (intentional, documented)

- All fuzzy + identity normalization now folds accents and collapses
  whitespace uniformly. Affected: title dedup, enum matching,
  fingerprints, salary-interval / language / boolean lookups, company
  `name_canonical`. Accented or multi-space inputs that previously
  missed may now match; folded fingerprints differ from before.
- `string_cleanup` now also collapses U+2028/U+2029 within a line.
- No migration: prototype data regenerates via the pipeline/demos.
- No change to `DEFAULT_THRESHOLD` (90) or enum defaults (1 / 5) — only
  their definition site moves to shared.
- All existing ASCII-only tests stay green; new tests cover the accent
  / whitespace behavior.

## 7. Acceptance criteria

- `jobfitengine_shared` importable after `pip install -e
  packages/shared[dev]`; `make test-shared` runs.
- `rapidfuzz` imported only from `jobfitengine_shared.fuzzy`; `grep`
  finds none in dedup or normalization.
- No inline `strip().lower()` identity-normalization remains at sites
  §1.2 1–9 (each delegates to `normalize_for_match`); the three block
  cleaners use the shared whitespace helpers.
- `make test-packages` (incl. `test-shared`) and the `apps/api` tests
  pass; lint/format/type pass (ruff 100, mypy strict, pylint R).
- `packages/shared/README.md` + `docs/components/shared/README.md`
  document the API; the 2026-05-18 enum design's normalization note
  points at the shared helper; an ADR records the rapidfuzz-in-shared
  decision.

## 8. Testing

- `packages/shared/tests/test_text.py`: `collapse_whitespace`,
  `strip_accents`, `normalize_for_match` (case, accents, whitespace,
  empty, idempotence, flag combinations), `collapse_inline_whitespace`
  (newlines preserved, 6-char class), `collapse_blank_lines`.
- `packages/shared/tests/test_fuzzy.py`: exact / case / whitespace /
  typo within & outside threshold; very short; empty; distance mode;
  `min_length` gate; presets; score-vs-decision split.
- `deduplication/tests/test_fuzzy_title.py`: keep; add accent cases.
- `normalization` tests: `test_enum_fuzzy_matcher` (keep ASCII; add
  accent + internal-whitespace; assert defaults 1 / 5);
  `test_fingerprint` (add `Señor`==`Senor` equality);
  `test_normalizer_salary` / `_language` / `_boolean` (add accented or
  spaced inputs that now resolve); `test_transformer_string_cleanup`,
  `test_extractor_html_to_text`, `test_extractor_html_to_markdown`
  (stay green; add a U+2028 / NBSP case where relevant).
- `apps/api`: a company-upsert test asserting `Nestlé` / `Nestle`
  share one `name_canonical`.

## 9. Follow-ups

- `ingestion/crawler_policy._env_bool` consolidation (needs a decision
  on giving ingestion a `jobfitengine-shared` dependency, or a
  rapidfuzz-optional extra on shared).
- `casefold` vs `lower` for matching (kept `lower` to match existing
  code).
