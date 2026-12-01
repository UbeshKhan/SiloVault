# ORPHANED PDF PRODUCTION EXECUTION PLAN

**Date:** 2026-11-30 (revised 2026-12-01)  
**Status:** EXECUTION PLAN — READ-ONLY PLANNING ONLY  
**Revision 2026-12-01:** Database identity is now established **by deterministic launch** (new §4.0). Operator Y/N confirmation has been removed as an acceptable proof; `.env` parsing is demoted to an informational cross-check; a fail-stop applies whenever the effective database identity cannot be independently established.  
**Workspace:** `C:\Projects\SiloVault`  
**Target:** `27bdfec4688849a8b0306c21adf68603.pdf`  
**Expected SHA-256:** `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636`

---

## 1. Exact Production Database & Target Record Fields

### 1.1 Production Database
- **Path:** `C:\Projects\SiloVault\silo_vault.db`
- **WAL file:** `C:\Projects\SiloVault\silo_vault.db-wal` (currently 0 bytes)
- **SHM file:** `C:\Projects\SiloVault\silo_vault.db-shm` (32,768 bytes)
- **Configuration source (defaults):** `.env` file (`DATABASE_PATH=silo_vault.db`, `UPLOADS_DIR=uploads`)
- **Effective precedence** (`backend/config.py`, pydantic-settings `SettingsConfigDict(env_file=".env")`): **process environment variables** > **`.env`** (resolved relative to the process CWD) > **code defaults** (`silo_vault.db` / `uploads`, CWD-relative). The recovery phase does **not** rely on `.env`: the §4.0 deterministic startup fixes the effective configuration with explicit absolute-path environment variables in a fixed CWD.

### 1.2 Target Record to INSERT

| Field | Value |
|-------|-------|
| `id` | `file_<uuid4>` (generated at execution time) |
| `provider` | `LOCAL` |
| `provider_account_id` | `NULL` |
| `provider_file_id` | `27bdfec4688849a8b0306c21adf68603.pdf` |
| `name` | `PCCF Exam Notes \u2013 Units 1 to 4.pdf` |
| `logical_path` | `/PCCF Exam Notes \u2013 Units 1 to 4.pdf` |
| `mime_type` | `application/pdf` |
| `size_bytes` | `814051` |
| `sha256` | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` |
| `category` | `NULL` |
| `tags` | `[]` |
| `sync_state` | `LOCAL` |
| `created_at` | `<current UTC timestamp>` |
| `updated_at` | `<current UTC timestamp>` |
| `last_indexed_at` | `<current UTC timestamp>` |
| `provider_metadata` | `NULL` |

### 1.3 Activity Record to INSERT

| Field | Value |
|-------|-------|
| `id` | `act_<uuid4>` (generated at execution time) |
| `action_type` | `REINDEX` |
| `file_id` | `<same as the file record ID above>` |
| `file_name` | `PCCF Exam Notes \u2013 Units 1 to 4.pdf` |
| `provider` | `LOCAL` |
| `status` | `SUCCESS` |
| `timestamp` | `<current UTC timestamp>` |
| `details` | `{"source": "orphan_recovery", "sha256": "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636"}` |

---

## 2. Physical File Mapping to LocalAdapter

The physical file is at `C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf`.

In `backend/storage/local.py`, `LocalAdapter.download()` resolves the `provider_file_id` to a physical path as follows:
```python
lexical, resolved = self._resolve_inside_root(provider_file_id)
# resolves to: uploads_dir / provider_file_id
# = C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf
```
The `uploads_dir` is configured via the `UPLOADS_DIR` environment variable (or `settings.uploads_dir` in `backend/config.py`).

---

## 3. Consistent SQLite Online Backup Procedure (WAL-Aware)

Because WAL and SHM files are present, a plain file copy is **not** safe. Use the SQLite Online Backup API:

```python
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

src = Path(r"C:\Projects\SiloVault\silo_vault.db")
backup_dir = Path(r"C:\Projects\SiloVault\recovery-test")

# Timestamped backup name (UTC) — RECORD the printed path for the rollback step.
ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
dst = backup_dir / f"backup_before_recovery_{ts}.db"

src_conn = sqlite3.connect(str(src))
dst_conn = sqlite3.connect(str(dst))
with dst_conn:
    src_conn.backup(dst_conn)
dst_conn.close()
src_conn.close()

print(f"BACKUP_CREATED: {dst}")   # <-- capture this exact path for Section 4.2 rollback
```

### WAL Handling
- The `.db-wal` and `.db-shm` files are **not** part of the logical database — they are runtime artifacts.
- The SQLite Backup API handles WAL internally by checkpointing and copying committed pages.
- **Do not** delete or modify the WAL/SHM files. They will be recreated automatically on the next database open.

---

## 4. Backup Verification & Rollback

### 4.0 Deterministic Backend Startup & Verification Gate (identity-by-launch)

> [!IMPORTANT]
> **Database identity is established BY LAUNCH — never by operator confirmation.**
> `handle.exe` is unavailable on this machine and the backend exposes **no** configuration-report
> endpoint, so there is no way to independently *inspect* the database path of an already-running
> process. Identity is therefore established **by construction**: the recovery phase runs **only**
> a backend that *we* started with known absolute-path environment variables in a fixed CWD, and
> the dynamic port-8000 discovery proves the listener **is** the process we started.
>
> - **Operator Y/N confirmation is not an acceptable proof** of the database used by the backend (it has been removed from this plan).
> - **`.env` parsing is an informational cross-check only — never the proof.**
> - If any gate below fails → **STOP** (the launched process is stopped, port 8000 is left free, and no recovery operation proceeds).

**Effective-configuration precedence** (`backend/config.py`, pydantic-settings `SettingsConfigDict(env_file=".env")`):
process environment variables **>** `.env` (resolved relative to the process CWD) **>** code defaults
(`silo_vault.db`, `uploads` — CWD-relative). Setting `DATABASE_PATH`/`UPLOADS_DIR` in the launching
session fixes the backend's effective configuration **exactly**, regardless of what `.env` contains.

```powershell
# ---------- §4.0: Deterministic startup (dedicated PowerShell session; keep it open) ----------
$prodDb = "C:\Projects\SiloVault\silo_vault.db"
$prodUp = "C:\Projects\SiloVault\uploads"

