"""Local orchestration. Commit each transition together with its child task."""

from __future__ import annotations

import json
import re
import shutil
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from myUtils.video_processor import (
    normalize_video_processing_config,
    normalize_watermark_regions,
)
from sau_core.logos import LogoLibrary
from sau_web import agent_harness
from sau_web import agent_models as models
from sau_web.agent_harness import dumps, settings
from sau_web.audio import AudioLibrary
from sau_web.favorites import canonical, material_url
from sau_web.store import Conflict, now


def one(c, sql, args):
    row = c.execute(sql, args).fetchone()
    if row is None:
        raise KeyError("记录不存在")
    return dict(row)


def known(c, url):
    return c.execute(
        """SELECT 1 FROM video_link_history WHERE url=?
        AND (published_at IS NOT NULL OR manual_published_at IS NOT NULL OR downloaded_at IS NOT NULL)
        UNION ALL SELECT 1 FROM workflow_runs WHERE url=? AND status!='cancelled'
        UNION ALL SELECT 1 FROM web_tasks WHERE kind='download' AND status IN ('queued','running')
        AND json_extract(payload,'$.url')=? LIMIT 1""",
        (url, url, url),
    ).fetchone()


def enqueue(store, c, op, title, payload, material=None):
    return store._insert(c, "agent", title, dict(payload, op=op), material_id=material)


def terminal(c, task):
    if not task:
        return None
    row = c.execute("SELECT status,error,result FROM web_tasks WHERE id=?", (task,)).fetchone()
    if not row:
        return {"status": "failed", "error": "关联任务已被删除"}
    if row["status"] in {"running", "queued"}:
        return None
    return {**row, "result": json.loads(row["result"])}


def validate_recipe(home, store, c, recipe):
    if recipe.logo_id:
        LogoLibrary(home).path(recipe.logo_id)
    if recipe.audio_edit:
        AudioLibrary(home, store).validate_edit(recipe.audio_edit.model_dump())
    for account in recipe.account_ids:
        one(c, "SELECT id FROM user_info WHERE id=?", (account,))


def config_for(home, recipe, regions):
    if recipe.use_defaults:
        from sau_core.services import get_video_processing_settings

        config = get_video_processing_settings()
    else:
        config = {
            k: False
            for k in (
                "trimEnabled",
                "speedEnabled",
                "cropEnabled",
                "pinkFilterEnabled",
                "lightSweep",
                "frameDropEnabled",
                "edgeGuardEnabled",
            )
        }
    overlay = None
    if recipe.logo_id:
        overlay = {
            "assetId": recipe.logo_id,
            "x": recipe.logo_x,
            "y": recipe.logo_y,
            "width": recipe.logo_width,
            "opacity": recipe.logo_opacity,
        }
    config.update(
        watermarkEnabled=bool(regions),
        watermarkRegions=regions,
        logoEnabled=bool(overlay),
        logoOverlay=overlay,
    )
    return LogoLibrary(home).validate_config(normalize_video_processing_config(config))


