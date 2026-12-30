"""Local, session-protected controls. Publishing is only exposed to the reviewer."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Literal

from fastapi import APIRouter, Query

from myUtils.video_processor import normalize_watermark_regions
from sau_web import agent_models as m
from sau_web import schemas
from sau_web import agent_harness
from sau_web.agent_harness import dumps, settings
from sau_web.agent_jobs import rows
from sau_web.automation import Automation, enqueue, one, validate_recipe
from sau_web.store import Conflict, now


def scan_records(c, sub, *, limit=1, offset=0):
    records = rows(c, """
        SELECT id,status,created_at,updated_at,error,
            json_extract(payload,'$.trigger') AS source,
            json_extract(payload,'$.history') AS backfill,
            json_type(payload,'$.cursor')='null' AS initial,
            json_extract(result,'$.inspected') AS inspected,
            json_array_length(result,'$.baseline') AS baseline_count,
            json_array_length(result,'$.items') AS found,
            json_extract(result,'$.added') AS added
        FROM web_tasks WHERE kind='agent' AND json_extract(payload,'$.op')='scan'
          AND json_extract(payload,'$.config.url')=?
        ORDER BY created_at DESC LIMIT ? OFFSET ?
    """, (sub["url"], limit, offset))
    for record in records:
        # Workers finish before the supervisor commits deduplication and candidate creation.
        if record["id"] == sub["task"] and record["status"] == "succeeded":
            record["status"] = "processing"
    return records


def register_automation(app, home, store, lock, prepare_batch, account, runtime):
    router = APIRouter(prefix="/api/v2")
    engine = Automation(home, store)
    app.state.automation = engine

    def shanghai_zone():
        try:
            return ZoneInfo("Asia/Shanghai")
        except Exception:
            return timezone(timedelta(hours=8))

    def next_schedule(config):
        if not config.schedule_enabled:
            return time.time()
        zone = shanghai_zone()
        current = datetime.now(zone)
        options = []
        for day in range(0, 3):
            date = (current + timedelta(days=day)).date()
            for value in config.schedule_times:
                hour, minute = map(int, value.split(":"))
                candidate = datetime(date.year, date.month, date.day, hour, minute, tzinfo=zone)
                if candidate > current:
                    options.append(candidate)
        return min(options).timestamp()

    @router.get("/agent/settings")
    def get_settings():
        with store.connect() as c:
            return agent_harness.public_settings(c)

    @router.put("/agent/settings")
    def save_settings(body: m.Settings):
        with engine.write() as c:
            agent_harness.save_settings(c, body)
        return get_settings()

    @router.get("/agent/usage")
    def usage_stats():
        with store.connect() as c:
            return agent_harness.usage_stats(c)

    @router.put("/accounts/{key}/automation")
    def account_automation(key: int, body: m.AccountAutomation):
        with engine.write() as c:
            row = one(c, "SELECT * FROM user_info WHERE id=?", (key,))
            c.execute("UPDATE user_info SET automation_enabled=? WHERE id=?", (body.enabled, key))
            result = {**row, "automation_enabled": bool(body.enabled)}
        store.event(None, "accounts", {})
        return result

    @router.post("/agent/test")
    def test():
        with store.connect() as c:
            agent_harness.require_config(settings(c))
        return {"id": store.create("agent", "测试智能体连接", {"op": "test"})}

    @router.get("/agent/templates")
    def templates():
        with store.connect() as c:
            return [
                {"name": r["name"], "recipe": json.loads(r["recipe"])}
                for r in c.execute("SELECT * FROM processing_templates ORDER BY name")
            ]

    @router.post("/agent/templates")
    def save_template(body: m.Template):
        with engine.write() as c:
            validate_recipe(home, store, c, body.recipe)
            c.execute(
                "INSERT OR REPLACE INTO processing_templates VALUES(?,?)",
                (body.name, body.recipe.model_dump_json()),
            )
        return templates()

    @router.get("/agent/sessions")
    def sessions():
        with store.connect() as c:
            result = rows(c, "SELECT * FROM agent_sessions ORDER BY updated_at DESC")
            pending = {
                r["session"]: r["message"]
                for r in c.execute("""SELECT json_extract(payload,'$.session_id') session,
                json_extract(payload,'$.message') message FROM web_tasks WHERE kind='agent'
                AND json_extract(payload,'$.op')='chat' AND json_extract(payload,'$.handled') IS NULL""")
            }
            return [
                {**r, "messages": json.loads(r["messages"]), "pending": pending.get(r["id"])} for r in result
            ]

    @router.post("/agent/chat", status_code=202)
    def chat(body: m.Chat):
        with engine.write() as c:
            agent_harness.require_config(settings(c))
            session = body.session_id or uuid.uuid4().hex
            if body.session_id:
                one(c, "SELECT id FROM agent_sessions WHERE id=?", (session,))
            else:
                c.execute("INSERT INTO agent_sessions VALUES(?,'[]',?)", (session, now()))
            if c.execute(
                """SELECT 1 FROM web_tasks WHERE kind='agent' AND json_extract(payload,'$.session_id')=?
                    AND json_extract(payload,'$.handled') IS NULL""",
                (session,),
            ).fetchone():
                raise Conflict("上一条消息正在处理")
            task = enqueue(store, c, "chat", "智能助手对话", {**body.model_dump(), "session_id": session})
            return {"session_id": session, "id": task}

    @router.get("/subscriptions")
    def subscriptions():
        with store.connect() as c:
            c.execute("BEGIN")
            subs = rows(c, """SELECT id,url,config,enabled,next_scan,task,error,checked
                              FROM channel_subscriptions ORDER BY id DESC""")
            for sub in subs:
                sub["config"] = json.loads(sub["config"])
                sub["last_scan"] = next(iter(scan_records(c, sub)), None)
            return subs

    @router.get("/subscriptions/{key}/scans")
    def scans(key: int, page: int = Query(1, ge=1, le=1000000)):
        with store.connect() as c:
            c.execute("BEGIN")
            sub = one(c, "SELECT url,task FROM channel_subscriptions WHERE id=?", (key,))
            records = scan_records(c, sub, limit=11, offset=(page - 1) * 10)
            return {"items": records[:10], "has_more": len(records) > 10}

    @router.get("/subscriptions/{key}/scans/{task}")
    def scan_items(key: int, task: str):
        with store.connect() as c:
            one(c, """SELECT t.id FROM web_tasks t JOIN channel_subscriptions s
                       ON s.url=json_extract(t.payload,'$.config.url')
                       WHERE s.id=? AND t.id=? AND t.kind='agent' AND json_extract(t.payload,'$.op')='scan'""",
                (key, task))
            return rows(c, """
                SELECT json_extract(item.value,'$.url') AS url, json_extract(item.value,'$.title') AS title,
                       json_extract(item.value,'$.outcome') AS outcome, v.status, v.score, v.reason
                FROM web_tasks t, json_each(t.result,
                    CASE WHEN json_type(t.result,'$.baseline')='array' THEN '$.baseline' ELSE '$.items' END) item
                LEFT JOIN video_candidates v ON v.url=json_extract(item.value,'$.url') AND v.subscription=?
                WHERE t.id=? ORDER BY item.key
            """, (key, task))

    @router.post("/subscriptions")
    def subscribe(body: m.Subscription):
        with lock, engine.write() as c:
            validate_recipe(home, store, c, body.recipe)
            if c.execute("SELECT 1 FROM channel_subscriptions WHERE url=?", (body.url,)).fetchone():
                raise Conflict("已订阅该频道，请编辑现有规则")
            sub = c.execute(
                "INSERT INTO channel_subscriptions(url,config) VALUES(?,?)",
                (body.url, body.model_dump_json()),
            ).lastrowid
            return {"id": sub}

    @router.put("/subscriptions/{key}")
    def edit_subscription(key: int, body: m.Subscription):
        with lock, engine.write() as c:
            sub = one(c, "SELECT * FROM channel_subscriptions WHERE id=?", (key,))
            if sub["url"] != body.url or sub["task"]:
                raise Conflict("不能更换频道或修改扫描中的订阅")
            validate_recipe(home, store, c, body.recipe)
            c.execute(
                "UPDATE channel_subscriptions SET config=?,next_scan=0 WHERE id=?",
                (body.model_dump_json(), key),
            )
            c.execute(
                "UPDATE video_candidates SET status='new' WHERE subscription=? AND status IN ('scoring','ready')",
                (key,),
            )
            return {"id": key}

    @router.post("/subscriptions/{key}/scan")
    def scan(key: int, history: bool = False):
        with engine.write() as c:
            sub = one(c, "SELECT * FROM channel_subscriptions WHERE id=?", (key,))
            return {"id": engine.scan(c, sub, history)}

    @router.post("/subscriptions/{key}/enabled")
    def enabled(key: int, value: bool):
        with engine.write() as c:
            one(c, "SELECT id FROM channel_subscriptions WHERE id=?", (key,))
            c.execute("UPDATE channel_subscriptions SET enabled=?,next_scan=0 WHERE id=?", (value, key))

    @router.get("/agent/candidates")
    def candidates():
        with store.connect() as c:
            return rows(c, "SELECT * FROM video_candidates ORDER BY id DESC LIMIT 500")

    @router.post("/agent/candidates/{key}/{action}")
    def choose(key: int, action: Literal["select", "skip", "retry"]):
        with engine.write() as c:
            r = one(c, "SELECT * FROM video_candidates WHERE id=?", (key,))
            if r["status"] in ("started", "scoring"):
                raise Conflict("该条目已进入执行队列")
            state = {"select": "ready", "skip": "skipped", "retry": "new"}[action]
            c.execute("UPDATE video_candidates SET status=? WHERE id=?", (state, key))

    @router.post("/watermark/detect")
    def detect(body: m.Detect):
        with engine.write() as c:
            one(c, "SELECT id FROM file_records WHERE id=?", (body.material_id,))
            return {"id": enqueue(store, c, "detect", "识别固定水印", {}, body.material_id)}

    @router.post("/workflows")
    def create(body: m.Start):
        with lock, engine.write() as c:
            return {"id": engine.start(c, body)}

    @router.get("/workflows")
    def workflows():
        with store.connect() as c:
            result = rows(
                c,
                """SELECT w.*,v.score,v.reason,p.batches,t.progress,t.phase FROM workflow_runs w
                LEFT JOIN web_tasks t ON t.id=w.task LEFT JOIN video_candidates v ON v.url=w.url
                LEFT JOIN publish_reviews p ON p.run=w.id ORDER BY w.id DESC LIMIT 500""",
            )
            for r in result:
                r["recipe"] = json.loads(r["recipe"])
                r["regions"] = json.loads(r["regions"] or "[]")
                r["receipts"] = rows(
                    c,
                    """SELECT id,status,phase,error,account_id FROM web_tasks
                    WHERE id IN (SELECT value FROM json_each(?))""",
                    (r.pop("batches") or "[]",),
                )
            return result

    @router.post("/workflows/{key}/correct")
    def correct(key: int, body: m.Correction):
        with lock, engine.write() as c:
            r = one(c, "SELECT * FROM workflow_runs WHERE id=?", (key,))
            if (
                r["status"] not in ("review", "correct", "failed")
                or r["version"] != body.version
                or not r["original"]
            ):
                raise Conflict("状态已改变，请刷新后重试")
            regions = normalize_watermark_regions(body.regions)
            recipe = body.recipe or m.Recipe.model_validate_json(r["recipe"])
            validate_recipe(home, store, c, recipe)
            c.execute(
                """UPDATE workflow_runs SET recipe=?,regions=?,version=version+1,paused=0,final=NULL
                        WHERE id=?""",
                (recipe.model_dump_json(), dumps(regions), key),
            )
            c.execute("DELETE FROM publish_reviews WHERE run=?", (key,))
            if r["subscription"]:
                c.execute(
                    "UPDATE channel_subscriptions SET regions=? WHERE id=?",
                    (dumps(regions), r["subscription"]),
                )
            engine.advance(c, key)

    @router.post("/workflows/{key}/republish")
    def republish(key: int):
        """Turn a simulated workflow into an explicitly approved real publish."""
        with lock, engine.write() as c:
            run = one(c, "SELECT * FROM workflow_runs WHERE id=?", (key,))
            if run["status"] != "simulated":
                raise Conflict("只有模拟完成的任务可以转为正式发布")
            if not run["final"]:
                raise Conflict("任务没有可发布的成片")
            config = settings(c)
            if config.simulation:
                raise Conflict("请先在助手设置中关闭模拟运行")
            if run["url"] and c.execute(
                """SELECT 1 FROM video_link_history WHERE url=?
                   AND (published_at IS NOT NULL OR manual_published_at IS NOT NULL)""",
                (run["url"],),
            ).fetchone():
                raise Conflict("该视频已有发布记录，请先核实")
            review = one(c, "SELECT copies,batches,approved FROM publish_reviews WHERE run=?", (key,))
            copies = json.loads(review["copies"] or "{}")
            recipe = m.Recipe.model_validate_json(run["recipe"])
            approved = json.loads(review["approved"] or "{}")
            saved_accounts = approved.get("item", {}).get("account_ids", [])
            account_ids = list(dict.fromkeys(saved_accounts or recipe.account_ids))
            if not account_ids:
                raise Conflict("任务没有保存发布账号")
            groups = {}
            for aid in account_ids:
                account_row = account(aid)
                if account_row["status"] != 1:
                    raise Conflict(f"账号 {aid} 登录已失效，请先登录")
                if not account_row["automation_enabled"]:
                    raise Conflict(f"账号 {aid} 未开启真实发布权限")
                groups.setdefault(str(account_row["type"]), []).append(aid)

            task_ids = []
            publish_at = time.time()
            for platform, accounts in groups.items():
                copy = copies.get(platform)
                if not copy:
                    raise ValueError("原任务缺少所选平台的文案")
                batch = schemas.PublishBatch(
                    request_key="republish-" + uuid.uuid4().hex,
                    account_ids=accounts,
                    items=[schemas.PublishItem(material_id=run["final"], **copy)],
                )
                fingerprint, jobs = prepare_batch(batch)
                for job in jobs:
                    targets = job.get("prepare", {}).get("publish_jobs", []) if job.get("prepare") else [job]
                    for target in targets:
                        target["automation"] = True
                        target["schedule_at"] = publish_at
                        target["simulation"] = False
                batch_id = store.insert_batch(c, batch.request_key, fingerprint, jobs)
                task_ids.extend(
                    row[0] for row in c.execute(
                        "SELECT id FROM web_tasks WHERE parent_id=?", (batch_id,)
                    )
                )

            c.execute(
                "UPDATE publish_reviews SET batches=? WHERE run=?",
                (dumps(task_ids), key),
            )
            c.execute(
                "UPDATE workflow_runs SET status='scheduled',schedule_at=?,simulation=0 WHERE id=?",
                (publish_at, key),
            )
            return {"task_ids": task_ids}

    @router.post("/workflows/{key}/{action}")
    def control(key: int, action: Literal["pause", "resume", "cancel"]):
        stop = None
        with lock, engine.write() as c:
            r = one(c, "SELECT * FROM workflow_runs WHERE id=?", (key,))
            if r["status"] in ("publishing", "published", "unknown", "publish_failed", "cancelled"):
                raise Conflict("当前任务已结束或已进入发布流程")
            if action == "cancel":
                stop = r["task"]
                c.execute("UPDATE workflow_runs SET status='cancelled',task=NULL WHERE id=?", (key,))
            elif action == "resume" and r["status"] == "failed":
                engine.advance(c, key)
            else:
                c.execute("UPDATE workflow_runs SET paused=? WHERE id=?", (action == "pause", key))
        if stop and store.get(stop)["status"] in ("running", "queued"):
            runtime.cancel(stop)

    @router.get("/reviews")
    def reviews():
        with store.connect() as c:
            config = settings(c)
            result = rows(
                c,
                """SELECT w.*,p.copies,v.score,v.reason FROM workflow_runs w
                JOIN publish_reviews p ON p.run=w.id LEFT JOIN video_candidates v ON v.url=w.url
                WHERE w.status='review' AND w.paused=0 ORDER BY w.id DESC""",
            )
            for r in result:
                for field in ("copies", "recipe", "regions"):
                    r[field] = json.loads(r[field] or "[]")
                r["account_ids"] = r["recipe"]["account_ids"]
                r["schedule_at"] = r.get("schedule_at") or next_schedule(config)
                r["simulation"] = config.simulation
            return result

    @router.post("/reviews/approve")
    def approve(body: m.Approve):
        # One transaction for the entire selection, including review snapshots.
        with lock, engine.write() as c:
            task_ids = []
            config = settings(c)
            for item in body.items:
                r = one(c, "SELECT * FROM workflow_runs WHERE id=?", (item.id,))
                if (
                    r["status"] != "review"
                    or r["paused"]
                    or item.version != r["version"]
                    or r["final"] != item.material_id
                ):
                    raise Conflict("审核版本已失效或已提交，请刷新列表")
                if (
                    r["url"]
                    and c.execute(
                        """SELECT 1 FROM video_link_history WHERE url=?
                        AND (published_at IS NOT NULL OR manual_published_at IS NOT NULL)""",
                        (r["url"],),
                    ).fetchone()
                ):
                    raise Conflict("该视频已有发布记录，请先核实")
                if c.execute(
                    """SELECT 1 FROM workflow_runs WHERE id<>?
                        AND (original=? OR url=?) AND status IN ('publishing','unknown','published')""",
                    (r["id"], r["original"], r["url"]),
                ).fetchone():
                    raise Conflict("该来源已有发布或待核实任务，请先到平台核实")
                groups = {}
                for aid in dict.fromkeys(item.account_ids):
                    groups.setdefault(str(account(aid)["type"]), []).append(aid)
                ids = []
                schedule_at = next_schedule(config)
                for platform, accounts in groups.items():
                    copy = item.copies.get(platform)
                    if not copy:
                        raise ValueError("请补充所选平台的文案")
                    batch = schemas.PublishBatch(
                        request_key="review-" + uuid.uuid4().hex,
                        account_ids=accounts,
                        items=[schemas.PublishItem(material_id=r["final"], **copy.model_dump())],
                    )
                    fingerprint, jobs = prepare_batch(batch)
                    for job in jobs:
                        targets = job.get("prepare", {}).get("publish_jobs", []) if job.get("prepare") else [job]
                        for target in targets:
                            target["automation"] = True
                            target["schedule_at"] = schedule_at
                            account_row = one(c, "SELECT automation_enabled FROM user_info WHERE id=?", (target["account_id"],))
                            target["simulation"] = bool(config.simulation or not account_row["automation_enabled"])
                    bid = store.insert_batch(c, batch.request_key, fingerprint, jobs)
                    ids.extend(
                        row[0] for row in c.execute("SELECT id FROM web_tasks WHERE parent_id=?", (bid,))
                    )
                c.execute(
                    "UPDATE publish_reviews SET approved=?,batches=? WHERE run=?",
                    (dumps({"at": now(), "item": item.model_dump()}), dumps(ids), item.id),
                )
                c.execute(
                    "UPDATE workflow_runs SET status='scheduled',approved_at=?,schedule_at=?,simulation=? WHERE id=?",
                    (now(), schedule_at, int(config.simulation), item.id),
                )
                task_ids.extend(ids)
            return {"task_ids": task_ids}

    app.include_router(router)
