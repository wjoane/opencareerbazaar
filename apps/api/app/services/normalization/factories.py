"""Factory that wires concrete dependencies for the normalization worker.

The normalization task reads raw artifacts written by the ingestion
service. Both services therefore must speak to the same artifact store
— same bucket, same prefix — or the normalization worker would 404 on
keys the ingestion service successfully wrote.

Tests skip this factory and inject a ``FilesystemArtifactStore``
directly so they can run without S3/MinIO.
"""

from __future__ import annotations

from jobfitengine_ingestion import (
    RawArtifactStore,
    S3ArtifactStore,
    boto3_client_from_env,
)

from app.core.config import settings


def build_raw_artifact_store() -> RawArtifactStore:
    """Construct the production-wired :class:`S3ArtifactStore`.

    Mirrors the artifact-store wiring in
    :func:`app.services.ingestion.factories.build_scrape_worker`
    so the normalization worker reads from the same bucket and prefix
    that the scrape worker writes to.
    """

    s3_client = boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        use_ssl=settings.s3_use_ssl,
    )
    return S3ArtifactStore(
        s3_client,
        bucket=settings.s3_bucket_raw,
        prefix=settings.ingestion_artifact_prefix,
    )
