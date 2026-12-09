"""Create a branded Logo and position it on an isolated video in the actual UI."""
from pathlib import Path
import shutil
import subprocess

import pytest
from playwright.sync_api import expect, sync_playwright

from sau_web.worker import Worker
from tests.test_browser_cookie_ui import local_server
from tests.test_web import client  # noqa: F401


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_create_logo_drag_resize_cancel_preview_and_process(client, tmp_path):
    source = tmp_path / 'logo-portrait.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
        'color=c=0x204060:s=360x640:d=1', '-c:v', 'libx264', str(source)],
        capture_output=True, check=True, timeout=30)
    with source.open('rb') as stream:
        response = client.post('/api/v2/materials', files=[('files', (source.name, stream, 'video/mp4'))])
    assert response.status_code == 201, response.text
    material_id = response.json()[0]['id']
    output = Path(__file__).resolve().parents[1] / '.cache/web-qa'
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url + '/logos')
            expect(page.get_by_role('heading', name='Logo 水印', exact=True)).to_be_visible()
            expect(page.get_by_role('textbox', name='个人账号名', exact=True)).to_have_value('阿拉斯加牛')
            expect(page.locator('.logo-live img')).to_have_js_property('naturalWidth', 1000)
            page.get_by_role('button', name='新建 Logo', exact=True).click()
            page.get_by_role('textbox', name='Logo 名称', exact=True).fill('阿拉斯加牛 · 专属')
            page.get_by_role('button', name='圆章署名', exact=False).click()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/logos') and r.request.method == 'POST') as posted:
                page.get_by_role('button', name='保存 Logo', exact=True).click()
            assert posted.value.status == 201
            logo = posted.value.json()
            expect(page.locator('.logo-card')).to_have_count(2)
            page.screenshot(path=str(output / 'logo-manager.png'), full_page=True, animations='disabled')
            with page.expect_download() as exported:
                page.get_by_role('button', name='导出 PNG', exact=True).click()
            assert exported.value.suggested_filename == '阿拉斯加牛 · 专属.png'
            page.set_viewport_size({'width': 390, 'height': 844})
            page.screenshot(path=str(output / 'logo-manager-mobile.png'), full_page=True, animations='disabled')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
            page.set_viewport_size({'width': 1440, 'height': 1000})
            page.goto(url + f'/processing?material={material_id}&mode=process')
            options = page.get_by_role('region', name='处理参数', exact=True)
            options.get_by_role('switch', name='添加 Logo 水印', exact=True).locator('..').click()
            expect(options.locator('.selected-logo')).to_have_attribute('src', '/api/v2/logo-images/' + logo['asset_id'])
            options.get_by_role('button', name='拖拽调整 Logo', exact=True).click()
            editor = page.get_by_role('dialog', name='调整 Logo 水印', exact=True)
            expect(editor).to_be_visible()
            expect(editor.locator('video')).to_have_js_property('videoWidth', 360)
            editor.evaluate('async el => { await Promise.allSettled(el.getAnimations().map(a => a.finished)); }')
            rect = editor.bounding_box()
            assert rect['width'] > 1400 and rect['height'] > 950
            transform = editor.get_by_role('button', name='拖拽 Logo 调整位置，方向键微调', exact=True)
            box = transform.bounding_box()
            page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            page.mouse.down(); page.mouse.move(box['x'] + box['width'] / 2 + 60, box['y'] + box['height'] / 2 + 100, steps=8); page.mouse.up()
            expect(editor.get_by_role('spinbutton', name='Logo 距左', exact=True)).not_to_have_value('3.0')
            editor.get_by_role('button', name='取消调整', exact=True).click()
            expect(options.locator('.logo-summary')).to_contain_text('距左 3.0%')
            options.get_by_role('button', name='拖拽调整 Logo', exact=True).click()
            expect(editor).to_be_visible()
            expect(editor.locator('video')).to_have_js_property('videoWidth', 360)
            editor.evaluate('async el => { await Promise.allSettled(el.getAnimations().map(a => a.finished)); }')
            handle = editor.get_by_role('button', name='拖拽缩放 Logo', exact=True)
            box = handle.bounding_box()
            page.mouse.move(box['x'] + 8, box['y'] + 8); page.mouse.down()
            page.mouse.move(box['x'] + 70, box['y'] + 23, steps=8); page.mouse.up()
            transform.focus(); transform.press('ArrowRight'); transform.press('ArrowDown')
            editor.get_by_role('button', name='右下', exact=True).click()
            page.screenshot(path=str(output / 'logo-placement.png'), full_page=True, animations='disabled')
            editor.get_by_role('button', name='确认 Logo 位置', exact=True).click()
            expect(editor).not_to_be_visible()
            expect(options.locator('.logo-summary')).not_to_contain_text('宽度 22.0%')
            for label in ['片头与片尾裁剪', '轻微变速', '画面裁剪', '粉色滤镜', '随机抽帧', '边缘保护', '扫光效果']:
                switch = options.get_by_role('switch', name=label, exact=True)
                if switch.get_attribute('aria-checked') == 'true':
                    switch.locator('..').click()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/processing-previews') and r.request.method == 'POST') as posted:
                options.get_by_role('button', name='生成前 10 秒预处理预览', exact=True).click()
            assert posted.value.status == 202
            preview_id = posted.value.json()['id']
            config = client.app_store.get(preview_id)['payload']['config']
            assert config['logoEnabled'] and config['logoOverlay']['assetId'] == logo['asset_id']
            assert config['logoOverlay']['width'] > 22
            assert client.app_store.claim(preview_id)
            Worker(client.runtime_home, preview_id).run()
            assert client.app_store.get(preview_id)['status'] == 'succeeded'
            preview = page.get_by_role('dialog', name='预处理效果预览', exact=True)
            expect(preview).to_be_visible(timeout=15000)
            expect(preview.locator('video')).to_have_js_property('videoWidth', 360)
            page.screenshot(path=str(output / 'logo-rendered-preview.png'), full_page=True, animations='disabled')
            preview.locator('button.el-dialog__headerbtn').click()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/processing') and r.request.method == 'POST') as posted:
                page.get_by_role('button', name='生成新素材', exact=True).click()
            task_id = posted.value.json()['id']
            assert client.app_store.get(task_id)['payload']['config']['logoOverlay'] == config['logoOverlay']
            assert client.app_store.claim(task_id)
            Worker(client.runtime_home, task_id).run()
            assert client.app_store.get(task_id)['status'] == 'succeeded'
            assert len(client.get('/api/v2/materials').json()['items']) == 2
            assert not client.app_store.list(kind='publish')
            assert not errors
        finally:
            browser.close()
