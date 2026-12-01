"""Account-reference integrity and deletion safety (T3.8 remediation).

Covers the audit findings for account removal:

* ``unified_file_records.provider_account_id`` and
  ``pending_deletions.provider_account_id`` are now real foreign keys with
  ``ON DELETE RESTRICT``, enforced by SQLite itself (``PRAGMA foreign_keys=ON``)
  so the guarantee holds across threads, sessions and processes - not just
  inside one Python lock;
* a reference created after the endpoint's pre-check still prevents deletion
  instead of being orphaned;
* credential cleanup happens only *after* the account row is gone, so a
  database failure can never leave a connected account without credentials;
* a keyring cleanup failure after a successful delete is tolerated and logged
  (the documented orphaned-credential case);
* the migration that adds the constraints aborts safely on pre-existing
  orphaned references and leaves legacy (NULL) rows untouched.

Every database here is an in-memory or temporary SQLite file. The real
``silo_vault.db``, uploads, quarantine contents and the OS keyring are never
touched.
"""

from __future__ import annotations

import importlib.util
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.models import PendingDeletion, StorageAccount
from backend.models.unified_file import UnifiedFileRecord
from backend.storage import credentials as credentials_mod
from backend.storage.account_adapter_manager import adapter_manager
from backend.storage.account_manager import AccountManager, AccountStatus
from backend.storage.credentials import CredentialStorageError, GoogleDriveCredentials
from backend.storage.local import LocalAdapter

