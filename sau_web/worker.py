from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from sau_web.runtime import configure
from sau_web.store import Store


class Worker:
    def __init__(self, home, task_id):
        self.home = Path(home)
        self.services = configure(self.home)
        self.store = Store(self.services.DATABASE_PATH)
        self.task = self.store.get(task_id)
        self.id = task_id
        self.last_progress = 0.0

    def update(self, **kwargs):
        self.store.update(self.id, **kwargs)

    def record(self, message):
        # QR images, account cookies and download authentication must not enter logs.
        message = re.sub(r"data:image/[^\s]+", "[二维码]", str(message))
        message = re.sub(
            r"(?i)(cookie|authorization|token|password)[=:]\s*\S+",
            r"\1=[已隐藏]",
            message,
        )
        self.store.event(
            self.id,
            "log",
            {"message": self.services.strip_terminal_controls(message)[:3000]},
        )

    def account(self):
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_info WHERE id=?", (self.task["account_id"],)
            ).fetchone()
        if not row:
            raise ValueError("账号已删除")
        return dict(row)

    def material(self):
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT * FROM file_records WHERE id=?", (self.task["material_id"],)
            ).fetchone()
        if not row:
            raise ValueError("素材已删除")
        return dict(row)

    def progress(self, event):
        data = event.get("data", {})
        stamp = time.monotonic()
        if stamp - self.last_progress < 0.75 and data.get("status") not in {
            "success",
            "failed",
        }:
            return
        self.last_progress = stamp
        phase = data.get("progressText") or "执行中"
        if data.get("status") not in {"success", "failed"}:
            percent = (
                None
                if event.get("type") == "processing"
                else data.get("progressPercent")
            )
            self.update(phase=phase, progress=percent, result=data)

    def download(self):
        worker = self

        class ProcessingBridge:
            def create_task(self, material_id, source_path, filename, callback=None):
                payload = {
                    "material_id": material_id,
                    "config": worker.services.get_video_processing_settings(),
                }
                return worker.store.create(
                    "processing",
                    filename,
                    payload,
                    material_id=material_id,
                    parent_id=worker.id,
                )

        service = self.services.DownloadService(ProcessingBridge())
        payload = self.task["payload"]
        # This submission owns its processing choice; do not start an unrelated
        # automatic processing job or publish the original while processing runs.
        if "preprocess" in payload:
            service.auto_process = False
            service.embed_subtitles = False
        if payload.get("source") == "telegram":
            internal = service.create_telegram_download_task(payload["url"], background=False)
            service._process_telegram_download(internal, payload["url"], self.progress)
        else:
            internal = service.create_youtube_download_task(
                payload["url"], False, background=False
            )
            service._process_youtube_download(
                internal, payload["url"], False, self.progress
            )
        result = service.get_youtube_task(internal)
        if result["status"] == "failed":
            if result.get("failure"):
                self.record(result["failure"]["message"])
                self.record(result["failure"]["detail"])
            self.update(
                status="failed",
                phase="下载失败",
                error=result.get("errorMessage"),
                detail=result.get("errorDetail"),
                result=result,
            )
        else:
            if payload.get("preprocess"):
                source_id = result["materialId"]
                with self.store.connect() as conn:
                    source = conn.execute("SELECT * FROM file_records WHERE id=?", (source_id,)).fetchone()
                if not source:
                    raise ValueError("下载素材不存在，无法进行预处理")
                self.update(phase="正在预处理，完成后发布" if payload.get("publish_jobs") else "正在预处理", progress=None, result=result)
                processor = self.services.ProcessingService()
                processing_id = processor.create_task(
                    source_id, source["file_path"], source["filename"],
                    background=False, config=payload["processing_config"],
                )
                def progress(event):
                    data = event.get("data", {})
                    self.update(phase="预处理 · " + (data.get("progressText") or "处理中"),
                        progress=data.get("progressPercent"))
                processor._process_task(processing_id, progress)
                processed = processor.get_task(processing_id)
                if processed["status"] != "success" or not processed.get("processedMaterialId"):
                    self.update(status="failed", phase="预处理失败，未发布" if payload.get("publish_jobs") else "预处理失败",
                        error=processed.get("errorMessage") or "预处理未生成可发布素材",
                        result={**result, "processing": processed})
                    return
                result = {**result, "sourceMaterialId": source_id,
                    "materialId": processed["processedMaterialId"], "processing": processed}
            result = self.apply_audio(result)
            self.store.finish_download(self.id, result)

    def apply_audio(self, result):
        edit = self.task["payload"].get("audio_edit")
        if not edit:
            return result
        from sau_web.audio import AudioLibrary
        self.update(phase="正在合成背景音乐", progress=None, result=result)
        with self.store.connect() as conn:
            row = conn.execute("SELECT * FROM file_records WHERE id=?", (result["materialId"],)).fetchone()
        if not row:
            raise ValueError("待配乐素材不存在")
        rendered = AudioLibrary(self.home, self.store).compose(self.services, dict(row), edit)
        return {**result, "sourceMaterialId": result.get("sourceMaterialId", result["materialId"]), **rendered}

    def processing(self):
        material = self.material()
        if self.task["payload"].get("config") is None:
            result = self.apply_audio({"materialId": material["id"]})
            self.store.finish_download(self.id, result)
            return
        service = self.services.ProcessingService()
        internal = service.create_task(
            material["id"],
            material["file_path"],
            material["filename"],
            background=False,
            config=self.task["payload"]["config"],
        )
        service._process_task(internal, self.progress)
        result = service.get_task(internal)
        if result["status"] == "success":
            result = self.apply_audio({**result, "materialId": result["processedMaterialId"], "processing": True})
            self.store.finish_download(self.id, result)
            return
        self.update(
            status="succeeded" if result["status"] == "success" else "failed",
            phase=result["progressText"],
            progress=result.get("progressPercent"),
            error=result.get("errorMessage"),
            result=result,
        )

    async def account_task(self):
        from sau_web import adapters

        account = self.account()
        cookie = self.services.safe_relative_file(
            self.services.COOKIE_DIR, account["filePath"]
        )
        if self.task["kind"] == "check":
            self.update(phase="正在检查登录状态")
            valid = await adapters.check(account["type"], cookie)
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE user_info SET status=? WHERE id=?",
                    (int(valid), account["id"]),
                )
            self.update(
                status="succeeded",
                phase="登录有效" if valid else "登录已失效",
                result={"valid": valid},
            )
        else:
            self.update(phase="正在获取登录二维码")

            def qrcode(data):
                image = data.get("image_data_url", "")
                if not image.startswith("data:image/"):
                    return
                self.update(
                    phase="请使用对应平台 App 扫码登录", result={"qrcode": image}
                )

            await adapters.login(
                account["type"],
                cookie,
                qrcode,
                self.task["payload"].get("headed", False),
            )
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE user_info SET status=1 WHERE id=?", (account["id"],)
                )
            self.update(status="succeeded", phase="登录成功", result={"valid": True})

    async def publish(self):
        from sau_web import adapters

        if self.task["payload"].get("simulation"):
            self.update(
                status="succeeded",
                phase="模拟运行完成，未提交平台",
                progress=100,
                result={"simulated": True, "confirmed": False, "attempted": False},
            )
            return
        account, material = self.account(), self.material()
        cookie = self.services.safe_relative_file(
            self.services.COOKIE_DIR, account["filePath"]
        )
        video = self.services.safe_relative_file(
            self.services.VIDEO_DIR, material["file_path"]
        )
        self.update(phase="检查账号与视频")
        if not await adapters.check(account["type"], cookie):
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE user_info SET status=0 WHERE id=?", (account["id"],)
                )
            raise ValueError("账号登录已失效，请重新登录")
        p = self.task["payload"]
        uploader = adapters.make_uploader(
            account["type"], cookie, video, p["title"], p["description"], p["tags"],
            draft_only=bool(p.get("draft_only")),
        )
        if p.get("cover_id") or p.get("cover_landscape_id"):
            from sau_web.covers import Covers
            covers = Covers(self.home)
            if account["type"] == 2:
                raise ValueError("视频号暂不支持自定义封面")
            if account["type"] == 3:
                # 抖音横竖两个封面位各取一张：竖封面用主封面，横封面可用第二张
                portrait_id = p.get("cover_id") or p["cover_landscape_id"]
                landscape_id = p.get("cover_landscape_id") or portrait_id
                uploader.thumbnail_landscape_path = str(covers.resolve(material["id"], video, landscape_id, "landscape"))
                uploader.thumbnail_portrait_path = str(covers.resolve(material["id"], video, portrait_id, "portrait"))
                if p.get("cover_landscape_id"):
                    self.record("抖音使用双封面：竖版与横版取自不同画面")
            else:
                uploader.thumbnail_path = str(covers.resolve(material["id"], video, p.get("cover_id") or p["cover_landscape_id"]))
        uploader.on_publish_attempt = lambda: self.update(
            phase="正在提交发布", result={"attempted": True}
        )
        uploader.on_upload_progress = lambda message: self.update(phase=message)
        uploader.on_publish_verification = lambda message: self.update(phase=message)
        uploader.publish_diagnostic_path = self.home / "runtime" / "publish-diagnostics" / self.id
        uploader.on_publish_confirmed = lambda: self.update(
            phase="平台已确认发布", result={"attempted": True, "confirmed": True}
        )
        self.update(phase="正在上传并填写文案")
        try:
            await asyncio.wait_for(uploader.main(), timeout=1800)
        except Exception as exc:
            if not getattr(uploader, "publish_confirmed", False):
                if getattr(uploader, "publish_attempted", False):
                    self.record(f"发布后未确认：{exc}")
                    self.update(
                        status="unknown",
                        phase="结果待核实，请先到平台确认",
                        error="抖音触发安全验证，尚未收到发布确认，请先到平台核实"
                        if getattr(uploader, "publish_verification_required", False)
                        else "提交后未能确认最终结果",
                    )
                    return
                raise
            self.record("平台已确认发布，后续清理失败，不重复提交")
        if getattr(uploader, "draft_saved", False):
            editor = "，编辑窗口已打开" if getattr(uploader, "draft_editor_pid", 0) else ""
            self.update(
                status="succeeded",
                phase="已暂存草稿" + editor + "，请修订后手动发布",
                progress=100,
                error=None,
                result={"draft": True, "editorOpened": bool(getattr(uploader, "draft_editor_pid", 0))},
            )
            return
        if not getattr(uploader, "publish_confirmed", False):
            self.update(
                status="unknown",
                phase="结果待核实，请先到平台确认",
                error="未收到平台发布确认",
            )
            return
        self.update(
            status="succeeded",
            phase="发布成功",
            progress=100,
            result={"confirmed": True},
        )

    def logo_options(self):
        config = self.task['payload'].get('config') or {}
        if not config.get('logoEnabled'):
            return {}
        from sau_core.logos import LogoLibrary
        return {'logo_path': LogoLibrary(self.home).path(config['logoOverlay']['assetId'])}

    def preview(self):
        if self.task["payload"].get("favorite_preview"):
            from sau_web.favorite_preview import prepare_favorite_preview
            prepare_favorite_preview(self.home, self.task, self.services, self.update)
            return
        material = self.material()
        if self.task["payload"].get("processing_preview"):
            from myUtils.video_processor import process_video
            source = self.services.safe_relative_file(self.services.VIDEO_DIR, material["file_path"])
            directory = self.home / "runtime" / "processing-previews"
            directory.mkdir(parents=True, exist_ok=True)
            key = self.task["payload"]["cache_key"]
            target = directory / (key + ".mp4")
            temporary = directory / (self.id + ".partial.mp4")
            self.update(phase="正在生成预处理预览")
            try:
                process_video(source, temporary, self.task["payload"]["config"], seed=key, max_duration=10, **self.logo_options())
                config = self.task["payload"]["config"]
                subtitle_ready = bool(config.get("subtitleEnabled"))
                if subtitle_ready:
                    # Keep mocked/non-media preview workers compatible while making
                    # real previews use exactly the same subtitle pipeline as the
                    # final processing job.
                    try:
                        subtitle_ready = bool(self.services.probe_video(temporary).get("has_audio"))
                    except Exception:
                        subtitle_ready = False
                if subtitle_ready:
                    from myUtils.speech_subtitles import burn_subtitles_into_video, subtitle_file_has_content, transcribe_to_srt
                    subtitle_path = temporary.with_suffix(".srt")
                    transcribe_to_srt(
                        temporary,
                        subtitle_path,
                        language=config.get("subtitleLanguage", "en"),
                        model_name=config.get("subtitleModel", "base.en"),
                        display_mode=config.get("subtitleDisplayMode", "chinese"),
                        translation_style=config.get("subtitleTranslationStyle", "game"),
                        progress_callback=lambda percent, phase: self.update(progress=percent, phase=phase),
                    )
                    if subtitle_file_has_content(subtitle_path):
                        captioned = burn_subtitles_into_video(temporary, subtitle_path, config=config)
                        captioned.replace(target)
                    else:
                        temporary.replace(target)
                    subtitle_path.unlink(missing_ok=True)
                else:
                    temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
            self.update(status="succeeded", phase="预处理预览已生成", progress=100,
                result={"materialId": material["id"], "processingPreview": True})
            return
        if self.task["payload"].get("audio_preview"):
            from sau_web.audio import AudioLibrary
            from tempfile import TemporaryDirectory
            library = AudioLibrary(self.home, self.store)
            target = self.home / "runtime" / "audio-previews" / (self.task["payload"]["cache_key"] + ".mp4")
            self.update(phase="正在生成配乐试听")
            with TemporaryDirectory(prefix="music-preview-", dir=self.home / "runtime") as temporary:
                config = self.task["payload"].get("config")
                if config:
                    from myUtils.video_processor import process_video
                    source = self.services.safe_relative_file(self.services.VIDEO_DIR, material["file_path"])
                    rendered = Path(temporary) / "visual.mp4"
                    process_video(source, rendered, config, seed=self.task["payload"]["cache_key"], max_duration=20, **self.logo_options())
                    # Preview inputs remain inside VIDEO_DIR's path guard.
                    from myUtils.audio_mixer import render_music
                    asset = library.get(self.task["payload"]["audio_edit"]["audio_id"])
                    render_music(rendered, library.path(asset), target, self.task["payload"]["audio_edit"], limit=20)
                else:
                    library.compose(self.services, material, self.task["payload"]["audio_edit"], target=target, limit=20)
            self.update(status="succeeded", phase="配乐试听已生成", progress=100,
                result={"materialId": material["id"], "audioPreview": True})
            return
        source = self.services.safe_relative_file(
            self.services.VIDEO_DIR, material["file_path"]
        )
        target_dir = self.home / "runtime" / "previews"
        target_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("未找到 FFmpeg，请安装后重试")
        self.update(phase="正在准备预览")
        info = self.services.probe_video(source)
        (target_dir / f"{material['id']}.json").write_text(
            json.dumps(info), encoding="utf-8"
        )
        thumbnail = target_dir / f"{material['id']}.jpg"
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                "scale=320:-2",
                str(thumbnail),
            ],
            capture_output=True,
            check=True,
            timeout=120,
        )
        if self.task["payload"].get("transcode"):
            target = target_dir / f"{material['id']}.mp4"
            temporary = target.with_suffix(".partial.mp4")
            try:
                subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(source),
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "24",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-movflags",
                        "+faststart",
                        str(temporary),
                    ],
                    capture_output=True,
                    check=True,
                    timeout=3600,
                )
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        self.update(
            status="succeeded",
            phase="预览已准备好",
            result={"materialId": material["id"]},
        )

    def run(self):
        from loguru import logger

        sink = logger.add(
            lambda message: self.record(message.record["message"]),
            level="INFO",
            catch=True,
        )
        self.record("开始执行任务")
        try:
            kind = self.task["kind"]
            if kind == "agent":
                from sau_web.agent_jobs import work
                self.update(phase=self.task["title"])
                result = work(self)
                self.update(status="succeeded", phase="已完成", progress=100, result=result)
            elif kind == "download":
                self.download()
            elif kind == "processing":
                self.processing()
            elif kind in {"login", "check"}:
                asyncio.run(self.account_task())
            elif kind == "publish":
                asyncio.run(self.publish())
            elif kind == "preview":
                self.preview()
            elif kind == "audio_import":
                from sau_web.audio import AudioLibrary, import_network
                asset = import_network(AudioLibrary(self.home, self.store), self.services, self.task["payload"], self.update)
                self.update(status="succeeded", phase="音乐已导入" + ("（试听片段）" if asset["is_preview"] else ""),
                    progress=100, result={"audioId": asset["id"]})
            self.record(self.store.get(self.id)["phase"])
        except Exception as exc:
            # A receipt persisted before a later crash takes precedence.
            current = self.store.get(self.id)
            receipt = current["result"]
            status = "failed"
            if self.task["kind"] == "publish" and receipt.get("attempted"):
                status = "succeeded" if receipt.get("confirmed") else "unknown"
            self.update(
                status=status,
                phase="发布成功"
                if status == "succeeded"
                else (
                    "结果待核实，请先到平台确认" if status == "unknown" else "执行失败"
                ),
                error=str(exc)[:500],
                detail=traceback.format_exc()[-6000:],
                result={} if self.task["kind"] == "login" else receipt,
            )
            self.record(f"任务结束：{exc}")
        finally:
            logger.remove(sink)


if __name__ == "__main__":
    Worker(sys.argv[1], sys.argv[2]).run()
