"""Minimal object-storage surface the documents feature needs from an S3 client.

Kept in its own module because vulture flags the keyword-only stub parameter
names (Bucket/Key/Body/ContentType, mirroring boto3 exactly) as unused; the
Makefile excludes only this file, same as the S3Client Protocol precedent in
``packages/ingestion``.
"""

from __future__ import annotations

from typing import Any, Protocol


class ObjectStore(Protocol):
    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> Any: ...
