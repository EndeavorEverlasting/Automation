"""Container engine and frame backend acceptance. No network, no FFmpeg, no playback.

Unit tests use synthetic sample tables. Live tests decode the committed synthetic
H.264/AAC fixture and run only where the host provides the named backend.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ENGINE = Path(__file__).resolve().parents[1] / "capabilities" / "media-engine"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "media-engine" / "testsrc-h264-aac.mp4"
sys.path.insert(0, str(ENGINE))
import media_frames  # noqa: E402
import media_isobmff as m  # noqa: E402
from testing_fixtures import write_synthetic  # noqa: E402

FORBIDDEN_EXECUTABLES = {"ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"}


def box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I4s", 8 + len(body), kind) + body


def full(kind: bytes, version: int, flags: int, *parts: bytes) -> bytes:
    return box(kind, struct.pack(">I", (version << 24) | flags), *parts)


def payloads(path: Path, kind: str) -> list[bytes]:
    movie = m.parse(path)
    track = movie.first(kind)
    with path.open("rb") as fh:
        out = []
        for offset, size in zip(track.offsets, track.sizes):
            fh.seek(offset)
            out.append(fh.read(size))
    return out


def fragmented(samples: list[bytes], *, base_is_moof: bool = True) -> bytes:
    """A minimal fMP4: one audio track in moov, samples in one moof/mdat pair."""
    stsd = struct.pack(">II", 0, 1) + struct.pack(">I4s", 16, b"mp4a") + b"\0" * 8
    tkhd = full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 1, 0, 0), b"\0" * 52, struct.pack(">II", 0, 0))
    mdhd = full(b"mdhd", 0, 0, struct.pack(">IIIIHH", 0, 0, 48000, 0, 0x55C4, 0))
    hdlr = full(b"hdlr", 0, 0, struct.pack(">I4s12x", 0, b"soun"), b"\0")
    stbl = box(b"stbl", box(b"stsd", stsd), full(b"stts", 0, 0, b"\0" * 4), full(b"stsc", 0, 0, b"\0" * 4),
               full(b"stsz", 0, 0, b"\0" * 8), full(b"stco", 0, 0, b"\0" * 4))
    trak = box(b"trak", tkhd, box(b"mdia", mdhd, hdlr, box(b"minf", full(b"smhd", 0, 0, b"\0" * 4), stbl)))
    mvex = box(b"mvex", full(b"trex", 0, 0, struct.pack(">IIIII", 1, 1, 1024, 0, 0)))
    moov = box(b"moov", full(b"mvhd", 0, 0, struct.pack(">IIII", 0, 0, 1000, 0), b"\0" * 80), trak, mvex)
    ftyp = box(b"ftyp", b"iso6", b"\0\0\0\0", b"iso6")
    entries = b"".join(struct.pack(">I", len(s)) for s in samples)

    def moof(offset: int) -> bytes:
        tfhd = full(b"tfhd", 0, 0x20000 if base_is_moof else 0, struct.pack(">I", 1))
        trun = full(b"trun", 0, 0x201, struct.pack(">Ii", len(samples), offset), entries)
        return box(b"moof", full(b"mfhd", 0, 0, struct.pack(">I", 1)), box(b"traf", tfhd, trun))

    size = len(moof(0))
    return ftyp + moov + moof(size + 8) + box(b"mdat", b"".join(samples))


class ContainerEngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_probe_reports_tracks_without_any_process(self):
        source = write_synthetic(self.root / "a v.mp4", seconds=3)
        with patch.object(subprocess, "run", side_effect=AssertionError("no process")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("no process")):
            packet = m.probe(source)
        self.assertEqual([t["kind"] for t in packet["tracks"]], ["video", "audio"])
        self.assertEqual(packet["tracks"][0]["width"], 160)
        self.assertEqual(packet["tracks"][0]["sync_samples"], 3)
        self.assertAlmostEqual(packet["duration_seconds"], 3.0, delta=0.01)
        self.assertFalse(packet["fragmented"])

    def test_mux_split_streams_copies_samples_byte_for_byte(self):
        video = write_synthetic(self.root / "v.mp4", audio=False)
        audio = write_synthetic(self.root / "a.m4a", video=False)
        out = self.root / "out.mp4"
        packet = m.mux(video, audio, out)
        self.assertEqual([t["kind"] for t in packet["tracks"]], ["video", "audio"])
        self.assertEqual(payloads(out, "video"), payloads(video, "video"))
        self.assertEqual(payloads(out, "audio"), payloads(audio, "audio"))
        before = out.read_bytes()
        with self.assertRaisesRegex(m.MediaFormatError, "OUTPUT_EXISTS"):
            m.mux(video, audio, out)  # never overwrites a promoted artifact
        self.assertEqual(out.read_bytes(), before)

    def test_extract_audio_is_lossless_copy(self):
        source = write_synthetic(self.root / "src.mp4")
        out = self.root / "audio.m4a"
        packet = m.extract_audio(source, out)
        self.assertEqual([t["kind"] for t in packet["tracks"]], ["audio"])
        self.assertEqual(payloads(out, "audio"), payloads(source, "audio"))
        self.assertEqual(m.parse(out).major_brand, "M4A ")

    def test_fragmented_input_is_defragmented(self):
        samples = [bytes([i]) * (10 + i) for i in range(12)]
        for base_is_moof in (True, False):
            with self.subTest(base_is_moof=base_is_moof):
                src = self.root / f"frag-{base_is_moof}.m4a"
                src.write_bytes(fragmented(samples, base_is_moof=base_is_moof))
                movie = m.parse(src)
                self.assertTrue(movie.fragmented)
                self.assertEqual(payloads(src, "audio"), samples)
                out = self.root / f"defrag-{base_is_moof}.m4a"
                m.extract_audio(src, out)
                self.assertFalse(m.parse(out).fragmented)
                self.assertEqual(payloads(out, "audio"), samples)

    def test_negative_composition_offsets_round_trip(self):
        src = write_synthetic(self.root / "src.mp4", audio=False)
        movie = m.parse(src)
        track = movie.first("video")
        for i in range(track.count):
            track.ctos[i] = -50 if i % 2 else 100
        out = self.root / "signed.mp4"
        m.write([m._Plan(src, track, 0, track.count, 1)], out, brand=b"isom")
        self.assertEqual(list(m.parse(out).first("video").ctos), list(track.ctos))

    def test_gop_cut_selects_presentation_frame_with_reordering(self):
        src = write_synthetic(self.root / "src.mp4", audio=False, seconds=2)
        movie = m.parse(src)
        track = movie.first("video")
        # Decode order I P B B ... with composition offsets: P shown after its Bs.
        pattern = [100, 300, 0, 0]
        for i in range(track.count):
            track.ctos[i] = pattern[(i % 10) % 4] if i % 10 else 100
        reordered = self.root / "reordered.mp4"
        m.write([m._Plan(src, track, 0, track.count, 1)], reordered, brand=b"isom")
        info = m.cut_gop(reordered, 1.45, self.root / "gop.mp4")
        full_track = m.parse(reordered).first("video")
        dts, pts, starts = 0, [], []
        for i in range(full_track.count):
            starts.append(dts)
            pts.append(dts + full_track.ctos[i])
            dts += full_track.durations[i]
        wanted = max((i for i in range(full_track.count) if pts[i] <= 1450), key=lambda i: pts[i])
        key = max(i for i in range(wanted + 1) if full_track.is_sync(i))
        gop = m.parse(self.root / "gop.mp4").first("video")
        self.assertEqual(gop.count, 10)
        self.assertTrue(gop.is_sync(0))
        self.assertEqual(payloads(self.root / "gop.mp4", "video"), payloads(reordered, "video")[key:key + 10])
        local = sorted(pts[key:key + 10])
        self.assertEqual(local[info["rank_all"]], pts[wanted])
        self.assertNotEqual(info["rank_all"], wanted - key)  # reordering really mattered

    def test_malformed_inputs_fail_closed_with_typed_status(self):
        good = write_synthetic(self.root / "good.mp4").read_bytes()
        cases = {
            "garbage": b"not a container at all",
            "overflow": struct.pack(">I4s", 0xFFFFFF, b"ftyp") + b"isom0000",
            "truncated": good[: len(good) // 3],
            "encrypted": good[:good.rindex(b"avc1")] + b"encv" + good[good.rindex(b"avc1") + 4:],
            "no_moov": box(b"ftyp", b"isom", b"\0" * 4) + box(b"mdat", b"x" * 64),
        }
        for name, data in cases.items():
            path = self.root / (name + ".mp4")
            path.write_bytes(data)
            with self.subTest(case=name), self.assertRaises(m.MediaFormatError) as ctx:
                m.parse(path)
            self.assertRegex(ctx.exception.status, r"^[A-Z0-9_]+$")

    def test_sample_offsets_cannot_point_outside_file(self):
        src = write_synthetic(self.root / "src.mp4")
        data = bytearray(src.read_bytes())
        co64 = data.index(b"co64")
        struct.pack_into(">Q", data, co64 + 12, 1 << 40)
        bad = self.root / "bad.mp4"
        bad.write_bytes(bytes(data))
        with self.assertRaises(m.MediaFormatError):
            m.parse(bad)

    def test_frame_backend_selection_is_explicit_and_never_libav(self):
        self.assertEqual(media_frames.select_backend({}, "win32"), "windows-media-foundation")
        self.assertEqual(media_frames.select_backend({}, "linux"), "gstreamer")
        self.assertEqual(media_frames.select_backend({"AUTOMATION_FRAME_BACKEND": "gstreamer"}, "win32"),
                         "gstreamer")
        with self.assertRaises(media_frames.FrameBackendUnavailable):
            media_frames.select_backend({"AUTOMATION_FRAME_BACKEND": "libav"}, "linux")
        media_frames._gst_plugin.cache_clear()
        with patch.object(media_frames, "_gst_plugin", side_effect=lambda name: "libav"):
            with self.assertRaisesRegex(media_frames.FrameBackendUnavailable, "FORBIDDEN_DECODER_PLUGIN"):
                media_frames._gst_chain("avc1")

    def test_frame_requests_are_validated_before_any_decoder(self):
        src = write_synthetic(self.root / "src.mp4", seconds=2)
        with patch.object(media_frames.subprocess, "run", side_effect=AssertionError("decoder launched")):
            for requests in ([], [(5.0, self.root / "late.png")], [(-1.0, self.root / "neg.png")]):
                with self.subTest(requests=requests), self.assertRaises(media_frames.FrameError):
                    media_frames.extract_frames(src, requests)
            garbage = self.root / "garbage.mp4"
            garbage.write_bytes(b"junk" * 10)
            with self.assertRaises(media_frames.FrameError):
                media_frames.extract_frames(garbage, [(0.0, self.root / "x.png")])

    def test_media_foundation_request_is_file_only(self):
        src = write_synthetic(self.root / "src.mp4", seconds=2)
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"], seen["kwargs"] = argv, kwargs
            import json
            request = json.loads(Path(argv[argv.index("-Request") + 1]).read_text(encoding="utf-8"))
            for frame in request["frames"]:
                Path(frame["output"]).write_bytes(b"\x89PNG fixture")
            return subprocess.CompletedProcess(argv, 0, stdout='{"status":"FRAMES_WRITTEN"}\n', stderr="")

        with patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "windows-media-foundation"}), \
             patch.object(media_frames, "_powershell", return_value="powershell.exe"), \
             patch.object(media_frames.sys, "platform", "win32"), \
             patch.object(media_frames.subprocess, "run", side_effect=fake_run):
            packet = media_frames.extract_frames(src, [(1.0, self.root / "one.png")])
        self.assertEqual(packet["backend"], "windows-media-foundation")
        argv = seen["argv"]
        self.assertEqual(argv[argv.index("-File") + 1], str(ENGINE / "frames_mf.ps1"))
        self.assertIn("-NonInteractive", argv)
        self.assertIs(seen["kwargs"]["stdin"], subprocess.DEVNULL)
        self.assertFalse(Path(argv[0]).name.lower() in FORBIDDEN_EXECUTABLES)


def _gst_ready() -> bool:
    if not shutil.which("gst-launch-1.0"):
        return False
    return media_frames.readiness({"AUTOMATION_FRAME_BACKEND": "gstreamer"}).get("available", False)


@unittest.skipUnless(_gst_ready(), "GStreamer with a non-libav H.264 decoder not installed")
class GStreamerLiveTests(unittest.TestCase):
    def test_decodes_exact_frames_from_real_h264(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "gstreamer"}):
            root = Path(tmp)
            packet = media_frames.extract_frames(FIXTURE, [(0.0, root / "a.png"), (1.6, root / "b.jpg")],
                                                 max_width=80)
            self.assertEqual(packet["codec"], "avc1")
            self.assertEqual([f["file"] for f in packet["frames"]], ["a.png", "b.jpg"])
            self.assertTrue((root / "a.png").read_bytes().startswith(b"\x89PNG"))
            self.assertTrue((root / "b.jpg").read_bytes().startswith(b"\xff\xd8"))
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["a.png", "b.jpg"])

    def test_remuxed_output_still_decodes(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "gstreamer"}):
            root = Path(tmp)
            out = root / "remux.mp4"
            m.mux(FIXTURE, None, out)
            self.assertEqual(payloads(out, "video"), payloads(FIXTURE, "video"))
            media_frames.extract_frames(out, [(2.9, root / "last.png")])
            self.assertTrue((root / "last.png").stat().st_size > 0)


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("AUTOMATION_MF_LIVE_TEST") == "1",
                     "Set AUTOMATION_MF_LIVE_TEST=1 on a Windows host with Media Foundation")
class MediaFoundationLiveTests(unittest.TestCase):
    def test_decodes_real_h264_through_windows_media_foundation(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"AUTOMATION_FRAME_BACKEND": "windows-media-foundation"}):
            root = Path(tmp)
            packet = media_frames.extract_frames(FIXTURE, [(1.0, root / "mf.png")])
            self.assertEqual(packet["backend"], "windows-media-foundation")
            self.assertTrue((root / "mf.png").read_bytes().startswith(b"\x89PNG"))


class FixtureIntegrityTests(unittest.TestCase):
    def test_committed_fixture_is_synthetic_and_parses(self):
        packet = m.probe(FIXTURE)
        self.assertEqual([t["codec"] for t in packet["tracks"]], ["avc1", "mp4a"])
        self.assertLess(FIXTURE.stat().st_size, 64 * 1024)
        self.assertEqual(len(hashlib.sha256(FIXTURE.read_bytes()).hexdigest()), 64)


if __name__ == "__main__":
    unittest.main()
