# ORPHANED PDF ROLLBACK SAFETY AUDIT

**Date:** 2026-11-30 23:32 (local)
**Status:** READ-ONLY AUDIT + PLAN CORRECTION ONLY
**Workspace:** `C:\Projects\SiloVault`
**Audited document:** `ORPHANED_PDF_PRODUCTION_EXECUTION_PLAN.md`
**Production recovery executed:** **NO** (stop confirmed — no DB writes, no process changes, no file changes)

---

## 1. Audit objective & method

READ-ONLY audit of the production rollback procedure, focused on one critical defect:

> The rollback procedure must **NEVER** rely on hardcoded PIDs **9488 / 24200 / 21876**.
> Those PIDs identified the *original* backend process tree only. After a manual restart,
> the backend runs under **new, unknown PIDs**, so a rollback targeting the old PIDs would
> stop the wrong process (or none), leaving active database connections behind and making
> the subsequent WAL handling and backup restoration unsafe.

**Method:**
1. Grepped the execution plan for every occurrence of `9488`, `24200`, `21876` and `8000`/`PID`.
2. Classified each reference as *executable* (must be removed/dynamic) or *descriptive* (API URL, "identify via netstat").
3. Rewrote the rollback procedure so the current tree is **discovered at runtime** from the process listening on port 8000.
4. Re-verified that no executable reference to the old PIDs remains.
5. Confirmed (read-only) that the production database and processes are unchanged.

---

## 2. Findings (pre-correction)

| Location (before) | Reference | Classification | Risk |
|---|---|---|---|
| §4.2 Step 1 header | `(PID 9488)` | Executable/descriptive | Misleads operator into trusting stale PID |
| §4.2 Step 1 intro | reloader `(PID 9488)`, worker `(PID 24200)`, child `(PID 21876)` | Executable | Stops the wrong/no process after a restart |
| §4.2 Step 1 (PS 1a) | `AttachConsole(9488)` | Executable | Signals the wrong console; may fail or misfire |
| §4.2 Step 1 (PS 1b/1c/1d) | `Get-Process -Id 9488,24200,21876`, `Stop-Process -Id 9488/24200,21876` | Executable | **Primary defect** — hardcoded stop targets |
| §10 post-commit note | `graceful stop backend (PID 9488)` | Executable | Operator instructed to stop a possibly-dead PID |

**Core risk:** After the user manually restarts the backend (as the plan now requires, per the
"no auto-restart" policy), the reloader/worker/child will have **new PIDs**. A rollback that
still calls `Stop-Process -Id 9488` (or attaches to console 9488) will:
- fail silently (`-ErrorAction SilentlyContinue`), **or**
- stop an unrelated process that happened to reuse a PID,

leaving the real backend holding open SQLite connections. Proceeding to WAL deletion / backup
restore under live connections is exactly the unsafe condition the audit must prevent.

**Safe (dynamic, unchanged) references:** the `GET http://127.0.0.1:8000/...` API URLs, the
"PID identified via `netstat -ano | findstr :8000`" instruction, and the uvicorn restart
command all remain correct — they do not hardcode a PID.

---

## 3. Historical PID table (retained as reference only)

The following PIDs are the **original** tree observed during Stages 3.7–3.8. They are preserved
here for traceability and **must not be used** in any executable step after this correction.

| PID | Role at audit time | Executable use now |
|-----|--------------------|--------------------|
| 9488 | uvicorn `--reload` **parent** reloader (`C:\Projects\SiloVault` CWD, `.venv\Scripts\python.exe`) | **Historical only** — do NOT use |
| 24200 | uvicorn **worker** (bound to `127.0.0.1:8000`, `Python313\python.exe`) | **Historical only** — do NOT use |
| 21876 | multiprocessing **child** of the worker | **Historical only** — do NOT use |

> All three share CWD `C:\Projects\SiloVault`; `.env` sets `DATABASE_PATH=silo_vault.db`,
> resolving to the production database `C:\Projects\SiloVault\silo_vault.db`.

---

## 4. Corrections applied to `ORPHANED_PDF_PRODUCTION_EXECUTION_PLAN.md`

