"""Focused tests for T5.1a: the composite file-listing index.

Covers the schema change (``ix_unified_file_records_created_at_id`` on
``unified_file_records(created_at, id)``) and confirms the observable listing
behaviour did not change:

* the migration creates exactly the intended index, with the intended column
  order, and drops only that index on downgrade;
* ``GET /api/v1/files`` still orders by ``created_at DESC, id DESC``;
* rows sharing a timestamp are ordered deterministically by ``id`` across page
  boundaries;
* the provider/category/sync_state filters and limit/offset paging behave as
  before;
* the migrated database passes SQLite's integrity checks.

Every test uses an isolated temporary or in-memory database; the development and
production databases are never opened.
"""

import os
from datetime import datetime, timezone
from importlib import reload
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.models.unified_file import UnifiedFileRecord

REPO_ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

INDEX_NAME = "ix_unified_file_records_created_at_id"
PREVIOUS_HEAD = "c3d8a71f4e29"
NEW_HEAD = "e4b1a7c93d20"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run_alembic_cmd(db_path: Path, cmd: str, extra_args: list[str] | None = None) -> None:
    """Run an Alembic command against *db_path* via a DATABASE_PATH override."""
    import backend.config as config_module

    os.environ["DATABASE_PATH"] = str(db_path)
    try:
        reload(config_module)
        from alembic.config import Config
        from alembic import command

        cfg = Config(str(ALEMBIC_INI))
        getattr(command, cmd)(cfg, *(extra_args or []))
    finally:
        os.environ.pop("DATABASE_PATH", None)
        reload(config_module)


def _engine_for(db_path: Path) -> sa.engine.Engine:
    return sa.create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )


def _index_columns(conn: sa.Connection, index_name: str) -> list[str]:
    """Return the indexed column names in index-definition order."""
    rows = conn.connection.driver_connection.execute(
        f"PRAGMA index_info('{index_name}')"
    ).fetchall()
    return [row[2] for row in sorted(rows, key=lambda r: r[0])]


def _index_exists(conn: sa.Connection, index_name: str) -> bool:
    row = conn.execute(
        sa.text("SELECT name FROM sqlite_master WHERE type='index' AND name=:n"),
        {"n": index_name},
    ).fetchone()
    return row is not None


@pytest.fixture
def temp_db(tmp_path):
    """A unique temporary SQLite file per test."""
    return tmp_path / "t51a_silo_vault.db"


