import re
import logging
import shutil
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
ytdlp_logger = logging.getLogger('yt-dlp')


YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


def sanitize_filename(name: str) -> str:
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "")
    sanitized = sanitized.strip().strip(".")
    return sanitized[:180] or "youtube_video"


def is_supported_youtube_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    return parsed.scheme in {"http", "https"} and parsed.netloc.lower() in YOUTUBE_HOSTS


def is_playlist_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    query = parse_qs(parsed.query)
    if parsed.netloc.lower() == "youtu.be":
        return False
    if parsed.path == "/playlist":
        return True
    return "list" in query and "v" not in query


def is_valid_proxy_url(proxy: str) -> bool:
    if not proxy:
        return True
    try:
        parsed = urlparse(proxy.strip())
    except Exception:
        return False
    if parsed.scheme not in {"http", "https", "socks5", "socks5h"}:
        return False
    return bool(parsed.hostname and parsed.port)


def _classify_ytdlp_error(error: Exception) -> tuple[str, str, str]:
    detail = str(error).strip() or error.__class__.__name__
    lowered = detail.lower()

    if re.search(r"(?:download|fetch)(?: video)? subtitles?|subtitles? (?:download|request)", lowered):
        if "429" in lowered or "too many requests" in lowered:
            return "subtitle_rate_limited", "YouTube 字幕下载被限流（HTTP 429），任务已停止", detail
        return "subtitle_download_failed", "YouTube 字幕下载失败，任务已停止", detail
    if "429" in lowered or "too many requests" in lowered:
        return "rate_limited", "YouTube 请求被限流（HTTP 429）", detail
    if "403" in lowered or "forbidden" in lowered:
        return "download_forbidden", "YouTube 拒绝了下载请求（HTTP 403）", detail
    if "certificate verify failed" in lowered or "ssl" in lowered and "certificate" in lowered:
        return "tls_error", "HTTPS 证书校验失败", detail

    if "cookie" in lowered and ("does not look like a netscape format cookies file" in lowered or "invalid cookie" in lowered):
        return "youtube_cookie_invalid", "YouTube cookie file is invalid", detail
    if "cookie" in lowered and ("not found" in lowered or "no such file" in lowered):
        return "youtube_cookie_missing", "YouTube cookie file is missing", detail
    if "cookie" in lowered and ("expired" in lowered or "sign in" in lowered or "login" in lowered):
        return "youtube_cookie_expired", "YouTube cookie may be expired or invalid", detail
    if "proxy" in lowered and ("unknown url type" in lowered or "invalid" in lowered):
        return "proxy_invalid", "Proxy format is invalid", detail
    if "proxy" in lowered and ("407" in lowered or "auth" in lowered or "authentication" in lowered):
        return "proxy_auth_failed", "Proxy authentication failed", detail
    if "proxy" in lowered and (
        "connection refused" in lowered
        or "failed to establish" in lowered
        or "cannot connect" in lowered
        or "timed out" in lowered
        or "timeout" in lowered
    ):
        return "proxy_connect_failed", "Proxy connection failed", detail
    if "unsupported url" in lowered or "not a valid url" in lowered:
        return "invalid_url", "URL is invalid or unsupported", detail
    if "playlist" in lowered:
        return "playlist_not_supported", "Playlist URLs are not supported", detail
    if "video unavailable" in lowered or "private video" in lowered:
        return "video_unavailable", "Video is unavailable or has been removed", detail
    if "sign in to confirm your age" in lowered or "age-restricted" in lowered:
        return "age_restricted", "Video is age restricted", detail
    if "sign in" in lowered or "login required" in lowered or "not a bot" in lowered:
        return "youtube_login_required", "YouTube 要求登录或验证当前会话", detail
    if "country" in lowered or "region" in lowered or "geo" in lowered:
        return "region_restricted", "Video is region restricted", detail
    if "copyright" in lowered:
        return "copyright_restricted", "Video is copyright restricted", detail
    if "timed out" in lowered or "timeout" in lowered:
        return "network_timeout", "Download timed out", detail
    if "unable to download webpage" in lowered or "http error" in lowered:
        return "network_error", "Network request failed", detail
    if "requested format is not available" in lowered:
        return "format_unavailable", "No supported media format is available", detail
    if "permission denied" in lowered or "no space left" in lowered:
        return "file_write_failed", "Local file write failed", detail
    if "metadata" in lowered or "extractor" in lowered:
        return "metadata_extract_failed", "Metadata extraction failed", detail
    return "download_failed", "Video download failed", detail