# Gate S0: port 8000 must be FREE. Never start a second backend against the production database.
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "STOP: port 8000 is occupied by an unproven process. Do NOT start a second backend.";
    Write-Host "       Stop that process (identify it first), then re-run §4.0."; exit 1
}

# Fixed CWD + explicit absolute-path environment variables = the source of database identity.
Set-Location C:\Projects\SiloVault
$env:DATABASE_PATH = $prodDb
$env:UPLOADS_DIR   = $prodUp

# No --reload: a SINGLE backend process (launcher PID == listener PID), so the tree is trivially provable.
$launcher = Start-Process -FilePath "C:\Projects\SiloVault\.venv\Scripts\python.exe" `
    -ArgumentList @("-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory "C:\Projects\SiloVault" -PassThru

# Gate S1: the port-8000 listener must be EXACTLY the process we launched (and nothing else).
$listener = $null
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline -and $null -eq $listener) {
    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
        Where-Object { [long]$_.OwningProcess -eq [long]$launcher.Id } |
        Select-Object -First 1
    if ($null -eq $listener) { Start-Sleep -Seconds 1 }
}
if ($null -eq $listener) {
    Write-Host "STOP: launcher PID $($launcher.Id) is not the port-8000 listener — startup unproven."
    Stop-Process -Id $launcher.Id -Force -ErrorAction SilentlyContinue; exit 1
}
$others = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
    Where-Object { [long]$_.OwningProcess -ne [long]$launcher.Id }
if ($others) {
    Write-Host "STOP: an unknown process is also listening on port 8000."
    Stop-Process -Id $launcher.Id -Force -ErrorAction SilentlyContinue; exit 1
}

# Gate S2: assert the launch environment carries EXACTLY the two required absolute paths.
if ([Environment]::GetEnvironmentVariable("DATABASE_PATH", "Process") -cne $prodDb -or
    [Environment]::GetEnvironmentVariable("UPLOADS_DIR", "Process") -cne $prodUp) {
    Write-Host "STOP: launch environment does not carry the required absolute paths."
    Stop-Process -Id $launcher.Id -Force -ErrorAction SilentlyContinue; exit 1
}
Write-Host ("GATE S2 PASS: effective config (env > .env > code default) -> DATABASE_PATH={0}  UPLOADS_DIR={1}" -f $prodDb, $prodUp)

# Gate S3: the API must answer.
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -TimeoutSec 15
} catch {
    Write-Host "STOP: /api/v1/health not responding — startup unproven."
    Stop-Process -Id $launcher.Id -Force -ErrorAction SilentlyContinue; exit 1
}

# LAUNCH RECORD — copy these two values into the §4.2 Step 1.1 shutdown window:
Write-Host ("LAUNCH_RECORD: launcher_pid={0} DATABASE_PATH={1} UPLOADS_DIR={2} started_utc={3}" -f $launcher.Id, $prodDb, $prodUp, (Get-Date).ToUniversalTime().ToString("o"))
```

**Outcomes:**

- **All gates pass** → the running backend's database is **proven to be `C:\Projects\SiloVault\silo_vault.db` by launch**: explicit absolute-path environment variables + Windows process inheritance + pydantic-settings precedence (env > `.env` > default) + listener-PID == launcher-PID. Proceed to the §3 online backup (backend still running).
- **Any gate fails** → **STOP**. The launched process is stopped, port 8000 is left free, and no recovery operation proceeds. The effective database identity could not be independently established.
- **Optional cross-check only (not required, never the proof):** if Sysinternals `handle.exe` is ever installed, `handle.exe silo_vault.db` may be run as an extra sanity check; a handle pointing at `recovery-test` would be an aborting STOP.

### 4.1 Verify the Backup
After creating the backup, verify its integrity:
```sql
PRAGMA integrity_check;    -- must return 'ok'
PRAGMA foreign_key_check;  -- must return 0 rows
```
Confirm row counts match the pre-recovery production state:
```sql
SELECT COUNT(*) FROM unified_file_records;  -- expected: 1
SELECT COUNT(*) FROM activity_records;       -- expected: 38
```

> **Note:** The backup path is the timestamped file created in Section 3 (printed as `BACKUP_CREATED: ...`). Record that exact path — it is required by the rollback procedure in Section 4.2. It is preserved and never overwritten.

### 4.2 Rollback Procedure

**Prerequisite:** The production backend must be stopped and **all database connections closed** before any file restoration.

