import { describe, expect, it } from "vitest";
import { restoreYouTubeDraft, youtubeVideoUrl } from "./youtube-publish";

describe("YouTube source selection", () => {
  it("normalizes supported single-video links and rejects other destinations", () => {
    for (const url of [
      "https://youtu.be/dQw4w9WgXcQ",
      "https://www.youtube.com/shorts/dQw4w9WgXcQ",
      "https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=abc",
    ])
      expect(youtubeVideoUrl(url)).toBe(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      );
    for (const url of [
      "",
      "https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ",
      "https://youtube.com/playlist?list=abc",
      "javascript:alert(1)",
      "https://youtube.com/watch?v=short",
    ])
      expect(youtubeVideoUrl(url)).toBeNull();
  });
  it("restores a draft safely and defaults to publishing the original", () => {
    expect(restoreYouTubeDraft("broken").preprocess).toBe(false);
    expect(restoreYouTubeDraft(null).title).toBe("");
    expect(restoreYouTubeDraft(null).subtitles).toBe(false);
    expect(
      restoreYouTubeDraft(JSON.stringify({ subtitles: true })).subtitles,
    ).toBe(false);
    expect(
      restoreYouTubeDraft(
        JSON.stringify({ subtitles: true, subtitlePreferenceVersion: 1 }),
      ).subtitles,
    ).toBe(false);
    const draft = restoreYouTubeDraft(
      JSON.stringify({
        url: "https://youtu.be/dQw4w9WgXcQ",
        title: "旅行",
        preprocess: true,
        tags: ["东京", null, 2],
      }),
    );
    expect(draft.preprocess).toBe(true);
    expect(draft.tags).toEqual(["东京"]);
    expect(draft.title).toBe("旅行");
  });
});
