"""Offline acceptance canaries for host media artifact delivery. No network access."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import deliver_artifact as d
sys.path.insert(0, str(ROOT.parent / "media-engine"))
import media_isobmff  # noqa: E402
from testing_fixtures import write_synthetic  # noqa: E402

LEGACY_TOOLS = {"ffmpeg", "ffprobe"}


class ArtifactDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "private-output"
        self.url = "https://www.instagram.com/reel/DfOrNZxJkHI/?utm_source=tracker"
        self.selectors = []

    def runner(self, argv, **kwargs):
        self.assertFalse(kwargs["shell"])
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn("utm_source", " ".join(argv))
        self.assertNotIn(Path(argv[0]).name, LEGACY_TOOLS)
        self.assertIn("--ignore-config", argv)
        self.assertIn("--no-playlist", argv)
        self.assertIn("--no-remote-components", argv)
        self.assertEqual(argv[argv.index("--fixup") + 1], "never")
        self.assertNotIn("-x", argv)
        self.assertNotIn("--merge-output-format", argv)
        tools = Path(argv[argv.index("--ffmpeg-location") + 1])
        self.assertTrue(tools.is_dir())
        self.assertEqual(list(tools.iterdir()), [])
        template = argv[argv.index("-o") + 1]
        selector = argv[argv.index("-f") + 1]
        self.selectors.append(selector)
        if selector.startswith("ba"):
            write_synthetic(Path(template.replace("%(ext)s", "m4a")), video=False)
        elif selector.startswith("bv"):
            # DASH-style video-only stream: forces the built-in mux path.
            write_synthetic(Path(template.replace("%(ext)s", "mp4")), audio=self.premuxed)
        else:
            Path(template.replace("%(ext)s", "mp4")).write_bytes(b"synthetic direct mp4")
        return subprocess.CompletedProcess(argv, 0)

    selectors: list
    premuxed = False

    def which(self, name):
        self.assertNotIn(name, LEGACY_TOOLS)
        return "/test/" + name

    def test_video_written_and_hash_verified(self):
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=self.runner):
            packet, receipt = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["status"], "DELIVERED")
        self.assertEqual(packet["mode"], "video")
        self.assertEqual(packet["source"]["url"], "https://www.instagram.com/reel/DfOrNZxJkHI")
        self.assertEqual([a["role"] for a in packet["artifacts"]], ["video"])
        video = receipt.parent / "video.mp4"
        self.assertTrue(video.is_file())
        self.assertEqual(packet["artifacts"][0]["sha256"], hashlib.sha256(video.read_bytes()).hexdigest())
        self.assertEqual(packet, json.loads(receipt.read_text()))
        self.assertEqual(sorted(p.name for p in receipt.parent.iterdir()), ["receipt.json", "video.mp4"])
        self.assertNotIn("utm_source", receipt.read_text())
        self.assertEqual(self.selectors, [d.BEST_SELECTOR, d.AUDIO_SELECTOR])
        tracks = media_isobmff.probe(video)["tracks"]
        self.assertEqual([t["kind"] for t in tracks], ["video", "audio"])

    def test_premuxed_stream_skips_second_download(self):
        self.premuxed = True
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=self.runner):
            packet, receipt = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["status"], "DELIVERED")
        self.assertEqual(self.selectors, [d.BEST_SELECTOR])

    def test_missing_audio_stream_blocks_instead_of_silent_video(self):
        def runner(argv, **kwargs):
            if argv[argv.index("-f") + 1].startswith("ba"):
                return subprocess.CompletedProcess(argv, 1)
            return self.runner(argv, **kwargs)
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=runner):
            packet, receipt = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["failure"], "AUDIO_STREAM_UNAVAILABLE")
        self.assertFalse(list(self.out.glob("media-*")))
        self.assertFalse(list(self.out.glob(".media-acquire-*")))

    def test_non_container_download_is_rejected_not_promoted(self):
        def runner(argv, **kwargs):
            Path(argv[argv.index("-o") + 1].replace("%(ext)s", "mp4")).write_bytes(b"<html>not media</html>")
            return subprocess.CompletedProcess(argv, 0)
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=runner):
            packet, _ = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["failure"], "CONTAINER_REJECTED")
        self.assertFalse(list(self.out.glob("media-*")))

    def test_small_video_prefers_480p_and_proves_selection(self):
        selected = []
        def small_runner(argv, **kwargs):
            selected.extend(argv)
            return self.runner(argv, **kwargs)
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=small_runner):
            packet, receipt = d.capture(self.url, "video", self.out, quality="small")
        self.assertEqual(packet["status"], "DELIVERED")
        self.assertEqual(packet["quality"], "small")
        self.assertEqual(selected[selected.index("-f") + 1], d.SMALL_SELECTOR)
        self.assertTrue(d.SMALL_SELECTOR.startswith("bv[ext=mp4][height<=480]"))
        self.assertEqual(json.loads(receipt.read_text())["quality"], "small")

    def test_direct_video_avoids_media_tool_lookup_and_postprocessing(self):
        from jsonschema import Draft202012Validator
        calls = []
        def lookup(name):
            self.assertEqual(name, "yt-dlp")
            return "/test/yt-dlp"

        def direct_runner(argv, **kwargs):
            calls.append(argv)
            self.assertEqual(argv[argv.index("-f") + 1], "b[protocol=https][ext=mp4]")
            self.assertEqual(argv[argv.index("--fixup") + 1], "never")
            self.assertEqual(argv[argv.index("--downloader") + 1], "native")
            directory = Path(argv[argv.index("--ffmpeg-location") + 1])
            self.assertTrue(directory.is_dir())
            self.assertEqual(list(directory.iterdir()), [])
            self.assertNotIn("--merge-output-format", argv)
            self.assertNotIn("-x", argv)
            self.assertEqual(argv[-1], "https://www.instagram.com/reel/DfOrNZxJkHI")
            return self.runner(argv, **kwargs)

        with patch.object(d.shutil, "which", side_effect=lookup), \
             patch.object(d.subprocess, "run", side_effect=direct_runner):
            packet, receipt = d.capture(self.url, "video", self.out, quality="direct")
        self.assertEqual(packet["status"], "DELIVERED")
        self.assertEqual(packet["quality"], "direct")
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(p.name for p in receipt.parent.iterdir()), ["receipt.json", "video.mp4"])
        schema = json.loads((ROOT / "schemas/media-artifact-delivery.v1.schema.json").read_text())
        Draft202012Validator(schema).validate(packet)
        self.assertFalse(Draft202012Validator(schema).is_valid(dict(packet, mode="audio")))
        self.assertFalse(Draft202012Validator(schema).is_valid(dict(packet, mode="audio", quality="small")))

    def test_direct_unavailable_format_does_not_fall_back(self):
        with patch.object(d.shutil, "which", return_value="/test/yt-dlp") as lookup, \
             patch.object(d.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            packet, receipt = d.capture(self.url, "video", self.out, quality="direct")
        lookup.assert_called_once_with("yt-dlp")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(packet["failure"], "PROVIDER_OR_PROCESS_ERROR")
        self.assertTrue(receipt.is_file())
        self.assertFalse(list(self.out.glob("media-*")))
        self.assertFalse(list(self.out.glob(".media-acquire-*")))

    def test_direct_non_mp4_is_not_promoted(self):
        def wrong_format(argv, **kwargs):
            Path(argv[argv.index("-o") + 1].replace("%(ext)s", "webm")).write_bytes(b"fixture")
            return subprocess.CompletedProcess(argv, 0)
        with patch.object(d.shutil, "which", return_value="/test/yt-dlp"), \
             patch.object(d.subprocess, "run", side_effect=wrong_format):
            packet, _ = d.capture(self.url, "video", self.out, quality="direct")
        self.assertEqual(packet["failure"], "MEDIA_NOT_PRODUCED")
        self.assertFalse(list(self.out.glob("media-*")))

    def test_quality_fails_closed_for_invalid_options(self):
        for mode, quality in (("video", "unsafe"), ("audio", "small"),
                              ("hybrid", "maximum"), ("hybrid", "direct"), ("audio", "direct"), ("video", "")):
            with self.subTest(mode=mode, quality=quality), self.assertRaises(d.DeliveryError):
                d.capture(self.url, mode, self.out, quality=quality)

    def test_audio_and_hybrid_have_independent_verified_artifacts(self):
        for mode in ("audio", "hybrid"):
            with self.subTest(mode=mode), \
                 patch.object(d.shutil, "which", side_effect=self.which), \
                 patch.object(d.subprocess, "run", side_effect=self.runner):
                packet, receipt = d.capture("https://youtu.be/pl0EltNU5p0", mode, self.out)
            self.assertEqual(packet["status"], "DELIVERED")
            self.assertEqual([item["role"] for item in packet["artifacts"]],
                             ["audio"] if mode == "audio" else ["video", "audio"])
            audio = receipt.parent / "audio.m4a"
            self.assertEqual([t["kind"] for t in media_isobmff.probe(audio)["tracks"]], ["audio"])
            self.assertEqual(sorted(p.name for p in receipt.parent.iterdir()),
                             ["audio.m4a", "receipt.json"] if mode == "audio"
                             else ["audio.m4a", "receipt.json", "video.mp4"])

    def test_unavailable_adapter_produces_blocked_receipt(self):
        with patch.object(d.shutil, "which", return_value=None):
            packet, receipt = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["failure"], "YTDLP_UNAVAILABLE")
        self.assertEqual(packet["artifacts"], [])
        self.assertEqual(json.loads(receipt.read_text()), packet)
        self.assertEqual(len(list(self.out.glob(".media-acquire-*"))), 0)

    def test_every_mode_needs_only_ytdlp(self):
        looked_up = []
        def which(name):
            looked_up.append(name)
            return "/test/yt-dlp" if name == "yt-dlp" else None
        for mode in ("video", "audio", "hybrid"):
            with self.subTest(mode=mode), patch.object(d.shutil, "which", side_effect=which), \
                 patch.object(d.subprocess, "run", side_effect=self.runner):
                packet, _ = d.capture(self.url, mode, self.out)
            self.assertEqual(packet["status"], "DELIVERED")
        self.assertEqual(set(looked_up), {"yt-dlp"})

    def test_provider_failure_cleans_staging_and_redacts_tool_output(self):
        def deny(argv, **kwargs):
            self.assertFalse(kwargs["shell"])
            return subprocess.CompletedProcess(argv, 1, stderr=b"PRIVATE TOKEN")
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=deny):
            packet, receipt = d.capture(self.url, "video", self.out)
        self.assertEqual(packet["failure"], "PROVIDER_OR_PROCESS_ERROR")
        self.assertNotIn("PRIVATE TOKEN", receipt.read_text())
        self.assertFalse(list(self.out.glob(".media-acquire-*")))

    def test_invalid_input_and_output_git_boundary(self):
        bad = ["http://youtube.com/watch?v=pl0EltNU5p0",
               "https://youtube.com.evil.org/watch?v=pl0EltNU5p0",
               "https://user:secret@youtube.com/watch?v=pl0EltNU5p0",
               "https://localhost/secret"]
        for url in bad:
            with self.subTest(url=url), self.assertRaises(d.DeliveryError):
                d.capture(url, "video", self.out)
        with self.assertRaisesRegex(d.DeliveryError, "OUTPUT_INSIDE_REPOSITORY"):
            d.capture(self.url, "video", ROOT / "Outputs")
        with self.assertRaisesRegex(d.DeliveryError, "INVALID_LIMIT"):
            d.capture(self.url, "video", self.out, max_mb=5000)

    def test_oversize_and_empty_payload_fail_closed(self):
        for payload, expected in ((b"", "EMPTY_ARTIFACT"), (b"x" * 1024 * 1024 * 2, "ARTIFACT_TOO_LARGE")):
            def runner(argv, **kwargs):
                path = Path(argv[argv.index("-o") + 1].replace("%(ext)s", "mp4"))
                path.write_bytes(payload)
                return subprocess.CompletedProcess(argv, 0)
            with self.subTest(status=expected), \
                 patch.object(d.shutil, "which", side_effect=self.which), \
                 patch.object(d.subprocess, "run", side_effect=runner):
                packet, receipt = d.capture(self.url, "video", self.out, max_mb=1, quality="direct")
            self.assertEqual(packet["failure"], expected)
            self.assertTrue(receipt.is_file())
            self.assertEqual(list(self.out.glob("media-*")), [])

    def test_versioned_receipt_schema_rejects_false_success(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((ROOT / "schemas/media-artifact-delivery.v1.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        with patch.object(d.shutil, "which", side_effect=self.which), \
             patch.object(d.subprocess, "run", side_effect=self.runner):
            packet, _ = d.capture(self.url, "video", self.out)
        Draft202012Validator(schema).validate(packet)
        invalid = dict(packet, artifacts=[], failure="FALSE_SUCCESS")
        self.assertFalse(Draft202012Validator(schema).is_valid(invalid))

    @unittest.skipIf(os.name == "nt", "POSIX standalone consumer canary")
    def test_isolated_cli_consumer_using_fake_host_tool(self):
        # A normal consumer uses only the documented CLI: no imports, no network.
        fakebin = Path(self.temp.name) / "bin"
        fakebin.mkdir()
        binary = fakebin / "yt-dlp"
        fixture = write_synthetic(Path(self.temp.name) / "fixture.mp4")
        binary.write_text(
            "#!/usr/bin/env python3\n"
            "import sys,pathlib,shutil\n"
            "a=sys.argv; p=a[a.index('-o')+1].replace('%(ext)s','mp4')\n"
            f"shutil.copyfile({str(fixture)!r}, p)\n", encoding="utf-8")
        binary.chmod(0o700)
        # No media tool on PATH at all: delivery muxes with the built-in engine.
        env = dict(os.environ, PATH=str(fakebin) + os.pathsep + os.environ.get("PATH", ""))
        command = [sys.executable, str(ROOT / "deliver_artifact.py"),
                   "--url", "https://www.youtube.com/shorts/pl0EltNU5p0",
                   "--mode", "video", "--output-dir", str(self.out)]
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads(result.stdout)
        self.assertEqual(info["status"], "DELIVERED")
        receipt = json.loads(Path(info["receipt"]).read_text())
        delivered = Path(info["receipt"]).parent / "video.mp4"
        self.assertEqual(receipt["artifacts"][0]["bytes"], delivered.stat().st_size)
        self.assertEqual([t["kind"] for t in media_isobmff.probe(delivered)["tracks"]], ["video", "audio"])


if __name__ == "__main__":
    unittest.main()
