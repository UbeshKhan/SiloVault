'use client'

import { Minus, Square, Vault, X } from 'lucide-react'
import { usePathname } from 'next/navigation'

export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <span
      className="grid place-items-center rounded-[10px] text-white shadow-[0_6px_14px_-6px_rgba(95,82,201,0.7),inset_0_1px_0_rgba(255,255,255,0.5)]"
      style={{
        width: size,
        height: size,
        background: 'linear-gradient(140deg, #a99df0 0%, #7b6fe0 55%, #7fb6ee 130%)',
      }}
    >
      <Vault style={{ width: size * 0.56, height: size * 0.56 }} strokeWidth={2} aria-hidden />
    </span>
  )
}

function getPageName(pathname: string): string {
  if (pathname === '/explorer') return 'Explorer'
  return 'Overview'
}

export function WindowFrame({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const pageName = getPageName(pathname)

  return (
    <div className="min-h-dvh md:p-5 xl:p-8">
      <div className="glass rise mx-auto flex h-dvh max-w-[1680px] flex-col overflow-hidden md:h-[calc(100dvh-2.5rem)] md:rounded-[30px] xl:h-[calc(100dvh-4rem)]">
        <header className="flex h-11 shrink-0 items-center justify-between border-b border-border bg-[var(--frame)] pl-4">
          <div className="flex items-center gap-2.5">
            <BrandMark size={22} />
            <span className="text-[12.5px] font-semibold tracking-tight text-ink">SiloVault</span>
            <span className="hidden text-[12px] text-ink-faint sm:inline">/ {pageName}</span>
          </div>
          <div className="flex h-full items-stretch" aria-label="Window controls" role="group">
            <button
              type="button"
              aria-label="Minimize"
              className="grid w-11 place-items-center text-ink-muted transition-colors hover:bg-[var(--surface-hover)]"
            >
              <Minus className="size-3.5" />
            </button>
            <button
              type="button"
              aria-label="Maximize"
              className="grid w-11 place-items-center text-ink-muted transition-colors hover:bg-[var(--surface-hover)]"
            >
              <Square className="size-3" />
            </button>
            <button
              type="button"
              aria-label="Close"
              className="grid w-11 place-items-center text-ink-muted transition-colors hover:bg-[#f7b7c8] hover:text-white md:rounded-tr-[30px]"
            >
              <X className="size-3.5" />
            </button>
          </div>
        </header>
        <div className="flex min-h-0 flex-1">{children}</div>
      </div>
    </div>
  )
}
