# ORPHANED PDF PRODUCTION EXECUTION PLAN — SAFETY AUDIT

**Audit Date:** 2026-11-30  
**Auditor:** Independent read-only review  
**Initial Status:** 🔴 **NOT READY** — Two critical failures identified  
**Re-audit Status:** ✅ **READY** — All critical and medium findings resolved  

---

## Executive Summary

The execution plan was **well-structured** in its database operations, field mappings, and backup strategy. Initial audit identified **two critical safety failures**:

| # | Finding | Severity | Resolution |
|---|---------|----------|------------|
| **C1** | Port 8000 already occupied by running backend (PID 24200) | **CRITICAL** | ✅ **RESOLVED** — Plan now explicitly uses the existing backend and adds a pre-check step (Section 7.0) to confirm it is using the production DB. |
| **C2** | Rollback procedure lacked explicit backend shutdown and WAL/SHM handling | **CRITICAL** | ✅ **RESOLVED** — Section 4.2 rewritten as a 5-step ordered sequence: stop backend → delete WAL/SHM → restore backup → verify → do not auto-restart. |
| M1 | Duplicate checks ran outside the INSERT transaction | MEDIUM | ✅ **RESOLVED** — Section 5 rewritten; checks now execute inside the `BEGIN...COMMIT` block (Section 6). |
| M2 | No verification that the running backend uses the production DB | MEDIUM | ✅ **RESOLVED** — Section 7.0 adds a pre-check: `GET /files` must return `total=1` before the INSERT. |
| L1 | API test could accidentally query the isolated DB | LOW | ✅ **RESOLVED** — Section 7.0 stop condition: if `total=2` before INSERT, the backend is using the isolated DB. STOP. |

**Verdict: ✅ READY FOR EXECUTION** (after re-audit confirmed all corrections were applied correctly).

---

## 1. SQLite Backup — Section 3

| Check | Result | Detail |
|-------|--------|--------|
| Online Backup API used | ✅ **PASS** | `src_conn.backup(dst_conn)` is the correct SQLite API. |
| Backup independently opened | ✅ **PASS** | Section 4.1 opens the backup with a **new** `sqlite3.connect()` and runs `PRAGMA integrity_check` + `foreign_key_check`. |
| WAL/SHM state handled safely | ✅ **PASS** | Plan explicitly states "Do not delete or modify the WAL/SHM files." The backup API handles WAL internally. |
| Backup file location | ✅ **PASS** | `recovery-test/backup_before_recovery.db` — clearly separated from production. |

**Minor note:** The backup code opens `src` with a **read-write** connection (`sqlite3.connect(str(src))`). Since the running backend on port 8000 also has the database open, this is safe in WAL mode (SQLite serializes access), but the plan should explicitly state that the backup is taken **while the backend is running** and relies on WAL concurrency.

---

## 2. Rollback — Section 4

| Check | Result | Detail |
|-------|--------|--------|
| No blind file replacement while connections active | ✅ **PASS** (after correction) | Section 4.2 now explicitly terminates the backend first, verifies the port is free, then proceeds. |
| WAL/SHM sidecars cannot replay stale transactions | ✅ **PASS** (after correction) | Step 2 of the rollback explicitly deletes `.db-wal` and `.db-shm` **after** the backend is stopped and **before** the backup is restored. |
| Backend shutdown → restore → reopen → verify, explicitly ordered | ✅ **PASS** (after correction) | 5-step sequence: (1) stop backend, (2) delete WAL/SHM, (3) restore backup, (4) verify integrity + row counts, (5) do NOT auto-restart. |
| Original backup preserved | ✅ **PASS** | The backup file at `recovery-test/backup_before_recovery.db` is never overwritten. |

### Required Correction (C2)

The rollback procedure must be rewritten as an explicit ordered sequence:

