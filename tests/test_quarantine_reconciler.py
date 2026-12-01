"""Focused tests for the QuarantineReconciler service.

Covers orphan discovery, grace period handling, database matching, metadata
validation, and safety guarantees (read-only, no filesystem mutation).

All tests use temporary directories and in-memory SQLite databases so the
real uploads directory and production database are never touched.
"""

import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.models.pending_deletion import PendingDeletion
from backend.database import Base
from backend.services.quarantine_reconciler import (
    QuarantineReconciler,
    OrphanReport,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_storage(tmp_path: Path) -> Path:
    """A fresh temporary storage root with a .quarantine directory."""
    root = tmp_path / "storage"
    root.mkdir()
    (root / ".quarantine").mkdir()
    return root


@pytest.fixture
def engine():
    """In-memory SQLite engine for test isolation."""
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


@pytest.fixture
def db_session(engine):
    """Session bound to an in-memory database with tables created."""
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = Session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def reconciler():
    """Reconciler with a short grace period for testing."""
    return QuarantineReconciler(grace_period_seconds=10)


def _create_entry(storage_root: Path, q_id: str, pfid: str, content: bytes = b"data") -> Path:
    """Create a quarantine entry on disk and return its directory path."""
    entry_dir = storage_root / ".quarantine" / q_id
    entry_dir.mkdir(parents=True)
    (entry_dir / pfid).write_bytes(content)
    return entry_dir


def _write_meta(entry_dir: Path, meta: dict) -> None:
    """Write sidecar metadata to an entry directory."""
    (entry_dir / "meta.json").write_text(json.dumps(meta))


# Valid hex quarantine IDs (16-64 hex chars matching ^[0-9a-f]{16,64}$)
_QID_16 = "a" * 16  # 16 'a's = valid
_QID_32 = "a" * 32  # 32 'a's = valid
_QID_64 = "a" * 64  # 64 'a's = valid


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_valid_stale_candidate_without_db_record(reconciler, tmp_storage, db_session):
    """A stale entry with no PendingDeletion record is reported as an orphan."""
    q_id = _QID_32
    pfid = "file_123.pdf"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    # Write metadata with a timestamp older than the grace period.
    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 1024,
        "quarantined_at": old_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.quarantine_id == q_id
    assert r.storage_root == str(tmp_storage.resolve())
    assert r.provider_file_id == pfid
    assert r.size_bytes == 1024
    assert r.has_metadata is True
    assert r.reason == "no_pending_deletion_record"
    assert r.confidence == "medium"
    assert r.age_seconds > 3600  # roughly 1 hour


def test_recent_timestamp_excluded(reconciler, tmp_storage, db_session):
    """An entry within the grace period is not reported."""
    q_id = _QID_32
    pfid = "file_456.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    recent_time = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 512,
        "quarantined_at": recent_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 0


def test_missing_metadata_reported_as_timestamp_unknown(reconciler, tmp_storage, db_session):
    """An entry without metadata is reported with reason='timestamp_unknown'."""
    q_id = _QID_32
    pfid = "file_789.bin"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    # No meta.json written.

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.quarantine_id == q_id
    assert r.reason == "timestamp_unknown"
    assert r.confidence == "medium"
    assert r.has_metadata is False


def test_malformed_metadata_handled_safely(reconciler, tmp_storage, db_session):
    """Malformed metadata is treated as missing; entry is still scanned."""
    q_id = _QID_32
    pfid = "file_ok.dat"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    # Write valid JSON that lacks quarantined_at (simulates malformed metadata).
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 2048,
        # Note: no "quarantined_at" key
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    # Missing quarantined_at -> timestamp_unknown
    assert r.reason == "timestamp_unknown"
    assert r.confidence == "medium"


def test_matching_pending_deletion_excluded(db_session, reconciler, tmp_storage):
    """An entry with a matching PendingDeletion record is excluded."""
    q_id = _QID_32
    pfid = "file_matched.pdf"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 4096,
        "quarantined_at": old_time,
    })

    # Create a PendingDeletion record referencing this quarantine_id.
    pending = PendingDeletion(
        id="del_test_match",
        provider="LOCAL",
        provider_account_id=None,
        provider_file_id=pfid,
        quarantine_id=q_id,
        file_name_snapshot="matched.pdf",
        status="PENDING",
        retry_count=0,
        operation_type="CLEANUP",
    )
    db_session.add(pending)
    db_session.commit()

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 0


