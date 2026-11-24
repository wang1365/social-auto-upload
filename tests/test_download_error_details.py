import pytest

from myUtils.youtube_downloader import diagnose_download_error
from tests.test_web import client


SUBTITLE_429 = "ERROR: Unable to download video subtitles for 'zh-Hans': HTTP Error 429: Too Many Requests"


@pytest.mark.parametrize("error,code,stage,status", [
    (SUBTITLE_429, "subtitle_rate_limited", "下载字幕", 429),
    ("Unable to download video subtitles for 'en': HTTP Error 404: Not Found", "subtitle_download_failed", "下载字幕", 404),
    ("HTTP Error 429: Too Many Requests", "rate_limited", "下载视频", 429),
    ("HTTP Error 403: Forbidden", "download_forbidden", "下载视频", 403),
    ("ProxyError: connection refused", "proxy_connect_failed", "连接下载代理", None),
    ("Proxy authentication failed: HTTP Error 407", "proxy_auth_failed", "连接下载代理", 407),
    ("Unable to download webpage: timed out", "network_timeout", "读取视频信息", None),
    ("Sign in to confirm you're not a bot", "youtube_login_required", "下载视频", None),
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


@pytest.mark.parametrize("path", ["/api/v2/downloads", "/api/v2/youtube/downloads"])
def test_web_downloads_default_to_no_subtitles_but_allow_explicit_opt_in(client, path):
    body = {"url": "https://youtu.be/dQw4w9WgXcQ"}
    if "youtube/downloads" in path:
        body["request_key"] = "default-subtitles-key"
    first = client.post(path, json=body)
    assert first.status_code == 202, first.text
    assert client.app_store.get(first.json()["id"])["payload"]["subtitles"] is False
    body.update(subtitles=True, **({"request_key": "explicit-subtitles-key"} if "request_key" in body else {}))
    second = client.post(path, json=body)
    assert second.status_code == 202, second.text
    assert client.app_store.get(second.json()["id"])["payload"]["subtitles"] is True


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
