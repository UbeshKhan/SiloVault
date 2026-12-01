import { Download, Trash2, X } from 'lucide-react'
import { useExplorer } from './explorer-context'
import { getDownloadUrl } from '@/lib/api'
import { useState } from 'react'
import { Alert, type AlertType } from '@/components/ui/alert'

export function FileActions({
  onConfirmDelete,
}: {
  onConfirmDelete?: () => void
}) {
  const { state, dispatch } = useExplorer()
  const { selectedFiles, deleting } = state
  const [alert, setAlert] = useState<{ type: AlertType; message: string } | null>(null)

  if (selectedFiles.length === 0) return null

  const handleDownloadSelected = async () => {
    for (const fileId of selectedFiles) {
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
  }

  const handleClearSelection = () => {
    dispatch({ type: 'set_selection', fileIds: [] })
  }

  return (
    <>
      <div className="relative flex items-center gap-2">
        <button
          onClick={handleClearSelection}
          className="flex items-center gap-1 rounded-lg bg-violet px-3 py-1.5 text-[12.5px] font-medium text-white shadow-[0_4px_12px_-4px_rgba(95,82,201,0.5)]"
        >
          <X className="size-3.5" />
          <span>{selectedFiles.length}</span>
          <span>Selected</span>
        </button>

        <div className="flex items-center gap-1">
          <button
            onClick={handleDownloadSelected}
            className="flex items-center gap-1.5 rounded-lg bg-white/85 px-3 py-1.5 text-[12.5px] font-medium text-ink-muted hover:bg-white hover:text-ink"
          >
            <Download className="size-3.5" />
            Download
          </button>
          <button
            onClick={onConfirmDelete}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg bg-red-50 px-3 py-1.5 text-[12.5px] font-medium text-red-600 hover:bg-red-100 disabled:opacity-50"
          >
            <Trash2 className="size-3.5" />
            Delete
          </button>
        </div>
      </div>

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