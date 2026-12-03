"""Telegram download/publish contracts, with isolated storage and no platform uploads."""
from unittest.mock import Mock, patch

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.extractor.telegram import TelegramEmbedIE

from myUtils.telegram_downloader import telegram_video_url, download_telegram_video
from sau_core import services
from sau_web.worker import Worker
from tests.test_web import account, client, material  # noqa: F401

URL = "https://t.me/example_channel/16003"
CANONICAL = URL + "?single=1"


@pytest.mark.parametrize("value", [URL, URL + "?single", URL + "?embed=1", URL + "/",
                                  "https://t.me/s/example_channel/16003", "https://telegram.me/example_channel/16003"])
def test_public_message_links_are_normalized(value):
    assert telegram_video_url(value) == CANONICAL


@pytest.mark.parametrize("value", ["https://t.me/c/12345/16003", "https://t.me/+invite", "https://t.me/example_channel",
                                  "https://t.me/share/url", "https://t.me/example_channel/0", URL + "/2",
                                  "https://t.me.evil.test/example_channel/16003", "https://t.me:8888/example_channel/16003",
                                  "https://user:password@t.me/example_channel/16003", "http://[invalid"])
def test_unsupported_links_are_rejected_before_network(client, value):
    assert telegram_video_url(value) is None
    with patch.object(services, "extract_telegram_metadata") as extract:
        assert client.post("/api/v2/telegram/title-preview", json={"url": value}).status_code == 400
        assert client.post("/api/v2/telegram/downloads", json={"url": value, "request_key": "invalid-link-test"}).status_code == 400
    extract.assert_not_called()
    assert not client.app_store.list()


def test_album_extractor_selects_requested_message_and_downloader_uses_combined_stream(tmp_path):
    def video(message_id):
        return (f'<a class="tgme_widget_message_video_player" href="https://t.me/example_channel/{message_id}">'
                f'<video src="https://cdn.example.test/{message_id}.mp4"></video><time class="duration">0:03</time>')
    with YoutubeDL({"quiet": True, "noplaylist": True}) as ydl:
        extractor = TelegramEmbedIE(ydl)
        with patch.object(extractor, "_download_webpage", return_value=video(16002) + video(16003)):
            result = extractor._real_extract(CANONICAL)
    assert result["id"] == "16003"
    assert result["formats"][0]["url"].endswith("/16003.mp4")
    output = tmp_path / "video.mp4"
    output.write_bytes(b"video")
    with patch("myUtils.youtube_downloader.YoutubeDL") as download:
        download.return_value.__enter__.return_value.extract_info.return_value = {"requested_downloads": [{"filepath": str(output)}]}
        path, subtitle = download_telegram_video(CANONICAL, tmp_path, "video", proxy="http://127.0.0.1:7890")
    assert path == output and subtitle is None
    options = download.call_args.args[0]
    assert options["format"] == "best" and options["noplaylist"] is True
    assert "cookiefile" not in options
    assert options["writesubtitles"] is False and options["writeautomaticsub"] is False
    assert options["proxy"] == "http://127.0.0.1:7890"


def test_title_preview_uses_telegram_metadata_without_youtube_credentials(client):
    with patch.object(services, "extract_telegram_metadata", return_value={"title": "Telegram original caption"}) as extract, \
         patch.object(services, "get_youtube_cookie_path") as cookies:
        response = client.post("/api/v2/telegram/title-preview", json={"url": URL})
    assert response.status_code == 200, response.text
    assert response.json()["original"] == "Telegram original caption"
    assert extract.call_args.args[0] == CANONICAL
    assert extract.call_args.kwargs["cookiefile"] is None
    cookies.assert_not_called()
    assert not client.app_store.list()
    with patch.object(services, "extract_telegram_metadata", side_effect=RuntimeError("provider-secret")):
        failure = client.post("/api/v2/telegram/title-preview", json={"url": URL})
    assert failure.status_code == 400 and "provider-secret" not in failure.text


