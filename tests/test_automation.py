"""All media, session keys, channel results and receipts are local fixtures."""

import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest

from sau_web import agent_harness, agent_jobs, agent_media
from sau_web.agent_models import Settings
from sau_web.worker import Worker
from tests.test_web import account, material
from tests.test_web import client as client  # noqa: PLC0414 - shared pytest fixture

API = "/api/v2"
URL = "https://www.youtube.com/watch?v=abcdefghijk"
CHANNEL = "https://www.youtube.com/@testing"
COPIES = {str(i): {"title": f"平台{i}", "tags": ["视频"]} for i in range(1, 5)}


def get(c, path):
    response = c.get(API + path)
    assert response.status_code == 200, response.text
    return response.json()


def post(c, path, data=None):
    response = c.post(API + path, json=data)
    assert response.is_success, response.text
    return response.json()


def finish(client, task, result):
    assert client.app_store.claim(task)
    client.app_store.update(task, status="succeeded", result=result)
    client.app.state.automation.tick()


def work(client, task):
    assert client.app_store.claim(task)
    Worker(client.runtime_home, task).run()
    data = client.app_store.get(task)
    assert data["status"] == "succeeded", data
    client.app.state.automation.tick()
    return data["result"]


def test_chat_is_bounded_to_supplied_inputs_and_no_secret(client, monkeypatch):
    monkeypatch.setattr(agent_harness, "installed", lambda: False)
    res = client.put(API + "/agent/settings", json={"api_key": "fake-secret", "daily_calls": 2})
    assert res.is_success and "fake-secret" not in res.text
    assert client.put(API + "/agent/settings", json={"daily_calls": 2}).json()["has_key"]
    monkeypatch.setattr(
        agent_harness,
        "invoke",
        lambda *a: {
            "message": "收到",
            "prepare": [{"url": URL}],
            "subscription": {"url": CHANNEL, "topic": "技术"},
        },
    )
    response = post(client, "/agent/chat", {"message": "你好"})
    work(client, response["id"])
    assert not get(client, "/workflows")
    assert not get(client, "/subscriptions")
    assert "未创建" in get(client, "/agent/sessions")[0]["messages"][-1]["message"]
    r = post(client, "/agent/chat", {"message": "下载 " + URL, "session_id": response["session_id"]})
    work(client, r["id"])
    run = get(client, "/workflows")[0]
    task = client.app_store.get(run["task"])
    assert task["payload"]["publish_jobs"] == [] and not task["payload"]["preprocess"]
    assert not client.app_store.list(kind="publish")
    assert client.post(API + "/workflows", json={"url": URL}).status_code == 409
    assert client.post(API + "/workflows", json={"url": "http://localhost/file"}).status_code == 422
    assert get(client, "/agent/settings")["used"] == 2
    with pytest.raises(ValueError, match="上限"):
        agent_harness.ask(client.runtime_home, client.app_store, "chat", {})
    assert "fake-secret" not in client.get(API + "/tasks").text


def test_lookup_can_only_summarize(client, monkeypatch):
    monkeypatch.setattr(agent_harness, "installed", lambda: False)
    client.put(API + "/agent/settings", json={"api_key": "fake-secret"})
    source = material(client)

    def model(home, config, prompt, payload):
        if "results" not in payload["data"]:
            return {"message": "查询", "lookups": [{"tool": "search_materials", "query": "视频"}]}
        result = payload["data"]["results"][0]["rows"][0]
        assert "file_path" not in result and result["id"] == source["id"]
        return {"message": "找到素材", "prepare": [{"material_id": source["id"]}]}

    monkeypatch.setattr(agent_harness, "invoke", model)
    response = post(client, "/agent/chat", {"message": "查找视频", "material_ids": [source["id"]]})
    work(client, response["id"])
    assert get(client, "/agent/sessions")[0]["messages"][-1]["message"] == "找到素材"
    assert not get(client, "/workflows")


