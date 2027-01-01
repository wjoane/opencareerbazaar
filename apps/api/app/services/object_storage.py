"""S3/MinIO client construction shared by app services.

Extracted from the ingestion factories so the documents feature does not
duplicate client wiring. ``ensure_bucket`` takes the caller's logger so
bucket-create warnings land in the right component log.
"""

from __future__ import annotations

from botocore.exceptions import ClientError
from opencareerbazaar_ingestion import S3Client, boto3_client_from_env
from opencareerbazaar_shared.logging import Logger

from app.core.config import settings

_BUCKET_EXISTS_CODES = {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}


def build_s3_client() -> S3Client:
    return boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        use_ssl=settings.s3_use_ssl,
    )


def ensure_bucket(s3_client: object, bucket: str, log: Logger) -> None:
    """Create *bucket* if it does not already exist; never raise."""
    try:
        s3_client.create_bucket(Bucket=bucket)  # type: ignore[attr-defined]
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "")
        if code not in _BUCKET_EXISTS_CODES:
            log.warn("bucket create failed", bucket=bucket, error_code=code, exc=err)
    except Exception as err:  # noqa: BLE001
        log.warn("bucket create failed", bucket=bucket, exc=err)
