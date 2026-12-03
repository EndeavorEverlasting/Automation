#!/usr/bin/env python3
"""Explicitly vendor a pinned upstream MP4Box.js source snapshot; no npm install."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ORIGIN = 'https://github.com/gpac/mp4box.js.git'
PIN = 'ba75abc9138d2dcb1e7759aeff1a55bc060ad54e'
LICENSE = 'BSD-3-Clause'
TARGET = Path(__file__).resolve().parent / 'vendor' / 'mp4boxjs'


def run(args: list[str], cwd: Path) -> str:
    r = subprocess.run(args, cwd=cwd, shell=False, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=120, check=False, text=True)
    if r.returncode:
        raise RuntimeError('UPSTREAM_SOURCE_IMPORT_FAILED')
    return r.stdout.strip()


def import_source(*, apply: bool) -> dict:
    if TARGET.exists():
        raise ValueError('FORK_DESTINATION_ALREADY_EXISTS')
    if not apply:
        return {'status': 'DRY_RUN_ONLY', 'source': ORIGIN, 'commit': PIN, 'target': str(TARGET),
                'action': 'RUN_WITH_APPLY_TO_IMPORT_PINNED_SOURCE'}
    with tempfile.TemporaryDirectory(prefix='automation-media-fork-') as tmp:
        root = Path(tmp)
        run(['git', 'init', '-q', 'upstream'], root)
        checkout = root / 'upstream'
        run(['git', 'remote', 'add', 'origin', ORIGIN], checkout)
        run(['git', 'fetch', '--depth=1', 'origin', PIN], checkout)
        run(['git', 'checkout', '-q', '--detach', 'FETCH_HEAD'], checkout)
        if run(['git', 'rev-parse', 'HEAD'], checkout) != PIN:
            raise ValueError('UPSTREAM_COMMIT_MISMATCH')
        license_text = (checkout / 'LICENSE').read_text(encoding='utf-8')
        package = json.loads((checkout / 'package.json').read_text(encoding='utf-8'))
        if ('Redistribution and use in source and binary forms' not in license_text
            or package.get('license') != LICENSE or package.get('name') != 'mp4box'):
            raise ValueError('UPSTREAM_LICENSE_OR_IDENTITY_MISMATCH')
        if any('ffmpeg' in name.lower()  # media-exit-guard: rejects upstream dependency
               for group in ('dependencies', 'optionalDependencies', 'peerDependencies')
               for name in package.get(group, {})):
            raise ValueError('FORBIDDEN_UPSTREAM_DEPENDENCY')
        source_files = [p for p in checkout.rglob('*') if p.is_file() and '.git' not in p.relative_to(checkout).parts]
        if len(source_files) > 3000 or sum(p.stat().st_size for p in source_files) > 30_000_000:
            raise ValueError('UPSTREAM_SIZE_LIMIT')
        if any(p.is_symlink() for p in checkout.rglob('*')):
            raise ValueError('UPSTREAM_SYMLINK_REJECTED')
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(checkout, TARGET, ignore=shutil.ignore_patterns('.git', 'node_modules', 'dist'))
        (TARGET / 'AUTOMATION_FORK_PROVENANCE.json').write_text(json.dumps({
            'source': ORIGIN, 'pinned_upstream_commit': PIN, 'license': LICENSE,
            'status': 'SOURCE_IMPORTED_NOT_BUILT_OR_CERTIFIED'
        }, indent=2) + '\n', encoding='utf-8')
    return {'status': 'SOURCE_IMPORTED_NOT_BUILT_OR_CERTIFIED', 'target': str(TARGET), 'commit': PIN}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args(argv)
    try:
        result = import_source(apply=args.apply)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'status': 'BLOCKED', 'failure': str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
