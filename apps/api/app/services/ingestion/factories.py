"""Factory that wires concrete dependencies for :class:`IngestionService`.

Celery tasks call :func:`build_ingestion_service` to obtain a service
instance bound to:

* the application's lazy SQLAlchemy session factory;
* an ``httpx``-backed ``HttpClient`` with the configured timeout;
* an :class:`S3ArtifactStore` pointed at MinIO / S3 via env-driven settings.

Tests skip this factory and inject a ``FilesystemArtifactStore`` +
``FakeHttpClient`` directly.
"""

from __future__ import annotations

from jobfitengine_ingestion import (
    HttpxClient,
    S3ArtifactStore,
    boto3_client_from_env,
)

from app.core.config import settings
from app.db import get_session_factory
from app.services.ingestion.service import IngestionService


def _ensure_bucket(s3_client: object, bucket: str) -> None:
    """Create *bucket* if it does not already exist.

    MinIO raises ``BucketAlreadyOwnedByYou`` on a repeat create; AWS S3 is
    idempotent for the owner in us-east-1 and raises the same error elsewhere.
    A broad catch mirrors the integration-test fixture and keeps this
    infrastructure-neutral.
    """
    try:
        s3_client.create_bucket(Bucket=bucket)  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass


def build_ingestion_service(*, http_timeout_seconds: float = 30.0) -> IngestionService:
    """Construct a production-wired :class:`IngestionService`.

    The S3 client points at ``settings.s3_endpoint_url`` (MinIO in the
    dev compose stack, AWS in production). Bucket and prefix come from
    ``settings.s3_bucket_raw`` and ``settings.ingestion_artifact_prefix``.
    """

    s3_client = boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        use_ssl=settings.s3_use_ssl,
    )
    _ensure_bucket(s3_client, settings.s3_bucket_raw)
    store = S3ArtifactStore(
        s3_client,
        bucket=settings.s3_bucket_raw,
        prefix=settings.ingestion_artifact_prefix,
    )
    http = HttpxClient(timeout_seconds=http_timeout_seconds)
    return IngestionService(
        session_factory=get_session_factory(),
        http=http,
        store=store,
    )
