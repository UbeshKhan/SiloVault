"""Phase 4.1: content-level (SHA-256) duplicate detection for POST /uploads.

All tests use the isolated ``upload_env`` fixture (temp uploads dir +
in-memory SQLite) from :mod:`test_uploads`; the development database and
real uploads directory are never touched.
"""

import hashlib

import pytest
from sqlalchemy import text

from tests.test_uploads import _upload_file, upload_env  # noqa: F401  (registers fixture)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_re_upload_same_content_is_detected(upload_env):
    """Same file uploaded again -> HTTP 409 duplicate_content."""
    client = upload_env["client"]
    content = b"Relational Database Management System - body\n"

    first = _upload_file(client, "rdms.pdf", content)
    assert first.status_code == 200

    second = _upload_file(client, "rdms.pdf", content)
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["code"] == "duplicate_content"
    assert detail["on_conflict_hint"] == "new_copy"
    existing = detail["existing"]
    assert existing["id"] == first.json()["id"]
    assert existing["name"] == "rdms.pdf"
    assert existing["sha256"] == _sha(content)

    # The rejected duplicate must not have created a record or a file.
    listing = client.get("/api/v1/files").json()
    assert listing["total"] == 1
    user_files = [
        f for f in upload_env["uploads_dir"].iterdir() if f.name != ".quarantine"
    ]
    assert len(user_files) == 1


def test_same_filename_different_content_is_allowed(upload_env):
    """Same filename, different bytes -> HTTP 200 (names are never compared)."""
    client = upload_env["client"]

    a = _upload_file(client, "notes.txt", b"version A")
    b = _upload_file(client, "notes.txt", b"version B, different bytes")
    assert a.status_code == 200
    assert b.status_code == 200
    assert a.json()["id"] != b.json()["id"]
    assert a.json()["sha256"] != b.json()["sha256"]


def test_different_filename_same_content_is_detected(upload_env):
    """Different name, identical bytes -> HTTP 409 duplicate_content."""
    client = upload_env["client"]
    content = b"identical payload"

    first = _upload_file(client, "original.bin", content)
    assert first.status_code == 200

    renamed = _upload_file(client, "renamed_copy.bin", content)
    assert renamed.status_code == 409
    detail = renamed.json()["detail"]
    assert detail["code"] == "duplicate_content"
    assert detail["existing"]["name"] == "original.bin"


def test_new_copy_stores_an_additional_record(upload_env):
    """on_conflict=new_copy explicitly stores a second copy (HTTP 200)."""
    client = upload_env["client"]
    content = b"payload with two honest copies"

    first = _upload_file(client, "copy_a.bin", content)
    second = _upload_file(client, "copy_b.bin", content, on_conflict="new_copy")
    assert first.status_code == 200
    assert second.status_code == 200

    id_a = first.json()["id"]
    id_b = second.json()["id"]
    assert id_a != id_b
    assert second.json()["sha256"] == _sha(content)

    # Both records remain accessible (none is hidden or deleted).
    listing = client.get("/api/v1/files", params={"limit": 50}).json()
    ids = [item["id"] for item in listing["items"]]
    assert id_a in ids and id_b in ids


def test_duplicate_is_account_scoped(upload_env):
    """Identical content in ANOTHER account scope is NOT a duplicate.

    Verified at the DB level: a record scoped to account 'a' does not
    collide with an identical-content legacy (account NULL) upload, because
    deduplication is scoped to (provider, provider_account_id).
    """
    client = upload_env["client"]
    engine = upload_env["engine"]
    content = b"scoped payload"

    # Seed a legacy record... actually a record scoped to account 'a'.
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO unified_file_records "
                "(id, provider, provider_account_id, provider_file_id, name, "
                " logical_path, mime_type, size_bytes, sha256, tags, sync_state, "
                " created_at, updated_at) "
                "VALUES (:id, 'LOCAL', 'acct-a', 'scoped.bin', 'scoped.bin', "
                " '/scoped.bin', 'application/octet-stream', :sz, :sha, '[]', 'LOCAL', "
                " :now, :now)"
            ),
            {"id": "file_scoped_a", "sz": len(content), "sha": _sha(content), "now": now},
        )

    # Legacy (account NULL) upload with the same content is NOT a duplicate
    # of the account-'a' record (different scope).
    r = _upload_file(client, "scoped.bin", content)
    assert r.status_code == 200

    # But a second legacy upload IS a duplicate of the first legacy record.
    r2 = _upload_file(client, "scoped.bin", content)
    assert r2.status_code == 409
    assert r2.json()["detail"]["code"] == "duplicate_content"


def test_legacy_record_with_hash_is_detected(upload_env):
    """A pre-existing record carrying a hash is detected when re-uploaded."""
    client = upload_env["client"]
    content = b"legacy content hash"
    expected_sha = _sha(content)

    # Simulate a legacy record (e.g. created before dedup existed) by
    # uploading once, then re-uploading the identical content.
    first = _upload_file(client, "legacy.pdf", content)
    assert first.status_code == 200
    assert first.json()["sha256"] == expected_sha

    again = _upload_file(client, "legacy_again.pdf", content)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "duplicate_content"


def test_record_without_hash_is_never_confirmed_duplicate(upload_env):
    """A legacy record with NULL sha256 must not block an upload.

    The check only compares hashes that exist; an unhashed legacy record
    can never be 'confirmed' as a duplicate, so the upload proceeds.
    """
    client = upload_env["client"]
    from sqlalchemy.orm import Session

    content = b"content matching only an unhashed legacy record"

    # Seed an unhashed legacy record directly in the test DB.
    engine = upload_env["engine"]
    from backend.database import Base  # noqa: F401  (ensures models imported)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO unified_file_records "
                " (id, provider, provider_file_id, name, logical_path, mime_type, "
                "  size_bytes, sha256, tags, sync_state, created_at, updated_at) VALUES "
                " (:id, 'LOCAL', 'unhashed.bin', 'legacy.pdf', '/legacy.pdf', "
                "  'application/pdf', :sz, NULL, '[]', 'LOCAL', :now, :now)"
            ),
            {"id": "file_legacy_unhashed", "sz": len(content), "now": now},
        )

    response = _upload_file(client, "legacy.pdf", content)
    assert response.status_code == 200
    assert response.json()["sha256"] == _sha(content)


def test_duplicate_rejection_leaves_no_orphan_storage_file(upload_env):
    """A rejected duplicate leaves exactly one user file on disk."""
    client = upload_env["client"]
    uploads_dir = upload_env["uploads_dir"]
    content = b"orphan check"

    assert _upload_file(client, "once.bin", content).status_code == 200
    assert _upload_file(client, "once.bin", content).status_code == 409

    user_files = [f for f in uploads_dir.iterdir() if f.name != ".quarantine"]
    assert len(user_files) == 1
    assert user_files[0].read_bytes() == content
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
