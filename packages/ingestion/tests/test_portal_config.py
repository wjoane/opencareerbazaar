from pathlib import Path

import pytest

from jobfitengine_ingestion.config import load_portal_config


def _write(tmp_path: Path, yaml_text: str) -> Path:
    path = tmp_path / "portals.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return path


_VALID_YAML = """
version: 1
portals:
  - id: demo
    name: Demo
    enabled: true
    base_url: https://demo.example.com
    default_driver: json_api
    request:
      user_agent: "${UA}"
    discovery:
      full:
        start_urls: ["/jobs"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "url"
    scraping:
      driver: json_api
      detail_url_template: "/jobs/{external_id}"
      fields:
        title: "title"
        company: { literal: "Demo Co" }
"""


def test_loads_valid_config(tmp_path: Path) -> None:
    path = _write(tmp_path, _VALID_YAML)
    doc = load_portal_config(path, env={"UA": "jobfit/0.1"})
    assert doc.version == 1
    assert len(doc.portals) == 1
    portal = doc.portals[0]
    assert portal.id == "demo"
    assert portal.request.user_agent == "jobfit/0.1"
    assert portal.scraping.fields["company"] == {"literal": "Demo Co"}


def test_missing_env_var_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, _VALID_YAML)
    with pytest.raises(KeyError):
        load_portal_config(path, env={})


def test_duplicate_portal_ids_rejected(tmp_path: Path) -> None:
    yaml_text = _VALID_YAML.replace(
        "portals:",
        "portals:\n  - id: demo\n    name: Demo dup\n    base_url: https://x\n    default_driver: json_api\n    discovery:\n      full: { start_urls: [\"/x\"], external_id_path: id, listing_url_path: url }\n    scraping:\n      driver: json_api\n      detail_url_template: \"/x/{external_id}\"\n      fields: { title: title }",
    )
    path = _write(tmp_path, yaml_text)
    with pytest.raises(Exception):
        load_portal_config(path, env={"UA": "ua"})


def test_discovery_requires_full_or_incremental(tmp_path: Path) -> None:
    bad = _VALID_YAML.replace(
        "discovery:\n      full:\n        start_urls: [\"/jobs\"]\n        items_path: \"$\"\n        external_id_path: \"id\"\n        listing_url_path: \"url\"",
        "discovery: {}",
    )
    path = _write(tmp_path, bad)
    with pytest.raises(Exception):
        load_portal_config(path, env={"UA": "ua"})


def test_scraping_requires_template_or_select(tmp_path: Path) -> None:
    bad = _VALID_YAML.replace(
        "      detail_url_template: \"/jobs/{external_id}\"\n      fields:",
        "      fields:",
    )
    path = _write(tmp_path, bad)
    with pytest.raises(Exception):
        load_portal_config(path, env={"UA": "ua"})


def test_portal_id_must_be_slug(tmp_path: Path) -> None:
    # Portal IDs become filesystem path segments under the artifact root.
    # Anything that could escape the root (slashes, ``..``, whitespace,
    # uppercase, etc.) must be rejected by config validation rather than
    # relying on every storage backend to re-sanitize.
    bad_ids = ["../etc", "demo/x", "DEMO", "demo.thing", "demo space", ""]
    for bad_id in bad_ids:
        text = _VALID_YAML.replace("id: demo", f"id: {bad_id!r}")
        path = _write(tmp_path, text)
        with pytest.raises(Exception):
            load_portal_config(path, env={"UA": "ua"})


def test_enabled_portals_filter(tmp_path: Path) -> None:
    text = _VALID_YAML + """
  - id: disabled-portal
    name: Disabled
    enabled: false
    base_url: https://off.example.com
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/x"]
        external_id_path: "id"
        listing_url_path: "url"
    scraping:
      driver: json_api
      detail_url_template: "/x/{external_id}"
      fields:
        title: "title"
"""
    path = _write(tmp_path, text)
    doc = load_portal_config(path, env={"UA": "ua"})
    assert [p.id for p in doc.enabled_portals()] == ["demo"]


