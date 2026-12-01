# ORPHANED FILE RECOVERY DRY-RUN REPORT

**Date:** 2026-11-30  
**Status:** READ-ONLY DRY RUN (No modifications made)  
**Workspace:** `C:\Projects\SiloVault`

---

## 1. Executive Summary

An audit of the physical `uploads/` directory revealed **six physical files** present on disk. However, the SQLite metadata database (`silo_vault.db`) contains only one active record (`test.txt`, pointing to a stub/nonexistent provider file ID `test_id`). 

Historical `activity_records` indicate that previous test runs successfully uploaded and subsequently deleted files through the API/Swagger, which removed their database records while leaving newly uploaded test files present on disk.

This report provides a strict, read-only analysis and recovery mapping proposal without altering any database records, physical files, or application state.

---

## 2. Physical Files Analysis

| Physical Filename (`uploads/`) | Size (Bytes) | SHA-256 Hash | Modified Timestamp (UTC) |
| :--- | :--- | :--- | :--- |
| **`27bdfec4688849a8b0306c21adf68603.pdf`** | 814,051 | `39351bab2362a986569f391d9a396c549e3db5c13ffd0135bd2e16bd377d8636` | `2026-11-27T10:13:39Z` |
| **`94d2ff810553403db9b33cdd1b7b1047.txt`** | 51 | `b93fd12827102f00a6befc0e934422e412e3d76b239196ad63bd6635ffe757d0` | `2026-11-15T15:43:49Z` |
| **`0cf24a0312834b95a8b98cd7969b8aba.txt`** | 46 | `09fd307befe65ccbc27add12da2fae6bb3f0e0b99ac4741a036c67c339968fd0` | `2026-11-13T15:54:49Z` |
| **`502562e0211f4304ad1c5b08bf6b490a.txt`** | 46 | `09fd307befe65ccbc27add12da2fae6bb3f0e0b99ac4741a036c67c339968fd0` | `2026-11-15T10:13:46Z` |
| **`ae73566b6798443ab7e7238f6c53db21.txt`** | 46 | `09fd307befe65ccbc27add12da2fae6bb3f0e0b99ac4741a036c67c339968fd0` | `2026-11-15T08:45:36Z` |
| **`d26b6d21108c47998ca58ac28c757508.txt`** | 46 | `09fd307befe65ccbc27add12da2fae6bb3f0e0b99ac4741a036c67c339968fd0` | `2026-11-15T10:13:43Z` |

---

## 3. Proposed Recovery Mapping Table

By cross-referencing file sizes, SHA-256 hashes, and historical `activity_records` upload events, we can map physical files to their original metadata:

| Physical File | Matched Historical Record / Metadata | Match Confidence | Recommended Original Name |
| :--- | :--- | :--- | :--- |
| **`27bdfec46888...pdf`** (814,051 bytes) | Exact SHA-256 match (`39351bab...`) with `PCCF Exam Notes – Units 1 to 4.pdf` uploaded on 2026-11-30 12:29:23. | **High (Exact Hash Match)** | `PCCF Exam Notes – Units 1 to 4.pdf` |
| **`94d2ff810553...txt`** (51 bytes) | No exact SHA-256 match in upload logs (hash `b93fd128...`), but matches size/timing profile of small test texts. | **Ambiguous / Manual Review** | `small_test.txt` (or keep hash name) |
| **`0cf24a031283...txt`** (46 bytes) | Identical SHA-256 (`09fd307b...`) shared with 3 other `.txt` files on disk. | **Ambiguous** | `notes.txt` |
| **`502562e0211f...txt`** (46 bytes) | Identical SHA-256 (`09fd307b...`). | **Ambiguous** | `notes.txt` |
| **`ae73566b6798...txt`** (46 bytes) | Identical SHA-256 (`09fd307b...`). | **Ambiguous** | `notes.txt` |
| **`d26b6d21108c...txt`** (46 bytes) | Identical SHA-256 (`09fd307b...`). | **Ambiguous** | `notes.txt` |

---

## 4. Ambiguous Files Requiring Manual Review

1. **The Four Duplicate Small Text Files** (`0cf24a03...`, `502562e0...`, `ae73566b...`, `d26b6d21...`):
   - All 4 share the exact same SHA-256 (`09fd307befe65ccbc27add12da2fae6bb3f0e0b99ac4741a036c67c339968fd0`) and size (46 bytes).
   - Because multiple historical text uploads (`notes.txt`, `small.txt`, etc.) were performed, these files cannot be deterministically mapped to a single unique historical upload activity without user inspection of their text content.

2. **`94d2ff810553403db9b33cdd1b7b1047.txt`**:
   - Size: 51 bytes. Hash: `b93fd128...`. No direct log entry matches this exact hash, suggesting it was created during manual filesystem testing.

---

## 5. Safe Recovery Procedure (For Future Approval)

When ready to recover orphaned files without violating SiloVault safety principles:

1. **Do not overwrite existing files**: The physical files already reside in `uploads/` with their correct UUID storage names (`provider_file_id`).
2. **Re-index via local adapter inspection**: 
   - Write a dedicated, idempotent recovery script that inspects physical files in `uploads/` that lack a corresponding `unified_file_records` entry.
   - For each orphan, construct a valid `UnifiedFileRecord` using its actual file stats (size, MIME type, SHA-256 hash, modified time).
   - Assign `provider = 'LOCAL'`, `provider_account_id = NULL`, and `provider_file_id = <actual_filename_on_disk>`.
3. **Audit Trail**: Record an `INDEX` or `RECOVER` action in `activity_records` for each restored record.
