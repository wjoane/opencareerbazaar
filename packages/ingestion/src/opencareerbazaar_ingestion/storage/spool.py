"""Ephemeral spool stores for per-listing input blobs (feed_split portals).

Distinct from RawArtifactStore: the spool holds *raw* per-listing payloads
that discovery splits out of a single feed, keyed by a transport-only key.
The scraper reads and then deletes them. Filesystem backend for demos/tests,
S3/MinIO backend for the worker stack.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from opencareerbazaar_ingestion.storage.s3 import S3Client


class SpoolPartNotFound(Exception):
    """Raised when a spool key has no stored object."""


def _is_s3_missing_key(exc: Exception) -> bool:
    """Return True only for S3/MinIO object-not-found responses.

    Matches ``NoSuchKey`` (AWS S3) and ``"404"`` (MinIO key-level error code)
    without importing boto3.  Deliberately ignores the HTTP status code so
    that bucket-level 404s (``NoSuchBucket``, misconfigured endpoints) are
    not silently swallowed as missing-key errors and instead propagate as
    transient/config errors for the caller to handle.
    """
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error_code = response.get("Error", {}).get("Code", "")
    return error_code in ("NoSuchKey", "404")


class SpoolStore(Protocol):
    def put_part(self, key: str, data: bytes, *, content_type: str) -> str: ...
    def open_part(self, key: str) -> bytes: ...
    def delete_part(self, key: str) -> None: ...


def _reject_traversal(key: str) -> None:
    if key.startswith("/") or "\\" in key:
        raise ValueError(f"spool key {key!r} escapes the spool root")
    if any(part in ("", "..", ".") for part in key.split("/")):
        raise ValueError(f"spool key {key!r} escapes the spool root")


class FilesystemSpoolStore:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def put_part(self, key: str, data: bytes, *, content_type: str) -> str:
        _reject_traversal(key)
        path = self._root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def open_part(self, key: str) -> bytes:
        _reject_traversal(key)
        path = self._root / key
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise SpoolPartNotFound(key) from exc

    def delete_part(self, key: str) -> None:
        _reject_traversal(key)
        (self._root / key).unlink(missing_ok=True)


class S3SpoolStore:
    def __init__(self, client: S3Client, bucket: str, *, prefix: str = "spool") -> None:
        self._client = client
        self._bucket = bucket
        self._prefix = prefix.strip("/")

    def _abs(self, key: str) -> str:
        _reject_traversal(key)
        return f"{self._prefix}/{key}" if self._prefix else key

    def put_part(self, key: str, data: bytes, *, content_type: str) -> str:
        self._client.put_object(
            Bucket=self._bucket, Key=self._abs(key), Body=data, ContentType=content_type
        )
        return key

    def open_part(self, key: str) -> bytes:
        try:
            obj = self._client.get_object(Bucket=self._bucket, Key=self._abs(key))
        except Exception as exc:  # noqa: BLE001
            if _is_s3_missing_key(exc):
                raise SpoolPartNotFound(key) from exc
            raise  # transient: network, auth, 5xx — caller should retry
        body = obj["Body"].read()
        return body if isinstance(body, bytes) else body.encode("utf-8")

    def delete_part(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=self._abs(key))
