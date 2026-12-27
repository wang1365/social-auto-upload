"""抖音/快手「只暂存草稿」：只用本地 HTML 夹具，不发布任何内容。"""
import asyncio

import pytest
from patchright.async_api import async_playwright

from uploader.douyin_uploader.main import DouYinVideo
from uploader.ks_uploader.main import KSVideo
from uploader.tencent_uploader.main import TencentVideo
from sau_web.adapters import make_uploader

DOUYIN_POST_URL = "https://creator.douyin.com/creator-micro/content/post/video"
KUAISHOU_PUBLISH_URL = "https://cp.kuaishou.com/article/publish/video"


def douyin_video(tmp_path, **kwargs):
    return DouYinVideo("测试", str(tmp_path / "video.mp4"), [], 0, str(tmp_path / "cookie.json"), **kwargs)


def kuaishou_video(tmp_path, **kwargs):
    return KSVideo("测试", tmp_path / "video.mp4", [], 0, tmp_path / "cookie.json", headless=False, **kwargs)


async def run(page_script, action):
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page()
            await page_script(page)
            return await action(page)
        finally:
            await browser.close()


def test_douyin_draft_click_saves_and_skips_publish(tmp_path):
    async def script(page):
        await page.set_content('''
            <meta charset="utf-8">
            <button id="draft" data-clicks="0"
                onclick="this.dataset.clicks=Number(this.dataset.clicks)+1;document.querySelector('#toast').hidden=false">存草稿</button>
            <button id="publish" data-clicks="0"
                onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">发布</button>
            <div id="toast" role="alert" hidden>已保存到草稿箱</div>''')

    async def action(page):
        video = douyin_video(tmp_path)
        await video.save_draft(page)
        assert video.draft_saved is True
        assert await page.locator("#draft").get_attribute("data-clicks") == "1"
        assert await page.locator("#publish").get_attribute("data-clicks") == "0"

    asyncio.run(run(script, action))


def test_douyin_draft_accepts_navigation_receipt(tmp_path):
    async def script(page):
        await page.route(DOUYIN_POST_URL, lambda route: route.fulfill(
            content_type="text/html", body='''
                <meta charset="utf-8">
                <button onclick="location.href='/creator-micro/content/manage?tab=draft'">存草稿</button>'''))
        await page.route("**/creator-micro/content/manage**", lambda route: route.fulfill(
            content_type="text/html", body='<meta charset="utf-8"><p>作品管理</p>'))
        await page.goto(DOUYIN_POST_URL)

    async def action(page):
        video = douyin_video(tmp_path)
        await video.save_draft(page)
        assert video.draft_saved is True

    asyncio.run(run(script, action))


def test_douyin_draft_without_entry_reports_missing_button(tmp_path):
    async def script(page):
        await page.set_content('<meta charset="utf-8"><button>发布</button>')

    async def action(page):
        video = douyin_video(tmp_path)
        with pytest.raises(RuntimeError, match="没找到抖音的「存草稿」入口"):
            await video.save_draft(page)
        assert video.draft_saved is False

    asyncio.run(run(script, action))


def test_douyin_draft_clicks_once_and_waits_for_receipt(tmp_path):
    async def script(page):
        await page.set_content('''
            <meta charset="utf-8">
            <button data-clicks="0"
                onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">存草稿</button>''')

    async def action(page):
        video = douyin_video(tmp_path)
        video.draft_save_timeout = .4
        with pytest.raises(RuntimeError, match="仍未收到抖音草稿保存确认"):
            await video.save_draft(page)
        assert await page.locator("button").get_attribute("data-clicks") == "1"
        assert video.draft_saved is False

    asyncio.run(run(script, action))


def test_kuaishou_draft_click_saves_and_skips_publish(tmp_path):
    async def script(page):
        await page.set_content('''
            <meta charset="utf-8">
            <button id="draft" data-clicks="0"
                onclick="this.dataset.clicks=Number(this.dataset.clicks)+1;document.querySelector('#toast').hidden=false">存草稿</button>
            <span id="publish" data-clicks="0"
                onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">发布</span>
            <div id="toast" hidden>已保存到草稿箱</div>''')

    async def action(page):
        video = kuaishou_video(tmp_path)
        await video.save_draft(page)
        assert video.draft_saved is True
        assert await page.locator("#draft").get_attribute("data-clicks") == "1"
        assert await page.locator("#publish").get_attribute("data-clicks") == "0"

    asyncio.run(run(script, action))


def test_kuaishou_draft_accepts_navigation_receipt(tmp_path):
    async def script(page):
        await page.route(KUAISHOU_PUBLISH_URL, lambda route: route.fulfill(
            content_type="text/html", body='''
                <meta charset="utf-8">
                <button onclick="location.href='/article/manage/video?status=1'">存草稿</button>'''))
        await page.route("**/article/manage/**", lambda route: route.fulfill(
            content_type="text/html", body='<meta charset="utf-8"><p>作品管理</p>'))
        await page.goto(KUAISHOU_PUBLISH_URL)

    async def action(page):
        video = kuaishou_video(tmp_path)
        await video.save_draft(page)
        assert video.draft_saved is True

    asyncio.run(run(script, action))


def test_kuaishou_draft_without_entry_reports_missing_button(tmp_path):
    async def script(page):
        await page.set_content('<meta charset="utf-8"><span>发布</span>')

    async def action(page):
        video = kuaishou_video(tmp_path)
        with pytest.raises(RuntimeError, match="没找到快手的「存草稿」入口"):
            await video.save_draft(page)
        assert video.draft_saved is False

    asyncio.run(run(script, action))


def test_draft_ignores_schedule_and_publish_time(tmp_path):
    from unittest.mock import AsyncMock, patch

    (tmp_path / "cookie.json").write_text("{}", encoding="utf-8")
    douyin = douyin_video(tmp_path)
    douyin.draft_only = True
    douyin.publish_strategy = "scheduled"
    douyin.publish_date = 987654321
    with patch("uploader.douyin_uploader.main.cookie_auth", new=AsyncMock(return_value=True)):
        asyncio.run(douyin.validate_base_args())
    assert douyin.publish_date == 0

    kuaishou = kuaishou_video(tmp_path)
    kuaishou.draft_only = True
    kuaishou.publish_strategy = "scheduled"
    kuaishou.publish_date = 987654321
    with patch("uploader.ks_uploader.main.cookie_auth", new=AsyncMock(return_value=True)):
        asyncio.run(kuaishou.validate_base_args())
    assert kuaishou.publish_date == 0


def test_adapters_pass_draft_only_to_supported_platforms(tmp_path):
    common = (tmp_path / "cookie.json", tmp_path / "video.mp4", "标题", "", [])
    for platform in (1, 3, 4):
        uploader = make_uploader(platform, *common, draft_only=True)
        assert uploader.draft_only is True, platform
    channels = make_uploader(2, *common, draft_only=True)
    assert isinstance(channels, TencentVideo)
    assert not hasattr(channels, "draft_only")
