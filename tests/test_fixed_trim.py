import shutil
import subprocess
from unittest.mock import patch

import pytest

from myUtils.video_processor import normalize_video_processing_config, probe_video, process_video
from tests.test_web import client, material  # noqa: F401


def fixed_trim(head, tail):
    return {
        "trimEnabled": True, "trimMode": "fixed",
        "trimHeadSeconds": head, "trimTailSeconds": tail,
        "speedEnabled": False, "cropEnabled": False, "edgeGuardEnabled": False,
        "frameDropEnabled": False, "pinkFilterEnabled": False, "lightSweep": False,
    }


def test_trim_settings_and_legacy_defaults(client):
    assert normalize_video_processing_config({"trimHeadMin": 1})["trimMode"] == "random"
    config = fixed_trim(12.5, 0)
    response = client.put("/api/v2/settings", json={"videoProcessing": config})
    assert response.status_code == 200, response.text
    saved = client.get("/api/v2/settings").json()["videoProcessing"]
    assert config.items() <= saved.items()
    for invalid in [-1, "nan", "inf", "invalid"]:
        with pytest.raises(ValueError, match="裁剪秒数"):
            normalize_video_processing_config(fixed_trim(0, invalid))


@pytest.mark.parametrize("endpoint", ["processing", "processing-previews"])
def test_invalid_trim_does_not_queue(client, endpoint):
    row = material(client)
    body = {"material_id": row["id"], "processing_config": fixed_trim(1.5, 2.5)}
    with patch("sau_core.services.probe_video", return_value={"duration": 4}):
        response = client.post(f"/api/v2/{endpoint}", json=body)
    assert response.status_code == 400
    assert "小于视频时长" in response.json()["message"]
    assert not client.app_store.list(kind="processing")
    body["processing_config"]["trimEnabled"] = False
    assert client.post(f"/api/v2/{endpoint}", json=body).status_code == 202


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg required")
def test_fixed_trim_keeps_expected_frames_and_audio(tmp_path):
    source = tmp_path / "input.mp4"
    # The first second is red, the middle is green and the last second is blue.
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=lime:s=64x64:r=20:d=4",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        "-vf", "drawbox=c=red:t=fill:enable='lt(t,1)',drawbox=c=blue:t=fill:enable='gte(t,3)'",
        "-c:v", "libx264", "-c:a", "aac", str(source),
    ], check=True, capture_output=True, timeout=30)
    for head, tail, first, last in [(1, 0, 1, 2), (0, 1, 0, 1), (1.5, 1.75, 1, 1)]:
        output = tmp_path / f"clip-{head}-{tail}.mp4"
        result = process_video(source, output, fixed_trim(head, tail))
        assert result["operations"]["headTrim"] == head
        assert result["operations"]["tailTrim"] == tail
        info = probe_video(output)
        assert info["duration"] == pytest.approx(4 - head - tail, abs=0.05)
        assert info["has_audio"]
        pixels = subprocess.run([
            "ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=1:1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ], check=True, capture_output=True, timeout=30).stdout
        assert pixels[first] > 200 and pixels[-3 + last] > 200
    with pytest.raises(ValueError, match="小于视频时长"):
        process_video(source, tmp_path / "invalid.mp4", fixed_trim(3, 2))