> [!CAUTION]
> **FORWARD RECOVERY vs ROLLBACK — read this first.**
> - **Forward recovery** (normal path): backup (§3) → stop backend (§4.2 Step 1) → checkpoint WAL (§4.2 Step 2) → **§6 single-transaction INSERT** → integrity checks → user restarts → API verify (§7.1–7.4). **§4.2 Step 3 is NOT run in the forward flow.**
> - **Rollback** (undo a committed recovery): §4.2 Step 1 → Step 2 → **Step 3 (restore backup)** → Step 4 (verify) → Step 5 (no auto-restart).
> - **§4.2 Step 3 (backup restore) is ROLLBACK-ONLY.** Running it during forward recovery would overwrite the just-recovered record. Never execute Step 3 in the forward flow.

> [!IMPORTANT]
> **No hardcoded PIDs.** PIDs 9488 / 24200 / 21876 identified the *original* backend tree at audit time only. After any manual restart the backend runs under **new, unknown PIDs**. This procedure therefore **discovers the current tree dynamically** from the process listening on port 8000. The old PIDs are retained in `ORPHANED_PDF_ROLLBACK_SAFETY_AUDIT.md` as historical identifiers and are **never** used in an executable step.

**Step 1: Discover, verify and stop the CURRENT backend tree (port 8000)**

> [!NOTE]
> **Prerequisite:** the running backend must have been started by the **§4.0 deterministic startup**
> (or by a prior rollback restart that also used §4.0), so that its database identity is established
> by launch. The `LAUNCH_RECORD` from §4.0 is copied into Step 1.1. If no LAUNCH_RECORD exists,
> Step 1.1 (b) fails and the whole procedure **stops**.

The backend may run as `--reload` (parent reloader → worker → multiprocessing child) or as a single process. Stop the **top of the tree** first so it cannot respawn a worker, then the rest. **Graceful shutdown is preferred** (lets SQLite passive-checkpoint on close); force is a documented fallback.

**Step 1.1 — Discover the current tree and verify the production database path**

> [!WARNING]
> **Console-sharing caveat:** `AttachConsole($stopRoot)` + `GenerateConsoleCtrlEvent(0,0)` signals the **console** of the discovered stop-root process. If that process was launched from the *same* PowerShell session running this procedure, the CTRL_C may also reach the calling session — **run Step 1 from a separate PowerShell window**. If `AttachConsole` fails (the target is consoleless / a background task), the force fallback in Step 1.3 applies. **Database safety does not depend on graceful-vs-force:** Step 2 always runs `PRAGMA wal_checkpoint(TRUNCATE)`, inspects the returned `busy` flag, and stops if it is non-zero, so a torn/uncheckpointed WAL can never be lost in either path.

