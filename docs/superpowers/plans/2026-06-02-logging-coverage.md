# Logging Coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add targeted operational logging (info/warn/error) and algorithm-level debug/trace logging to all uninstrumented Python service and domain-package files identified in the design spec.

**Architecture:** Each file gets a module-level `log = get_logger(component, "general")` logger; ingestion code that carries portal context uses an inline `log = get_logger("ingestion", portal.id)` inside the relevant method. No new tests are written — logging is observable behaviour, not functional behaviour. All existing tests must continue to pass.

**Tech Stack:** `jobfitengine_shared.logging.get_logger` facade (loguru under the hood). Levels used: `trace`, `debug`, `info`, `warn`, `error`. Tests run via `make test`.

---

## Files modified

| File | What changes |
|---|---|
| `apps/api/app/services/ingestion/discovery_run.py` | run lifecycle, enqueue decisions |
| `apps/api/app/services/ingestion/scrape_worker.py` | claim/scrape/finalize events |
| `apps/api/app/services/ingestion/dispatch.py` | reclaim, spool, remote dispatch |
| `apps/api/app/services/ingestion/scheduler.py` | portal due/skip decisions |
| `apps/api/app/services/normalization/service.py` | version persist/skip/reset |
| `apps/api/app/services/deduplication/service.py` | cluster assign/skip |
| `apps/api/app/services/deduplication/matchers.py` | tier-by-tier match decisions |
| `apps/api/app/workers/ingestion_tasks.py` | discovery complete, portal-not-found |
| `packages/ingestion/src/.../discovery/service.py` | run start/complete, page events |
| `packages/ingestion/src/.../pipeline.py` | pipeline start/complete |
| `packages/normalization/src/.../pipeline.py` | normalization complete/partial, per-field trace |
| `packages/normalization/src/.../extractors/enum_fuzzy.py` | exact/fuzzy/miss trace |
| `packages/normalization/src/.../transformers/string_cleanup.py` | before/after trace |
| `packages/normalization/src/.../transformers/url_normalize.py` | accepted/rejected trace |
| `packages/normalization/src/.../normalizers/date.py` | parsed/failed trace |
| `packages/normalization/src/.../normalizers/location.py` | parsed locations trace |
| `packages/normalization/src/.../normalizers/salary.py` | resolved salary fields trace |
| `packages/deduplication/src/.../merge/recency_fill.py` | merge start/complete debug |

---

### Task 1: Discovery run service

**Files:**
- Modify: `apps/api/app/services/ingestion/discovery_run.py`
- Test: `apps/api/tests/test_discovery_run_service.py`

- [ ] **Step 1: Add import and per-method loggers with lifecycle events**

In `discovery_run.py`, add the import after the existing imports, then add log calls inside `run_for_portal` and `_enqueue`:

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger
```

In `run_for_portal`, insert log calls at these positions:

```python
def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
    now = self._clock()
    with self._sf() as session:
        portal_row = P.upsert_portal(session, portal, now=now)
        run = IngestionRun(portal_uid=portal_row.id, mode=mode, status="running",
                           started_at=now)
        session.add(run)
        session.commit()
        run_id, portal_uid = run.id, portal_row.id

    log = get_logger("ingestion", portal.id)
    log.info("discovery run started", portal_id=portal.id, mode=mode, run_id=str(run_id))

    http = self._policy_factory(portal, self._http)
    discovery = DiscoveryService(http, clock=self._clock)
    try:
        if mode == "full":
            disco = discovery.run_full(portal)
        else:
            seen = self._seen_external_ids(portal_uid)
            disco = discovery.run_incremental(portal, seen_external_ids=seen)
        log.info("listings discovered", portal_id=portal.id, mode=mode, run_id=str(run_id),
                 discovered=len(disco.listings))
        enqueued = self._enqueue(portal, portal_uid, run_id, disco.listings, discovery.fetch_cache)
        with self._sf() as session:
            run_row = session.get(IngestionRun, run_id)
            assert run_row is not None
            run_row.status = "completed"
            run_row.completed_at = self._clock()
            run_row.listings_discovered = len(disco.listings)
            run_row.listings_enqueued = enqueued
            session.commit()
        log.info("discovery run completed", portal_id=portal.id, mode=mode, run_id=str(run_id),
                 discovered=len(disco.listings), enqueued=enqueued)
    except Exception as exc:  # noqa: BLE001
        log.error("discovery run failed", portal_id=portal.id, mode=mode,
                  run_id=str(run_id), exc=exc)
        self._fail_run(run_id, str(exc))
        raise

    return DiscoverySummary(run_id=run_id, portal_id=portal.id, mode=mode,
                            discovered=len(disco.listings), enqueued=enqueued)
```

In `_enqueue`, add a logger and three log calls. The method signature and outer block are unchanged; only the inner loop body and the final commit-failure handler change:

```python
def _enqueue(
    self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID,
    listings: list[DiscoveredListing], feed_cache: dict[str, HttpResponse],
) -> int:
    now = self._clock()
    enqueued = 0
    written_spool_keys: list[str] = []
    log = get_logger("ingestion", portal.id)
    with self._sf() as session:
        open_refs = self._listings_with_open_jobs(session, portal_uid)
        for listing in listings:
            ref = P.upsert_listing_ref(
                session, portal_uid=portal_uid, external_id=listing.external_id,
                canonical_url=listing.canonical_url, listing_url=listing.listing_url, now=now,
            )
            session.flush()
            if ref.id in open_refs:
                log.debug("job skipped (open job exists)", external_id=listing.external_id)
                continue
            kind, input_ref, source_page_url, spool_bytes = self._job_input_plan(
                portal, listing, run_id, feed_cache)
            if spool_bytes is not None:
                self._spool.put_part(input_ref, spool_bytes, content_type="application/octet-stream")
                written_spool_keys.append(input_ref)
                log.debug("spool part written", key=input_ref)
            try:
                sp = session.begin_nested()
                session.add(ScrapeJob(
                    portal_uid=portal_uid, source_listing_ref_uid=ref.id, run_uid=run_id,
                    driver=portal.scraping.driver, status="queued", kind=kind,
                    input_ref=input_ref, source_page_url=source_page_url,
                    scheduled_at=now, available_at=now, max_attempts=self._max_attempts,
                ))
                session.flush()
                sp.commit()
            except Exception:  # noqa: BLE001
                sp.rollback()
                if spool_bytes is not None:
                    written_spool_keys.remove(input_ref)
                    with contextlib.suppress(Exception):
                        self._spool.delete_part(input_ref)
                log.debug("job skipped (concurrent enqueue)", external_id=listing.external_id)
                continue
            open_refs.add(ref.id)
            enqueued += 1
        try:
            session.commit()
        except Exception:
            log.warn("spool cleanup on commit failure", keys_count=len(written_spool_keys))
            for key in written_spool_keys:
                with contextlib.suppress(Exception):
                    self._spool.delete_part(key)
            raise
    return enqueued
