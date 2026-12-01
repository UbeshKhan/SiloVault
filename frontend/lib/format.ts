/**
 * SiloVault runtime type transforms and MIME kind mapping.
 *
 * Maps MIME types to file kind categories used by the UI.
 * Handles null, missing and unknown MIME types safely.
 */

import { FileText, Image, Film, Music } from "lucide-react";

export type Kind = "doc" | "image" | "video" | "audio";

export function mimeToKind(mime: string | null | undefined): Kind {
  if (!mime) return "doc";
  if (mime.startsWith("image/")) return "image";
  if (mime.startsWith("video/")) return "video";
  if (mime.startsWith("audio/")) return "audio";
  return "doc";
}

/** Map a file kind category to its lucide icon component. */
export function getIcon(kind: string) {
  switch (kind) {
    case "image":
      return Image;
    case "video":
      return Film;
    case "audio":
      return Music;
    default:
      return FileText;
  }
}

export function kindToMime(kind: Kind): string {
  switch (kind) {
    case "image":
      return "image/*";
    case "video":
      return "video/*";
    case "audio":
      return "audio/*";
    case "doc":
    default:
      return "application/octet-stream";
  }
}

export function kindToIcon(kind: Kind): string {
  switch (kind) {
    case "image":
      return "Image";
    case "video":
      return "Film";
    case "audio":
      return "Music";
    case "doc":
    default:
      return "FileText";
  }
}

// Tone / color palette

export type ToneName = "lavender" | "sky" | "pink" | "mint" | "peach" | "butter";

export type Tone = {
  back: string;
  from: string;
  to: string;
  ink: string;
  soft: string;
};

export const tones: Record<ToneName, Tone> = {
  lavender: {
    back: "#B9B0F2",
    from: "#EAE6FD",
    to: "#C6BDF6",
    ink: "#5F52C9",
    soft: "#EFEBFE",
  },
  sky: {
    back: "#A5CBF2",
    from: "#E2F0FD",
    to: "#B6D8F7",
    ink: "#3F7FC4",
    soft: "#E6F2FD",
  },
  pink: {
    back: "#F0B6D8",
    from: "#FCE6F2",
    to: "#F3C2DF",
    ink: "#B9528F",
    soft: "#FDEBF5",
  },
  mint: {
    back: "#A9DCC8",
    from: "#E2F6EE",
    to: "#B9E7D4",
    ink: "#37906F",
    soft: "#E7F7F0",
  },
  peach: {
    back: "#F7C6A8",
    from: "#FEEADD",
    to: "#F9CFB5",
    ink: "#C26F3F",
    soft: "#FEEFE5",
  },
  butter: {
    back: "#EBD98F",
    from: "#FBF3CF",
    to: "#F3E4A0",
    ink: "#957A14",
    soft: "#FCF6DB",
  },
};

// File size formatting

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

// Time ago formatting

export function timeAgo(iso: string): string {
  const now = Date.now();
  const past = new Date(iso).getTime();
  const diff = now - past;

  if (diff < 0) return "just now";

  const sec = Math.floor(diff / 1000);
  const min = Math.floor(sec / 60);
  const hour = Math.floor(min / 60);
  const day = Math.floor(hour / 24);
  const month = Math.floor(day / 30);
  const year = Math.floor(day / 365);

  if (year >= 1) return `${year} year${year > 1 ? "s" : ""} ago`;
  if (month >= 1) return `${month} month${month > 1 ? "s" : ""} ago`;
  if (day >= 1) return `${day} day${day > 1 ? "s" : ""} ago`;
  if (hour >= 1) return `${hour} hour${hour > 1 ? "s" : ""} ago`;
  if (min >= 1) return `${min} minute${min > 1 ? "s" : ""} ago`;
  return `${sec} second${sec > 1 ? "s" : ""} ago`;
}

// Provider status label

export function providerStatusLabel(status: string): string {
  switch (status) {
    case "Synced":
      return "Synced";
    case "Syncing":
      return "Syncing";
    case "Paused":
      return "Paused";
    default:
      return status;
  }
}

// Provider kind mapping

export function providerKind(kind: string): string {
  switch (kind) {
    case "drive":
      return "LOCAL";
    case "cloud":
      return "Cloud";
    case "server":
      return "Server";
    default:
      return kind;
  }
}