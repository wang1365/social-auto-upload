from unittest.mock import Mock, patch

import pytest

from tests.test_web import account, client, material
from sau_core import services
from sau_core.title_translation import recommend_titles
from sau_web.worker import Worker

URL = "https://youtu.be/dQw4w9WgXcQ"


def test_preview_fetches_metadata_without_downloading_and_keeps_original_when_model_missing(client):
    with patch.object(services, "extract_video_metadata", return_value={"title": "A day in Tokyo"}) as extract, \
         patch.object(services, "download_video") as download:
        response = client.post('/api/v2/youtube/title-preview', json={"url": URL})
    assert response.status_code == 200, response.text
    assert response.json()['original'] == 'A day in Tokyo'
    assert response.json()['recommendations'] == []
    assert response.json()['warning']
    assert extract.call_args.args[0] == 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
    download.assert_not_called()
    assert client.app_store.list() == []


@pytest.mark.parametrize("metadata", [{"title": ""}, RuntimeError("sign in required")])
def test_preview_falls_back_to_public_title_without_downloading(client, metadata):
    shorts = "https://www.youtube.com/shorts/S_s0RJ19Ex4"
    title = "Sanchovies Viktor Moment - Clean Moves | League of Legends"
    options = {"side_effect": metadata} if isinstance(metadata, Exception) else {"return_value": metadata}
    with patch.object(services, "extract_video_metadata", **options), \
         patch.object(services, "extract_youtube_public_title", return_value=title) as public_title, \
         patch.object(services, "download_video") as download:
        response = client.post("/api/v2/youtube/title-preview", json={"url": shorts, "optimize": False})
    assert response.status_code == 200, response.text
    assert response.json()["original"] == title
    public_title.assert_called_once_with("https://www.youtube.com/watch?v=S_s0RJ19Ex4", proxy=None)
    download.assert_not_called()
    assert client.app_store.list() == []


def test_preview_warns_when_public_title_hides_inactive_saved_credentials(client):
    cookie = services.SYSTEM_COOKIE_DIR / "saved.txt"
    cookie.parent.mkdir(parents=True, exist_ok=True)
    cookie.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tstale\n", encoding="utf-8")
    services.set_system_setting("youtube_cookie_file", cookie.name)
    with patch.object(services, "extract_video_metadata", side_effect=RuntimeError("sign in to confirm")), \
         patch.object(services, "extract_youtube_public_title", return_value="Public title"):
        response = client.post("/api/v2/youtube/title-preview", json={"url": URL, "optimize": False})
    assert response.status_code == 200, response.text
    assert response.json()["original"] == "Public title"
    assert "登录凭据" in response.json()["warning"]


def test_preview_warns_when_public_title_hides_inactive_saved_credentials(client):
    cookie = services.SYSTEM_COOKIE_DIR / "saved.txt"
    cookie.parent.mkdir(parents=True, exist_ok=True)
    cookie.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tstale\n", encoding="utf-8")
    services.set_system_setting("youtube_cookie_file", cookie.name)
    with patch.object(services, "extract_video_metadata", side_effect=RuntimeError("sign in to confirm")), \
         patch.object(services, "extract_youtube_public_title", return_value="Public title"):
        response = client.post("/api/v2/youtube/title-preview", json={"url": URL, "optimize": False})
    assert response.status_code == 200, response.text
    assert response.json()["original"] == "Public title"
    assert "登录凭据" in response.json()["warning"]


def test_preview_and_assistance_translate_and_offer_titles_without_exposing_provider_errors(client):
    client.put('/api/v2/settings', json={'llm': {'baseUrl': 'https://model.test/v1', 'model': 'test', 'apiKey': 'secret'}})
    with patch.object(services, 'extract_video_metadata', return_value={'title': 'A day in Tokyo'}), \
         patch('sau_core.title_translation.translate_title_to_zh', return_value='东京的一天') as translate, \
         patch('sau_core.title_translation.recommend_titles', return_value=['跟着镜头漫步东京']):
        response = client.post('/api/v2/youtube/title-preview', json={'url': URL})
        assert response.json()['translated'] == '东京的一天'
        assert response.json()['recommendations'] == ['跟着镜头漫步东京']
        translate.assert_called_once_with('A day in Tokyo', strict=True)
        result = client.post('/api/v2/titles/assist', json={'title': 'A day in Tokyo', 'action': 'recommend'})
        assert result.json() == {'titles': ['跟着镜头漫步东京']}
    with patch.object(services, 'extract_video_metadata', side_effect=RuntimeError('secret')), \
         patch.object(services, 'extract_youtube_public_title', side_effect=RuntimeError('secret')):
        response = client.post('/api/v2/youtube/title-preview', json={'url': URL})
        assert response.status_code == 400
        assert 'secret' not in response.text


@pytest.mark.parametrize('url', ['https://example.com/video', 'https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ', 'https://youtube.com/playlist?list=123'])
def test_preview_rejects_nonvideo_urls_before_network(client, url):
    with patch.object(services, 'extract_video_metadata') as extract:
        assert client.post('/api/v2/youtube/title-preview', json={'url': url}).status_code == 400
        extract.assert_not_called()


