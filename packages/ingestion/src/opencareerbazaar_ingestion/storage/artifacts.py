"""RawArtifactStore protocol."""

from __future__ import annotations

from typing import Protocol

from opencareerbazaar_ingestion.contracts import RawScrapeResult, RawSnapshot


class RawArtifactStore(Protocol):
    def put(self, result: RawScrapeResult) -> RawSnapshot: ...

    def get(self, storage_key: str) -> RawScrapeResult: ...
