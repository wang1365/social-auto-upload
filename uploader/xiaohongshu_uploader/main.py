# -*- coding: utf-8 -*-
from __future__ import annotations

from utils.network import launch_browser_direct

import asyncio
import base64
import inspect
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from patchright.async_api import Page
from patchright.async_api import Error as BrowserError
from patchright.async_api import Playwright
from patchright.async_api import async_playwright

from conf import DEBUG_MODE, LOCAL_CHROME_HEADLESS, LOCAL_CHROME_PATH
from uploader.base_video import BaseVideoUploader
from utils.base_social_media import set_init_script
from utils.login_qrcode import build_login_qrcode_path
from utils.login_qrcode import decode_qrcode_from_path
from utils.login_qrcode import print_terminal_qrcode
from utils.login_qrcode import remove_qrcode_file
from utils.login_qrcode import save_data_url_image
from utils.log import xiaohongshu_logger
from utils.publish_receipt import attempted, confirmed, stop_web_resubmission
from utils.xhs_browser import account_profile_dir, launch_editor_keeper, open_xhs_profile

XHS_LOGIN_URL = "https://creator.xiaohongshu.com/login"
XHS_PUBLISH_VIDEO_URL = "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=video"
XHS_PUBLISH_NOTE_URL = "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=image"
XHS_PUBLISH_SUCCESS_URL_PATTERN = "**/publish/success?**"
XHS_LOGIN_BOX_SELECTOR = "div[class*='login-box']"
# 容器类名是小红的构建期哈希，官方改版就会变；按可靠性依次尝试，最后退回登录框内首个图片
XHS_LOGIN_SWITCH_SELECTORS = (
    "img.css-wemwzq",
    "div[class*='login-box'] img[class*='qr']",
    "div[class*='switch'] img",
    "div[class*='login-box'] img",
)
XIAOHONGSHU_PUBLISH_STRATEGY_IMMEDIATE = "immediate"
XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED = "scheduled"


class XhsRiskControlError(RuntimeError):
    """小红书风控拦截（例如 300012 网络风险），重试同一浏览器没有意义。"""


def _msg(emoji: str, text: str) -> str:
    return f"{emoji} {text}"


def _display_available() -> bool:
    """有桌面会话才能开真实浏览器窗口；纯服务器环境只能退到无头。"""
    if sys.platform in {"win32", "darwin"}:
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _effective_headless(headless: bool) -> bool:
    """小红书扫码接口会拦无头浏览器（300012），有桌面时一律用真实窗口。"""
    return bool(headless) and not _display_available()


async def _emit_qrcode_callback(qrcode_callback, payload: dict):
    if not qrcode_callback:
        return

    callback_result = qrcode_callback(payload)
    if inspect.isawaitable(callback_result):
        await callback_result


def _build_login_result(
    success: bool,
    status: str,
    message: str,
    account_file: str,
    qrcode: dict | None = None,
    current_url: str = "",
) -> dict:
    return {
        "success": success,
        "status": status,
        "message": message,
        "account_file": str(account_file),
        "qrcode": qrcode,
        "current_url": current_url,
    }


async def _open_xhs_qrcode_panel(page: Page) -> None:
    login_box = page.locator(XHS_LOGIN_BOX_SELECTOR).first
    await login_box.wait_for(state="visible", timeout=30000)

    scan_text = login_box.locator("div:has-text('扫一扫')").first
    if await scan_text.count():
        return

    switch_img = None
    for selector in XHS_LOGIN_SWITCH_SELECTORS:
        candidate = login_box.locator(selector).first
        try:
            if await candidate.count() and await candidate.is_visible():
                switch_img = candidate
                break
        except BrowserError:
            raise
        except Exception:
            continue
    if switch_img is None:
        raise RuntimeError("未找到小红书“扫一扫”入口，登录页可能已改版，请先用“打开浏览器登录”完成一次登录")

    await switch_img.click()
    await login_box.locator("div:has-text('扫一扫')").first.wait_for(state="visible", timeout=10000)


async def _raise_xhs_login_restriction(page: Page) -> None:
    if "/website-login/error" not in page.url:
        return
    text = await page.locator("body").inner_text(timeout=5000)
    if "当前网络存在风险" in text or "300012" in text:
        raise XhsRiskControlError(
            "小红书提示当前网络存在风险（300012），扫码登录被拒绝。常见原因是无头浏览器、"
            "代理/VPN 或机房 IP；请关闭代理并改用常用家庭网络重试。"
        )
    raise RuntimeError("小红书登录受限，请使用“打开浏览器登录”查看平台提示后重试。")


