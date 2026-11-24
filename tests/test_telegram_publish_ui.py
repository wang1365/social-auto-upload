"""Telegram compose flow against a local app; no real downloads or publishing."""
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from sau_core import services
from tests.test_browser_cookie_ui import local_server
from tests.test_web import account, client  # noqa: F401


def test_telegram_compose_validates_link_preserves_drafts_and_queues_pipeline(client):
    user = account(client)
    errors = []
    with patch.object(services, "extract_telegram_metadata", return_value={"title": "Telegram 原始标题"}), \
         local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/publish")
            page.get_by_role("button", name="Telegram 链接", exact=True).click()
            field = page.get_by_role("textbox", name="Telegram 视频链接", exact=True)
            field.fill("https://t.me/c/1234/16003")
            fetch = page.get_by_role("button", name="抓取并优化标题", exact=True)
            expect(fetch).to_be_disabled()
            field.fill("https://t.me/example_channel/16003")
            fetch.click()
            expect(page.get_by_placeholder("为这条视频写一个标题")).to_have_value("Telegram 原始标题")
            expect(page.get_by_role("checkbox", name="下载可用字幕", exact=True)).to_have_count(0)
            page.get_by_role("button", name="YouTube 链接", exact=True).click()
            page.get_by_role("textbox", name="YouTube 视频链接", exact=True).fill("https://youtu.be/dQw4w9WgXcQ")
            page.get_by_placeholder("为这条视频写一个标题").fill("YouTube 独立草稿")
            page.get_by_role("checkbox", name="下载可用字幕", exact=True).locator("..").click()
            page.get_by_role("button", name="Telegram 链接", exact=True).click()
            expect(field).to_have_value("https://t.me/example_channel/16003")
            expect(page.get_by_placeholder("为这条视频写一个标题")).to_have_value("Telegram 原始标题")
            page.get_by_role("checkbox", name="发布前预处理", exact=True).locator("..").click()
            page.get_by_role("button", name="配置本次预处理参数", exact=True).click()
            config = page.get_by_role("dialog", name="本次预处理参数", exact=True)
            expect(config).to_be_visible()
            config.get_by_role("button", name="完成配置", exact=True).click()
            page.locator(".account-option .el-checkbox").first.click()
            page.get_by_placeholder("为这条视频写一个标题").fill("Telegram 发布标题")
            page.reload()
            expect(page.get_by_role("button", name="Telegram 链接", exact=True)).to_have_attribute("aria-pressed", "true")
            expect(field).to_have_value("https://t.me/example_channel/16003")
            expect(page.get_by_placeholder("为这条视频写一个标题")).to_have_value("Telegram 发布标题")
            expect(page.get_by_role("checkbox", name="发布前预处理", exact=True)).to_be_checked()
            button = page.get_by_role("button", name="下载并发布", exact=True)
            expect(button).to_be_enabled()
            output = Path(__file__).resolve().parents[1] / ".cache" / "web-qa"
            output.mkdir(parents=True, exist_ok=True)
            for width, height in [(1440, 1000), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.screenshot(path=str(output / f"telegram-publish-{width}.png"), full_page=True, animations="disabled")
            button.click()
            confirmation = page.get_by_role("dialog", name="确认立即发布", exact=True)
            expect(confirmation).to_contain_text("Telegram")
            with page.expect_response(lambda r: r.url.endswith("/api/v2/telegram/downloads") and r.request.method == "POST") as posted:
                confirmation.get_by_role("button", name="确定", exact=True).click()
            assert posted.value.status == 202, posted.value.text()
            task = client.app_store.get(posted.value.json()["id"])
            assert task["kind"] == "download" and task["status"] == "queued"
            assert task["payload"]["source"] == "telegram"
            assert task["payload"]["url"] == "https://t.me/example_channel/16003?single=1"
            assert task["payload"]["subtitles"] is False
            assert task["payload"]["preprocess"] is True
            assert task["payload"]["publish_jobs"][0]["account_id"] == user["id"]
            assert task["payload"]["publish_jobs"][0]["title"] == "Telegram 发布标题"
            assert not client.app_store.list(kind="publish")
            assert not errors
        finally:
            browser.close()
