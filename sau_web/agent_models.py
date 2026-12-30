"""Typed inputs at both the HTTP and untrusted model boundary."""

from __future__ import annotations

import re
from typing import Literal, NamedTuple
from urllib.parse import unquote, urlsplit

from pydantic import Field, field_validator, model_validator

from sau_web.favorites import video_link
from sau_web.schemas import AudioEdit, Input


def channel_url(value):
    parsed = urlsplit(value.strip())
    path = unquote(parsed.path).rstrip("/")
    path = re.sub(r"/(videos|shorts|featured)$", "", path)
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() not in {"www.youtube.com", "youtube.com"}
        or not re.fullmatch(r"/(@[\w.\-·]{1,80}|channel/UC[\w-]{22})", path)
    ):
        raise ValueError("请使用 YouTube 频道的 https://www.youtube.com/@名称 或 /channel/UC… 链接")
    return "https://www.youtube.com" + path


class Preset(NamedTuple):
    name: str
    base_url: str
    model: str


Provider = Literal["bailian", "tencent", "volcengine", "deepseek", "openai", "custom", "deepseek_harness"]
PRESETS: dict[Provider, Preset] = {
    "bailian": Preset("阿里云百炼", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "tencent": Preset("腾讯云 TokenHub", "https://tokenhub.tencentmaas.com/v1", "hy3"),
    "volcengine": Preset("火山方舟", "https://ark.cn-beijing.volces.com/api/v3", ""),
    "deepseek": Preset("DeepSeek", "https://api.deepseek.com", "deepseek-flash"),
    "openai": Preset("OpenAI", "https://api.openai.com/v1", "gpt-5.4-mini"),
    "custom": Preset("自定义（OpenAI 兼容）", "", ""),
    "deepseek_harness": Preset("DeepSeek Harness（可选 SDK）", "https://api.deepseek.com/anthropic", "deepseek-flash"),
}


def model_base_url(provider: Provider, address: str) -> str:
    preset = PRESETS[provider]
    base = (address or preset.base_url).rstrip("/").removesuffix("/chat/completions")
    if provider == "deepseek_harness" and base != preset.base_url:
        raise ValueError("Harness 使用官方接口")
    url = urlsplit(base)
    if (
        url.scheme not in ("https", "http") or not url.hostname or url.port == 0
        or url.username is not None or url.password is not None
        or re.search(r"[\s\\?#\x00-\x1f]", base)
    ):
        raise ValueError("请填写不含凭据和查询参数的 API 地址")
    return base


class ModelQuery(Input):
    scope: Literal["agent", "translation"]
    provider: Provider = "custom"
    base_url: str = Field("", max_length=2000)
    api_key: str = Field("", max_length=4096, repr=False)
    clear_key: bool = False

    @model_validator(mode="after")
    def normalize(self):
        if self.scope == "translation" and self.provider != "custom":
            raise ValueError("翻译配置请使用实际 API 地址")
        self.base_url = model_base_url(self.provider, self.base_url)
        return self


class ModelProfile(Input):
    provider: Provider = "deepseek"
    base_url: str = Field("", max_length=1024)
    model: str = Field("", max_length=200, pattern=r"^[\w./:@+-]*$")
    api_key: str = Field("", max_length=4096, repr=False)

    @model_validator(mode="after")
    def normalize(self):
        preset = PRESETS[self.provider]
        self.model = self.model or preset.model
        self.base_url = model_base_url(self.provider, self.base_url)
        if not self.model or self.model.lower().startswith("qwen-mt"):
            raise ValueError("请填写通用对话模型或接入点 ID")
        return self


class Settings(ModelProfile):
    clear_key: bool = False
    preferences: str = Field("", max_length=2000)
    daily_calls: int = Field(100, ge=1, le=5000)
    daily_publish_limit: int = Field(2, ge=1, le=3)
    reserve_mb: int = Field(1024, ge=100, le=1000000)
    simulation: bool = True
    schedule_enabled: bool = True
    schedule_times: list[str] = Field(default_factory=lambda: ["07:30", "17:30"], min_length=1, max_length=8)

    @field_validator("schedule_times")
    @classmethod
    def valid_schedule_times(cls, values):
        for value in values:
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
                raise ValueError("排程时间必须使用 HH:MM 格式")
        return list(dict.fromkeys(values))


class Recipe(Input):
    detect: bool = False
    logo_id: str = Field("", pattern=r"^([0-9a-f]{32})?$")
    logo_x: float = Field(3, ge=0, le=100)
    logo_y: float = Field(3, ge=0, le=100)
    logo_width: float = Field(18, ge=2, le=100)
    logo_opacity: float = Field(85, ge=0, le=100)
    use_defaults: bool = False
    audio_edit: AudioEdit | None = None
    account_ids: list[int] = Field(default_factory=list, max_length=100)
    instructions: str = Field("", max_length=1000)


class Template(Input):
    name: str = Field(min_length=1, max_length=80)
    recipe: Recipe


class Subscription(Input):
    url: str = Field(max_length=300)
    topic: str = Field(min_length=1, max_length=1000)
    interval: int = Field(30, ge=5, le=10080)
    daily_limit: int = Field(5, ge=1, le=100)
    min_seconds: int = Field(0, ge=0, le=86400)
    max_seconds: int = Field(600, ge=1, le=86400)
    threshold: int = Field(80, ge=60, le=100)
    feed: Literal["both", "videos", "shorts"] = "both"
    exclude: str = Field("", max_length=500)
    recipe: Recipe = Field(default_factory=Recipe)

    @field_validator("url")
    @classmethod
    def channel(cls, value):
        return channel_url(value)

    @model_validator(mode="after")
    def check_duration(self):
        if self.min_seconds > self.max_seconds:
            raise ValueError("最小时长不能大于最大时长")
        return self


class Start(Input):
    url: str = Field("", max_length=2000)
    material_id: int | None = Field(None, gt=0)
    recipe: Recipe = Field(default_factory=Recipe)

    @model_validator(mode="after")
    def source(self):
        if bool(self.url) == bool(self.material_id):
            raise ValueError("请选择一条素材或输入单条视频链接")
        if self.url:
            url, kind, _ = video_link(self.url)
            if kind not in {"youtube", "telegram"}:
                raise ValueError("仅支持 YouTube 或 Telegram 单条视频链接")
            self.url = url
        return self


class Chat(Input):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field("", pattern="^([a-f0-9]{32})?$")
    material_ids: list[int] = Field(default_factory=list, max_length=30)


class Lookup(Input):
    tool: Literal["search_materials", "get_task_status", "list_candidates", "get_publish_results"]
    query: str = Field("", max_length=120)


class Decision(Input):
    message: str = Field(min_length=1, max_length=2500)
    lookups: list[Lookup] = Field(default_factory=list, max_length=4)
    subscription: Subscription | None = None
    prepare: list[Start] = Field(default_factory=list, max_length=30)
    scan: list[int] = Field(default_factory=list, max_length=20)


class Rating(Input):
    score: int = Field(ge=0, le=100)
    reason: str = Field(min_length=1, max_length=350)


class AccountAutomation(Input):
    enabled: bool = False


class Copy(Input):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    cover_id: str | None = Field(None, pattern="^[a-f0-9]{32}$")


class Review(Input):
    id: int
    version: int
    material_id: int
    account_ids: list[int] = Field(min_length=1, max_length=100)
    copies: dict[str, Copy]


class Approve(Input):
    items: list[Review] = Field(min_length=1, max_length=100)


class Correction(Input):
    version: int
    regions: list[dict[str, float]] = Field(max_length=8)
    recipe: Recipe | None = None


class Detect(Input):
    material_id: int = Field(gt=0)
