# -*- coding: utf-8 -*-
from utils.network import launch_browser_direct
from utils.douyin_browser import open_douyin_browser, save_douyin_storage
from datetime import datetime

import asyncio
import inspect
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from patchright.async_api import Page
from patchright.async_api import Playwright
from patchright.async_api import async_playwright
from patchright.async_api import TimeoutError as BrowserTimeoutError
from patchright.async_api import Error as BrowserError

from conf import DEBUG_MODE, LOCAL_CHROME_HEADLESS, LOCAL_CHROME_PATH
from uploader.base_video import BaseVideoUploader
from utils.base_social_media import set_init_script
from utils.login_qrcode import build_login_qrcode_path
from utils.login_qrcode import decode_qrcode_from_path
from utils.login_qrcode import print_terminal_qrcode
from utils.login_qrcode import remove_qrcode_file
from utils.login_qrcode import save_data_url_image
from utils.log import douyin_logger
from utils.publish_receipt import attempted, confirmed, stop_web_resubmission

DOUYIN_PUBLISH_STRATEGY_IMMEDIATE = "immediate"
DOUYIN_PUBLISH_STRATEGY_SCHEDULED = "scheduled"
DOUYIN_AUTH_TIMEOUT_MS = 15000
DOUYIN_UPLOAD_MAX_RETRIES = 2
DOUYIN_UPLOAD_RETRY_DELAY = 2
DOUYIN_UPLOAD_TIMEOUT_SECONDS = 300
DOUYIN_PUBLISH_TIMEOUT_SECONDS = 60
DOUYIN_VERIFICATION_TIMEOUT_SECONDS = 600
DOUYIN_DRAFT_SAVE_TIMEOUT_SECONDS = 30
# 抖音各版本把「暂存」写作存草稿/保存草稿，文案也会跟着调整
DOUYIN_DRAFT_BUTTON = re.compile(r"^(?:存草稿|保存草稿|存为草稿|存入草稿箱|暂存)$")
DOUYIN_DRAFT_SAVED_HINT = re.compile(
    r"(?:已保存|保存成功|已存入|已添加)\S{0,8}草稿|草稿\S{0,8}(?:已保存|保存成功)"
)


def _msg(emoji: str, text: str) -> str:
    return f"{emoji} {text}"


async def _emit_qrcode_callback(qrcode_callback, payload: dict):
    if not qrcode_callback:
        return

    callback_result = qrcode_callback(payload)
    if inspect.isawaitable(callback_result):
        await callback_result


def _build_login_result(success: bool, status: str, message: str, account_file: str, qrcode: dict | None = None, current_url: str = "") -> dict:
    return {
        "success": success,
        "status": status,
        "message": message,
        "account_file": str(account_file),
        "qrcode": qrcode,
        "current_url": current_url,
    }


async def _check_douyin_context(context):
    page = await context.new_page()
    try:
        await page.goto(
            "https://creator.douyin.com/creator-micro/content/upload",
            wait_until="domcontentloaded", timeout=30000,
        )
        login = page.get_by_text("手机号登录", exact=True).or_(
            page.get_by_text("扫码登录", exact=True)
        ).filter(visible=True)
        upload = page.locator('input[type="file"]')
        # The SPA can keep the upload URL while showing anonymous login controls.
        await login.or_(upload).first.wait_for(state="attached", timeout=DOUYIN_AUTH_TIMEOUT_MS)
        if await login.count():
            return False
        if page.url.startswith("https://creator.douyin.com/creator-micro/content/upload") and await upload.count():
            return True
        raise RuntimeError("抖音登录状态检查未完成，请检查网络后重试；尚未判定登录失效")
    finally:
        await page.close()


async def cookie_auth(account_file, *, profile_dir=None):
    async with async_playwright() as playwright:
        try:
            async with open_douyin_browser(
                playwright, account_file, profile_dir=profile_dir, headless=profile_dir is None,
            ) as context:
                context = await set_init_script(context)
                valid = await _check_douyin_context(context)
                if valid and profile_dir is not None:
                    await save_douyin_storage(context, account_file, profile_dir)
                return valid
        except BrowserTimeoutError:
            raise RuntimeError("抖音登录状态检查未完成，请检查网络后重试；尚未判定登录失效") from None


async def douyin_setup(account_file, handle=False, return_detail=False, qrcode_callback=None, headless: bool = LOCAL_CHROME_HEADLESS, profile_dir=None):
    if not os.path.exists(account_file) or not await cookie_auth(account_file, profile_dir=profile_dir):
        if not handle:
            result = _build_login_result(False, "cookie_invalid", "cookie文件不存在或已失效", account_file)
            return result if return_detail else False
        douyin_logger.info(_msg("🥹", "cookie 失效了，准备打开浏览器重新登录"))
        result = await douyin_cookie_gen(account_file, qrcode_callback=qrcode_callback, headless=headless, profile_dir=profile_dir)
        return result if return_detail else result["success"]

    result = _build_login_result(True, "cookie_valid", "cookie有效", account_file)
    return result if return_detail else True


