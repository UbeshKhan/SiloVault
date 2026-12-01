import { Check, Download, Trash2, Loader2 } from 'lucide-react'
import { useExplorer } from './explorer-context'
import { mimeToKind, formatBytes, timeAgo, getIcon } from '@/lib/format'
import type { FileMetadata } from '@/lib/api'
import { getDownloadUrl, deleteFile } from '@/lib/api'
import { useState } from 'react'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Alert, type AlertType } from '@/components/ui/alert'

export function FileGrid({ files }: { files: FileMetadata[] }) {
  const { state, dispatch, refresh } = useExplorer()
  const { selectedFiles } = state
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState<{ fileId: string; name: string } | null>(null)
  const [alert, setAlert] = useState<{ type: AlertType; message: string } | null>(null)

  const handleDownload = async (fileId: string) => {
    try {
      const url = await getDownloadUrl(fileId)
      // Create a temporary link element to trigger download
      const link = document.createElement('a')
      link.href = url
      link.download = '' // Let the server determine the filename
      link.style.display = 'none'
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      // Revoke the object URL after a short delay
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      console.error(`Failed to download file ${fileId}:`, error)
      // Show error message to user via Alert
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
      // Remove from local selection if it was selected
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
      <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {files.map((file) => {
          const isSelected = selectedFiles.includes(file.id)
          const kind = mimeToKind(file.mime_type)
          const Icon = getIcon(kind)
          const selectedClass = isSelected ? 'bg-violet-soft' : 'bg-white/85 hover:bg-white/95'

          return (
            <li key={file.id}>
              <div
                className={`glass relative rounded-2xl p-4 transition-all duration-300 hover:shadow-[0_8px_24px_-12px_rgba(95,82,201,0.5)] ${selectedClass}`}
              >
                <div className="flex items-start justify-between">
                  <label className="flex items-start gap-2">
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
                    <div className="flex items-center gap-2">
                      <span className="size-8 rounded-lg bg-white/80 p-1.5 text-violet-deep">
                        <Icon className="size-full" />
                      </span>
                      <div>
                        <h3 className="line-clamp-1 text-[13.5px] font-medium text-ink">{file.name}</h3>
                        <p className="text-[11.5px] text-ink-muted">{formatBytes(file.size_bytes)}</p>
                      </div>
                    </div>
                  </label>
                  <span className="rounded-full bg-violet-soft px-1.5 text-[10px] font-semibold text-violet-deep">
                    {file.provider}
                  </span>
                </div>
                <p className="mt-2 text-[11.5px] text-ink-muted">{timeAgo(file.created_at)}</p>
                <div className="mt-3 flex justify-end gap-2">
                  <button
                    onClick={() => handleDownload(file.id)}
                    className="rounded-lg bg-white/80 p-1.5 text-ink-muted transition-colors hover:bg-white hover:text-ink"
                    title="Download"
                  >
                    <Download className="size-4" />
                  </button>
                  <button
                    onClick={() => handleDelete(file.id, file.name)}
                    disabled={deletingId === file.id}
                    className="rounded-lg bg-white/80 p-1.5 text-ink-muted transition-colors hover:bg-white hover:text-ink disabled:opacity-50"
                    title="Delete"
                  >
                    {deletingId === file.id ? <Loader2 className="size-4 animate-spin" /> : <Trash2 className="size-4" />}
                  </button>
                </div>
              </div>
            </li>
          )
        })}
      </ul>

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