import pytest
from unittest.mock import Mock, patch

from myUtils.youtube_downloader import diagnose_download_error
from sau_core import services
from sau_web.worker import Worker
from tests.test_web import client, material


SUBTITLE_429 = "ERROR: Unable to download video subtitles for 'zh-Hans': HTTP Error 429: Too Many Requests"


@pytest.mark.parametrize("error,code,stage,status", [
    (SUBTITLE_429, "subtitle_rate_limited", "下载字幕", 429),
    ("Unable to download video subtitles for 'en': HTTP Error 404: Not Found", "subtitle_download_failed", "下载字幕", 404),
    ("HTTP Error 429: Too Many Requests", "rate_limited", "下载视频", 429),
    ("HTTP Error 403: Forbidden", "download_forbidden", "下载视频", 403),
    ("ProxyError: connection refused", "proxy_connect_failed", "连接下载代理", None),
    ("Proxy authentication failed: HTTP Error 407", "proxy_auth_failed", "连接下载代理", 407),
    ("Unable to download webpage: timed out", "network_timeout", "读取视频信息", None),
    ("Sign in to confirm you're not a bot", "youtube_bot_check", "下载视频", None),
    ("ERROR: [youtube] x: Sign in to confirm you\u2019re not a bot. Use --cookies-from-browser or --cookies for the authentication.", "youtube_bot_check", "下载视频", None),
    ("HTTP Error 403: Forbidden — YouTube 要求人机验证", "youtube_bot_check", "下载视频", 403),
    ("WARNING: The provided YouTube account cookies are no longer valid. They have likely been rotated in the browser as a security measure.", "youtube_cookie_expired", "下载视频", None),
    ("SSL: CERTIFICATE_VERIFY_FAILED certificate verify failed", "tls_error", "下载视频", None),
    ("Permission denied: output.mp4", "file_write_failed", "下载视频", None),
])
def test_failures_explain_the_stage_cause_and_next_steps(error, code, stage, status):
    result = diagnose_download_error(Exception(error))
    assert result["code"] == code
    assert result["stage"] == stage
    assert result["httpStatus"] == status
    assert result["suggestions"] and result["message"]
    assert result["detail"] == error
    if code == "subtitle_rate_limited":
        assert result["subtitleLanguage"] == "zh-Hans"
        assert "字幕" in result["message"] and "429" in result["message"]


def test_error_details_do_not_expose_proxy_credentials_or_tokens():
    result = diagnose_download_error(Exception("Proxy connection refused: https://account:password@proxy.test:7890 token=private-secret"))
    assert "account:password" not in result["detail"]
    assert "private-secret" not in result["detail"]
    assert "proxy.test:7890" in result["detail"]
    headers = diagnose_download_error(Exception("network error\nAuthorization: Bearer private-secret\nCookie: key=private-cookie; other=private-cookie"))
    assert "private-secret" not in headers["detail"] and "private-cookie" not in headers["detail"]


@pytest.mark.parametrize("path", ["/api/v2/downloads", "/api/v2/youtube/downloads", "/api/v2/telegram/downloads"])
def test_web_downloads_disable_subtitles_even_for_older_clients(client, path):
    body = {"url": "https://t.me/example/123" if "telegram" in path else "https://youtu.be/dQw4w9WgXcQ"}
    if path != "/api/v2/downloads":
        body["request_key"] = "default-subtitles-key"
    first = client.post(path, json=body)
    assert first.status_code == 202, first.text
    assert client.app_store.get(first.json()["id"])["payload"]["subtitles"] is False
    body.update(subtitles=True, **({"request_key": "explicit-subtitles-key"} if "request_key" in body else {}))
    second = client.post(path, json=body)
    assert second.status_code == 202, second.text
    assert client.app_store.get(second.json()["id"])["payload"]["subtitles"] is False


@pytest.mark.parametrize("retry", [False, True])
def test_previously_queued_tasks_and_retries_never_request_subtitles(client, retry):
    media = material(client)
    task_id = client.app_store.create("download", "旧任务", {
        "url": "https://youtu.be/dQw4w9WgXcQ", "subtitles": True,
    })
    if retry:
        client.app_store.update(task_id, status="failed")
        response = client.post(f"/api/v2/tasks/{task_id}/retry")
        assert response.status_code == 202, response.text
        task_id = response.json()["id"]
        assert client.app_store.get(task_id)["payload"]["subtitles"] is False
    assert client.app_store.claim(task_id)
    download = Mock()
    download.create_youtube_download_task.return_value = "internal-task"
    download.get_youtube_task.return_value = {"status": "success", "materialId": media["id"]}
    with patch.object(services, "DownloadService", return_value=download):
        Worker(client.runtime_home, task_id).download()
    download.create_youtube_download_task.assert_called_once_with(
        "https://youtu.be/dQw4w9WgXcQ", False, background=False,
    )
    assert download._process_youtube_download.call_args.args[2] is False
    assert client.app_store.get(task_id)["status"] == "succeeded"


def test_existing_history_is_explained_without_changing_payload_or_retry_state(client):
    task_id = client.app_store.create("download", "video", {"url": "https://youtu.be/dQw4w9WgXcQ", "subtitles": True})
    client.app_store.update(task_id, status="failed", phase="下载失败", error="Network request failed", detail=SUBTITLE_429,
        result={"errorCode": "network_error", "errorDetail": SUBTITLE_429})
    detail = client.get(f"/api/v2/tasks/{task_id}").json()
    listed = next(t for t in client.get("/api/v2/tasks").json() if t["id"] == task_id)
    assert detail == listed
    assert detail["result"]["failure"]["subtitleLanguage"] == "zh-Hans"
    assert detail["result"]["failure"]["httpStatus"] == 429
    assert "字幕" in detail["error"] and detail["phase"] == "下载字幕失败"
    stored = client.app_store.get(task_id)
    assert stored["error"] == "Network request failed"
    assert stored["payload"]["subtitles"] is True
    assert client.app_store.list(kind="publish") == []