async def _find_xhs_qrcode_locator(page: Page):
    for attempt in range(3):
        await _raise_xhs_login_restriction(page)
        try:
            await _open_xhs_qrcode_panel(page)
            qrcode_img = (
                page.locator('.login-box-container')
                .get_by_text("APP扫一扫登录").filter(visible=True)
                .locator("xpath=..//following-sibling::div//img").first
            )
            # The login document can redirect while its QR panel is mounting.
            # A snapshot count both races that redirect and rejects delayed images.
            await qrcode_img.wait_for(state="visible", timeout=30000)
            return qrcode_img
        except BrowserError as exc:
            await _raise_xhs_login_restriction(page)
            if "Execution context was destroyed" not in str(exc) or attempt == 2:
                raise
            await page.wait_for_load_state("domcontentloaded", timeout=10000)


async def _extract_xhs_qrcode_src(page: Page) -> str:
    qrcode_img = await _find_xhs_qrcode_locator(page)
    await qrcode_img.wait_for(state="visible", timeout=30000)
    qrcode_src = await qrcode_img.get_attribute("src")
    if not qrcode_src:
        raise RuntimeError("未获取到小红书登录二维码地址")
    return qrcode_src


async def _persist_qrcode_image(page: Page, qrcode_src: str, qrcode_path: Path) -> str:
    if qrcode_src.startswith("data:image/"):
        save_data_url_image(qrcode_src, qrcode_path)
        return qrcode_src

    qrcode_img = await _find_xhs_qrcode_locator(page)
    qrcode_path.parent.mkdir(parents=True, exist_ok=True)
    await qrcode_img.screenshot(path=str(qrcode_path))
    return "data:image/png;base64," + base64.b64encode(qrcode_path.read_bytes()).decode()


async def _save_xhs_qrcode(
    page: Page,
    account_file: str,
    previous_qrcode_path: Path | None = None,
    qrcode_callback=None,
) -> dict:
    qrcode_src = await _extract_xhs_qrcode_src(page)
    qrcode_path = build_login_qrcode_path(account_file, suffix="xhs_login_qrcode")
    qrcode_src = await _persist_qrcode_image(page, qrcode_src, qrcode_path)

    if previous_qrcode_path and previous_qrcode_path != qrcode_path:
        if remove_qrcode_file(previous_qrcode_path):
            xiaohongshu_logger.info(_msg("🧹", f"临时二维码文件已清理: {previous_qrcode_path}"))

    xiaohongshu_logger.info(_msg("🖼️", f"二维码已经准备好啦，已保存到: {qrcode_path}"))
    qrcode_content = decode_qrcode_from_path(qrcode_path)
    if qrcode_content:
        print_terminal_qrcode(qrcode_content, qrcode_path, "小红书APP")
    else:
        xiaohongshu_logger.warning(_msg("😵", f"终端没法完整显示二维码，请打开 {qrcode_path} 扫码"))

    qrcode_info = {
        "image_path": str(qrcode_path),
        "image_data_url": qrcode_src,
    }
    await _emit_qrcode_callback(qrcode_callback, qrcode_info)
    return qrcode_info


async def _refresh_xhs_qrcode(page: Page, qrcode_info: dict, qrcode_callback=None) -> dict:
    """平台会自动换发二维码，源图变了就重新推给界面，避免扫到过期码。"""
    try:
        qrcode_src = await _extract_xhs_qrcode_src(page)
    except Exception:
        return qrcode_info
    if not qrcode_info or qrcode_src == qrcode_info.get("image_data_url"):
        return qrcode_info

    qrcode_path = Path(qrcode_info["image_path"])
    try:
        data_url = await _persist_qrcode_image(page, qrcode_src, qrcode_path)
    except Exception:
        return qrcode_info

    refreshed = {"image_path": str(qrcode_path), "image_data_url": data_url}
    xiaohongshu_logger.info(_msg("🔄", "二维码已刷新，请用最新的二维码扫码"))
    await _emit_qrcode_callback(qrcode_callback, refreshed)
    return refreshed


async def _is_xhs_login_completed(page: Page) -> bool:
    await _raise_xhs_login_restriction(page)
    if page.url.startswith(XHS_LOGIN_URL):
        return False

    login_box = page.locator(XHS_LOGIN_BOX_SELECTOR).first
    try:
        if not await login_box.count():
            return True
        return not await login_box.is_visible()
    except BrowserError as exc:
        if "Execution context was destroyed" in str(exc):
            return False
        raise


