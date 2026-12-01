'use client'

import { useEffect, useRef, useState } from 'react'
import { Bell, FolderPlus, Search, Sun, Moon, Monitor, Upload } from 'lucide-react'
import { BrandMark } from './window-frame'
import { UploadDialog } from './upload-dialog'
import { useDashboard } from '@/lib/dashboard-context'

export function Topbar() {
  const [theme, setTheme] = useState<'system' | 'light' | 'dark'>('system')
  const [showUploadDialog, setShowUploadDialog] = useState(false)
  const { refresh } = useDashboard()
  useEffect(() => {
    const saved = window.localStorage.getItem('silovault-theme')
    const initial = saved === 'light' || saved === 'dark' ? saved : 'system'
    setTheme(initial)
    if (initial === 'system') document.documentElement.removeAttribute('data-theme')
    else document.documentElement.dataset.theme = initial
  }, [])
  const cycleTheme = () => {
    const next = theme === 'system' ? 'dark' : theme === 'dark' ? 'light' : 'system'
    setTheme(next)
    if (next === 'system') { document.documentElement.removeAttribute('data-theme'); window.localStorage.removeItem('silovault-theme') }
    else { document.documentElement.dataset.theme = next; window.localStorage.setItem('silovault-theme', next) }
  }
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        inputRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <div className="flex items-center gap-3 px-5 pb-1 pt-5 lg:px-8">
      <div className="md:hidden">
        <BrandMark size={34} />
      </div>

      <label className="glass-thin group flex h-11 min-w-0 flex-1 items-center gap-3 rounded-2xl px-4 transition-all duration-300 focus-within:bg-white/80 focus-within:shadow-[0_0_0_4px_rgba(169,157,240,0.22),0_10px_26px_-14px_rgba(95,82,201,0.5)] lg:max-w-[560px]">
        <Search className="size-4 shrink-0 text-ink-faint transition-colors group-focus-within:text-violet" aria-hidden />
        <span className="sr-only">Search files, folders and people</span>
        <input
          ref={inputRef}
          type="search"
          placeholder="Search files, folders, people…"
          className="min-w-0 flex-1 bg-transparent text-[13.5px] text-ink outline-none placeholder:text-ink-faint [&::-webkit-search-cancel-button]:hidden"
        />
        <kbd className="hidden rounded-lg bg-white/70 px-2 py-1 font-sans text-[10.5px] font-semibold text-ink-muted shadow-[inset_0_-1px_0_rgba(123,111,224,0.15)] sm:block">
          Ctrl K
        </kbd>
      </label>

      <div className="ml-auto flex items-center gap-2">
        <button
          type="button"
          disabled
          title="Folder creation is not yet available"
          className="glass-thin hidden h-11 cursor-not-allowed items-center gap-2 rounded-2xl px-4 text-[13px] font-semibold text-ink-faint xl:flex"
        >
          <FolderPlus className="size-4 text-ink-faint" aria-hidden />
          New folder
          <span className="rounded-full bg-white/40 px-1.5 py-0.5 text-[10px]">Soon</span>
        </button>
        <button
          type="button"
          onClick={() => setShowUploadDialog(true)}
          className="flex h-11 items-center gap-2 rounded-2xl px-4 text-[13px] font-semibold text-white shadow-[0_14px_26px_-12px_rgba(95,82,201,0.75),inset_0_1px_0_rgba(255,255,255,0.45)] transition-transform duration-300 hover:-translate-y-0.5"
          style={{ background: 'linear-gradient(135deg, #a99df0 0%, #7b6fe0 60%, #8ab9ee 140%)' }}
        >
          <Upload className="size-4" aria-hidden />
          <span className="hidden sm:inline">Upload</span>
          <span className="sr-only sm:hidden">Upload</span>
        </button>
        <button type="button" onClick={cycleTheme} aria-label={`Theme: ${theme}. Change theme`} title={`Theme: ${theme} · click to change`} className="glass-thin grid size-11 place-items-center rounded-2xl text-ink-muted transition-all duration-300 hover:-translate-y-0.5 hover:bg-white/80 hover:text-ink">
          {theme === 'system' ? <Monitor className="size-[17px]" /> : theme === 'dark' ? <Moon className="size-[17px]" /> : <Sun className="size-[17px]" />}
        </button>
        <button
          type="button"
          disabled
          title="Notifications are not yet available"
          aria-label="Notifications (coming soon)"
          className="glass-thin relative grid size-11 cursor-not-allowed place-items-center rounded-2xl text-ink-faint"
        >
          <Bell className="size-[18px]" />
        </button>
      </div>

      <UploadDialog
        open={showUploadDialog}
        onClose={() => setShowUploadDialog(false)}
        onUploaded={() => {
          refresh()
        }}
      />
    </div>
  )
}
