import pytest

from opencareerbazaar_ingestion import (
    FilesystemSpoolStore,
    S3SpoolStore,
    SpoolPartNotFound,
)


def test_filesystem_spool_round_trip_and_delete(tmp_path):
    store = FilesystemSpoolStore(tmp_path)
    key = "lever/run1/abc.json"
    store.put_part(key, b'{"a":1}', content_type="application/json")
    assert store.open_part(key) == b'{"a":1}'
    store.delete_part(key)
    with pytest.raises(SpoolPartNotFound):
        store.open_part(key)


def test_filesystem_spool_rejects_traversal(tmp_path):
    store = FilesystemSpoolStore(tmp_path)
    with pytest.raises(ValueError):
        store.put_part("../escape.json", b"x", content_type="application/json")


def test_filesystem_delete_is_idempotent(tmp_path):
    store = FilesystemSpoolStore(tmp_path)
    store.delete_part("never/written.json")  # no error


class _S3NotFoundError(Exception):
    """Minimal boto3-style ClientError for a missing key (NoSuchKey / HTTP 404)."""

    def __init__(self, key: str) -> None:
        self.response = {
            "Error": {"Code": "NoSuchKey", "Message": f"Key {key!r} not found"},
            "ResponseMetadata": {"HTTPStatusCode": 404},
        }
        super().__init__(f"NoSuchKey: {key!r}")


class _S3TransientError(Exception):
    """Simulates a transient S3 error (5xx / network) with no NoSuchKey marker."""

    def __init__(self) -> None:
        self.response = {
            "Error": {"Code": "InternalError", "Message": "internal service error"},
            "ResponseMetadata": {"HTTPStatusCode": 500},
        }
        super().__init__("InternalError")


class _S3NoSuchBucketError(Exception):
    """Simulates a bucket-level 404 (misconfigured bucket name / missing bucket)."""

    def __init__(self) -> None:
        self.response = {
            "Error": {"Code": "NoSuchBucket", "Message": "The specified bucket does not exist"},
            "ResponseMetadata": {"HTTPStatusCode": 404},
        }
        super().__init__("NoSuchBucket")


class _FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _S3NotFoundError(Key)
        return {"Body": _Body(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


class _FakeS3Transient(_FakeS3):
    """Always raises a transient 500 error on get_object."""

    def get_object(self, *, Bucket, Key):
        raise _S3TransientError()


class _FakeS3NoSuchBucket(_FakeS3):
    """Always raises a bucket-level 404 — must not be confused with a missing key."""

    def get_object(self, *, Bucket, Key):
        raise _S3NoSuchBucketError()


class _Body:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


def test_s3_spool_round_trip_and_delete():
    client = _FakeS3()
    store = S3SpoolStore(client, bucket="b", prefix="spool")
    store.put_part("lever/run1/abc.json", b"hi", content_type="application/json")
    assert ("b", "spool/lever/run1/abc.json") in client.objects
    assert store.open_part("lever/run1/abc.json") == b"hi"
    store.delete_part("lever/run1/abc.json")
    with pytest.raises(SpoolPartNotFound):
        store.open_part("lever/run1/abc.json")


def test_s3_spool_transient_error_propagates():
    """A transient S3 error (5xx) must propagate so the worker retries the job."""
    store = S3SpoolStore(_FakeS3Transient(), bucket="b", prefix="spool")
    with pytest.raises(_S3TransientError):
        store.open_part("lever/run1/abc.json")


def test_s3_spool_no_such_bucket_propagates():
    """A bucket-level 404 (NoSuchBucket) must propagate, not become SpoolPartNotFound."""
    store = S3SpoolStore(_FakeS3NoSuchBucket(), bucket="b", prefix="spool")
    with pytest.raises(_S3NoSuchBucketError):
        store.open_part("lever/run1/abc.json")
