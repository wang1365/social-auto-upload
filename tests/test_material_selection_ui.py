"""Shared material selection stays enabled except in the single-video picker."""

from pathlib import Path
import shutil
import subprocess
import time

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_browser_cookie_ui import local_server
from tests.test_web import client, material  # noqa: F401


def test_library_publish_selection_survives_reload_and_merges_existing_draft(client):
    for filename in ("first.mp4", "second.mp4"):
        material(client, filename)
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            cards = page.locator(".selected-material")
            rows = page.get_by_role("row")
            next_step = page.get_by_role("button", name="下一步：预处理", exact=True)
            page.goto(url + "/materials")
            rows.filter(has_text="first").get_by_role("button", name="发布", exact=True).click()
            expect(next_step).to_be_enabled()
            page.reload()
            expect(cards).to_have_count(1)
            expect(cards).to_contain_text("first.mp4")

            # Re-select the first video alongside a new one. Keep the original only once.
            page.get_by_role("link", name="素材库", exact=True).click()
            for title in ("first", "second"):
                rows.filter(has_text=title).locator(".el-checkbox").click()
            page.get_by_role("button", name="去发布", exact=True).click()
            expect(next_step).to_be_enabled()
            expect(cards).to_have_count(2)
            page.reload()
            expect(cards).to_have_count(2)
            expect(cards.filter(has_text="first.mp4")).to_have_count(1)
            expect(cards.filter(has_text="second.mp4")).to_have_count(1)
            assert not client.app_store.list(kind="publish")
        finally:
            browser.close()


