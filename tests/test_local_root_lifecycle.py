"""LOCAL account storage-root lifecycle (T3.8 remediation).

The audit found that PATCH could move a *connected* LOCAL account's
``storage_root`` while leaving the account marked ``connected``, bypassing the
activation validation entirely.  The supported lifecycle is now:

    activate  ->  deactivate  ->  PATCH the configuration  ->  activate again

These tests pin that lifecycle, its failure cases, adapter-cache eviction and
the account isolation that must survive it.  Every test uses a temporary
SQLite file, an isolated temporary storage root and a fake in-memory keyring;
the real database, uploads and OS keyring are never touched.
"""

from __future__ import annotations

import threading
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.database import Base, get_db
from backend.main import app
from backend.models import StorageAccount
from backend.storage import credentials as credentials_mod
from backend.storage.account_adapter_manager import adapter_manager
from backend.storage.account_manager import AccountManager, AccountStatus
from backend.storage.local import LocalAdapter

BASE = "/api/v1/storage-accounts"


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
        f"sqlite:///{tmp_path / 'lifecycle.db'}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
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

    fake_keyring = FakeKeyring()
    monkeypatch.setattr(credentials_mod, "_get_keyring", lambda: fake_keyring)

    try:
        yield SimpleNamespace(
            client=TestClient(app, raise_server_exceptions=False),
            session_factory=TestSession,
            tmp_path=tmp_path,
            keyring=fake_keyring,
        )
    finally:
        app.dependency_overrides.clear()
        adapter_manager.invalidate_all()
        engine.dispose()


def create_account(env, provider_id="LOCAL", name="Local", configuration=None):
    response = env.client.post(
        BASE,
        json={
            "provider_id": provider_id,
            "display_name": name,
            "configuration": configuration or {},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_local(env, root, name="Local"):
    return create_account(env, "LOCAL", name, {"storage_root": str(root)})


def activate(env, account_id):
    return env.client.post(f"{BASE}/{account_id}/local/activate")


def deactivate(env, account_id):
    return env.client.post(f"{BASE}/{account_id}/local/deactivate")


def upload(env, account_id, name="file.txt", data=b"payload\r\n"):
    return env.client.post(
        f"/api/v1/uploads?provider=LOCAL&account_id={account_id}",
        files={"file": (name, data, "text/plain")},
    )


def fetch_row(env, account_id):
    session = env.session_factory()
    try:
        return session.get(StorageAccount, account_id)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# PATCH cannot drift a connected root
# ---------------------------------------------------------------------------


def test_patch_rejects_storage_root_change_on_connected_account(env):
    old_root = env.tmp_path / "old_root"
    new_root = env.tmp_path / "new_root"
    account = create_local(env, old_root)
    assert activate(env, account["id"]).status_code == 200
    adapter_before = adapter_manager.cache.get(account["id"])
    assert isinstance(adapter_before, LocalAdapter)

    response = env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": str(new_root)}},
    )

    assert response.status_code == 409
    assert "Deactivate" in response.json()["detail"]
    assert "storage_root" in response.json()["detail"]

    # Nothing changed: status, configuration, adapter and filesystem.
    row = fetch_row(env, account["id"])
    assert row.status == AccountStatus.CONNECTED
    assert row.configuration["storage_root"] == str(old_root)
    adapter_after = adapter_manager.cache.get(account["id"])
    assert adapter_after is adapter_before
    assert not new_root.exists()


def test_patch_allows_identical_root_on_connected_account(env):
    root = env.tmp_path / "same_root"
    account = create_local(env, root)
    assert activate(env, account["id"]).status_code == 200

    # Same root spelled with a trailing separator: still the same root.
    response = env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": str(root) + "/"}, "display_name": "Renamed"},
    )

    assert response.status_code == 200
    assert response.json()["display_name"] == "Renamed"
    assert response.json()["status"] == AccountStatus.CONNECTED


def test_patch_rejects_removing_the_root_of_a_connected_account(env):
    account = create_local(env, env.tmp_path / "root_removal")
    assert activate(env, account["id"]).status_code == 200

    response = env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {}},
    )

    assert response.status_code == 409
    assert fetch_row(env, account["id"]).configuration["storage_root"] is not None