```powershell
# ---------- Step 1.1: Discover the current backend tree from port 8000 ----------
$stopRoot = $null
$treePids = @()
$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $listener) {
    Write-Host "No process is listening on port 8000 — the backend is already stopped. Proceed to Step 2."
} else {
    $workerPid  = [long]$listener.OwningProcess
    $workerInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $workerPid"
    $parentInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $workerInfo.ParentProcessId"

    # If the parent is a uvicorn reloader, stop it (top of tree) so it cannot respawn the worker.
    if ($null -ne $parentInfo -and $parentInfo.CommandLine -match 'uvicorn') {
        $stopRoot = [long]$workerInfo.ParentProcessId
        $stopKind = 'uvicorn reloader (stop parent first)'
    } else {
        $stopRoot = $workerPid
        $stopKind = 'single process'
    }

    # Build the full descendant tree from the stop-root (compatible with Windows PowerShell 5.1).
    $kids = @{}
    foreach ($p in (Get-CimInstance Win32_Process)) {
        $key = [long]$p.ParentProcessId
        if ($null -eq $kids[$key]) { $kids[$key] = @() }
        $kids[$key] += [long]$p.ProcessId
    }
    $q = [System.Collections.Generic.Queue[long]]::new()
    $q.Enqueue($stopRoot)
    $treePids = [System.Collections.Generic.List[long]]::new()
    $treePids.Add($stopRoot)
    while ($q.Count -gt 0) {
        $cur = $q.Dequeue()
        if ($null -ne $kids[$cur]) {
            foreach ($ch in $kids[$cur]) { $treePids.Add([long]$ch); $q.Enqueue([long]$ch) }
        }
    }
    Write-Host ("Stop-root PID {0} ({1}); tree = {2}" -f $stopRoot, $stopKind, ($treePids -join ', '))

    # ---------- Verify the ACTUAL production database path (ABSOLUTE, PATH-BASED) ----------
    # PROVE the backend's DB file is exactly C:\Projects\SiloVault\silo_vault.db.
    # Record counts are INFORMATIONAL ONLY — never used to identify the DB. After a
    # successful recovery the production DB legitimately reports total=2. STOP if the
    # resolved path cannot be proven.
    $prodDb = "C:\Projects\SiloVault\silo_vault.db"

    # (a) The worker command line must reference the SiloVault app.
    if (-not ($workerInfo.CommandLine -match 'backend\.main')) {
        Write-Host "STOP: worker command line does not reference 'backend.main:app' — DB path cannot be proven. Aborting."; exit 1
    }

    # (b) LAUNCH-IDENTITY PROOF: the running listener must be EXACTLY the process started by the
    #     §4.0 deterministic startup. Database identity is established BY LAUNCH: operator Y/N
    #     confirmation is NOT an acceptable proof, and .env parsing alone is NOT an acceptable proof.
    #     Copy the LAUNCH_RECORD values from the §4.0 startup session into these two variables:
    $launchPid = 0   # <LAUNCH_RECORD launcher_pid>   e.g. $launchPid = 12345
    $launchDb  = "C:\Projects\SiloVault\silo_vault.db"   # must equal the §4.0 LAUNCH_RECORD DATABASE_PATH
    if ($launchPid -eq 0) {
        Write-Host "STOP: no §4.0 LAUNCH_RECORD available — the running backend's database identity cannot be independently established. Aborting."; exit 1
    }
    if ($launchDb -ne $prodDb) {
        Write-Host "STOP: the §4.0 launch used '$launchDb' — NOT the production '$prodDb'. Aborting."; exit 1
    }
    if ([long]$listener.OwningProcess -ne [long]$launchPid) {
        Write-Host "STOP: the port-8000 listener (PID $($listener.OwningProcess)) was NOT the process started by the §4.0 deterministic startup (expected PID $launchPid). Aborting."; exit 1
    }
    # Effective-config proof chain: the §4.0 launch set DATABASE_PATH=$prodDb and UPLOADS_DIR to the
    # absolute uploads path in its session; Windows process inheritance passes them to the backend;
    # pydantic-settings precedence (process env > .env > code default) makes the backend's effective
    # database_path exactly $prodDb; listener PID == launcher PID proves THIS listener is that process.

    # (c) .env cross-check — INFORMATIONAL ONLY (NOT a proof; the §4.0 launch identity is the proof):
    $envVal = Get-Content "C:\Projects\SiloVault\.env" |
        Where-Object { $_ -match '^\s*DATABASE_PATH\s*=' } |
        Select-Object -First 1 |
        ForEach-Object { ($_ -split '=', 2)[1].Trim() }
    $resolvedDb = if ($envVal -and $envVal -match '^[A-Za-z]:[\\]') { $envVal }
                  elseif ($envVal) { Join-Path "C:\Projects\SiloVault" $envVal }
                  else { $null }
    Write-Host ("INFO: .env DATABASE_PATH resolves to '{0}' — informational cross-check only." -f $resolvedDb)
    # (Optional cross-check, not required: if Sysinternals handle.exe is later installed, a handle
    #  pointing at the 'recovery-test' isolated DB would be an aborting STOP.)

    # Informational record count (NOT used for identification; total=2 is allowed post-recovery).
    try {
        $total = (Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/files").total
        Write-Host ("INFO: backend file count = $total (informational only).")
    } catch { Write-Host "INFO: could not read file count (non-fatal)." }

    Write-Host "VERIFIED (launch-identity): running backend database = $prodDb (§4.0 LAUNCH_RECORD PID match + explicit absolute-path launch env; .env is informational only)."
}

# ---------- Step 1.2: Graceful stop (SIGINT / CTRL_C to the stop-root's console) ----------
if ($null -ne $stopRoot) {
    Add-Type -Namespace W32 -Name C -MemberDefinition @"
    [DllImport("kernel32.dll", SetLastError=true)] public static extern bool AttachConsole(uint p);
    [DllImport("kernel32.dll", SetLastError=true)] public static extern bool GenerateConsoleCtrlEvent(uint e, uint g);
    [DllImport("kernel32.dll", SetLastError=true)] public static extern bool FreeConsole();
    "@
    $attached = [W32.C]::AttachConsole([uint32]$stopRoot)
    if ($attached) {
        [W32.C]::GenerateConsoleCtrlEvent(0, 0) | Out-Null   # CTRL_C_EVENT = 0
        [W32.C]::FreeConsole() | Out-Null
        Write-Host "Sent CTRL_C (SIGINT) to stop-root PID $stopRoot console."
    } else {
        Write-Host "Could not attach to stop-root PID $stopRoot console (err=$([Runtime.InteropServices.Marshal]::GetLastWin32Error())) — using force fallback."
    }
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Id $treePids -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 1
    }
}

# ---------- Step 1.3: Verify exit; documented force fallback ----------
# Guard: only when a tree was actually discovered. When the backend was already stopped
#        ($stopRoot=$null, $treePids=@()) an empty -Id array must not be passed to Get-Process.
if ($treePids -and $treePids.Count -gt 0) {
    $remaining = Get-Process -Id $treePids -ErrorAction SilentlyContinue
    if ($remaining) {
        Write-Host "Graceful stop did not finish in 15s — FALLBACK: force-terminating the discovered tree (parent first)."
        $ordered = @($stopRoot) + @($treePids | Where-Object { $_ -ne $stopRoot })
        foreach ($p in $ordered) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }   # $p, not $pid (reserved)
        Start-Sleep -Seconds 3
        $remaining = Get-Process -Id $treePids -ErrorAction SilentlyContinue
        if ($remaining) {
            Write-Host ("ERROR: PIDs still alive after force stop: " + (($remaining.Id) -join ',') + " — STOP and investigate."); exit 1
        }
        Write-Host "Force stop complete. WAL safety is still guaranteed by Step 2 (checkpoint + busy check)."
    } else {
        Write-Host "All discovered backend processes exited cleanly (graceful)."
    }
} else {
    Write-Host "No backend tree was discovered (backend already stopped) — process verification not applicable."
}

# ---------- Step 1.4: Confirm all related processes exited AND port 8000 is free ----------
if ($treePids -and $treePids.Count -gt 0) {
    Get-Process -Id $treePids -ErrorAction SilentlyContinue | Select-Object Id, ProcessName   # expected: no output
}
$still = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($still) { Write-Host "ERROR: port 8000 still in use — STOP and investigate before touching the database."; exit 1 }
Write-Host "All backend processes exited and port 8000 is free."
```

