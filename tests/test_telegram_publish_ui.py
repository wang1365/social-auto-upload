"""Staged browser publishing against a local app; no platform uploads."""
from pathlib import Path
import shutil
from unittest.mock import Mock, patch

import pytest
from playwright.sync_api import expect, sync_playwright

from sau_core import services
from tests.test_browser_cookie_ui import local_server
from tests.test_covers import cover_video
from tests.test_web import account, client, material
from sau_web.worker import Worker


@pytest.mark.parametrize("source,preprocess", [("youtube", True), ("telegram", False)])
def test_one_step_snapshots_submission_and_publishes_after_page_closes(client, source, preprocess):
    user = account(client)
    for index, platform in enumerate((4, 4, 2, 1)):
        extra = account(client, platform)
        with client.app_store.connect() as conn:
            conn.execute("UPDATE user_info SET userName=?,status=? WHERE id=?", (f"候选账号{index + 1}", 0 if platform in (1, 2) else 1, extra["id"]))
    original = material(client, "downloaded.mp4")
    processed = material(client, "processed.mp4")
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            page.get_by_role("button", name=f"{'YouTube' if source == 'youtube' else 'Telegram'} 链接", exact=True).click()
            page.get_by_role("radio", name="一步下载并上传", exact=True).locator("..").click()
            page.reload()
            expect(page.get_by_role("radio", name="一步下载并上传", exact=True)).to_be_checked()
            submit = page.get_by_role("button", name="下载并上传发布", exact=True)
            expect(submit).to_be_disabled()
            page.get_by_role("textbox", name=f"{'YouTube' if source == 'youtube' else 'Telegram'} 视频链接", exact=True).fill(
                "https://youtu.be/dQw4w9WgXcQ" if source == "youtube" else "https://t.me/example_channel/16003")
            title = page.get_by_placeholder("为这条视频写一个标题")
            title.fill("上一次的发布标题")
            page.route(f"**/api/v2/{source}/title-preview", lambda route: route.fulfill(json={
                "original": "Original video title",
                "translated": "一步发布测试标题",
                "recommendations": [],
                "warning": "",
            }))
            page.get_by_role("button", name="抓取并优化标题", exact=True).click()
            expect(title).to_have_value("一步发布测试标题")
            expect(submit).to_be_disabled()
            page.locator(".account-option").filter(has_text="测试账号").locator(".el-checkbox").click()
            invalid = page.locator('.account-option.invalid')
            expect(invalid).to_have_count(2)
            for checkbox in invalid.get_by_role('checkbox').all():
                expect(checkbox).to_be_disabled()
            assert page.locator('.account-option').evaluate_all("rows => rows.map(r => r.classList.contains('invalid'))") == [False, False, False, True, True]
            expect(page.locator('.account-option').first.get_by_role('img')).to_be_visible()
            page.get_by_placeholder("补充视频介绍，可不填写").fill("本次提交的描述")
            if preprocess:
                page.get_by_role("checkbox", name="启用画面预处理", exact=True).locator("..").click()
                page.get_by_role("button", name="画面参数", exact=True).click()
                settings = page.get_by_role("dialog", name="本次画面预处理", exact=True)
                expect(settings).to_be_visible()
                expect(settings.get_by_role("combobox", name="本次编码方式", exact=True)).to_be_visible()
                settings.get_by_role("button", name="完成设置", exact=True).click()
                expect(settings).not_to_be_visible()
            expect(submit).to_be_enabled()
            for width, height in [(1440, 900), (1366, 768), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width > 780:
                    sizes = page.locator('.workflow-layout').evaluate("e => ({content:e.scrollHeight,visible:e.clientHeight})")
                    assert sizes['content'] <= sizes['visible'] + 1, sizes
                output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output / f"one-step-{source}-{width}.png"), full_page=True)
            submit.click()
            confirmation = page.get_by_role("dialog", name="确认一步下载并上传", exact=True)
            with page.expect_response(lambda r: r.url.endswith(f"/api/v2/{source}/downloads") and r.request.method == "POST") as posted:
                confirmation.get_by_role("button", name="确定", exact=True).click()
            assert posted.value.status == 202, posted.value.text()
            task_id = posted.value.json()["id"]
            task = client.app_store.get(task_id)
            assert task["payload"]["preprocess"] is preprocess
            assert task["payload"]["subtitles"] is False
            job = task["payload"]["publish_jobs"][0]
            assert job["account_id"] == user["id"] and job["title"] == "一步发布测试标题"
            assert job["description"] == "本次提交的描述"
            assert client.app_store.list(kind="publish") == []
            page.close()
            assert not errors
        finally:
            browser.close()
    # Finish through the real worker/store pipeline with isolated mock services.
    client.app_store.create("download", "另一条下载", {"url": "https://youtu.be/abcdefghijk"})
    assert client.app_store.claim(task_id)
    download, processing = Mock(), Mock()
    download.get_youtube_task.return_value = {"status": "success", "materialId": original["id"]}
    processing.get_task.return_value = {"status": "success", "processedMaterialId": processed["id"]}
    with patch.object(services, "DownloadService", return_value=download), patch.object(services, "ProcessingService", return_value=processing):
        Worker(client.runtime_home, task_id).download()
    jobs = client.app_store.list(kind="publish")
    assert len(jobs) == 1
    assert jobs[0]["account_id"] == user["id"] and jobs[0]["payload"]["title"] == job["title"]
    assert jobs[0]["material_id"] == (processed["id"] if preprocess else original["id"])
    client.app_store.finish_download(task_id, {"materialId": original["id"]})
    assert len(client.app_store.list(kind="publish")) == 1


