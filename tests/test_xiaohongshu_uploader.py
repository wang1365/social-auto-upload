import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from patchright.async_api import Error as BrowserError

import uploader.xiaohongshu_uploader.main as xhs_main


class FakeLocator:
    def __init__(self, name, count=0, src=None, children=None):
        self.name = name
        self.url = xhs_main.XHS_LOGIN_URL
        self._count = count
        self._src = src
        self._children = children or {}

    @property
    def first(self):
        return self

    def locator(self, selector):
        return self._children.get(selector, FakeLocator(selector))

    def get_by_text(self, text, exact=False):
        return self._children.get(f"text:{text}", FakeLocator(text))

    def filter(self, **kwargs):
        return self

    def nth(self, index):
        return self

    async def count(self):
        return self._count

    async def wait_for(self, **kwargs):
        return None

    async def get_attribute(self, name):
        if name == "src":
            return self._src
        return None

    async def fill(self, value):
        return None

    async def click(self):
        return None


class RecordingKeyboard:
    def __init__(self):
        self.actions = []

    async def press(self, key):
        self.actions.append(("press", key))

    async def type(self, text, delay=None):
        self.actions.append(("type", text, delay))


class RecordingLocator(FakeLocator):
    def __init__(self, name):
        super().__init__(name, count=1)
        self.actions = []

    async def fill(self, value):
        self.actions.append(("fill", value))

    async def click(self):
        self.actions.append(("click",))

    async def wait_for(self, **kwargs):
        self.actions.append(("wait_for", kwargs))


class RecordingPage:
    def __init__(self):
        self.keyboard = RecordingKeyboard()
        self.locators = {
            'input[placeholder*="填写标题"]': RecordingLocator("title"),
            'p[data-placeholder*="输入正文描述"]': RecordingLocator("desc"),
            '#creator-editor-topic-container': RecordingLocator("topic-container"),
            '#creator-editor-topic-container .item': RecordingLocator("topic-item"),
        }

    def locator(self, selector):
        return self.locators[selector]


