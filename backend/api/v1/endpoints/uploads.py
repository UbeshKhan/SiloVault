"""File upload and intake endpoints.

Real implementation for local file uploads. Stores files on disk and
registers metadata in the SQLite database.
"""

import hashlib
import logging
import mimetypes
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from backend.api.v1.endpoints.account_adapter_http import (
    STORAGE_UNAVAILABLE_DETAIL,
    UNSUPPORTED_PROVIDER_DETAIL,
    resolve_adapter_or_http,
)
from backend.config import settings
from backend.database import get_db
from backend.models.unified_file import UnifiedFileRecord
from backend.schemas import FileMetadata
from backend.services.activity import ACTION_UPLOAD, record_activity
from backend.storage.adapter_factory import PLANNED_PROVIDER_IDS
from backend.storage.registry import lookup
from backend.storage.errors import (
    StorageConflictError,
    StorageError,
    StoragePermissionError,
    StorageQuotaExceededError,
    StorageUnavailableError,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])


@dataclass(frozen=True)
class _UploadAdapterTarget:
    """Request-shaped target for :func:`resolve_file_adapter`."""

    provider: str
    provider_account_id: Optional[str]


def _detect_mime_type(filename: str, fallback: str = "application/octet-stream") -> str:
    """Safely detect MIME type from filename extension."""
    mime_type, _ = mimetypes.guess_type(filename)
    return mime_type or fallback


def _find_content_duplicate(
    db: Session,
    provider: str,
    account_id: Optional[str],
    sha256_hex: str,
) -> Optional[UnifiedFileRecord]:
    """Find an existing record with identical content in the same scope.

    Duplicate detection is scoped to ``(provider, provider_account_id)``:
    a content match in *another* account or provider is **not** a
    duplicate.  Legacy (provider-level) records have a NULL
    ``provider_account_id``; content is only considered duplicated when a
    non-empty hash exists on the stored record — legacy records without a
    computed hash can never be confirmed as duplicates and are skipped.
    """
    if not sha256_hex:
        return None
    query = db.query(UnifiedFileRecord).filter(
        UnifiedFileRecord.provider == provider,
        UnifiedFileRecord.sha256 == sha256_hex,
    )
    if account_id is None:
        query = query.filter(UnifiedFileRecord.provider_account_id.is_(None))
    else:
        query = query.filter(UnifiedFileRecord.provider_account_id == account_id)
    existing = query.order_by(UnifiedFileRecord.id).first()
    # Defensive: only a genuine ORM record counts.  Unit tests replace the
    # model or the session with mocks; those must never be treated as a
    # duplicate hit (``isinstance`` on a non-class is not an error here).
    record_cls = UnifiedFileRecord
    if isinstance(record_cls, type) and isinstance(existing, record_cls):
        return existing
    return None


