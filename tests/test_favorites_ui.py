"""Local bookmark-to-publish flow. External playback is intercepted; no uploads."""
from pathlib import Path
from unittest.mock import patch
import threading
import shutil

from playwright.sync_api import sync_playwright, expect

from tests.test_browser_cookie_ui import local_server
from tests.test_web import account, client, material
from tests.test_covers import cover_video
from sau_web.favorite_preview import preview_path


def test_tags_and_automatic_title_translation_can_be_managed_in_browser(client):
    metadata = {'original_title': 'A great game', 'translated_title': '一场精彩的游戏', 'title_warning': ''}
    with patch('sau_web.favorites.fetch_favorite_title', return_value=metadata) as fetch, local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url + '/favorites')
            page.get_by_role('button', name='标签管理', exact=True).click()
            manager = page.get_by_role('dialog', name='收藏标签管理', exact=True)
            for name in ('游戏', '待剪辑'):
                manager.get_by_role('textbox', name='新标签名称', exact=True).fill(name)
                manager.get_by_role('button', name='新增标签', exact=True).click()
                expect(manager.get_by_text(name, exact=True)).to_be_visible()
            manager.get_by_role('button', name='完成', exact=True).click()
            page.get_by_role('button', name='收藏视频', exact=True).click()
            dialog = page.get_by_role('dialog', name='收藏视频', exact=True)
            dialog.get_by_role('textbox', name='收藏视频链接').fill('https://youtu.be/dQw4w9WgXcQ')
            expect(dialog.get_by_role('textbox', name='收藏标题')).to_have_value('一场精彩的游戏')
            dialog.get_by_text('原标题与中文译文', exact=True).click()
            expect(dialog.get_by_text('原标题：A great game', exact=False)).to_be_visible()
            dialog.get_by_role('combobox', name='收藏标签', exact=True).locator('xpath=ancestor::div[contains(@class,"el-select__wrapper")][1]').click()
            page.get_by_role('option', name='游戏', exact=True).click()
            page.get_by_role('option', name='待剪辑', exact=True).click()
            dialog.get_by_role('textbox', name='收藏备注').fill('本周准备剪辑')
            with page.expect_response(lambda r: r.url.endswith('/api/v2/favorites') and r.request.method == 'POST') as saved:
                dialog.get_by_role('button', name='保存收藏', exact=True).click()
            row_data = saved.value.json()
            assert row_data['title'] == row_data['translated_title'] == metadata['translated_title']
            assert row_data['original_title'] == metadata['original_title'] and len(row_data['tags']) == 2
            fetch.assert_called_once()
            page.reload()
            row = page.locator('.el-table__row').filter(has_text='一场精彩的游戏')
            expect(row.get_by_text('游戏', exact=True)).to_be_visible()
            expect(page.get_by_text('收藏时间', exact=True)).to_be_visible()
            expect(row.locator('time')).to_have_attribute('datetime', row_data['created_at'])
            expect(row.locator('time')).not_to_be_empty()
            page.get_by_role('button', name='标签管理', exact=True).click()
            tag_row = manager.locator('.el-table__row').filter(has_text='游戏')
            tag_row.get_by_role('button', name='重命名', exact=True).click()
            manager.get_by_role('textbox', name='修改标签名称', exact=True).fill('游戏剪辑')
            manager.get_by_role('button', name='保存', exact=True).click()
            expect(manager.get_by_text('游戏剪辑', exact=True)).to_be_visible()
            manager.get_by_role('button', name='完成', exact=True).click()
            expect(row.get_by_text('游戏剪辑', exact=True)).to_be_visible()
            page.get_by_role('tab', name='游戏剪辑 (1)', exact=True).click()
            expect(page.get_by_role('tab', name='游戏剪辑 (1)', exact=True)).to_have_attribute('aria-selected', 'true')
            expect(row).to_be_visible()
            output = Path(__file__).resolve().parents[1] / '.cache/web-qa'
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / 'favorite-tags-desktop.png'), full_page=True)
            page.set_viewport_size({'width': 390, 'height': 844})
            page.screenshot(path=str(output / 'favorite-tags-mobile.png'), full_page=True)
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), page.evaluate("() => [...document.querySelectorAll('.page-heading,.favorites-filters,.pagination,.favorites-panel,.el-select-dropdown')].map(e => ({class:e.className,width:e.getBoundingClientRect().width,right:e.getBoundingClientRect().right}))")
            page.set_viewport_size({'width': 1440, 'height': 900})
            page.get_by_role('button', name='标签管理', exact=True).click()
            manager.locator('.el-table__row').filter(has_text='游戏剪辑').get_by_role('button', name='删除', exact=True).click()
            page.get_by_role('dialog', name='删除收藏标签', exact=True).get_by_role('button', name='确定', exact=True).click()
            expect(manager.get_by_text('游戏剪辑', exact=True)).to_have_count(0)
            manager.get_by_role('button', name='完成', exact=True).click()
            expect(row).to_be_visible()
            assert client.get(f"/api/v2/favorites/{row_data['id']}").json()['tags'][0]['name'] == '待剪辑'
            # A failed reread must retain previously saved source/translated titles.
            fetch.return_value = {'original_title': '', 'translated_title': '', 'title_warning': '重新抓取失败'}
            row.get_by_role('button', name='更多', exact=True).click()
            page.locator('.el-dropdown-menu__item', has_text='编辑标题标签').click()
            editor = page.get_by_role('dialog', name='编辑收藏', exact=True)
            editor.get_by_role('button', name='重新读取并翻译', exact=True).click()
            expect(editor.locator('.title-warning')).to_contain_text('重新抓取失败')
            with page.expect_response(lambda r: r.url.endswith(f"/api/v2/favorites/{row_data['id']}") and r.request.method == 'PUT') as updated:
                editor.get_by_role('button', name='保存收藏', exact=True).click()
            assert updated.value.json()['original_title'] == 'A great game'
            assert updated.value.json()['created_at'] == row_data['created_at']
            assert updated.value.json()['translated_title'] == '一场精彩的游戏'
            assert not client.app_store.list() and not errors
        finally:
            browser.close()