async def cookie_auth(account_file):
    if not os.path.exists(account_file):
        return False

    async with async_playwright() as playwright:
        if LOCAL_CHROME_PATH:
            browser = await launch_browser_direct(playwright.chromium, headless=True, executable_path=LOCAL_CHROME_PATH)
        else:
            browser = await launch_browser_direct(playwright.chromium, headless=True, channel="chrome")
        try:
            context = await browser.new_context(storage_state=account_file)
            context = await set_init_script(context)
            page = await context.new_page()
            await page.goto(XHS_PUBLISH_VIDEO_URL)
            await page.wait_for_timeout(3000)

            if page.url.startswith(XHS_LOGIN_URL):
                xiaohongshu_logger.info(_msg("🥹", "cookie 已失效，得重新登录一下"))
                return False

            login_box = page.locator(XHS_LOGIN_BOX_SELECTOR).first
            if await login_box.count():
                try:
                    if await login_box.is_visible():
                        xiaohongshu_logger.info(_msg("🥹", "页面仍然停留在登录二维码页，按 cookie 失效处理"))
                        return False
                except Exception:
                    return False

            xiaohongshu_logger.success(_msg("🥳", "cookie 有效"))
            return True
        except Exception as exc:
            xiaohongshu_logger.warning(_msg("😵", f"cookie 校验时出错，按失效处理: {exc}"))
            return False
        finally:
            await browser.close()


async def xiaohongshu_setup(
    account_file,
    handle=False,
    return_detail=False,
    qrcode_callback=None,
    headless: bool = LOCAL_CHROME_HEADLESS,
):
    if not os.path.exists(account_file) or not await cookie_auth(account_file):
        if not handle:
            result = _build_login_result(False, "cookie_invalid", "cookie文件不存在或已失效", account_file)
            return result if return_detail else False
        xiaohongshu_logger.info(_msg("🥹", "cookie 失效了，准备打开浏览器重新登录"))
        result = await xiaohongshu_cookie_gen(
            account_file,
            qrcode_callback=qrcode_callback,
            headless=headless,
        )
        return result if return_detail else result["success"]

    result = _build_login_result(True, "cookie_valid", "cookie有效", account_file)
    return result if return_detail else True


async def xiaohongshu_cookie_gen(
    account_file,
    qrcode_callback=None,
    poll_interval: int = 3,
    max_checks: int = 100,
    headless: bool = LOCAL_CHROME_HEADLESS,
):
    headless = _effective_headless(headless)
    if headless:
        xiaohongshu_logger.info(_msg("🖼️", "当前环境没有桌面，小红书登录只能以无头模式运行"))
    else:
        xiaohongshu_logger.info(_msg("🖥️", "小红书扫码会打开真实浏览器窗口，扫码成功后会自行关闭"))

    account_path = Path(account_file)
    account_path.parent.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        browser = await launch_browser_direct(playwright.chromium, headless=headless, channel="chrome")
        context = await browser.new_context()
        context = await set_init_script(context)
        qrcode_path = None
        qrcode_info = None
        result = _build_login_result(False, "failed", "小红书登录失败", account_file)
        try:
            page = await context.new_page()
            await page.goto(XHS_LOGIN_URL)
            qrcode_info = await _save_xhs_qrcode(page, account_file, qrcode_callback=qrcode_callback)
            qrcode_path = Path(qrcode_info["image_path"])
            xiaohongshu_logger.info(_msg("🧍", "请扫码，小人正在耐心等待登录完成"))

            for index in range(max_checks):
                if await _is_xhs_login_completed(page):
                    await asyncio.sleep(2)
                    await context.storage_state(path=account_file)
                    if await cookie_auth(account_file):
                        xiaohongshu_logger.success(_msg("🥳", "小红书扫码登录成功，小人开心收工"))
                        result = _build_login_result(True, "success", "小红书扫码登录成功", account_file, qrcode_info, page.url)
                    else:
                        result = _build_login_result(
                            False,
                            "cookie_invalid",
                            "小红书扫码流程结束，但 cookie 校验失败",
                            account_file,
                            qrcode_info,
                            page.url,
                        )
                    return result

                # 平台换发二维码时同步给界面，避免用户扫到已过期的旧图
                if qrcode_info and index and index % 5 == 0:
                    qrcode_info = await _refresh_xhs_qrcode(page, qrcode_info, qrcode_callback)

                await asyncio.sleep(poll_interval)

            result = _build_login_result(
                False,
                "timeout",
                "等待小红书扫码登录超时",
                account_file,
                qrcode_info,
                page.url,
            )
        except XhsRiskControlError as exc:
            result = _build_login_result(
                False, "risk_control", str(exc), account_file, qrcode_info,
                page.url if "page" in locals() else "",
            )
        except Exception as exc:
            result = _build_login_result(False, "failed", str(exc), account_file, current_url=page.url if "page" in locals() else "")
        finally:
            if remove_qrcode_file(qrcode_path):
                xiaohongshu_logger.info(_msg("🧹", f"临时二维码文件已清理: {qrcode_path}"))
            if not result["success"]:
                xiaohongshu_logger.error(_msg("😢", f"登录失败: {result['message']}"))
            await context.close()
            await browser.close()
        return result


