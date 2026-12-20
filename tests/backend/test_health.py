from unittest.mock import patch

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError


def test_health_returns_real_database_status():
    app = create_app(Settings(database_url="sqlite:///:memory:"))
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "factorytrace-ai",
        "database": "connected",
    }


def test_health_returns_503_when_database_probe_fails():
    app = create_app(Settings(database_url="sqlite:///:memory:"))
    with (
        TestClient(app) as client,
        patch.object(
            app.state.database,
            "check_connection",
            side_effect=OperationalError("SELECT 1", {}, Exception("private database detail")),
        ),
    ):
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "service": "factorytrace-ai",
        "database": "unavailable",
    }


def test_health_is_documented_in_openapi():
    app = create_app(Settings(database_url="sqlite:///:memory:"))
    with TestClient(app) as client:
        responses = client.get("/openapi.json").json()["paths"]["/api/health"]["get"]["responses"]

    assert {"200", "503"}.issubset(responses)
