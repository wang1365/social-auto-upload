"""Real local frame extraction and mocked publishing; no external platform traffic."""
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from sau_core import services
from sau_web.covers import Covers
from sau_web.worker import Worker
from tests.test_web import account, client, material


@pytest.fixture
def cover_video(client):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg/FFprobe required for real cover extraction")
    row = material(client, "cover-video.mp4")
    with client.app_store.connect() as conn:
        stored = conn.execute("SELECT file_path FROM file_records WHERE id=?", (row["id"],)).fetchone()
    path = services.VIDEO_DIR / stored["file_path"]
    subprocess.run([
        shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
        "-i", "testsrc2=size=96x128:rate=10:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    ], check=True, capture_output=True, timeout=30)
    return row, path


def select_cover(client, row, seconds=.2):
    response = client.post(f"/api/v2/materials/{row['id']}/covers", json={"time": seconds})
    assert response.status_code == 200, response.text
    return response.json()


def test_frames_are_real_immutable_and_have_douyin_variants(client, cover_video):
    row, video = cover_video
    before = video.read_bytes()
    first = select_cover(client, row, .2)
    second = select_cover(client, row, 1.5)
    assert first["id"] != second["id"]
    pictures = []
    for cover in (first, second):
        response = client.get(f"/api/v2/materials/{row['id']}/covers/{cover['id']}")
        assert response.status_code == 200 and response.content.startswith(b"\xff\xd8")
        pictures.append(response.content)
    assert pictures[0] != pictures[1]
    for variant, expected in (("landscape", "1200x900"), ("portrait", "900x1200")):
        path = Covers(client.runtime_home).resolve(row["id"], video, first["id"], variant)
        probe = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)], capture_output=True, check=True)
        assert probe.stdout.decode().strip() == expected
    assert video.read_bytes() == before
    assert not client.app_store.list(kind="publish")


@pytest.mark.parametrize("seconds", [-1, 2, 9999, "NaN", "Infinity"])
def test_invalid_frame_time_does_not_create_cover_or_publish(client, cover_video, seconds):
    row, _ = cover_video
    response = client.post(f"/api/v2/materials/{row['id']}/covers", json={"time": seconds})
    assert response.status_code in (400, 422)
    assert not client.app_store.list(kind="publish")


def test_cover_is_bound_to_its_material_and_file_version(client, cover_video):
    row, path = cover_video
    cover = select_cover(client, row)
    other = material(client, "other.mp4")
    assert client.get(f"/api/v2/materials/{other['id']}/covers/{cover['id']}").status_code == 400
    user = account(client)
    body = {"request_key": "cover-bound-source", "account_ids": [user["id"]],
        "items": [{"material_id": other["id"], "title": "测试", "cover_id": cover["id"]}]}
    assert client.post("/api/v2/publish-batches", json=body).status_code == 400
    path.write_bytes(b"replaced source")
    body["items"][0]["material_id"] = row["id"]
    assert client.post("/api/v2/publish-batches", json=body).status_code == 400
    assert not client.app_store.list(kind="publish")


@pytest.mark.parametrize("platform", [1, 3, 4])
def test_cover_reaches_correct_uploader_and_retries_keep_immutable_selection(client, cover_video, platform):
    row, _ = cover_video
    first = select_cover(client, row)
    user = account(client, platform)
    body = {"request_key": "immutable-cover-test", "account_ids": [user["id"]],
        "items": [{"material_id": row["id"], "title": "测试", "cover_id": first["id"]}]}
    batch = client.post("/api/v2/publish-batches", json=body)
    assert batch.status_code == 202, batch.text
    task = batch.json()["tasks"][0]
    select_cover(client, row, 1.2)

    class Uploader:
        async def main(self):
            paths = [self.thumbnail_landscape_path, self.thumbnail_portrait_path] if platform == 3 else [self.thumbnail_path]
            assert all(first["id"] in path and Path(path).is_file() for path in paths)
            raise RuntimeError("模拟提交前失败")

    assert client.app_store.claim(task["id"])
    with patch("sau_web.adapters.check", new=AsyncMock(return_value=True)), patch("sau_web.adapters.make_uploader", return_value=Uploader()):
        Worker(client.runtime_home, task["id"]).run()
    assert client.app_store.get(task["id"])["status"] == "failed"
    retried = client.post(f"/api/v2/tasks/{task['id']}/retry")
    assert retried.status_code == 202
    assert client.app_store.get(retried.json()["id"])["payload"]["cover_id"] == first["id"]


def test_unsupported_platform_and_post_cover_processing_are_rejected(client, cover_video):
    row, _ = cover_video
    cover = select_cover(client, row)
    user = account(client, 2)
    body = {"request_key": "unsupported-cover-test", "account_ids": [user["id"]],
        "items": [{"material_id": row["id"], "title": "测试", "cover_id": cover["id"]}]}
    response = client.post("/api/v2/publish-batches", json=body)
    assert response.status_code == 400 and "视频号" in response.json()["message"]
    body["account_ids"] = [account(client, 3)["id"]]
    body["items"][0]["audio_edit"] = {"audio_id": 1}
    response = client.post("/api/v2/publish-batches", json=body)
    assert response.status_code == 400 and "先完成配乐" in response.json()["message"]
