# -*- coding: utf-8 -*-
from __future__ import annotations

from utils.network import launch_browser_direct

import asyncio
import inspect
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from patchright.async_api import Locator, Page
from patchright.async_api import Playwright
from patchright.async_api import async_playwright
from patchright.async_api import TimeoutError as PlaywrightTimeoutError

from conf import DEBUG_MODE, LOCAL_CHROME_HEADLESS, LOCAL_CHROME_PATH
from uploader.base_video import BaseVideoUploader
from utils.base_social_media import set_init_script
from utils.files_times import get_absolute_path
from utils.login_qrcode import build_login_qrcode_path
from utils.login_qrcode import decode_qrcode_from_path
from utils.login_qrcode import print_terminal_qrcode
from utils.login_qrcode import remove_qrcode_file
from utils.login_qrcode import save_data_url_image
from utils.log import kuaishou_logger
from utils.publish_receipt import attempted, confirmed, stop_web_resubmission

KUAISHOU_UPLOAD_URL = "https://cp.kuaishou.com/article/publish/video"
KUAISHOU_MANAGE_URL = "https://cp.kuaishou.com/article/manage/video?status=2&from=publish"
KUAISHOU_LOGIN_URL = "https://passport.kuaishou.com/pc/account/login/?sid=kuaishou.web.cp.api&callback=https%3A%2F%2Fcp.kuaishou.com%2Frest%2Finfra%2Fsts%3FfollowUrl%3Dhttps%253A%252F%252Fcp.kuaishou.com%252Farticle%252Fpublish%252Fvideo%26setRootDomain%3Dtrue"
KUAISHOU_UPLOAD_URL_PATTERN = "**/article/publish/video**"
KUAISHOU_MANAGE_URL_PATTERN = "**/article/manage/video?status=2&from=publish**"
KUAISHOU_COOKIE_INVALID_SELECTOR = "div.names div.container div.name:text('机构服务')"
KUAISHOU_PUBLISH_STRATEGY_IMMEDIATE = "immediate"
KUAISHOU_PUBLISH_STRATEGY_SCHEDULED = "scheduled"
KUAISHOU_IDENTITY_VERIFICATION_SELECTOR = (
    '.identity-verification-wrapper:visible, '
    'iframe[src*="passport.kuaishou.com/pc/identity/"]:visible'
)
KUAISHOU_DESCRIPTION_EDITORS = (
    'textarea:not([readonly]):not([disabled]):visible, '
    '[contenteditable="true"]:visible, [contenteditable="plaintext-only"]:visible'
)
KUAISHOU_DRAFT_SAVE_TIMEOUT_SECONDS = 30
# 快手把暂存叫「存草稿」，个别版本写作保存草稿/存草稿箱
KUAISHOU_DRAFT_BUTTON = re.compile(r"^(?:存草稿|存草稿箱|保存草稿|暂存)$")
KUAISHOU_DRAFT_SAVED_HINT = re.compile(
    r"(?:已保存|保存成功|已存入|已添加)\S{0,8}草稿|草稿\S{0,8}(?:已保存|保存成功)"
)


def _msg(emoji: str, text: str) -> str:
    return f"{emoji} {text}"


def _print_ks_qrcode(qrcode_content: str, qrcode_path: Path) -> None:
    try:
        print_terminal_qrcode(qrcode_content, qrcode_path, "快手APP", compact=False, border=2)
    except TypeError as exc:
        if "unexpected keyword argument 'compact'" not in str(exc):
            raise
        kuaishou_logger.warning(_msg("😵", "检测到旧版二维码打印函数，小人切回兼容模式继续登录"))
        print_terminal_qrcode(qrcode_content, qrcode_path, "快手APP")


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


async def _is_ks_cookie_invalid(page: Page, timeout: int = 5000) -> bool:
    try:
        await page.wait_for_selector(KUAISHOU_COOKIE_INVALID_SELECTOR, timeout=timeout)
        return True
    except Exception:
        return False


async def _extract_ks_qrcode_src(page: Page) -> str:
    login_form = page.locator("main#login-form").first
    await login_form.wait_for(state="visible", timeout=30000)

    qrcode_img = login_form.locator('div.qr-login img[alt="qrcode"]').first
    try:
        if not await qrcode_img.count() or not await qrcode_img.is_visible():
            platform_switch = login_form.locator("div.platform-switch").first
            await platform_switch.wait_for(state="visible", timeout=10000)
            await platform_switch.click()
            await asyncio.sleep(1)
    except Exception:
        platform_switch = login_form.locator("div.platform-switch").first
        await platform_switch.wait_for(state="visible", timeout=10000)
        await platform_switch.click()
        await asyncio.sleep(1)

    await qrcode_img.wait_for(state="visible", timeout=15000)

    qrcode_src = await qrcode_img.get_attribute("src")
    if not qrcode_src:
        raise RuntimeError("未获取到快手登录二维码地址")

    return qrcode_src


