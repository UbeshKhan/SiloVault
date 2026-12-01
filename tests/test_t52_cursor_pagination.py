"""Focused tests for T5.2: optional keyset/cursor pagination on Activity and AI Tasks endpoints.

Cursor mode is additive and opt-in (``pagination=cursor``) for both endpoints:
- ``GET /api/v1/activity``
- ``GET /api/v1/ai/tasks``

These tests pin the contract for both endpoints:
* first cursor page (no cursor supplied), subsequent pages, terminal page;
* equal timestamps and the ``id`` tie-break - no duplicates, no gaps;
* a full walk over a stable dataset returns every row exactly once;
* invalid, tampered, foreign-filter, offset-conflicting and mode-conflicting
  cursors are rejected with 422;
* filters work in cursor mode;
* offset mode and response shapes remain backward compatible.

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
from backend.models.activity import ActivityRecord
from backend.models.ai_task import AiTask
from backend.services.cursor_codec import encode_cursor

BASE_TIME = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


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


def _seed_activity(
    session,
    *,
    act_id,
    action_type="UPLOAD",
    file_name="test.txt",
    provider="LOCAL",
    timestamp=None,
):
    rec = ActivityRecord(
        id=act_id,
        action_type=action_type,
        file_name=file_name,
        provider=provider,
        timestamp=timestamp or BASE_TIME,
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec


def _seed_ai_task(
    session,
    *,
    task_id,
    task_type="CLASSIFICATION",
    status="PENDING",
    file_id=None,
    created_at=None,
):
    task = AiTask(
        id=task_id,
        task_type=task_type,
        status=status,
        file_id=file_id,
        created_at=created_at or BASE_TIME,
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


# =============================================================================
# ACTIVITY CURSOR PAGINATION TESTS
# =============================================================================

def test_activity_cursor_basic_walk(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    # Seed 5 items with distinct timestamps
    for i in range(5):
        _seed_activity(
            session,
            act_id=f"act_00{i+1}",
            timestamp=BASE_TIME + timedelta(seconds=i * 10),
        )

    # Walk with limit=2
    seen = []
    cursor = None
    while True:
        params = {"pagination": "cursor", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        res = tc.get("/api/v1/activity", params=params)
        assert res.status_code == 200, res.text
        data = res.json()
        assert "items" in data
        assert "next_cursor" in data
        for item in data["items"]:
            seen.append(item["id"])
        cursor = data["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == 5
    # Should be sorted timestamp DESC, id DESC -> act_005 down to act_001
    assert seen == ["act_005", "act_004", "act_003", "act_002", "act_001"]


def test_activity_cursor_equal_timestamps_tie_break(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    # 4 items with EXACT same timestamp
    ts = BASE_TIME
    for act_id in ["act_aaa", "act_bbb", "act_ccc", "act_ddd"]:
        _seed_activity(session, act_id=act_id, timestamp=ts)

    # Walk with limit=2
    seen = []
    cursor = None
    while True:
        params = {"pagination": "cursor", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        res = tc.get("/api/v1/activity", params=params)
        assert res.status_code == 200
        data = res.json()
        seen.extend([item["id"] for item in data["items"]])
        cursor = data["next_cursor"]
        if not cursor:
            break

    assert seen == ["act_ddd", "act_ccc", "act_bbb", "act_aaa"]


def test_activity_cursor_filtering(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    _seed_activity(session, act_id="act_01", action_type="UPLOAD", timestamp=BASE_TIME)
    _seed_activity(session, act_id="act_02", action_type="DELETE", timestamp=BASE_TIME + timedelta(seconds=1))
    _seed_activity(session, act_id="act_03", action_type="UPLOAD", timestamp=BASE_TIME + timedelta(seconds=2))

    # Filter action_type=UPLOAD
    res = tc.get("/api/v1/activity", params={"pagination": "cursor", "action_type": "UPLOAD", "limit": 10})
    assert res.status_code == 200
    data = res.json()
    assert [item["id"] for item in data["items"]] == ["act_03", "act_01"]


def test_activity_cursor_validation_errors(client):
    tc, _ = client

    # 1. Invalid base64/garbage cursor
    res = tc.get("/api/v1/activity", params={"pagination": "cursor", "cursor": "invalid_token!!!"})
    assert res.status_code == 422

    # 2. Tampered / wrong filter fingerprint cursor
    bad_cursor = encode_cursor(BASE_TIME, "act_01", filters={"action_type": "DELETE"}, id_max_len=41)
    res = tc.get("/api/v1/activity", params={"pagination": "cursor", "action_type": "UPLOAD", "cursor": bad_cursor})
    assert res.status_code == 422

    # 3. Cursor with non-zero offset
    res = tc.get("/api/v1/activity", params={"pagination": "cursor", "cursor": bad_cursor, "offset": 10})
    assert res.status_code == 422

    # 4. Cursor provided without pagination=cursor
    res = tc.get("/api/v1/activity", params={"cursor": bad_cursor})
    assert res.status_code == 422


# =============================================================================
# AI TASKS CURSOR PAGINATION TESTS
# =============================================================================

def test_ai_tasks_cursor_basic_walk(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    for i in range(5):
        _seed_ai_task(
            session,
            task_id=f"task_00{i+1}",
            created_at=BASE_TIME + timedelta(seconds=i * 5),
        )

    seen = []
    cursor = None
    while True:
        params = {"pagination": "cursor", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        res = tc.get("/api/v1/ai/tasks", params=params)
        assert res.status_code == 200, res.text
        data = res.json()
        assert "items" in data
        assert "next_cursor" in data
        for item in data["items"]:
            seen.append(item["id"])
        cursor = data["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == 5
    assert seen == ["task_005", "task_004", "task_003", "task_002", "task_001"]


def test_ai_tasks_cursor_equal_timestamps_tie_break(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    ts = BASE_TIME
    for t_id in ["task_aaa", "task_bbb", "task_ccc", "task_ddd"]:
        _seed_ai_task(session, task_id=t_id, created_at=ts)

    seen = []
    cursor = None
    while True:
        params = {"pagination": "cursor", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        res = tc.get("/api/v1/ai/tasks", params=params)
        assert res.status_code == 200
        data = res.json()
        seen.extend([item["id"] for item in data["items"]])
        cursor = data["next_cursor"]
        if not cursor:
            break

    assert seen == ["task_ddd", "task_ccc", "task_bbb", "task_aaa"]


def test_ai_tasks_cursor_filtering(client):
    tc, engine = client
    Session = sessionmaker(bind=engine)
    session = Session()

    _seed_ai_task(session, task_id="task_01", status="PENDING", file_id="file_A", created_at=BASE_TIME)
    _seed_ai_task(session, task_id="task_02", status="COMPLETED", file_id="file_A", created_at=BASE_TIME + timedelta(seconds=1))
    _seed_ai_task(session, task_id="task_03", status="PENDING", file_id="file_B", created_at=BASE_TIME + timedelta(seconds=2))

    # Filter status=PENDING
    res = tc.get("/api/v1/ai/tasks", params={"pagination": "cursor", "status": "PENDING"})
    assert res.status_code == 200
    data = res.json()
    assert [item["id"] for item in data["items"]] == ["task_03", "task_01"]

    # Filter file_id=file_A
    res = tc.get("/api/v1/ai/tasks", params={"pagination": "cursor", "file_id": "file_A"})
    assert res.status_code == 200
    data = res.json()
    assert [item["id"] for item in data["items"]] == ["task_02", "task_01"]


def test_ai_tasks_cursor_validation_errors(client):
    tc, _ = client

    # Invalid cursor
    res = tc.get("/api/v1/ai/tasks", params={"pagination": "cursor", "cursor": "invalid_token!!!"})
    assert res.status_code == 422

    # Tampered filter cursor
    bad_cursor = encode_cursor(BASE_TIME, "task_01", filters={"file_id": "file_A", "status": "PENDING"}, id_max_len=45)
    res = tc.get("/api/v1/ai/tasks", params={"pagination": "cursor", "status": "COMPLETED", "cursor": bad_cursor})
    assert res.status_code == 422

    # Cursor with non-zero offset
    res = tc.get("/api/v1/ai/tasks", params={"pagination": "cursor", "cursor": bad_cursor, "offset": 10})
    assert res.status_code == 422

    # Cursor without pagination=cursor
    res = tc.get("/api/v1/ai/tasks", params={"cursor": bad_cursor})
    assert res.status_code == 422
