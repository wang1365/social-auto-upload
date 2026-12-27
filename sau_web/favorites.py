"""Video bookmarks, labels, optional title enrichment and durable source history."""
from urllib.parse import urlsplit, urlunsplit, parse_qs
import sqlite3
from typing import Literal

from fastapi import Query
from fastapi.responses import Response

from sau_web import schemas
from sau_web.store import now, Conflict
from sau_web.youtube_urls import youtube_video_url, YOUTUBE_HOSTS
from myUtils.telegram_downloader import telegram_video_url


class PublishedVideo(Conflict):
    def __init__(self, published_at):
        super().__init__('该视频已有发布记录，请确认是否继续')
        self.published_at = published_at


def video_link(value):
    try:
        parts = urlsplit(value.strip())
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError
        # Access port here to reject malformed ports even for generic bookmarks.
        port = parts.port
        youtube = youtube_video_url(value) if port in {None, 80, 443} else None
        if youtube:
            video_id = parse_qs(urlsplit(youtube).query)["v"][0]
            return youtube, "youtube", f"https://www.youtube-nocookie.com/embed/{video_id}"
        if parts.hostname in YOUTUBE_HOSTS:
            raise ValueError
        telegram = telegram_video_url(value)
        if telegram:
            path = urlsplit(telegram).path.lower()
            return f"https://t.me{path}?single=1", "telegram", f"https://t.me{path}?embed=1"
        if any(c.isspace() for c in value):
            raise ValueError
        return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, parts.query, parts.fragment)), "other", None
    except (ValueError, AttributeError, TypeError):
        raise ValueError("请输入有效的视频网页链接；YouTube 请使用单条视频或 Shorts 链接") from None


def canonical(value):
    try:
        return video_link(value)[0]
    except ValueError:
        return None


def fetch_favorite_title(url):
    """Fetch supported platform metadata and translate using the saved model."""
    from sau_core import services
    from sau_core.title_translation import configuration, translate_title_to_zh

    url, source, _ = video_link(url)
    result = {"original_title": "", "translated_title": "", "title_warning": ""}
    if source == "other":
        return {**result, "title_warning": "此网站暂不支持自动读取标题，请手动填写"}
    try:
        cookie = services.get_youtube_cookie_path() if source == "youtube" else None
        extract = services.extract_video_metadata if source == "youtube" else services.extract_telegram_metadata
        metadata = extract(url, proxy=services.get_system_setting("download_proxy", "").strip() or None,
                           cookiefile=str(cookie) if cookie else None)
        result["original_title"] = str(metadata.get("title") or "").strip()[:2000]
    except Exception:
        return {**result, "title_warning": "未能读取视频标题，请检查链接和下载代理，也可手动填写后收藏"}
    if not result["original_title"]:
        return {**result, "title_warning": "视频未提供标题，请手动填写"}
    try:
        result["translated_title"] = translate_title_to_zh(result["original_title"], strict=True)[:500]
    except ValueError:
        result["title_warning"] = ("尚未配置翻译模型，已保留原标题；请在设置中配置大模型"
            if not configuration()["llm"]["model"] else "标题翻译失败，已保留原标题，请检查大模型设置或手动填写")
    except Exception:
        result["title_warning"] = "标题翻译失败，已保留原标题，可手动填写中文标题"
    return result


def favorite_tags(conn, favorite_id):
    return [dict(row) for row in conn.execute("""SELECT t.id,t.name FROM favorite_tags t
        JOIN favorite_tag_links l ON l.tag_id=t.id WHERE l.favorite_id=? ORDER BY t.name,t.id""", (favorite_id,))]


def set_favorite_tags(conn, favorite_id, tag_ids, *, replace=True):
    ids = list(dict.fromkeys(tag_ids))
    if any(tag_id <= 0 for tag_id in ids):
        raise ValueError("请选择有效的收藏标签")
    if ids:
        placeholders = ','.join('?' for _ in ids)
        found = conn.execute(f"SELECT COUNT(*) FROM favorite_tags WHERE id IN ({placeholders})", ids).fetchone()[0]
        if found != len(ids):
            raise ValueError("部分标签已被删除，请刷新后重新选择")
    if replace:
        conn.execute("DELETE FROM favorite_tag_links WHERE favorite_id=?", (favorite_id,))
    conn.executemany("INSERT OR IGNORE INTO favorite_tag_links(favorite_id,tag_id) VALUES(?,?)",
                     [(favorite_id, tag_id) for tag_id in ids])