async def _extract_douyin_qrcode_src(page: Page) -> str:
    scan_login_tab = page.get_by_text("扫码登录", exact=True).first
    await scan_login_tab.wait_for(timeout=30000)

    qrcode_img = (
        scan_login_tab
        .locator("..")
        .locator("xpath=following-sibling::div[1]")
        .locator('img[aria-label="二维码"]')
        .first
    )

    if not await qrcode_img.count():
        qrcode_img = page.get_by_role("img", name="二维码").first

    await qrcode_img.wait_for(state="visible", timeout=30000)
    src = await qrcode_img.get_attribute("src")
    if not src:
        raise RuntimeError("未获取到抖音登录二维码地址")

    return src


async def _save_douyin_qrcode(page: Page, account_file: str, previous_qrcode_path: Path | None = None, qrcode_callback=None) -> dict:
    qrcode_src = await _extract_douyin_qrcode_src(page)
    qrcode_path = save_data_url_image(qrcode_src, build_login_qrcode_path(account_file))
    if previous_qrcode_path and previous_qrcode_path != qrcode_path:
        if remove_qrcode_file(previous_qrcode_path):
            douyin_logger.info(_msg("🧹", f"临时二维码文件已清理: {previous_qrcode_path}"))
    douyin_logger.info(_msg("🖼️", f"二维码已经准备好啦，已保存到: {qrcode_path}"))
    qrcode_content = decode_qrcode_from_path(qrcode_path)
    if qrcode_content:
        print_terminal_qrcode(qrcode_content, qrcode_path, "抖音APP")
    else:
        douyin_logger.warning(_msg("😵", f"终端没法完整显示二维码，请打开 {qrcode_path} 扫码"))
    qrcode_info = {
        "image_path": str(qrcode_path),
        "image_data_url": qrcode_src,
    }
    await _emit_qrcode_callback(qrcode_callback, qrcode_info)
    return qrcode_info


async def _is_douyin_login_completed(page: Page) -> bool:
    if not page.url.startswith("https://creator.douyin.com/creator-micro/home"):
        return False

    login_markers = [
        page.get_by_text("扫码登录", exact=True).first,
        page.get_by_text("手机号登录", exact=True).first,
        page.get_by_text("二维码失效", exact=True).first,
        page.get_by_role("img", name="二维码").first,
    ]

    for marker in login_markers:
        if not await marker.count():
            continue
        try:
            if await marker.is_visible():
                return False
        except Exception:
            continue

    return True


async def _wait_for_douyin_login(page: Page, account_file: str, qrcode_info: dict, qrcode_callback=None, poll_interval: int = 3, max_checks: int = 100) -> dict:
    qrcode_path = Path(qrcode_info["image_path"])
    for _ in range(max_checks):
        if await _is_douyin_login_completed(page):
            douyin_logger.info(_msg("🥳", f"扫码成功，已经跳转到登录后页面: {page.url}"))
            return _build_login_result(True, "success", "抖音扫码登录成功", account_file, qrcode_info, page.url)

        expired_box = page.get_by_text("二维码失效", exact=True).locator("..").first
        if await expired_box.count() and await expired_box.is_visible():
            douyin_logger.warning(_msg("😵", "二维码失效了，小人马上去刷新"))
            await expired_box.click()
            await asyncio.sleep(1)
            qrcode_info = await _save_douyin_qrcode(page, account_file, qrcode_path, qrcode_callback=qrcode_callback)
            qrcode_path = Path(qrcode_info["image_path"])

        await asyncio.sleep(poll_interval)

    return _build_login_result(False, "timeout", "等待抖音扫码登录超时", account_file, qrcode_info, page.url)


async def douyin_cookie_gen(
    account_file,
    qrcode_callback=None,
    poll_interval: int = 3,
    max_checks: int = 100,
    headless: bool = LOCAL_CHROME_HEADLESS,
    profile_dir=None,
):
    async with async_playwright() as playwright:
        async with open_douyin_browser(
            playwright, account_file, profile_dir=profile_dir,
            headless=headless if profile_dir is None else False, load_credentials=False,
        ) as context:
            context = await set_init_script(context)
            qrcode_path = None
            result = _build_login_result(False, "failed", "抖音登录失败", account_file)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto("https://creator.douyin.com/")
                qrcode_info = await _save_douyin_qrcode(page, account_file, qrcode_callback=qrcode_callback)
                qrcode_path = Path(qrcode_info["image_path"])
                douyin_logger.info(_msg("🧍", "请扫码，小人正在耐心等待登录完成"))
                result = await _wait_for_douyin_login(
                    page, account_file, qrcode_info, qrcode_callback=qrcode_callback,
                    poll_interval=poll_interval, max_checks=max_checks,
                )
                if result["success"]:
                    await asyncio.sleep(2)
                    # Check in this context: launching the same profile again
                    # before it closes would race Chrome's profile lock.
                    if await _check_douyin_context(context):
                        await save_douyin_storage(context, account_file, profile_dir, reset_bootstrap=True)
                    else:
                        result = _build_login_result(
                            False, "cookie_invalid", "抖音扫码流程结束，但 cookie 校验失败",
                            account_file, qrcode_info, page.url,
                        )
            except Exception as exc:
                result = _build_login_result(False, "failed", str(exc), account_file, current_url=page.url if "page" in locals() else "")
            finally:
                if remove_qrcode_file(qrcode_path):
                    douyin_logger.info(_msg("🧹", f"临时二维码文件已清理: {qrcode_path}"))
                if not result["success"]:
                    douyin_logger.error(_msg("😢", f"登录失败: {result['message']}"))
            return result


