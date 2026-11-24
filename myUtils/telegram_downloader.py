"""Download a single publicly accessible Telegram message video."""
import re
from urllib.parse import urlsplit

from myUtils.youtube_downloader import download_video, extract_video_metadata, diagnose_download_error


def telegram_video_url(value: str) -> str | None:
    try:
        parsed = urlsplit(value.strip())
        if (parsed.scheme not in {"http", "https"}
                or parsed.hostname not in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}
                or parsed.username or parsed.password or parsed.port not in {None, 80, 443}):
            return None
        match = re.fullmatch(r"/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})/([1-9][0-9]*)/?", parsed.path)
        if not match or match[1].lower() in {"joinchat", "share", "proxy", "socks", "login"}:
            return None
        # single ensures albums resolve to the requested message, not a playlist.
        return f"https://t.me/{match[1]}/{match[2]}?single=1"
    except (ValueError, AttributeError):
        return None


def extract_telegram_metadata(url: str, proxy=None, **_):
    metadata = extract_video_metadata(url, proxy=proxy)
    if not metadata.get("title"):
        metadata["title"] = "Telegram 视频 " + urlsplit(url).path.strip("/").replace("/", "-")
    return metadata


def diagnose_telegram_error(error):
    failure = diagnose_download_error(error)
    failure["message"] = "Telegram 视频下载失败，请检查下载代理及该消息是否可在网页公开播放"
    if failure["code"] != "file_write_failed":
        failure["suggestions"] = [
            "确认链接指向公开频道中的视频消息，并且无需登录即可在 Telegram 网页播放。",
            "在设置中检查下载代理是否能够访问 Telegram，再重试以获取新的媒体地址。",
        ]
    return failure


def download_telegram_video(url, output_dir, filename_stem, progress_callback=None, proxy=None, **_):
    # Telegram supplies a combined MP4 stream without codec metadata. YouTube's
    # codec filters can exclude it, so select its best complete stream directly.
    return download_video(url, output_dir, filename_stem,
                          progress_callback=progress_callback, proxy=proxy,
                          format_selector="best")
