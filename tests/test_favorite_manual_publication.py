"""Manual mobile publication is durable without inventing a platform receipt."""
import sqlite3

from sau_web.store import Store
from tests.test_web import client  # noqa: F401
from tests.test_favorites import favorite, URL
from tests.test_published_warning import receipt


def test_manual_publication_moves_tabs_warns_and_can_be_undone(client):
    row = favorite(client)
    endpoint = f"/api/v2/favorites/{row['id']}/publication"
    marked = client.put(endpoint, json={'published': True})
    assert marked.status_code == 200, marked.text
    shown = marked.json()
    assert shown['published_at'] == shown['manual_published_at']
    assert shown['platform_published_at'] is None and shown['publish_status'] is None
    assert shown['downloaded_at'] is None
    assert client.put(endpoint, json={'published': True}).json()['manual_published_at'] == shown['manual_published_at']
    assert client.get('/api/v2/favorites?publication=unpublished').json()['total'] == 0
    assert client.get('/api/v2/favorites?publication=published').json()['total'] == 1
    assert client.post('/api/v2/downloads', json={'url': URL}).status_code == 409
    assert client.post('/api/v2/favorites', json={'url': URL, 'title': '重复'}).status_code == 409
    assert client.get(f"/api/v2/favorites/{row['id']}/history").json() == []
    assert client.app_store.list() == []
    cleared = client.put(endpoint, json={'published': False}).json()
    assert cleared['manual_published_at'] is None and cleared['published_at'] is None
    assert client.get('/api/v2/favorites?publication=unpublished').json()['total'] == 1
    assert client.get('/api/v2/favorites?publication=published').json()['total'] == 0
    assert client.post('/api/v2/favorites', json={'url': URL}).status_code == 201


def test_manual_mark_survives_recollection_and_undo_never_erases_platform_history(client):
    row = favorite(client)
    client.put(f"/api/v2/favorites/{row['id']}/publication", json={'published': True})
    client.delete(f"/api/v2/favorites/{row['id']}")
    recollected = favorite(client)
    assert recollected['manual_published_at']
    endpoint = f"/api/v2/favorites/{recollected['id']}/publication"
    receipt_id = receipt(client)
    client.app_store.delete(receipt_id)
    shown = client.get(f"/api/v2/favorites/{recollected['id']}").json()
    assert shown['platform_published_at'] and shown['manual_published_at']
    cleared = client.put(endpoint, json={'published': False}).json()
    assert cleared['manual_published_at'] is None
    assert cleared['published_at'] == shown['platform_published_at'] == cleared['platform_published_at']
    assert client.get('/api/v2/favorites?publication=published').json()['total'] == 1
    assert client.post('/api/v2/downloads', json={'url': URL}).status_code == 409


def test_manual_publication_does_not_change_uncertain_tasks_and_requires_session(client):
    row = favorite(client)
    task_id = receipt(client, confirmed=False)
    before = client.app_store.get(task_id)
    endpoint = f"/api/v2/favorites/{row['id']}/publication"
    assert client.put(endpoint, json={'published': True}).status_code == 200
    assert client.app_store.get(task_id) == before
    assert client.put('/api/v2/favorites/9999/publication', json={'published': True}).status_code == 404
    assert client.put(endpoint, json={}).status_code == 422
    client.headers.pop('X-SAU-Token')
    assert client.put(endpoint, json={'published': False}).status_code == 403
    client.cookies.clear()
    assert client.put(endpoint, json={'published': False}).status_code == 401


def test_v6_migration_backs_up_v5_and_keeps_confirmed_history(tmp_path):
    store = Store(tmp_path / 'database.db')
    store.migrate()
    with store.connect() as conn:
        conn.execute("INSERT INTO video_favorites(id,url,source,title,note,created_at,updated_at) VALUES(42,?,'youtube','原标题','备注','t','t')", (URL,))
        conn.execute("INSERT INTO video_link_history(url,downloaded_at,published_at) VALUES(?,'download','platform-confirmed')", (URL,))
        conn.executescript('ALTER TABLE video_link_history DROP COLUMN manual_published_at; PRAGMA user_version=5;')
    store.migrate()
    store.migrate()
    backups = list(tmp_path.glob('database.pre-v6.*.db'))
    assert len(backups) == 1
    with store.connect() as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 6
        assert conn.execute('SELECT title FROM video_favorites WHERE id=42').fetchone()[0] == '原标题'
        history = conn.execute('SELECT * FROM video_link_history WHERE url=?', (URL,)).fetchone()
        assert history['published_at'] == 'platform-confirmed' and history['downloaded_at'] == 'download'
        assert history['manual_published_at'] is None
    with sqlite3.connect(backups[0]) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 5
        assert 'manual_published_at' not in [r[1] for r in conn.execute('PRAGMA table_info(video_link_history)')]
        assert conn.execute('SELECT published_at FROM video_link_history').fetchone()[0] == 'platform-confirmed'
