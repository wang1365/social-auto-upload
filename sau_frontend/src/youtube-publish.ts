import type { AudioEdit } from "./audio-edit";
export function youtubeVideoUrl(value: string): string | null {
  try {
    const url = new URL(value.trim());
    if (
      !["http:", "https:"].includes(url.protocol) ||
      url.username ||
      url.password
    )
      return null;
    const host = url.hostname.toLowerCase();
    if (
      !["youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"].includes(
        host,
      )
    )
      return null;
    const parts = url.pathname.split("/").filter(Boolean);
    const id =
      host === "youtu.be"
        ? parts[0]
        : url.pathname === "/watch"
          ? url.searchParams.get("v")
          : parts.length === 2 &&
              ["shorts", "live", "embed"].includes(parts[0]!)
            ? parts[1]
            : null;
    return id && /^[\w-]{11}$/.test(id)
      ? `https://www.youtube.com/watch?v=${id}`
      : null;
  } catch {
    return null;
  }
}

export interface YouTubePublishDraft {
  url: string;
  title: string;
  description: string;
  tags: string[];
  subtitles: boolean;
  preprocess: boolean;
  audio_edit: AudioEdit | null;
}

export function restoreYouTubeDraft(raw: string | null): YouTubePublishDraft {
  const empty = {
    url: "",
    title: "",
    description: "",
    tags: [] as string[],
    subtitles: false,
    preprocess: false,
    audio_edit: null,
  };
  try {
    const value = JSON.parse(raw || "null");
    if (!value || typeof value !== "object") return empty;
    return {
      url: typeof value.url === "string" ? value.url : "",
      title: typeof value.title === "string" ? value.title.slice(0, 200) : "",
      description:
        typeof value.description === "string" ? value.description : "",
      tags: Array.isArray(value.tags)
        ? value.tags
            .filter((tag: unknown): tag is string => typeof tag === "string")
            .slice(0, 20)
        : [],
      // Old drafts stored the former default true, without an explicit opt-in.
      subtitles:
        value.subtitlePreferenceVersion === 1 && value.subtitles === true,
      preprocess: value.preprocess === true,
      audio_edit:
        value.audio_edit && Number.isInteger(value.audio_edit.audio_id)
          ? value.audio_edit
          : null,
    };
  } catch {
    return empty;
  }
}
