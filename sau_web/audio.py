"""Music resources, network imports, and QQ Music credentials."""
import hashlib
import ipaddress
import json
import shutil
import socket
import subprocess
import uuid
from typing import Literal
from pathlib import Path
from urllib.parse import urlsplit, urljoin

import requests
from yt_dlp import YoutubeDL

from myUtils.audio_mixer import probe_media, render_music
from sau_web.store import Conflict, now
from sau_web.qqmusic_cookies import save_qq_cookies, select_credentials

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".mp4"}
MAX_AUDIO_SIZE = 500 * 1024 * 1024


def _extract_mp4_audio(path):
    if not probe_media(path)["has_audio"]:
        raise ValueError("MP4 文件中没有有效音轨，无法导入音乐库")
    tool = shutil.which("ffmpeg")
    if not tool:
        raise ValueError("未找到 FFmpeg，无法提取 MP4 音轨，请安装后重试")
    target = path.with_suffix(".m4a")
    try:
        result = subprocess.run([tool, "-nostdin", "-v", "error", "-y", "-i", str(path),
            "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(target)], capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise ValueError("MP4 音轨提取超时，请缩短文件后重试") from None
    except OSError:
        raise ValueError("无法启动 FFmpeg，请检查安装后重试") from None
    if result.returncode:
        raise ValueError("MP4 音轨提取失败，请检查文件是否损坏")
    return target


class AudioLibrary:
    def __init__(self, home, store):
        self.home, self.store = Path(home), store
        self.root = self.home / "audioFile"
        self.root.mkdir(parents=True, exist_ok=True)
        (self.home / "runtime").mkdir(parents=True, exist_ok=True)

    def get(self, audio_id):
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM audio_assets WHERE id=?", (audio_id,)).fetchone()
        if not row:
            raise ValueError("音乐不存在，请重新选择")
        return dict(row)

    def path(self, asset):
        path = (self.root / asset["file_path"]).resolve()
        if path.parent != self.root.resolve() or not path.is_file():
            raise ValueError("音乐文件不存在，请重新导入")
        return path

    def validate_edit(self, edit):
        if not edit:
            return None
        asset = self.get(edit["audio_id"])
        self.path(asset)
        if edit["start"] >= asset["duration"]:
            raise ValueError("音乐起点必须小于音乐时长")
        return edit

    def add(self, path, name, *, source="local", artist="", is_preview=False):
        info = probe_media(path)
        if not info["has_audio"] or path.stat().st_size > MAX_AUDIO_SIZE:
            raise ValueError("请选择包含有效音轨且不超过 500 MB 的文件")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        digest = digest.hexdigest()
        stored = uuid.uuid4().hex + path.suffix.lower()
        target = self.root / stored
        shutil.copyfile(path, target)
        try:
            with self.store.connect() as conn:
                cursor = conn.execute("""INSERT INTO audio_assets(name,artist,file_path,duration,size,sha256,source,is_preview,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (name[:180], artist[:180], stored, info["duration"],
                    target.stat().st_size, digest, source, int(is_preview), now()))
                audio_id = cursor.lastrowid
        except Exception:
            target.unlink(missing_ok=True)
            raise
        self.store.event(None, "audio", {})
        return self.get(audio_id)

    def remove(self, audio_id):
        with self.store.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("""SELECT 1 FROM web_tasks WHERE status IN ('queued','running')
                AND json_extract(payload,'$.audio_edit.audio_id')=?""", (audio_id,)).fetchone():
                raise Conflict("音乐正在被任务使用，请等待任务结束")
            asset = self.get(audio_id)
            path = (self.root / asset["file_path"]).resolve()
            if path.parent != self.root.resolve():
                raise ValueError("音乐路径无效")
            conn.execute("DELETE FROM audio_assets WHERE id=?", (audio_id,))
        path.unlink(missing_ok=True)
        self.store.event(None, "audio", {})

    def compose(self, services, material, edit, *, target=None, limit=None):
        asset = self.get(edit["audio_id"])
        source = services.safe_relative_file(services.VIDEO_DIR, material["file_path"])
        filename = Path(material["filename"]).stem[:140] + ".music.mp4"
        relative = uuid.uuid4().hex + "_" + filename
        output = target or services.VIDEO_DIR / relative
        result = render_music(source, self.path(asset), output, edit, limit=limit)
        if target:
            return result
        try:
            material_id = services.create_material_record(filename, relative, round(output.stat().st_size / 1024**2, 2),
                source_type="processed", material_type="processed", parent_file_id=material["id"],
                display_tags=["已配乐"], processing_profile="background-music",
                processing_config={"audio_edit": edit, "music_name": asset["name"], "sha256": asset["sha256"]})
        except Exception:
            output.unlink(missing_ok=True)
            raise
        return {"materialId": material_id, "audio": {"audio_id": asset["id"], "name": asset["name"], **result}}


def public_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError()
    except (ValueError, OSError):
        raise ValueError("请输入可访问的公网音频或单曲链接") from None
    return parsed


def resolve_share_url(url):
    """Validate every redirect before following QQ share links."""
    with requests.Session() as session:
        session.trust_env = False
        for _ in range(6):
            public_url(url)
            response = session.get(url, stream=True, allow_redirects=False, timeout=(5, 20))
            try:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                else:
                    response.raise_for_status()
                    return url
            finally:
                response.close()
    raise ValueError("分享链接跳转过多，请使用歌曲详情链接")


def import_network(library, services, payload, progress):
    from tempfile import TemporaryDirectory
    from sau_web.youtube_urls import youtube_video_url

    url = payload["url"].strip()
    host = public_url(url).hostname.lower()
    source = "youtube" if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"} else "qqmusic" if host == "y.qq.com" or host.endswith(".y.qq.com") else "direct"
    progress(phase="正在解析音乐链接")
    with TemporaryDirectory(prefix="audio-import-", dir=library.home / "runtime") as directory:
        folder = Path(directory)
        if source == "direct":
            with requests.Session() as session:
                session.trust_env = False
                for _ in range(6):
                    public_url(url)
                    response = session.get(url, stream=True, timeout=(5, 30), allow_redirects=False)
                    if response.is_redirect:
                        url = urljoin(url, response.headers["Location"])
                        response.close()
                        continue
                    break
                else:
                    raise ValueError("音频链接跳转过多")
                path = folder / "download.audio"
                with response:
                    response.raise_for_status()
                    total = 0
                    with path.open("wb") as output:
                        for chunk in response.iter_content(1024 * 256):
                            total += len(chunk)
                            if total > MAX_AUDIO_SIZE:
                                raise ValueError("音乐文件不能超过 500 MB")
                            output.write(chunk)
                # FFprobe validates content; extension need not be present in signed URLs.
                info = probe_media(path)
                if not info["has_audio"] or any(s.get("codec_type") == "video" for s in info["streams"]):
                    raise ValueError("直链不是有效的音频文件")
                normalized = folder / "normalized.m4a"
                result = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-i", str(path),
                    "-vn", "-c:a", "aac", "-b:a", "192k", str(normalized)], capture_output=True, timeout=600)
                if result.returncode:
                    raise ValueError("音频转换失败")
                path = normalized
                return library.add(path, Path(urlsplit(url).path).name or "网络音乐", source=source)
        if source == "youtube":
            url = youtube_video_url(url)
            if not url:
                raise ValueError("请输入单条 YouTube 视频链接")
        else:
            url = resolve_share_url(url)
            parsed = urlsplit(url)
            import re
            from urllib.parse import parse_qs
            song = re.search(r"/(?:songDetail|song)/([\w]+)", parsed.path)
            mid = song.group(1) if song else parse_qs(parsed.query).get("songmid", [None])[0]
            if not mid or not (parsed.hostname == "y.qq.com" or parsed.hostname.endswith(".y.qq.com")):
                raise ValueError("请提供 QQ 音乐单曲详情或分享链接，暂不支持歌单")
            url = "https://y.qq.com/n/ryqq/songDetail/" + mid
        options = {"quiet": True, "noplaylist": True, "format": "bestaudio/best", "max_filesize": MAX_AUDIO_SIZE,
            "outtmpl": str(folder / "music.%(ext)s"), "socket_timeout": 30,
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}],
            "progress_hooks": [lambda event: progress(phase="正在下载音乐", progress=round(event.get("downloaded_bytes", 0) * 100 / event["total_bytes"], 1) if event.get("total_bytes") else None)]}
        if source == "youtube":
            from myUtils.youtube_downloader import build_ytdlp_options
            cookie = services.get_youtube_cookie_path()
            options = build_ytdlp_options(services.get_system_setting("download_proxy", "").strip() or None,
                str(cookie) if cookie else None, **options)
        else:
            cookie = library.home / "cookiesFile" / "system" / "qqmusic.txt"
            if cookie.is_file():
                options["cookiefile"] = str(cookie)
            options["proxy"] = ""
        try:
            from contextlib import nullcontext
            if source == "youtube" and options.get("cookiefile"):
                from myUtils.youtube_downloader import ytdlp_cookie_copy
                cookie_context = ytdlp_cookie_copy(options["cookiefile"])
            else:
                cookie_context = nullcontext(None)
            with cookie_context as temporary_cookie:
                if temporary_cookie:
                    options["cookiefile"] = temporary_cookie
                with YoutubeDL(options) as downloader:
                    metadata = downloader.extract_info(url, download=False)
                    if not metadata or metadata.get("entries"):
                        raise ValueError("暂不支持歌单或专辑")
                    is_preview = bool(metadata.get("is_preview") or metadata.get("availability") == "preview")
                    if is_preview and not payload.get("allow_preview"):
                        raise ValueError("平台仅提供试听片段；如需导入请勾选“允许导入试听片段”")
                    downloader.process_info(metadata)
        except ValueError:
            raise
        except Exception:
            raise ValueError("音乐下载失败，请检查链接、登录状态和账号的下载权限") from None
        paths = list(folder.glob("*.m4a"))
        if not paths:
            raise ValueError("未获得可用音频；请检查账号下载权限或导入本地音乐")
        path = paths[0]
        actual = probe_media(path)["duration"]
        expected = metadata.get("duration") or actual
        is_preview = is_preview or actual + 5 < expected
        if is_preview and not payload.get("allow_preview"):
            raise ValueError("下载内容为试听片段，未导入；可明确允许试听片段后重试")
        return library.add(path, metadata.get("title") or "网络音乐", source=source,
            artist=metadata.get("artist") or metadata.get("uploader") or "", is_preview=is_preview)


def register_audio_routes(app, home, store, lock, services, material_path, queue):
    from fastapi import File, UploadFile, Query
    from fastapi.responses import FileResponse, Response
    from sau_web import schemas

    def library():
        return AudioLibrary(home, store)

    @app.get("/api/v2/audio")
    def list_audio(q: str = "", source: Literal["", "local", "direct", "youtube", "qqmusic"] = "",
                   page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100)):
        with store.connect() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM audio_assets ORDER BY id DESC")]
        if q:
            rows = [row for row in rows if q.casefold() in (row["name"] + " " + row["artist"]).casefold()]
        if source:
            rows = [row for row in rows if row["source"] == source]
        return {"items": [{k: v for k, v in row.items() if k != "file_path"} for row in rows[(page-1)*page_size:page*page_size]],
            "total": len(rows), "page": page, "page_size": page_size}

    @app.post("/api/v2/audio", status_code=201)
    def upload_audio(files: list[UploadFile] = File(...)):
        from tempfile import TemporaryDirectory
        resource = library()
        if not 1 <= len(files) <= 100:
            raise ValueError("每次请选择 1 至 100 个音乐文件")
        results = []
        with TemporaryDirectory(prefix="audio-upload-", dir=home / "runtime") as directory:
            for file in files:
                name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
                suffix = Path(name).suffix.lower()
                if suffix not in AUDIO_EXTENSIONS:
                    raise ValueError("不支持的音乐格式：" + name)
                path = Path(directory) / (uuid.uuid4().hex + suffix)
                total = 0
                with path.open("wb") as output:
                    while chunk := file.file.read(1024 * 1024):
                        total += len(chunk)
                        if total > MAX_AUDIO_SIZE:
                            raise ValueError("音乐文件不能超过 500 MB")
                        output.write(chunk)
                if suffix == ".mp4":
                    path = _extract_mp4_audio(path)
                results.append(resource.add(path, Path(name).stem))
        return [{k: v for k, v in row.items() if k != "file_path"} for row in results]

    @app.post("/api/v2/audio/imports", response_model=schemas.TaskCreated, status_code=202)
    def import_audio(body: schemas.AudioImport):
        public_url(body.url)
        return queue("audio_import", "导入音乐", body.model_dump())

    @app.get("/api/v2/audio/{audio_id}/stream")
    def audio_stream(audio_id: int):
        resource = library()
        asset = resource.get(audio_id)
        return FileResponse(resource.path(asset), filename=asset["name"] + Path(asset["file_path"]).suffix,
            content_disposition_type="inline")

    @app.get("/api/v2/audio/{audio_id}")
    def get_audio(audio_id: int):
        return {k: v for k, v in library().get(audio_id).items() if k != "file_path"}

    @app.patch("/api/v2/audio/{audio_id}")
    def rename_audio(audio_id: int, body: schemas.AudioRename):
        library().get(audio_id)
        with lock, store.connect() as conn:
            conn.execute("UPDATE audio_assets SET name=? WHERE id=?", (body.name, audio_id))
        store.event(None, "audio", {})
        return {"id": audio_id, "name": body.name}

    @app.delete("/api/v2/audio/{audio_id}", status_code=204)
    def delete_audio(audio_id: int):
        with lock:
            library().remove(audio_id)
        return Response(status_code=204)

    @app.post("/api/v2/audio-previews", response_model=schemas.TaskCreated, status_code=202)
    def audio_preview(body: schemas.AudioPreviewInput):
        with lock:
            from sau_core.logos import LogoLibrary
            row, path = material_path(body.material_id)
            edit = library().validate_edit(body.audio_edit.model_dump())
            payload = {"material_id": body.material_id, "audio_edit": edit, "audio_preview": True,
                "config": LogoLibrary(home).validate_config(services().normalize_video_processing_config(body.processing_config if body.processing_config is not None else services().get_video_processing_settings())) if body.preprocess else None}
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
            payload["cache_key"] = digest
            for task in store.list(kind="preview", limit=10000):
                if task["payload"].get("cache_key") == digest and task["status"] in {"queued", "running", "succeeded"}:
                    target = home / "runtime" / "audio-previews" / (digest + ".mp4")
                    if task["status"] != "succeeded" or target.is_file():
                        return {"id": task["id"]}
            return queue("preview", "配乐试听 · " + row["filename"], payload, material_id=row["id"])

    @app.get("/api/v2/audio-previews/{task_id}/video")
    def preview_video(task_id: str):
        task = store.get(task_id)
        key = task["payload"].get("cache_key", "")
        if task["status"] != "succeeded" or not task["payload"].get("audio_preview") or len(key) != 24 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("试听尚未生成")
        return FileResponse(home / "runtime" / "audio-previews" / (key + ".mp4"), media_type="video/mp4")

    @app.get("/api/v2/settings/qqmusic-cookie")
    def qq_status():
        path = home / "cookiesFile" / "system" / "qqmusic.txt"
        configured = path.is_file()
        status = "未导入"
        if configured:
            from yt_dlp.cookies import YoutubeDLCookieJar
            jar = YoutubeDLCookieJar(str(path))
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
                status = "已导入，下载时校验"
                select_credentials(jar)
            except (ValueError, OSError):
                status = "登录凭据无效，请重新导入"
        return {"configured": configured, "status": status}

    @app.post("/api/v2/settings/qqmusic-cookie/browser")
    def qq_import(body: schemas.BrowserCookieImport):
        with lock:
            save_qq_cookies(home, body.cookies)
        return qq_status()

    @app.delete("/api/v2/settings/qqmusic-cookie", status_code=204)
    def qq_clear():
        with lock:
            (home / "cookiesFile" / "system" / "qqmusic.txt").unlink(missing_ok=True)
        return Response(status_code=204)
