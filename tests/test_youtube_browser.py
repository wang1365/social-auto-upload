from unittest.mock import patch

import pytest

from tests.test_web import account, client, material
from sau_web.worker import Worker
from sau_web.youtube_urls import youtube_video_url


@pytest.mark.parametrize(("url", "expected"), [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=abc&t=2", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("https://www.youtube.com/results?search_query=music", None),
    ("https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ", None),
    ("http://127.0.0.1/watch?v=dQw4w9WgXcQ", None),
])
def test_current_video_is_canonicalized_without_playlist(url, expected):
    assert youtube_video_url(url) == expected


def submission(accounts):
    return {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "request_key": "youtube-test-1234",
            "title": "旅行日记", "description": "一次旅行", "tags": ["旅行"], "account_ids": accounts}


def test_download_submission_is_idempotent_and_protects_selected_accounts(client):
    user = account(client)
    payload = submission([user["id"], user["id"]])
    first = client.post("/api/v2/youtube/downloads", json=payload)
    assert first.status_code == 202
    assert client.post("/api/v2/youtube/downloads", json=payload).json() == first.json()
    assert len(client.app_store.list(kind="download")) == 1
    payload["title"] = "另一条文案"
    assert client.post("/api/v2/youtube/downloads", json=payload).status_code == 409
    assert client.delete(f"/api/v2/accounts/{user['id']}").status_code == 409


@pytest.mark.parametrize("success", [True, False])
def test_only_successful_download_creates_one_publish_per_account(client, success):
    users = [account(client, 1), account(client, 2), account(client, 3), account(client, 4)]
    video = material(client)
    task_id = client.post("/api/v2/youtube/downloads", json=submission([u["id"] for u in users])).json()["id"]
    client.app_store.claim(task_id)

    class Download:
        def __init__(self, *args): pass
        def create_youtube_download_task(self, *args, **kwargs): return "local-download"
        def _process_youtube_download(self, *args): pass
        def get_youtube_task(self, *args):
            return {"status": "success" if success else "failed", "materialId": video["id"] if success else None,
                    "errorMessage": "下载失败"}

    with patch("sau_core.services.DownloadService", Download):
        worker = Worker(client.runtime_home, task_id)
        worker.download()
        worker.download()  # Replayed completion cannot enqueue duplicate publishing.
    jobs = client.app_store.list(kind="publish")
    assert len(jobs) == (4 if success else 0)
    if success:
        assert {j["account_id"] for j in jobs} == {u["id"] for u in users}
        assert all(j["material_id"] == video["id"] and j["parent_id"] == task_id for j in jobs)
        assert {j["payload"]["platform"]: j["payload"]["description"] for j in jobs} == {1:"一次旅行",2:"",3:"一次旅行",4:"一次旅行"}
        assert client.app_store.get(task_id)["status"] == "succeeded"
    else:
        assert client.app_store.get(task_id)["status"] == "failed"



def test_removed_browser_endpoints_are_unavailable(client):
    assert client.get('/api/v2/youtube/browser').status_code == 404
    assert client.post('/api/v2/youtube/browser/start').status_code in {404, 405}
