"""Composite index for the file listing order (T5.1a)

Revision ID: e4b1a7c93d20
Revises: c3d8a71f4e29
Create Date: 2026-11-28 21:00:00.000000

Adds ``ix_unified_file_records_created_at_id`` on
``unified_file_records(created_at, id)``.

Why
---
``GET /api/v1/files`` orders by ``created_at DESC, id DESC`` and pages with
``LIMIT``/``OFFSET``.  Before this index no index on the table began with
``created_at``, so SQLite scanned the whole table and built a temporary B-tree
for the ORDER BY on every request (T4.6/T4.7 evidence: 1,108-1,671 ms P50 at
OFFSET 25,000-49,900 on 50,000 rows, plan ``SCAN`` + ``USE TEMP B-TREE FOR
ORDER BY``).  The composite index lets SQLite read rows in index order and drop
the sort entirely.

Declared ascending on purpose
-----------------------------
SQLite can scan an index in reverse, so ``(created_at, id)`` ascending serves
``created_at DESC, id DESC``; no ``DESC`` keyword is needed.  ``id`` after
``created_at`` makes the key a total order, so rows sharing a timestamp have a
deterministic position and page boundaries cannot skip or duplicate them.

What this does NOT do
---------------------
The index removes the *sort*, not the *skip*.  A page at OFFSET n still walks n
index entries and fetches their table rows, so deep offsets remain
depth-dependent (T4.7 measured 0.20 / 3.68 / 7.18 ms at OFFSET 0 / 25,000 /
49,900 on the indexed copy).  Cost that is independent of depth requires cursor
pagination (T5.1b), which this revision deliberately does not add.

Behaviour preservation
----------------------
No data is rewritten, no column changes, no other index is dropped.  Existing
``LIMIT``/``OFFSET`` semantics, filters (provider/category/sync_state) and the
response shape are untouched; only the query plan changes.
"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "e4b1a7c93d20"
down_revision: Union[str, Sequence[str], None] = "c3d8a71f4e29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INDEX_NAME = "ix_unified_file_records_created_at_id"
_TABLE = "unified_file_records"
_COLUMNS = ["created_at", "id"]


def upgrade() -> None:
    """Create the composite index serving the file listing order.

    ``CREATE INDEX`` is a single statement on SQLite: no table rebuild, no row
    copy, no change to existing data.  On the 50,000-row T4.6 dataset this took
    183.6 ms; on a small database it is effectively instantaneous.
    """
    op.create_index(_INDEX_NAME, _TABLE, _COLUMNS, unique=False)


def downgrade() -> None:
    """Drop the composite index; the schema returns to the previous revision."""
    op.drop_index(_INDEX_NAME, table_name=_TABLE)
