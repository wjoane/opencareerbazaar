"""Filesystem-backed RawArtifactStore.

Writes one JSON envelope per snapshot under:

    {root}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json

The layout mirrors the production MinIO/S3 layout documented in
``packages/ingestion/README.md`` so a future swap is a one-class
change.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Callable

from opencareerbazaar_ingestion.config import is_valid_portal_id
from opencareerbazaar_ingestion.contracts import RawScrapeResult, RawSnapshot


class FilesystemArtifactStore:
    def __init__(
        self,
        root: str | Path,
        *,
        snapshot_id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._root = Path(root)
        self._snapshot_id_factory = snapshot_id_factory

    @property
    def root(self) -> Path:
        return self._root

    def put(self, result: RawScrapeResult) -> RawSnapshot:
        # Independent of the config-loader's slug check: the store must
        # refuse anything that could escape its root.
        if not is_valid_portal_id(result.portal_id):
            raise ValueError(
                f"refusing to store artifact: invalid portal_id "
                f"{result.portal_id!r}"
            )
        snapshot_id = self._snapshot_id_factory()
        fetched = result.fetched_at
        key = (
            f"{result.portal_id}/{fetched.year:04d}/{fetched.month:02d}/{fetched.day:02d}/"
            f"{_safe_segment(result.external_id)}/{_safe_segment(snapshot_id)}.json"
        )
        path = self._resolved_under_root(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return RawSnapshot(storage_key=key, result=result)

    def get(self, storage_key: str) -> RawScrapeResult:
        path = self._resolved_under_root(storage_key)
        data = json.loads(path.read_text(encoding="utf-8"))
        return RawScrapeResult.from_envelope(data)

    def _resolved_under_root(self, storage_key: str) -> Path:
        """Resolve ``storage_key`` against the root and refuse traversal.

        Joining ``Path("/etc/passwd")`` onto ``self._root`` would discard
        the root entirely; resolving after the join ensures both relative
        ``..`` segments and absolute keys are caught by a single check.
        """

        root_resolved = self._root.resolve()
        candidate = (self._root / storage_key).resolve()
        if candidate != root_resolved and root_resolved not in candidate.parents:
            raise ValueError(
                f"storage key {storage_key!r} escapes artifact root"
            )
        return candidate


def _safe_segment(value: str) -> str:
    """Make ``value`` safe for a single filesystem path segment.

    Anything that isn't alphanumeric or ``-`` / ``_`` is replaced with ``_``.
    Dots are forbidden so that traversal sequences like ``..`` cannot survive.
    """

    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value) or "unknown"
