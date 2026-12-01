"use client"

import { createContext, useContext, useState, useEffect, useReducer } from 'react'
import { getFiles, deleteFile, ApiError } from '@/lib/api'
import type { FileMetadata } from '@/lib/api'
import { triggerGlobalRefresh, subscribeToGlobalRefresh } from '@/lib/dashboard-context'

type ExplorerState = {
  viewMode: 'grid' | 'list'
  sortKey: 'date' | 'name' | 'size'
  sortDirection: 'asc' | 'desc'
  currentPage: number
  itemsPerPage: number
  selectedFiles: string[]
  files: FileMetadata[]
  totalFiles: number
  loading: boolean
  error: string | null
  deleting: boolean
  searchQuery: string
}

type ExplorerAction =
  | { type: 'toggle_view'; mode: 'grid' | 'list' }
  | { type: 'set_sort'; key: ExplorerState['sortKey']; direction: ExplorerState['sortDirection'] }
  | { type: 'set_page'; page: number }
  | { type: 'set_selection'; fileIds: string[] }
  | { type: 'fetch_start' }
  | { type: 'fetch_success'; files: FileMetadata[]; total: number }
  | { type: 'fetch_error'; error: string }
  | { type: 'reset_error' }
  | { type: 'delete_start' }
  | { type: 'delete_success'; fileIds: string[] }
  | { type: 'delete_error'; error: string }
  | { type: 'set_items_per_page'; itemsPerPage: number }
  | { type: 'set_search'; query: string }

const initialState: ExplorerState = {
  viewMode: 'grid',
  sortKey: 'date',
  sortDirection: 'desc',
  currentPage: 1,
  itemsPerPage: 20,
  selectedFiles: [],
  files: [],
  totalFiles: 0,
  loading: false,
  error: null,
  deleting: false,
  searchQuery: '',
}

const ExplorerContext = createContext<{
  state: ExplorerState
  dispatch: React.Dispatch<ExplorerAction>
  deleteSelected: () => Promise<void>
  refresh: () => void
} | null>(null)

export function useExplorer() {
  const context = useContext(ExplorerContext)
  if (!context) throw new Error('useExplorer must be used within an ExplorerProvider')
  return context
}

export function ExplorerProvider({ children }: { children: React.ReactNode }) {
  const [state, dispatch] = useReducer(explorerReducer, initialState)
  const [refetchVersion, setRefetchVersion] = useState(0)

  // Fetch files when sort/page/filter/refetch changes
  useEffect(() => {
    const fetchFiles = async () => {
      dispatch({ type: 'fetch_start' })
      try {
        const offset = (state.currentPage - 1) * state.itemsPerPage
        const resp = await getFiles({
          limit: state.itemsPerPage,
          offset,
        })
        // Client-side sorting
        let sortedFiles = [...resp.items]
        if (state.sortKey === 'date') {
          sortedFiles.sort((a, b) => {
            const aDate = new Date(a.created_at)
            const bDate = new Date(b.created_at)
            return state.sortDirection === 'asc'
              ? aDate.getTime() - bDate.getTime()
              : bDate.getTime() - aDate.getTime()
          })
        } else if (state.sortKey === 'name') {
          sortedFiles.sort((a, b) => {
            return state.sortDirection === 'asc'
              ? a.name.localeCompare(b.name)
              : b.name.localeCompare(a.name)
          })
        } else if (state.sortKey === 'size') {
          sortedFiles.sort((a, b) => {
            return state.sortDirection === 'asc'
              ? a.size_bytes - b.size_bytes
              : b.size_bytes - a.size_bytes
          })
        }
        dispatch({ type: 'fetch_success', files: sortedFiles, total: resp.total })
      } catch (e) {
        if (e instanceof ApiError) {
          dispatch({ type: 'fetch_error', error: e.message })
        } else {
          dispatch({ type: 'fetch_error', error: 'Network error' })
        }
      }
    }

    fetchFiles()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.sortKey, state.sortDirection, state.currentPage, state.itemsPerPage, refetchVersion])

  // Delete selected files — called explicitly, never triggered by selection change
  const deleteSelected = async () => {
    if (state.selectedFiles.length === 0) return
    dispatch({ type: 'delete_start' })
    try {
      await Promise.all(state.selectedFiles.map((id) => deleteFile(id)))
      dispatch({ type: 'delete_success', fileIds: state.selectedFiles })
      setRefetchVersion((v) => v + 1)
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : 'Deletion failed'
      dispatch({ type: 'delete_error', error: msg })
    }
  }

  const refresh = () => {
    setRefetchVersion((v) => v + 1)
  }

  // Subscribe to global refresh signal (e.g., after uploads from Topbar)
  useEffect(() => {
    const unsubscribe = subscribeToGlobalRefresh(() => {
      setRefetchVersion((v) => v + 1)
    })
    return unsubscribe
  }, [])

  // Refresh automatically when the window regains focus or the tab becomes
  // visible again, so the file list stays current without a manual refresh.
  useEffect(() => {
    const refreshIfVisible = () => {
      if (typeof document !== 'undefined' && !document.hidden) {
        setRefetchVersion((v) => v + 1)
      }
    }
    const onFocus = () => refreshIfVisible()
    const onVisibilityChange = () => refreshIfVisible()
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [])

  return (
    <ExplorerContext.Provider value={{ state, dispatch, deleteSelected, refresh }}>
      {children}
    </ExplorerContext.Provider>
  )
}

function explorerReducer(state: ExplorerState, action: ExplorerAction): ExplorerState {
  switch (action.type) {
    case 'toggle_view':
      return { ...state, viewMode: action.mode }
    case 'set_sort':
      return { ...state, sortKey: action.key, sortDirection: action.direction }
    case 'set_page':
      return { ...state, currentPage: action.page }
    case 'set_selection':
      return { ...state, selectedFiles: action.fileIds }
    case 'fetch_start':
      return { ...state, loading: true, error: null }
    case 'fetch_success':
      return { ...state, files: action.files, totalFiles: action.total, loading: false, error: null }
    case 'fetch_error':
      return { ...state, loading: false, error: action.error }
    case 'reset_error':
      return { ...state, error: null }
    case 'delete_start':
      return { ...state, deleting: true }
    case 'delete_success':
      return {
        ...state,
        deleting: false,
        files: state.files.filter((file) => !action.fileIds.includes(file.id)),
        totalFiles: Math.max(0, state.totalFiles - action.fileIds.length),
        selectedFiles: [],
      }
    case 'delete_error':
      return { ...state, deleting: false, error: action.error }
    case 'set_items_per_page':
      return { ...state, itemsPerPage: action.itemsPerPage, currentPage: 1 }
    case 'set_search':
      return { ...state, searchQuery: action.query, currentPage: 1 }
    default:
      return state
  }
}
