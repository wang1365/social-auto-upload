"""抖音双封面：自动各选一帧、可分别替换、草稿与移动端表现（无平台流量）。"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_browser_cookie_ui import local_server
from tests.test_web import account, client  # noqa: F401


def portrait_clip(source: Path):
    """带运动的竖版素材：两个时间点的画面明显不同，便于核对两张封面。"""
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
    ], check=True, capture_output=True, timeout=60)
    return source


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_douyin_dual_covers_pick_two_frames_and_replace_separately(client, tmp_path):
    account(client, 3)  # 抖音账号：只有它有横竖两个封面位
    source = portrait_clip(tmp_path / "dual-cover.mp4")
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            upload = page.get_by_role("button", name="上传本地视频", exact=True)
            expect(upload).to_be_enabled()
            with page.expect_file_chooser() as chosen:
                upload.click()
            with page.expect_response(lambda r: r.url.endswith("/api/v2/materials") and r.request.method == "POST") as imported:
                chosen.value.set_files(source)
            assert imported.value.status == 201, imported.value.text()
            expect(page.locator(".selected-material")).to_have_count(1)
            page.get_by_role("button", name="下一步：预处理", exact=True).click()
            page.get_by_role("button", name="跳过预处理，进入上传", exact=True).click()
            expect(page.get_by_role("heading", name="设置视频封面", exact=True)).to_be_visible(timeout=15000)
            page.locator(".account-option").first.locator(".el-checkbox").click()
            page.get_by_placeholder("为这条视频写一个标题").fill("双封面测试")

            # 开启后自动各选一帧，两个槽位立刻可用
            dual = page.get_by_role("checkbox", name="抖音双封面", exact=True)
            expect(page.locator(".dual-toggle")).to_be_visible()
            expect(page.locator(".dual-toggle")).to_contain_text("横竖各放一张")
            dual.locator("..").click()
            slots = page.locator(".dual-slots figure")
            expect(slots).to_have_count(2)
            portrait = page.get_by_alt_text("抖音竖版封面", exact=True)
            landscape = page.get_by_alt_text("抖音横版封面", exact=True)
            expect(portrait).to_be_visible()
            expect(landscape).to_be_visible()
            first = [portrait.get_attribute("src"), landscape.get_attribute("src")]
            assert first[0] != first[1], first
            output = Path(__file__).resolve().parents[1] / ".cache/web-qa"
            output.mkdir(parents=True, exist_ok=True)
            slots.first.scroll_into_view_if_needed()
            page.locator(".dual-slots").screenshot(path=str(output / "douyin-dual-slots.png"), animations="disabled")

            # 横封面单独换掉，竖封面保持不变
            page.get_by_role("spinbutton", name="封面时间（秒）", exact=True).fill("2.4")
            with page.expect_response(lambda r: r.url.endswith("/covers") and r.request.method == "POST") as replaced:
                slots.nth(1).get_by_role("button", name="用当前画面替换", exact=True).click()
            assert replaced.value.status == 200, replaced.value.text()
            expect(slots.nth(1).locator("img")).not_to_have_attribute("src", first[1])
            expect(slots.nth(0).locator("img")).to_have_attribute("src", first[0])
            page.locator(".dual-slots").screenshot(path=str(output / "douyin-dual-slots-replaced.png"), animations="disabled")

            # 草稿恢复后仍显示两个槽位，不退回单封面视图
            page.reload()
            expect(page.locator(".dual-slots figure")).to_have_count(2, timeout=15000)
            expect(page.locator(".dual-toggle .el-checkbox")).to_have_class(re.compile("is-checked"))
            expect(page.get_by_alt_text("抖音横版封面", exact=True)).to_be_visible()
            assert not client.app_store.list(kind="publish")
            assert not errors, errors

            page.set_viewport_size({"width": 390, "height": 844})
            overflow = page.evaluate("""() => ({
                width: document.documentElement.scrollWidth, viewport: window.innerWidth,
                offenders: [...document.querySelectorAll('body *')]
                    .filter(el => el.getBoundingClientRect().right > innerWidth + 1)
                    .map(el => el.className || el.tagName).slice(0, 6)})""")
            assert overflow["width"] <= overflow["viewport"] + 1, overflow
        finally:
            browser.close()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_douyin_cover_can_compose_local_image_and_download(client, tmp_path):
    account(client, 3)
    source = portrait_clip(tmp_path / "compose-cover.mp4")
    bottom = tmp_path / "bottom.png"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:size=120x80",
            "-frames:v",
            "1",
            str(bottom),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url + "/publish")
            with page.expect_file_chooser() as chosen:
                page.get_by_role("button", name="上传本地视频", exact=True).click()
            with page.expect_response(
                lambda r: r.url.endswith("/api/v2/materials") and r.request.method == "POST"
            ) as imported:
                chosen.value.set_files(source)
            assert imported.value.status == 201, imported.value.text()
            page.get_by_role("button", name="下一步：预处理", exact=True).click()
            page.get_by_role("button", name="跳过预处理，进入上传", exact=True).click()
            expect(page.get_by_role("heading", name="设置视频封面", exact=True)).to_be_visible(
                timeout=15000
            )
            page.locator(".account-option").first.locator(".el-checkbox").click()
            page.get_by_placeholder("为这条视频写一个标题").fill("合成封面测试")
            with page.expect_response(
                lambda r: r.url.endswith("/covers") and r.request.method == "POST"
            ) as selected:
                page.get_by_role("button", name="使用当前画面作为封面", exact=True).click()
            assert selected.value.status == 200, selected.value.text()

            with page.expect_file_chooser() as image_choice:
                page.get_by_role("button", name="上下合成抖音封面", exact=True).click()
            with page.expect_response(
                lambda r: r.url.endswith("/covers/compose") and r.request.method == "POST"
            ) as composed:
                image_choice.value.set_files(bottom)
            assert composed.value.status == 200, composed.value.text()
            link = page.get_by_role("link", name="下载当前封面", exact=True)
            expect(link).to_be_visible()
            with page.expect_download() as download_info:
                link.click()
            download = download_info.value
            output = tmp_path / download.suggested_filename
            download.save_as(output)
            assert output.read_bytes().startswith(b"\xff\xd8")
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height",
                    "-of",
                    "csv=s=x:p=0",
                    str(output),
                ],
                capture_output=True,
                check=True,
            )
            assert probe.stdout.decode().strip() == "900x1200"
            assert not client.app_store.list(kind="publish")
        finally:
            browser.close()
