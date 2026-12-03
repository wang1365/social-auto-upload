"""Staged browser publishing against a local app; no platform uploads."""
from pathlib import Path
import shutil
from unittest.mock import patch

import pytest
from playwright.sync_api import expect, sync_playwright

from sau_core import services
from tests.test_browser_cookie_ui import local_server
from tests.test_covers import cover_video
from tests.test_web import account, client, material


@pytest.mark.parametrize("source", ["telegram", "youtube"])
def test_download_process_choose_cover_then_explicitly_upload(client, cover_video, source):
    user = account(client)
    row, original_path = cover_video
    final_row = material(client, "processed-video.mp4")
    with client.app_store.connect() as conn:
        stored = conn.execute("SELECT file_path FROM file_records WHERE id=?", (final_row["id"],)).fetchone()
    shutil.copyfile(original_path, services.VIDEO_DIR / stored["file_path"])
    errors = []
    metadata = "extract_telegram_metadata" if source == "telegram" else "extract_video_metadata"
    with patch.object(services, metadata, return_value={"title": "测试视频原标题"}), local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            page.get_by_role("button", name="Telegram 链接" if source == "telegram" else "YouTube 链接", exact=True).click()
            field = page.get_by_role("textbox", name="Telegram 视频链接" if source == "telegram" else "YouTube 视频链接", exact=True)
            field.fill("https://t.me/example_channel/16003" if source == "telegram" else "https://youtu.be/dQw4w9WgXcQ")
            with page.expect_response(lambda r: r.url.endswith(f"/api/v2/{source}/title-preview")):
                page.get_by_role("button", name="抓取并优化标题", exact=True).click()
            with page.expect_response(lambda r: r.url.endswith(f"/api/v2/{source}/downloads") and r.request.method == "POST") as posted:
                page.get_by_role("button", name="开始下载", exact=True).click()
            assert posted.value.status == 202, posted.value.text()
            task_id = posted.value.json()["id"]
            task = client.app_store.get(task_id)
            assert task["payload"]["publish_jobs"] == []
            assert task["payload"]["preprocess"] is False and task["payload"]["subtitles"] is False
            assert not client.app_store.list(kind="publish")
            # Another unrelated task cannot change the draft attached to this download.
            client.app_store.create("download", "另一条任务", {"url": "https://youtu.be/abcdefghijk", "subtitles": False})
            page.reload()
            expect(page.get_by_role("heading", name="下载进度", exact=True)).to_be_visible()
            assert client.app_store.claim(task_id)
            client.app_store.finish_download(task_id, {"materialId": row["id"]})
            expect(page.get_by_role("heading", name="预处理设置", exact=True)).to_be_visible(timeout=10000)
            assert not client.app_store.list(kind="publish")
            page.get_by_role("checkbox", name="启用画面预处理", exact=True).locator("..").click()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/processing") and r.request.method == "POST") as processing:
                page.get_by_role("button", name="开始预处理", exact=True).click()
            assert processing.value.status == 202, processing.value.text()
            processing_id = processing.value.json()["id"]
            assert client.app_store.get(processing_id)["payload"].get("publish_jobs", []) == []
            assert not client.app_store.list(kind="publish")
            page.reload()
            expect(page.get_by_role("heading", name="预处理进度", exact=True)).to_be_visible()
            assert client.app_store.claim(processing_id)
            if source == "youtube":
                client.app_store.update(processing_id, status="failed", phase="模拟预处理失败", error="本地模拟处理错误")
                expect(page.get_by_role("button", name="重试此步骤", exact=True)).to_be_visible(timeout=10000)
                expect(page.get_by_role("button", name="上传发布", exact=True)).to_have_count(0)
                assert not client.app_store.list(kind="publish")
                with page.expect_response(lambda r: r.url.endswith(f"/tasks/{processing_id}/retry")) as retried:
                    page.get_by_role("button", name="重试此步骤", exact=True).click()
                processing_id = retried.value.json()["id"]
                assert client.app_store.claim(processing_id)
            client.app_store.update(processing_id, status="succeeded", result={"processedMaterialId": final_row["id"]})
            expect(page.get_by_role("heading", name="设置视频封面", exact=True)).to_be_visible(timeout=10000)
            page.locator(".account-option .el-checkbox").first.click()
            page.get_by_placeholder("为这条视频写一个标题").fill("三步发布测试标题")
            page.get_by_role("spinbutton", name="封面时间（秒）", exact=True).fill("0.5")
            with page.expect_response(lambda r: r.url.endswith(f"/api/v2/materials/{final_row['id']}/covers") and r.request.method == "POST") as selected:
                page.get_by_role("button", name="使用当前画面作为封面", exact=True).click()
            assert selected.value.status == 200, selected.value.text()
            cover_id = selected.value.json()["id"]
            expect(page.get_by_alt_text("已选视频封面", exact=True)).to_be_visible()
            assert not client.app_store.list(kind="publish")
            page.reload()
            expect(page.get_by_alt_text("已选视频封面", exact=True)).to_have_attribute("src", f"/api/v2/materials/{final_row['id']}/covers/{cover_id}?variant=source")
            expect(page.get_by_placeholder("为这条视频写一个标题")).to_have_value("三步发布测试标题")
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            for width, height in [(1440, 1000), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.screenshot(path=str(output / f"publish-cover-{source}-{width}.png"), full_page=True, animations="disabled")
            page.get_by_role("button", name="上传发布", exact=True).click()
            confirmation = page.get_by_role("dialog", name="确认上传发布", exact=True)
            with page.expect_response(lambda r: r.url.endswith("/api/v2/publish-batches") and r.request.method == "POST") as submitted:
                confirmation.get_by_role("button", name="确定", exact=True).click()
            assert submitted.value.status == 202, submitted.value.text()
            tasks = client.app_store.list(kind="publish")
            assert len(tasks) == 1 and tasks[0]["account_id"] == user["id"]
            assert tasks[0]["payload"]["cover_id"] == cover_id
            assert tasks[0]["payload"]["material_id"] == final_row["id"]
            assert not errors
        finally:
            browser.close()