```

- [ ] **Step 2: Run tests**

```bash
make test
```

Expected: all tests pass (no functional changes were made).

- [ ] **Step 3: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py
git commit -m "logging(ingestion): add run lifecycle and enqueue logging to DiscoveryRunService"
```

---

### Task 2: Scrape worker service

**Files:**
- Modify: `apps/api/app/services/ingestion/scrape_worker.py`
- Test: `apps/api/tests/test_scrape_worker_service.py`

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("ingestion", "general")
```

- [ ] **Step 2: Add log calls in `run_one`**

Inside `run_one`, after `if claim.rowcount == 0:` and after the `session.commit()` that follows the claim:

```python
    def run_one(self, scrape_job_id: uuid.UUID, portal: PortalConfig) -> None:
        now = self._clock()
        now_naive = now.replace(tzinfo=None)
        with self._sf() as session:
            claim = session.execute(
                update(ScrapeJob)
                .where(
                    ScrapeJob.id == scrape_job_id,
                    ScrapeJob.status == "in_progress",
                    ScrapeJob.locked_by == "dispatcher",
                    ScrapeJob.lease_expires_at >= now_naive,
                )
                .values(
                    locked_by=self._worker_id,
                    lease_expires_at=now + timedelta(seconds=self._lease_seconds),
                )
                .execution_options(synchronize_session=False)
            )
            if claim.rowcount == 0:  # type: ignore[attr-defined]
                log.debug("claim skipped (already claimed or expired)",
                          scrape_job_id=str(scrape_job_id))
                return
            job = session.get(ScrapeJob, scrape_job_id)
            assert job is not None
            job.started_at = job.started_at or now
            job.attempts += 1
            attempts = job.attempts
            kind, input_ref, ref_id = job.kind, job.input_ref, job.source_listing_ref_uid
            listing = session.get(SourceListingRef, ref_id)
            assert listing is not None
            listing_url = input_ref if kind == "remote" else listing.listing_url
            sjob = ScrapeListingJob(
                portal_id=portal.id, listing_url=listing_url,
                canonical_url=listing.canonical_url, external_id=listing.external_id,
                source_page_url=job.source_page_url, driver=portal.scraping.driver,
                run_id=str(job.run_uid) if job.run_uid else "scrape",
            )
            session.commit()

        log.debug("scrape started", scrape_job_id=str(scrape_job_id), kind=kind,
                  portal_id=portal.id, external_id=listing.external_id, attempt=attempts)
        # ... rest of method unchanged
```

- [ ] **Step 3: Add log calls in `_finalize_success`**

Replace the existing `_finalize_success` body with:

```python
    def _finalize_success(self, job_id: uuid.UUID, ref_id: uuid.UUID, kind: str, input_ref: str, scrape: RawScrapeResult) -> None:
        now = self._clock()
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            assert job is not None
            if job.locked_by != self._worker_id:
                log.debug("finalization skipped (lease reclaimed)", scrape_job_id=str(job_id))
                return
            listing = session.get(SourceListingRef, ref_id)
            assert listing is not None
            if listing.latest_content_hash != scrape.content_hash:
                snapshot = self._store.put(scrape)
                snap_row = P.record_snapshot(
                    session, portal_uid=job.portal_uid, listing=listing, run_id=job.run_uid,
                    scrape_job_id=job.id, storage_key=snapshot.storage_key, scrape=scrape, now=now,
                )
                P.link_latest_and_normalizer(
                    session, listing, portal_uid=job.portal_uid, snapshot_uid=snap_row.id,
                    content_hash=scrape.content_hash, now=now,
                )
                log.info("new snapshot stored", scrape_job_id=str(job_id),
                         external_id=listing.external_id, storage_key=snapshot.storage_key)
            else:
                listing.last_checked_at = scrape.fetched_at
                log.debug("content unchanged, skipping snapshot", scrape_job_id=str(job_id),
                          external_id=listing.external_id)
            job.status = "completed"
            job.completed_at = now
            job.lease_expires_at = None
            session.commit()
        if kind == "spool":
            self._spool.delete_part(input_ref)
```

- [ ] **Step 4: Add log calls in `_finalize_failure`**

Replace the existing `_finalize_failure` body with:

```python
    def _finalize_failure(self, job_id: uuid.UUID, error: str, attempts: int, *, force_permanent: bool = False) -> None:
        now = self._clock()
        gone, permanent = _classify_error(error)
        if force_permanent:
            permanent = True
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            assert job is not None
            if job.locked_by != self._worker_id:
                log.debug("finalization skipped (lease reclaimed)", scrape_job_id=str(job_id))
                return
            listing = session.get(SourceListingRef, job.source_listing_ref_uid)
            assert listing is not None
            listing.last_checked_at = now
            job.last_error = _sanitize_error(error)[:2000]
            job.lease_expires_at = None
            job.locked_by = None
            if not permanent and attempts < job.max_attempts:
                job.status = "queued"
                job.available_at = now + timedelta(seconds=self._backoff(attempts))
                log.warn("job requeued with backoff", scrape_job_id=str(job_id),
                         external_id=listing.external_id, attempt=attempts, error=error[:200])
            else:
                job.status = "failed"
                if gone and listing.status != "inactive":
                    listing.status = "inactive"
                    log.warn("listing marked inactive (gone)", scrape_job_id=str(job_id),
                             external_id=listing.external_id)
                log.error("job permanently failed", scrape_job_id=str(job_id),
                          external_id=listing.external_id, attempt=attempts, error=error[:200])
            kind, input_ref, terminal = job.kind, job.input_ref, job.status == "failed"
            session.commit()
        if terminal and kind == "spool":
            self._spool.delete_part(input_ref)
```

- [ ] **Step 5: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/ingestion/scrape_worker.py
git commit -m "logging(ingestion): add claim, scrape, and finalization logging to ScrapeWorkerService"
```

---

### Task 3: Dispatch service