**Step 2: Checkpoint the WAL, inspect the result, then handle sidecars**

Run `PRAGMA wal_checkpoint(TRUNCATE)` and **inspect every returned value** — especially `busy`. `busy=0` means the checkpoint fully succeeded **and no other connection is holding the WAL**; `busy=1` means an active connection remains and we **must stop**. Only when `busy=0` **and** the WAL file is 0 bytes is it safe to delete the sidecars. **Never delete a non-empty WAL.**

```python
# 2a. Checkpoint the WAL and inspect the (busy, log, checkpointed) result.
import sqlite3
c = sqlite3.connect(r"C:\Projects\SiloVault\silo_vault.db")
busy, log, checkpointed = c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
c.close()
print(f"wal_checkpoint(TRUNCATE) -> busy={busy}, log={log}, checkpointed={checkpointed}")
if busy != 0:
    raise SystemExit(
        f"STOP: WAL checkpoint unsuccessful (busy={busy}, log={log}, checkpointed={checkpointed}). "
        "An active database connection remains. Do NOT delete sidecars or restore the backup."
    )
print("Checkpoint succeeded (busy=0) — no active database connection remains.")
```

```powershell
# 2b. Confirm the WAL is now empty (0 bytes) BEFORE touching any sidecar.
$wal = Get-Item C:\Projects\SiloVault\silo_vault.db-wal -ErrorAction SilentlyContinue
if ($wal -and $wal.Length -gt 0) {
    Write-Host "ERROR: WAL is non-empty ($($wal.Length) bytes) — DO NOT delete it. STOP and investigate."; exit 1
}
# 2c. Remove only the (empty) sidecars. An empty WAL and the SHM are safe to delete
#     now that no connections are open (confirmed by busy=0 in 2a).
Remove-Item C:\Projects\SiloVault\silo_vault.db-wal -ErrorAction SilentlyContinue   # 0 bytes
Remove-Item C:\Projects\SiloVault\silo_vault.db-shm -ErrorAction SilentlyContinue
Write-Host "WAL (empty) and SHM removed."
```

**Step 3: Restore the EXACT timestamped backup — ROLLBACK-ONLY, after confirming no active DB connections remain**

> [!CAUTION]
> **ROLLBACK-ONLY STEP.** Never execute this during forward recovery (see the CAUTION box at the top of §4.2). In the forward flow you run §6 (INSERT) instead of Step 3.

This step is **gated** on Steps 1 and 2: (1) all backend processes exited + port 8000 free; (2) `PRAGMA wal_checkpoint(TRUNCATE)` returned `busy=0` **and** the WAL is 0 bytes. Only then is it safe to overwrite the main database file. **Before** overwriting, independently open the exact backup and verify it.

```python
import shutil, sqlite3
from pathlib import Path

# GATE: run ONLY after Step 1 (port 8000 free, all tree PIDs gone) and Step 2
#       (checkpoint busy=0, WAL 0 bytes) confirmed no active database connections.
backup = Path(r"<BACKUP_PATH>")   # EXACT path printed by Section 3 (BACKUP_CREATED: ...)
prod   = Path(r"C:\Projects\SiloVault\silo_vault.db")

# --- Pre-restore verification of the EXACT backup (independent open) ---
# (i) It must exist and be the timestamped backup created for THIS recovery.
if not backup.is_file():
    raise SystemExit(f"STOP: backup not found at {backup}. Aborting restore.")
if not (backup.name.startswith("backup_before_recovery_") and backup.name.endswith(".db")):
    raise SystemExit(f"STOP: '{backup.name}' is not a timestamped recovery backup. Aborting restore.")

# (ii) Independently open THAT backup and verify integrity, referential integrity, and pre-recovery counts.
bc = sqlite3.connect(str(backup))
ok    = bc.execute("PRAGMA integrity_check").fetchall()
fk    = bc.execute("PRAGMA foreign_key_check").fetchall()
files, acts = bc.execute(
    "SELECT (SELECT COUNT(1) FROM unified_file_records), (SELECT COUNT(1) FROM activity_records)"
).fetchone()
bc.close()
if ok != [("ok",)]:
    raise SystemExit(f"STOP: backup integrity_check = {ok} (expected ['ok']). Aborting restore.")
if len(fk) != 0:
    raise SystemExit(f"STOP: backup foreign_key_check returned {len(fk)} row(s) (expected 0). Aborting restore.")
if (files, acts) != (1, 38):
    raise SystemExit(f"STOP: backup record counts {files}/{acts} != expected pre-recovery 1/38. Aborting restore.")
print(f"Backup VERIFIED (integrity=ok, FK=0, counts={files}/{acts}). Restoring '{backup.name}'.")

# 3a. Restore the main database file (only after ALL of the above passed).
shutil.copy2(str(backup), str(prod))

# 3b. Remove any sidecars beside the restored DB so stale WAL pages cannot replay
#     against the restored main DB. NEVER delete a non-empty WAL.
wal = Path(str(prod) + "-wal"); shm = Path(str(prod) + "-shm")
if wal.exists() and wal.stat().st_size > 0:
    raise SystemExit(f"ERROR: {wal} is non-empty — STOP. Do not proceed; investigate first.")
if wal.exists():
    wal.unlink()
if shm.exists():
    shm.unlink()   # SHM is safe to remove when no connections are open
print("Backup restored; empty sidecars removed.")
```

