"""Offline fixed-overlay estimation and incremental YouTube channel enumeration."""

from __future__ import annotations

import re
from contextlib import contextmanager

from sau_web.agent_models import Subscription
from sau_web.youtube_urls import youtube_video_url


@contextmanager
def youtube(services, **extra):
    from myUtils.youtube_downloader import (
        YoutubeDL,
        build_ytdlp_options,
        ytdlp_cookie_copy,
    )

    cookie = services.get_youtube_cookie_path()
    with ytdlp_cookie_copy(str(cookie) if cookie else None) as temporary:
        options = build_ytdlp_options(
            services.get_system_setting("download_proxy", "").strip() or None,
            cookiefile=temporary,
            quiet=True,
            skip_download=True,
            socket_timeout=20,
            **extra,
        )
        with YoutubeDL(options) as client:
            yield client


def scan(services, payload):
    """Keep a head per tab. On a gap, page until the last known head is reached."""
    from yt_dlp.utils import DownloadError

    rule = Subscription.model_validate(payload["config"])
    cursor = payload.get("cursor") or {}
    history = payload.get("history", False)
    result, heads = {}, {}
    inspected = set()
    initial = not history and payload.get("cursor") is None
    baseline = {}
    feeds = ["videos", "shorts"] if rule.feed == "both" else [rule.feed]
    for feed in feeds:
        previous = cursor.get(feed, [])
        limit = 100 if history else (500 if previous else 20)
        try:
            with youtube(services, extract_flat="in_playlist", playlistend=limit) as client:
                info = client.extract_info(rule.url + "/" + feed, download=False)
        except DownloadError as exc:
            if "does not have a" in str(exc) and "tab" in str(exc) and len(feeds) == 2:
                continue
            raise ValueError("读取频道失败，请检查频道、代理和 YouTube 登录状态") from None
        entries = (info or {}).get("entries")
        if entries is None:
            raise ValueError("频道列表不可用，已保留上次位置")
        ids, seen = [], False
        for item in entries:
            if not item:
                continue
            key = item.get("id", "")
            url = youtube_video_url("https://youtu.be/" + key)
            if not url:
                continue
            ids.append(key)
            inspected.add(key)
            if key in previous:
                seen = True
            if initial:
                baseline[url] = {"url": url, "title": (item.get("title") or key)[:500], "outcome": "baseline"}
            elif (history or not seen) and item.get("live_status") not in {"is_live", "is_upcoming", "post_live"}:
                result[url] = {"url": url, "title": (item.get("title") or key)[:500]}
        if previous and not seen and not history and len(ids) >= limit:
            raise ValueError("更新跨度超过扫描窗口，请手动补采历史")
        heads[feed] = ids[:20] or previous
    if not heads:
        raise ValueError("频道没有可用的视频列表")
    data = {"cursor": heads, "items": list(result.values()), "inspected": len(inspected)}
    if initial:
        data["baseline"] = list(baseline.values())
    return data


def score(services, payload, rate):
    from yt_dlp.utils import DownloadError

    rule = Subscription.model_validate(payload["config"])
    with youtube(services, noplaylist=True) as client:
        try:
            meta = client.extract_info(payload["video"], download=False)
        except DownloadError:
            raise ValueError("无法读取视频详情，请检查登录状态或重试") from None
    title = (meta.get("title") or "")[:500]
    desc = (meta.get("description") or "")[:1500]
    thumbnail = (meta.get("thumbnail") or "")[:2000]
    chapters = [
        {"title": str(item.get("title") or "")[:120], "start_time": item.get("start_time"), "end_time": item.get("end_time")}
        for item in (meta.get("chapters") or [])[:20]
        if isinstance(item, dict)
    ]
    seconds = meta.get("duration") or 0
    result = {"title": title, "description": desc, "duration": seconds, "thumbnail": thumbnail, "chapters": chapters}
    excludes = [s.strip().casefold() for s in re.split("[,，\n]", rule.exclude) if s.strip()]
    if (
        meta.get("live_status") in {"is_live", "is_upcoming", "post_live", "was_live"}
        or not rule.min_seconds <= seconds <= rule.max_seconds
        or any(s in title.casefold() for s in excludes)
    ):
        return dict(result, score=0, reason="直播、时长或标题排除条件不符")
    return {**result, **rate(dict(result, topic=rule.topic, exclude=rule.exclude))}


