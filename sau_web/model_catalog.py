"""Read only model IDs from a provider. Never return upstream diagnostics or credentials."""

import re

import requests

from sau_web.agent_models import PRESETS, ModelQuery


def list_models(query: ModelQuery, key: str) -> list[str]:
    base = query.base_url
    if query.provider == "deepseek_harness":
        # The SDK uses the Anthropic-compatible path, the catalog uses the native path.
        base = PRESETS["deepseek"].base_url
    requires_key = query.provider != "custom" or any(base == p.base_url for p in PRESETS.values())
    if requires_key and not key:
        raise ValueError("请先填写该供应商的 API Key，再查询模型")

    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(
                base + "/models",
                headers={"Authorization": "Bearer " + key} if key else {},
                timeout=(5, 15),
                allow_redirects=False,
            )
            if response.status_code in (401, 403):
                raise ValueError("模型列表访问被拒绝，请检查 API Key 和账号权限")
            if response.status_code != 200:
                raise ValueError(f"查询模型失败（HTTP {response.status_code}），请核对 API 地址或手动填写模型")
            payload = response.json()
    except requests.Timeout:
        raise ValueError("查询模型超时，请稍后重试或手动填写") from None
    except (requests.RequestException, UnicodeError):
        raise ValueError("无法读取模型列表，请检查网络和 API 地址，或手动填写模型") from None

    entries = payload.get("data", payload.get("models")) if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("服务未返回兼容的模型列表，请手动填写模型")
    models = set()
    for item in entries:
        name = (item.get("id") or item.get("name")) if isinstance(item, dict) else item
        if not isinstance(name, str) or not re.fullmatch(r"[\w./:@+-]{1,200}", name):
            continue
        if name == key or (len(key) >= 8 and key in name):
            continue
        if query.scope == "agent" and name.lower().startswith("qwen-mt"):
            continue
        models.add(name)
    return sorted(models, key=str.casefold)