**Step 4: Reopen the restored database and verify**

Reopen the restored production database fresh (no live connections) and confirm integrity, referential integrity, and the **original record counts** (1 file, 38 activities — the pre-recovery state):

```sql
PRAGMA integrity_check;            -- must return 'ok'
PRAGMA foreign_key_check;          -- must return 0 rows
SELECT COUNT(*) FROM unified_file_records;  -- must return 1
SELECT COUNT(*) FROM activity_records;       -- must return 38
```

If any of these checks fail, **STOP** — do not restart the backend; the restoration is not verified.

**Step 5: Do NOT restart the backend automatically.** The user must explicitly restart it — via the **§4.0 deterministic startup procedure** (fresh LAUNCH_RECORD, explicit absolute-path environment variables, no bare `.env`-dependent restart) — when ready.

The original timestamped backup (printed as `BACKUP_CREATED: ...` in Section 3) is preserved and **not** overwritten by this procedure.

---

## 5. Duplicate Checks (Inside the Transaction, Immediately Before Insertion)

The duplicate checks are executed **inside the same `BEGIN...COMMIT` transaction** as the INSERTs, closing the race window between check and insert. The partial unique index `uq_local_provider_file` provides a database-level safety net: even if a concurrent writer creates a duplicate, the INSERT will be rejected with `UNIQUE constraint failed`.

```python
# Inside the transaction (Section 6):
cur.execute("BEGIN")

# Check 1: No existing record for this physical file
cur.execute(
    "SELECT COUNT(*) FROM unified_file_records WHERE provider_file_id = ?",
    ("27bdfec4688849a8b0306c21adf68603.pdf",)
)
if cur.fetchone()[0] > 0:
    raise ValueError("Duplicate record already exists — aborting recovery.")

# Check 2: No existing record with this SHA-256
cur.execute(
    "SELECT COUNT(*) FROM unified_file_records WHERE sha256 = ?",
    ("39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636",)
)
if cur.fetchone()[0] > 0:
    raise ValueError("SHA-256 duplicate — aborting recovery.")

# Check 3: Physical file still exists and is valid
import hashlib, os
pdf_path = r"C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf"
if not os.path.isfile(pdf_path):
    raise ValueError("Physical file missing — aborting recovery.")
h = hashlib.sha256()
with open(pdf_path, "rb") as f:
    for chunk in iter(lambda: f.read(65536), b""):
        h.update(chunk)
if h.hexdigest() != "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636":
    raise ValueError("SHA-256 mismatch on physical file — aborting recovery.")

# Now safe to proceed with INSERTs (Section 6)
```

The database also enforces a **partial unique index**:
```sql
CREATE UNIQUE INDEX uq_local_provider_file
  ON unified_file_records (provider, provider_file_id)
  WHERE provider = 'LOCAL' AND provider_account_id IS NULL
```
This provides a database-level safety net: a duplicate INSERT will fail with `UNIQUE constraint failed` even if the pre-check was bypassed.

---

## 6. Single-Transaction Insertion with Rollback on Failure

Execute the duplicate checks and both INSERTs in a **single transaction**:

```python
import sqlite3, uuid, json, hashlib, os
from datetime import datetime, timezone
from pathlib import Path

prod_db = Path(r"C:\Projects\SiloVault\silo_vault.db")
pdf_path = r"C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf"
conn = sqlite3.connect(str(prod_db))
cur = conn.cursor()

new_file_id = f"file_{uuid.uuid4()}"
new_act_id = f"act_{uuid.uuid4()}"
now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
EXPECTED_SHA = "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636"

try:
    cur.execute("BEGIN")

    # --- Duplicate checks INSIDE the transaction ---
    cur.execute(
        "SELECT COUNT(*) FROM unified_file_records WHERE provider_file_id = ?",
        ("27bdfec4688849a8b0306c21adf68603.pdf",)
    )
    if cur.fetchone()[0] > 0:
        raise ValueError("Duplicate record already exists — aborting.")

    cur.execute(
        "SELECT COUNT(*) FROM unified_file_records WHERE sha256 = ?",
        (EXPECTED_SHA,)
    )
    if cur.fetchone()[0] > 0:
        raise ValueError("SHA-256 duplicate — aborting.")

    if not os.path.isfile(pdf_path):
        raise ValueError("Physical file missing — aborting.")
    h = hashlib.sha256()
    with open(pdf_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    if h.hexdigest() != EXPECTED_SHA:
        raise ValueError("SHA-256 mismatch on physical file — aborting.")

    # --- INSERT 1: UnifiedFileRecord ---
    cur.execute("""
        INSERT INTO unified_file_records (
            id, provider, provider_account_id, provider_file_id,
            name, logical_path, mime_type, size_bytes, sha256,
            category, tags, sync_state, created_at, updated_at,
            last_indexed_at, provider_metadata
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        new_file_id,
        "LOCAL",
        None,
        "27bdfec4688849a8b0306c21adf68603.pdf",
        "PCCF Exam Notes \u2013 Units 1 to 4.pdf",
        "/PCCF Exam Notes \u2013 Units 1 to 4.pdf",
        "application/pdf",
        814051,
        EXPECTED_SHA,
        None,
        "[]",
        "LOCAL",
        now,
        now,
        now,
        None,
    ))

    # --- INSERT 2: ActivityRecord ---
    cur.execute("""
        INSERT INTO activity_records (
            id, action_type, file_id, file_name, provider, status,
            timestamp, details
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        new_act_id,
        "REINDEX",
        new_file_id,
        "PCCF Exam Notes \u2013 Units 1 to 4.pdf",
        "LOCAL",
        "SUCCESS",
        now,
        json.dumps({"source": "orphan_recovery", "sha256": EXPECTED_SHA}),
    ))

    conn.commit()
    print(f"SUCCESS: {new_file_id}")
except ValueError as ve:
    conn.rollback()
    print(f"PRE-CHECK FAILED: {ve}")
    raise
except Exception:
    conn.rollback()
    print("ROLLBACK: INSERT failed, no changes persisted.")
    raise
finally:
    conn.close()
```