**Files:**
- Modify: `apps/api/app/services/ingestion/dispatch.py`
- Test: `apps/api/tests/test_scrape_dispatch_service.py`

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("ingestion", "general")
```

- [ ] **Step 2: Add log calls in `_reclaim_expired`**

Capture the rowcount and log the result:

```python
    def _reclaim_expired(self) -> None:
        now = self._clock()
        now_naive = now.replace(tzinfo=None)
        with self._sf() as session:
            result = session.execute(
                update(ScrapeJob)
                .where(ScrapeJob.status == "in_progress", ScrapeJob.lease_expires_at < now_naive)
                .values(status="queued", lease_expires_at=None, locked_by=None)
            )
            session.commit()
        reclaimed = result.rowcount  # type: ignore[attr-defined]
        if reclaimed > 0:
            log.info("expired leases reclaimed", reclaimed=reclaimed)
        else:
            log.debug("expired leases reclaimed", reclaimed=0)
```

- [ ] **Step 3: Add log calls in `_dispatch_spool`**

After `ids = list(session.scalars(stmt))`, add:

```python
    def _dispatch_spool(self) -> int:
        now = self._clock()
        now_naive = now.replace(tzinfo=None)
        with self._sf() as session:
            stmt = eligible_spool_query(limit=self._batch_size).where(
                ScrapeJob.available_at <= now_naive)
            ids = list(session.scalars(stmt))
            self._lease(session, ids, now)
            session.commit()
        log.debug("spool batch dispatched", dispatched=len(ids))
        for jid in ids:
            self._send(jid)
        return len(ids)
```

- [ ] **Step 4: Add log calls in `_dispatch_remote`**

```python
    def _dispatch_remote(self, portal: Any) -> int:
        now = self._clock()
        now_naive = now.replace(tzinfo=None)
        with self._sf() as session:
            portal_row = session.execute(
                select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
            ).scalar_one_or_none()
            if portal_row is None:
                return 0
            if portal_row.next_remote_release_at is not None \
                    and _as_utc(portal_row.next_remote_release_at) > now:
                log.debug("portal skipped (rate-limited)", portal_id=portal.id)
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
                log.debug("portal skipped (concurrency full)", portal_id=portal.id,
                          in_flight=in_flight_count)
                return 0
            stmt = eligible_remote_query(portal_uid=portal_row.id, limit=slots).where(
                ScrapeJob.available_at <= now_naive)
            ids = list(session.scalars(stmt))
            self._lease(session, ids, now)
            if ids:
                spacing = 60.0 / max(portal.rate_limit.requests_per_minute, 1)
                portal_row.next_remote_release_at = now + timedelta(seconds=len(ids) * spacing)
            session.commit()
        if ids:
            log.info("remote batch dispatched", portal_id=portal.id, dispatched=len(ids))
        for jid in ids:
            self._send(jid)
        return len(ids)
```

- [ ] **Step 5: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/ingestion/dispatch.py
git commit -m "logging(ingestion): add reclaim, spool, and remote dispatch logging to ScrapeDispatchService"
```

---

### Task 4: Scheduler service

**Files:**
- Modify: `apps/api/app/services/ingestion/scheduler.py`
- Test: `apps/api/tests/test_discovery_run_service.py` (scheduler is exercised here too)

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("ingestion", "general")
```

- [ ] **Step 2: Replace `_check_portal` body**

```python
    def _check_portal(
        self, session: Session, portal: PortalConfig, now: datetime
    ) -> tuple[str, str] | None:
        portal_row = session.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
        ).scalar_one_or_none()
        if portal_row is None:
            log.info("portal due (full scan, first time)", portal_id=portal.id)
            return (portal.id, "full")
        running = session.execute(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_row.id,
                IngestionRun.status == "running",
            )
        ).first()
        if running is not None:
            log.debug("portal skipped (run in progress)", portal_id=portal.id)
            return None
        has_full = session.execute(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_row.id,
                IngestionRun.mode == "full",
                IngestionRun.status == "completed",
            )
        ).first()
        if has_full is None:
            log.info("portal due (full scan, first time)", portal_id=portal.id)
            return (portal.id, "full")
        incremental = portal.discovery.incremental
        if incremental is None or incremental.interval_minutes is None:
            return None
        last_any = session.execute(
            select(IngestionRun)
            .where(IngestionRun.portal_uid == portal_row.id, IngestionRun.status == "completed")
            .order_by(IngestionRun.started_at.desc())
            .limit(1)
        ).scalars().first()
        if last_any is None:
            log.info("portal due (incremental)", portal_id=portal.id, elapsed_minutes=None)
            return (portal.id, "incremental")
        started_at = last_any.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed_seconds = (now - started_at).total_seconds()
        threshold_seconds = incremental.interval_minutes * 60
        if elapsed_seconds >= threshold_seconds:
            log.info("portal due (incremental)", portal_id=portal.id,
                     elapsed_minutes=round(elapsed_seconds / 60, 1))
            return (portal.id, "incremental")
        log.debug("portal not yet due", portal_id=portal.id,
                  remaining_minutes=round((threshold_seconds - elapsed_seconds) / 60, 1))
        return None
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add apps/api/app/services/ingestion/scheduler.py
git commit -m "logging(ingestion): add portal due/skip logging to PortalSchedulerService"
```

---

### Task 5: Normalization persistence service and ingestion task gap-fill

**Files:**
- Modify: `apps/api/app/services/normalization/service.py`
- Modify: `apps/api/app/workers/ingestion_tasks.py`
- Test: `apps/api/tests/test_normalization_service.py`, `apps/api/tests/test_ingestion_tasks.py`

- [ ] **Step 1: Add logging to `NormalizationService.persist`**

In `apps/api/app/services/normalization/service.py`, add import and logger:

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("normalization", "general")
```

Then in `persist`, add three log calls. The method body with additions:

