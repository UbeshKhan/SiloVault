"""Shared HTTP mapping for account-aware adapter resolution.

File and upload endpoints must translate the typed account-resolution errors
from :mod:`backend.storage.file_account_resolution` into the same HTTP
statuses and the same deliberately generic messages (no account IDs,
credential references, tokens, or chained exception text).
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.storage.adapter_factory import PLANNED_PROVIDER_IDS
from backend.storage.errors import StorageUnavailableError, StorageUnsupportedError
from backend.storage.file_account_resolution import (
    StorageAccountNotConnectedError,
    StorageAccountNotFoundError,
    StorageAccountProviderMismatchError,
    resolve_file_adapter,
)
from backend.storage.interfaces import StorageOperations


#: Fixed public message for every storage-unavailable response.
#:
#: ``StorageUnavailableError`` details originate in the storage and account
#: layers and can contain internal account IDs, credential references, keyring
#: or provider diagnostics.  That text is never echoed to a client; the
#: original exception is preserved as ``__cause__`` for internal diagnostics
#: (logs and tracebacks only).
STORAGE_UNAVAILABLE_DETAIL = "Storage provider is temporarily unavailable."

#: Fixed public message for a provider this build has no adapter for.
#:
#: Planned providers (ONEDRIVE, DROPBOX, BOX, MEGA) are known limitations, not
#: infrastructure failures: they must answer 400 on every route, including the
#: legacy provider-level routes that resolve through the registry.  A *supported*
#: provider that merely is not registered/reachable keeps answering 503.
UNSUPPORTED_PROVIDER_DETAIL = "The storage provider is not supported by this build."


def resolve_adapter_or_http(db: Session, record) -> StorageOperations:
    """Resolve a record's adapter, mapping account failures to HTTP errors.

    ``record`` is any object exposing ``provider`` and ``provider_account_id``
    (a ``UnifiedFileRecord`` or a request-shaped target).  Legacy records
    (``provider_account_id`` is NULL) resolve through the provider registry;
    managed records resolve through exactly their own storage account and
    never fall back to the registry.
    """
    provider = getattr(record, "provider", None)
    if isinstance(provider, str) and provider in PLANNED_PROVIDER_IDS:
        # Rejected before any account or registry lookup: a planned provider is
        # a client-visible limitation (400), never "temporarily unavailable".
        raise HTTPException(
            status_code=400,
            detail=UNSUPPORTED_PROVIDER_DETAIL,
        )

    try:
        return resolve_file_adapter(db, record)
    except StorageAccountNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="The storage account for this file was not found.",
        ) from exc
    except StorageAccountProviderMismatchError as exc:
        raise HTTPException(
            status_code=409,
            detail="The storage account does not match this file's storage provider.",
        ) from exc
    except StorageAccountNotConnectedError as exc:
        raise HTTPException(
            status_code=503,
            detail="The storage account for this file is not available.",
        ) from exc
    except StorageUnsupportedError as exc:
        # A provider with no adapter implementation (a planned provider, or a
        # record left behind before provider support was validated) is a
        # client-visible limitation, not an internal failure.
        raise HTTPException(
            status_code=400,
            detail="The storage provider for this storage account is not supported.",
        ) from exc
    except StorageUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail=STORAGE_UNAVAILABLE_DETAIL,
        ) from exc
