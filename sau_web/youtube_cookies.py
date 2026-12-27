"""Validate and serialize credentials explicitly imported from a browser."""

import time
from pathlib import Path


LOGIN_COOKIE_NAMES = {
    "SID", "HSID", "SSID", "APISID", "SAPISID", "LOGIN_INFO",
    "__Secure-1PSID", "__Secure-3PSID", "__Secure-1PAPISID", "__Secure-3PAPISID",
}
# yt-dlp decides whether a cookie jar is a signed-in YouTube session from
# LOGIN_INFO plus a SID-family cookie that is actually sent to youtube.com.
# Google-only or stale youtube.com cookies download nothing.
YOUTUBE_SID_COOKIE_NAMES = {"SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID"}


def is_youtube_host(domain):
    host = (domain or "").lstrip(".").lower()
    return host == "youtube.com" or host.endswith(".youtube.com")


def is_youtube_cookie_domain(domain):
    host = domain.lstrip(".").lower()
    return any(
        host == root or host.endswith("." + root)
        for root in ("youtube.com", "google.com")
    )


def browser_cookies_to_netscape(cookies):
    rows = ["# Netscape HTTP Cookie File", "# Imported from the current browser"]
    has_login = False
    has_login_info = False
    has_youtube_sid = False
    has_any = False
    for cookie in cookies:
        if not is_youtube_cookie_domain(cookie.domain):
            continue
        fields = (cookie.domain, cookie.path, cookie.name, cookie.value)
        if (
            any(any(char in field for char in "\r\n\t\0") for field in fields)
            or not cookie.path.startswith("/")
        ):
            raise ValueError("浏览器凭据格式无效，请重新导入")
        if cookie.expires is not None and 0 < cookie.expires <= time.time():
            continue
        domain = cookie.domain.lower()
        expiry = int(cookie.expires) if cookie.expires and cookie.expires > 0 else 0
        rows.append("\t".join((
            ("#HttpOnly_" if cookie.httpOnly else "") + domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            cookie.path, "TRUE" if cookie.secure else "FALSE",
            str(expiry), cookie.name, cookie.value,
        )))
        has_any = True
        has_login |= cookie.name in LOGIN_COOKIE_NAMES and bool(cookie.value)
        if cookie.value and is_youtube_host(domain):
            has_login_info |= cookie.name == "LOGIN_INFO"
            has_youtube_sid |= cookie.name in YOUTUBE_SID_COOKIE_NAMES
    if not has_any:
        raise ValueError("当前浏览器中未找到有效的 YouTube 登录凭据，请先在同一浏览器登录 YouTube 再导入")
    if not (has_login_info and has_youtube_sid):
        raise ValueError(
            "当前浏览器中的 YouTube 登录状态已过期或不完整：请在同一浏览器打开 https://www.youtube.com "
            "确认右上角显示已登录头像（不是“登录”按钮），刷新后再导入"
        )
    if not has_login:
        raise ValueError("当前浏览器中未找到有效的 YouTube 登录凭据，请先在同一浏览器登录 YouTube 再导入")
    return ("\n".join(rows) + "\n").encode("utf-8")


def load_browser_cookies(cookie_file):
    """Read Netscape cookies without exposing credential values in diagnostics."""
    try:
        lines = Path(cookie_file).read_text(encoding="utf-8-sig").splitlines()
        cookies = []
        for line in lines:
            http_only = line.startswith("#HttpOnly_")
            if not line.strip() or (line.startswith("#") and not http_only):
                continue
            if http_only:
                line = line[len("#HttpOnly_"):]
            domain, subdomains, path, secure, expiry, name, value = line.split("\t")
            host = domain.lstrip(".").lower()
            if not is_youtube_cookie_domain(host):
                continue
            if (
                subdomains not in {"TRUE", "FALSE"}
                or secure not in {"TRUE", "FALSE"}
                or not path.startswith("/")
            ):
                raise ValueError()
            expires = int(expiry) if expiry else 0
            if expires > 0 and expires <= time.time():
                continue
            cookie = {
                "name": name,
                "value": value,
                "path": path,
                "domain": ("." if subdomains == "TRUE" else "") + host,
                "secure": secure == "TRUE",
                "httpOnly": http_only,
            }
            if expires > 0:
                cookie["expires"] = expires
            cookies.append(cookie)
    except (OSError, UnicodeError, ValueError):
        raise ValueError(
            "无法读取已保存的 YouTube Cookie，请在设置中重新导入有效的 Netscape Cookie 文件"
        ) from None
    if not cookies:
        raise ValueError("已保存的 Cookie 中没有未过期的 YouTube 或 Google 凭据，请重新导入")
    return cookies
