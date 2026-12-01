import { ArrowDown, ArrowUp } from 'lucide-react'
import { useExplorer } from './explorer-context'

export function SortControls() {
  const { state, dispatch } = useExplorer()
  const { sortKey, sortDirection } = state

  return (
    <div className="flex items-center gap-2">
      <select
        value={sortKey}
        onChange={(e) => {
          dispatch({ type: 'set_sort', key: e.target.value as 'date' | 'name' | 'size', direction: sortDirection })
        }}
        className="rounded-lg border border-white/60 bg-white/85 px-3 py-1.5 text-[12.5px] text-ink shadow-[inset_0_1px_0_#fff] focus:border-violet focus:ring-violet"
      >
        <option value="date">Date</option>
        <option value="name">Name</option>
        <option value="size">Size</option>
      </select>
      <button
        onClick={() => {
          const newDirection = sortDirection === 'asc' ? 'desc' : 'asc'
          dispatch({ type: 'set_sort', key: sortKey, direction: newDirection })
        }}
        className="rounded-lg bg-white/85 px-2 py-1.5 text-ink-muted hover:bg-white hover:text-ink"
      >
        {sortDirection === 'asc' ? <ArrowUp className="size-4" /> : <ArrowDown className="size-4" />}
      </button>
    </div>
  )
}
