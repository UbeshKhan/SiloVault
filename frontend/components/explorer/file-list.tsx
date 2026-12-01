/** 
 * SiloVault File List — displays files in a table format.
 * 
 * Uses a shared download helper to ensure consistent download behaviour
 * across all file display components.
 */ 

import { useState } from 'react'
import { Download, Trash2, Loader2 } from 'lucide-react'
import { useExplorer } from './explorer-context'
import { getDownloadUrl, deleteFile } from '@/lib/api'
import type { FileMetadata } from '@/lib/api'
import { mimeToKind, formatBytes, timeAgo, getIcon } from '@/lib/format'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Alert, type AlertType } from '@/components/ui/alert'

// ── Shared download helper ──────────────────────────────────────────────────
/**
 * Download a file using the backend download URL.
 * 
 * - Creates a temporary link element to trigger the download
 * - Preserves the original filename (server-determined via download attribute)
 * - Revokes the object URL after a short delay to free memory
 * - Shows visible error feedback on failure
 * - Does not open a new tab (no window.open)
 * 
 * @param fileId The database ID of the file to download
 */
async function downloadFile(fileId: string) {
  try {
    const url = await getDownloadUrl(fileId)
    // Create a temporary link element to trigger the download
    const link = document.createElement('a')
    link.href = url
    link.download = '' // Let the server determine the original filename
    link.style.display = 'none'
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    // Revoke the object URL after a short delay
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (error) {
    console.error(`Failed to download file ${fileId}:`, error)
    // Show useful failure feedback to the user
    throw error
  }
}

// ── FileList component ──────────────────────────────────────────────────────

export function FileList({ files }: { files: FileMetadata[] }) {
  const { state, dispatch, refresh } = useExplorer()
  const { selectedFiles } = state
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState<{ fileId: string; name: string } | null>(null)
  const [alert, setAlert] = useState<{ type: AlertType; message: string } | null>(null)

  const handleDownload = async (fileId: string) => {
    try {
      await downloadFile(fileId)
    } catch (error) {
      setAlert({ type: 'error', message: `Failed to download file: ${error instanceof Error ? error.message : 'Unknown error'}` })
    }
  }

  const handleDelete = (fileId: string, fileName: string) => {
    setDeleteConfirm({ fileId, name: fileName })
  }

  const confirmDelete = async () => {
    if (!deleteConfirm) return
    const { fileId } = deleteConfirm
    setDeleteConfirm(null)
    setDeletingId(fileId)
    try {
      await deleteFile(fileId)
      if (selectedFiles.includes(fileId)) {
        dispatch({ type: 'set_selection', fileIds: selectedFiles.filter(id => id !== fileId) })
      }
      refresh()
    } catch (error) {
      console.error(`Failed to delete file ${fileId}:`, error)
      setAlert({ type: 'error', message: `Failed to delete file: ${error instanceof Error ? error.message : 'Unknown error'}` })
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <>
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-white/60">
          <thead className="bg-white/85 text-left text-[12px] font-semibold text-ink-muted">
            <tr>
              <th className="px-4 py-3">
                <input
                  type="checkbox"
                  checked={selectedFiles.length === files.length && files.length > 0}
                  onChange={() => {
                    const newSelection =
                      selectedFiles.length === files.length && files.length > 0
                        ? []
                        : files.map(file => file.id)
                    dispatch({ type: 'set_selection', fileIds: newSelection })
                  }}
                  className="size-4 rounded border-ink-muted/50 bg-white/80 text-violet checked:border-violet focus:ring-violet"
                />
              </th>
              <th className="px-4 py-3">Name</th>
              <th className="px-4 py-3">Category</th>
              <th className="px-4 py-3">Provider</th>
              <th className="px-4 py-3">Size</th>
              <th className="px-4 py-3">Modified</th>
              <th className="px-4 py-3">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/60 bg-white/85 text-ink">
            {files.map((file) => {
              const isSelected = selectedFiles.includes(file.id)
              const kind = mimeToKind(file.mime_type)
              const Icon = getIcon(kind)

              return (
                <tr
                  key={file.id}
                  className={isSelected ? 'bg-violet-soft' : 'hover:bg-white/95'}
                >
                  <td className="px-4 py-3">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => {
                        const newSelection = isSelected
                          ? selectedFiles.filter(id => id !== file.id)
                          : [...selectedFiles, file.id]
                        dispatch({ type: 'set_selection', fileIds: newSelection })
                      }}
                      className="size-4 rounded border-ink-muted/50 bg-white/80 text-violet checked:border-violet focus:ring-violet"
                    />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="size-6 rounded-lg bg-white/80 p-1 text-violet-deep">
                        <Icon className="size-full" />
                      </span>
                      <span className="line-clamp-1">{file.name}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3">{kind}</td>
                  <td className="px-4 py-3">
                    <span className="rounded-full bg-violet-soft px-1.5 text-[10px] font-semibold text-violet-deep">
                      {file.provider}
                    </span>
                  </td>
                  <td className="px-4 py-3">{formatBytes(file.size_bytes)}</td>
                  <td className="px-4 py-3">{timeAgo(file.created_at)}</td>
                  <td className="px-4 py-3">
                    <div className="flex gap-2">
                      <button
                        onClick={() => handleDownload(file.id)}
                        className="rounded-lg bg-white/80 p-1 text-ink-muted transition-colors hover:bg-white hover:text-ink"
                        title="Download"
                      >
                        <Download className="size-4" />
                      </button>
                      <button
                        onClick={() => handleDelete(file.id, file.name)}
                        disabled={deletingId === file.id}
                        className="rounded-lg bg-white/80 p-1 text-ink-muted transition-colors hover:bg-white hover:text-ink disabled:opacity-50"
                        title="Delete"
                      >
                        {deletingId === file.id ? <Loader2 className="size-4 animate-spin" /> : <Trash2 className="size-4" />}
                      </button>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Delete confirmation dialog */}
      <ConfirmDialog
        open={!!deleteConfirm}
        onClose={() => setDeleteConfirm(null)}
        onConfirm={confirmDelete}
        title="Delete file permanently?"
        description={`This will permanently delete "${deleteConfirm?.name}". This action cannot be undone.`}
        confirmText="Delete"
        cancelText="Cancel"
        destructive
        loading={!!deletingId}
        loadingText="Deleting…"
      />

      {/* Error/Success alerts */}
      {alert && (
        <Alert
          type={alert.type}
          message={alert.message}
          open={true}
          onClose={() => setAlert(null)}
        />
      )}
    </>
  )
}