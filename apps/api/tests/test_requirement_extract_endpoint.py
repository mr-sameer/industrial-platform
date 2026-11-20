"""
Tests for the requirement extraction API endpoint.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.core.dependencies import get_current_user
from app.core.config import get_settings
from app.db.session import get_db


class TestRequirementExtractEndpoint:
    """Tests for POST /api/v1/requirements/extract endpoint."""

    @pytest.fixture
    def client(self):
        return TestClient(app)

    @pytest.fixture
    def mock_user(self):
        return MagicMock(id=uuid4())

    @pytest.fixture
    def mock_settings(self):
        with patch("app.services.requirement_extraction_service.get_settings") as mock:
            mock.return_value.enable_nemotron_extraction = False
            mock.return_value.nemotron_api_key = None
            yield mock

    def _override_auth(self, user):
        """Override the get_current_user dependency."""
        app.dependency_overrides[get_current_user] = lambda: user

    def _clear_overrides(self):
        app.dependency_overrides.clear()

    def test_extract_empty_text(self, client, mock_user, mock_settings):
        """Empty text returns empty extraction."""
        self._override_auth(mock_user)
        try:
            response = client.post(
                "/api/v1/requirements/extract",
                json={"text": ""},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["data"]["extraction"]["intent"] is None
            assert data["data"]["source"] == "deterministic"
        finally:
            self._clear_overrides()

    def test_extract_short_text(self, client, mock_user, mock_settings):
        """Very short text returns empty extraction."""
        self._override_auth(mock_user)
        try:
            response = client.post(
                "/api/v1/requirements/extract",
                json={"text": "x"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["data"]["extraction"]["intent"] is None
        finally:
            self._clear_overrides()

    def test_extract_valid_text_deterministic(self, client, mock_user, mock_settings):
        """Valid text returns deterministic extraction when Nemotron disabled."""
        self._override_auth(mock_user)
        try:
            response = client.post(
                "/api/v1/requirements/extract",
                json={"text": "I need a manufacturer for pumps in India"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["data"]["source"] == "deterministic"
            assert data["data"]["extraction"]["intent"]["type"] == "find_manufacturer"
            assert data["data"]["extraction"]["country"]["value"] == "India"
        finally:
            self._clear_overrides()

    def test_extract_with_existing_requirement(self, client, mock_user, mock_settings):
        """Extraction with existing requirement passes it through."""
        self._override_auth(mock_user)
        try:
            existing = {
                "intent": {"type": "find_manufacturer", "confidence": "explicit"},
                "productOrCategory": {"value": "pumps", "confidence": "explicit"},
            }
            response = client.post(
                "/api/v1/requirements/extract",
                json={"text": "Need them in Germany", "existingRequirement": existing},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True
            assert data["data"]["extraction"]["intent"]["type"] == "find_manufacturer"
        finally:
            self._clear_overrides()

    def test_extract_unauthorized(self, client):
        """Unauthorized request returns 401."""
        self._clear_overrides()
        response = client.post(
            "/api/v1/requirements/extract",
            json={"text": "I need pumps"},
        )
        assert response.status_code == 401

    def test_extract_response_format(self, client, mock_user, mock_settings):
        """Response has correct format matching RequirementExtractResponse."""
        self._override_auth(mock_user)
        try:
            response = client.post(
                "/api/v1/requirements/extract",
                json={"text": "I need 500 valves in China"},
            )
            assert response.status_code == 200
            data = response.json()

            # Check all required fields present
            assert "extraction" in data["data"]
            assert "ambiguities" in data["data"]
            assert "unrecognized" in data["data"]
            assert "source" in data["data"]
            assert "overallConfidence" in data["data"]

            extraction = data["data"]["extraction"]
            assert "intent" in extraction
            assert "productOrCategory" in extraction
            assert "country" in extraction
            assert "city" in extraction
            assert "certifications" in extraction
            assert "quantity" in extraction
            assert "budget" in extraction
            assert "timeline" in extraction
            assert "technicalCriteria" in extraction

            assert data["data"]["source"] in ("deterministic", "nemotron", "hybrid")
            assert isinstance(data["data"]["overallConfidence"], (int, float))
        finally:
            self._clear_overrides()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])