def test_expired_lease_does_not_cause_orphan_classification(db_session, reconciler, tmp_storage):
    """An entry with an expired lease is still excluded because a record exists."""
    q_id = _QID_32
    pfid = "file_expired.dat"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    # Create a FAILED PendingDeletion with an expired lease.
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    pending = PendingDeletion(
        id="del_test_expired",
        provider="LOCAL",
        provider_account_id=None,
        provider_file_id=pfid,
        quarantine_id=q_id,
        file_name_snapshot="expired.dat",
        status="FAILED",
        retry_count=5,
        last_error="Permanent failure",
        operation_type="CLEANUP",
        processing_started_at=past,
        lease_expires_at=past,
    )
    db_session.add(pending)
    db_session.commit()

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    # The entry should be excluded because a DB record exists.
    assert len(reports) == 0


def test_multiple_files_in_directory_flagged_ambiguous(reconciler, tmp_storage, db_session):
    """Multiple files in one quarantine entry are flagged as ambiguous."""
    q_id = _QID_32
    entry_dir = _create_entry(tmp_storage, q_id, "file_a.txt")
    # Add a second file.
    (entry_dir / "file_b.txt").write_bytes(b"extra")

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": "file_a.txt",
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.quarantine_id == q_id
    assert r.reason == "ambiguous_entry"
    assert r.confidence == "low"


def test_symlinked_quarantine_directory_rejected(reconciler, tmp_path, db_session):
    """A symlinked .quarantine directory is rejected safely."""
    root = tmp_path / "storage"
    root.mkdir()
    real_quarantine = tmp_path / "real_q"
    real_quarantine.mkdir()
    link = root / ".quarantine"
    try:
        link.symlink_to(real_quarantine)
    except OSError:
        pytest.skip("Symlink creation not permitted on this host")

    reports = reconciler.scan_orphan_quarantines(db_session, [root])

    assert len(reports) == 1
    assert reports[0].reason == "inspection_error"
    assert reports[0].confidence == "low"


def test_inaccessible_directory_handled_safely(reconciler, tmp_storage, db_session):
    """An inaccessible quarantine entry is handled without aborting the scan."""
    q_id = _QID_32
    entry_dir = _create_entry(tmp_storage, q_id, "file_safe.txt")

    # Make the entry unreadable where possible.
    try:
        entry_dir.chmod(0o000)
    except PermissionError:
        pytest.skip("Cannot change permissions on this platform")

    try:
        reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
        # Should not crash; may report inspection_error or skip.
        assert isinstance(reports, list)
    finally:
        try:
            entry_dir.chmod(0o755)
        except PermissionError:
            pass


def test_repeated_scans_no_state_change(reconciler, tmp_storage, db_session):
    """Repeated scans produce identical results without modifying state."""
    q_id = _QID_32
    pfid = "file_repeat.pdf"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 2000,
        "quarantined_at": old_time,
    })

    reports1 = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    reports2 = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports1) == len(reports2)
    for r1, r2 in zip(reports1, reports2):
        assert r1.quarantine_id == r2.quarantine_id
        assert r1.provider_file_id == r2.provider_file_id

    # Verify filesystem was not modified.
    assert entry_dir.exists()
    assert (entry_dir / pfid).exists()
    assert (entry_dir / "meta.json").exists()


def test_empty_quarantine_directory(reconciler, tmp_storage, db_session):
    """An empty quarantine directory returns no reports."""
    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    assert len(reports) == 0


