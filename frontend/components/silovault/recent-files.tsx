import { MoreHorizontal, Play } from 'lucide-react'
import { useRouter } from 'next/navigation'
import { SectionHeader } from './primitives'
import { useDashboard } from '@/lib/dashboard-context'
import { type RecentFile } from '@/lib/data-transforms'
import { tones } from '@/lib/format'

function Thumb({ file }: { file: RecentFile }) {
  const t = tones[file.tone]
  return (
    <div
      className="relative h-[104px] overflow-hidden rounded-[18px]"
      style={{ background: `linear-gradient(150deg, ${t.from}, ${t.to})` }}
      aria-hidden
    >
      {file.kind === 'doc' && (
        <div className="absolute inset-x-6 top-4 -rotate-3 space-y-2 rounded-xl bg-white/85 p-3 shadow-[0_10px_22px_-12px_rgba(95,82,201,0.5)] transition-transform duration-500 group-hover:rotate-0">
          <span className="block h-1.5 w-2/3 rounded-full" style={{ background: t.back }} />
          <span className="block h-1 w-full rounded-full bg-[#e4e1f6]" />
          <span className="block h-1 w-5/6 rounded-full bg-[#e4e1f6]" />
          <span className="block h-1 w-1/2 rounded-full bg-[#e4e1f6]" />
        </div>
      )}
      {file.kind === 'image' && (
        <>
          <span className="absolute right-5 top-4 size-7 rounded-full bg-white/80" />
          <span className="absolute -bottom-7 -left-4 size-24 rounded-full bg-white/45" />
          <span className="absolute -bottom-9 left-12 size-28 rounded-full bg-white/60" />
          <span className="absolute -bottom-8 right-0 size-20 rounded-full bg-white/40" />
        </>
      )}
      {file.kind === 'video' && (
        <span className="absolute inset-0 grid place-items-center">
          <span className="grid size-11 place-items-center rounded-full bg-white/80 shadow-[0_10px_22px_-10px_rgba(63,127,196,0.7)] backdrop-blur transition-transform duration-500 group-hover:scale-110">
            <Play className="ml-0.5 size-[18px] fill-current" style={{ color: t.ink }} />
          </span>
        </span>
      )}
      {file.kind === 'audio' && (
        <span className="absolute inset-x-5 bottom-0 top-0 flex items-center justify-between gap-[3px]">
          {[28, 52, 38, 70, 46, 80, 34, 60, 42, 66, 30, 48, 24].map((h, i) => (
            <span key={i} className="w-[4px] rounded-full bg-white/80" style={{ height: `${h}%` }} />
          ))}
        </span>
      )}
      <span
        className="absolute left-3 top-3 rounded-full bg-white/75 px-2 py-0.5 text-[9.5px] font-bold uppercase tracking-wider backdrop-blur"
        style={{ color: t.ink }}
      >
        {file.name.split('.').pop()}
      </span>
    </div>
  )
}

export function RecentFiles() {
  const { recentFiles } = useDashboard()
  const router = useRouter()

  return (
    <section aria-labelledby="recent-heading">
      <SectionHeader title="Recent files" hint="Pick up where you left off" />
      <h2 id="recent-heading" className="sr-only">
        Recent files
      </h2>
      <ul className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {recentFiles.map((file, index) => (
          <li
            key={file.id}
            className="rise"
            data-d={`${160 + index * 70}ms`}
          >
            <article
              onClick={() => router.push('/explorer')}
              className="glass group relative cursor-pointer rounded-[24px] p-2.5 transition-all duration-500 hover:-translate-y-1 hover:shadow-[inset_0_1px_0_#fff,0_28px_50px_-22px_rgba(95,82,201,0.5)]"
            >
              <Thumb file={file} />
              <div className="flex items-start gap-2 px-2 pb-1.5 pt-3">
                <div className="min-w-0 flex-1">
                  <h3 className="line-clamp-2 text-[13px] font-semibold leading-snug text-ink" title={file.name}>
                    {file.name}
                  </h3>
                  <p className="mt-1 text-[11.5px] leading-snug text-ink-muted">{file.size}</p>
                  <p className="text-[11.5px] leading-snug text-ink-faint">{file.when}</p>
                </div>
                <button
                  type="button"
                  disabled
                  title="File actions coming soon"
                  aria-label={`More actions for ${file.name} (coming soon)`}
                  className="grid size-7 shrink-0 cursor-not-allowed place-items-center rounded-lg text-ink-faint opacity-0 transition-all group-hover:opacity-100"
                >
                  <MoreHorizontal className="size-4" />
                </button>
              </div>
            </article>
          </li>
        ))}
      </ul>
    </section>
  )
}