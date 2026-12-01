"""Opaque cursor codec for keyset pagination of the file listing (T5.1b).

A cursor identifies a *position* in the ``created_at DESC, id DESC`` ordering:
the ``(created_at, id)`` pair of the last row the client has already seen.  The
next page is everything strictly after that position.

Why the pair, not just a timestamp
----------------------------------
Several records can share a ``created_at`` value (bulk imports, a seeding run).
``id`` is the primary key, so ``(created_at, id)`` is a total order: no two rows
share it.  Paging on the pair can therefore neither duplicate nor skip a row at
a page boundary, which an equal-timestamp ``created_at`` cursor would.

Why a filter fingerprint
------------------------
A cursor is only meaningful for the filter set it was produced under.  Reusing
"provider=LOCAL" page 2 with "category=Work" would silently return nonsense
(empty or overlapping pages).  The fingerprint makes that a client error.

Safety
------
The token is client-supplied and untrusted: it is decoded defensively, its
version/schema are checked, the id length is bounded, and the timestamp must
match a fixed format exactly.  It carries no SQL and is never interpolated -
the decoded values are bound as parameters.  Note that a forged cursor can only
choose a starting position inside data the caller can already page through; the
fingerprint prevents semantic confusion, not access escalation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

#: Bumped if the payload shape ever changes incompatibly.
CURSOR_VERSION = 1

#: ``UnifiedFileRecord.id`` is ``String(41)`` (``file_<uuid4>``); anything longer
#: cannot be a real id and is rejected before it reaches the query.
MAX_ID_LENGTH = 41

#: Defensive bound on the encoded token size.
MAX_TOKEN_LENGTH = 512

_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class InvalidCursor(ValueError):
    """A cursor is malformed, unsupported, or belongs to different filters.

    The message is safe to show to a client: it names the problem, never the
    token's contents.
    """


@dataclass(frozen=True)
class Cursor:
    """A decoded position in the ``(created_at, id)`` ordering."""

    created_at: datetime
    file_id: str


def filters_fingerprint(
    provider: Optional[str] = None,
    category: Optional[str] = None,
    sync_state: Optional[str] = None,
) -> str:
    """Short stable digest of the filter set a cursor was produced under."""
    raw = "\x1f".join(value or "" for value in (provider, category, sync_state))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def encode_cursor(
    created_at: datetime,
    file_id: str,
    *,
    provider: Optional[str] = None,
    category: Optional[str] = None,
    sync_state: Optional[str] = None,
) -> str:
    """Encode the position of the last returned row as an opaque token."""
    stamp = created_at
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    payload = {
        "v": CURSOR_VERSION,
        "t": stamp.astimezone(timezone.utc).strftime(_TIMESTAMP_FORMAT),
        "i": file_id,
        "f": filters_fingerprint(provider, category, sync_state),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(
    token: str,
    *,
    provider: Optional[str] = None,
    category: Optional[str] = None,
    sync_state: Optional[str] = None,
) -> Cursor:
    """Decode and validate a cursor, or raise :class:`InvalidCursor`."""
    if not isinstance(token, str) or not token:
        raise InvalidCursor("Cursor is empty.")
    if len(token) > MAX_TOKEN_LENGTH:
        raise InvalidCursor("Cursor is too long.")

    padded = token + "=" * (-len(token) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise InvalidCursor("Cursor is not valid base64url.") from exc

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidCursor("Cursor is not valid JSON.") from exc

    if not isinstance(payload, dict):
        raise InvalidCursor("Cursor payload must be an object.")
    if payload.get("v") != CURSOR_VERSION:
        raise InvalidCursor("Cursor version is not supported.")

    stamp_text = payload.get("t")
    file_id = payload.get("i")
    fingerprint = payload.get("f")
    if not isinstance(stamp_text, str) or not isinstance(file_id, str):
        raise InvalidCursor("Cursor is missing its position.")
    if not isinstance(fingerprint, str):
        raise InvalidCursor("Cursor is missing its filter fingerprint.")
    if not file_id or len(file_id) > MAX_ID_LENGTH:
        raise InvalidCursor("Cursor id is not valid.")

    try:
        stamp = datetime.strptime(stamp_text, _TIMESTAMP_FORMAT).replace(
            tzinfo=timezone.utc
        )
    except ValueError as exc:
        raise InvalidCursor("Cursor timestamp is not valid.") from exc

    if fingerprint != filters_fingerprint(provider, category, sync_state):
        raise InvalidCursor("Cursor does not match the requested filters.")

    return Cursor(created_at=stamp, file_id=file_id)
