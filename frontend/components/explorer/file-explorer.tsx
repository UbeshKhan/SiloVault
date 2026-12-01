"use client"

import { useState } from 'react'
import { useExplorer } from './explorer-context'
import { ViewToggle } from './view-toggle'
import { FileGrid } from './file-grid'
import { FileList } from './file-list'
import { FileActions } from './file-actions'
import { PaginationControls } from './pagination-controls'
import { SortControls } from './sort-controls'
import { AlertCircle, Loader2, RefreshCw, CheckCircle2, X } from 'lucide-react'

export function FileExplorer() {
  const { state, dispatch, deleteSelected, refresh } = useExplorer()
  const { viewMode, files, totalFiles, loading, error, deleting, selectedFiles, searchQuery } = state
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  const filteredFiles = files.filter((file) =>
    file.name.toLowerCase().includes(searchQuery.toLowerCase())
  )

  const dismissError = () => dispatch({ type: 'reset_error' })
  const retry = () => {
    dismissError()
    refresh()
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 p-6 text-ink-muted">
        <Loader2 className="size-4 animate-spin text-violet-deep" />
        Loading files...
      </div>
    )
  }

  if (error) {
    return (
      <div className="p-6">
        <div className="flex items-start gap-3 rounded-2xl bg-red-50 p-4">
          <AlertCircle className="mt-0.5 size-4 shrink-0 text-red-500" />
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-medium text-red-700">
              Error loading files: {error}
            </p>
            <button
              onClick={retry}
              className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-red-100 px-3 py-1.5 text-[12px] font-semibold text-red-700 hover:bg-red-200"
            >
              <RefreshCw className="size-3.5" />
              Retry
            </button>
          </div>
          <button
            onClick={dismissError}
            className="rounded-lg p-1 text-red-400 hover:bg-red-100"
            aria-label="Dismiss"
          >
            <X className="size-4" />
          </button>
        </div>
      </div>
    )
  }

  if (files.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 p-10 text-center">
        <CheckCircle2 className="size-8 text-ink-faint" />
        <p className="text-[14px] font-medium text-ink-muted">No files yet</p>
        <p className="text-[12px] text-ink-faint">
          Upload files from the dashboard to see them here.
        </p>
      </div>
    )
  }

  const handleConfirmDelete = async () => {
    setShowDeleteConfirm(false)
    await deleteSelected()
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <ViewToggle />
          <SortControls />
          <input
            type="text"
            placeholder="Search files..."
            value={searchQuery}
            onChange={(e) => dispatch({ type: 'set_search', query: e.target.value })}
            className="rounded-lg border border-ink-faint px-3 py-1.5 text-[12px] focus:border-violet-deep focus:outline-none"
          />
          <span className="text-[12px] text-ink-faint">
            {filteredFiles.length} file{filteredFiles.length !== 1 ? 's' : ''}
          </span>
        </div>
        <FileActions onConfirmDelete={() => setShowDeleteConfirm(true)} />
      </div>

      {viewMode === 'grid' ? <FileGrid files={filteredFiles} /> : <FileList files={filteredFiles} />}

      <PaginationControls />

      {/* Delete confirmation modal */}
      {showDeleteConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <button
            type="button"
            aria-label="Close confirmation"
            className="absolute inset-0 bg-black/30 backdrop-blur-sm"
            onClick={() => setShowDeleteConfirm(false)}
            tabIndex={-1}
          />
          <div className="glass relative w-full max-w-sm rounded-2xl p-5">
            <h3 className="text-[15px] font-semibold text-ink">
              Delete {selectedFiles.length} file{selectedFiles.length !== 1 ? 's' : ''}?
            </h3>
            <p className="mt-1 text-[12.5px] text-ink-muted">
              This will permanently remove the selected files. This action cannot be undone.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setShowDeleteConfirm(false)}
                className="rounded-lg bg-white/80 px-4 py-2 text-[12.5px] font-semibold text-ink-muted hover:bg-white"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmDelete}
                disabled={deleting}
                className="flex items-center gap-1.5 rounded-lg bg-red-600 px-4 py-2 text-[12.5px] font-semibold text-white hover:bg-red-700 disabled:opacity-50"
              >
                {deleting && <Loader2 className="size-3.5 animate-spin" />}
                {deleting ? 'Deleting…' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
