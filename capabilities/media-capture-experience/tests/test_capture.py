"""Offline acceptance for the human-facing queue, bridge, and receipt governance."""
from __future__ import annotations

import importlib.util
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("media_capture_experience", ROOT / "capture.py")
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


class CaptureExperienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "media"
        self.url = "https://www.instagram.com/reel/DgBUX6wir9n/?igsh=test"

    def test_quality_dedup_and_mode_validation(self):
        standard = m.enqueue(self.root, self.url, "video", quality="best")
        compact = m.enqueue(self.root, self.url, "video", quality="small")
        self.assertNotEqual(standard["job_id"], compact["job_id"])
        self.assertTrue(m.enqueue(self.root, self.url, "video", quality="small")["deduplicated"])
        with self.assertRaises(m.CaptureError) as exc:
            m.enqueue(self.root, self.url, "audio", quality="small")
        self.assertEqual(exc.exception.status, "INVALID_QUALITY")

    def test_queue_migrates_prequality_database_in_place(self):
        legacy_root = Path(self.tmp.name) / "legacy"
        database = m.connect(legacy_root)
        database.execute("DROP TABLE jobs")
        database.execute("""CREATE TABLE jobs (
 id TEXT PRIMARY KEY, url TEXT NOT NULL, provider TEXT NOT NULL,
 mode TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 receipt TEXT, failure TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
)""")
        database.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)",
                         ("a" * 32, "https://www.instagram.com/p/abc/", "instagram",
                          "video", "queued", 0, None, None, 1, 1))
        database.commit()
        database.close()
        migrated = m.connect(legacy_root)
        values = dict(migrated.execute("SELECT * FROM jobs").fetchone())
        migrated.close()
        self.assertEqual(values["quality"], "best")
        self.assertEqual(values["url"], "https://www.instagram.com/p/abc/")

    def test_bridge_rejects_compact_photo_quality(self):
        from urllib.error import HTTPError
        bridge = m.Bridge(("127.0.0.1", 0), self.root)
        thread = threading.Thread(target=bridge.serve_forever, daemon=True)
        thread.start()
        try:
            body = json.dumps({"url": self.url, "mode": "photos", "quality": "small"}).encode()
            request = Request("http://127.0.0.1:" + str(bridge.server_port) + "/enqueue",
                              method="POST", data=body, headers={
                                  "Authorization": "Bearer " + bridge.secret,
                                  "Content-Type": "application/json"})
            with self.assertRaises(HTTPError) as result:
                urlopen(request, timeout=3)
            self.assertEqual(result.exception.code, 400)
        finally:
            bridge.shutdown()
            bridge.server_close()

    def test_batch_validates_before_queue_mutation(self):
        source = Path(self.tmp.name) / "urls.txt"
        source.write_text("# user-approved public links\n" + self.url + "\n"
                          + "https://www.instagram.com/reel/DgBUX6wir9n/\n"
                          + "https://www.instagram.com/p/C1abcD_123/\n", encoding="utf-8")
        report = m.enqueue_batch(self.root, source, "photos")
        self.assertEqual(report["status"], "QUEUED")
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["new"], 2)
        self.assertEqual(report["deduplicated"], 1)
        self.assertEqual(len(m.jobs(self.root)), 2)
        source.write_text(self.url + "\nhttps://attacker.example/post\n", encoding="utf-8")
        with self.assertRaises(m.CaptureError):
            m.enqueue_batch(self.root, source)
        self.assertEqual(len(m.jobs(self.root)), 2)

    def test_mid_batch_write_failure_rolls_back_entire_transaction(self):
        source = Path(self.tmp.name) / "bulk.txt"
        source.write_text("https://www.instagram.com/reel/C_123abc/\n"
                          "https://www.instagram.com/reel/C_456abc/\n",
                          encoding="utf-8")
        original = m._enqueue_on_db
        count = [0]
        def fail_after_one(*args):
            count[0] += 1
            if count[0] == 2:
                raise OSError("simulated transaction interruption")
            return original(*args)
        with patch.object(m, "_enqueue_on_db", side_effect=fail_after_one):
            with self.assertRaises(OSError):
                m.enqueue_batch(self.root, source, "video")
        self.assertEqual(m.jobs(self.root), [])
        successful = m.enqueue_batch(self.root, source, "video")
        self.assertEqual(successful["new"], 2)
        self.assertEqual(successful["deduplicated"], 0)

    def test_doctor_proves_binary_versions_without_network_or_shell(self):
        import subprocess
        def version(argv, **kwargs):
            self.assertFalse(kwargs["shell"])
            self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
            self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
            self.assertEqual(kwargs["timeout"], 8)
            self.assertIn(argv[1], ("--version", "-version"))
            return subprocess.CompletedProcess(argv, 0, stdout=b"test-version 2026\n")
        with patch.object(m.shutil, "which", side_effect=lambda tool: "/fake/" + tool), \
             patch.object(m.subprocess, "run", side_effect=version):
            report = m.doctor()
        self.assertTrue(report["yt_dlp"])
        self.assertTrue(report["ffmpeg"])
        self.assertTrue(report["media_ready"])
        self.assertEqual(report["yt_dlp_version"], "test-version 2026")
        self.assertEqual(report["ffmpeg_version"], "test-version 2026")
        self.assertEqual(report["proof_ceiling"],
                         "LOCAL_BINARY_PREFLIGHT_NOT_MEDIA_OR_HOST_UI_CERTIFICATION")

    def test_doctor_must_not_claim_readiness_for_broken_binary(self):
        import subprocess
        with patch.object(m.shutil, "which", side_effect=lambda tool: "/fake/" + tool), \
             patch.object(m.subprocess, "run", side_effect=subprocess.TimeoutExpired("doctor", 8)):
            report = m.doctor()
        self.assertFalse(report["media_ready"])
        self.assertFalse(report["yt_dlp"])
        self.assertFalse(report["ffmpeg"])
        self.assertIsNone(report["ffmpeg_version"])

    def test_batch_rejects_oversized_and_empty_lists(self):
        source = Path(self.tmp.name) / "urls.txt"
        source.write_text("# nothing here\n")
        with self.assertRaises(m.CaptureError) as err:
            m.enqueue_batch(self.root, source)
        self.assertEqual(err.exception.status, "INVALID_BATCH_COUNT")
        source.write_text(self.url + "\n" * (m.MAX_BATCH_BYTES + 1))
        with self.assertRaises(m.CaptureError) as err:
            m.enqueue_batch(self.root, source)
        self.assertEqual(err.exception.status, "BATCH_TOO_LARGE")

    def test_search_history_is_literal_and_not_limited_to_recent_items(self):
        url = "https://www.instagram.com/reel/C_123abc/"
        m.enqueue(self.root, url, "video")
        m.enqueue(self.root, "https://www.instagram.com/p/Xn77-___/", "photos")
        result = m.search_history(self.root, "C_123")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["url"], url)
        self.assertEqual(m.search_history(self.root, "never-seen"), [])
        with self.assertRaises(m.CaptureError):
            m.search_history(self.root, "x" * 251)

    def test_source_allowlist_and_canonical_dedup(self):
        first = m.enqueue(self.root, self.url, "video")
        duplicate = m.enqueue(self.root, "https://www.instagram.com/reel/DgBUX6wir9n/", "video")
        other = m.enqueue(self.root, self.url, "photos")
        self.assertFalse(first["deduplicated"])
        self.assertEqual(first["job_id"], duplicate["job_id"])
        self.assertTrue(duplicate["deduplicated"])
        self.assertNotEqual(first["job_id"], other["job_id"])
        for bad in ("file:///etc/passwd", "http://instagram.com/reel/123/",
                    "https://instagram.com.evil.com/reel/123/",
                    "https://user:pass@instagram.com/reel/123/",
                    "https://instagram.com/accounts/login/", "https://instagram.com:abc/p/x/"):
            with self.subTest(bad=bad), self.assertRaises(m.CaptureError):
                m.enqueue(self.root, bad)

    def test_claim_complete_and_explicit_retake(self):
        item = m.enqueue(self.root, self.url)
        claimed = m.claim(self.root)
        self.assertEqual(claimed["id"], item["job_id"])
        self.assertIsNone(m.claim(self.root))
        output = self.root / "proof.json"
        output.write_text("{}")
        m.finish(self.root, claimed["id"], "complete", str(output), None)
        with patch.object(m, "verified_previous_capture", return_value=True):
            self.assertTrue(m.enqueue(self.root, self.url)["deduplicated"])
        again = m.enqueue(self.root, self.url, force=True)
        self.assertNotEqual(again["job_id"], item["job_id"])

    def test_completed_job_with_missing_or_tampered_receipt_is_requeued(self):
        initial = m.enqueue(self.root, self.url, "video")
        claimed = m.claim(self.root)
        self.assertEqual(claimed["id"], initial["job_id"])
        directory = self.root / "fake-delivery"
        directory.mkdir(parents=True)
        receipt = directory / "receipt.json"
        receipt.write_text('{"status":"DELIVERED"}', encoding="utf-8")
        m.finish(self.root, claimed["id"], "complete", str(receipt), None)
        replacement = m.enqueue(self.root, self.url, "video")
        self.assertFalse(replacement["deduplicated"])
        self.assertNotEqual(replacement["job_id"], initial["job_id"])
        history = {job["id"]: job for job in m.jobs(self.root)}
        self.assertEqual(history[initial["job_id"]]["state"], "blocked")
        self.assertEqual(history[initial["job_id"]]["failure"], "RECEIPT_INTEGRITY_CHANGED")

    def test_valid_photo_receipt_dedups_but_media_mutation_invalidates(self):
        original = m.enqueue(self.root, self.url, "photos")
        claimed = m.claim(self.root)
        self.assertEqual(claimed["id"], original["job_id"])
        directory = self.root / "photo-output"
        directory.mkdir(parents=True)
        artifact = directory / "image-01.jpg"
        artifact.write_bytes(b"untampered synthetic media")
        packet = {"status": "MEDIA_EXTRACTED", "output_dir": str(directory),
                  "artifacts": [{"file": artifact.name, "bytes": artifact.stat().st_size,
                                 "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}]}
        receipt = directory / "receipt.json"
        receipt.write_text(json.dumps(packet), encoding="utf-8")
        m.finish(self.root, original["job_id"], "complete", str(receipt), None)
        self.assertEqual(m.enqueue(self.root, self.url, "photos")["job_id"], original["job_id"])
        artifact.write_bytes(b"changed bytes")
        successor = m.enqueue(self.root, self.url, "photos")
        self.assertNotEqual(successor["job_id"], original["job_id"])
        self.assertEqual({j["id"]: j for j in m.jobs(self.root)}[original["job_id"]]["state"], "blocked")

    def test_verification_timeout_becomes_typed_capture_error(self):
        import subprocess
        directory = self.root / "media-done"
        directory.mkdir(parents=True)
        receipt = directory / "receipt.json"
        receipt.write_text("{}")
        engine = subprocess.CompletedProcess([], 0, stdout=json.dumps({
            "status": "DELIVERED", "receipt": str(receipt)
        }), stderr="")
        with patch.object(m.subprocess, "run", side_effect=[
            engine, subprocess.TimeoutExpired("verify", 30)
        ]):
            with self.assertRaises(m.CaptureError) as error:
                m.execute({"url": self.url, "mode": "video", "quality": "best"}, self.root)
        self.assertEqual(error.exception.status, "RECEIPT_VERIFICATION_TIMEOUT")

    def test_nonobject_engine_response_never_strands_worker(self):
        import subprocess
        entry = m.enqueue(self.root, self.url)
        with patch.object(m.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout="[]", stderr=""
        )):
            result = m.work_once(self.root)
        self.assertEqual(result["job_id"], entry["job_id"])
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["failure"], "INVALID_ENGINE_RESPONSE")

    def test_cli_run_returns_nonzero_when_capture_blocked(self):
        import contextlib
        import io
        output = io.StringIO()
        with patch.object(m, "work_all", return_value=[
            {"job_id": "a" * 32, "state": "blocked", "failure": "SOURCE_UNAVAILABLE"}
        ]), contextlib.redirect_stdout(output):
            exit_code = m.main(["--output-dir", str(self.root), "run"])
        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "BLOCKED")

    def test_worker_does_not_claim_success_without_receipt(self):
        item = m.enqueue(self.root, self.url)
        with patch.object(m, "execute", side_effect=m.CaptureError("SOURCE_UNAVAILABLE")):
            result = m.work_once(self.root)
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(m.jobs(self.root)[0]["state"], "blocked")
        self.assertEqual(m.jobs(self.root)[0]["failure"], "SOURCE_UNAVAILABLE")
        self.assertIsNone(m.jobs(self.root)[0]["receipt"])

    def test_worker_records_real_receipt_path_only_after_execute(self):
        item = m.enqueue(self.root, self.url)
        proof = self.root / "done.json"
        proof.parent.mkdir(parents=True, exist_ok=True)
        proof.write_text("{}")
        with patch.object(m, "execute", return_value=proof):
            result = m.work_once(self.root)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(m.jobs(self.root)[0]["receipt"], str(proof))

    def test_photo_hash_checks_and_fail_closed_on_tamper(self):
        directory = self.root / "media-run"
        directory.mkdir(parents=True)
        path = directory / "image-01.jpg"
        path.write_bytes(b"synthetic photo")
        packet = {"status": "MEDIA_EXTRACTED", "output_dir": str(directory),
                  "artifacts": [{"file": path.name, "bytes": path.stat().st_size,
                                 "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}]}
        receipt = directory / "receipt.json"
        receipt.write_text(json.dumps(packet))
        self.assertEqual(m.verify_photos(packet, self.root).resolve(), receipt.resolve())
        path.write_bytes(b"tampered")
        with self.assertRaises(m.CaptureError):
            m.verify_photos(packet, self.root)
        bad = dict(packet, output_dir=str(Path(self.tmp.name) / "other"))
        with self.assertRaises(m.CaptureError):
            m.verify_photos(bad, self.root)

    def test_queue_secrets_are_private_local_and_unprinted(self):
        a = m.token(self.root)
        self.assertEqual(a, m.token(self.root))
        self.assertGreaterEqual(len(a), 40)
        self.assertNotIn(a, json.dumps(m.jobs(self.root)))

    def test_remote_listener_requires_tls(self):
        with self.assertRaises(m.CaptureError) as ctx:
            m.server(self.root, "0.0.0.0", 8765, None, None)
        self.assertEqual(ctx.exception.status, "TLS_REQUIRED_FOR_REMOTE_BRIDGE")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bridge = m.Bridge(("127.0.0.1", 0), self.root)
        self.thread = threading.Thread(target=self.bridge.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.bridge.server_close)
        self.addCleanup(self.bridge.shutdown)
        self.base = "http://127.0.0.1:" + str(self.bridge.server_port)

    def post(self, headers, data=None):
        body = json.dumps(data if data is not None else {
            "url": "https://www.instagram.com/p/DgBUX6wir9n/", "mode": "photos"
        }).encode("utf-8")
        req = Request(self.base + "/enqueue", data=body, method="POST",
                      headers={"Content-Type": "application/json", **headers})
        return urlopen(req, timeout=3)

    def test_bridge_requires_pair_token(self):
        with self.assertRaises(HTTPError) as context:
            self.post({})
        self.assertEqual(context.exception.code, 403)

    def test_browser_origin_cannot_trigger_download(self):
        with self.assertRaises(HTTPError) as context:
            self.post({"Authorization": "Bearer " + self.bridge.secret,
                       "Origin": "https://attacker.example"})
        self.assertEqual(context.exception.code, 403)
        self.assertEqual(m.jobs(self.root), [])

    def test_paired_browser_enqueue(self):
        with patch.object(self.bridge, "start_worker") as worker:
            result = self.post({"Authorization": "Bearer " + self.bridge.secret,
                                "Origin": "chrome-extension://example123"})
            packet = json.loads(result.read())
        self.assertEqual(result.status, 202)
        self.assertEqual(packet["state"], "queued")
        self.assertEqual(len(m.jobs(self.root)), 1)
        worker.assert_called_once()

    def test_history_authorization_and_path_is_private(self):
        with self.assertRaises(HTTPError):
            urlopen(self.base + "/history", timeout=3)
        req = Request(self.base + "/history", headers={
            "Authorization": "Bearer " + self.bridge.secret})
        response = json.loads(urlopen(req, timeout=3).read())
        self.assertEqual(response["jobs"], [])


if __name__ == "__main__":
    unittest.main()
