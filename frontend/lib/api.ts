/**
 * SiloVault API client — typed fetch layer.
 *
 * All requests go to the local backend at the configured base URL.
 * The backend has CORS enabled for the frontend origin.
 */

export const API_BASE: string =
  process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000/api/v1";

// ── Error types ───────────────────────────────────────────────────────────────

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(message: string, status: number, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

export function isDisconnectedError(err: unknown): boolean {
  if (err instanceof ApiError) return false; // ApiError means we reached the server
  return err instanceof TypeError; // network / CORS failure
}

// ── Low-level fetch helper ────────────────────────────────────────────────────

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });

  if (!res.ok) {
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      body = await res.text().catch(() => null);
    }
    throw new ApiError(`HTTP ${res.status}`, res.status, body);
  }

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// ── Backend response shapes ──────────────────────────────────────────────────

export interface FileMetadata {
  id: string;
  provider: string;
  provider_account_id: string;
  provider_file_id: string;
  name: string;
  logical_path: string;
  mime_type: string;
  size_bytes: number;
  sha256?: string;
  category?: string;
  tags: string[];
  sync_state: string;
  created_at: string;
  updated_at: string;
  last_indexed_at: string;
  provider_metadata: string;
}

export interface FileListResponse {
  items: FileMetadata[];
  total: number;
  limit: number;
  offset: number;
  next_cursor: string | null;
}

export interface ActivityRecord {
  id: string;
  action_type: string;
  file_id: string;
  file_name: string;
  provider: string;
  status: string;
  timestamp: string;
  details: string;
}

export interface ActivityListResponse {
  items: ActivityRecord[];
  total: number;
  limit: number;
  offset: number;
  next_cursor: string | null;
}

export interface StorageAccount {
  id: string;
  provider: string;
  status: string;
  storage_root?: string;
  created_at: string;
  updated_at: string;
}

export interface StorageAccountListResponse {
  items: StorageAccount[];
  total: number;
}

export interface AiTask {
  id: string;
  file_id: string;
  task_type: string;
  status: string;
  prompt?: string;
  result?: string;
  created_at: string;
  updated_at: string;
}

export interface AiTaskListResponse {
  items: AiTask[];
  total: number;
  limit: number;
  offset: number;
  next_cursor: string | null;
}

// ── Endpoint helpers ──────────────────────────────────────────────────────────

export function getHealth(): Promise<{ status: string; app: string; version: string; timestamp: string }> {
  return fetchJson("/health");
}

export function getFiles(params?: {
  limit?: number;
  offset?: number;
  provider?: string;
  category?: string;
  sync_state?: string;
  pagination?: "offset" | "cursor";
  cursor?: string;
}): Promise<FileListResponse> {
  const sp = new URLSearchParams();
  if (params?.limit) sp.set("limit", String(params.limit));
  if (params?.offset !== undefined) sp.set("offset", String(params.offset));
  if (params?.provider) sp.set("provider", params.provider);
  if (params?.category) sp.set("category", params.category);
  if (params?.sync_state) sp.set("sync_state", params.sync_state);
  if (params?.pagination) sp.set("pagination", params.pagination);
  if (params?.cursor) sp.set("cursor", params.cursor);
  const qs = sp.toString();
  return fetchJson(`/files${qs ? `?${qs}` : ""}`);
}

export function getActivity(params?: {
  limit?: number;
  offset?: number;
  action_type?: string;
  status?: string;
}): Promise<ActivityListResponse> {
  const sp = new URLSearchParams();
  if (params?.limit) sp.set("limit", String(params.limit));
  if (params?.offset !== undefined) sp.set("offset", String(params.offset));
  if (params?.action_type) sp.set("action_type", params.action_type);
  if (params?.status) sp.set("status", params.status);
  const qs = sp.toString();
  return fetchJson(`/activity${qs ? `?${qs}` : ""}`);
}

export function getStorageAccounts(): Promise<StorageAccountListResponse> {
  return fetchJson("/storage-accounts");
}

export function getAiTasks(params?: {
  limit?: number;
  offset?: number;
  status?: string;
}): Promise<AiTaskListResponse> {
  const sp = new URLSearchParams();
  if (params?.limit) sp.set("limit", String(params.limit));
  if (params?.offset !== undefined) sp.set("offset", String(params.offset));
  if (params?.status) sp.set("status", params.status);
  const qs = sp.toString();
  return fetchJson(`/ai/tasks${qs ? `?${qs}` : ""}`);
}

export function getAiTask(taskId: string): Promise<AiTask> {
  return fetchJson(`/ai/tasks/${taskId}`);
}

export function approveAiTask(taskId: string): Promise<AiTask> {
  return fetchJson(`/ai/tasks/${taskId}/approve`, { method: "POST" });
}

export function rejectAiTask(taskId: string): Promise<AiTask> {
  return fetchJson(`/ai/tasks/${taskId}/reject`, { method: "POST" });
}

export function deleteFile(fileId: string): Promise<void> {
  return fetchJson(`/files/${fileId}`, { method: "DELETE" });
}

export function getDownloadUrl(fileId: string): Promise<string> {
  const url = `${API_BASE}/files/${fileId}/download`;
  return Promise.resolve(url);
}

// ── Upload (XHR-based for real progress) ─────────────────────────────────────

export interface UploadOptions {
  provider?: string;
  account_id?: string;
  onConflict?: "reject" | "new_copy";
  onProgress?: (loaded: number, total: number) => void;
  signal?: AbortSignal;
}

export interface UploadResult {
  id: string;
  name: string;
  sha256: string;
  size_bytes: number;
}

export async function uploadFile(
  file: File,
  opts: UploadOptions = {},
): Promise<UploadResult> {
  const sp = new URLSearchParams();
  sp.set("provider", opts.provider ?? "LOCAL");
  if (opts.account_id) sp.set("account_id", opts.account_id);
  if (opts.onConflict) sp.set("on_conflict", opts.onConflict);

  const url = `${API_BASE}/uploads?${sp.toString()}`;
  const fd = new FormData();
  fd.append("file", file, file.name);

  return new Promise<UploadResult>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);

    if (opts.signal) {
      opts.signal.addEventListener("abort", () => {
        xhr.abort();
      });
    }

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && opts.onProgress) {
        opts.onProgress(e.loaded, e.total);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText));
        } catch {
          reject(new ApiError("Invalid JSON response", xhr.status));
        }
      } else {
        let body: unknown;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = xhr.responseText;
        }
        reject(new ApiError(`Upload failed: HTTP ${xhr.status}`, xhr.status, body));
      }
    };

    xhr.onerror = () => reject(new ApiError("Network error during upload", 0));
    xhr.onabort = () => reject(new ApiError("Upload canceled", 0));

    xhr.send(fd);
  });
}
