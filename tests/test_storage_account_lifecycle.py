"""Lifecycle tests for storage accounts (T3.8 remediation).

Covers the account-management gaps found during T3.8 verification:

* LOCAL account activation (success, repetition, invalid/unavailable roots),
* uploads through an activated LOCAL account, and rejection while pending,
* provider-support validation at the create/edit boundary,
* controlled mapping of ``StorageUnsupportedError`` for existing rows,
* guarded account deletion (no dependencies vs. linked files/pending work),
* credential handling during deletion, and preserved multi-account isolation.

Every test uses an in-memory SQLite database wired in through
``dependency_overrides``, an isolated temporary storage root, and a fake
in-memory keyring.  The real database, real uploads, the OS keyring, and every
real provider are never touched.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.models import PendingDeletion, StorageAccount
from backend.models.unified_file import UnifiedFileRecord
from backend.storage import credentials as credentials_mod
from backend.storage.account_adapter_manager import adapter_manager
from backend.storage.account_manager import AccountManager, AccountStatus
from backend.storage.credentials import GoogleDriveCredentials
from backend.storage.errors import StorageNotFoundError
from backend.storage.local import LocalAdapter

BASE = "/api/v1/storage-accounts"


class FakeKeyring:
    """In-memory stand-in for the OS keyring; stores JSON strings only."""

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
            engine=engine,
            tmp_path=tmp_path,
            keyring=fake_keyring,
        )
    finally:
        app.dependency_overrides.clear()
        adapter_manager.invalidate_all()
        engine.dispose()


def create_account(env, provider_id="LOCAL", name="Local A", configuration=None):
    response = env.client.post(
        BASE,
        json={
            "provider_id": provider_id,
            "display_name": name,
            "configuration": configuration if configuration is not None else {},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_local(env, root, name="Local A"):
    return create_account(env, "LOCAL", name, {"storage_root": str(root)})


def activate(env, account_id):
    return env.client.post(f"{BASE}/{account_id}/local/activate")


def upload(env, account_id, name="t38_upload.txt", data=b"payload\r\n"):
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


def count_accounts(env):
    session = env.session_factory()
    try:
        return session.query(StorageAccount).count()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# LOCAL activation
# ---------------------------------------------------------------------------


def test_activate_local_account_connects_and_installs_scoped_adapter(env):
    root = env.tmp_path / "account_a"
    account = create_local(env, root)
    assert account["status"] == AccountStatus.PENDING

    response = activate(env, account["id"])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["account_id"] == account["id"]
    assert body["provider_id"] == "LOCAL"
    assert body["status"] == AccountStatus.CONNECTED
    assert body["connected"] is True
    assert body["storage_root_validated"] is True
    assert "credentials_ref" not in response.text

    row = fetch_row(env, account["id"])
    assert row.status == AccountStatus.CONNECTED
    assert row.credentials_ref not in response.text

    cached = adapter_manager.cache.get(account["id"])
    assert isinstance(cached, LocalAdapter)
    assert cached._root == root.resolve()


def test_repeated_activation_is_safe_and_predictable(env):
    root = env.tmp_path / "account_repeat"
    account = create_local(env, root)

    first = activate(env, account["id"])
    second = activate(env, account["id"])

    assert first.status_code == second.status_code == 200
    assert first.json()["status"] == second.json()["status"] == AccountStatus.CONNECTED
    assert count_accounts(env) == 1
    assert adapter_manager.cache.get(account["id"]) is not None

    # The account remains fully usable after a repeated activation.
    created = upload(env, account["id"], "repeat.txt", b"repeat\r\n")
    assert created.status_code == 200, created.text
    assert created.json()["provider_account_id"] == account["id"]


def test_activation_rejects_non_local_account_without_changing_it(env):
    drive = create_account(env, "GOOGLE_DRIVE", "Drive A")

    response = activate(env, drive["id"])

    assert response.status_code == 400
    assert "LOCAL" in response.json()["detail"]
    assert fetch_row(env, drive["id"]).status == AccountStatus.PENDING
    assert adapter_manager.cache.get(drive["id"]) is None


@pytest.mark.parametrize(
    "configuration",
    [{}, {"storage_root": ""}, {"storage_root": "   "}, {"storage_root": 42}],
)
def test_activation_rejects_invalid_storage_root_configuration(env, configuration):
    account = create_account(env, "LOCAL", "Local Invalid", configuration)

    response = activate(env, account["id"])

    assert response.status_code == 422
    assert "storage_root" in response.json()["detail"]
    assert fetch_row(env, account["id"]).status == AccountStatus.PENDING
    assert adapter_manager.cache.get(account["id"]) is None


def test_activation_rejects_unavailable_storage_root(env):
    blocker = env.tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    unusable_root = blocker / "nested"
    account = create_local(env, unusable_root)

    response = activate(env, account["id"])

    assert response.status_code == 503
    assert "not available" in response.json()["detail"]
    assert fetch_row(env, account["id"]).status == AccountStatus.PENDING
    assert adapter_manager.cache.get(account["id"]) is None


def test_activation_returns_404_for_unknown_account(env):
    response = activate(env, str(uuid.uuid4()))
    assert response.status_code == 404


def test_patch_cannot_assign_an_arbitrary_account_status(env):
    account = create_local(env, env.tmp_path / "account_patch")

    response = env.client.patch(
        f"{BASE}/{account['id']}", json={"status": AccountStatus.CONNECTED}
    )

    assert response.status_code == 422
    assert fetch_row(env, account["id"]).status == AccountStatus.PENDING


# ---------------------------------------------------------------------------
# Uploads through managed LOCAL accounts
# ---------------------------------------------------------------------------


def test_upload_through_activated_local_account(env):
    root = env.tmp_path / "account_upload"
    account = create_local(env, root)
    assert activate(env, account["id"]).status_code == 200

    response = upload(env, account["id"], "managed.txt", b"managed bytes\r\n")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "LOCAL"
    assert body["provider_account_id"] == account["id"]

    stored = root / body["provider_file_id"]
    assert stored.is_file()
    assert stored.read_bytes() == b"managed bytes\r\n"

    download = env.client.get(f"/api/v1/files/{body['id']}/download")
    assert download.status_code == 200
    assert download.content == b"managed bytes\r\n"


def test_pending_local_account_upload_is_rejected(env):
    root = env.tmp_path / "account_pending"
    account = create_local(env, root)  # deliberately not activated

    response = upload(env, account["id"], "pending.txt", b"pending\r\n")

    assert response.status_code == 503
    assert "not available" in response.json()["detail"]

    session = env.session_factory()
    try:
        assert session.query(UnifiedFileRecord).count() == 0
    finally:
        session.close()
    assert not root.exists()


# ---------------------------------------------------------------------------
# Provider support and error mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider_id", ["ONEDRIVE", "DROPBOX", "BOX", "MEGA", "AWS_S3"])
def test_create_rejects_unsupported_provider(env, provider_id):
    response = env.client.post(
        BASE,
        json={"provider_id": provider_id, "display_name": "Planned", "configuration": {}},
    )

    assert response.status_code == 422
    assert "not supported" in response.json()["detail"]
    assert count_accounts(env) == 0


def test_create_still_accepts_supported_providers(env):
    local = create_local(env, env.tmp_path / "supported_local")
    drive = create_account(env, "GOOGLE_DRIVE", "Supported Drive")

    assert local["provider_id"] == "LOCAL"
    assert drive["provider_id"] == "GOOGLE_DRIVE"


def test_existing_unsupported_provider_account_maps_to_controlled_400(env):
    # A row that predates creation-time provider validation: insert it through
    # the service layer and associate one file with it.
    session = env.session_factory()
    try:
        account = AccountManager(session).create_account(
            provider_id="DROPBOX", display_name="Legacy Dropbox"
        )
        account.status = AccountStatus.CONNECTED
        file_record = UnifiedFileRecord(
            id="file_" + str(uuid.uuid4()),
            provider="DROPBOX",
            provider_account_id=account.id,
            provider_file_id="dbx-1",
            name="legacy.txt",
            logical_path="/legacy.txt",
            mime_type="text/plain",
            size_bytes=6,
            sha256="0" * 64,
            sync_state="PENDING",
        )
        session.add(file_record)
        session.commit()
        account_id = account.id
        file_id = file_record.id
    finally:
        session.close()

    download = env.client.get(f"/api/v1/files/{file_id}/download")
    rename = env.client.patch(
        f"/api/v1/files/{file_id}/rename", json={"new_name": "renamed.txt"}
    )

    assert download.status_code == 400, download.text
    assert "not supported" in download.json()["detail"]
    assert rename.status_code == 400, rename.text
    assert "DROPBOX" not in download.text  # fixed message, no provider internals


# ---------------------------------------------------------------------------
# Account deletion
# ---------------------------------------------------------------------------


def test_delete_account_without_dependencies(env):
    account = create_local(env, env.tmp_path / "account_delete")
    assert activate(env, account["id"]).status_code == 200

    response = env.client.delete(f"{BASE}/{account['id']}")

    assert response.status_code == 204
    assert fetch_row(env, account["id"]) is None
    assert adapter_manager.cache.get(account["id"]) is None
    assert env.client.get(f"{BASE}/{account['id']}").status_code == 404


def test_delete_account_with_linked_files_is_refused(env):
    root = env.tmp_path / "account_linked"
    account = create_local(env, root)
    assert activate(env, account["id"]).status_code == 200
    uploaded = upload(env, account["id"], "linked.txt", b"linked\r\n").json()

    response = env.client.delete(f"{BASE}/{account['id']}")

    assert response.status_code == 409
    assert "1 file record" in response.json()["detail"]
    assert fetch_row(env, account["id"]) is not None
    assert (root / uploaded["provider_file_id"]).is_file()
    assert env.client.get(f"/api/v1/files/{uploaded['id']}/download").status_code == 200


def test_delete_account_with_pending_deletion_is_refused(env):
    drive = create_account(env, "GOOGLE_DRIVE", "Drive Pending")
    session = env.session_factory()
    try:
        session.add(
            PendingDeletion(
                provider="GOOGLE_DRIVE",
                provider_account_id=drive["id"],
                provider_file_id="drive-file-1",
                quarantine_id="quarantine-1",
                file_name_snapshot="pending.txt",
                status="PENDING",
                operation_type="CLEANUP",
            )
        )
        session.commit()
    finally:
        session.close()

    response = env.client.delete(f"{BASE}/{drive['id']}")

    assert response.status_code == 409
    assert "pending deletion" in response.json()["detail"]
    assert fetch_row(env, drive["id"]) is not None

    session = env.session_factory()
    try:
        assert session.query(PendingDeletion).count() == 1
    finally:
        session.close()


def test_delete_google_drive_account_clears_only_its_own_credentials(env):
    first = create_account(env, "GOOGLE_DRIVE", "Drive One")
    second = create_account(env, "GOOGLE_DRIVE", "Drive Two")
    ref_first = fetch_row(env, first["id"]).credentials_ref
    ref_second = fetch_row(env, second["id"]).credentials_ref
    assert ref_first and ref_second and ref_first != ref_second

    for ref, token in ((ref_first, "fake-token-one"), (ref_second, "fake-token-two")):
        credentials_mod.store_google_drive_credentials(
            GoogleDriveCredentials(
                refresh_token=token,
                client_id="fake-client",
                client_secret="fake-secret",
                scopes=("https://example.invalid/scope",),
            ),
            credentials_ref=ref,
        )

    response = env.client.delete(f"{BASE}/{first['id']}")

    assert response.status_code == 204
    assert fetch_row(env, first["id"]) is None
    assert credentials_mod.load_google_drive_credentials(credentials_ref=ref_first) is None
    still_there = credentials_mod.load_google_drive_credentials(credentials_ref=ref_second)
    assert still_there is not None and still_there.refresh_token == "fake-token-two"
    assert fetch_row(env, second["id"]) is not None


def test_delete_unknown_account_returns_404(env):
    response = env.client.delete(f"{BASE}/{uuid.uuid4()}")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Multi-account isolation is preserved
# ---------------------------------------------------------------------------


def test_activation_preserves_multi_account_isolation(env):
    root_a = env.tmp_path / "iso_a"
    root_b = env.tmp_path / "iso_b"
    account_a = create_local(env, root_a, "Local A")
    account_b = create_local(env, root_b, "Local B")
    assert activate(env, account_a["id"]).status_code == 200
    assert activate(env, account_b["id"]).status_code == 200

    file_a = upload(env, account_a["id"], "a.txt", b"account A\r\n").json()
    file_b = upload(env, account_b["id"], "b.txt", b"account B\r\n").json()
    assert file_a["provider_account_id"] == account_a["id"]
    assert file_b["provider_account_id"] == account_b["id"]

    adapter_a = adapter_manager.cache.get(account_a["id"])
    adapter_b = adapter_manager.cache.get(account_b["id"])
    assert isinstance(adapter_a, LocalAdapter) and isinstance(adapter_b, LocalAdapter)
    assert adapter_a is not adapter_b
    assert adapter_a._root == root_a.resolve()
    assert adapter_b._root == root_b.resolve()
    assert sorted(p.name for p in root_a.iterdir()) == [file_a["provider_file_id"]]
    assert sorted(p.name for p in root_b.iterdir()) == [file_b["provider_file_id"]]

    with pytest.raises(StorageNotFoundError):
        adapter_a.download(file_b["provider_file_id"])
    with pytest.raises(StorageNotFoundError):
        adapter_b.download(file_a["provider_file_id"])


def test_activation_of_one_account_does_not_activate_another(env):
    root_a = env.tmp_path / "only_a"
    account_a = create_local(env, root_a, "Local A")
    account_b = create_local(env, env.tmp_path / "still_pending", "Local B")

    assert activate(env, account_a["id"]).status_code == 200

    assert fetch_row(env, account_b["id"]).status == AccountStatus.PENDING
    assert adapter_manager.cache.get(account_b["id"]) is None
    assert upload(env, account_b["id"], "blocked.txt", b"blocked\r\n").status_code == 503
    assert upload(env, account_a["id"], "allowed.txt", b"allowed\r\n").status_code == 200