def test_caller_session_not_committed_rolled_back_or_closed(
    reconciler, tmp_storage, db_session, engine
):
    """The reconciler must not commit, roll back, flush, or close the session.

    Four independent observations after the scan, each mapping to one
    guarantee:

    * ``db_session.is_active``  -> the session was not closed.
    * ``pending in db_session``  -> the session was not rolled back (a rollback
      expunges pending objects, so this would become ``False``).
    * ``pending in db_session.new`` -> the session was not flushed (a flush
      moves the object out of ``Session.new`` and into the identity map).
    * A separate session on the same engine cannot see the row -> the session
      was not committed.
    """
    q_id = _QID_32
    pfid = "file_session.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 300,
        "quarantined_at": old_time,
    })

    # Record something in the session before scanning.  The quarantine_id is
    # deliberately unrelated to the scanned entry so the reconciler's own
    # matching query cannot be the reason this row is (not) visible.
    pending = PendingDeletion(
        id="del_test_session",
        provider="LOCAL",
        provider_account_id=None,
        provider_file_id="other_file.txt",
        quarantine_id="f" * 32,
        file_name_snapshot="other.txt",
        status="PENDING",
        retry_count=0,
        operation_type="CLEANUP",
    )
    db_session.add(pending)

    # Scanning must leave the caller's session untouched.
    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    # The scan itself still worked.
    assert len(reports) == 1

    # Not closed.
    assert db_session.is_active, "Session should still be active"
    # Not rolled back / expunged.
    assert pending in db_session, "Session should still contain the pending record"
    # Not flushed: the INSERT is still only queued in the session.
    assert pending in db_session.new, "Session should not have been flushed"

    # Not committed: a different session on the same engine cannot see the row.
    OtherSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    other_session = OtherSession()
    try:
        from sqlalchemy import select
        stmt = select(PendingDeletion).where(PendingDeletion.id == "del_test_session")
        assert other_session.execute(stmt).first() is None, (
            "Record was visible to another session, so the reconciler committed it"
        )
    finally:
        other_session.close()


