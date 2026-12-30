"""Tag management and automatic title metadata use isolated data/mock providers."""
import sqlite3
from unittest.mock import patch

import pytest

from sau_core import services
from sau_web.store import Store
from tests.test_web import client

URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'


def tag(client, name):
    response = client.post('/api/v2/favorite-tags', json={'name': name})
    assert response.status_code == 201, response.text
    return response.json()


def test_tag_management_counts_filters_and_legacy_edits(client):
    game, pending = tag(client, '游戏'), tag(client, '待剪辑')
    row = client.post('/api/v2/favorites', json={'url': URL, 'title': '手写标题', 'tag_ids': [game['id'], game['id']]}).json()
    assert row['tags'] == [{'id': game['id'], 'name': '游戏'}]
    assert next(t for t in client.get('/api/v2/favorite-tags').json() if t['id'] == game['id'])['count'] == 1
    # Recollecting the same URL adds tags rather than replacing existing ones.
    again = client.post('/api/v2/favorites', json={'url': URL, 'title': '不覆盖原来的标题', 'tag_ids': [pending['id']]}).json()
    assert again['id'] == row['id'] and again['title'] == '手写标题'
    assert {t['id'] for t in again['tags']} == {game['id'], pending['id']}
    assert client.get(f"/api/v2/favorites?tag_id={game['id']}").json()['total'] == 1
    assert client.get('/api/v2/favorites?tag_id=0').json()['total'] == 0
    assert client.put(f"/api/v2/favorite-tags/{game['id']}", json={'name': '游戏剪辑'}).status_code == 200
    assert client.get('/api/v2/favorites?q=游戏剪辑').json()['total'] == 1
    assert client.put(f"/api/v2/favorite-tags/{game['id']}", json={'name': '待剪辑'}).status_code == 409
    assert client.put(f"/api/v2/favorites/{row['id']}", json={'title': '旧客户端修改'}).json()['tags']
    assert client.delete(f"/api/v2/favorite-tags/{game['id']}").status_code == 204
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['title'] == '旧客户端修改' and shown['tags'] == [{'id': pending['id'], 'name': '待剪辑'}]
    assert client.put(f"/api/v2/favorites/{row['id']}", json={'title': shown['title'], 'tag_ids': []}).json()['tags'] == []
    assert client.get('/api/v2/favorites?tag_id=0').json()['total'] == 1
    assert all(t['count'] == 0 for t in client.get('/api/v2/favorite-tags').json())


def test_tags_are_case_insensitive_and_missing_tags_rollback_favorite_creation(client):
    first = tag(client, 'Games')
    assert tag(client, '  games  ')['id'] == first['id']
    assert client.post('/api/v2/favorite-tags', json={'name': '  '}).status_code == 422
    assert client.post('/api/v2/favorite-tags', json={'name': 'x' * 31}).status_code == 422
    bad = client.post('/api/v2/favorites', json={'url': URL, 'title': '测试', 'tag_ids': [999]})
    assert bad.status_code == 400 and client.get('/api/v2/favorites').json()['total'] == 0
    row = client.post('/api/v2/favorites', json={'url': URL, 'title': '测试', 'tag_ids': [first['id']]}).json()
    client.delete(f"/api/v2/favorites/{row['id']}")
    assert client.get('/api/v2/favorite-tags').json()[0]['count'] == 0


def test_tag_counts_follow_publication_filter(client):
    tagged = tag(client, '按发布状态')
    first = client.post('/api/v2/favorites', json={
        'url': URL,
        'title': '未发布视频',
        'tag_ids': [tagged['id']],
    }).json()
    second = client.post('/api/v2/favorites', json={
        'url': 'https://youtu.be/abcdefghijk',
        'title': '已发布视频',
        'tag_ids': [tagged['id']],
    }).json()
    client.put(f"/api/v2/favorites/{second['id']}/publication", json={'published': True})

    def count(publication):
        rows = client.get(f'/api/v2/favorite-tags?publication={publication}').json()
        return next(row['count'] for row in rows if row['id'] == tagged['id'])

    assert count('all') == 2
    assert count('unpublished') == 1
    assert count('published') == 1
    assert client.get(f"/api/v2/favorites?tag_id={tagged['id']}&publication=unpublished").json()['items'][0]['id'] == first['id']


