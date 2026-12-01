# ORPHANED PDF FINAL PRODUCTION READINESS

**Date:** 2026-11-30  
**Status:** READ-ONLY ASSESSMENT — No production changes made  
**Workspace:** `C:\Projects\SiloVault`

---

## 1. Running Backend Process Identification

### 1.1 Process Tree

The production backend on port 8000 consists of **three** related processes:

| PID | Role | Parent | Command Line |
|-----|------|--------|--------------|
| **9488** | uvicorn reloader (parent) | 16448 (shell) | `.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000` |
| **24200** | uvicorn worker (child) | 9488 | `.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000` |
| **21876** | multiprocessing child | 24200 | `python.exe -c "from multiprocessing.spawn import spawn_main; spawn_main(parent_pid=24200, ...)"` |

### 1.2 Database Path Confirmation

- **`.env` file:** `DATABASE_PATH=silo_vault.db` (relative to workspace root)
- **Resolved path:** `C:\Projects\SiloVault\silo_vault.db`
- **API verification:** `GET /api/v1/files` returns `total=1` (the `test.txt` stub) — confirms the backend is using the **production** database, not the isolated `recovery-test/silo_vault.db` (which would show `total=2`).

**✅ VERIFIED: The running backend (PID 24200) is using the production database.**

---

## 2. No Second Backend or Unrelated Database Users

| Check | Result |
|-------|--------|
| All Python processes on system | Only 3 related to the backend (PIDs 9488, 24200, 21876) |
| Port 8000 listeners | Only PID 24200 (the uvicorn worker) |
| Isolated backend on port 8001 | Terminated (from Stage 3.4 API verification) |
| Any other process opening `silo_vault.db` | None detected |

**✅ VERIFIED: No second backend or unrelated process is using the production database.**

---

## 3. Exact Safe Execution Sequence

### Step 1: Consistent SQLite Online Backup

```python
import sqlite3
from pathlib import Path

src = Path(r"C:\Projects\SiloVault\silo_vault.db")
dst = Path(r"C:\Projects\SiloVault\recovery-test\backup_before_recovery.db")

src_conn = sqlite3.connect(str(src))
dst_conn = sqlite3.connect(str(dst))
with dst_conn:
    src_conn.backup(dst_conn)
dst_conn.close()
src_conn.close()
```

> **Note:** This is safe to run **while the backend is running** — SQLite WAL mode serializes access. The Backup API handles WAL internally.

### Step 2: Verify Backup Integrity

```sql
-- Open the backup independently
PRAGMA integrity_check;    -- must return 'ok'
PRAGMA foreign_key_check;  -- must return 0 rows
SELECT COUNT(*) FROM unified_file_records;  -- expected: 1
SELECT COUNT(*) FROM activity_records;       -- expected: 38
```

**STOP CONDITION:** If any check fails, abort recovery. Do not proceed.

### Step 3: Cleanly Stop the Existing Backend

```powershell
# Kill the uvicorn reloader parent (PID 9488). This cascades to the
# worker (PID 24200) and multiprocessing child (PID 21876).
Stop-Process -Id 9488 -Force

# Verify port 8000 is FREE:
# netstat -ano | findstr :8000   → should return nothing
```

> **Why PID 9488, not 24200?** The `--reload` flag makes 9488 the reloader parent. Killing the parent cleanly shuts down the entire uvicorn process tree. Killing 24200 alone would leave 9488 running, which would immediately spawn a new worker.

### Step 4: Verify No Database Connections Remain

```powershell
# Confirm all Python processes related to the backend are gone:
# Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { $_.Id -in @(9488, 24200, 21876) }
# Expected: no output (all terminated)

# Confirm WAL/SHM files exist but are empty/stale (safe to remove):
# Get-ChildItem C:\Projects\SiloVault\silo_vault.db-wal, C:\Projects\SiloVault\silo_vault.db-shm
```

**STOP CONDITION:** If any of the three PIDs are still running, wait and re-check before proceeding.

### Step 5: Delete WAL/SHM Sidecars

```powershell
Remove-Item C:\Projects\SiloVault\silo_vault.db-wal -ErrorAction SilentlyContinue
Remove-Item C:\Projects\SiloVault\silo_vault.db-shm -ErrorAction SilentlyContinue
```

