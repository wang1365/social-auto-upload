"""Isolated provider and credential tests, with no upstream requests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sau_web import agent_harness, model_catalog
from tests.test_automation import API, COPIES, get, post, work
from tests.test_web import client as client  # noqa: PLC0414


def save(client, **config):
    result = client.put(API + "/agent/settings", json=config)
    assert result.is_success, result.text
    assert "secret" not in result.text and "api_key" not in result.text
    return result.json()


@pytest.fixture
def catalog(monkeypatch):
    from unittest.mock import Mock

    request = Mock()
    request.return_value.status_code = 200
    request.return_value.json.return_value = {
        "data": [{"id": "z-model"}, {"id": "org/chat:7b"}, {"id": "qwen-mt-plus"},
                 {"id": "z-model"}, {}, {"id": "bad\nname"}, {"id": "agent-secret"}]
    }
    monkeypatch.setattr(model_catalog.requests.Session, "get", request)
    return request


def test_query_inactive_profile_without_saving_or_charging(client, catalog):
    save(client, provider="bailian", api_key="agent-secret")
    save(client, provider="openai", api_key="other-secret")
    before = get(client, "/agent/settings")
    query = {"scope": "agent", "provider": "bailian"}
    assert post(client, "/settings/models", query) == ["org/chat:7b", "z-model"]
    assert catalog.call_args.args == ("https://dashscope.aliyuncs.com/compatible-mode/v1/models",)
    assert catalog.call_args.kwargs["headers"]["Authorization"] == "Bearer agent-secret"
    assert not catalog.call_args.kwargs["allow_redirects"]
    post(client, "/settings/models", {**query, "api_key": "draft-key"})
    assert catalog.call_args.kwargs["headers"]["Authorization"] == "Bearer draft-key"
    for changes in ({"base_url": "https://example.org/v1"}, {"clear_key": True}, {"provider": "tencent"}):
        assert client.post(API + "/settings/models", json={**query, **changes}).status_code == 400
    assert catalog.call_count == 2
    assert get(client, "/agent/settings") == before


def test_translation_and_agent_use_separate_credentials(client, catalog):
    base = "https://example.test/v1"
    save(client, provider="custom", base_url=base, model="local", api_key="agent-secret")
    assert client.put(API + "/settings", json={
        "llm": {"baseUrl": base, "apiKey": "translation-secret", "model": "example"}
    }).is_success
    query = {"scope": "translation", "base_url": base + "/"}
    assert "qwen-mt-plus" in post(client, "/settings/models", query)
    assert catalog.call_args.kwargs["headers"]["Authorization"] == "Bearer translation-secret"
    post(client, "/settings/models", {**query, "clear_key": True})
    assert not catalog.call_args.kwargs["headers"]
    post(client, "/settings/models", {**query, "base_url": "http://localhost:11434/v1"})
    assert not catalog.call_args.kwargs["headers"]
    post(client, "/settings/models", {**query, "scope": "agent"})
    assert catalog.call_args.kwargs["headers"]["Authorization"] == "Bearer agent-secret"


@pytest.mark.parametrize("provider,base", [
    ("volcengine", "https://ark.cn-beijing.volces.com/api/v3"),
    ("tencent", "https://tokenhub.tencentmaas.com/v1"),
    ("deepseek_harness", "https://api.deepseek.com"),
    ("deepseek", "https://api.deepseek.com"),
    ("openai", "https://api.openai.com/v1"),
])
def test_query_preset_before_model_selected(client, catalog, provider, base):
    post(client, "/settings/models", {"scope": "agent", "provider": provider, "api_key": "fake"})
    assert catalog.call_args.args == (base + "/models",)


def test_catalog_errors_and_keyless_local_model(client, catalog):
    query = {"scope": "agent", "base_url": "http://localhost:11434/v1/chat/completions"}
    catalog.return_value.json.return_value = {"models": [{"name": "local:7b"}]}
    assert post(client, "/settings/models", query) == ["local:7b"]
    assert catalog.call_args.args == ("http://localhost:11434/v1/models",)
    assert not catalog.call_args.kwargs["headers"]
    catalog.return_value.json.return_value = {"error": "secret"}
    for status in (200, 302, 401, 404, 500):
        catalog.return_value.status_code = status
        result = client.post(API + "/settings/models", json=query)
        assert result.status_code == 400 and "secret" not in result.text
    catalog.side_effect = model_catalog.requests.Timeout("secret")
    result = client.post(API + "/settings/models", json=query)
    assert result.status_code == 400 and "secret" not in result.text


def test_existing_harness_profile_and_key_isolation(client, monkeypatch):
    monkeypatch.setattr(agent_harness, "installed", lambda: False)
    with client.app_store.connect() as c:
        c.execute("INSERT INTO agent_preferences VALUES(1,?)", ('{"api_key":"old-secret","model":"deepseek-flash"}',))
    config = get(client, "/agent/settings")
    assert config["provider"] == "deepseek_harness" and not config["ready"]
    assert config["has_key"] and "secret" not in str(config)
    assert not client.post(API + "/agent/test").is_success
    assert not save(client, provider="deepseek")["has_key"]
    assert save(client, provider="bailian", api_key="new-secret")["ready"]
    assert not save(client, provider="openai")["has_key"]
    assert save(client, provider="bailian", model="qwen-plus")["has_key"]
    with client.app_store.connect() as c:
        assert agent_harness.settings(c).api_key == "new-secret"
    assert not save(client, provider="bailian", base_url="https://example.org/v1")["has_key"]
    assert save(client, provider="deepseek_harness")["has_key"]
    assert not save(client, provider="deepseek_harness", clear_key=True)["has_key"]


@pytest.mark.parametrize("address", [
    "file:///v1", "https://secret@example.com", "https://example.org/v1?key=secret",
    "https://example.com/#secret", "https://example.com:99999", "https://ex ample.org/v1",
])
def test_bad_address_does_not_echo_credentials(client, address):
    result = client.put(API + "/agent/settings", json={"base_url": address, "api_key": "secret"})
    assert result.status_code == 422 and "secret" not in result.text


def test_compatible_providers_use_chat_completions_without_sdk(client, monkeypatch):
    monkeypatch.setattr(agent_harness, "installed", lambda: False)
    calls = []
    replies = []

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            calls.append((self.path, self.headers.get("Authorization"), body))
            status, value = replies.pop(0)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            content = "<think>ignore</think>\n```json\n" + json.dumps(value) + "\n```"
            self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1"
            for provider in ("bailian", "tencent", "volcengine", "deepseek", "openai", "custom"):
                model = {"volcengine": "ep-123456", "custom": "local/chat:8b"}.get(provider, "")
                key = "" if provider == "custom" else provider + "-secret"
                saved = save(client, provider=provider, base_url=url + "/chat/completions/", model=model, api_key=key)
                assert saved["ready"] and saved["base_url"] == url
                replies.append((200, {"message": "连接成功"}))
                task = post(client, "/agent/test")
                assert work(client, task["id"])["message"] == "连接成功"
                path, auth, body = calls[-1]
                assert path == "/v1/chat/completions"
                assert auth == ("Bearer " + key if key else None)
                assert body["model"] == saved["model"] and "secret" not in str(body)
                assert [m["role"] for m in body["messages"]] == ["system", "user"]
                assert not body.get("tools")
            replies.extend([(200, {"score": 81, "reason": "匹配"}), (200, COPIES),
                            (200, {"score": 120}), (401, "secret")])

            def ask(purpose):
                return agent_harness.ask(client.runtime_home, client.app_store, purpose, {})

            assert ask("score")["score"] == 81
            assert ask("copy")["3"]["title"] == "平台3"
            with pytest.raises(ValueError, match="格式"):
                ask("score")
            with pytest.raises(ValueError, match="401") as error:
                ask("chat")
            assert "secret" not in str(error.value)
            assert get(client, "/agent/settings")["used"] == 10
        finally:
            server.shutdown()
