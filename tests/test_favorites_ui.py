"""Local bookmark-to-publish flow. External playback is intercepted; no uploads."""
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

from tests.test_browser_cookie_ui import local_server
from tests.test_web import account, client, material


def test_collect_preview_download_history_and_publish_prefill(client):
    account(client)
    media = material(client)
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.route('https://**/*', lambda route: route.abort())
            page.goto(url + '/favorites')
            page.get_by_role('button', name='收藏视频', exact=True).click()
            dialog = page.get_by_role('dialog', name='收藏视频', exact=True)
            dialog.get_by_role('textbox', name='收藏视频链接').fill('https://youtu.be/dQw4w9WgXcQ')
            dialog.get_by_role('textbox', name='收藏标题').fill('待发布的游戏视频')
            dialog.get_by_role('textbox', name='收藏备注').fill('准备发布')
            with page.expect_response(lambda r: r.url.endswith('/api/v2/favorites') and r.request.method == 'POST') as added:
                dialog.get_by_role('button', name='保存收藏', exact=True).click()
            favorite_id = added.value.json()['id']
            assert client.app_store.list() == []
            page.reload()
            row = page.locator('.el-table__row').filter(has_text='待发布的游戏视频')
            expect(row).to_be_visible()
            expect(row.get_by_text('未下载', exact=True)).to_be_visible()
            row.get_by_role('button', name='预览', exact=True).click()
            preview = page.get_by_role('dialog', name='观看收藏视频', exact=True)
            expect(preview.locator('iframe')).to_have_attribute('src', 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ')
            page.keyboard.press('Escape')
            expect(preview).not_to_be_visible()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/youtube/downloads') and r.request.method == 'POST') as downloaded:
                row.get_by_role('button', name='下载', exact=True).click()
            task_id = downloaded.value.json()['id']
            assert client.app_store.get(task_id)['payload']['publish_jobs'] == []
            page.keyboard.press('Escape')
            assert client.app_store.claim(task_id)
            client.app_store.finish_download(task_id, {'materialId': media['id']})
            pub = client.app_store.create('publish', '发布测试', {}, material_id=media['id'], parent_id=task_id)
            client.app_store.update(pub, status='unknown', result={'attempted': True})
            page.get_by_role('button', name='刷新', exact=True).click()
            expect(row.get_by_text('下载过', exact=True)).to_be_visible()
            expect(row.get_by_text('结果待核实', exact=True)).to_be_visible()
            client.app_store.update(pub, status='succeeded', result={'confirmed': True})
            page.get_by_role('button', name='刷新', exact=True).click()
            expect(row.get_by_text('发布过', exact=True)).to_be_visible()
            output = Path(__file__).resolve().parents[1] / '.cache/web-qa'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / 'favorites-desktop.png'), full_page=True)
            row.get_by_role('button', name='下载发布', exact=True).click()
            page.get_by_role('dialog', name='视频曾发布过', exact=True).get_by_role('button', name='确定', exact=True).click()
            expect(page.get_by_role('heading', name='发布中心', exact=True)).to_be_visible()
            expect(page.get_by_role('textbox', name='YouTube 视频链接', exact=True)).to_have_value('https://www.youtube.com/watch?v=dQw4w9WgXcQ')
            expect(page.get_by_role('textbox', name='预填发布标题', exact=True)).to_have_value('待发布的游戏视频')
            assert len(client.app_store.list(kind='publish')) == 1
            assert not errors
            assert client.get(f'/api/v2/favorites/{favorite_id}').json()['published_at']
        finally:
            browser.close()
