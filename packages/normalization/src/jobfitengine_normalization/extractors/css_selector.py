"""CSS selector extractor.

The ``value`` field encodes ``selector#mode`` (mirroring the convention
used by the ingestion HTML scraper):

  ``li.location#text``       -> text() of the first match
  ``a.apply#attr:href``      -> href attribute of the first match
  ``ul.locations#texts``     -> list of text() across all matches
"""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path


class CssSelectorExtractor:
    name = "css_selector"

    def _validate_spec(self, spec: FieldStrategy) -> str | None:
        if not spec.path or not isinstance(spec.value, str):
            return (
                "css_selector strategy requires 'path' (to HTML) and 'value' "
                "(selector#mode)"
            )
        if "#" not in spec.value:
            return (
                f"css_selector value {spec.value!r} must include '#mode' "
                "(e.g. '.x#text' or '.x#attr:href')"
            )
        return None

    def _extract_texts(self, soup: BeautifulSoup, selector: str, source_path: str) -> ExtractionResult:
        matches = soup.select(selector)
        if not matches:
            return ExtractionResult(found=False, strategy=self.name, source_path=source_path)
        return ExtractionResult(
            found=True,
            raw_value=[match.get_text(" ", strip=True) for match in matches],
            strategy=self.name,
            source_path=source_path,
        )

    def _extract_single_match(self, match: Tag, mode: str, source_path: str) -> ExtractionResult:
        if mode == "text":
            return ExtractionResult(
                found=True,
                raw_value=match.get_text(" ", strip=True),
                strategy=self.name,
                source_path=source_path,
            )
        if mode.startswith("attr:"):
            attr = mode.split(":", 1)[1]
            value = match.get(attr)
            if value is None:
                return ExtractionResult(found=False, strategy=self.name, source_path=source_path)
            return ExtractionResult(
                found=True,
                raw_value=value,
                strategy=self.name,
                source_path=source_path,
            )
        if mode == "html":
            return ExtractionResult(
                found=True,
                raw_value=match.decode_contents(),
                strategy=self.name,
                source_path=source_path,
            )
        return ExtractionResult(found=False, strategy=self.name, error=f"unknown css mode {mode!r}")

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        spec_error = self._validate_spec(spec)
        if spec_error is not None:
            return ExtractionResult(
                found=False, strategy=self.name,
                error=spec_error,
            )

        assert spec.path is not None  # guaranteed by _validate_spec
        selector, mode = spec.value.rsplit("#", 1)
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str):
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)

        soup = BeautifulSoup(html, "lxml")
        source_path = f"css:{spec.value} on {spec.path}"
        if mode == "texts":
            return self._extract_texts(soup, selector, source_path)

        match = soup.select_one(selector)
        if match is None:
            return ExtractionResult(found=False, strategy=self.name, source_path=source_path)
        return self._extract_single_match(match, mode, source_path)
