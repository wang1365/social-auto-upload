import json
import math
import random
import re
import shutil
import subprocess
from pathlib import Path


DEFAULT_VIDEO_PROCESSING_CONFIG = {
    "autoProcess": True,
    "trimEnabled": True,
    "trimMode": "random",
    "trimHeadSeconds": 0.0,
    "trimTailSeconds": 0.0,
    "trimHeadMin": 0.3,
    "trimHeadMax": 1.2,
    "trimTailMin": 0.3,
    "trimTailMax": 1.2,
    "speedEnabled": True,
    "speedMin": 0.97,
    "speedMax": 1.03,
    "cropEnabled": True,
    "cropPercentMin": 1.0,
    "cropPercentMax": 3.0,
    "pinkFilterEnabled": True,
    "pinkFilterStrength": 0.12,
    "lightSweep": True,
    "frameDropEnabled": True,
    "frameDropStrength": 0.02,
    "edgeGuardEnabled": True,
    "edgeGuardPixels": 8,
    "maxConcurrent": 4,
    "hardwareMode": "cpu",
    "watermarkEnabled": False,
    "watermarkRegions": [],
    "logoEnabled": False,
    "logoOverlay": None,
    # 字幕属于额外的重处理步骤，默认关闭；用户明确开启后才执行语音识别和烧录。
    "subtitleEnabled": False,
    "subtitleLanguage": "en",
    "subtitleModel": "base.en",
    "subtitleDisplayMode": "chinese",
    "subtitleTranslationStyle": "game",
    "subtitleFontName": "Arial",
    "subtitleFontSize": 18,
    "subtitlePrimaryColor": "#FFFFFF",
    "subtitleOutlineColor": "#000000",
    "subtitleOutlineWidth": 2,
    "subtitleMarginV": 42,
}


def coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "on", "yes"}:
            return True
        if normalized in {"0", "false", "off", "no"}:
            return False
    if value is None:
        return default
    return bool(value)


