#!/usr/bin/env python3
"""Offline synthetic proof for link-media-extraction. No network."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
import sys

sys.path.insert(0, str(ROOT))

from adapters.http_meta.extract import extract_meta_image_urls, source_hint_for_image_url
from adapters.saved_page import extract_from_saved_html
from core.normalize import NormalizeError, classify_https_source
from core.promote import checked_output_root
from core.receipt import ExtractionError
from extract_media import extract


class NormalizeTests(unittest.TestCase):
    def test_instagram_post_url(self):
        provider, url = classify_https_source("https://www.instagram.com/p/DgNkSUgJtve/?utm=1")
        self.assertEqual(provider, "instagram")
        self.assertEqual(url, "https://www.instagram.com/p/DgNkSUgJtve/")

    def test_strips_instagram_tracking_query(self):
        provider, url = classify_https_source(
            "https://www.instagram.com/p/DgBUX6wir9n/?evlk=MTVscmt2YWJlem9paQ=="
        )
        self.assertEqual(provider, "instagram")
        self.assertEqual(url, "https://www.instagram.com/p/DgBUX6wir9n/")
        self.assertNotIn("evlk", url)

    def test_rejects_profile_path(self):
        with self.assertRaises(NormalizeError) as ctx:
            classify_https_source("https://www.instagram.com/someuser/")
        self.assertEqual(ctx.exception.status, "UNSUPPORTED_SOURCE_TYPE")

    def test_rejects_http(self):
        with self.assertRaises(NormalizeError):
            classify_https_source("http://www.instagram.com/p/DgNkSUgJtve/")


class SavedPageTests(unittest.TestCase):
    def test_recovers_og_image(self):
        html = ROOT / "fixtures" / "saved-post.html"
        found = extract_from_saved_html(html)
        self.assertGreaterEqual(len(found), 1)
        self.assertTrue(found[0][0].name.endswith("932249237_synthetic_n.jpg"))
        self.assertEqual(found[0][1], "og:image")


class HttpMetaParseTests(unittest.TestCase):
    def test_parses_og_and_twitter(self):
        body = '''
        <meta property="og:image" content="https://cdn.example/a.jpg">
        <meta name="twitter:image" content="https://cdn.example/b.png">
        '''
        urls = extract_meta_image_urls(body)
        self.assertEqual(urls, ["https://cdn.example/a.jpg", "https://cdn.example/b.png"])

    def test_labels_instagram_preview_urls(self):
        preview = (
            "https://cdn.example/x.jpg?stp=c256.0.771.770a_dst-jpg_e35_s640x640_tt6&oh=1"
        )
        self.assertEqual(source_hint_for_image_url(preview), "og:image_preview")
        self.assertEqual(source_hint_for_image_url("https://cdn.example/x.jpg"), "og:image")


class CliOfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="link-media-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_saved_html_extracts_outside_repo(self):
        out = self.tmp / "out"
        receipt = extract(
            url=None,
            saved_html=ROOT / "fixtures" / "saved-post.html",
            output_dir=out,
            strategy="offline",
            timeout=10,
            repo_root=REPO,
        )
        self.assertEqual(receipt["status"], "MEDIA_EXTRACTED")
        self.assertGreaterEqual(len(receipt["artifacts"]), 1)
        run_dir = Path(receipt["output_dir"])
        self.assertTrue((run_dir / "receipt.json").is_file())
        artifact = run_dir / receipt["artifacts"][0]["file"]
        self.assertTrue(artifact.is_file())
        self.assertEqual(receipt["artifacts"][0]["media_kind"], "image")
        saved = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["contract"], "automation.link-media-extraction/v1")

    def test_output_inside_repo_blocked(self):
        with self.assertRaises(ExtractionError) as ctx:
            checked_output_root(REPO / "Outputs", REPO)
        self.assertEqual(ctx.exception.status, "OUTPUT_INSIDE_REPOSITORY")

    def test_extract_blocks_repo_output(self):
        receipt = extract(
            url=None,
            saved_html=ROOT / "fixtures" / "saved-post.html",
            output_dir=REPO / "Outputs",
            strategy="offline",
            timeout=10,
            repo_root=REPO,
        )
        self.assertEqual(receipt["status"], "OUTPUT_INSIDE_REPOSITORY")


if __name__ == "__main__":
    unittest.main()
