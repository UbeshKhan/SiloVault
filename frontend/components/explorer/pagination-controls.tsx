import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useExplorer } from './explorer-context'

export function PaginationControls() {
  const { state, dispatch } = useExplorer()
  const { currentPage, itemsPerPage, totalFiles } = state

  const totalPages = Math.ceil(totalFiles / itemsPerPage)
  const hasPrevious = currentPage > 1
  const hasNext = currentPage < totalPages

  return (
    <div className="flex items-center justify-between gap-3">
      <div className="flex items-center gap-2">
        <button
          onClick={() => {
            if (hasPrevious) {
              dispatch({ type: 'set_page', page: currentPage - 1 })
            }
          }}
          disabled={!hasPrevious}
          className="rounded-lg bg-white/85 px-3 py-1.5 text-[12.5px] text-ink-muted hover:bg-white hover:text-ink disabled:opacity-50"
        >
          <ChevronLeft className="size-4" />
        </button>
        <span className="text-[12.5px] text-ink-muted">
          Page {currentPage} of {totalPages}
        </span>
        <button
          onClick={() => {
            if (hasNext) {
              dispatch({ type: 'set_page', page: currentPage + 1 })
            }
          }}
          disabled={!hasNext}
          className="rounded-lg bg-white/85 px-3 py-1.5 text-[12.5px] text-ink-muted hover:bg-white hover:text-ink disabled:opacity-50"
        >
          <ChevronRight className="size-4" />
        </button>
      </div>

      <select
        value={itemsPerPage}
        onChange={(e) => {
          const newItemsPerPage = Number(e.target.value)
          dispatch({ type: 'set_page', page: 1 }) // Reset to first page
          dispatch({ type: 'set_items_per_page', itemsPerPage: newItemsPerPage })
        }}
        className="rounded-lg border border-white/60 bg-white/85 px-3 py-1.5 text-[12.5px] text-ink shadow-[inset_0_1px_0_#fff] focus:border-violet focus:ring-violet"
      >
        <option value={20}>20 per page</option>
        <option value={50}>50 per page</option>
        <option value={100}>100 per page</option>
      </select>
    </div>
  )
}