def test_patch_allows_root_change_while_pending(env):
    new_root = env.tmp_path / "pending_new_root"
    account = create_local(env, env.tmp_path / "pending_old_root")

    response = env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": str(new_root)}},
    )

    assert response.status_code == 200
    assert response.json()["status"] == AccountStatus.PENDING
    # The new root is only created by activation, never by PATCH.
    assert not new_root.exists()

    assert activate(env, account["id"]).status_code == 200
    assert upload(env, account["id"]).status_code == 200
    assert new_root.exists()


# ---------------------------------------------------------------------------
# Deactivation
# ---------------------------------------------------------------------------


def test_deactivate_evicts_cache_and_blocks_storage_use(env):
    root = env.tmp_path / "deactivate_root"
    account = create_local(env, root)
    assert activate(env, account["id"]).status_code == 200

    response = deactivate(env, account["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == AccountStatus.DISCONNECTED
    assert body["connected"] is False
    assert body["storage_root_configured"] is True
    assert adapter_manager.cache.get(account["id"]) is None
    assert upload(env, account["id"]).status_code == 503
    assert fetch_row(env, account["id"]).status == AccountStatus.DISCONNECTED


def test_deactivate_is_idempotent(env):
    account = create_local(env, env.tmp_path / "idempotent_root")
    assert activate(env, account["id"]).status_code == 200

    assert deactivate(env, account["id"]).status_code == 200
    second = deactivate(env, account["id"])

    assert second.status_code == 200
    assert second.json()["status"] == AccountStatus.DISCONNECTED
    assert adapter_manager.cache.get(account["id"]) is None


def test_deactivate_works_for_a_never_activated_account(env):
    account = create_local(env, env.tmp_path / "never_activated")

    response = deactivate(env, account["id"])

    assert response.status_code == 200
    assert response.json()["status"] == AccountStatus.DISCONNECTED
    assert upload(env, account["id"]).status_code == 503


def test_deactivate_rejects_non_local_provider(env):
    drive = create_account(env, "GOOGLE_DRIVE", "Drive")

    response = deactivate(env, drive["id"])

    assert response.status_code == 400
    assert "Only LOCAL" in response.json()["detail"]
    # The Google Drive lifecycle is untouched.
    assert fetch_row(env, drive["id"]).status == AccountStatus.PENDING


def test_deactivate_unknown_account_returns_404(env):
    response = deactivate(env, str(uuid.uuid4()))
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Full lifecycle: deactivate, change root, reactivate
# ---------------------------------------------------------------------------


def test_full_lifecycle_moves_the_storage_root(env):
    old_root = env.tmp_path / "move_old"
    new_root = env.tmp_path / "move_new"
    account = create_local(env, old_root)
    assert activate(env, account["id"]).status_code == 200
    first = upload(env, account["id"], "first.txt", b"first\r\n").json()
    assert (old_root / first["provider_file_id"]).is_file()

    assert deactivate(env, account["id"]).status_code == 200
    patch = env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": str(new_root)}},
    )
    assert patch.status_code == 200
    assert patch.json()["status"] == AccountStatus.DISCONNECTED

    # Still unusable until the new root has been validated.
    assert upload(env, account["id"]).status_code == 503

    assert activate(env, account["id"]).status_code == 200
    adapter = adapter_manager.cache.get(account["id"])
    assert isinstance(adapter, LocalAdapter)
    assert adapter._root == new_root.resolve()

    second = upload(env, account["id"], "second.txt", b"second\r\n").json()
    assert (new_root / second["provider_file_id"]).is_file()
    # The original file is preserved under the previous root, untouched.
    assert (old_root / first["provider_file_id"]).is_file()
    assert not (new_root / first["provider_file_id"]).exists()


def test_reactivation_of_the_same_root_keeps_working(env):
    root = env.tmp_path / "same_after_deactivate"
    account = create_local(env, root)
    assert activate(env, account["id"]).status_code == 200
    first = upload(env, account["id"], "a.txt", b"a\r\n").json()

    assert deactivate(env, account["id"]).status_code == 200
    assert activate(env, account["id"]).status_code == 200

    download = env.client.get(f"/api/v1/files/{first['id']}/download")
    assert download.status_code == 200
    assert download.content == b"a\r\n"


def test_activation_after_root_change_rejects_an_invalid_root(env):
    account = create_local(env, env.tmp_path / "valid_root")
    assert activate(env, account["id"]).status_code == 200
    assert deactivate(env, account["id"]).status_code == 200

    assert env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": "   "}},
    ).status_code == 200

    response = activate(env, account["id"])

    assert response.status_code == 422
    assert fetch_row(env, account["id"]).status == AccountStatus.DISCONNECTED
    assert adapter_manager.cache.get(account["id"]) is None
    assert upload(env, account["id"]).status_code == 503