class XiaohongshuUploaderTests(unittest.TestCase):
    def qrcode_page(self, qrcode_locator):
        scan_text = FakeLocator(
            "scan-text", count=1,
            children={"xpath=..//following-sibling::div//img": qrcode_locator},
        )
        login_box = FakeLocator(
            "login-box", count=1,
            children={
                "div:has-text('扫一扫')": scan_text,
                "text:APP扫一扫登录": scan_text,
            },
        )
        page = FakeLocator("page", children={
            "div[class*='login-box']": login_box,
            ".login-box-container": login_box,
        })
        page.url = xhs_main.XHS_LOGIN_URL
        page.wait_for_load_state = AsyncMock()
        return page, scan_text

    def test_qrcode_is_delivered_after_login_page_navigation(self):
        image = b"test-qr-image"
        src = "data:image/png;base64," + base64.b64encode(image).decode()
        page, scan_text = self.qrcode_page(FakeLocator("qrcode", count=1, src=src))
        scan_text.count = AsyncMock(side_effect=[
            BrowserError("Locator.count: Execution context was destroyed, most likely because of a navigation."),
            1,
        ])
        received = []
        with tempfile.TemporaryDirectory() as tmp_dir, patch.object(
            xhs_main, "decode_qrcode_from_path", return_value=None
        ):
            result = asyncio.run(xhs_main._save_xhs_qrcode(
                page, str(Path(tmp_dir) / "account.json"), qrcode_callback=received.append
            ))
            self.assertEqual(Path(result["image_path"]).read_bytes(), image)
            self.assertEqual(received[0]["image_data_url"], src)

    def test_qrcode_waits_for_image_instead_of_failing_before_it_mounts(self):
        src = "data:image/png;base64," + base64.b64encode(b"qr").decode()
        page, _ = self.qrcode_page(FakeLocator("qrcode", count=0, src=src))
        received = []
        with tempfile.TemporaryDirectory() as tmp_dir, patch.object(
            xhs_main, "decode_qrcode_from_path", return_value=None
        ):
            asyncio.run(xhs_main._save_xhs_qrcode(
                page, str(Path(tmp_dir) / "account.json"), qrcode_callback=received.append
            ))
        self.assertEqual(received[0]["image_data_url"], src)

    def test_remote_qrcode_image_is_delivered_as_local_image_data(self):
        locator = FakeLocator("qrcode", count=1, src="https://example.invalid/qr.png")
        async def screenshot(*, path):
            Path(path).write_bytes(b"qr-image")
        locator.screenshot = screenshot
        page, _ = self.qrcode_page(locator)
        received = []
        with tempfile.TemporaryDirectory() as tmp_dir, patch.object(
            xhs_main, "decode_qrcode_from_path", return_value=None
        ):
            asyncio.run(xhs_main._save_xhs_qrcode(
                page, str(Path(tmp_dir) / "account.json"), qrcode_callback=received.append
            ))
        self.assertEqual(received[0]["image_data_url"], "data:image/png;base64,cXItaW1hZ2U=")

    def test_platform_network_restriction_is_reported_instead_of_missing_qrcode(self):
        page, _ = self.qrcode_page(FakeLocator("qrcode"))
        page.url = "https://creator.xiaohongshu.com/website-login/error?code=300012"
        body = FakeLocator("body")
        body.inner_text = AsyncMock(return_value="安全限制\n当前网络存在风险，请切换可靠网络后重试\n300012")
        page._children["body"] = body
        with self.assertRaises(xhs_main.XhsRiskControlError):
            asyncio.run(xhs_main._find_xhs_qrcode_locator(page))

    def test_headless_login_is_upgraded_when_a_desktop_is_available(self):
        with patch.object(xhs_main, "_display_available", return_value=True):
            self.assertFalse(xhs_main._effective_headless(True))
            self.assertFalse(xhs_main._effective_headless(False))
        with patch.object(xhs_main, "_display_available", return_value=False):
            self.assertTrue(xhs_main._effective_headless(True))
            self.assertFalse(xhs_main._effective_headless(False))

    def test_qrcode_refresh_reemits_when_platform_rotates_the_image(self):
        new_src = "data:image/png;base64," + base64.b64encode(b"rotated").decode()
        page, _ = self.qrcode_page(FakeLocator("qrcode", count=1, src=new_src))
        received = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "qr.png"
            path.write_bytes(b"stale")
            info = {"image_path": str(path), "image_data_url": "data:image/png;base64,c3RhbGU="}
            with patch.object(xhs_main, "decode_qrcode_from_path", return_value=None):
                refreshed = asyncio.run(xhs_main._refresh_xhs_qrcode(page, info, received.append))
            self.assertEqual(refreshed["image_data_url"], new_src)
            self.assertEqual(path.read_bytes(), b"rotated")
        self.assertEqual(received[0]["image_data_url"], new_src)

    def test_qrcode_refresh_stays_quiet_when_the_image_is_unchanged(self):
        src = "data:image/png;base64," + base64.b64encode(b"same").decode()
        page, _ = self.qrcode_page(FakeLocator("qrcode", count=1, src=src))
        received = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            info = {"image_path": str(Path(tmp_dir) / "qr.png"), "image_data_url": src}
            refreshed = asyncio.run(xhs_main._refresh_xhs_qrcode(page, info, received.append))
        self.assertIs(refreshed, info)
        self.assertEqual(received, [])

    def test_login_poll_keeps_waiting_when_navigation_destroys_context(self):
        page, _ = self.qrcode_page(FakeLocator("qrcode"))
        page.url = "https://creator.xiaohongshu.com/"
        page._children[xhs_main.XHS_LOGIN_BOX_SELECTOR].count = AsyncMock(
            side_effect=BrowserError("Execution context was destroyed, most likely because of a navigation.")
        )
        self.assertFalse(asyncio.run(xhs_main._is_xhs_login_completed(page)))

    def test_find_xhs_qrcode_locator_prefers_scan_sibling_inside_login_box(self):
        qrcode_locator = FakeLocator("qrcode", count=1, src="data:image/png;base64,abc")
        scan_text_locator = FakeLocator(
            "scan-text",
            count=1,
            children={
                "xpath=..//following-sibling::div//img": qrcode_locator,
            },
        )
        login_box_locator = FakeLocator(
            "login-box",
            count=1,
            children={
                "div:has-text('扫一扫')": scan_text_locator,
                "text:APP扫一扫登录": scan_text_locator,
            },
        )
        page = FakeLocator(
            "page",
            children={
                "div[class*='login-box']": login_box_locator,
                ".login-box-container": login_box_locator,
            },
        )

        locator = asyncio.run(xhs_main._find_xhs_qrcode_locator(page))
        self.assertIs(locator, qrcode_locator)

    def test_setup_returns_detail_when_cookie_invalid_without_handle(self):
        with patch("uploader.xiaohongshu_uploader.main.os.path.exists", return_value=False):
            result = asyncio.run(
                xhs_main.xiaohongshu_setup(
                    "missing.json",
                    handle=False,
                    return_detail=True,
                )
            )
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "cookie_invalid")

    def test_setup_uses_login_flow_when_handle_is_true(self):
        login_result = {
            "success": True,
            "status": "success",
            "message": "ok",
            "account_file": "account.json",
            "qrcode": {"image_path": "qrcode.png"},
            "current_url": "https://creator.xiaohongshu.com/",
        }
        with patch("uploader.xiaohongshu_uploader.main.os.path.exists", return_value=False):
            with patch(
                "uploader.xiaohongshu_uploader.main.xiaohongshu_cookie_gen",
                new=AsyncMock(return_value=login_result),
            ) as mock_login:
                result = asyncio.run(
                    xhs_main.xiaohongshu_setup(
                        "account.json",
                        handle=True,
                        return_detail=True,
                    )
                )
        self.assertTrue(result["success"])
        mock_login.assert_awaited_once()

    def test_video_validate_upload_args_normalizes_video_and_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            video_path = Path(tmp_dir) / "demo.mp4"
            thumbnail_path = Path(tmp_dir) / "demo.png"
            cookie_path = Path(tmp_dir) / "account.json"
            video_path.write_bytes(b"video")
            thumbnail_path.write_bytes(b"image")
            cookie_path.write_text("{}")

            app = xhs_main.XiaoHongShuVideo(
                title="demo",
                file_path=str(video_path),
                tags=["xhs"],
                publish_date=0,
                account_file=str(cookie_path),
                thumbnail_path=str(thumbnail_path),
            )

            with patch(
                "uploader.xiaohongshu_uploader.main.cookie_auth",
                new=AsyncMock(return_value=True),
            ):
                asyncio.run(app.validate_upload_args())

        self.assertTrue(app.file_path.endswith("demo.mp4"))
        self.assertTrue(app.thumbnail_path.endswith("demo.png"))

    def test_note_uploader_exists_and_validates_required_fields(self):
        note_cls = getattr(xhs_main, "XiaoHongShuNote")
        app = note_cls(
            image_paths=[],
            note="",
            tags=[],
            publish_date=0,
            account_file="account.json",
        )

        with patch.object(app, "validate_base_args", new=AsyncMock(return_value=None)):
            with self.assertRaises(ValueError):
                asyncio.run(app.validate_upload_args())

    def test_video_fill_meta_uses_desc_then_first_tag(self):
        app = xhs_main.XiaoHongShuVideo(
            title="标题内容",
            file_path="demo.mp4",
            tags=["话题1"],
            publish_date=0,
            account_file="account.json",
            desc="描述内容",
        )
        page = RecordingPage()

        asyncio.run(app.fill_meta(page))

        self.assertEqual(
            page.locators['input[placeholder*="填写标题"]'].actions,
            [("fill", "标题内容")],
        )
        self.assertEqual(
            page.locators['p[data-placeholder*="输入正文描述"]'].actions,
            [("click",)],
        )
        self.assertIn(("type", "描述内容", None), page.keyboard.actions)
        self.assertIn(("type", "#话题1", 30), page.keyboard.actions)
        self.assertEqual(
            page.locators['#creator-editor-topic-container .item'].actions,
            [("wait_for", {"state": "visible", "timeout": 2000}), ("click",)],
        )

    def test_video_fill_meta_can_fill_first_tag_without_desc(self):
        app = xhs_main.XiaoHongShuVideo(
            title="标题内容",
            file_path="demo.mp4",
            tags=["话题1"],
            publish_date=0,
            account_file="account.json",
        )
        page = RecordingPage()

        asyncio.run(app.fill_meta(page))

        self.assertEqual(
            page.locators['p[data-placeholder*="输入正文描述"]'].actions,
            [("click",)],
        )
        self.assertNotIn(("type", "", None), page.keyboard.actions)
        self.assertIn(("type", "#话题1", 30), page.keyboard.actions)

    def test_note_title_defaults_do_not_override_explicit_title(self):
        app = xhs_main.XiaoHongShuNote(
            image_paths=["a.png"],
            note="正文",
            tags=[],
            publish_date=0,
            account_file="account.json",
            title="显式标题",
            desc="图文正文",
        )

        self.assertEqual(app.title, "显式标题")
        self.assertEqual(app.desc, "图文正文")

    def make_video(self, draft_only=True, account_file="account.json"):
        return xhs_main.XiaoHongShuVideo(
            title="草稿标题",
            file_path="demo.mp4",
            tags=["话题1"],
            publish_date=0,
            account_file=account_file,
            desc="草稿正文",
            draft_only=draft_only,
        )

    def test_save_as_draft_marks_success_when_platform_confirms(self):
        app = self.make_video()
        page = DraftPage(body="保存成功\n草稿箱 | 视频笔记(1)")

        asyncio.run(app.save_as_draft(page))

        self.assertTrue(app.draft_saved)
        self.assertEqual(page.clicks, ["暂存离开"])

    def test_save_as_draft_fails_loudly_when_nothing_is_saved(self):
        app = self.make_video()
        app.draft_save_timeout = 0
        page = DraftPage(body="草稿箱 | 视频笔记(0)")
        with self.assertRaisesRegex(RuntimeError, "暂存离开"):
            asyncio.run(app.save_as_draft(page))
        self.assertFalse(app.draft_saved)

    def test_draft_mode_skips_publishing_and_keeps_editor_open(self):
        app = self.make_video()
        calls = []

        class FakeContext:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def new_page(self):
                return "page"

        async def prepare(page):
            calls.append(("prepare", page))

        async def save(page):
            calls.append(("save", page))
            app.draft_saved = True

        with patch.object(app, "validate_upload_args", new=AsyncMock()), patch.object(
            app, "prepare_content", new=prepare
        ), patch.object(app, "save_as_draft", new=save), patch.object(
            xhs_main, "open_xhs_profile", lambda *a, **k: FakeContext()
        ), patch.object(
            xhs_main, "launch_editor_keeper", return_value=4321
        ) as keeper, patch.object(
            app, "publish_now", new=AsyncMock()
        ) as publish:
            asyncio.run(app.upload(None))

        self.assertEqual([name for name, _ in calls], ["prepare", "save"])
        publish.assert_not_awaited()
        keeper.assert_called_once()
        self.assertEqual(keeper.call_args.args[1], "video")
        self.assertEqual(app.draft_editor_pid, 4321)

    def test_publish_mode_still_uses_cookie_context(self):
        app = self.make_video(draft_only=False)

        class Context:
            async def new_page(self):
                return None

            async def storage_state(self, path):
                return None

            async def close(self):
                return None

        class Browser:
            async def new_context(self, **kwargs):
                return Context()

            async def close(self):
                return None

        with patch.object(app, "validate_upload_args", new=AsyncMock()), patch.object(
            xhs_main, "launch_browser_direct", new=AsyncMock(return_value=Browser())
        ) as launch, patch.object(
            app, "upload_video_content", new=AsyncMock()
        ), patch.object(
            xhs_main, "set_init_script", new=AsyncMock(side_effect=lambda c: c)
        ), patch.object(
            xhs_main, "launch_editor_keeper"
        ) as keeper:
            asyncio.run(app.upload(SimpleNamespace(chromium=None)))

        launch.assert_awaited_once()
        keeper.assert_not_called()
        self.assertEqual(app.draft_editor_pid, 0)