def material_url(conn, material_id):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='file_records'").fetchone():
        return None
    seen = set()
    while material_id and material_id not in seen:
        seen.add(material_id)
        row = conn.execute("SELECT * FROM file_records WHERE id=?", (material_id,)).fetchone()
        if not row:
            break
        if "source_url" in row.keys() and canonical(row["source_url"]):
            return canonical(row["source_url"])
        material_id = row["parent_file_id"] if "parent_file_id" in row.keys() else None
    return None


def task_url(conn, task):
    seen = set()
    while task and task["id"] not in seen:
        seen.add(task["id"])
        payload, result = task["payload"], task["result"]
        url = canonical(payload.get("url")) or canonical(result.get("sourceUrl"))
        if url:
            return url
        for key in (task.get("material_id"), payload.get("material_id"), result.get("materialId"), result.get("sourceMaterialId")):
            url = material_url(conn, key)
            if url:
                return url
        row = conn.execute("SELECT * FROM web_tasks WHERE id=?", (task["parent_id"],)).fetchone() if task.get("parent_id") else None
        if row:
            from sau_web.store import Store
            task = Store.decode(row)
        else:
            task = None
    return None


def remember(conn, url, *, downloaded_at=None, published_at=None):
    if not url:
        return
    conn.execute("""INSERT INTO video_link_history(url,downloaded_at,published_at) VALUES(?,?,?)
        ON CONFLICT(url) DO UPDATE SET
        downloaded_at=COALESCE(video_link_history.downloaded_at,excluded.downloaded_at),
        published_at=COALESCE(video_link_history.published_at,excluded.published_at)""",
        (url, downloaded_at, published_at))


def remember_task(conn, task):
    downloaded = task["kind"] == "download" and task["status"] == "succeeded" and task["result"].get("materialId")
    published = task["kind"] == "publish" and task["result"].get("confirmed") is True
    if downloaded or published:
        remember(conn, task_url(conn, task), downloaded_at=task["updated_at"] if downloaded else None,
                 published_at=task["updated_at"] if published else None)


class Favorites:
    def __init__(self, home, store):
        self.home, self.store = home, store

    def snapshot(self, conn):
        # Backfill existing downloads and receipts, including processed descendants.
        materials = {}
        files = {row["id"]: row for row in conn.execute("SELECT * FROM file_records ORDER BY id DESC").fetchall()}
        def available(row):
            try:
                path = (self.home / "videoFile" / (row["file_path"] or "")).resolve()
                return path.is_relative_to((self.home / "videoFile").resolve()) and path.is_file()
            except (OSError, RuntimeError):
                return False
        for row in files.values():
            url = material_url(conn, row["id"])
            if not url:
                continue
            remember(conn, url, downloaded_at=row["upload_time"] or now())
            if available(row):
                materials.setdefault(url, row["id"])
        tasks = {}
        for row in conn.execute("SELECT * FROM web_tasks WHERE kind IN ('download','processing','publish') ORDER BY created_at DESC,id DESC").fetchall():
            task = self.store.decode(row)
            remember_task(conn, task)
            url = task_url(conn, task)
            if url:
                tasks.setdefault(url, []).append(task)
                material_id = task["result"].get("materialId") or task["result"].get("processedMaterialId")
                if task["kind"] in {"download", "processing"} and task["status"] == "succeeded" and material_id in files and available(files[material_id]):
                    materials.setdefault(url, material_id)
        history = {r["url"]: dict(r) for r in conn.execute("SELECT * FROM video_link_history")}
        return materials, tasks, history

    def check_published(self, conn, url, allow_published=False):
        if allow_published:
            return
        history = self.snapshot(conn)[2].get(canonical(url), {})
        published_at = history.get('published_at') or history.get('manual_published_at')
        if published_at:
            raise PublishedVideo(published_at)

    @staticmethod
    def decorate(row, snapshot, tags=None):
        materials, tasks, history = snapshot
        url = row["url"]
        related = tasks.get(url, [])
        download = next((t for t in related if t["kind"] == "download"), None)
        publish = next((t for t in related if t["kind"] == "publish"), None)
        download = next((t for t in related if t["kind"] == "download" and t["status"] in {"queued", "running"}), download)
        publish = next((t for t in related if t["kind"] == "publish" and not t["result"].get("confirmed")
                        and t["status"] in {"unknown", "succeeded"}), publish)
        result = {**dict(row), **{k: v for k, v in history.get(url, {}).items() if k != "url"},
                  "material_id": materials.get(url), "embed_url": video_link(url)[2], "tags": tags or []}
        result['platform_published_at'] = result.get('published_at')
        result['published_at'] = result.get('published_at') or result.get('manual_published_at')
        for name, task in (("download", download), ("publish", publish)):
            result[name + "_task_id"] = task["id"] if task else None
            status = task["status"] if task else None
            if name == "publish" and task and status == "succeeded" and not task["result"].get("confirmed"):
                status = "unknown"
            result[name + "_status"] = status
        return result

    def get(self, favorite_id):
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM video_favorites WHERE id=?", (favorite_id,)).fetchone()
            if not row:
                raise KeyError("收藏不存在")
            return self.decorate(row, self.snapshot(conn), favorite_tags(conn, favorite_id))

    def list(self, q, source, status, page, page_size, tag_id=None, publication='all'):
        with self.store.connect() as conn:
            snapshot = self.snapshot(conn)
            tag_map = {}
            for link in conn.execute("SELECT l.favorite_id,t.id,t.name FROM favorite_tag_links l JOIN favorite_tags t ON t.id=l.tag_id ORDER BY t.name,t.id"):
                tag_map.setdefault(link["favorite_id"], []).append({"id": link["id"], "name": link["name"]})
            rows = [self.decorate(r, snapshot, tag_map.get(r["id"])) for r in conn.execute("SELECT * FROM video_favorites ORDER BY created_at DESC,id DESC")]
            rows = [r for r in rows if (not q or q.casefold() in (r["title"] + r["original_title"] + r["translated_title"] + r["url"] + r["note"] + ' '.join(t["name"] for t in r["tags"])).casefold())
                    and (tag_id is None or (not r["tags"] if tag_id == 0 else any(t["id"] == tag_id for t in r["tags"])))
                    and (not source or r["source"] == source)
                    and (status != "not_downloaded" or not r.get("downloaded_at"))
                    and (status != "not_published" or not r.get("published_at"))
                    and (status != "published" or r.get("published_at"))
                    and (publication != 'unpublished' or not r.get('published_at'))
                    and (publication != 'published' or r.get('published_at'))]
            start = (page - 1) * page_size
            return {"items": rows[start:start + page_size], "total": len(rows), "page": page, "page_size": page_size}


