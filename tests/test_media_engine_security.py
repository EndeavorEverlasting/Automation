"""No network, multimedia player, FFmpeg binary, or codec dependencies."""
import importlib.util
import pathlib
import struct
import tempfile
import unittest
from unittest.mock import patch

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'capabilities' / 'media-engine' / 'security.py'
spec = importlib.util.spec_from_file_location('media_security', SOURCE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def box(tag: bytes, data: bytes) -> bytes:
    return struct.pack('>I4s', len(data) + 8, tag) + data


class MediaSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)

    def test_bounded_mp4_inspection_without_process_execution(self):
        path = self.root / 'one.mp4'
        path.write_bytes(box(b'ftyp', b'isom\0\0\0\0') + box(b'mdat', b'fixture'))
        with patch.object(mod.subprocess, 'run', side_effect=AssertionError('No external process')):
            packet = mod.inspect_mp4(path)
        self.assertEqual(packet['boxes'][0]['major_brand'], 'isom')
        self.assertEqual([x['type'] for x in packet['boxes']], ['ftyp', 'mdat'])
        self.assertEqual(packet['proof_ceiling'], 'TOP_LEVEL_ISO_BMFF_STRUCTURE_ONLY_NOT_CODEC_OR_MEDIA_SAFETY')

    def test_rejects_truncated_oversized_non_mp4_and_bad_box_count(self):
        cases = [b'garbage', box(b'junk', b'00000000'),
                 struct.pack('>I4s', 0xffffffff, b'ftyp') + b'isom0000',
                 struct.pack('>I4sQ', 1, b'ftyp', 15) + b'isom0000',
                 box(b'ftyp', b'isom0000') + b'\x00\x00',
                 box(b'ftyp', b'isom0000') + box(b'mdat', b'') * 260]
        for i, data in enumerate(cases):
            path = self.root / f'{i}.mp4'
            path.write_bytes(data)
            with self.subTest(i=i), self.assertRaises(ValueError):
                mod.inspect_mp4(path)

    def test_inventory_does_not_uninstall_anything(self):
        with patch.object(mod.shutil, 'which', return_value=None), \
             patch.object(mod.subprocess, 'run', side_effect=AssertionError('No command')):
            p = mod.inventory()
        self.assertEqual(p['status'], 'NO_PATH_BINARIES_FOUND')
        self.assertIn('NOT_INSTALLED_APPLICATION_INVENTORY', p['proof_ceiling'])

    def test_audit_reports_existing_dependency_as_blocker(self):
        tracked = self.root / 'active.py'
        tracked.write_text('subprocess.run(["ffmpeg", "-i", "x"])')
        with patch.object(mod, 'tracked_paths', return_value=[tracked]):
            p = mod.audit(self.root)
        self.assertEqual(p['status'], 'BLOCKED_LEGACY_MEDIA_DEPENDENCY')
        self.assertEqual(p['matches'], [{'file': 'active.py', 'line': 1}])

    def test_audit_does_not_scan_untracked_files(self):
        with patch.object(mod, 'tracked_paths', return_value=[]):
            p = mod.audit(self.root)
        self.assertEqual(p['count'], 0)


if __name__ == '__main__':
    unittest.main()