@pytest.fixture
def listing_client():
    """TestClient bound to an isolated in-memory database built from the model.

    ``create_all`` uses ``Base.metadata``, so the model's index declaration is
    what the endpoint sees here.
    """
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
        yield TestClient(app), engine
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _seed(
    session,
    *,
    file_id=None,
    name="doc.pdf",
    provider="LOCAL",
    provider_account_id=None,
    provider_file_id=None,
    category=None,
    sync_state="PENDING",
    created_at=None,
):
    record = UnifiedFileRecord(
        **({"id": file_id} if file_id else {}),
        provider=provider,
        provider_account_id=provider_account_id,
        provider_file_id=provider_file_id or f"{provider.lower()}_{name}",
        name=name,
        logical_path=f"/{name}",
        mime_type="application/pdf",
        size_bytes=1024,
        category=category,
        sync_state=sync_state,
        created_at=created_at or datetime.now(timezone.utc),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


# ---------------------------------------------------------------------------
# Schema: the migration
# ---------------------------------------------------------------------------

def test_migration_creates_listing_order_index(temp_db):
    """Upgrading to head must create the composite listing index."""
    _run_alembic_cmd(temp_db, "upgrade", ["head"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            assert _index_exists(conn, INDEX_NAME)
            rev = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == NEW_HEAD
    finally:
        engine.dispose()


def test_migration_index_has_created_at_then_id(temp_db):
    """Column order must be (created_at, id); it is part of the ordering contract."""
    _run_alembic_cmd(temp_db, "upgrade", ["head"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            assert _index_columns(conn, INDEX_NAME) == ["created_at", "id"]
    finally:
        engine.dispose()


def test_migration_index_is_not_unique(temp_db):
    """Two rows may share a timestamp; the index must not be UNIQUE."""
    _run_alembic_cmd(temp_db, "upgrade", ["head"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            row = conn.execute(
                sa.text("SELECT sql FROM sqlite_master WHERE type='index' AND name=:n"),
                {"n": INDEX_NAME},
            ).fetchone()
            assert row is not None
            assert "UNIQUE" not in row[0].upper()
            assert "created_at, id" in row[0]
    finally:
        engine.dispose()


def test_model_metadata_declares_listing_index():
    """The ORM model must declare the index so create_all() databases match."""
    table = Base.metadata.tables["unified_file_records"]
    matches = [
        idx for idx in table.indexes
        if idx.name == INDEX_NAME
    ]
    assert len(matches) == 1
    assert [c.name for c in matches[0].columns] == ["created_at", "id"]
    assert matches[0].unique is not True


def test_downgrade_drops_only_the_new_index(temp_db):
    """Downgrade must remove this index, restore the previous head, keep the rest."""
    _run_alembic_cmd(temp_db, "upgrade", ["head"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            before = {
                i["name"] for i in sa.inspect(conn).get_indexes("unified_file_records")
            }
    finally:
        engine.dispose()

    _run_alembic_cmd(temp_db, "downgrade", ["-1"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            assert not _index_exists(conn, INDEX_NAME)
            rev = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == PREVIOUS_HEAD
            after = {
                i["name"] for i in sa.inspect(conn).get_indexes("unified_file_records")
            }
            # Every other index survives the downgrade untouched.
            assert after == before - {INDEX_NAME}
    finally:
        engine.dispose()

    # And the migration is re-appliable.
    _run_alembic_cmd(temp_db, "upgrade", ["head"])
    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            assert _index_exists(conn, INDEX_NAME)
    finally:
        engine.dispose()


def test_migrated_database_passes_integrity_checks(temp_db):
    """The index must not disturb SQLite's integrity or foreign-key checks."""
    _run_alembic_cmd(temp_db, "upgrade", ["head"])

    engine = _engine_for(temp_db)
    try:
        with engine.connect() as conn:
            assert conn.execute(sa.text("PRAGMA integrity_check")).scalar() == "ok"
            assert conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall() == []
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Behaviour: ordering, tie-break, filters, pagination
# ---------------------------------------------------------------------------

def test_listing_order_is_created_at_desc_then_id_desc(listing_client):
    """Ordering must remain exactly ``created_at DESC, id DESC``."""
    client, engine = listing_client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_old", name="old.txt",
              created_at=datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc))
        _seed(session, file_id="file_mid", name="mid.txt",
              created_at=datetime(2026, 1, 2, 8, 0, 0, tzinfo=timezone.utc))
        _seed(session, file_id="file_new", name="new.txt",
              created_at=datetime(2026, 1, 3, 8, 0, 0, tzinfo=timezone.utc))
    finally:
        session.close()

    payload = client.get("/api/v1/files", params={"limit": 50}).json()
    assert [item["id"] for item in payload["items"]] == [
        "file_new",
        "file_mid",
        "file_old",
    ]


def test_equal_timestamps_are_ordered_by_id_desc(listing_client):
    """Rows sharing created_at must be ordered by id DESC, with no page gaps."""
    client, engine = listing_client
    stamp = datetime(2026, 2, 1, 12, 0, 0, tzinfo=timezone.utc)
    session = sessionmaker(bind=engine)()
    try:
        for file_id in ("file_a", "file_c", "file_b"):
            _seed(session, file_id=file_id, name=f"{file_id}.txt", created_at=stamp)
    finally:
        session.close()

    payload = client.get("/api/v1/files", params={"limit": 50}).json()
    assert [item["id"] for item in payload["items"]] == [
        "file_c",
        "file_b",
        "file_a",
    ]

    # The same total order must hold across page boundaries.
    first = client.get("/api/v1/files", params={"limit": 2, "offset": 0}).json()
    second = client.get("/api/v1/files", params={"limit": 2, "offset": 2}).json()
    assert [i["id"] for i in first["items"]] == ["file_c", "file_b"]
    assert [i["id"] for i in second["items"]] == ["file_a"]


def test_filters_still_work_with_the_index(listing_client):
    """provider, category and sync_state filters must behave as before."""
    client, engine = listing_client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_1", name="a.txt", provider="LOCAL",
              category="Work", sync_state="PENDING")
        _seed(session, file_id="file_2", name="b.txt", provider="LOCAL",
              category="Work", sync_state="COMPLETED")
        _seed(session, file_id="file_3", name="c.txt", provider="DROPBOX",
              provider_account_id="db_1", category="Personal",
              sync_state="PENDING")
    finally:
        session.close()

    assert client.get("/api/v1/files", params={"provider": "LOCAL"}).json()["total"] == 2
    assert client.get("/api/v1/files", params={"category": "Work"}).json()["total"] == 2
    assert client.get("/api/v1/files", params={"sync_state": "PENDING"}).json()["total"] == 2

    combined = client.get(
        "/api/v1/files",
        params={"provider": "LOCAL", "category": "Work", "sync_state": "PENDING"},
    ).json()
    assert combined["total"] == 1
    assert combined["items"][0]["id"] == "file_1"

    # Filters do not disturb the descending order.
    local = client.get("/api/v1/files", params={"provider": "LOCAL"}).json()
    assert [i["id"] for i in local["items"]] == ["file_2", "file_1"]


def test_offset_limit_pagination_is_backward_compatible(listing_client):
    """limit/offset paging keeps its contract: same fields, disjoint pages."""
    client, engine = listing_client
    session = sessionmaker(bind=engine)()
    try:
        for i in range(7):
            _seed(
                session,
                file_id=f"file_{i}",
                name=f"f{i}.txt",
                created_at=datetime(2026, 3, 1, 12, i, 0, tzinfo=timezone.utc),
            )
    finally:
        session.close()

    page1 = client.get("/api/v1/files", params={"limit": 3, "offset": 0}).json()
    page2 = client.get("/api/v1/files", params={"limit": 3, "offset": 3}).json()
    page3 = client.get("/api/v1/files", params={"limit": 3, "offset": 6}).json()

    assert page1["limit"] == 3 and page1["offset"] == 0
    assert page1["total"] == page2["total"] == page3["total"] == 7
    assert [i["id"] for i in page1["items"]] == ["file_6", "file_5", "file_4"]
    assert [i["id"] for i in page2["items"]] == ["file_3", "file_2", "file_1"]
    assert [i["id"] for i in page3["items"]] == ["file_0"]

    ids = [i["id"] for i in page1["items"] + page2["items"] + page3["items"]]
    assert len(ids) == len(set(ids)) == 7

    # Validation contract unchanged.
    assert client.get("/api/v1/files", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/files", params={"limit": 101}).status_code == 422
    assert client.get("/api/v1/files", params={"offset": -1}).status_code == 422
