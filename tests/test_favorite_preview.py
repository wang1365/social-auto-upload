"""Authenticated preview contracts with fake credentials and real local media."""
import shutil
from unittest.mock import patch

import pytest

from sau_core import services
from sau_web.favorite_preview import preview_path
from sau_web.worker import Worker
from tests.test_covers import cover_video
from tests.test_web import client

URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'


def favorite(client, url=URL):
    response = client.post('/api/v2/favorites', json={'url': url, 'title': '预览测试'})
    assert response.status_code == 201
    return response.json()


def start(client, row, refresh=False):
    response = client.post(f"/api/v2/favorites/{row['id']}/preview", json={'refresh': refresh})
    assert response.status_code == 202, response.text
    return response.json()['id']


def test_preview_uses_saved_cookie_proxy_and_serves_playable_local_video(client, cover_video):
    _, source = cover_video
    row = favorite(client)
    task_id = start(client, row)
    assert start(client, row) == task_id
    cookie = services.SYSTEM_COOKIE_DIR / 'preview-cookie.txt'
    cookie.parent.mkdir(parents=True, exist_ok=True)
    cookie.write_text('# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tsecret-value\n')
    services.set_system_setting('youtube_cookie_file', cookie.name)
    services.set_system_setting('download_proxy', 'http://127.0.0.1:7890')
    def download(url, directory, stem, **kwargs):
        assert url == URL
        assert kwargs['cookiefile'] == str(cookie)
        assert kwargs['proxy'] == 'http://127.0.0.1:7890'
        assert kwargs['download_subtitles'] is False
        assert '720' in kwargs['format_selector']
        target = directory / (stem + '.mp4')
        shutil.copyfile(source, target)
        kwargs['progress_callback']({'downloaded_bytes': 10, 'total_bytes': 20})
        return target, None
    assert client.app_store.claim(task_id)
    with patch.object(services, 'download_video', side_effect=download) as fetch:
        Worker(client.runtime_home, task_id).run()
    fetch.assert_called_once()
    task = client.app_store.get(task_id)
    assert task['status'] == 'succeeded', task.get('error')
    target = preview_path(client.runtime_home, task)
    assert target.is_file() and services.probe_video(target)['duration'] > 0
    response = client.get(f'/api/v2/favorite-previews/{task_id}/video', headers={'Range': 'bytes=0-31'})
    assert response.status_code == 206 and response.headers['content-type'].startswith('video/mp4')
    assert len(response.content) == 32 and 'secret-value' not in str(task)
    shown = client.get(f"/api/v2/favorites/{row['id']}").json()
    assert shown['downloaded_at'] is None and shown['published_at'] is None and shown['material_id'] is None
    assert client.app_store.list(kind='download') == [] and client.app_store.list(kind='publish') == []
    assert client.get(f"/api/v2/favorites/{row['id']}/history").json() == []
    assert start(client, row) == task_id
    newer = start(client, row, refresh=True)
    assert newer != task_id and target.exists()
    assert start(client, row, refresh=True) == newer
    # Local video endpoints keep the same session and origin protections.
    client.cookies.clear()
    assert client.get(f'/api/v2/favorite-previews/{task_id}/video').status_code == 401


def test_preview_failures_do_not_expose_upstream_credentials_or_mark_downloaded(client):
    row = favorite(client)
    task_id = start(client, row)
    assert client.app_store.claim(task_id)
    with patch('sau_web.favorite_preview.shutil.which', return_value='ffmpeg'), \
         patch.object(services, 'download_video', side_effect=RuntimeError('Cookie: super-secret; signed=https://media.test/private')):
        Worker(client.runtime_home, task_id).run()
    task = client.get(f'/api/v2/tasks/{task_id}').json()
    assert task['status'] == 'failed' and '登录凭据' in task['error']
    assert 'super-secret' not in str(task) and 'media.test/private' not in str(task)
    assert not preview_path(client.runtime_home, task).exists()
    assert client.get(f'/api/v2/favorite-previews/{task_id}/video').status_code == 404
    assert client.get(f"/api/v2/favorites/{row['id']}").json()['downloaded_at'] is None
    assert start(client, row) != task_id


@pytest.mark.parametrize('url', ['https://example.com/video', 'https://t.me/example_channel/16003'])
def test_backend_preview_is_only_for_the_supported_authenticated_source(client, url):
    row = favorite(client, url)
    assert client.post(f"/api/v2/favorites/{row['id']}/preview", json={}).status_code == 400
    assert not client.app_store.list(kind='preview')


def test_preview_endpoint_rejects_unrelated_tasks_and_missing_files(client):
    row = favorite(client)
    task_id = start(client, row)
    assert client.get(f'/api/v2/favorite-previews/{task_id}/video').status_code == 404
    unrelated = client.app_store.create('preview', '其他预览', {'transcode': True})
    assert client.get(f'/api/v2/favorite-previews/{unrelated}/video').status_code == 400
    client.app_store.update(task_id, status='succeeded')
    assert start(client, row) != task_id


def test_conversion_error_is_distinct_from_authentication_failure(client, cover_video):
    row = favorite(client)
    task_id = start(client, row)
    assert client.app_store.claim(task_id)
    with patch.object(services, 'download_video', return_value=(cover_video[1], None)), \
         patch('sau_web.favorite_preview.subprocess.run', side_effect=RuntimeError('private-transcoder-detail')):
        Worker(client.runtime_home, task_id).run()
    task = client.app_store.get(task_id)
    assert task['status'] == 'failed' and '兼容转换失败' in task['error']
    assert 'private-transcoder-detail' not in str(task)
    assert not preview_path(client.runtime_home, task).exists()
