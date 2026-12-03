"""Exercise Kuaishou upload overlays on local HTML without uploading/publishing."""
import asyncio
import json
from functools import partial
from unittest.mock import AsyncMock, Mock

from patchright.async_api import async_playwright
import pytest

from uploader.ks_uploader.main import KSVideo


async def exercise(tmp_path, html, check, *, timeout=3):
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page()
            await page.route("**/*", lambda route: route.abort())
            await page.set_content('''<meta charset="utf-8">
<button id="publish" data-clicks="0" onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">发布</button>
<section role="alertdialog" id="other"><button aria-label="Skip" data-clicks="0" onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">Skip</button></section>
<output id="guide-state" data-clicks="[]"></output>
<script>
function record(value) {
  const state = document.querySelector('#guide-state');
  const clicks = JSON.parse(state.dataset.clicks);
  clicks.push(value);
  state.dataset.clicks = JSON.stringify(clicks);
}
</script>''' + html)
            video = KSVideo("测试", tmp_path / "video.mp4", [], 0, tmp_path / "cookie.json", headless=False)
            video.on_upload_progress = Mock()
            video.on_publish_attempt = Mock()
            await check(video, page, timeout)
            assert await page.locator('#publish').get_attribute('data-clicks') == "0"
            assert await page.locator('#other button').get_attribute('data-clicks') == "0"
            video.on_publish_attempt.assert_not_called()
        finally:
            await browser.close()


@pytest.mark.parametrize("button", [
    '<button aria-label="Close" onclick="this.closest(\'[id]\').remove()">×</button>',
    '<button data-action="close" onclick="this.closest(\'[id]\').remove()">关闭</button>',
    '<button onclick="this.closest(\'[id]\').remove()">我知道了</button>',
])
def test_closes_known_guide_controls_only(tmp_path, button):
    html = '<div id="react-joyride-step-0"><div role="alertdialog">新手引导' + button + '</div></div>'
    async def check(video, page, timeout):
        assert await video.close_guide_overlay(page, timeout=timeout) is True
        assert await page.locator('[id^="react-joyride-step"]').count() == 0
    asyncio.run(exercise(tmp_path, html, check))


def test_skip_can_advance_multiple_steps_with_delayed_mounts_and_hidden_old_steps(tmp_path):
    html = '''<div id="react-joyride-step-hidden" style="display:none"><div role="alertdialog"><button aria-label="Skip">Skip</button></div></div>
<script>
function showStep(step) {
  const node = document.createElement('div');
  node.id = 'react-joyride-step-' + step;
  node.innerHTML = '<div role="alertdialog">引导说明<button data-action="skip">Skip</button></div>';
  node.querySelector('button').onclick = () => {
    record(step); node.remove();
    if (step < 2) setTimeout(() => showStep(step + 1), 100);
  };
  document.body.append(node);
}
showStep(0);
</script>'''
    async def check(video, page, timeout):
        assert await video.close_guide_overlay(page, timeout=timeout) is True
        assert json.loads(await page.locator('#guide-state').get_attribute('data-clicks')) == [0, 1, 2]
        assert await page.locator('[id^="react-joyride-step"] [role="alertdialog"]:visible').count() == 0
    asyncio.run(exercise(tmp_path, html, check))


def test_ineffective_skip_falls_back_to_next_then_finish(tmp_path):
    html = '''<div id="react-joyride-step-0"><div role="alertdialog">
<button data-action="skip" onclick="record('skip')">Skip</button>
<button data-action="primary" onclick="record('next');this.parentNode.innerHTML=\'<button onclick=finish()>完成</button>\'">下一步</button>
</div></div>
<script>function finish() { record('done');document.querySelector('#react-joyride-step-0').remove(); }</script>'''
    async def check(video, page, timeout):
        assert await video.close_guide_overlay(page, timeout=timeout) is True
        assert json.loads(await page.locator('#guide-state').get_attribute('data-clicks')) == ["skip", "next", "done"]
    asyncio.run(exercise(tmp_path, html, check))


def test_absent_guide_leaves_other_dialogs_and_publish_button_untouched(tmp_path):
    async def check(video, page, timeout):
        assert await video.close_guide_overlay(page, timeout=timeout) is False
        video.on_upload_progress.assert_not_called()
    asyncio.run(exercise(tmp_path, "", check))