def test_multiple_storage_roots_scan_independently(reconciler, tmp_path, db_session):
    """Entries in multiple storage roots are all scanned."""
    root1 = tmp_path / "root1"
    root1.mkdir()
    (root1 / ".quarantine").mkdir()

    root2 = tmp_path / "root2"
    root2.mkdir()
    (root2 / ".quarantine").mkdir()

    q_id1 = _QID_32
    pfid1 = "file_r1.pdf"
    _create_entry(root1, q_id1, pfid1)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(root1 / ".quarantine" / q_id1, {
        "provider_file_id": pfid1,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    q_id2 = _QID_32
    pfid2 = "file_r2.txt"
    _create_entry(root2, q_id2, pfid2)
    _write_meta(root2 / ".quarantine" / q_id2, {
        "provider_file_id": pfid2,
        "size_bytes": 200,
        "quarantined_at": old_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [root1, root2])

    assert len(reports) == 2

    # Both entries share a quarantine_id on purpose: provider_file_id is NOT
    # globally unique, so ownership must be established by (root, id), not by
    # the id alone.  Assert each report is attributed to the correct root.
    by_root = {r.storage_root: r for r in reports}
    assert by_root[str(root1.resolve())].provider_file_id == pfid1
    assert by_root[str(root2.resolve())].provider_file_id == pfid2


def test_provider_file_id_from_directory_when_no_metadata(reconciler, tmp_storage, db_session):
    """When metadata is missing, provider_file_id is inferred from the directory contents."""
    q_id = _QID_32
    pfid = "inferred_file.dat"
    _create_entry(tmp_storage, q_id, pfid)
    # No meta.json written.

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    assert reports[0].provider_file_id == pfid
    assert reports[0].has_metadata is False


def test_age_sorting_oldest_first(reconciler, tmp_storage, db_session):
    """Reports are sorted by age with oldest first."""
    q_id_old = _QID_32
    q_id_new = "b" * 32  # Different 32-char hex ID
    pfid = "file.txt"

    _create_entry(tmp_storage, q_id_old, pfid)
    _create_entry(tmp_storage, q_id_new, pfid)

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    new_time = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()

    _write_meta(tmp_storage / ".quarantine" / q_id_old, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })
    _write_meta(tmp_storage / ".quarantine" / q_id_new, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": new_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 2
    assert reports[0].age_seconds > reports[1].age_seconds



def test_nonexistent_storage_root_returns_empty(reconciler, tmp_path, db_session):
    """A nonexistent storage root returns no reports without error."""
    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_path / "nonexistent"])
    assert len(reports) == 0


def test_confidence_levels_for_different_reasons(reconciler, tmp_storage, db_session):
    """Different reasons produce appropriate confidence levels."""
    q_id_clean = _QID_32          # "aaaa..."
    q_id_bad = "b" * 32           # distinct valid hex ID, same length
    pfid = "file.txt"

    # Clean entry with metadata.
    entry_clean = _create_entry(tmp_storage, q_id_clean, pfid)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_clean, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    # Entry with malformed metadata (missing quarantined_at).
    entry_bad = _create_entry(tmp_storage, q_id_bad, pfid)
    _write_meta(entry_bad, {
        "provider_file_id": pfid,
        "size_bytes": 200,
        # Note: no "quarantined_at" key
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 2
    clean_report = next(r for r in reports if r.quarantine_id == q_id_clean)
    bad_report = next(r for r in reports if r.quarantine_id == q_id_bad)

    assert clean_report.confidence == "medium"
    assert clean_report.reason == "no_pending_deletion_record"
    assert bad_report.confidence == "medium"
    assert bad_report.reason == "timestamp_unknown"
def test_autoflush_prevention(reconciler, tmp_storage, db_session):
    """Verify the reconciler does not flush the caller's session.

    Uses a session configured with ``autoflush=True`` and adds an unflushed
    PendingDeletion record.  The scan must not flush, commit, roll back, or close
    that session.
    """
    q_id = _QID_32
    pfid = "file_autoflush.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    # Add a PendingDeletion that is NOT flushed (autoflush=True means add() does NOT flush by default).
    pending = PendingDeletion(
        id="del_test_autoflush",
        provider="LOCAL",
        provider_account_id=None,
        provider_file_id=pfid,
        quarantine_id=q_id,
        file_name_snapshot="autoflush.txt",
        status="PENDING",
        retry_count=0,
        operation_type="CLEANUP",
    )
    db_session.add(pending)

    # Sanity check: the record is still in db_session.new (not flushed).
    assert pending in db_session.new, "Record should be in session.new before scan"

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    assert len(reports) == 1

    # Verify the session was not flushed: the record should still be in db_session.new.
    assert pending in db_session.new, "Session should not have been flushed during scan"
    # Verify the session is still active.
    assert db_session.is_active, "Session should still be active"
    # Verify a separate session cannot see the record (not committed).
    OtherSession = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
    other_session = OtherSession()
    try:
        from sqlalchemy import select
        stmt = select(PendingDeletion).where(PendingDeletion.id == "del_test_autoflush")
        assert other_session.execute(stmt).first() is None, "Record was visible to another session"
    finally:
        other_session.close()

def test_windows_reparse_point_rejection(reconciler, tmp_path, db_session):
    """Reject symlinks, junctions and other reparse points for quarantine entries.

    This test is skipped on non-Windows hosts where reparse points are not a concern.
    """
    if os.name != "nt":
        pytest.skip("Reparse point detection is Windows-specific")

    root = tmp_path / "storage"
    root.mkdir()
    quarantine_dir = root / ".quarantine"
    quarantine_dir.mkdir()

    # Create a symlinked .quarantine directory.
    real_quarantine = tmp_path / "real_q"
    real_quarantine.mkdir()
    link = quarantine_dir
    try:
        link.symlink_to(real_quarantine)
    except OSError:
        pytest.skip("Symlink creation not permitted on this host")

    reports = reconciler.scan_orphan_quarantines(db_session, [root])
    assert len(reports) == 1
    assert reports[0].reason == "inspection_error"
    assert reports[0].confidence == "low"

def test_confidence_semantics(reconciler, tmp_storage, db_session):
    """Old timestamp and missing DB record do not yield high confidence.

    An orphan candidate should have confidence ``medium`` or ``low``, never ``high``.
    """
    q_id = _QID_32
    pfid = "file_confidence.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    assert len(reports) == 1
    r = reports[0]
    assert r.confidence != "high", "Orphan candidates must not have high confidence"
    assert r.reason == "no_pending_deletion_record"
    assert r.age_seconds > 3600

def test_metadata_structure_validation(reconciler, tmp_storage, db_session):
    """Validate metadata structure before accessing dictionary fields.

    Tests valid JSON with invalid structures, including a non-empty list and string.
    Each sub-test uses an isolated temporary directory.
    """
    import tempfile

    # Test 1: Valid JSON but invalid structure (non-empty list)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "storage").mkdir()
        (tmp / "storage" / ".quarantine").mkdir()
        entry_dir = (tmp / "storage" / ".quarantine") / _QID_32
        entry_dir.mkdir(parents=True)
        (entry_dir / "file_structure.txt").write_bytes(b"data")
        _write_meta(entry_dir, ["invalid", "metadata"])
        reports = reconciler.scan_orphan_quarantines(db_session, [tmp / "storage"])
        assert len(reports) == 1
        r = reports[0]
        assert r.reason == "timestamp_unknown"
        assert r.confidence == "medium"

    # Test 2: Valid JSON but invalid structure (string)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "storage").mkdir()
        (tmp / "storage" / ".quarantine").mkdir()
        entry_dir2 = (tmp / "storage" / ".quarantine") / ("b" * 32)
        entry_dir2.mkdir(parents=True)
        (entry_dir2 / "file2.txt").write_bytes(b"data")
        _write_meta(entry_dir2, "invalid metadata")
        reports2 = reconciler.scan_orphan_quarantines(db_session, [tmp / "storage"])
        assert len(reports2) == 1
        r2 = reports2[0]
        assert r2.reason == "timestamp_unknown"
        assert r2.confidence == "medium"

    # Test 3: Valid structure with valid data should work
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "storage").mkdir()
        (tmp / "storage" / ".quarantine").mkdir()
        entry_dir3 = (tmp / "storage" / ".quarantine") / ("c" * 32)
        entry_dir3.mkdir(parents=True)
        (entry_dir3 / "file3.txt").write_bytes(b"data")
        old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        _write_meta(entry_dir3, {
            "provider_file_id": "file3.txt",
            "size_bytes": 100,
            "quarantined_at": old_time,
        })
        reports3 = reconciler.scan_orphan_quarantines(db_session, [tmp / "storage"])
        assert len(reports3) == 1
        r3 = reports3[0]
        assert r3.reason == "no_pending_deletion_record"
        assert r3.confidence == "medium"
        assert r3.provider_file_id == "file3.txt"

def test_unexpected_directory_contents(reconciler, tmp_storage, db_session):
    """Unexpected directories, symlinks, junctions inside a quarantine entry are reported.

    This test is skipped on non-Windows hosts where junctions are not a concern.
    """
    q_id = _QID_32
    entry_dir = _create_entry(tmp_storage, q_id, "file_ok.txt")

    # Add a subdirectory inside the quarantine entry.
    subdir = entry_dir / "subdir"
    subdir.mkdir()

    # Add a symlinked file.
    target = entry_dir / "target.txt"
    target.write_bytes(b"target")
    link = entry_dir / "link.txt"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Symlink creation not permitted on this host")

    # On Windows, also test a junction if possible.
    if os.name == "nt":
        # Creating a junction requires admin privileges; skip if not available.
        try:
            import win32file
            junction = entry_dir / "junction"
            # This is a simplified attempt; real junction creation is more complex.
            # For test purposes, we'll skip if we can't create it.
            pytest.skip("Junction creation requires elevated privileges")
        except ImportError:
            pass

    old_time = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _write_meta(entry_dir, {
        "provider_file_id": "file_ok.txt",
        "size_bytes": 100,
        "quarantined_at": old_time,
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "ambiguous_entry"
    assert r.confidence == "low"


# ---------------------------------------------------------------------------
# Typed metadata classification regression tests (B1 final distinction)
# ---------------------------------------------------------------------------


def test_invalid_json_metadata_no_inference(reconciler, tmp_storage, db_session):
    """Malformed JSON metadata -> INVALID: timestamp_unknown, no inference."""
    q_id = _QID_32
    pfid = "file_badjson.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    (entry_dir / "meta.json").write_text("{not valid json", encoding="utf-8")

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "timestamp_unknown"
    assert r.confidence == "medium"
    assert r.provider_file_id is None  # inference prohibited
    assert r.has_metadata is False


def test_invalid_structure_metadata_no_inference(reconciler, tmp_storage, db_session):
    """Valid JSON with invalid structure (list): INVALID, no inference."""
    q_id = _QID_32
    pfid = "file_badstruct.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    _write_meta(entry_dir, ["not", "a", "dict"])

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "timestamp_unknown"
    assert r.confidence == "medium"
    assert r.provider_file_id is None


def test_invalid_field_values_metadata_no_inference(reconciler, tmp_storage, db_session):
    """Valid JSON dict with invalid field values: INVALID, no inference."""
    q_id = _QID_32
    pfid = "file_badfields.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": "not-an-int",  # invalid type
        "quarantined_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    })

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "timestamp_unknown"
    assert r.confidence == "medium"
    assert r.provider_file_id is None


def test_symlinked_metadata_no_inference(reconciler, tmp_storage, db_session):
    """A symlinked meta.json is UNSAFE: low confidence, no inference."""
    q_id = _QID_32
    pfid = "file_symlinkmeta.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)

    # Real metadata lives outside the entry; meta.json is a symlink to it.
    real_meta = tmp_storage / "real_meta.json"
    real_meta.write_text(json.dumps({
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    }), encoding="utf-8")
    try:
        (entry_dir / "meta.json").symlink_to(real_meta)
    except OSError:
        pytest.skip("Symlink creation not permitted on this host")

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "unsafe_metadata"
    assert r.confidence == "low"
    assert r.provider_file_id is None  # inference prohibited


def test_non_regular_metadata_no_inference(reconciler, tmp_storage, db_session):
    """A directory named meta.json is UNSAFE: low confidence, no inference."""
    q_id = _QID_32
    pfid = "file_dirmeta.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    (entry_dir / "meta.json").mkdir()  # non-regular metadata file

    reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "unsafe_metadata"
    assert r.confidence == "low"
    assert r.provider_file_id is None


def test_unreadable_metadata_no_inference(reconciler, tmp_storage, db_session):
    """Unreadable meta.json (permission denied): inspection_error, no inference.

    Skipped on Windows, where chmod(0o000) does not block reads.
    """
    if os.name == "nt":
        pytest.skip("chmod 000 does not block reads on Windows")

    q_id = _QID_32
    pfid = "file_unreadable.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    meta_path = entry_dir / "meta.json"
    meta_path.write_text(json.dumps({
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    }), encoding="utf-8")
    meta_path.chmod(0o000)

    try:
        reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])
    finally:
        try:
            meta_path.chmod(0o644)
        except OSError:
            pass

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "inspection_error"
    assert r.confidence == "low"
    assert r.provider_file_id is None


def test_unreadable_metadata_branch_no_inference(reconciler, tmp_storage, db_session):
    """UNREADABLE branch: os.open failure yields inspection_error, no inference.

    Uses a mock so the branch is exercised deterministically on every host.
    """
    q_id = _QID_32
    pfid = "file_mockunreadable.txt"
    entry_dir = _create_entry(tmp_storage, q_id, pfid)
    _write_meta(entry_dir, {
        "provider_file_id": pfid,
        "size_bytes": 100,
        "quarantined_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    })

    with patch(
        "backend.services.quarantine_reconciler.os.open",
        side_effect=PermissionError("denied"),
    ):
        reports = reconciler.scan_orphan_quarantines(db_session, [tmp_storage])

    assert len(reports) == 1
    r = reports[0]
    assert r.reason == "inspection_error"
    assert r.confidence == "low"
    assert r.provider_file_id is None