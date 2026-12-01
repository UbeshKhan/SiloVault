"""T5.2: composite indexes for the activity and AI-task listings.

Revision ID: 88a88392b380
Revises: e4b1a7c93d20
Create Date: 2026-11-29 21:13:54.537403

Why
---
``GET /api/v1/activity`` orders by ``timestamp DESC, id DESC`` and
``GET /api/v1/ai/tasks`` orders by ``created_at DESC, id DESC`` (the same
convention as the file listing, T4.7).  Neither table had an index that began
with the ordering column, so every listing request built a temporary B-tree for
the ORDER BY and then paid the O(offset) skip on deep pages.  These composite
indexes serve the listing order *and* the keyset (row-value) cursor predicate
added by T5.2 in the same change::

    WHERE (timestamp,  id) < (?, ?)   ORDER BY timestamp  DESC, id DESC
    WHERE (created_at, id) < (?, ?)   ORDER BY created_at DESC, id DESC

Adding the activity index
-------------------------
``ix_activity_records_timestamp_id (timestamp, id)`` replaces the older
single-column ``ix_activity_records_timestamp``.  ``timestamp`` is the leading
column of the composite, so the composite strictly covers every access the
single-column index served (``WHERE timestamp = ?``, ``ORDER BY timestamp``,
timestamp range scans); the single-column index is therefore redundant and is
dropped in the same revision to remove a duplicate B-tree and one extra index
entry per insert.  No query that used the old index is left without a covering
index.

Adding the AI-task index
------------------------
``ix_ai_tasks_created_at_id (created_at, id)`` is additive only; the
existing ``ix_ai_tasks_status``, ``ix_ai_tasks_lease_expires`` and
``ix_ai_tasks_file_id`` indexes are kept untouched because they serve the
worker's claim/lease and per-file queries, which the new index does not
duplicate.

Behaviour preservation
----------------------
``CREATE INDEX`` / ``DROP INDEX`` are single statements on SQLite: no table
rebuild, no row copy, no data change.  ``downgrade()`` restores the exact
previous index set.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '88a88392b380'
down_revision: Union[str, Sequence[str], None] = 'e4b1a7c93d20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Composite index for activity pagination
    op.create_index(
        "ix_activity_records_timestamp_id",
        "activity_records",
        ["timestamp", "id"],
    )
    # Drop redundant single-column index
    op.drop_index("ix_activity_records_timestamp", table_name="activity_records")
    
    # Composite index for ai_task pagination
    op.create_index(
        "ix_ai_tasks_created_at_id",
        "ai_tasks",
        ["created_at", "id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop new indexes
    op.drop_index("ix_ai_tasks_created_at_id", table_name="ai_tasks")
    op.drop_index("ix_activity_records_timestamp_id", table_name="activity_records")
    
    # Restore redundant single-column index
    op.create_index(
        "ix_activity_records_timestamp",
        "activity_records",
        ["timestamp"],
    )
