# Ingestion Decoupling (M7) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split ingestion into a durable discovery **producer** that enqueues `scrape_jobs` and independent per-listing scraper **consumers** that drain them, with Postgres as the recoverable queue and Celery/Redis only for dispatch.

**Architecture:** Discovery paginates a portal, upserts `source_listing_refs`, and commits `scrape_jobs` (kind `remote` = a portal URL to fetch; kind `spool` = a per-listing payload split out of a single feed and stored in the object store). A beat-driven dispatcher leases eligible jobs under per-portal concurrency/rate gates and routes `scrape_listing.delay(job_id)`. Each consumer loads bytes (fetch a remote URL, or read a spool object), maps fields, writes a raw snapshot, enqueues a `normalizer_job` only on content change, and marks the job completed/failed/retry. Restarts resume from Postgres.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 + Alembic, Celery + Redis, MinIO/S3 (boto3) and a filesystem fallback, pytest with in-memory SQLite, the `jobfitengine_ingestion` package.

**Spec:** `docs/superpowers/specs/2026-05-30-ingestion-decoupling-design.md`

---

## File Structure

**New files**

| Path | Responsibility |
|---|---|
| `apps/api/alembic/versions/0005_ingestion_decoupling.py` | schema migration (down_revision `0004_add_portal_icon`) |
| `packages/ingestion/src/jobfitengine_ingestion/storage/spool.py` | `SpoolStore` protocol + `FilesystemSpoolStore` + `S3SpoolStore` |
| `packages/ingestion/src/jobfitengine_ingestion/scrapers/parts.py` | `select_part` / `map_part` for `feed_split` portals |
| `apps/api/app/services/ingestion/persistence.py` | shared DB helpers (upsert portal/ref, record snapshot, enqueue normalizer) |
| `apps/api/app/services/ingestion/discovery_run.py` | `DiscoveryRunService` (producer) + `find_due_portal_ids` |
| `apps/api/app/services/ingestion/dispatch.py` | `ScrapeDispatchService` + claim/lease repo helpers |
| `apps/api/app/services/ingestion/scrape_worker.py` | `ScrapeWorkerService` (consumer) |
| `apps/api/tests/test_spool_store.py`, `test_scrape_parts.py`, `test_discovery_run_service.py`, `test_scrape_worker_service.py`, `test_scrape_dispatch_service.py` | unit tests |

**Modified files**

| Path | Change |
|---|---|
| `apps/api/app/models/ingestion.py` | new `ScrapeJob` columns + indexes; `IngestionPortal.next_remote_release_at`; `IngestionRun.listings_enqueued` |
| `apps/api/app/core/config.py` | new `scrape_*` / spool settings |
| `packages/ingestion/.../config.py` | `ScrapingConfig.input` field + validator |
| `packages/ingestion/.../storage/s3.py` | extend `S3Client` protocol with `delete_object` |
| `packages/ingestion/.../__init__.py` | export spool + parts symbols |
| `apps/api/app/services/ingestion/{__init__.py,factories.py}` | export + wire new services and the spool store |
| `apps/api/app/workers/ingestion_tasks.py` | discovery task rename; new `scrape_listing`, `dispatch_due_scrape_jobs` |
| `apps/api/app/workers/celery_app.py` | `scraping` queue route + dispatch beat |
| `apps/api/app/scripts/ingest_demo.py` | Redis-free producer→drain rewrite |
| `config/portals.example.yml`, `config/portals-yml-reference.md` | `scraping.input` per portal |
| `.env-example`, `docker-compose.*.yml` | spool/scraper settings + scraping worker + spool bucket |
| `docs/components/ingestion/README.md`, `docs/database-schema.{md,mmd}` | decoupled architecture + schema |

**Removed (Task 12, clean cutover)**

| Path | Reason |
|---|---|
| `IngestionService._run` / `_persist_run_results` / `rescrape_listing` in `service.py` | replaced by producer + consumer |
| `run_portal_full_scan` / `run_portal_incremental_scan` / `rescrape_listing` tasks | replaced by discovery + `scrape_listing` |
| obsolete cases in `test_ingestion_service.py` / `test_ingestion_tasks.py` | replaced by new service/task tests |

---

## Task 1: Schema — models + migration

**Files:**
- Modify: `apps/api/app/models/ingestion.py`
- Create: `apps/api/alembic/versions/0005_ingestion_decoupling.py`
- Test: `apps/api/tests/test_ingestion_models.py`

- [ ] **Step 1: Write failing tests for the new columns and the open-job index**

Append to `apps/api/tests/test_ingestion_models.py`:

```python
def test_scrape_job_new_columns_default(db):
    from app.models import IngestionPortal, ScrapeJob, SourceListingRef

    portal = IngestionPortal(portal_id="p1", name="P1")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    job = ScrapeJob(
        portal_uid=portal.id, source_listing_ref_uid=ref.id,
        driver="json_api", kind="remote", input_ref="https://e/x1",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    assert job.status == "queued"
    assert job.kind == "remote"
    assert job.input_ref == "https://e/x1"
    assert job.max_attempts == 5
    assert job.available_at is not None
    assert job.lease_expires_at is None


def test_open_job_unique_per_listing(db):
    import pytest
    from sqlalchemy.exc import IntegrityError
    from app.models import IngestionPortal, ScrapeJob, SourceListingRef

    portal = IngestionPortal(portal_id="p2", name="P2")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    db.commit()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_open_job_index_allows_requeue_after_completion(db):
    from app.models import IngestionPortal, ScrapeJob, SourceListingRef

    portal = IngestionPortal(portal_id="p3", name="P3")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    first = ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                      driver="json_api", kind="remote", input_ref="u",
                      status="completed")
    db.add(first)
    db.commit()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    db.commit()  # no IntegrityError: only one *open* job exists
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_ingestion_models.py -k "new_columns or open_job" -v`
Expected: FAIL (`TypeError`/`AttributeError`: `kind`/`input_ref` are unexpected kwargs).

- [ ] **Step 3: Add the columns and indexes to the ORM**

In `apps/api/app/models/ingestion.py`, add `text` to the imports:

```python
from sqlalchemy import (
    JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, Uuid, text,
)
```

In `class ScrapeJob`, after the existing `completed_at` column add:

```python
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="remote")
    input_ref: Mapped[str] = mapped_column(String(2048), nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_page_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
```

Replace `ScrapeJob.__table_args__` with:

```python
    __table_args__ = (
        UniqueConstraint(
            "run_uid", "source_listing_ref_uid", name="uq_scrape_jobs_run_listing"
        ),
        Index("ix_scrape_jobs_status", "status"),
        Index("ix_scrape_jobs_dispatch", "status", "available_at"),
        Index(
            "uq_scrape_jobs_open_per_listing",
            "source_listing_ref_uid",
            unique=True,
            sqlite_where=text("status IN ('queued', 'in_progress')"),
            postgresql_where=text("status IN ('queued', 'in_progress')"),
        ),
    )
```

In `class IngestionPortal`, after `last_config_hash` add:

```python
    next_remote_release_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
```

In `class IngestionRun`, after `listings_failed` add:

```python
    listings_enqueued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_ingestion_models.py -v`
Expected: PASS (all, including the three new tests).

- [ ] **Step 5: Write the Alembic migration**

Create `apps/api/alembic/versions/0005_ingestion_decoupling.py`:

```python
"""ingestion decoupling: scrape_jobs queue columns, portal rate gate, run enqueued count

Revision ID: 0005_ingestion_decoupling
Revises: 0004_add_portal_icon
Create Date: 2026-05-30
"""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_ingestion_decoupling"
down_revision: Union[str, None] = "0004_add_portal_icon"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scrape_jobs",
        sa.Column("kind", sa.String(16), nullable=False, server_default="remote"),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("input_ref", sa.String(2048), nullable=False, server_default=""),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("scrape_jobs", sa.Column("locked_by", sa.String(128), nullable=True))
    op.add_column(
        "scrape_jobs", sa.Column("source_page_url", sa.String(2048), nullable=True)
    )
    # The table is dormant (no rows); drop the transient default so future
    # inserts must set input_ref explicitly.
    op.alter_column("scrape_jobs", "input_ref", server_default=None)

    op.create_index(
        "ix_scrape_jobs_dispatch", "scrape_jobs", ["status", "available_at"]
    )
    op.create_index(
        "uq_scrape_jobs_open_per_listing",
        "scrape_jobs",
        ["source_listing_ref_uid"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'in_progress')"),
    )

    op.add_column(
        "ingestion_portals",
        sa.Column("next_remote_release_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "ingestion_runs",
        sa.Column(
            "listings_enqueued", sa.Integer(), nullable=False, server_default="0"
        ),
    )


def downgrade() -> None:
    op.drop_column("ingestion_runs", "listings_enqueued")
    op.drop_column("ingestion_portals", "next_remote_release_at")
    op.drop_index("uq_scrape_jobs_open_per_listing", table_name="scrape_jobs")
    op.drop_index("ix_scrape_jobs_dispatch", table_name="scrape_jobs")
    for col in (
        "source_page_url", "locked_by", "lease_expires_at",
        "max_attempts", "available_at", "input_ref", "kind",
    ):
        op.drop_column("scrape_jobs", col)
```