```python
    def persist(
        self,
        *,
        nv: NormalizedJobVersion,
        normalizer_job_uid: uuid.UUID,
        raw_snapshot_uid: uuid.UUID,
    ) -> canonical.JobVersion | None:
        company = self._upsert_company(nv)
        portal = self._s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == nv.portal_id)
        ).scalar_one()
        listing = self._s.execute(
            select(ing.SourceListingRef).where(
                ing.SourceListingRef.portal_uid == portal.id,
                ing.SourceListingRef.external_id == nv.external_id,
            )
        ).scalar_one()
        job = self._upsert_job(
            nv,
            company_id=company.id,
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
        )

        existing = self._s.execute(
            select(canonical.JobVersion).where(
                canonical.JobVersion.job_id == job.id,
                canonical.JobVersion.content_hash == nv.content_hash,
            )
        ).scalar_one_or_none()
        if existing is not None:
            dedup_job = self._s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.job_version_id == existing.id
                )
            ).scalar_one_or_none()
            if dedup_job is not None and dedup_job.status == DedupJobStatus.FAILED:
                dedup_job.status = DedupJobStatus.PENDING
                dedup_job.last_error = None
                dedup_job.processed_at = None
                self._s.flush()
                log.info("failed dedup job reset to pending", portal_id=nv.portal_id,
                         external_id=nv.external_id, version_id=str(existing.id))
                return existing
            log.debug("normalization skipped (duplicate)", portal_id=nv.portal_id,
                      external_id=nv.external_id, content_hash=nv.content_hash)
            return None

        self._s.execute(
            update(canonical.JobVersion)
            .where(canonical.JobVersion.job_id == job.id, canonical.JobVersion.is_current.is_(True))
            .values(is_current=False)
        )

        version = canonical.JobVersion(
            job_id=job.id,
            raw_snapshot_uid=raw_snapshot_uid,
            normalizer_job_uid=normalizer_job_uid,
            content_hash=nv.content_hash,
            is_current=True,
            normalization_status=nv.normalization_status,
            normalized_at=nv.normalized_at,
            normalizer_version=nv.normalizer_version,
            title=nv.title,
            description_markdown=nv.description_markdown,
            description_plain=nv.description_plain,
            apply_url=nv.apply_url,
            posted_at=nv.posted_at,
            valid_through=nv.valid_through,
            source_url=nv.source_url,
            language_of_listing=nv.language_of_listing,
            employment_type=nv.employment_type,
            contract_term=nv.contract_term,
            seniority=nv.seniority,
            category=nv.category,
            job_team=nv.job_team,
            job_department=nv.job_department,
            remote_policy=nv.remote_policy,
            work_from_anywhere=nv.work_from_anywhere,
            wfa_days_per_year=nv.wfa_days_per_year,
            timezone_overlap_hours=nv.timezone_overlap_hours,
            relocation_offered=nv.relocation_offered,
            visa_sponsorship=nv.visa_sponsorship,
            salary_min=nv.salary_min,
            salary_max=nv.salary_max,
            salary_currency=nv.salary_currency,
            salary_period=nv.salary_period,
            salary_equity=nv.salary_equity,
            salary_commission=nv.salary_commission,
            salary_tiers_raw=nv.salary_tiers_raw,
            experience_min_years=nv.experience_min_years,
            experience_max_years=nv.experience_max_years,
            education_min=nv.education_min,
            skills_raw=nv.skills_raw,
            skills=nv.skills,
            extraction_metadata=nv.extraction_metadata,
            extraction_errors=[e.model_dump() for e in nv.extraction_errors],
            partial=nv.partial,
            fingerprint_hash=nv.fingerprint_hash,
            fingerprint_loose=nv.fingerprint_loose,
        )
        self._s.add(version)
        self._s.flush()

        self._s.add(
            cluster_models.DedupJob(
                job_version_id=version.id,
                status=DedupJobStatus.PENDING,
                enqueued_at=_utcnow(),
            )
        )

        for loc in nv.locations:
            self._s.add(self._location_row(version.id, loc))
        for lang in nv.languages:
            self._s.add(self._language_row(version.id, lang))

        self._s.flush()
        log.info("job version persisted", portal_id=nv.portal_id, external_id=nv.external_id,
                 version_id=str(version.id),
                 normalization_status=nv.normalization_status.value)
        return version
```

- [ ] **Step 2: Fill logging gaps in `ingestion_tasks.py`**

The file already has `logger = get_logger("ingestion", "general")` and imports. Add log calls to three tasks:

```python
@celery_app.task(
    name="app.workers.ingestion_tasks.run_portal_full_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_full_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (full mode)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="full")
    logger.info("discovery complete", portal_id=portal_id, run_id=str(summary.run_id),
                discovered=summary.discovered, enqueued=summary.enqueued)
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(
    name="app.workers.ingestion_tasks.run_portal_incremental_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_incremental_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (incremental)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="incremental")
    logger.info("discovery complete", portal_id=portal_id, run_id=str(summary.run_id),
                discovered=summary.discovered, enqueued=summary.enqueued)
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(
    name="app.workers.ingestion_tasks.scrape_listing",
    bind=False,
)
def scrape_listing(scrape_job_id: str) -> dict[str, Any]:
    """Consumer: process one leased scrape_jobs row."""
    worker = build_scrape_worker()
    portal_id = _portal_id_for_job(scrape_job_id)
    if portal_id is None:
        logger.warn("job skipped (portal not found)", scrape_job_id=scrape_job_id)
        return {"scrape_job_id": scrape_job_id, "skipped": True}
    worker.run_one(uuid.UUID(scrape_job_id), _find_portal(portal_id))
    return {"scrape_job_id": scrape_job_id}
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add apps/api/app/services/normalization/service.py apps/api/app/workers/ingestion_tasks.py
git commit -m "logging(normalization,ingestion): persist events in NormalizationService, discovery/scrape gaps in ingestion tasks"
```

---

### Task 6: Deduplication service

**Files:**
- Modify: `apps/api/app/services/deduplication/service.py`
- Test: `apps/api/tests/test_deduplication_service.py`

- [ ] **Step 1: Add import and logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger
# Also extend the existing deduplication enums import:
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason

