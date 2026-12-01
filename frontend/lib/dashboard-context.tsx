/** 
 * SiloVault DashboardDataProvider — fetches and transforms backend data 
 * for the dashboard page.
 * 
 * Exposes a LoadState<T> per data source, memoizes transformed data,
 * and provides a BackendStatus banner when all sources are disconnected.
 * 
 * No mock data is ever substituted on failure. On error, the UI shows
 * an unavailable state; the BackendStatus banner explicitly states
 * that live data is unavailable and includes a retry button.
 */

"use client";

import { useEffect, useState, useRef } from "react";
import { getFiles, getActivity, getStorageAccounts, ApiError } from "@/lib/api";
import { filesToRecent, activitiesToFeed, hasItems, firstItem, accountsToProviders } from "@/lib/data-transforms";
import type { RecentFile, ActivityItem, Provider } from "@/lib/data-transforms";
import { Kind } from "@/lib/format";

type LoadState<T> = "idle" | "loading" | "loaded" | "error" | "empty";

interface DashboardData {
  recentFiles: RecentFile[];
  activities: ActivityItem[];
  storageAccounts: Provider[];
  loading: boolean;
  error: string | null;
  disconnected: boolean;
}

interface LoadStatePerSource {
  recentFiles: LoadState<RecentFile[]>;
  activities: LoadState<ActivityItem[]>;
  storageAccounts: LoadState<Provider[]>;
}

const POLL_INTERVAL_MS = 30_000; // 30 s
const RETRY_DELAY_MS = 5_000; // 5 s

// ── Shared refresh signal ────────────────────────────────────────────────────
// A module-level counter that all useDashboard instances listen to.
// Incrementing it triggers a re-fetch on every instance simultaneously.
let sharedRefreshCounter = 0;
const sharedRefreshListeners = new Set<() => void>();
export function triggerGlobalRefresh() {
  sharedRefreshCounter++;
  sharedRefreshListeners.forEach(fn => fn());
}
export function subscribeToGlobalRefresh(listener: () => void) {
  sharedRefreshListeners.add(listener);
  return () => {
    sharedRefreshListeners.delete(listener);
  };
}

export function useDashboard() {
  const [recentFiles, setRecentFiles] = useState<RecentFile[]>([]);
  const [activities, setActivities] = useState<ActivityItem[]>([]);
  const [storageAccounts, setStorageAccounts] = useState<Provider[]>([]);
  const [loadState, setLoadState] = useState<LoadStatePerSource>({
    recentFiles: "idle",
    activities: "idle",
    storageAccounts: "idle",
  });
  const [error, setError] = useState<string | null>(null);
  const [disconnected, setDisconnected] = useState(false);
  const pollRef = useRef<NodeJS.Timeout | null>(null);

  // ── Fetch a single source ────────────────────────────────────────────────

  async function fetchRecentFiles(): Promise<void> {
    try {
      setLoadState((s) => ({ ...s, recentFiles: "loading" }));
      const resp = await getFiles({ limit: 4 });
      const recent = filesToRecent(resp.items);
      setRecentFiles(recent);
      setLoadState((s) => ({ ...s, recentFiles: "loaded" }));
    } catch (e) {
      if (e instanceof ApiError) {
        setLoadState((s) => ({ ...s, recentFiles: "error" }));
        setError((e instanceof ApiError ? e.message : "Unknown error"));
      } else {
        setLoadState((s) => ({ ...s, recentFiles: "error" }));
        setError("Network error");
      }
    }
  }

  async function fetchActivities(): Promise<void> {
    try {
      setLoadState((s) => ({ ...s, activities: "loading" }));
      const resp = await getActivity({ limit: 5 });
      const activities = activitiesToFeed(resp.items);
      setActivities(activities);
      setLoadState((s) => ({ ...s, activities: "loaded" }));
    } catch (e) {
      if (e instanceof ApiError) {
        setLoadState((s) => ({ ...s, activities: "error" }));
        setError((e instanceof ApiError ? e.message : "Unknown error"));
      } else {
        setLoadState((s) => ({ ...s, activities: "error" }));
        setError("Network error");
      }
    }
  }

  async function fetchStorageAccounts(): Promise<void> {
    try {
      setLoadState((s) => ({ ...s, storageAccounts: "loading" }));
      const resp = await getStorageAccounts();
      setStorageAccounts(resp.items.length > 0 ? accountsToProviders(resp.items) : []);
      setLoadState((s) => ({ ...s, storageAccounts: resp.items.length > 0 ? "loaded" : "empty" }));
    } catch (e) {
      if (e instanceof ApiError) {
        setLoadState((s) => ({ ...s, storageAccounts: "error" }));
        setError((e instanceof ApiError ? e.message : "Unknown error"));
      } else {
        setLoadState((s) => ({ ...s, storageAccounts: "error" }));
        setError("Network error");
      }
    }
  }

  // ── Effect: fetch on mount + poll ─────────────────────────────────────────

  useEffect(() => {
    fetchRecentFiles();
    fetchActivities();
    fetchStorageAccounts();

    pollRef.current = setInterval(() => {
      fetchRecentFiles();
      fetchActivities();
      fetchStorageAccounts();
    }, POLL_INTERVAL_MS);

    // Subscribe to global refresh signal
    const onRefresh = () => {
      fetchRecentFiles();
      fetchActivities();
      fetchStorageAccounts();
    };
    sharedRefreshListeners.add(onRefresh);

    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current);
      }
      sharedRefreshListeners.delete(onRefresh);
    };
  }, []);

  // ── Effect: refresh on window focus / tab visibility ──────────────────────
  // Keeps dashboard data current when the user returns to the tab without
  // waiting for the next poll interval. Uses the shared refresh signal so
  // every mounted useDashboard instance refetches together.

  useEffect(() => {
    const refreshIfVisible = () => {
      if (typeof document !== "undefined" && !document.hidden) {
        triggerGlobalRefresh();
      }
    };
    const onFocus = () => refreshIfVisible();
    const onVisibilityChange = () => refreshIfVisible();
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  // ── Derive disconnected state ─────────────────────────────────────────────

  // If any fetch produced an error and no data has loaded yet, treat as disconnected
  useEffect(() => {
    const hasAnyLoaded =
      loadState.recentFiles === "loaded" ||
      loadState.activities === "loaded" ||
      loadState.storageAccounts === "loaded" ||
      loadState.storageAccounts === "empty";

    if (!hasAnyLoaded && error) {
      setDisconnected(true);
    } else {
      setDisconnected(false);
    }
  }, [loadState, error]);

  // ── Manual refresh ─────────────────────────────────────────────────────────

  const refresh = () => {
    triggerGlobalRefresh();
  };

  return {
    recentFiles,
    activities,
    storageAccounts,
    loadState,
    error,
    disconnected,
    refresh,
  };
}

// ── Component exports ────────────────────────────────────────────────────────\\\

export type { DashboardData, LoadStatePerSource };