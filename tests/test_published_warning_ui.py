"""Real UI confirmation flows against isolated history, without running downloads."""
from pathlib import Path
from unittest.mock import patch

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_browser_cookie_ui import local_server
from tests.test_published_warning import receipt, YOUTUBE
from tests.test_web import client, account  # noqa: F401


def test_bookmark_confirmation_cancel_and_tabs_then_download_warning(client):
    receipt(client)
    client.post('/api/v2/favorites', json={'url': 'https://youtu.be/abcdefghijk', 'title': '尚未发布的视频'})
    metadata = {'original_title': 'Published video', 'translated_title': '已发布的视频', 'title_warning': ''}
    with patch('sau_web.favorites.fetch_favorite_title', return_value=metadata), local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.goto(url + '/favorites')
            expect(page.get_by_role('tab', name='未发布', exact=True)).to_have_attribute('aria-selected', 'true')
            expect(page.locator('.el-table__row').filter(has_text='尚未发布的视频')).to_be_visible()
            page.get_by_role('button', name='收藏视频', exact=True).click()
            editor = page.get_by_role('dialog', name='收藏视频', exact=True)
            editor.get_by_role('textbox', name='收藏视频链接', exact=True).fill('https://youtu.be/dQw4w9WgXcQ')
            expect(editor.get_by_role('textbox', name='收藏标题', exact=True)).to_have_value('已发布的视频')
            editor.get_by_role('button', name='保存收藏', exact=True).click()
            warning = page.get_by_role('dialog', name='视频已发布过', exact=True)
            expect(warning).to_be_visible()
            assert client.get('/api/v2/favorites').json()['total'] == 1
            warning.get_by_role('button', name='取消', exact=True).click()
            expect(editor).to_be_visible()
            expect(editor.get_by_role('textbox', name='收藏视频链接', exact=True)).to_have_value('https://youtu.be/dQw4w9WgXcQ')
            editor.get_by_role('button', name='保存收藏', exact=True).click()
            expect(warning).to_be_visible()
            warning.get_by_role('button', name='继续收藏', exact=True).click()
            expect(editor).not_to_be_visible()
            expect(page.get_by_role('tab', name='已发布', exact=True)).to_have_attribute('aria-selected', 'true')
            row = page.locator('.el-table__row').filter(has_text='已发布的视频')
            expect(row).to_be_visible()
            expect(page.locator('.el-table__row').filter(has_text='尚未发布的视频')).to_have_count(0)
            output = Path(__file__).resolve().parents[1] / '.cache/web-qa'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / 'favorites-published-tab.png'), full_page=True, animations='disabled')
            page.get_by_role('tab', name='未发布', exact=True).click()
            expect(row).to_have_count(0)
            expect(page.locator('.el-table__row').filter(has_text='尚未发布的视频')).to_be_visible()
            page.get_by_role('tab', name='已发布', exact=True).click()
            expect(row).to_be_visible()
            # 收藏行的下载入口在「更多」菜单里：先确认可用再点击，等价于旧版行内按钮
            def download_from_row():
                row.get_by_role('button', name='更多', exact=True).click()
                item = page.locator('.el-dropdown-menu__item:visible', has_text='仅下载素材')
                expect(item).to_be_enabled()
                item.click()

            download_from_row()
            expect(warning).to_be_visible()
            assert not client.app_store.list(kind='download')
            warning.get_by_role('button', name='取消', exact=True).click()
            download_from_row()
            expect(warning).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/youtube/downloads') and r.status == 202) as downloaded:
                warning.get_by_role('button', name='继续下载', exact=True).click()
            assert client.app_store.get(downloaded.value.json()['id'])['status'] == 'queued'
        finally:
            browser.close()


@pytest.mark.parametrize('entry', ['downloads', 'staged', 'automatic'])
def test_published_warning_in_download_center_and_both_publish_modes(client, entry):
    receipt(client)
    account(client)
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            if entry == 'downloads':
                page.goto(url + '/downloads')
                page.get_by_role('button', name='新建下载', exact=True).click()
                editor = page.get_by_role('dialog', name='新建视频下载', exact=True)
                field = editor.get_by_placeholder('粘贴 YouTube 单条视频链接')
                submit = editor.get_by_role('button', name='开始下载', exact=True)
            else:
                page.goto(url + '/publish')
                page.get_by_role('button', name='YouTube 链接', exact=True).click()
                if entry == 'automatic':
                    page.get_by_role('radio', name='一步下载并上传', exact=True).locator('..').click()
                    page.get_by_placeholder('为这条视频写一个标题').fill('已发布的视频')
                    page.locator('.account-option').filter(has_text='测试账号').locator('.el-checkbox').click()
                field = page.get_by_role('textbox', name='YouTube 视频链接', exact=True)
                submit = page.get_by_role('button', name='下载并上传发布' if entry == 'automatic' else '开始下载', exact=True)
            field.fill(YOUTUBE)
            submit.click()
            if entry == 'automatic':
                page.get_by_role('dialog', name='确认一步下载并上传', exact=True).get_by_role('button', name='确定', exact=True).click()
            warning = page.get_by_role('dialog', name='视频已发布过', exact=True)
            expect(warning).to_be_visible()
            assert not client.app_store.list(kind='download')
            warning.get_by_role('button', name='取消', exact=True).click()
            expect(field).to_have_value(YOUTUBE)
            expect(submit).to_be_enabled()
            submit.click()
            if entry == 'automatic':
                page.get_by_role('dialog', name='确认一步下载并上传', exact=True).get_by_role('button', name='确定', exact=True).click()
            expect(warning).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith('/downloads') and r.status == 202):
                warning.get_by_role('button', name='继续下载', exact=True).click()
            expect(warning).not_to_be_visible()
            tasks = client.app_store.list(kind='download')
            assert len(tasks) == 1 and tasks[0]['status'] == 'queued'
            assert bool(tasks[0]['payload'].get('publish_jobs')) is (entry == 'automatic')
        finally:
            browser.close()
