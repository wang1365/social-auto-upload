export function telegramVideoUrl(value: string): string | null {
  try {
    const url = new URL(value.trim());
    if (
      !["http:", "https:"].includes(url.protocol) ||
      !["t.me", "www.t.me", "telegram.me", "www.telegram.me"].includes(
        url.hostname,
      ) ||
      url.username ||
      url.password ||
      (url.port && !["80", "443"].includes(url.port))
    )
      return null;
    const match =
      /^\/(?:s\/)?([A-Za-z][A-Za-z0-9_]{3,31})\/([1-9][0-9]*)\/?$/.exec(
        url.pathname,
      );
    if (
      !match ||
      ["joinchat", "share", "proxy", "socks", "login"].includes(
        match[1]!.toLowerCase(),
      )
    )
      return null;
    return `https://t.me/${match[1]}/${match[2]}?single=1`;
  } catch {
    return null;
  }
}