def register_favorite_routes(app, home, store, lock):
    library = Favorites(home, store)

    @app.get("/api/v2/favorite-tags", response_model=list[schemas.FavoriteTag])
    def tags(publication: Literal['all', 'unpublished', 'published'] = 'all'):
        with store.connect() as conn:
            count_expression = "l.favorite_id"
            if publication == "unpublished":
                count_expression = "CASE WHEN h.published_at IS NULL AND h.manual_published_at IS NULL THEN l.favorite_id END"
            elif publication == "published":
                count_expression = "CASE WHEN h.published_at IS NOT NULL OR h.manual_published_at IS NOT NULL THEN l.favorite_id END"
            return [dict(row) for row in conn.execute(f"""SELECT t.id,t.name,COUNT({count_expression}) AS count
                FROM favorite_tags t
                LEFT JOIN favorite_tag_links l ON l.tag_id=t.id
                LEFT JOIN video_favorites v ON v.id=l.favorite_id
                LEFT JOIN video_link_history h ON h.url=v.url
                GROUP BY t.id ORDER BY t.name,t.id""")]

    @app.post("/api/v2/favorite-tags", response_model=schemas.FavoriteTag, status_code=201)
    def add_tag(body: schemas.FavoriteTagInput):
        with lock, store.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO favorite_tags(name,created_at) VALUES(?,?)", (body.name, now()))
            row = conn.execute("SELECT id,name FROM favorite_tags WHERE name=?", (body.name,)).fetchone()
            count = conn.execute("SELECT COUNT(*) FROM favorite_tag_links WHERE tag_id=?", (row["id"],)).fetchone()[0]
            return {**dict(row), "count": count}

    @app.put("/api/v2/favorite-tags/{tag_id}", response_model=schemas.FavoriteTag)
    def rename_tag(tag_id: int, body: schemas.FavoriteTagInput):
        with lock, store.connect() as conn:
            try:
                if not conn.execute("UPDATE favorite_tags SET name=? WHERE id=?", (body.name, tag_id)).rowcount:
                    raise KeyError("标签不存在")
            except sqlite3.IntegrityError:
                raise Conflict("已存在同名标签，请使用其他名称") from None
            count = conn.execute("SELECT COUNT(*) FROM favorite_tag_links WHERE tag_id=?", (tag_id,)).fetchone()[0]
            return {"id": tag_id, "name": body.name, "count": count}

    @app.delete("/api/v2/favorite-tags/{tag_id}", status_code=204)
    def remove_tag(tag_id: int):
        with lock, store.connect() as conn:
            if not conn.execute("DELETE FROM favorite_tags WHERE id=?", (tag_id,)).rowcount:
                raise KeyError("标签不存在")
        return Response(status_code=204)

    @app.post("/api/v2/favorites/title-preview", response_model=schemas.FavoriteTitle)
    def title_preview(body: schemas.FavoriteTitleInput):
        return fetch_favorite_title(body.url)

    @app.get("/api/v2/favorites", response_model=schemas.FavoritePage)
    def favorites(q: str = Query("", max_length=200), source: str = "", status: str = "all",
                  page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  tag_id: int | None = Query(None, ge=0),
                  publication: Literal['all', 'unpublished', 'published'] = 'all'):
        return library.list(q, source, status, page, page_size, tag_id, publication)

    @app.post("/api/v2/favorites", response_model=schemas.Favorite, status_code=201)
    def add_favorite(body: schemas.FavoriteInput):
        url, source, _ = video_link(body.url)
        metadata = {"original_title": body.original_title, "translated_title": body.translated_title, "title_warning": body.title_warning}
        with store.connect() as conn:
            library.check_published(conn, url, body.allow_published)
            existing = conn.execute("SELECT id FROM video_favorites WHERE url=?", (url,)).fetchone()
        if not existing and body.auto_fetch and not (body.title or body.original_title or body.translated_title):
            metadata = fetch_favorite_title(url)
        title = body.title or (metadata["translated_title"] or metadata["original_title"])[:200]
        with lock, store.connect() as conn:
            library.check_published(conn, url, body.allow_published)
            inserted = conn.execute("""INSERT OR IGNORE INTO video_favorites
                (url,source,title,note,created_at,updated_at,original_title,translated_title,title_warning)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (url, source, title, body.note, now(), now(), metadata["original_title"], metadata["translated_title"], metadata["title_warning"])).rowcount
            favorite_id = conn.execute("SELECT id FROM video_favorites WHERE url=?", (url,)).fetchone()[0]
            set_favorite_tags(conn, favorite_id, body.tag_ids, replace=bool(inserted))
        return library.get(favorite_id)

    @app.get("/api/v2/favorites/{favorite_id}", response_model=schemas.Favorite)
    def favorite(favorite_id: int):
        return library.get(favorite_id)

    @app.put('/api/v2/favorites/{favorite_id}/publication', response_model=schemas.Favorite)
    def favorite_publication(favorite_id: int, body: schemas.FavoritePublicationInput):
        with lock, store.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT url FROM video_favorites WHERE id=?', (favorite_id,)).fetchone()
            if not row:
                raise KeyError('收藏不存在')
            if body.published:
                conn.execute('''INSERT INTO video_link_history(url,manual_published_at) VALUES(?,?)
                    ON CONFLICT(url) DO UPDATE SET manual_published_at=COALESCE(video_link_history.manual_published_at,excluded.manual_published_at)''',
                    (row['url'], now()))
            else:
                conn.execute('UPDATE video_link_history SET manual_published_at=NULL WHERE url=?', (row['url'],))
            conn.execute('UPDATE video_favorites SET updated_at=? WHERE id=?', (now(), favorite_id))
        store.event(None, 'favorites', {'id': favorite_id})
        return library.get(favorite_id)

    @app.put("/api/v2/favorites/{favorite_id}", response_model=schemas.Favorite)
    def edit_favorite(favorite_id: int, body: schemas.FavoriteEdit):
        with lock, store.connect() as conn:
            if not conn.execute("""UPDATE video_favorites SET title=?,note=?,updated_at=?,
                original_title=COALESCE(?,original_title),translated_title=COALESCE(?,translated_title),title_warning=COALESCE(?,title_warning)
                WHERE id=?""", (body.title, body.note, now(), body.original_title, body.translated_title, body.title_warning, favorite_id)).rowcount:
                raise KeyError("收藏不存在")
            if body.tag_ids is not None:
                set_favorite_tags(conn, favorite_id, body.tag_ids)
        return library.get(favorite_id)

    @app.delete("/api/v2/favorites/{favorite_id}", status_code=204)
    def remove_favorite(favorite_id: int):
        with lock, store.connect() as conn:
            if not conn.execute("DELETE FROM video_favorites WHERE id=?", (favorite_id,)).rowcount:
                raise KeyError("收藏不存在")
        return Response(status_code=204)

    @app.get("/api/v2/favorites/{favorite_id}/history", response_model=list[schemas.Task])
    def favorite_history(favorite_id: int):
        with store.connect() as conn:
            row = conn.execute("SELECT url FROM video_favorites WHERE id=?", (favorite_id,)).fetchone()
            if not row:
                raise KeyError("收藏不存在")
            return library.snapshot(conn)[1].get(row["url"], [])
