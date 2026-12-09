"""Isolated Logo library and real FFmpeg composition; never publish to a platform."""
import base64
import hashlib
import shutil
import subprocess
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

from myUtils.video_processor import normalize_video_processing_config, probe_video, process_video
from sau_core import services
from sau_core.logos import LogoLibrary
from sau_web.worker import Worker
from tests.test_web import account, client, material  # noqa: F401
from tests.test_covers import cover_video  # noqa: F401


def logo_body():
    pixels = np.zeros((40, 160, 4), np.uint8)
    pixels[:, :80] = [0, 0, 255, 255]
    ok, png = cv2.imencode('.png', pixels)
    assert ok
    return {'name': '测试阿拉斯加牛', 'style': {'text': '阿拉斯加牛'},
        'image': 'data:image/png;base64,' + base64.b64encode(png).decode()}


def logo_config(asset_id, **kwargs):
    return normalize_video_processing_config({'trimEnabled': False, 'speedEnabled': False,
        'cropEnabled': False, 'pinkFilterEnabled': False, 'lightSweep': False,
        'frameDropEnabled': False, 'edgeGuardEnabled': False, 'logoEnabled': True,
        'logoOverlay': {'assetId': asset_id, 'x': 20, 'y': 20, 'width': 50, 'opacity': 100}, **kwargs})


def test_logo_library_default_crud_immutable_versions_and_session(client):
    rows = client.get('/api/v2/logos').json()
    assert len(rows) == 1 and rows[0]['style']['text'] == '阿拉斯加牛'
    created = client.post('/api/v2/logos', json=logo_body())
    assert created.status_code == 201, created.text
    row = created.json()
    assert (row['width'], row['height']) == (160, 40)
    old_url = '/api/v2/logo-images/' + row['asset_id']
    old_image = client.get(old_url).content
    edited = client.put('/api/v2/logos/' + row['id'], json={**logo_body(), 'name': '改名'}).json()
    assert edited['asset_id'] != row['asset_id'] and edited['id'] == row['id']
    assert client.delete('/api/v2/logos/' + row['id']).status_code == 204
    assert all(r['id'] != row['id'] for r in client.get('/api/v2/logos').json())
    assert client.get(old_url).content == old_image
    # Initialization must not bring deleted Logos back or overwrite user edits.
    library = LogoLibrary(client.runtime_home)
    library.remove(rows[0]['id'])
    library.initialize()
    assert library.list() == []
    with pytest.raises(ValueError):
        library.path('../secret')
    client.cookies.clear()
    assert client.get(old_url).status_code == 401
    assert client.post('/api/v2/logos', json=logo_body()).status_code == 401


def test_logo_invalid_image_and_config_never_queue_a_job(client):
    for image in ['not-png', 'data:image/png;base64,aGVsbG8=',
            'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'\0' * 20).decode()]:
        assert client.post('/api/v2/logos', json={**logo_body(), 'image': image}).status_code == 400
    for overlay in [None, {}, {'assetId': '../cookie'},
            {'assetId': 'a' * 32, 'width': 0}, {'assetId': 'a' * 32, 'y': 101},
            {'assetId': 'a' * 32, 'opacity': 'nan'}]:
        with pytest.raises(ValueError):
            normalize_video_processing_config({'logoEnabled': True, 'logoOverlay': overlay})
    source = material(client)
    config = logo_config('a' * 32)
    for endpoint, body in [('/processing', {'material_id': source['id']}),
            ('/processing-previews', {'material_id': source['id']}),
            ('/downloads', {'url': 'https://youtu.be/dQw4w9WgXcQ', 'preprocess': True})]:
        response = client.post('/api/v2' + endpoint, json={**body, 'processing_config': config})
        assert response.status_code == 400, response.text
    assert client.put('/api/v2/settings', json={'videoProcessing': config}).status_code == 400
    assert not client.app_store.list()


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
@pytest.mark.parametrize('size,opacity', [('320x240', 100), ('240x400', 50)])
def test_real_logo_overlay_position_alpha_opacity_duration_and_audio(client, tmp_path, size, opacity):
    row = client.post('/api/v2/logos', json=logo_body()).json()
    source, output = tmp_path / 'original.mp4', tmp_path / 'watermarked.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=blue:s={size}:d=1',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:v', 'libx264', '-c:a', 'aac', str(source)],
        capture_output=True, check=True, timeout=30)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    config = logo_config(row['asset_id'])
    config['logoOverlay']['opacity'] = opacity
    result = process_video(source, output, config, logo_path=LogoLibrary(client.runtime_home).path(row['asset_id']))
    width, height = map(int, size.split('x'))
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(output), '-ss', '0.5', '-frames:v', '1',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'], capture_output=True, check=True, timeout=30).stdout
    frame = np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(float)
    x, y = round(width * .2), round(height * .2)
    red = frame[y+5:y+15, x+5:x+15].mean(axis=(0, 1))
    transparent = frame[y+5:y+15, x+round(width*.4):x+round(width*.4)+10].mean(axis=(0, 1))
    assert red[0] == pytest.approx(255 * opacity / 100, abs=12)
    assert transparent[0] < 12 and transparent[2] > 230
    info = probe_video(output)
    assert (info['width'], info['height'], info['has_audio']) == (width, height, True)
    assert info['duration'] == pytest.approx(1, abs=.15)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    assert result['operations']['logoOverlay'] == config['logoOverlay']


def test_logo_preview_final_processing_and_one_step_publish_snapshot(client, cover_video):
    original, _path = cover_video
    logo = client.get('/api/v2/logos').json()[0]
    config = logo_config(logo['asset_id'])
    request = {'material_id': original['id'], 'processing_config': config}
    first = client.post('/api/v2/processing-previews', json=request).json()['id']
    assert client.post('/api/v2/processing-previews', json=request).json()['id'] == first
    assert client.app_store.claim(first)
    Worker(client.runtime_home, first).run()
    task = client.app_store.get(first)
    assert task['status'] == 'succeeded', task
    assert client.get(f'/api/v2/processing-previews/{first}/video').status_code == 200
    assert len(client.get('/api/v2/materials').json()['items']) == 1
    final = client.post('/api/v2/processing', json=request).json()['id']
    assert client.app_store.claim(final)
    Worker(client.runtime_home, final).run()
    assert client.app_store.get(final)['status'] == 'succeeded'
    user = account(client)
    response = client.post('/api/v2/youtube/downloads', json={'url': 'https://youtu.be/dQw4w9WgXcQ',
        'request_key': 'logo-one-step-key', 'account_ids': [user['id']], 'title': '带 Logo 的视频',
        'preprocess': True, 'processing_config': config})
    assert response.status_code == 202, response.text
    task_id = response.json()['id']
    # Later library edits/deletion must not alter an already queued submission.
    client.put('/api/v2/logos/' + logo['id'], json=logo_body())
    client.delete('/api/v2/logos/' + logo['id'])
    assert client.app_store.get(task_id)['payload']['processing_config']['logoOverlay']['assetId'] == logo['asset_id']
    download = Mock()
    download.get_youtube_task.return_value = {'status': 'success', 'materialId': original['id']}
    assert client.app_store.claim(task_id)
    with patch.object(services, 'DownloadService', return_value=download):
        Worker(client.runtime_home, task_id).run()
    finished = client.app_store.get(task_id)
    assert finished['status'] == 'succeeded', finished
    jobs = client.app_store.list(kind='publish')
    assert len(jobs) == 1 and jobs[0]['status'] == 'queued'
    assert jobs[0]['material_id'] == finished['result']['materialId'] != original['id']
    # No publishing worker is run; only local preparation has been executed.