def test_channel_incremental_scan_and_quota(client, monkeypatch):
    from contextlib import contextmanager

    videos = ["aaaaaaaaaaa"]

    class Fake:
        def extract_info(self, url, download=False):
            if "/watch" in url:
                return {"title": "技术展示", "description": "素材介绍", "duration": 50}
            return {"entries": [{"id": k, "title": k} for k in videos]}

    @contextmanager
    def fake(*args, **kwargs):
        yield Fake()

    monkeypatch.setattr(agent_media, "youtube", fake)
    monkeypatch.setattr(agent_harness, "installed", lambda: False)
    client.put(API + "/agent/settings", json={"provider": "bailian", "api_key": "fake-secret"})
    monkeypatch.setattr(agent_jobs, "ask", lambda *args: {"score": 93, "reason": "科技选题"})
    engine = client.app.state.automation
    sub = post(client, "/subscriptions", {"url": CHANNEL, "topic": "技术", "daily_limit": 1})["id"]

    def scan():
        job = post(client, f"/subscriptions/{sub}/scan")["id"]
        assert post(client, f"/subscriptions/{sub}/scan")["id"] == job
        work(client, job)

    scan()
    assert not get(client, "/agent/candidates")
    baseline = get(client, "/subscriptions")[0]["last_scan"]
    assert baseline["initial"] and baseline["inspected"] == 1 and baseline["added"] == 0
    assert baseline["baseline_count"] == 1
    assert get(client, f"/subscriptions/{sub}/scans/{baseline['id']}")[0]["outcome"] == "baseline"
    videos[:0] = ["bbbbbbbbbbb", "ccccccccccc"]
    scan()
    entries = get(client, "/agent/candidates")
    assert len(entries) == 2
    scanned = get(client, "/subscriptions")[0]["last_scan"]
    assert scanned["found"] == scanned["added"] == 2
    assert scanned["inspected"] == 3 and not scanned["initial"]
    assert scanned["source"] == "manual"
    for row in entries:
        work(client, row["task"])
    engine.tick()
    scan()
    history = get(client, f"/subscriptions/{sub}/scans")["items"]
    assert [s["found"] for s in history] == [0, 2, 0]
    details = get(client, f"/subscriptions/{sub}/scans/{scanned['id']}")
    assert [v["outcome"] for v in details] == ["added", "added"]
    assert all(v["score"] == 93 for v in details)
    job = post(client, f"/subscriptions/{sub}/scan?history=true")["id"]
    work(client, job)
    latest = get(client, "/subscriptions")[0]["last_scan"]
    assert latest["backfill"] and latest["found"] == 3 and latest["added"] == 1
    assert sorted(v["outcome"] for v in get(client, f"/subscriptions/{sub}/scans/{job}")) == [
        "added", "duplicate", "known",
    ]
    assert len(get(client, "/agent/candidates")) == 3
    assert len(get(client, "/workflows")) == 1
    assert len(client.app_store.list(kind="download")) == 1
    assert (
        client.post(
            API + "/subscriptions", json={"url": "https://example.org/@test", "topic": "x"}
        ).status_code
        == 422
    )


def test_channel_url_accepts_encoded_unicode_handle_and_removes_feed_suffix(client):
    response = client.post(
        API + "/subscriptions",
        json={
            "url": "https://www.youtube.com/@%E9%AD%94%E5%BD%A2%E4%B8%96%E7%95%8C/shorts",
            "topic": "原神游戏视频",
        },
    )

    assert response.status_code == 200, response.text
    assert get(client, "/subscriptions")[0]["url"] == "https://www.youtube.com/@魔形世界"


