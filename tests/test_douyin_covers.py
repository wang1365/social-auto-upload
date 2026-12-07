"""Local cover-editor fixtures; no real accounts, uploads or publishing."""
import asyncio
from unittest.mock import Mock

import pytest
from patchright.async_api import async_playwright

from uploader.douyin_uploader.main import DouYinVideo


async def exercise(tmp_path, html, check):
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page()
            await page.route("**/*", lambda route: route.abort())
            await page.set_content('''<meta charset="utf-8">
<input type="text" placeholder="填写作品标题" value="保留原标题">
<div contenteditable="true" id="description">保留正文 #原话题</div>
<button id="publish" data-clicks="0" onclick="this.dataset.clicks=Number(this.dataset.clicks)+1">发布</button>
<div class="publish-mention-wrapper-LWv5ed" id="recommendations">推荐 <div class="tag-hash-test">#游戏日常</div></div>
''' + html)
            video = DouYinVideo("测试", str(tmp_path / "video.mp4"), [], 0, str(tmp_path / "cookie.json"))
            video.on_publish_attempt = Mock()
            video.on_upload_progress = Mock()
            video.publish_diagnostic_path = tmp_path / "diagnostic.png"
            for direction in ("landscape", "portrait"):
                path = tmp_path / f"{direction}.jpg"
                path.write_bytes(b"local fixture image")
                setattr(video, f"thumbnail_{direction}_path", str(path))
            await check(video, page)
            video.on_publish_attempt.assert_not_called()
            assert await page.locator('#publish').get_attribute('data-clicks') == '0'
            assert await page.locator('input[type="text"]').input_value() == '保留原标题'
            assert await page.locator('#description').inner_text() == '保留正文 #原话题'
            assert await page.locator('#recommendations').is_visible()
        finally:
            await browser.close()


def cards_fixture(order, *, steps=False):
    cards = []
    for direction in order:
        label = "竖封面3:4" if direction == "portrait" else "横封面4:3"
        cards.append(f'''<section id="{direction}" data-file="">
<div><div class="title-wA45Xd" onclick="openCover('{direction}')">选择封面</div></div>
<p>{label}</p></section>''')
    # Model either a single-direction editor or a shared editor that defaults
    # to landscape regardless of which card opened it.
    tabs = '''<div class="steps">
<div onclick="active='landscape'">横版封面</div><div onclick="active='portrait'">竖版封面</div>
</div>''' if steps else ""
    return "".join(cards) + '''
<aside id="guide" style="position:fixed;inset:0;z-index:999;background:white">
<h3>视频预览功能</h3><p>视频素材已按原始分辨率上传</p>
<button onclick="document.querySelector('#guide').remove()">我知道了</button></aside>
<div id="creator-content-modal-cover" style="display:none">''' + tabs + '''
<input type="file" accept="image/*" onchange="pending[active]=this.files[0].name">
<button onclick="for (const [direction,file] of Object.entries(pending)) document.getElementById(direction).dataset.file=file;
document.querySelector('#creator-content-modal-cover').style.display='none'">完成</button></div>
<script>
let active, pending={};
function openCover(direction) {
  active = DEFAULT_DIRECTION;
  document.querySelector('#creator-content-modal-cover').style.display='block';
}
</script>'''.replace('DEFAULT_DIRECTION', "'landscape'" if steps else "direction")


@pytest.mark.parametrize("order", [("portrait", "landscape"), ("landscape", "portrait")])
@pytest.mark.parametrize("steps", [False, True])
def test_permanent_recommendations_and_title_class_actions_allow_correct_covers(tmp_path, order, steps):
    async def check(video, page):
        await video.set_thumbnail(page)
        for direction in order:
            assert await page.locator(f'#{direction}').get_attribute('data-file') == f'{direction}.jpg'
        assert not await page.locator('#guide').count()
        assert not await page.locator('#creator-content-modal-cover').is_visible()
    asyncio.run(exercise(tmp_path, cards_fixture(order, steps=steps), check))


@pytest.mark.parametrize("direction", ["portrait", "landscape"])
def test_only_requested_direction_is_changed(tmp_path, direction):
    async def check(video, page):
        other = "landscape" if direction == "portrait" else "portrait"
        setattr(video, f"thumbnail_{other}_path", None)
        await video.set_thumbnail(page)
        assert await page.locator(f'#{direction}').get_attribute('data-file') == f'{direction}.jpg'
        assert await page.locator(f'#{other}').get_attribute('data-file') == ''
    asyncio.run(exercise(tmp_path, cards_fixture(("portrait", "landscape")), check))


@pytest.mark.parametrize("reverse_steps", [False, True])
def test_legacy_shared_editor_selects_steps_by_name(tmp_path, reverse_steps):
    steps = [f'''<div onclick="active='{direction}'">{axis}版封面</div>'''
             for direction, axis in [("landscape", "横"), ("portrait", "竖")]]
    if reverse_steps:
        steps.reverse()
    html = '''<button onclick="document.querySelector('#creator-content-modal-cover').style.display='block'">选择封面</button>
<div id="creator-content-modal-cover" style="display:none"><div class="steps">''' + ''.join(steps) + '''</div>
<output id="files" data-landscape="" data-portrait=""></output>
<div class="semi-upload upload-fixture"><input class="semi-upload-hidden-input" type="file"
 onchange="document.querySelector('#files').dataset[active]=this.files[0].name"></div>
<button onclick="document.querySelector('#creator-content-modal-cover').style.display='none'">完成</button></div>
<script>let active='landscape';</script>'''
    async def check(video, page):
        await video.set_thumbnail(page)
        for direction in ("landscape", "portrait"):
            assert await page.locator('#files').get_attribute(f'data-{direction}') == f'{direction}.jpg'
        assert not await page.locator('#creator-content-modal-cover').is_visible()
    asyncio.run(exercise(tmp_path, html, check))