async def _save_ks_qrcode(page: Page, account_file: str, previous_qrcode_path: Path | None = None, qrcode_callback=None) -> dict:
    qrcode_src = await _extract_ks_qrcode_src(page)
    qrcode_path = save_data_url_image(qrcode_src, build_login_qrcode_path(account_file, suffix="ks_login_qrcode"))

    if previous_qrcode_path and previous_qrcode_path != qrcode_path:
        if remove_qrcode_file(previous_qrcode_path):
            kuaishou_logger.info(_msg("🧹", f"临时二维码文件已清理: {previous_qrcode_path}"))

    kuaishou_logger.info(_msg("🖼️", f"二维码已经准备好啦，已保存到: {qrcode_path}"))
    qrcode_content = decode_qrcode_from_path(qrcode_path)
    if qrcode_content:
        _print_ks_qrcode(qrcode_content, qrcode_path)
    else:
        kuaishou_logger.warning(_msg("😵", f"终端没法完整显示二维码，请打开 {qrcode_path} 扫码"))

    qrcode_info = {
        "image_path": str(qrcode_path),
        "image_data_url": qrcode_src,
    }
    await _emit_qrcode_callback(qrcode_callback, qrcode_info)
    return qrcode_info


async def _is_ks_qrcode_expired(page: Page) -> bool:
    expired_box = page.locator("div.qrcode-status.qrcode-status-timeout").first
    try:
        if not await expired_box.count():
            return False
        return await expired_box.is_visible()
    except Exception:
        return False


async def _is_ks_login_page_gone(page: Page) -> bool:
    try:
        login_form = page.locator("main#login-form").first
        if not await login_form.count():
            return True
        return not await login_form.is_visible()
    except Exception:
        return True


async def cookie_auth(account_file):
    async with async_playwright() as playwright:
        if LOCAL_CHROME_PATH:
            browser = await launch_browser_direct(playwright.chromium, headless=True, executable_path=LOCAL_CHROME_PATH)
        else:
            browser = await launch_browser_direct(playwright.chromium, headless=True, channel="chrome")
        try:
            context = await browser.new_context(storage_state=account_file)
            context = await set_init_script(context)
            page = await context.new_page()
            await page.goto(KUAISHOU_UPLOAD_URL)
            if await _is_ks_cookie_invalid(page):
                kuaishou_logger.info(_msg("🥹", "cookie 已失效，得重新登录一下"))
                return False

            kuaishou_logger.success(_msg("🥳", "cookie 有效"))
            return True
        except Exception as exc:
            kuaishou_logger.warning(_msg("😵", f"cookie 校验时出错，按失效处理: {exc}"))
            return False
        finally:
            await browser.close()


async def ks_setup(account_file, handle=False, return_detail=False, qrcode_callback=None, headless: bool = LOCAL_CHROME_HEADLESS):
    account_file = get_absolute_path(account_file, "ks_uploader")
    if not os.path.exists(account_file) or not await cookie_auth(account_file):
        if not handle:
            result = _build_login_result(False, "cookie_invalid", "cookie文件不存在或已失效", account_file)
            return result if return_detail else False
        kuaishou_logger.info(_msg("🥹", "cookie 失效了，准备重新登录快手创作者平台"))
        result = await get_ks_cookie(account_file, qrcode_callback=qrcode_callback, headless=headless)
        return result if return_detail else result["success"]

    result = _build_login_result(True, "cookie_valid", "cookie有效", account_file)
    return result if return_detail else True


