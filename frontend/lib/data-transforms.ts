/** 
 * SiloVault data transforms — convert backend API responses
 * into UI component shapes.
 * 
 * Maps real backend records to the structures expected by
 * RecentFiles, ProviderCards, ActivityFeed and FolderGrid.
 * 
 * All functions handle null, missing and unknown values safely.
 */

import { mimeToKind, formatBytes, timeAgo, tones, kindToIcon } from "./format";

import type {
  FileMetadata,
  ActivityRecord,
  StorageAccount,
  AiTask,
} from "./api";

import type { Kind, ToneName } from "./format";

// ── filesToRecent ────────────────────────────────────────────────────────────
 
export interface RecentFile {
  id: string;
  name: string;
  kind: Kind;
  size: string;
  when: string;
  tone: ToneName;
  location: string;
}

/** 
 * Convert FileMetadata[] → RecentFile[] 
 * 
 * Sorts by created_at DESC (newest first) and maps 4 most recent
 * to the RecentFile interface expected by RecentFiles component.
 */
export function filesToRecent(files: FileMetadata[]): RecentFile[] {
  // Sort by created_at DESC, then by id as stable secondary sort
  const sorted = [...files].sort(
    (a, b) => 
      new Date(b.created_at).getTime() - new Date(a.created_at).getTime() || 
      b.id.localeCompare(a.id),
  );

  // Take up to 4 most recent
  const recent = sorted.slice(0, 4);

  return recent.map((f) => {
    const kind = mimeToKind(f.mime_type);
    let tone: ToneName = "lavender"; // default tone

    // Pick a tone based on mime type category for visual variety
    if (f.mime_type?.startsWith("image/")) {
      tone = "pink";
    } else if (f.mime_type?.startsWith("video/")) {
      tone = "sky";
    } else if (f.mime_type?.startsWith("audio/")) {
      tone = "mint";
    }

    return {
      id: f.id,
      name: f.name,
      kind,
      size: formatBytes(f.size_bytes),
      when: timeAgo(f.created_at),
      tone,
      location: f.logical_path || f.provider || "",
    };
  });
}

// ── activitiesToFeed ─────────────────────────────────────────────────────────

export interface ActivityItem {
  id: string;
  who: string;
  action: string;
  target: string;
  when: string;
  tone: ToneName;
  icon: "upload" | "share" | "sync" | "lock" | "move";
}

/** 
 * Convert ActivityRecord[] → ActivityItem[] 
 * 
 * Maps backend action types to UI-friendly labels.
 * Unknown action types fall back to a generic description.
 */
export function activitiesToFeed(records: ActivityRecord[]): ActivityItem[] {
  const icons: Record<string, "upload" | "share" | "sync" | "lock" | "move"> = {
    UPLOAD: "upload",
    DOWNLOAD: "upload",
    SHARE: "share",
    SYNC: "sync",
    LOCK: "lock",
    MOVE: "move",
  };

  return records.map((r) => {
    const actionMap: Record<string, string> = {
      UPLOAD: "uploaded",
      DOWNLOAD: "downloaded",
      SHARE: "shared",
      SYNC: "is syncing",
      LOCK: "auto-locked after",
      MOVE: "moved",
    };

    const action = actionMap[r.action_type] || r.action_type;
    const icon = icons[r.action_type] || "upload";
    let tone: ToneName = "lavender";

    // Pick a tone based on action type for visual variety
    if (r.action_type === "UPLOAD") {
      tone = "pink";
    } else if (r.action_type === "DOWNLOAD") {
      tone = "sky";
    } else if (r.action_type === "SHARE") {
      tone = "lavender";
    }

    return {
      id: r.id,
      who: r.provider || "You",
      action,
      target: r.file_name || r.id || "",
      when: timeAgo(r.timestamp),
      tone,
      icon,
    };
  });
}

// ── accountsToProviders ────────────────────────────────────────────────────────
 
export interface Provider {
  name: string;
  detail: string;
  usedGb: number;
  totalGb: number;
  status: "Synced" | "Syncing" | "Paused";
  tone: ToneName;
  kind: "drive" | "cloud" | "server";
}

export interface ProviderCard {
  name: string;
  detail: string;
  usedGb: string;
  totalGb: string;
  pct: string;
  tone: ToneName;
  kind: "drive" | "cloud" | "server";
  status: string;
}

/** 
 * Convert StorageAccount[] → Provider[] 
 * 
 * Maps backend storage account metadata to the Provider shape
 * expected by ProviderCards component.
 */
export function accountsToProviders(
  accounts: StorageAccount[],
): Provider[] {
  return accounts.map((a) => {
    const used = a.storage_root ? /* compute used from root */ 0 : 0;
    const total = /* compute total from root */ 0;
    const pct = total > 0 ? Math.round((used / total) * 100) : 0;

    const kindMap: Record<string, "drive" | "cloud" | "server"> = {
      LOCAL: "drive",
      GoogleDrive: "cloud",
      Onedrive: "cloud",
      WebDAV: "server",
    };

    return {
      name: a.provider || "Unknown",
      detail: a.storage_root || "No details",
      usedGb: used,
      totalGb: total,
      pct: pct.toString(),
      tone: "lavender",  // ToneName is a string, not Tone object
      kind: kindMap[a.provider] ?? "server",
      status: (a.status ?? "Synced") as "Synced" | "Syncing" | "Paused",
    };
  });
}

// ── aiTasksToList ────────────────────────────────────────────────────────────

export interface AiTaskStatus {
  id: string;
  status: string;
  file_name: string;
  progress?: number;
  created_at: string;
  updated_at: string;
}

export function aiTasksToList(tasks: AiTask[]): AiTaskStatus[] {
  return tasks.map((t) => ({
    id: t.id,
    status: t.status || "pending",
    file_name: t.file_id ? `File ${t.file_id}` : "Unknown",
    progress: undefined,
    created_at: t.created_at,
    updated_at: t.updated_at,
  }));
}

// ── Empty / error helpers ────────────────────────────────────────────────────

export function hasItems<T>(items: T[]): boolean {
  return items && items.length > 0;
}

export function firstItem<T>(items: T[]): T | undefined {
  return items?.[0];
}