def classify_ytdlp_error(error: Exception) -> tuple[str, str, str]:
    detail = str(error).strip() or error.__class__.__name__
    detail = re.sub(r"(?im)\b(cookie|authorization)\s*[=:][^\r\n]*", r"\1=[已隐藏]", detail)
    detail = re.sub(r"(?i)(cookie|authorization|token|password)([=:]\s*)[^\s&]+", r"\1\2[已隐藏]", detail)
    detail = re.sub(r"(?i)(https?://)[^/@\s]+:[^/@\s]+@", r"\1[已隐藏]@", detail)
    code, message, _ = _classify_ytdlp_error(Exception(detail))
    messages = {
        "youtube_cookie_invalid": "YouTube 登录凭据格式无效",
        "youtube_cookie_missing": "YouTube 登录凭据文件不存在",
        "youtube_cookie_expired": "YouTube 登录凭据可能已过期或失效",
        "proxy_invalid": "下载代理地址格式无效",
        "proxy_auth_failed": "下载代理认证失败",
        "proxy_connect_failed": "无法连接下载代理",
        "invalid_url": "视频链接无效或不受支持",
        "playlist_not_supported": "暂不支持下载播放列表，请使用单条视频链接",
        "video_unavailable": "视频不可访问，可能已删除、设为私密或受权限限制",
        "age_restricted": "视频有年龄限制，当前会话无法访问",
        "region_restricted": "视频受到地区访问限制",
        "copyright_restricted": "视频受到版权访问限制",
        "network_timeout": "下载请求超时",
        "network_error": "下载网络请求失败",
        "format_unavailable": "没有可用的音视频格式",
        "file_write_failed": "本地文件写入失败",
        "metadata_extract_failed": "读取视频信息失败",
        "download_failed": "视频下载失败",
    }
    return code, messages.get(code, message), detail


def diagnose_download_error(error: Exception) -> dict:
    code, message, detail = classify_ytdlp_error(error)
    lower = detail.lower()
    http = re.search(r"(?i)(?:HTTP(?:\s+Error)?[ :]+|status(?:\s+code)?[ :]+)([45]\d{2})\b", detail)
    language = re.search(r"(?i)subtitles?\s+for\s+['\"]([^'\"]+)['\"]", detail)
    stage = ("下载字幕" if code.startswith("subtitle_") else "连接下载代理" if code.startswith("proxy_")
             else "读取视频信息" if "webpage" in lower or "metadata" in lower
             else "音视频合并" if "merge" in lower or "ffmpeg" in lower else "下载视频")
    suggestions = {
        "subtitle_rate_limited": ["稍后再试，避免连续重试字幕请求。", "如暂时不需要字幕，可在新建发布或下载时取消“下载可用字幕”后重新提交。"],
        "subtitle_download_failed": ["查看下方原始错误中的语言和状态码。", "确认字幕可访问；可稍后重试，或取消下载字幕后重新提交。"],
        "rate_limited": ["稍后再试，减少同一出口的并发下载和连续重试。", "检查下载代理是否被多个任务共用。"],
        "download_forbidden": ["确认视频在浏览器中可访问，并重新导入 YouTube 登录凭据。", "检查下载代理的访问情况后重新提交，获取新的下载地址。"],
        "youtube_login_required": ["在日常浏览器中确认可以访问该视频，再从设置重新导入 YouTube 登录凭据。"],
        "tls_error": ["检查系统时间、代理的 HTTPS 连接与证书配置后重试。"],
    }
    if code.startswith("proxy_"):
        advice = ["在设置中检查 YouTube 代理地址、端口和认证配置。", "确认代理服务正在运行，并能连接 YouTube 后重试。"]
    elif code.startswith("youtube_cookie_"):
        advice = ["在同一浏览器资料中登录 YouTube，并从设置重新导入登录凭据。"]
    elif code in {"network_error", "network_timeout"}:
        advice = ["检查网络和 YouTube 下载代理是否可用。", "根据原始错误中的 HTTP 状态或连接信息处理，稍后重试。"]
    elif code == "file_write_failed":
        advice = ["检查视频保存目录的写入权限和剩余磁盘空间。"]
    elif code in {"video_unavailable", "region_restricted", "copyright_restricted", "age_restricted"}:
        advice = ["在已登录的浏览器中确认该视频对当前账号和地区可访问。"]
    else:
        advice = suggestions.get(code, ["查看原始错误详情，检查视频链接、下载代理和媒体工具后再重试。"])
    return {"code": code, "message": message, "stage": stage,
            "httpStatus": int(http.group(1)) if http else None,
            "subtitleLanguage": language.group(1) if language else None,
            "suggestions": advice, "detail": detail}


