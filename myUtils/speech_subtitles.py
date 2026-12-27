"""Local speech recognition and burned-in subtitle helpers."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from myUtils.translation import translate_text_to_zh


def _timestamp(seconds: float) -> str:
    total_ms = max(0, round(float(seconds) * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _segment_timing(segment) -> tuple[float, float]:
    """Prefer word boundaries so VAD padding does not show subtitles early."""
    start = max(0.0, float(getattr(segment, "start", 0.0) or 0.0))
    end = max(start, float(getattr(segment, "end", start) or start))
    words = []
    for word in getattr(segment, "words", None) or ():
        try:
            word_start = float(getattr(word, "start", 0.0) or 0.0)
            word_end = float(getattr(word, "end", word_start) or word_start)
        except (TypeError, ValueError):
            continue
        if word_end > word_start:
            words.append((max(0.0, word_start), max(0.0, word_end)))
    if words:
        words.sort()
        start = words[0][0]
        end = max(start + 0.05, words[-1][1])
    return start, end


def transcribe_to_srt(
    video_path: Path,
    subtitle_path: Path,
    *,
    language: str = "en",
    model_name: str = "base.en",
    display_mode: str = "chinese",
    translation_style: str = "game",
    progress_callback=None,
) -> Path:
    """Transcribe speech locally with faster-whisper and write an SRT file."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "自动字幕需要 faster-whisper，请先执行 uv sync --extra dev"
        ) from exc

    if not video_path.exists():
        raise FileNotFoundError(f"video file not found: {video_path}")
    subtitle_path.parent.mkdir(parents=True, exist_ok=True)
    if progress_callback:
        progress_callback(72, "正在识别视频语音")

    # CPU int8 works on the supported Windows setup. Users with a CUDA build can
    # switch to GPU processing later without changing subtitle files or timings.
    model = WhisperModel(model_name or "base.en", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        str(video_path),
        language=None if language in {"", "auto"} else language,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 0},
        word_timestamps=True,
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
        beam_size=5,
    )
    display_mode = display_mode if display_mode in {"english", "chinese", "bilingual"} else "chinese"
    game_context = translation_style == "game"
    translation_cache: dict[str, str] = {}

    def translate_line(value: str) -> str:
        if value not in translation_cache:
            translation_cache[value] = translate_text_to_zh(value, game_context=game_context)
        return translation_cache[value]

    rows: list[str] = []
    subtitle_index = 0
    for segment in segments:
        try:
            if float(getattr(segment, "no_speech_prob", 0.0) or 0.0) >= 0.75:
                continue
        except (TypeError, ValueError):
            pass
        text = re.sub(r"\s+", " ", str(getattr(segment, "text", "") or "")).strip()
        if not text:
            continue
        if display_mode == "chinese":
            text = translate_line(text)
        elif display_mode == "bilingual":
            translated = translate_line(text)
            if translated and translated != text:
                text = f"{text}\n{translated}"
        subtitle_index += 1
        start, end = _segment_timing(segment)
        rows.extend([
            str(subtitle_index),
            f"{_timestamp(start)} --> {_timestamp(end)}",
            text,
            "",
        ])
    subtitle_path.write_text("\n".join(rows), encoding="utf-8")
    if progress_callback:
        progress_callback(82, "语音识别完成，正在烧录字幕" if rows else "未检测到语音，跳过字幕烧录")
    return subtitle_path


def subtitle_file_has_content(subtitle_path: Path) -> bool:
    """Return whether an SRT contains at least one subtitle cue.

    Whisper can legitimately return no segments for music, sound effects, or a
    silent clip.  An empty SRT is not a valid input for FFmpeg's subtitles
    filter, so callers must skip the burn step in that case.
    """
    try:
        return subtitle_path.is_file() and bool(subtitle_path.read_text(encoding="utf-8").strip())
    except OSError:
        return False


def _ass_color(value: str, fallback: str) -> str:
    """Convert a CSS #RRGGBB color to ASS/FFmpeg's BGR notation."""
    match = re.fullmatch(r"#([0-9a-fA-F]{6})", str(value or ""))
    if not match:
        match = re.fullmatch(r"#([0-9a-fA-F]{6})", fallback)
    rgb = match.group(1).upper() if match else "FFFFFF"
    return f"&H00{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}"


def burn_subtitles_into_video(
    video_path: Path,
    subtitle_path: Path,
    *,
    config: dict | None = None,
) -> Path:
    """Render an SRT subtitle stream into the video pixels."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required for subtitle burning")
    if not video_path.exists() or not subtitle_path.exists():
        raise FileNotFoundError("video or subtitle file not found")

    output_path = video_path.with_name(f"{video_path.stem}.captioned{video_path.suffix}")
    subtitle = str(subtitle_path.resolve()).replace("\\", "/")
    subtitle = subtitle.replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'")
    config = config or {}
    font_name = re.sub(r"[^\w .-]", "", str(config.get("subtitleFontName") or "Arial")).strip() or "Arial"
    try:
        font_size = max(10, min(72, int(config.get("subtitleFontSize", 18))))
    except (TypeError, ValueError):
        font_size = 18
    try:
        outline_width = max(0, min(8, int(config.get("subtitleOutlineWidth", 2))))
    except (TypeError, ValueError):
        outline_width = 2
    try:
        margin_v = max(0, min(240, int(config.get("subtitleMarginV", 42))))
    except (TypeError, ValueError):
        margin_v = 42
    style = (
        f"FontName={font_name},FontSize={font_size},"
        f"PrimaryColour={_ass_color(config.get('subtitlePrimaryColor'), '#FFFFFF')},"
        f"OutlineColour={_ass_color(config.get('subtitleOutlineColor'), '#000000')},"
        f"BorderStyle=1,Outline={outline_width},Shadow=0,Alignment=2,MarginV={margin_v}"
    )
    command = [
        ffmpeg_bin, "-y", "-i", str(video_path),
        "-vf", f"subtitles='{subtitle}':force_style='{style}'",
        "-map", "0:v:0", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(output_path),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0 or not output_path.exists():
        stderr = (result.stderr or "").strip()
        lines = [line.strip() for line in stderr.splitlines() if line.strip()]
        detail = "\n".join(lines[-8:]) if lines else "没有返回错误详情"
        raise RuntimeError(f"ffmpeg subtitle burning failed: {detail[:1600]}")
    return output_path
