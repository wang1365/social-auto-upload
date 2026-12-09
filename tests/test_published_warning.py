"""Published-link checks require positive receipts and happen before mutations."""
from unittest.mock import patch

import pytest

from tests.test_web import client  # noqa: F401

YOUTUBE = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
TELEGRAM = 'https://t.me/example_channel/16003'


def receipt(client, url=YOUTUBE, confirmed=True):
    task_id = client.app_store.create('publish', '已发布视频', {'url': url})
    client.app_store.update(task_id, status='succeeded' if confirmed else 'unknown',
        result={'confirmed': True} if confirmed else {'attempted': True})
    return task_id


@pytest.mark.parametrize('endpoint,url', [('/downloads', 'https://youtu.be/dQw4w9WgXcQ?si=tracking'),
    ('/youtube/downloads', 'https://youtube.com/shorts/dQw4w9WgXcQ'),
    ('/telegram/downloads', 'https://telegram.me/s/Example_Channel/16003')])
def test_download_warns_before_queueing_all_entries_and_can_continue(client, endpoint, url):
    published = receipt(client, TELEGRAM if 'telegram' in endpoint else YOUTUBE)
    client.app_store.delete(published)
    body = {'url': url, 'preprocess': False}
    if endpoint != '/downloads':
        body['request_key'] = 'published-download-key'
    warned = client.post('/api/v2' + endpoint, json=body)
    assert warned.status_code == 409, warned.text
    assert warned.json()['code'] == 'video_already_published'
    assert warned.json()['published_at']
    assert client.app_store.list() == []
    allowed = client.post('/api/v2' + endpoint, json={**body, 'allow_published': True})
    assert allowed.status_code == 202, allowed.text
    task = client.app_store.get(allowed.json()['id'])
    assert 'allow_published' not in task['payload']
    if endpoint != '/downloads':
        # A transport retry returns the existing task without asking again.
        retried = client.post('/api/v2' + endpoint, json=body)
        assert retried.status_code == 202 and retried.json()['id'] == task['id']


def test_favorite_warns_before_metadata_or_changes_and_override_keeps_history(client):
    receipt(client)
    body = {'url': 'https://youtu.be/dQw4w9WgXcQ'}
    with patch('sau_web.favorites.fetch_favorite_title') as fetch:
        warned = client.post('/api/v2/favorites', json=body)
        assert warned.status_code == 409 and warned.json()['code'] == 'video_already_published'
        fetch.assert_not_called()
    assert client.get('/api/v2/favorites').json()['total'] == 0
    allowed = client.post('/api/v2/favorites', json={**body, 'title': '再次收藏', 'allow_published': True})
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()['published_at']
    repeated = client.post('/api/v2/favorites', json={**body, 'title': '不能覆盖'})
    assert repeated.status_code == 409
    assert client.get('/api/v2/favorites').json()['items'][0]['title'] == '再次收藏'


def test_tabs_filter_before_pagination_and_unconfirmed_receipts_stay_unpublished(client):
    for url, title in [(YOUTUBE, '已发布收藏'), ('https://youtu.be/abcdefghijk', '待核实收藏'),
            (TELEGRAM, '未发布收藏')]:
        assert client.post('/api/v2/favorites', json={'url': url, 'title': title}).status_code == 201
    receipt(client)
    receipt(client, 'https://www.youtube.com/watch?v=abcdefghijk', confirmed=False)
    pending = client.get('/api/v2/favorites?publication=unpublished&page_size=1').json()
    assert pending['total'] == 2 and len(pending['items']) == 1
    published = client.get('/api/v2/favorites?publication=published').json()
    assert published['total'] == 1 and published['items'][0]['title'] == '已发布收藏'
    assert client.get('/api/v2/favorites?publication=published&q=待核实').json()['total'] == 0
    assert client.get('/api/v2/favorites?publication=unpublished&source=telegram').json()['total'] == 1
    assert client.get('/api/v2/favorites?publication=wrong').status_code == 422
    download = client.post('/api/v2/youtube/downloads', json={'url': 'https://youtu.be/abcdefghijk',
        'request_key': 'unconfirmed-download-key'})
    assert download.status_code == 202
