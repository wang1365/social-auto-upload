import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from myUtils.youtube_downloader import FALLBACK_FORMAT, PRIMARY_FORMAT, download_video, extract_video_metadata


class YoutubeDownloaderTests(unittest.TestCase):
    def test_subtitle_download_is_disabled_even_when_requested_with_existing_sidecar(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "sample.mp4"
            video.write_bytes(b"video")
            subtitle = root / "sample.en.srt"
            subtitle.write_text("existing subtitles", encoding="utf-8")
            with patch("myUtils.youtube_downloader.YoutubeDL") as downloader:
                downloader.return_value.__enter__.return_value.extract_info.return_value = {
                    "requested_downloads": [{"filepath": str(video)}],
                    "requested_subtitles": {"en": {"filepath": str(subtitle)}},
                    "automatic_captions": {"en": []},
                }
                final, sidecar = download_video(
                    "https://youtu.be/dQw4w9WgXcQ", root, "sample", download_subtitles=True,
                )
            self.assertEqual(final, video)
            self.assertIsNone(sidecar)
            downloader.assert_called_once()
            options = downloader.call_args.args[0]
            self.assertFalse(options["writesubtitles"])
            self.assertFalse(options["writeautomaticsub"])
            self.assertEqual(subtitle.read_text(encoding="utf-8"), "existing subtitles")

    def test_download_video_prefers_highest_quality_selector_first(self):
        calls: list[dict] = []
        existing_file = Path(__file__).resolve()

        class FakeYoutubeDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, url, download=False):
                return {
                    "ext": "mp4",
                    "requested_downloads": [{"filepath": str(existing_file)}],
                }

        with patch("myUtils.youtube_downloader.YoutubeDL", FakeYoutubeDL):
            final_path, subtitle_path = download_video(
                "https://www.youtube.com/watch?v=test123",
                Path("."),
                "sample",
                download_subtitles=False,
            )

        self.assertEqual(final_path, existing_file)
        self.assertIsNone(subtitle_path)
        self.assertEqual(calls[0]["format"], PRIMARY_FORMAT)
        self.assertEqual(FALLBACK_FORMAT, "bv*+ba/best")

    def test_download_uses_disposable_cookie_copy_and_keeps_saved_credentials(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "sample.mp4"
            video.write_bytes(b"video")
            master = root / "cookies.txt"
            master.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tkeep\n", encoding="utf-8")
            original = master.read_text(encoding="utf-8")
            seen = {}

            class FakeYoutubeDL:
                def __init__(self, options):
                    path = Path(options["cookiefile"])
                    seen["path"], seen["content"] = path, path.read_text(encoding="utf-8")
                    path.write_text("overwritten by failed task", encoding="utf-8")

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def extract_info(self, url, download=False):
                    return {"ext": "mp4", "requested_downloads": [{"filepath": str(video)}]}

            with patch("myUtils.youtube_downloader.YoutubeDL", FakeYoutubeDL):
                final_path, _ = download_video("https://www.youtube.com/watch?v=test123", root, "sample",
                                               cookiefile=str(master))

            self.assertEqual(final_path, video)
            self.assertNotEqual(seen["path"], master)
            self.assertEqual(seen["content"], original)
            self.assertEqual(master.read_text(encoding="utf-8"), original)
            self.assertFalse(seen["path"].exists())

    def test_download_uses_disposable_cookie_copy_and_keeps_saved_credentials(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "sample.mp4"
            video.write_bytes(b"video")
            master = root / "cookies.txt"
            master.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tkeep\n", encoding="utf-8")
            original = master.read_text(encoding="utf-8")
            seen = {}

            class FakeYoutubeDL:
                def __init__(self, options):
                    path = Path(options["cookiefile"])
                    seen["path"], seen["content"] = path, path.read_text(encoding="utf-8")
                    path.write_text("overwritten by failed task", encoding="utf-8")

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def extract_info(self, url, download=False):
                    return {"ext": "mp4", "requested_downloads": [{"filepath": str(video)}]}

            with patch("myUtils.youtube_downloader.YoutubeDL", FakeYoutubeDL):
                final_path, _ = download_video("https://www.youtube.com/watch?v=test123", root, "sample",
                                               cookiefile=str(master))

            self.assertEqual(final_path, video)
            self.assertNotEqual(seen["path"], master)
            self.assertEqual(seen["content"], original)
            self.assertEqual(master.read_text(encoding="utf-8"), original)
            self.assertFalse(seen["path"].exists())

    def test_extract_video_metadata_reports_resolution_from_formats(self):
        class FakeYoutubeDL:
            def __init__(self, _options):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def extract_info(self, _url, download=False):
                return {
                    "title": "demo",
                    "description": "desc",
                    "id": "abc123",
                    "ext": "mp4",
                    "formats": [
                        {"vcodec": "avc1", "width": 1280, "height": 720},
                        {"vcodec": "avc1", "width": 1920, "height": 1080},
                    ],
                }

        with patch("myUtils.youtube_downloader.YoutubeDL", FakeYoutubeDL):
            metadata = extract_video_metadata("https://www.youtube.com/watch?v=test123")

        self.assertEqual(metadata["resolution"], "1920x1080")
