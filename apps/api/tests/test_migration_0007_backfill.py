"""The 0007 backfill must reproduce the live company-identity normalization.

Migration ``0007_company_match_keys`` *snapshots* ``normalize_company_name`` /
``company_domain`` inline so it replays deterministically against the schema as
of that revision, independent of how the live helpers evolve. That snapshot is
only safe while it stays equivalent to the shared helpers — a silent drift
would split newly-resolved rows from backfilled ones and degrade dedup recall.
The domain side is pinned against ``company_domain`` (not ``extract_domain``):
both must drop shared ATS/aggregator hosts, or a backfilled row would persist a
denylisted host while a freshly-resolved row stores ``NULL``. These tests pin
that equivalence and exercise the batched backfill itself.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import canonical
from opencareerbazaar_deduplication import company_domain
from opencareerbazaar_shared.text import normalize_company_name

_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0007_company_match_keys.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location("_m0007_backfill", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The same golden inputs the shared normalizer pins in test_text, so a change to
# either side without the other is caught here.
_NAMES = [
    "Acme, Inc.",
    "ACME GmbH",
    "Acme Co., Ltd.",
    "Señor Tacos S.A.",
    "Acme Software Solutions",
    "Limited",
    "  Spaced   Out  Corp  ",
    "Foo & Bar, LLC",
    "Globex",
]

_URLS = [
    None,
    "",
    "   ",
    "https://www.acme.com/careers",
    "http://acme.com",
    "acme.com/jobs/1",
    "https://careers.acme.com",
    "not a url",
    # A shared ATS host: both helpers must drop it to ``None``.
    "https://boards.greenhouse.io/acme",
]


@pytest.mark.parametrize("name", _NAMES)
def test_migration_match_key_matches_shared(name: str) -> None:
    assert _migration_module()._normalize_company_name(name) == normalize_company_name(name)


@pytest.mark.parametrize("url", _URLS)
def test_migration_domain_matches_shared(url: str | None) -> None:
    assert _migration_module()._company_domain(url) == company_domain(url)


def test_backfill_populates_match_key_and_domain(db) -> None:
    db.add_all(
        [
            canonical.Company(
                name_canonical="acme, inc.",
                display_name="Acme, Inc.",
                website_url="https://www.acme.com/careers",
            ),
            canonical.Company(name_canonical="globex", display_name="Globex"),
            # An ATS host must not be persisted as an employer domain.
            canonical.Company(
                name_canonical="initech",
                display_name="Initech",
                website_url="https://boards.greenhouse.io/initech",
            ),
        ]
    )
    db.flush()

    _migration_module()._backfill_company_identity(db.connection())
    db.expire_all()

    rows = {c.display_name: c for c in db.scalars(select(canonical.Company))}
    assert (rows["Acme, Inc."].match_key, rows["Acme, Inc."].domain) == ("acme", "acme.com")
    assert (rows["Globex"].match_key, rows["Globex"].domain) == ("globex", None)
    assert (rows["Initech"].match_key, rows["Initech"].domain) == ("initech", None)
    # Value-only: the backfill inserts and deletes nothing.
    total = db.execute(select(func.count()).select_from(canonical.Company)).scalar_one()
    assert total == 3


def test_backfill_does_not_leak_stream_results_onto_connection(db) -> None:
    """The streamed read must scope ``stream_results`` to its own statement.

    ``Connection.execution_options`` mutates the connection in place, so setting
    ``stream_results`` there leaks onto every later statement on the same
    connection — including the ``UPDATE alembic_version`` alembic issues to record
    the revision. Under psycopg that turns the version bump into a server-side
    cursor (``DECLARE ... CURSOR FOR UPDATE``), which is invalid SQL and aborts
    the whole migration. Keep the option on the statement, not the connection.
    """
    db.add(canonical.Company(name_canonical="globex", display_name="Globex"))
    db.flush()
    connection = db.connection()

    _migration_module()._backfill_company_identity(connection)

    assert connection.get_execution_options().get("stream_results") is not True
