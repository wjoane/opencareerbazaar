import pytest

from opencareerbazaar_ingestion import load_portal_config
from opencareerbazaar_ingestion.config import materialize_ats_portal

_ATS_YAML = """
version: 1
portals:
  - id: ashby
    name: Ashby
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    ats:
      system: ashby
    discovery:
      start_urls: ["/posting-api/job-board/{site}?includeCompensation=true"]
      items_path: "jobs"
      external_id_path: "id"
      listing_url_path: "jobUrl"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""

_ATS_YAML_NO_SITE = _ATS_YAML.replace("{site}", "fixed-company")


def _load(tmp_path, text):
    p = tmp_path / "p.yml"
    p.write_text(text, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def test_ats_portal_parses(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    assert portal.ats is not None
    assert portal.ats.system == "ashby"


def test_ats_portal_requires_site_placeholder(tmp_path):
    with pytest.raises(Exception) as exc:
        _load(tmp_path, _ATS_YAML_NO_SITE)
    assert "{site}" in str(exc.value)


def test_materialize_substitutes_site_only(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    concrete = materialize_ats_portal(portal, "Deel")
    assert concrete.ats is None
    assert concrete.discovery.start_urls == ["/posting-api/job-board/Deel?includeCompensation=true"]


def test_materialize_preserves_other_placeholders(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    portal = portal.model_copy(
        update={
            "scraping": portal.scraping.model_copy(
                update={
                    "detail_url_template": "/posting/{site}/{external_id}",
                    "input": "remote",
                    "detail_select": None,
                }
            )
        }
    )
    concrete = materialize_ats_portal(portal, "Deel")
    assert concrete.scraping.detail_url_template == "/posting/Deel/{external_id}"


def test_materialize_rejects_unsafe_slug(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    with pytest.raises(ValueError, match="unsafe"):
        materialize_ats_portal(portal, "a/b")
