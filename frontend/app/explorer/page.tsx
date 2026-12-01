import { FileExplorer } from '@/components/explorer/file-explorer'
import { ExplorerProvider } from '@/components/explorer/explorer-context'
import { WindowFrame } from '@/components/silovault/window-frame'
import { Sidebar } from '@/components/silovault/sidebar'
import { Topbar } from '@/components/silovault/topbar'

export default function ExplorerPage() {
  return (
    <WindowFrame>
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <div className="scroll-soft min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-5 lg:px-8">
          <ExplorerProvider>
            <FileExplorer />
          </ExplorerProvider>
        </div>
      </main>
    </WindowFrame>
  )
}