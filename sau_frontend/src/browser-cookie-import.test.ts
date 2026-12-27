import { afterEach, expect, it, vi } from "vitest";
import {
  importQQMusicCookiesFromBrowser,
  importYouTubeCookiesFromBrowser,
} from "./browser-cookie-import";

afterEach(() => vi.unstubAllGlobals());

function helper(version: number) {
  const listeners = new Set<(event: any) => void>();
  const cookies = [
    { name: "qm_keyst", value: "test-session", domain: ".y.qq.com" },
  ];
  const win = {
    location: { origin: "http://127.0.0.1:8765" },
    addEventListener: (_: string, listener: any) => listeners.add(listener),
    removeEventListener: (_: string, listener: any) =>
      listeners.delete(listener),
    postMessage: vi.fn((request: any) => {
      queueMicrotask(() => {
        const data = {
          type: "SAU_BROWSER_HELPER_RESPONSE",
          requestId: request.requestId,
          ok: true,
          ...(request.type === "SAU_BROWSER_HELPER_PING"
            ? { version }
            : { cookies }),
        };
        for (const listener of listeners)
          listener({ source: win, origin: win.location.origin, data });
      });
    }),
  };
  vi.stubGlobal("window", win);
  return { win, cookies };
}

it("requires the updated helper before attempting QQ Music cookie collection", async () => {
  const { win } = helper(2);
  await expect(importQQMusicCookiesFromBrowser()).rejects.toThrow("2.2.0");
  expect(win.postMessage).toHaveBeenCalledTimes(1);
});

it("uses the QQ provider with a compatible helper", async () => {
  const { win, cookies } = helper(4);
  await expect(importQQMusicCookiesFromBrowser()).resolves.toEqual(cookies);
  expect(win.postMessage.mock.calls[1][0].provider).toBe("qqmusic");
});

it("requires the updated helper before YouTube cookie collection", async () => {
  const { win } = helper(3);
  await expect(importYouTubeCookiesFromBrowser()).rejects.toThrow("2.2.0");
  expect(win.postMessage).toHaveBeenCalledTimes(1);
});

it("uses the updated helper for YouTube cookie collection", async () => {
  const { cookies } = helper(4);
  await expect(importYouTubeCookiesFromBrowser()).resolves.toEqual(cookies);
});