def test_escape_closes_guide_without_dismiss_button(tmp_path):
    html = '''<div id="react-joyride-step-0"><div role="alertdialog">按 Esc 退出引导</div></div>
<script>document.addEventListener('keydown', e => { if(e.key==='Escape') document.querySelector('#react-joyride-step-0')?.remove(); });</script>'''
    async def check(video, page, timeout):
        assert await video.close_guide_overlay(page, timeout=timeout) is True
    asyncio.run(exercise(tmp_path, html, check))


def test_stubborn_guide_stops_before_publishing_with_clear_error(tmp_path):
    html = '<div id="react-joyride-step-0"><div role="alertdialog">无法关闭的引导</div></div>'
    async def check(video, page, timeout):
        started = asyncio.get_running_loop().time()
        with pytest.raises(RuntimeError, match="快手新手引导未能关闭.*尚未提交发布"):
            await video.close_guide_overlay(page, timeout=timeout)
        assert asyncio.get_running_loop().time() - started < 3
    asyncio.run(exercise(tmp_path, html, check, timeout=.15))


IDENTITY_HTML = '''
<style>
.identity-verification-wrapper {position:fixed;inset:0;z-index:9999;background:white}
iframe {width:100%;height:100%;border:0}
</style>
<label>描述</label><div id="description" contenteditable="true" style="min-height:50px">原文案</div>
<div class="identity-verification-wrapper" id="challenge">
<iframe src="https://passport.kuaishou.com/pc/identity/qrcode?type=identity-verify-face"></iframe>
</div>'''


@pytest.mark.parametrize("late_challenge", [False, True])
def test_identity_check_waits_for_human_before_filling_description(tmp_path, late_challenge):
    async def check(video, page, timeout):
        if late_challenge:
            await page.locator('#challenge').evaluate("el => el.hidden=true")
            close_guide = video.close_guide_overlay
            async def close_then_mount(page):
                result = await close_guide(page)
                if await page.locator('#challenge').count():
                    await page.locator('#challenge').evaluate("el => el.hidden=false")
                return result
            video.close_guide_overlay = AsyncMock(side_effect=close_then_mount)

        async def human_finishes_fixture():
            await asyncio.sleep(.1)
            assert await page.locator('#description').inner_text() == "原文案"
            # Only this simulated human removes the challenge, never the uploader.
            await page.locator('#challenge').evaluate("el => el.remove()")

        completions = []
        def progress(message):
            if "请在弹出的快手浏览器" in message:
                completions.append(asyncio.create_task(human_finishes_fixture()))
        video.on_upload_progress.side_effect = progress
        video.wait_for_identity_verification = partial(video.wait_for_identity_verification, timeout=3)
        await video.focus_description(page)
        await page.keyboard.press("Control+KeyA")
        await page.keyboard.type("验证后填写的文案")
        await asyncio.gather(*completions)
        assert len(completions) == 1
        assert await page.locator('#description').inner_text() == "验证后填写的文案"
        assert video.identity_verification_required is False
    asyncio.run(exercise(tmp_path, IDENTITY_HTML, check))


def test_identity_timeout_keeps_challenge_and_does_not_fill_or_publish(tmp_path):
    async def check(video, page, timeout):
        video.wait_for_identity_verification = partial(video.wait_for_identity_verification, timeout=.1)
        with pytest.raises(RuntimeError, match="快手身份验证等待超时"):
            await video.focus_description(page)
        assert await page.locator('#challenge').is_visible()
        assert await page.locator('#description').inner_text() == "原文案"
        assert video.identity_verification_required is True
    asyncio.run(exercise(tmp_path, IDENTITY_HTML, check))


def test_hidden_identity_frame_does_not_require_verification(tmp_path):
    async def check(video, page, timeout):
        await page.locator('#challenge').evaluate("el => el.hidden=true")
        assert await video.wait_for_identity_verification(page, timeout=.1) is False
        video.on_upload_progress.assert_not_called()
    asyncio.run(exercise(tmp_path, IDENTITY_HTML, check))


def test_headless_identity_check_gives_actionable_error(tmp_path):
    async def check(video, page, timeout):
        video.headless = True
        with pytest.raises(RuntimeError, match="无头模式.*可见浏览器"):
            await video.focus_description(page)
        assert await page.locator('#challenge').is_visible()
    asyncio.run(exercise(tmp_path, IDENTITY_HTML, check))


