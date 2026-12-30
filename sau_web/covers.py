"""Immutable video-frame covers bound to a material and its source file."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import uuid
from pathlib import Path


class Covers:
    def __init__(self, home: Path):
        self.root = Path(home) / "runtime" / "covers"

    @staticmethod
    def identity(source: Path):
        stat = source.stat()
        return {"size": stat.st_size, "mtime": stat.st_mtime_ns}

    def directory(self, material_id: int, cover_id: str):
        if not re.fullmatch(r"[0-9a-f]{32}", cover_id):
            raise ValueError("封面编号无效，请重新选择封面")
        directory = self.root / str(material_id) / cover_id
        if directory.resolve().parent != (self.root / str(material_id)).resolve():
            raise ValueError("封面路径无效")
        return directory

    def create(self, material_id: int, source: Path, seconds: float):
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            raise ValueError("未找到 FFmpeg / FFprobe，无法提取视频封面")
        try:
            probe = subprocess.run([
                ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(source),
            ], capture_output=True, timeout=20, check=True)
            duration = float(json.loads(probe.stdout)["format"]["duration"])
        except (subprocess.SubprocessError, KeyError, ValueError, TypeError):
            raise ValueError("无法读取视频时长，请检查视频文件") from None
        if not math.isfinite(duration) or duration <= 0 or not math.isfinite(seconds) or not 0 <= seconds < duration:
            raise ValueError("封面时间必须在视频时长范围内")
        cover_id = uuid.uuid4().hex
        directory = self.directory(material_id, cover_id)
        directory.mkdir(parents=True, exist_ok=False)
        identity = self.identity(source)
        try:
            subprocess.run([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-ss", str(seconds), "-i", str(source), "-frames:v", "1", "-an",
                "-vf", "scale=1920:1920:force_original_aspect_ratio=decrease,setsar=1",
                "-q:v", "2", str(directory / "source.jpg"),
            ], capture_output=True, timeout=60, check=True)
            # Douyin has independent landscape and portrait cover slots.
            for variant, width, height in (("landscape", 1200, 900), ("portrait", 900, 1200)):
                subprocess.run([
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-i", str(directory / "source.jpg"), "-frames:v", "1",
                    "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1",
                    "-q:v", "2", str(directory / f"{variant}.jpg"),
                ], capture_output=True, timeout=30, check=True)
            if self.identity(source) != identity:
                raise ValueError("视频已改变，请重新选择封面")
            result = {"id": cover_id, "material_id": material_id, "time": seconds, "duration": duration}
            (directory / "metadata.json").write_text(json.dumps({**result, "source": identity}), encoding="utf-8")
            return result
        except (subprocess.SubprocessError, OSError, ValueError):
            # This directory was created solely for this extraction attempt.
            for path in directory.iterdir():
                if path.is_file():
                    path.unlink(missing_ok=True)
            directory.rmdir()
            raise ValueError("提取视频封面失败，请换一个时间点或检查视频文件") from None

    def compose(self, material_id: int, source: Path, base_cover_id: str, image: Path):
        """Create a Douyin cover with the selected frame above a local image."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("未找到 FFmpeg，无法合成封面")
        base = self.resolve(material_id, source, base_cover_id)
        try:
            metadata = json.loads(
                (self.directory(material_id, base_cover_id) / "metadata.json").read_text(
                    encoding="utf-8"
                )
            )
            duration = float(metadata["duration"])
            seconds = float(metadata["time"])
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            raise ValueError("封面文件不存在，请重新选择") from None
        cover_id = uuid.uuid4().hex
        directory = self.directory(material_id, cover_id)
        directory.mkdir(parents=True, exist_ok=False)
        identity = self.identity(source)
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-nostdin",
                    "-y",
                    "-i",
                    str(base),
                    "-i",
                    str(image),
                    "-filter_complex",
                    "[0:v]scale=900:600:force_original_aspect_ratio=increase,crop=900:600[top];"
                    "[1:v]scale=900:600:force_original_aspect_ratio=increase,crop=900:600[bottom];"
                    "[top][bottom]vstack=inputs=2,setsar=1",
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    str(directory / "source.jpg"),
                ],
                capture_output=True,
                timeout=60,
                check=True,
            )
            for variant, width, height in (("landscape", 1200, 900), ("portrait", 900, 1200)):
                subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-nostdin",
                        "-y",
                        "-i",
                        str(directory / "source.jpg"),
                        "-frames:v",
                        "1",
                        "-vf",
                        f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1",
                        "-q:v",
                        "2",
                        str(directory / f"{variant}.jpg"),
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
            if self.identity(source) != identity:
                raise ValueError("视频已改变，请重新选择封面")
            result = {
                "id": cover_id,
                "material_id": material_id,
                "time": seconds,
                "duration": duration,
            }
            (directory / "metadata.json").write_text(
                json.dumps(
                    {
                        **result,
                        "source": identity,
                        "composed_from": base_cover_id,
                    }
                ),
                encoding="utf-8",
            )
            return result
        except (subprocess.SubprocessError, OSError, ValueError):
            for path in directory.iterdir():
                if path.is_file():
                    path.unlink(missing_ok=True)
            directory.rmdir()
            raise ValueError("封面合成失败，请检查图片格式后重试") from None

    def resolve(self, material_id: int, source: Path, cover_id: str, variant="source") -> Path:
        if variant not in {"source", "landscape", "portrait"}:
            raise ValueError("封面类型无效")
        directory = self.directory(material_id, cover_id)
        try:
            data = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
            if data["material_id"] != material_id or data["source"] != self.identity(source):
                raise ValueError("封面与当前视频不匹配，请重新选择")
            path = directory / f"{variant}.jpg"
            if path.is_symlink() or not path.is_file():
                raise ValueError("封面文件不存在，请重新选择")
            return path
        except (OSError, KeyError, json.JSONDecodeError):
            raise ValueError("封面文件不存在，请重新选择") from None
