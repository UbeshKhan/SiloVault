"""Account reference integrity for managed storage accounts (T3.8)

Revision ID: c3d8a71f4e29
Revises: b7c4e1a92f30
Create Date: 2026-11-27 14:00:00.000000

Adds ``ON DELETE RESTRICT`` foreign keys from the two tables that can reference
a managed storage account:

* ``unified_file_records.provider_account_id`` -> ``storage_accounts.id``
* ``pending_deletions.provider_account_id``     -> ``storage_accounts.id``

Why
---
Both columns were plain indexed strings, so the API's count-then-delete check
was the only protection against an account being removed while a concurrent
upload (or a concurrent file delete queuing recovery work) still pointed at it.
A check in application code cannot close that window across threads, sessions
or processes; the database can.

RESTRICT (never CASCADE)
------------------------
Account removal must never delete file metadata, pending deletions or physical
files.  ``RESTRICT`` makes SQLite itself refuse the ``DELETE`` while any row
still references the account, which is exactly the required policy and is
enforced per connection once ``PRAGMA foreign_keys=ON`` is set (see
``backend/database.py``).

Compatibility gate
------------------
SQLite cannot ``ADD CONSTRAINT``, so both tables are rebuilt through Alembic's
batch mode.  Before anything is rebuilt the migration checks for existing rows
that reference a missing account.  If any exist it aborts with the offending
IDs, leaving schema and data untouched: nothing is deleted, rewritten or
re-pointed.  Resolve those rows explicitly (restore the account row, or clear
the stale reference with a reviewed data fix) and re-run.

Legacy rows (``provider_account_id IS NULL``) are untouched and remain valid:
the constraint only applies to non-NULL references, so every pre-existing
provider-level record survives byte-for-byte.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision: str = 'c3d8a71f4e29'
down_revision: Union[str, Sequence[str], None] = 'b7c4e1a92f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


#: (table, constraint name) pairs to constrain, in migration order.
_REFERENCES = (
    ("unified_file_records", "fk_unified_file_records_provider_account_id"),
    ("pending_deletions", "fk_pending_deletions_provider_account_id"),
)


def _reject_orphan_references(conn, table: str) -> None:
    """Abort if *table* holds a non-NULL account reference with no account row.

    Runs inside the Alembic-managed transaction, so raising rolls the whole
    migration back: no schema change survives a rejected data set.  The message
    names the offending IDs so an operator can reconcile them deliberately.
    """
    rows = conn.execute(
        text(
            f"SELECT DISTINCT t.provider_account_id FROM {table} AS t "
            "LEFT JOIN storage_accounts AS a ON a.id = t.provider_account_id "
            "WHERE t.provider_account_id IS NOT NULL AND a.id IS NULL "
            "ORDER BY t.provider_account_id"
        )
    ).fetchall()

    if rows:
        sample = ", ".join(repr(row[0]) for row in rows[:20])
        suffix = "" if len(rows) <= 20 else f" (and {len(rows) - 20} more)"
        raise RuntimeError(
            f"Cannot add the account reference constraint to {table}: "
            f"{len(rows)} provider_account_id value(s) reference no storage "
            f"account: {sample}{suffix}. Nothing was changed. Restore the "
            "missing storage_accounts row(s), or clear the stale references "
            "with a reviewed data fix, then re-run this migration."
        )


def upgrade() -> None:
    """Validate references, then add RESTRICT foreign keys via table rebuild."""
    conn = op.get_bind()

    # 1. Fail safely before touching the schema.
    for table, _constraint in _REFERENCES:
        _reject_orphan_references(conn, table)

    # 2. Rebuild each table with the constraint.  Batch mode preserves the
    #    existing columns, indexes, unique and check constraints, and copies
    #    every row unchanged (NULL references stay NULL).
    for table, constraint in _REFERENCES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.create_foreign_key(
                constraint,
                "storage_accounts",
                ["provider_account_id"],
                ["id"],
                ondelete="RESTRICT",
            )


def downgrade() -> None:
    """Drop the two account reference constraints; data is left untouched."""
    for table, constraint in _REFERENCES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(constraint, type_="foreignkey")