- [ ] **Step 6: Verify the migration matches the models**

Run: `cd apps/api && alembic upgrade head && alembic check`
Expected: upgrade succeeds; `alembic check` reports no new operations (models == migration). If `alembic check` is unavailable, run `alembic upgrade head` then `alembic downgrade -1` then `alembic upgrade head` and confirm no errors.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/ingestion.py apps/api/alembic/versions/0005_ingestion_decoupling.py apps/api/tests/test_ingestion_models.py
git commit -m "M7: scrape_jobs queue columns + open-job index + rate/enqueue columns"
```

---

## Task 2: Settings + `.env-example`

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `.env-example`
- Test: `apps/api/tests/test_health.py` (small settings assertion) or a new `tests/test_settings.py`

- [ ] **Step 1: Write a failing test for the new settings defaults**

Create `apps/api/tests/test_settings.py`:

```python
from app.core.config import Settings


def test_scrape_settings_defaults():
    s = Settings()
    assert s.scrape_spool_bucket == "jobfitengine-spool"
    assert s.scrape_spool_prefix == "spool"
    assert s.scrape_spool_ttl_seconds == 86_400
    assert s.scrape_dispatch_interval_seconds == 10
    assert s.scrape_dispatch_batch_size == 50
    assert s.scrape_job_max_attempts == 5
    assert s.scrape_lease_seconds == 600
    assert s.scrape_retry_backoff_base_seconds == 60
    assert s.scrape_retry_backoff_cap_seconds == 3600
    assert s.scrape_spool_root == "data/raw/spool"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd apps/api && python -m pytest tests/test_settings.py -v`
Expected: FAIL (`AttributeError: 'Settings' object has no attribute 'scrape_spool_bucket'`).

- [ ] **Step 3: Add settings**

In `apps/api/app/core/config.py`, before `celery_broker_url`, add:

```python
    # Scrape spool (ephemeral per-listing input blobs for feed_split portals).
    scrape_spool_bucket: str = "jobfitengine-spool"
    scrape_spool_prefix: str = "spool"
    scrape_spool_ttl_seconds: int = 86_400
    # Filesystem spool root for demos/tests (mirrors the bucket layout).
    scrape_spool_root: str = "data/raw/spool"

    # Scrape dispatcher + worker.
    scrape_dispatch_interval_seconds: float = 10.0
    scrape_dispatch_batch_size: int = 50
    scrape_job_max_attempts: int = 5
    scrape_lease_seconds: int = 600
    scrape_retry_backoff_base_seconds: int = 60
    scrape_retry_backoff_cap_seconds: int = 3600
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd apps/api && python -m pytest tests/test_settings.py -v`
Expected: PASS.

- [ ] **Step 5: Update `.env-example`**

Append to `.env-example`:

```dotenv
# --- Ingestion scrape spool + dispatcher (M7) ---
SCRAPE_SPOOL_BUCKET=jobfitengine-spool
SCRAPE_SPOOL_PREFIX=spool
SCRAPE_SPOOL_TTL_SECONDS=86400
SCRAPE_SPOOL_ROOT=data/raw/spool
SCRAPE_DISPATCH_INTERVAL_SECONDS=10
SCRAPE_DISPATCH_BATCH_SIZE=50
SCRAPE_JOB_MAX_ATTEMPTS=5
SCRAPE_LEASE_SECONDS=600
SCRAPE_RETRY_BACKOFF_BASE_SECONDS=60
SCRAPE_RETRY_BACKOFF_CAP_SECONDS=3600
```

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/core/config.py apps/api/tests/test_settings.py .env-example
git commit -m "M7: scrape spool + dispatcher settings"
```

---

## Task 3: SpoolStore

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/storage/s3.py` (add `delete_object` to `S3Client`)
- Create: `packages/ingestion/src/jobfitengine_ingestion/storage/spool.py`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/__init__.py` (exports)
- Test: `apps/api/tests/test_spool_store.py`

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_spool_store.py`:

```python
import pytest

