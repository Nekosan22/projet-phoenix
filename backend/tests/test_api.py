from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["application"] == "PhoenixOps"


def test_health():
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "test-sha")
    response = client.get("/api/version")
    assert response.status_code == 200
    assert response.json()["version"] == "test-sha"


def test_empty_title():
    response = client.post(
        "/api/tickets",
        json={"title": ""}
    )
    assert response.status_code == 422


def test_whitespace_title():
    response = client.post(
        "/api/tickets",
        json={"title": "   "}
    )
    assert response.status_code == 422


def test_title_too_long():
    response = client.post(
        "/api/tickets",
        json={"title": "A" * 121}
    )
    assert response.status_code == 422


def test_invalid_status():
    response = client.post(
        "/api/tickets",
        json={"title": "Test", "status": "invalid"}
    )
    assert response.status_code == 422


def test_invalid_update():
    response = client.patch(
        "/api/tickets/1",
        json={"status": "invalid"}
    )
    assert response.status_code == 422


def test_invalid_limit():
    response = client.get("/api/tickets?limit=501")
    assert response.status_code == 422


def test_readiness_without_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.get("/readyz")
    assert response.status_code == 503


def test_metrics():
    client.get("/healthz")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "phoenix_http_requests_total" in response.text
    assert "phoenix_http_request_duration_seconds" in response.text
