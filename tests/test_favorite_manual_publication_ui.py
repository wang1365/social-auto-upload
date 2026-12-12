"""Manual publication and reversal through the browser; no platform traffic."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.test_browser_cookie_ui import local_server
from tests.test_published_warning import receipt, YOUTUBE
from tests.test_web import client  # noqa: F401


def test_mark_mobile_publication_cancel_persist_warn_and_undo(client):
    created = client.post('/api/v2/favorites', json={'url': YOUTUBE, 'title': '手机发布的视频'}).json()
    platform_url = 'https://www.youtube.com/watch?v=abcdefghijk'
    receipt(client, platform_url)
    client.post('/api/v2/favorites', json={'url': platform_url, 'title': '平台确认的视频', 'allow_published': True})
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url + '/favorites')
            row = page.locator('.el-table__row').filter(has_text='手机发布的视频')
            expect(row).to_be_visible()
            row.get_by_role('button', name='标记已发布', exact=True).click()
            dialog = page.get_by_role('dialog', name='手动标记已发布', exact=True)
            dialog.get_by_role('button', name='取消', exact=True).click()
            expect(row).to_be_visible()
            assert client.get(f"/api/v2/favorites/{created['id']}").json()['published_at'] is None
            row.get_by_role('button', name='标记已发布', exact=True).click()
            dialog.get_by_role('button', name='确定', exact=True).click()
            expect(row).to_have_count(0)
            page.get_by_role('tab', name='已发布', exact=True).click()
            expect(row.get_by_text('手动已发布', exact=True)).to_be_visible()
            expect(row.get_by_role('button', name='撤销标记', exact=True)).to_be_enabled()
            platform = page.locator('.el-table__row').filter(has_text='平台确认的视频')
            expect(platform).to_be_visible()
            expect(platform.get_by_role('button', name='撤销标记', exact=True)).to_have_count(0)
            output = Path(__file__).resolve().parents[1] / '.cache/web-qa'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / 'favorite-manual-publication.png'), full_page=True, animations='disabled')
            page.reload()
            page.get_by_role('tab', name='已发布', exact=True).click()
            expect(row.get_by_text('手动已发布', exact=True)).to_be_visible()
            row.get_by_role('button', name='更多', exact=True).click()
            page.locator('.el-dropdown-menu__item:visible', has_text='仅下载素材').click()
            warning = page.get_by_role('dialog', name='视频已发布过', exact=True)
            expect(warning).to_be_visible()
            warning.get_by_role('button', name='取消', exact=True).click()
            assert not client.app_store.list(kind='download')
            row.get_by_role('button', name='撤销标记', exact=True).click()
            undo = page.get_by_role('dialog', name='撤销手动标记', exact=True)
            undo.get_by_role('button', name='确定', exact=True).click()
            expect(row).to_have_count(0)
            expect(platform).to_be_visible()
            page.get_by_role('tab', name='未发布', exact=True).click()
            expect(row.get_by_role('button', name='标记已发布', exact=True)).to_be_visible()
            assert client.get(f"/api/v2/favorites/{created['id']}/history").json() == []
            assert len(client.app_store.list(kind='publish')) == 1
            page.set_viewport_size({'width': 390, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
            assert not errors
        finally:
            browser.close()