def build_ytdlp_options(proxy: str | None = None, cookiefile: str | None = None, **kwargs) -> dict:
    options = dict(kwargs)
    if proxy:
        options["proxy"] = proxy
    if cookiefile:
        options["cookiefile"] = cookiefile
    # Enable remote EJS challenge solver script download from GitHub.
    # Required for YouTube n-parameter and signature challenge solving.
    # See https://github.com/yt-dlp/yt-dlp/wiki/EJS
    options.setdefault("remote_components", ["ejs:github"])
    return options


PRIMARY_FORMAT = (
    "bestvideo*[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
    "bestvideo*[ext=mp4][vcodec^=avc1]+bestaudio/"
    "best*[ext=mp4][vcodec^=avc1][acodec!=none]/"
    "bestvideo*[ext=mp4]+bestaudio[ext=m4a]/"
    "bestvideo*[ext=mp4]+bestaudio/"
    "bestvideo*+bestaudio[ext=m4a]/"
    "bestvideo*+bestaudio/"
    "best*[ext=mp4][vcodec!=none][acodec!=none]/"
    "best*[vcodec!=none][acodec!=none]"
)

FALLBACK_FORMAT = "bv*+ba/best"


def pick_best_subtitle_language(available_languages: list[str]) -> str | None:
    if not available_languages:
        return None
    normalized = [lang for lang in available_languages if lang and lang != "live_chat"]
    if not normalized:
        return None

    preferred_exact = ["zh-Hans", "zh-CN", "zh", "en-US", "en-GB", "en"]
    for candidate in preferred_exact:
        if candidate in normalized:
            return candidate
    for candidate in normalized:
        if candidate.lower().startswith("zh"):
            return candidate
    for candidate in normalized:
        if candidate.lower().startswith("en"):
            return candidate
    return normalized[0]


def extract_video_metadata(url: str, proxy: str | None = None, cookiefile: str | None = None) -> dict:
    options = build_ytdlp_options(
        proxy,
        cookiefile=cookiefile,
        quiet=True,
        skip_download=True,
        noplaylist=True,
    )
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
    if isinstance(info, dict) and info.get("entries"):
        raise DownloadError("playlist is not supported")
    if not isinstance(info, dict):
        raise DownloadError("metadata extract failed")
    width = info.get("width")
    height = info.get("height")
    if not width or not height:
        formats = [item for item in info.get("formats") or [] if isinstance(item, dict)]
        video_formats = [
            item for item in formats
            if item.get("height") and (item.get("vcodec") or "none") != "none"
        ]
        if video_formats:
            best_format = max(video_formats, key=lambda item: int(item.get("height") or 0))
            width = best_format.get("width") or width
            height = best_format.get("height") or height
    return {
        "title": info.get("title") or "",
        "description": info.get("description") or "",
        "id": info.get("id") or "",
        "ext": info.get("ext") or "mp4",
        "width": width,
        "height": height,
        "resolution": format_resolution(width, height),
    }


def format_resolution(width, height) -> str:
    try:
        width = int(width or 0)
        height = int(height or 0)
    except (TypeError, ValueError):
        return ""
    if width <= 0 or height <= 0:
        return ""
    return f"{width}x{height}"


