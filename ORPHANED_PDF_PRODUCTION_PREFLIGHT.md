# ORPHANED PDF PRODUCTION PREFLIGHT REPORT

**Date:** 2026-11-30  
**Status:** READ-ONLY PREFLIGHT — No production changes made  
**Workspace:** `C:\Projects\SiloVault`

---

## 1. Rehearsal Verification Results

### 1.1 What the rehearsal tested

The isolated rehearsal (`recovery-test/recovery_rehearsal.py`) verified:

| Check | Method | Result |
|-------|--------|--------|
| Physical PDF SHA-256 matches expected | `hashlib.sha256` on raw bytes | ✅ PASS |
| Physical PDF size is 814,051 bytes | `os.path.getsize` | ✅ PASS |
| Three matching UPLOAD events exist in `activity_records` | SQL `json_extract` on details | ✅ PASS |
| No existing record for this `provider_file_id` | SQL COUNT query | ✅ PASS |
| Production DB copy integrity | `PRAGMA integrity_check` | ✅ `ok` |
| Production DB copy FK integrity | `PRAGMA foreign_key_check` | ✅ 0 violations |
| INSERT succeeds on copy (transaction-based) | `BEGIN` / `COMMIT` | ✅ PASS |
| Record visible after INSERT | `SELECT * FROM unified_file_records WHERE id = ?` | ✅ PASS |
| `provider_file_id` resolves to physical file | Path existence check | ✅ PASS |
| SHA-256: DB record = physical file = upload events | Triple comparison | ✅ PASS |
| No unrelated records changed | Row count deltas: +1 UFR, +1 AR, +0 PD | ✅ PASS |
| Production DB unchanged after rehearsal | Read-only re-check of counts | ✅ PASS |

### 1.2 What the rehearsal did NOT test

The rehearsal operated on an **isolated database copy** — no running backend, no HTTP requests. The following were verified by **SQL inspection only**, not through the actual API:

| Check | Method Used | What Was NOT Done | Risk |
|-------|-------------|-------------------|------|
| `GET /files` listing | `SELECT * FROM unified_file_records` | No running FastAPI backend | LOW — query path is identical |
| `GET /files/{id}/download` | `Path(uploads_dir / provider_file_id).is_file()` | No HTTP download call | LOW — path resolution is deterministic |
| Downloaded bytes SHA-256 | Physical file SHA-256 comparison | No actual byte transfer through API | LOW — `LocalAdapter.download` reads file directly |

**Post-recovery verification required** (execute after production INSERT):

1. Start the backend: `cd C:\Projects\SiloVault && python -m backend.main`
2. Call `GET http://127.0.0.1:8000/api/v1/files` — confirm the PCCF PDF appears
3. Call `GET http://127.0.0.1:8000/api/v1/files/{new_id}/download` — confirm 200
4. Compute SHA-256 of downloaded bytes — confirm `39351bab…d8636`
5. Confirm the physical file in `uploads/` is unchanged

---

## 2. Production Database State (Read-Only)

### 2.1 Current record counts

| Table | Count |
|-------|-------|
| `unified_file_records` | 1 |
| `activity_records` | 38 |
| `pending_deletions` | 0 |
| `storage_accounts` | 0 |
| `ai_tasks` | 0 |

### 2.2 Duplicate checks

| Check | Result |
|-------|--------|
| Record with `provider_file_id = '27bdfec4…pdf'` | **None** — safe to INSERT |
| Record with SHA-256 `39351bab…` | **None** — no content duplicate |
| Physical file exists at `uploads/27bdfec4…pdf` | **Yes** (814,051 bytes) |
| Physical file SHA-256 matches expected | **Yes** |

### 2.3 Database integrity

| Check | Result |
|-------|--------|
| `PRAGMA integrity_check` | `ok` |
| `PRAGMA foreign_key_check` | 0 violations |

### 2.4 WAL/SHM file status

| File | Status |
|------|--------|
| `silo_vault.db-wal` | **EXISTS** (0 bytes — empty) |
| `silo_vault.db-shm` | **EXISTS** (32,768 bytes) |

> **Critical:** A WAL file is present (even though empty). A plain `shutil.copy2()` of the `.db` file alone does **not** guarantee a consistent backup if the WAL contains uncheckpointed pages. The backup procedure below uses the SQLite Backup API to handle this correctly.

---

## 3. Exact Proposed Database Changes

### 3.1 INSERT into `unified_file_records`

```sql
INSERT INTO unified_file_records (
    id, provider, provider_account_id, provider_file_id,
    name, logical_path, mime_type, size_bytes, sha256,
    category, tags, sync_state, created_at, updated_at,
    last_indexed_at, provider_metadata
) VALUES (
    'file_<uuid4>',          -- generated at execution time
    'LOCAL',
    NULL,
    '27bdfec4688849a8b0306c21adf68603.pdf',
    'PCCF Exam Notes \u2013 Units 1 to 4.pdf',
    '/PCCF Exam Notes \u2013 Units 1 to 4.pdf',
    'application/pdf',
    814051,
    '39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636',
    NULL,
    '[]',
    'LOCAL',
    <current UTC timestamp>,
    <current UTC timestamp>,
    <current UTC timestamp>,
    NULL
);
```

### 3.2 INSERT into `activity_records`

```sql
INSERT INTO activity_records (
    id, action_type, file_id, file_name, provider, status,
    timestamp, details
) VALUES (
    'act_<uuid4>',
    'REINDEX',
    'file_<uuid4>',         -- same ID as the record above
    'PCCF Exam Notes \u2013 Units 1 to 4.pdf',
    'LOCAL',
    'SUCCESS',
    <current UTC timestamp>,
    '{"source": "orphan_recovery", "sha256": "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636"}'
);
```

