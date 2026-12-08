"""Authenticated YouTube playback prepared on the backend, never in an iframe."""
import hashlib
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from fastapi.responses import FileResponse

from sau_web import schemas
from sau_web.youtube_urls import youtube_video_url


def preview_path(home, task):
    payload = task['payload']
    task_id = task['id']
    url = youtube_video_url(payload.get('url', ''))
    if (task['kind'] != 'preview' or not payload.get('favorite_preview') or not url
            or payload.get('cache_key') != hashlib.sha256(url.encode()).hexdigest()
            or len(task_id) != 32 or any(c not in '0123456789abcdef' for c in task_id)):
        raise ValueError('收藏预览任务无效')
    return Path(home) / 'runtime' / 'favorite-previews' / (task_id + '.mp4')


def prepare_favorite_preview(home, task, services, update):
    target = preview_path(home, task)
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('未找到 FFmpeg，无法准备收藏预览')
    target.parent.mkdir(parents=True, exist_ok=True)
    last_progress = 0.0

    def progress(event):
        nonlocal last_progress
        stamp = time.monotonic()
        if stamp - last_progress < .75:
            return
        last_progress = stamp
        total = event.get('total_bytes') or event.get('total_bytes_estimate')
        percent = min(90, 90 * event.get('downloaded_bytes', 0) / total) if total else None
        update(phase='正在准备收藏视频', progress=percent)

    phase = 'download'
    try:
        # Read current credentials at execution time; never store them in a task,
        # URL, API response, frontend state or embedded player.
        cookie = services.get_youtube_cookie_path()
        proxy = services.get_system_setting('download_proxy', '').strip() or None
        update(phase='正在准备收藏视频', progress=None)
        with TemporaryDirectory(prefix='prepare-', dir=target.parent) as temporary:
            source, _ = services.download_video(
                task['payload']['url'], Path(temporary), 'source', progress_callback=progress,
                proxy=proxy, cookiefile=str(cookie) if cookie else None, download_subtitles=False,
                format_selector=('best[height<=720][ext=mp4]/'
                    'bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/'
                    'bestvideo[height<=720]+bestaudio/best[height<=720]/bestvideo+bestaudio/best'),
            )
            rendered = Path(temporary) / 'playable.mp4'
            phase = 'convert'
            update(phase='正在生成可播放预览', progress=95)
            subprocess.run([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-i', str(source),
                '-map', '0:v:0', '-map', '0:a:0?', '-vf', "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '25', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(rendered),
            ], capture_output=True, check=True, timeout=1800)
            if not rendered.is_file() or rendered.stat().st_size == 0:
                raise RuntimeError('预览未生成')
            rendered.replace(target)
    except Exception:
        # Upstream errors may include signed media URLs or request diagnostics.
        message = ('收藏预览兼容转换失败，请检查 FFmpeg 或打开原网页观看' if phase == 'convert'
            else '收藏预览准备失败，请在设置中检查 YouTube 登录凭据和下载代理后重试；也可打开原网页观看')
        raise RuntimeError(message) from None
    update(status='succeeded', phase='收藏预览已就绪', progress=100, result={'favoritePreview': True})


def register_favorite_preview_routes(app, home, store, lock):
    @app.post('/api/v2/favorites/{favorite_id}/preview', response_model=schemas.TaskCreated, status_code=202)
    def preview(favorite_id: int, body: schemas.FavoritePreviewInput):
        with lock:
            with store.connect() as conn:
                row = conn.execute('SELECT * FROM video_favorites WHERE id=?', (favorite_id,)).fetchone()
            if not row:
                raise KeyError('收藏不存在')
            url = youtube_video_url(row['url']) if row['source'] == 'youtube' else None
            if not url:
                raise ValueError('此收藏请使用平台播放器或打开原网页观看')
            key = hashlib.sha256(url.encode()).hexdigest()
            for task in store.list(kind='preview', limit=10000):
                if task['payload'].get('favorite_preview') and task['payload'].get('cache_key') == key:
                    if task['status'] in {'queued', 'running'}:
                        return {'id': task['id']}
                    if not body.refresh and task['status'] == 'succeeded' and preview_path(home, task).is_file():
                        return {'id': task['id']}
            task_id = store.create('preview', '收藏预览 · ' + (row['title'] or url),
                {'favorite_preview': True, 'url': url, 'cache_key': key})
            return {'id': task_id}

    @app.get('/api/v2/favorite-previews/{task_id}/video')
    def video(task_id: str):
        task = store.get(task_id)
        path = preview_path(home, task)
        if task['status'] != 'succeeded' or not path.is_file():
            raise HTTPException(404, '收藏预览尚未准备完成，请重试')
        return FileResponse(path, media_type='video/mp4')