def test_scan_history_separates_channels_and_handles_failed_checks(client):
    a, b = [post(client, "/subscriptions", {"url": CHANNEL + name, "topic": "技术"})["id"]
            for name in ("one", "two")]
    engine = client.app.state.automation
    engine.tick()
    subs = {s["id"]: s for s in get(client, "/subscriptions")}
    first = subs[a]["task"]
    assert subs[a]["last_scan"]["source"] == "scheduled"
    assert subs[a]["last_scan"]["status"] == "queued"
    assert client.get(API + f"/subscriptions/{b}/scans/{first}").status_code == 404
    assert client.app_store.claim(first)
    client.app_store.update(first, status="succeeded", result={"cursor": {"videos": []}, "items": []})
    assert get(client, f"/subscriptions/{a}/scans")["items"][0]["status"] == "processing"
    engine.tick()
    for _ in range(10):
        task = post(client, f"/subscriptions/{a}/scan")["id"]
        client.app_store.update(task, status="failed", error="读取频道失败")
        engine.tick()
    page = get(client, f"/subscriptions/{a}/scans")
    assert page["has_more"] and len(page["items"]) == 10
    assert page["items"][0]["error"] == "读取频道失败"
    assert get(client, f"/subscriptions/{a}/scans?page=2")["items"][0]["id"] == first
    assert len(get(client, f"/subscriptions/{b}/scans")["items"]) == 1


def test_approval_transaction_rejects_stale_and_duplicate(client):
    original = material(client)
    a, b = account(client, 3), account(client, 1)
    post(client, "/workflows", {"material_id": original["id"], "recipe": {"detect": True}})
    r = get(client, "/workflows")[0]
    finish(client, r["task"], {"regions": [], "requires_review": True})
    assert get(client, "/workflows")[0]["status"] == "correct"
    assert not get(client, "/reviews")
    post(client, f"/workflows/{r['id']}/correct", {"version": 1, "regions": []})
    task = get(client, "/workflows")[0]["task"]
    finish(client, task, {"copies": COPIES})
    assert len(get(client, "/reviews")) == 1
    assert client.delete(API + f"/materials/{original['id']}").status_code == 409
    item = {
        "id": r["id"],
        "material_id": original["id"],
        "version": 1,
        "copies": COPIES,
        "account_ids": [a["id"], b["id"]],
    }

    def approve(*items):
        return client.post(API + "/reviews/approve", json={"items": list(items)})

    assert approve(item).status_code == 409
    item["version"] = 2
    assert approve(item, item).status_code == 409
    assert not client.app_store.list(kind="publish")
    result = approve(item)
    assert result.is_success, result.text
    assert approve(item).status_code == 409
    assert not get(client, "/reviews")
    jobs = client.app_store.list(kind="publish")
    assert len(jobs) == 2
    assert sorted(t["title"] for t in jobs) == ["平台1", "平台3"]
    client.app_store.update(jobs[0]["id"], status="succeeded", result={"confirmed": True})
    client.app_store.update(jobs[1]["id"], status="unknown", result={"attempted": True})
    client.app.state.automation.tick()
    assert get(client, "/workflows")[0]["status"] == "unknown"
    assert client.post(API + f"/workflows/{r['id']}/resume").status_code == 409
    assert len(client.app_store.list(kind="publish")) == 2


def test_manual_approval_ignores_daily_limit(client):
    client.put(API + "/agent/settings", json={"daily_publish_limit": 1})
    aid = account(client, 3)["id"]

    def prepare(filename):
        source = material(client, filename)
        post(client, "/workflows", {"material_id": source["id"]})
        run = get(client, "/workflows")[0]
        finish(client, run["task"], {"copies": COPIES})
        return {
            "id": run["id"],
            "version": 1,
            "material_id": source["id"],
            "copies": COPIES,
            "account_ids": [aid],
        }

    first = prepare("第一条.mp4")
    second = prepare("第二条.mp4")
    assert client.post(API + "/reviews/approve", json={"items": [first]}).is_success
    result = client.post(API + "/reviews/approve", json={"items": [second]})
    assert result.is_success, result.text
    assert len(client.app_store.list(kind="publish")) == 2


def test_video_topics_are_optional_and_allow_previous_limit(client):
    source = material(client)
    user = account(client, 3)
    payload = {
        "request_key": "topic-optional",
        "items": [{
            "material_id": source["id"],
            "title": "标题",
            "tags": [],
        }],
        "account_ids": [user["id"]],
    }
    assert client.post(API + "/publish-batches", json=payload).status_code == 202
    payload["request_key"] = "topic-allow-six"
    payload["items"][0]["tags"] = ["一", "二", "三", "四", "五", "六"]
    assert client.post(API + "/publish-batches", json=payload).status_code == 202


