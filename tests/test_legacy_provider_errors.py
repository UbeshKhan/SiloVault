"""Legacy (provider-level) unsupported-provider error mapping (T3.8).

A planned-but-unimplemented provider (ONEDRIVE, DROPBOX, BOX, MEGA) used to
surface as 503 "temporarily unavailable" on the legacy routes, which resolve
through the provider registry and return any unregistered provider as
``StorageUnavailableError``.  That is misleading: nothing is temporarily down,
the build simply has no adapter.

These tests pin the split:

* known-unimplemented provider -> 400 with one fixed, non-leaky message on
  upload, download, delete, rename and move;
* a *supported* provider that is merely not registered/reachable keeps the
  existing sanitized 503 (a genuine availability failure).

All databases are in-memory SQLite; no real storage, database or credential is
touched.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.v1.endpoints.account_adapter_http import (
    STORAGE_UNAVAILABLE_DETAIL,
    UNSUPPORTED_PROVIDER_DETAIL,
)
from backend.database import Base, get_db
from backend.main import app
from backend.models import StorageAccount
from backend.models.unified_file import UnifiedFileRecord
from backend.storage import credentials as credentials_mod
from backend.storage import registry as registry_mod
from backend.storage.account_adapter_manager import adapter_manager
from backend.storage.adapter_factory import PLANNED_PROVIDER_IDS, SUPPORTED_PROVIDER_IDS


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, account: str, data: str) -> None:
        self.store[(service, account)] = data

    def get_password(self, service: str, account: str) -> str | None:
        return self.store.get((service, account))

    def delete_password(self, service: str, account: str) -> None:
        self.store.pop((service, account), None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON;")
        finally:
            cursor.close()

    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    adapter_manager.configure(lambda: TestSession())
    adapter_manager.invalidate_all()
    monkeypatch.setattr(credentials_mod, "_get_keyring", lambda: FakeKeyring())

    try:
        yield SimpleNamespace(
            client=TestClient(app, raise_server_exceptions=False),
            session_factory=TestSession,
            tmp_path=tmp_path,
        )
    finally:
        app.dependency_overrides.clear()
        adapter_manager.invalidate_all()
        engine.dispose()


@pytest.fixture
def unregistered_drive(monkeypatch):
    """Force the supported GOOGLE_DRIVE slot to be absent from the registry.

    The registry is module-global and other test modules may register a fake
    adapter, so the "unregistered" precondition is established explicitly and
    restored afterwards instead of depending on test order.
    """
    monkeypatch.delitem(registry_mod._adapter_map, "GOOGLE_DRIVE", raising=False)
    monkeypatch.delitem(registry_mod._capability_map, "GOOGLE_DRIVE", raising=False)


def seed_record(env, provider: str, account_id: str | None = None) -> str:
    session = env.session_factory()
    try:
        record = UnifiedFileRecord(
            provider=provider,
            provider_account_id=account_id,
            provider_file_id=f"pf-{uuid.uuid4().hex[:12]}",
            name="legacy.txt",
            logical_path="/legacy.txt",
            mime_type="text/plain",
            size_bytes=4,
            sha256="0" * 64,
            sync_state="PENDING",
        )
        session.add(record)
        session.commit()
        return record.id
    finally:
        session.close()


def record_exists(env, file_id: str) -> bool:
    session = env.session_factory()
    try:
        return session.get(UnifiedFileRecord, file_id) is not None
    finally:
        session.close()


# ---------------------------------------------------------------------------
# The planned-provider set is coherent
# ---------------------------------------------------------------------------


def test_planned_providers_are_disjoint_from_supported_ones():
    assert PLANNED_PROVIDER_IDS == frozenset({"ONEDRIVE", "DROPBOX", "BOX", "MEGA"})
    assert PLANNED_PROVIDER_IDS.isdisjoint(SUPPORTED_PROVIDER_IDS)
    assert SUPPORTED_PROVIDER_IDS == frozenset({"LOCAL", "GOOGLE_DRIVE"})


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", sorted({"ONEDRIVE", "DROPBOX", "BOX", "MEGA"}))
def test_legacy_upload_of_planned_provider_is_a_client_error(env, provider):
    response = env.client.post(
        f"/api/v1/uploads?provider={provider}",
        files={"file": ("planned.txt", b"data", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL
    assert response.json()["detail"] == "The storage provider is not supported by this build."
    # No internal resolution detail leaks.
    assert "registry" not in response.text.lower()
    assert "unregistered" not in response.text.lower()


def test_supported_but_unregistered_provider_upload_stays_503(env, unregistered_drive):
    """GOOGLE_DRIVE is supported by this build; an unregistered slot is 503."""
    response = env.client.post(
        "/api/v1/uploads?provider=GOOGLE_DRIVE",
        files={"file": ("drive.txt", b"data", "text/plain")},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == STORAGE_UNAVAILABLE_DETAIL


# ---------------------------------------------------------------------------
# Download / delete / rename / move on legacy records
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["ONEDRIVE", "DROPBOX", "BOX", "MEGA"])
def test_legacy_download_of_planned_provider_is_a_client_error(env, provider):
    file_id = seed_record(env, provider)

    response = env.client.get(f"/api/v1/files/{file_id}/download")

    assert response.status_code == 400
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL


@pytest.mark.parametrize("provider", ["ONEDRIVE", "MEGA"])
def test_legacy_delete_of_planned_provider_keeps_the_record(env, provider):
    file_id = seed_record(env, provider)

    response = env.client.delete(f"/api/v1/files/{file_id}")

    assert response.status_code == 400
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL
    # Rejected before quarantine: nothing was moved or deleted.
    assert record_exists(env, file_id) is True


def test_legacy_rename_of_planned_provider_is_a_client_error(env):
    file_id = seed_record(env, "ONEDRIVE")

    response = env.client.patch(
        f"/api/v1/files/{file_id}/rename",
        json={"new_name": "renamed.txt"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL
    assert record_exists(env, file_id) is True


def test_legacy_move_of_planned_provider_is_a_client_error(env):
    file_id = seed_record(env, "DROPBOX")

    response = env.client.patch(
        f"/api/v1/files/{file_id}/move",
        json={"target_logical_path": "/folder/legacy.txt"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL
    assert record_exists(env, file_id) is True


# ---------------------------------------------------------------------------
# Managed accounts left behind by earlier builds
# ---------------------------------------------------------------------------


def test_existing_managed_account_with_planned_provider_maps_to_400(env):
    """A row created before provider validation existed still fails safely."""
    session = env.session_factory()
    try:
        account = StorageAccount(
            id=str(uuid.uuid4()),
            provider_id="ONEDRIVE",
            display_name="Legacy OneDrive",
            status="connected",
            configuration={},
        )
        session.add(account)
        session.commit()
        account_id = account.id
    finally:
        session.close()

    file_id = seed_record(env, "ONEDRIVE", account_id)

    response = env.client.get(f"/api/v1/files/{file_id}/download")

    assert response.status_code == 400
    # Same fixed client error as the legacy path: the provider itself is the
    # limitation, so the message does not depend on how the record resolves.
    assert response.json()["detail"] == UNSUPPORTED_PROVIDER_DETAIL
    assert account_id not in response.text


def test_supported_managed_provider_unavailability_stays_503(env):
    """A supported provider with no registered adapter is unavailable, not unsupported."""
    session = env.session_factory()
    try:
        account = StorageAccount(
            id=str(uuid.uuid4()),
            provider_id="GOOGLE_DRIVE",
            display_name="Drive",
            status="connected",
            configuration={},
        )
        session.add(account)
        session.commit()
        account_id = account.id
    finally:
        session.close()

    file_id = seed_record(env, "GOOGLE_DRIVE", account_id)

    response = env.client.get(f"/api/v1/files/{file_id}/download")

    assert response.status_code == 503
    assert response.json()["detail"] == "The storage account for this file is not available."
