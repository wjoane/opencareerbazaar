"""Tests for the S3 / MinIO RawArtifactStore.

Uses an in-memory fake S3 client satisfying the package's
``S3Client`` protocol — no boto3 or moto required at test time.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import pytest

from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)
from opencareerbazaar_ingestion.storage.s3 import S3ArtifactStore


class _FakeS3Client:
    """In-memory stand-in for ``boto3.client('s3')``.

    Records every ``put_object`` call and serves ``get_object`` from
    the same store. Body objects mimic boto3's StreamingBody with a
    ``.read()`` method returning ``bytes``.
    """

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.put_calls: list[dict[str, Any]] = []

    def put_object(
        self, *, Bucket: str, Key: str, Body: bytes, ContentType: str
    ) -> dict[str, Any]:
        self.put_calls.append(
            {"Bucket": Bucket, "Key": Key, "Body": Body, "ContentType": ContentType}
        )
        self.objects[(Bucket, Key)] = {"Body": Body, "ContentType": ContentType}
        return {"ETag": '"fake"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        stored = self.objects[(Bucket, Key)]
        return {"Body": BytesIO(stored["Body"]), "ContentType": stored["ContentType"]}


def _result(
    *, portal_id: str = "demo", external_id: str = "abc123"
) -> RawScrapeResult:
    return RawScrapeResult(
        portal_id=portal_id,
        listing_url=f"https://example.com/jobs/{external_id}",
        canonical_url=f"https://example.com/jobs/{external_id}",
        external_id=external_id,
        driver="json_api",
        fetched_at=datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc),
        http=HttpEnvelope(
            status_code=200,
            final_url=f"https://example.com/jobs/{external_id}",
        ),
        content_hash="sha256:0",
        raw={"title": "Engineer"},
        source_trace=SourceTrace(paths={"title": "text"}, partial=False),
    )


def test_put_writes_prefix_partitioned_key() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(
        client,
        bucket="opencareerbazaar-raw",
        prefix="ingestion",
        snapshot_id_factory=lambda: "snap-1",
    )

    snapshot = store.put(_result())

    # storage_key is prefix-relative (matches FilesystemArtifactStore).
    assert snapshot.storage_key == "demo/2026/05/14/abc123/snap-1.json"
    # The actual S3 Key includes the configured prefix.
    [call] = client.put_calls
    assert call["Bucket"] == "opencareerbazaar-raw"
    assert call["Key"] == "ingestion/demo/2026/05/14/abc123/snap-1.json"
    assert call["ContentType"] == "application/json"
    body = json.loads(call["Body"].decode("utf-8"))
    assert body["raw"] == {"title": "Engineer"}


def test_put_without_prefix_writes_root_key() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(
        client,
        bucket="raw",
        prefix="",
        snapshot_id_factory=lambda: "snap-1",
    )

    snapshot = store.put(_result())
    [call] = client.put_calls
    assert call["Key"] == "demo/2026/05/14/abc123/snap-1.json"
    assert snapshot.storage_key == call["Key"]


def test_get_round_trips() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(
        client,
        bucket="raw",
        prefix="ingestion",
        snapshot_id_factory=lambda: "snap-1",
    )

    snapshot = store.put(_result())
    loaded = store.get(snapshot.storage_key)

    assert loaded.external_id == "abc123"
    assert loaded.raw == {"title": "Engineer"}


def test_unsafe_external_id_is_sanitized() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(
        client,
        bucket="raw",
        prefix="ingestion",
        snapshot_id_factory=lambda: "snap-1",
    )

    snapshot = store.put(_result(external_id="../../etc/passwd"))

    # No traversal characters survive in the relative key.
    assert ".." not in snapshot.storage_key
    # Underscores stand in for the unsafe characters.
    assert snapshot.storage_key.startswith("demo/2026/05/14/")
    [call] = client.put_calls
    assert "../" not in call["Key"]


def test_put_rejects_traversal_portal_id() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(client, bucket="raw", prefix="ingestion")

    with pytest.raises(ValueError):
        store.put(_result(portal_id="../etc"))
    with pytest.raises(ValueError):
        store.put(_result(portal_id="a/b"))


def test_get_rejects_traversal_key() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(client, bucket="raw", prefix="ingestion")

    with pytest.raises(ValueError):
        store.get("../secret.json")
    with pytest.raises(ValueError):
        store.get("/etc/passwd")
    with pytest.raises(ValueError):
        store.get("demo/../../etc/passwd")


def test_get_strips_prefix_when_empty() -> None:
    client = _FakeS3Client()
    store = S3ArtifactStore(client, bucket="raw", prefix="")

    snapshot = store.put(_result())
    loaded = store.get(snapshot.storage_key)
    assert loaded.external_id == "abc123"
