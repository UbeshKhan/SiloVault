import { FolderInput, Lock, RefreshCw, Share2, Upload } from 'lucide-react'
import { SectionHeader } from './primitives'
import { useDashboard } from '@/lib/dashboard-context'
import { tones } from '@/lib/format'

const icons = { upload: Upload, share: Share2, sync: RefreshCw, lock: Lock, move: FolderInput }

export function ActivityFeed() {
  const { activities, loadState, error, disconnected } = useDashboard()

  return (
    <section aria-labelledby="activity-heading">
      <SectionHeader title="Recent activity" hint="Across all your devices" action="History" />
      <h2 id="activity-heading" className="sr-only">
        Recent activity
      </h2>
      <div className="glass rise rounded-[24px] p-5" style={{ '--d': '420ms' } as React.CSSProperties}>
        <ol className="relative space-y-5">
          <span className="absolute bottom-3 left-[17px] top-3 w-px bg-gradient-to-b from-violet/25 via-violet/10 to-transparent" aria-hidden />
          {activities.map((item) => {
            const t = tones[item.tone]
            const Icon = icons[item.icon]
            return (
              <li key={item.id} className="relative flex items-start gap-3.5">
                <span
                  className="relative z-10 grid size-9 shrink-0 place-items-center rounded-full ring-4 ring-white/60"
                  style={{ background: t.soft, color: t.ink }}
                >
                  <Icon className="size-4" aria-hidden />
                </span>
                <div className="min-w-0 pt-0.5">
                  <p className="text-[12.5px] leading-snug text-ink-muted">
                    <span className="font-semibold text-ink">{item.who}</span> {item.action}{' '}
                    <span className="font-semibold text-ink">{item.target}</span>
                  </p>
                  <p className="mt-0.5 text-[11px] text-ink-faint">{item.when}</p>
                </div>
              </li>
            )
          })}
        </ol>
      </div>
    </section>
  )
}