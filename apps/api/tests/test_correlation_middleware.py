from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_response_has_correlation_header():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Correlation-ID")


def test_inbound_correlation_id_is_echoed():
    resp = client.get("/health", headers={"X-Correlation-ID": "abc123"})
    assert resp.headers.get("X-Correlation-ID") == "abc123"


def test_preflight_allows_correlation_id_header():
    resp = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-Correlation-ID",
        },
    )
    assert resp.status_code in (200, 204)
    allowed = resp.headers.get("access-control-allow-headers", "")
    assert "x-correlation-id" in allowed.lower()


def test_preflight_allows_request_id_header():
    resp = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-Request-ID",
        },
    )
    assert resp.status_code in (200, 204)
    allowed = resp.headers.get("access-control-allow-headers", "")
    assert "x-request-id" in allowed.lower()


def test_correlation_id_is_exposed_to_browser_clients():
    resp = client.get("/health", headers={"Origin": "http://localhost:3000"})
    exposed = resp.headers.get("access-control-expose-headers", "")
    assert "x-correlation-id" in exposed.lower()


def test_valid_correlation_id_with_dots_and_hyphens_is_echoed():
    resp = client.get("/health", headers={"X-Correlation-ID": "req-2026.05.31-abc"})
    assert resp.headers.get("X-Correlation-ID") == "req-2026.05.31-abc"


def test_overlong_correlation_id_is_replaced_with_generated():
    overlong = "x" * 200
    resp = client.get("/health", headers={"X-Correlation-ID": overlong})
    cid = resp.headers.get("X-Correlation-ID", "")
    assert cid != overlong
    assert 1 <= len(cid) <= 128


def test_invalid_character_correlation_id_is_replaced():
    resp = client.get("/health", headers={"X-Correlation-ID": "<script>alert(1)</script>"})
    cid = resp.headers.get("X-Correlation-ID", "")
    assert "<" not in cid
    assert ">" not in cid
    assert 1 <= len(cid) <= 128


def test_x_request_id_fallback_is_validated():
    overlong = "y" * 300
    resp = client.get("/health", headers={"X-Request-ID": overlong})
    cid = resp.headers.get("X-Correlation-ID", "")
    assert cid != overlong
    assert 1 <= len(cid) <= 128
