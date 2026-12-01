import { useId } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { tones, type ToneName } from './data'
import { useRouter } from 'next/navigation'

export function SectionHeader({
  title,
  hint,
  action = 'View all',
  actionRoute,
  className,
}: {
  title: string
  hint?: string
  action?: string
  actionRoute?: string
  className?: string
}) {
  const router = useRouter()

  return (
    <div className={cn('mb-4 flex items-end justify-between gap-3 px-1', className)}>
      <div>
        <h2 className="text-[15px] font-semibold tracking-tight text-ink">{title}</h2>
        {hint && <p className="mt-0.5 text-[12px] text-ink-muted">{hint}</p>}
      </div>
      {actionRoute ? (
        <button
          type="button"
          onClick={() => router.push(actionRoute)}
          className="group flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] font-semibold text-violet-deep transition-colors hover:bg-white/60"
        >
          {action}
          <ArrowUpRight className="size-3.5 transition-transform duration-300 group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden />
        </button>
      ) : (
        <span
          className="flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] font-semibold text-ink-faint"
          title="Coming soon"
          aria-disabled="true"
        >
          {action}
          <ArrowUpRight className="size-3.5" aria-hidden />
        </span>
      )}
    </div>
  )
}

export function FolderGlyph({ tone, className }: { tone: ToneName; className?: string }) {
  const id = useId()
  const t = tones[tone]
  return (
    <svg viewBox="0 0 96 80" className={className} aria-hidden fill="none">
      <defs>
        <linearGradient id={`${id}-front`} x1="0" y1="0" x2="0.4" y2="1">
          <stop offset="0" stopColor={t.from} />
          <stop offset="1" stopColor={t.to} />
        </linearGradient>
        <linearGradient id={`${id}-back`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={t.back} />
          <stop offset="1" stopColor={t.to} />
        </linearGradient>
      </defs>
      <path
        d="M8 18c0-5 4-9 9-9h17c3 0 5 1 7 3l4 4c1 1 3 2 5 2h29c5 0 9 4 9 9v34c0 5-4 9-9 9H17c-5 0-9-4-9-9V18Z"
        fill={`url(#${id}-back)`}
      />
      <rect x="14" y="26" width="68" height="8" rx="4" fill="#fff" opacity="0.7" />
      <path
        d="M4 36c0-5 4-9 9-9h70c5 0 9 4 9 9v28c0 5-4 9-9 9H13c-5 0-9-4-9-9V36Z"
        fill={`url(#${id}-front)`}
      />
      <path
        d="M13 27.5h70c4.7 0 8.5 3.8 8.5 8.5v1H4.5v-1c0-4.7 3.8-8.5 8.5-8.5Z"
        fill="#fff"
        opacity="0.55"
      />
    </svg>
  )
}