def test_confirmed_accounts_not_retried(client):
    source = material(client)
    accounts = [account(client, i)["id"] for i in (1, 3)]
    post(client, "/workflows", {"material_id": source["id"]})
    run = get(client, "/workflows")[0]
    finish(client, run["task"], {"copies": COPIES})
    first, second = post(
        client,
        "/reviews/approve",
        {
            "items": [
                {
                    "id": run["id"],
                    "version": 1,
                    "material_id": source["id"],
                    "copies": COPIES,
                    "account_ids": accounts,
                }
            ]
        },
    )["task_ids"]
    client.app_store.update(first, status="succeeded", result={"confirmed": True})
    client.app_store.update(second, status="failed")
    client.app.state.automation.tick()
    assert get(client, "/workflows")[0]["status"] == "publish_failed"
    retry = post(client, f"/tasks/{second}/retry")["id"]
    assert post(client, f"/tasks/{second}/retry")["id"] == retry
    finish(client, retry, {"confirmed": True})
    assert get(client, "/workflows")[0]["status"] == "published"
    assert len(client.app_store.list(kind="publish")) == 3


def test_automation_account_switch_and_simulated_receipt_are_separate(client):
    source = material(client)
    aid = account(client, 1)["id"]
    switched = client.put(API + f"/accounts/{aid}/automation", json={"enabled": True})
    assert switched.is_success and switched.json()["automation_enabled"] is True
    post(client, "/workflows", {"material_id": source["id"]})
    run = get(client, "/workflows")[0]
    finish(client, run["task"], {"copies": COPIES})
    result = post(client, "/reviews/approve", {"items": [{
        "id": run["id"], "version": 1, "material_id": source["id"],
        "copies": COPIES, "account_ids": [aid],
    }]})
    assert result["task_ids"]
    task = result["task_ids"][0]
    client.app_store.update(task, status="succeeded", result={"simulated": True, "confirmed": False})
    client.app.state.automation.tick()
    assert get(client, "/workflows")[0]["status"] == "simulated"
    client.put(API + "/agent/settings", json={"simulation": False})
    republish = client.post(API + f"/workflows/{run['id']}/republish")
    assert republish.is_success, republish.text
    new_task = republish.json()["task_ids"][0]
    assert client.app_store.get(new_task)["payload"]["simulation"] is False
    client.app_store.update(new_task, status="succeeded", result={"confirmed": True})
    client.app.state.automation.tick()
    assert get(client, "/workflows")[0]["status"] == "published"


def test_usage_endpoint_and_shanghai_schedule_shape(client):
    settings = get(client, "/agent/settings")
    assert settings["usage"]["calls"] == settings["used"]
    saved = client.put(API + "/agent/settings", json={
        "schedule_enabled": True, "schedule_times": ["07:30", "17:30"],
    })
    assert saved.is_success
    assert saved.json()["schedule_times"] == ["07:30", "17:30"]
    assert get(client, "/agent/usage")["calls"] == saved.json()["used"]


def test_resume_reuses_download_never_falls_back_on_processing_failure(client):
    original = material(client)
    post(client, "/workflows", {"url": URL, "recipe": {"use_defaults": True}})
    r = get(client, "/workflows")[0]
    finish(client, r["task"], {"materialId": original["id"]})
    process = get(client, "/workflows")[0]
    assert process["status"] == "processing"
    assert client.app_store.claim(process["task"])
    client.app_store.recover()
    client.app.state.automation.tick()
    assert get(client, "/workflows")[0]["status"] == "failed"
    assert not get(client, "/reviews")
    post(client, f"/workflows/{r['id']}/resume")
    assert len(client.app_store.list(kind="download")) == 1
    assert len(client.app_store.list(kind="processing")) == 2
    assert not client.app_store.list(kind="publish")