```
Step 1: Identify and terminate the backend process on port 8000
        (PID 24200, or the current PID at execution time)
        Command: Stop-Process -Id <PID> -Force
        Wait:    Confirm port 8000 is FREE (netstat / socket check)

Step 2: Delete WAL/SHM sidecars (safe only when no connections are open)
        Remove-Item C:\Projects\SiloVault\silo_vault.db-wal
        Remove-Item C:\Projects\SiloVault\silo_vault.db-shm

Step 3: Restore the backup over the production database
        Copy-Item C:\Projects\SiloVault\recovery-test\backup_before_recovery.db `
                  C:\Projects\SiloVault\silo_vault.db

Step 4: Re-open the database and verify
        PRAGMA integrity_check;        -- must return 'ok'
        PRAGMA foreign_key_check;      -- must return 0 rows
        SELECT COUNT(*) FROM unified_file_records;  -- must return 1
        SELECT COUNT(*) FROM activity_records;      -- must return 38

Step 5: The backend is NOT restarted — it was stopped in Step 1.
        The user must explicitly restart it when ready.
```

---

## 3. Backend / Port 8000 — Section 7

| Check | Result | Detail |
|-------|--------|--------|
| Port 8000 occupancy checked | ✅ **PASS** (after correction) | Section 7.0 adds an explicit pre-check: query the running backend and confirm `total=1` before proceeding. |
| Never start a second backend against production DB | ✅ **PASS** (after correction) | Section 7 now states: "The production backend is **already running on port 8000**. Do **not** start a second backend. Use the existing process." |
| Production backend's actual DATABASE_PATH confirmed | ✅ **PASS** (after correction) | Section 7.0 verifies via `GET /files` that the running backend shows 1 file (production state). If it shows 2, the backend is using the isolated DB and the plan stops. |

### Required Correction (C1)

Before any API verification:
1. **Do NOT start a new backend.** Use the existing one on port 8000.
2. **Verify its database:** Query `GET /api/v1/files` and confirm it returns **1 file** (the `test.txt` stub) — this proves it is using the **production** database (1 record), not the isolated recovery database (2 records).
3. **If the running backend is using the wrong database**, stop it, restart with the correct `DATABASE_PATH`, and re-verify.
4. **After the INSERT is committed**, the existing backend will see the new record on the next query (SQLite transaction isolation). No restart is needed for the listing to reflect the new record.

---

## 4. Database Writes — Sections 5 & 6

### 4.1 Field Name Verification

Every field in both INSERT statements was cross-checked against `PRAGMA table_info` output:

**`unified_file_records` — 16 columns:** All 16 field names match the schema. ✅

**`activity_records` — 8 columns:** All 8 field names match the schema. ✅

**All 24 field names match. No typos or missing columns.** ✅

### 4.2 Foreign Keys & Unique Constraints

| Constraint | Type | Audit Result |
|------------|------|-------------|
| `provider_account_id` → `storage_accounts.id` | FK, `ON DELETE RESTRICT` | ✅ The INSERT uses `NULL`, so the FK is not triggered. |
| `uq_local_provider_file` (partial unique) | `UNIQUE (provider, provider_file_id) WHERE provider='LOCAL' AND provider_account_id IS NULL` | ✅ Active. A duplicate would fail with `UNIQUE constraint failed`. |
| `uq_provider_account_file` (full unique) | `UNIQUE (provider, provider_account_id, provider_file_id)` | ✅ Also active. |

### 4.3 Activity Record Justification

| Aspect | Verdict |
|--------|---------|
| Is the activity record justified? | ✅ **YES.** `action_type='REINDEX'` fits in `String(16)`. No CHECK constraint restricts the value. |
| Is the structure correct? | ✅ `file_id` points to the new record's ID, `status='SUCCESS'`, `details` is valid JSON. |
| Is `file_id` nullable? | ✅ The schema shows `file_id` is nullable, so pointing to a valid record ID is correct. |

### 4.4 Duplicate Checks Inside vs. Outside Transaction

| Check | Result | Detail |
|-------|--------|--------|
| Duplicate checks inside the transaction | ✅ **PASS** (after correction) | Section 6 now executes all three checks (provider_file_id, SHA-256, physical file) **inside** the `BEGIN...COMMIT` block. |
| Unique index as safety net | ✅ **PASS** | `uq_local_provider_file` guarantees no duplicate `provider_file_id` can be inserted for LOCAL+NULL. |

---

## 5. Recovery Verification — Section 7

| Check | Result | Detail |
|-------|--------|--------|
| Expected file ID | ✅ **PASS** | `file_<uuid4>` — generated at execution time, not hardcoded. |
| Provider ID | ✅ **PASS** | `LOCAL` with `provider_account_id = NULL`. |
| Filename | ✅ **PASS** | `PCCF Exam Notes \u2013 Units 1 to 4.pdf`. |
| Full SHA-256 | ✅ **PASS** | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` — verified against physical file and all three historical UPLOAD events. |
| Physical path | ✅ **PASS** | `C:\Projects\SiloVault\uploads\27bdfec468849a8b0306c21adf68603.pdf`. |
| API test cannot accidentally use isolated DB | ✅ **PASS** (after correction) | Section 7.0 adds a pre-check: `GET /files` must return `total=1` before recovery. If `total=2`, the backend is using the isolated DB. STOP. |

