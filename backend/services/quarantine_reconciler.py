"""Orphan quarantine reconciliation service for SiloVault.

Discovers physical quarantine entries on the local filesystem that have no
corresponding PendingDeletion record in the database.  This is a read-only
discovery service: it identifies and reports orphans but never modifies the
filesystem or database state.
"""

import json
import logging
import os
import re
import stat
from dataclasses import dataclass
from enum import Enum, auto
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.pending_deletion import PendingDeletion

logger = logging.getLogger(__name__)

#: Name of the hidden directory holding quarantine entries.
_QUARANTINE_DIRNAME = ".quarantine"

#: Name of the sidecar metadata file inside each quarantine entry.
_QUARANTINE_META_FILENAME = "meta.json"

#: Pattern for valid quarantine IDs (hex strings).
_QUARANTINE_ID_PATTERN = re.compile(r"^[0-9a-f]{16,64}$")

#: Windows reparse point attribute (for identifying junctions/mount points).
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class MetaState(Enum):
    """Explicit state of the sidecar metadata file."""

    MISSING = auto()
    VALID = auto()
    INVALID = auto()
    UNSAFE = auto()
    UNREADABLE = auto()


@dataclass(frozen=True)
class MetaResult:
    """Typed result of a metadata inspection attempt."""

    state: MetaState
    data: Optional[dict] = None


@dataclass(frozen=True)
class OrphanReport:
    """Immutable report of a discovered orphaned quarantine entry candidate."""

    quarantine_id: str
    storage_root: str
    provider_file_id: Optional[str] = None
    size_bytes: Optional[int] = None
    quarantined_at: Optional[str] = None
    age_seconds: Optional[float] = None
    has_metadata: bool = False
    reason: str = ""
    confidence: str = "low"  # low, medium (never high for orphans)