def test_publish_material_selection_across_pages_and_picker_modes(client):
    for index in range(21):
        material(client, f"selection-{index:02d}.mp4")
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            page.get_by_role("button", name="选择素材", exact=True).click()
            picker = page.get_by_role("dialog", name="选择视频素材", exact=True)
            expect(picker.locator(".el-table__body tr")).to_have_count(20)
            expect(picker.locator(".el-table__header .el-checkbox")).to_be_visible()
            picker.locator(".el-table__body .el-checkbox").first.click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 1 条")
            picker.locator(".el-pager li").filter(has_text="2").click()
            expect(picker.locator(".el-table__body tr")).to_have_count(1)
            picker.locator(".el-table__body .el-checkbox").first.click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 2 条")
            picker.locator(".el-pager li").filter(has_text="1").click()
            expect(picker.locator(".el-table__body tr")).to_have_count(20)
            expect(picker.locator(".el-table__body input[type=checkbox]").first).to_be_checked()
            picker.get_by_role("button", name="确定选择", exact=True).click()
            expect(page.locator(".selected-material")).to_have_count(2)
            page.get_by_role("button", name="选择素材", exact=True).click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 2 条")
            picker.locator(".el-table__header .el-checkbox").click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 21 条")
            picker.locator(".el-table__header .el-checkbox").click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 1 条")
            picker.get_by_role("button", name="确定选择", exact=True).click()
            expect(page.locator(".selected-material")).to_have_count(1)
            page.reload()
            expect(page.locator(".selected-material")).to_have_count(1)
            page.get_by_role("button", name="选择素材", exact=True).click()
            expect(picker.locator(".dialog-selection")).to_have_text("已选 1 条")
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "publish-material-selection.png"), animations="disabled")
            picker.get_by_role("button", name="取消", exact=True).click()
            page.goto(url + "/materials")
            page.locator(".material-browser .el-table__body .el-checkbox").first.click()
            expect(page.locator(".selection-bar")).to_contain_text("已选 1 条素材")
            page.goto(url + "/processing")
            page.get_by_role("button", name="从素材库选择", exact=True).click()
            single_picker = page.get_by_role("dialog", name="选择待处理视频", exact=True)
            expect(single_picker.locator(".el-table__header .el-checkbox")).to_have_count(0)
            single_picker.get_by_role("button", name="选择此视频", exact=True).first.click()
            expect(single_picker).not_to_be_visible()
            expect(page.get_by_role("region", name="待处理视频")).to_contain_text("selection-")
            assert not client.app_store.list(kind="publish")
            assert not errors
        finally:
            browser.close()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_publish_upload_local_videos_preserves_draft_and_recovers_from_errors(client, tmp_path):
    source = tmp_path / "upload-first.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=0x204060:s=320x240:d=0.3", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True, timeout=30)
    other = tmp_path / "upload-second.mp4"
    shutil.copyfile(source, other)
    invalid = tmp_path / "invalid-video.txt"
    invalid.write_text("not a video", encoding="utf-8")
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            upload_button = page.get_by_role("button", name="上传本地视频", exact=True)
            expect(upload_button).to_be_enabled()
            pending = []
            page.route("**/api/v2/materials", lambda route: pending.append(route) if route.request.method == "POST" else route.continue_())
            with page.expect_file_chooser() as chosen:
                upload_button.click()
            assert chosen.value.is_multiple()
            chosen.value.set_files([source, other])
            expect(page.locator(".publish-import-progress")).to_contain_text("正在上传 2 条视频")
            expect(page.get_by_role("button", name="YouTube 链接", exact=True)).to_be_disabled()
            expect(page.get_by_role("button", name="选择素材", exact=True)).to_be_disabled()
            # The UI enters its uploading state before the network route fires.
            deadline = time.monotonic() + 5
            while not pending and time.monotonic() < deadline:
                page.wait_for_timeout(25)  # Dispatch the intercepted request callback.
            assert len(pending) == 1
            with page.expect_response(lambda r: r.url.endswith("/api/v2/materials") and r.request.method == "POST") as imported:
                pending.pop().continue_()
            assert imported.value.status == 201
            page.unroute("**/api/v2/materials")
            expect(page.locator(".selected-material")).to_have_count(2)
            expect(upload_button).to_be_enabled()
            expect(page.locator('input[aria-label="上传本地视频文件"]')).to_have_value("")
            expect(page.locator(".publish-import-progress")).to_have_count(0)
            page.get_by_role("button", name="下一步：预处理", exact=True).click()
            page.get_by_role("button", name="跳过预处理，进入上传", exact=True).click()
            page.get_by_placeholder("为这条视频写一个标题").fill("保留已编辑的标题")
            page.get_by_role("button", name="上一步：预处理", exact=True).click()
            page.get_by_role("button", name="上一步：内容来源", exact=True).click()
            # Append another upload without replacing the selected videos or copy.
            with page.expect_file_chooser() as chosen:
                upload_button.click()
            chosen.value.set_files(source)
            expect(page.locator(".selected-material")).to_have_count(3)
            expect(page.locator(".selected-material").first).to_contain_text("保留已编辑的标题")
            expect(upload_button).to_be_enabled()
            # Unsupported files show the backend error and leave the draft intact.
            with page.expect_response(lambda r: r.url.endswith("/api/v2/materials") and r.request.method == "POST") as failed:
                page.locator('input[aria-label="上传本地视频文件"]').set_input_files(invalid)
            assert failed.value.status == 400
            expect(page.get_by_text("不支持的视频格式：invalid-video.txt", exact=True)).to_be_visible()
            expect(upload_button).to_be_enabled()
            expect(page.locator('input[aria-label="上传本地视频文件"]')).to_have_value("")
            expect(page.locator(".selected-material")).to_have_count(3)
            page.reload()
            expect(page.locator(".selected-material")).to_have_count(3)
            expect(page.locator(".selected-material").first).to_contain_text("保留已编辑的标题")
            assert len(client.get("/api/v2/materials").json()["items"]) == 3
            assert source.exists() and other.exists()
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            for width, height in [(1440, 900), (1280, 720), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                expect(upload_button).to_be_in_viewport()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.screenshot(path=str(output / f"publish-local-upload-{width}.png"), full_page=True, animations="disabled")
            assert not client.app_store.list(kind="publish")
            assert not errors
        finally:
            browser.close()
