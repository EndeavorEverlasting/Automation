#!/usr/bin/env python3
"""Read-only media-security admission and bounded MP4 container inspection.

This module never invokes a multimedia executable and never opens a player.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

BANNED = re.compile(r"\b(?:ffmpeg|ffprobe|libavcodec|libavformat|libavutil|avcodec|pyav)\b", re.I)  # media-exit-guard: ban list
# A line may reference a banned name only to disable or reject it, and must say so
# with this marker. Guarded lines are reported separately, never silently dropped.
GUARD_MARKER = "media-exit-guard:"
# Packages that ship or load libav*: forbidden in any dependency manifest.
BANNED_PACKAGES = frozenset({  # media-exit-guard: ban list
    "av", "pyav", "imageio-ffmpeg", "ffmpeg-python", "python-ffmpeg", "faster-whisper",  # media-exit-guard: ban list
    "opencv-python", "opencv-python-headless", "opencv-contrib-python", "moviepy", "torchaudio", "decord",
    "@ffmpeg/ffmpeg", "@ffmpeg-installer/ffmpeg", "fluent-ffmpeg", "ffmpeg-static", "ffprobe-static",  # media-exit-guard: ban list
})
MANIFESTS = ("requirements", "pyproject.toml", "package.json", "setup.cfg", "Pipfile")
WINDOWS_VERSION = re.compile(r"ffmpeg-(\d+(?:\.\d+){1,3})", re.I)  # media-exit-guard: inventory pattern
SOURCE_EXTENSIONS = frozenset({'.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.cmd', '.bat', '.ps1', '.sh', '.toml', '.json', '.yaml', '.yml'})
MAX_HEADER_BOXES = 256
MAX_INSPECT_BYTES = 2 * 1024**3


def tracked_paths(root: Path) -> list[Path]:
    """Inspect tracked files only; untracked private media is never searched."""
    p = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True, timeout=10, check=False)
    if p.returncode:
        raise RuntimeError('GIT_TRACKED_FILE_INVENTORY_UNAVAILABLE')
    return [root / os.fsdecode(name) for name in p.stdout.split(b'\0') if name]


def _manifest_packages(path: Path) -> set[str]:
    text = path.read_text(encoding='utf-8', errors='replace')
    if path.name == 'package.json':
        try:
            data = json.loads(text)
        except ValueError:
            return set()
        return {name.lower() for group in ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies')
                for name in (data.get(group) or {})}
    return {m.group(1).lower().replace('_', '-') for m in re.finditer(r"""^[\s"']*([A-Za-z0-9_.@/-]+)""", text, re.M)}


def audit(root: Path) -> dict:
    hits, guarded, dependencies = [], [], []
    for path in tracked_paths(root):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1_000_000:
            continue
        if path.name.startswith(MANIFESTS):
            for package in sorted(_manifest_packages(path) & BANNED_PACKAGES):
                dependencies.append({'file': rel, 'package': package})
        # Documentation and handoffs describe the exit; tests assert the ban.
        if (any(s in {'tests', 'test', 'vendor', 'node_modules', '.github', 'docs'} for s in path.parts)
                or path.suffix.lower() not in SOURCE_EXTENSIONS):
            continue
        if rel.endswith(('.schema.json', '.v1.json')) or '/contracts/' in rel:
            continue
        for line_num, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            if BANNED.search(line.replace('media-ffmpeg-exit', '')):
                (guarded if GUARD_MARKER in line else hits).append({'file': rel, 'line': line_num})
    blocked = bool(hits or dependencies)
    return {'contract': 'automation.media-ffmpeg-exit/v1',
            'status': 'BLOCKED_LEGACY_MEDIA_DEPENDENCY' if blocked else 'NO_DETECTED_REFERENCES',
            'matches': hits, 'count': len(hits), 'dependency_matches': dependencies,
            'guarded_references': guarded,
            'proof_ceiling': 'STATIC_TRACKED_SOURCE_ONLY_NOT_RUNTIME_OR_TRANSITIVE_DEPENDENCY_PROOF'}