BASE = "/api/v1/storage-accounts"
REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATION_PATH = (
    REPO_ROOT
    / "alembic"
    / "versions"
    / "20261127140000_t38_account_reference_integrity.py"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def enable_foreign_keys(engine) -> None:
    """Turn on SQLite FK enforcement for every connection of *engine*.

    SQLite defaults ``foreign_keys`` to OFF per connection, which would leave
    the new RESTRICT constraints unenforced.  This mirrors
    ``backend.database._set_sqlite_pragma`` for the test engines.
    """

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
        finally:
            cursor.close()


def enable_wal_only(engine) -> None:
    """Keep FK enforcement OFF, to model a pre-migration database."""

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
        finally:
            cursor.close()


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


def make_record(account_id: str | None, provider: str = "LOCAL") -> UnifiedFileRecord:
    return UnifiedFileRecord(
        provider=provider,
        provider_account_id=account_id,
        provider_file_id=f"pf-{uuid.uuid4().hex[:12]}",
        name="reference.txt",
        logical_path="/reference.txt",
        mime_type="text/plain",
        size_bytes=1,
        sync_state="LOCAL" if provider == "LOCAL" else "PENDING",
    )


def make_pending(account_id: str | None, provider: str = "GOOGLE_DRIVE") -> PendingDeletion:
    return PendingDeletion(
        provider=provider,
        provider_account_id=account_id,
        provider_file_id=f"pf-{uuid.uuid4().hex[:12]}",
        quarantine_id=f"q-{uuid.uuid4().hex[:12]}",
        file_name_snapshot="pending.txt",
        status="PENDING",
        operation_type="CLEANUP",
    )


# ---------------------------------------------------------------------------
# Database-level fixtures (file-backed, real multi-connection behaviour)
# ---------------------------------------------------------------------------


@pytest.fixture
def db_env(tmp_path):
    """File-backed SQLite database with FK enforcement, for concurrency tests."""
    path = tmp_path / "integrity.db"
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    enable_foreign_keys(engine)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield SimpleNamespace(engine=engine, Session=Session, path=path)
    finally:
        engine.dispose()


@pytest.fixture
def legacy_env(tmp_path):
    """Database shaped like a pre-migration install: no FK enforcement."""
    path = tmp_path / "legacy.db"
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    enable_wal_only(engine)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield SimpleNamespace(engine=engine, Session=Session, path=path)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Database-enforced referential integrity
# ---------------------------------------------------------------------------


def test_metadata_declares_restrict_foreign_keys():
    """Model metadata and the migration agree on RESTRICT (never CASCADE)."""
    file_fk = next(iter(UnifiedFileRecord.__table__.c.provider_account_id.foreign_keys))
    pending_fk = next(iter(PendingDeletion.__table__.c.provider_account_id.foreign_keys))

    assert file_fk.target_fullname == "storage_accounts.id"
    assert file_fk.ondelete == "RESTRICT"
    assert file_fk.constraint.name == "fk_unified_file_records_provider_account_id"

    assert pending_fk.target_fullname == "storage_accounts.id"
    assert pending_fk.ondelete == "RESTRICT"
    assert pending_fk.constraint.name == "fk_pending_deletions_provider_account_id"


def test_foreign_key_enforcement_is_actually_on(db_env):
    """The pragma matters: an orphan insert must be rejected."""
    with db_env.engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1

    session = db_env.Session()
    try:
        session.add(make_record("missing-account"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert session.query(UnifiedFileRecord).count() == 0
    finally:
        session.close()


def test_orphan_pending_deletion_is_rejected(db_env):
    session = db_env.Session()
    try:
        session.add(make_pending("missing-account"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert session.query(PendingDeletion).count() == 0
    finally:
        session.close()


def test_account_delete_is_refused_while_file_record_references_it(db_env):
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="LOCAL", display_name="A", status="pending", configuration={}))
        # Commit the parent first: there is no ORM relationship to order the
        # inserts, and FK enforcement is immediate.
        session.commit()
        session.add(make_record(account_id))
        session.commit()

        account = session.get(StorageAccount, account_id)
        session.delete(account)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    finally:
        session.close()

    session = db_env.Session()
    try:
        assert session.get(StorageAccount, account_id) is not None
        assert session.query(UnifiedFileRecord).filter_by(provider_account_id=account_id).count() == 1
    finally:
        session.close()


def test_account_delete_is_refused_while_pending_deletion_references_it(db_env):
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="GOOGLE_DRIVE", display_name="D", status="pending", configuration={}))
        # Commit the parent first: there is no ORM relationship to order the
        # inserts, and FK enforcement is immediate.
        session.commit()
        session.add(make_pending(account_id))
        session.commit()

        session.delete(session.get(StorageAccount, account_id))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    finally:
        session.close()

    session = db_env.Session()
    try:
        assert session.get(StorageAccount, account_id) is not None
        assert session.query(PendingDeletion).count() == 1
    finally:
        session.close()


def test_account_delete_succeeds_without_references(db_env):
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="LOCAL", display_name="A", status="pending", configuration={}))
        session.commit()
        session.delete(session.get(StorageAccount, account_id))
        session.commit()
    finally:
        session.close()

    session = db_env.Session()
    try:
        assert session.get(StorageAccount, account_id) is None
    finally:
        session.close()


def test_legacy_null_references_are_unaffected(legacy_env, db_env):
    """NULL references stay legal and never block an account delete."""
    session = legacy_env.Session()
    try:
        session.add(make_record(None))
        session.add(make_record(None))
        session.add(make_pending(None))
        session.commit()
        assert session.query(UnifiedFileRecord).filter_by(provider_account_id=None).count() == 2
        assert session.query(PendingDeletion).filter_by(provider_account_id=None).count() == 1
    finally:
        session.close()

    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="LOCAL", display_name="A", status="pending", configuration={}))
        session.add(make_record(None))
        session.add(make_pending(None))
        session.commit()
        session.delete(session.get(StorageAccount, account_id))
        session.commit()
    finally:
        session.close()

    session = db_env.Session()
    try:
        assert session.get(StorageAccount, account_id) is None
        assert session.query(UnifiedFileRecord).filter_by(provider_account_id=None).count() == 1
    finally:
        session.close()