### 3.3 Expected row count changes

| Table | Before | After | Delta |
|-------|--------|-------|-------|
| `unified_file_records` | 1 | 2 | +1 |
| `activity_records` | 38 | 39 | +1 |
| `pending_deletions` | 0 | 0 | 0 |

---

## 4. Comparison: Proposed INSERT vs. Isolated Rehearsal

The proposed production INSERT is **identical** to the one that succeeded on the isolated copy:

| Field | Rehearsal value | Proposed production value | Match |
|-------|----------------|--------------------------|-------|
| `provider` | `LOCAL` | `LOCAL` | ✅ |
| `provider_account_id` | `NULL` | `NULL` | ✅ |
| `provider_file_id` | `27bdfec4…pdf` | `27bdfec4…pdf` | ✅ |
| `name` | `PCCF Exam Notes – Units 1 to 4.pdf` | same | ✅ |
| `logical_path` | `/PCCF Exam Notes – Units 1 to 4.pdf` | same | ✅ |
| `mime_type` | `application/pdf` | `application/pdf` | ✅ |
| `size_bytes` | `814051` | `814051` | ✅ |
| `sha256` | `39351bab…d8636` | `39351bab…d8636` | ✅ |
| `sync_state` | `LOCAL` | `LOCAL` | ✅ |
| `id` | `file_ca502f73…` (rehearsal) | `file_<new uuid4>` (production) | Different by design |
| `activity action_type` | `REINDEX` | `REINDEX` | ✅ |

The only difference is the `id` values (UUIDs), which are generated fresh at execution time. The data content is identical.

---

## 5. Duplicate Prevention

The database has a **partial unique index** that prevents accidental duplicates:

```sql
CREATE UNIQUE INDEX uq_local_provider_file
  ON unified_file_records (provider, provider_file_id)
  WHERE provider = 'LOCAL' AND provider_account_id IS NULL
```

This means:
- A second INSERT with the same `provider_file_id` and `provider = 'LOCAL'` and `provider_account_id IS NULL` will **fail** with `UNIQUE constraint failed`
- The rehearsal already confirmed no record exists for this `provider_file_id`
- The operation is **safe to repeat**: if run twice, the second attempt will be rejected by the database

---

## 6. Backup and Rollback Procedure

### 6.1 Backup (before recovery)

Because WAL/SHM files exist, a plain file copy is **not** sufficient:

```python
import sqlite3, shutil
from pathlib import Path

src = Path(r"C:\Projects\SiloVault\silo_vault.db")
dst = Path(r"C:\Projects\SiloVault\recovery-test\backup_before_recovery.db")

# Use SQLite Online Backup API — handles WAL/SHM atomically
src_conn = sqlite3.connect(str(src))
dst_conn = sqlite3.connect(str(dst))
with dst_conn:
    src_conn.backup(dst_conn)
dst_conn.close()
src_conn.close()
```

This produces a **consistent snapshot** regardless of WAL state. The `.db-wal` and `.db-shm` files are **not** copied (they are runtime artifacts, not part of the logical database).

### 6.2 Rollback (if recovery fails)

```python
import shutil
from pathlib import Path

backup = Path(r"C:\Projects\SiloVault\recovery-test\backup_before_recovery.db")
prod   = Path(r"C:\Projects\SiloVault\silo_vault.db")

# Stop the backend first (no concurrent writers)
shutil.copy2(str(backup), str(prod))
# WAL/SHM files will be recreated on next open
```

### 6.3 Verification after rollback

```sql
PRAGMA integrity_check;        -- must return 'ok'
PRAGMA foreign_key_check;      -- must return 0 rows
SELECT COUNT(*) FROM unified_file_records;  -- must return 1
SELECT COUNT(*) FROM activity_records;      -- must return 38
```

---

## 7. Risks and Unresolved Questions

| # | Risk / Question | Severity | Mitigation |
|---|-----------------|----------|------------|
| 1 | WAL file present (0 bytes) — plain copy is unsafe | MEDIUM | Use SQLite Backup API (Section 6.1) |
| 2 | Five text files remain unrecovered | LOW | Out of scope for this recovery |
| 3 | Stub record `test.txt` (`provider_file_id = 'test_id'`) will 404 on download | MEDIUM | Separate cleanup task; not mixed with this recovery |
| 4 | No live API testing was performed in rehearsal | LOW | Post-recovery verification: start backend, call `GET /files`, download the PDF, verify SHA-256 |
| 5 | The physical PDF's mtime (10:13:39) predates the first UPLOAD event (11:11:13) | LOW | Content is verified by SHA-256; origin does not affect data integrity |
| 6 | `activity_records` DELETE events have `file_id = None` | LOW | By design (intentional per `files.py` line 704); does not affect recovery |

---

## 8. Explicit Confirmation

**No production database changes were made during this preflight.**

- Production `silo_vault.db` was opened in **read-only URI mode** (`mode=ro`)
- No INSERT, UPDATE, or DELETE was executed against the production database
- No WAL/SHM files were modified
- No physical files in `uploads/` were moved, renamed, or modified
- No source code was changed
- No migrations were run

**Status: AWAITING EXPLICIT APPROVAL to execute production recovery.**

---

## Appendix: Recovery Artifacts

| File | Purpose |
|------|---------|
| `recovery-test/recovery_rehearsal.py` | Isolated rehearsal script (already executed) |
| `recovery-test/rehearsal_results.json` | Machine-readable rehearsal results |
| `recovery-test/preflight_check.py` | This preflight inspection script |
| `recovery-test/preflight_results.json` | Machine-readable preflight results |
| `recovery-test/silo_vault.db` | Isolated rehearsal database copy (contains the test record) |
| `recovery-test/backup_before_recovery.db` | Will be created during production backup step |
