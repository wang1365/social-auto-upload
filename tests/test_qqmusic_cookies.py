"""QQ/WeChat/current web sessions must survive import and reach yt-dlp."""
import time

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.extractor.qqmusic import QQMusicIE

from tests.test_web import client


def cookie(name, value, **kwargs):
    return {"name": name, "value": value, "domain": ".y.qq.com", "path": "/", **kwargs}


@pytest.mark.parametrize("identity,key,account", [
    ("uin", "qqmusic_key", "123456"),
    ("uin", "qqmusic_key", "o00123456"),
    ("wxuin", "wxqqmusic_key", "123456"),
    ("wxuin", "qqmusic_key", "123456"),
    ("musicid", "musickey", "123456"),
    ("musicid", "qm_keyst", "123456"),
    ("qqmusic_uin", "qm_keyst", "123456"),
    ("uin", "qm_keyst", "123456"),
])
def test_sessions_import_and_download_with_normalized_identity(client, identity, key, account):
    response = client.post("/api/v2/settings/qqmusic-cookie/browser", json={"cookies": [
        cookie(identity, account), cookie(key, "W_X_test-secret"),
        cookie("unrelated_key", "must-not-import"),
        cookie("musickey", "wrong-domain", domain=".qzone.qq.com"),
    ]})
    assert response.status_code == 200, response.text
    assert response.json() == {"configured": True, "status": "已导入，下载时校验"}
    assert "secret" not in response.text
    assert client.get("/api/v2/settings/qqmusic-cookie").json() == response.json()
    path = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    text = path.read_text(encoding="utf-8")
    assert "unrelated_key" not in text and "wrong-domain" not in text
    with YoutubeDL({"quiet": True, "cookiefile": str(path)}) as downloader:
        extractor = QQMusicIE(downloader)
        assert extractor._get_uin() == 123456
        assert extractor._get_cookie("qqmusic_key") == "W_X_test-secret"
        assert extractor._get_cookie("qm_keyst") == "W_X_test-secret"


@pytest.mark.parametrize("invalid", [
    [cookie("uin", "123456")],
    [cookie("qqmusic_key", "secret")],
    [cookie("uin", "123456"), cookie("qqmusic_key", "secret", expires=1)],
    [cookie("uin", "123456", expires=1), cookie("qqmusic_key", "secret")],
    [cookie("uin", "123456"), cookie("qqmusic_key", "secret", path="/other")],
    [cookie("uin", "123456"), cookie("qqmusic_key", "")],
    [cookie("uin", "not-a-user-id"), cookie("qqmusic_key", "secret")],
    [cookie("uin", "123456"), cookie("qqmusic_key", "secret\nmalformed")],
])
def test_invalid_import_preserves_previous_credentials_without_exposing_values(client, invalid):
    path = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    path.write_text("previous-session", encoding="utf-8")
    response = client.post("/api/v2/settings/qqmusic-cookie/browser", json={"cookies": invalid})
    assert response.status_code == 400
    assert "secret" not in response.text
    assert path.read_text(encoding="utf-8") == "previous-session"


def test_modern_music_account_wins_over_generic_qq_account_and_respects_expiry(client):
    expiry = int(time.time()) + 60
    response = client.post("/api/v2/settings/qqmusic-cookie/browser", json={"cookies": [
        cookie("uin", "999999", domain=".qq.com"),
        cookie("qqmusic_key", "old-secret", domain=".qq.com"),
        cookie("musicid", "123456", expires=expiry),
        cookie("musickey", "current-secret", expires=expiry + 3600),
    ]})
    assert response.status_code == 200
    path = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    with YoutubeDL({"quiet": True, "cookiefile": str(path)}) as downloader:
        extractor = QQMusicIE(downloader)
        assert extractor._get_uin() == 123456
        assert extractor._get_cookie("qqmusic_key") == "current-secret"
    with patch_time(expiry + 1):
        assert "重新导入" in client.get("/api/v2/settings/qqmusic-cookie").json()["status"]


def patch_time(value):
    from unittest.mock import patch
    return patch("time.time", return_value=value)


def test_wechat_login_type_does_not_use_other_qq_account(client):
    response = client.post("/api/v2/settings/qqmusic-cookie/browser", json={"cookies": [
        cookie("uin", "999999", domain=".qq.com"),
        cookie("qqmusic_key", "qq-session"),
        cookie("wxuin", "123456"), cookie("wxqqmusic_key", "wx-session"),
        cookie("login_type", "2"),
    ]})
    assert response.status_code == 200
    path = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    with YoutubeDL({"quiet": True, "cookiefile": str(path)}) as downloader:
        extractor = QQMusicIE(downloader)
        assert extractor._get_uin() == 123456
        assert extractor._get_cookie("qqmusic_key") == "wx-session"
