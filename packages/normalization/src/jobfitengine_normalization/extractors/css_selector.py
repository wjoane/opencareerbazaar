"""CSS selector extractor.

The ``value`` field encodes ``selector#mode`` (mirroring the convention
used by the ingestion HTML scraper):

  ``li.location#text``       -> text() of the first match
  ``a.apply#attr:href``      -> href attribute of the first match
  ``ul.locations#texts``     -> list of text() across all matches
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class CssSelectorExtractor:
    name = "css_selector"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path or not isinstance(spec.value, str):
            return ExtractionResult(
                found=False, strategy=self.name,
                error="css_selector strategy requires 'path' (to HTML) and 'value' "
                      "(selector#mode)",
            )
        if "#" not in spec.value:
            return ExtractionResult(
                found=False, strategy=self.name,
                error=f"css_selector value {spec.value!r} must include '#mode' "
                      "(e.g. '.x#text' or '.x#attr:href')",
            )
        selector, mode = spec.value.rsplit("#", 1)
        html = _extract_path(ctx.envelope, spec.path)
        if not isinstance(html, str):
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)

        soup = BeautifulSoup(html, "lxml")
        if mode == "texts":
            matches = soup.select(selector)
            if not matches:
                return ExtractionResult(found=False, strategy=self.name,
                                        source_path=f"css:{spec.value} on {spec.path}")
            return ExtractionResult(
                found=True, raw_value=[m.get_text(" ", strip=True) for m in matches],
                strategy=self.name,
                source_path=f"css:{spec.value} on {spec.path}",
            )
        match = soup.select_one(selector)
        if match is None:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"css:{spec.value} on {spec.path}")
        if mode == "text":
            value: object = match.get_text(" ", strip=True)
        elif mode.startswith("attr:"):
            attr = mode.split(":", 1)[1]
            value = match.get(attr)
            if value is None:
                return ExtractionResult(found=False, strategy=self.name,
                                        source_path=f"css:{spec.value} on {spec.path}")
        elif mode == "html":
            value = match.decode_contents()
        else:
            return ExtractionResult(found=False, strategy=self.name,
                                    error=f"unknown css mode {mode!r}")
        return ExtractionResult(
            found=True, raw_value=value, strategy=self.name,
            source_path=f"css:{spec.value} on {spec.path}",
        )
