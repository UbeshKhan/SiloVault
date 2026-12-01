import { Star, Users } from 'lucide-react'
import { useRouter } from 'next/navigation'
import { folders, tones } from './data'
import { FolderGlyph, SectionHeader } from './primitives'

export function FolderGrid() {
  const router = useRouter()

  return (
    <section aria-labelledby="folders-heading">
      <SectionHeader title="Folders" hint="8 of 42 folders" action="Browse all" actionRoute="/explorer" />
      <h2 id="folders-heading" className="sr-only">
        Folders
      </h2>
      <ul className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-4">
        {folders.map((folder, index) => {
          const t = tones[folder.tone]
          return (
            <li key={folder.name} className="rise" style={{ '--d': `${300 + index * 55}ms` } as React.CSSProperties}>
              <button
                type="button"
                onClick={() => router.push('/explorer')}
                className="glass group relative flex w-full flex-col items-start rounded-[24px] p-4 text-left transition-all duration-500 hover:-translate-y-1 hover:shadow-[inset_0_1px_0_#fff,0_28px_50px_-22px_rgba(95,82,201,0.5)]"
              >
                <div className="flex w-full items-start justify-between">
                  <FolderGlyph
                    tone={folder.tone}
                    className="h-[62px] w-[74px] drop-shadow-[0_12px_14px_rgba(110,100,200,0.22)] transition-transform duration-500 group-hover:-rotate-3 group-hover:scale-105"
                  />
                  {folder.starred && (
                    <Star className="size-4 fill-[#f3e4a0] text-[#d9bd4b]" aria-label="Favorite" />
                  )}
                </div>
                <h3 className="mt-3 text-[13.5px] font-semibold text-ink">{folder.name}</h3>
                <p className="mt-0.5 text-[11.5px] text-ink-muted">
                  {folder.items.toLocaleString('en-US')} items · {folder.size}
                </p>
                {folder.shared ? (
                  <span
                    className="mt-3 inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10.5px] font-semibold"
                    style={{ background: t.soft, color: t.ink }}
                  >
                    <Users className="size-3" aria-hidden />
                    Shared with {folder.shared}
                  </span>
                ) : (
                  <span className="mt-3 h-[22px]" aria-hidden />
                )}
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
