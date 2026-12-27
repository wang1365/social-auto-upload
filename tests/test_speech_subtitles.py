from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from myUtils.speech_subtitles import (
    _ass_color,
    burn_subtitles_into_video,
    subtitle_file_has_content,
    transcribe_to_srt,
)


class _Segment:
    def __init__(self, text, start=0, end=1):
        self.text = text
        self.start = start
        self.end = end


class _Word:
    def __init__(self, start, end):
        self.start = start
        self.end = end


def test_transcribe_writes_the_requested_display_language(tmp_path):
    class Model:
        def __init__(self, *_args, **_kwargs):
            pass

        def transcribe(self, *_args, **_kwargs):
            return iter([_Segment("Hello world")]), SimpleNamespace(language="en")

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=Model)}), \
         patch("myUtils.speech_subtitles.translate_text_to_zh", return_value="你好世界"):
        chinese = transcribe_to_srt(video, tmp_path / "zh.srt", display_mode="chinese")
        english = transcribe_to_srt(video, tmp_path / "en.srt", display_mode="english")
        bilingual = transcribe_to_srt(video, tmp_path / "bi.srt", display_mode="bilingual")

    assert "你好世界" in chinese.read_text(encoding="utf-8")
    assert "Hello world" in english.read_text(encoding="utf-8")
    assert "Hello world\n你好世界" in bilingual.read_text(encoding="utf-8")


def test_transcribe_uses_word_boundaries_and_skips_silent_hallucinations(tmp_path):
    class Model:
        def __init__(self, *_args, **_kwargs):
            pass

        def transcribe(self, *_args, **_kwargs):
            spoken = _Segment("Attack now", start=0, end=3)
            spoken.words = [_Word(1.2, 1.7), _Word(1.8, 2.4)]
            silent = _Segment("made up text", start=4, end=5)
            silent.no_speech_prob = 0.9
            return iter([spoken, silent]), SimpleNamespace(language="en")

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    with patch.dict("sys.modules", {"faster_whisper": SimpleNamespace(WhisperModel=Model)}):
        output = transcribe_to_srt(video, tmp_path / "timed.srt", display_mode="english")

    content = output.read_text(encoding="utf-8")
    assert "00:00:01,200 --> 00:00:02,400" in content
    assert "made up text" not in content


def test_empty_transcription_is_detected_without_burning(tmp_path):
    subtitle = tmp_path / "empty.srt"
    subtitle.write_text("", encoding="utf-8")
    assert not subtitle_file_has_content(subtitle)

    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    assert subtitle_file_has_content(subtitle)


def test_ass_color_converts_rgb_to_bgr():
    assert _ass_color("#12AbEf", "#FFFFFF") == "&H00EFAB12"
    assert _ass_color("invalid", "#010203") == "&H00030201"


def test_burn_subtitles_uses_configured_style(tmp_path):
    video = tmp_path / "video.mp4"
    subtitle = tmp_path / "video.srt"
    video.write_bytes(b"video")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    class Result:
        returncode = 0
        stderr = ""

    def fake_run(command, **_kwargs):
        Path(command[-1]).write_bytes(b"captioned")
        return Result()

    with patch("myUtils.speech_subtitles.shutil.which", return_value="ffmpeg"), \
         patch("myUtils.speech_subtitles.subprocess.run", side_effect=fake_run) as run:
        output = burn_subtitles_into_video(
            video,
            subtitle,
            config={
                "subtitleFontName": "Microsoft YaHei",
                "subtitleFontSize": 28,
                "subtitlePrimaryColor": "#FF0000",
                "subtitleOutlineColor": "#112233",
                "subtitleOutlineWidth": 3,
                "subtitleMarginV": 60,
            },
        )

    command = run.call_args.args[0]
    assert output.name == "video.captioned.mp4"
    assert "FontName=Microsoft YaHei" in command[5]
    assert "FontSize=28" in command[5]
    assert "PrimaryColour=&H000000FF" in command[5]
    assert "OutlineColour=&H00332211" in command[5]
    assert "Outline=3" in command[5]
    assert "MarginV=60" in command[5]