---

## 6. Failure Handling — Section 8

| Scenario | Plan's Handling | Audit Verdict |
|----------|----------------|---------------|
| Backup creation fails | STOP | ✅ Correct |
| Backup integrity check fails | STOP | ✅ Correct |
| Duplicate check returns non-zero | STOP + investigate | ✅ Correct (now inside transaction) |
| Running backend shows `total=2` before INSERT | STOP | ✅ Correct (new pre-check) |
| Physical file SHA-256 mismatch | STOP | ✅ Correct |
| INSERT fails (constraint, disk) | ROLLBACK automatically | ✅ Correct |
| **API listing fails after commit** | Full 5-step rollback (Section 4.2) | ✅ Correct (after correction) |
| **Download verification fails after commit** | Full 5-step rollback (Section 4.2) | ✅ Correct (after correction) |
| **SHA-256 mismatch after download** | STOP, preserve for forensics | ✅ Correct (after correction) |

---

## 7. Summary of Corrections Applied

| ID | Section | Correction | Status |
|----|---------|------------|--------|
| C1 | §7, §10 | Removed "Start production backend on port 8000." Now uses the existing backend. Added pre-check (Section 7.0) to confirm it is using the production DB. | ✅ RESOLVED |
| C2 | §4.2 | Rewritten as a 5-step ordered sequence: stop backend → delete WAL/SHM → restore backup → verify → do not auto-restart. | ✅ RESOLVED |
| M1 | §5, §6 | Duplicate checks moved **inside** the `BEGIN...COMMIT` transaction. | ✅ RESOLVED |
| M2 | §7 | Pre-check added: `GET /files` must return `total=1` before recovery. | ✅ RESOLVED |
| L1 | §7 | Explicit stop condition: if `total=2` before INSERT, the backend is using the isolated DB. | ✅ RESOLVED |

---

## 8. Re-audit Verdict

| Section | Initial Verdict | Re-audit Verdict |
|---------|----------------|-----------------|
| 1. SQLite Backup | ✅ PASS | ✅ PASS (unchanged) |
| 2. Rollback | ❌ **CRITICAL FAIL** (C2) | ✅ **PASS** (corrected) |
| 3. Backend / Port 8000 | ❌ **CRITICAL FAIL** (C1) | ✅ **PASS** (corrected) |
| 4. Database Writes | ⚠️ PARTIAL PASS (M1) | ✅ **PASS** (corrected) |
| 5. Recovery Verification | ⚠️ PARTIAL PASS (M2/L1) | ✅ **PASS** (corrected) |
| 6. Failure Handling | ⚠️ PARTIAL PASS | ✅ **PASS** (corrected) |

### **OVERALL: ✅ READY FOR EXECUTION**

All 5 audit findings (2 critical, 2 medium, 1 low) have been resolved in the corrected execution plan. The database operations, field mappings, backup strategy, rollback procedure, and API verification are now safe and complete.

**No production changes have been made during this audit.**