async def get_ks_cookie(
    account_file,
    qrcode_callback=None,
    headless: bool = LOCAL_CHROME_HEADLESS,
    poll_interval: int = 3,
    max_checks: int = 100,
):
    if headless:
        kuaishou_logger.info(_msg("🖼️", "快手登录将以无头模式运行，小人会输出终端二维码并保存本地二维码图片"))

    async with async_playwright() as playwright:
        if LOCAL_CHROME_PATH:
            browser = await launch_browser_direct(playwright.chromium, headless=headless, executable_path=LOCAL_CHROME_PATH)
        else:
            browser = await launch_browser_direct(playwright.chromium, headless=headless, channel="chrome")
        context = await browser.new_context()
        context = await set_init_script(context)
        qrcode_path = None
        qrcode_info = None
        result = _build_login_result(False, "failed", "快手登录失败", account_file)
        try:
            page = await context.new_page()
            await page.goto(KUAISHOU_LOGIN_URL)
            kuaishou_logger.info(_msg("🧍", "请在浏览器里扫码登录快手，小人正在耐心等待"))

            qrcode_info = await _save_ks_qrcode(page, account_file, qrcode_callback=qrcode_callback)
            qrcode_path = Path(qrcode_info["image_path"])

            for _ in range(max_checks):
                if page.url.startswith(KUAISHOU_UPLOAD_URL) or await _is_ks_login_page_gone(page):
                    await context.storage_state(path=account_file)
                    if await cookie_auth(account_file):
                        kuaishou_logger.success(_msg("🥳", "快手扫码登录成功，小人开心收工"))
                        result = _build_login_result(True, "success", "快手扫码登录成功", account_file, qrcode_info, page.url)
                    else:
                        kuaishou_logger.error(_msg("😢", "快手扫码完成了，但 cookie 校验失败"))
                        result = _build_login_result(
                            False,
                            "cookie_invalid",
                            "快手扫码流程结束，但 cookie 校验失败",
                            account_file,
                            qrcode_info,
                            page.url,
                        )
                    return result

                if qrcode_info and await _is_ks_qrcode_expired(page):
                    kuaishou_logger.warning(_msg("😵", "二维码失效了，小人马上去刷新"))
                    refresh_button = page.locator("p.qrcode-refresh").first
                    if await refresh_button.count():
                        await refresh_button.click()
                        await asyncio.sleep(1)
                    qrcode_info = await _save_ks_qrcode(
                        page,
                        account_file,
                        qrcode_path,
                        qrcode_callback=qrcode_callback,
                    )
                    qrcode_path = Path(qrcode_info["image_path"])

                await asyncio.sleep(poll_interval)

            result = _build_login_result(
                False,
                "timeout",
                "等待快手扫码登录超时",
                account_file,
                qrcode_info,
                page.url,
            )
        except Exception as exc:
            result = _build_login_result(False, "failed", str(exc), account_file, current_url=page.url if "page" in locals() else "")
        finally:
            if remove_qrcode_file(qrcode_path):
                kuaishou_logger.info(_msg("🧹", f"临时二维码文件已清理: {qrcode_path}"))
            if not result["success"]:
                kuaishou_logger.error(_msg("😢", f"登录失败: {result['message']}"))
            await context.close()
            await browser.close()

    return result