def test_failed_reactivation_leaves_the_account_deactivated(env):
    account = create_local(env, env.tmp_path / "unavailable_root")
    assert activate(env, account["id"]).status_code == 200
    assert deactivate(env, account["id"]).status_code == 200

    # A file where the root should be makes the root unusable as a directory.
    blocker = env.tmp_path / "blocked_root"
    blocker.write_text("not a directory", encoding="utf-8")
    assert env.client.patch(
        f"{BASE}/{account['id']}",
        json={"configuration": {"storage_root": str(blocker)}},
    ).status_code == 200

    response = activate(env, account["id"])

    assert response.status_code == 503
    assert fetch_row(env, account["id"]).status == AccountStatus.DISCONNECTED
    assert adapter_manager.cache.get(account["id"]) is None


# ---------------------------------------------------------------------------
# Provider isolation and multi-account behaviour
# ---------------------------------------------------------------------------


def test_google_drive_configuration_updates_are_unaffected(env):
    drive = create_account(env, "GOOGLE_DRIVE", "Drive")

    response = env.client.patch(
        f"{BASE}/{drive['id']}",
        json={"configuration": {"root_folder_id": "folder-123"}},
    )

    assert response.status_code == 200
    assert response.json()["configuration"]["root_folder_id"] == "folder-123"
    assert response.json()["status"] == AccountStatus.PENDING


def test_deactivating_one_account_does_not_affect_another(env):
    root_a = env.tmp_path / "iso_a"
    root_b = env.tmp_path / "iso_b"
    account_a = create_local(env, root_a, "A")
    account_b = create_local(env, root_b, "B")
    assert activate(env, account_a["id"]).status_code == 200
    assert activate(env, account_b["id"]).status_code == 200

    assert deactivate(env, account_a["id"]).status_code == 200

    assert adapter_manager.cache.get(account_a["id"]) is None
    adapter_b = adapter_manager.cache.get(account_b["id"])
    assert isinstance(adapter_b, LocalAdapter)
    assert adapter_b._root == root_b.resolve()
    assert upload(env, account_a["id"]).status_code == 503
    assert upload(env, account_b["id"]).status_code == 200


# ---------------------------------------------------------------------------
# Concurrency: no stale adapter may survive a racing lifecycle
# ---------------------------------------------------------------------------


def test_concurrent_activate_and_deactivate_leave_consistent_state(env):
    root = env.tmp_path / "race_root"
    account = create_local(env, root)

    def run_activation() -> None:
        activate(env, account["id"])

    def run_deactivation() -> None:
        deactivate(env, account["id"])

    for _ in range(3):
        threads = [
            threading.Thread(target=run_activation),
            threading.Thread(target=run_deactivation),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
            assert not thread.is_alive()

        row = fetch_row(env, account["id"])
        cached = adapter_manager.cache.get(account["id"])
        if row.status == AccountStatus.CONNECTED:
            # A connected account must have an adapter built from its own
            # current (validated) root - never a stale one.
            assert isinstance(cached, LocalAdapter)
            assert cached._root == root.resolve()
        else:
            assert row.status == AccountStatus.DISCONNECTED
            assert cached is None


def test_activation_cannot_install_an_adapter_for_a_root_patched_away(env):
    """Serialised lifecycle: PATCH is refused while connected, so no drift."""
    old_root = env.tmp_path / "serialise_old"
    new_root = env.tmp_path / "serialise_new"
    account = create_local(env, old_root)

    results: list[int] = []

    def run_activation() -> None:
        results.append(activate(env, account["id"]).status_code)

    def run_patch() -> None:
        results.append(
            env.client.patch(
                f"{BASE}/{account['id']}",
                json={"configuration": {"storage_root": str(new_root)}},
            ).status_code
        )

    threads = [threading.Thread(target=run_activation), threading.Thread(target=run_patch)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    # The PATCH either won (then activation validated the new root) or lost
    # (409).  Either way the cached adapter matches the stored configuration.
    row = fetch_row(env, account["id"])
    cached = adapter_manager.cache.get(account["id"])
    stored_root = row.configuration["storage_root"]
    if cached is not None:
        assert cached._root == __import__("pathlib").Path(stored_root).resolve()
