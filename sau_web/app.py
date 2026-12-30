from __future__ import annotations

import asyncio
import hashlib
import io
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import threading
import uuid
import zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from sau_web import agent_harness, agent_models, schemas
from sau_web.model_catalog import list_models
from sau_web.adapters import DRAFT_PLATFORMS, PLATFORMS
from sau_web.paths import default_home
from sau_web.runtime import Runtime, configure
from sau_web.store import ACTIVE, Conflict, Store
from sau_web.youtube_urls import youtube_video_url
from myUtils.telegram_downloader import telegram_video_url, diagnose_telegram_error
from sau_web.audio import AudioLibrary, register_audio_routes
from sau_web.covers import Covers
from sau_web.favorites import Favorites, PublishedVideo, register_favorite_routes
from sau_web.favorite_preview import register_favorite_preview_routes
from sau_web.youtube_cookies import browser_cookies_to_netscape
from sau_core.logos import LogoLibrary
from sau_web.logos import register_logo_routes

API = "/api/v2"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm", ".flv", ".wmv"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass(frozen=True)
class ComposeCoverInput:
    cover_id: str
    image: UploadFile


def create_app(home: Path | None = None, *, start_workers=True):
    if home is None:
        home = default_home()
    home = Path(home).resolve()
    store = Store(home / "db" / "database.db")
    runtime = Runtime(home, store)
    token = secrets.token_urlsafe(32)
    mutation_lock = threading.RLock()
    static = Path(__file__).parent / "static"

    @asynccontextmanager
    async def lifespan(app):
        services = configure(home)
        store.migrate()
        services.ensure_runtime_schema()
        LogoLibrary(home).initialize()
        with store.connect() as conn:
            Favorites(home, store).snapshot(conn)
        app.state.services = services
        if start_workers:
            runtime.start()
        try:
            yield
        finally:
            if start_workers:
                runtime.stop()

    app = FastAPI(
        title="拾光分发",
        version="2.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.store, app.state.runtime = store, runtime
    register_favorite_routes(app, home, store, mutation_lock)
    register_favorite_preview_routes(app, home, store, mutation_lock)
    register_logo_routes(app, home, mutation_lock)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"],
    )

    def error(message, code=400):
        raise HTTPException(code, message)

    @app.middleware("http")
    async def session_guard(request: Request, call_next):
        if request.url.path.startswith(API):
            fetch_site = request.headers.get("sec-fetch-site", "")
            origin = request.headers.get("origin")
            if fetch_site == "cross-site" or (
                origin and origin.rstrip("/") != str(request.base_url).rstrip("/")
            ):
                return JSONResponse({"message": "请求来源无效"}, status_code=403)
            public = request.url.path in {API + "/health", API + "/session"}
            if not public:
                cookie = request.cookies.get("sau_session", "")
                if not secrets.compare_digest(cookie, token):
                    return JSONResponse(
                        {"message": "本机会话已过期，请刷新页面"}, status_code=401
                    )
                if request.method not in {"GET", "HEAD", "OPTIONS"}:
                    if not secrets.compare_digest(
                        request.headers.get("x-sau-token", ""), token
                    ):
                        return JSONResponse(
                            {"message": "请求校验失败，请刷新页面"}, status_code=403
                        )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith(API):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse({"message": str(exc.detail)}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        fields = [
            ".".join(str(item) for item in issue["loc"][1:]) for issue in exc.errors()
        ]
        labels = {
            "name": "账号名称",
            "platform": "所属平台",
            "items": "视频文案",
            "title": "视频标题",
            "description": "正文",
            "tags": "话题",
            "account_ids": "所选账号",
            "material_id": "所选素材",
            "url": "视频链接",
            "files": "视频文件",
            "file": "导入文件",
            "request_key": "提交信息",
            "page": "页码",
            "page_size": "每页数量",
        }
        hints = list(
            dict.fromkeys(
                labels.get(
                    str(issue["loc"][-1]),
                    labels.get(str(issue["loc"][1]), "填写内容") if len(issue["loc"]) > 1 else "填写内容",
                )
                for issue in exc.errors()
            )
        )
        return JSONResponse(
            {
                "message": "请检查" + "、".join(hints) + "是否完整且符合要求",
                "fields": fields,
            },
            status_code=422,
        )

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"message": str(exc).strip("'")}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({"message": str(exc)}, status_code=409)

    @app.exception_handler(PublishedVideo)
    async def published_video(request, exc):
        return JSONResponse({'message': str(exc), 'code': 'video_already_published',
            'published_at': exc.published_at}, status_code=409)

    @app.exception_handler(ValueError)
    async def bad_value(request, exc):
        return JSONResponse({"message": str(exc)}, status_code=400)

    def services():
        return app.state.services

    def processing_config(value, source=None):
        config = services().normalize_video_processing_config(value)
        if source is not None and config["trimEnabled"] and config["trimMode"] == "fixed":
            from myUtils.video_processor import validate_fixed_trim

            try:
                duration = services().probe_video(source)["duration"]
            except RuntimeError as exc:
                raise ValueError(f"无法确认视频时长，请检查素材和 FFprobe：{exc}") from exc
            validate_fixed_trim(config, duration)
        return LogoLibrary(home).validate_config(config)

    def account(account_id):
        with store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_info WHERE id=?", (account_id,)
            ).fetchone()
        if not row:
            error("账号不存在", 404)
        return dict(row)

    def with_tags(row, tags=None):
        """附带账号的主题标签，前端勾选账号后据此自动带入发布话题。"""
        table = store.account_tags() if tags is None else tags
        return {**row, "tags": table.get(row["id"], [])}

    def material(material_id):
        with store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM file_records WHERE id=?", (material_id,)
            ).fetchone()
        if not row:
            error("素材不存在", 404)
        return dict(row)

    def material_path(material_id):
        row = material(material_id)
        path = services().safe_relative_file(services().VIDEO_DIR, row["file_path"])
        if not path.is_file():
            error("素材文件不存在", 404)
        return row, path

    def enrich(row):
        data = services().build_material_row(row)
        cached = home / "runtime" / "previews" / f"{row['id']}.json"
        try:
            data["duration"] = json.loads(cached.read_text(encoding="utf-8")).get(
                "duration"
            )
        except (OSError, ValueError):
            data["duration"] = None
        data["has_thumbnail"] = cached.with_suffix(".jpg").is_file()
        data["has_subtitle"] = bool(row.get("subtitle_path"))
        return data

    def resource_guard(conn, resource, resource_id):
        if conn.execute("""SELECT 1 FROM workflow_runs WHERE status NOT IN
            ('cancelled','published','simulated','publish_failed','unknown') AND
            ((?='material' AND ? IN (original,final)) OR
             (?='account' AND ? IN (SELECT value FROM json_each(recipe,'$.account_ids'))))""",
            (resource,resource_id,resource,resource_id)).fetchone():
            raise Conflict("智能运营任务正在使用，请先结束对应任务")
        column = "account_id" if resource == "account" else "material_id"
        query = f"SELECT 1 FROM web_tasks WHERE status IN ('queued','running') AND {column}=?"
        if resource == "material":
            query = "SELECT 1 FROM web_tasks WHERE status IN ('queued','running') AND (material_id=? OR json_extract(result,'$.materialId')=?)"
            args = (resource_id, resource_id)
        else:
            args = (resource_id,)
            query = """SELECT 1 FROM web_tasks WHERE status IN ('queued','running') AND
                (account_id=? OR (kind IN ('download','processing') AND EXISTS
                (SELECT 1 FROM json_each(payload,'$.publish_jobs') j
                WHERE json_extract(j.value,'$.account_id')=?)))"""
            args = (resource_id, resource_id)
        if conn.execute(query, args).fetchone():
            raise Conflict(
                "该账号有任务正在执行或排队"
                if resource == "account"
                else "该素材正在被任务使用，请等待任务结束"
            )

    def queue(kind, title, payload, **refs):
        return {"id": store.create(kind, title, payload, **refs)}

    @app.get(API + "/health")
    def health():
        return {"application": "social-auto-upload", "version": "2.0.0", "ready": True}

    @app.get(API + "/session")
    def session():
        response = JSONResponse({"token": token})
        response.set_cookie("sau_session", token, httponly=True, samesite="strict")
        return response

    @app.get(API + "/openapi.json")
    def openapi():
        return app.openapi()

    @app.get(API + "/platforms")
    def platforms():
        return [{"id": key, **value} for key, value in PLATFORMS.items()]

    @app.get(API + "/accounts", response_model=list[schemas.Account])
    def accounts():
        tags = store.account_tags()
        return [with_tags(row, tags) for row in services().AccountService().list_accounts()]

    @app.post(API + "/accounts", response_model=schemas.Account, status_code=201)
    def create_account(body: schemas.AccountInput):
        with mutation_lock, store.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO user_info(type,filePath,userName,status) VALUES(?,?,?,0)",
                (body.platform, f"{uuid.uuid4().hex}.json", body.name),
            )
            account_id = cursor.lastrowid
        store.event(None, "accounts", {})
        return {
            **account(account_id),
            "platform": PLATFORMS[body.platform]["name"],
            "tags": [],
        }

    @app.patch(API + "/accounts/{account_id}", response_model=schemas.Account)
    def rename_account(account_id: int, body: schemas.AccountInput):
        row = account(account_id)
        if body.platform != row["type"]:
            error("账号平台不能修改，请添加新账号")
        with mutation_lock, store.connect() as conn:
            conn.execute(
                "UPDATE user_info SET userName=? WHERE id=?", (body.name, account_id)
            )
        store.event(None, "accounts", {})
        return {
            **account(account_id),
            "platform": PLATFORMS[row["type"]]["name"],
            "tags": store.account_tags().get(account_id, []),
        }

    @app.put(API + "/accounts/{account_id}/tags", response_model=schemas.Account)
    def set_account_tags(account_id: int, body: schemas.AccountTagsInput):
        row = account(account_id)
        with mutation_lock:
            tags = store.set_account_tags(account_id, body.tags)
        store.event(None, "accounts", {})
        return {**row, "platform": PLATFORMS[row["type"]]["name"], "tags": tags}

    @app.delete(API + "/accounts/{account_id}", status_code=204)
    def delete_account(account_id: int):
        row = account(account_id)
        with mutation_lock, store.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            resource_guard(conn, "account", account_id)
            path = services().safe_relative_file(services().COOKIE_DIR, row["filePath"])
            if row["type"] == 3:
                from utils.douyin_browser import ProfileInUse, remove_account_profile
                try:
                    remove_account_profile(path)
                except ProfileInUse as exc:
                    raise Conflict(str(exc)) from None
            path.unlink(missing_ok=True)
            conn.execute("DELETE FROM user_info WHERE id=?", (account_id,))
        store.drop_account_tags(account_id)
        store.event(None, "accounts", {})
        return Response(status_code=204)

    @app.post(
        API + "/accounts/{account_id}/login",
        response_model=schemas.TaskCreated,
        status_code=202,
    )
    def login(account_id: int, body: schemas.LoginInput):
        row = account(account_id)
        with mutation_lock:
            if store.busy("account", account_id):
                raise Conflict("账号已有任务，请等待任务结束")
            return queue(
                "login",
                f"登录 · {row['userName']}",
                body.model_dump(),
                account_id=account_id,
            )

    @app.post(
        API + "/accounts/{account_id}/check",
        response_model=schemas.TaskCreated,
        status_code=202,
    )
    def check_account(account_id: int):
        row = account(account_id)
        with mutation_lock:
            if store.busy("account", account_id):
                raise Conflict("账号已有任务，请等待任务结束")
            return queue(
                "check", f"检查 · {row['userName']}", {}, account_id=account_id
            )

    @app.get(API + "/accounts/{account_id}/cookie")
    def export_cookie(account_id: int):
        row = account(account_id)
        path = services().safe_relative_file(services().COOKIE_DIR, row["filePath"])
        if not path.is_file():
            error("该账号尚未登录", 404)
        return FileResponse(
            path, filename=f"account-{account_id}.json", media_type="application/json"
        )

    @app.post(
        API + "/accounts/{account_id}/cookie",
        response_model=schemas.TaskCreated,
        status_code=202,
    )
    def import_cookie(account_id: int, file: UploadFile = File(...)):
        row = account(account_id)
        with mutation_lock:
            if store.busy("account", account_id):
                raise Conflict("账号有任务正在执行或排队")
            raw = file.file.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                error("Cookie 文件过大")
            try:
                data = json.loads(raw)
                if (
                    not isinstance(data, dict)
                    or not isinstance(data.get("cookies"), list)
                    or not isinstance(data.get("origins", []), list)
                ):
                    raise ValueError()
            except (ValueError, UnicodeError):
                error("请选择有效的浏览器登录状态 JSON 文件")
            target = services().safe_relative_file(
                services().COOKIE_DIR, row["filePath"]
            )
            temporary = target.with_suffix(".tmp")
            temporary.write_bytes(raw)
            temporary.replace(target)
            with store.connect() as conn:
                conn.execute("UPDATE user_info SET status=0 WHERE id=?", (account_id,))
            return queue(
                "check", f"检查 · {row['userName']}", {}, account_id=account_id
            )

    @app.get(API + "/materials", response_model=schemas.MaterialPage)
    def materials(
        q: str = "",
        source: str = "",
        page: int = Query(1, ge=1),
        page_size: int = Query(30, ge=1, le=100),
    ):
        rows = services().MaterialService().list_materials()
        if q:
            rows = [
                row
                for row in rows
                if q.casefold()
                in " ".join(
                    str(row.get(key) or "")
                    for key in ("filename", "video_title", "video_title_zh")
                ).casefold()
            ]
        if source:
            rows = [
                row
                for row in rows
                if (row.get("source_type") or row.get("material_type")) == source
            ]
        return {
            "items": [
                enrich(row) for row in rows[(page - 1) * page_size : page * page_size]
            ],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }

    @app.get(API + "/materials/{material_id}", response_model=schemas.Material)
    def get_material(material_id: int):
        return enrich(material(material_id))

    @app.post(
        API + "/materials", response_model=list[schemas.Material], status_code=201
    )
    def upload_materials(files: list[UploadFile] = File(...)):
        if not files or len(files) > 100:
            error("每次请选择 1 至 100 个视频")
        for file in files:
            filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
            if Path(filename).suffix.lower() not in VIDEO_EXTENSIONS:
                error(f"不支持的视频格式：{filename}")
        imported = []
        try:
            for file in files:
                filename = file.filename.replace("\\", "/").rsplit("/", 1)[-1]
                filename = re_safe_filename(filename)
                stored_name = f"{uuid.uuid4().hex}_{filename}"
                target = services().VIDEO_DIR / stored_name
                temporary = target.with_suffix(target.suffix + ".partial")
                try:
                    with temporary.open("wb") as output:
                        shutil.copyfileobj(file.file, output, length=1024 * 1024)
                    if not temporary.stat().st_size:
                        error("不能导入空文件")
                    temporary.replace(target)
                    material_id = services().create_material_record(
                        filename, stored_name, round(target.stat().st_size / 1024**2, 2)
                    )
                    imported.append(material_id)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
                finally:
                    temporary.unlink(missing_ok=True)
            for material_id in imported:
                if shutil.which("ffmpeg"):
                    queue(
                        "preview",
                        f"读取视频信息 · {material(material_id)['filename']}",
                        {"transcode": False},
                        material_id=material_id,
                    )
        except Exception:
            for material_id in imported:
                services().MaterialService().delete_material(material_id)
            raise
        store.event(None, "materials", {})
        return [enrich(material(material_id)) for material_id in imported]

    @app.delete(API + "/materials/{material_id}", status_code=204)
    def delete_material(material_id: int):
        material(material_id)
        with mutation_lock, store.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            resource_guard(conn, "material", material_id)
            services().delete_material_record(conn, material_id)
        for suffix in (".mp4", ".jpg", ".json", ".partial.mp4"):
            (home / "runtime" / "previews" / f"{material_id}{suffix}").unlink(
                missing_ok=True
            )
        store.event(None, "materials", {})
        return Response(status_code=204)

    @app.get(API + "/materials/{material_id}/video")
    def video(material_id: int, compatible: bool = False):
        row, path = material_path(material_id)
        if compatible:
            path = home / "runtime" / "previews" / f"{material_id}.mp4"
            if not path.is_file():
                error("兼容预览尚未生成", 404)
        return FileResponse(
            path, media_type=mimetypes.guess_type(path.name)[0] or "video/mp4"
        )

    @app.get(API + "/materials/{material_id}/thumbnail")
    def thumbnail(material_id: int):
        material(material_id)
        path = home / "runtime" / "previews" / f"{material_id}.jpg"
        if not path.is_file():
            error("暂无缩略图", 404)
        return FileResponse(path, media_type="image/jpeg")

    @app.get(API + "/materials/{material_id}/subtitle")
    def subtitle(material_id: int):
        row = material(material_id)
        return {"text": services().read_subtitle_text(row.get("subtitle_path"))}

    @app.post(API + "/materials/{material_id}/covers", response_model=schemas.CoverResult)
    def create_cover(material_id: int, body: schemas.CoverInput):
        row, path = material_path(material_id)
        return Covers(home).create(material_id, path, body.time)

    @app.post(
        API + "/materials/{material_id}/covers/compose",
        response_model=schemas.CoverResult,
    )
    def compose_cover(
        material_id: int,
        cover_id: str = Form(...),
        image: UploadFile = File(...),
    ):
        payload = ComposeCoverInput(cover_id=cover_id, image=image)
        row, path = material_path(material_id)
        filename = (payload.image.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        suffix = Path(filename).suffix.lower()
        if suffix not in IMAGE_EXTENSIONS:
            error("不支持的图片格式，请上传 JPG、PNG、WEBP 或 BMP 图片")
        temporary = home / "runtime" / f"cover-upload-{uuid.uuid4().hex}{suffix}"
        try:
            with temporary.open("wb") as output:
                shutil.copyfileobj(payload.image.file, output, length=1024 * 1024)
            if not temporary.stat().st_size:
                error("不能上传空图片")
            return Covers(home).compose(material_id, path, payload.cover_id, temporary)
        finally:
            temporary.unlink(missing_ok=True)

    @app.get(API + "/materials/{material_id}/covers/{cover_id}")
    def cover_image(
        material_id: int,
        cover_id: str,
        variant: str = "source",
        download: bool = False,
    ):
        row, path = material_path(material_id)
        headers = {"Content-Disposition": 'attachment; filename="douyin-cover.jpg"'} if download else None
        return FileResponse(
            Covers(home).resolve(material_id, path, cover_id, variant),
            media_type="image/jpeg",
            headers=headers,
        )

    @app.post(
        API + "/materials/{material_id}/preview",
        response_model=schemas.TaskCreated,
        status_code=202,
    )
    def preview(material_id: int):
        with mutation_lock:
            row, path = material_path(material_id)
            for task in store.list(kind="preview", limit=10000):
                if (
                    task["material_id"] == material_id
                    and task["status"] in ACTIVE
                    and task["payload"].get("transcode")
                ):
                    return {"id": task["id"]}
            return queue(
                "preview",
                f"生成兼容预览 · {row['filename']}",
                {"transcode": True},
                material_id=material_id,
            )

    @app.post(API + "/materials/{material_id}/reveal", status_code=204)
    def reveal(material_id: int):
        row, path = material_path(material_id)
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", "/select,", str(path)])
        elif sys_platform() == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
        return Response(status_code=204)

    @app.post(
        API + "/publish-batches", response_model=schemas.BatchResult, status_code=202
    )
    def publish(body: schemas.PublishBatch):
        with mutation_lock:
            fingerprint, jobs = prepare_batch(body)
            batch_id = store.create_batch(body.request_key, fingerprint, jobs)
        return store.batch(batch_id)

    def prepare_batch(body):
        chosen_accounts = [
            account(item) for item in dict.fromkeys(body.account_ids)
        ]
        if any(row["status"] != 1 for row in chosen_accounts):
            error("所选账号包含未登录或失效账号，请先登录")
        if len({item.material_id for item in body.items}) != len(body.items):
            error("同一批次不能重复选择素材")
        if any(item.draft_only for item in body.items) and any(
            row["type"] not in DRAFT_PLATFORMS for row in chosen_accounts
        ):
            unsupported = "、".join(
                dict.fromkeys(
                    PLATFORMS[row["type"]]["name"]
                    for row in chosen_accounts
                    if row["type"] not in DRAFT_PLATFORMS
                )
            )
            error(f"暂存草稿暂不支持{unsupported}账号，请取消该账号或关闭暂存")
        jobs = []
        for item in body.items:
            row, path = material_path(item.material_id)
            if item.cover_id or item.cover_landscape_id:
                if item.audio_edit:
                    error("请先完成配乐处理，再从最终视频选择封面")
                if any(selected["type"] == 2 for selected in chosen_accounts):
                    error("视频号暂不支持自定义封面，请清除封面或取消该账号")
            for cover_id in (item.cover_id, item.cover_landscape_id):
                if cover_id:
                    Covers(home).resolve(item.material_id, path, cover_id)
            AudioLibrary(home, store).validate_edit(item.audio_edit.model_dump() if item.audio_edit else None)
            item_jobs = []
            for selected in chosen_accounts:
                item_jobs.append(
                    {
                        **item.model_dump(),
                        "account_id": selected["id"],
                        "account_name": selected["userName"],
                        "platform": selected["type"],
                        "filename": row["filename"],
                        "description": item.description
                        if PLATFORMS[selected["type"]]["description"]
                        else "",
                    }
                )
            if item.audio_edit:
                jobs.append({"title": item.title, "material_id": item.material_id,
                    "prepare": {"material_id": item.material_id, "config": None,
                        "audio_edit": item.audio_edit.model_dump(), "publish_jobs": item_jobs}})
            else:
                jobs.extend(item_jobs)
        fingerprint = hashlib.sha256(
            json.dumps(
                body.model_dump(exclude={"request_key"}),
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        return fingerprint, jobs

    from sau_web.agent_routes import register_automation
    register_automation(app, home, store, mutation_lock, prepare_batch, account, runtime)

    @app.get(API + "/publish-batches/{batch_id}", response_model=schemas.BatchResult)
    def get_batch(batch_id: str):
        return store.batch(batch_id)

    @app.post(API + "/processing-previews", response_model=schemas.TaskCreated, status_code=202)
    def processing_preview(body: schemas.ProcessingPreviewInput):
        with mutation_lock:
            row, path = material_path(body.material_id)
            config = processing_config(
                body.processing_config if body.processing_config is not None else services().get_video_processing_settings(),
                source=path,
            )
            payload = {"processing_preview": True, "config": config}
            key = hashlib.sha256(json.dumps({"material_id": row["id"], **payload}, sort_keys=True).encode()).hexdigest()[:24]
            payload["cache_key"] = key
            target = home / "runtime" / "processing-previews" / (key + ".mp4")
            for task in store.list(kind="preview", limit=10000):
                if (task["payload"].get("processing_preview") and task["payload"].get("cache_key") == key
                        and task["status"] in {"queued", "running", "succeeded"}
                        and (task["status"] != "succeeded" or target.is_file())):
                    return {"id": task["id"]}
            return queue("preview", "预处理预览 · " + row["filename"], payload, material_id=row["id"])

    @app.get(API + "/processing-previews/{task_id}/video")
    def processing_preview_video(task_id: str):
        task = store.get(task_id)
        key = task["payload"].get("cache_key", "")
        if (task["status"] != "succeeded" or not task["payload"].get("processing_preview")
                or len(key) != 24 or any(c not in "0123456789abcdef" for c in key)):
            error("预处理预览尚未生成", 404)
        path = home / "runtime" / "processing-previews" / (key + ".mp4")
        if not path.is_file():
            error("预处理预览文件不存在，请重新生成", 404)
        return FileResponse(path, media_type="video/mp4")

    @app.post(API + "/downloads", response_model=schemas.TaskCreated, status_code=202)
    def download(body: schemas.DownloadInput):
        if not services().is_supported_youtube_url(
            body.url
        ) or services().is_playlist_url(body.url):
            error("请输入单个 YouTube 视频链接，暂不支持播放列表")
        payload = body.model_dump(exclude={'allow_published'})
        if body.preprocess is None and body.audio_edit:
            payload["preprocess"] = False
            payload.pop("processing_config")
        elif body.preprocess is None:
            payload.pop("preprocess")
            payload.pop("processing_config")
        elif body.preprocess:
            payload["processing_config"] = processing_config(
                body.processing_config if body.processing_config is not None else services().get_video_processing_settings()
            )
        else:
            payload.pop("processing_config")
        with mutation_lock:
            AudioLibrary(home, store).validate_edit(payload.get("audio_edit"))
            with store.connect() as conn:
                Favorites(home, store).check_published(conn, body.url, body.allow_published)
            return queue("download", body.url, payload)

    @app.post(API + "/youtube/title-preview", response_model=schemas.TitlePreview)
    def youtube_title_preview(body: schemas.YouTubeTitleInput):
        return link_title_preview(body, "youtube")

    @app.post(API + "/telegram/title-preview", response_model=schemas.TitlePreview)
    def telegram_title_preview(body: schemas.TelegramTitleInput):
        return link_title_preview(body, "telegram")

    def link_title_preview(body, source):
        from sau_core.title_translation import configuration, recommend_titles, translate_title_to_zh

        telegram = source == "telegram"
        url = (telegram_video_url if telegram else youtube_video_url)(body.url)
        if not url:
            error("请输入 Telegram 公开频道的消息链接（https://t.me/频道名/消息编号）" if telegram else "请输入有效的单条 YouTube 视频链接")
        service = services()
        cookie = None if telegram else service.get_youtube_cookie_path()
        proxy = service.get_system_setting("download_proxy", "").strip() or None
        metadata_failed = False
        used_public_fallback = False
        try:
            metadata = (service.extract_telegram_metadata if telegram else service.extract_video_metadata)(
                url, proxy=proxy, cookiefile=str(cookie) if cookie else None,
            )
            original = str(metadata.get("title") or "").strip()
        except Exception:
            if telegram:
                error("无法读取 Telegram 视频，请检查下载代理及该消息是否可在网页公开播放")
            metadata_failed = True
            original = ""
        if not original and not telegram:
            try:
                original = service.extract_youtube_public_title(url, proxy=proxy)
                used_public_fallback = bool(original)
            except Exception:
                pass
        if not original:
            if metadata_failed:
                error("读取视频标题失败，请检查链接、下载代理与 YouTube 登录凭据")
            error("未能读取视频标题，请手动填写或稍后重试")
        original = original[:2000]
        result = {"url": url, "original": original}
        warnings = []
        if used_public_fallback and cookie:
            # Public oEmbed succeeds without credentials; do not let it hide a
            # stale YouTube login that will fail the actual download step.
            warnings.append(
                "标题来自 YouTube 公开页面，当前登录凭据未通过校验；直接下载可能失败，建议到设置重新同步 YouTube 登录信息"
            )
        if body.optimize:
            if not configuration()["llm"]["model"]:
                warnings.append("已抓取原标题；请在设置中配置大模型以翻译和推荐标题，也可直接手动填写")
                result["warning"] = "；".join(dict.fromkeys(warnings))
                return result
            try:
                result["translated"] = translate_title_to_zh(original, strict=True)
            except ValueError as exc:
                warnings.append(str(exc))
            try:
                result["recommendations"] = recommend_titles(original)
            except ValueError as exc:
                warnings.append(str(exc))
        if warnings:
            result["warning"] = "；".join(dict.fromkeys(warnings))
        return result

    @app.post(API + "/titles/assist", response_model=schemas.TitleAssistResult)
    def title_assist(body: schemas.TitleAssistInput):
        from sau_core.title_translation import recommend_titles, translate_title_to_zh

        titles = [translate_title_to_zh(body.title, strict=True)] if body.action == "translate" else recommend_titles(body.title)
        return {"titles": titles}

    @app.post(API + "/youtube/downloads", response_model=schemas.TaskCreated, status_code=202)
    def youtube_download(body: schemas.YouTubeDownloadInput):
        return link_download(body, "youtube")

    @app.post(API + "/telegram/downloads", response_model=schemas.TaskCreated, status_code=202)
    def telegram_download(body: schemas.TelegramDownloadInput):
        return link_download(body, "telegram")

    def link_download(body, source):
        telegram = source == "telegram"
        url = (telegram_video_url if telegram else youtube_video_url)(body.url)
        if not url:
            error("请输入 Telegram 公开频道的消息链接（https://t.me/频道名/消息编号）" if telegram else "请输入有效的单条 YouTube 视频链接")
        if body.account_ids and not body.title.strip():
            error("请填写发布标题")
        with mutation_lock:
            jobs = []
            for account_id in dict.fromkeys(body.account_ids):
                selected = account(account_id)
                if selected["status"] != 1:
                    error("所选账号包含未登录或失效账号，请先登录")
                item = schemas.PublishItem(material_id=1, title=body.title,
                    description=body.description, tags=body.tags) if body.account_ids else None
                jobs.append({"account_id": account_id, "account_name": selected["userName"],
                    "platform": selected["type"], "title": item.title, "tags": item.tags,
                    "description": item.description if PLATFORMS[selected["type"]]["description"] else ""})
            payload = {"url": url, "subtitles": body.subtitles, "publish_jobs": jobs,
                "preprocess": body.preprocess, "audio_edit": body.audio_edit.model_dump() if body.audio_edit else None}
            if body.workflow:
                payload["workflow"] = body.workflow
            if telegram:
                payload["source"] = "telegram"
            if body.preprocess:
                payload["processing_config"] = processing_config(
                    body.processing_config if body.processing_config is not None else services().get_video_processing_settings()
                )
            AudioLibrary(home, store).validate_edit(payload.get("audio_edit"))
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            with store.connect() as conn:
                existing = conn.execute('SELECT 1 FROM web_batches WHERE request_key=?',
                    (source + ':' + body.request_key,)).fetchone()
                if not existing:
                    Favorites(home, store).check_published(conn, url, body.allow_published)
            return {"id": store.create_link_download(body.request_key, fingerprint, payload)}

    @app.post(API + "/processing", response_model=schemas.TaskCreated, status_code=202)
    def process(body: schemas.ProcessingInput):
        with mutation_lock:
            row, path = material_path(body.material_id)
            if not body.preprocess and not body.audio_edit:
                error("请启用画面处理或选择背景音乐")
            return queue(
                "processing",
                row["filename"],
                {
                    "material_id": row["id"],
                    "config": processing_config(
                        body.processing_config if body.processing_config is not None else services().get_video_processing_settings(),
                        source=path,
                    ) if body.preprocess else None,
                    "audio_edit": AudioLibrary(home, store).validate_edit(body.audio_edit.model_dump() if body.audio_edit else None),
                    "workflow": body.workflow,
                },
                material_id=row["id"],
            )

    register_audio_routes(app, home, store, mutation_lock, services, material_path, queue)

    def present_task(task):
        # Enrich older failures on read so existing history shows the real cause.
        if task["kind"] == "download" and task["status"] == "failed" and (
            task["result"].get("errorCode") or task["phase"] == "下载失败"
        ):
            from myUtils.youtube_downloader import diagnose_download_error
            diagnose = diagnose_telegram_error if task["payload"].get("source") == "telegram" else diagnose_download_error
            failure = diagnose(Exception(task.get("detail") or task["result"].get("errorDetail") or task.get("error") or "下载失败"))
            task = {**task, "error": failure["message"], "detail": failure["detail"],
                    "phase": failure["stage"] + "失败", "result": {**task["result"], "failure": failure}}
        return task

    @app.get(API + "/tasks", response_model=list[schemas.Task])
    def tasks(
        kind: schemas.Kind | None = None,
        parent_id: str | None = None,
        limit: int = Query(200, ge=1, le=10000),
    ):
        return [present_task(task) for task in store.list(kind, parent_id, limit)]

    @app.get(API + "/tasks/{task_id}", response_model=schemas.Task)
    def get_task(task_id: str):
        return present_task(store.get(task_id))

    @app.get(API + "/tasks/{task_id}/logs", response_model=list[schemas.TaskEvent])
    def logs(task_id: str, after: int = Query(0, ge=0)):
        store.get(task_id)
        return store.events(after, task_id, 500)

    @app.post(
        API + "/tasks/{task_id}/retry",
        response_model=schemas.TaskCreated,
        status_code=202,
    )
    def retry(task_id: str):
        with mutation_lock:
            task = store.get(task_id)
            if task["status"] not in {"failed", "interrupted"}:
                raise Conflict(
                    "只能重试明确失败或中断的任务；发布结果待核实的任务请先到平台确认"
                )
            if task["result"].get("retry_status") in {"succeeded", "unknown"}:
                raise Conflict("此任务的后续重试已完成或结果待核实，不能重复提交")
            if task["account_id"]:
                account(task["account_id"])
            if task["material_id"]:
                material_path(task["material_id"])
            if task["kind"] == "publish" and task["result"].get("attempted"):
                raise Conflict("该任务已尝试提交，请先核实发布结果")
            # One retry chain per original task prevents double-click retries.
            for child in store.retry_chain(task_id):
                if child["kind"] != task["kind"]:
                    continue
                if child["status"] in {"succeeded", "unknown"}:
                    raise Conflict("此任务的重试已完成或结果待核实，请查看最新记录")
                if child["status"] in ACTIVE:
                    return {"id": child["id"]}
            if task["account_id"] and store.busy("account", task["account_id"]):
                raise Conflict("账号已有任务，请等待执行结束")
            with store.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if task["kind"] == "agent" or conn.execute(
                    "SELECT 1 FROM workflow_steps WHERE task=?", (task_id,)
                ).fetchone():
                    raise Conflict("请在智能运营中恢复对应任务，避免重复执行")
                child = store._insert(
                    conn, task["kind"], task["title"],
                    {**task["payload"], "subtitles": False} if task["kind"] == "download" else task["payload"],
                    account_id=task["account_id"], material_id=task["material_id"], parent_id=task_id,
                )
                if task["kind"] == "publish":
                    receipt = conn.execute("""SELECT run,batches FROM publish_reviews
                        WHERE ? IN (SELECT value FROM json_each(batches))""",(task_id,)).fetchone()
                    if receipt:
                        ids = json.loads(receipt["batches"])
                        ids[ids.index(task_id)] = child
                        conn.execute("UPDATE publish_reviews SET batches=? WHERE run=?", (json.dumps(ids),receipt["run"]))
                        conn.execute("UPDATE workflow_runs SET status='publishing' WHERE id=?", (receipt["run"],))
                        store._event(conn,None,"automation",{})
                return {"id":child}

    @app.post(API + "/tasks/{task_id}/cancel", status_code=204)
    def cancel(task_id: str):
        runtime.cancel(task_id)
        return Response(status_code=204)

    @app.delete(API + "/tasks/{task_id}", status_code=204)
    def delete_task(task_id: str):
        store.delete(task_id)
        return Response(status_code=204)

    @app.get(API + "/settings")
    def settings():
        from myUtils.video_processor import DEFAULT_VIDEO_PROCESSING_CONFIG

        return {
            **services().SettingsService().get_settings(),
            "llmProviders": [
                {"name": preset.name, "baseUrl": preset.base_url, "model": preset.model}
                for key, preset in agent_models.PRESETS.items() if key != "deepseek_harness"
            ],
            "defaultVideoProcessing": DEFAULT_VIDEO_PROCESSING_CONFIG,
            "tools": {
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "ffprobe": bool(shutil.which("ffprobe")),
            },
        }

    @app.put(API + "/settings")
    def save_settings(body: schemas.SettingsInput):
        if body.videoProcessing is not None:
            processing_config(body.videoProcessing)
        return (
            services()
            .SettingsService()
            .save_settings(
                body.downloadProxy, body.videoProcessing, body.publishTopicPresets,
                body.llm.model_dump() if body.llm else None,
                body.translation.model_dump() if body.translation else None,
            )
        )

    @app.post(API + "/settings/models")
    def available_models(body: agent_models.ModelQuery) -> list[str]:
        key = "" if body.clear_key else body.api_key
        if not key and not body.clear_key:
            if body.scope == "translation":
                llm = services().configuration()["llm"]
                if llm["baseUrl"].rstrip("/") == body.base_url:
                    key = llm["apiKey"]
            else:
                with store.connect() as c:
                    key = agent_harness.saved_model_key(c, body.provider, body.base_url)
        return list_models(body, key)

    @app.post(API + "/settings/translation/test")
    def test_translation():
        from sau_core.title_translation import translate_title_to_zh
        return {"title": translate_title_to_zh("A beautiful day in Tokyo", strict=True)}

    def save_youtube_cookie(data):
        if len(data) > 2 * 1024 * 1024:
            error("Cookie 文件过大")
        temporary = services().SYSTEM_COOKIE_DIR / f"{uuid.uuid4().hex}.txt"
        try:
            temporary.write_bytes(data)
            return services().SettingsService().upload_youtube_cookie(temporary)
        finally:
            temporary.unlink(missing_ok=True)

    @app.post(API + "/settings/youtube-cookie")
    def youtube_cookie(file: UploadFile = File(...)):
        data = file.file.read(2 * 1024 * 1024 + 1)
        services().validate_netscape_cookie_text(file.filename or "cookies.txt", data)
        with mutation_lock:
            return save_youtube_cookie(data)

    @app.post(API + "/settings/youtube-cookie/browser")
    def import_browser_cookie(body: schemas.BrowserCookieImport):
        data = browser_cookies_to_netscape(body.cookies)
        with mutation_lock:
            return save_youtube_cookie(data)

    @app.get(API + "/settings/browser-helper.zip")
    def browser_helper():
        source = Path(__file__).parent / "browser_helper"
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for name in ("manifest.json", "background.js", "content.js", "README.txt"):
                bundle.write(source / name, name)
        return Response(archive.getvalue(), media_type="application/zip", headers={
            "Content-Disposition": 'attachment; filename="shiguang-browser-helper.zip"',
        })

    @app.delete(API + "/settings/youtube-cookie", status_code=204)
    def clear_youtube_cookie():
        with mutation_lock:
            services().SettingsService().clear_youtube_cookie()
        return Response(status_code=204)

    @app.get(API + "/agent/events")
    @app.get(API + "/events")
    async def events(request: Request, after: int = Query(0, ge=0)):
        try:
            cursor = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            error("事件游标无效")
        if cursor > store.latest_event():
            cursor = 0

        async def stream():
            nonlocal cursor
            # Establish the stream immediately; callers fetch fresh snapshots too.
            yield ": connected\n\n"
            idle = 0
            while not await request.is_disconnected():
                rows = await asyncio.to_thread(store.events, cursor)
                for row in rows:
                    cursor = row["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
                idle += 1
                if idle % 15 == 0:
                    yield ": heartbeat\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    # Exception import here avoids exposing third-party internals in error responses.
    from sau_core.services import ServiceError

    @app.exception_handler(ServiceError)
    async def service_error(request, exc):
        messages = {
            "invalid_proxy": "请输入有效的 HTTP、HTTPS 或 SOCKS5 代理地址",
            "invalid_cookie": "登录凭据文件格式无效，请检查后重新导入",
            "missing_cookie": "已保存的 YouTube Cookie 文件不存在，请在设置中重新导入",
            "invalid_path": "文件路径无效",
            "missing_file": "找不到所选文件",
        }
        return JSONResponse(
            {"message": messages.get(exc.code, str(exc)), "code": exc.code},
            status_code=400,
        )

    if static.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=static / "assets", check_dir=False),
            name="assets",
        )

    @app.get("/{path:path}", include_in_schema=False)
    def index(path: str):
        if path.startswith("api/"):
            error("接口不存在", 404)
        if (static / "index.html").is_file():
            return FileResponse(
                static / "index.html", headers={"Cache-Control": "no-cache"}
            )
        return JSONResponse(
            {"message": "前端资源未构建，请先按开发文档构建前端"}, status_code=503
        )

    return app


def re_safe_filename(value):
    import re

    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)[:180] or "video.mp4"


def sys_platform():
    import sys

    return sys.platform