class XiaoHongShuBaseUploader(BaseVideoUploader):
    def __init__(
        self,
        publish_date: datetime | int,
        account_file,
        publish_strategy: str = XIAOHONGSHU_PUBLISH_STRATEGY_IMMEDIATE,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        draft_only: bool = False,
    ):
        self.publish_date = publish_date
        self.account_file = str(account_file)
        self.publish_strategy = publish_strategy
        self.debug = debug
        self.date_format = "%Y年%m月%d日 %H:%M"
        self.local_executable_path = LOCAL_CHROME_PATH
        self.headless = headless
        # 只暂存草稿：填好文案后存草稿并保留编辑页，由人工修订后手动发布
        self.draft_only = bool(draft_only)
        self.draft_saved = False
        self.draft_editor_pid = 0
        self.draft_save_timeout = 30

    def publish_headless(self) -> bool:
        """有封面要设置时必须开真实窗口。

        2026-12 起小红书换成「封面编辑器」弹窗，无头环境下「完成」按钮会一直置灰
        （实测 40s 仍未启用，同样的图和按钮在有头窗口里几秒就能点），只能开窗口走完这一步。
        """
        return self.headless and not getattr(self, "thumbnail_path", "")

    async def validate_base_args(self):
        if not os.path.exists(self.account_file):
            raise RuntimeError(f"cookie文件不存在，请先完成小红书登录: {self.account_file}")
        if not await cookie_auth(self.account_file):
            raise RuntimeError(f"cookie文件已失效，请先完成小红书登录: {self.account_file}")

        if self.publish_strategy not in {
            XIAOHONGSHU_PUBLISH_STRATEGY_IMMEDIATE,
            XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED,
        }:
            raise ValueError(f"不支持的发布策略: {self.publish_strategy}")

        if self.publish_strategy == XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED:
            self.publish_date = self.validate_publish_date(self.publish_date)
        else:
            self.publish_date = 0

    async def draft_count(self, page: Page) -> int:
        """草稿箱里的篇数；拿不到时返回 -1。"""
        title = page.locator(".draft-title").first
        try:
            if not await title.count():
                return -1
            text = await title.inner_text(timeout=5000)
        except Exception:
            return -1
        match = re.search(r"(\d+)", text or "")
        return int(match.group(1)) if match else -1

    async def save_as_draft(self, page: Page) -> None:
        before = await self.draft_count(page)
        entry = page.get_by_text("暂存离开", exact=True).first
        await entry.wait_for(state="visible", timeout=30000)
        xiaohongshu_logger.info(_msg("💾", "小人点一下「暂存离开」，把这条内容存成草稿"))
        await entry.click()

        deadline = asyncio.get_running_loop().time() + self.draft_save_timeout
        while asyncio.get_running_loop().time() < deadline:
            try:
                body = await page.locator("body").inner_text(timeout=5000)
            except Exception:
                body = ""
            after = await self.draft_count(page)
            if "保存成功" in body or (before >= 0 and after > before):
                self.draft_saved = True
                xiaohongshu_logger.success(_msg("🥳", "草稿保存成功，小人马上把编辑页留给你"))
                return
            await asyncio.sleep(1)
        raise RuntimeError("点了「暂存离开」但没看到保存成功，请检查小红书发布页是否改版")

    async def _save_draft_and_keep_editor(self, playwright: Playwright, prepare, target: str) -> None:
        # 草稿存在浏览器本地，必须用账号专属的持久化资料，否则换窗口就找不到草稿
        profile = account_profile_dir(self.account_file)
        async with open_xhs_profile(
            playwright, self.account_file, headless=self.publish_headless()
        ) as context:
            page = await context.new_page()
            await prepare(page)
            await self.save_as_draft(page)

        self.draft_editor_pid = launch_editor_keeper(profile, target)
        xiaohongshu_logger.info(
            _msg("🖥️", f"草稿编辑窗口已打开（pid={self.draft_editor_pid}），修改完直接点发布即可")
        )

    async def set_schedule_time_xiaohongshu(self, page: Page, publish_date: datetime):
        xiaohongshu_logger.info(_msg("🕒", f"小人准备设置定时发布时间: {publish_date.strftime(self.date_format)}"))
        await page.locator('.custom-switch-card').filter(has_text="定时发布").locator('.d-switch').click()
        await asyncio.sleep(1)
        publish_date_hour = publish_date.strftime("%Y-%m-%d %H:%M")
        time_input = page.locator('.d-datepicker-input-filter input.d-text')
        await time_input.fill(str(publish_date_hour))
        await asyncio.sleep(1)

    async def set_location(self, page: Page, location: str = "青岛市"):
        if not location:
            return True

        xiaohongshu_logger.info(_msg("📍", f"小人准备设置位置: {location}"))
        loc_ele = await page.wait_for_selector('div.d-text.d-select-placeholder.d-text-ellipsis.d-text-nowrap')
        await loc_ele.click()
        await page.wait_for_timeout(1000)
        await page.keyboard.type(location)
        dropdown_selector = 'div.d-popover.d-popover-default.d-dropdown.--size-min-width-large'
        await page.wait_for_timeout(2000)
        try:
            await page.wait_for_selector(dropdown_selector, timeout=3000)
        except Exception:
            xiaohongshu_logger.warning(_msg("😵", "位置下拉列表没按预期出现，小人继续按旧逻辑查找"))
        await page.wait_for_timeout(1000)
        flexible_xpath = (
            f'//div[contains(@class, "d-popover") and contains(@class, "d-dropdown")]'
            f'//div[contains(@class, "d-options-wrapper")]'
            f'//div[contains(@class, "d-grid") and contains(@class, "d-options")]'
            f'//div[contains(@class, "name") and text()="{location}"]'
        )
        await page.wait_for_timeout(3000)
        try:
            location_option = await page.wait_for_selector(
                flexible_xpath,
                timeout=3000
            )

            if not location_option:
                location_option = await page.wait_for_selector(
                    f'//div[contains(@class, "d-popover") and contains(@class, "d-dropdown")]'
                    f'//div[contains(@class, "d-options-wrapper")]'
                    f'//div[contains(@class, "d-grid") and contains(@class, "d-options")]'
                    f'/div[1]//div[contains(@class, "name") and text()="{location}"]',
                    timeout=2000
                )

            await location_option.scroll_into_view_if_needed()
            await location_option.click()
            xiaohongshu_logger.success(_msg("🥳", f"位置已经设置成 {location}"))
            return True
        except Exception as e:
            xiaohongshu_logger.error(_msg("😢", f"设置位置失败: {e}"))
            try:
                all_options = await page.query_selector_all(
                    '//div[contains(@class, "d-popover") and contains(@class, "d-dropdown")]'
                    '//div[contains(@class, "d-options-wrapper")]'
                    '//div[contains(@class, "d-grid") and contains(@class, "d-options")]'
                    '/div'
                )
                xiaohongshu_logger.debug(_msg("🧍", f"位置下拉里一共找到 {len(all_options)} 个选项"))
                for i, option in enumerate(all_options[:3]):
                    option_text = await option.inner_text()
                    xiaohongshu_logger.debug(_msg("🧾", f"候选位置 {i + 1}: {option_text.strip()[:50]}"))
            except Exception as inner_e:
                xiaohongshu_logger.debug(_msg("😵", f"读取位置候选列表失败: {inner_e}"))
            return False

    async def fill_title(self, page: Page) -> None:
        title_container = page.locator('input[placeholder*="填写标题"]')
        await title_container.fill(self.title[:20])

    async def fill_desc(self, page: Page) -> None:
        if not getattr(self, "desc", ""):
            return

        desc = page.locator('p[data-placeholder*="输入正文描述"]')
        await desc.click()
        await page.keyboard.press("Backspace")
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.press("Delete")
        await page.keyboard.type(self.desc)
        await page.keyboard.press("Enter")

    async def fill_tags(self, page: Page) -> None:
        if not getattr(self, "tags", None):
            return

        if not getattr(self, "desc", ""):
            desc = page.locator('p[data-placeholder*="输入正文描述"]')
            await desc.click()

        await page.keyboard.type("#" + self.tags[0], delay=30)
        await page.locator('#creator-editor-topic-container').wait_for(
            state="visible",
            timeout=3000
        )
        first_item = page.locator('#creator-editor-topic-container .item').first
        await first_item.wait_for(state="visible", timeout=2000)
        await first_item.click()

    async def fill_meta(self, page: Page) -> None:
        await self.fill_title(page)
        await self.fill_desc(page)
        await self.fill_tags(page)