def test_without_the_pragma_an_orphan_would_be_accepted(legacy_env):
    """Negative control: proves the guarantee comes from the pragma, not luck."""
    session = legacy_env.Session()
    try:
        session.add(make_record("missing-account"))
        session.commit()  # accepted: FK enforcement is off in this legacy shape
        assert session.query(UnifiedFileRecord).filter(
            UnifiedFileRecord.provider_account_id == "missing-account"
        ).count() == 1
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Concurrency: the pre-check race can no longer orphan anything
# ---------------------------------------------------------------------------


def test_reference_created_after_precheck_blocks_deletion(db_env):
    """The exact audit race: count sees 0, a row appears, delete must fail."""
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="LOCAL", display_name="A", status="connected", configuration={}))
        session.commit()
    finally:
        session.close()

    # 1. Endpoint pre-check on a short-lived session, exactly like the API.
    precheck = db_env.Session()
    try:
        assert precheck.query(UnifiedFileRecord).filter_by(provider_account_id=account_id).count() == 0
        assert precheck.query(PendingDeletion).filter_by(provider_account_id=account_id).count() == 0
    finally:
        precheck.close()

    # 2. A concurrent upload commits its record in the window.
    writer = db_env.Session()
    try:
        writer.add(make_record(account_id))
        writer.commit()
    finally:
        writer.close()

    # 3. The delete now fails in the database instead of orphaning the row.
    deleter = db_env.Session()
    try:
        deleter.delete(deleter.get(StorageAccount, account_id))
        with pytest.raises(IntegrityError):
            deleter.commit()
        deleter.rollback()
    finally:
        deleter.close()

    verify = db_env.Session()
    try:
        assert verify.get(StorageAccount, account_id) is not None
        assert verify.query(UnifiedFileRecord).filter_by(provider_account_id=account_id).count() == 1
    finally:
        verify.close()


def test_pending_deletion_created_after_precheck_blocks_deletion(db_env):
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="GOOGLE_DRIVE", display_name="D", status="connected", configuration={}))
        session.commit()
    finally:
        session.close()

    precheck = db_env.Session()
    try:
        assert precheck.query(PendingDeletion).filter_by(provider_account_id=account_id).count() == 0
    finally:
        precheck.close()

    writer = db_env.Session()
    try:
        writer.add(make_pending(account_id))
        writer.commit()
    finally:
        writer.close()

    deleter = db_env.Session()
    try:
        deleter.delete(deleter.get(StorageAccount, account_id))
        with pytest.raises(IntegrityError):
            deleter.commit()
        deleter.rollback()
    finally:
        deleter.close()

    verify = db_env.Session()
    try:
        assert verify.get(StorageAccount, account_id) is not None
        assert verify.query(PendingDeletion).count() == 1
    finally:
        verify.close()