| # | Section | Before | After |
|---|---------|--------|-------|
| C1 | §4.2 new IMPORTANT note | — | Explicit "No hardcoded PIDs" callout: PIDs 9488/24200/21876 are historical only; current tree is discovered dynamically from port 8000 |
| C2 | §4.2 Step 1.1 | Hardcoded `AttachConsole(9488)` | **Discover** the listener on port 8000, build the full descendant tree via `Win32_Process`, stop the **top of the tree** (reloader if its command line contains `uvicorn`, else the single listener); **verify the production DB path** (command line references `backend.main:app` + `.env` → `C:\Projects\SiloVault\silo_vault.db`) |
| C3 | §4.2 Step 1.2 | Hardcoded SIGINT to 9488 | Graceful SIGINT/CTRL_C to the **discovered** `$stopRoot` |
| C4 | §4.2 Step 1.3 | Hardcoded force-stop of 9488/24200/21876 | **Documented force fallback** on the discovered `$treePids`, parent-first, then verify all tree PIDs exited |
| C5 | §4.2 Step 1.4 | — | Verify **all related processes exited** AND **port 8000 is free** before touching the DB |
| C6 | §4.2 Step 2 | `wal_checkpoint(TRUNCATE)` with no return inspection | Run `PRAGMA wal_checkpoint(TRUNCATE)` and **inspect `(busy, log, checkpointed)`**; **stop if `busy != 0`** (unsuccessful checkpoint = active connection); verify WAL is **0 bytes** before deleting; **never delete a non-empty WAL** |
| C7 | §4.2 Step 3 | Plain `copy2` backup → prod | Restore the **exact timestamped backup** **only after confirming no active DB connections** (port free + `busy=0` + WAL 0 bytes); then remove only empty sidecars so a stale WAL cannot replay |
| C8 | §4.2 Step 4 | "Verify the restored database" | **Reopen** the restored DB and verify `integrity_check='ok'`, `foreign_key_check=0`, and **original counts: 1 file, 38 activities** |
| C9 | §4.2 Step 5 | (unchanged) | **Do not auto-restart** the backend after rollback |
| C10 | §8 Rollback boundary | `... checkpoint WAL → delete WAL/SHM ...` | `... checkpoint WAL and confirm busy=0 → delete only empty sidecars → restore the timestamped backup (gated on no active connections) ...` |
| C11 | §10 post-commit note | `graceful stop backend (PID 9488) → ...` | `discover the current tree via port 8000 → gracefully stop it (force fallback) → checkpoint WAL and confirm busy=0 → delete only empty sidecars → restore the timestamped backup (gated on no active connections) → verify → no auto-restart` |

---

## 5. Requirement coverage (from the task)

| Task requirement | Satisfied by | Status |
|---|---|---|
| 1. Before every rollback: identify listener on port 8000 | §4.2 Step 1.1 (`Get-NetTCPConnection -LocalPort 8000 -State Listen`) | ✅ |
| 1. Establish its complete parent/worker process tree | §4.2 Step 1.1 (`Win32_Process` descendant walk → `$treePids`) | ✅ |
| 1. Verify its actual production database path | §4.2 Step 1.1 (command line `backend.main:app` + `.env` → `C:\Projects\SiloVault\silo_vault.db`) | ✅ |
| 1. Gracefully stop the current backend tree | §4.2 Step 1.2 (SIGINT/CTRL_C to `$stopRoot`) | ✅ |
| 1. Verify all related processes exited + port 8000 free | §4.2 Step 1.4 | ✅ |
| 2. If not gracefully stoppable: documented fallback | §4.2 Step 1.3 (force-stop `$treePids`, parent-first) | ✅ |
| 2. Verify all database connections closed | §4.2 Step 2 (`busy=0` check) + Step 1.4 (port free) | ✅ |
| 3. Checkpoint WAL: `PRAGMA wal_checkpoint(TRUNCATE)` | §4.2 Step 2 | ✅ |
| 3. Inspect all returned values, especially busy | §4.2 Step 2 (`busy, log, checkpointed`) | ✅ |
| 3. Stop if checkpointing unsuccessful | §4.2 Step 2 (`if busy != 0: raise SystemExit`) | ✅ |
| 3. Verify WAL safely empty before handling sidecars | §4.2 Step 2 (`$wal.Length -gt 0` guard) | ✅ |
| 3. Never delete a non-empty WAL | §4.2 Step 2 + Step 3b (guards before `Remove-Item`/`unlink`) | ✅ |
| 4. Restore exact timestamped backup only after no active connections | §4.2 Step 3 (gated on Steps 1+2) | ✅ |
| 5. Reopen restored DB; `integrity_check=ok`, `foreign_key_check=0`, counts 1/38 | §4.2 Step 4 | ✅ |
| 6. Do not auto-restart after rollback | §4.2 Step 5 | ✅ |
| Additional: inspect every PID reference; retain only as historical | §4.2 IMPORTANT note + this audit §3 | ✅ |

---

## 6. Post-correction verification

- `Select-String 9488|24200|21876` over the corrected plan now returns **only** the
  intentional §4.2 "No hardcoded PIDs" historical note (line ~123). **No executable step
  references a hardcoded PID.**
- All shutdown targets are now the runtime-discovered variables `$stopRoot` and `$treePids`.
- The database-connection-closed guarantee is enforced twice: (a) port 8000 free, and
  (b) `PRAGMA wal_checkpoint(TRUNCATE)` returning `busy=0`.

---

## 7. Confirmation — no production changes were made

- **Edited files:** `ORPHANED_PDF_PRODUCTION_EXECUTION_PLAN.md` (plan text only), and this
  audit document `ORPHANED_PDF_ROLLBACK_SAFETY_AUDIT.md` (new).
- **No** process was stopped or started; no `Stop-Process` / `AttachConsole` was executed.
- **No** database writes: production `silo_vault.db` read-only counts remain
  **1 file / 38 activities / 0 pending deletions** (verified at 23:32 local).
- **No** physical file moved/renamed/overwritten/deleted; `uploads/` and `.quarantine/` untouched.
- **No** source code changes; **no** Alembic/migrations; **no** commits or pushes.
- **No** production recovery executed (explicit "STOP" honored).

---

## 8. STOP confirmation

The production recovery was **NOT** executed. The corrected, PID-agnostic rollback procedure is
now ready in `ORPHANED_PDF_PRODUCTION_EXECUTION_PLAN.md` and remains **awaiting explicit approval**
before any execution.

**END OF ROLLBACK SAFETY AUDIT — NO PRODUCTION OPERATIONS EXECUTED.**
