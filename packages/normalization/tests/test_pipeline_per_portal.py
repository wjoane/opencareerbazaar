"""Run the pipeline against one real-ish fixture per portal.

The fixtures were sampled from data/raw/ingestion/... with descriptions
trimmed to keep them small. Each test asserts only the fields the portal
actually produces, accepting the others as NULL.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opencareerbazaar_normalization import NormalizationPipeline, load_normalization_configs

FIXTURE_DIR = Path(__file__).parent / "fixtures"
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "portals.example.yml"


@pytest.fixture(scope="module")
def configs():
    return load_normalization_configs(CONFIG_PATH)


def _load(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "fixture, portal_id, expectations",
    [
        (
            "raw_lever.json",
            "lever-palantir",
            {
                "title_truthy": True,
                "company_truthy": True,
            },
        ),
        (
            "raw_ashby.json",
            "ashby-demo",
            {
                "title_truthy": True,
                "company_truthy": True,
            },
        ),
        (
            "raw_realworkfromanywhere.json",
            "realworkfromanywhere",
            {
                "title_truthy": True,
                "company_truthy": True,
            },
        ),
        (
            "raw_workew.json",
            "workew",
            {
                "title_truthy": True,
                "company_truthy": True,
            },
        ),
        (
            "raw_remotive.json",
            "remotive",
            {
                "title_truthy": True,
                "company_truthy": True,
            },
        ),
        (
            "raw_weworkremotely.json",
            "weworkremotely",
            {
                "title_truthy": True,
            },
        ),
        (
            "raw_actiris.json",
            "actiris-brussels",
            {
                "title_truthy": True,
                "contract_term": "fixed_term",
                "employment_type": "full_time",
            },
        ),
    ],
)
def test_pipeline_per_portal(configs, fixture, portal_id, expectations) -> None:
    cfg = configs[portal_id]
    envelope = _load(fixture)
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.portal_id == portal_id
    assert nv.fingerprint_hash.startswith("sha256:")
    assert nv.normalization_status.value in {"completed", "failed"}

    if expectations.get("title_truthy"):
        assert nv.title and nv.title != "(missing title)"
    if expectations.get("company_truthy"):
        assert nv.company.name and nv.company.name != "Unknown"
    if "location_country" in expectations:
        assert nv.locations
        assert nv.locations[0].country_iso2 == expectations["location_country"]
    if "remote_policy" in expectations:
        assert nv.remote_policy and nv.remote_policy.value == expectations["remote_policy"]
    if "employment_type" in expectations:
        assert nv.employment_type and nv.employment_type.value == expectations["employment_type"]
    if expectations.get("salary_min_truthy"):
        assert nv.salary_min is not None and nv.salary_min > 0
    if "salary_currency" in expectations:
        assert nv.salary_currency == expectations["salary_currency"]
    if expectations.get("skills_truthy"):
        assert nv.skills_raw
    if expectations.get("languages_truthy"):
        assert nv.languages
    if "contract_term" in expectations:
        assert nv.contract_term is not None
        assert nv.contract_term.value == expectations["contract_term"]
