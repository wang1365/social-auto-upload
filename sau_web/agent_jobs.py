"""Expensive operations run in existing isolated workers, never in the supervisor."""

from __future__ import annotations

import json

from sau_core.logos import LogoLibrary
from sau_web import agent_media
from sau_web.adapters import PLATFORMS
from sau_web.agent_harness import ask


def rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args)]


def context(worker):
    p = worker.task["payload"]
    with worker.store.connect() as c:
        history = c.execute("SELECT messages FROM agent_sessions WHERE id=?", (p["session_id"],)).fetchone()
        return {
            "history": json.loads(history[0])[-10:] if history else [],
            "message": p["message"],
            "material_ids": p["material_ids"],
            "platforms": PLATFORMS,
            "accounts": rows(c, "SELECT id,userName,type,status FROM user_info"),
            "logos": [
                {"name": r["name"], "asset_id": r["asset_id"]} for r in LogoLibrary(worker.home).list()
            ],
            "music": rows(c, "SELECT id,name FROM audio_assets ORDER BY id DESC LIMIT 40"),
            "materials": rows(
                c,
                "SELECT id,filename,video_title FROM file_records WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(p["material_ids"]),),
            ),
            "subscriptions": rows(c, "SELECT id,url,enabled FROM channel_subscriptions LIMIT 60"),
            "recent": rows(c, "SELECT id,status FROM workflow_runs ORDER BY id DESC LIMIT 15"),
            "candidates": rows(
                c, "SELECT id,title,score,reason FROM video_candidates ORDER BY id DESC LIMIT 10"
            ),
        }


def lookup(c, tool, query):
    # Return display fields only. Task payloads can include login QR codes,
    # original URLs and local asset references.
    if tool == "search_materials":
        return rows(
            c,
            """SELECT id,filename,video_title FROM file_records
            WHERE instr(filename,?) OR instr(video_title,?) ORDER BY id DESC LIMIT 20""",
            (query, query),
        )
    if tool == "get_task_status":
        return rows(
            c,
            """SELECT id,title,status,paused FROM workflow_runs
            WHERE CAST(id AS TEXT)=? OR instr(title,?) ORDER BY id DESC LIMIT 20""",
            (query, query),
        )
    if tool == "list_candidates":
        return rows(
            c,
            """SELECT id,title,score,reason,status FROM video_candidates
            WHERE instr(title,?) ORDER BY id DESC LIMIT 20""",
            (query,),
        )
    if tool == "get_publish_results":
        return rows(
            c,
            """SELECT w.id,w.title,t.account_id,t.status,
            json_extract(t.result,'$.confirmed') confirmed FROM workflow_runs w
            JOIN publish_reviews p ON p.run=w.id JOIN json_each(p.batches) j
            JOIN web_tasks t ON t.id=j.value WHERE CAST(w.id AS TEXT)=? OR instr(w.title,?)
            ORDER BY w.id DESC LIMIT 20""",
            (query, query),
        )
    raise ValueError("未知查询工具")


def work(worker):
    p = worker.task["payload"]
    op = p["op"]

    def model(name, data):
        return ask(worker.home, worker.store, name, data)

    if op == "scan":
        return agent_media.scan(worker.services, p)
    if op == "score":
        return agent_media.score(worker.services, p, lambda data: model("score", data))
    if op == "detect":
        row = worker.material()
        path = worker.services.safe_relative_file(worker.services.VIDEO_DIR, row["file_path"])
        return agent_media.detect(path, p.get("prior"))
    if op == "copy":
        row = worker.material()
        subtitle = ""
        subtitle_path = row.get("subtitle_path")
        if subtitle_path:
            path = worker.services.safe_relative_file(worker.services.VIDEO_DIR, subtitle_path)
            try:
                subtitle = path.read_text(encoding="utf-8", errors="ignore")[:12000]
            except OSError:
                pass
        video_path = worker.services.safe_relative_file(worker.services.VIDEO_DIR, row["file_path"])
        data = {
            "title": row.get("video_title") or row["filename"],
            "description": (row.get("video_description") or "")[:1500],
            "instructions": p["instructions"],
            "resolution": row.get("video_resolution") or "",
            "subtitle": subtitle,
            "frame_evidence": agent_media.model_media_context(video_path).get("frames", []),
        }
        copies = model("copy", data)
        with worker.store.connect() as c:
            file = c.execute("SELECT file_path FROM file_records WHERE id=?", (p["final_id"],)).fetchone()
        if file is None:
            raise ValueError("成片已不存在")
        final = worker.services.safe_relative_file(worker.services.VIDEO_DIR, file[0])
        seconds = agent_media.suggest_cover(final)
        if seconds is not None:
            from sau_web.covers import Covers

            try:
                cover = Covers(worker.home).create(p["final_id"], final, seconds)
            except ValueError:
                pass  # A missing cover must not discard already generated copy.
            else:
                for platform, copy in copies.items():
                    if platform != "2":
                        copy["cover_id"] = cover["id"]
        return {"copies": copies}
    if op == "chat":
        data = context(worker)
        plan = model("chat", data)
        if plan.get("lookups"):
            with worker.store.connect() as c:
                data["results"] = [{**q, "rows": lookup(c, **q)} for q in plan["lookups"]]
            # A query result is untrusted. The second turn can only summarize it.
            return {"message": model("answer", data)["message"]}
        return plan
    if op == "test":
        return {"message": model("chat", {"message": "请只在 message 中回复连接成功"})["message"]}
    raise ValueError("未知智能运营步骤")