log = get_logger("deduplication", "general")
```

The existing import line is `from jobfitengine_deduplication.enums import DedupJobStatus` — replace it with the combined import above.

- [ ] **Step 2: Add log calls in `deduplicate_version`**

```python
    def deduplicate_version(self, version_id: uuid.UUID) -> None:
        outbox = self._lock_outbox(version_id)
        if outbox.status == DedupJobStatus.DONE:
            log.debug("dedup skipped (already done)", version_id=str(version_id))
            return

        outbox.status = DedupJobStatus.IN_PROGRESS
        outbox.attempt_count += 1
        outbox.last_error = None
        self._s.flush()

        try:
            version = self._s.get(canonical.JobVersion, version_id)
            assert version is not None, f"missing JobVersion {version_id}"

            if version.normalization_status != NormalizationStatus.COMPLETED:
                log.debug("dedup skipped (normalization not completed)",
                          version_id=str(version_id),
                          normalization_status=version.normalization_status.value)
                self._finish_outbox(outbox)
                return

            job = self._s.get(canonical.Job, version.job_id)
            assert job is not None

            if job.cluster_id is None:
                cluster_obj, reason = self._matcher.find_or_create(
                    version=version,
                    session=self._s,
                )
                job.cluster_id = cluster_obj.id
                job.cluster_match_reason = reason
                self._s.flush()
                if reason == MatchReason.SINGLETON:
                    log.info("new cluster created", version_id=str(version_id),
                             cluster_id=str(cluster_obj.id), reason=reason.value)
                else:
                    log.info("job assigned to existing cluster", version_id=str(version_id),
                             cluster_id=str(cluster_obj.id), reason=reason.value)
            else:
                fetched = self._s.get(cluster_models.JobCluster, job.cluster_id)
                assert fetched is not None
                cluster_obj = fetched

            self._refresh_snapshot(cluster_obj)
            self._finish_outbox(outbox)
        except Exception:
            raise
```

- [ ] **Step 3: Add log call in `_refresh_snapshot`**

Add at the end of `_refresh_snapshot`, just before the last `self._s.flush()` call:

```python
    def _refresh_snapshot(self, cluster_obj: cluster_models.JobCluster) -> None:
        members = self._load_members(cluster_obj.id)
        merged = self._merge.merge(members, match_reason=cluster_obj.match_reason)
        # ... existing attribute assignments ...
        # Wipe + rewrite child rows.
        for loc in list(cluster_obj.locations):
            self._s.delete(loc)
        for lang in list(cluster_obj.languages):
            self._s.delete(lang)
        self._s.flush()

        for loc in merged.locations:
            self._s.add(cluster_models.JobClusterLocation(...))
        for lang in merged.languages:
            self._s.add(cluster_models.JobClusterLanguage(...))
        self._s.flush()
        log.debug("cluster snapshot refreshed", cluster_id=str(cluster_obj.id),
                  member_count=len(members))
```

The `log.debug` call goes after the final `self._s.flush()`.

- [ ] **Step 4: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/service.py
git commit -m "logging(deduplication): add cluster assignment and snapshot refresh logging to DeduplicationService"
```

---

