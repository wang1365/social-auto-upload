"""Exercise region selection and processing preview using an isolated local video."""
import shutil
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from sau_web.worker import Worker
from tests.test_browser_cookie_ui import local_server
from tests.test_web import client  # noqa: F401


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_select_watermark_region_preview_and_process_without_publishing(client, tmp_path):
    source = tmp_path / "watermark-source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=0x204060:s=320x240:d=1", "-vf",
                    "drawbox=x=240:y=24:w=48:h=24:color=white:t=fill", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True, timeout=30)
    with source.open("rb") as stream:
        response = client.post("/api/v2/materials", files=[("files", (source.name, stream, "video/mp4"))])
    assert response.status_code == 201, response.text
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            page.get_by_role("link", name="视频处理", exact=True).click()
            expect(page).to_have_url(url + "/processing")
            expect(page.get_by_role("heading", name="视频处理", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="生成新素材", exact=True)).to_be_disabled()
            page.get_by_role("button", name="从素材库选择", exact=True).click()
            picker = page.get_by_role("dialog", name="选择待处理视频", exact=True)
            expect(picker.locator(".el-table__header .el-checkbox")).to_have_count(0)
            picker.get_by_role("button", name="选择此视频", exact=True).first.click()
            expect(page.get_by_role("region", name="待处理视频").get_by_role("heading", name=source.stem)).to_be_visible()
            # Existing material actions also lead to the dedicated workspace.
            page.goto(url + "/materials")
            page.get_by_role("button", name="更多", exact=True).first.click()
            page.get_by_role("menuitem", name="处理视频", exact=True).click()
            expect(page).to_have_url(url + "/processing?material=" + str(response.json()[0]["id"]) + "&mode=process")
            dialog = page.get_by_role("region", name="处理参数", exact=True)
            dialog.get_by_role("switch", name="去水印", exact=True).locator("..").click()
            parameters = dialog
            dialog = page.get_by_role("dialog", name="去水印设置", exact=True)
            expect(dialog.locator(".watermark-box")).to_have_count(1)
            for name, value in [("距左", "73"), ("距上", "8"), ("宽度", "20"), ("高度", "15")]:
                field = dialog.get_by_role("spinbutton", name=f"水印区域 1 {name}", exact=True)
                field.fill(value)
                field.press("Tab")
            expect(dialog.locator(".watermark-canvas video")).to_have_js_property("videoWidth", 320)
            dialog.get_by_role("button", name="在画面上框选", exact=True).click()
            editor = page.get_by_role("dialog", name="全屏框选水印区域", exact=True)
            expect(editor).to_be_visible()
            canvas = editor.locator(".watermark-canvas")
            editor.evaluate("async el => { await Promise.allSettled(el.getAnimations().map(a => a.finished)); }")
            canvas.scroll_into_view_if_needed()
            box = canvas.bounding_box()
            page.mouse.move(box["x"] + box["width"] * .1, box["y"] + box["height"] * .6)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * .3, box["y"] + box["height"] * .8, steps=5)
            page.mouse.up()
            expect(editor.locator(".watermark-box")).to_have_count(2)
            editor.get_by_role("button", name="删除水印区域 2", exact=True).click()
            editor.get_by_role("button", name="确认区域", exact=True).click()
            expect(editor).not_to_be_visible()
            canvas = dialog.locator(".watermark-canvas")
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            canvas.scroll_into_view_if_needed()
            page.screenshot(path=str(output / "watermark-regions.png"), full_page=True, animations="disabled")
            # Isolate watermark repair so the preview and final output are easy to compare.
            dialog.get_by_role("button", name="完成", exact=True).click()
            dialog = parameters
            for label in ["片头与片尾裁剪", "轻微变速", "画面裁剪", "粉色滤镜", "随机抽帧", "边缘保护", "扫光效果"]:
                switch = dialog.get_by_role("switch", name=label, exact=True)
                if switch.get_attribute("aria-checked") == "true":
                    switch.locator("..").click()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/processing-previews") and r.request.method == "POST") as posted:
                dialog.get_by_role("button", name="生成前 10 秒预览", exact=True).click()
            assert posted.value.status == 202
            task_id = posted.value.json()["id"]
            assert client.app_store.claim(task_id)
            Worker(client.runtime_home, task_id).run()
            assert client.app_store.get(task_id)["status"] == "succeeded"
            preview = page.get_by_role("dialog", name="预处理效果预览", exact=True)
            expect(preview).to_be_visible(timeout=15000)
            expect(preview.locator("video")).to_have_js_property("videoWidth", 320)
            page.screenshot(path=str(output / "watermark-preview.png"), full_page=True, animations="disabled")
            preview.locator("button.el-dialog__headerbtn").click()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/processing") and r.request.method == "POST") as posted:
                page.get_by_role("button", name="生成新素材", exact=True).click()
            assert posted.value.status == 202
            processing_id = posted.value.json()["id"]
            task = client.app_store.get(processing_id)
            assert task["payload"]["config"]["watermarkRegions"] == [{"x": 73, "y": 8, "width": 20, "height": 15}]
            assert client.app_store.claim(processing_id)
            Worker(client.runtime_home, processing_id).run()
            assert client.app_store.get(processing_id)["status"] == "succeeded"
            assert len(client.get("/api/v2/materials").json()["items"]) == 2
            assert not client.app_store.list(kind="publish")
            expect(page.get_by_role("region", name="视频处理记录")).to_be_visible()
            expect(page.get_by_role("region", name="视频处理记录").get_by_text("已完成", exact=True).first).to_be_visible(timeout=15000)
            page.screenshot(path=str(output / "processing-history.png"), full_page=True, animations="disabled")
            page.goto(url + "/settings")
            page.get_by_role("button", name="视频处理", exact=True).click()
            page.get_by_role("switch", name="去水印", exact=True).locator("..").click()
            expect(page.locator(".watermark-box")).to_have_count(1)
            page.get_by_role("dialog", name="去水印设置", exact=True).get_by_role("button", name="完成", exact=True).click()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/settings") and r.request.method == "PUT") as saved:
                page.get_by_role("button", name="保存设置", exact=True).click()
            assert saved.value.status == 200
            assert client.get("/api/v2/settings").json()["videoProcessing"]["watermarkEnabled"] is True
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator(".watermark-options").scroll_into_view_if_needed()
            page.screenshot(path=str(output / "watermark-mobile.png"), full_page=True, animations="disabled")
            assert not errors
        finally:
            browser.close()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_fullscreen_portrait_selection_apply_cancel_and_resize(client, tmp_path):
    source = tmp_path / "portrait-watermark.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=0x204060:s=360x640:d=2", "-vf",
                    "drawbox=x=270:y=32:w=72:h=64:color=white:t=fill",
                    "-c:v", "libx264", str(source)],
                   check=True, capture_output=True, timeout=30)
    with source.open("rb") as stream:
        response = client.post("/api/v2/materials", files=[("files", (source.name, stream, "video/mp4"))])
    assert response.status_code == 201
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/processing?material=" + str(response.json()[0]["id"]))
            page.get_by_role("switch", name="去水印", exact=True).locator("..").click()
            options = page.get_by_role("dialog", name="去水印设置", exact=True)
            expect(options.locator("video")).to_have_js_property("videoWidth", 360)
            # Open at the current frame; modal edits remain separate until confirmed.
            options.locator("video").evaluate("v => { v.currentTime = 0.5; }")
            options.get_by_role("button", name="在画面上框选", exact=True).click()
            editor = page.get_by_role("dialog", name="全屏框选水印区域", exact=True)
            expect(editor).to_be_visible()
            expect(editor.locator("video")).to_have_js_property("videoWidth", 360)
            page.wait_for_function("() => document.querySelector('.watermark-editor video').currentTime >= 0.49")
            canvas = editor.locator(".watermark-canvas")
            page.wait_for_function("() => document.querySelector('.watermark-editor .watermark-canvas').clientHeight > 700")
            editor.evaluate("async el => { await Promise.allSettled(el.getAnimations().map(a => a.finished)); }")
            bounds = canvas.bounding_box()
            assert bounds["height"] > 700
            assert abs(bounds["width"] / bounds["height"] - 360 / 640) < .01
            assert abs(editor.bounding_box()["height"] - 1000) < 1
            page.mouse.move(bounds["x"] + bounds["width"] * .1, bounds["y"] + bounds["height"] * .6)
            page.mouse.down()
            page.mouse.move(bounds["x"] + bounds["width"] * .3, bounds["y"] + bounds["height"] * .8, steps=5)
            page.mouse.up()
            expect(editor.locator(".watermark-box")).to_have_count(2)
            for label, expected in [("距左", 10), ("距上", 60), ("宽度", 20), ("高度", 20)]:
                value = editor.get_by_role("spinbutton", name=f"水印区域 2 {label}", exact=True).input_value()
                assert abs(float(value) - expected) < .1
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "watermark-fullscreen-portrait.png"), animations="disabled")
            editor.get_by_role("button", name="取消", exact=True).click()
            expect(editor).not_to_be_visible()
            expect(options.locator(".watermark-box")).to_have_count(1)
            options.get_by_role("button", name="在画面上框选", exact=True).click()
            field = editor.get_by_role("spinbutton", name="水印区域 1 距左", exact=True)
            field.fill("70")
            field.press("Tab")
            editor.get_by_role("button", name="确认区域", exact=True).click()
            expect(editor).not_to_be_visible()
            expect(options.get_by_role("spinbutton", name="水印区域 1 距左", exact=True)).to_have_value("70.00")
            # Resizing keeps the video and overlay aligned and the footer accessible.
            options.get_by_role("button", name="在画面上框选", exact=True).click()
            for width, height in [(390, 844), (1000, 600)]:
                page.set_viewport_size({"width": width, "height": height})
                expect(editor).to_be_in_viewport(ratio=1)
                expect(editor.get_by_role("button", name="确认区域", exact=True)).to_be_in_viewport(ratio=1)
                page.wait_for_function("""() => {
                    const stage = document.querySelector('.watermark-editor-stage').getBoundingClientRect();
                    const canvas = document.querySelector('.watermark-editor .watermark-canvas').getBoundingClientRect();
                    return canvas.height > 0 && canvas.height <= stage.height + 1 && canvas.width <= stage.width + 1;
                }""")
                bounds = canvas.bounding_box()
                assert abs(bounds["width"] / bounds["height"] - 360 / 640) < .01
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.screenshot(path=str(output / f"watermark-fullscreen-{width}.png"), animations="disabled")
            editor.locator("button.el-dialog__headerbtn").click()
            expect(editor).not_to_be_visible()
            assert not errors
        finally:
            browser.close()
