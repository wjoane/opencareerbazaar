"""S3-backed RawArtifactStore.

Writes one JSON envelope per snapshot under:

    s3://{bucket}/{prefix}/{portal_id}/{yyyy}/{mm}/{dd}/{external_id}/{snapshot_id}.json

Works against both AWS S3 and MinIO. The on-key layout mirrors the local
:class:`FilesystemArtifactStore` so swapping the backend is a pure
infrastructure change — same ``storage_key`` shape, same artifact JSON.

``boto3`` is an *optional* extra; the package itself does not import it.
Callers either pass a real ``boto3`` ``s3`` client to the store, or
construct one via :func:`boto3_client_from_env`. Tests pass a small
fake satisfying :class:`S3Client`.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Callable, Protocol, cast

from opencareerbazaar_ingestion.config import is_valid_portal_id
from opencareerbazaar_ingestion.contracts import RawScrapeResult, RawSnapshot


class S3Client(Protocol):
    """Minimal surface :class:`S3ArtifactStore` needs from an S3 client.

    Real ``boto3.client('s3')`` instances satisfy this protocol. The
    keyword-only signature mirrors boto3 exactly so we can swap in fakes
    in unit tests without pulling boto3 into the dependency closure.
    """

    def put_object(
        self, *, Bucket: str, Key: str, Body: bytes, ContentType: str
    ) -> Any: ...

    def get_object(self, *, Bucket: str, Key: str) -> Any: ...

    def delete_object(self, *, Bucket: str, Key: str) -> Any: ...


class S3ArtifactStore:
    """``RawArtifactStore`` that writes JSON envelopes to S3 / MinIO.

    The returned :class:`RawSnapshot.storage_key` is *prefix-relative*
    (e.g. ``demo/2026/05/14/abc123/snap-1.json``) — matching the
    filesystem store — so callers can move a portal's artifacts between
    backends without rewriting recorded keys.
    """

    def __init__(
        self,
        client: S3Client,
        bucket: str,
        *,
        prefix: str = "ingestion",
        snapshot_id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._prefix = prefix.strip("/")
        self._snapshot_id_factory = snapshot_id_factory

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def prefix(self) -> str:
        return self._prefix

    def put(self, result: RawScrapeResult) -> RawSnapshot:
        # Independent of the config-loader's slug check: the store must
        # refuse anything that could escape its prefix.
        if not is_valid_portal_id(result.portal_id):
            raise ValueError(
                f"refusing to store artifact: invalid portal_id "
                f"{result.portal_id!r}"
            )
        snapshot_id = self._snapshot_id_factory()
        fetched = result.fetched_at
        relative_key = (
            f"{result.portal_id}/{fetched.year:04d}/{fetched.month:02d}/"
            f"{fetched.day:02d}/{_safe_segment(result.external_id)}/"
            f"{_safe_segment(snapshot_id)}.json"
        )
        full_key = self._absolute_key(relative_key)
        body = result.model_dump_json(indent=2).encode("utf-8")
        self._client.put_object(
            Bucket=self._bucket,
            Key=full_key,
            Body=body,
            ContentType="application/json",
        )
        return RawSnapshot(storage_key=relative_key, result=result)

    def get(self, storage_key: str) -> RawScrapeResult:
        if _has_traversal(storage_key):
            raise ValueError(
                f"storage key {storage_key!r} escapes artifact prefix"
            )
        full_key = self._absolute_key(storage_key)
        obj = self._client.get_object(Bucket=self._bucket, Key=full_key)
        body = obj["Body"].read()
        if isinstance(body, bytes):
            body = body.decode("utf-8")
        return RawScrapeResult.from_envelope(json.loads(body))

    def _absolute_key(self, relative_key: str) -> str:
        return f"{self._prefix}/{relative_key}" if self._prefix else relative_key


def _has_traversal(value: str) -> bool:
    """Refuse storage keys that could escape the configured prefix."""

    if value.startswith("/") or "\\" in value:
        return True
    parts = value.split("/")
    return any(part in ("", "..", ".") for part in parts)


def _safe_segment(value: str) -> str:
    """Make ``value`` safe for a single S3 key segment.

    Anything outside alphanumerics / ``-`` / ``_`` is replaced with ``_``.
    Dots are forbidden so ``..`` traversal sequences cannot survive.
    Matches the filesystem store's sanitiser for cross-backend portability.
    """

    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value) or "unknown"


def boto3_client_from_env(
    *,
    endpoint_url: str | None = None,
    region_name: str | None = None,
    aws_access_key_id: str | None = None,
    aws_secret_access_key: str | None = None,
    use_ssl: bool = True,
) -> S3Client:
    """Build a boto3 ``s3`` client, importing boto3 lazily.

    ``endpoint_url`` lets callers point at MinIO
    (``http://minio:9000``); leave it unset for AWS S3. Raises
    ``ImportError`` if the optional ``[s3]`` extra is not installed.
    """

    try:
        import boto3
    except ImportError as exc:  # pragma: no cover - exercised via extras
        raise ImportError(
            "boto3 is required for S3ArtifactStore. Install with "
            "'pip install opencareerbazaar-ingestion[s3]'."
        ) from exc
    return cast(
        S3Client,
        boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region_name,
            aws_access_key_id=aws_access_key_id,
            aws_secret_access_key=aws_secret_access_key,
            use_ssl=use_ssl,
        ),
    )