### Task 7: Tiered matcher

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Test: `apps/api/tests/test_dedup_tiered_matcher.py`

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("deduplication", "general")
```

- [ ] **Step 2: Add log calls in `TieredMatcher.find_or_create`**

```python
    def find_or_create(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> tuple[cluster_models.JobCluster, MatchReason]:
        for tier in self._tiers:
            candidates = tier.find_candidates(version=version, session=session)
            if not candidates:
                log.debug("tier produced no candidates",
                          version_id=str(version.id), tier=tier.name.value)
                continue

            lock_ids = sorted({version.job_id} | {c.id for c in candidates})
            locked = {
                j.id: j
                for j in session.execute(
                    select(canonical.Job)
                    .where(canonical.Job.id.in_(lock_ids))
                    .order_by(canonical.Job.id)
                    .with_for_update()
                ).scalars()
            }

            locked_ids = set(locked)
            revalidated = [
                c for c in tier.find_candidates(version=version, session=session)
                if c.id in locked_ids
            ]
            if not revalidated:
                log.debug("tier candidates voided after lock",
                          version_id=str(version.id), tier=tier.name.value,
                          candidates_before=len(candidates), candidates_after=0)
                continue

            clustered = [locked[c.id] for c in revalidated if locked[c.id].cluster_id is not None]
            if not clustered:
                continue
            picked = self._pick_cluster(clustered, session=session)
            log.debug("cluster matched via tier", version_id=str(version.id),
                      tier=tier.name.value, cluster_id=str(picked.id),
                      candidate_count=len(revalidated))
            return picked, tier.name

        singleton = self._create_singleton(version=version, session=session)
        log.debug("no tier matched, singleton created",
                  version_id=str(version.id), cluster_id=str(singleton.id))
        return singleton, MatchReason.SINGLETON
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py
git commit -m "logging(deduplication): add tier-by-tier match decision logging to TieredMatcher"
```

---

### Task 8: Ingestion discovery package

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`
- Test: `packages/ingestion/tests/test_html_discovery.py`, `packages/ingestion/tests/test_json_discovery.py`

- [ ] **Step 1: Add import**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger
```

- [ ] **Step 2: Add run-started log in `_run`**

```python
    def _run(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        *,
        mode: str,
        seen_external_ids: set[str] | None,
    ) -> DiscoveryRun:
        run_id = self._run_id_factory()
        started_at = self._clock()
        log = get_logger("ingestion", portal.id)
        log.debug("discovery run started", portal_id=portal.id, mode=mode, run_id=run_id)
        if stage.requires_browser:
            return self._run_browser(
                portal, stage, mode=mode, seen_external_ids=seen_external_ids,
                run_id=run_id, started_at=started_at,
            )
        return self._run_http(
            portal, stage, mode=mode, seen_external_ids=seen_external_ids,
            run_id=run_id, started_at=started_at,
        )
```

- [ ] **Step 3: Add page-fetch and run-complete logs in `_run_http`**

At the top of `_run_http`, create the logger. Inside the page loop, add a warn on HTTP error and a debug after absorb. Before the `return`, add the summary log:

```python
    def _run_http(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        *,
        mode: str,
        seen_external_ids: set[str] | None,
        run_id: str,
        started_at: datetime,
    ) -> DiscoveryRun:
        listings: list[DiscoveredListing] = []
        fetched_urls: list[str] = []
        headers = self._request_headers(portal)
        emitted_external_ids: set[str] = set()
        pagination = _resolve_pagination(stage)
        log = get_logger("ingestion", portal.id)

        stop = False
        for start_url in stage.start_urls:
            if stop:
                break
            absolute_start = urljoin(portal.base_url + "/", start_url.lstrip("/"))
            current_url = absolute_start

            for page_index in range(pagination.max_pages):
                fetched_urls.append(current_url)
                if current_url in self.fetch_cache:
                    response = self.fetch_cache[current_url]
                else:
                    response = self._http.get(current_url, headers=headers)
                    self.fetch_cache[current_url] = response

                if response.status_code >= 400:
                    log.warn("page fetch failed", portal_id=portal.id,
                             url=current_url, status_code=response.status_code)
                    break

                new_count, stop = self._absorb_listings(
                    items_seq=self._iter_listings(portal, stage, response, current_url, run_id),
                    listings=listings,
                    emitted=emitted_external_ids,
                    stage=stage,
                    mode=mode,
                    seen=seen_external_ids,
                )
                log.debug("page fetched", portal_id=portal.id,
                          url=current_url, new_count=new_count)
                if stop:
                    break
                if pagination.strategy is None:
                    break
                if pagination.stop_when_empty and new_count == 0:
                    break
                next_url = pagination.strategy.next_url(  # type: ignore[attr-defined]
                    start_url=absolute_start,
                    current_url=current_url,
                    response=response,
                    page_index=page_index,
                )
                if next_url is None or next_url == current_url:
                    break
                current_url = next_url

        log.info("discovery run complete", portal_id=portal.id, mode=mode,
                 listings=len(listings), pages=len(fetched_urls))
        return DiscoveryRun(
            portal_id=portal.id,
            mode=mode,
            run_id=run_id,
            started_at=started_at,
            listings=listings,
            fetched_urls=fetched_urls,
        )
```

- [ ] **Step 4: Add run-complete log in `_run_browser`**

Add `log = get_logger("ingestion", portal.id)` at the start of `_run_browser`, and add the summary log just before the `return`:

```python
        log.info("discovery run complete (browser)", portal_id=portal.id,
                 mode=mode, listings=len(listings))
        return DiscoveryRun(
            portal_id=portal.id,
            mode=mode,
            run_id=run_id,
            started_at=started_at,
            listings=listings,
            fetched_urls=fetched_urls,
        )
```

- [ ] **Step 5: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/discovery/service.py
git commit -m "logging(ingestion): add discovery run start/complete and page-fetch logging to DiscoveryService"
```

---

### Task 9: Ingestion pipeline package

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/pipeline.py`
- Test: `packages/ingestion/tests/test_pipeline_ashby_fixture.py`, `packages/ingestion/tests/test_pipeline_lever_fixture.py`

The file already has `from jobfitengine_shared.logging import get_logger`.

- [ ] **Step 1: Add pipeline start and complete logs in `_run`**

Add `debug` at start and `info` before return (the existing `try/finally` block is unchanged):

```python
    def _run(
        self,
        portal: PortalConfig,
        *,
        mode: str,
        seen_external_ids: set[str] | None = None,
        seen_content_hashes: dict[str, str] | None = None,
    ) -> PipelineResult:
        driver_cls = self._registry.get(portal.scraping.driver)
        self._registry.get(portal.default_driver)

        fetch_cache: dict[str, HttpResponse] = {}
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock, fetch_cache=fetch_cache)
        if mode == "full":
            run = discovery.run_full(portal)
        else:
            run = discovery.run_incremental(portal, seen_external_ids=seen_external_ids)

        driver = driver_cls(http, clock=self._clock, fetch_cache=fetch_cache)

        result = PipelineResult(
            portal_id=portal.id, run_id=run.run_id, mode=mode, discovered=len(run.listings),
            scraped=0, partial=0,
        )
        get_logger("ingestion", portal.id).debug(
            "pipeline run started", portal_id=portal.id, mode=mode,
        )

        priors = seen_content_hashes or {}
        try:
            for listing in run.listings:
                job = ScrapeListingJob(
                    portal_id=portal.id,
                    listing_url=listing.listing_url,
                    canonical_url=listing.canonical_url,
                    external_id=listing.external_id,
                    source_page_url=listing.source_page_url,
                    driver=portal.scraping.driver,
                    run_id=run.run_id,
                )
                try:
                    scrape = driver.scrape(job, portal)
                except Exception as exc:  # noqa: BLE001
                    get_logger("ingestion", portal.id).warn(
                        "scrape failed",
                        exc=exc,
                        external_id=listing.external_id,
                        run_id=run.run_id,
                    )
                    result.failures.append(PipelineFailure(listing=listing, error=str(exc)))
                    continue
                prior_hash = priors.get(listing.canonical_url)
                if prior_hash is not None and prior_hash == scrape.content_hash:
                    result.unchanged.append(
                        PipelineUnchanged(listing=listing, result=scrape)
                    )
                    result.scraped += 1
                    if scrape.source_trace.partial:
                        result.partial += 1
                    continue
                snapshot = self._store.put(scrape)
                result.snapshots.append(snapshot)
                result.scraped += 1
                if scrape.source_trace.partial:
                    result.partial += 1
        finally:
            driver.close()

        get_logger("ingestion", portal.id).info(
            "pipeline run complete",
            portal_id=portal.id,
            mode=mode,
            discovered=result.discovered,
            scraped=result.scraped,
            unchanged=len(result.unchanged),
            failures=len(result.failures),
        )
        return result
```

- [ ] **Step 2: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 3: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/pipeline.py
git commit -m "logging(ingestion): add pipeline run start/complete logging to IngestionPipeline"
```

---

### Task 10: Normalization pipeline package

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Test: `packages/normalization/tests/test_pipeline_smoke.py`, `packages/normalization/tests/test_pipeline_per_portal.py`

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

log = get_logger("normalization", "general")
```

- [ ] **Step 2: Add per-field trace in `_try_strategies`**

Add a single `trace` log call after `outcome = _classify(res)`:

```python
    def _try_strategies(
        self,
        field: str,
        strategies: list[FieldStrategy],
        ctx: ExtractorContext,
        enum_mapping_per_field: dict[str, EnumMappingExtractor],
    ) -> tuple[ExtractionResult, list[dict[str, Any]]]:
        last: ExtractionResult = ExtractionResult(found=False, strategy="(none)")
        attempts: list[dict[str, Any]] = []
        for spec in strategies:
            extractor = (
                enum_mapping_per_field[field]
                if spec.strategy == "enum_mapping" and field in enum_mapping_per_field
                else self._strategies.get(spec.strategy)
            )
            if extractor is None:
                res = ExtractionResult(found=False, strategy=spec.strategy,
                                       error=f"unknown strategy {spec.strategy!r}")
            else:
                res = extractor.extract(spec, ctx)
            outcome = _classify(res)
            log.trace("field extraction attempt",
                      field=field, strategy=spec.strategy, outcome=outcome)
            attempts.append({
                "strategy": spec.strategy,
                "source_path": res.source_path,
                "outcome": outcome,
                "error": res.error,
            })
            if outcome == "ok":
                return res, attempts
            last = res
        if last.found:
            last = ExtractionResult(
                found=False,
                raw_value=last.raw_value,
                strategy=last.strategy,
                source_path=last.source_path,
                error="no strategy produced a non-blank value",
            )
        return last, attempts