class XiaoHongShuVideo(XiaoHongShuBaseUploader):
    def __init__(
        self,
        title,
        file_path,
        tags,
        publish_date: datetime | int,
        account_file,
        thumbnail_path=None,
        desc: str | None = None,
        publish_strategy: str = XIAOHONGSHU_PUBLISH_STRATEGY_IMMEDIATE,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        draft_only: bool = False,
    ):
        super().__init__(
            publish_date=publish_date,
            account_file=account_file,
            publish_strategy=publish_strategy,
            debug=debug,
            headless=headless,
            draft_only=draft_only,
        )
        self.title = title
        self.file_path = file_path
        self.tags = tags or []
        self.thumbnail_path = thumbnail_path
        self.desc = desc or ""

    async def validate_upload_args(self):
        await self.validate_base_args()
        if not self.title or not str(self.title).strip():
            raise ValueError("视频模式下，title 是必须的")

        self.file_path = str(self.validate_video_file(self.file_path))
        if self.thumbnail_path:
            self.thumbnail_path = str(self.validate_image_file(self.thumbnail_path))

    async def handle_upload_error(self, page: Page):
        xiaohongshu_logger.warning(_msg("😵", "视频上传摔了一跤，小人马上重新上传"))
        await page.locator('div.progress-div [class^="upload-btn-input"]').set_input_files(self.file_path)

    async def dismiss_guide_popups(self, page: Page) -> None:
        """关掉发布页的引导气泡（如「PK封面」「我知道了」），否则会盖住封面缩略图。"""
        for _ in range(3):
            button = page.get_by_text("我知道了", exact=True)
            if not await button.count():
                return
            try:
                await button.first.click(timeout=3000)
            except Exception:
                return
            await page.wait_for_timeout(500)

    async def open_cover_editor(self, page: Page) -> None:
        """打开封面弹窗。

        2026-12 起小红书改成：封面缩略图上悬停才浮出「编辑封面」，点它才开弹窗；
        直接点缩略图只会把当前帧选为封面，老代码等 `div.d-modal.cover-modal` 就会一直等到超时。
        """
        await self.dismiss_guide_popups(page)

        thumb = page.locator(".publish-page-content-cover .cover .default").first
        entry = page.locator(".cover-edit-entry").first
        try:
            await thumb.wait_for(state="visible", timeout=20000)
            await thumb.scroll_into_view_if_needed(timeout=8000)
            for _ in range(6):
                await thumb.hover(timeout=8000)
                await page.wait_for_timeout(700)
                if not await entry.count():
                    continue
                rect = await entry.evaluate(
                    "el => { const r = el.getBoundingClientRect();"
                    " return {x: r.x, y: r.y, w: r.width, h: r.height}; }"
                )
                if rect and rect["w"] > 0:
                    await page.mouse.click(
                        rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2
                    )
                    return
        except Exception as exc:
            xiaohongshu_logger.debug(_msg("🧍", f"新版封面入口没走通，试一下旧版: {exc}"))

        # 旧版发布页的兜底：点封面占位图直接弹窗
        legacy = page.locator("div.cover-plugin-title").filter(has_text="设置封面").locator(
            "xpath=ancestor::div[contains(@class, 'cover-plugin-preview')]"
        ).locator("div.cover > div.default:visible")
        if await legacy.count():
            await legacy.first.click(force=True)

    async def set_thumbnail(self, page: Page, thumbnail_path: str):
        if not thumbnail_path:
            return

        xiaohongshu_logger.info(_msg("🖼️", "小人准备设置封面"))

        await self.open_cover_editor(page)

        modal = page.locator("div.d-modal.cover-modal")
        await modal.wait_for(state="visible", timeout=30000)

        file_input = modal.locator('input[type="file"][accept*="image"]').first
        await file_input.wait_for(state="attached", timeout=20000)
        await file_input.set_input_files(thumbnail_path)

        # 新版弹窗是「封面编辑器」：没有底部「确定」，确认按钮是「完成」。
        # 按钮文字里带首尾空格（<span class="circle-button-content"> 完成 </span>），
        # has_text 过滤匹配不上；弹窗内部链式 locator + .last 会反复解析失败，
        # 所以用整条选择器从 page 上取（弹窗里 mojito-button 只有「完成」这一个）。
        confirm_button = page.locator(
            "div.d-modal.cover-modal button.mojito-button"
        ).first
        await confirm_button.wait_for(state="visible", timeout=60000)
        for _ in range(60):
            if await confirm_button.is_enabled():
                break
            await asyncio.sleep(1)
        else:
            raise RuntimeError(
                "封面上传后「完成」按钮一直是灰的，封面没设上；小红书新版封面编辑器需要真实窗口，"
                "请检查是否有显示器会话"
            )
        await confirm_button.click()

        await modal.wait_for(state="hidden", timeout=30000)
        xiaohongshu_logger.success(_msg("🥳", "封面已经设置完成"))

    async def prepare_content(self, page: Page) -> None:
        xiaohongshu_logger.info(_msg("🏃", f"小人开始搬运视频: {self.title}.mp4"))
        xiaohongshu_logger.info(_msg("🧭", "小人正在赶往视频发布页"))
        await page.goto(XHS_PUBLISH_VIDEO_URL)
        await page.wait_for_url(XHS_PUBLISH_VIDEO_URL)
        await page.locator("div[class^='upload-content'] input[class='upload-input']").set_input_files(self.file_path)

        while True:
            try:
                upload_input = await page.wait_for_selector('input.upload-input', timeout=3000)
                preview_new = await upload_input.query_selector(
                    'xpath=following-sibling::div[contains(@class, "preview-new")]')
                if preview_new:
                    # 获取整个预览区域的文本，更鲁棒地判断上传状态
                    all_text = await preview_new.inner_text()
                    upload_success = any(keyword in all_text for keyword in ['上传成功', '分辨率', '重新上传', '编辑封面', '已上传', '已选择', '100%'])
                    
                    if not upload_success:
                        # 检查是否有特定的状态码或百分比
                        stage_elements = await preview_new.query_selector_all('div.stage')
                        for stage in stage_elements:
                            text_content = await page.evaluate('(element) => element.textContent', stage)
                            if '上传成功' in text_content or '分辨率' in text_content:
                                upload_success = True
                                break
                    
                    if upload_success:
                        xiaohongshu_logger.success(_msg("🥳", "视频已经传完啦"))
                        break
                    
                    if self.debug:
                        xiaohongshu_logger.debug(_msg("🧍", f"预览区域内容: {all_text.strip().replace('\\n', ' ')}"))
                    xiaohongshu_logger.debug(_msg("🧍", "还没看到上传成功标识，小人继续等一会"))
                else:
                    # 尝试检查标题输入框是否已经出现，如果是，说明已经进入编辑状态
                    title_container = page.locator('input[placeholder*="填写标题"]')
                    if await title_container.count() > 0 and await title_container.is_visible():
                        xiaohongshu_logger.success(_msg("🥳", "虽然没看到预览区，但标题框出来了，小人继续"))
                        break
                    xiaohongshu_logger.debug(_msg("🧍", "还没拿到预览区域，小人继续等一会"))
            except Exception as e:
                xiaohongshu_logger.debug(_msg("😵", f"上传状态还没稳定下来，小人继续观察: {e}"))
            await asyncio.sleep(2)

        xiaohongshu_logger.info(_msg("✍️", "小人开始填标题、描述和话题"))
        await self.fill_meta(page)

        await self.set_thumbnail(page, self.thumbnail_path)

        # await self.set_location(page, "青岛市")

        if self.publish_strategy == XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
            await self.set_schedule_time_xiaohongshu(page, self.publish_date)

    async def upload_video_content(self, page: Page) -> None:
        await self.prepare_content(page)
        await self.publish_now(page)

    async def publish_now(self, page: Page) -> None:
        while True:
            try:
                if self.publish_strategy == XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED:
                    attempted(self)
                    await page.locator('button:has-text("定时发布")').click()
                else:
                    attempted(self)
                    await page.locator('button:has-text("发布")').click()
                await page.wait_for_url(
                    "https://creator.xiaohongshu.com/publish/success?**",
                    timeout=3000
                )
                xiaohongshu_logger.success(_msg("🥳", "视频发布成功，小人开心收工"))
                confirmed(self)
                break
            except Exception:
                stop_web_resubmission(self)
                xiaohongshu_logger.info(_msg("🏃", "小人正在冲刺发布视频"))
                if self.debug:
                    await page.screenshot(full_page=True)
                await asyncio.sleep(0.5)

    async def upload(self, playwright: Playwright) -> None:
        xiaohongshu_logger.info(_msg("🧍", "小人先检查 cookie、视频文件、封面和发布时间"))
        await self.validate_upload_args()
        xiaohongshu_logger.info(_msg("🥳", "上传前检查通过"))
        if self.draft_only:
            await self._save_draft_and_keep_editor(playwright, self.prepare_content, "video")
            return
        browser = await launch_browser_direct(
            playwright.chromium, headless=self.publish_headless(), channel="chrome"
        )
        context = await browser.new_context(
            permissions=["geolocation"],
            storage_state=self.account_file,
        )
        context = await set_init_script(context)

        try:
            page = await context.new_page()
            await self.upload_video_content(page)
            await context.storage_state(path=self.account_file)
            xiaohongshu_logger.success(_msg("🥳", "cookie 更新完毕"))
        finally:
            await context.close()
            await browser.close()

    async def xiaohongshu_upload_video(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)

    async def main(self):
        await self.xiaohongshu_upload_video()


