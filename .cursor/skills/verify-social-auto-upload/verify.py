#!/usr/bin/env python3
"""Drive the local Shiguang Web build with disposable data and a real supervisor."""
import argparse
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
FEATURES = ("import", "preview", "processing", "logo", "publish")


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


@contextmanager
def serve(home):
    # Like tests/test_browser_cookie_ui.py, but let the real lifespan migrate and run workers.
    from sau_web.app import create_app

    app = create_app(home)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=5))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 30
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError(f"Startup failed at {url}")
                time.sleep(0.05)
            yield url
        finally:
            server.should_exit = True
            thread.join(25)
            if thread.is_alive():
                raise RuntimeError(f"Server failed to stop at {url}")


def role(scope, kind, name):
    return scope.get_by_role(kind, name=name, exact=True)


def button(scope, name):
    return role(scope, "button", name)


def row(scope, stem):
    return scope.get_by_role("row").filter(has=button(scope.page, stem))


def check_png(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 100, path
    assert int.from_bytes(data[16:20], "big") == 1000
    assert int.from_bytes(data[20:24], "big") == 260


class Run:
    def __init__(self, page, url, work, out):
        self.page, self.url, self.work, self.out = page, url, work, out
        self.home = work / "home"
        self.issues = []
        self.files = {}
        page.set_default_timeout(12000)
        page.on("pageerror", lambda error: self.issues.append(str(error)))
        page.context.route("**/*", self.guard)
        page.on("response", self.observe)

    def log(self, event, **data):
        with (self.out / "events.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps({"event": event, **data}, ensure_ascii=False), file=stream)

    def guard(self, route):
        req = route.request
        allowed = req.url.startswith(self.url + "/") and (
            req.method in ("GET", "HEAD") or
            (req.method == "POST" and req.url in
             (self.url + "/api/v2/materials", self.url + "/api/v2/logos"))
        )
        if allowed:
            route.continue_()
        else:
            self.issues.append(f"blocked {req.method} {urlsplit(req.url).path}")
            route.abort()

    def observe(self, response):
        path = urlsplit(response.url).path
        if path.startswith("/api/"):
            self.log("http", method=response.request.method, path=path, status=response.status)
            if response.status >= 400:
                self.issues.append(f"{response.status} {path}")

    def get(self, path):
        response = self.page.request.get(self.url + "/api/v2/" + path, max_redirects=0)
        assert response.status == 200, (path, response.status)
        return response.json()

    def snap(self, name):
        self.log("capture", name=name, route=urlsplit(self.page.url).path)
        self.page.screenshot(path=self.out / f"{name}.png", animations="disabled", full_page=True)
        (self.out / f"{name}.aria.txt").write_text(
            self.page.locator("body").aria_snapshot(), encoding="utf-8"
        )

    def doctor(self):
        p = self.page
        with p.expect_response(self.url + "/api/v2/session") as session:
            index = p.goto(self.url)
        assert index.body() == (self.work / "sau_web/static/index.html").read_bytes()
        assert session.value.status == 200
        expect(role(p, "heading", "工作台")).to_be_visible()
        health = self.get("health")
        assert health == {"application": "social-auto-upload", "version": "2.0.0", "ready": True}
        assert self.get("accounts") == [] and self.get("tasks") == []
        assert self.get("materials")["total"] == 0 and len(self.get("logos")) == 1
        assert (self.home / "runtime/web.lock").is_file()
        assert (self.home / "db/database.db").is_file()
        self.snap("doctor")
        write_json(self.out / "doctor.json", dict(health, url=self.url, home=str(self.home),
                   index_sha256=hashlib.sha256(index.body()).hexdigest(), accounts=0, tasks=0,
                   materials=0, logos=1))
        print("READY", self.url, self.home, flush=True)

    def upload(self, stem, entry):
        p = self.page
        path = self.work / f"{stem}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=s=320x240:r=10:d={2+len(self.files)}",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                       check=True, timeout=30)
        self.log("upload", entry=entry, filename=path.name)
        with p.expect_response(lambda r: r.request.method == "POST" and
                               r.url == self.url + "/api/v2/materials") as posted:
            if entry == "drop":
                target = p.locator(".drop-strip")
                target.scroll_into_view_if_needed()
                box = target.bounding_box()
                cdp = p.context.new_cdp_session(p)
                for action in ("dragEnter", "dragOver", "drop"):
                    cdp.send("Input.dispatchDragEvent", {
                        "type": action, "x": box["x"] + box["width"] / 2,
                        "y": box["y"] + box["height"] / 2,
                        "data": {"items": [], "files": [str(path)], "dragOperationsMask": 1},
                    })
                cdp.detach()
            else:
                with p.expect_file_chooser() as chooser:
                    button(p, entry).click()
                chooser.value.set_files(path)
        assert posted.value.status == 201, posted.value.status
        item, = posted.value.json()
        assert item["filename"] == path.name
        stored, = (self.home / "videoFile").glob("*_" + path.name)
        assert stored.read_bytes() == path.read_bytes()
        self.files[stem] = item["id"]
        self.log("stored", id=item["id"], filename=stored.name,
                 sha256=hashlib.sha256(stored.read_bytes()).hexdigest())

    def wait_previews(self):
        deadline = time.monotonic() + 75
        while True:
            tasks = self.get("tasks")
            states = {t["material_id"]: t["status"] for t in tasks if t["kind"] == "preview"}
            if states == dict.fromkeys(self.files.values(), "succeeded"):
                break
            if time.monotonic() > deadline or set(states.values()) - {"queued", "running", "succeeded"}:
                raise RuntimeError([(t["id"], t["status"], t["error"]) for t in tasks])
            time.sleep(0.25)
        for stem, mid in self.files.items():
            info = self.get(f"materials/{mid}")
            assert info["filename"] == stem + ".mp4" and info["has_thumbnail"] and info["duration"]
            assert (self.home / f"runtime/previews/{mid}.jpg").stat().st_size > 0

    def library(self):
        p = self.page
        entries = [
            ("素材库", "sample", "导入视频"),
            ("管理素材", "second", "选择本地文件"),
            ("准备视频素材", "third", "drop"),
        ]
        for link, stem, entry in entries:
            if stem != "sample":
                role(p, "link", "工作台").click()
            p.get_by_role("link", name=link, exact=link != "准备视频素材").click()
            expect(p).to_have_url(self.url + "/materials")
            expect(role(p, "heading", "素材库")).to_be_visible()
            expect(p.get_by_text(f"共 {len(self.files)} 条素材", exact=True)).to_be_visible()
            if stem == "sample":
                expect(p.get_by_text("暂无素材，先导入视频或新建下载")).to_be_visible()
            self.snap("import-before-" + stem)
            self.upload(stem, entry)
            expect(button(p, stem)).to_be_visible()
        self.wait_previews()
        p.reload()
        expect(p.get_by_text(f"共 {len(entries)} 条素材", exact=True)).to_be_visible()
        for stem in self.files:
            expect(row(p.locator(".material-browser"), stem)).to_contain_text("本地导入")
        self.snap("import-reloaded")

    def preview(self):
        p = self.page
        search = role(p, "textbox", "搜索素材")
        for query, count in [("SAMPLE", 1), ("no-such-clip", 0), ("", len(self.files))]:
            self.log("search", query=query)
            search.fill(query)
            expect(p.get_by_text(f"共 {count} 条素材", exact=True)).to_be_visible()
            if query:
                expect(button(p, "sample")).to_have_count(count)
            self.snap("search-" + (query or "cleared"))
        match = row(p.locator(".material-browser"), "sample")
        for entry in ("预览视频", "sample", "double-click"):
            self.log("open-preview", entry=entry)
            if entry == "double-click":
                match.get_by_text("本地导入", exact=True).dblclick()
            else:
                button(match, entry).click()
            dialog = role(p, "dialog", "sample")
            video = dialog.locator("video")
            expect(video).to_have_attribute("src", f"/api/v2/materials/{self.files['sample']}/video")
            expect(video).to_have_js_property("videoWidth", 320)
            expect(video).to_have_js_property("videoHeight", 240)
            self.snap("preview-" + entry)
            p.keyboard.press("Escape")
            expect(dialog).not_to_be_visible()

    def processing(self):
        p = self.page
        source = role(p, "region", "待处理视频")
        submit = button(p, "生成新素材")
        for entry in ("从素材库选择", "选择视频", "更换视频", "处理视频", "设置背景音乐", "导入视频"):
            self.log("processing", entry=entry)
            stem = "second" if entry == "更换视频" else "sample"
            if entry in ("处理视频", "设置背景音乐"):
                role(p, "link", "素材库").click()
                button(row(p.locator(".material-browser"), stem), "更多").click()
                role(p, "menuitem", entry).click()
            else:
                if entry != "更换视频":
                    role(p, "link", "工作台").click()
                    expect(role(p, "heading", "工作台")).to_be_visible()
                    role(p, "link", "视频处理").click()
                    expect(submit).to_be_disabled()
                if entry == "导入视频":
                    stem = "fresh"
                    self.upload(stem, entry)
                    self.wait_previews()
                else:
                    button(p, entry).click()
                    picker = role(p, "dialog", "选择待处理视频")
                    expect(picker.get_by_role("checkbox")).to_have_count(0)
                    self.snap("picker-" + entry)
                    button(row(picker, stem), "选择此视频").click()
                    expect(picker).not_to_be_visible()
            mode = "music" if entry == "设置背景音乐" else "process"
            expect(p).to_have_url(f"{self.url}/processing?material={self.files[stem]}&mode={mode}")
            expect(role(source, "heading", stem)).to_be_visible()
            expect(source.locator("video")).to_have_js_property("videoWidth", 320)
            expect(role(p, "switch", "画面预处理")).to_have_attribute(
                "aria-checked", "false" if mode == "music" else "true")
            if mode == "music":
                expect(submit).to_be_disabled()
            else:
                expect(submit).to_be_enabled()
            self.snap("processing-" + entry)

    def publish(self):
        p = self.page
        selected = p.locator(".selected-material")
        for entry in ("发布中心", "新建发布", "编辑文案并发布", "发布", "去发布"):
            self.log("draft", entry=entry)
            expected = ["sample.mp4", "second.mp4"] if entry == "去发布" else ["sample.mp4"]
            p.goto(self.url)
            if entry in ("发布", "去发布"):
                role(p, "link", "素材库").click()
                match = row(p.locator(".material-browser"), "sample")
                expect(match).to_be_visible()
                if entry == "去发布":
                    match.locator(".el-checkbox").click()
                    row(p.locator(".material-browser"), "second").locator(".el-checkbox").click()
                    expect(p.locator(".selection-bar")).to_contain_text("已选 2 条素材")
                self.snap("draft-before-" + entry)
                button(match if entry == "发布" else p, entry).click()
            else:
                if entry == "新建发布":
                    button(p, entry).click()
                else:
                    p.get_by_role("link", name=entry, exact=entry == "发布中心").click()
                button(p, "选择素材").click()
                picker = role(p, "dialog", "选择视频素材")
                row(picker, "sample").locator(".el-checkbox").click()
                expect(picker.locator(".dialog-selection")).to_have_text("已选 1 条")
                self.snap("draft-before-" + entry)
                button(picker, "确定选择").click()
            expect(selected).to_have_count(len(expected))
            for filename in expected:
                expect(selected.filter(has_text=filename)).to_have_count(1)
            expect(button(p, "下一步：预处理")).to_be_enabled()
            self.snap("draft-selected-" + entry)
            p.reload()
            expect(button(p, "选择素材")).to_be_enabled()
            try:
                expect(selected).to_have_count(len(expected))
                for filename in expected:
                    expect(selected.filter(has_text=filename)).to_have_count(1)
            except AssertionError:
                # Keep the independent entry points observable, then fail the run.
                self.issues.append(f"{entry}: expected {expected} after reload")
            self.snap("draft-reloaded-" + entry)
            for filename in expected:
                card = selected.filter(has_text=filename)
                if card.count():
                    button(card, "移除此素材").click()
            expect(selected).to_have_count(0)
            assert self.get("tasks?kind=publish") == []

    def logo(self):
        p = self.page
        self.log("create-logo", entry="新建 Logo", template="圆章署名")
        role(p, "link", "Logo 水印").click()
        expect(p.locator(".logo-card")).to_have_count(1)
        button(p, "新建 Logo").click()
        name = role(p, "textbox", "Logo 名称")
        name.fill("Verify Badge")
        p.get_by_role("button", name="圆章署名").click()
        self.snap("logo-before")
        with p.expect_response(lambda r: r.request.method == "POST" and
                               r.url == self.url + "/api/v2/logos") as posted:
            button(p, "保存 Logo").click()
        assert posted.value.status == 201
        logo = posted.value.json()
        assert logo["name"] == "Verify Badge" and logo["style"]["template"] == "badge"
        check_png(self.home / "logoFile" / (logo["asset_id"] + ".png"))
        expect(p.locator(".logo-card")).to_have_count(2)
        p.reload()
        button(p, "编辑 Verify Badge").click()
        expect(name).to_have_value("Verify Badge")
        expect(p.locator(".template-grid .active")).to_contain_text("圆章署名")
        self.snap("logo-reopened")
        with p.expect_download() as download:
            button(p, "导出 PNG").click()
        assert download.value.suggested_filename == "Verify Badge.png"
        download.value.save_as(self.out / "badge.png")
        check_png(self.out / "badge.png")
        self.log("export", id=logo["id"], filename=download.value.suggested_filename)

    def drive(self, feature):
        self.doctor()
        if feature not in ("doctor", "logo"):
            self.library()
        for journey in (self.preview, self.processing, self.logo, self.publish):
            if feature in ("all", journey.__name__):
                journey()
        tasks = self.get("tasks")
        summary = [{k: t[k] for k in ("id", "kind", "status", "material_id")} for t in tasks]
        write_json(self.out / "results.json", dict(feature=feature, tasks=summary,
                   files=self.files, issues=self.issues))
        assert all(t["kind"] == "preview" and t["status"] == "succeeded" for t in tasks), summary
        assert self.get("materials")["total"] == len(self.files)
        if self.issues:
            raise AssertionError(self.issues)


def browser_run(work, out, feature):
    # Worker subprocesses must resolve the same disposable conf.py and sau_web.
    os.chdir(work)
    sys.path[:0] = [str(work), str(ROOT)]
    os.environ.update(SAU_HOME=str(work / "home"), PYTHONPATH=os.pathsep.join(map(str, (work, ROOT))))
    with serve(work / "home") as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, service_workers="block")
            run = Run(page, url, work, out)
            try:
                run.drive(feature)
            except Exception:
                (out / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
                run.log("failure", issues=run.issues)
                if not page.is_closed():
                    run.snap("failure")
                raise
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feature", choices=("doctor", *FEATURES, "all"))
    feature = parser.parse_args().feature
    if not __debug__:
        parser.error("Run without Python optimization so proof assertions are enabled")
    proof = ROOT / ".cache/web-qa/verify-social-auto-upload"
    proof.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=feature + "-", dir=proof))
    print("Evidence:", out, flush=True)
    with tempfile.TemporaryDirectory(prefix="sau-check-", dir=ROOT / ".cache") as scratch:
        work = Path(scratch)
        shutil.copytree(ROOT / "sau_web", work / "sau_web",
                        ignore=shutil.ignore_patterns("static", "__pycache__"))
        shutil.copyfile(ROOT / "conf.example.py", work / "conf.py")
        npm = "npm.cmd" if os.name == "nt" else "npm"
        with (out / "build.log").open("wb") as log:
            subprocess.run([npm, "--prefix", "sau_frontend", "run", "build", "--",
                            "--outDir", str(work / "sau_web/static")], cwd=ROOT, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        # Let Windows release application logs before the parent removes the scratch directory.
        child = multiprocessing.get_context("spawn").Process(target=browser_run, args=(work, out, feature))
        child.start()
        child.join()
        if child.exitcode:
            print("FAIL", feature, "see", out, file=sys.stderr)
            raise SystemExit(child.exitcode)
    assert not work.exists()
    required = ["doctor.json", "doctor.png", "doctor.aria.txt", "events.jsonl", "results.json"]
    if feature in ("all", "logo"):
        required.append("badge.png")
    for event in (out / "events.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(event)
        if record["event"] == "capture":
            required.extend([record["name"] + ".png", record["name"] + ".aria.txt"])
    for name in required:
        assert (out / name).stat().st_size > 0
    print("PASS", feature, "scratch removed, evidence retained:", out)


if __name__ == "__main__":
    main()
