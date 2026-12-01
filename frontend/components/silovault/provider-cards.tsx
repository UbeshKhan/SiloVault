import { Cloud, HardDrive, Plus, RefreshCw, Server } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useDashboard } from '@/lib/dashboard-context'
import { Provider } from '@/lib/data-transforms'
import { tones } from '@/lib/format'
import { SectionHeader } from '@/components/silovault/primitives'

const icons = { drive: HardDrive, cloud: Cloud, server: Server }

const statusStyle: Record<Provider['status'], string> = {
  Synced: 'bg-[#e2f6ee] text-[#2f7f61]',
  Syncing: 'bg-[#e6f2fd] text-[#3a76b3]',
  Paused: 'bg-[#f1eff9] text-ink-muted',
}

export function ProviderCards() {
  const { storageAccounts, loadState, error, disconnected } = useDashboard()

  return (
    <section aria-labelledby="providers-heading">
      <SectionHeader title="Storage providers" hint="Everything you've connected" action="Manage" />
      <h2 id="providers-heading" className="sr-only">
        Storage providers
      </h2>
      <ul className="space-y-3">
        {storageAccounts.map((provider, index) => {
          const t = tones[provider.tone]
          const Icon = icons[provider.kind]
          const pct = Math.round((provider.usedGb / provider.totalGb) * 100)
          return (
            <li key={provider.name} className="rise" style={{ '--d': `${200 + index * 70}ms` } as React.CSSProperties}>
              <article className="glass group rounded-[22px] p-4 transition-all duration-500 hover:-translate-y-0.5 hover:shadow-[inset_0_1px_0_#fff,0_24px_44px_-22px_rgba(95,82,201,0.5)]">
                <div className="flex items-center gap-3">
                  <span
                    className="grid size-10 shrink-0 place-items-center rounded-[14px] shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
                    style={{ background: `linear-gradient(150deg, ${t.from}, ${t.to})`, color: t.ink }}
                  >
                    <Icon className="size-[18px]" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <h3 className="truncate text-[13.5px] font-semibold text-ink">{provider.name}</h3>
                    <p className="truncate text-[11.5px] text-ink-muted">{provider.detail}</p>
                  </div>
                  <span
                    className={cn(
                      'inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-1 text-[10.5px] font-semibold',
                      statusStyle[provider.status],
                    )}
                  >
                    {provider.status === 'Syncing' && <RefreshCw className="size-3 animate-spin [animation-duration:2.4s]" aria-hidden />}
                    {provider.status}
                  </span>
                </div>
                <div className="mt-3.5">
                  <div className="h-1.5 overflow-hidden rounded-full bg-white/80">
                    <div
                      className="bar-grow h-full rounded-full"
                      style={{ width: `${pct}%`, background: `linear-gradient(90deg, ${t.back}, ${t.ink})` }}
                    data-d={`${400 + index * 90}ms`}
                    />
                  </div>
                  <div className="mt-1.5 flex justify-between text-[11px] tabular-nums text-ink-muted">
                    <span>
                      {provider.usedGb.toLocaleString('en-US')} GB of {provider.totalGb.toLocaleString('en-US')} GB
                    </span>
                    <span>{pct}%</span>
                  </div>
                </div>
              </article>
            </li>
          )
        })}
        <li>
          <button
            type="button"
            disabled
            title="Provider connection is not yet available"
            className="flex w-full cursor-not-allowed items-center justify-center gap-2 rounded-[22px] border border-dashed border-violet/20 bg-white/15 py-3.5 text-[12.5px] font-semibold text-ink-faint"
          >
            <Plus className="size-4" aria-hidden />
            Connect a provider
            <span className="ml-1 rounded-full bg-white/40 px-1.5 py-0.5 text-[10px]">Soon</span>
          </button>
        </li>
      </ul>
    </section>
  )
}