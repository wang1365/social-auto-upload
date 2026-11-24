import { describe, expect, it } from "vitest";
import { telegramVideoUrl } from "./telegram-publish";

describe("Telegram single message links", () => {
  it("normalizes public message links and targets one item in an album", () => {
    for (const url of [
      "https://t.me/example_channel/16003",
      "https://t.me/example_channel/16003?single",
      "https://telegram.me/s/example_channel/16003/",
    ]) {
      expect(telegramVideoUrl(url)).toBe(
        "https://t.me/example_channel/16003?single=1",
      );
    }
  });
  it("rejects private, nonmessage and deceptive links", () => {
    for (const url of [
      "https://t.me/c/1234/123",
      "https://t.me/+invite",
      "https://t.me/example_channel",
      "https://t.me.evil.test/example_channel/123",
      "https://user:password@t.me/example_channel/123",
      "https://t.me:8888/example_channel/123",
      "https://t.me/example_channel/0",
    ]) {
      expect(telegramVideoUrl(url)).toBeNull();
    }
  });
});
