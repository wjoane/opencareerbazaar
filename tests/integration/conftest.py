"""Shared fixtures + path setup for ingestion integration tests.

These tests are designed to run inside the dev compose ``api`` container
where Postgres and S3/MinIO services are reachable at the addresses
configured via ``POSTGRES_*`` and ``S3_*`` environment variables.
Outside that environment they skip cleanly.

Skip protocol:

* the marker fixture :func:`integration_env_or_skip` looks at
  ``INGESTION_INTEGRATION_TEST`` (must be ``1``) and verifies the
  required services answer their advertised ports;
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
    from app.core.config import settings as _settings

    if not _port_open(_settings.postgres_host, _settings.postgres_port):
        pytest.skip(f"Postgres not reachable at {_settings.postgres_host}:{_settings.postgres_port}")

    # S3 / MinIO (skip the reachability check when endpoint_url isn't set —
    # that's a real-AWS configuration which CI/dev compose never uses).
    s3_endpoint = os.environ.get("S3_ENDPOINT_URL")
    if s3_endpoint:
        ep = urlparse(s3_endpoint)
        if not _port_open(ep.hostname or "localhost", ep.port or 9000):
            pytest.skip(f"MinIO not reachable at {ep.hostname}:{ep.port}")
