"""Activity history and audit-log endpoints.

Real implementation backed by the SQLite ``activity_records`` table via the
:class:`ActivityRecord` model. Activities are written only for operations that
have reached their defined success point (see
:mod:`backend.services.activity`).
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models.activity import ActivityRecord
from backend.schemas import ActivityListResponse
from backend.services.cursor_codec import (
    InvalidCursor,
    decode_cursor,
    encode_cursor,
)

router = APIRouter(prefix="/activity", tags=["activity"])

# Maximum page size to keep responses bounded.
_MAX_LIMIT = 100

# ``ActivityRecord.id`` is ``String(41)`` (``act_<uuid4>``); anything longer
# cannot be a real activity id and is rejected before it reaches the query.
_MAX_ACTIVITY_ID_LEN = 41


@router.get("", response_model=ActivityListResponse)
async def list_activity(
    action_type: Optional[str] = Query(
        None,
        description="Filter by action type: UPLOAD, DOWNLOAD, or DELETE.",
    ),
    limit: int = Query(
        50, ge=1, le=_MAX_LIMIT, description="Maximum number of items to return."
    ),
    offset: int = Query(0, ge=0, description="Number of items to skip."),
    pagination: Literal["offset", "cursor"] = Query(
        "offset",
        description=(
            "Pagination mode. 'offset' (default) uses limit/offset; "
            "'cursor' uses the opaque next_cursor from a previous response."
        ),
    ),
    cursor: Optional[str] = Query(
        None,
        description=(
            "Opaque cursor for the next page. Only valid together with "
            "pagination=cursor, and not with a non-zero offset."
        ),
    ),
    db: Session = Depends(get_db),
) -> ActivityListResponse:
    """List activity records with pagination and optional filtering.

    Results are ordered newest-first by ``timestamp`` with a stable secondary
    sort by ``id``, so page boundaries are deterministic even when records
    share a timestamp.

    Two pagination modes exist:

    * **offset (default)** - ``limit``/``offset`` exactly as before. Deep
      offsets still cost time proportional to the offset.
    * **cursor (opt-in)** - request ``pagination=cursor``. Omit ``cursor`` for
      the first page; thereafter pass the ``next_cursor`` value from the
      previous response. The next page is the rows before that position in the
      ``(timestamp, id)`` ordering, so the cost does not grow with depth.
      ``next_cursor`` is ``None`` when the last page has been reached.

    Parameters
    ----------
    action_type:
        Optional filter restricting results to a single action type.
    limit:
        Maximum number of items to return (1..100).
    offset:
        Number of items to skip from the start of the ordered result set
        (offset mode only).
    pagination:
        ``"offset"`` (default) or ``"cursor"``.
    cursor:
        Opaque cursor for the next page (cursor mode only).

    Returns
    -------
    ActivityListResponse
        Paginated list of activity records including the total count that
        matches the applied filters, and (cursor mode only) ``next_cursor``.
    """
    stmt = select(ActivityRecord)
    count_stmt = select(func.count(ActivityRecord.id))
    # A fixed filter key set so the cursor's fingerprint is deterministic.
    filters = {"action_type": action_type}

    if action_type:
        stmt = stmt.where(ActivityRecord.action_type == action_type)
        count_stmt = count_stmt.where(ActivityRecord.action_type == action_type)

    stmt = stmt.order_by(
        ActivityRecord.timestamp.desc(),
        ActivityRecord.id.desc(),
    )

    if cursor is not None and pagination != "cursor":
        # A stray cursor must not silently switch an offset client into keyset
        # mode; reject it instead of changing behaviour.
        raise HTTPException(
            status_code=422,
            detail="'cursor' requires pagination=cursor.",
        )

    next_cursor: Optional[str] = None

    if pagination == "cursor":
        # --- Keyset ("search after") mode: explicitly requested, opt-in. ---
        if offset:
            raise HTTPException(
                status_code=422,
                detail="'cursor' cannot be combined with a non-zero 'offset'.",
            )
        position = None
        if cursor is not None:
            try:
                position = decode_cursor(
                    cursor,
                    filters=filters,
                    id_max_len=_MAX_ACTIVITY_ID_LEN,
                    id_label="activity id",
                )
            except InvalidCursor as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        # Row-value comparison, served from
        # ix_activity_records_timestamp_id with a SEARCH/ordered walk.
        if position is not None:
            stmt = stmt.where(
                tuple_(ActivityRecord.timestamp, ActivityRecord.id)
                < (position.key1, position.key2)
            )
        # One extra row tells us whether a further page exists, without a count.
        page = list(db.execute(stmt.limit(limit + 1)).scalars().all())
        has_more = len(page) > limit
        items = page[:limit]
        if has_more and items:
            last = items[-1]
            next_cursor = encode_cursor(
                last.timestamp,
                last.id,
                filters=filters,
                id_max_len=_MAX_ACTIVITY_ID_LEN,
            )
    else:
        # --- Offset mode (default, unchanged). ---
        stmt = stmt.limit(limit).offset(offset)
        items = db.execute(stmt).scalars().all()

    total = db.execute(count_stmt).scalar_one()

    return ActivityListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        next_cursor=next_cursor,
    )


@router.post("/rollback/{activity_id}")
async def rollback_activity(activity_id: str):
    """Request rollback of a previous move or rename operation.

    Rollback is intentionally NOT implemented at M1: the activity history is
    read-only audit data, and reversible operations require provider adapters
    that do not yet exist. The route is retained for API stability so the
    frontend can keep calling it once rollback is wired up.
    """
    return {
        "status": "placeholder",
        "message": "Activity rollback is not yet implemented at M1.",
        "activity_id": activity_id,
    }