def inventory() -> dict:
    tools = []
    for name in ('ffmpeg', 'ffprobe'):  # media-exit-guard: read-only inventory
        location = shutil.which(name)
        if location:
            path = Path(location).resolve()
            h = hashlib.sha256()
            try:
                with path.open('rb') as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        h.update(chunk)
                digest = h.hexdigest()
            except OSError:
                digest = None
            tools.append({'tool': name, 'path': str(path), 'sha256': digest})
    return {'contract': 'automation.media-ffmpeg-exit/v1', 'status': 'HOST_BINARIES_DISCOVERED' if tools else 'NO_PATH_BINARIES_FOUND',
            'tools': tools, 'proof_ceiling': 'CURRENT_PROCESS_PATH_ONLY_NOT_INSTALLED_APPLICATION_INVENTORY'}


def inspect_mp4(source: Path) -> dict:
    if source.is_symlink() or not source.is_file():
        raise ValueError('INVALID_INPUT')
    length = source.stat().st_size
    if length < 16 or length > MAX_INSPECT_BYTES:
        raise ValueError('INVALID_SIZE')
    result = []
    with source.open('rb') as fh:
        offset = 0
        while offset < length:
            if len(result) >= MAX_HEADER_BOXES:
                raise ValueError('BOX_COUNT_LIMIT')
            fh.seek(offset)
            header = fh.read(8)
            if len(header) != 8:
                raise ValueError('TRUNCATED_BOX_HEADER')
            size32, tag = struct.unpack('>I4s', header)
            if not all(32 <= c <= 126 for c in tag):
                raise ValueError('INVALID_BOX_TYPE')
            header_size = 8
            if size32 == 1:
                raw = fh.read(8)
                if len(raw) != 8:
                    raise ValueError('TRUNCATED_EXTENDED_SIZE')
                box_size = struct.unpack('>Q', raw)[0]
                header_size = 16
            else:
                box_size = length - offset if size32 == 0 else size32
            if box_size < header_size or box_size > length - offset:
                raise ValueError('INVALID_BOX_BOUNDARY')
            label = tag.decode('ascii')
            if offset == 0 and label != 'ftyp':
                raise ValueError('NOT_ISO_BMFF')
            entry = {'type': label, 'bytes': box_size}
            if label == 'ftyp':
                if box_size < header_size + 8:
                    raise ValueError('INVALID_FTYP')
                fh.seek(offset + header_size)
                brand = fh.read(4)
                if not all(32 <= c <= 126 for c in brand):
                    raise ValueError('INVALID_BRAND')
                entry['major_brand'] = brand.decode('ascii')
            result.append(entry)
            offset += box_size
    return {'contract': 'automation.media-container-inspection/v1', 'status': 'CONTAINER_STRUCTURE_ACCEPTED',
            'size': length, 'boxes': result,
            'proof_ceiling': 'TOP_LEVEL_ISO_BMFF_STRUCTURE_ONLY_NOT_CODEC_OR_MEDIA_SAFETY'}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    a = sub.add_parser('audit')
    a.add_argument('--repo-root', type=Path, default=Path(__file__).resolve().parents[2])
    sub.add_parser('inventory')
    i = sub.add_parser('inspect')
    i.add_argument('--input', required=True, type=Path)
    args = p.parse_args(argv)
    try:
        packet = audit(args.repo_root.resolve()) if args.command == 'audit' else (inventory() if args.command == 'inventory' else inspect_mp4(args.input))
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'status': 'BLOCKED', 'failure': str(exc)}))
        return 2
    print(json.dumps(packet, indent=2))
    return 2 if packet['status'] == 'BLOCKED_LEGACY_MEDIA_DEPENDENCY' else 0


if __name__ == '__main__':
    sys.exit(main())
