"""Video bookmarks and durable, receipt-based source history. No remote requests."""
from urllib.parse import urlsplit, urlunsplit, parse_qs

from fastapi import Query
from fastapi.responses import Response

from sau_web import schemas
from sau_web.store import now
from sau_web.youtube_urls import youtube_video_url, YOUTUBE_HOSTS
from myUtils.telegram_downloader import telegram_video_url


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

    @staticmethod
    def decorate(row, snapshot):
        materials, tasks, history = snapshot
        url = row["url"]
        related = tasks.get(url, [])
        download = next((t for t in related if t["kind"] == "download"), None)
        publish = next((t for t in related if t["kind"] == "publish"), None)
        download = next((t for t in related if t["kind"] == "download" and t["status"] in {"queued", "running"}), download)
        publish = next((t for t in related if t["kind"] == "publish" and not t["result"].get("confirmed")
                        and t["status"] in {"unknown", "succeeded"}), publish)
        result = {**dict(row), **{k: v for k, v in history.get(url, {}).items() if k != "url"},
                  "material_id": materials.get(url), "embed_url": video_link(url)[2]}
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
            return self.decorate(row, self.snapshot(conn))

    def list(self, q, source, status, page, page_size):
        with self.store.connect() as conn:
            snapshot = self.snapshot(conn)
            rows = [self.decorate(r, snapshot) for r in conn.execute("SELECT * FROM video_favorites ORDER BY created_at DESC,id DESC")]
            rows = [r for r in rows if (not q or q.casefold() in (r["title"] + r["url"] + r["note"]).casefold())
                    and (not source or r["source"] == source)
                    and (status != "not_downloaded" or not r.get("downloaded_at"))
                    and (status != "not_published" or not r.get("published_at"))
                    and (status != "published" or r.get("published_at"))]
            start = (page - 1) * page_size
            return {"items": rows[start:start + page_size], "total": len(rows), "page": page, "page_size": page_size}


def register_favorite_routes(app, home, store, lock):
    library = Favorites(home, store)

    @app.get("/api/v2/favorites", response_model=schemas.FavoritePage)
    def favorites(q: str = Query("", max_length=200), source: str = "", status: str = "all",
                  page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        return library.list(q, source, status, page, page_size)

    @app.post("/api/v2/favorites", response_model=schemas.Favorite, status_code=201)
    def add_favorite(body: schemas.FavoriteInput):
        url, source, _ = video_link(body.url)
        with lock, store.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO video_favorites(url,source,title,note,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                         (url, source, body.title, body.note, now(), now()))
            favorite_id = conn.execute("SELECT id FROM video_favorites WHERE url=?", (url,)).fetchone()[0]
        return library.get(favorite_id)

    @app.get("/api/v2/favorites/{favorite_id}", response_model=schemas.Favorite)
    def favorite(favorite_id: int):
        return library.get(favorite_id)

    @app.put("/api/v2/favorites/{favorite_id}", response_model=schemas.Favorite)
    def edit_favorite(favorite_id: int, body: schemas.FavoriteEdit):
        with lock, store.connect() as conn:
            if not conn.execute("UPDATE video_favorites SET title=?,note=?,updated_at=? WHERE id=?", (body.title, body.note, now(), favorite_id)).rowcount:
                raise KeyError("收藏不存在")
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