**Atomicity guarantee:** If any check or INSERT fails, the `ROLLBACK` undoes everything atomically, leaving the database unchanged.

---

## 7. Post-Recovery Verification (Production API)

**Important:** The running backend (if any) must have been started via the **§4.0 deterministic startup procedure**. Do **not** start a second backend against the production database; if port 8000 is occupied by an unproven process, §4.0 Gate S0 blocks startup — stop that process first.

**Restart policy:** The backend is **stopped** for the database write (Section 4.2 Step 1) and is **NOT auto-restarted** after the INSERT. The user must explicitly restart it **via the §4.0 deterministic startup procedure** (Gate S0 port-free check, then explicit `DATABASE_PATH=C:\Projects\SiloVault\silo_vault.db` and `UPLOADS_DIR=C:\Projects\SiloVault\uploads` environment variables, CWD `C:\Projects\SiloVault`, no `--reload`) before the API verification in Sections 7.1–7.4, producing a fresh LAUNCH_RECORD:

```powershell
# Restart = re-run §4.0 in a new session. A bare command that relies on .env/CWD resolution:
#   .venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# is FORBIDDEN: it does not establish database identity by launch and is not acceptable for
# any recovery-phase backend.
```

**Sequence:** (1) **§4.0 deterministic startup + verification gates** (the backend is running, its database identity established by launch, before the INSERT); (2) backup (§3, online, backend running) → graceful stop (§4.2 Step 1) → WAL checkpoint (§4.2 Step 2) → **§6 INSERT** → integrity checks (§4.2 Step 4); (3) **user restarts the backend via §4.0** (fresh LAUNCH_RECORD); (4) Sections 7.1–7.4 run against the restarted backend.

### 7.0 Pre-Verification: the running backend's identity is established by launch (§4.0)

Before the INSERT, the running backend must satisfy **all** of the following:

1. A §4.0 **LAUNCH_RECORD** exists for the current listener (listener PID == LAUNCH_RECORD `launcher_pid`).
2. The launch session's Gate S2 assertion printed `DATABASE_PATH=C:\Projects\SiloVault\silo_vault.db` and `UPLOADS_DIR=C:\Projects\SiloVault\uploads` exactly.
3. `GET http://127.0.0.1:8000/api/v1/health` returns HTTP 200.
4. `GET http://127.0.0.1:8000/api/v1/files` — expected `total = 1` pre-INSERT (only the `test.txt` stub). **The count is informational only; it is NOT the identity proof** — a legitimate post-recovery production database reports `total = 2`, and record counts are never used to identify the database.

If the running backend was **not** started via §4.0 (no LAUNCH_RECORD, or listener-PID mismatch) → **STOP**. Do not proceed; stop the unproven process, start the backend via §4.0, and re-verify.

### 7.1 File Listing (After INSERT)

```
GET http://127.0.0.1:8000/api/v1/files
Expected: HTTP 200, total = 2 (test.txt + PCCF PDF)
Confirm: The PCCF PDF appears with provider_file_id = 27bdfec4…pdf
```

### 7.2 Download

```
GET http://127.0.0.1:8000/api/v1/files/{new_file_id}/download
Expected: HTTP 200
Content-Type: application/pdf
Content-Disposition: attachment; filename*=utf-8''PCCF%20Exam%20Notes%20%E2%80%93%20Units%201%20to%204.pdf
```

### 7.3 SHA-256 Verification

```python
import hashlib
data = response_body
sha256 = hashlib.sha256(data).hexdigest()
assert sha256 == "39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636"
```

### 7.4 Physical File Integrity

```python
import os
size = os.path.getsize(r"C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf")
assert size == 814051
```

---

## 8. Stop Conditions & Rollback Boundaries

### Pre-Recovery Stop Conditions
| Condition | Action |
|-----------|--------|
| Backup creation fails | **STOP** — do not proceed to INSERT |
| `PRAGMA integrity_check` fails on backup | **STOP** — backup is corrupt |
| Duplicate check returns non-zero | **STOP** — record already exists; investigate before proceeding |
| Running backend on port 8000 was NOT started via the §4.0 deterministic startup (no LAUNCH_RECORD or listener-PID mismatch) | **STOP** — DB identity cannot be independently established; start the backend via §4.0 and re-verify |
| Port 8000 occupied when §4.0 starts (Gate S0) | **STOP** — never start a second backend; stop the unknown process and re-run §4.0 |
| Physical file SHA-256 mismatch | **STOP** — file is corrupted; do not proceed |

### During INSERT (Transaction Open)
| Condition | Action |
|-----------|--------|
| Any check or INSERT fails | **ROLLBACK** automatically (transaction-level); database unchanged |

