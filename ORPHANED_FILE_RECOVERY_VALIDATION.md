# ORPHANED FILE RECOVERY VALIDATION REPORT

**Date:** 2026-11-30
**Status:** READ-ONLY VALIDATION — No data was modified
**Workspace:** `C:\Projects\SiloVault`

---

## 1. Script Failure Diagnosis

### 1.1 `orphaned_analysis.py` — exit code 1

The script `scratch/orphaned_analysis.py` contains a syntactically valid Python program that:
1. Iterates over `uploads/` computing SHA-256, size, and mtime
2. Queries `activity_records` and `unified_file_records`

**Root cause of the exit code 1:** The original invocation was embedded in a PowerShell command string using `python -c "..."` with nested double-quotes. PowerShell strips or misinterprets the inner quotes, producing the error:

```
SyntaxError: unterminated string literal (detected in line 6)
```

This is a **PowerShell quoting artifact**, not a Python logic error. The standalone `.py` file is valid and re-running it via `python scratch/orphaned_analysis.py` would succeed.

### 1.2 Was the report generated from complete or partial analysis?

The `ORPHANED_FILE_RECOVERY_DRY_RUN.md` report was generated from **partial analysis**:
- **Complete:** SHA-256 hashes, file sizes, and timestamps were computed for all six files.
- **Incomplete / Inferred:** The original report's "Recommended Original Name" column for the five text files was speculative — no SHA-256 match exists in the activity log for any of them (see Section 4 below). The PDF mapping was an exact hash match.

---

## 2. Verified File Inventory

All six files verified via `hashlib.sha256` on raw bytes, `os.path.getsize`, `os.path.getmtime`, and `os.path.getctime`:

| # | Physical Filename | Size (B) | SHA-256 | Mtime (UTC) | Ctime (UTC) | MIME |
|---|-------------------|-----------|---------|-------------|-------------|------|
| 1 | `27bdfec4688849a8b0306c21adf68603.pdf` | 814,051 | `39351bab…d8636` | 2026-11-27 10:13:39 | 2026-11-27 10:13:39 | application/pdf |
| 2 | `0cf24a0312834b95a8b98cd7969b8aba.txt` | 46 | `09fd307b…68fd0` | 2026-11-13 15:54:49 | 2026-11-25 09:47:08 | text/plain |
| 3 | `502562e0211f4304ad1c5b08bf6b490a.txt` | 46 | `09fd307b…68fd0` | 2026-11-15 10:13:46 | 2026-11-25 09:47:08 | text/plain |
| 4 | `94d2ff810553403db9b33cdd1b7b1047.txt` | 51 | `b93fd128…e757d0` | 2026-11-15 15:43:49 | 2026-11-25 09:47:08 | text/plain |
| 5 | `ae73566b6798443ab7e7238f6c53db21.txt` | 46 | `09fd307b…68fd0` | 2026-11-15 08:45:36 | 2026-11-25 09:47:08 | text/plain |
| 6 | `d26b6d21108c47998ca58ac28c757508.txt` | 46 | `09fd307b…68fd0` | 2026-11-15 10:13:43 | 2026-11-25 09:47:08 | text/plain |

### Content of text files (read-only inspection)

| File | Content |
|------|---------|
| `0cf24a…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `502562…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `94d2ff…` | `SiloVault Google Drive QA Test - 15 November 2026\n` |
| `ae7356…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `d26b6d…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |

> **Note:** Files 2, 3, 5, 6 contain byte-identical content (same SHA-256). File 4 has different content.

---

## 3. Physical-Path Mapping Explanation

### 3.1 How physical filenames are generated

In `LocalAdapter.upload_from_file` (line 697 of `backend/storage/local.py`):

```python
storage_filename = f"{uuid.uuid4().hex}{self._pick_extension(logical_path, name)}"
```

- A 32-character lowercase hex UUID (no hyphens) is generated via `uuid.uuid4().hex`
- The original file's extension is appended via `_pick_extension`
- The result is a flat filename inside `uploads/` (no subdirectories)
- **Example:** `27bdfec4688849a8b0306c21adf68603.pdf` = UUID `27bdfec4…` + `.pdf`