def test_slow_title_request_does_not_overwrite_user_edits_or_another_link(client):
    first_started, release_first = threading.Event(), threading.Event()
    calls = []
    def metadata(url):
        calls.append(url)
        if 'dQw4w9WgXcQ' in url:
            first_started.set()
            release_first.wait(10)
            return {'original_title': 'Old video', 'translated_title': '旧视频', 'title_warning': ''}
        return {'original_title': 'New video', 'translated_title': '新视频', 'title_warning': ''}
    with patch('sau_web.favorites.fetch_favorite_title', side_effect=metadata), local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page()
            page.goto(url + '/favorites')
            page.get_by_role('button', name='收藏视频', exact=True).click()
            dialog = page.get_by_role('dialog', name='收藏视频', exact=True)
            field = dialog.get_by_role('textbox', name='收藏视频链接')
            field.fill('https://youtu.be/dQw4w9WgXcQ')
            assert first_started.wait(5)
            field.fill('https://youtu.be/abcdefghijk')
            dialog.get_by_role('textbox', name='收藏标题').fill('我手写的标题')
            expect(dialog.get_by_text('原标题与中文译文', exact=True)).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith('/favorites/title-preview') and 'dQw4w9WgXcQ' in r.request.post_data):
                release_first.set()
            page.evaluate('() => new Promise(resolve => requestAnimationFrame(resolve))')
            expect(dialog.get_by_role('textbox', name='收藏标题')).to_have_value('我手写的标题')
            with page.expect_response(lambda r: r.url.endswith('/api/v2/favorites') and r.request.method == 'POST') as saved:
                dialog.get_by_role('button', name='保存收藏', exact=True).click()
            row = saved.value.json()
            assert row['title'] == '我手写的标题' and row['translated_title'] == '新视频' and row['original_title'] == 'New video'
            assert len(calls) == 2
        finally:
            release_first.set()
            browser.close()


def test_favorite_can_save_while_title_translation_is_pending(client):
    started, release = threading.Event(), threading.Event()

    def metadata(url):
        started.set()
        release.wait(10)
        return {'original_title': 'Remote title', 'translated_title': '远程标题', 'title_warning': ''}

    with patch('sau_web.favorites.fetch_favorite_title', side_effect=metadata), local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page()
            page.goto(url + '/favorites')
            page.get_by_role('button', name='收藏视频', exact=True).click()
            dialog = page.get_by_role('dialog', name='收藏视频', exact=True)
            dialog.get_by_role('textbox', name='收藏视频链接').fill('https://youtu.be/dQw4w9WgXcQ')
            assert started.wait(5)
            dialog.get_by_role('textbox', name='收藏标题').fill('先收藏的标题')
            save = dialog.get_by_role('button', name='保存收藏', exact=True)
            expect(save).to_be_enabled()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/favorites') and r.request.method == 'POST') as saved:
                save.click()
            assert saved.value.json()['title'] == '先收藏的标题'
        finally:
            release.set()
            browser.close()


def test_collect_preview_download_history_and_publish_prefill(client, cover_video):
    account(client)
    media = material(client)
    with patch('sau_web.favorites.fetch_favorite_title', return_value={'original_title': 'Original UI video', 'translated_title': '中文视频标题', 'title_warning': ''}), local_server(client.app) as url, sync_playwright() as p:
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
            preview_id = client.post(f'/api/v2/favorites/{favorite_id}/preview', json={}).json()['id']
            assert client.app_store.claim(preview_id)
            cached = preview_path(client.runtime_home, client.app_store.get(preview_id))
            cached.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cover_video[1], cached)
            client.app_store.update(preview_id, status='succeeded', result={'favoritePreview': True})
            row.get_by_role('button', name='预览', exact=True).click()
            preview = page.get_by_role('dialog', name='观看收藏视频', exact=True)
            expect(preview.locator('iframe')).to_have_count(0)
            expect(preview.locator('video')).to_have_attribute('src', f'/api/v2/favorite-previews/{preview_id}/video')
            page.wait_for_function('document.querySelector(".favorite-player")?.readyState >= 2')
            expect(row.get_by_text('未下载', exact=True)).to_be_visible()
            page.keyboard.press('Escape')
            expect(preview).not_to_be_visible()
            with page.expect_response(lambda r: r.url.endswith('/api/v2/youtube/downloads') and r.request.method == 'POST') as downloaded:
                row.get_by_role('button', name='更多', exact=True).click()
                page.locator('.el-dropdown-menu__item', has_text='仅下载素材').click()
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
            expect(row).to_have_count(0)
            page.get_by_role('tab', name='已发布', exact=True).click()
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