class XiaoHongShuNote(XiaoHongShuBaseUploader):
    def __init__(
        self,
        image_paths,
        note,
        tags,
        publish_date: datetime | int,
        account_file,
        title: str | None = None,
        desc: str | None = None,
        publish_strategy: str = XIAOHONGSHU_PUBLISH_STRATEGY_IMMEDIATE,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        draft_only: bool = False,
    ):
        super().__init__(
            publish_date=publish_date,
            account_file=account_file,
            publish_strategy=publish_strategy,
            debug=debug,
            headless=headless,
            draft_only=draft_only,
        )
        self.image_paths = image_paths
        self.note = note or ""
        self.tags = tags or []
        self.desc = desc if desc is not None else self.note
        self.title = title or ((self.desc or self.note)[:20] if (self.desc or self.note) else "")

    async def validate_upload_args(self):
        await self.validate_base_args()
        if not self.image_paths:
            raise ValueError("图文模式下，图片是必须的")
        if not self.title or not str(self.title).strip():
            raise ValueError("图文模式下，title 是必须的")

        if isinstance(self.image_paths, (str, Path)):
            self.image_paths = [self.image_paths]

        normalized_image_paths = []
        for image_path in self.image_paths:
            normalized_image_paths.append(str(self.validate_image_file(image_path)))
        self.image_paths = normalized_image_paths

    async def prepare_note_content(self, page: Page) -> None:
        xiaohongshu_logger.info(_msg("🏃", f"小人开始搬运图文，共 {len(self.image_paths)} 张图片"))
        xiaohongshu_logger.info(_msg("🧭", "小人正在赶往图文发布页"))
        await page.goto(XHS_PUBLISH_NOTE_URL)
        await page.wait_for_url(XHS_PUBLISH_NOTE_URL)

        upload_input = page.locator('input[type="file"][accept*="image"]').first
        if not await upload_input.count():
            upload_input = page.locator("div[class^='upload-content'] input[class='upload-input']").first

        await upload_input.wait_for(state="attached", timeout=30000)
        xiaohongshu_logger.info(_msg("📤", "小人正在上传图片"))
        await upload_input.set_input_files(self.image_paths)

        while True:
            try:
                title_container = page.locator('input[placeholder*="填写标题"]').first
                await title_container.wait_for(state="visible", timeout=3000)
                xiaohongshu_logger.success(_msg("🥳", "图文素材已经传完，可以开始填写内容了"))
                break
            except Exception:
                xiaohongshu_logger.debug(_msg("🧍", "图文素材还在上传，小人继续等一会"))
                await asyncio.sleep(1)

        xiaohongshu_logger.info(_msg("✍️", "小人开始填标题、描述和话题"))
        await self.fill_meta(page)

        if self.publish_strategy == XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
            await self.set_schedule_time_xiaohongshu(page, self.publish_date)

    async def upload_note_content(self, page: Page) -> None:
        await self.prepare_note_content(page)
        while True:
            try:
                if self.publish_strategy == XIAOHONGSHU_PUBLISH_STRATEGY_SCHEDULED:
                    await page.locator('button:has-text("定时发布")').click()
                else:
                    await page.locator('button:has-text("发布")').click()
                await page.wait_for_url(
                    XHS_PUBLISH_SUCCESS_URL_PATTERN,
                    timeout=3000
                )
                xiaohongshu_logger.success(_msg("🥳", "图文发布成功，小人开心收工"))
                break
            except Exception:
                xiaohongshu_logger.info(_msg("🏃", "小人正在冲刺发布图文"))
                if self.debug:
                    await page.screenshot(full_page=True)
                await asyncio.sleep(0.5)

    async def upload(self, playwright: Playwright) -> None:
        xiaohongshu_logger.info(_msg("🧍", "小人先检查 cookie、图片和发布时间"))
        await self.validate_upload_args()
        xiaohongshu_logger.info(_msg("🥳", "图文上传前检查通过"))
        if self.draft_only:
            await self._save_draft_and_keep_editor(playwright, self.prepare_note_content, "image")
            return
        browser = await launch_browser_direct(
            playwright.chromium, headless=self.publish_headless(), channel="chrome"
        )
        context = await browser.new_context(
            permissions=["geolocation"],
            storage_state=self.account_file,
        )
        context = await set_init_script(context)

        try:
            page = await context.new_page()
            await self.upload_note_content(page)
            await context.storage_state(path=self.account_file)
            xiaohongshu_logger.success(_msg("🥳", "cookie 更新完毕"))
        finally:
            await context.close()
            await browser.close()

    async def xiaohongshu_upload_note(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)

    async def main(self):
        await self.xiaohongshu_upload_note()