### Post-Recovery Failure Handling (After COMMIT)

**Critical: After a successful COMMIT, there is no SQL-level undo.** The only rollback is restoring the backup file, which requires the full 5-step sequence from Section 4.2.

| Condition | Action |
|-----------|--------|
| API listing fails (no PDF appears) | Execute full rollback (Section 4.2), then investigate |
| Download returns non-200 | Execute full rollback (Section 4.2), then investigate |
| Downloaded SHA-256 mismatch | **STOP** — do NOT roll back automatically. Preserve the database for forensic analysis. Investigate the physical file before any further action. |
| Physical file size changed | **STOP** — possible file corruption. Preserve the database and physical file for investigation. |

### §4.2 Rollback-Step Stop Conditions (cross-reference)
The rollback (§4.2) contains its own inline stop conditions; honor them in addition to the above:

| §4.2 step | Condition | Action |
|-----------|-----------|--------|
| Step 1.1 | Resolved DB path ≠ `C:\Projects\SiloVault\silo_vault.db` | **STOP** — wrong/unknown database |
| Step 1.1 | Port-8000 listener PID ≠ §4.0 LAUNCH_RECORD PID (or no LAUNCH_RECORD) | **STOP** — launch-identity not established; operator Y/N confirmation is NOT an acceptable substitute |
| Step 1.1 | Env assertion fails (env vars ≠ the two exact absolute paths) | **STOP** — effective config not the production paths |
| Step 1.3 | PIDs still alive after the force fallback | **STOP** and investigate |
| Step 1.1 | (Optional cross-check, if `handle.exe` is later installed) a live handle points at the `recovery-test` (isolated) DB | **STOP** — not the production backend |
| Step 1.4 | Port 8000 still in use after the stop | **STOP** and investigate |
| Step 2 | `PRAGMA wal_checkpoint(TRUNCATE)` returns `busy=1` | **STOP** — an active connection remains |
| Step 2 / 3b | WAL is non-empty (≠ 0 bytes) | **STOP** — never delete a non-empty WAL |
| Step 3 | Backup not found, or not a timestamped `backup_before_recovery_*.db` | **STOP** |
| Step 3 | Backup `integrity_check ≠ ok`, or `foreign_key_check` ≠ 0 rows, or counts ≠ 1/38 | **STOP** — backup not usable |

### Rollback Boundary
- **Before INSERT:** No changes to production. No rollback needed.
- **During INSERT (transaction open):** `ROLLBACK` undoes everything atomically.
- **After COMMIT (INSERT succeeded):** Rollback requires the full sequence from Section 4.2: discover the current tree via port 8000 → gracefully stop it (force fallback) → checkpoint WAL and confirm `busy=0` → delete only empty sidecars → restore the timestamped backup (gated on no active connections) → verify → no auto-restart.

---

## 9. Ensuring Unrelated Records & Files Remain Untouched

### Database
- The INSERT targets **only** `unified_file_records` and `activity_records` — no other tables.
- The transaction is atomic: on failure, **zero** rows are modified.
- The existing `test.txt` stub record (`provider_file_id = 'test_id'`) is **not** touched.
- The five text file orphans are **not** touched.

### Physical Files
- The recovery INSERT does **not** move, rename, copy, or delete any file in `uploads/`.
- The `provider_file_id` value (`27bdfec4…pdf`) must match the **existing** physical filename exactly.
- `LocalAdapter.download()` only **reads** the file — it never writes.

### Application State
- No source code modifications.
- No Alembic migrations.
- No changes to `.env` or configuration files.

---

## 10. Explicit Approval Checklist

**The following actions require explicit user approval before execution:**

- [ ] **Pre-check:** §4.0 deterministic startup passes all gates (port 8000 free; listener PID == launcher PID; env assertion printed with the two exact absolute paths; health 200). `total=1` pre-INSERT is informational only (not an identity proof).
- [ ] **Create production backup** (`recovery-test/backup_before_recovery_<UTC timestamp>.db`) using SQLite Online Backup API
- [ ] **Verify backup** integrity (`PRAGMA integrity_check` = ok, row counts match)
- [ ] **Execute single-transaction INSERT** into production `silo_vault.db` (duplicate checks inside transaction)
- [ ] **Run integrity checks** (`PRAGMA integrity_check` = ok, `foreign_key_check` = 0 rows, counts = 2/39)
- [ ] **User manually restarts the backend via §4.0** on port 8000 (no auto-restart; explicit absolute-path env vars; no bare `.env`-dependent restart) before API verification
- [ ] **Verify file listing** via `GET http://127.0.0.1:8000/api/v1/files` — confirm total=2
- [ ] **Verify download** via `GET http://127.0.0.1:8000/api/v1/files/{new_id}/download` — confirm HTTP 200
- [ ] **Verify downloaded SHA-256** matches `39351bab…d8636`
- [ ] **Confirm physical file unchanged** (size = 814,051 bytes, SHA-256 intact)

**If any post-commit step fails, execute the full rollback (Section 4.2): discover the current tree via port 8000 → gracefully stop it (force fallback) → checkpoint WAL and confirm `busy=0` → delete only empty sidecars → restore the timestamped backup (gated on no active connections) → verify → no auto-restart.**

---

**END OF EXECUTION PLAN — NO OPERATIONS HAVE BEEN EXECUTED. AWAITING APPROVAL.**