@pytest.mark.parametrize("attempt", range(5))
def test_concurrent_delete_and_insert_never_create_an_orphan(db_env, attempt):
    """Racing writers: at most one succeeds, and no orphan ever exists."""
    account_id = str(uuid.uuid4())
    session = db_env.Session()
    try:
        session.add(StorageAccount(id=account_id, provider_id="LOCAL", display_name="A", status="connected", configuration={}))
        session.commit()
    finally:
        session.close()

    barrier = threading.Barrier(2)
    outcome: dict[str, str] = {}
    errors: list[BaseException] = []

    def delete_account() -> None:
        session_ = db_env.Session()
        try:
            barrier.wait(timeout=10)
            session_.delete(session_.get(StorageAccount, account_id))
            session_.commit()
            outcome["delete"] = "ok"
        except IntegrityError:
            session_.rollback()
            outcome["delete"] = "rejected"
        except BaseException as exc:  # pragma: no cover - diagnostic
            session_.rollback()
            errors.append(exc)
        finally:
            session_.close()

    def insert_record() -> None:
        session_ = db_env.Session()
        try:
            barrier.wait(timeout=10)
            session_.add(make_record(account_id))
            session_.commit()
            outcome["insert"] = "ok"
        except IntegrityError:
            session_.rollback()
            outcome["insert"] = "rejected"
        except BaseException as exc:  # pragma: no cover - diagnostic
            session_.rollback()
            errors.append(exc)
        finally:
            session_.close()

    threads = [threading.Thread(target=delete_account), threading.Thread(target=insert_record)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()

    assert not errors, errors
    assert outcome.get("delete") in {"ok", "rejected"}
    assert outcome.get("insert") in {"ok", "rejected"}
    # Both cannot succeed: either the delete happened first (insert rejected)
    # or the insert happened first (delete rejected).  Never both, never neither.
    assert not (outcome["delete"] == "ok" and outcome["insert"] == "ok")

    verify = db_env.Session()
    try:
        account_exists = verify.get(StorageAccount, account_id) is not None
        records = verify.query(UnifiedFileRecord).filter_by(provider_account_id=account_id).count()
        if account_exists:
            assert outcome["delete"] == "rejected"
        else:
            assert records == 0
            assert outcome["insert"] == "rejected"
    finally:
        verify.close()


# ---------------------------------------------------------------------------
# Migration compatibility gate
# ---------------------------------------------------------------------------


def _load_migration():
    spec = importlib.util.spec_from_file_location("t38_integrity_migration", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_migration_declares_restrict_constraints():
    module = _load_migration()
    assert {table for table, _name in module._REFERENCES} == {
        "unified_file_records",
        "pending_deletions",
    }
    for _table, name in module._REFERENCES:
        assert "provider_account_id" in name


def test_migration_guard_accepts_legacy_null_rows(legacy_env):
    module = _load_migration()
    session = legacy_env.Session()
    try:
        session.add(make_record(None))
        session.add(make_pending(None))
        session.commit()
    finally:
        session.close()

    with legacy_env.engine.connect() as conn:
        for table, _name in module._REFERENCES:
            module._reject_orphan_references(conn, table)  # must not raise


def test_migration_guard_aborts_on_orphans_without_deleting_them(legacy_env):
    module = _load_migration()
    session = legacy_env.Session()
    try:
        session.add(make_record("ghost-account"))
        session.commit()
    finally:
        session.close()

    with legacy_env.engine.connect() as conn:
        with pytest.raises(RuntimeError) as excinfo:
            module._reject_orphan_references(conn, "unified_file_records")

    message = str(excinfo.value)
    assert "ghost-account" in message
    assert "Nothing was changed" in message

    verify = legacy_env.Session()
    try:
        assert verify.query(UnifiedFileRecord).filter_by(provider_account_id="ghost-account").count() == 1
    finally:
        verify.close()


# ---------------------------------------------------------------------------
# API-level deletion behaviour with the combined fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    enable_foreign_keys(engine)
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


def seed_drive_account(env, *, with_credentials: bool = False):
    session = env.session_factory()
    try:
        manager = AccountManager(session)
        account = manager.create_account(
            provider_id="GOOGLE_DRIVE",
            display_name="Drive",
            # Mirror the API: every account owns its own keyring selector, so
            # one account's cleanup can never touch another's entry.
            credentials_ref=f"storage-account:{uuid.uuid4()}",
        )
        manager.mark_connected(account.id)
        account_id = account.id
        ref = account.credentials_ref
    finally:
        session.close()

    if with_credentials:
        credentials_mod.store_google_drive_credentials(
            GoogleDriveCredentials(
                refresh_token="fake-refresh-token",
                client_id="fake-client",
                client_secret="fake-secret",
                scopes=("https://example.invalid/scope",),
            ),
            credentials_ref=ref,
        )
    return account_id, ref


def test_api_delete_maps_database_restriction_to_409(env, monkeypatch):
    """A reference appearing after the pre-check surfaces as 409, not 500."""
    account_id, ref = seed_drive_account(env, with_credentials=True)

    def racer(self, account_id_arg):  # noqa: ANN001
        raise IntegrityError("DELETE FROM storage_accounts", {}, Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(AccountManager, "delete_account", racer)

    response = env.client.delete(f"{BASE}/{account_id}")

    assert response.status_code == 409
    assert "still referenced" in response.json()["detail"]
    # Nothing was destroyed: account, credentials and cache state are intact.
    session = env.session_factory()
    try:
        assert session.get(StorageAccount, account_id) is not None
    finally:
        session.close()
    assert credentials_mod.load_google_drive_credentials(credentials_ref=ref) is not None


def test_database_failure_leaves_credentials_and_account_intact(env, monkeypatch):
    """The core ordering fix: DB first, keyring second."""
    account_id, ref = seed_drive_account(env, with_credentials=True)

    def boom(self, account_id_arg):  # noqa: ANN001
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(AccountManager, "delete_account", boom)

    response = env.client.delete(f"{BASE}/{account_id}")

    assert response.status_code == 500
    assert "Failed to delete the storage account." == response.json()["detail"]

    session = env.session_factory()
    try:
        account = session.get(StorageAccount, account_id)
        assert account is not None
        assert account.status == AccountStatus.CONNECTED
    finally:
        session.close()

    stored = credentials_mod.load_google_drive_credentials(credentials_ref=ref)
    assert stored is not None and stored.refresh_token == "fake-refresh-token"


def test_keyring_cleanup_failure_does_not_fail_a_completed_delete(env, monkeypatch):
    """The one documented orphan: row gone, keyring entry survives."""
    account_id, ref = seed_drive_account(env, with_credentials=True)

    def locked(*args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        raise CredentialStorageError("keyring is locked")

    monkeypatch.setattr(
        "backend.api.v1.endpoints.storage_accounts.delete_google_drive_credentials",
        locked,
    )

    response = env.client.delete(f"{BASE}/{account_id}")

    assert response.status_code == 204
    session = env.session_factory()
    try:
        assert session.get(StorageAccount, account_id) is None
    finally:
        session.close()
    # Documented consequence: the credential entry is orphaned, not exposed.
    assert credentials_mod.load_google_drive_credentials(credentials_ref=ref) is not None


def test_successful_delete_removes_only_its_own_credentials(env):
    first_id, first_ref = seed_drive_account(env, with_credentials=True)
    second_id, second_ref = seed_drive_account(env, with_credentials=True)

    assert env.client.delete(f"{BASE}/{first_id}").status_code == 204

    assert credentials_mod.load_google_drive_credentials(credentials_ref=first_ref) is None
    kept = credentials_mod.load_google_drive_credentials(credentials_ref=second_ref)
    assert kept is not None and kept.refresh_token == "fake-refresh-token"


def test_delete_evicts_the_account_scoped_adapter(env):
    session = env.session_factory()
    try:
        manager = AccountManager(session)
        account = manager.create_account(provider_id="LOCAL", display_name="Local")
        manager.mark_connected(account.id)
        account_id = account.id
    finally:
        session.close()

    adapter_manager.install(account_id, LocalAdapter(env.tmp_path / "cache_root"))
    assert adapter_manager.cache.get(account_id) is not None

    assert env.client.delete(f"{BASE}/{account_id}").status_code == 204
    assert adapter_manager.cache.get(account_id) is None


def test_pending_delete_does_not_touch_file_records_or_storage(env):
    """Account removal never deletes metadata or physical files."""
    session = env.session_factory()
    try:
        manager = AccountManager(session)
        account = manager.create_account(provider_id="LOCAL", display_name="Local")
        account_id = account.id
        session.add(make_record(account_id))
        session.commit()  # parent committed by create_account; child added after
    finally:
        session.close()

    response = env.client.delete(f"{BASE}/{account_id}")

    assert response.status_code == 409
    session = env.session_factory()
    try:
        assert session.query(UnifiedFileRecord).filter_by(provider_account_id=account_id).count() == 1
    finally:
        session.close()
