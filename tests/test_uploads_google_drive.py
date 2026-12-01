"""Tests for Google Drive upload failure compensation.

Covers compensation (quarantine + cleanup) when post-upload database commit fails
for GOOGLE_DRIVE uploads.
"""

import hashlib
from unittest.mock import patch, MagicMock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.storage.types import ProviderFileRecord
from backend.storage.errors import StorageUnavailableError


@pytest.fixture
def drive_env():
    # In-memory database
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield {
            "client": TestClient(app),
            "engine": engine,
        }
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_google_drive_upload_db_commit_fails_compensation_succeeds(drive_env):
    """Google Drive upload + DB commit failure + successful compensation."""
    client = drive_env["client"]

    mock_adapter = MagicMock()
    # Mock successful upload
    mock_adapter.upload.return_value = ProviderFileRecord(
        provider_file_id="drive_file_123",
        name="test.txt",
        logical_path="/test.txt",
        mime_type="text/plain",
        size_bytes=4,
        sha256=None,
    )

    # Mock successful compensation
    mock_adapter.quarantine.return_value = "drive_file_123"
    mock_adapter.cleanup.return_value = None

    # Force DB commit failure
    from sqlalchemy.orm import Session as _Session
    original_commit = _Session.commit

    def failing_commit(self):
        raise RuntimeError("DB Fail")

    _Session.commit = failing_commit

    try:
        with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
            files = {"file": ("test.txt", b"data", "text/plain")}
            response = client.post("/api/v1/uploads?provider=GOOGLE_DRIVE", files=files)

            assert response.status_code == 500
            assert "cleanup" in response.json()["detail"].lower()

            # Verify compensation was called on the SAME adapter
            mock_adapter.quarantine.assert_called_once_with("drive_file_123")
            mock_adapter.cleanup.assert_called_once_with("drive_file_123")
    finally:
        _Session.commit = original_commit


def test_google_drive_upload_db_commit_fails_compensation_fails(drive_env):
    """Compensation failure while preserving the original commit exception."""
    client = drive_env["client"]

    mock_adapter = MagicMock()
    mock_adapter.upload.return_value = ProviderFileRecord(
        provider_file_id="drive_file_123",
        name="test.txt",
        logical_path="/test.txt",
        mime_type="text/plain",
        size_bytes=4,
        sha256=None,
    )

    # Mock compensation failure
    mock_adapter.quarantine.side_effect = StorageUnavailableError(
        "Quarantine failed", provider="GOOGLE_DRIVE"
    )

    from sqlalchemy.orm import Session as _Session
    original_commit = _Session.commit

    def failing_commit(self):
        raise RuntimeError("Original DB Fail")

    _Session.commit = failing_commit

    try:
        with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
            files = {"file": ("test.txt", b"data", "text/plain")}
            response = client.post("/api/v1/uploads?provider=GOOGLE_DRIVE", files=files)

            assert response.status_code == 500
            assert "cleanup" in response.json()["detail"].lower()

            mock_adapter.quarantine.assert_called_once_with("drive_file_123")
    finally:
        _Session.commit = original_commit


def test_google_drive_upload_incomplete_response_no_compensation(drive_env):
    """Incomplete provider upload response - no provider_file_id for compensation."""
    client = drive_env["client"]

    mock_adapter = MagicMock()
    mock_adapter.upload.return_value = ProviderFileRecord(
        provider_file_id=None,  # Incomplete
        name="test.txt",
        logical_path="/test.txt",
        mime_type="text/plain",
        size_bytes=4,
        sha256=None,
    )

    from sqlalchemy.orm import Session as _Session
    original_commit = _Session.commit

    def failing_commit(self):
        raise RuntimeError("DB Fail")

    _Session.commit = failing_commit

    try:
        with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
            files = {"file": ("test.txt", b"data", "text/plain")}
            response = client.post("/api/v1/uploads?provider=GOOGLE_DRIVE", files=files)

            assert response.status_code == 500
            # Compensation should NOT be called
            mock_adapter.quarantine.assert_not_called()
            mock_adapter.cleanup.assert_not_called()
    finally:
        _Session.commit = original_commit