@pytest.mark.parametrize('source,url', [('youtube', URL), ('telegram', 'https://t.me/example_channel/16003')])
def test_automatic_fetch_translate_and_store_both_titles(client, source, url):
    extractor = 'extract_video_metadata' if source == 'youtube' else 'extract_telegram_metadata'
    with patch.object(services, extractor, return_value={'title': 'A great game'}) as extract, \
         patch('sau_core.title_translation.translate_title_to_zh', return_value='一场精彩的游戏') as translate:
        preview = client.post('/api/v2/favorites/title-preview', json={'url': url})
        assert preview.status_code == 200, preview.text
        assert preview.json() == {'original_title': 'A great game', 'translated_title': '一场精彩的游戏', 'title_warning': ''}
        translate.assert_called_once_with('A great game', strict=True)
        created = client.post('/api/v2/favorites', json={'url': url})
        assert created.status_code == 201, created.text
        row = created.json()
        assert row['title'] == row['translated_title'] == '一场精彩的游戏' and row['original_title'] == 'A great game'
        assert client.get('/api/v2/favorites?q=great').json()['total'] == 1
        assert extract.call_count == 2


def test_prefetched_metadata_preserves_custom_title_and_is_not_fetched_again(client):
    with patch('sau_web.favorites.fetch_favorite_title') as fetch:
        row = client.post('/api/v2/favorites', json={'url': URL, 'title': '我手写的标题',
            'original_title': 'Original', 'translated_title': '译文', 'auto_fetch': False}).json()
        fetch.assert_not_called()
    assert row['title'] == '我手写的标题' and row['original_title'] == 'Original' and row['translated_title'] == '译文'
    # A legacy editor doesn't erase stored source metadata.
    edited = client.put(f"/api/v2/favorites/{row['id']}", json={'title': '再修改'}).json()
    assert edited['original_title'] == 'Original' and edited['translated_title'] == '译文'


def test_metadata_failures_are_actionable_and_do_not_leak_provider_errors(client):
    with patch.object(services, 'extract_video_metadata', side_effect=RuntimeError('provider-secret')):
        row = client.post('/api/v2/favorites', json={'url': URL}).json()
    assert row['title_warning'] and 'provider-secret' not in str(row)
    with patch.object(services, 'extract_video_metadata', return_value={'title': 'Original'}), \
         patch('sau_core.title_translation.translate_title_to_zh', side_effect=ValueError('provider-secret')):
        result = client.post('/api/v2/favorites/title-preview', json={'url': URL}).json()
    assert result['original_title'] == 'Original' and result['title_warning'] and not result['translated_title']
    assert 'provider-secret' not in str(result)
    with patch.object(services, 'extract_video_metadata') as extract:
        result = client.post('/api/v2/favorites/title-preview', json={'url': 'https://example.com/video'}).json()
        assert result['title_warning']
        extract.assert_not_called()


def test_v5_migration_keeps_favorites_and_backs_up_existing_v4_data(tmp_path):
    database = tmp_path / 'database.db'
    store = Store(database)
    store.migrate()
    # Build a real v4 schema for this upgrade, without touching user data.
    with store.connect() as conn:
        conn.executescript("""DROP TABLE favorite_tag_links; DROP TABLE favorite_tags;
            ALTER TABLE video_favorites DROP COLUMN original_title;
            ALTER TABLE video_favorites DROP COLUMN translated_title;
            ALTER TABLE video_favorites DROP COLUMN title_warning;
            ALTER TABLE video_link_history DROP COLUMN manual_published_at;
            PRAGMA user_version=4;""")
        conn.execute("INSERT INTO video_favorites(id,url,source,title,note,created_at,updated_at) VALUES(42,?,'youtube','保留标题','保留备注','t','t')", (URL,))
    store.migrate()
    store.migrate()
    backups = list(tmp_path.glob('database.pre-v5.*.db'))
    assert len(backups) == 1
    with store.connect() as conn:
        row = conn.execute('SELECT * FROM video_favorites WHERE id=42').fetchone()
        assert row['title'] == '保留标题' and row['note'] == '保留备注' and row['original_title'] == ''
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 8
    with sqlite3.connect(backups[0]) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 4
        assert conn.execute('SELECT title FROM video_favorites WHERE id=42').fetchone()[0] == '保留标题'
