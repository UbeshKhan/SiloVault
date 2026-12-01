"use client";

import { ActivityFeed } from '@/components/silovault/activity-feed'
import { FolderGrid } from '@/components/silovault/folder-grid'
import { ProviderCards } from '@/components/silovault/provider-cards'
import { RecentFiles } from '@/components/silovault/recent-files'
import { Sidebar } from '@/components/silovault/sidebar'
import { StorageOverview } from '@/components/silovault/storage-overview'
import { Topbar } from '@/components/silovault/topbar'
import { WindowFrame } from '@/components/silovault/window-frame'
import { useDashboard } from '@/lib/dashboard-context'

export default function Page() {
  const { loadState, error, disconnected } = useDashboard();

  return (
    <WindowFrame>
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <div className="scroll-soft min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-5 lg:px-8">
          <div className="rise mb-6 px-1" style={{ '--d': '20ms' } as React.CSSProperties}>
            <h1 className="font-serif text-[38px] leading-[1.05] tracking-tight text-ink sm:text-[46px]">
              Your files, <span className="italic text-violet-deep">in one place.</span>
            </h1>
            <p className="mt-2 text-[13.5px] text-ink-muted">
              A clear view of your storage, connected providers and recent activity.
            </p>
          </div>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
            <div className="min-w-0 space-y-6">
              <StorageOverview />
              <RecentFiles />
              <FolderGrid />
            </div>
            <div className="min-w-0 space-y-6">
              <ProviderCards />
              <ActivityFeed />
            </div>
          </div>
        </div>
      </main>
    </WindowFrame>
  )
}
