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


    def test_guarded_reference_is_reported_not_counted(self):
        tracked = self.root / 'guard.py'
        tracked.write_text('run(["yt-dlp", "--ffmpeg-location", empty])  # media-exit-guard: empty dir\n')
        with patch.object(mod, 'tracked_paths', return_value=[tracked]):
            p = mod.audit(self.root)
        self.assertEqual(p['status'], 'NO_DETECTED_REFERENCES')
        self.assertEqual(p['guarded_references'], [{'file': 'guard.py', 'line': 1}])

    def test_libav_bundling_dependency_blocks(self):
        manifest = self.root / 'requirements.txt'
        manifest.write_text('requests==2.32.0\nfaster_whisper>=1.0\n')
        package = self.root / 'package.json'
        package.write_text('{"dependencies": {"ffmpeg-static": "^5"}}')
        with patch.object(mod, 'tracked_paths', return_value=[manifest, package]):
            p = mod.audit(self.root)
        self.assertEqual(p['status'], 'BLOCKED_LEGACY_MEDIA_DEPENDENCY')
        self.assertEqual(sorted(d['package'] for d in p['dependency_matches']), ['faster-whisper', 'ffmpeg-static'])

    def test_repository_audit_is_clean(self):
        root = SOURCE.parents[2]
        p = mod.audit(root)
        self.assertEqual(p['status'], 'NO_DETECTED_REFERENCES', p['matches'])
        self.assertEqual(p['dependency_matches'], [])


REMEDIATION = SOURCE.parent / 'host_remediation.py'
rspec = importlib.util.spec_from_file_location('host_remediation', REMEDIATION)
rem = importlib.util.module_from_spec(rspec)
rspec.loader.exec_module(rem)


class HostRemediationTests(unittest.TestCase):
    PACKAGE = 'Gyan.FFmpeg.Essentials'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.local = root / 'Local'
        build = (self.local / 'Microsoft' / 'WinGet' / 'Packages' /
                 (self.PACKAGE + '_Microsoft.Winget.Source_8wekyb3d8bbwe') / 'ffmpeg-9.0.2-essentials_build' / 'bin')
        build.mkdir(parents=True)
        for name in ('ffmpeg.exe', 'ffprobe.exe'):
            (build / name).write_bytes(b'MZ fixture ' + name.encode())
        self.package_dir = build.parents[1]
        registry = patch.object(rem, '_registry', return_value=[])  # never read the runner's real registry
        registry.start()
        self.addCleanup(registry.stop)
        self.env = {'LOCALAPPDATA': str(self.local), 'ProgramData': str(root / 'PD'),
                    'USERPROFILE': str(root / 'home'), 'PATH': ''}

    def test_inventory_attributes_exact_winget_package_and_version(self):
        with patch.object(rem.subprocess, 'run', side_effect=AssertionError('read-only')):
            p = rem.inventory(self.env)
        self.assertEqual(p['status'], 'LEGACY_MEDIA_TOOLS_PRESENT')
        [finding] = [f for f in p['findings'] if f['owner'] == 'winget']
        self.assertEqual(finding['package_id'], self.PACKAGE)
        self.assertEqual(finding['versions'], ['9.0.2'])
        self.assertEqual(sorted(b['file'] for b in finding['binaries']), ['ffmpeg.exe', 'ffprobe.exe'])
        self.assertTrue(all(len(b['sha256']) == 64 for b in finding['binaries']))

    def test_retire_dry_run_plans_owner_uninstall_only(self):
        p = rem.retire('winget', self.PACKAGE, apply=False, env=self.env,
                       runner=lambda *a, **k: self.fail('dry run executed'))
        self.assertEqual(p['status'], 'DRY_RUN_ONLY')
        self.assertEqual(p['command'][:5], ['winget', 'uninstall', '--id', self.PACKAGE, '--exact'])
        self.assertIn('--version 9.0.2', p['rollback'])
        self.assertTrue(self.package_dir.exists())

    def test_retire_refuses_anything_not_inventoried(self):
        for owner, package in (('winget', 'Gyan.FFmpeg'), ('chocolatey', self.PACKAGE)):
            p = rem.retire(owner, package, apply=True, env=self.env,
                           runner=lambda *a, **k: self.fail('must not run'))
            self.assertEqual(p['failure'], 'PACKAGE_NOT_IN_INVENTORY')

    def test_retire_applies_through_package_manager_and_verifies_absence(self):
        import shutil as sh
        calls = []

        def fake_winget(argv, **kwargs):
            calls.append(argv)
            sh.rmtree(self.package_dir)  # what the package manager does, never this tool
            return rem.subprocess.CompletedProcess(argv, 0, '', '')

        with patch.object(rem.shutil, 'which', return_value='winget'):
            p = rem.retire('winget', self.PACKAGE, apply=True, env=self.env, runner=fake_winget)
        self.assertEqual(p['status'], 'RETIRED')
        self.assertEqual(len(calls), 1)
        self.assertEqual(p['remaining'], [])

    def test_failed_uninstall_is_reported_incomplete(self):
        with patch.object(rem.shutil, 'which', return_value='winget'):
            p = rem.retire('winget', self.PACKAGE, apply=True, env=self.env,
                           runner=lambda argv, **k: rem.subprocess.CompletedProcess(argv, 1, '', ''))
        self.assertEqual(p['status'], 'RETIRE_INCOMPLETE')
        self.assertTrue(p['remaining'])


if __name__ == '__main__':
    unittest.main()
