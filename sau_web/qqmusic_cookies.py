"""QQ Music web credential compatibility, without importing other QQ sessions."""
import copy

QQ_COOKIE_NAMES = {
    "uin", "qqmusic_uin", "qqmusic_key", "qm_keyst", "fqm_pvqid",
    "wxuin", "wxqqmusic_key", "musicid", "musickey", "login_type",
}


def music_domain(domain):
    host = domain.lstrip(".").lower()
    return host == "qq.com" or host == "y.qq.com" or host.endswith(".y.qq.com")


def usable_cookies(cookies):
    return [c for c in cookies if music_domain(c.domain) and c.name in QQ_COOKIE_NAMES
            and c.path == "/" and c.value and not c.is_expired()]


def select_credentials(cookies):
    """Keep account/key pairs together, preferring music's own host over qq.com."""
    values = {}
    for cookie in sorted(usable_cookies(cookies), key=lambda c: c.domain.lstrip(".") != "qq.com"):
        values[cookie.name] = cookie
    pairs = [("musicid", "musickey"), ("musicid", "qm_keyst"),
             ("qqmusic_uin", "qm_keyst"), ("qqmusic_uin", "qqmusic_key")]
    qq = [("uin", "qm_keyst"), ("uin", "qqmusic_key")]
    wx = [("wxuin", "wxqqmusic_key"), ("wxuin", "qm_keyst"), ("wxuin", "qqmusic_key")]
    legacy = qq + wx
    if values.get("login_type") and values["login_type"].value == "2":
        legacy = wx + qq
    for identity, key in pairs + legacy:
        if identity not in values or key not in values:
            continue
        account = values[identity].value
        if account.startswith("o"):
            account = account[1:]
        if account.isascii() and account.isdigit() and int(account) > 0:
            credential = copy.copy(values[key])
            expirations = [c.expires for c in (values[identity], credential) if c.expires]
            credential.expires = min(expirations) if expirations else None
            return str(int(account)), credential
    raise ValueError("未读取到完整的 QQ 音乐登录凭据，请确认助手已更新至 2.1.0，并在同一浏览器资料中登录 QQ 音乐网页后刷新重试")


def save_qq_cookies(home, cookies):
    from http.cookiejar import Cookie
    from pathlib import Path

    candidates = []
    for item in cookies:
        if not music_domain(item.domain) or item.name not in QQ_COOKIE_NAMES:
            continue
        values = (item.domain, item.path, item.value)
        if any(any(c in value for c in "\n\r\t\0") for value in values):
            raise ValueError("登录凭据格式无效")
        candidates.append(Cookie(0, item.name, item.value, None, False, item.domain,
            True, item.domain.startswith("."), item.path, True, item.secure,
            int(item.expires) if item.expires else None, item.expires is None,
            None, None, {"HttpOnly": None} if item.httpOnly else {}))
    account, key = select_credentials(candidates)
    # yt-dlp reads the legacy names. Canonical aliases also support modern web
    # and WeChat sessions, and prevent a generic qq.com uin shadowing the account.
    canonical = {"uin": account, "qqmusic_uin": account,
                 "qqmusic_key": key.value, "qm_keyst": key.value}
    selected = [c for c in usable_cookies(candidates) if c.name not in canonical]
    selected.extend(Cookie(0, name, value, None, False, ".y.qq.com", True, True,
        "/", True, True, key.expires, key.discard, None, None, {})
        for name, value in canonical.items())
    lines = ["# Netscape HTTP Cookie File"]
    for cookie in selected:
        prefix = "#HttpOnly_" if cookie.has_nonstandard_attr("HttpOnly") else ""
        lines.append(prefix + "\t".join([cookie.domain,
            "TRUE" if cookie.domain.startswith(".") else "FALSE", cookie.path,
            "TRUE" if cookie.secure else "FALSE", str(cookie.expires or 0), cookie.name, cookie.value]))
    path = Path(home) / "cookiesFile" / "system" / "qqmusic.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(path)