def test_fixed_logo_calibration():
    # The acceptance set is synthetic. Static scenes and subtitles must abstain.
    rng = np.random.default_rng(41)
    hits = 0
    for i in range(24):
        h, w = (240, 426) if i % 2 else (426, 240)
        x = round(w * (0.75 if i % 3 else 0.04))
        y = round(h * (0.83 if i % 5 else 0.04))
        a, b = round(0.18 * w), round(0.08 * h)
        frames = []
        for n in range(14):
            frame = np.full((h, w), rng.integers(0, 166), np.uint8)
            cv2.rectangle(frame, (x, y), (x + a, y + b), 255, 2)
            frames.append(frame)
        result = agent_media.estimate(frames)
        if not result["requires_review"]:
            roi = result["regions"][0]
            assert abs(roi["x"] - 100 * x / w) < 3 and abs(roi["y"] - 100 * y / h) < 3
            assert abs(roi["width"] - 100 * a / w) < 5 and abs(roi["height"] - 100 * b / h) < 5
            hits += 1
    assert hits >= 23
    assert agent_media.estimate([frames[0]] * 18)["requires_review"]
    assert agent_media.estimate([rng.integers(0, 255, (320, 180), np.uint8) for _ in range(18)])[
        "requires_review"
    ]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg unavailable")
def test_real_local_processing_and_copy(client, monkeypatch, tmp_path):
    source = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:duration=2",
            "-c:v",
            "libx264",
            str(source),
        ],
        check=True,
        timeout=30,
    )
    res = client.post(API + "/materials", files={"files": ("clip.mp4", source.read_bytes(), "video/mp4")})
    original = res.json()[0]["id"]
    logo = get(client, "/logos")[0]["asset_id"]
    monkeypatch.setattr(agent_jobs, "ask", lambda *args: json.loads(json.dumps(COPIES)))
    post(client, "/workflows", {"material_id": original, "recipe": {"detect": True, "logo_id": logo}})
    work(client, get(client, "/workflows")[0]["task"])
    r = get(client, "/workflows")[0]
    if r["status"] == "correct":
        post(
            client,
            f"/workflows/{r['id']}/correct",
            {"version": 1, "regions": [{"x": 4, "y": 5, "width": 12, "height": 10}]},
        )
    work(client, get(client, "/workflows")[0]["task"])
    work(client, get(client, "/workflows")[0]["task"])
    review = get(client, "/reviews")[0]
    assert review["original"] == original != review["final"]
    assert review["copies"]["3"]["cover_id"] and "cover_id" not in review["copies"]["2"]
    assert not client.app_store.list(kind="publish")


@pytest.mark.skipif(not agent_harness.installed(), reason="optional SDK not installed")
def test_sdk_tools_restricted_on_wire(tmp_path):
    requests = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def emit(name, **kwargs):
                self.wfile.write(
                    ("event: " + name + "\ndata: " + json.dumps(dict(type=name, **kwargs)) + "\n\n").encode()
                )

            emit(
                "message_start",
                message={
                    "id": "a",
                    "type": "message",
                    "role": "assistant",
                    "model": "deepseek-flash",
                    "content": [],
                    "usage": {"input_tokens": 3, "output_tokens": 0},
                },
            )
            emit("content_block_start", index=0, content_block={"type": "text", "text": ""})
            emit("content_block_delta", index=0, delta={"type": "text_delta", "text": '{"ok":true}'})
            emit("content_block_stop", index=0)
            emit(
                "message_delta",
                delta={"stop_reason": "end_turn", "stop_sequence": None},
                usage={"output_tokens": 4},
            )
            emit("message_stop")

    with ThreadingHTTPServer(("127.0.0.1", 0), Stub) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            result = agent_harness.invoke(
                tmp_path,
                Settings(provider="deepseek_harness", api_key="dummy").model_copy(
                    update={"base_url": "http://127.0.0.1:" + str(server.server_port)}
                ),
                "测试",
                {},
            )
            assert result == {"ok": True} and len(requests) == 1
            assert not requests[0].get("tools")
        finally:
            server.shutdown()
