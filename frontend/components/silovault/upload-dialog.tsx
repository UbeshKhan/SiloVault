'use client'

import { useState, useRef, useEffect, useCallback } from 'react'
import { X, Upload, CheckCircle2, AlertCircle, Loader2, FileText, Image, Film, Music } from 'lucide-react'
import { uploadFile, ApiError, getDownloadUrl } from '@/lib/api'
import type { UploadResult } from '@/lib/api'
import { mimeToKind, formatBytes } from '@/lib/format'

// ── Types ─────────────────────────────────────────────────────────────────────

interface UploadedFile {
  file: File
  progress: number
  status: 'pending' | 'uploading' | 'success' | 'error'
  result?: UploadResult
  error?: string
  id: number // stable unique identifier for state updates
  existingFileId?: string // ID of existing file if this is a duplicate
  conflictType?: 'same_content' | 'same_name' | null
}

// ── Component ────────────────────────────────────────────────────────────────

export function UploadDialog({
  open,
  onClose,
  onUploaded,
}: {
  open: boolean
  onClose: () => void
  onUploaded?: () => void
}) {
  const [files, setFiles] = useState<UploadedFile[]>([])
  const [dragActive, setDragActive] = useState(false)
  const [showFilePicker, setShowFilePicker] = useState(false)
  const [conflictModal, setConflictModal] = useState<{
    open: boolean
    title: string
    message: string
    existingName: string
    fileName: string
    conflictType: 'same_name' | 'same_content'
    resolve: (action: 'skip' | 'continue' | 'cancel') => void
  } | null>(null)

  const inputRef = useRef<HTMLInputElement>(null)
  const isUploading = files.some(f => f.status === 'uploading')

  const promptConflict = (
    conflictType: 'same_name' | 'same_content',
    fileName: string,
    existingName: string,
    message: string
  ): Promise<'skip' | 'continue' | 'cancel'> => {
    return new Promise((resolve) => {
      setConflictModal({
        open: true,
        title: conflictType === 'same_content' ? 'Duplicate content detected' : 'Same filename conflict',
        message,
        existingName,
        fileName,
        conflictType,
        resolve: (action) => {
          setConflictModal(null)
          resolve(action)
        },
      })
    })
  }

  // Close on Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isUploading) onClose()
    }
    if (open) window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, isUploading, onClose])

  // Upload all pending files sequentially
  const startUpload = useCallback(async (entries: UploadedFile[]) => {
    for (const entry of entries) {
      // Mark as uploading immediately
      setFiles(prev => prev.map(f => f.id === entry.id ? { ...f, status: 'uploading' } : f))

      try {
        // Check for files with the same name already in this dialog's queue.
        const existingFiles = files.filter(f => f.status === 'success' || f.status === 'uploading')
        const sameNameFile = existingFiles.find(f => f.file.name === entry.file.name)

        let conflictType: 'same_name' | null = null
        let existingFileId: string | undefined = undefined

        if (sameNameFile) {
          const action = await promptConflict(
            'same_name',
            entry.file.name,
            sameNameFile.file.name,
            `A file with the same name already exists (${sameNameFile.file.name}).`
          )

          if (action === 'skip' || action === 'cancel') {
            // User chose to skip
            setFiles(prev => prev.map(f =>
              f.id === entry.id
                ? { ...f, status: 'error', error: 'Skipped: same filename' }
                : f,
            ))
            continue
          }
          conflictType = 'same_name'
          existingFileId = sameNameFile.result?.id
        }

        // Upload the file with progress tracking
        const result = await uploadFile(entry.file, {
          provider: 'LOCAL',
          onConflict: conflictType === 'same_name' ? 'new_copy' : undefined,
          onProgress: (loaded, total) => {
            const pct = total > 0 ? Math.round((loaded / total) * 100) : 0
            setFiles(prev => prev.map(f => f.id === entry.id ? { ...f, progress: pct } : f))
          },
        })

        // After upload completes, always transition to success state.
        setFiles(prev => prev.map(f =>
          f.id === entry.id
            ? { ...f, status: 'success', progress: 100, result, existingFileId, conflictType }
            : f,
        ))
      } catch (e) {
        // Handle 409 duplicate_content errors with our custom React modal
        if (e instanceof ApiError && e.status === 409) {
          const body = e.body as { detail?: { code?: string; existing?: { name: string }; message?: string } } | undefined
          if (body?.detail?.code === 'duplicate_content') {
            const existingName = body.detail.existing?.name || 'an existing file'
            const message = body.detail.message || `A file with identical content already exists (${existingName}).`

            const action = await promptConflict(
              'same_content',
              entry.file.name,
              existingName,
              message
            )

            if (action === 'continue') {
              // User chose "Continue anyway" — retry with on_conflict=new_copy
              try {
                const result = await uploadFile(entry.file, {
                  provider: 'LOCAL',
                  onConflict: 'new_copy',
                  onProgress: (loaded, total) => {
                    const pct = total > 0 ? Math.round((loaded / total) * 100) : 0
                    setFiles(prev => prev.map(f => f.id === entry.id ? { ...f, progress: pct } : f))
                  },
                })

                setFiles(prev => prev.map(f =>
                  f.id === entry.id
                    ? { ...f, status: 'success', progress: 100, result, conflictType: 'same_content' }
                    : f,
                ))
                continue
              } catch (retryError) {
                const retryMsg = retryError instanceof ApiError ? retryError.message : 'Retry failed'
                setFiles(prev => prev.map(f =>
                  f.id === entry.id ? { ...f, status: 'error', error: retryMsg } : f,
                ))
                continue
              }
            } else {
              // User chose "Skip this file" or "Cancel"
              setFiles(prev => prev.map(f =>
                f.id === entry.id ? { ...f, status: 'error', error: 'Skipped: duplicate content' } : f,
              ))
              continue
            }
          }
        }

        // Generic error handling
        const msg = e instanceof ApiError ? e.message : 'Upload failed'
        setFiles(prev => prev.map(f =>
          f.id === entry.id ? { ...f, status: 'error', error: msg } : f,
        ))
      }
    }
    // Notify parent so it can refresh
    onUploaded?.()
  }, [onUploaded, files])

  // Add files from picker
  const addFiles = useCallback((fileList: FileList | File[]) => {
    const arr = Array.from(fileList)
    const newEntries = arr.map(f => ({
      file: f,
      progress: 0,
      status: 'pending' as const,
      id: Date.now() + Math.random(), // unique id
      existingFileId: undefined,
      conflictType: null,
    }))
    setFiles(prev => [...prev, ...newEntries])
    // Start uploading the new entries immediately
    startUpload(newEntries)
  }, [startUpload])

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) addFiles(e.target.files)
    e.target.value = '' // reset so same file can be re-selected
  }

  const handleDragDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragActive(false)
    if (e.dataTransfer.files.length > 0) {
      addFiles(e.dataTransfer.files)
    }
  }

  if (!open) return null

  const clearQueue = () => {
    // Remove only finished entries. Pending files are kept: they are already
    // queued in the running upload loop and will still be uploaded, so
    // hiding them would be misleading.
    setFiles(prev => prev.filter(f => f.status === 'uploading' || f.status === 'pending'))
  }

  const successCount = files.filter(f => f.status === 'success').length
  const errorCount = files.filter(f => f.status === 'error').length
  const pendingCount = files.filter(f => f.status === 'pending').length
  const canClear = files.some(f => f.status === 'success' || f.status === 'error')

  const fileIcon = (kind: string) => {
    switch (kind) {
      case 'image': return <Image className="size-4" />
      case 'video': return <Film className="size-4" />
      case 'audio': return <Music className="size-4" />
      default: return <FileText className="size-4" />
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Upload files"
    >
      {/* Backdrop */}
      <button
        type="button"
        aria-label="Close upload dialog"
        className="absolute inset-0 bg-black/30 backdrop-blur-sm"
        onClick={() => { if (!isUploading) onClose() }}
        tabIndex={-1}
      />

      {/* Panel */}
      <div className="glass relative w-full max-w-lg rounded-[24px] p-5 shadow-[0_24px_64px_-16px_rgba(95,82,201,0.5)] sm:p-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <h2 className="font-serif text-[18px] font-semibold tracking-tight text-ink">
            Upload files
          </h2>
          <button
            type="button"
            onClick={onClose}
            disabled={isUploading}
            aria-label="Close"
            className="grid size-8 place-items-center rounded-xl text-ink-muted transition-colors hover:bg-white/70 hover:text-ink disabled:opacity-40"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Drop zone */}
        <label
          onDragOver={(e) => { e.preventDefault(); setDragActive(true) }}
          onDragLeave={() => setDragActive(false)}
          onDrop={handleDragDrop}
          className="mt-4 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed p-6 transition-colors"
        >
          <Upload className="size-6 text-violet-deep" />
          <p className="text-[13px] font-medium text-ink-muted">
            Drag files here or click to browse
          </p>
          <p className="text-[11px] text-ink-faint">
            Supports any file format · Files are stored locally
          </p>
          <input
            ref={inputRef}
            type="file"
            multiple
            className="sr-only"
            onChange={handleFileSelect}
            onClick={(e) => {
              e.stopPropagation()
              inputRef.current?.click()
            }}
          />
        </label>

        {/* File list */}
        {files.length > 0 && (
          <ul className="mt-4 max-h-48 space-y-2 overflow-y-auto">
            {files.map((entry, i) => {
              const kind = mimeToKind(entry.file.type)
              return (
                <li key={entry.id} className="flex items-center gap-3 rounded-xl bg-white/60 px-3 py-2">
                  <span className="grid size-7 shrink-0 place-items-center rounded-lg bg-violet-soft text-violet-deep">
                    {fileIcon(kind)}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12.5px] font-medium text-ink">
                      {entry.file.name}
                    </p>
                    <p className="text-[11px] text-ink-muted">
                      {formatBytes(entry.file.size)}
                    </p>
                    {entry.conflictType && (
                      <p className={`text-[10px] mt-1 ${entry.conflictType === 'same_content' ? 'text-orange-600' : 'text-blue-600'}`}>{
                        entry.conflictType === 'same_content' ? '⚠️ Identical content' : '⚠️ Same filename'
                      }</p>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {entry.status === 'uploading' && (
                      <>
                        <Loader2 className="size-3.5 animate-spin text-violet-deep" />
                        <span className="text-[11px] tabular-nums text-ink-muted">
                          {entry.progress}%
                        </span>
                      </>
                    )}
                    {entry.status === 'success' && (
                      <CheckCircle2 className="size-4 text-mint" />
                    )}
                    {entry.status === 'error' && (
                      <span title={entry.error} className="flex items-center gap-1 text-[11px] text-red-500">
                        <AlertCircle className="size-3.5" />
                        Failed
                      </span>
                    )}
                    {entry.status === 'pending' && (
                      <span className="text-[11px] text-ink-faint">Queued</span>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        )}

        {/* Summary bar */}
        {(successCount > 0 || errorCount > 0) && (
          <div className="mt-3 flex items-center gap-2 text-[12px]">
            {successCount > 0 && (
              <span className="flex items-center gap-1 text-mint">
                <CheckCircle2 className="size-3.5" />
                {successCount} uploaded
              </span>
            )}
            {errorCount > 0 && (
              <span className="flex items-center gap-1 text-red-500">
                <AlertCircle className="size-3.5" />
                {errorCount} failed
              </span>
            )}
            {canClear && (
              <button
                type="button"
                onClick={clearQueue}
                className="ml-auto rounded-lg bg-ink-muted px-3 py-1.5 text-[12px] font-semibold text-ink hover:bg-ink-muted/80"
              >
                Clear
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setFiles([])
                onClose()
              }}
              className="ml-auto rounded-lg bg-violet px-3 py-1.5 text-[12px] font-semibold text-white shadow-[0_4px_12px_-4px_rgba(95,82,201,0.5)]"
            >
              Done
            </button>
          </div>
        )}
      </div>

      {/* Custom Conflict Modal */}
      {conflictModal && conflictModal.open && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center p-4 sm:p-6"
          role="dialog"
          aria-modal="true"
          aria-label={conflictModal.title}
        >
          {/* Backdrop */}
          <div
            className="absolute inset-0 bg-black/40 backdrop-blur-sm"
            onClick={() => conflictModal.resolve('cancel')}
          />
          {/* Modal Card */}
          <div className="glass relative w-full max-w-md rounded-[24px] p-6 shadow-[0_24px_64px_-16px_rgba(95,82,201,0.6)] bg-white/95 border border-white/80">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2.5">
                <div className="grid size-9 place-items-center rounded-xl bg-orange-100 text-orange-600">
                  <AlertCircle className="size-5" />
                </div>
                <h3 className="font-serif text-[18px] font-semibold tracking-tight text-ink">
                  {conflictModal.title}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => conflictModal.resolve('cancel')}
                aria-label="Close dialog"
                className="grid size-8 place-items-center rounded-xl text-ink-muted transition-colors hover:bg-white hover:text-ink"
              >
                <X className="size-4" />
              </button>
            </div>

            <div className="space-y-3 text-[13px] text-ink-muted">
              <p className="leading-relaxed font-medium text-ink">
                {conflictModal.message}
              </p>
              <div className="rounded-xl bg-violet-soft/60 p-3 text-[12px] space-y-1 text-ink">
                <p><span className="font-semibold text-ink-muted">Incoming file:</span> {conflictModal.fileName}</p>
                <p><span className="font-semibold text-ink-muted">Existing file:</span> {conflictModal.existingName}</p>
              </div>
              <p className="text-[11.5px] text-ink-faint">
                Identical file content already exists in SiloVault. You can skip uploading this file or continue anyway to create a separate copy.
              </p>
            </div>

            <div className="mt-6 flex flex-col-reverse sm:flex-row items-center justify-end gap-2.5">
              <button
                type="button"
                onClick={() => conflictModal.resolve('skip')}
                className="w-full sm:w-auto rounded-xl bg-white/80 px-4 py-2 text-[13px] font-semibold text-ink border border-ink-muted/20 hover:bg-white hover:border-ink-muted/40 transition-all shadow-sm"
              >
                Skip this file
              </button>
              <button
                type="button"
                onClick={() => conflictModal.resolve('continue')}
                className="w-full sm:w-auto rounded-xl bg-violet px-4 py-2 text-[13px] font-semibold text-white shadow-[0_4px_16px_-4px_rgba(95,82,201,0.6)] hover:bg-violet-deep transition-all"
              >
                Continue anyway (New copy)
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}