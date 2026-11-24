"""Local, single-track background music rendering."""
import json
import shutil
import subprocess
from pathlib import Path


def probe_media(path):
    tool = shutil.which("ffprobe")
    if not tool:
        raise ValueError("未找到 FFprobe，请安装后重试")
    result = subprocess.run([tool, "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path)], capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError("无法读取媒体文件，请检查文件是否损坏")
    try:
        data = json.loads(result.stdout)
        duration = float(data.get("format", {}).get("duration") or 0)
        streams = data.get("streams", [])
        if not 0 < duration < float("inf"):
            raise ValueError()
        return {"duration": duration, "streams": streams,
            "has_audio": any(s.get("codec_type") == "audio" for s in streams)}
    except (ValueError, TypeError):
        raise ValueError("媒体时长无效") from None


def render_music(source: Path, music: Path, target: Path, edit: dict, *, limit=None):
    tool = shutil.which("ffmpeg")
    if not tool:
        raise ValueError("未找到 FFmpeg，请安装后重试")
    info, audio = probe_media(source), probe_media(music)
    video = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    if not video or not audio["has_audio"]:
        raise ValueError("视频或音乐中缺少有效媒体轨道")
    duration = min(info["duration"], limit) if limit else info["duration"]
    start = edit.get("start", 0)
    if start >= audio["duration"]:
        raise ValueError("音乐起点必须小于音乐时长")
    # Trim before looping, so every repetition starts at the selected music point.
    filters = [f"[1:a:0]atrim=start={start},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[m0]"]
    previous = "m0"
    if edit.get("loop", True):
        samples = max(1, round((audio["duration"] - start) * 48000))
        filters.append(f"[m0]aloop=loop=-1:size={samples}[ml]")
        previous = "ml"
    fade_in = min(edit.get("fade_in", 1), duration / 2)
    fade_out = min(edit.get("fade_out", 1), info["duration"] / 2)
    filters.append(f"[{previous}]apad,atrim=duration={duration},volume={edit.get('music_volume', 20)/100},"
        f"afade=t=in:d={fade_in},afade=t=out:st={info['duration']-fade_out}:d={fade_out}[music]")
    if info["has_audio"] and edit.get("mode", "mix") == "mix":
        filters.append(f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo,"
            f"volume={edit.get('original_volume',100)/100},apad,atrim=duration={duration}[original]")
        filters.append("[original][music]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95:level=0[aout]")
    else:
        filters.append("[music]alimiter=limit=0.95:level=0[aout]")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.stem + ".partial.mp4")
    codec = "copy" if video.get("codec_name") in {"h264", "hevc", "av1", "mpeg4"} else "libx264"
    command = [tool, "-y", "-i", str(source), "-i", str(music), "-filter_complex", ";".join(filters),
        "-map", "0:v:0", "-map", "[aout]", "-t", str(duration), "-c:v", codec]
    if codec != "copy":
        command += ["-pix_fmt", "yuv420p"]
    command += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(temporary)]
    try:
        result = subprocess.run(command, capture_output=True, timeout=7000)
        if result.returncode:
            raise ValueError("背景音乐合成失败，请检查音乐格式和 FFmpeg")
        rendered = probe_media(temporary)
        if not rendered["has_audio"] or not any(s.get("codec_type") == "video" for s in rendered["streams"]):
            raise ValueError("配乐成品缺少音视频轨道")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return {"duration": duration, "video_codec": codec}
