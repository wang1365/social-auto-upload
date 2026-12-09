"""Isolated bookmark/history contracts. Never contact a platform."""
import sqlite3

import pytest

from sau_web.store import Store
from tests.test_web import client, material

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def favorite(client, url=URL):
    response = client.post('/api/v2/favorites', json={"url": url, "title": "收藏的视频", "note": "准备剪辑", "allow_published": True})
    assert response.status_code == 201, response.text
    return response.json()


def test_canonical_duplicates_edit_search_and_delete_do_not_delete_materials(client):
    row = favorite(client, 'https://youtu.be/dQw4w9WgXcQ?si=tracking')
    duplicate = favorite(client, 'https://www.youtube.com/shorts/dQw4w9WgXcQ')
    assert duplicate['id'] == row['id'] and row['url'] == URL
    assert row['embed_url'] == 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ'
    assert row['downloaded_at'] is None and row['published_at'] is None
    edited = client.put(f"/api/v2/favorites/{row['id']}", json={"title": "新的标题", "note": "游戏素材"})
    assert edited.status_code == 200
    assert client.get('/api/v2/favorites?q=游戏&source=youtube').json()['total'] == 1
    assert client.get('/api/v2/favorites?q=不存在').json()['total'] == 0
    media = material(client)
    assert client.delete(f"/api/v2/favorites/{row['id']}").status_code == 204
    assert client.get(f"/api/v2/materials/{media['id']}").status_code == 200
    assert client.get(f"/api/v2/favorites/{row['id']}").status_code == 404


@pytest.mark.parametrize('url', ['javascript:alert(1)', 'file:///C:/cookies.json', 'https://user:secret@youtube.com/watch?v=dQw4w9WgXcQ', 'https://youtube.com/playlist?list=test', 'https://example.com:wrong/video'])
def test_unsafe_or_invalid_video_links_are_rejected(client, url):
    assert client.post('/api/v2/favorites', json={'url': url}).status_code == 400
    assert client.get('/api/v2/favorites').json()['total'] == 0


def test_telegram_aliases_and_generic_bookmark_previews(client):
    row = favorite(client, 'https://telegram.me/Example_Channel/16003?foo=1')
    assert favorite(client, 'https://t.me/s/example_channel/16003')['id'] == row['id']
    assert row['source'] == 'telegram' and row['embed_url'] == 'https://t.me/example_channel/16003?embed=1'
    other = favorite(client, 'https://www.bilibili.com/video/BVexample')
    assert other['source'] == 'other' and other['embed_url'] is None
    assert client.get('/api/v2/favorites?source=telegram').json()['total'] == 1


def test_processed_materials_receipts_and_deleted_task_history(client):
    source, processed = material(client, 'source.mp4'), material(client, 'processed.mp4')
    with client.app_store.connect() as conn:
        conn.execute('UPDATE file_records SET source_url=? WHERE id=?', (URL, source['id']))
        conn.execute("UPDATE file_records SET source_url=NULL,parent_file_id=?,material_type='processed' WHERE id=?", (source['id'], processed['id']))
    # Existing materials are detected even when collected after downloading.
    row = favorite(client)
    assert row['downloaded_at'] and row['material_id'] == processed['id']
    task = client.app_store.create('publish', '发布测试', {'material_id': processed['id']}, material_id=processed['id'])
    client.app_store.claim(task)
    client.app_store.update(task, status='unknown', result={'attempted': True})
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['publish_status'] == 'unknown' and shown['published_at'] is None
    client.app_store.update(task, status='succeeded', result={'confirmed': True})
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['published_at'] and shown['publish_task_id'] == task
    assert client.get(f"/api/v2/favorites/{row['id']}/history").json()[0]['id'] == task
    client.app_store.delete(task)
    with client.app_store.connect() as conn:
        conn.execute('DELETE FROM file_records WHERE id IN (?,?)', (source['id'], processed['id']))
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['downloaded_at'] and shown['published_at'] and shown['material_id'] is None
    client.delete(f"/api/v2/favorites/{row['id']}")
    assert favorite(client)['published_at']


def test_success_markers_survive_deletion_without_opening_favorites_first(client):
    media = material(client)
    download = client.app_store.create('download', '下载', {'url': URL, 'publish_jobs': []})
    client.app_store.claim(download)
    client.app_store.finish_download(download, {'materialId': media['id']})
    bookmarked = favorite(client)
    assert bookmarked['material_id'] == media['id']
    publish = client.app_store.create('publish', '发布', {}, parent_id=download, material_id=media['id'])
    client.app_store.claim(publish)
    client.app_store.update(publish, result={'confirmed': True})
    client.app_store.update(publish, status='succeeded')
    client.app_store.delete(publish)
    client.app_store.delete(download)
    row = favorite(client)
    assert row['downloaded_at'] and row['published_at']


def test_later_failure_does_not_hide_unresolved_publication(client):
    row = favorite(client)
    uncertain = client.app_store.create('publish', '待核实', {'url': URL})
    client.app_store.update(uncertain, status='unknown', result={'attempted': True})
    failed = client.app_store.create('publish', '另一条失败', {'url': URL})
    client.app_store.update(failed, status='failed')
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['publish_status'] == 'unknown' and shown['publish_task_id'] == uncertain


def test_failed_download_and_unconfirmed_publish_are_not_success(client):
    row = favorite(client)
    task = client.app_store.create('download', '下载', {'url': URL})
    client.app_store.update(task, status='failed')
    pub = client.app_store.create('publish', '发布', {}, parent_id=task)
    client.app_store.update(pub, status='succeeded', result={})
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['download_status'] == 'failed'
    assert shown['publish_status'] == 'unknown'
    assert shown['downloaded_at'] is None and shown['published_at'] is None
    assert client.get('/api/v2/favorites?status=not_downloaded').json()['total'] == 1
    assert client.get('/api/v2/favorites?status=published').json()['total'] == 0


def test_v4_migration_backs_up_and_preserves_v3_data(tmp_path):
    database = tmp_path / 'database.db'
    with sqlite3.connect(database) as conn:
        conn.executescript("CREATE TABLE keep(id INTEGER PRIMARY KEY,name TEXT); INSERT INTO keep VALUES(17,'保留'); PRAGMA user_version=3;")
    store = Store(database)
    store.migrate()
    store.migrate()
    backups = list(tmp_path.glob('database.pre-v4.*.db'))
    assert len(backups) == 1
    with store.connect() as conn:
        assert conn.execute('SELECT name FROM keep WHERE id=17').fetchone()[0] == '保留'
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 5
    with sqlite3.connect(backups[0]) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 3
