import {
  Archive,
  Clock,
  FileText,
  Film,
  FolderOpen,
  Image as ImageIcon,
  LayoutGrid,
  Lock,
  Music,
  Share2,
  Star,
  Trash2,
  type LucideIcon,
} from 'lucide-react'

export type ToneName = 'lavender' | 'sky' | 'pink' | 'mint' | 'peach' | 'butter'

export type Tone = {
  back: string
  from: string
  to: string
  ink: string
  soft: string
}

export const tones: Record<ToneName, Tone> = {
  lavender: { back: '#B9B0F2', from: '#EAE6FD', to: '#C6BDF6', ink: '#5F52C9', soft: '#EFEBFE' },
  sky: { back: '#A5CBF2', from: '#E2F0FD', to: '#B6D8F7', ink: '#3F7FC4', soft: '#E6F2FD' },
  pink: { back: '#F0B6D8', from: '#FCE6F2', to: '#F3C2DF', ink: '#B9528F', soft: '#FDEBF5' },
  mint: { back: '#A9DCC8', from: '#E2F6EE', to: '#B9E7D4', ink: '#37906F', soft: '#E7F7F0' },
  peach: { back: '#F7C6A8', from: '#FEEADD', to: '#F9CFB5', ink: '#C26F3F', soft: '#FEEFE5' },
  butter: { back: '#EBD98F', from: '#FBF3CF', to: '#F3E4A0', ink: '#957A14', soft: '#FCF6DB' },
}

export type NavItem = { label: string; icon: LucideIcon; badge?: string }

export const navPrimary: NavItem[] = [
  { label: 'Overview', icon: LayoutGrid },
  { label: 'Explorer', icon: FolderOpen },
  { label: 'Recent', icon: Clock },
  { label: 'Favorites', icon: Star },
  { label: 'Shared', icon: Share2, badge: '3' },
  { label: 'Private Vault', icon: Lock },
]

export const navLibrary: (NavItem & { tone: ToneName })[] = [
  { label: 'Documents', icon: FileText, tone: 'lavender' },
  { label: 'Photos', icon: ImageIcon, tone: 'pink' },
  { label: 'Media', icon: Film, tone: 'sky' },
  { label: 'Audio', icon: Music, tone: 'mint' },
  { label: 'Archives', icon: Archive, tone: 'peach' },
]

export const navFooter: NavItem[] = [{ label: 'Trash', icon: Trash2 }]

export const storageSummary = { usedGb: 1420, totalGb: 2048 }

export const storageCategories: { label: string; gb: number; tone: ToneName; color: string }[] = [
  { label: 'Media', gb: 540, tone: 'sky', color: '#8FC1F0' },
  { label: 'Documents', gb: 312, tone: 'lavender', color: '#A99DF0' },
  { label: 'Photos', gb: 286, tone: 'pink', color: '#F2A9D1' },
  { label: 'Archives', gb: 164, tone: 'mint', color: '#8FD3B8' },
  { label: 'Other', gb: 118, tone: 'peach', color: '#F5BC98' },
]

export type RecentFile = {
  name: string
  kind: 'doc' | 'image' | 'video' | 'audio'
  size: string
  when: string
  tone: ToneName
  location: string
}

export const recentFiles: RecentFile[] = [
  { name: 'Brand Guidelines Q4.pdf', kind: 'doc', size: '4.2 MB', when: '12 min ago', tone: 'lavender', location: 'Documents' },
  { name: 'Santorini Sunset.jpg', kind: 'image', size: '12.8 MB', when: '1 hr ago', tone: 'pink', location: 'Photography' },
  { name: 'Product Teaser v3.mp4', kind: 'video', size: '248 MB', when: 'Today, 9:41', tone: 'sky', location: 'Studio' },
  { name: 'Lo-fi Session 07.wav', kind: 'audio', size: '38 MB', when: 'Yesterday', tone: 'mint', location: 'Audio' },
]

export type FolderItem = {
  name: string
  items: number
  size: string
  tone: ToneName
  shared?: number
  starred?: boolean
}

export const folders: FolderItem[] = [
  { name: 'Projects', items: 148, size: '36.2 GB', tone: 'lavender', shared: 4, starred: true },
  { name: 'Photography', items: 2410, size: '142 GB', tone: 'pink' },
  { name: 'Studio', items: 86, size: '212 GB', tone: 'sky', shared: 2 },
  { name: 'Contracts', items: 54, size: '1.1 GB', tone: 'butter', starred: true },
  { name: 'Music', items: 913, size: '58 GB', tone: 'mint' },
  { name: 'Design Assets', items: 327, size: '9.4 GB', tone: 'peach', shared: 6 },
  { name: 'Travel 2026', items: 612, size: '47 GB', tone: 'sky' },
  { name: 'Archive', items: 1204, size: '164 GB', tone: 'lavender' },
]

export type Provider = {
  name: string
  detail: string
  usedGb: number
  totalGb: number
  status: 'Synced' | 'Syncing' | 'Paused'
  tone: ToneName
  kind: 'drive' | 'cloud' | 'server'
}

export const providers: Provider[] = [
  { name: 'This PC', detail: 'Local drive · D:', usedGb: 412, totalGb: 931, status: 'Synced', tone: 'lavender', kind: 'drive' },
  { name: 'Silo Cloud', detail: 'Encrypted storage', usedGb: 640, totalGb: 1024, status: 'Synced', tone: 'sky', kind: 'cloud' },
  { name: 'OneDrive', detail: 'amara@studio.co', usedGb: 188, totalGb: 250, status: 'Syncing', tone: 'pink', kind: 'cloud' },
  { name: 'Home NAS', detail: '192.168.1.24', usedGb: 1240, totalGb: 4000, status: 'Paused', tone: 'mint', kind: 'server' },
]

export type Activity = {
  who: string
  action: string
  target: string
  when: string
  tone: ToneName
  icon: 'upload' | 'share' | 'sync' | 'lock' | 'move'
}

export const activity: Activity[] = [
  { who: 'You', action: 'uploaded 12 files to', target: 'Photography', when: '2 min ago', tone: 'pink', icon: 'upload' },
  { who: 'Mina', action: 'shared', target: 'Design Assets', when: '38 min ago', tone: 'lavender', icon: 'share' },
  { who: 'OneDrive', action: 'is syncing', target: '86 changes', when: '1 hr ago', tone: 'sky', icon: 'sync' },
  { who: 'Vault', action: 'auto-locked after', target: '15 min idle', when: '3 hr ago', tone: 'mint', icon: 'lock' },
  { who: 'Dev', action: 'moved Contracts to', target: 'Archive', when: 'Yesterday', tone: 'peach', icon: 'move' },
]
