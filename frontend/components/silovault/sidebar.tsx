'use client'

import { useState, useEffect } from 'react'
import { useRouter, usePathname } from 'next/navigation'
import { Plus, Settings, ShieldCheck } from 'lucide-react'
import { cn } from '@/lib/utils'
import { navFooter, navLibrary, navPrimary, tones, type NavItem } from './data'

// Map nav labels to routes (only items that have a real route)
const NAV_ROUTES: Record<string, string> = {
  Overview: '/',
  Explorer: '/explorer',
}

const DISABLED_ITEMS = ['Recent', 'Favorites', 'Shared', 'Private Vault']
const LIBRARY_ITEMS = ['Documents', 'Photos', 'Media', 'Audio', 'Archives']

function NavButton({
  item,
  active,
  onSelect,
  dotColor,
  disabled,
}: {
  item: NavItem
  active: boolean
  onSelect: () => void
  dotColor?: string
  disabled?: boolean
}) {
  const Icon = item.icon
  return (
    <button
      type="button"
      onClick={disabled ? undefined : onSelect}
      disabled={disabled}
      aria-current={active ? 'page' : undefined}
      title={disabled ? `${item.label} (coming soon)` : item.label}
      className={cn(
        'group relative flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-[13.5px] font-medium transition-all duration-300',
        'justify-center lg:justify-start',
        disabled ? 'cursor-not-allowed opacity-50' : '',
        active
          ? 'bg-white/80 text-violet-deep shadow-[0_8px_20px_-12px_rgba(95,82,201,0.55),inset_0_1px_0_#fff]'
          : 'text-ink-muted hover:bg-white/50 hover:text-ink',
      )}
    >
      <span
        className={cn(
          'grid size-7 shrink-0 place-items-center rounded-[10px] transition-colors',
          active ? 'bg-violet-soft' : 'bg-transparent group-hover:bg-white/60',
        )}
        style={!active && dotColor ? { color: dotColor } : undefined}
      >
        <Icon className="size-[17px]" strokeWidth={1.9} aria-hidden />
      </span>
      <span className="hidden flex-1 text-left lg:inline">{item.label}</span>
      {(item.badge || disabled) && (
        <span className="hidden rounded-full bg-violet px-1.5 py-0.5 text-[10px] font-semibold leading-none text-white lg:inline">
          {disabled ? 'Soon' : item.badge}
        </span>
      )}
    </button>
  )
}

export function Sidebar() {
  const router = useRouter()
  const pathname = usePathname()
  const [active, setActive] = useState('Overview')

  // Determine active item from current URL
  useEffect(() => {
    if (pathname === '/explorer') setActive('Explorer')
    else setActive('Overview')
  }, [pathname])

  const handleNavSelect = (label: string) => {
    setActive(label)
    const route = NAV_ROUTES[label]
    if (route !== undefined) {
      router.push(route)
    }
  }

  return (
    <aside
      aria-label="Primary"
      className="hidden w-[76px] shrink-0 flex-col gap-5 border-r border-white/60 bg-white/25 p-3 md:flex lg:w-[256px] lg:p-4"
    >
      <button
        type="button"
        disabled
        title="Create new file or folder (coming soon)"
        aria-label="New (coming soon)"
        className="group flex cursor-not-allowed items-center justify-center gap-2 rounded-2xl px-3 py-3 text-[13.5px] font-semibold text-white/60 shadow-[0_14px_28px_-12px_rgba(95,82,201,0.75),inset_0_1px_0_rgba(255,255,255,0.45)]"
        style={{ background: 'linear-gradient(135deg, #a99df0 0%, #7b6fe0 60%, #8ab9ee 140%)', opacity: 0.5 }}
      >
        <Plus className="size-4" strokeWidth={2.5} aria-hidden />
        <span className="hidden lg:inline">New</span>
        <span className="hidden rounded-full bg-white/20 px-1.5 py-0.5 text-[10px] lg:inline">Soon</span>
      </button>

      <nav className="scroll-soft -mx-1 flex-1 space-y-5 overflow-y-auto px-1" aria-label="Sections">
        <div className="space-y-1">
          {navPrimary.map((item) => (
            <NavButton
              key={item.label}
              item={item}
              active={active === item.label}
              onSelect={() => handleNavSelect(item.label)}
            />
          ))}
        </div>

        <div>
          <p className="mb-2 hidden px-3 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-ink-faint lg:block">
            Library
          </p>
          <div className="space-y-1">
            {navLibrary.map((item) => (
              <NavButton
                key={item.label}
                item={item}
                dotColor={tones[item.tone].ink}
                active={active === item.label}
                onSelect={() => setActive(item.label)}
              />
            ))}
          </div>
        </div>

        <div className="space-y-1">
          {navFooter.map((item) => (
            <NavButton
              key={item.label}
              item={item}
              active={active === item.label}
              onSelect={() => setActive(item.label)}
            />
          ))}
        </div>
      </nav>

      <div className="glass-thin hidden rounded-[22px] p-3.5 lg:block">
        <div className="flex items-center gap-2.5">
          <span className="grid size-8 place-items-center rounded-xl bg-[#e2f6ee] text-[#37906f]">
            <ShieldCheck className="size-4" aria-hidden />
          </span>
          <div className="min-w-0">
            <p className="text-[12.5px] font-semibold leading-tight text-ink">Vault is sealed</p>
            <p className="text-[11px] leading-tight text-ink-muted">End-to-end encrypted</p>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-center gap-3 lg:justify-start">
        <span
          className="grid size-9 shrink-0 place-items-center rounded-full text-[13px] font-semibold text-white shadow-[0_6px_14px_-6px_rgba(95,82,201,0.6)] ring-2 ring-white/80"
          style={{ background: 'linear-gradient(140deg, #f2a9d1, #a99df0)' }}
          aria-hidden
        >
          A
        </span>
        <div className="hidden min-w-0 flex-1 lg:block">
          <p className="truncate text-[13px] font-semibold leading-tight text-ink">Amara Lindqvist</p>
          <p className="truncate text-[11px] leading-tight text-ink-muted">Studio plan</p>
        </div>
        <button
          type="button"
          disabled
          title="Settings are not yet available"
          aria-label="Settings (coming soon)"
          className="hidden size-8 cursor-not-allowed place-items-center rounded-xl text-ink-faint lg:grid"
        >
          <Settings className="size-4" />
        </button>
      </div>
    </aside>
  )
}
