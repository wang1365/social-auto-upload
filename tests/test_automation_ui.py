import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.test_automation import COPIES, finish, get, post
from tests.test_browser_cookie_ui import local_server
from tests.test_web import account, material
from tests.test_web import client as client  # noqa: PLC0414 - shared pytest fixture


def test_provider_selection_and_credential_reset(client, monkeypatch):
    from unittest.mock import Mock
    from sau_web import model_catalog

    lookup = Mock()
    lookup.return_value.status_code = 200
    lookup.return_value.json.return_value = {"data": [{"id": "qwen-a"}, {"id": "qwen-b"}, {"id": "qwen-mt-lite"}]}
    monkeypatch.setattr(model_catalog.requests.Session, "get", lookup)
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(url + "/agent?tab=settings")
            form = page.locator(".settings form")

            def choose(name):
                form.locator(".el-select").click()
                page.get_by_role("option", name=name, exact=True).click()

            choose("阿里云百炼")
            expect(form.get_by_placeholder("填写供应商提供的通用对话模型名称")).to_have_value("qwen-plus")
            password = form.locator('input[type="password"]')
            password.fill("example-secret")
            form.get_by_role("button", name="查询模型").click()
            expect(page.get_by_text("qwen-a", exact=True)).to_be_visible()
            assert lookup.call_args.kwargs["headers"]["Authorization"] == "Bearer example-secret"
            model = form.get_by_placeholder("填写供应商提供的通用对话模型名称")
            model.fill("wen-b")
            expect(page.get_by_text("qwen-a", exact=True)).not_to_be_visible()
            page.get_by_text("qwen-b", exact=True).click()
            expect(model).to_have_value("qwen-b")
            assert not get(client, "/agent/settings")["has_key"]
            choose("火山方舟")
            expect(form.get_by_role("button", name="查询模型")).to_be_visible()
            expect(password).to_have_value("")
            expect(form.get_by_placeholder("填写方舟模型 ID 或 ep- 开头的接入点 ID")).to_have_value("")
            choose("自定义（OpenAI 兼容）")
            form.get_by_placeholder("例如 http://127.0.0.1:11434/v1").fill("http://localhost:11434/v1")
            form.get_by_placeholder("填写供应商提供的通用对话模型名称").fill("local/model:7b")
            with page.expect_request(
                lambda request: request.url.endswith("/agent/settings")
                and request.method == "PUT"
            ) as save_request:
                form.get_by_role("button", name="保存设置").click()
            assert "usage" not in json.loads(save_request.value.post_data)
            expect(page.get_by_text("已保存助手设置")).to_be_visible()
            page.reload()
            expect(form.get_by_placeholder("填写供应商提供的通用对话模型名称")).to_have_value("local/model:7b")
            assert get(client, "/agent/settings")["ready"]
            page.goto(url + "/settings")
            page.get_by_role("button", name="大模型与翻译").click()
            page.locator(".settings-form .el-select").first.click()
            page.get_by_role("option", name="腾讯云 TokenHub", exact=True).click()
            expect(page.get_by_placeholder("https://api.openai.com/v1")).to_have_value(
                "https://tokenhub.tencentmaas.com/v1"
            )
            expect(page.get_by_placeholder("填写服务商提供的模型名称")).to_have_value("hy3")
            page.get_by_placeholder("本地模型无需密钥时可留空").fill("translation-secret")
            page.get_by_role("button", name="查询模型").click()
            page.get_by_role("option", name="qwen-mt-lite", exact=True).click(timeout=5000)
            expect(page.get_by_placeholder("填写服务商提供的模型名称")).to_have_value("qwen-mt-lite")
            assert lookup.call_args.kwargs["headers"]["Authorization"] == "Bearer translation-secret"
            assert get(client, "/agent/settings")["model"] == "local/model:7b"
        finally:
            browser.close()


