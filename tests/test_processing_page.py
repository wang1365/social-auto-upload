"""Dedicated processing workspace: import, defaults, shortcuts and narrow layout."""
import shutil
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_browser_cookie_ui import local_server
from tests.test_web import client  # noqa: F401


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_processing_workspace_import_defaults_and_music_shortcut(client, tmp_path):
    source = tmp_path / "local-processing.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=0x204060:s=320x240:d=0.3", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True, timeout=30)
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/processing")
            expect(page.get_by_role("button", name="生成新素材", exact=True)).to_be_disabled()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/materials") and r.request.method == "POST") as imported:
                page.locator('input[aria-label="导入待处理视频"]').set_input_files(source)
            assert imported.value.status == 201
            expect(page.get_by_role("region", name="待处理视频").get_by_role("heading", name=source.stem)).to_be_visible()
            expect(page.get_by_role("button", name="生成新素材", exact=True)).to_be_enabled()
            visual = page.get_by_role("switch", name="画面预处理", exact=True)
            visual.locator("..").click()
            expect(page.get_by_role("button", name="生成新素材", exact=True)).to_be_disabled()
            visual.locator("..").click()
            watermark = page.get_by_role("switch", name="去水印", exact=True)
            watermark.locator("..").click()
            expect(page.locator(".watermark-box")).to_have_count(1)
            page.get_by_role("button", name="使用全局参数", exact=True).click()
            expect(watermark).to_have_attribute("aria-checked", "false")
            expect(page.locator(".watermark-box")).to_have_count(0)
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "processing-workspace.png"), full_page=True, animations="disabled")
            page.goto(url + "/materials")
            page.get_by_role("button", name="更多", exact=True).first.click()
            page.get_by_role("menuitem", name="设置背景音乐", exact=True).click()
            expect(page.get_by_role("switch", name="画面预处理", exact=True)).to_have_attribute("aria-checked", "false")
            expect(page.get_by_role("button", name="生成新素材", exact=True)).to_be_disabled()
            expect(page.get_by_role("button", name="添加音乐", exact=True)).to_be_visible()
            page.get_by_role("switch", name="画面预处理", exact=True).locator("..").click()
            page.get_by_role("switch", name="去水印", exact=True).locator("..").click()
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_role("region", name="处理参数")).to_be_visible()
            page.screenshot(path=str(output / "processing-workspace-mobile.png"), full_page=True, animations="disabled")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors
        finally:
            browser.close()
