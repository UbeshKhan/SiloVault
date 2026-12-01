import { Sparkles } from 'lucide-react'
import { useDashboard } from '@/lib/dashboard-context'

// Map provider kind to category key
const kindToCategory: Record<string, string> = {
  drive: 'lavender',
  cloud: 'sky',
  server: 'mint',
}

export function StorageOverview() {
  const { storageAccounts, loadState } = useDashboard()

  const usedGb = storageAccounts.reduce((sum, acc) => sum + acc.usedGb, 0)
  const totalGb = storageAccounts.reduce((sum, acc) => sum + acc.totalGb, 0)
  const usedPct = totalGb > 0 ? Math.round((usedGb / totalGb) * 100) : 0
  const freeGb = totalGb - usedGb

  // Calculate per-category breakdown from provider kinds
  const kindCategories: Record<string, { gb: number; label: string; color: string; tone: string }> = {
    sky: { gb: 0, label: 'Cloud', color: '#8FC1F0', tone: 'sky' },
    mint: { gb: 0, label: 'Server', color: '#8FD3B8', tone: 'mint' },
    peach: { gb: 0, label: 'Other', color: '#F5BC98', tone: 'peach' },
    lavender: { gb: 0, label: 'Local', color: '#A99DF0', tone: 'lavender' },
    pink: { gb: 0, label: 'Photos', color: '#F2A9D1', tone: 'pink' },
  }

  storageAccounts.forEach((acc) => {
    const catKey = kindToCategory[acc.kind]
    if (catKey && kindCategories[catKey]) {
      kindCategories[catKey].gb += acc.usedGb
    }
  })

  const segments = Object.entries(kindCategories)
    .filter(([, data]) => data.gb > 0)
    .map(([kind, data]) => ({
      ...data,
      pct: totalGb > 0 ? Math.round((data.gb / totalGb) * 100) : 0,
    }))

  const GAP = 1.6
  const R = 15.9155 // circumference = 100 for pathLength-free math

  return (
    <section
      aria-labelledby="storage-heading"
      className="glass rise relative overflow-hidden rounded-[28px] p-6 lg:p-7"
      style={{ '--d': '80ms' } as React.CSSProperties}
    >
      <div
        className="pointer-events-none absolute -right-24 -top-24 size-72 rounded-full opacity-70"
        style={{ background: 'radial-gradient(closest-side, rgba(176,213,250,0.75), transparent)' }}
        aria-hidden
      />
      <div
        className="pointer-events-none absolute -bottom-28 -left-16 size-72 rounded-full opacity-70"
        style={{ background: 'radial-gradient(closest-side, rgba(201,189,246,0.7), transparent)' }}
        aria-hidden
      />

      <div className="relative flex flex-col items-center gap-7 sm:flex-row sm:items-center sm:gap-9">
        <div className="relative size-[188px] shrink-0">
          <svg viewBox="0 0 36 36" className="size-full -rotate-90" role="img" aria-label={`${usedPct}% of storage used`}>
            <circle cx="18" cy="18" r={R} fill="none" stroke="rgba(255,255,255,0.75)" strokeWidth="3.4" />
            {segments.map((s, i) => (
              <circle
                key={i}
                cx="18"
                cy="18"
                r={R}
                fill="none"
                stroke={s.color}
                strokeWidth={3.4}
                strokeLinecap="round"
                strokeDasharray={`${Math.max(s.pct - GAP, 0.5)} ${100 - Math.max(s.pct - GAP, 0.5)}`}
                strokeDashoffset={-(s.pct / 2)}
                className="ring-seg"
                style={{ '--d': `${200 + i * 140}ms` } as React.CSSProperties}
              />
            ))}
          </svg>
          <div className="absolute inset-[22px] grid place-items-center rounded-full bg-white/65 text-center shadow-[inset_0_1px_0_#fff,0_10px_30px_-16px_rgba(95,82,201,0.5)] backdrop-blur-md">
            <div>
              <p className="font-serif text-[40px] leading-none tracking-tight text-ink">{usedGb}</p>
              <p className="mt-1 text-[11.5px] font-medium text-ink-muted">GB of {totalGb} GB used</p>
            </div>
          </div>
        </div>

        <div className="w-full min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 id="storage-heading" className="text-[15px] font-semibold tracking-tight text-ink">
                Storage overview
              </h2>
              <p className="mt-0.5 text-[12px] text-ink-muted">
                {freeGb} GB free · {usedPct}% used
              </p>
            </div>
            <button
              type="button"
              disabled
              title="Storage cleanup is not yet available"
              className="glass-thin flex cursor-not-allowed shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-[12px] font-semibold text-ink-faint"
            >
              <Sparkles className="size-3.5" aria-hidden />
              Free up GB
            </button>
          </div>

          <ul className="mt-5 space-y-3">
            {segments.map((category, index) => (
              <li key={category.label} className="flex items-center gap-3">
                <span className="size-2.5 shrink-0 rounded-full" style={{ background: category.color }} aria-hidden />
                <span className="w-[84px] shrink-0 text-[12.5px] font-medium text-ink">{category.label}</span>
                <span className="relative h-2 flex-1 overflow-hidden rounded-full bg-white/70">
                  <span
                    className="bar-grow absolute inset-y-0 left-0 rounded-full"
                    style={{ width: `${category.pct}%`, background: category.color }}
                  />
                </span>
                <span className="w-[56px] shrink-0 text-right text-[12px] tabular-nums text-ink-muted">{category.gb} GB</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}