```

- [ ] **Step 3: Add run-level summary log in `run`**

After the `NormalizedJobVersion(...)` construction and before `return nv`, add:

```python
        nv = NormalizedJobVersion(
            # ... existing fields unchanged ...
        )

        fields_failed = len(errors)
        failed_field_names = [e.field for e in errors]
        if errors:
            log.warn(
                "normalization partial or failed",
                portal_id=envelope["portal_id"],
                external_id=envelope["external_id"],
                fields_failed=fields_failed,
                failed_fields=failed_field_names,
                status=nv.normalization_status.value,
            )
        else:
            fields_ok = sum(
                1 for v in meta.values()
                if isinstance(v, dict) and v.get("validation_status") == ValidationStatus.VALID.value
            )
            log.info(
                "normalization complete",
                portal_id=envelope["portal_id"],
                external_id=envelope["external_id"],
                fields_ok=fields_ok,
                fields_failed=0,
                status=nv.normalization_status.value,
            )
        return nv
```

Note: `ValidationStatus` is already imported in `pipeline.py` (`from .enums import ... ValidationStatus`).

- [ ] **Step 4: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py
git commit -m "logging(normalization): add per-field trace and run summary logging to NormalizationPipeline"
```

---

### Task 11: Enum fuzzy matcher

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py`
- Test: `packages/normalization/tests/test_enum_fuzzy_matcher.py`

- [ ] **Step 1: Add import and module-level logger**

```python
# Add after the last existing import:
from jobfitengine_shared.logging import get_logger

_log = get_logger("normalization", "general")
```

- [ ] **Step 2: Add trace calls in `EnumFuzzyMatcher.match`**

```python
    def match(self, raw: str) -> MatchResult | None:
        candidate = _MATCHER.normalize(raw)
        if not candidate:
            return None
        hit = self._exact.get(candidate)
        if hit is not None:
            result = MatchResult(
                canonical=hit.canonical,
                source_key=hit.source_original,
                mode="exact",
                distance=0,
            )
            _log.trace("enum exact match", input=raw, canonical=result.canonical)
            return result
        if len(candidate) < self._gate_min_length:
            _log.trace("enum match failed", input=raw)
            return None
        best = self._best_fuzzy(candidate)
        if best is None:
            _log.trace("enum match failed", input=raw)
            return None
        distance, rule = best
        result = MatchResult(
            canonical=rule.canonical,
            source_key=rule.source_original,
            mode="fuzzy",
            distance=distance,
        )
        _log.trace("enum fuzzy match", input=raw, canonical=result.canonical,
                   distance=distance)
        return result
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_fuzzy.py
git commit -m "logging(normalization): add exact/fuzzy/miss trace logging to EnumFuzzyMatcher"
```

---

### Task 12: String cleanup and URL normalizer transformers

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py`
- Test: `packages/normalization/tests/test_transformer_string_cleanup.py`, `packages/normalization/tests/test_transformer_url_normalize.py`

- [ ] **Step 1: Add trace logging to `string_cleanup.py`**

```python
"""String cleanup transformer: deterministic whitespace + invisible-char removal."""

from __future__ import annotations

import re
import unicodedata

from jobfitengine_shared.logging import get_logger
from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace

# ZWSP (U+200B), ZWNJ (U+200C), ZWJ (U+200D), BOM (U+FEFF), soft hyphen (U+00AD).
_INVISIBLE_RE = re.compile("[​‌‍﻿­]")
_log = get_logger("normalization", "general")


def clean_string(value: str | None) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", value)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = collapse_inline_whitespace(text)
    text = collapse_blank_lines(text)
    result = text.strip()
    if result != value:
        _log.trace("string cleaned", before=value[:120], after=result[:120])
    return result
```

- [ ] **Step 2: Add trace logging to `url_normalize.py`**

```python
"""URL normalization transformer.
...
"""

from __future__ import annotations

from urllib.parse import urlparse

from jobfitengine_shared.logging import get_logger
from jobfitengine_ingestion.urls import canonicalize_url

_log = get_logger("normalization", "general")


def normalize_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        _log.trace("url rejected", input=value)
        return None
    result = canonicalize_url(value)
    _log.trace("url normalized", input=value, output=result)
    return result
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py \
        packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py
git commit -m "logging(normalization): add before/after trace logging to string and URL transformers"
```

---

### Task 13: Date and location normalizers

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/date.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/location.py`
- Test: `packages/normalization/tests/test_normalizer_date.py`, `packages/normalization/tests/test_normalizer_location.py`

- [ ] **Step 1: Add trace logging to `date.py`**

Add the import and logger after existing imports, then update `normalize_date`:

```python
from jobfitengine_shared.logging import get_logger

_log = get_logger("normalization", "general")
```

```python
def normalize_date(value: object, *, locale_hint: str | None = None) -> datetime | None:
    if value is None:
        return None

    input_repr = repr(value)[:80]
    normalized_date: datetime | None = None
    if isinstance(value, datetime):
        normalized_date = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    elif isinstance(value, int):
        normalized_date = _coerce_epoch_ms(value)
    elif isinstance(value, str):
        normalized_date = _normalize_string_date(value, locale_hint=locale_hint)

    if normalized_date is None:
        _log.trace("date parse failed", input=input_repr)
    else:
        _log.trace("date parsed", input=input_repr, output=normalized_date.isoformat())
    return normalized_date
```

- [ ] **Step 2: Add trace logging to `location.py`**

Add import and logger, then add a log call at the end of `normalize_locations`:

```python
from jobfitengine_shared.logging import get_logger

_log = get_logger("normalization", "general")
```

```python
def normalize_locations(
    raw: str | None, *, country_hint: str | None = None,
) -> list[NormalizedLocation]:
    if raw is None:
        return []
    text = raw.strip()
    if not text:
        return []

    result = [NormalizedLocation(raw_text=text, is_primary=True)]
    if not _ANYWHERE_RE.match(text):
        remote_location = _normalize_remote_location(text)
        if remote_location is not None:
            result = remote_location
        else:
            postal_location = _normalize_postal_location(text, country_hint=country_hint)
            if postal_location is not None:
                result = postal_location
            else:
                parts = [part.strip() for part in text.split(",") if part.strip()]
                us_location = _normalize_us_city_state(text, parts)
                if us_location is not None:
                    result = us_location
                else:
                    country_locations = _normalize_country_list(text, parts)
                    if country_locations:
                        result = country_locations

    _log.trace(
        "locations parsed",
        raw=raw[:80],
        count=len(result),
        result=[f"{loc.country_iso2}:{loc.city}" for loc in result],
    )
    return result
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/date.py \
        packages/normalization/src/jobfitengine_normalization/normalizers/location.py
