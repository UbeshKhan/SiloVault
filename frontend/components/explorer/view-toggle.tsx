import { Grid, List } from 'lucide-react'
import { useExplorer } from './explorer-context'

export function ViewToggle() {
  const { state, dispatch } = useExplorer()
  const { viewMode } = state

  return (
    <div className="flex items-center gap-1 rounded-lg bg-white/75 p-1.5 shadow-[inset_0_1px_0_#fff,0_1px_3px_rgba(0,0,0,0.08)]">
      <button
        onClick={() => dispatch({ type: 'toggle_view', mode: 'grid' })}
        className={viewMode === 'grid'
          ? 'flex items-center justify-center rounded-md bg-white px-2 py-1.5 text-violet-deep'
          : 'flex items-center justify-center rounded-md px-2 py-1.5 text-ink-muted hover:bg-white/60 hover:text-ink'}
        aria-label="Grid view"
      >
        <Grid className="size-4" />
      </button>
      <button
        onClick={() => dispatch({ type: 'toggle_view', mode: 'list' })}
        className={viewMode === 'list'
          ? 'flex items-center justify-center rounded-md bg-white px-2 py-1.5 text-violet-deep'
          : 'flex items-center justify-center rounded-md px-2 py-1.5 text-ink-muted hover:bg-white/60 hover:text-ink'}
        aria-label="List view"
      >
        <List className="size-4" />
      </button>
    </div>
  )
}
