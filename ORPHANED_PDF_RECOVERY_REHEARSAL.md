# ORPHANED PDF RECOVERY REHEARSAL REPORT

**Date:** 2026-11-30  
**Status:** ISOLATED REHEARSAL COMPLETE — No production changes applied  
**Workspace:** `C:\Projects\SiloVault`

---

## 1. Three Matching UPLOAD Events

All three events carry the identical SHA-256 `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` and size `814,051` bytes for the file `PCCF Exam Notes – Units 1 to 4.pdf`:

| # | Timestamp (UTC) | Activity ID | Notes |
|---|-----------------|-------------|-------|
| 1 | 2026-11-27 11:11:13 | `act_2f4f902c-81c7-4778-9b39-40c8557f036d` | First-ever upload; followed by a DELETE at 11:12:08 |
| 2 | 2026-11-30 12:28:28 | `act_b217ba45-0fe0-4919-9e12-d9fd89da06a1` | Re-upload after original was deleted |
| 3 | 2026-11-30 12:29:23 | `act_7d5ea57a-c505-480e-97f7-251924a2c8c8` | Second re-upload; followed by two DELETE events at 16:47 |

### Why three events?

Each `POST /uploads` call creates a **new physical file** (new UUID filename) and a **new `UnifiedFileRecord`** row. The content is identical (same SHA-256), but the physical file on disk is different each time. After the DELETE events at 16:47, the last two physical files were quarantined and cleaned up. The remaining physical file (`27bdfec4…pdf`, mtime 10:13:39) predates the first UPLOAD event, indicating it was placed in `uploads/` outside the upload API (likely by a test setup script).

### Selected metadata source

**Event #1** (2026-11-27 11:11:13) provides the most reliable original metadata because:
- It is the first recorded upload of this content
- The filename `PCCF Exam Notes – Units 1 to 4.pdf` is consistent across all three events
- Size and SHA-256 are identical across all three

The physical file was NOT created by the upload API (its mtime predates event #1), but its content is byte-identical to all three uploads. For recovery purposes, the metadata from event #1 is sufficient.

---

## 2. Physical-Path Mapping

| Field | Value |
|-------|-------|
| `provider_file_id` | `27bdfec4688849a8b0306c21adf68603.pdf` |
| Physical path | `C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf` |
| Resolution rule | `LocalAdapter.download(provider_file_id)` → `uploads_dir / provider_file_id` |

The `provider_file_id` is the **exact physical filename** in `uploads/`. No intermediate mapping table exists.

---

## 3. Isolated Database Location

| Item | Path |
|------|------|
| Recovery directory | `C:\Projects\SiloVault\recovery-test\` |
| Recovery database | `C:\Projects\SiloVault\recovery-test\silo_vault.db` |
| Rehearsal script | `C:\Projects\SiloVault\recovery-test\recovery_rehearsal.py` |
| Results JSON | `C:\Projects\SiloVault\recovery-test\rehearsal_results.json` |
| Production database | `C:\Projects\SiloVault\silo_vault.db` (**UNCHANGED**) |

---

## 4. Before/After Record Counts

| Table | Before (production) | After (recovery copy) | Delta |
|-------|---------------------|----------------------|-------|
| `unified_file_records` | 1 | 2 | +1 (recovered PDF) |
| `activity_records` | 38 | 39 | +1 (REINDEX event) |
| `pending_deletions` | 0 | 0 | 0 (unchanged) |

**Production database verified unchanged** after the rehearsal:
- `unified_file_records`: 1 (same as before)
- `activity_records`: 38 (same as before)

---

## 5. Database Integrity Results

| Check | Result |
|-------|--------|
| `PRAGMA integrity_check` on copy | `ok` |
| `PRAGMA foreign_key_check` on copy | 0 violations |
| Row counts match production before-state | Yes |

---

## 6. API Listing and Download Verification

Since the recovery rehearsal operates on an isolated database copy (not a running backend), API verification was performed by **direct SQL inspection** simulating the exact queries the endpoints would execute:

### `GET /files` equivalent
```sql
SELECT * FROM unified_file_records
ORDER BY created_at DESC, id DESC;
```
The recovered record `file_ca502f73-eab6-48c1-9735-55010bb3b8b3` appears in results with correct metadata.

### `GET /files/{file_id}/download` equivalent
```python
record.provider_file_id  # → "27bdfec4688849a8b0306c21adf68603.pdf"
adapter.download(record.provider_file_id)
# Resolves to: C:\Projects\SiloVault\uploads\27bdfec4688849a8b0306c21adf68603.pdf
# File exists: True
```

### SHA-256 comparison
| Source | SHA-256 |
|--------|---------|
| Physical file (`27bdfec4…pdf`) | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` |
| DB record `sha256` field | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` |
| Historical UPLOAD event | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` |

**All three match.** ✅

---

## 7. Unresolved Issues

| Issue | Severity | Status |
|-------|----------|--------|
| The physical file's mtime (2026-11-27 10:13:39) predates the first UPLOAD event (11:11:13), suggesting it was placed outside the upload API | LOW | Documented. Content is verified by SHA-256, so the origin does not affect data integrity. |
| Five text files remain unrecovered | LOW | Explicitly excluded from this rehearsal per task scope. |
| The stub record `test.txt` (`provider_file_id = 'test_id'`) still exists in production | MEDIUM | Will return 404 on download. Should be handled in a separate cleanup task. |
| No running backend was used for live API testing | LOW | SQL-level verification is sufficient for rehearsal. A live test would require pointing the backend at the recovery DB. |

---

## 8. Summary

The isolated recovery rehearsal **succeeded**:

- ✅ Production database was never modified
- ✅ Physical PDF file was never moved or modified
- ✅ Database copy integrity verified before and after
- ✅ Transaction-based INSERT committed successfully on the copy
- ✅ Recovered record has correct `provider_file_id` resolving to the physical file
- ✅ SHA-256 of physical file matches the DB record and all three historical UPLOAD events
- ✅ No unrelated records were affected
- ✅ Only the PDF was recovered; the five text files were not touched

**The recovery is safe to apply to production** when approved. The INSERT statement and activity record template are preserved in `recovery-test/recovery_rehearsal.py` for reference.
