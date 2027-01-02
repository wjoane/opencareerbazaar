from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import IngestionPortal, NormalizerJob
from app.services.ingestion import persistence as P


def _sf():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def test_upsert_listing_ref_inserts_then_updates():
    sf = _sf()
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        p = IngestionPortal(portal_id="lever", name="Lever")
        s.add(p)
        s.flush()
        ref = P.upsert_listing_ref(
            s,
            portal_uid=p.id,
            external_id="x1",
            canonical_url="https://e/x1",
            listing_url="https://e/x1",
            now=now,
        )
        s.commit()
        assert ref.status == "active"
        again = P.upsert_listing_ref(
            s,
            portal_uid=p.id,
            external_id="x1",
            canonical_url="https://e/x1",
            listing_url="https://e/x1",
            now=now,
        )
        assert again.id == ref.id


def test_link_latest_enqueues_normalizer_only_on_change():
    sf = _sf()
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        p = IngestionPortal(portal_id="lever", name="Lever")
        s.add(p)
        s.flush()
        ref = P.upsert_listing_ref(
            s,
            portal_uid=p.id,
            external_id="x1",
            canonical_url="https://e/x1",
            listing_url="https://e/x1",
            now=now,
        )
        s.flush()
        P.link_latest_and_normalizer(
            s, ref, portal_uid=p.id, snapshot_uid=ref.id, content_hash="h1", now=now
        )
        s.commit()
        assert s.scalar(select(NormalizerJob).where(NormalizerJob.source_listing_ref_uid == ref.id))
        before = len(s.scalars(select(NormalizerJob)).all())
        # same hash → no new normalizer job
        P.link_latest_and_normalizer(
            s, ref, portal_uid=p.id, snapshot_uid=ref.id, content_hash="h1", now=now
        )
        s.commit()
        assert len(s.scalars(select(NormalizerJob)).all()) == before