class DouYinBaseUploader(BaseVideoUploader):
    def __init__(
        self,
        publish_date: datetime | int,
        account_file,
        publish_strategy: str = DOUYIN_PUBLISH_STRATEGY_IMMEDIATE,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        draft_only: bool = False,
    ):
        self.publish_date = publish_date
        self.account_file = account_file
        self.publish_strategy = publish_strategy
        self.debug = debug
        self.date_format = "%Y年%m月%d日 %H:%M"
        self.local_executable_path = LOCAL_CHROME_PATH
        self.headless = headless
        # 只暂存草稿：填好文案和封面后点「存草稿」，交给人工检查后再手动发布
        self.draft_only = bool(draft_only)
        self.draft_saved = False
        self.draft_save_timeout = DOUYIN_DRAFT_SAVE_TIMEOUT_SECONDS

    async def validate_base_args(self):
        if not os.path.exists(self.account_file):
            raise RuntimeError(f"cookie文件不存在，请先完成抖音登录: {self.account_file}")
        if not await cookie_auth(self.account_file, profile_dir=getattr(self, "browser_profile_dir", None)):
            raise RuntimeError(f"cookie文件已失效，请先完成抖音登录: {self.account_file}")
        if self.publish_strategy not in {DOUYIN_PUBLISH_STRATEGY_IMMEDIATE, DOUYIN_PUBLISH_STRATEGY_SCHEDULED}:
            raise ValueError(f"不支持的发布策略: {self.publish_strategy}")

        # 只存草稿时不设置定时发布：草稿箱里的时间对平台没有意义，也容易和人工发布冲突
        if self.publish_strategy == DOUYIN_PUBLISH_STRATEGY_SCHEDULED and not self.draft_only:
            self.publish_date = self.validate_publish_date(self.publish_date)
        else:
            self.publish_date = 0

    def _draft_button_groups(self, page: Page):
        """不同版本把草稿入口做成按钮、可点文本或发布旁的下拉项，按可靠度依次尝试。"""
        return (
            page.get_by_role("button", name=DOUYIN_DRAFT_BUTTON).filter(visible=True),
            page.locator(
                'button:has-text("存草稿"), button:has-text("保存草稿"), '
                'button:has-text("存入草稿箱")'
            ).filter(visible=True),
            page.get_by_text(DOUYIN_DRAFT_BUTTON).filter(visible=True),
        )

    async def _click_draft_button(self, page: Page) -> bool:
        for candidates in self._draft_button_groups(page):
            if await candidates.count():
                await candidates.first.click(timeout=5000)
                return True
        return False

    async def _click_draft_inside_more_menu(self, page: Page) -> bool:
        """有些版本把「存草稿」收进发布按钮旁的下拉菜单，只认菜单里的草稿项。"""
        more = page.get_by_role(
            "button", name=re.compile(r"^(?:更多|更多发布选项|展开)$")
        ).filter(visible=True)
        if not await more.count():
            return False
        try:
            await more.first.click(timeout=3000)
        except (BrowserTimeoutError, BrowserError):
            return False
        await page.wait_for_timeout(300)
        for candidates in (
            page.get_by_role("menuitem", name=DOUYIN_DRAFT_BUTTON).filter(visible=True),
            page.get_by_text(DOUYIN_DRAFT_BUTTON).filter(visible=True),
        ):
            if await candidates.count():
                await candidates.first.click(timeout=3000)
                return True
        return False

    async def _wait_draft_saved(self, page: Page, timeout: float | None = None) -> None:
        """只有看到保存提示或跳转离开编辑页才算存好，避免把失败当成功。"""
        timeout = self.draft_save_timeout if timeout is None else timeout
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hint = page.get_by_text(DOUYIN_DRAFT_SAVED_HINT).filter(visible=True)
            if await hint.count():
                return
            url = urlsplit(page.url)
            if url.hostname == "creator.douyin.com" and url.path.startswith(
                "/creator-micro/content/manage"
            ):
                return
            await asyncio.sleep(min(.5, max(0, deadline - time.monotonic())))
        raise RuntimeError(
            f"点击「存草稿」后等待 {timeout:g} 秒仍未收到抖音草稿保存确认，请到抖音创作者中心的草稿箱核实"
        )

    async def save_draft(self, page: Page) -> None:
        douyin_logger.info(_msg("💾", "小人把这条内容存进抖音草稿箱，先不发布"))
        report = getattr(self, "on_upload_progress", None)
        if report:
            report("正在保存抖音草稿")
        clicked = await self._click_draft_button(page)
        if not clicked:
            clicked = await self._click_draft_inside_more_menu(page)
        if not clicked:
            await self._capture_publish_diagnostic(page)
            raise RuntimeError(
                "没找到抖音的「存草稿」入口，草稿尚未保存。请检查发布页是否改版，或先用可见浏览器确认按钮位置"
            )
        await self._wait_draft_saved(page)
        self.draft_saved = True
        douyin_logger.success(_msg("🥳", "抖音草稿保存成功，去草稿箱就能看到"))

    async def _capture_publish_diagnostic(self, page):
        target = getattr(self, "publish_diagnostic_path", None)
        if not target:
            return
        try:
            target = Path(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            if getattr(self, "publish_verification_required", False):
                # Never save screenshots of a user's entered verification code.
                target.with_suffix(".txt").write_text("抖音要求人工安全验证，未收到发布成功确认。", encoding="utf-8")
                return
            await page.screenshot(path=str(target.with_suffix(".png")), full_page=True)
            target.with_suffix(".txt").write_text(
                await page.locator("body").inner_text(), encoding="utf-8"
            )
        except Exception:
            douyin_logger.warning("未能保存抖音发布页面诊断")

    async def set_schedule_time_douyin(self, page, publish_date):
        label_element = page.locator("[class^='radio']:has-text('定时发布')")
        await label_element.click()
        await asyncio.sleep(1)
        publish_date_hour = publish_date.strftime("%Y-%m-%d %H:%M")

        await asyncio.sleep(1)
        await page.locator('.semi-input[placeholder="日期和时间"]').click()
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.type(str(publish_date_hour))
        await page.keyboard.press("Enter")
        await asyncio.sleep(1)

    async def fill_title_and_description(self, page: Page, title: str, description: str, tags: list[str] | None = None):
        description_section = (
            page.get_by_text("作品描述", exact=True)
            .locator("xpath=ancestor::div[2]")
            .locator("xpath=following-sibling::div[1]")
        )

        title_input = description_section.locator('input[type="text"]').first
        await title_input.wait_for(state="visible", timeout=10000)
        await title_input.fill(title[:30])

        description_editor = description_section.locator('.zone-container[contenteditable="true"]').first
        await description_editor.wait_for(state="visible", timeout=10000)
        await description_editor.click()
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.press("Delete")
        await page.keyboard.type(description)

        for tag in tags or []:
            await page.keyboard.type(" #" + tag)
            await page.keyboard.press("Space")

        # Do not leave the mention menu over the next form section.
        await page.keyboard.press("Escape")
        await title_input.focus()

    async def _dismiss_mention_popup(self, page: Page):
        # The publish-mention-wrapper is the permanent recommendation bar, not
        # a popup. Escape and moving focus may dismiss transient suggestions;
        # never require that bar to disappear.
        await page.keyboard.press("Escape")
        title = page.locator('input[placeholder*="标题"]:visible, input[type="text"]:visible').first
        if await title.count():
            await title.focus()
            try:
                await title.click(timeout=1000)
            except BrowserTimeoutError:
                pass

        # Dismiss only this identified product guide, not arbitrary dialogs.
        guide = page.get_by_text("视频预览功能", exact=True).filter(visible=True).locator(
            'xpath=ancestor::*[.//*[normalize-space()="我知道了"]][1]'
        )
        if await guide.count() == 1:
            close = guide.get_by_text("我知道了", exact=True).filter(visible=True)
            if await close.count() == 1:
                await close.click(timeout=2000)

    async def set_location(self, page: Page, location: str = ""):
        if not location:
            return
        await page.locator('div.semi-select span:has-text("输入地理位置")').click()
        await page.keyboard.press("Backspace")
        await page.wait_for_timeout(2000)
        await page.keyboard.type(location)
        await page.wait_for_selector('div[role="listbox"] [role="option"]', timeout=5000)
        await page.locator('div[role="listbox"] [role="option"]').first.click()

    async def handle_product_dialog(self, page: Page, product_title: str):
        await page.wait_for_timeout(2000)
        await page.wait_for_selector('input[placeholder="请输入商品短标题"]', timeout=10000)
        short_title_input = page.locator('input[placeholder="请输入商品短标题"]')
        if not await short_title_input.count():
            douyin_logger.error(_msg("😵", "没找到商品短标题输入框"))
            return False

        product_title = product_title[:10]
        await short_title_input.fill(product_title)
        await page.wait_for_timeout(1000)

        finish_button = page.locator('button:has-text("完成编辑")')
        if "disabled" not in await finish_button.get_attribute("class"):
            await finish_button.click()
            douyin_logger.debug(_msg("🥳", "已点击“完成编辑”按钮"))
            await page.wait_for_selector(".semi-modal-content", state="hidden", timeout=5000)
            return True

        douyin_logger.error(_msg("😵", "“完成编辑”按钮是灰的，小人先把弹窗关掉"))
        cancel_button = page.locator('button:has-text("取消")')
        if await cancel_button.count():
            await cancel_button.click()
        else:
            close_button = page.locator(".semi-modal-close")
            await close_button.click()
        await page.wait_for_selector(".semi-modal-content", state="hidden", timeout=5000)
        return False

    async def set_product_link(self, page: Page, product_link: str, product_title: str):
        await page.wait_for_timeout(2000)
        try:
            await page.wait_for_selector("text=添加标签", timeout=10000)
            dropdown = page.get_by_text("添加标签").locator("..").locator("..").locator("..").locator(".semi-select").first
            if not await dropdown.count():
                douyin_logger.error(_msg("😵", "没找到标签下拉框"))
                return False
            douyin_logger.debug(_msg("🧍", "找到标签下拉框，小人准备选择“购物车”"))
            await dropdown.click()
            await page.wait_for_selector('[role="listbox"]', timeout=5000)
            await page.locator('[role="option"]:has-text("购物车")').click()
            douyin_logger.debug(_msg("🥳", "已经选中“购物车”"))

            await page.wait_for_selector('input[placeholder="粘贴商品链接"]', timeout=5000)
            input_field = page.locator('input[placeholder="粘贴商品链接"]')
            await input_field.fill(product_link)
            douyin_logger.debug(_msg("🔗", f"商品链接已经填好了: {product_link}"))

            add_button = page.locator('span:has-text("添加链接")')
            button_class = await add_button.get_attribute("class")
            if "disable" in button_class:
                douyin_logger.error(_msg("😵", "“添加链接”按钮现在点不了"))
                return False
            await add_button.click()
            douyin_logger.debug(_msg("🥳", "已点击“添加链接”按钮"))

            await page.wait_for_timeout(2000)
            error_modal = page.locator("text=未搜索到对应商品")
            if await error_modal.count():
                confirm_button = page.locator('button:has-text("确定")')
                await confirm_button.click()
                douyin_logger.error(_msg("😢", "这个商品链接无效"))
                return False

            if not await self.handle_product_dialog(page, product_title):
                return False

            douyin_logger.debug(_msg("🥳", "商品链接设置好了"))
            return True
        except Exception as e:
            douyin_logger.error(_msg("😢", f"设置商品链接时出错: {str(e)}"))
            return False


class DouYinVideo(DouYinBaseUploader):
    def __init__(
        self,
        title,
        file_path,
        tags,
        publish_date: datetime | int,
        account_file,
        thumbnail_landscape_path=None,
        productLink="",
        productTitle="",
        thumbnail_portrait_path=None,
        desc: str | None = None,
        publish_strategy: str = DOUYIN_PUBLISH_STRATEGY_IMMEDIATE,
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
        self.tags = tags
        self.thumbnail_landscape_path = thumbnail_landscape_path
        self.thumbnail_portrait_path = thumbnail_portrait_path
        self.productLink = productLink
        self.productTitle = productTitle
        self.desc = desc or ""

    async def validate_upload_args(self):
        await self.validate_base_args()
        if not self.title or not str(self.title).strip():
            raise ValueError("视频模式下，title 是必须的")

        self.file_path = str(self.validate_video_file(self.file_path))
        if self.thumbnail_landscape_path:
            self.thumbnail_landscape_path = str(self.validate_image_file(self.thumbnail_landscape_path))
        if self.thumbnail_portrait_path:
            self.thumbnail_portrait_path = str(self.validate_image_file(self.thumbnail_portrait_path))

    def _upload_context(self, playwright):
        # Douyin's local parser creates blob Workers. Its current response CSP
        # blocks them in automated Chrome, leaving parsing at 0% until failure.
        return open_douyin_browser(
            playwright, self.account_file, profile_dir=getattr(self, "browser_profile_dir", None),
            headless=self.headless, bypass_csp=True,
        )

    def _upload_phase(self, message):
        callback = getattr(self, "on_upload_progress", None)
        if callback:
            callback(message)

    async def _wait_for_upload(self, page, timeout=DOUYIN_UPLOAD_TIMEOUT_SECONDS):
        deadline = time.monotonic() + timeout
        last_log = 0
        while time.monotonic() < deadline:
            failure = page.get_by_text("上传失败", exact=False).filter(visible=True)
            if await failure.count():
                detail = (await failure.first.locator("..").inner_text())[:500]
                raise RuntimeError("抖音视频上传失败：" + detail)
            # Current pages use preview-button; older pages used long-card.
            # A retry label in the failure panel is not an upload receipt.
            current = page.locator('[class^="preview-button-"]:has(input[accept*="video"])').get_by_text("重新上传", exact=True).filter(visible=True)
            legacy = page.locator('[class^="long-card"]').get_by_text("重新上传", exact=True).filter(visible=True)
            if await current.count() or await legacy.count():
                douyin_logger.success("抖音视频上传完成")
                self._upload_phase("视频上传完成，正在准备发布")
                return
            if time.monotonic() - last_log > 15:
                progress = page.locator("div.progress-div").filter(visible=True)
                detail = (await progress.first.inner_text())[-250:] if await progress.count() else "等待解析或上传完成"
                douyin_logger.info("抖音视频上传中：" + detail)
                last_log = time.monotonic()
            await asyncio.sleep(min(1, max(0, deadline - time.monotonic())))
        raise RuntimeError(f"抖音视频上传等待超时（{timeout:g} 秒），未提交发布")

    async def _upload_video_attempt(self, page):
        await page.goto(
            "https://creator.douyin.com/creator-micro/content/upload",
            wait_until="domcontentloaded", timeout=30000,
        )
        upload = page.locator('input[type="file"][accept*="video"]').first
        await upload.wait_for(state="attached", timeout=15000)
        await upload.set_input_files(self.file_path)
        await page.wait_for_url(
            lambda url: "/creator-micro/content/post/video" in url or "/creator-micro/content/publish" in url,
            wait_until="domcontentloaded", timeout=45000,
        )
        await self.fill_title_and_description(page, self.title, self.desc, self.tags)
        await self._wait_for_upload(page)

    async def _upload_video_with_retries(self, page):
        for attempt in range(DOUYIN_UPLOAD_MAX_RETRIES + 1):
            phase = f"正在上传视频（第 {attempt + 1}/{DOUYIN_UPLOAD_MAX_RETRIES + 1} 次）"
            douyin_logger.info(phase)
            self._upload_phase(phase)
            try:
                await self._upload_video_attempt(page)
                return
            except (RuntimeError, BrowserError) as exc:
                detail = "抖音页面加载或上传等待超时" if isinstance(exc, BrowserTimeoutError) else str(exc)[:500]
                if attempt == DOUYIN_UPLOAD_MAX_RETRIES:
                    raise RuntimeError(f"抖音视频上传失败，已重试 {DOUYIN_UPLOAD_MAX_RETRIES} 次，停止重试。{detail}") from None
                douyin_logger.warning(f"{detail}；准备第 {attempt + 1}/{DOUYIN_UPLOAD_MAX_RETRIES} 次重试")
                # Restart the upload page and restore the draft fields rather
                # than searching for an obsolete retry input indefinitely.
                await asyncio.sleep(DOUYIN_UPLOAD_RETRY_DELAY)

    async def handle_auto_video_cover(self, page):
        if await page.get_by_text("请设置封面后再发布").first.is_visible():
            douyin_logger.info(_msg("🧍", "发布前还得先把封面弄好"))
            recommend_cover = page.locator('[class^="recommendCover-"]').first
            if await recommend_cover.count():
                douyin_logger.info(_msg("🏃", "小人去选第一个推荐封面"))
                try:
                    await recommend_cover.click()
                    await asyncio.sleep(1)
                    confirm_text = "是否确认应用此封面？"
                    if await page.get_by_text(confirm_text).first.is_visible():
                        douyin_logger.info(_msg("🪟", f"弹出确认框了: {confirm_text}"))
                        await page.get_by_role("button", name="确定").click()
                        douyin_logger.info(_msg("🥳", "推荐封面已经应用"))
                        await asyncio.sleep(1)
                    douyin_logger.info(_msg("🥳", "封面选择流程完成"))
                    return True
                except Exception as e:
                    douyin_logger.warning(_msg("😵", f"推荐封面没选成功: {e}"))
        return False

    async def _publish_video(
        self, page, timeout=DOUYIN_PUBLISH_TIMEOUT_SECONDS,
        verification_timeout=DOUYIN_VERIFICATION_TIMEOUT_SECONDS,
    ):
        button = page.get_by_role("button", name="发布", exact=True)
        await button.wait_for(state="visible", timeout=15000)
        attempted(self)
        try:
            await button.click(timeout=15000)
            self._upload_phase("已点击发布，正在等待平台确认")
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                url = urlsplit(page.url)
                if url.hostname == "creator.douyin.com" and url.path.startswith("/creator-micro/content/manage"):
                    self.publish_verification_required = False
                    confirmed(self)
                    douyin_logger.success("抖音已确认发布并进入内容管理")
                    return
                challenge = page.get_by_text("接收短信验证码", exact=True).filter(visible=True)
                if not getattr(self, "publish_verification_required", False) and await challenge.count():
                    self.publish_verification_required = True
                    message = "抖音要求短信验证，请在弹出的抖音浏览器中完成；验证后继续发布，最多等待 10 分钟"
                    douyin_logger.warning(message)
                    callback = getattr(self, "on_publish_verification", None)
                    if callback:
                        callback(message)
                    await page.bring_to_front()
                    deadline = time.monotonic() + verification_timeout
                await asyncio.sleep(min(.5, max(0, deadline - time.monotonic())))
            if getattr(self, "publish_verification_required", False):
                raise RuntimeError("抖音安全验证等待超时，未收到平台发布确认，请先核实结果")
            hints = page.locator('[role="alert"], [role="dialog"], .semi-toast-content').filter(visible=True)
            detail = "；".join(await hints.all_text_contents())[:600]
            raise RuntimeError(
                f"抖音发布后未收到平台确认（等待 {timeout:g} 秒）"
                + (f"。页面提示：{detail}" if detail else "，请到平台核实")
            )
        except Exception:
            await self._capture_publish_diagnostic(page)
            raise

    @staticmethod
    def _cover_direction_label(page, direction):
        axis = "竖" if direction == "portrait" else "横"
        return page.get_by_text(
            re.compile(rf"^{axis}(?:版)?封面\s*(?:\d+\s*[:：]\s*\d+)?$")
        ).filter(visible=True)

    async def _open_cover_editor(self, page: Page, *, direction=None, timeout: float = 15):
        await self._dismiss_mention_popup(page)
        modal = page.locator('div[id*="creator-content-modal"]:visible').or_(
            page.locator('[role="dialog"]:visible, .semi-modal-content:visible').filter(
                has=page.locator('input[type="file"]')
            )
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await modal.count():
                return modal.first
            scope = page
            if direction:
                # Each card has its own real "选择封面" action, including divs
                # whose class starts with title. Find the nearest card by label.
                cards = self._cover_direction_label(page, direction).locator(
                    'xpath=ancestor::*[.//*[normalize-space()="选择封面" or normalize-space()="编辑封面"]][1]'
                )
                if await cards.count() != 1:
                    raise RuntimeError("无法确定抖音横/竖封面卡片，尚未提交发布")
                other = "landscape" if direction == "portrait" else "portrait"
                if await self._cover_direction_label(cards, other).count():
                    raise RuntimeError("无法确定抖音横/竖封面卡片，尚未提交发布")
                scope = cards
            action_names = re.compile(r"^(选择封面|编辑封面|设置封面)$")
            buttons = scope.get_by_role("button", name=action_names).filter(visible=True)
            controls = scope.get_by_text(action_names).filter(visible=True)
            if direction and await controls.count() != 1:
                raise RuntimeError("无法确定抖音横/竖封面入口，尚未提交发布")
            for candidates in (buttons, controls):
                for index in range(await candidates.count()):
                    remaining = (deadline - time.monotonic()) * 1000
                    if remaining <= 0:
                        break
                    try:
                        await candidates.nth(index).click(timeout=min(1500, remaining))
                        await modal.first.wait_for(state="visible", timeout=min(1500, max(1, (deadline - time.monotonic()) * 1000)))
                        return modal.first
                    except BrowserTimeoutError:
                        await self._dismiss_mention_popup(page)
            await page.wait_for_timeout(100)
        raise RuntimeError("未能打开抖音封面编辑窗口，尚未提交发布。请检查页面上的封面入口或遮挡提示")

    async def _upload_cover_image(self, modal, direction, path, *, separate_card):
        axis = "竖" if direction == "portrait" else "横"
        steps = modal.locator('[class*="steps"], [role="tablist"]')
        if await steps.count():
            step = steps.get_by_text(re.compile(rf"{axis}.*封面|{axis}版|{axis}图")).filter(visible=True)
            if await step.count() != 1:
                raise RuntimeError(f"无法确定抖音{axis}版封面选项，尚未提交发布")
            await step.click(timeout=3000)
        elif not separate_card:
            raise RuntimeError("无法确定抖音封面方向，尚未提交发布")

        # The visible caption can be covered by Semi Upload's icon/drop layer.
        # Resolve its own component input before trying an actual file chooser.
        # Other inputs in this editor belong to AI references and stickers.
        local = modal.get_by_text("上传封面", exact=True).filter(visible=True)
        if await local.count() == 1:
            upload = local.locator(
                'xpath=ancestor::*[.//input[@type="file"]][1]'
            ).locator('input[type="file"]').and_(modal.locator('input[type="file"]'))
            # Native labels can refer to an input outside their component.
            label = local.locator('xpath=ancestor-or-self::label[@for][1]')
            if await label.count() == 1:
                input_id = await label.get_attribute("for")
                upload = modal.locator(f'input[type="file"][id={json.dumps(input_id)}]')
            if await upload.count() != 1:
                # The current editor's upload drop layer can be a sibling of
                # the caption. Its component class distinguishes it from the
                # reference-image inputs elsewhere in the modal.
                upload = modal.locator('div.semi-upload[class*="upload-"] input.semi-upload-hidden-input')
            if await upload.count() == 1:
                await upload.set_input_files(path, timeout=10000)
            else:
                component = local.locator(
                    'xpath=ancestor-or-self::*[contains(concat(" ",normalize-space(@class)," ")," semi-upload ")][1]'
                )
                if await component.count() != 1:
                    raise RuntimeError(f"无法确定抖音{axis}版封面上传组件，尚未提交发布")
                async with modal.page.expect_file_chooser(timeout=5000) as choosing:
                    await component.click(timeout=3000)
                chooser = await choosing.value
                await chooser.set_files(path, timeout=10000)
        else:
            # Older editors expose a single inline image input without a label.
            upload = modal.locator('input[type="file"]')
            await upload.first.wait_for(state="attached", timeout=5000)
            if await upload.count() != 1:
                raise RuntimeError(f"无法确定抖音{axis}版封面上传控件，尚未提交发布")
            await upload.set_input_files(path, timeout=10000)
        # Allow the platform to decode the image before applying its crop.
        await modal.page.wait_for_timeout(2000)
        douyin_logger.info(_msg("🖼️", f"{axis}版封面上传完成"))

    async def _finish_cover_editor(self, modal):
        await modal.get_by_role("button", name="完成", exact=True).click(timeout=10000)
        await modal.wait_for(state="hidden", timeout=10000)

    async def set_thumbnail(self, page: Page):
        if not self.thumbnail_landscape_path and not self.thumbnail_portrait_path:
            return

        douyin_logger.info(_msg("🏃", "小人正在设置视频封面"))
        self._upload_phase("正在设置抖音视频封面")
        try:
            covers = [("portrait", self.thumbnail_portrait_path), ("landscape", self.thumbnail_landscape_path)]
            separate_cards = any([
                await self._cover_direction_label(page, direction).count()
                for direction, _ in covers
            ])
            first_direction = next(direction for direction, path in covers if path)
            modal = await self._open_cover_editor(
                page, direction=first_direction if separate_cards else None
            )
            shared_editor = await modal.locator('[class*="steps"], [role="tablist"]').count()
            if separate_cards and not shared_editor:
                for direction, path in covers:
                    if path:
                        if direction != first_direction:
                            modal = await self._open_cover_editor(page, direction=direction)
                        await self._upload_cover_image(modal, direction, path, separate_card=True)
                        await self._finish_cover_editor(modal)
            else:
                # Current and older shared editors set both covers before Done.
                for direction, path in covers:
                    if path:
                        await self._upload_cover_image(modal, direction, path, separate_card=False)
                await self._finish_cover_editor(modal)
        except (RuntimeError, BrowserError):
            await self._capture_publish_diagnostic(page)
            raise
        douyin_logger.info(_msg("🥳", "视频封面设置完成"))

    async def upload(self, playwright: Playwright) -> None:
        douyin_logger.info(_msg("🧍", "小人先检查 cookie、视频文件、封面和发布时间"))
        await self.validate_upload_args()
        douyin_logger.info(_msg("🥳", "上传前检查通过"))

        async with self._upload_context(playwright) as context:
            context = await set_init_script(context)
            page = context.pages[0] if context.pages else await context.new_page()
            await self._upload_video_with_retries(page)

            if self.productLink and self.productTitle:
                douyin_logger.info(_msg("🛒", "小人正在设置商品链接"))
                await self.set_product_link(page, self.productLink, self.productTitle)
                douyin_logger.info(_msg("🥳", "商品链接设置完成"))

            await self.set_thumbnail(page)

            third_part_element = '[class^="info"] > [class^="first-part"] div div.semi-switch'
            if await page.locator(third_part_element).count():
                if "semi-switch-checked" not in await page.eval_on_selector(third_part_element, "div => div.className"):
                    await page.locator(third_part_element).locator("input.semi-switch-native-control").click()

            if self.publish_strategy == DOUYIN_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
                await self.set_schedule_time_douyin(page, self.publish_date)

            if self.draft_only:
                await self.save_draft(page)
            else:
                await self._publish_video(page)

            await save_douyin_storage(context, self.account_file, getattr(self, "browser_profile_dir", None))
            douyin_logger.success(_msg("🥳", "cookie 更新完毕"))
            await asyncio.sleep(2)

    async def douyin_upload_video(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)

    async def main(self):
        await self.douyin_upload_video()


class DouYinNote(DouYinBaseUploader):
    def __init__(
        self,
        image_paths,
        note,
        tags,
        publish_date: datetime | int,
        account_file,
        title: str | None = None,
        publish_strategy: str = DOUYIN_PUBLISH_STRATEGY_IMMEDIATE,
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
        self.title = title or (self.note[:30] if self.note else "")
        self.tags = tags or []

    async def validate_upload_args(self):
        await self.validate_base_args()
        if not self.title or not str(self.title).strip():
            raise ValueError("图文模式下，title 是必须的")
        if not self.image_paths:
            raise ValueError("图文模式下，图片是必须的")

        if isinstance(self.image_paths, (str, Path)):
            self.image_paths = [self.image_paths]

        if len(self.image_paths) > 35:
            raise ValueError("图文模式下最多只支持上传 35 张图片")

        normalized_image_paths = []
        for image_path in self.image_paths:
            normalized_image_paths.append(str(self.validate_image_file(image_path)))
        self.image_paths = normalized_image_paths

    async def upload_note_content(self, page: Page) -> None:
        douyin_logger.info(_msg("🏃", f"小人开始搬运图文，共 {len(self.image_paths)} 张图片"))
        douyin_logger.info(_msg("🔀", "小人正在切换到图文发布"))
        await page.get_by_text("发布图文", exact=True).click()
        await page.wait_for_timeout(1000)

        douyin_logger.info(_msg("📤", "小人正在上传图片"))
        await page.locator("div[class^='container'] input[accept*='image']").set_input_files(self.image_paths)

        while True:
            try:
                await page.wait_for_url(
                    "**/creator-micro/content/post/image?**",
                    timeout=3000,
                )
                douyin_logger.info(_msg("🥳", "已经进入图文发布页面"))
                break
            except Exception:
                douyin_logger.debug(_msg("🧍", "小人还在等图片上传完成"))
                await asyncio.sleep(0.5)

        await asyncio.sleep(1)
        douyin_logger.info(_msg("✍️", "小人开始填标题、描述和话题"))
        await self.fill_title_and_description(page, self.title, self.note, self.tags)
        douyin_logger.info(_msg("🏷️", f"小人一共贴了 {len(self.tags)} 个话题"))

        if self.publish_strategy == DOUYIN_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
            await self.set_schedule_time_douyin(page, self.publish_date)

        if self.draft_only:
            await self.save_draft(page)
            return

        while True:
            try:
                publish_button = page.get_by_role("button", name="发布", exact=True)
                if await publish_button.count():
                    await publish_button.click()
                await page.wait_for_url(
                    "**/creator-micro/content/manage?enter_from=publish**",
                    timeout=3000,
                )
                douyin_logger.success(_msg("🥳", "图文发布成功，小人开心收工"))
                break
            except Exception:
                douyin_logger.info(_msg("🏃", "小人正在冲刺发布图文"))
                await asyncio.sleep(0.5)

    async def upload(self, playwright: Playwright) -> None:
        douyin_logger.info(_msg("🧍", "小人先检查 cookie、图片和发布时间"))
        await self.validate_upload_args()
        douyin_logger.info(_msg("🥳", "图文上传前检查通过"))

        browser = await launch_browser_direct(playwright.chromium, headless=self.headless, channel="chrome")
        context = await browser.new_context(
            storage_state=f"{self.account_file}",
            permissions=["geolocation"],
        )
        context = await set_init_script(context)

        upload_success = False
        try:
            page = await context.new_page()
            await page.goto("https://creator.douyin.com/creator-micro/content/upload")
            douyin_logger.info(_msg("🧭", "小人正在赶往图文发布页"))
            await page.wait_for_url("https://creator.douyin.com/creator-micro/content/upload")

            await self.upload_note_content(page)
            upload_success = True
        finally:
            if upload_success:
                await context.storage_state(path=self.account_file)
                douyin_logger.success(_msg("🥳", "cookie 更新完毕"))
                await asyncio.sleep(2)
            await context.close()
            await browser.close()

    async def douyin_upload_note(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)