from jobfitengine_ingestion.storage.spool import (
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


class _FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise KeyError(Key)
        return {"Body": _Body(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


class _Body:
    def __init__(self, data): self._data = data
    def read(self): return self._data


def test_s3_spool_round_trip_and_delete():
    client = _FakeS3()
    store = S3SpoolStore(client, bucket="b", prefix="spool")
    store.put_part("lever/run1/abc.json", b"hi", content_type="application/json")
    assert ("b", "spool/lever/run1/abc.json") in client.objects
    assert store.open_part("lever/run1/abc.json") == b"hi"
    store.delete_part("lever/run1/abc.json")
    with pytest.raises(SpoolPartNotFound):
        store.open_part("lever/run1/abc.json")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_spool_store.py -v`
Expected: FAIL (`ModuleNotFoundError: jobfitengine_ingestion.storage.spool`).

- [ ] **Step 3: Extend the `S3Client` protocol**

In `packages/ingestion/src/jobfitengine_ingestion/storage/s3.py`, add to `class S3Client`:

```python
    def delete_object(self, *, Bucket: str, Key: str) -> Any: ...
```

- [ ] **Step 4: Implement the spool stores**

Create `packages/ingestion/src/jobfitengine_ingestion/storage/spool.py`:

```python
"""Ephemeral spool stores for per-listing input blobs (feed_split portals).

Distinct from RawArtifactStore: the spool holds *raw* per-listing payloads
that discovery splits out of a single feed, keyed by a transport-only key.
The scraper reads and then deletes them. Filesystem backend for demos/tests,
S3/MinIO backend for the worker stack.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from jobfitengine_ingestion.storage.s3 import S3Client


class SpoolPartNotFound(Exception):
    """Raised when a spool key has no stored object."""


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
        except Exception as exc:  # noqa: BLE001 - backend-specific missing-key error
            raise SpoolPartNotFound(key) from exc
        body = obj["Body"].read()
        return body if isinstance(body, bytes) else body.encode("utf-8")

    def delete_part(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=self._abs(key))
```

- [ ] **Step 5: Export the new symbols**

In `packages/ingestion/src/jobfitengine_ingestion/__init__.py`, add to the imports and `__all__`:

```python
from jobfitengine_ingestion.storage.spool import (
    FilesystemSpoolStore,
    S3SpoolStore,
    SpoolPartNotFound,
    SpoolStore,
)
```

(Add `"FilesystemSpoolStore"`, `"S3SpoolStore"`, `"SpoolPartNotFound"`, `"SpoolStore"` to `__all__`.)

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_spool_store.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/storage/spool.py packages/ingestion/src/jobfitengine_ingestion/storage/s3.py packages/ingestion/src/jobfitengine_ingestion/__init__.py apps/api/tests/test_spool_store.py
git commit -m "M7: SpoolStore (filesystem + S3) for feed_split input blobs"
```

---

## Task 4: `ScrapingConfig.input` field + validation

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/config.py`
- Modify: `config/portals.example.yml`, `config/portals-yml-reference.md`
- Test: `packages/ingestion/tests/test_portal_config.py`

- [ ] **Step 1: Write failing tests**

Append to `packages/ingestion/tests/test_portal_config.py`:

```python
def _scraping(**kw):
    from jobfitengine_ingestion.config import ScrapingConfig
    base = {"driver": "json_api", "fields": {"title": "text"}}
    base.update(kw)
    return ScrapingConfig(**base)


def test_scraping_input_defaults_to_remote():
    cfg = _scraping(detail_url_template="/jobs/{external_id}")
    assert cfg.input == "remote"


def test_feed_split_requires_detail_select():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="feed_split"):
        _scraping(input="feed_split", detail_url_template="/feed")


def test_feed_split_accepts_detail_select():
    from jobfitengine_ingestion.config import DetailSelect
    cfg = _scraping(
        input="feed_split",
        detail_select=DetailSelect(items_path="jobs", id_path="id"),
    )
    assert cfg.input == "feed_split"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/ingestion && python -m pytest tests/test_portal_config.py -k "input or feed_split" -v`
Expected: FAIL (`input` is not a field / no validation error raised).

- [ ] **Step 3: Add the field + validator**

In `packages/ingestion/.../config.py`, add `input` to `ScrapingConfig` (after `driver`):

```python
    input: Literal["remote", "feed_split"] = "remote"
```

Extend the existing `_either_template_or_select` validator (rename for clarity):

```python
    @model_validator(mode="after")
    def _validate_input_mode(self) -> "ScrapingConfig":
        if self.detail_url_template is None and self.detail_select is None:
            raise ValueError(
                "scraping must define detail_url_template or detail_select"
            )
        if self.input == "feed_split" and self.detail_select is None:
            raise ValueError(
                "scraping.input=feed_split requires detail_select "
                "(the per-listing selector within the feed)"
            )
        return self
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/ingestion && python -m pytest tests/test_portal_config.py -v`
Expected: PASS (existing + 3 new).

- [ ] **Step 5: Annotate the example portals**

In `config/portals.example.yml`, add `input:` under each portal's `scraping:`:
- `lever-palantir`, `realworkfromanywhere`, `workew`, `actiris-brussels`: `input: remote`
- `ashby-demo`, `weworkremotely`, `remotive`: `input: feed_split`

Document the field in `config/portals-yml-reference.md` under the scraping section:

```markdown
- `input` (`remote` | `feed_split`, default `remote`): how discovery materializes
  scrape jobs. `remote` enqueues each listing's own detail URL for the scraper to
  fetch. `feed_split` fetches the feed once, splits it into per-listing parts in the
  spool, and enqueues one part-backed job per listing. `feed_split` requires
  `detail_select`.
```

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/config.py packages/ingestion/tests/test_portal_config.py config/portals.example.yml config/portals-yml-reference.md
git commit -m "M7: per-portal scraping.input (remote|feed_split) config"
```

---

## Task 5: `parts.py` — feed_split producer/consumer seam

**Files:**
- Create: `packages/ingestion/src/jobfitengine_ingestion/scrapers/parts.py`
- Modify: `packages/ingestion/.../scrapers/rss_feed.py` (extract `find_feed_item` helper)
- Modify: `packages/ingestion/.../__init__.py` (exports)
- Test: `apps/api/tests/test_scrape_parts.py`

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_scrape_parts.py`:

```python
import json

import pytest

from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_ingestion.contracts import ScrapeListingJob
from jobfitengine_ingestion.scrapers.parts import (
    PartSelectionError,
    map_part,
    select_part,
)


def _json_portal() -> PortalConfig:
    return PortalConfig.model_validate({
        "id": "ashby", "name": "Ashby", "base_url": "https://ashby.test",
        "default_driver": "json_api",
        "discovery": {"full": {"start_urls": ["/jobs"], "items_path": "jobs",
                               "external_id_path": "id", "listing_url_path": "url"}},
        "scraping": {"driver": "json_api", "input": "feed_split",
                     "detail_select": {"items_path": "jobs", "id_path": "id"},
                     "fields": {"title": "title", "company": {"literal": "Ashby"}}},
    })


def _job(eid: str) -> ScrapeListingJob:
    return ScrapeListingJob(
        portal_id="ashby", listing_url="https://ashby.test/j/" + eid,
        canonical_url="https://ashby.test/j/" + eid, external_id=eid,
        driver="json_api", run_id="r1",
    )


def test_json_select_part_isolates_record():
    portal = _json_portal()
    feed = json.dumps({"jobs": [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]}).encode()
    part = select_part(portal, feed, "b")
    assert json.loads(part) == {"id": "b", "title": "B"}


def test_json_select_part_missing_raises():
    portal = _json_portal()
    feed = json.dumps({"jobs": [{"id": "a", "title": "A"}]}).encode()
    with pytest.raises(PartSelectionError):
        select_part(portal, feed, "zzz")


def test_json_map_part_builds_result_with_remote_source():
    portal = _json_portal()
    part = json.dumps({"id": "b", "title": "B"}).encode()
    result = map_part(portal, _job("b"), part)
    assert result.external_id == "b"
    assert result.raw["title"] == "B"
    assert result.raw["company"] == "Ashby"
    assert result.canonical_url == "https://ashby.test/j/b"  # remote URL, not spool key
    assert result.content_hash
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_scrape_parts.py -v`
Expected: FAIL (`ModuleNotFoundError: ...scrapers.parts`).

- [ ] **Step 3: Extract the RSS item finder (DRY with the driver)**

In `packages/ingestion/.../scrapers/rss_feed.py`, add a module-level helper and call it from `scrape`:

```python
def find_feed_item(soup, feed_cfg, external_id):
    """Return the <item> whose id matches external_id, or None."""
    pattern = re.compile(feed_cfg.id_pattern) if feed_cfg.id_pattern else None
    for item in soup.select(feed_cfg.items_selector):
        id_el = item.select_one(feed_cfg.id_selector)
        if id_el is None:
            continue
        raw_value = read_element_value(id_el, feed_cfg.id_value)
        if raw_value is None:
            continue
        if pattern is not None:
            m = pattern.search(raw_value)
            if not m:
                continue
            candidate = m.groupdict().get("id") or (m.group(1) if m.groups() else None)
        else:
            candidate = raw_value.strip() or None
        if candidate == external_id:
            return item
    return None
```

Replace the inline matching loop in `RssFeedScraperDriver.scrape` with
`target = find_feed_item(soup, scraping.feed, job.external_id)`.

- [ ] **Step 4: Implement `parts.py`**

Create `packages/ingestion/src/jobfitengine_ingestion/scrapers/parts.py`:

```python
"""feed_split seam: split a feed into per-listing parts (producer) and map a
single part into a RawScrapeResult (consumer).

Remote portals do not use this module — the consumer reuses the existing
driver.scrape() for them. Only feed_split drivers (json_api with detail_select,
rss_feed) are handled here.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Callable

from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    ScrapeListingJob,
    SourceTrace,
)
from jobfitengine_ingestion.hashing import compute_content_hash
from jobfitengine_ingestion.mapping import apply_field_map, extract


class PartSelectionError(Exception):
    """Raised when a listing cannot be isolated from a feed payload."""


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


def select_part(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    """Isolate one listing's raw payload from the fetched feed bytes."""
    driver = portal.scraping.driver
    if driver == "json_api":
        return _select_json(portal, feed_bytes, external_id)
    if driver == "rss_feed":
        return _select_rss(portal, feed_bytes, external_id)
    raise PartSelectionError(f"feed_split unsupported for driver {driver!r}")


def map_part(
    portal: PortalConfig,
    job: ScrapeListingJob,
    part_bytes: bytes,
    *,
    clock: Callable[[], datetime] = _now_utc,
) -> RawScrapeResult:
    """Map an already-isolated per-listing part into a RawScrapeResult."""
    driver = portal.scraping.driver
    if driver == "json_api":
        raw, paths, partial = apply_field_map(json.loads(part_bytes), portal.scraping.fields)
    elif driver == "rss_feed":
        from bs4 import BeautifulSoup

        from jobfitengine_ingestion.scrapers.html import _apply_html_field_map

        item = BeautifulSoup(part_bytes, "lxml-xml").find(portal.scraping.feed.items_selector)
        if item is None:
            raise PartSelectionError(f"spool part for {job.external_id!r} has no feed item")
        raw, paths, partial = _apply_html_field_map(item, [], portal.scraping.fields)
    else:
        raise PartSelectionError(f"feed_split unsupported for driver {driver!r}")
    return _build_result(job, driver, raw, paths, partial, clock)


def _select_json(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    select = portal.scraping.detail_select
    items = extract(json.loads(feed_bytes), select.items_path)
    if isinstance(items, list):
        for item in items:
            candidate = extract(item, select.id_path)
            if candidate is not None and str(candidate) == external_id:
                return json.dumps(item).encode("utf-8")
    raise PartSelectionError(f"external_id {external_id!r} not found in feed")


def _select_rss(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    from bs4 import BeautifulSoup

    from jobfitengine_ingestion.scrapers.rss_feed import find_feed_item

    soup = BeautifulSoup(feed_bytes, "lxml-xml")
    item = find_feed_item(soup, portal.scraping.feed, external_id)
    if item is None:
        raise PartSelectionError(f"external_id {external_id!r} not found in feed")
    return str(item).encode("utf-8")


def _build_result(job, driver, raw, paths, partial, clock) -> RawScrapeResult:
    return RawScrapeResult(
        portal_id=job.portal_id,
        listing_url=job.listing_url,
        canonical_url=job.canonical_url,
        external_id=job.external_id,
        driver=driver,
        fetched_at=clock(),
        http=HttpEnvelope(status_code=200, final_url=job.canonical_url),
        content_hash=compute_content_hash(raw),
        raw=raw,
        source_trace=SourceTrace(paths=paths, partial=partial),
    )
```

Add `select_part`, `map_part`, `PartSelectionError` to `__init__.py` exports.

- [ ] **Step 5: Run tests (new + RSS regression) to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_scrape_parts.py -v && cd ../../packages/ingestion && python -m pytest tests/test_rss_feed.py -v`
Expected: PASS (parts tests pass; RSS driver tests still pass after the `find_feed_item` extraction).

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/scrapers/parts.py packages/ingestion/src/jobfitengine_ingestion/scrapers/rss_feed.py packages/ingestion/src/jobfitengine_ingestion/__init__.py apps/api/tests/test_scrape_parts.py
git commit -m "M7: feed_split select_part/map_part seam"
```

---

## Task 6: `persistence.py` — shared DB helpers

**Files:**
- Create: `apps/api/app/services/ingestion/persistence.py`
- Test: `apps/api/tests/test_ingestion_persistence.py`

Extract the listing/snapshot/normalizer logic from `IngestionService` into reusable
free functions so the producer and consumer share one implementation.

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_ingestion_persistence.py`:

```python
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import IngestionPortal, NormalizerJob, SourceListingRef
from app.services.ingestion import persistence as P


def _sf():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True,
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def test_upsert_listing_ref_inserts_then_updates():
    sf = _sf()
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        p = IngestionPortal(portal_id="lever", name="Lever")
        s.add(p); s.flush()
        ref = P.upsert_listing_ref(s, portal_uid=p.id, external_id="x1",
                                   canonical_url="https://e/x1", listing_url="https://e/x1", now=now)
        s.commit()
        assert ref.status == "active"
        again = P.upsert_listing_ref(s, portal_uid=p.id, external_id="x1",
                                     canonical_url="https://e/x1", listing_url="https://e/x1", now=now)
        assert again.id == ref.id


def test_link_latest_enqueues_normalizer_only_on_change():
    sf = _sf()
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        p = IngestionPortal(portal_id="lever", name="Lever")
        s.add(p); s.flush()
        ref = P.upsert_listing_ref(s, portal_uid=p.id, external_id="x1",
                                   canonical_url="https://e/x1", listing_url="https://e/x1", now=now)
        s.flush()
        P.link_latest_and_normalizer(s, ref, portal_uid=p.id, snapshot_uid=ref.id,
                                     content_hash="h1", now=now)
        s.commit()
        assert s.scalar(select(NormalizerJob).where(NormalizerJob.source_listing_ref_uid == ref.id))
        before = len(s.scalars(select(NormalizerJob)).all())
        # same hash → no new normalizer job
        P.link_latest_and_normalizer(s, ref, portal_uid=p.id, snapshot_uid=ref.id,
                                     content_hash="h1", now=now)
        s.commit()
        assert len(s.scalars(select(NormalizerJob)).all()) == before
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_ingestion_persistence.py -v`
Expected: FAIL (`ModuleNotFoundError: ...ingestion.persistence`).

- [ ] **Step 3: Implement `persistence.py`**

Create `apps/api/app/services/ingestion/persistence.py` (logic lifted from `service.py`):

```python
"""Shared Postgres persistence helpers for ingestion producer + consumer.

Free functions over a SQLAlchemy Session so DiscoveryRunService and
ScrapeWorkerService share one implementation of listing/snapshot/normalizer
writes. No HTTP, no scraping.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from jobfitengine_ingestion import PortalConfig, RawScrapeResult
from app.models import (
    IngestionPortal,
    NormalizerJob,
    RawListingSnapshot,
    SourceListingRef,
)


def upsert_portal(session: Session, portal: PortalConfig, *, now: datetime) -> IngestionPortal:
    row = session.execute(
        select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
    ).scalar_one_or_none()
    if row is None:
        row = IngestionPortal(
            portal_id=portal.id, name=portal.name, enabled=portal.enabled,
            icon_filename=portal.icon, created_at=now, updated_at=now,
        )
        session.add(row)
        session.flush()
        return row
    if row.name != portal.name or row.enabled != portal.enabled or row.icon_filename != portal.icon:
        row.name, row.enabled, row.icon_filename, row.updated_at = (
            portal.name, portal.enabled, portal.icon, now,
        )
    return row


def upsert_listing_ref(
    session: Session, *, portal_uid: uuid.UUID, external_id: str,
    canonical_url: str, listing_url: str, now: datetime,
) -> SourceListingRef:
    row = session.execute(
        select(SourceListingRef).where(
            SourceListingRef.portal_uid == portal_uid,
            SourceListingRef.external_id == external_id,
        )
    ).scalar_one_or_none()
    if row is None:
        row = SourceListingRef(
            portal_uid=portal_uid, external_id=external_id, canonical_url=canonical_url,
            listing_url=listing_url, status="active", first_seen_at=now, last_seen_at=now,
        )
        session.add(row)
        session.flush()
        return row
    row.last_seen_at = now
    if row.status == "possibly_inactive":
        row.status = "active"
    if row.canonical_url != canonical_url:
        row.canonical_url = canonical_url
    if row.listing_url != listing_url:
        row.listing_url = listing_url
    return row


def record_snapshot(
    session: Session, *, portal_uid: uuid.UUID, listing: SourceListingRef,
    run_id: uuid.UUID | None, scrape_job_id: uuid.UUID | None,
    storage_key: str, scrape: RawScrapeResult, now: datetime,
) -> RawListingSnapshot:
    snap = RawListingSnapshot(
        portal_uid=portal_uid, source_listing_ref_uid=listing.id, run_uid=run_id,
        scrape_job_uid=scrape_job_id, driver=scrape.driver, storage_key=storage_key,
        content_hash=scrape.content_hash, http_status=scrape.http.status_code,
        partial=scrape.source_trace.partial, fetched_at=scrape.fetched_at,
        created_at=now, source_trace=scrape.source_trace.model_dump(),
    )
    session.add(snap)
    session.flush()
    listing.last_scraped_at = scrape.fetched_at
    listing.last_checked_at = scrape.fetched_at
    return snap


def link_latest_and_normalizer(
    session: Session, listing: SourceListingRef, *, portal_uid: uuid.UUID,
    snapshot_uid: uuid.UUID, content_hash: str, now: datetime,
) -> bool:
    """Update the listing's latest pointer + enqueue a normalizer job on change.

    Returns True when a normalizer job was enqueued.
    """
    if listing.latest_content_hash == content_hash:
        return False
    listing.latest_content_hash = content_hash
    listing.latest_snapshot_uid = snapshot_uid
    session.add(
        NormalizerJob(
            portal_uid=portal_uid, source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snapshot_uid, status="queued", created_at=now,
        )
    )
    return True
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_ingestion_persistence.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/persistence.py apps/api/tests/test_ingestion_persistence.py
git commit -m "M7: shared ingestion persistence helpers"
```

---

## Task 7: `DiscoveryRunService` (producer)

**Files:**
- Create: `apps/api/app/services/ingestion/discovery_run.py`
- Test: `apps/api/tests/test_discovery_run_service.py`

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_discovery_run_service.py`:

```python
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from jobfitengine_ingestion import FakeHttpClient, FilesystemSpoolStore, load_portal_config
from app.db.base import Base
from app.models import IngestionRun, ScrapeJob, SourceListingRef
from app.services.ingestion.discovery_run import DiscoveryRunService

_REMOTE_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/v0/postings/lever?mode=json"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields: { title: "text" }
"""

_FEED_YAML = """
version: 1
portals:
  - id: ashby-test
    name: Ashby Test
    base_url: https://ashby.test
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/jobs"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def _sf():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True,
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _portal(tmp_path, yaml_text):
    p = tmp_path / "p.yml"
    p.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def _service(sf, spool, http, when):
    return DiscoveryRunService(
        session_factory=sf, http=http, spool=spool,
        clock=lambda: when, policy_factory=lambda portal, h: h,
    )


def test_remote_discovery_enqueues_one_job_per_listing(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"},
                        {"id": "b", "hostedUrl": "https://jobs.lever.co/b"}])
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert {j.kind for j in jobs} == {"remote"}
        assert all(j.input_ref.startswith("https://api.lever.co/v0/postings/lever/") for j in jobs)
        assert all(j.status == "queued" for j in jobs)
        assert s.scalar(select(IngestionRun)).listings_enqueued == 2


def test_feed_split_discovery_spools_parts(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _FEED_YAML)
    http = FakeHttpClient()
    http.register_json("https://ashby.test/jobs",
                       {"jobs": [{"id": "a", "url": "https://ashby.test/a", "title": "A"},
                                 {"id": "b", "url": "https://ashby.test/b", "title": "B"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert {j.kind for j in jobs} == {"spool"}
        for j in jobs:
            part = spool.open_part(j.input_ref)   # spooled, readable
            assert b'"id"' in part


def test_rerun_does_not_duplicate_open_jobs(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}])
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)
    svc.run_for_portal(portal, mode="full")
    second = svc.run_for_portal(portal, mode="full")
    assert second.enqueued == 0  # existing open job blocks a duplicate
    with sf() as s:
        assert len(s.scalars(select(ScrapeJob)).all()) == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_discovery_run_service.py -v`
Expected: FAIL (`ModuleNotFoundError: ...discovery_run`).

- [ ] **Step 3: Implement `DiscoveryRunService`**

Create `apps/api/app/services/ingestion/discovery_run.py`:

```python
"""DiscoveryRunService: the ingestion producer.

Paginates a portal, upserts source_listing_refs, and commits queued
scrape_jobs. For feed_split portals it splits the fetched feed into per-listing
spool parts and enqueues spool-backed jobs. It performs no detail scraping.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urljoin

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion import (
    DiscoveredListing,
    HttpClient,
    PortalConfig,
    SpoolStore,
)
from jobfitengine_ingestion.crawler_policy import PolicyHttpClient
from jobfitengine_ingestion.discovery.service import DiscoveryService
from jobfitengine_ingestion.scrapers.parts import select_part

from app.models import IngestionRun, ScrapeJob, SourceListingRef
from app.services.ingestion import persistence as P

logger = logging.getLogger(__name__)

PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


@dataclass
class DiscoverySummary:
    run_id: uuid.UUID
    portal_id: str
    mode: str
    discovered: int
    enqueued: int


class DiscoveryRunService:
    def __init__(
        self, *, session_factory: sessionmaker[Session], http: HttpClient,
        spool: SpoolStore, clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None,
    ) -> None:
        self._sf = session_factory
        self._http = http
        self._spool = spool
        self._clock = clock
        self._policy_factory = policy_factory or (lambda portal, h: PolicyHttpClient(h, portal))

    def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
        now = self._clock()
        with self._sf() as session:
            portal_row = P.upsert_portal(session, portal, now=now)
            run = IngestionRun(portal_uid=portal_row.id, mode=mode, status="running",
                               started_at=now)
            session.add(run)
            session.commit()
            run_id, portal_uid = run.id, portal_row.id

        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        try:
            if mode == "full":
                disco = discovery.run_full(portal)
            else:
                seen = self._seen_external_ids(portal_uid)
                disco = discovery.run_incremental(portal, seen_external_ids=seen)
        except Exception as exc:  # noqa: BLE001 - boundary: record + reraise
            self._fail_run(run_id, str(exc))
            raise

        feed_cache = {url: discovery.fetch_cache[url] for url in discovery.fetch_cache}
        enqueued = self._enqueue(portal, portal_uid, run_id, disco.listings, feed_cache)

        with self._sf() as session:
            run = session.get(IngestionRun, run_id)
            run.status = "completed"
            run.completed_at = self._clock()
            run.listings_discovered = len(disco.listings)
            run.listings_enqueued = enqueued
            session.commit()
        return DiscoverySummary(run_id=run_id, portal_id=portal.id, mode=mode,
                                discovered=len(disco.listings), enqueued=enqueued)

    def _enqueue(self, portal, portal_uid, run_id, listings, feed_cache) -> int:
        now = self._clock()
        enqueued = 0
        with self._sf() as session:
            open_refs = self._listings_with_open_jobs(session, portal_uid)
            for listing in listings:
                ref = P.upsert_listing_ref(
                    session, portal_uid=portal_uid, external_id=listing.external_id,
                    canonical_url=listing.canonical_url, listing_url=listing.listing_url, now=now,
                )
                session.flush()
                if ref.id in open_refs:
                    continue
                kind, input_ref, source_page_url = self._job_input(portal, listing, run_id, feed_cache)
                session.add(ScrapeJob(
                    portal_uid=portal_uid, source_listing_ref_uid=ref.id, run_uid=run_id,
                    driver=portal.scraping.driver, status="queued", kind=kind,
                    input_ref=input_ref, source_page_url=source_page_url,
                    scheduled_at=now, available_at=now,
                ))
                open_refs.add(ref.id)
                enqueued += 1
            session.commit()
        return enqueued

    def _job_input(self, portal, listing: DiscoveredListing, run_id, feed_cache):
        if portal.scraping.input == "feed_split":
            feed_bytes = self._feed_bytes_for(listing, feed_cache)
            part = select_part(portal, feed_bytes, listing.external_id)
            key = f"{portal.id}/{run_id}/{_safe(listing.external_id)}.part"
            self._spool.put_part(key, part, content_type="application/octet-stream")
            return "spool", key, listing.source_page_url
        return "remote", self._remote_url(portal, listing), None

    @staticmethod
    def _feed_bytes_for(listing, feed_cache) -> bytes:
        resp = feed_cache.get(listing.source_page_url) or next(iter(feed_cache.values()), None)
        if resp is None:
            raise RuntimeError(f"no cached feed for {listing.external_id!r}")
        return resp.text.encode("utf-8")

    @staticmethod
    def _remote_url(portal, listing) -> str:
        tmpl = portal.scraping.detail_url_template
        if tmpl is None:
            return listing.listing_url
        url = tmpl.format(external_id=listing.external_id)
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urljoin(portal.base_url + "/", url.lstrip("/"))

    def _seen_external_ids(self, portal_uid) -> set[str]:
        with self._sf() as session:
            return set(session.scalars(
                select(SourceListingRef.external_id).where(SourceListingRef.portal_uid == portal_uid)
            ))

    @staticmethod
    def _listings_with_open_jobs(session, portal_uid) -> set[uuid.UUID]:
        return set(session.scalars(
            select(ScrapeJob.source_listing_ref_uid).where(
                ScrapeJob.portal_uid == portal_uid,
                ScrapeJob.status.in_(("queued", "in_progress")),
            )
        ))

    def _fail_run(self, run_id, error: str) -> None:
        with self._sf() as session:
            run = session.get(IngestionRun, run_id)
            if run is not None:
                run.status = "failed"
                run.error = error[:2000]
                run.completed_at = self._clock()
                session.commit()


def _safe(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value) or "unknown"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_discovery_run_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py apps/api/tests/test_discovery_run_service.py
git commit -m "M7: DiscoveryRunService producer (enqueue remote + spool jobs)"
```

---

## Task 8: `ScrapeWorkerService` (consumer)

**Files:**
- Create: `apps/api/app/services/ingestion/scrape_worker.py`
- Test: `apps/api/tests/test_scrape_worker_service.py`

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_scrape_worker_service.py`:

```python
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from jobfitengine_ingestion import (
    FakeHttpClient, FilesystemArtifactStore, FilesystemSpoolStore, load_portal_config,
)
from app.db.base import Base
from app.models import (
    IngestionPortal, NormalizerJob, RawListingSnapshot, ScrapeJob, SourceListingRef,
)
from app.services.ingestion.scrape_worker import ScrapeWorkerService

_REMOTE_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full: { start_urls: ["/board"], items_path: "$", external_id_path: "id", listing_url_path: "hostedUrl" }
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields: { title: "text" }
"""


def _sf():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True,
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _portal(tmp_path):
    p = tmp_path / "p.yml"; p.write_text(_REMOTE_YAML, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def _seed_remote_job(sf, when, status="in_progress"):
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal); s.flush()
        ref = SourceListingRef(portal_uid=portal.id, external_id="a",
                               canonical_url="https://jobs.lever.co/a",
                               listing_url="https://jobs.lever.co/a")
        s.add(ref); s.flush()
        job = ScrapeJob(
            portal_uid=portal.id, source_listing_ref_uid=ref.id, driver="json_api",
            status=status, kind="remote",
            input_ref="https://api.lever.co/v0/postings/lever/a?mode=json",
            lease_expires_at=when.replace(year=2030),
        )
        s.add(job); s.commit()
        return job.id, ref.id


def _worker(sf, store, spool, http, when):
    return ScrapeWorkerService(
        session_factory=sf, http=http, store=store, spool=spool,
        clock=lambda: when, policy_factory=lambda portal, h: h, worker_id="w1",
        max_attempts=5, backoff_base=60, backoff_cap=3600, lease_seconds=600,
    )


def test_remote_job_completes_and_enqueues_normalizer(tmp_path):
    sf = _sf(); when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever/a?mode=json",
                       {"id": "a", "text": "Engineer"})
    store = FilesystemArtifactStore(tmp_path / "raw"); spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"
        assert s.scalar(select(RawListingSnapshot))
        assert s.scalar(select(NormalizerJob))


def test_spool_job_reads_part_and_deletes_it(tmp_path):
    sf = _sf(); when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test"); s.add(portal); s.flush()
        ref = SourceListingRef(portal_uid=portal.id, external_id="a",
                               canonical_url="https://jobs.lever.co/a", listing_url="https://jobs.lever.co/a")
        s.add(ref); s.flush()
        spool = FilesystemSpoolStore(tmp_path / "spool")
        # NB: this portal is remote; for the spool path use a feed_split portal in real code.
        # Here we exercise the spool branch with a json part.
        spool.put_part("lever-test/r/a.part", json.dumps({"id": "a", "text": "Eng"}).encode(),
                       content_type="application/octet-stream")
        job = ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id, driver="json_api",
                        status="in_progress", kind="spool", input_ref="lever-test/r/a.part",
                        lease_expires_at=when.replace(year=2030))
        s.add(job); s.commit(); job_id = job.id
    # feed_split portal config so map_part runs
    feed_yaml = _REMOTE_YAML.replace("input: remote", "input: feed_split").replace(
        'detail_url_template: "/v0/postings/lever/{external_id}?mode=json"',
        'detail_select: { items_path: "jobs", id_path: "id" }')
    p = tmp_path / "f.yml"; p.write_text(feed_yaml, encoding="utf-8")
    portal = load_portal_config(p, env={}).portals[0]
    store = FilesystemArtifactStore(tmp_path / "raw")
    _worker(sf, store, FilesystemSpoolStore(tmp_path / "spool"), FakeHttpClient(), when).run_one(job_id, portal)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"
    with pytest.raises(Exception):
        FilesystemSpoolStore(tmp_path / "spool").open_part("lever-test/r/a.part")  # deleted


def test_transient_failure_requeues_with_backoff(tmp_path):
    sf = _sf(); when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    http = FakeHttpClient()  # no registration → fetch raises → transient
    store = FilesystemArtifactStore(tmp_path / "raw"); spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "queued"
        assert job.attempts == 1
        assert job.available_at > when


def test_dead_letter_at_max_attempts(tmp_path):
    sf = _sf(); when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    with sf() as s:
        s.get(ScrapeJob, job_id).attempts = 4  # one below max=5
        s.commit()
    http = FakeHttpClient()
    store = FilesystemArtifactStore(tmp_path / "raw"); spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "failed"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_scrape_worker_service.py -v`
Expected: FAIL (`ModuleNotFoundError: ...scrape_worker`).

- [ ] **Step 3: Implement `ScrapeWorkerService`**

Create `apps/api/app/services/ingestion/scrape_worker.py`:

```python
"""ScrapeWorkerService: the ingestion consumer.

Processes one leased scrape_jobs row: load bytes (fetch a remote URL or read a
spool part), map fields, write a raw snapshot, enqueue a normalizer job only on
content change, then mark the job completed / failed / requeued-with-backoff.
"""
from __future__ import annotations

import logging
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion import (
    DriverRegistry, HttpClient, PortalConfig, RawArtifactStore, RawScrapeResult,
    ScrapeListingJob, SpoolStore, default_registry,
)
from jobfitengine_ingestion.crawler_policy import PolicyHttpClient
from jobfitengine_ingestion.scrapers.parts import map_part

from app.models import ScrapeJob, SourceListingRef
from app.services.ingestion import persistence as P

logger = logging.getLogger(__name__)

PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]
_RETRYABLE_MARKERS = ("timeout", "timed out", "connection", "temporarily", "429",
                      "500", "502", "503", "504")
_GONE_MARKERS = ("404", "410")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class ScrapeWorkerService:
    def __init__(
        self, *, session_factory: sessionmaker[Session], http: HttpClient,
        store: RawArtifactStore, spool: SpoolStore,
        registry: DriverRegistry | None = None, clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None, worker_id: str = "worker",
        max_attempts: int = 5, backoff_base: int = 60, backoff_cap: int = 3600,
        lease_seconds: int = 600,
    ) -> None:
        self._sf = session_factory
        self._http = http
        self._store = store
        self._spool = spool
        self._registry = registry or default_registry()
        self._clock = clock
        self._policy_factory = policy_factory or (lambda portal, h: PolicyHttpClient(h, portal))
        self._worker_id = worker_id
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._lease_seconds = lease_seconds

    def run_one(self, scrape_job_id: uuid.UUID, portal: PortalConfig) -> None:
        now = self._clock()
        with self._sf() as session:
            job = session.get(ScrapeJob, scrape_job_id)
            if job is None or job.status not in ("queued", "in_progress"):
                return
            if job.status == "in_progress" and job.lease_expires_at is not None \
                    and job.lease_expires_at < now and job.locked_by != self._worker_id:
                return  # someone else's expired lease; the dispatcher will reclaim it
            job.status = "in_progress"
            job.locked_by = self._worker_id
            job.lease_expires_at = now + timedelta(seconds=self._lease_seconds)
            job.started_at = job.started_at or now
            job.attempts += 1
            attempts = job.attempts
            kind, input_ref, ref_id = job.kind, job.input_ref, job.source_listing_ref_uid
            listing = session.get(SourceListingRef, ref_id)
            sjob = ScrapeListingJob(
                portal_id=portal.id, listing_url=listing.listing_url,
                canonical_url=listing.canonical_url, external_id=listing.external_id,
                source_page_url=job.source_page_url, driver=portal.scraping.driver,
                run_id=str(job.run_uid) if job.run_uid else "scrape",
            )
            session.commit()

        try:
            scrape = self._produce(kind, input_ref, sjob, portal)
        except Exception as exc:  # noqa: BLE001 - boundary: classify + record
            self._finalize_failure(scrape_job_id, str(exc), attempts)
            return
        self._finalize_success(scrape_job_id, ref_id, kind, input_ref, scrape)

    def _produce(self, kind, input_ref, sjob, portal) -> RawScrapeResult:
        if kind == "spool":
            return map_part(portal, sjob, self._spool.open_part(input_ref), clock=self._clock)
        policy_http = self._policy_factory(portal, self._http)
        driver = self._registry.get(portal.scraping.driver)(policy_http, clock=self._clock)
        try:
            return driver.scrape(sjob, portal)
        finally:
            driver.close()

    def _finalize_success(self, job_id, ref_id, kind, input_ref, scrape) -> None:
        now = self._clock()
        snapshot = self._store.put(scrape)
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            listing = session.get(SourceListingRef, ref_id)
            if listing.latest_content_hash != scrape.content_hash:
                snap_row = P.record_snapshot(
                    session, portal_uid=job.portal_uid, listing=listing, run_id=job.run_uid,
                    scrape_job_id=job.id, storage_key=snapshot.storage_key, scrape=scrape, now=now,
                )
                P.link_latest_and_normalizer(
                    session, listing, portal_uid=job.portal_uid, snapshot_uid=snap_row.id,
                    content_hash=scrape.content_hash, now=now,
                )
            else:
                listing.last_checked_at = scrape.fetched_at
            job.status = "completed"
            job.completed_at = now
            job.lease_expires_at = None
            session.commit()
        if kind == "spool":
            self._spool.delete_part(input_ref)

    def _finalize_failure(self, job_id, error: str, attempts: int) -> None:
        now = self._clock()
        low = error.lower()
        gone = any(m in low for m in _GONE_MARKERS)
        retryable = (not gone) and any(m in low for m in _RETRYABLE_MARKERS)
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            listing = session.get(SourceListingRef, job.source_listing_ref_uid)
            listing.last_checked_at = now
            job.last_error = error[:2000]
            job.lease_expires_at = None
            job.locked_by = None
            if retryable and attempts < job.max_attempts:
                job.status = "queued"
                job.available_at = now + timedelta(seconds=self._backoff(attempts))
            else:
                job.status = "failed"
                if gone and listing.status != "inactive":
                    listing.status = "inactive"
            kind, input_ref, terminal = job.kind, job.input_ref, job.status == "failed"
            session.commit()
        if terminal and kind == "spool":
            self._spool.delete_part(input_ref)

    def _backoff(self, attempts: int) -> float:
        raw = min(self._backoff_base * (2 ** (attempts - 1)), self._backoff_cap)
        return random.uniform(0, raw)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_scrape_worker_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/scrape_worker.py apps/api/tests/test_scrape_worker_service.py
git commit -m "M7: ScrapeWorkerService consumer (load/map/snapshot/finalize)"
```

---

## Task 9: `ScrapeDispatchService` + claim/lease

**Files:**
- Create: `apps/api/app/services/ingestion/dispatch.py`
- Test: `apps/api/tests/test_scrape_dispatch_service.py`

- [ ] **Step 1: Write failing tests**

Create `apps/api/tests/test_scrape_dispatch_service.py`:

```python
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import IngestionPortal, ScrapeJob, SourceListingRef
from app.services.ingestion.dispatch import ScrapeDispatchService, eligible_remote_query


def _sf():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True,
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _seed(sf, n, kind="remote", concurrency=1, rpm=60):
    with sf() as s:
        portal = IngestionPortal(portal_id="lever", name="Lever")
        s.add(portal); s.flush()
        ids = []
        for i in range(n):
            ref = SourceListingRef(portal_uid=portal.id, external_id=f"x{i}",
                                   canonical_url=f"https://e/x{i}", listing_url=f"https://e/x{i}")
            s.add(ref); s.flush()
            job = ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id, driver="json_api",
                            status="queued", kind=kind, input_ref="u")
            s.add(job); s.flush(); ids.append(job.id)
        s.commit()
        return portal.id, ids


def _portal_cfg(concurrency=1, rpm=60):
    class _RL:  # minimal stand-in for PortalConfig.rate_limit
        def __init__(self): self.concurrency = concurrency; self.requests_per_minute = rpm
    class _P:
        id = "lever"; enabled = True
        def __init__(self): self.rate_limit = _RL()
    return _P()


def test_postgres_claim_uses_skip_locked():
    sql = str(eligible_remote_query(portal_uid=None, limit=5).compile(
        dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql.upper()


def test_dispatch_respects_concurrency(tmp_path):
    sf = _sf(); now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal_uid, ids = _seed(sf, 3)
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, clock=lambda: now,
                                lease_seconds=600, batch_size=50,
                                send=lambda jid: dispatched.append(jid))
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    assert len(dispatched) == 1  # concurrency cap = 1
    with sf() as s:
        in_prog = s.scalars(select(ScrapeJob).where(ScrapeJob.status == "in_progress")).all()
        assert len(in_prog) == 1
        assert in_prog[0].lease_expires_at == now + timedelta(seconds=600)


def test_reclaim_expired_lease(tmp_path):
    sf = _sf(); now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal_uid, ids = _seed(sf, 1)
    with sf() as s:
        job = s.get(ScrapeJob, ids[0])
        job.status = "in_progress"; job.lease_expires_at = now - timedelta(seconds=1)
        s.commit()
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, clock=lambda: now, lease_seconds=600,
                                batch_size=50, send=lambda jid: dispatched.append(jid))
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    # reclaimed → queued → re-dispatched
    assert len(dispatched) == 1


def test_spool_jobs_are_ungated(tmp_path):
    sf = _sf(); now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal_uid, ids = _seed(sf, 5, kind="spool")
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, clock=lambda: now, lease_seconds=600,
                                batch_size=50, send=lambda jid: dispatched.append(jid))
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    assert len(dispatched) == 5  # spool ignores per-portal concurrency
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd apps/api && python -m pytest tests/test_scrape_dispatch_service.py -v`
Expected: FAIL (`ModuleNotFoundError: ...dispatch`).

- [ ] **Step 3: Implement `dispatch.py`**

Create `apps/api/app/services/ingestion/dispatch.py`:

```python
"""ScrapeDispatchService: reclaim stale leases, gate per-portal, and route jobs.

Postgres is the queue. The dispatcher selects eligible scrape_jobs with
FOR UPDATE SKIP LOCKED, leases them (status=in_progress + lease), and calls
``send(job_id)`` (scrape_listing.delay). Only kind='remote' jobs are gated by
per-portal concurrency + requests/minute; kind='spool' jobs are ungated.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import IngestionPortal, ScrapeJob


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def eligible_remote_query(*, portal_uid, limit: int):
    """SELECT ... FOR UPDATE SKIP LOCKED for queued remote jobs of a portal."""
    stmt = (
        select(ScrapeJob.id)
        .where(ScrapeJob.kind == "remote", ScrapeJob.status == "queued")
        .order_by(ScrapeJob.scheduled_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if portal_uid is not None:
        stmt = stmt.where(ScrapeJob.portal_uid == portal_uid)
    return stmt


def eligible_spool_query(*, limit: int):
    return (
        select(ScrapeJob.id)
        .where(ScrapeJob.kind == "spool", ScrapeJob.status == "queued")
        .order_by(ScrapeJob.scheduled_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )


class ScrapeDispatchService:
    def __init__(
        self, *, session_factory: sessionmaker[Session], send: Callable[[uuid.UUID], None],
        clock: Callable[[], datetime] = _utcnow, lease_seconds: int = 600, batch_size: int = 50,
    ) -> None:
        self._sf = session_factory
        self._send = send
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._batch_size = batch_size

    def dispatch(self, portals: Iterable) -> int:
        self._reclaim_expired()
        sent = self._dispatch_spool()
        for portal in portals:
            if getattr(portal, "enabled", True):
                sent += self._dispatch_remote(portal)
        return sent

    def _reclaim_expired(self) -> None:
        now = self._clock()
        with self._sf() as session:
            session.execute(
                update(ScrapeJob)
                .where(ScrapeJob.status == "in_progress", ScrapeJob.lease_expires_at < now)
                .values(status="queued", lease_expires_at=None, locked_by=None)
            )
            session.commit()

    def _dispatch_spool(self) -> int:
        now = self._clock()
        with self._sf() as session:
            ids = list(session.scalars(eligible_spool_query(limit=self._batch_size)).where(
                ScrapeJob.available_at <= now))
            self._lease(session, ids, now)
            session.commit()
        for jid in ids:
            self._send(jid)
        return len(ids)

    def _dispatch_remote(self, portal) -> int:
        now = self._clock()
        with self._sf() as session:
            portal_row = session.execute(
                select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
            ).scalar_one_or_none()
            if portal_row is None:
                return 0
            if portal_row.next_remote_release_at is not None and portal_row.next_remote_release_at > now:
                return 0
            in_flight_count = session.scalar(
                select(func.count()).select_from(ScrapeJob).where(
                    ScrapeJob.portal_uid == portal_row.id,
                    ScrapeJob.kind == "remote",
                    ScrapeJob.status == "in_progress",
                )
            )
            slots = max(0, portal.rate_limit.concurrency - in_flight_count)
            if slots == 0:
                return 0
            stmt = eligible_remote_query(portal_uid=portal_row.id, limit=slots).where(
                ScrapeJob.available_at <= now)
            ids = list(session.scalars(stmt))
            self._lease(session, ids, now)
            if ids:
                spacing = 60.0 / max(portal.rate_limit.requests_per_minute, 1)
                portal_row.next_remote_release_at = now + timedelta(seconds=len(ids) * spacing)
            session.commit()
        for jid in ids:
            self._send(jid)
        return len(ids)

    def _lease(self, session: Session, ids, now) -> None:
        if not ids:
            return
        session.execute(
            update(ScrapeJob).where(ScrapeJob.id.in_(ids)).values(
                status="in_progress", locked_by="dispatcher",
                lease_expires_at=now + timedelta(seconds=self._lease_seconds), started_at=now,
            )
        )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd apps/api && python -m pytest tests/test_scrape_dispatch_service.py -v`
Expected: PASS, including `test_postgres_claim_uses_skip_locked` (the LL-004 dialect-compile assertion).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/dispatch.py apps/api/tests/test_scrape_dispatch_service.py
git commit -m "M7: ScrapeDispatchService (reclaim, gate, lease, route)"
```

---

## Task 10: Celery tasks + factories + queue/beat wiring (cutover)

**Files:**
- Modify: `apps/api/app/services/ingestion/factories.py`, `__init__.py`
- Modify: `apps/api/app/workers/ingestion_tasks.py`
- Modify: `apps/api/app/workers/celery_app.py`
- Modify/trim: `apps/api/app/services/ingestion/service.py`, `apps/api/tests/test_ingestion_tasks.py`, `test_ingestion_service.py`
- Test: `apps/api/tests/test_ingestion_tasks.py`

- [ ] **Step 1: Add factories for the new services**

In `factories.py`, add a spool-store builder and three service builders:

```python
from jobfitengine_ingestion import FilesystemSpoolStore, S3SpoolStore
from app.services.ingestion.discovery_run import DiscoveryRunService
from app.services.ingestion.dispatch import ScrapeDispatchService
from app.services.ingestion.scrape_worker import ScrapeWorkerService


def build_spool_store():
    if settings.s3_endpoint_url or settings.app_env != "development":
        client = boto3_client_from_env(
            endpoint_url=settings.s3_endpoint_url, region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key, use_ssl=settings.s3_use_ssl,
        )
        _ensure_bucket(client, settings.scrape_spool_bucket)
        return S3SpoolStore(client, bucket=settings.scrape_spool_bucket,
                            prefix=settings.scrape_spool_prefix)
    return FilesystemSpoolStore(settings.scrape_spool_root)


def build_discovery_service(*, http_timeout_seconds: float = 30.0) -> DiscoveryRunService:
    return DiscoveryRunService(
        session_factory=get_session_factory(),
        http=HttpxClient(timeout_seconds=http_timeout_seconds),
        spool=build_spool_store(),
    )


def build_scrape_worker(*, http_timeout_seconds: float = 30.0) -> ScrapeWorkerService:
    s3 = boto3_client_from_env(
        endpoint_url=settings.s3_endpoint_url, region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key, use_ssl=settings.s3_use_ssl,
    )
    _ensure_bucket(s3, settings.s3_bucket_raw)
    import os, socket
    return ScrapeWorkerService(
        session_factory=get_session_factory(), http=HttpxClient(timeout_seconds=http_timeout_seconds),
        store=S3ArtifactStore(s3, bucket=settings.s3_bucket_raw, prefix=settings.ingestion_artifact_prefix),
        spool=build_spool_store(), worker_id=f"{socket.gethostname()}:{os.getpid()}",
        max_attempts=settings.scrape_job_max_attempts,
        backoff_base=settings.scrape_retry_backoff_base_seconds,
        backoff_cap=settings.scrape_retry_backoff_cap_seconds,
        lease_seconds=settings.scrape_lease_seconds,
    )


def build_dispatch_service(send) -> ScrapeDispatchService:
    return ScrapeDispatchService(
        session_factory=get_session_factory(), send=send,
        lease_seconds=settings.scrape_lease_seconds, batch_size=settings.scrape_dispatch_batch_size,
    )
```

- [ ] **Step 2: Rewrite the Celery task surface**

Replace the body of `apps/api/app/workers/ingestion_tasks.py` discovery/scrape tasks. Keep `dispatch_due_portal_scans` and `_find_portal`; replace `run_portal_full_scan`/`run_portal_incremental_scan`/`rescrape_listing` with:

```python
@celery_app.task(name="app.workers.ingestion_tasks.run_portal_full_discovery",
                 bind=False, autoretry_for=(Exception,), retry_backoff=True,
                 retry_kwargs={"max_retries": 3})
def run_portal_full_discovery(portal_id: str) -> dict[str, Any]:
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="full")
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(name="app.workers.ingestion_tasks.run_portal_incremental_discovery",
                 bind=False, autoretry_for=(Exception,), retry_backoff=True,
                 retry_kwargs={"max_retries": 3})
def run_portal_incremental_discovery(portal_id: str) -> dict[str, Any]:
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="incremental")
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(name="app.workers.ingestion_tasks.scrape_listing", bind=False)
def scrape_listing(scrape_job_id: str) -> dict[str, Any]:
    from app.services.ingestion.scrape_worker import ScrapeWorkerService  # noqa
    worker = build_scrape_worker()
    portal_id = _portal_id_for_job(scrape_job_id)
    if portal_id is None:
        return {"scrape_job_id": scrape_job_id, "skipped": True}
    worker.run_one(uuid.UUID(scrape_job_id), _find_portal(portal_id))
    return {"scrape_job_id": scrape_job_id}


@celery_app.task(name="app.workers.ingestion_tasks.dispatch_due_scrape_jobs", bind=False)
def dispatch_due_scrape_jobs() -> dict[str, Any]:
    if not os.path.exists(settings.portals_config_path):
        return {"dispatched": 0, "reason": "config_missing"}
    doc = load_portal_config(settings.portals_config_path)
    svc = build_dispatch_service(send=lambda jid: scrape_listing.delay(str(jid)))
    count = svc.dispatch(doc.enabled_portals())
    return {"dispatched": count}
```

Update `dispatch_due_portal_scans` to call `run_portal_full_discovery` /
`run_portal_incremental_discovery` instead of the old `*_scan` tasks. Add a
`_portal_id_for_job(scrape_job_id)` helper that loads `ScrapeJob → IngestionPortal.portal_id`,
and import `build_discovery_service`, `build_scrape_worker`, `build_dispatch_service`.

- [ ] **Step 3: Wire queues + beat**

In `celery_app.py`, update `task_routes` (replace the old `*_scan`/`rescrape_listing` entries):

```python
    "app.workers.ingestion_tasks.run_portal_full_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_incremental_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_scrape_jobs": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.scrape_listing": {"queue": "scraping"},
```

Add the dispatch beat:

```python
celery_app.conf.beat_schedule["ingestion-dispatch-due-scrape-jobs"] = {
    "task": "app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
    "schedule": settings.scrape_dispatch_interval_seconds,
}
```

(Import `settings` in `celery_app.py` if not already.)

- [ ] **Step 4: Remove the old monolith + obsolete tests**

Delete `IngestionService._run`, `_persist_run_results`, `_load_seen_*`, `rescrape_listing`, and
the now-unused helpers from `service.py` (keep `find_due_portal_ids` by moving it to
`discovery_run.py` as a method or a module function — wire `dispatch_due_portal_scans` to it).
Delete obsolete cases in `test_ingestion_service.py` (full/incremental persist, rescrape) and
`test_ingestion_tasks.py` (old `*_scan` task tests). Update `test_ingest_demo_script.py`
expectations in Task 12.

- [ ] **Step 5: Write a task-surface smoke test**

Add to `test_ingestion_tasks.py`:

```python
def test_dispatch_due_scrape_jobs_routes(monkeypatch, tmp_path):
    import app.workers.ingestion_tasks as t
    sent = []
    monkeypatch.setattr(t.scrape_listing, "delay", lambda jid: sent.append(jid))
    # point settings at a minimal portals file, then assert dispatch returns a dict
    # (full integration is covered by the demo test in Task 12).
    monkeypatch.setattr(t.settings, "portals_config_path", "/nonexistent.yml")
    assert t.dispatch_due_scrape_jobs()["reason"] == "config_missing"
```

- [ ] **Step 6: Run the ingestion suite**

Run: `cd apps/api && python -m pytest tests/test_ingestion_tasks.py tests/test_discovery_run_service.py tests/test_scrape_worker_service.py tests/test_scrape_dispatch_service.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/ingestion/ apps/api/app/workers/ apps/api/tests/test_ingestion_tasks.py apps/api/tests/test_ingestion_service.py
git commit -m "M7: cut over Celery surface to discovery + scrape_listing + dispatcher"
```

---

## Task 11: docker-compose + spool bucket

**Files:**
- Modify: `docker-compose.dev.yml` (and any prod compose), `.env-example` (already done)

- [ ] **Step 1: Add a scraping worker service**

In the dev compose, copy the existing ingestion worker service definition and add a
scraping-queue worker (same image, command targets the `scraping` queue):

```yaml
  scraper-worker:
    extends:
      service: api
    command: >
      celery -A app.workers.celery_app.celery_app worker
      --queues scraping --concurrency 4 --loglevel INFO
    depends_on: [postgres, redis, minio]
```

- [ ] **Step 2: Ensure the spool bucket exists**

In the MinIO bucket-creation step (the `mc mb` init container or `_ensure_bucket` at worker
start — `build_spool_store` already calls `_ensure_bucket`), add `jobfitengine-spool`. If using
an `mc` init container, add:

```bash
mc mb --ignore-existing local/jobfitengine-spool
mc ilm add --expiry-days 1 local/jobfitengine-spool || true
```

- [ ] **Step 3: Verify compose parses**

Run: `docker compose -f docker-compose.dev.yml config >/dev/null && echo OK`
Expected: `OK`.

- [ ] **Step 4: Commit**

```bash
git add docker-compose.dev.yml
git commit -m "M7: scraping worker service + spool bucket"
```

---

## Task 12: Redis-free demo

**Files:**
- Modify: `apps/api/app/scripts/ingest_demo.py`
- Test: `apps/api/tests/test_ingest_demo_script.py`

- [ ] **Step 1: Update the demo test to assert the producer→drain flow**

Rewrite `test_ingest_demo_script.py` to assert: after the demo runs, `scrape_jobs` are all
`completed`, snapshots exist, `normalizer_jobs` are queued, and the spool dir is empty. Match
the existing test's fixture style (it already drives `ingest_demo` against a temp DB +
filesystem store).

```python
def test_ingest_demo_drains_scrape_jobs(...):
    # arrange: temp sqlite + filesystem store/spool + FakeHttpClient board
    # act: run the demo's main() entrypoint
    # assert:
    from app.models import ScrapeJob, RawListingSnapshot, NormalizerJob
    assert all(j.status == "completed" for j in session.scalars(select(ScrapeJob)))
    assert session.scalar(select(RawListingSnapshot)) is not None
    assert session.scalar(select(NormalizerJob)) is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd apps/api && python -m pytest tests/test_ingest_demo_script.py -v`
Expected: FAIL (demo still calls the removed monolithic service).

- [ ] **Step 3: Rewrite `ingest_demo.py`**

Drive the decoupled flow in-process, no Celery:

```python
def run_demo(portal, *, session_factory, http, store, spool, clock):
    # 1. clear spool root (orphan hygiene for repeatable demos)
    # 2. producer: discovery → scrape_jobs (+ spool parts)
    DiscoveryRunService(session_factory=session_factory, http=http, spool=spool,
                        clock=clock, policy_factory=lambda p, h: h).run_for_portal(portal, mode="full")
    # 3. drain scrape_jobs one-by-one (no .delay)
    worker = ScrapeWorkerService(session_factory=session_factory, http=http, store=store,
                                 spool=spool, clock=clock, policy_factory=lambda p, h: h,
                                 worker_id="demo")
    with session_factory() as s:
        job_ids = [j.id for j in s.scalars(select(ScrapeJob).where(ScrapeJob.status == "queued"))]
    for jid in job_ids:
        _lease_for_demo(session_factory, jid, clock())   # queued → in_progress
        worker.run_one(jid, portal)
```

Where `_lease_for_demo` sets `status="in_progress"`, `lease_expires_at` far future, and
`locked_by="demo"` so `run_one` proceeds. Keep the existing CLI wiring (`make ingest-demo`).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd apps/api && python -m pytest tests/test_ingest_demo_script.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/scripts/ingest_demo.py apps/api/tests/test_ingest_demo_script.py
git commit -m "M7: Redis-free ingest demo drains scrape_jobs in-process"
```

---

## Task 13: Documentation

**Files:**
- Modify: `docs/components/ingestion/README.md`, `docs/database-schema.md`, `docs/database-schema.mmd`

- [ ] **Step 1: Update the ingestion README**

Document: the producer/dispatcher/consumer split; the `scrape_jobs` lifecycle + retry/lease;
`scraping.input: remote|feed_split`; the spool store + cleanup/TTL; the DB-gated rate model;
and the Redis-free demo flow. Mark the standalone `rescrape_listing`/`*_scan` tasks as removed.

- [ ] **Step 2: Update the schema docs**

Add the new `scrape_jobs` columns + indexes, `ingestion_portals.next_remote_release_at`, and
`ingestion_runs.listings_enqueued` to `docs/database-schema.md` and the `.mmd` ER diagram.

- [ ] **Step 3: Full suite + lint**

Run: `cd apps/api && python -m pytest -q && ruff check . && mypy app`
Run: `cd packages/ingestion && python -m pytest -q && ruff check .`
Expected: all green.

- [ ] **Step 4: Commit**

```bash
git add docs/
git commit -m "M7: document decoupled ingestion architecture + schema"
```

---

## Self-Review

**Spec coverage** — every spec section maps to a task:

| Spec § | Task(s) |
|---|---|
| §5 schema (scrape_jobs, portals, runs) | 1 |
| §6 `scraping.input` | 4 |
| §7 spool store | 3 (+ 11 bucket, 2 settings) |
| §8 lifecycle/retry/lease/classification/idempotency | 1 (index), 8 (transitions), 9 (lease/reclaim) |
| §9.1 producer | 7 |
| §9.2 dispatcher | 9 |
| §9.3 consumer | 8 |
| §9.4 feed_split seam | 5 (additive `parts.py`; supersedes "composed scrape" — lower risk) |
| §10 Celery surface/queues | 10 |
| §11 module restructure | 6, 7, 8, 9 |
| §12 demo | 12 |
| §13 testing (LL-004 compile assertion) | 9 step 1; tests throughout |
| §14 docs/config | 2, 4, 11, 13 |

**Placeholder scan:** the only intentional prose-not-code spots are Task 11 (compose YAML,
infra) and Task 12 step 1/3 (sketched test/CLI wiring referencing already-defined services) and
Task 13 (docs). All service/model/migration code is complete.

**Type consistency:** `DiscoverySummary.enqueued`, `ScrapeWorkerService.run_one(job_id, portal)`,
`ScrapeDispatchService.dispatch(portals)`/`send(job_id)`, `SpoolStore.{put_part,open_part,delete_part}`,
`select_part(portal, feed_bytes, external_id)` / `map_part(portal, job, part_bytes)`, and the
`persistence.*` signatures are used consistently across producer, consumer, dispatcher, and demo.

**Known follow-ups (carried from spec §16):** rpm precision under `concurrency > 1`; lease vs
long scrapes (worker extends lease; snapshot/normalizer writes are hash-idempotent).
