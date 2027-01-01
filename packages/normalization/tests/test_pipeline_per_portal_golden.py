"""Byte-identical regression sweep: pipeline output vs frozen golden dumps.

Each portal fixture must produce a `NormalizedJobVersion` whose
`model_dump(mode="json")` matches the on-disk golden, after scrubbing
fields that are inherently nondeterministic across runs (timestamps)
and one M2.1 addition that we explicitly excluded from the regression
contract: `extraction_metadata.<field>.attempts`.

This sweep runs the pipeline *without* a completion client, so it locks
the deterministic extractors (jsonpath / regex / enum_mapping) only. The
non-deterministic LLM layer is covered separately in
`test_pipeline_llm_e2e.py`. To keep this contract independent of whether
the gateway happens to be wired, we scrub the `llm`-strategy metadata and
the `llm gateway not configured` errors it would otherwise emit — so the
goldens don't churn whenever LLM-backed fields are added or removed.

Regenerate goldens after an intentional behavior change:

    python -m packages.normalization.tests.test_pipeline_per_portal_golden \\
        --regenerate

(or just run this file as a script from the package root).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from opencareerbazaar_normalization import NormalizationPipeline, load_normalization_configs

FIXTURE_DIR = Path(__file__).parent / "fixtures"
GOLDEN_DIR = FIXTURE_DIR / "golden"
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "portals.example.yml"
NORMALIZER_VERSION = "golden"

PORTAL_FIXTURES: list[tuple[str, str]] = [
    ("raw_lever.json", "lever-palantir"),
    ("raw_ashby.json", "ashby-demo"),
    ("raw_realworkfromanywhere.json", "realworkfromanywhere"),
    ("raw_workew.json", "workew"),
    ("raw_remotive.json", "remotive"),
    ("raw_weworkremotely.json", "weworkremotely"),
    ("raw_actiris.json", "actiris-brussels"),
]


_LLM_NOT_CONFIGURED = "llm gateway not configured"


def _scrub(dump: dict[str, Any]) -> dict[str, Any]:
    """Drop nondeterministic, M2.1-excluded, and LLM-layer keys before comparison.

    Removes timestamps and the M2.1 ``attempts`` counter, then strips the
    non-deterministic LLM layer: metadata entries whose winning strategy is
    ``llm`` (always empty here, since the sweep runs client-less) and the
    ``llm gateway not configured`` extraction errors they produce. What remains
    is the deterministic extraction contract this sweep exists to guard.
    """
    dump = dict(dump)
    dump.pop("normalized_at", None)
    meta = dump.get("extraction_metadata") or {}
    cleaned_meta: dict[str, Any] = {}
    for field, entry in meta.items():
        if isinstance(entry, dict):
            if entry.get("strategy") == "llm":
                continue
            entry.pop("processed_at", None)
            entry.pop("attempts", None)
        cleaned_meta[field] = entry
    dump["extraction_metadata"] = cleaned_meta
    errors = dump.get("extraction_errors")
    if isinstance(errors, list):
        dump["extraction_errors"] = [
            err
            for err in errors
            if not (isinstance(err, dict) and err.get("reason") == _LLM_NOT_CONFIGURED)
        ]
    return dump


def _produce_dump(fixture: str, portal_id: str) -> dict[str, Any]:
    configs = load_normalization_configs(CONFIG_PATH)
    envelope = json.loads((FIXTURE_DIR / fixture).read_text(encoding="utf-8"))
    pipeline = NormalizationPipeline(normalizer_version=NORMALIZER_VERSION)
    nv = pipeline.run(envelope=envelope, config=configs[portal_id])
    return _scrub(nv.model_dump(mode="json"))


@pytest.mark.parametrize("fixture, portal_id", PORTAL_FIXTURES)
def test_portal_output_matches_golden(fixture: str, portal_id: str) -> None:
    golden_path = GOLDEN_DIR / f"golden_{portal_id}.json"
    assert golden_path.exists(), (
        f"Missing golden for {portal_id} at {golden_path}. "
        f"Run `python {Path(__file__).name} --regenerate` from the tests dir."
    )
    expected = json.loads(golden_path.read_text(encoding="utf-8"))
    actual = _produce_dump(fixture, portal_id)
    assert actual == expected, (
        f"Golden mismatch for {portal_id}. "
        f"If intentional, regenerate goldens; otherwise inspect the diff."
    )


def _regenerate() -> None:
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for fixture, portal_id in PORTAL_FIXTURES:
        dump = _produce_dump(fixture, portal_id)
        out = GOLDEN_DIR / f"golden_{portal_id}.json"
        out.write_text(json.dumps(dump, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {out.relative_to(FIXTURE_DIR.parent)}")


if __name__ == "__main__":
    if "--regenerate" in sys.argv:
        _regenerate()
    else:
        print("Pass --regenerate to rewrite goldens.")
