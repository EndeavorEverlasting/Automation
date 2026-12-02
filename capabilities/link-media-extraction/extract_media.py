#!/usr/bin/env python3
"""Extract photos/media related to a social post URL or a locally saved page.

Operator entrypoints:
  python capabilities/link-media-extraction/extract_media.py --url HTTPS_URL --output-dir PRIVATE_DIR
  python capabilities/link-media-extraction/extract_media.py --saved-html PAGE.html --output-dir PRIVATE_DIR

Downloaded media and receipts must stay outside public Git. No cookies/login.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters.http_meta import fetch_url_media
from adapters.saved_page import extract_from_saved_html
from adapters.yt_dlp_media import download_with_ytdlp
from core.normalize import NormalizeError, classify_https_source
from core.promote import checked_output_root, promote_artifacts, write_receipt
from core.receipt import ExtractionError, build_receipt


def _source_packet(*, url: str | None, saved_html: Path | None, provider: str | None) -> dict:
    if saved_html is not None:
        return {
            "kind": "saved_html",
            "provider": provider,
            "url": url,
            "saved_html": saved_html.name,
        }
    return {
        "kind": "https_url",
        "provider": provider,
        "url": url,
        "saved_html": None,
    }


def extract(
    *,
    url: str | None,
    saved_html: Path | None,
    output_dir: Path,
    strategy: str,
    timeout: int,
    repo_root: Path,
) -> dict:
    attempts: list[dict] = []
    provider: str | None = None
    normalized_url: str | None = None
    staged: list[tuple[Path, str | None]] = []
    staging_root: Path | None = None

    try:
        out_root = checked_output_root(output_dir, repo_root)

        if saved_html is not None:
            try:
                staged = [(p, hint) for p, hint in extract_from_saved_html(saved_html)]
                attempts.append({"adapter": "saved_page", "status": "SUCCESS", "detail": None})
            except ExtractionError as exc:
                attempts.append({"adapter": "saved_page", "status": exc.status, "detail": None})
                raise
        elif url:
            try:
                provider, normalized_url = classify_https_source(url)
            except NormalizeError as exc:
                raise ExtractionError(exc.status) from exc

            if strategy in {"auto", "offline"} and strategy == "offline":
                raise ExtractionError("SOURCE_NOT_ATTACHED")

            staging_root = Path(tempfile.mkdtemp(prefix="link-media-"))
            if strategy in {"auto", "http_meta"}:
                try:
                    staged = [(p, hint) for p, hint in fetch_url_media(normalized_url, staging_root / "http", timeout)]
                    attempts.append({"adapter": "http_meta", "status": "SUCCESS", "detail": None})
                except ExtractionError as exc:
                    attempts.append({"adapter": "http_meta", "status": exc.status, "detail": None})
                    if strategy == "http_meta":
                        raise

            if strategy in {"auto", "yt_dlp"} and not staged:
                try:
                    staged = [(p, hint) for p, hint in download_with_ytdlp(normalized_url, staging_root / "ytdlp", timeout)]
                    attempts.append({"adapter": "yt_dlp_media", "status": "SUCCESS", "detail": None})
                except ExtractionError as exc:
                    attempts.append({"adapter": "yt_dlp_media", "status": exc.status, "detail": None})
                    if strategy == "yt_dlp":
                        raise

            if not staged:
                raise ExtractionError("UNRESOLVED_SOURCE_ACCESS")
        else:
            raise ExtractionError("SOURCE_NOT_ATTACHED")

        run_dir, artifacts = promote_artifacts(staged, out_root)
        receipt = build_receipt(
            status="MEDIA_EXTRACTED",
            source=_source_packet(url=normalized_url or url, saved_html=saved_html, provider=provider),
            strategy=strategy,
            attempts=attempts,
            artifacts=artifacts,
            output_dir=str(run_dir),
        )
        write_receipt(run_dir / "receipt.json", receipt)
        return receipt
    except ExtractionError as exc:
        receipt = build_receipt(
            status=exc.status if exc.status != "NO_MEDIA_FOUND" else "NO_MEDIA_FOUND",
            source=_source_packet(url=normalized_url or url, saved_html=saved_html, provider=provider),
            strategy=strategy,
            attempts=attempts or [{"adapter": "core", "status": exc.status, "detail": None}],
            artifacts=[],
            output_dir=None,
        )
        # Prefer a durable blocked receipt outside the repo when possible.
        try:
            out_root = checked_output_root(output_dir, repo_root)
            out_root.mkdir(parents=True, exist_ok=True)
            failed = out_root / f"failed-{uuid.uuid4().hex}.receipt.json"
            write_receipt(failed, receipt)
            receipt = dict(receipt)
            receipt["output_dir"] = str(failed.parent)
        except ExtractionError:
            pass
        return receipt
    finally:
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="HTTPS social post URL (Instagram /p/ /reel/ /tv/ and peers)")
    parser.add_argument("--saved-html", type=Path, help="Browser Save Page As .html with companion _files")
    parser.add_argument("--output-dir", type=Path, required=True, help="Private host directory outside the repo")
    parser.add_argument(
        "--strategy",
        choices=["auto", "offline", "http_meta", "yt_dlp"],
        default="auto",
        help="auto tries http_meta then yt_dlp for URLs; offline requires --saved-html",
    )
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args(argv)

    if bool(args.url) == bool(args.saved_html):
        parser.error("Provide exactly one of --url or --saved-html")
    if args.strategy == "offline" and not args.saved_html:
        parser.error("--strategy offline requires --saved-html")
    if args.timeout < 5 or args.timeout > 900:
        parser.error("--timeout must be 5..900")

    repo_root = ROOT.parents[1]
    receipt = extract(
        url=args.url,
        saved_html=args.saved_html,
        output_dir=args.output_dir,
        strategy="offline" if args.saved_html and args.strategy == "auto" else args.strategy,
        timeout=args.timeout,
        repo_root=repo_root,
    )
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0 if receipt["status"] == "MEDIA_EXTRACTED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
