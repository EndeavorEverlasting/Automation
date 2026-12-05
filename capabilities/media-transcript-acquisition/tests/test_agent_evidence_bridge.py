"""Offline deterministic consumer/attack canaries for media evidence bridge."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
SCRIPT = HERE / 'agent_evidence_bridge.py'
SPEC = importlib.util.spec_from_file_location('agent_evidence_bridge', SCRIPT)
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
VIDEO = 'mCnYfVQvHhA'


def evidence():
    return {'contract': 'automation.media-transcript-evidence/v1', 'status': 'TRANSCRIPT_ACQUIRED',
            'source': {'provider': 'youtube', 'video_id': VIDEO},
            'cues': [{'start_ms': 1000, 'end_ms': 2000, 'text': 'Eggplant and a little <oil>.'},
                     {'start_ms': 3000, 'end_ms': 4000, 'text': 'More moussaka steps.'},
                     {'start_ms': 6000, 'end_ms': 7000, 'text': 'Now make Greek salad.'}]}


def report():
    return {'contract': M.AGENT_CONTRACT, 'source': {'provider': 'youtube', 'video_id': VIDEO},
            'agent': {'provider': 'gemini', 'model': 'synthetic-no-network'},
            'sections': [{'id': 'moussaka', 'title': 'Moussaka', 'start_ms': 0, 'end_ms': 5000},
                         {'id': 'salad', 'title': 'Salad', 'start_ms': 5000, 'end_ms': 8000}],
            'findings': [{'id': 'ingredient-1', 'section_id': 'moussaka', 'kind': 'ingredient',
                          'label': '=1+1', 'value': 'Eggplant', 'unit': '', 'evidence_ids': ['c0001']},
                         {'id': 'step-1', 'section_id': 'salad', 'kind': 'instruction',
                          'label': 'Toss', 'value': 'Mix veggies', 'evidence_ids': ['c0003']}]}


class BridgeTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.ev = self.root / 'evidence.json'
        self.agent = self.root / 'report.json'
        self.changes = self.root / 'changes.json'
        self.out = self.root / 'bundle'
        self.put(evidence(), report())

    def put(self, ev, rp):
        self.ev.write_text(json.dumps(ev), encoding='utf8')
        self.agent.write_text(json.dumps(rp), encoding='utf8')

    def cli(self, *flags):
        return subprocess.run([sys.executable, str(SCRIPT), '--evidence', str(self.ev),
                               '--agent-report', str(self.agent), '--out-dir', str(self.out), *flags],
                              capture_output=True, text=True, timeout=12)

    def test_end_to_end_bundle_with_source_and_claims(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        packet = json.loads((self.out / 'website-draft.json').read_text())
        self.assertFalse(packet['publishable'])
        self.assertEqual(packet['sections'][0]['id'], 'moussaka')
        self.assertEqual(packet['findings'][1]['section_id'], 'salad')
        manifest = json.loads((self.out / 'manifest.json').read_text())
        import hashlib
        for f in manifest['files']:
            raw = (self.out / f['name']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), f['sha256'])
        csv_text = (self.out / 'spreadsheet-import.csv').read_text()
        self.assertIn("'=1+1", csv_text)
        self.assertIn('c0001', (self.out / 'transcript.md').read_text())
        self.assertIn('\\<oil\\>', (self.out / 'transcript.md').read_text())

    def test_without_agent_still_produces_source_packet(self):
        manifest = M.run(self.ev, None, None, self.out)
        self.assertEqual(manifest['status'], 'BUNDLE_COMPILED_REVIEW_REQUIRED')
        draft = json.loads((self.out / 'website-draft.json').read_text())
        self.assertEqual(draft['findings'], [])
        self.assertIn('No agent analysis supplied', (self.out / 'analysis.md').read_text())

    def test_unverified_operator_tweaks_separate(self):
        self.changes.write_text(json.dumps({'contract': M.OVERRIDE_CONTRACT,
              'changes': [{'finding_id': 'ingredient-1', 'proposed_change': 'Use an alternate ingredient'}]}))
        out = self.cli('--operator-changes', str(self.changes))
        self.assertEqual(out.returncode, 0, out.stdout)
        row = json.loads((self.out / 'website-draft.json').read_text())['operator_change_proposals'][0]
        self.assertEqual(row['approval'], 'REQUIRES_SEPARATE_OPERATOR_CONFIRMATION')
        self.assertEqual(row['authority'], 'OPERATOR_DECLARED_NOT_SOURCE_VERIFIED')

    def test_reject_cross_recipe_leakage(self):
        rp = report()
        rp['findings'][0]['evidence_ids'] = ['c0003']
        self.put(evidence(), rp)
        out = self.cli()
        self.assertEqual(out.returncode, 2)
        self.assertEqual(json.loads(out.stdout)['reason'], 'CROSS_SECTION_EVIDENCE')
        self.assertFalse(self.out.exists())

    def test_unknown_citation_fails_closed(self):
        rp = report()
        rp['findings'][0]['evidence_ids'] = ['c9999']
        self.put(evidence(), rp)
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'UNGROUNDED_FINDING')

    def test_source_mismatch_and_failed_acquisition(self):
        rp = report()
        rp['source']['video_id'] = 'ABCDEFGHIJK'
        self.put(evidence(), rp)
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'REPORT_SOURCE_MISMATCH')
        ev = evidence()
        ev['status'] = 'UNRESOLVED_SOURCE_ACCESS'
        self.put(ev, report())
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'EVIDENCE_NOT_READY')

    def test_reject_bad_timing_and_duplicate_refs(self):
        ev = evidence()
        ev['cues'][0]['start_ms'] = 5000
        self.put(ev, report())
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'INVALID_CUE_TIMING')
        ev = evidence()
        ev['cues'][1]['id'] = 'c0001'
        self.put(ev, report())
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'INVALID_EVIDENCE_ID')

    def test_output_is_immutable_and_not_under_repository(self):
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(json.loads(self.cli().stdout)['reason'], 'UNSAFE_OR_EXISTING_OUTPUT_DIRECTORY')
        with self.assertRaises(M.BridgeError):
            M.run(self.ev, None, None, HERE / 'private-leak-test')

    def test_social_evidence_adapter_and_frame_id(self):
        ev = evidence()
        ev['contract'] = 'automation.social-media-insights/v1'
        ev['status'] = 'EVIDENCE_READY'
        ev['source'] = {'provider': 'youtube', 'url': f'https://www.youtube.com/watch?v={VIDEO}'}
        ev['frames'] = [{'id': 'f0001', 'nominal_ms': 1500, 'sha256': 'a' * 64}]
        rp = report()
        rp['findings'][0]['evidence_ids'] = ['f0001']
        self.put(ev, rp)
        self.assertEqual(self.cli().returncode, 0)

    def test_research_transcript_pr50_source_string(self):
        ev = evidence()
        ev['contract'] = 'automation.research-transcript/v1'
        ev['source'] = f'https://www.youtube.com/watch?v={VIDEO}'
        self.put(ev, report())
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(json.loads((self.out / 'manifest.json').read_text())['source']['video_id'], VIDEO)

    def test_shorts_and_live_urls_use_existing_parser(self):
        for source_url in (f'https://www.youtube.com/shorts/{VIDEO}',
                           f'https://www.youtube.com/live/{VIDEO}',
                           f'https://www.youtube.com/embed/{VIDEO}',
                           f'https://youtu.be/{VIDEO}'):
            with self.subTest(url=source_url):
                self.assertEqual(M.source_id({'source': {'provider': 'youtube', 'url': source_url}}), VIDEO)

    def test_caption_spanning_section_boundary_is_not_accepted(self):
        ev = evidence()
        ev['cues'][0]['end_ms'] = 6000
        self.put(ev, report())
        out = self.cli()
        self.assertEqual(out.returncode, 2)
        self.assertEqual(json.loads(out.stdout)['reason'], 'CROSS_SECTION_EVIDENCE')

    def test_isolated_subprocess_contract(self):
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(len(list(self.out.iterdir())), 5)
        self.assertNotIn('private', (self.out / 'manifest.json').read_text())

if __name__ == '__main__':
    unittest.main()
