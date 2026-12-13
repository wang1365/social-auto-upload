"""保留小红书草稿的编辑页：独立进程打开账号资料，等人修订后手动发布。"""
from __future__ import annotations

import asyncio
import sys

from patchright.async_api import async_playwright

from utils.base_social_media import set_init_script
from utils.log import xiaohongshu_logger
from utils.network import launch_persistent_browser_direct
from utils.xhs_browser import profile_lock

PUBLISH_URLS = {
    "video": "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=video",
    "image": "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=image",
}
DRAFT_TABS = {"video": "视频笔记", "image": "图文笔记"}
MAX_LIFETIME = 12 * 3600


async def _click_box(page, box) -> None:
    """点开草稿箱；展开后标题会被 .draft-tabs 盖住，点击会被拦截，需要逐级降级。"""
    try:
        await box.click(timeout=8000)
        return
    except Exception:
        pass
    try:
        await box.click(force=True, timeout=5000)
        return
    except Exception:
        pass
    await box.evaluate("element => element.click()")


async def _open_draft_editor(page, target: str) -> bool:
    """在发布页打开草稿箱并进入最新一篇草稿的编辑页。"""
    box = page.locator(".draft-title-box").first
    await box.wait_for(state="visible", timeout=30000)
    # 面板已经展开时再点一次会把它收起来
    if not await page.get_by_text("保存于").count():
        await _click_box(page, box)
    await page.wait_for_timeout(1500)

    tab = DRAFT_TABS.get(target, "视频笔记")
    tab_locator = page.locator(f"div:has-text('{tab}')").filter(visible=True).last
    try:
        if await tab_locator.count():
            await tab_locator.click(timeout=5000)
            await page.wait_for_timeout(1000)
    except Exception:
        # 面板默认停在视频笔记，切不过去也不影响打开草稿
        pass

    edit = page.get_by_text("编辑", exact=True).filter(visible=True).first
    try:
        await edit.wait_for(state="visible", timeout=15000)
    except Exception:
        xiaohongshu_logger.warning("草稿箱里没找到可编辑的草稿，窗口停留在发布页")
        return False
    await edit.click()
    await page.wait_for_timeout(3000)
    return True


async def run(profile_dir: str, target: str = "video") -> int:
    async with async_playwright() as playwright:
        with profile_lock(profile_dir):
            context = await launch_persistent_browser_direct(
                playwright.chromium,
                str(profile_dir),
                headless=False,
                channel="chrome",
                viewport={"width": 1440, "height": 900},
            )
            context = await set_init_script(context)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(PUBLISH_URLS.get(target, PUBLISH_URLS["video"]), wait_until="domcontentloaded")
                await page.wait_for_timeout(3000)
                await _open_draft_editor(page, target)
                await page.bring_to_front()
                xiaohongshu_logger.info("草稿编辑窗口已打开，修订完成后请自行点击发布；关闭窗口即结束")

                closed = asyncio.Event()
                context.on("close", lambda *_: closed.set())
                try:
                    await asyncio.wait_for(closed.wait(), timeout=MAX_LIFETIME)
                except asyncio.TimeoutError:
                    xiaohongshu_logger.info("草稿编辑窗口已保留 12 小时，自动关闭")
                finally:
                    try:
                        await context.close()
                    except Exception:
                        pass
            finally:
                try:
                    await context.close()
                except Exception:
                    pass
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法: keep_editor.py <profile_dir> [video|image]", file=sys.stderr)
        return 2
    profile_dir = args[0]
    target = args[1] if len(args) > 1 else "video"
    return asyncio.run(run(profile_dir, target))


if __name__ == "__main__":
    raise SystemExit(main())