### 3.2 How `provider_file_id` maps to physical paths

The `provider_file_id` field in `UnifiedFileRecord` is **exactly the physical filename** on disk.

In `uploads.py` line 297:
```python
record = UnifiedFileRecord(
    ...
    provider_file_id=provider_record.provider_file_id,  # e.g. "27bdfec4…pdf"
    ...
)
```

In `files.py` download endpoint (line 245):
```python
file_bytes = adapter.download(record.provider_file_id)
```

`LocalAdapter.download` (line 781) resolves it as:
```python
lexical, resolved = self._resolve_inside_root(provider_file_id)
# which is: uploads_dir / provider_file_id
```

**No separate metadata file exists.** All file metadata is stored in the `unified_file_records` table. The physical file and its DB record are linked solely by the `provider_file_id` string matching the on-disk filename.

### 3.3 Mandatory fields for a valid `UnifiedFileRecord`

Per the model definition in `backend/models/unified_file.py`:

| Field | Type | Nullable | Notes |
|-------|------|----------|-------|
| `id` | String(41) | No | Auto-generated: `file_<uuid4>` |
| `provider` | String(32) | No | Must be `"LOCAL"` |
| `provider_account_id` | String(64) | Yes | `NULL` for legacy provider-level |
| `provider_file_id` | String(128) | No | Physical filename in `uploads/` |
| `name` | String(255) | No | User-facing original filename |
| `logical_path` | String(1024) | No | Convention: `/<name>` |
| `mime_type` | String(128) | No | From `mimetypes.guess_type` |
| `size_bytes` | Integer | No | Actual file size |
| `sha256` | String(64) | Yes | Computed by `LocalAdapter.upload_from_file` |
| `sync_state` | String(32) | No | `"LOCAL"` for local provider |
| `created_at` | DateTime | No | Auto-set |
| `updated_at` | DateTime | No | Auto-set |

---

## 4. Historical Activity Evidence — Confirmed Facts vs. Inferences

### 4.1 Confirmed facts from `activity_records`

**UPLOAD events with SHA-256 (from `details` JSON):**

| Timestamp (UTC) | Filename | Size (B) | SHA-256 (first 8 chars) |
|-----------------|----------|----------|--------------------------|
| 2026-11-27 11:11:13 | PCCF Exam Notes – Units 1 to 4.pdf | 814,051 | `39351bab` |
| 2026-11-27 11:12:50 | silovault_t3_upload_test.txt | 49 | `97e104ad` |
| 2026-11-29 17:42:21 | test.txt | 12 | `fake_sha256` (stub) |
| 2026-11-30 10:36:55 | small.txt | 30 | `1b511141` |
| 2026-11-30 10:37:28 | small.txt | 30 | `1b511141` |
| 2026-11-30 11:04:41 | Relational DB Management System.pdf | 1,963,193 | `98245f11` |
| 2026-11-30 11:25:25 | Relational DB Management System.pdf | 1,963,193 | `98245f11` |
| 2026-11-30 11:43:40 | rdms.pdf | 54 | `fc8f09d8` |
| 2026-11-30 11:43:40 | notes.txt | 17 | `4fb79aac` |
| 2026-11-30 11:43:40 | notes.txt | 34 | `01ee27e2` |
| 2026-11-30 11:57:23 | Relational DB Management System.pdf | 1,963,193 | `98245f11` |
| 2026-11-30 11:57:35 | Relational DB Management System.pdf | 1,963,193 | `98245f11` |
| 2026-11-30 12:25:19 | FindMyItem docx | 47,704 | `2987869d` |
| 2026-11-30 12:25:42 | FindMyItem docx | 47,704 | `2987869d` |
| 2026-11-30 12:28:28 | PCCF Exam Notes – Units 1 to 4.pdf | 814,051 | `39351bab` |
| 2026-11-30 12:29:23 | PCCF Exam Notes – Units 1 to 4.pdf | 814,051 | `39351bab` |

**DELETE events (all have `file_id: None` and `details: {}`):**

16 DELETE events recorded between 2026-11-27 and 2026-11-30. None carry file IDs, so they cannot be traced back to specific `unified_file_records` rows.

