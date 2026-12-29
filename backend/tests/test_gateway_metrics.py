from __future__ import annotations

import pytest
from starlette.testclient import TestClient


@pytest.fixture
def client() -> TestClient:
    from app.gateway.app import create_app

    return TestClient(create_app())


def test_metrics_endpoint_serves_prometheus_text(client: TestClient) -> None:
    assert client.get("/health").status_code == 200

    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "http_requests_total" in response.text


def test_metrics_endpoint_honors_configured_bearer_token(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HARBOR_METRICS_TOKEN", "metrics-secret")

    assert client.get("/metrics").status_code == 403
    authorized = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret"})
    assert authorized.status_code == 200
    assert "http_requests_total" in authorized.text
