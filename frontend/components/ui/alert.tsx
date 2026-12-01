"use client"

import { X, AlertCircle, CheckCircle2, Info } from "lucide-react"
import { useEffect, useState } from "react"
import { cn } from "@/lib/utils"

export type AlertType = "error" | "success" | "info" | "warning"

interface AlertProps {
  /** The type of alert, determines styling and icon */
  type: AlertType
  /** The message to display */
  message: string
  /** Optional title */
  title?: string
  /** Whether the alert is visible */
  open: boolean
  /** Callback when the alert is dismissed */
  onClose: () => void
  /** Auto-dismiss after duration (ms), 0 = no auto-dismiss */
  duration?: number
  /** Additional CSS classes */
  className?: string
}

const typeStyles: Record<AlertType, { bg: string; border: string; text: string; iconColor: string }> = {
  error: { bg: "bg-red-50", border: "border-red-200", text: "text-red-700", iconColor: "text-red-500" },
  success: { bg: "bg-emerald-50", border: "border-emerald-200", text: "text-emerald-700", iconColor: "text-emerald-500" },
  info: { bg: "bg-blue-50", border: "border-blue-200", text: "text-blue-700", iconColor: "text-blue-500" },
  warning: { bg: "bg-amber-50", border: "border-amber-200", text: "text-amber-700", iconColor: "text-amber-500" },
}

const typeIcons: Record<AlertType, React.ReactNode> = {
  error: <AlertCircle className="size-4 shrink-0" />,
  success: <CheckCircle2 className="size-4 shrink-0" />,
  info: <Info className="size-4 shrink-0" />,
  warning: <AlertCircle className="size-4 shrink-0" />,
}

export function Alert({
  type,
  message,
  title,
  open,
  onClose,
  duration = 5000,
  className,
}: AlertProps) {
  const [visible, setVisible] = useState(open)

  useEffect(() => {
    setVisible(open)
  }, [open])

  useEffect(() => {
    if (!visible || duration <= 0) return
    const timer = setTimeout(() => {
      setVisible(false)
      onClose()
    }, duration)
    return () => clearTimeout(timer)
  }, [visible, duration, onClose])

  if (!visible) return null

  const styles = typeStyles[type]
  const Icon = typeIcons[type]

  return (
    <div
      className={cn(
        "fixed bottom-4 right-4 z-[60] w-full max-w-sm animate-slide-in",
        className
      )}
      role="alert"
      aria-live="polite"
    >
      <div
        className={cn(
          "flex items-start gap-3 rounded-xl border p-4 shadow-lg backdrop-blur-sm",
          styles.bg,
          styles.border,
          styles.text
        )}
      >
        <div className={cn("flex-shrink-0 mt-0.5", styles.iconColor)}>
          {Icon}
        </div>
        <div className="flex-1 min-w-0">
          {title && (
            <p className="font-semibold text-[13px]">{title}</p>
          )}
          <p className={cn("mt-1 text-[12.5px] leading-relaxed", title ? "" : "font-medium")}>
            {message}
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setVisible(false)
            onClose()
          }}
          aria-label="Dismiss"
          className="shrink-0 flex items-center justify-center size-6 rounded-lg text-ink-muted/60 hover:text-ink hover:bg-white/50 transition-colors"
        >
          <X className="size-3.5" />
        </button>
      </div>
    </div>
  )
}

// Simple hook for showing alerts
export function useAlert() {
  const [alerts, setAlerts] = useState<Array<{ id: number; type: AlertType; title?: string; message: string }>>([])

  const showAlert = (type: AlertType, message: string, title?: string) => {
    const id = Date.now() + Math.random()
    setAlerts((prev) => [...prev, { id, type, message, title }])
    return id
  }

  const dismissAlert = (id: number) => {
    setAlerts((prev) => prev.filter((a) => a.id !== id))
  }

  return { alerts, showAlert, dismissAlert }
}