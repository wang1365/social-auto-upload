from unittest.mock import Mock, patch

import pytest

from tests.test_web import client
from sau_core import services
from sau_core.title_translation import recommend_titles, translate_title_to_zh


def test_translation_defaults_and_key_is_never_returned(client):
    settings = client.get('/api/v2/settings').json()
    assert settings['translation']['autoTranslateTitle'] is True
    response = client.put('/api/v2/settings', json={
        'llm': {'baseUrl': 'https://example.test/v1', 'model': 'test-model', 'apiKey': 'secret-key'},
        'translation': {'autoTranslateTitle': True},
    })
    assert response.status_code == 200, response.text
    assert 'secret-key' not in response.text
    assert response.json()['llm']['apiKeyConfigured']
    assert 'secret-key' not in client.get('/api/v2/settings').text
    # Saving other settings or a blank password must retain the configured key.
    client.put('/api/v2/settings', json={'llm': {'baseUrl': 'https://example.test/v1', 'model': 'test-model', 'apiKey': ''}})
    assert client.get('/api/v2/settings').json()['llm']['apiKeyConfigured']
    client.put('/api/v2/settings', json={'llm': {'baseUrl': 'https://example.test/v1', 'model': 'test-model', 'clearApiKey': True}})
    assert not client.get('/api/v2/settings').json()['llm']['apiKeyConfigured']


def test_translation_provider_change_drops_previous_key(client):
    configure(client)
    providers = client.get('/api/v2/settings').json()['llmProviders']
    assert len(providers) >= 6 and not any("anthropic" in p["baseUrl"] for p in providers)
    result = client.put('/api/v2/settings', json={'llm': {
        'baseUrl': providers[0]['baseUrl'], 'model': providers[0]['model'],
    }})
    assert result.is_success and not result.json()['llm']['apiKeyConfigured']


def test_unconfigured_translation_keeps_original_without_network(client):
    with patch('sau_core.title_translation.requests.Session') as session:
        assert translate_title_to_zh('A day in Tokyo') == ''
        session.assert_not_called()


def configure(client):
    assert client.put('/api/v2/settings', json={
        'llm': {'baseUrl': 'https://example.test/v1/', 'model': 'test-model', 'apiKey': 'secret-key'},
    }).status_code == 200


def test_llm_translates_mixed_language_titles_and_disabled_does_not_send(client):
    configure(client)
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': '我的旅行：东京的一天'}}]}
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.return_value = response
        assert translate_title_to_zh('我的旅行: A day in Tokyo') == '我的旅行：东京的一天'
        call = session.return_value.__enter__.return_value.post.call_args
        assert call.args[0] == 'https://example.test/v1/chat/completions'
        assert call.kwargs['headers']['Authorization'] == 'Bearer secret-key'
        assert call.kwargs['json']['model'] == 'test-model'
        client.put('/api/v2/settings', json={'translation': {'autoTranslateTitle': False}})
        session.reset_mock()
        assert translate_title_to_zh('A day in Tokyo') == ''
        session.assert_not_called()


@pytest.mark.parametrize('content', ['', 'English only', '<think>hidden</think>'])
def test_bad_model_output_falls_back_without_failing_download(client, content):
    configure(client)
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': content}}]}
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.return_value = response
        assert translate_title_to_zh('A day in Tokyo') == ''


def test_translation_timeout_is_nonfatal_and_test_endpoint_redacts_errors(client):
    configure(client)
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.side_effect = RuntimeError('secret-key')
        assert translate_title_to_zh('A day in Tokyo') == ''
        response = client.post('/api/v2/settings/translation/test')
        assert response.status_code == 400
        assert 'secret-key' not in response.text
    assert client.post('/api/v2/settings/translation/test', headers={'X-SAU-Token': 'wrong'}).status_code == 403


@pytest.mark.parametrize('translated', ['东京的一天', ''])
def test_download_uses_chinese_title_for_filename_and_material(client, translated):
    configure(client)
    services.save_video_processing_settings({'autoProcess': False})
    service = services.DownloadService()
    def download(url, directory, title, **options):
        assert title == (translated or 'A day in Tokyo')
        path = directory / (title + '.mp4')
        path.write_bytes(b'fake-video')
        return path, None
    with patch.object(services, 'extract_video_metadata', return_value={'title': 'A day in Tokyo'}), \
         patch.object(services, 'translate_title_to_zh', return_value=translated), \
         patch.object(services, 'download_video', side_effect=download), \
         patch.object(services, 'detect_video_resolution', return_value='1280x720'):
        task = service.create_youtube_download_task('https://youtu.be/dQw4w9WgXcQ', False, background=False)
        service._process_youtube_download(task, 'https://youtu.be/dQw4w9WgXcQ', False, None)
    result = service.get_youtube_task(task)
    assert result['status'] == 'success'
    assert result['videoTitleZh'] == translated
    material = services.MaterialService().list_materials()[0]
    assert material['video_title'] == 'A day in Tokyo'
    assert material['video_title_zh'] == translated


@pytest.mark.parametrize('model', ['qwen-mt-flash', 'qwen-mt-plus', 'qwen-mt-lite', 'Qwen-MT-Plus'])
def test_qwen_mt_uses_translation_options_single_turn(client, model):
    """百炼 Qwen-MT 只接受一条 user 消息，语种靠 translation_options 传入。"""
    assert client.put('/api/v2/settings', json={
        'llm': {
            'baseUrl': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            'model': model,
            'apiKey': 'secret-key',
        },
    }).status_code == 200
    response = Mock()
    response.json.return_value = {'choices': [{'message': {'content': '东京美好的一天'}}]}
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.return_value = response
        assert translate_title_to_zh('A beautiful day in Tokyo') == '东京美好的一天'
        call = session.return_value.__enter__.return_value.post.call_args
    assert call.args[0] == 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
    payload = call.kwargs['json']
    assert payload['model'] == model
    assert payload['messages'] == [{'role': 'user', 'content': 'A beautiful day in Tokyo'}]
    assert payload['translation_options'] == {'source_lang': 'auto', 'target_lang': 'Chinese'}
    # 翻译模型不接受 system 消息和采样参数，避免被拒绝或被忽略。
    assert 'max_tokens' not in payload and 'temperature' not in payload


def test_qwen_mt_failure_points_at_the_compatible_endpoint(client):
    assert client.put('/api/v2/settings', json={
        'llm': {'baseUrl': 'https://api.openai.com/v1', 'model': 'qwen-mt-flash', 'apiKey': 'secret-key'},
    }).status_code == 200
    with patch('sau_core.title_translation.requests.Session') as session:
        session.return_value.__enter__.return_value.post.side_effect = RuntimeError('boom')
        response = client.post('/api/v2/settings/translation/test')
    assert response.status_code == 400
    assert 'compatible-mode' in response.json()['message']


def test_recommend_titles_rejects_translation_only_model(client):
    assert client.put('/api/v2/settings', json={
        'llm': {
            'baseUrl': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            'model': 'qwen-mt-flash',
            'apiKey': 'secret-key',
        },
    }).status_code == 200
    with patch('sau_core.title_translation.requests.Session') as session:
        with pytest.raises(ValueError, match='翻译专用模型'):
            recommend_titles('A beautiful day in Tokyo')
        session.assert_not_called()
