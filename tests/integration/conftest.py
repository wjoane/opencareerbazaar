"""Shared fixtures + path setup for ingestion integration tests.

These tests are designed to run inside the dev compose ``api`` container
where Postgres and S3/MinIO services are reachable at the addresses
configured via ``POSTGRES_*`` and ``S3_*`` environment variables.
Outside that environment they skip cleanly.

Skip protocol:

* the marker fixture :func:`integration_env_or_skip` looks at
  ``INGESTION_INTEGRATION_TEST`` or ``DOCUMENTS_INTEGRATION_TEST`` (either
  must be ``1``) and verifies the required services answer their
  advertised ports;
* tests that opt in declare ``@pytest.mark.usefixtures("integration_env_or_skip")``
  (or use it as a fixture directly) and the rest of the fixtures
  assume the services are live.

Make-target reminder: ``make test-integration`` runs ``pytest
/tests/integration`` inside the API container.
"""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_APPS_API = _REPO_ROOT / "apps" / "api"
_PACKAGE_SRC = _REPO_ROOT / "packages" / "ingestion" / "src"

# Make ``app.*`` and ``opencareerbazaar_ingestion`` importable when pytest
# is run from the repo root rather than inside the api container.
for path in (_APPS_API, _PACKAGE_SRC):
    if path.exists() and str(path) not in sys.path:
        sys.path.insert(0, str(path))


def _port_open(host: str, port: int, *, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _service_required(env_var: str, default: str) -> tuple[str, int]:
    url = urlparse(os.environ.get(env_var, default))
    host = url.hostname or "localhost"
    port = url.port or (443 if url.scheme == "https" else 80)
    return host, port


@pytest.fixture(scope="session")
def integration_env_or_skip() -> None:
    """Skip the test unless integration services are reachable."""

    if (
        os.environ.get("INGESTION_INTEGRATION_TEST") != "1"
        and os.environ.get("DOCUMENTS_INTEGRATION_TEST") != "1"
    ):
        pytest.skip(
            "set INGESTION_INTEGRATION_TEST=1 or DOCUMENTS_INTEGRATION_TEST=1 "
            "to run integration tests"
        )

    # Postgres
    from app.core.config import settings as _settings

    if not _port_open(_settings.postgres_host, _settings.postgres_port):
        pytest.skip(
            f"Postgres not reachable at {_settings.postgres_host}:{_settings.postgres_port}"
        )

    # S3 / MinIO (skip the reachability check when endpoint_url isn't set —
    # that's a real-AWS configuration which CI/dev compose never uses).
    s3_endpoint = os.environ.get("S3_ENDPOINT_URL")
    if s3_endpoint:
        ep = urlparse(s3_endpoint)
        if not _port_open(ep.hostname or "localhost", ep.port or 9000):
            pytest.skip(f"MinIO not reachable at {ep.hostname}:{ep.port}")


def _api_root() -> Path:
    """Locate the api package root holding the ``app`` package and ``alembic`` tree.

    Resolved from the imported ``app`` package rather than a hard-coded repo path
    so it is correct both inside the dev ``api`` container (package at ``/app``,
    migrations at ``/app/alembic``) and when the suite runs from the repository
    root (``apps/api`` / ``apps/api/alembic``); the two layouts differ.
    """
    import app

    return Path(app.__file__).resolve().parent.parent


def _alembic_config(database_url: str) -> Config:
    """Build an Alembic ``Config`` targeting ``database_url`` and the api migrations.

    The ``script_location`` is derived from :func:`_api_root`, so migrations can be
    driven against a throwaway database regardless of the working directory.
    """
    config = Config()
    config.set_main_option("script_location", str(_api_root() / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def _admin_exec(admin_url: str, statement: str) -> None:
    """Run a single autocommit statement (e.g. CREATE/DROP DATABASE) as admin."""
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(statement))
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def run_migrations() -> Callable[[str], None]:
    """Return a callable that upgrades the database at the given URL to ``head``."""

    def _run(database_url: str) -> None:
        command.upgrade(_alembic_config(database_url), "head")

    return _run


@pytest.fixture(scope="module")
def throwaway_db(
    run_migrations: Callable[[str], None],
) -> Iterator[Callable[[str], Engine]]:
    """Factory yielding engines bound to freshly migrated throwaway databases.

    Call the returned factory with a name suffix to obtain an :class:`Engine`
    bound to a ``{dev_db}{suffix}`` database created alongside the configured dev
    database, migrated to ``head``, and dropped when the requesting module ends.

    An explicit ``POSTGRES_URL`` overrides the derive-and-create behaviour: the
    engine binds to that URL as-is and no database is created or dropped. The
    factory refuses to run when ``POSTGRES_URL`` equals the application's
    configured dev database, which teardown would otherwise drop.
    """
    from app.core.config import settings

    explicit = os.environ.get("POSTGRES_URL")
    if explicit and explicit == settings.database_url:
        pytest.fail(
            "POSTGRES_URL points at the application's configured dev database; "
            "refusing to run because teardown would drop it. Point POSTGRES_URL "
            "at a throwaway database or unset it to derive one automatically."
        )

    engines: list[Engine] = []
    created: list[tuple[str, str]] = []

    def _make(suffix: str) -> Engine:
        if explicit:
            engine = create_engine(explicit)
            run_migrations(explicit)
            engines.append(engine)
            return engine

        dev_url = make_url(settings.database_url)
        test_db = f"{dev_url.database}{suffix}"
        admin_url = dev_url.set(database="postgres").render_as_string(hide_password=False)
        url = dev_url.set(database=test_db).render_as_string(hide_password=False)
        _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{test_db}"')
        _admin_exec(admin_url, f'CREATE DATABASE "{test_db}"')
        engine = create_engine(url)
        run_migrations(url)
        engines.append(engine)
        created.append((admin_url, test_db))
        return engine

    yield _make

    for engine in engines:
        engine.dispose()
    for admin_url, test_db in created:
        _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{test_db}"')