git commit -m "logging(normalization): add before/after trace logging to date and location normalizers"
```

---

### Task 14: Salary normalizer and deduplication merge strategy

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/salary.py`
- Modify: `packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py`
- Test: `packages/normalization/tests/test_normalizer_salary.py`, `packages/deduplication/tests/test_merge_recency_fill.py`

- [ ] **Step 1: Add trace logging to `salary.py`**

Add import and logger, then log at the end of each public function:

```python
from jobfitengine_shared.logging import get_logger

_log = get_logger("normalization", "general")
```

At the end of `normalize_salary_from_ashby_compensation`, replace the return with:

```python
def normalize_salary_from_ashby_compensation(comp: dict[str, Any]) -> NormalizedSalary:
    tiers = comp.get("compensationTiers") or []
    summary = comp.get("summaryComponents") or []

    salary_summary = next(
        (c for c in summary if (c.get("compensationType") or "").lower() == "salary"),
        None,
    )
    has_equity = any(
        (c.get("compensationType") or "").lower().startswith("equity") for c in summary
    )
    has_commission = any(
        (c.get("compensationType") or "").lower() == "commission" for c in summary
    )

    if salary_summary:
        result = NormalizedSalary(
            salary_min=_to_decimal(salary_summary.get("minValue")),
            salary_max=_to_decimal(salary_summary.get("maxValue")),
            salary_currency=(salary_summary.get("currencyCode") or "").upper() or None,
            salary_period=_interval_to_period(salary_summary.get("interval")),
            salary_equity=has_equity or None,
            salary_commission=has_commission or None,
            salary_tiers_raw=tiers or None,
        )
    else:
        result = NormalizedSalary(
            salary_equity=has_equity or None,
            salary_commission=has_commission or None,
            salary_tiers_raw=tiers or None,
        )
    _log.trace(
        "ashby salary normalized",
        min=str(result.salary_min),
        max=str(result.salary_max),
        currency=result.salary_currency,
        period=result.salary_period.value if result.salary_period else None,
    )
    return result
```

At the end of `normalize_salary_from_regex`, replace the return with:

```python
def normalize_salary_from_regex(
    *,
    raw_min: str | None = None,
    raw_max: str | None = None,
    currency_symbol: str | None = None,
    currency_code: str | None = None,
    period_hint: str | None = None,
) -> NormalizedSalary:
    currency = (currency_code or "").upper() or _CURRENCY_SYMBOLS.get(currency_symbol or "")
    period = (
        _PERIOD_HINTS.get(normalize_for_match(period_hint)) if period_hint else None
    )
    result = NormalizedSalary(
        salary_min=_to_decimal(raw_min),
        salary_max=_to_decimal(raw_max),
        salary_currency=currency or None,
        salary_period=period,
    )
    _log.trace(
        "regex salary normalized",
        raw_min=raw_min,
        raw_max=raw_max,
        min=str(result.salary_min),
        max=str(result.salary_max),
        currency=result.salary_currency,
        period=result.salary_period.value if result.salary_period else None,
    )
    return result
```

- [ ] **Step 2: Add debug logging to `recency_fill.py`**

Add import and logger, then add log calls at the start and end of `merge`:

```python
from jobfitengine_shared.logging import get_logger

_log = get_logger("deduplication", "general")
```

```python
    def merge(
        self,
        members: list[ClusterMember],
        *,
        match_reason: MatchReason,
    ) -> MergedCluster:
        if not members:
            raise ValueError("RecencyFillStrategy.merge requires at least one member")

        _log.debug("merge started", member_count=len(members),
                   match_reason=match_reason.value)

        ordered = sorted(members, key=lambda m: (m.normalized_at, str(m.job_id)), reverse=True)

        scalar_kwargs: dict[str, Any] = {}
        for field in _SCALAR_FIELDS:
            scalar_kwargs[field] = self._first_non_null(ordered, field)

        scalar_kwargs["title"] = scalar_kwargs.get("title") or ordered[0].view.title
        scalar_kwargs["description_markdown"] = (
            scalar_kwargs.get("description_markdown") or ordered[0].view.description_markdown
        )

        scalar_kwargs["skills"] = self._union_skills(ordered)

        canonical_view = ClusterCanonicalView(**scalar_kwargs)
        locations = self._merge_locations(ordered)
        languages = self._merge_languages(ordered)

        result = MergedCluster(
            canonical=canonical_view,
            locations=locations,
            languages=languages,
            match_reason=match_reason,
        )
        _log.debug(
            "merge complete",
            member_count=len(members),
            skills_count=len(result.canonical.skills or []),
            locations_count=len(result.locations),
            languages_count=len(result.languages),
        )
        return result
```

- [ ] **Step 3: Run tests**

```bash
make test
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/salary.py \
        packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py
git commit -m "logging(normalization,deduplication): add salary normalizer trace and merge strategy debug logging"
```

---

## Self-review

**Spec coverage check:**

| Spec section | Task |
|---|---|
| `discovery_run.py` | Task 1 |
| `scrape_worker.py` | Task 2 |
| `dispatch.py` | Task 3 |
| `scheduler.py` | Task 4 |
| `services/normalization/service.py` | Task 5 |
| `workers/ingestion_tasks.py` gap-fill | Task 5 |
| `services/deduplication/service.py` | Task 6 |
| `services/deduplication/matchers.py` | Task 7 |
| `packages/ingestion/discovery/service.py` | Task 8 |
| `packages/ingestion/pipeline.py` | Task 9 |
| `packages/normalization/pipeline.py` | Task 10 |
| `packages/normalization/extractors/enum_fuzzy.py` | Task 11 |
| `transformers/string_cleanup.py` | Task 12 |
| `transformers/url_normalize.py` | Task 12 |
| `normalizers/date.py` | Task 13 |
| `normalizers/location.py` | Task 13 |
| `normalizers/salary.py` | Task 14 |
| `packages/deduplication/merge/recency_fill.py` | Task 14 |

All 18 files covered. No gaps.