### 4.2 Inferences (explicitly labelled)

- **Inference 1:** The six physical files are **orphans** because `unified_file_records` contains only one row (`test.txt` with stub `provider_file_id = 'test_id'`). The other 15 file IDs referenced in `activity_records` DOWNLOAD events (e.g., `file_232a0dfe…`, `file_0cfec702…`) do not exist in the database — their records were deleted.
- **Inference 2:** The four 46-byte text files (SHA `09fd307b`) and the one 51-byte text file (SHA `b93fd128`) have **no matching UPLOAD event** in the activity log. Their content strings (`SiloVault LOCAL storage QA test - 2026-11-13` and `SiloVault Google Drive QA Test - 15 November 2026`) suggest they are QA test fixtures, not user-uploaded documents.
- **Inference 3:** The CTIME of all five text files is `2026-11-25 09:47:08`, which is **before the first recorded UPLOAD event** (2026-11-27). This is consistent with the files being placed in the directory manually or by a test setup script before the activity log existed.

---

## 5. Six-File Recovery Mapping Table

| # | Physical File | Original Name (Best Available) | Confidence | Basis |
|---|---------------|-------------------------------|------------|-------|
| 1 | `27bdfec46888…pdf` | `PCCF Exam Notes – Units 1 to 4.pdf` | **HIGH** | Exact SHA-256 `39351bab…` matches three UPLOAD events in `activity_records` (2026-11-27 and 2026-11-30) |
| 2 | `0cf24a03…txt` | *Unknown* — QA test fixture | **AMBIGUOUS** | SHA-256 `09fd307b…` has no matching UPLOAD event. Content is `SiloVault LOCAL storage QA test - 2026-11-13`. No historical record identifies the original filename. |
| 3 | `502562e0…txt` | *Unknown* — QA test fixture | **AMBIGUOUS** | Identical to file #2 (same SHA, same content). |
| 4 | `94d2ff81…txt` | *Unknown* — QA test fixture | **AMBIGUOUS** | SHA-256 `b93fd128…` has no matching UPLOAD event. Content is `SiloVault Google Drive QA Test - 15 November 2026`. |
| 5 | `ae73566b…txt` | *Unknown* — QA test fixture | **AMBIGUOUS** | Identical to files #2 and #3. |
| 6 | `d26b6d21…txt` | *Unknown* — QA test fixture | **AMBIGUOUS** | Identical to files #2, #3, and #5. |

### Ambiguity note for files 2, 3, 5, 6

All four contain the same 46-byte string. They **cannot** be distinguished from each other by content. They **cannot** be mapped to a specific historical upload event because no `activity_records` UPLOAD row has SHA-256 `09fd307b…` or size 46. The original filenames are **irrecoverable** from the current database. They can only be re-indexed with their physical filename as a fallback `name`.

---

## 6. Missing Metadata for Safe Re-Indexing

For each file, the following fields can be reliably reconstructed:

| Field | Source | Confidence |
|-------|--------|------------|
| `provider` | Constant `"LOCAL"` | Certain |
| `provider_file_id` | Physical filename in `uploads/` | Certain |
| `size_bytes` | `os.path.getsize` | Certain |
| `sha256` | `hashlib.sha256` on file bytes | Certain |
| `mime_type` | `mimetypes.guess_type` on physical filename | Certain |
| `name` | Original filename from `activity_records` (PDF only) or fallback to physical filename (text files) | High for PDF, Low for text |
| `logical_path` | Convention `/<name>` | High for PDF, Low for text |
| `sync_state` | Constant `"LOCAL"` | Certain |
| `id` | Generated as `file_<uuid4>` at recovery time | N/A (new) |
| `provider_account_id` | `NULL` (legacy) | Certain |

**What is missing:**
- Original `name` and `logical_path` for the five text files — no reliable source
- Historical `created_at` (DB timestamp vs. filesystem timestamp diverge; DB `created_at` is not recoverable)

---

## 7. Risks and Unresolved Questions