def model_media_context(path, subtitle_path=None, samples=6):
    """Return compact local evidence for model prompts without sending video bytes."""
    import hashlib
    from pathlib import Path

    context = {"frames": [], "subtitle": ""}
    if subtitle_path:
        try:
            context["subtitle"] = Path(subtitle_path).read_text(encoding="utf-8", errors="ignore")[:12000]
        except OSError:
            pass
    try:
        import cv2

        cap = cv2.VideoCapture(str(path))
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        for index in __import__("numpy").unique(__import__("numpy").linspace(0, max(0, count - 1), samples, dtype=int)):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = cap.read()
            if not ok:
                continue
            small = cv2.resize(frame, (160, 90))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            context["frames"].append({
                "time": round(index / fps, 2) if fps else 0,
                "sha256": hashlib.sha256(small.tobytes()).hexdigest()[:16],
                "brightness": round(float(gray.mean()), 1),
                "detail": round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1),
            })
        cap.release()
    except Exception:
        pass
    return context


def suggest_cover(path):
    """Pick a sharp, adequately exposed frame without sending images to the model."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        if frames < 2 or not fps > 0:
            return None
        choices = []
        for fraction in (0.08, 0.18, 0.32, 0.45, 0.56, 0.72, 0.86):
            index = int(frames * fraction)
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2GRAY)
            exposure = 1 - abs(float(gray.mean()) - 128) / 128
            detail = cv2.Laplacian(gray, cv2.CV_64F).var()
            choices.append((detail * exposure, round(index / fps, 3)))
        return max(choices)[1] if choices else None
    except (cv2.error, ValueError, OverflowError):
        return None
    finally:
        cap.release()


def detect(path, prior=None):
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        for index in np.unique(np.linspace(0, max(0, n - 1), 18, dtype=int)):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = cap.read()
            if ok:
                h, w = frame.shape[:2]
                scale = min(1, 800 / max(w, h))
                frames.append(
                    cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (round(w * scale), round(h * scale)))
                )
    finally:
        cap.release()
    if not frames:
        raise ValueError("无法读取视频帧，请检查视频格式")
    return estimate(frames, prior)


def estimate(frames, prior=None):
    import cv2
    import numpy as np

    h, w = frames[0].shape
    edges = np.mean([cv2.Canny(f, 70, 155) > 0 for f in frames], axis=0)
    mask = (edges >= 0.72).astype("uint8")
    closed = cv2.dilate(mask, np.ones((max(3, h // 80), max(5, w // 50)), np.uint8))
    contours = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    change = np.std(frames, axis=0)
    boxes = []
    for c in contours:
        x, y, a, b = cv2.boundingRect(c)
        if not (0.025 * w <= a <= 0.32 * w and 0.014 * h <= b <= 0.16 * h):
            continue
        if not ((x + a < 0.40 * w or x > 0.60 * w) and (y + b < 0.25 * h or y > 0.75 * h)):
            continue
        block = edges[y : y + b, x : x + a]
        stable = block[block >= 0.72]
        if stable.size < max(24, 0.04 * a * b):
            continue
        around = change[max(0, y - b) : y + 2 * b, max(0, x - a // 2) : x + a + a // 2]
        motion = float(np.mean(around > 14))
        confidence = float(stable.mean()) * min(1, motion / 0.48) * min(1, len(frames) / 12)
        region = {"x": 100 * x / w, "y": 100 * y / h, "width": 100 * a / w, "height": 100 * b / h}
        match = any(all(abs(r[k] - v) < 2 for k, v in region.items()) for r in prior or [])
        boxes.append(dict(region, confidence=round(min(1.0, confidence + (0.03 if match else 0)), 3)))
    boxes.sort(key=lambda r: -r["confidence"])
    return {"regions": boxes[:8], "requires_review": len(boxes) != 1 or boxes[0]["confidence"] < 0.90}
