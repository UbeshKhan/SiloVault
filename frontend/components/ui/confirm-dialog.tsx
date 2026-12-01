"use client"

import { X } from "lucide-react"
import { useEffect, useRef } from "react"
import { cn } from "@/lib/utils"

interface ConfirmDialogProps {
  /** Whether the dialog is open */
  open: boolean
  /** Callback when the dialog is dismissed (cancel or backdrop click) */
  onClose: () => void
  /** Callback when the user confirms the action */
  onConfirm: () => void
  /** Dialog title */
  title: string
  /** Dialog message/description */
  description: string
  /** Confirm button text */
  confirmText?: string
  /** Cancel button text */
  cancelText?: string
  /** Whether the action is destructive (uses red styling) */
  destructive?: boolean
  /** Whether a confirmation action is in progress */
  loading?: boolean
  /** Loading text for confirm button */
  loadingText?: string
  /** Additional CSS classes for the dialog panel */
  className?: string
}

export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmText = "Confirm",
  cancelText = "Cancel",
  destructive = false,
  loading = false,
  loadingText,
  className,
}: ConfirmDialogProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  const previousFocusRef = useRef<HTMLElement | null>(null)

  // Focus management
  useEffect(() => {
    if (open) {
      previousFocusRef.current = document.activeElement as HTMLElement
      // Focus the cancel button by default (safer for destructive actions)
      setTimeout(() => {
        const cancelBtn = panelRef.current?.querySelector('[data-action="cancel"]') as HTMLElement
        cancelBtn?.focus()
      }, 0)
    } else if (previousFocusRef.current) {
      previousFocusRef.current.focus()
    }
  }, [open])

  // Escape key handling
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!open) return
      if (e.key === "Escape") {
        onClose()
      }
    }
    if (open) {
      document.addEventListener("keydown", handleKeyDown)
    }
    return () => document.removeEventListener("keydown", handleKeyDown)
  }, [open, onClose])

  if (!open) return null

  const confirmStyles = destructive
    ? "flex items-center gap-1.5 rounded-lg bg-red-600 px-4 py-2 text-[12.5px] font-semibold text-white hover:bg-red-700 disabled:opacity-50"
    : "flex items-center gap-1.5 rounded-lg bg-violet px-4 py-2 text-[12.5px] font-semibold text-white hover:bg-violet-deep disabled:opacity-50"

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-dialog-title"
      aria-describedby="confirm-dialog-description"
    >
      {/* Backdrop */}
      <button
        type="button"
        aria-label="Close confirmation dialog"
        className="absolute inset-0 bg-black/30 backdrop-blur-sm"
        onClick={onClose}
        tabIndex={-1}
      />

      {/* Panel */}
      <div
        ref={panelRef}
        className={cn(
          "glass relative w-full max-w-sm rounded-2xl p-5 shadow-[0_24px_64px_-16px_rgba(95,82,201,0.5)]",
          className
        )}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1">
            <h3 id="confirm-dialog-title" className="text-[15px] font-semibold text-ink">
              {title}
            </h3>
            <p id="confirm-dialog-description" className="mt-1 text-[12.5px] text-ink-muted">
              {description}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="shrink-0 grid size-8 place-items-center rounded-xl text-ink-muted transition-colors hover:bg-white/70 hover:text-ink"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            data-action="cancel"
            onClick={onClose}
            disabled={loading}
            className="rounded-lg bg-white/80 px-4 py-2 text-[12.5px] font-semibold text-ink-muted hover:bg-white disabled:opacity-50"
          >
            {cancelText}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={loading}
            className={confirmStyles}
          >
            {loading && (
              <>
                <svg
                  className="size-3.5 animate-spin"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <circle
                    cx="12"
                    cy="12"
                    r="10"
                    stroke="currentColor"
                    strokeWidth="3"
                    fill="none"
                    strokeLinecap="round"
                    strokeDasharray="31.4 31.4"
                    style={{ strokeDashoffset: 0 }}
                  />
                </svg>
                {loadingText || "Processing…"}
              </>
            )}
            {!loading && confirmText}
          </button>
        </div>
      </div>
    </div>
  )
}