@pytest.mark.parametrize("first_direction", ["portrait", "landscape"])
@pytest.mark.parametrize("upload_markup", ["label", "icon_overlay", "multiple_component_inputs"])
def test_shared_editor_upload_action_ignores_ai_and_sticker_inputs(tmp_path, first_direction, upload_markup):
    # Reproduce the observed editor: both orientation tabs, extra AI-reference
    # inputs, a named cover upload, and Done only after both covers are selected.
    html = cards_fixture((first_direction, "landscape" if first_direction == "portrait" else "portrait"), steps=True)
    html = html.replace('横版封面', '设置横封面').replace('竖版封面', '设置竖封面')
    html = html.replace('<input type="file" accept="image/*"', '''
<aside><input type="file" id="ai-reference" accept="image/*" style="display:none"></aside>
<label for="cover-file"><span>上传封面</span></label>
<input type="file" id="cover-file" style="display:none" accept="image/*"''')
    html = html.replace('pending[active]=this.files[0].name', '''pending[active]=this.files[0].name;
document.querySelector('#done').disabled=!(pending.portrait && pending.landscape)''')
    html = html.replace('<button onclick="for (const', '''
<aside><input type="file" id="sticker" accept="image/*" style="display:none"></aside>
<button id="done" disabled onclick="for (const''')
    html = html.replace('</button></div>\n<script>', '''</button>
<button onclick="active='landscape'">设置横封面</button></div>
<script>''')
    if upload_markup != "label":
        # The caption is a sibling beneath the real Semi Upload drop layer.
        # Clicking the caption times out because the SVG intercepts the pointer.
        html = html.replace('<label for="cover-file"><span>上传封面</span></label>', '''
<section id="cover-component" style="position:relative;width:80px;height:50px">
<div class="text-zsBQsb" style="position:absolute;inset:0">上传封面</div>
<div class="semi-upload upload-BvM5FF" style="position:absolute;inset:0;z-index:2">
<svg style="position:absolute;inset:0;width:80px;height:50px"><use href="#semi-icons-upload"/>
<rect width="80" height="50"/></svg>''')
        html = html.replace('id="cover-file"', 'id="cover-file" class="semi-upload-hidden-input"')
        html = html.replace('<aside><input type="file" id="sticker"', '</div></section><aside><input type="file" id="sticker"')
        if upload_markup == "multiple_component_inputs":
            html = html.replace('<div class="text-zsBQsb"', '''
<input type="file" id="component-reference" style="display:none">
<div class="text-zsBQsb"''')
    async def check(video, page):
        await video.set_thumbnail(page)
        for direction in ("portrait", "landscape"):
            assert await page.locator(f'#{direction}').get_attribute('data-file') == f'{direction}.jpg'
        for target in ('ai-reference', 'sticker'):
            assert await page.locator(f'#{target}').evaluate('(input) => input.files.length') == 0
        if upload_markup == "multiple_component_inputs":
            assert await page.locator('#component-reference').evaluate('(input) => input.files.length') == 0
        assert not await page.locator('#creator-content-modal-cover').is_visible()
    asyncio.run(exercise(tmp_path, html, check))


def test_unlabelled_multiple_inputs_do_not_upload_to_arbitrary_target(tmp_path):
    html = cards_fixture(("portrait", "landscape"))
    html = html.replace('<input type="file"', '<input type="file" id="reference"><input type="file"')
    async def check(video, page):
        with pytest.raises(RuntimeError, match="无法确定抖音竖版封面上传控件"):
            await video.set_thumbnail(page)
        for target in await page.locator('input[type="file"]').all():
            assert await target.evaluate('(input) => input.files.length') == 0
    asyncio.run(exercise(tmp_path, html, check))


def test_ambiguous_card_does_not_fall_back_to_other_direction(tmp_path):
    html = '''<section><p>竖封面3:4</p></section>
<section><p>横封面4:3</p><div data-clicks="0" id="wrong"
 onclick="this.dataset.clicks++">选择封面</div></section>'''
    async def check(video, page):
        with pytest.raises(RuntimeError, match="无法确定.*封面卡片.*尚未提交发布"):
            await video.set_thumbnail(page)
        assert await page.locator('#wrong').get_attribute('data-clicks') == '0'
        assert video.publish_diagnostic_path.exists()
    asyncio.run(exercise(tmp_path, html, check))


def test_missing_cover_entry_stops_before_publish_with_clear_error(tmp_path):
    async def check(video, page):
        with pytest.raises(RuntimeError, match="未能打开抖音封面编辑窗口.*尚未提交发布"):
            await video._open_cover_editor(page, timeout=.15)
    asyncio.run(exercise(tmp_path, '<h2>设置封面</h2>', check))


def test_no_custom_cover_does_not_touch_page(tmp_path):
    video = DouYinVideo("测试", "video.mp4", [], 0, "cookie.json")
    page = Mock()
    asyncio.run(video.set_thumbnail(page))
    assert not page.mock_calls