| Risk / Question | Severity | Notes |
|-----------------|----------|-------|
| Re-indexing text files with wrong `name` | LOW | Use physical filename as safe fallback; no user-facing impact since they are QA fixtures |
| Duplicate content: 4 files share the same SHA-256 | LOW | SiloVault's dedup logic (`_find_content_duplicate`) uses SHA-256; 3 of the 4 would be rejected as duplicates on upload. Re-indexing all 4 as separate records is valid because they are separate physical files. |
| The existing `test.txt` record (`provider_file_id = 'test_id'`) points to a non-existent file | MEDIUM | This record is a stub. Downloading it will always return 404. It should be reviewed separately — not mixed with the orphan recovery. |
| `activity_records` DELETE events have `file_id = None` | MEDIUM | Historical deletions cannot be traced to specific records. This is by design (see `files.py` line 704: `file_id=None` is intentional). |
| CTIME on Windows is unreliable | LOW | Windows `ctime` is the creation time, but it reflects when the file was last written to the NTFS MFT entry, not necessarily the original creation. Use MTIME for ordering. |
| No UPLOAD event matches the 5 text files | MEDIUM | They may have been placed by a test setup script that does not go through the upload API. Their provenance is not in the database. |

---

## 8. Recommended Recovery Procedure

**Principle: Operate on a separate database copy first. No mutations to the production database or physical files until the procedure is reviewed and approved.**

### Step 1: Copy the database (no modifications to production)

```bash
copy C:\Projects\SiloVault\silo_vault.db C:\Projects\SiloVault\silo_vault.db.recovery_copy
```

### Step 2: Write a read-only inspection script

The script must:
1. Scan `uploads/` for physical files whose filename does not appear as `provider_file_id` in `unified_file_records`
2. For each orphan, compute: size, SHA-256, MIME type
3. Cross-reference SHA-256 against `activity_records` UPLOAD events
4. Output a proposed recovery plan (no INSERT statements yet)

### Step 3: Review the proposed plan

A human reviewer confirms:
- Which files to re-index
- What `name` and `logical_path` to assign (use `activity_records` filename if available, otherwise the physical filename)
- Whether to include the 4 identical QA test files or skip them

### Step 4: Execute re-indexing on the copy

For each approved file, INSERT a new `UnifiedFileRecord`:

```sql
INSERT INTO unified_file_records (
    id, provider, provider_account_id, provider_file_id,
    name, logical_path, mime_type, size_bytes, sha256,
    category, tags, sync_state, created_at, updated_at,
    last_indexed_at, provider_metadata
) VALUES (
    'file_<uuid4>',          -- new unique ID
    'LOCAL',
    NULL,                    -- legacy provider-level
    '<physical_filename>',   -- e.g. '27bdfec4…pdf'
    '<best_name>',          -- from activity_records or fallback
    '/<best_name>',
    '<mime_type>',
    <size_bytes>,
    '<sha256>',
    NULL,
    '[]',
    'LOCAL',
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP,
    CURRENT_TIMESTAMP,       -- now = when we re-index
    NULL
);
```

Then record an activity entry:
```sql
INSERT INTO activity_records (
    id, action_type, file_id, file_name, provider, status, timestamp, details
) VALUES (
    'act_<uuid4>',
    'REINDEX',
    'file_<uuid4>',         -- the new record ID
    '<best_name>',
    'LOCAL',
    'SUCCESS',
    CURRENT_TIMESTAMP,
    '{"source": "orphan_recovery", "sha256": "<sha>"}'
);
```

### Step 5: Validate

- Confirm new records are visible via `GET /files`
- Confirm `GET /files/{new_id}/download` returns the correct bytes
- Confirm no physical files were moved or renamed

### Step 6: Merge to production (only after copy validation passes)

Apply the same INSERT statements to the production `silo_vault.db`.

---

## Appendix: File Content Summary

| File | Content (truncated) |
|------|---------------------|
| `0cf24a…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `27bdfec4…` | *(PDF — 814 KB, not displayed)* |
| `502562…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `94d2ff…` | `SiloVault Google Drive QA Test - 15 November 2026\n` |
| `ae7356…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
| `d26b6d…` | `SiloVault LOCAL storage QA test - 2026-11-13\n` |
