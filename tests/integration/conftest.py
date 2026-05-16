"""Shared fixtures + path setup for ingestion integration tests.

These tests are designed to run inside the dev compose ``api`` container
where ``DATABASE_URL`` points at the Postgres service and the S3
settings point at MinIO. Outside that environment they skip cleanly.

Skip protocol:

* the marker fixture :func:`integration_env_or_skip` looks at
  ``INGESTION_INTEGRATION_TEST`` (must be ``1``) and verifies the
  required services answer their advertised ports;
* tests that opt in declare ``@pytest.mark.usefixtures("integration_env_or_skip")``
  (or use it as a fixture directly) and the rest of the fixtures
  assume the services are live.

Make-target reminder: ``make test-integration`` runs ``pytest
/tests/integration`` inside the API container, which has
``DATABASE_URL`` and the S3 vars in its environment.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_APPS_API = _REPO_ROOT / "apps" / "api"
_PACKAGE_SRC = _REPO_ROOT / "packages" / "ingestion" / "src"

# Make ``app.*`` and ``jobfitengine_ingestion`` importable when pytest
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

    if os.environ.get("INGESTION_INTEGRATION_TEST") != "1":
        pytest.skip("set INGESTION_INTEGRATION_TEST=1 to run integration tests")

    # Postgres
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("DATABASE_URL not set")
    parsed = urlparse(db_url.replace("postgresql+psycopg", "postgresql"))
    if not _port_open(parsed.hostname or "localhost", parsed.port or 5432):
        pytest.skip(f"Postgres not reachable at {parsed.hostname}:{parsed.port}")

    # S3 / MinIO (skip the reachability check when endpoint_url isn't set —
    # that's a real-AWS configuration which CI/dev compose never uses).
    s3_endpoint = os.environ.get("S3_ENDPOINT_URL")
    if s3_endpoint:
        ep = urlparse(s3_endpoint)
        if not _port_open(ep.hostname or "localhost", ep.port or 9000):
            pytest.skip(f"MinIO not reachable at {ep.hostname}:{ep.port}")