> **Safe because:** No database connections are open (Step 4 confirmed). The WAL is empty (0 bytes). The SHM is a standard 32KB header.

### Step 6: Execute the Single Transaction

```python
import sqlite3, uuid, json, hashlib, os
from datetime import datetime, timezone

prod_db = r"C:\Projects\SiloVault\silo_vault.db"
pdf_path = r"C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf"
EXPECTED_SHA = "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636"

conn = sqlite3.connect(prod_db)
cur = conn.cursor()
new_file_id = f"file_{uuid.uuid4()}"
new_act_id = f"act_{uuid.uuid4()}"
now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")

try:
    cur.execute("BEGIN")
    
    # Duplicate checks (inside transaction)
    cur.execute("SELECT COUNT(*) FROM unified_file_records WHERE provider_file_id = ?",
                ("27bdfec4688849a8b0306c21adf68603.pdf",))
    if cur.fetchone()[0] > 0:
        raise ValueError("Duplicate record exists — aborting.")
    
    cur.execute("SELECT COUNT(*) FROM unified_file_records WHERE sha256 = ?", (EXPECTED_SHA,))
    if cur.fetchone()[0] > 0:
        raise ValueError("SHA-256 duplicate — aborting.")
    
    # Physical file verification
    if not os.path.isfile(pdf_path):
        raise ValueError("Physical file missing — aborting.")
    h = hashlib.sha256()
    with open(pdf_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    if h.hexdigest() != EXPECTED_SHA:
        raise ValueError("SHA-256 mismatch — aborting.")
    
    # INSERT 1: UnifiedFileRecord
    cur.execute("""
        INSERT INTO unified_file_records (
            id, provider, provider_account_id, provider_file_id,
            name, logical_path, mime_type, size_bytes, sha256,
            category, tags, sync_state, created_at, updated_at,
            last_indexed_at, provider_metadata
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (new_file_id, "LOCAL", None,
          "27bdfec4688849a8b0306c21adf68603.pdf",
          "PCCF Exam Notes \u2013 Units 1 to 4.pdf",
          "/PCCF Exam Notes \u2013 Units 1 to 4.pdf",
          "application/pdf", 814051, EXPECTED_SHA,
          None, "[]", "LOCAL", now, now, now, None))
    
    # INSERT 2: ActivityRecord
    cur.execute("""
        INSERT INTO activity_records (
            id, action_type, file_id, file_name, provider, status,
            timestamp, details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (new_act_id, "REINDEX", new_file_id,
          "PCCF Exam Notes \u2013 Units 1 to 4.pdf",
          "LOCAL", "SUCCESS", now,
          json.dumps({"source": "orphan_recovery", "sha256": EXPECTED_SHA})))
    
    conn.commit()
    print(f"SUCCESS: {new_file_id}")
except Exception:
    conn.rollback()
    print("ROLLBACK — no changes persisted.")
    raise
finally:
    conn.close()
```

### Step 7: Run Integrity and Foreign-Key Checks

```sql
PRAGMA integrity_check;    -- must return 'ok'
PRAGMA foreign_key_check;  -- must return 0 rows
SELECT COUNT(*) FROM unified_file_records;  -- expected: 2
SELECT COUNT(*) FROM activity_records;       -- expected: 39
```

### Step 8: Restart the Backend

```powershell
# Restart from the workspace root so that DATABASE_PATH and UPLOADS_DIR
# resolve correctly via .env
Set-Location C:\Projects\SiloVault
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

> **Note:** Do NOT use `--reload` for the restart unless required. A plain start avoids the reloader process tree. The `.env` file provides `DATABASE_PATH=silo_vault.db` (production).

### Step 9: Verify Through the Real API

```
GET http://127.0.0.1:8000/api/v1/files
Expected: HTTP 200, total = 2, PCCF PDF appears

