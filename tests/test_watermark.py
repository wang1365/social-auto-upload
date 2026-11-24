import hashlib
import random
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from myUtils.video_processor import build_video_filter, normalize_video_processing_config, probe_video, process_video
from sau_web.worker import Worker
from tests.test_web import client, material  # noqa: F401


REGION = {"x": 73, "y": 8, "width": 20, "height": 15}


def watermark_config(**overrides):
    return normalize_video_processing_config({
        "trimEnabled": False, "speedEnabled": False, "cropEnabled": False,
        "pinkFilterEnabled": False, "lightSweep": False, "frameDropEnabled": False,
        "edgeGuardEnabled": False, "watermarkEnabled": True, "watermarkRegions": [REGION],
        **overrides,
    })


@pytest.mark.parametrize("regions", [
    [], None, {}, [None], [{"x": "bad", "y": 5, "width": 20, "height": 10}],
    [{**REGION, "x": -1}], [{**REGION, "height": 0}], [{**REGION, "x": 95}],
    [{**REGION, "y": float("nan")}], [{**REGION, "width": float("inf")}], [REGION] * 9,
])
def test_watermark_rejects_invalid_or_unbounded_regions(regions):
    with pytest.raises(ValueError):
        watermark_config(watermarkRegions=regions)


@pytest.mark.parametrize("size", [(320, 240), (1080, 1920)])
def test_watermark_filter_uses_source_coordinates_before_crop_and_accepts_edges(size):
    config = watermark_config(cropEnabled=True, watermarkRegions=[REGION, {"x": 0, "y": 0, "width": 100, "height": 100}])
    filters, _ = build_video_filter(config, random.Random(1), *size)
    assert filters.count("delogo=") == 2
    assert filters.index("delogo=") < filters.index("crop=")
    assert "show=0" in filters
    config["watermarkEnabled"] = False
    assert "delogo=" not in build_video_filter(config, random.Random(1), *size)[0]
    assert normalize_video_processing_config()["watermarkEnabled"] is False


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg required")
def test_real_watermark_removal_repairs_pixels_and_preserves_source_and_audio(tmp_path):
    source, output = tmp_path / "source.mp4", tmp_path / "clean.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x204060:s=320x240:d=1",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-vf", "drawbox=x=240:y=24:w=48:h=24:color=white:t=fill", "-c:v", "libx264", "-c:a", "aac", str(source),
    ], check=True, capture_output=True, timeout=30)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    result = process_video(source, output, watermark_config(), seed=1)

    def frame(path):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                             check=True, capture_output=True, timeout=30).stdout
        return np.frombuffer(raw, dtype=np.uint8).reshape(240, 320, 3).astype(float)

    before, after = frame(source), frame(output)
    background = before[100:110, 100:110].mean(axis=(0, 1))
    assert np.abs(before[30:40, 250:270].mean(axis=(0, 1)) - background).mean() > 100
    assert np.abs(after[30:40, 250:270].mean(axis=(0, 1)) - background).mean() < 15
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    info = probe_video(output)
    assert (info["width"], info["height"], info["has_audio"]) == (320, 240, True)
    assert info["duration"] == pytest.approx(1, abs=.1)
    assert result["operations"]["watermarkRegions"] == [REGION]


def test_processing_preview_caches_config_and_never_creates_a_material(client):
    source = material(client)
    body = {"material_id": source["id"], "processing_config": watermark_config()}
    response = client.post("/api/v2/processing-previews", json=body)
    assert response.status_code == 202, response.text
    task_id = response.json()["id"]
    assert client.post("/api/v2/processing-previews", json=body).json()["id"] == task_id
    assert client.get(f"/api/v2/processing-previews/{task_id}/video").status_code == 404
    assert client.app_store.claim(task_id)

    def render(_source, target, config, **kwargs):
        assert config["watermarkEnabled"] is True
        assert config["watermarkRegions"] == [REGION]
        assert kwargs["max_duration"] == 10
        target.write_bytes(b"preview video")

    with patch("myUtils.video_processor.process_video", side_effect=render):
        Worker(client.runtime_home, task_id).run()
    assert client.app_store.get(task_id)["status"] == "succeeded"
    assert client.get(f"/api/v2/processing-previews/{task_id}/video").content == b"preview video"
    assert client.post("/api/v2/processing-previews", json=body).json()["id"] == task_id
    assert len(client.get("/api/v2/materials").json()["items"]) == 1
    body["processing_config"]["watermarkRegions"] = [{**REGION, "x": 70}]
    assert client.post("/api/v2/processing-previews", json=body).json()["id"] != task_id


def test_watermark_config_roundtrips_and_invalid_submission_is_not_queued(client):
    config = watermark_config()
    saved = client.put("/api/v2/settings", json={"videoProcessing": config})
    assert saved.status_code == 200, saved.text
    assert client.get("/api/v2/settings").json()["videoProcessing"]["watermarkRegions"] == [REGION]
    response = client.post("/api/v2/downloads", json={"url": "https://www.youtube.com/watch?v=2-THtXTgawc",
        "preprocess": True, "processing_config": {**config, "watermarkRegions": []}})
    assert response.status_code == 400
    assert client.app_store.list() == []