class DraftPage:
    """只实现暂存流程用到的页面能力。"""

    def __init__(self, body, draft_count=0):
        self.body_text = body
        self.counter = draft_count
        self.clicks = []

    def locator(self, selector):
        if selector == "body":
            return self._Body(self)
        if selector == ".draft-title":
            return self._DraftTitle(self)
        return self._Empty()

    def get_by_text(self, text, exact=False):
        assert text == "暂存离开" and exact
        page = self

        class Entry:
            first = None

            async def wait_for(self, **kwargs):
                return None

            async def click(self):
                page.clicks.append(text)

        entry = Entry()
        entry.first = entry
        return entry

    class _Empty:
        @property
        def first(self):
            return self

        async def count(self):
            return 0

    class _Body:
        def __init__(self, page):
            self.page = page

        @property
        def first(self):
            return self

        async def inner_text(self, timeout=None):
            return self.page.body_text

    class _DraftTitle:
        def __init__(self, page):
            self.page = page

        @property
        def first(self):
            return self

        async def count(self):
            return 1

        async def inner_text(self, timeout=None):
            return f"草稿箱({self.page.counter})"


class CoverEditorTests(unittest.TestCase):
    """新版封面区：悬停缩略图才浮出「编辑封面」，弹窗确认按钮是「完成」。"""

    def _page(self, entry_width=102):
        calls = {"moves": [], "hovers": [], "clicks": [], "uploads": [], "confirm": 0}

        class _Mouse:
            async def move(self, x, y, steps=None):
                calls["moves"].append((x, y, steps))

            async def click(self, x, y):
                calls["clicks"].append((x, y))

        class _Thumb:
            @property
            def first(self):
                return self

            async def wait_for(self, **kwargs):
                return None

            async def bounding_box(self):
                return {"x": 100, "y": 200, "width": 120, "height": 160}

            async def hover(self, timeout=None):
                calls["hovers"].append("thumb")

            async def scroll_into_view_if_needed(self, timeout=None):
                return None

            async def hover(self, timeout=None):
                calls["hovers"].append("thumb")

            async def scroll_into_view_if_needed(self, timeout=None):
                return None

        class _Entry:
            @property
            def first(self):
                return self

            async def count(self):
                return 1

            async def evaluate(self, script):
                return {"x": 110, "y": 320, "w": entry_width, "h": 34}

        class _Legacy:
            @property
            def first(self):
                return self

            def locator(self, selector):
                return self

            def filter(self, **kwargs):
                return self

            async def count(self):
                return 1

            async def click(self, force=False):
                calls["clicks"].append(("legacy", force))

        class _Button:
            @property
            def first(self):
                return self

            @property
            def last(self):
                return self

            def filter(self, **kwargs):
                return self

            async def wait_for(self, **kwargs):
                return None

            async def is_enabled(self):
                return True

            async def click(self):
                calls["confirm"] += 1

        class _FileInput:
            @property
            def first(self):
                return self

            async def wait_for(self, **kwargs):
                return None

            async def set_input_files(self, path):
                calls["uploads"].append(path)

        class _Modal:
            @property
            def first(self):
                return self

            def locator(self, selector):
                if selector.startswith('input[type="file"]'):
                    return _FileInput()
                if selector.startswith("button"):
                    return _Button()
                return _FileInput()

            async def wait_for(self, **kwargs):
                return None

        class _Empty:
            @property
            def first(self):
                return self

            async def count(self):
                return 0

        class _Page:
            mouse = _Mouse()

            def get_by_text(self, text, exact=False):
                return _Empty()

            def locator(self, selector):
                if "button.mojito-button" in selector:
                    return _Button()
                if selector.startswith(".publish-page-content-cover"):
                    return _Thumb()
                if selector.startswith(".cover-edit-entry"):
                    return _Entry()
                if selector.startswith("div.cover-plugin-title"):
                    return _Legacy()
                if selector.startswith("div.d-modal.cover-modal"):
                    return _Modal()
                return _Thumb()

            async def wait_for_timeout(self, ms):
                return None

        return _Page(), calls

    def test_hover_reveals_editor_entry_and_completes_with_done_button(self):
        page, calls = self._page()
        app = xhs_main.XiaoHongShuVideo(
            title="封面", file_path="a.mp4", tags=[], publish_date=0, account_file="c.json"
        )
        asyncio.run(app.set_thumbnail(page, "cover.jpg"))

        # 悬停缩略图露出「编辑封面」，再点它的中心
        self.assertEqual(calls["hovers"], ["thumb"])
        self.assertEqual(calls["clicks"], [(161.0, 337.0)])
        self.assertEqual(calls["uploads"], ["cover.jpg"])
        self.assertEqual(calls["confirm"], 1)

    def test_falls_back_to_legacy_placeholder_when_entry_never_shows(self):
        page, calls = self._page(entry_width=0)
        app = xhs_main.XiaoHongShuVideo(
            title="封面", file_path="a.mp4", tags=[], publish_date=0, account_file="c.json"
        )
        asyncio.run(app.set_thumbnail(page, "cover.jpg"))

        self.assertEqual(calls["clicks"], [("legacy", True)])
        self.assertEqual(calls["uploads"], ["cover.jpg"])


if __name__ == "__main__":
    unittest.main()