GET http://127.0.0.1:8000/api/v1/files/{new_file_id}/download
Expected: HTTP 200, Content-Type: application/pdf
SHA-256 of downloaded bytes = 39351bab…d8636
```

---

## 4. Rollback Ordering (WAL/SHM Handling)

Rollback is performed **only after all database connections are closed**:

| Step | Action | Prerequisite |
|------|--------|-------------|
| 1 | Stop the backend (kill PID 9488 → cascades to 24200, 21876) | — |
| 2 | Verify port 8000 is FREE | Step 1 complete |
| 3 | Verify no Python processes related to the backend remain | Step 2 complete |
| 4 | Delete `silo_vault.db-wal` and `silo_vault.db-shm` | Step 3 complete |
| 5 | Restore backup: `Copy-Item backup_before_recovery.db → silo_vault.db` | Step 4 complete |
| 6 | Verify: `PRAGMA integrity_check` = ok, row counts = 1/38 | Step 5 complete |
| 7 | Do **not** auto-restart the backend | — |

**The original backup at `recovery-test/backup_before_recovery.db` is never overwritten.**

---

## 5. Physical Files Untouched

| File | Status |
|------|--------|
| `uploads/27bdfec4688849a8b0306c21adf68603.pdf` (814,051 B) | **Not moved, renamed, or modified** — the INSERT only creates a DB record pointing to it |
| `uploads/0cf24a0312834b95a8b98cd7969b8aba.txt` (46 B) | **Not touched** — out of scope |
| `uploads/502562e0211f4304ad1c5b08bf6b490a.txt` (46 B) | **Not touched** — out of scope |
| `uploads/94d2ff810553403db9b33cdd1b7b1047.txt` (51 B) | **Not touched** — out of scope |
| `uploads/ae73566b6798443ab7e7238f6c53db21.txt` (46 B) | **Not touched** — out of scope |
| `uploads/d26b6d21108c47998ca58ac28c757508.txt` (46 B) | **Not touched** — out of scope |

**✅ VERIFIED: No physical files are moved, renamed, or modified by this recovery.**

---

## 6. No Automatic Retry / Duplicate Prevention

| Mechanism | How It Works |
|-----------|-------------|
| **Application-level pre-check** | Before INSERT, `SELECT COUNT(*) WHERE provider_file_id = '27bdfec4…pdf'` returns non-zero if a duplicate exists → raises `ValueError` → ROLLBACK |
| **Database-level unique index** | `uq_local_provider_file` on `(provider, provider_file_id) WHERE provider='LOCAL' AND provider_account_id IS NULL` → a second INSERT with the same values **fails** with `UNIQUE constraint failed` → ROLLBACK |
| **No retry loop** | The execution script has **no retry logic**. If the INSERT fails, it rolls back and exits. There is no `while True` or retry counter. |
| **Idempotent design** | If the recovery is accidentally run twice: first run succeeds, second run's pre-check detects the existing record and aborts cleanly. |

**✅ VERIFIED: No automatic retry exists. The operation is idempotent by design.**

---

## 7. Final Readiness Verdict

| # | Item | Verdict |
|---|------|---------|
| 1 | PID 24200 identified; uses production DB (`DATABASE_PATH=silo_vault.db`) | ✅ **PASS** |
| 2 | No second backend or unrelated process using the production DB | ✅ **PASS** |
| 3 | Safe sequence defined: backup → verify → stop → verify → delete WAL/SHM → INSERT → integrity → restart → API verify | ✅ **PASS** |
| 4 | Rollback ordered after all connections closed; WAL/SHM explicitly handled | ✅ **PASS** |
| 5 | Original PDF and five text orphans remain untouched | ✅ **PASS** |
| 6 | No automatic retry that could duplicate the recovery | ✅ **PASS** |

### **OVERALL: ✅ READY FOR EXECUTION**

All 6 items pass. The plan is safe, the environment is verified, and no production changes have been made.

**STOP. No production changes, no process termination, no database writes have been performed.**

---

## Appendix: Key Process IDs (for reference at execution time)

| PID | Role | Action Required |
|-----|------|-----------------|
| 9488 | uvicorn reloader parent | Kill this (cascades to 24200, 21876) |
| 24200 | uvicorn worker | Auto-killed when 9488 is stopped |
| 21876 | multiprocessing child | Auto-killed when 24200 is stopped |

> **Note:** PIDs may change between now and execution time. Re-identify via `netstat -ano | findstr :8000` and `Get-CimInstance Win32_Process` at execution time.