def test_scan_feedback_and_history_in_browser(client):
    sub = post(client, "/subscriptions", {"url": "https://www.youtube.com/@testing", "topic": "科技"})["id"]
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(url + "/agent")
            page.get_by_role("button", name="频道订阅").click()
            card = page.locator(".card").filter(has_text="@testing")

            def scan():
                with page.expect_response(lambda r: r.url.endswith(f"/subscriptions/{sub}/scan")) as response:
                    card.get_by_role("button", name="立即检查").click()
                expect(card.get_by_text("已排队，等待检查")).to_be_visible()
                return response.value.json()["id"]

            finish(client, scan(), {"cursor": {"videos": ["aaaaaaaaaaa"]}, "items": [], "inspected": 1})
            expect(card.get_by_text("首次检查已记录当前位置", exact=False)).to_be_visible(timeout=15000)
            expect(page.locator(".el-message--success").filter(has_text="首次检查已记录当前位置")).to_be_visible()
            finish(client, scan(), {
                "cursor": {"videos": ["bbbbbbbbbbb"]}, "inspected": 2,
                "items": [{"title": "新视频示例", "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb"}],
            })
            expect(card.get_by_text("新增候选 1 条", exact=False)).to_be_visible(timeout=15000)
            page.reload()
            page.get_by_role("button", name="频道订阅").click()
            card.get_by_role("button", name="检查记录").click()
            dialog = page.get_by_role("dialog", name="检查记录")
            expect(dialog.get_by_text("首次检查已记录当前位置", exact=False)).to_be_visible()
            dialog.get_by_role("button", name="查看视频", exact=False).click()
            expect(dialog.get_by_role("link", name="新视频示例")).to_be_visible()
            expect(dialog.get_by_text("当前等待选题", exact=False)).to_be_visible()
            page.keyboard.press("Escape")
            expect(dialog).not_to_be_visible()
            task = scan()
            client.app_store.update(task, status="failed", error="无法读取频道")
            client.app.state.automation.tick()
            expect(card.get_by_text("检查失败，无法读取频道")).to_be_visible(timeout=15000)
        finally:
            browser.close()


def test_subscription_and_review_in_browser(client):
    user = account(client)
    source = material(client)
    post(client, "/workflows", {"material_id": source["id"], "recipe": {"account_ids": [user["id"]]}})
    finish(client, get(client, "/workflows")[0]["task"], {"copies": COPIES})
    errors = []
    with local_server(client.app) as url, sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "/agent")
            expect(page.get_by_text("今天的运营节奏")).to_be_visible()
            page.get_by_role("button", name="AI 助手", exact=True).click()
            expect(page.get_by_text("今天要处理哪些视频？")).to_be_visible()
            output = Path(".cache/web-qa")
            output.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(output / "agent-chat.png"), animations="disabled")
            page.get_by_role("button", name="新建订阅").click()
            dialog = page.get_by_role("dialog")
            expect(dialog.locator(".el-form-item.is-required")).to_have_count(2)
            dialog.get_by_role("button", name="确认启用").click()
            expect(dialog.get_by_text("请输入 YouTube 频道链接")).to_be_visible()
            expect(dialog.get_by_text("请填写 AI 选题方向")).to_be_visible()
            dialog.get_by_placeholder("https://www.youtube.com/@频道名称").fill(
                "https://www.youtube.com/@testing"
            )
            dialog.get_by_placeholder("描述想要和不想要的内容").fill("技术")
            dialog.get_by_role("button", name="确认启用").click()
            expect(dialog).not_to_be_visible()
            expect(page.get_by_text("https://www.youtube.com/@testing")).to_be_visible()
            page.get_by_role("button", name="成片审核").click()
            expect(page.get_by_placeholder("标题", exact=True)).to_have_value("平台3")
            page.get_by_placeholder("标题", exact=True).fill("手动修订")
            page.get_by_role("button", name="确认发布", exact=True).click()
            expect(page.get_by_text("确认正式发布", exact=True)).to_be_visible()
            assert not client.app_store.list(kind="publish")
            page.get_by_role("button", name="确定", exact=True).click()
            expect(page.get_by_text("暂无待审核成片，处理完成的作品将出现在这里")).to_be_visible()
            assert client.app_store.list(kind="publish")[0]["title"] == "手动修订"
            assert not errors
        finally:
            browser.close()