def test_title_fetch_ignores_previous_link_and_preserves_edits_during_fetch(client):
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page()
            page.add_init_script("""(() => {
                const fetch = window.fetch;
                window.pendingTitles = [];
                window.fetch = (url, options) => {
                    if (url !== '/api/v2/youtube/title-preview') return fetch(url, options);
                    return new Promise(resolve => window.pendingTitles.push(resolve));
                };
            })();""")
            page.goto(url + "/publish")
            page.get_by_role("button", name="YouTube 链接", exact=True).click()
            link = page.get_by_role("textbox", name="YouTube 视频链接", exact=True)
            title = page.get_by_role("textbox", name="预填发布标题", exact=True)
            fetch = page.get_by_role("button", name="抓取并优化标题", exact=True)
            link.fill("https://youtu.be/dQw4w9WgXcQ")
            fetch.click()
            page.wait_for_function("window.pendingTitles.length === 1")
            link.fill("https://www.youtube.com/shorts/S_s0RJ19Ex4")
            fetch.click()
            page.wait_for_function("window.pendingTitles.length === 2")
            page.evaluate("""async () => {
                window.pendingTitles[0](Response.json({original: '旧链接标题', recommendations: []}));
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            }""")
            expect(title).to_have_value("")
            expect(fetch).to_be_disabled()
            title.fill("等待时手动填写的标题")
            page.evaluate("""() => window.pendingTitles[1](Response.json({
                original: '新链接标题', recommendations: ['推荐标题'], warning: ''
            }))""")
            expect(page.get_by_role("button", name="推荐标题", exact=True)).to_be_visible()
            expect(title).to_have_value("等待时手动填写的标题")
            expect(fetch).to_be_enabled()
            assert not client.app_store.list()
        finally:
            browser.close()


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
            field.fill("https://t.me/example_channel/16002" if source == "telegram" else "https://youtu.be/dQw4w9WgXcQ")
            title = page.get_by_role("textbox", name="预填发布标题", exact=True)
            title.fill("上一个视频的标题")
            field.fill("https://t.me/example_channel/16003" if source == "telegram" else "https://www.youtube.com/shorts/S_s0RJ19Ex4")
            page.get_by_role("button", name="抓取并优化标题", exact=True).click()
            expect(title).to_have_value("测试视频原标题")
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
            title = page.get_by_placeholder("为这条视频写一个标题")
            expect(title).to_have_value("测试视频原标题")
            title.fill("三步发布测试标题")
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
                overflow = page.evaluate(
                    """() => ({
                        width: document.documentElement.scrollWidth,
                        viewport: window.innerWidth,
                        offenders: [...document.querySelectorAll('body *')]
                            .filter((el) => el.getBoundingClientRect().right > window.innerWidth + 1)
                            .slice(0, 6)
                            .map((el) => (el.className || el.tagName).toString().slice(0, 60)),
                    })"""
                )
                assert overflow["width"] <= overflow["viewport"], (width, overflow)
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
