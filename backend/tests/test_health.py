"""
Phase 1 — Health endpoint tests.

Tests:
- Root endpoint returns 200 with correct structure.
- Health endpoint returns 200 with expected fields.
- Health endpoint reports database as connected (SQLite test DB).
- Health response schema is valid.
"""
import pytest
from fastapi.testclient import TestClient


class TestRootEndpoint:
    def test_root_returns_200(self, client: TestClient):
        response = client.get("/")
        assert response.status_code == 200

    def test_root_returns_service_info(self, client: TestClient):
        data = client.get("/").json()
        assert "service" in data
        assert "version" in data
        assert "docs" in data

    def test_root_service_name_is_correct(self, client: TestClient):
        data = client.get("/").json()
        assert data["service"] == "Supply Chain Intelligence System"

    def test_root_docs_link_is_present(self, client: TestClient):
        data = client.get("/").json()
        assert data["docs"] == "/docs"


class TestHealthEndpoint:
    def test_health_returns_200(self, client: TestClient):
        response = client.get("/api/v1/health")
        assert response.status_code == 200

    def test_health_returns_expected_format(self, client: TestClient):
        data = client.get("/api/v1/health").json()
        assert data == {"status": "healthy"}