class KSBaseUploader(BaseVideoUploader):
    def __init__(
        self,
        publish_date: datetime | int,
        account_file,
        publish_strategy: str | None = None,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        draft_only: bool = False,
    ):
        self.publish_date = publish_date
        self.account_file = str(account_file)
        self.publish_strategy = publish_strategy
        self.debug = debug
        self.headless = headless
        self.local_executable_path = LOCAL_CHROME_PATH
        self.date_format = "%Y-%m-%d %H:%M"
        # 只暂存草稿：填好文案和封面后点「存草稿」，交给人工检查后再手动发布
        self.draft_only = bool(draft_only)
        self.draft_saved = False
        self.draft_save_timeout = KUAISHOU_DRAFT_SAVE_TIMEOUT_SECONDS

    async def validate_base_args(self):
        if not os.path.exists(self.account_file):
            raise RuntimeError(f"cookie文件不存在，请先完成快手登录: {self.account_file}")
        if not await cookie_auth(self.account_file):
            raise RuntimeError(f"cookie文件已失效，请先完成快手登录: {self.account_file}")

        if self.publish_strategy is None:
            self.publish_strategy = (
                KUAISHOU_PUBLISH_STRATEGY_SCHEDULED
                if self.publish_date != 0
                else KUAISHOU_PUBLISH_STRATEGY_IMMEDIATE
            )

        if self.publish_strategy not in {
            KUAISHOU_PUBLISH_STRATEGY_IMMEDIATE,
            KUAISHOU_PUBLISH_STRATEGY_SCHEDULED,
        }:
            raise ValueError(f"不支持的发布策略: {self.publish_strategy}")

        # 只存草稿时不设定时发布：草稿箱里的时间没有意义，也容易和人工发布冲突
        if self.publish_strategy == KUAISHOU_PUBLISH_STRATEGY_SCHEDULED and not self.draft_only:
            self.publish_date = self.validate_publish_date(self.publish_date)
        else:
            self.publish_date = 0

    async def set_schedule_time(self, page: Page, publish_date: datetime):
        kuaishou_logger.info(_msg("🕒", "小人准备设置定时发布时间"))
        publish_date_hour = publish_date.strftime("%Y-%m-%d %H:%M:%S")
        await page.locator("label:text('发布时间')").locator("xpath=following-sibling::div").locator(".ant-radio-input").nth(1).click()
        await asyncio.sleep(1)
        await page.locator('div.ant-picker-input input[placeholder="选择日期时间"]').click()
        await asyncio.sleep(1)
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.type(publish_date_hour)
        await page.keyboard.press("Enter")
        await asyncio.sleep(1)

    def _draft_button_groups(self, page: Page):
        """快手各版本的草稿入口可能是 button、a 或纯文本，按可靠度依次尝试。"""
        return (
            page.get_by_role("button", name=KUAISHOU_DRAFT_BUTTON).filter(visible=True),
            page.locator(
                'button:has-text("存草稿"), a:has-text("存草稿"), '
                'button:has-text("保存草稿"), a:has-text("保存草稿")'
            ).filter(visible=True),
            page.get_by_text(KUAISHOU_DRAFT_BUTTON).filter(visible=True),
        )

    async def _wait_draft_saved(self, page: Page, timeout: float | None = None) -> None:
        """看到保存提示或跳转离开编辑页才算存好，避免把失败当成功。"""
        timeout = self.draft_save_timeout if timeout is None else timeout
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            hint = page.get_by_text(KUAISHOU_DRAFT_SAVED_HINT).filter(visible=True)
            if await hint.count():
                return
            url = urlsplit(page.url)
            if url.hostname == "cp.kuaishou.com" and url.path.startswith("/article/manage"):
                return
            await page.wait_for_timeout(300)
        raise RuntimeError(
            f"点击「存草稿」后等待 {timeout:g} 秒仍未收到快手草稿保存确认，请到快手创作者中心的草稿箱核实"
        )

    async def save_draft(self, page: Page) -> None:
        kuaishou_logger.info(_msg("💾", "小人把这条内容存进快手草稿箱，先不发布"))
        report = getattr(self, "on_upload_progress", None)
        if report:
            report("正在保存快手草稿")
        clicked = False
        for candidates in self._draft_button_groups(page):
            if await candidates.count():
                await candidates.first.click(timeout=5000)
                clicked = True
                break
        if not clicked:
            await self.capture_description_diagnostic(page)
            raise RuntimeError(
                "没找到快手的「存草稿」入口，草稿尚未保存。请检查发布页是否改版，或先用可见浏览器确认按钮位置"
            )
        await self._wait_draft_saved(page)
        self.draft_saved = True
        kuaishou_logger.success(_msg("🥳", "快手草稿保存成功，去草稿箱就能看到"))

    async def wait_for_identity_verification(self, page: Page, *, timeout: float = 600) -> bool:
        """Leave platform identity checks to the user in the visible browser."""
        challenge = page.locator(KUAISHOU_IDENTITY_VERIFICATION_SELECTOR)
        if not await challenge.count():
            return False

        self.identity_verification_required = True
        if self.headless:
            raise RuntimeError("快手要求扫码或人脸身份验证，当前为无头模式，请使用可见浏览器重试并手动完成验证")
        message = "快手要求扫码或人脸身份验证，请在弹出的快手浏览器中手动完成，最多等待 10 分钟"
        kuaishou_logger.warning(message)
        report = getattr(self, "on_upload_progress", None)
        if report:
            report(message)
        await page.bring_to_front()
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            if page.is_closed():
                raise RuntimeError("快手浏览器已关闭，身份验证未完成")
            if not await challenge.count():
                self.identity_verification_required = False
                message = "快手身份验证窗口已关闭，继续当前发布流程"
                kuaishou_logger.info(message)
                if report:
                    report(message)
                return True
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise RuntimeError("快手身份验证等待超时，尚未收到平台发布确认。请在快手创作者平台完成身份验证后重试；若已提交发布，请先核实结果")
            try:
                await challenge.first.wait_for(state="hidden", timeout=min(1000, remaining * 1000))
            except PlaywrightTimeoutError:
                pass

    async def description_editor(self, page: Page) -> Locator | None:
        """Prefer description semantics, then an unambiguous editable field."""
        description_name = re.compile(r"描述|文案|介绍|正文|说点什么|分享.*(?:故事|新鲜事)")
        editors = page.locator(KUAISHOU_DESCRIPTION_EDITORS)
        named = page.get_by_role("textbox", name=description_name).or_(
            page.get_by_placeholder(description_name)
        ).or_(page.locator(
            '[contenteditable][data-placeholder*="描述"], '
            '[contenteditable][data-placeholder*="文案"], '
            '[contenteditable][data-placeholder*="介绍"]'
        ))
        # Labels can be nested or include a required marker. Resolve their actual
        # editable descendants rather than clicking an assumed sibling wrapper.
        labels = page.get_by_text(re.compile(r"^[\s*＊]*(?:作品|视频)?(?:描述|文案|介绍|正文)[\s:：*＊]*$"))
        adjacent = labels.locator(
            'xpath=following-sibling::*[1]/descendant-or-self::*'
            '[self::textarea or @contenteditable="true" or @contenteditable="plaintext-only"]'
        )
        labeled = labels.locator("xpath=..").locator(KUAISHOU_DESCRIPTION_EDITORS)
        for candidates in (named, adjacent, labeled, editors):
            visible = candidates.filter(visible=True)
            count = await visible.count()
            if count:
                if count == 1 and await visible.first.is_editable():
                    purpose = " ".join([
                        await visible.first.get_attribute(attr) or ""
                        for attr in ("aria-label", "placeholder", "data-placeholder")
                    ])
                    if not re.search(r"标题|搜索|验证码|手机号|密码|登录", purpose):
                        return visible.first
                return None
        return None

    async def capture_description_diagnostic(self, page: Page) -> Path | None:
        """Record field structure only; never capture cookies or verification content."""
        target = getattr(self, "publish_diagnostic_path", None)
        if not target:
            return None
        try:
            url = urlsplit(page.url)
            fields = await page.locator('textarea, input, [contenteditable], [role="textbox"]').evaluate_all('''els => els.slice(0, 40).map(el => ({
                tag: el.tagName, role: el.getAttribute('role'),
                editable: el.getAttribute('contenteditable'),
                placeholder: el.getAttribute('placeholder'),
                dataPlaceholder: el.getAttribute('data-placeholder'),
                label: el.getAttribute('aria-label'),
                disabled: !!el.disabled, readOnly: !!el.readOnly,
                visible: !!el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden'
            }))''')
            data = {
                "page": f"{url.scheme}://{url.netloc}{url.path}",
                "identityVerificationVisible": bool(await page.locator(KUAISHOU_IDENTITY_VERIFICATION_SELECTOR).count()),
                "fields": fields,
            }
            target = Path(target).with_suffix(".json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            kuaishou_logger.info(f"快手文案输入框诊断已保存：{target}")
            return target
        except Exception:
            kuaishou_logger.warning("未能保存快手文案输入框诊断")
            return None

    async def focus_description(self, page: Page, *, timeout: float = 30) -> Locator:
        report = getattr(self, "on_upload_progress", None)
        if report:
            report("正在定位快手文案输入框")
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if await self.wait_for_identity_verification(page):
                deadline = asyncio.get_running_loop().time() + timeout
            if await self.close_guide_overlay(page):
                deadline = asyncio.get_running_loop().time() + timeout
            description = await self.description_editor(page)
            if description is None:
                await page.wait_for_timeout(150)
                continue
            try:
                await description.click(timeout=min(1500, max(1, (deadline - asyncio.get_running_loop().time()) * 1000)))
                return description
            except PlaywrightTimeoutError:
                # Recheck challenges and resolve the current editor after a re-render.
                if await self.wait_for_identity_verification(page):
                    deadline = asyncio.get_running_loop().time() + timeout
        diagnostic = await self.capture_description_diagnostic(page)
        hint = f"页面诊断：{diagnostic}" if diagnostic else "请查看快手浏览器中的文案输入区域"
        raise RuntimeError(f"未能定位或操作唯一的快手文案输入框（已等待 {timeout:g} 秒），尚未提交发布。{hint}")

    async def close_guide_overlay(self, page: Page, *, timeout: float = 20) -> bool:
        guides = page.locator('[id^="react-joyride-step"] [role="alertdialog"]:visible')
        if not await guides.count():
            return False

        kuaishou_logger.info("检测到快手新手引导，正在关闭")
        report = getattr(self, "on_upload_progress", None)
        if report:
            report("正在关闭快手新手引导")
        deadline = asyncio.get_running_loop().time() + timeout
        tried = set()
        for _ in range(30):
            if await self.wait_for_identity_verification(page):
                deadline = asyncio.get_running_loop().time() + timeout
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            if not await guides.count():
                # A guide can detach one step before mounting the next one.
                await page.wait_for_timeout(min(500, remaining * 1000))
                if not await guides.count():
                    kuaishou_logger.info("快手新手引导已关闭")
                    return True
            tooltip = guides.first
            try:
                step_id = await tooltip.evaluate("el => el.closest('[id^=\"react-joyride-step\"]').id")
                signature = (step_id, await tooltip.inner_text(timeout=min(1000, remaining * 1000)))
                actions = [
                    ("close", tooltip.locator('[data-action="close"], [aria-label="Close"], [title="Close"], [aria-label="关闭"], [title="关闭"]')),
                    ("skip", tooltip.locator('[data-action="skip"], [aria-label="Skip"], [title="Skip"]').or_(
                        tooltip.get_by_role("button", name=re.compile(r"^(?:跳过(?:引导)?|Skip)$", re.I))
                    )),
                    ("done", tooltip.get_by_role("button", name=re.compile(r"^(?:关闭(?:引导)?|我知道了|知道了|完成|结束|立即体验|开始使用|Close|Done|Finish|Got it)$", re.I))),
                    ("next", tooltip.locator('[data-action="primary"], [data-action="next"]').or_(
                        tooltip.get_by_role("button", name=re.compile(r"^(?:下一步|继续|Next|Continue)$", re.I))
                    )),
                ]
                acted = False
                for name, buttons in actions:
                    key = (signature, name)
                    if key in tried:
                        continue
                    visible = buttons.filter(visible=True)
                    if not await visible.count():
                        continue
                    tried.add(key)
                    try:
                        await visible.first.click(timeout=min(1500, max(1, (deadline - asyncio.get_running_loop().time()) * 1000)))
                        acted = True
                        break
                    except PlaywrightTimeoutError:
                        continue
                if not acted and (signature, "escape") not in tried:
                    tried.add((signature, "escape"))
                    await page.keyboard.press("Escape")
                # Re-query all visible steps: clicking Skip can advance the tour.
                await guides.first.wait_for(state="hidden", timeout=min(500, max(1, (deadline - asyncio.get_running_loop().time()) * 1000)))
            except PlaywrightTimeoutError:
                pass

        if not await guides.count():
            return True
        raise RuntimeError("快手新手引导未能关闭，尚未提交发布。请在快手创作者平台完成或关闭新手引导后重试。")


class KSVideo(KSBaseUploader):
    def __init__(
        self,
        title,
        file_path,
        tags,
        publish_date: datetime | int,
        account_file,
        publish_strategy: str | None = None,
        debug: bool = DEBUG_MODE,
        headless: bool = LOCAL_CHROME_HEADLESS,
        thumbnail_path=None,
        desc: str | None = None,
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
            raise ValueError("快手视频上传时，title 是必须的")
        self.file_path = str(self.validate_video_file(self.file_path))
        if self.thumbnail_path:
            self.thumbnail_path = str(self.validate_image_file(self.thumbnail_path))

    async def handle_upload_error(self, page: Page):
        kuaishou_logger.warning(_msg("😵", "视频上传摔了一跤，小人马上重新上传"))
        await page.locator('div.progress-div [class^="upload-btn-input"]').set_input_files(self.file_path)

    async def set_thumbnail(self, page: Page):
        if not self.thumbnail_path:
            return

        kuaishou_logger.info(_msg("🖼️", "小人准备设置封面"))

        cover_label = page.locator("span").filter(has_text="封面设置")
        await cover_label.wait_for(state="visible", timeout=30000)
        await cover_label.locator("xpath=../following-sibling::div[1]").locator('div').nth(0).click()

        modal = page.locator('div[role="document"].ant-modal')
        await modal.wait_for(state="visible", timeout=30000)

        upload_cover_tab = modal.get_by_text("上传封面", exact=True)
        await upload_cover_tab.wait_for(state="visible", timeout=10000)
        await upload_cover_tab.click()

        file_input = modal.locator('input[type="file"]')
        await file_input.wait_for(state="attached", timeout=30000)
        await file_input.set_input_files(self.thumbnail_path)
        await asyncio.sleep(1)

        confirm_button = modal.get_by_role("button", name="确认", exact=True)
        await confirm_button.wait_for(state="visible", timeout=10000)
        await confirm_button.click()

        await modal.wait_for(state="hidden", timeout=30000)
        kuaishou_logger.success(_msg("🥳", "封面已经设置完成"))

    async def upload(self, playwright: Playwright) -> None:
        kuaishou_logger.info(_msg("🧍", "小人先检查 cookie、视频文件、封面和发布时间"))
        await self.validate_upload_args()
        kuaishou_logger.info(_msg("🥳", "上传前检查通过"))

        if self.local_executable_path:
            browser = await launch_browser_direct(playwright.chromium,
                headless=self.headless,
                executable_path=self.local_executable_path,
            )
        else:
            browser = await launch_browser_direct(playwright.chromium,
                headless=self.headless,
                channel="chrome",
            )
        context = await browser.new_context(storage_state=self.account_file)
        context = await set_init_script(context)

        upload_success = False
        try:
            page = await context.new_page()
            await page.goto(KUAISHOU_UPLOAD_URL)
            kuaishou_logger.info(_msg("🏃", f"小人开始搬运视频: {self.title}.mp4"))
            kuaishou_logger.info(_msg("🧭", "小人正在赶往快手上传主页"))
            await page.wait_for_url(KUAISHOU_UPLOAD_URL_PATTERN)

            await self.wait_for_identity_verification(page)

            upload_button = page.locator("button[class^='_upload-btn']")
            await upload_button.wait_for(state="visible", timeout=10000)

            async with page.expect_file_chooser() as fc_info:
                await upload_button.click()
            file_chooser = await fc_info.value
            await file_chooser.set_files(self.file_path)

            await asyncio.sleep(2)

            await self.wait_for_identity_verification(page)

            know_button = page.locator('button[type="button"] span:text("我知道了")').first
            try:
                if await know_button.count() and await know_button.is_visible():
                    await know_button.click(timeout=1500)
            except Exception:
                pass

            kuaishou_logger.info(_msg("✍️", "小人开始填描述和话题"))
            await self.focus_description(page)
            await page.keyboard.press("Backspace")
            await page.keyboard.press("Control+KeyA")
            await page.keyboard.press("Delete")
            await page.keyboard.type(self.desc or self.title)
            await page.keyboard.press("Enter")

            for index, tag in enumerate(self.tags[:3], start=1):
                kuaishou_logger.info(_msg("🏷️", f"小人正在添加第 {index} 个话题: #{tag}"))
                await page.keyboard.type(f"#{tag} ")
                await asyncio.sleep(2)

            max_retries = 60
            retry_count = 0
            while retry_count < max_retries:
                await self.wait_for_identity_verification(page)
                try:
                    number = await page.locator("text=上传中").count()
                    if number == 0:
                        kuaishou_logger.success(_msg("🥳", "视频已经传完啦"))
                        break

                    if retry_count % 5 == 0:
                        kuaishou_logger.info(_msg("🏃", "小人正在努力上传视频"))

                    if await page.locator("text=上传失败").count():
                        await self.handle_upload_error(page)

                    await asyncio.sleep(2)
                except Exception as exc:
                    kuaishou_logger.warning(_msg("😵", f"检查上传状态时出错，小人继续重试: {exc}"))
                    await asyncio.sleep(2)
                retry_count += 1

            if retry_count == max_retries:
                kuaishou_logger.warning(_msg("😵", "超过最大重试次数，视频上传可能未完成"))

            await self.wait_for_identity_verification(page)
            await self.set_thumbnail(page)

            if self.publish_strategy == KUAISHOU_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
                await self.set_schedule_time(page, self.publish_date)

            await self.wait_for_identity_verification(page)
            if self.draft_only:
                await self.save_draft(page)
                upload_success = True
                return
            while True:
                try:
                    publish_button = page.get_by_text("发布", exact=True)
                    if await publish_button.count() > 0:
                        attempted(self)
                        await publish_button.click()

                    await asyncio.sleep(1)
                    await self.wait_for_identity_verification(page)
                    confirm_button = page.get_by_text("确认发布")
                    if await confirm_button.count() > 0:
                        await confirm_button.click()

                    await self.wait_for_identity_verification(page)
                    await page.wait_for_url(KUAISHOU_MANAGE_URL_PATTERN, timeout=5000)
                    kuaishou_logger.success(_msg("🥳", "视频发布成功，小人开心收工"))
                    confirmed(self)
                    break
                except Exception as exc:
                    stop_web_resubmission(self)
                    kuaishou_logger.info(_msg("🏃", f"小人正在冲刺发布视频: {exc}"))
                    if self.debug:
                        await page.screenshot(full_page=True)
                    await asyncio.sleep(1)

            upload_success = True
        finally:
            if upload_success:
                await context.storage_state(path=self.account_file)
                kuaishou_logger.success(_msg("🥳", "cookie 更新完毕"))
                await asyncio.sleep(2)
            await context.close()
            await browser.close()

    async def main(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)


class KSNote(KSBaseUploader):
    def __init__(
        self,
        image_paths,
        note,
        tags,
        publish_date: datetime | int,
        account_file,
        title: str | None = None,
        publish_strategy: str | None = None,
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
        self.title = title or (self.note[:20] if self.note else "")
        self.tags = tags or []

    async def validate_upload_args(self):
        await self.validate_base_args()
        if not self.title or not str(self.title).strip():
            raise ValueError("快手图文上传时，title 是必须的")
        if not self.image_paths:
            raise ValueError("快手图文上传时，图片是必须的")

        if isinstance(self.image_paths, (str, Path)):
            self.image_paths = [self.image_paths]

        normalized_image_paths = []
        for image_path in self.image_paths:
            normalized_image_paths.append(str(self.validate_image_file(image_path)))
        self.image_paths = normalized_image_paths

    async def upload_note_content(self, page: Page) -> None:
        kuaishou_logger.info(_msg("🏃", f"小人开始搬运图文，共 {len(self.image_paths)} 张图片"))
        kuaishou_logger.info(_msg("🔀", "小人正在切换到图文发布"))
        await page.locator('div[role="tablist"] div[role="tab"]:has-text("图文")').click()
        await page.wait_for_timeout(1000)

        kuaishou_logger.info(_msg("📤", "小人正在上传图片"))
        upload_button = page.locator("button[class^='_upload-btn']").filter(has_text="上传图片")
        await upload_button.wait_for(state="visible", timeout=10000)

        async with page.expect_file_chooser() as fc_info:
            await upload_button.click()
        file_chooser = await fc_info.value
        await file_chooser.set_files(self.image_paths)

        know_button = page.locator('button[type="button"] span:text("我知道了")').first
        try:
            if await know_button.count() and await know_button.is_visible():
                await know_button.click(timeout=1500)
        except Exception:
            pass

        kuaishou_logger.info(_msg("✍️", "小人开始填写图文内容和话题"))
        await self.focus_description(page)
        await page.keyboard.press("Backspace")
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.press("Delete")
        await page.keyboard.type(self.note)
        await page.keyboard.press("Enter")

        for index, tag in enumerate(self.tags[:3], start=1):
            kuaishou_logger.info(_msg("🏷️", f"小人正在添加第 {index} 个话题: #{tag}"))
            await page.keyboard.type(f"#{tag} ")
            await asyncio.sleep(2)

        max_retries = 60
        retry_count = 0
        while retry_count < max_retries:
            try:
                number = await page.locator("text=上传中").count()
                if number == 0:
                    kuaishou_logger.success(_msg("🥳", "图文素材已经传完啦"))
                    break

                if retry_count % 5 == 0:
                    kuaishou_logger.info(_msg("🏃", "小人正在努力上传图文素材"))

                if await page.locator("text=上传失败").count():
                    kuaishou_logger.warning(_msg("😵", "图文素材上传摔了一跤，小人马上重新上传"))
                    await page.locator('div.progress-div [class^="upload-btn-input"]').set_input_files(self.image_paths)

                await asyncio.sleep(2)
            except Exception as exc:
                kuaishou_logger.warning(_msg("😵", f"检查图文上传状态时出错，小人继续重试: {exc}"))
                await asyncio.sleep(2)
            retry_count += 1

        if retry_count == max_retries:
            kuaishou_logger.warning(_msg("😵", "超过最大重试次数，图文上传可能未完成"))

        if self.publish_strategy == KUAISHOU_PUBLISH_STRATEGY_SCHEDULED and self.publish_date != 0:
            await self.set_schedule_time(page, self.publish_date)

        if self.draft_only:
            await self.save_draft(page)
            return

        while True:
            try:
                publish_button = page.get_by_text("发布", exact=True)
                if await publish_button.count() > 0:
                    await publish_button.click()

                await asyncio.sleep(1)
                confirm_button = page.get_by_text("确认发布")
                if await confirm_button.count() > 0:
                    await confirm_button.click()

                await page.wait_for_url(KUAISHOU_MANAGE_URL_PATTERN, timeout=5000)
                kuaishou_logger.success(_msg("🥳", "图文发布成功，小人开心收工"))
                break
            except Exception as exc:
                kuaishou_logger.info(_msg("🏃", f"小人正在冲刺发布图文: {exc}"))
                if self.debug:
                    await page.screenshot(full_page=True)
                await asyncio.sleep(1)

    async def upload(self, playwright: Playwright) -> None:
        kuaishou_logger.info(_msg("🧍", "小人先检查 cookie、图片和发布时间"))
        await self.validate_upload_args()
        kuaishou_logger.info(_msg("🥳", "图文上传前检查通过"))

        if self.local_executable_path:
            browser = await launch_browser_direct(playwright.chromium,
                headless=self.headless,
                executable_path=self.local_executable_path,
            )
        else:
            browser = await launch_browser_direct(playwright.chromium,
                headless=self.headless,
                channel="chrome",
            )
        context = await browser.new_context(storage_state=self.account_file)
        context = await set_init_script(context)

        upload_success = False
        try:
            page = await context.new_page()
            await page.goto(KUAISHOU_UPLOAD_URL)
            kuaishou_logger.info(_msg("🧭", "小人正在赶往快手图文发布页"))
            await page.wait_for_url(KUAISHOU_UPLOAD_URL_PATTERN)

            await self.upload_note_content(page)
            upload_success = True
        finally:
            if upload_success:
                await context.storage_state(path=self.account_file)
                kuaishou_logger.success(_msg("🥳", "cookie 更新完毕"))
                await asyncio.sleep(2)
            await context.close()
            await browser.close()

    async def main(self):
        async with async_playwright() as playwright:
            await self.upload(playwright)
