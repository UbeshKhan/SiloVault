"""Generic keyset-pair cursor codec for T5.2 (activity + AI-task listings).

Mirrors the T5.1b file-cursor design -- an opaque base64url JSON token carrying
an ordering pair plus a filter fingerprint -- but is deliberately independent
of :mod:`backend.services.file_cursor` so the T5.1b implementation is never
modified.  The same safety properties apply: the token is client-supplied and
untrusted, it carries no SQL, every decoded value is bound as a parameter, and
a fingerprint prevents a cursor from being reused under different filters.

A cursor identifies the *position* of the last row the client has seen in the
``(ordering_key, id) DESC`` ordering.  The next page is everything strictly
before that position::

    WHERE (ts, id) < (:cursor_ts, :cursor_id)
    ORDER BY ts DESC, id DESC

Because ``id`` is the primary key, ``(ts, id)`` is a total order, so equal
timestamps never cause a duplicate or a gap at a page boundary.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

#: Bumped if the payload shape ever changes incompatibly.
CURSOR_VERSION = 1

#: Defensive bound on the encoded token size.
MAX_TOKEN_LENGTH = 512

_TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class InvalidCursor(ValueError):
    """A cursor is malformed, unsupported, or belongs to different filters.

    The message is safe to show to a client: it names the problem, never the
    token's contents.
    """


@dataclass(frozen=True)
class Cursor:
    """A decoded position in the ``(ordering_key, id)`` ordering."""

    key1: datetime  # ordering key 1 (``timestamp`` / ``created_at``), UTC
    key2: str       # ordering key 2 (primary key)


def filters_fingerprint(filters: Dict[str, Optional[str]]) -> str:
    """Short stable digest of the filter set a cursor was produced under.

    ``filters`` must carry a *fixed* set of keys per endpoint (each present,
    possibly ``None`` when unfiltered) so that distinct filter combinations
    always yield distinct fingerprints.
    """
    raw = "\x1f".join(f"{k}={(filters[k] or '')}" for k in sorted(filters.keys()))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def encode_cursor(
    key1: datetime,
    key2: str,
    *,
    filters: Dict[str, Optional[str]],
    id_max_len: int,
) -> str:
    """Encode the position of the last returned row as an opaque token."""
    if not key2 or len(key2) > id_max_len:
        raise ValueError("Cursor ordering key (id) is not valid.")
    stamp = key1
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    payload = {
        "v": CURSOR_VERSION,
        "k1": stamp.astimezone(timezone.utc).strftime(_TS_FORMAT),
        "k2": key2,
        "f": filters_fingerprint(filters),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(
    token: str,
    *,
    filters: Dict[str, Optional[str]],
    id_max_len: int,
    id_label: str = "id",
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

    key1_text = payload.get("k1")
    key2 = payload.get("k2")
    fingerprint = payload.get("f")
    if not isinstance(key1_text, str) or not isinstance(key2, str):
        raise InvalidCursor("Cursor is missing its position.")
    if not isinstance(fingerprint, str):
        raise InvalidCursor("Cursor is missing its filter fingerprint.")
    if not key2 or len(key2) > id_max_len:
        raise InvalidCursor(f"Cursor {id_label} is not valid.")

    try:
        stamp = datetime.strptime(key1_text, _TS_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise InvalidCursor("Cursor timestamp is not valid.") from exc

    if fingerprint != filters_fingerprint(filters):
        raise InvalidCursor("Cursor does not match the requested filters.")

    return Cursor(key1=stamp, key2=key2)