class QuarantineReconciler:
    """Reconciles physical quarantine state against authoritative DB records."""

    def __init__(self, grace_period_seconds: int = 300):
        """
        Parameters
        ----------
        grace_period_seconds : int
            Heuristic grace period. Entries newer than this (based on metadata)
            are considered potentially in-flight and are not reported.
        """
        self._grace_period = grace_period_seconds

    def scan_orphan_quarantines(
        self, db: Session, storage_roots: List[Path]
    ) -> List[OrphanReport]:
        """
        Scan the specified storage roots for orphaned quarantine entries.

        This operation is read-only and side-effect-free. It does not follow
        symlinks, junctions, or other reparse points.

        Parameters
        ----------
        db : Session
            SQLAlchemy session for database matching. Caller-owned; this
            method never commits, flushes, rolls back, or closes it.
        storage_roots : List[Path]
            List of LOCAL storage roots to scan.

        Returns
        -------
        List[OrphanReport]
            Discovered orphan candidates, sorted by age (oldest first).
        """
        reports = []
        now = datetime.now(timezone.utc)

        for root in storage_roots:
            # root_path validation: ensure it exists and is a directory.
            # Use lstat() to avoid following symlinks/junctions.
            try:
                st = Path(root).lstat()
                if not stat.S_ISDIR(st.st_mode):
                    continue
                # Use resolve() only after confirming it's safe (not a reparse point).
                if self._is_unsafe_reparse(st):
                    continue
                root_path = Path(root).resolve()
            except (OSError, ValueError):
                continue

            quarantine_dir = root_path / _QUARANTINE_DIRNAME

            try:
                # 1. Inspect .quarantine directory safely without following symlinks/junctions.
                try:
                    st = quarantine_dir.lstat()
                except FileNotFoundError:
                    continue

                if self._is_unsafe_reparse(st) or not stat.S_ISDIR(st.st_mode):
                    reports.append(
                        OrphanReport(
                            quarantine_id="",
                            storage_root=str(root_path),
                            reason="inspection_error",
                            confidence="low",
                        )
                    )
                    continue

                # 2. Iterate entries.
                for entry in quarantine_dir.iterdir():
                    q_id = entry.name
                    if not _QUARANTINE_ID_PATTERN.fullmatch(q_id):
                        continue

                    try:
                        # Inspect entry directory without following symlinks/junctions.
                        est = entry.lstat()
                        if self._is_unsafe_reparse(est) or not stat.S_ISDIR(est.st_mode):
                            continue

                        # Verify containment using proper path containment (not string prefix).
                        try:
                            # resolve() on sub-entry is safe here because we just
                            # confirmed it's not a symlink/reparse point.
                            if not entry.resolve().relative_to(root_path):
                                continue
                        except (ValueError, OSError):
                            continue

                        # 3. Database matching: exclude if ANY record references this ID.
                        # Wrap in no_autoflush to prevent modifying caller's session state.
                        with db.no_autoflush:
                            stmt = select(PendingDeletion).where(
                                PendingDeletion.quarantine_id == q_id
                            )
                            exists = db.execute(stmt).first() is not None
                        if exists:
                            continue

                        # 4. Read metadata sidecar.
                        meta_result = self._read_meta_safe(entry)

                        # 5. Candidate classification.
                        report = self._classify_entry(entry, q_id, root_path, meta_result, now)
                        if report:
                            reports.append(report)

                    except (PermissionError, OSError):
                        reports.append(
                            OrphanReport(
                                quarantine_id=q_id,
                                storage_root=str(root_path),
                                reason="inspection_error",
                                confidence="low",
                            )
                        )

            except (PermissionError, OSError) as e:
                logger.warning("Failed to scan %s: %s", quarantine_dir, e)
                continue

        # Sort by age (oldest first). Unknown age (None) comes last.
        reports.sort(key=lambda r: (r.age_seconds is None, -(r.age_seconds or 0)))
        return reports

    def _is_unsafe_reparse(self, st: os.stat_result) -> bool:
        """Identify symlinks, junctions, or other reparse points."""
        # stat.S_ISLNK works on POSIX and Windows symlinks.
        if stat.S_ISLNK(st.st_mode):
            return True
        # On Windows, check for the reparse point attribute to catch junctions.
        if os.name == "nt":
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
                return True
        return False

    def _read_meta_safe(self, entry_dir: Path) -> MetaResult:
        """Read sidecar metadata without following symlinks/reparse points.

        Returns a :class:`MetaResult` that distinguishes:

        * ``MISSING``     -- ``meta.json`` genuinely does not exist.
        * ``VALID``       -- metadata is a dict with valid required fields.
        * ``INVALID``     -- JSON is malformed or structure/field values are invalid.
        * ``UNSAFE``      -- metadata is a symlink, junction, reparse point or
          non-regular file.
        * ``UNREADABLE``  -- permission or filesystem errors prevent inspection.
        """
        meta_path = entry_dir / _QUARANTINE_META_FILENAME

        # 1. lstat the metadata file without following links.
        try:
            st = meta_path.lstat()
        except FileNotFoundError:
            return MetaResult(state=MetaState.MISSING)
        except (PermissionError, OSError):
            return MetaResult(state=MetaState.UNREADABLE)

        # 2. Reject symlinks, junctions, reparse points and non-regular files.
        if self._is_unsafe_reparse(st) or not stat.S_ISREG(st.st_mode):
            return MetaResult(state=MetaState.UNSAFE)

        # 3. Open with O_NOFOLLOW where supported to close the TOCTOU window.
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(meta_path, os.O_RDONLY | nofollow)
        except (PermissionError, OSError):
            return MetaResult(state=MetaState.UNREADABLE)

        try:
            with os.fdopen(fd, "rb") as f:
                raw = f.read()
        except (PermissionError, OSError):
            return MetaResult(state=MetaState.UNREADABLE)

        # 4. Parse JSON.
        try:
            meta = json.loads(raw)
        except (ValueError, TypeError):
            # JSONDecodeError and UnicodeDecodeError are both ValueError subclasses.
            return MetaResult(state=MetaState.INVALID)

        # 5. Validate structure and field values.
        if not isinstance(meta, dict):
            return MetaResult(state=MetaState.INVALID)

        provider_file_id = meta.get("provider_file_id")
        size_bytes = meta.get("size_bytes")
        quarantined_at = meta.get("quarantined_at")

        if not isinstance(provider_file_id, str) or not provider_file_id:
            return MetaResult(state=MetaState.INVALID)
        if not isinstance(size_bytes, int) or size_bytes < 0:
            return MetaResult(state=MetaState.INVALID)
        if quarantined_at is not None and not isinstance(quarantined_at, str):
            return MetaResult(state=MetaState.INVALID)

        return MetaResult(state=MetaState.VALID, data=meta)

    def _classify_entry(
        self,
        entry_dir: Path,
        q_id: str,
        root: Path,
        meta_result: MetaResult,
        now: datetime,
    ) -> Optional[OrphanReport]:
        """Classify a physical entry as an orphan candidate.

        ``meta_result`` carries the explicit metadata state so that missing,
        invalid, unsafe and unreadable metadata are never conflated and never
        silently trigger provider-file-ID inference.
        """
        state = meta_result.state
        has_meta = state is MetaState.VALID
        pfid = None
        size = None
        q_at_str = None
        age = None
        reason = "no_pending_deletion_record"
        confidence = "medium"  # Never high for orphan candidates
        allow_inference = False

        if state is MetaState.VALID:
            meta = meta_result.data
            pfid = meta.get("provider_file_id")
            size = meta.get("size_bytes")
            q_at_str = meta.get("quarantined_at")

            if q_at_str:
                try:
                    q_at = datetime.fromisoformat(q_at_str)
                    if q_at.tzinfo is None:
                        q_at = q_at.replace(tzinfo=timezone.utc)
                    age = (now - q_at).total_seconds()
                    if age < self._grace_period:
                        # Entry is within grace period; assume potentially in-flight.
                        return None
                except (ValueError, TypeError):
                    reason = "timestamp_unknown"
            else:
                reason = "timestamp_unknown"
        elif state is MetaState.MISSING:
            # Genuinely missing metadata: inference from directory contents
            # is allowed (preserves existing behavior).
            reason = "timestamp_unknown"
            allow_inference = True
        elif state is MetaState.INVALID:
            # Malformed or structurally invalid metadata: never infer.
            reason = "timestamp_unknown"
        elif state is MetaState.UNSAFE:
            # Symlink / junction / reparse point / non-regular metadata.
            reason = "unsafe_metadata"
            confidence = "low"
        elif state is MetaState.UNREADABLE:
            reason = "inspection_error"
            confidence = "low"

        # Identify contents of the entry directory.
        try:
            items = list(entry_dir.iterdir())
            files = []
            unexpected = False

            for item in items:
                ist = item.lstat()
                if item.name == _QUARANTINE_META_FILENAME:
                    continue

                if self._is_unsafe_reparse(ist) or not stat.S_ISREG(ist.st_mode):
                    unexpected = True
                    continue

                files.append(item.name)

            if unexpected:
                reason = "ambiguous_entry"
                confidence = "low"

        except (PermissionError, OSError):
            return OrphanReport(
                quarantine_id=q_id,
                storage_root=str(root),
                reason="inspection_error",
                confidence="low",
            )

        # Infer provider_file_id from directory contents ONLY when metadata is
        # genuinely MISSING and exactly one regular payload file exists.
        if not pfid and allow_inference:
            if len(files) == 1:
                pfid = files[0]
            elif len(files) > 1:
                reason = "ambiguous_entry"
                confidence = "low"
            elif len(files) == 0 and not unexpected:
                # Empty directory is an orphan but has nothing to recover.
                confidence = "low"

        # Additional ambiguity check: if there are multiple files regardless of pfid source
        if len(files) > 1 and pfid:
            reason = "ambiguous_entry"
            confidence = "low"

        return OrphanReport(
            quarantine_id=q_id,
            storage_root=str(root),
            provider_file_id=pfid,
            size_bytes=size,
            quarantined_at=q_at_str,
            age_seconds=age,
            has_metadata=has_meta,
            reason=reason,
            confidence=confidence,
        )