@pytest.mark.parametrize('preprocess, processing_success', [(False, True), (True, True), (True, False)])
def test_submission_publishes_selected_version_only_after_processing(client, preprocess, processing_success):
    user = account(client)
    source = material(client, 'original.mp4')
    processed = material(client, 'processed.mp4')
    global_config = services.get_video_processing_settings()
    body = {'url': URL, 'request_key': 'pipeline-test-key', 'title': '发布标题', 'account_ids': [user['id']],
            'preprocess': preprocess, 'processing_config': {**global_config, 'speedMin': .85, 'speedMax': .9}}
    response = client.post('/api/v2/youtube/downloads', json=body)
    assert response.status_code == 202, response.text
    task_id = response.json()['id']
    task = client.app_store.get(task_id)
    assert task['payload']['preprocess'] is preprocess
    if preprocess:
        assert task['payload']['processing_config']['speedMin'] == .85
    assert services.get_video_processing_settings() == global_config
    assert client.post('/api/v2/youtube/downloads', json=body).json()['id'] == task_id
    client.app_store.claim(task_id)
    download = Mock()
    download.get_youtube_task.return_value = {'status': 'success', 'materialId': source['id']}
    processing = Mock()
    processing.get_task.return_value = {'status': 'success' if processing_success else 'failed',
        'processedMaterialId': processed['id'] if processing_success else None, 'errorMessage': '模拟处理失败'}
    def execute(*args):
        assert client.app_store.list(kind='publish') == []
        assert client.app_store.get(task_id)['status'] == 'running'
    processing._process_task.side_effect = execute
    with patch.object(services, 'DownloadService', return_value=download), \
         patch.object(services, 'ProcessingService', return_value=processing):
        Worker(client.runtime_home, task_id).download()
    assert download.auto_process is False
    assert download.embed_subtitles is False
    jobs = client.app_store.list(kind='publish')
    if preprocess and not processing_success:
        assert jobs == []
        assert client.app_store.get(task_id)['status'] == 'failed'
    else:
        assert len(jobs) == 1
        assert jobs[0]['material_id'] == (processed['id'] if preprocess else source['id'])
    if preprocess:
        assert processing.create_task.call_args.kwargs['config']['speedMin'] == .85
    else:
        processing.create_task.assert_not_called()


def test_recommendations_parse_validate_and_redact_model_response(client):
    client.put('/api/v2/settings', json={'llm': {'baseUrl': 'https://model.test/v1', 'model': 'test', 'apiKey': 'secret'}})
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': '```json\n["东京的一天", "东京的一天", "跟着镜头去旅行", 42]\n```'}}]}
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.return_value = response
        assert recommend_titles('A day in Tokyo') == ['东京的一天', '跟着镜头去旅行']
        session.return_value.__enter__.return_value.post.side_effect = RuntimeError('secret')
        result = client.post('/api/v2/titles/assist', json={'title': 'Tokyo', 'action': 'recommend'})
        assert result.status_code == 400
        assert 'secret' not in result.text


def test_skipping_preprocessing_keeps_original_even_with_subtitles_and_global_auto_process(client):
    services.save_video_processing_settings({'autoProcess': True})
    service = services.DownloadService()
    service.auto_process = False
    service.embed_subtitles = False
    path = services.VIDEO_DIR / 'original.mp4'
    path.write_bytes(b'original-content')
    subtitle = services.VIDEO_DIR / 'original.srt'
    subtitle.write_text('subtitle', encoding='utf-8')
    with patch.object(services, 'extract_video_metadata', return_value={'title': 'Original'}), \
         patch.object(services, 'translate_title_to_zh', return_value=''), \
         patch.object(services, 'download_video', return_value=(path, subtitle)) as download, \
         patch.object(services, 'embed_subtitle_into_video') as embed, \
         patch.object(services, 'translate_subtitle_file_to_zh') as translate, \
         patch.object(service.processing_service, 'create_task') as process, \
         patch.object(services, 'detect_video_resolution', return_value=''):
        task_id = service.create_youtube_download_task(URL, background=False)
        service._process_youtube_download(task_id, URL, True, None)
    assert service.get_youtube_task(task_id)['status'] == 'success'
    assert service.get_youtube_task(task_id)['downloadSubtitles'] is False
    assert download.call_args.kwargs['download_subtitles'] is False
    embed.assert_not_called()
    translate.assert_not_called()
    process.assert_not_called()
    assert path.read_bytes() == b'original-content'


def test_download_center_snapshots_manual_processing_without_changing_global_settings(client):
    settings = services.get_video_processing_settings()
    response = client.post('/api/v2/downloads', json={'url': URL, 'preprocess': True,
        'processing_config': {**settings, 'cropEnabled': False, 'speedMin': .8, 'speedMax': .9}})
    assert response.status_code == 202, response.text
    payload = client.app_store.get(response.json()['id'])['payload']
    assert payload['processing_config']['cropEnabled'] is False
    assert payload['processing_config']['speedMin'] == .8
    assert services.get_video_processing_settings() == settings
    skipped = client.post('/api/v2/downloads', json={'url': URL, 'preprocess': False})
    assert client.app_store.get(skipped.json()['id'])['payload']['preprocess'] is False
    legacy = client.post('/api/v2/downloads', json={'url': URL})
    assert 'preprocess' not in client.app_store.get(legacy.json()['id'])['payload']