def test_identity_check_blocks_guide_actions_until_human_finishes(tmp_path):
    html = IDENTITY_HTML + '''
<div id="react-joyride-step-0"><div role="alertdialog">
<button data-action="skip" onclick="record('guide');this.closest('[id]').remove()">跳过</button>
</div></div>'''
    async def check(video, page, timeout):
        completions = []
        async def human_finishes_fixture():
            assert await page.locator('#guide-state').get_attribute('data-clicks') == '[]'
            await page.locator('#challenge').evaluate("el => el.remove()")
        def progress(message):
            if "请在弹出的快手浏览器" in message:
                completions.append(asyncio.create_task(human_finishes_fixture()))
        video.on_upload_progress.side_effect = progress
        video.wait_for_identity_verification = partial(video.wait_for_identity_verification, timeout=3)
        assert await video.close_guide_overlay(page, timeout=timeout) is True
        await asyncio.gather(*completions)
        assert len(completions) == 1
        assert await page.locator('#guide-state').get_attribute('data-clicks') == '["guide"]'
    asyncio.run(exercise(tmp_path, html, check))


def test_web_kuaishou_uploader_has_visible_browser_for_identity_checks(tmp_path):
    from sau_web.adapters import make_uploader
    video = make_uploader(4, tmp_path/'cookie.json', tmp_path/'video.mp4', '测试', '', [])
    assert video.headless is False


def test_description_editor_layouts_without_fixed_label_sibling_structure(tmp_path):
    layouts = [
        '<label><span>*</span> 描述</label><section><div id="editor" contenteditable="true"></div></section>',
        '<label>作品描述</label><section><div><div id="editor" contenteditable="true"></div></div></section>',
        '<input placeholder="搜索"><textarea id="editor" placeholder="请输入作品描述"></textarea>',
        '<div contenteditable="true" style="display:none">旧编辑器</div><div id="editor" contenteditable="true"></div>',
        '<div contenteditable="true" aria-label="标题">旧标题</div><div id="editor" role="textbox" aria-label="作品文案" contenteditable="true"></div>',
        '<div contenteditable="true" aria-label="标题">旧标题</div><div id="editor" data-placeholder="添加作品介绍" contenteditable="true"></div>',
        '<label>正文：</label><textarea id="editor"></textarea><textarea aria-label="其他备注">原备注</textarea>',
    ]
    async def check(video, page, timeout):
        for html in layouts:
            await page.locator('#fixture').evaluate('(el, html) => el.innerHTML = html', html)
            editor = await video.focus_description(page, timeout=2)
            assert await editor.get_attribute('id') == 'editor'
            await page.keyboard.type('只填写文案')
            if await editor.evaluate("el => el.tagName === 'TEXTAREA'"):
                assert await editor.input_value() == '只填写文案'
            else:
                assert await editor.inner_text() == '只填写文案'
    asyncio.run(exercise(tmp_path, '<main id="fixture"></main>', check))


def test_description_editor_waits_for_delayed_form(tmp_path):
    html = '''<main id="fixture"></main><script>
setTimeout(() => document.querySelector('#fixture').innerHTML =
  '<textarea id="editor" placeholder="填写作品描述"></textarea>', 200);
</script>'''
    async def check(video, page, timeout):
        editor = await video.focus_description(page, timeout=2)
        assert await editor.get_attribute('id') == 'editor'
    asyncio.run(exercise(tmp_path, html, check))


def test_missing_or_ambiguous_editor_stops_with_diagnostic_and_no_publication(tmp_path):
    layouts = [
        '<label>描述</label><div>这只是说明文字，不可编辑</div>',
        '<textarea>原文一</textarea><textarea>原文二</textarea>',
        '<textarea placeholder="作品描述" readonly>只读文案</textarea><textarea>其他备注</textarea>',
        '<div contenteditable="true" aria-label="标题">原标题</div>',
    ]
    async def check(video, page, timeout):
        video.publish_diagnostic_path = tmp_path / 'diagnostics' / 'missing-editor'
        for html in layouts:
            await page.locator('#fixture').evaluate('(el, html) => el.innerHTML = html', html)
            with pytest.raises(RuntimeError, match="未能定位或操作唯一.*尚未提交发布.*页面诊断"):
                await video.focus_description(page, timeout=.2)
        diagnostic = video.publish_diagnostic_path.with_suffix('.json')
        data = json.loads(diagnostic.read_text(encoding='utf-8'))
        assert data['fields'][0]['label'] == '标题'
        assert '原标题' not in diagnostic.read_text(encoding='utf-8')
        assert not video.publish_diagnostic_path.with_suffix('.png').exists()
    asyncio.run(exercise(tmp_path, '<main id="fixture"></main>', check))
