from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Kind = Literal["publish", "download", "processing", "login", "check", "preview", "audio_import", "agent"]
Status = Literal[
    "queued", "running", "succeeded", "failed", "cancelled", "interrupted", "unknown"
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountInput(Input):
    platform: Literal[1, 2, 3, 4]
    name: str = Field(min_length=1, max_length=80)


class AccountTagsInput(Input):
    """账号关联的主题标签：勾选账号时自动带入发布话题。"""

    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("tags")
    @classmethod
    def clean(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in tags:
            tag = raw.strip().lstrip("#＃").strip()
            if not tag:
                continue
            if len(tag) > 40:
                raise ValueError("单个话题不能超过 40 个字符")
            if tag not in cleaned:
                cleaned.append(tag)
        return cleaned


class LoginInput(Input):
    headed: bool = False


class LogoStyle(Input):
    text: str = Field(default='阿拉斯加牛', min_length=1, max_length=24)
    template: Literal['alpine', 'badge', 'minimal'] = 'alpine'
    foreground: str = Field(default='#FFFFFF', pattern=r'^#[0-9a-fA-F]{6}$')
    accent: str = Field(default='#67E8F9', pattern=r'^#[0-9a-fA-F]{6}$')
    background: str = Field(default='#123047', pattern=r'^#[0-9a-fA-F]{6}$')
    backgroundEnabled: bool = False


class LogoInput(Input):
    name: str = Field(min_length=1, max_length=80)
    style: LogoStyle
    image: str = Field(max_length=2_800_000)


class Logo(BaseModel):
    id: str
    name: str
    style: LogoStyle
    asset_id: str
    width: int
    height: int
    created_at: str
    updated_at: str


class AudioEdit(Input):
    audio_id: int = Field(gt=0)
    mode: Literal["mix", "replace"] = "mix"
    original_volume: float = Field(default=100, ge=0, le=100, allow_inf_nan=False)
    music_volume: float = Field(default=20, ge=0, le=100, allow_inf_nan=False)
    start: float = Field(default=0, ge=0, allow_inf_nan=False)
    loop: bool = True
    fade_in: float = Field(default=1, ge=0, le=5, allow_inf_nan=False)
    fade_out: float = Field(default=1, ge=0, le=5, allow_inf_nan=False)


class AudioImport(Input):
    url: str = Field(min_length=1, max_length=2000)
    allow_preview: bool = False


class AudioRename(Input):
    name: str = Field(min_length=1, max_length=180)


class PublishItem(Input):
    material_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    audio_edit: AudioEdit | None = None
    cover_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # 抖音横封面单独取图：为空时沿用 cover_id，保持旧的单封面行为
    cover_landscape_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # 小红书：填好文案后只暂存草稿并保留编辑页，由人工修订后手动发布
    draft_only: bool = False

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value):
        return list(
            dict.fromkeys(
                tag.strip().lstrip("#") for tag in value if tag.strip().lstrip("#")
            )
        )


class PublishBatch(Input):
    request_key: str = Field(min_length=8, max_length=100)
    items: list[PublishItem] = Field(min_length=1, max_length=100)
    account_ids: list[int] = Field(min_length=1, max_length=100)


class DownloadInput(Input):
    url: str = Field(min_length=1, max_length=2000)
    allow_published: bool = False
    subtitles: bool = False
    preprocess: bool | None = None
    processing_config: dict[str, Any] | None = None
    audio_edit: AudioEdit | None = None
    workflow: Literal["publish"] | None = None

    @field_validator("subtitles")
    @classmethod
    def disable_subtitles(cls, value):
        # Accept older clients without allowing them to re-enable downloads.
        return False


class YouTubeDownloadInput(DownloadInput):
    request_key: str = Field(min_length=8, max_length=100)
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    account_ids: list[int] = Field(default_factory=list, max_length=100)
    preprocess: bool = False


class YouTubeTitleInput(Input):
    url: str = Field(min_length=1, max_length=2000)
    optimize: bool = True


class TelegramDownloadInput(YouTubeDownloadInput):
    pass


class TelegramTitleInput(YouTubeTitleInput):
    pass


class TitleAssistInput(Input):
    title: str = Field(min_length=1, max_length=2000)
    action: Literal["translate", "recommend"]


class TitlePreview(BaseModel):
    url: str
    original: str
    translated: str = ""
    recommendations: list[str] = Field(default_factory=list)
    warning: str = ""


class TitleAssistResult(BaseModel):
    titles: list[str]


class ProcessingInput(Input):
    material_id: int = Field(gt=0)
    processing_config: dict[str, Any] | None = None
    preprocess: bool = True
    audio_edit: AudioEdit | None = None
    workflow: Literal["publish"] | None = None


class AudioPreviewInput(ProcessingInput):
    preprocess: bool = False
    audio_edit: AudioEdit


class ProcessingPreviewInput(Input):
    material_id: int = Field(gt=0)
    processing_config: dict[str, Any] | None = None


class CoverInput(Input):
    time: float = Field(ge=0, allow_inf_nan=False)


class CoverResult(BaseModel):
    id: str
    material_id: int
    time: float
    duration: float


class LLMInput(Input):
    baseUrl: str = Field(default="https://api.openai.com/v1", max_length=2000)
    model: str = Field(default="", max_length=200)
    apiKey: str = Field(default="", max_length=4096)
    clearApiKey: bool = False


class TranslationInput(Input):
    autoTranslateTitle: bool = True


class SettingsInput(Input):
    downloadProxy: str = ""
    videoProcessing: dict[str, Any] | None = None
    publishTopicPresets: dict[str, list[str]] | None = None
    llm: LLMInput | None = None
    translation: TranslationInput | None = None


class BrowserCookie(BaseModel):
    # Cookie values must retain whitespace exactly as exported by the browser.
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=256)
    value: str = Field(max_length=32768)
    domain: str = Field(min_length=1, max_length=253)
    path: str = Field(default="/", min_length=1, max_length=2048)
    secure: bool = True
    httpOnly: bool = False
    expires: float | None = Field(default=None, allow_inf_nan=False)


class BrowserCookieImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cookies: list[BrowserCookie] = Field(max_length=500)


class Task(BaseModel):
    id: str
    kind: Kind
    title: str
    status: Status
    phase: str
    progress: float | None
    payload: dict[str, Any]
    result: dict[str, Any]
    error: str | None
    detail: str | None
    parent_id: str | None
    account_id: int | None
    material_id: int | None
    created_at: str
    updated_at: str


class TaskCreated(BaseModel):
    id: str


class FavoriteInput(Input):
    url: str = Field(min_length=1, max_length=2000)
    allow_published: bool = False
    title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    tag_ids: list[int] = Field(default_factory=list, max_length=50)
    original_title: str = Field(default="", max_length=2000)
    translated_title: str = Field(default="", max_length=500)
    title_warning: str = Field(default="", max_length=500)
    auto_fetch: bool = True


class FavoriteEdit(Input):
    title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    tag_ids: list[int] | None = Field(default=None, max_length=50)
    original_title: str | None = Field(default=None, max_length=2000)
    translated_title: str | None = Field(default=None, max_length=500)
    title_warning: str | None = Field(default=None, max_length=500)


class FavoriteTagInput(Input):
    name: str = Field(min_length=1, max_length=30)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, name):
        return " ".join(name.split())


class FavoriteTagRef(BaseModel):
    id: int
    name: str


class FavoriteTag(FavoriteTagRef):
    count: int = 0


class FavoriteTitleInput(Input):
    url: str = Field(min_length=1, max_length=2000)


class FavoritePreviewInput(Input):
    refresh: bool = False


class FavoritePublicationInput(Input):
    published: bool


class FavoriteTitle(BaseModel):
    original_title: str = ""
    translated_title: str = ""
    title_warning: str = ""


class Favorite(BaseModel):
    id: int
    url: str
    source: str
    title: str
    note: str
    original_title: str = ""
    translated_title: str = ""
    title_warning: str = ""
    tags: list[FavoriteTagRef] = Field(default_factory=list)
    created_at: str
    updated_at: str
    downloaded_at: str | None = None
    published_at: str | None = None
    manual_published_at: str | None = None
    platform_published_at: str | None = None
    material_id: int | None = None
    download_status: Status | None = None
    publish_status: Status | None = None
    download_task_id: str | None = None
    publish_task_id: str | None = None
    embed_url: str | None = None


class FavoritePage(BaseModel):
    items: list[Favorite]
    total: int
    page: int
    page_size: int


class BatchResult(BaseModel):
    id: str
    tasks: list[Task]


class Account(BaseModel):
    id: int
    type: int
    userName: str
    status: int
    platform: str
    tags: list[str] = Field(default_factory=list)
    automation_enabled: bool = False


class Material(BaseModel):
    id: int
    filename: str
    filesize: float | None = None
    upload_time: str | None = None
    source_url: str | None = None
    source_type: str | None = None
    video_title: str | None = None
    video_title_zh: str | None = None
    video_description: str | None = None
    material_type: str = "original"
    parent_file_id: int | None = None
    display_tags: list[str] = Field(default_factory=list)
    video_resolution: str | None = None
    duration: float | None = None
    has_subtitle: bool = False
    has_thumbnail: bool = False


class MaterialPage(BaseModel):
    items: list[Material]
    total: int
    page: int
    page_size: int


class TaskEvent(BaseModel):
    id: int
    task_id: str | None
    event: str
    data: dict[str, Any]
    created_at: str