_ICON_PORTAL_BODY = """
version: 1
portals:
  - id: demo
    name: Demo
    enabled: true
    base_url: https://example.com
    default_driver: json_api
    icon: {icon_value}
    discovery:
      full:
        start_urls: ["/jobs"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "url"
    scraping:
      driver: json_api
      detail_url_template: "/jobs/{{external_id}}"
      fields:
        title: "title"
"""


def test_portal_icon_accepts_svg(tmp_path: Path) -> None:
    body = _ICON_PORTAL_BODY.format(icon_value="demo.svg")
    path = _write(tmp_path, body)
    doc = load_portal_config(path, env={})
    assert doc.portals[0].icon == "demo.svg"


def test_portal_icon_accepts_png(tmp_path: Path) -> None:
    body = _ICON_PORTAL_BODY.format(icon_value="demo.png")
    path = _write(tmp_path, body)
    doc = load_portal_config(path, env={})
    assert doc.portals[0].icon == "demo.png"


def test_portal_icon_defaults_to_none(tmp_path: Path) -> None:
    path = _write(tmp_path, _VALID_YAML)
    doc = load_portal_config(path, env={"UA": "jobfit/0.1"})
    assert doc.portals[0].icon is None


@pytest.mark.parametrize(
    "bad_icon",
    ["../escape.svg", "sub/dir.svg", "demo.gif", "demo", "a" * 65 + ".svg"],
)
def test_portal_icon_invalid_rejected(tmp_path: Path, bad_icon: str) -> None:
    body = _ICON_PORTAL_BODY.format(icon_value=bad_icon)
    path = _write(tmp_path, body)
    with pytest.raises(Exception):
        load_portal_config(path, env={})


def _scraping(**kw):
    from jobfitengine_ingestion.config import ScrapingConfig
    base = {"driver": "json_api", "fields": {"title": "text"}}
    base.update(kw)
    return ScrapingConfig(**base)


def test_scraping_input_defaults_to_remote():
    cfg = _scraping(detail_url_template="/jobs/{external_id}")
    assert cfg.input == "remote"


def test_feed_split_requires_detail_select():
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="feed_split"):
        _scraping(input="feed_split", detail_url_template="/feed")


def test_feed_split_accepts_detail_select():
    from jobfitengine_ingestion.config import DetailSelect
    cfg = _scraping(
        input="feed_split",
        detail_select=DetailSelect(items_path="jobs", id_path="id"),
    )
    assert cfg.input == "feed_split"


def test_remote_detail_select_without_template_rejected():
    from jobfitengine_ingestion.config import DetailSelect
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="detail_url_template"):
        _scraping(
            input="remote",
            detail_select=DetailSelect(items_path="jobs", id_path="id"),
        )


def test_feed_split_detail_select_without_template_accepted():
    from jobfitengine_ingestion.config import DetailSelect
    cfg = _scraping(
        input="feed_split",
        detail_select=DetailSelect(items_path="jobs", id_path="id"),
    )
    assert cfg.input == "feed_split"
    assert cfg.detail_url_template is None


def test_json_api_feed_split_without_detail_select_rejected():
    """json_api + feed_split with only feed (no detail_select) must fail validation."""
    from jobfitengine_ingestion.config import FeedSelect
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="detail_select"):
        _scraping(
            driver="json_api",
            input="feed_split",
            feed=FeedSelect(),
        )


def test_rss_feed_split_without_feed_rejected():
    """rss_feed + feed_split with only detail_select (no feed) must fail validation."""
    from jobfitengine_ingestion.config import DetailSelect
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="feed"):
        _scraping(
            driver="rss_feed",
            input="feed_split",
            detail_select=DetailSelect(items_path="items", id_path="id"),
        )


def test_unsupported_driver_feed_split_rejected():
    """Drivers other than json_api and rss_feed must not be paired with feed_split."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="feed_split"):
        _scraping(
            driver="html_scraper",
            input="feed_split",
            detail_url_template="/jobs/{external_id}",
        )
