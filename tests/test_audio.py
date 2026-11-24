"""Isolated music imports, rendering, and publication dependency checks."""
import hashlib
import io
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from myUtils.audio_mixer import probe_media, render_music
from sau_core import services
from sau_web.audio import AudioLibrary, import_network, public_url
from sau_web.schemas import AudioEdit
from sau_web.worker import Worker
from tests.test_web import client, material, account


def wav_bytes(seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        output.writeframes(b"".join(struct.pack("<h", int(7000 * math.sin(2*math.pi*880*n/48000))) for n in range(round(seconds*48000))))
    return data.getvalue()


def music(client):
    response = client.post("/api/v2/audio", files=[("files", ("测试配乐.wav", wav_bytes(), "audio/wav"))])
    assert response.status_code == 201, response.text
    return response.json()[0]


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_music_lifecycle_rejects_invalid_media_and_keeps_paths_private(client):
    row = music(client)
    assert row["duration"] == pytest.approx(1, abs=.02)
    assert "file_path" not in row
    detail = client.get(f"/api/v2/audio/{row['id']}").json()
    assert detail["name"] == row["name"] and "file_path" not in detail
    assert client.get("/api/v2/audio?source=local").json()["total"] == 1
    assert client.get("/api/v2/audio?source=qqmusic").json()["total"] == 0
    assert client.get(f"/api/v2/audio/{row['id']}/stream").content == wav_bytes()
    assert client.patch(f"/api/v2/audio/{row['id']}", json={"name":"新名字"}).status_code == 200
    assert client.get("/api/v2/audio?q=新名字").json()["total"] == 1
    invalid = client.post("/api/v2/audio", files=[("files", ("bad.mp3", b"not audio", "audio/mpeg"))])
    assert invalid.status_code == 400
    assert client.delete(f"/api/v2/audio/{row['id']}").status_code == 204


def make_mp4(path, *, has_audio=True, has_video=True):
    command = [shutil.which("ffmpeg"), "-v", "error", "-y"]
    if has_video:
        command += ["-f", "lavfi", "-i", "color=c=blue:s=160x90:r=25:d=1"]
    if has_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=880:duration=1", "-c:a", "aac"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(command, check=True, capture_output=True)
    return path.read_bytes()


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg and FFprobe required")
@pytest.mark.parametrize("has_video,filename", [(True, "视频配乐.mp4"), (False, "纯音频.MP4")])
def test_mp4_import_extracts_playable_audio_and_can_be_used_as_music(client, tmp_path, has_video, filename):
    content = make_mp4(tmp_path / filename, has_video=has_video)
    response = client.post("/api/v2/audio", files=[("files", (filename, content, "video/mp4"))])
    assert response.status_code == 201, response.text
    asset = response.json()[0]
    assert asset["name"] == Path(filename).stem and asset["source"] == "local"
    assert "file_path" not in asset
    library = AudioLibrary(client.runtime_home, client.app_store)
    stored = library.path(library.get(asset["id"]))
    assert stored.suffix == ".m4a"
    info = probe_media(stored)
    assert info["duration"] == pytest.approx(1, abs=.1)
    assert [s["codec_type"] for s in info["streams"]] == ["audio"]
    assert info["streams"][0]["codec_name"] == "aac"
    stream = client.get(f"/api/v2/audio/{asset['id']}/stream")
    assert stream.status_code == 200 and stream.content == stored.read_bytes()
    assert ".m4a" in stream.headers["content-disposition"]
    assert asset["size"] == stored.stat().st_size
    assert asset["sha256"] == hashlib.sha256(stored.read_bytes()).hexdigest()
    assert list((client.runtime_home / "runtime").glob("audio-upload-*")) == []
    source, output = tmp_path / "原片.mp4", tmp_path / "配乐成品.mp4"
    make_mp4(source, has_audio=False)
    render_music(source, stored, output, AudioEdit(audio_id=asset["id"]).model_dump())
    assert probe_media(output)["has_audio"]


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg and FFprobe required")
def test_mp4_import_rejects_silent_and_corrupt_files_without_leaving_assets(client, tmp_path):
    silent = make_mp4(tmp_path / "silent.mp4", has_audio=False)
    for content, message in [(silent, "没有有效音轨"), (b"not an mp4", "无法读取媒体文件")]:
        response = client.post("/api/v2/audio", files=[("files", ("无法导入.mp4", content, "video/mp4"))])
        assert response.status_code == 400 and message in response.text
        assert client.get("/api/v2/audio").json()["total"] == 0
        assert list((client.runtime_home / "audioFile").iterdir()) == []
        assert list((client.runtime_home / "runtime").glob("audio-upload-*")) == []


@pytest.mark.parametrize("failure,message", [
    (subprocess.CompletedProcess([], 1), "音轨提取失败"),
    (subprocess.TimeoutExpired("ffmpeg", 600), "音轨提取超时"),
    (OSError("unavailable"), "无法启动 FFmpeg"),
])
def test_mp4_conversion_errors_are_reported_and_cleaned_up(client, failure, message):
    def fail_conversion(command, **kwargs):
        Path(command[-1]).write_bytes(b"partial output")
        if isinstance(failure, Exception):
            raise failure
        return failure
    with patch("sau_web.audio.probe_media", return_value={"has_audio": True}), \
         patch("sau_web.audio.shutil.which", return_value="ffmpeg"), \
         patch("sau_web.audio.subprocess.run", side_effect=fail_conversion):
        response = client.post("/api/v2/audio", files=[("files", ("配乐.mp4", b"mp4", "video/mp4"))])
    assert response.status_code == 400 and message in response.text
    assert client.get("/api/v2/audio").json()["total"] == 0
    assert list((client.runtime_home / "audioFile").iterdir()) == []
    assert list((client.runtime_home / "runtime").glob("audio-upload-*")) == []


def test_mp4_import_reports_missing_ffmpeg(client):
    with patch("sau_web.audio.probe_media", return_value={"has_audio": True}), \
         patch("sau_web.audio.shutil.which", return_value=None):
        response = client.post("/api/v2/audio", files=[("files", ("配乐.mp4", b"mp4", "video/mp4"))])
    assert response.status_code == 400 and "未找到 FFmpeg" in response.text
    assert client.get("/api/v2/audio").json()["total"] == 0


def test_mp4_upload_respects_size_limit_before_extraction(client):
    with patch("sau_web.audio.MAX_AUDIO_SIZE", 2), \
         patch("sau_web.audio._extract_mp4_audio") as extract:
        response = client.post("/api/v2/audio", files=[("files", ("配乐.mp4", b"mp4", "video/mp4"))])
    assert response.status_code == 400 and "500 MB" in response.text
    extract.assert_not_called()
    assert client.get("/api/v2/audio").json()["total"] == 0


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_one_preparation_per_video_protects_music_and_accounts_and_publishes_result(client):
    asset, original, finished = music(client), material(client), material(client, "finished.mp4")
    users = [account(client, 3), account(client, 4)]
    edit = AudioEdit(audio_id=asset["id"]).model_dump()
    body = {"request_key":"music-publish-batch", "items":[{"material_id":original["id"],"title":"标题","audio_edit":edit}],
        "account_ids":[u["id"] for u in users]}
    response = client.post("/api/v2/publish-batches", json=body)
    assert response.status_code == 202, response.text
    assert client.post("/api/v2/publish-batches", json=body).json()["id"] == response.json()["id"]
    tasks = response.json()["tasks"]
    assert len(tasks) == 1 and tasks[0]["kind"] == "processing"
    assert client.app_store.list(kind="publish") == []
    assert client.delete(f"/api/v2/audio/{asset['id']}").status_code == 409
    assert client.delete(f"/api/v2/accounts/{users[0]['id']}").status_code == 409
    task_id = tasks[0]["id"]
    client.app_store.claim(task_id)
    with patch.object(AudioLibrary, "compose", return_value={"materialId":finished["id"],"audio":{"name":asset["name"]}}) as compose:
        worker = Worker(client.runtime_home, task_id)
        worker.processing()
        compose.assert_called_once()
    worker.store.finish_download(task_id, {"materialId":finished["id"]})
    jobs = client.app_store.list(kind="publish")
    assert len(jobs) == 2 and all(j["material_id"] == finished["id"] for j in jobs)
    assert all(j["parent_id"] == task_id for j in jobs)
    assert client.get(f"/api/v2/materials/{original['id']}").status_code == 200


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_failed_music_render_never_falls_back_to_publishing_original(client):
    asset, original, user = music(client), material(client), account(client)
    response = client.post("/api/v2/publish-batches", json={"request_key":"failed-music-test", "items":[
        {"material_id":original["id"],"title":"标题","audio_edit":{"audio_id":asset["id"]}}],"account_ids":[user["id"]]})
    task_id = response.json()["tasks"][0]["id"]
    client.app_store.claim(task_id)
    with patch.object(AudioLibrary, "compose", side_effect=ValueError("合成失败")):
        Worker(client.runtime_home, task_id).run()
    assert client.app_store.get(task_id)["status"] == "failed"
    assert client.app_store.list(kind="publish") == []


def test_qq_credentials_are_isolated_and_never_returned(client):
    payload = {"cookies":[{"name":name,"value":"123456" if name == "uin" else "test-secret-"+name,"domain":".qq.com","path":"/","secure":True}
        for name in ["uin","qqmusic_key","fqm_pvqid","unrelated_service_key"]]}
    response = client.post("/api/v2/settings/qqmusic-cookie/browser",json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["configured"]
    assert "secret" not in response.text
    saved = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    text = saved.read_text(encoding="utf-8")
    assert "qqmusic_key" in text and "unrelated_service_key" not in text
    assert not (client.runtime_home / "cookiesFile/system/youtube_cookies.txt").exists()
    assert client.post("/api/v2/settings/qqmusic-cookie/browser",json={"cookies":[]}).status_code == 400
    assert saved.read_text(encoding="utf-8") == text
    assert client.delete("/api/v2/settings/qqmusic-cookie").status_code == 204


@pytest.mark.parametrize("url",["file:///c:/a.mp3","http://127.0.0.1/a.mp3","http://[::1]/a","https://user:pass@example.com/a"])
def test_network_import_rejects_nonpublic_or_credential_urls(url):
    with pytest.raises(ValueError):
        public_url(url)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
@pytest.mark.parametrize("has_original,mode,loop",[(True,"mix",True),(True,"replace",False),(False,"mix",True)])
def test_actual_ffmpeg_render_retains_video_length_and_expected_audio(tmp_path,has_original,mode,loop):
    import numpy as np
    source, track, target = tmp_path/"视频 原片.mp4", tmp_path/"音乐.wav", tmp_path/"成品.mp4"
    command=[shutil.which("ffmpeg"),"-v","error","-y","-f","lavfi","-i","color=c=blue:s=160x90:r=25:d=4"]
    if has_original:
        command += ["-f","lavfi","-i","sine=frequency=440:duration=4","-c:a","aac"]
    command += ["-c:v","libx264","-pix_fmt","yuv420p",str(source)]
    subprocess.run(command,check=True,capture_output=True)
    track.write_bytes(wav_bytes())
    before=hashlib.sha256(source.read_bytes()).hexdigest()
    edit=AudioEdit(audio_id=1,mode=mode,loop=loop,music_volume=40,fade_in=0,fade_out=0).model_dump()
    render_music(source,track,target,edit)
    info=probe_media(target)
    assert info["duration"] == pytest.approx(4,abs=.15)
    assert info["has_audio"] and len([s for s in info["streams"] if s["codec_type"]=="audio"])==1
    assert hashlib.sha256(source.read_bytes()).hexdigest()==before
    def amplitude(start):
        data=subprocess.run([shutil.which("ffmpeg"),"-v","error","-ss",str(start),"-i",str(target),"-t","0.5","-vn","-f","f32le","-ac","1","-ar","48000","pipe:1"],capture_output=True,check=True).stdout
        samples=np.frombuffer(data,dtype="<f4")
        spectrum=abs(np.fft.rfft(samples))
        return {f:float(spectrum[round(f*len(samples)/48000)]) for f in [440,880]}
    early=amplitude(.25)
    assert early[880]>10
    assert (early[440]>10) is (has_original and mode=="mix")
    late=amplitude(2)
    assert (late[880]>10) is loop


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_music_configuration_and_preview_validate_inputs(client):
    asset, video = music(client), material(client)
    for edit in [{"audio_id":asset["id"],"music_volume":101},{"audio_id":asset["id"],"start":1},{"audio_id":99999}]:
        response=client.post("/api/v2/audio-previews",json={"material_id":video["id"],"audio_edit":edit})
        assert response.status_code in {400,422}
    payload={"material_id":video["id"],"audio_edit":{"audio_id":asset["id"]}}
    first=client.post("/api/v2/audio-previews",json=payload)
    assert first.status_code==202
    assert client.post("/api/v2/audio-previews",json=payload).json()==first.json()
    assert client.get(f"/api/v2/audio-previews/{first.json()['id']}/video").status_code==400


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_qq_share_import_uses_own_cookie_and_requires_explicit_preview_opt_in(client):
    from urllib.parse import urlsplit
    library = AudioLibrary(client.runtime_home, client.app_store)
    saved = client.runtime_home / "cookiesFile/system/qqmusic.txt"
    saved.write_text("fake isolated cookie", encoding="utf-8")
    captured = {}
    class Downloader:
        def __init__(self, options):
            captured.update(options)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def extract_info(self, url, download=False):
            assert url == "https://y.qq.com/n/ryqq/songDetail/123abc"
            assert download is False
            return {"title":"测试歌曲", "duration":100,"artist":"测试歌手"}
        def process_info(self, metadata):
            target = Path(captured['outtmpl'].replace('%(ext)s','m4a'))
            target.write_bytes(wav_bytes())
    with patch('sau_web.audio.public_url',side_effect=urlsplit), \
         patch('sau_web.audio.resolve_share_url',return_value='https://y.qq.com/n/ryqq_v2/songDetail/123abc'), \
         patch('sau_web.audio.YoutubeDL',Downloader):
        payload={"url":"https://c6.y.qq.com/base/fcgi-bin/u?__=share", "allow_preview":False}
        with pytest.raises(ValueError,match='试听片段'):
            import_network(library, services, payload, lambda **kwargs:None)
        assert client.get('/api/v2/audio').json()['total']==0
        result=import_network(library, services, {**payload,"allow_preview":True}, lambda **kwargs:None)
        assert result['is_preview']==1 and result['source']=='qqmusic'
        assert captured['cookiefile']==str(saved) and captured['proxy']==''


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFprobe required")
def test_youtube_music_runs_after_download_without_enabling_visual_filters(client):
    asset, original, finished, user=music(client),material(client),material(client,'music.mp4'),account(client)
    body={"url":"https://youtu.be/dQw4w9WgXcQ","request_key":"youtube-music-test", "title":"标题",
        "account_ids":[user['id']],"preprocess":False,"audio_edit":{"audio_id":asset['id']}}
    response=client.post('/api/v2/youtube/downloads',json=body)
    assert response.status_code==202,response.text
    task_id=response.json()['id'];client.app_store.claim(task_id)
    class Download:
        def __init__(self,*args): pass
        def create_youtube_download_task(self,*args,**kwargs):
            assert self.auto_process is False and self.embed_subtitles is False
            return 'download'
        def _process_youtube_download(self,*args): pass
        def get_youtube_task(self,*args):return {'status':'success','materialId':original['id']}
    with patch.object(services,'DownloadService',Download), \
         patch.object(services,'ProcessingService') as visual, \
         patch.object(AudioLibrary,'compose',return_value={'materialId':finished['id'],'audio':{'name':'音乐'}}):
        Worker(client.runtime_home,task_id).download()
        visual.assert_not_called()
    assert client.app_store.list(kind='publish')[0]['material_id']==finished['id']
