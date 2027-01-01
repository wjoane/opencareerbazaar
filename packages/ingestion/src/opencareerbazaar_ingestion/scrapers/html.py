"""HTML scraper driver.

Fetches a listing URL with a configured ``User-Agent`` + headers and runs
a field map over the resulting HTML. Three field-spec forms are supported:

* ``{"literal": <value>}``
    A constant value (also accepted by the JSON driver).

* ``{"selector": "<css>", "value": "text" | "html" | "attr:<name>"}``
    A CSS selector + extraction mode. ``text`` collapses whitespace.
    ``html`` returns inner markup. ``attr:<name>`` returns the named
    attribute on the matched element.

* ``{"json_ld": {"type": "<schema_type>", "path": "<path>"}}``
    Selects the first ``<script type="application/ld+json">`` whose top
    level ``@type`` equals ``type`` and extracts via the same restricted
    JSON path machinery as :mod:`opencareerbazaar_shared.mapping`. Use
    ``path: "$"`` to capture the entire object.

Missing required fields are reported via ``source_trace.partial`` rather
than raising, so a single missing optional element does not lose the rest
of the artifact.
"""

from __future__ import annotations

import json
from opencareerbazaar_shared.logging import get_logger
from typing import Any

from bs4 import BeautifulSoup, Tag

from opencareerbazaar_ingestion.config import PortalConfig
from opencareerbazaar_ingestion.contracts import RawScrapeResult, ScrapeListingJob
from opencareerbazaar_ingestion.scrapers.base import BaseScraperDriver
from opencareerbazaar_shared.mapping import extract, join_values

logger = get_logger("ingestion")


class HtmlScraperDriver(BaseScraperDriver):
    name = "html"

    def scrape(self, job: ScrapeListingJob, portal: PortalConfig) -> RawScrapeResult:
        response = self._fetch(job.listing_url, portal)
        if response.status_code >= 400:
            raise RuntimeError(
                f"scrape failed for {job.portal_id}/{job.external_id}: HTTP {response.status_code}"
            )

        soup = BeautifulSoup(response.text, "lxml")
        ld_blobs = _parse_jsonld_blocks(soup)
        raw, paths, partial = _apply_html_field_map(soup, ld_blobs, portal.scraping.fields)
        return self._build_result(
            job=job, response=response, raw=raw, paths=paths, partial=partial
        )


def _parse_jsonld_blocks(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Return the parsed top-level objects of every ``ld+json`` script.

    Lists embedded inside a single ``<script>`` are flattened; non-dict
    entries and parse failures are skipped silently.
    """

    out: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        text = script.string or script.get_text() or ""
        text = text.strip()
        if not text:
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.debug("ld+json parse failed", exc=exc)
            continue
        if isinstance(data, list):
            out.extend(item for item in data if isinstance(item, dict))
        elif isinstance(data, dict):
            out.append(data)
    return out


def _apply_html_field_map(
    soup: Tag,
    ld_blobs: list[dict[str, Any]],
    field_map: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str], bool]:
    raw: dict[str, Any] = {}
    paths: dict[str, str] = {}
    partial = False
    for key, spec in field_map.items():
        if isinstance(spec, str):
            # Plain path strings only make sense on JSON sources.
            raise TypeError(
                f"Field-map value for {key!r} is a path string, "
                "which is not supported by the html driver. Use a {selector,value} "
                "or {json_ld} spec instead."
            )
        if not isinstance(spec, dict):
            raise TypeError(
                f"Field-map value for {key!r} must be a dict for the html driver"
            )
        raw[key], paths[key] = _resolve_html_spec(soup, ld_blobs, spec)
        if raw[key] is None and "literal" not in spec:
            partial = True
    return raw, paths, partial


def _resolve_html_spec(
    soup: Tag, ld_blobs: list[dict[str, Any]], spec: dict[str, Any]
) -> tuple[Any, str]:
    """Evaluate one html field spec; return ``(value, trace)``."""
    if "literal" in spec:
        return spec["literal"], "<literal>"
    if "selector" in spec:
        return _extract_css(soup, spec)
    if "json_ld" in spec:
        return _extract_jsonld(ld_blobs, spec["json_ld"])
    if "join" in spec:
        values = (_resolve_html_spec(soup, ld_blobs, part)[0] for part in spec["join"])
        return join_values(values, spec.get("separator", "")), "<join>"
    raise ValueError(f"Unsupported html field-map spec: {spec!r}")


def _extract_css(soup: Tag, spec: dict[str, Any]) -> tuple[Any, str]:
    selector = spec["selector"]
    if not isinstance(selector, str):
        raise TypeError("'selector' must be a string")
    value_mode = spec.get("value", "text")
    if not isinstance(value_mode, str):
        raise TypeError("'value' must be a string")

    multiple = bool(spec.get("multiple", False))
    elements = soup.select(selector)
    if not elements:
        return None, f"css:{selector}#{value_mode}"
    if multiple:
        return [_value_from_element(el, value_mode) for el in elements], f"css:{selector}#{value_mode}[]"
    return _value_from_element(elements[0], value_mode), f"css:{selector}#{value_mode}"


def _value_from_element(element: Tag, value_mode: str) -> Any:
    if value_mode == "text":
        return element.get_text(strip=True, separator=" ")
    if value_mode == "html":
        return element.decode_contents()
    if value_mode.startswith("attr:"):
        attr_name = value_mode.split(":", 1)[1]
        attr_value = element.get(attr_name)
        if isinstance(attr_value, list):
            return " ".join(str(v) for v in attr_value)
        return attr_value
    raise ValueError(f"Unsupported value mode: {value_mode!r}")


def _extract_jsonld(ld_blobs: list[dict[str, Any]], spec: dict[str, Any]) -> tuple[Any, str]:
    wanted_type = spec.get("type")
    path = spec.get("path", "$")
    if not isinstance(path, str):
        raise TypeError("'json_ld.path' must be a string")
    trace = f"ld+json:type={wanted_type}#{path}"
    for blob in ld_blobs:
        blob_type = blob.get("@type")
        if isinstance(blob_type, list):
            matches = wanted_type in blob_type
        else:
            matches = blob_type == wanted_type
        if not matches:
            continue
        return extract(blob, path), trace
    return None, trace