def clamp_number(value, default, minimum, maximum):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def clamp_int(value, default, minimum, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _trim_seconds(value):
    if value is None or value == "":
        return 0.0
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("裁剪秒数必须是非负数") from None
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("裁剪秒数必须是非负数")
    return round(seconds, 3)


def normalize_video_processing_config(payload=None):
    payload = payload or {}
    defaults = DEFAULT_VIDEO_PROCESSING_CONFIG
    legacy_trim_enabled = None
    if "enableTrimHead" in payload or "enableTrimTail" in payload:
        legacy_trim_enabled = coerce_bool(payload.get("enableTrimHead"), False) or coerce_bool(
            payload.get("enableTrimTail"), False
        )
    config = {
        "autoProcess": coerce_bool(payload.get("autoProcess"), defaults["autoProcess"]),
        "trimEnabled": coerce_bool(payload.get("trimEnabled", legacy_trim_enabled), defaults["trimEnabled"]),
        "trimMode": "fixed" if payload.get("trimMode") == "fixed" else "random",
        "trimHeadSeconds": _trim_seconds(payload.get("trimHeadSeconds")),
        "trimTailSeconds": _trim_seconds(payload.get("trimTailSeconds")),
        "trimHeadMin": clamp_number(payload.get("trimHeadMin"), defaults["trimHeadMin"], 0, 10),
        "trimHeadMax": clamp_number(payload.get("trimHeadMax"), defaults["trimHeadMax"], 0, 10),
        "trimTailMin": clamp_number(payload.get("trimTailMin"), defaults["trimTailMin"], 0, 10),
        "trimTailMax": clamp_number(payload.get("trimTailMax"), defaults["trimTailMax"], 0, 10),
        "speedEnabled": coerce_bool(payload.get("speedEnabled", payload.get("enableSpeed")), defaults["speedEnabled"]),
        "speedMin": clamp_number(payload.get("speedMin"), defaults["speedMin"], 0.5, 2),
        "speedMax": clamp_number(payload.get("speedMax"), defaults["speedMax"], 0.5, 2),
        "cropEnabled": coerce_bool(payload.get("cropEnabled", payload.get("enableCrop")), defaults["cropEnabled"]),
        "cropPercentMin": clamp_number(payload.get("cropPercentMin"), defaults["cropPercentMin"], 0, 10),
        "cropPercentMax": clamp_number(payload.get("cropPercentMax"), defaults["cropPercentMax"], 0, 10),
        "pinkFilterEnabled": coerce_bool(payload.get("pinkFilterEnabled"), defaults["pinkFilterEnabled"]),
        "pinkFilterStrength": clamp_number(
            payload.get("pinkFilterStrength"), defaults["pinkFilterStrength"], 0, 1
        ),
        "lightSweep": coerce_bool(payload.get("lightSweep"), defaults["lightSweep"]),
        "frameDropEnabled": coerce_bool(payload.get("frameDropEnabled"), defaults["frameDropEnabled"]),
        "frameDropStrength": clamp_number(
            payload.get("frameDropStrength"), defaults["frameDropStrength"], 0, 0.2
        ),
        "edgeGuardEnabled": coerce_bool(payload.get("edgeGuardEnabled"), defaults["edgeGuardEnabled"]),
        "edgeGuardPixels": clamp_int(payload.get("edgeGuardPixels"), defaults["edgeGuardPixels"], 0, 32),
        "maxConcurrent": clamp_int(payload.get("maxConcurrent"), defaults["maxConcurrent"], 1, 8),
        "hardwareMode": payload.get("hardwareMode") if payload.get("hardwareMode") in {"cpu", "gpu"} else "cpu",
        "watermarkEnabled": coerce_bool(payload.get("watermarkEnabled"), False),
        "watermarkRegions": normalize_watermark_regions(payload.get("watermarkRegions", [])),
        "logoEnabled": coerce_bool(payload.get("logoEnabled"), False),
        "logoOverlay": normalize_logo_overlay(payload.get("logoOverlay")),
        "subtitleEnabled": coerce_bool(payload.get("subtitleEnabled"), defaults["subtitleEnabled"]),
        "subtitleLanguage": str(payload.get("subtitleLanguage") or defaults["subtitleLanguage"]).strip().lower(),
        "subtitleModel": str(payload.get("subtitleModel") or defaults["subtitleModel"]).strip(),
        "subtitleDisplayMode": str(payload.get("subtitleDisplayMode") or defaults["subtitleDisplayMode"]).strip().lower(),
        "subtitleTranslationStyle": str(payload.get("subtitleTranslationStyle") or defaults["subtitleTranslationStyle"]).strip().lower(),
        "subtitleFontName": str(payload.get("subtitleFontName") or defaults["subtitleFontName"]).strip()[:80],
        "subtitleFontSize": clamp_int(payload.get("subtitleFontSize"), defaults["subtitleFontSize"], 10, 72),
        "subtitlePrimaryColor": str(payload.get("subtitlePrimaryColor") or defaults["subtitlePrimaryColor"]).strip(),
        "subtitleOutlineColor": str(payload.get("subtitleOutlineColor") or defaults["subtitleOutlineColor"]).strip(),
        "subtitleOutlineWidth": clamp_int(payload.get("subtitleOutlineWidth"), defaults["subtitleOutlineWidth"], 0, 8),
        "subtitleMarginV": clamp_int(payload.get("subtitleMarginV"), defaults["subtitleMarginV"], 0, 240),
    }
    if config["subtitleLanguage"] not in {"auto", "en", "zh"}:
        config["subtitleLanguage"] = defaults["subtitleLanguage"]
    if config["subtitleModel"] not in {"tiny.en", "base.en", "small.en", "medium.en"}:
        config["subtitleModel"] = defaults["subtitleModel"]
    if config["subtitleDisplayMode"] not in {"english", "chinese", "bilingual"}:
        config["subtitleDisplayMode"] = defaults["subtitleDisplayMode"]
    if config["subtitleTranslationStyle"] not in {"game", "literal"}:
        config["subtitleTranslationStyle"] = defaults["subtitleTranslationStyle"]
    color_pattern = re.compile(r"^#[0-9a-fA-F]{6}$")
    for color_key in ("subtitlePrimaryColor", "subtitleOutlineColor"):
        if not color_pattern.fullmatch(config[color_key]):
            config[color_key] = defaults[color_key]
    if config["watermarkEnabled"] and not config["watermarkRegions"]:
        raise ValueError("请先添加需要去除的水印区域")
    if config["logoEnabled"] and not config["logoOverlay"]:
        raise ValueError("请先选择 Logo 水印")

    for lower_key, upper_key in [
        ("trimHeadMin", "trimHeadMax"),
        ("trimTailMin", "trimTailMax"),
        ("speedMin", "speedMax"),
        ("cropPercentMin", "cropPercentMax"),
    ]:
        if config[lower_key] > config[upper_key]:
            config[lower_key], config[upper_key] = config[upper_key], config[lower_key]

    return config


def normalize_logo_overlay(overlay):
    if overlay is None:
        return None
    if not isinstance(overlay, dict) or not re.fullmatch(r'[0-9a-f]{32}', str(overlay.get('assetId', ''))):
        raise ValueError('请选择有效的 Logo 水印')
    normalized = {'assetId': overlay['assetId']}
    for key, default, minimum, maximum in [('x', 3, 0, 100), ('y', 3, 0, 100),
            ('width', 22, 2, 100), ('opacity', 85, 0, 100)]:
        try:
            value = float(overlay.get(key, default))
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Logo 位置、大小和透明度必须为有效数字') from None
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError('Logo 位置、大小或透明度超出范围')
        normalized[key] = round(value, 4)
    return normalized


def logo_geometry(overlay, video_width, video_height, image_width, image_height):
    width = max(1, min(round(video_width * overlay['width'] / 100), video_width))
    height = max(1, round(width * image_height / image_width))
    if height > video_height:
        height = video_height
        width = max(1, round(height * image_width / image_height))
    x = min(round(video_width * overlay['x'] / 100), video_width - width)
    y = min(round(video_height * overlay['y'] / 100), video_height - height)
    return width, height, max(0, x), max(0, y)


def normalize_watermark_regions(regions):
    if not isinstance(regions, list) or len(regions) > 8:
        raise ValueError("去水印区域必须为列表，最多支持 8 个区域")
    normalized = []
    for region in regions:
        try:
            values = {key: float(region[key]) for key in ("x", "y", "width", "height")}
        except (TypeError, ValueError, KeyError, OverflowError):
            raise ValueError("水印区域的位置和大小必须是有效数字") from None
        if (not all(math.isfinite(value) for value in values.values())
                or not 0 <= values["x"] < 100 or not 0 <= values["y"] < 100
                or values["width"] <= 0 or values["height"] <= 0
                or values["x"] + values["width"] > 100.000001
                or values["y"] + values["height"] > 100.000001):
            raise ValueError("水印区域必须位于画面内，宽高须大于 0（单位：%）")
        normalized.append({key: round(value, 4) for key, value in values.items()})
    return normalized


def load_video_processing_config(raw_value):
    if not raw_value:
        return normalize_video_processing_config()
    try:
        payload = json.loads(raw_value)
    except (TypeError, ValueError):
        payload = {}
    return normalize_video_processing_config(payload)


def probe_video(video_path: Path):
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise RuntimeError("ffprobe is required for video processing")

    command = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,width,height:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise RuntimeError(f"ffprobe failed: {stderr[:400]}")

    try:
        payload = json.loads(result.stdout or "{}")
        duration = float(payload.get("format", {}).get("duration") or 0)
        streams = payload.get("streams") or []
        video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
        has_audio = any(stream.get("codec_type") == "audio" for stream in streams)
        width = int(video_stream.get("width") or 0)
        height = int(video_stream.get("height") or 0)
    except (TypeError, ValueError, IndexError):
        duration, width, height, has_audio = 0, 0, 0, False

    if duration <= 0:
        raise RuntimeError("Unable to read video duration")
    return {"duration": duration, "width": width, "height": height, "has_audio": has_audio}


def build_video_filter(config, rng, width=None, height=None):
    crop_percent = rng.uniform(config["cropPercentMin"], config["cropPercentMax"]) / 100
    speed = rng.uniform(config["speedMin"], config["speedMax"]) if config.get("speedEnabled", True) else 1
    pink = config["pinkFilterStrength"] if config.get("pinkFilterEnabled", True) else 0
    output_width = width if width and width % 2 == 0 else "trunc(iw/2)*2"
    output_height = height if height and height % 2 == 0 else "trunc(ih/2)*2"
    edge_guard = int(config.get("edgeGuardPixels") or 0) if config.get("edgeGuardEnabled", True) else 0
    filters = []
    # Regions refer to the original picture, before crop/scale changes its coordinates.
    if config.get("watermarkEnabled"):
        if not width or not height or width < 4 or height < 4:
            raise ValueError("无法读取视频尺寸，不能执行去水印")
        for region in config["watermarkRegions"]:
            # delogo needs a one-pixel surrounding border to interpolate from.
            x = max(1, min(width - 3, math.floor(width * region["x"] / 100)))
            y = max(1, min(height - 3, math.floor(height * region["y"] / 100)))
            right = max(x + 1, min(width - 1, math.ceil(width * (region["x"] + region["width"]) / 100)))
            bottom = max(y + 1, min(height - 1, math.ceil(height * (region["y"] + region["height"]) / 100)))
            filters.append(f"delogo=x={x}:y={y}:w={right - x}:h={bottom - y}:show=0")
    if config.get("cropEnabled", True):
        filters.extend([
            f"crop=trunc(iw*{1 - crop_percent * 2:.6f}/2)*2:trunc(ih*{1 - crop_percent * 2:.6f}/2)*2:(iw-ow)/2:(ih-oh)/2",
            f"scale={output_width}:{output_height}:flags=bicubic",
        ])
    if edge_guard > 0:
        filters.extend([
            f"crop=iw-{edge_guard * 2}:ih:{edge_guard}:0",
            f"scale={output_width}:{output_height}:flags=bicubic",
        ])
    if config.get("speedEnabled", True):
        filters.append(f"setpts={1 / speed:.6f}*PTS")
    if pink > 0:
        filters.append(
            "colorchannelmixer="
            f"rr={1 + pink * 0.22:.4f}:"
            f"gg={max(0, 1 - pink * 0.08):.4f}:"
            f"bb={1 + pink * 0.12:.4f}:"
            f"rg={pink * 0.04:.4f}:"
            f"br={pink * 0.03:.4f}"
        )
    if config["lightSweep"]:
        filters.append(
            "drawbox=x='mod(t*180,w+240)-240':y=0:w=120:h=ih:color=white@0.08:t=fill"
        )
    if config.get("frameDropEnabled", True) and config["frameDropStrength"] > 0:
        filters.append("fps=fps=30")
    if not filters:
        filters.append("format=yuv420p")
    return ",".join(filters), speed


def output_has_video(output_path: Path) -> bool:
    try:
        metadata = probe_video(output_path)
    except Exception:
        return False
    return metadata["width"] > 0 and metadata["height"] > 0


def validate_fixed_trim(config, duration):
    if config["trimEnabled"] and config["trimMode"] == "fixed":
        remaining = duration - config["trimHeadSeconds"] - config["trimTailSeconds"]
        if round(remaining, 3) <= 0:
            raise ValueError(f"片头和片尾删除的总时长必须小于视频时长（{duration:g} 秒）")


def process_video(input_path: Path, output_path: Path, config, seed=None, progress_callback=None, max_duration=None, logo_path=None):
    if not input_path.exists():
        raise FileNotFoundError(f"video file not found: {input_path}")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required for video processing")

    normalized_config = normalize_video_processing_config(config)
    rng = random.Random(seed)
    metadata = probe_video(input_path)
    head_trim = tail_trim = 0
    if normalized_config["trimEnabled"] and normalized_config["trimMode"] == "fixed":
        validate_fixed_trim(normalized_config, metadata["duration"])
        head_trim = normalized_config["trimHeadSeconds"]
        tail_trim = normalized_config["trimTailSeconds"]
    elif normalized_config["trimEnabled"]:
        head_trim = rng.uniform(normalized_config["trimHeadMin"], normalized_config["trimHeadMax"])
        tail_trim = rng.uniform(normalized_config["trimTailMin"], normalized_config["trimTailMax"])
        # Only random trims may be scaled down to protect short clips.
        max_total_trim = max(0, metadata["duration"] - 1)
        if head_trim + tail_trim > max_total_trim:
            ratio = max_total_trim / (head_trim + tail_trim)
            head_trim *= ratio
            tail_trim *= ratio
    output_duration = metadata["duration"] - head_trim - tail_trim
    video_filter, speed = build_video_filter(
        normalized_config,
        rng,
        metadata.get("width"),
        metadata.get("height"),
    )
    if max_duration is not None:
        output_duration = min(output_duration, max_duration * speed)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    encoder = "h264_nvenc" if normalized_config["hardwareMode"] == "gpu" and shutil.which("nvidia-smi") else "libx264"
    command = [
        ffmpeg_bin,
        "-y",
        "-ss",
        f"{head_trim:.3f}",
        "-t",
        f"{output_duration:.3f}",
        "-i",
        str(input_path),
    ]
    if normalized_config['logoEnabled']:
        import cv2
        import numpy as np
        if logo_path is None or not Path(logo_path).is_file():
            raise ValueError('Logo 图片不存在，请重新选择')
        pixels = cv2.imdecode(np.fromfile(logo_path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if pixels is None:
            raise ValueError('Logo 图片无法读取')
        overlay = normalized_config['logoOverlay']
        logo_width, logo_height, x, y = logo_geometry(overlay, metadata['width'], metadata['height'], pixels.shape[1], pixels.shape[0])
        # Overlay last, so crop/filter changes do not move or tint the Logo.
        graph = (f'[0:v]{video_filter},setsar=1[base];'
            f'[1:v]scale={logo_width}:{logo_height},format=rgba,colorchannelmixer=aa={overlay["opacity"] / 100:.6f}[logo];'
            f'[base][logo]overlay=x={x}:y={y}:eof_action=repeat:format=auto,format=yuv420p[visual]')
        command.extend(['-i', str(logo_path), '-filter_complex', graph, '-map', '[visual]', '-map', '0:a?'])
    else:
        command.extend([
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-vf",
            video_filter,
        ])
    command.extend([
        "-c:v",
        encoder,
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
    ])
    if metadata["has_audio"]:
        if normalized_config.get("speedEnabled", True) and abs(speed - 1) > 0.001:
            command.extend(["-filter:a", f"atempo={speed:.6f}"])
        command.extend(["-c:a", "aac"])
    command.append(str(output_path))
    if progress_callback:
        progress_callback(35, "Running ffmpeg")
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0 or not output_path.exists():
        stderr = (result.stderr or "").strip()
        raise RuntimeError(f"ffmpeg video processing failed: {stderr[:400]}")
    if not output_has_video(output_path):
        try:
            output_path.unlink()
        except OSError:
            pass
        raise RuntimeError("ffmpeg video processing produced an output without a video stream")
    if progress_callback:
        progress_callback(100, "Processing completed")
    return {
        "output_path": output_path,
        "config": normalized_config,
        "profile": "default-basic",
        "operations": {
            "headTrim": round(head_trim, 3),
            "tailTrim": round(tail_trim, 3),
            "speed": round(speed, 4),
            "encoder": encoder,
            "watermarkRegions": normalized_config["watermarkRegions"] if normalized_config["watermarkEnabled"] else [],
            "logoOverlay": normalized_config['logoOverlay'] if normalized_config['logoEnabled'] else None,
        },
        "command": command,
    }