@router.post("", response_model=FileMetadata)
async def create_upload(
    file: UploadFile = File(...),
    provider: str = Query("LOCAL", pattern="^[A-Z][A-Z0-9_]*$"),
    account_id: Optional[str] = Query(
        None,
        description=(
            "Optional managed storage account ID. Omit for a legacy "
            "provider-level upload."
        ),
    ),
    on_conflict: str = Query(
        "reject",
        pattern="^(reject|new_copy)$",
        description=(
            "Content-duplicate policy. 'reject' (default) answers 409 when an "
            "existing record has identical SHA-256 content in the same "
            "provider/account scope. 'new_copy' stores an additional copy "
            "regardless of duplicates."
        ),
    ),
    db: Session = Depends(get_db),
) -> FileMetadata:
    """Upload a file to the specified storage provider and register its metadata.

    - Stores the file under the configured uploads directory with a unique
      server-generated filename.
    - Calculates SHA-256 from the uploaded bytes while writing.
    - Records file size, MIME type, and original filename in the database.
    - Content-level duplicate detection: with ``on_conflict=reject`` (the
      default) an upload whose SHA-256 content hash already exists in the
      same provider/account scope is rejected with HTTP 409 and a structured
      detail payload (``code="duplicate_content"``, the existing
      ``FileMetadata`` and the ``on_conflict=new_copy`` hint). The storage
      file is **not** published in that case. ``on_conflict=new_copy``
      explicitly stores another copy.
    - Returns the registered file metadata.

    Parameters
    ----------
    provider : str
        Storage provider identifier (e.g. "LOCAL", "GOOGLE_DRIVE").
        Defaults to "LOCAL". Must match canonical provider ID pattern.
    account_id : str, optional
        Managed storage account to upload through.  Omitted -> legacy
        provider-level upload via the registry.  When supplied, the exact
        account adapter is used, its provider must match ``provider``, and
        the ID is stored on the created record.  Empty values are rejected.

    Security:
    - Never uses the client-provided filename as a filesystem path.
    - Prevents path traversal by using only server-generated filenames.
    - Enforces a configurable maximum upload size.
    - Cleans up partially written files if database registration fails.
    - Does not expose absolute local filesystem paths in the response.
    """
    # 1. Basic validation and resolution
    if account_id is not None and not account_id.strip():
        raise HTTPException(
            status_code=422,
            detail="account_id must be a non-empty string.",
        )

    if account_id is None:
        # Legacy provider-level upload.  A planned provider is a client error
        # (400), consistent with the managed routes, rather than a misleading
        # "temporarily unavailable" (503); a supported provider that is merely
        # not registered keeps the existing 503 behavior.
        if provider in PLANNED_PROVIDER_IDS:
            raise HTTPException(
                status_code=400,
                detail=UNSUPPORTED_PROVIDER_DETAIL,
            )
        try:
            adapter, _ = lookup(provider)
        except Exception as exc:
            # Registry lookup failed: return the fixed public message so no
            # internal resolution detail (account IDs, paths) is exposed.
            raise HTTPException(
                status_code=503,
                detail=STORAGE_UNAVAILABLE_DETAIL,
            ) from exc
    else:
        # Managed upload: exactly this account's adapter, with no fallback to
        # the provider registry on any resolution failure.
        adapter = resolve_adapter_or_http(
            db,
            _UploadAdapterTarget(
                provider=provider,
                provider_account_id=account_id,
            ),
        )

    # 2. Metadata preparation
    original_name = file.filename or "unknown"
    logical_path = f"/{original_name}"
    max_size = settings.max_upload_size_bytes

    # 3. Stream UploadFile to temp file using bounded chunks
    fd, tmp_path_str = tempfile.mkstemp(prefix="siloupload_")
    tmp_path = Path(tmp_path_str)
    total_size = 0
    try:
        try:
            with os.fdopen(fd, "wb") as tmp:
                while True:
                    chunk = await file.read(1024 * 1024)  # 1 MiB chunks
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > max_size:
                        raise HTTPException(
                            status_code=413,
                            detail=f"File size exceeds maximum allowed ({max_size} bytes).",
                        )
                    tmp.write(chunk)
                tmp.flush()
                os.fsync(tmp.fileno())
        except Exception as e:
            if isinstance(e, HTTPException):
                raise
            raise HTTPException(status_code=500, detail=f"Failed to buffer upload: {e}") from e

        # 4. Perform the upload via the adapter
        try:
            provider_record = adapter.upload_from_file(
                file_path=str(tmp_path),
                name=original_name,
                logical_path=logical_path,
                size_bytes=total_size,
            )
        except StorageConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except StorageQuotaExceededError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        except StoragePermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except StorageUnavailableError as exc:
            # Fixed public message: adapter details can contain internal account
            # IDs, credential references and provider diagnostics.
            raise HTTPException(
                status_code=503, detail=STORAGE_UNAVAILABLE_DETAIL
            ) from exc
        except StorageError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    finally:
        # 5. Cleanup temp file
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception as e:
                logging.error("Failed to delete temporary upload file %s: %s", tmp_path, e)

    # 6. Extract results for DB registration
    sha256_hex = provider_record.sha256
    mime_type = provider_record.mime_type

    # 6b. Content-level duplicate detection (default policy: reject).
    # The content hash was computed by the adapter while writing, so this
    # check is safe: no new storage file is published in the duplicate case
    # beyond the one just written, which is compensated below. Identical
    # content within the same provider/account scope is a duplicate;
    # different content or another account is never a duplicate.
    if on_conflict == "reject":
        duplicate_of = _find_content_duplicate(db, provider, account_id, sha256_hex or "")
        if duplicate_of is not None:
            # Compensate the freshly written storage file so a rejected
            # duplicate leaves no orphan copy. The EXISTING file and record
            # are never touched. Only providers that support the
            # quarantine/cleanup compensation protocol are compensated here
            # (same gating as the DB-failure path below).
            if provider in ("LOCAL", "GOOGLE_DRIVE"):
                pfid = getattr(provider_record, "provider_file_id", None)
                if isinstance(pfid, str) and pfid.strip():
                    try:
                        quarantine_id = adapter.quarantine(pfid)
                        adapter.cleanup(quarantine_id)
                    except Exception as cleanup_exc:
                        logging.error(
                            "create_upload: failed to quarantine/cleanup duplicate file %s: %s",
                            pfid,
                            cleanup_exc,
                        )
                else:
                    logging.warning(
                        "create_upload: duplicate detected but no provider_file_id to compensate"
                    )
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "duplicate_content",
                    "message": (
                        f"A file with identical content (SHA-256 {sha256_hex}) "
                        f"already exists in this account: "
                        f"{duplicate_of.name} ({duplicate_of.logical_path})."
                    ),
                    "existing": FileMetadata.model_validate(duplicate_of).model_dump(mode="json"),
                    "on_conflict_hint": "new_copy",
                },
            )

    # Register in database using provider_record fields
    record = UnifiedFileRecord(
        provider=provider,
        provider_account_id=account_id,
        provider_file_id=provider_record.provider_file_id,
        name=provider_record.name,
        logical_path=provider_record.logical_path,
        mime_type=provider_record.mime_type,
        size_bytes=provider_record.size_bytes,
        sha256=sha256_hex,
        sync_state="LOCAL" if provider == "LOCAL" else "PENDING",
    )

    # Phase 1: Database registration commit boundary
    try:
        db.add(record)
        db.commit()
    except Exception as db_exc:
        db.rollback()
        # Use adapter quarantine/cleanup protocol to safely remove the uploaded file
        # Both LOCAL and Google Drive adapters implement quarantine/cleanup for
        # upload failure compensation. Use the SAME resolved adapter so a managed
        # account is cleaned up in its own storage; never re-resolve through a registry.
        if provider in ("LOCAL", "GOOGLE_DRIVE"):
            # Verify provider_file_id is valid before attempting compensation
            # (upload succeeded, so this should be valid, but verify defensively)
            pfid = getattr(provider_record, "provider_file_id", None)
            if isinstance(pfid, str) and pfid.strip():
                try:
                    quarantine_id = adapter.quarantine(pfid)
                    adapter.cleanup(quarantine_id)
                except Exception as cleanup_exc:
                    # Log the cleanup failure but do not hide the original database failure
                    logging.error(
                        "create_upload: failed to quarantine/cleanup file %s after DB failure: %s",
                        pfid,
                        cleanup_exc,
                    )
            else:
                logging.warning(
                    "create_upload: incomplete upload response - no provider_file_id for compensation"
                )
        raise HTTPException(
            status_code=500,
            detail="Failed to register file metadata; uploaded file cleanup attempted.",
        ) from db_exc

    # Phase 2: Post-commit refresh (separate boundary)
    # A failure here must NOT trigger quarantine/cleanup since the commit succeeded.
    try:
        db.refresh(record)
    except Exception as refresh_exc:
        # The record is committed; do not quarantine the uploaded file.
        # Log the refresh failure and raise a 500 without cleanup.
        logging.error(
            "create_upload: db.refresh failed after successful commit for file %s: %s",
            provider_record.provider_file_id,
            refresh_exc,
        )
        raise HTTPException(
            status_code=500,
            detail="File registered but metadata refresh failed.",
        ) from refresh_exc

    # --- Activity recording: only after the file and DB record are committed.
    # A failed operation never reaches this point, so no misleading success
    # record is written.
    try:
        record_activity(
            db,
            ACTION_UPLOAD,
            file_name=original_name,
            provider=provider,
            file_id=record.id,
            details={
                "mime_type": mime_type,
                "size_bytes": total_size,
                "sha256": sha256_hex,
            },
        )
    except Exception:
        # Activity logging is best-effort and must never break the upload
        # response that has already succeeded. Roll back only the activity
        # session state; the file record remains committed.
        db.rollback()

    return FileMetadata.model_validate(record)


@router.get("")
async def list_uploads():
    """List tracked uploads and their current intake states.

    TODO: Implement upload list query against the SQLite metadata database.
    """
    return {
        "status": "placeholder",
        "message": "Upload listing is not yet implemented.",
        "uploads": [],
    }