def test_submission_is_idempotent_and_keeps_platforms_separate(client):
    body = {"url": URL, "request_key": "shared-submission-key"}
    first = client.post("/api/v2/telegram/downloads", json=body)
    assert first.status_code == 202, first.text
    task_id = first.json()["id"]
    assert client.post("/api/v2/telegram/downloads", json=body).json()["id"] == task_id
    payload = client.app_store.get(task_id)["payload"]
    assert payload["source"] == "telegram" and payload["url"] == CANONICAL
    assert payload["subtitles"] is False and payload["publish_jobs"] == []
    youtube = client.post("/api/v2/youtube/downloads", json={**body, "url": "https://youtu.be/dQw4w9WgXcQ"})
    assert youtube.status_code == 202 and youtube.json()["id"] != task_id
    legacy = client.post("/api/v2/telegram/downloads", json={**body, "subtitles": True})
    assert legacy.status_code == 202 and legacy.json()["id"] == task_id


@pytest.mark.parametrize("preprocess, success", [(False, True), (True, True), (True, False)])
def test_worker_imports_telegram_source_then_publishes_only_completed_version(client, preprocess, success):
    user = account(client)
    processed = material(client, "processed.mp4")
    response = client.post("/api/v2/telegram/downloads", json={
        "url": URL, "request_key": "telegram-pipeline-key", "title": "发布标题",
        "account_ids": [user["id"]], "preprocess": preprocess,
        "processing_config": {**services.get_video_processing_settings(), "cropEnabled": False},
    })
    assert response.status_code == 202, response.text
    task_id = response.json()["id"]
    assert client.app_store.claim(task_id)
    source = services.VIDEO_DIR / "telegram.mp4"
    source.write_bytes(b"original-telegram-video")
    processor = Mock()
    processor.get_task.return_value = {"status": "success" if success else "failed",
        "processedMaterialId": processed["id"] if success else None, "errorMessage": "处理失败"}
    def process(*_):
        assert not client.app_store.list(kind="publish")
    processor._process_task.side_effect = process
    with patch.object(services, "extract_telegram_metadata", return_value={"title": "Telegram caption"}), \
         patch.object(services, "download_telegram_video", return_value=(source, None)), \
         patch.object(services, "get_youtube_cookie_path") as cookies, \
         patch.object(services, "translate_title_to_zh", return_value=""), \
         patch.object(services, "detect_video_resolution", return_value="320x240"), \
         patch.object(services, "ProcessingService", return_value=processor):
        Worker(client.runtime_home, task_id).run()
    cookies.assert_not_called()
    originals = client.get("/api/v2/materials?source=telegram").json()["items"]
    assert len(originals) == 1
    assert originals[0]["source_url"] == CANONICAL
    jobs = client.app_store.list(kind="publish")
    if preprocess and not success:
        assert not jobs and client.app_store.get(task_id)["status"] == "failed"
    else:
        assert len(jobs) == 1
        assert jobs[0]["material_id"] == (processed["id"] if preprocess else originals[0]["id"])
        assert jobs[0]["payload"]["title"] == "发布标题"
    assert source.read_bytes() == b"original-telegram-video"


@pytest.mark.parametrize("detail", ["message unavailable", "HTTP Error 403: Forbidden", "network timeout"])
def test_failed_download_creates_no_publish_task(client, detail):
    user = account(client)
    response = client.post("/api/v2/telegram/downloads", json={"url": URL,
        "request_key": "telegram-failure-test", "title": "测试", "account_ids": [user["id"]]})
    task_id = response.json()["id"]
    assert client.app_store.claim(task_id)
    with patch.object(services, "extract_telegram_metadata", side_effect=RuntimeError(detail)):
        Worker(client.runtime_home, task_id).run()
    assert client.app_store.get(task_id)["status"] == "failed"
    assert "Telegram" in client.app_store.get(task_id)["error"]
    shown = client.get(f"/api/v2/tasks/{task_id}").json()
    assert "Telegram" in shown["error"]
    assert all("YouTube" not in suggestion for suggestion in shown["result"]["failure"]["suggestions"])
    assert not client.app_store.list(kind="publish")
