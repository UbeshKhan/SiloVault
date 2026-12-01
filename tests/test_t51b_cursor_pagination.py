"""Focused tests for T5.1b: optional keyset/cursor pagination on GET /files.

Cursor mode is additive and opt-in (``pagination=cursor``); offset pagination
stays the default and its SQL is unchanged.  These tests pin the contract:

* first cursor page (no cursor supplied), subsequent pages, terminal page;
* equal timestamps and the ``id`` tie-break - no duplicates, no gaps;
* a full walk over a stable dataset returns every row exactly once;
* invalid, tampered, foreign-filter, offset-conflicting and mode-conflicting
  cursors are rejected with 422;
* filters work in cursor mode;
* inserts and deletes between page requests behave as documented;
* offset mode and the response shape are unchanged.

Every test uses an isolated in-memory database.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.models.unified_file import UnifiedFileRecord
from backend.services.file_cursor import encode_cursor

BASE_TIME = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def client():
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
    file_id,
    name=None,
    provider="LOCAL",
    provider_account_id=None,
    category=None,
    sync_state="PENDING",
    created_at=None,
):
    record = UnifiedFileRecord(
        id=file_id,
        provider=provider,
        provider_account_id=provider_account_id,
        provider_file_id=f"{provider.lower()}_{file_id}",
        name=name or f"{file_id}.txt",
        logical_path=f"/{name or file_id}.txt",
        mime_type="text/plain",
        size_bytes=10,
        category=category,
        sync_state=sync_state,
        created_at=created_at or BASE_TIME,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def _walk(client, params, limit=2, max_pages=50):
    """Follow next_cursor from the first cursor page until it is exhausted."""
    seen = []
    pages = []
    cursor = None
    for _ in range(max_pages):
        query = dict(params)
        query.update({"limit": limit, "pagination": "cursor"})
        if cursor is not None:
            query["cursor"] = cursor
        response = client.get("/api/v1/files", params=query)
        assert response.status_code == 200, response.text
        payload = response.json()
        pages.append([item["id"] for item in payload["items"]])
        seen.extend(item["id"] for item in payload["items"])
        cursor = payload["next_cursor"]
        if cursor is None:
            break
    return seen, pages


# ---------------------------------------------------------------------------
# Basic page flow
# ---------------------------------------------------------------------------

def test_first_cursor_page_needs_no_cursor(client):
    """pagination=cursor with no cursor returns the first page plus a cursor."""
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(5):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    payload = http.get(
        "/api/v1/files", params={"limit": 2, "pagination": "cursor"}
    ).json()
    assert [i["id"] for i in payload["items"]] == ["file_4", "file_3"]
    assert payload["next_cursor"] is not None
    assert payload["total"] == 5
    assert payload["offset"] == 0


def test_subsequent_cursor_pages_walk_the_dataset(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(5):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    first = http.get(
        "/api/v1/files", params={"limit": 2, "pagination": "cursor"}
    ).json()
    second = http.get(
        "/api/v1/files",
        params={
            "limit": 2,
            "pagination": "cursor",
            "cursor": first["next_cursor"],
        },
    ).json()
    assert [i["id"] for i in second["items"]] == ["file_2", "file_1"]

    third = http.get(
        "/api/v1/files",
        params={
            "limit": 2,
            "pagination": "cursor",
            "cursor": second["next_cursor"],
        },
    ).json()
    assert [i["id"] for i in third["items"]] == ["file_0"]
    assert third["next_cursor"] is None


def test_terminal_page_returns_null_cursor(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_a", created_at=BASE_TIME)
        _seed(session, file_id="file_b", created_at=BASE_TIME + timedelta(minutes=1))
    finally:
        session.close()

    payload = http.get(
        "/api/v1/files", params={"limit": 5, "pagination": "cursor"}
    ).json()
    assert [i["id"] for i in payload["items"]] == ["file_b", "file_a"]
    assert payload["next_cursor"] is None


# ---------------------------------------------------------------------------
# Ordering: equal timestamps and the id tie-break
# ---------------------------------------------------------------------------

def test_equal_timestamps_paginate_without_gaps_or_duplicates(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for file_id in ("file_a", "file_b", "file_c", "file_d", "file_e"):
            _seed(session, file_id=file_id, created_at=BASE_TIME)
    finally:
        session.close()

    seen, pages = _walk(http, {}, limit=2)
    assert seen == ["file_e", "file_d", "file_c", "file_b", "file_a"]
    assert pages == [["file_e", "file_d"], ["file_c", "file_b"], ["file_a"]]
    assert len(seen) == len(set(seen)) == 5


def test_id_tie_break_is_descending_and_deterministic(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        # Insert in a deliberately non-sorted order.
        for file_id in ("file_m", "file_a", "file_z"):
            _seed(session, file_id=file_id, created_at=BASE_TIME)
    finally:
        session.close()

    cursor = encode_cursor(BASE_TIME, "file_z")
    payload = http.get(
        "/api/v1/files",
        params={"cursor": cursor, "limit": 10, "pagination": "cursor"},
    ).json()
    assert [i["id"] for i in payload["items"]] == ["file_m", "file_a"]


# ---------------------------------------------------------------------------
# Completeness over a stable dataset
# ---------------------------------------------------------------------------

def test_full_walk_returns_every_record_exactly_once(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(11):
            _seed(
                session,
                file_id=f"file_{offset:02d}",
                created_at=BASE_TIME + timedelta(seconds=offset // 3),
            )
    finally:
        session.close()

    seen, pages = _walk(http, {}, limit=3)
    assert len(seen) == 11
    assert len(set(seen)) == 11
    assert [len(p) for p in pages] == [3, 3, 3, 2]


def test_cursor_on_empty_result_returns_empty_page(client):
    http, _ = client
    cursor = encode_cursor(BASE_TIME, "file_nonexistent")
    payload = http.get(
        "/api/v1/files",
        params={"cursor": cursor, "limit": 10, "pagination": "cursor"},
    ).json()
    assert payload["items"] == []
    assert payload["total"] == 0
    assert payload["next_cursor"] is None


# ---------------------------------------------------------------------------
# Invalid / tampered / mismatched cursors
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_cursor",
    [
        "not-a-cursor",
        "!!!!",
        "",
        "eyJ2IjoyfQ",  # {"v":2} - unsupported version
    ],
)
def test_invalid_cursors_are_rejected(client, bad_cursor):
    http, _ = client
    response = http.get(
        "/api/v1/files",
        params={"cursor": bad_cursor, "pagination": "cursor"},
    )
    assert response.status_code == 422
    assert "cursor" in response.json()["detail"].lower()


def test_tampered_cursor_is_rejected(client):
    http, _ = client
    good = encode_cursor(BASE_TIME, "file_abc")
    tampered = ("A" if good[0] != "A" else "B") + good[1:]
    response = http.get(
        "/api/v1/files",
        params={"cursor": tampered, "pagination": "cursor"},
    )
    assert response.status_code == 422


def test_cursor_is_bound_to_its_filters(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_a", provider="LOCAL", category="Work")
        _seed(session, file_id="file_b", provider="LOCAL", category="Work")
    finally:
        session.close()

    cursor = encode_cursor(BASE_TIME, "file_b", provider="LOCAL", category="Work")
    ok = http.get(
        "/api/v1/files",
        params={
            "cursor": cursor,
            "pagination": "cursor",
            "provider": "LOCAL",
            "category": "Work",
        },
    )
    assert ok.status_code == 200

    mismatch = http.get(
        "/api/v1/files",
        params={
            "cursor": cursor,
            "pagination": "cursor",
            "provider": "LOCAL",
            "category": "Personal",
        },
    )
    assert mismatch.status_code == 422
    assert "filter" in mismatch.json()["detail"].lower()


def test_cursor_with_nonzero_offset_is_rejected(client):
    http, _ = client
    cursor = encode_cursor(BASE_TIME, "file_abc")
    response = http.get(
        "/api/v1/files",
        params={"cursor": cursor, "pagination": "cursor", "offset": 10},
    )
    assert response.status_code == 422
    assert "offset" in response.json()["detail"].lower()


def test_cursor_without_cursor_mode_is_rejected(client):
    """A stray cursor must not silently switch an offset client into keyset mode."""
    http, _ = client
    cursor = encode_cursor(BASE_TIME, "file_abc")
    response = http.get("/api/v1/files", params={"cursor": cursor})
    assert response.status_code == 422
    assert "pagination" in response.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------

def test_filters_work_in_cursor_mode(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_a", provider="LOCAL", category="Work",
              sync_state="PENDING", created_at=BASE_TIME)
        _seed(session, file_id="file_b", provider="LOCAL", category="Work",
              sync_state="PENDING", created_at=BASE_TIME + timedelta(minutes=1))
        _seed(session, file_id="file_c", provider="DROPBOX",
              provider_account_id="db_1", category="Personal",
              sync_state="COMPLETED", created_at=BASE_TIME + timedelta(minutes=2))
    finally:
        session.close()

    payload = http.get(
        "/api/v1/files",
        params={
            "pagination": "cursor",
            "provider": "LOCAL",
            "category": "Work",
            "sync_state": "PENDING",
            "limit": 10,
        },
    ).json()
    assert [i["id"] for i in payload["items"]] == ["file_b", "file_a"]
    assert payload["total"] == 2


# ---------------------------------------------------------------------------
# Concurrency semantics (documented behaviour)
# ---------------------------------------------------------------------------

def test_insertion_between_requests_does_not_duplicate_or_backfill(client):
    """A newer row inserted after page 1 must not appear on page 2."""
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(4):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    page1 = http.get(
        "/api/v1/files", params={"limit": 2, "pagination": "cursor"}
    ).json()
    assert [i["id"] for i in page1["items"]] == ["file_3", "file_2"]

    session = sessionmaker(bind=engine)()
    try:
        _seed(
            session,
            file_id="file_new",
            created_at=BASE_TIME + timedelta(minutes=99),
        )
    finally:
        session.close()

    page2 = http.get(
        "/api/v1/files",
        params={
            "limit": 2,
            "pagination": "cursor",
            "cursor": page1["next_cursor"],
        },
    ).json()
    assert [i["id"] for i in page2["items"]] == ["file_1", "file_0"]
    assert "file_new" not in [i["id"] for i in page2["items"]]
    # total is a dataset count, not a page count.
    assert page2["total"] == 5


def test_deletion_between_requests_is_safe(client):
    """Deleting an unseen row still yields a correct, gap-free continuation."""
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(5):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    page1 = http.get(
        "/api/v1/files", params={"limit": 2, "pagination": "cursor"}
    ).json()
    assert [i["id"] for i in page1["items"]] == ["file_4", "file_3"]

    session = sessionmaker(bind=engine)()
    try:
        session.delete(session.get(UnifiedFileRecord, "file_2"))
        session.commit()
    finally:
        session.close()

    page2 = http.get(
        "/api/v1/files",
        params={
            "limit": 2,
            "pagination": "cursor",
            "cursor": page1["next_cursor"],
        },
    ).json()
    assert [i["id"] for i in page2["items"]] == ["file_1", "file_0"]


def test_deleting_the_cursor_row_does_not_break_pagination(client):
    """The predicate is by value, so a deleted boundary row still works."""
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(4):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    page1 = http.get(
        "/api/v1/files", params={"limit": 2, "pagination": "cursor"}
    ).json()
    boundary_id = page1["items"][-1]["id"]

    session = sessionmaker(bind=engine)()
    try:
        session.delete(session.get(UnifiedFileRecord, boundary_id))
        session.commit()
    finally:
        session.close()

    page2 = http.get(
        "/api/v1/files",
        params={
            "limit": 2,
            "pagination": "cursor",
            "cursor": page1["next_cursor"],
        },
    ).json()
    assert [i["id"] for i in page2["items"]] == ["file_1", "file_0"]


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------

def test_offset_mode_is_unchanged_and_never_returns_a_cursor(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(6):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(minutes=offset),
            )
    finally:
        session.close()

    first = http.get("/api/v1/files", params={"limit": 2, "offset": 0}).json()
    second = http.get("/api/v1/files", params={"limit": 2, "offset": 2}).json()
    assert [i["id"] for i in first["items"]] == ["file_5", "file_4"]
    assert [i["id"] for i in second["items"]] == ["file_3", "file_2"]
    assert first["next_cursor"] is None
    assert second["next_cursor"] is None
    assert first["offset"] == 0 and second["offset"] == 2
    assert first["total"] == 6


def test_response_shape_remains_compatible(client):
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        _seed(session, file_id="file_a")
    finally:
        session.close()

    payload = http.get("/api/v1/files").json()
    assert set(payload) == {"items", "total", "limit", "offset", "next_cursor"}
    assert payload["limit"] == 50
    assert payload["offset"] == 0
    item = payload["items"][0]
    for field in (
        "id",
        "provider",
        "provider_account_id",
        "provider_file_id",
        "name",
        "logical_path",
        "mime_type",
        "size_bytes",
        "sha256",
        "category",
        "tags",
        "sync_state",
        "created_at",
        "updated_at",
    ):
        assert field in item

    # Validation rules unchanged in both modes.
    assert http.get("/api/v1/files", params={"limit": 0}).status_code == 422
    assert http.get("/api/v1/files", params={"offset": -1}).status_code == 422
    assert (
        http.get("/api/v1/files", params={"pagination": "nonsense"}).status_code
        == 422
    )


def test_offset_pagination_still_reaches_deep_rows(client):
    """Offset mode keeps working unchanged alongside cursor mode."""
    http, engine = client
    session = sessionmaker(bind=engine)()
    try:
        for offset in range(9):
            _seed(
                session,
                file_id=f"file_{offset}",
                created_at=BASE_TIME + timedelta(seconds=offset),
            )
    finally:
        session.close()

    page = http.get("/api/v1/files", params={"limit": 3, "offset": 6}).json()
    assert [i["id"] for i in page["items"]] == ["file_2", "file_1", "file_0"]
    assert page["next_cursor"] is None