class Automation:
    def __init__(self, home, store):
        self.home, self.store = home, store

    @staticmethod
    def shanghai_zone():
        try:
            return ZoneInfo("Asia/Shanghai")
        except Exception:
            return timezone(timedelta(hours=8))

    @contextmanager
    def write(self):
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            yield c
            self.store._event(c, None, "automation", {})

    def space(self, c):
        if shutil.disk_usage(self.home).free < settings(c).reserve_mb * 1024**2:
            raise ValueError("可用磁盘空间低于智能运营预留值")

    def start(self, c, body, subscription=None, title=None):
        validate_recipe(self.home, self.store, c, body.recipe)
        url, original = body.url, body.material_id
        if original:
            row = one(c, "SELECT * FROM file_records WHERE id=?", (original,))
            title = row["video_title"] or row["filename"]
            url = material_url(c, original)
            if (
                url
                and c.execute(
                    "SELECT 1 FROM video_link_history WHERE url=? AND (published_at IS NOT NULL OR manual_published_at IS NOT NULL)",
                    (url,),
                ).fetchone()
            ):
                raise Conflict("来源已发布，请在发布中心核实")
        elif known(c, url):
            raise Conflict("该视频已有下载、发布或智能任务记录，请从素材库选择原片")
        self.space(c)
        run = c.execute(
            """INSERT INTO workflow_runs(url,title,original,recipe,subscription,status,created_at)
            VALUES(?,?,?,?,?,'new',?)""",
            (url, title or url, original, body.recipe.model_dump_json(), subscription, now()),
        ).lastrowid
        self.advance(c, run)
        return run

    def advance(self, c, run):
        r = one(c, "SELECT * FROM workflow_runs WHERE id=?", (run,))
        recipe = models.Recipe.model_validate_json(r["recipe"])
        source = r["original"]
        if not source:
            self.space(c)
            stage = "download"
            task = self.store._insert(
                c,
                "download",
                r["title"],
                {
                    "url": r["url"],
                    "preprocess": False,
                    "subtitles": False,
                    "publish_jobs": [],
                    "automation": run,
                    "source": "telegram" if "t.me/" in r["url"] else "youtube",
                },
            )
        elif recipe.detect and r["regions"] is None:
            stage = "detect"
            prior = c.execute(
                "SELECT regions FROM channel_subscriptions WHERE id=?", (r["subscription"],)
            ).fetchone()
            task = enqueue(
                self.store,
                c,
                stage,
                "识别固定水印",
                {"prior": json.loads(prior[0] or "[]") if prior else []},
                source,
            )
        elif not r["final"] and (
            recipe.use_defaults or recipe.logo_id or recipe.audio_edit or json.loads(r["regions"] or "[]")
        ):
            stage = "processing"
            self.space(c)
            validate_recipe(self.home, self.store, c, recipe)
            regions = normalize_watermark_regions(json.loads(r["regions"] or "[]"))
            cfg = (
                config_for(self.home, recipe, regions)
                if recipe.use_defaults or recipe.logo_id or regions
                else None
            )
            task = self.store._insert(
                c,
                stage,
                r["title"],
                {
                    "material_id": source,
                    "config": cfg,
                    "automation": run,
                    "audio_edit": recipe.audio_edit.model_dump() if recipe.audio_edit else None,
                },
                material_id=source,
            )
        else:
            stage = "copy"
            c.execute("UPDATE workflow_runs SET final=coalesce(final,original) WHERE id=?", (run,))
            final_id = r["final"] or source
            task = enqueue(
                self.store,
                c,
                stage,
                "生成多平台文案与推荐封面",
                {"instructions": recipe.instructions, "final_id": final_id},
                source,
            )
        c.execute("INSERT INTO workflow_steps VALUES(?,?,?,?)", (run, task, stage, now()))
        c.execute("UPDATE workflow_runs SET status=?,task=?,error=NULL WHERE id=?", (stage, task, run))

    def complete(self, c, r, result):
        run = r["id"]
        if r["status"] == "download":
            row = one(c, "SELECT * FROM file_records WHERE id=?", (result["materialId"],))
            c.execute(
                "UPDATE workflow_runs SET original=?, title=? WHERE id=?",
                (row["id"], row["video_title"] or row["filename"], run),
            )
        elif r["status"] == "detect":
            regions = normalize_watermark_regions(result["regions"])
            c.execute("UPDATE workflow_runs SET regions=? WHERE id=?", (dumps(regions), run))
            if result["requires_review"] or not regions:
                c.execute("UPDATE workflow_runs SET status='correct',task=NULL WHERE id=?", (run,))
                return
        elif r["status"] == "processing":
            if result["materialId"] == r["original"]:
                raise ValueError("未生成独立成片")
            one(c, "SELECT id FROM file_records WHERE id=?", (result["materialId"],))
            c.execute("UPDATE workflow_runs SET final=? WHERE id=?", (result["materialId"], run))
        elif r["status"] == "copy":
            c.execute(
                "INSERT OR REPLACE INTO publish_reviews(run,copies) VALUES(?,?)",
                (run, dumps(result["copies"])),
            )
            c.execute("UPDATE workflow_runs SET status='review',task=NULL WHERE id=?", (run,))
            return
        self.advance(c, run)

    def scan(self, c, sub, history=False, *, trigger="manual"):
        if sub["task"]:
            return sub["task"]
        rule = json.loads(sub["config"])
        task = enqueue(
            self.store,
            c,
            "scan",
            ("补采频道历史" if history else "检查频道更新") + " · " + rule["url"].split("/")[-1],
            {
                "trigger": trigger,
                "config": rule,
                "history": history,
                "cursor": json.loads(sub["cursor"]) if sub["cursor"] else None,
            },
        )
        c.execute("UPDATE channel_subscriptions SET task=?,error=NULL WHERE id=?", (task, sub["id"]))
        return task

    def subscriptions(self, c):
        for s in c.execute(
            "SELECT * FROM channel_subscriptions WHERE task IS NOT NULL OR (enabled AND next_scan<=?)",
            (time.time(),),
        ).fetchall():
            if not s["task"]:
                self.scan(c, s, trigger="scheduled")
                continue
            t = terminal(c, s["task"])
            if not t:
                continue
            delay = json.loads(s["config"])["interval"] * 60
            c.execute(
                "UPDATE channel_subscriptions SET task=NULL,next_scan=? WHERE id=?",
                (time.time() + delay, s["id"]),
            )
            if t["status"] != "succeeded":
                c.execute(
                    "UPDATE channel_subscriptions SET error=? WHERE id=?",
                    (t["error"] or "扫描已停止", s["id"]),
                )
                continue
            data = t["result"]
            added = 0
            for item in data["items"]:
                if known(c, item["url"]):
                    item["outcome"] = "known"
                    continue
                inserted = c.execute(
                    """INSERT OR IGNORE INTO video_candidates(subscription,url,title,status,created_at)
                    VALUES(?,?,?,'new',?)""",
                    (s["id"], item["url"], item["title"], now()),
                ).rowcount
                item["outcome"] = "added" if inserted else "duplicate"
                added += inserted
            # Save the actual insert count atomically with the cursor, including zero-result scans.
            data["added"] = added
            c.execute("UPDATE web_tasks SET result=? WHERE id=?", (dumps(data), s["task"]))
            c.execute(
                "UPDATE channel_subscriptions SET cursor=?,checked=? WHERE id=?",
                (dumps(data["cursor"]), now(), s["id"]),
            )

    def scheduled_scans(self, c):
        """Run enabled subscriptions once at each configured Shanghai slot."""
        config = settings(c)
        if not config.schedule_enabled:
            return
        local = datetime.now(self.shanghai_zone())
        slot = local.strftime("%Y-%m-%d %H:%M")
        if local.strftime("%H:%M") not in config.schedule_times:
            return
        marker = c.execute("SELECT value FROM agent_preferences WHERE id=2").fetchone()
        if marker and marker[0] == slot:
            return
        c.execute("INSERT OR REPLACE INTO agent_preferences(id,value) VALUES(2,?)", (slot,))
        for sub in c.execute("SELECT * FROM channel_subscriptions WHERE enabled=1 AND task IS NULL").fetchall():
            self.scan(c, sub, trigger="scheduled")

    def candidates(self, c):
        active = c.execute("SELECT count(*) FROM video_candidates WHERE status='scoring'").fetchone()[0]
        items = c.execute("""SELECT v.*,s.config FROM video_candidates v JOIN channel_subscriptions s
                ON v.subscription=s.id WHERE v.status='scoring' OR (s.enabled AND v.status IN ('new','ready'))
                ORDER BY v.score DESC, v.id""").fetchall()
        if not items:
            return
        config = settings(c)
        slots = (
            min(3, config.daily_calls - agent_harness.usage(c))
            if not agent_harness.configuration_error(config)
            else 0
        )
        for item in items:
            key = item["id"]
            rule = models.Subscription.model_validate_json(item["config"])
            if item["status"] == "scoring":
                t = terminal(c, item["task"])
                if not t:
                    continue
                if t["status"] != "succeeded":
                    c.execute(
                        "UPDATE video_candidates SET status='failed',reason=? WHERE id=?",
                        (t["error"] or "选题中断", key),
                    )
                    continue
                d = t["result"]
                status = (
                    "ready" if d["score"] >= rule.threshold else ("hold" if d["score"] >= 60 else "skipped")
                )
                c.execute(
                    """UPDATE video_candidates SET status=?,title=?,description=?,duration=?,score=?,reason=?
                    WHERE id=?""",
                    (status, d["title"], d["description"], d["duration"], d["score"], d["reason"], key),
                )
            elif known(c, item["url"]):
                c.execute("UPDATE video_candidates SET status='skipped',reason='已有记录' WHERE id=?", (key,))
            elif item["status"] == "new" and active < slots:
                task = enqueue(
                    self.store, c, "score", "评估选题", {"config": rule.model_dump(), "video": item["url"]}
                )
                c.execute("UPDATE video_candidates SET status='scoring',task=? WHERE id=?", (task, key))
                active += 1
            elif item["status"] == "ready":
                used = c.execute(
                    """SELECT count(*) FROM workflow_runs WHERE subscription=?
                    AND date(created_at,'localtime')=date('now','localtime')""",
                    (item["subscription"],),
                ).fetchone()[0]
                if used >= rule.daily_limit:
                    continue
                try:
                    self.start(
                        c,
                        models.Start(url=item["url"], recipe=rule.recipe),
                        item["subscription"],
                        item["title"],
                    )
                    c.execute("UPDATE video_candidates SET status='started' WHERE id=?", (key,))
                except (ValueError, KeyError) as exc:
                    c.execute(
                        "UPDATE video_candidates SET status='failed',reason=? WHERE id=?", (str(exc), key)
                    )

    def chat(self, c, t):
        p = json.loads(t["payload"])
        session = p["session_id"]
        row = one(c, "SELECT messages FROM agent_sessions WHERE id=?", (session,))
        history = json.loads(row["messages"])
        answer = {"role": "assistant", "message": t["error"] or "对话已中断"}
        if t["status"] == "succeeded":
            data = models.Decision.model_validate_json(t["result"])
            answer["message"] = data.message
            if data.subscription:
                answer["subscription"] = data.subscription.model_dump()
            urls = {
                canonical(v.rstrip("，。！）)")) for v in re.findall(r"https?://[^\s，。]+", p["message"])
            }
            ids = []
            try:
                c.execute("SAVEPOINT commands")
                for body in data.prepare:
                    if (body.url and body.url not in urls) or (
                        body.material_id and body.material_id not in p["material_ids"]
                    ):
                        raise ValueError("请在当前消息附上视频链接或选择素材")
                    ids.append(self.start(c, body))
                for sub in set(data.scan):
                    self.scan(
                        c, one(c, "SELECT * FROM channel_subscriptions WHERE id=? AND enabled=1", (sub,)),
                        trigger="chat",
                    )
                answer["runs"] = ids
            except (ValueError, KeyError) as exc:
                c.execute("ROLLBACK TO commands")
                answer["message"] = "未创建任务：" + str(exc)
            finally:
                c.execute("RELEASE commands")
        history.extend([{"role": "user", "message": p["message"]}, answer])
        c.execute(
            "UPDATE agent_sessions SET messages=?,updated_at=? WHERE id=?", (dumps(history), now(), session)
        )
        c.execute("UPDATE web_tasks SET payload=json_set(payload,'$.handled',1) WHERE id=?", (t["id"],))

    def tick(self):
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            for task in c.execute("""SELECT * FROM web_tasks WHERE kind='agent' AND status NOT IN ('queued','running')
                    AND json_extract(payload,'$.op')='chat' AND json_extract(payload,'$.handled') IS NULL""").fetchall():
                self.chat(c, task)
            self.subscriptions(c)
            self.scheduled_scans(c)
            self.candidates(c)
            c.execute(
                "UPDATE workflow_runs SET status='publishing' WHERE status='scheduled' AND coalesce(schedule_at,0)<=?",
                (time.time(),),
            )
            # A completed task can be reconciled immediately even when its
            # scheduled timestamp is still in the future. This covers recovery
            # and externally completed test/simulation receipts without letting
            # queued platform work bypass the runtime schedule gate.
            for scheduled in c.execute(
                """SELECT w.id,p.batches FROM workflow_runs w
                   JOIN publish_reviews p ON p.run=w.id
                   WHERE w.status='scheduled'"""
            ).fetchall():
                batch_tasks = [terminal(c, key) for key in json.loads(scheduled["batches"])]
                if batch_tasks and all(batch_tasks):
                    c.execute("UPDATE workflow_runs SET status='publishing' WHERE id=?", (scheduled["id"],))
            for r in c.execute(
                """SELECT * FROM workflow_runs WHERE paused=0 AND task IS NOT NULL"""
            ).fetchall():
                t = terminal(c, r["task"])
                if not t:
                    continue
                try:
                    if t["status"] != "succeeded":
                        raise ValueError(t["error"] or "步骤已中断，请恢复")
                    self.complete(c, r, t["result"])
                except (ValueError, KeyError) as exc:
                    c.execute(
                        "UPDATE workflow_runs SET status='failed',error=?,task=NULL WHERE id=?",
                        (str(exc), r["id"]),
                    )
            publishing = c.execute("""SELECT w.id,p.batches FROM workflow_runs w JOIN publish_reviews p ON p.run=w.id
                    WHERE w.status='publishing'""").fetchall()
            for r in publishing:
                tasks = [terminal(c, k) for k in json.loads(r["batches"])]
                if not all(tasks):
                    continue
                status = "published"
                if tasks and all(t["status"] == "succeeded" and t["result"].get("simulated") for t in tasks):
                    status = "simulated"
                elif any(
                    t["status"] == "unknown"
                    or (t["status"] == "succeeded" and not t["result"].get("confirmed"))
                    for t in tasks
                ):
                    status = "unknown"
                elif any(t["status"] != "succeeded" for t in tasks):
                    status = "publish_failed"
                c.execute("UPDATE workflow_runs SET status=? WHERE id=?", (status, r["id"]))
            if c.total_changes:
                self.store._event(c, None, "automation", {})