def download_video(
    url: str,
    output_dir: Path,
    filename_stem: str,
    progress_callback=None,
    proxy: str | None = None,
    cookiefile: str | None = None,
    download_subtitles: bool = False,
    *,
    format_selector: str | None = None,
) -> tuple[Path, Path | None]:
    output_dir.mkdir(parents=True, exist_ok=True)
    template = str(output_dir / f"{filename_stem}.%(ext)s")

    def progress_hook(status: dict):
        if progress_callback:
            progress_callback(status)

    def find_downloaded_file(result: dict | None) -> Path | None:
        final_path = None
        if isinstance(result, dict):
            requested = result.get("requested_downloads") or []
            if requested:
                filepath = requested[0].get("filepath")
                if filepath:
                    final_path = Path(filepath)
            if final_path is None:
                ext = result.get("ext") or "mp4"
                candidate = output_dir / f"{filename_stem}.{ext}"
                if candidate.exists():
                    final_path = candidate

        if final_path is None or not final_path.exists():
            matches = sorted(
                (path for path in output_dir.glob(f"{filename_stem}.*") if ".f" not in "".join(path.suffixes)),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
            if matches:
                final_path = matches[0]
        return final_path

    def cleanup_partial_files() -> None:
        for path in output_dir.glob(f"{filename_stem}*"):
            if path.is_file():
                try:
                    path.unlink()
                except OSError:
                    ytdlp_logger.warning("Failed to remove partial file: %s", path)

    def run_download(format_selector: str):
        options = build_ytdlp_options(
            proxy,
            cookiefile=cookiefile,
            quiet=True,
            no_warnings=True,
            noplaylist=True,
            merge_output_format="mp4",
            outtmpl=template,
            format=format_selector,
            retries=5,
            fragment_retries=5,
            extractor_retries=3,
            sleep_interval_requests=1,
            progress_hooks=[progress_hook],
        )
        if download_subtitles:
            options.update(
                {
                    "writesubtitles": True,
                    "writeautomaticsub": True,
                    # Avoid requesting every language track (can trigger 429 on Shorts).
                    "subtitleslangs": ["zh-Hans", "zh-CN", "zh", "en-US", "en-GB", "en", "-live_chat"],
                    "subtitlesformat": "srt/vtt/best",
                }
            )

        ytdlp_logger.info("开始下载视频: %s", url)
        ytdlp_logger.info("yt-dlp 配置参数: %s", options)
        ytdlp_logger.info("输出目录: %s", output_dir)
        ytdlp_logger.info("文件名模板: %s", template)

        with YoutubeDL(options) as ydl:
            return ydl.extract_info(url, download=True)

    try:
        result = run_download(format_selector or PRIMARY_FORMAT)
    except DownloadError as exc:
        error_text = str(exc).lower()
        if "empty" not in error_text and "merge" not in error_text:
            raise
        ytdlp_logger.warning("Primary YouTube format failed, retrying with fallback: %s", exc)
        cleanup_partial_files()
        result = run_download(FALLBACK_FORMAT)

    if isinstance(result, dict) and result.get("entries"):
        raise DownloadError("playlist is not supported")

    final_path = find_downloaded_file(result)

    if final_path is None or not final_path.exists():
        raise DownloadError("download finished but local file not found")
    if final_path.stat().st_size == 0:
        raise DownloadError("downloaded file is empty")

    subtitle_path = None
    if isinstance(result, dict):
        requested_subtitles = result.get("requested_subtitles") or {}
        for subtitle in requested_subtitles.values():
            if isinstance(subtitle, dict):
                filepath = subtitle.get("filepath")
                if filepath:
                    candidate = Path(filepath)
                    if candidate.exists():
                        subtitle_path = candidate
                        break

    # If subtitle is still missing, download only one best available subtitle track.
    if download_subtitles and subtitle_path is None and isinstance(result, dict):
        subtitles_dict = result.get("subtitles") or {}
        auto_subtitles_dict = result.get("automatic_captions") or {}
        available_languages = list(dict.fromkeys([*subtitles_dict.keys(), *auto_subtitles_dict.keys()]))
        selected_lang = pick_best_subtitle_language(available_languages)
        if selected_lang:
            subtitle_only_options = build_ytdlp_options(
                proxy,
                cookiefile=cookiefile,
                quiet=True,
                no_warnings=True,
                skip_download=True,
                noplaylist=True,
                outtmpl=template,
                writesubtitles=True,
                writeautomaticsub=True,
                subtitleslangs=[selected_lang, "-live_chat"],
                subtitlesformat="srt/vtt/best",
                retries=5,
                fragment_retries=5,
                extractor_retries=3,
                sleep_interval_requests=1,
            )
            try:
                with YoutubeDL(subtitle_only_options) as ydl:
                    ydl.extract_info(url, download=True)
            except DownloadError:
                pass

    if subtitle_path is None:
        subtitle_candidates = sorted(
            [path for path in output_dir.glob(f"{filename_stem}*") if path.suffix.lower() in {".srt", ".vtt", ".ass", ".ttml", ".sbv"}],
            key=lambda path: (0 if path.suffix.lower() == ".srt" else 1, -path.stat().st_mtime),
        )
        if subtitle_candidates:
            subtitle_path = subtitle_candidates[0]

    return final_path, subtitle_path


def embed_subtitle_into_video(video_path: Path, subtitle_path: Path) -> Path:
    if not video_path.exists():
        raise FileNotFoundError(f"video file not found: {video_path}")
    if not subtitle_path.exists():
        raise FileNotFoundError(f"subtitle file not found: {subtitle_path}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required for subtitle embedding")

    output_path = video_path.with_name(f"{video_path.stem}.subtitled{video_path.suffix}")
    command = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(subtitle_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-map",
        "1:0",
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=chi",
        "-disposition:s:0",
        "default",
        str(output_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.exists():
        stderr = (result.stderr or "").strip()
        raise RuntimeError(f"ffmpeg subtitle embedding failed: {stderr[:400]}")
    return output_path
