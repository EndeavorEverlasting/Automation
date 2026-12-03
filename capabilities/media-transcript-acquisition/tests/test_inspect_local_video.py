import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


CAPABILITY = Path(__file__).resolve().parents[1]
REPO = CAPABILITY.parents[1]
INSPECTOR = CAPABILITY / "inspect_local_video.py"
FIXTURE = REPO / "tests" / "fixtures" / "media-engine" / "testsrc-h264-aac.mp4"
sys.path.insert(0, str(CAPABILITY))

from adapters import media_files
from inspect_local_video import inspect
from social_insights import AcquisitionError, sample_frames

sys.path.insert(0, str(CAPABILITY.parent / "media-engine"))
import media_frames  # noqa: E402
from testing_fixtures import write_synthetic  # noqa: E402

LEGACY = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}


class VideoProcessingBoundaryTests(unittest.TestCase):
    def test_probe_is_in_process_and_never_launches_a_media_tool(self):
        with tempfile.TemporaryDirectory() as temp:
            media = write_synthetic(Path(temp) / "recording with spaces.mp4", seconds=3)
            with patch.object(subprocess, "run", side_effect=AssertionError("no process")):
                info = media_files.probe_video(media)
        self.assertAlmostEqual(info["duration_seconds"], 3.0, delta=0.01)
        self.assertEqual((info["width"], info["height"], info["codec"]), (160, 90, "avc1"))

    def test_frame_requests_reach_only_the_selected_os_backend(self):
        with tempfile.TemporaryDirectory() as temp:
            media = write_synthetic(Path(temp) / "clip.mp4", seconds=20)
            launched = []

            def fake_extract(source, seconds, output, max_width):
                launched.append((seconds, output.name, max_width))
                output.write_bytes(b"\xff\xd8fixture")

            with patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "gstreamer"}), \
                 patch.object(media_frames, "_gst_extract", side_effect=fake_extract):
                media_files.extract_frame(media, Path(temp) / "frame.png", 0.5)
                media_files.sample_preview_frames(media, Path(temp), 3)
        self.assertEqual(launched, [(0.5, "frame.png", None), (0, "frame-001.jpg", 640),
                                    (8, "frame-002.jpg", 640), (16, "frame-003.jpg", 640)])

    def test_missing_backend_stops_before_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source = write_synthetic(Path(temp) / "recording.mp4")
            output = source.parent / "review"
            with patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "gstreamer"}), \
                 patch.object(media_frames.shutil, "which", return_value=None), \
                 patch.object(media_frames.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "GSTREAMER_UNAVAILABLE"):
                    inspect(source, output, [0.5])
                with self.assertRaisesRegex(AcquisitionError, "VIDEO_ADAPTER_UNAVAILABLE"):
                    sample_frames(source, source.parent / "frames")
            run.assert_not_called()
            self.assertFalse(output.exists())

    def test_non_container_source_is_rejected_without_decoding(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "renamed.mp4"
            source.write_bytes(b"MZ\x90\x00 not a video")
            with patch.object(media_frames.subprocess, "run", side_effect=AssertionError("decoder")):
                with self.assertRaisesRegex(ValueError, "No finite-duration video stream"):
                    inspect(source, Path(temp) / "review", [])


def _backend_ready() -> bool:
    return bool(media_frames.readiness().get("available")) and "avc1" in media_frames.readiness().get("codecs", ["avc1"])


@unittest.skipUnless(_backend_ready() and sys.platform != "win32" or os.environ.get("AUTOMATION_MF_LIVE_TEST") == "1",
                     "Host frame backend with H.264 support required")
class LocalVideoTests(unittest.TestCase):
    def test_local_fingerprint_seeks_and_no_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="local video ") as temp:
            root = Path(temp)
            source = root / "Screen Recording -  two spaces.mp4"
            shutil.copyfile(FIXTURE, source)
            before = source.read_bytes()
            command = [sys.executable, str(INSPECTOR), "--input", str(source)]
            out = root / "review"
            subprocess.run(
                [*command, "--out-dir", str(out), "--at", "1.1", "--at", "0.2", "--at", "1.1"],
                check=True, timeout=120, capture_output=True,
            )
            text = (out / "source.json").read_text(encoding="utf-8")
            result = json.loads(text)
            self.assertEqual(result["processing"], "FILES_ONLY")
            self.assertEqual(result["source"]["sha256"], hashlib.sha256(before).hexdigest())
            self.assertEqual(result["source"]["bytes"], len(before))
            self.assertAlmostEqual(result["source"]["duration_seconds"], 3, delta=0.05)
            self.assertEqual(result["source"]["codec"], "avc1")
            self.assertNotIn(source.name, text)
            self.assertEqual([item["requested_seconds"] for item in result["frames"]], [0.2, 1.1])
            for item in result["frames"]:
                data = (out / item["file"]).read_bytes()
                self.assertTrue(data.startswith(b"\x89PNG"))
                self.assertEqual(item["sha256"], hashlib.sha256(data).hexdigest())
            for target, args in ((out, []), (root / "outside", ["--at", "11"])):
                rejected = subprocess.run(
                    [*command, "--out-dir", str(target), *args], capture_output=True, timeout=60
                )
                self.assertEqual(rejected.returncode, 2)
                self.assertNotIn(str(source).encode(), rejected.stderr)
            self.assertFalse((root / "outside").exists())
            self.assertEqual(text, (out / "source.json").read_text(encoding="utf-8"))
            social_output = root / "review with % signs" / "social.json"
            subprocess.run(
                [sys.executable, str(CAPABILITY / "social_insights.py"),
                 "--url", "https://www.instagram.com/reel/fixture", "--strategy", "offline",
                 "--media-file", str(source), "--out", str(social_output)],
                check=True, timeout=120, capture_output=True,
            )
            social = json.loads(social_output.read_text(encoding="utf-8"))
            self.assertEqual(social["status"], "EVIDENCE_READY")
            self.assertTrue(social["frames"])
            self.assertEqual(before, source.read_bytes())


if __name__ == "__main__":
    unittest.main()
