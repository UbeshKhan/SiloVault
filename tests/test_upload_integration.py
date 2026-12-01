import os
import pytest
from fastapi.testclient import TestClient
from unittest.mock import MagicMock, patch, ANY
from backend.main import app
from backend.storage.types import ProviderFileRecord
from datetime import datetime, timezone
from pathlib import Path

client = TestClient(app)

@pytest.fixture
def mock_adapter():
    adapter = MagicMock()
    adapter.upload_from_file.return_value = ProviderFileRecord(
        provider_file_id="test_id",
        name="test.txt",
        logical_path="/test.txt",
        mime_type="text/plain",
        size_bytes=12,
        sha256="fake_sha256",
        modified_at=datetime.now(timezone.utc)
    )
    return adapter

def test_upload_integration_calls_upload_from_file(mock_adapter):
    """Verify that the upload endpoint calls adapter.upload_from_file and not adapter.upload."""
    with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
        # We also need to mock resolve_adapter_or_http if account_id is provided, 
        # but here we use legacy provider-level upload.
        
        response = client.post(
            "/api/v1/uploads?provider=LOCAL",
            files={"file": ("test.txt", b"some content")}
        )
        
        assert response.status_code == 200
        assert response.json()["sha256"] == "fake_sha256"
        
        # Verify adapter.upload was NOT called
        # Note: The mock might have been called by other parts of the app if they 
        # use the registry, but in this isolated test it should not be.
        assert not mock_adapter.upload.called
        
        # Verify adapter.upload_from_file WAS called
        mock_adapter.upload_from_file.assert_called_once()
        args, kwargs = mock_adapter.upload_from_file.call_args
        
        assert isinstance(kwargs["file_path"], str)
        assert kwargs["name"] == "test.txt"
        assert kwargs["size_bytes"] == 12

def test_upload_integration_temp_file_cleanup(mock_adapter):
    """Verify that the temporary file is deleted after the upload."""
    temp_paths = []
    
    original_upload_from_file = mock_adapter.upload_from_file
    
    def side_effect(*args, **kwargs):
        path = kwargs["file_path"]
        temp_paths.append(path)
        assert os.path.exists(path)
        return original_upload_from_file.return_value

    mock_adapter.upload_from_file.side_effect = side_effect

    with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
        # Ensure the test client doesn't use a real database that might fail
        with patch("backend.api.v1.endpoints.uploads.get_db", return_value=MagicMock()):
            response = client.post(
                "/api/v1/uploads?provider=LOCAL",
                files={"file": ("test.txt", b"some content")}
            )
        
        assert response.status_code == 200
        assert len(temp_paths) == 1
        # Verify temp file is gone
        assert not os.path.exists(temp_paths[0])

def test_upload_integration_max_size_enforced(mock_adapter):
    """Verify that the endpoint enforces max_upload_size_bytes during streaming."""
    with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
        with patch("backend.api.v1.endpoints.uploads.settings") as mock_settings:
            mock_settings.max_upload_size_bytes = 5
            with patch("backend.api.v1.endpoints.uploads.get_db", return_value=MagicMock()):
                response = client.post(
                    "/api/v1/uploads?provider=LOCAL",
                    files={"file": ("test.txt", b"too long content")}
                )
            
            assert response.status_code == 413
            assert "exceeds maximum allowed" in response.json()["detail"]
            assert not mock_adapter.upload_from_file.called

def test_upload_integration_unsupported_provider_fails():
    """Verify that a planned but unimplemented provider fails with 400."""
    with patch("backend.api.v1.endpoints.uploads.PLANNED_PROVIDER_IDS", {"DROPBOX"}):
        response = client.post(
            "/api/v1/uploads?provider=DROPBOX",
            files={"file": ("test.txt", b"content")}
        )
        assert response.status_code == 400
        # The actual error message is: "The storage provider is not supported by this build."
        assert "not supported" in response.json()["detail"].lower()

def test_upload_integration_db_failure_cleanup(mock_adapter):
    """Verify that if DB registration fails, adapter.quarantine is called (compensation)."""
    with patch("backend.api.v1.endpoints.uploads.lookup", return_value=(mock_adapter, {})):
        # Mock UnifiedFileRecord to throw an exception
        with patch("backend.api.v1.endpoints.uploads.UnifiedFileRecord", side_effect=Exception("DB FAIL")):
            with patch("backend.api.v1.endpoints.uploads.get_db", return_value=MagicMock()):
                response = client.post(
                    "/api/v1/uploads?provider=LOCAL",
                    files={"file": ("test.txt", b"content")}
                )
            
            assert response.status_code == 500
            # Since it's LOCAL provider, it should attempt quarantine/cleanup
            mock_adapter.quarantine.assert_called_once()
            mock_adapter.cleanup.assert_called_once()
