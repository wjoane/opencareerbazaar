"""Factories that wire concrete dependencies for M7 ingestion services.

Production callers obtain:

* ``build_discovery_service`` — :class:`DiscoveryRunService` with S3 spool + httpx
* ``build_scrape_worker`` — :class:`ScrapeWorkerService` with S3 artifact store + spool
* ``build_dispatch_service`` — :class:`ScrapeDispatchService` wired to Celery send
* ``build_scheduler_service`` — :class:`PortalSchedulerService` with DB only
* ``build_spool_store`` — shared S3 or filesystem spool (environment-driven)

Tests inject ``FilesystemArtifactStore`` / ``FilesystemSpoolStore`` + ``FakeHttpClient``
directly into the service constructors, bypassing these factories.
"""

from __future__ import annotations

import os
import socket
import uuid
from typing import Callable

from botocore.exceptions import ClientError
from jobfitengine_ingestion import (
    FilesystemSpoolStore,
    HttpxClient,
    S3ArtifactStore,
    S3SpoolStore,
    boto3_client_from_env,
)
from jobfitengine_shared.logging import get_logger

from app.core.config import settings
from app.db import get_session_factory
from app.services.ingestion.discovery_run import DiscoveryRunService
from app.services.ingestion.dispatch import ScrapeDispatchService
from app.services.ingestion.scheduler import PortalSchedulerService
from app.services.ingestion.scrape_worker import ScrapeWorkerService

log = get_logger("ingestion", "general")

_BUCKET_EXISTS_CODES = {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}


def _ensure_bucket(s3_client: object, bucket: str) -> None:
    """Create *bucket* if it does not already exist.

    MinIO raises ``BucketAlreadyOwnedByYou`` on a repeat create; AWS S3 is
    idempotent for the owner in us-east-1 and raises the same error elsewhere.
    Startup never fails on S3 errors, but anything other than "already
    exists" is logged so a misconfigured endpoint or bad credentials surface
    here instead of as an opaque missing-bucket error mid-scrape.
    """
    try:
        s3_client.create_bucket(Bucket=bucket)  # type: ignore[attr-defined]
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "")
        if code not in _BUCKET_EXISTS_CODES:
            log.warn("bucket create failed", bucket=bucket, error_code=code, exc=err)
    except Exception as err:  # noqa: BLE001
        log.warn("bucket create failed", bucket=bucket, exc=err)


def _install_lifecycle_rule(s3_client: object, bucket: str, prefix: str, ttl_seconds: int) -> None:
    """Install an S3/MinIO lifecycle expiration rule on *prefix* as a TTL backstop.

    Failures never prevent the worker from starting (a missing permission or
    older MinIO version is tolerable) but are logged, because a silently
    absent TTL rule means the spool grows unbounded. The TTL is rounded up
    to whole days.
    """
    days = max(1, (ttl_seconds + 86_399) // 86_400)
    try:
        s3_client.put_bucket_lifecycle_configuration(  # type: ignore[attr-defined]
            Bucket=bucket,
            LifecycleConfiguration={
                "Rules": [{
                    "ID": "spool-ttl",
                    "Status": "Enabled",
                    "Filter": {"Prefix": f"{prefix}/" if prefix else ""},
                    "Expiration": {"Days": days},
                }],
            },
        )
    except Exception as err:  # noqa: BLE001
        log.warn("spool lifecycle rule install failed", bucket=bucket, prefix=prefix, exc=err)


def build_spool_store() -> S3SpoolStore | FilesystemSpoolStore:
    """Return an S3SpoolStore for production or FilesystemSpoolStore for dev/demo."""
    if settings.s3_endpoint_url or settings.app_env != "development":
        client = boto3_client_from_env(
            endpoint_url=settings.s3_endpoint_url, region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key, use_ssl=settings.s3_use_ssl,
        )
        _ensure_bucket(client, settings.scrape_spool_bucket)
        _install_lifecycle_rule(
            client, settings.scrape_spool_bucket,
            settings.scrape_spool_prefix, settings.scrape_spool_ttl_seconds,
        )
        return S3SpoolStore(client, bucket=settings.scrape_spool_bucket,
                            prefix=settings.scrape_spool_prefix)
    return FilesystemSpoolStore(settings.scrape_spool_root)


def build_discovery_service(*, http_timeout_seconds: float = 30.0) -> DiscoveryRunService:
    return DiscoveryRunService(
        session_factory=get_session_factory(),
        http=HttpxClient(timeout_seconds=http_timeout_seconds),
        spool=build_spool_store(),
        max_attempts=settings.scrape_job_max_attempts,
    )


def build_raw_artifact_store() -> S3ArtifactStore:
    """Construct the S3ArtifactStore for raw ingestion artifacts.

    Both the scrape worker and the normalization worker must use the same
    bucket and prefix, or the normalizer will 404 on keys the scrape worker
    wrote. Use this factory wherever raw artifacts are read or written.
    """
    s3 = boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url, region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key, use_ssl=settings.s3_use_ssl,
    )
    _ensure_bucket(s3, settings.s3_bucket_raw)
    return S3ArtifactStore(s3, bucket=settings.s3_bucket_raw,
                           prefix=settings.ingestion_artifact_prefix)


def build_scrape_worker(*, http_timeout_seconds: float = 30.0) -> ScrapeWorkerService:
    s3 = boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url, region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key, use_ssl=settings.s3_use_ssl,
    )
    _ensure_bucket(s3, settings.s3_bucket_raw)
    return ScrapeWorkerService(
        session_factory=get_session_factory(), http=HttpxClient(timeout_seconds=http_timeout_seconds),
        store=S3ArtifactStore(s3, bucket=settings.s3_bucket_raw,
                              prefix=settings.ingestion_artifact_prefix),
        spool=build_spool_store(), worker_id=f"{socket.gethostname()}:{os.getpid()}",
        max_attempts=settings.scrape_job_max_attempts,
        backoff_base=settings.scrape_retry_backoff_base_seconds,
        backoff_cap=settings.scrape_retry_backoff_cap_seconds,
        lease_seconds=settings.scrape_lease_seconds,
    )


def build_dispatch_service(send: Callable[[uuid.UUID], None]) -> ScrapeDispatchService:
    return ScrapeDispatchService(
        session_factory=get_session_factory(), send=send,
        lease_seconds=settings.scrape_lease_seconds, batch_size=settings.scrape_dispatch_batch_size,
    )


def build_scheduler_service() -> PortalSchedulerService:
    """Lightweight portal-scheduling service. Only needs DB access, no S3."""
    return PortalSchedulerService(session_factory=get_session_factory())


