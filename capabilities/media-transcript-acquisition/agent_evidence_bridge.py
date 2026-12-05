#!/usr/bin/env python3
"""Compile local media evidence and optional agent findings into review-only artifacts.

Provider-neutral and offline. Does not call Gemini or publish any artifact.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path

CONTRACT = 'automation.agent-media-evidence-bundle/v1'
AGENT_CONTRACT = 'automation.agent-media-report/v1'
OVERRIDE_CONTRACT = 'automation.operator-change-proposals/v1'
EVIDENCE_CONTRACTS = {'automation.media-transcript-evidence/v1', 'automation.social-media-insights/v1', 'automation.research-transcript/v1'}
MAX_INPUT = 8_000_000
MAX_CUES = 50000
MAX_FINDINGS = 1000
ID = re.compile(r'^[cf]\d{4,6}$')
KEY = re.compile(r'^[a-zA-Z0-9_-]{1,64}$')
VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')

class BridgeError(ValueError):
    pass


def load(path: Path) -> tuple[dict, str]:
    if not path.is_file() or path.stat().st_size > MAX_INPUT:
        raise BridgeError('INVALID_OR_OVERSIZED_INPUT')
    raw = path.read_bytes()
    try:
        obj = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise BridgeError('INVALID_JSON') from exc
    if not isinstance(obj, dict):
        raise BridgeError('INVALID_OBJECT')
    return obj, hashlib.sha256(raw).hexdigest()


def string(v: object, *, limit=1500) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > limit or any(ord(ch) < 32 and ch not in '\n\t' for ch in v):
        raise BridgeError('INVALID_TEXT')
    return v.strip()


def source_id(obj: dict) -> str:
    source = obj.get('source')
    # Research transcript PR #50 emits a canonical source URL string.
    if isinstance(source, str):
        source = {'provider': 'youtube', 'url': source}
    if not isinstance(source, dict) or source.get('provider') != 'youtube':
        raise BridgeError('UNSUPPORTED_SOURCE')
    video_id = source.get('video_id')
    if video_id is None and isinstance(source.get('url'), str):
        from urllib.parse import urlsplit, parse_qs
        url = urlsplit(source['url'])
        if url.scheme != 'https' or url.hostname not in ('www.youtube.com', 'youtube.com', 'm.youtube.com', 'youtu.be') or url.username or url.password or url.port:
            raise BridgeError('INVALID_SOURCE')
        if url.hostname == 'youtu.be':
            video_id = url.path.strip('/')
        elif url.path == '/watch':
            ids = parse_qs(url.query).get('v', [])
            video_id = ids[0] if len(ids) == 1 else None
    if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
        raise BridgeError('INVALID_SOURCE')
    return video_id


def normalize_evidence(packet: dict) -> tuple[str, list[dict]]:
    if packet.get('contract') not in EVIDENCE_CONTRACTS or packet.get('status') not in ('TRANSCRIPT_ACQUIRED', 'EVIDENCE_READY', 'INSIGHTS_EXTRACTED'):
        raise BridgeError('EVIDENCE_NOT_READY')
    video_id = source_id(packet)
    cues = packet.get('cues', [])
    frames = packet.get('frames', [])
    if not isinstance(cues, list) or not isinstance(frames, list) or len(cues) > MAX_CUES or len(frames) > 1000:
        raise BridgeError('INVALID_EVIDENCE')
    evidence = []
    ids = set()
    last_start = -1
    for idx, cue in enumerate(cues):
        if not isinstance(cue, dict):
            raise BridgeError('INVALID_CUE')
        start, end = cue.get('start_ms'), cue.get('end_ms')
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= 86400000 or start < last_start:
            raise BridgeError('INVALID_CUE_TIMING')
        key = cue.get('id', f'c{idx + 1:04d}')
        if not isinstance(key, str) or not ID.fullmatch(key) or not key.startswith('c') or key in ids:
            raise BridgeError('INVALID_EVIDENCE_ID')
        ids.add(key)
        evidence.append({'id': key, 'kind': 'caption', 'start_ms': start, 'end_ms': end, 'text': string(cue.get('text'), limit=10000)})
        last_start = start
    for frame in frames:
        if not isinstance(frame, dict):
            raise BridgeError('INVALID_FRAME')
        key, start = frame.get('id'), frame.get('nominal_ms')
        if not isinstance(key, str) or not ID.fullmatch(key) or not key.startswith('f') or key in ids or type(start) is not int or not 0 <= start <= 86400000:
            raise BridgeError('INVALID_FRAME')
        digest = frame.get('sha256')
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise BridgeError('INVALID_FRAME_HASH')
        ids.add(key)
        evidence.append({'id': key, 'kind': 'frame', 'start_ms': start, 'end_ms': start, 'sha256': digest})
    if not evidence:
        raise BridgeError('NO_EVIDENCE')
    return video_id, evidence


def normalize_report(report: dict | None, video_id: str, evidence: list[dict]) -> tuple[list[dict], list[dict], dict | None]:
    if report is None:
        return [], [], None
    if report.get('contract') != AGENT_CONTRACT or source_id(report) != video_id:
        raise BridgeError('REPORT_SOURCE_MISMATCH')
    agent = report.get('agent')
    if not isinstance(agent, dict):
        raise BridgeError('INVALID_AGENT')
    origin = {'provider': string(agent.get('provider'), limit=100), 'model': string(agent.get('model'), limit=200)}
    sections = report.get('sections')
    findings = report.get('findings')
    if not isinstance(sections, list) or not isinstance(findings, list) or not sections or len(sections) > 100 or len(findings) > MAX_FINDINGS:
        raise BridgeError('INVALID_REPORT')
    section_map = {}
    normalized_sections = []
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get('id'), str) or not KEY.fullmatch(section['id']) or section['id'] in section_map:
            raise BridgeError('INVALID_SECTION')
        start, end = section.get('start_ms'), section.get('end_ms')
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= 86400000:
            raise BridgeError('INVALID_SECTION_WINDOW')
        clean = {'id': section['id'], 'title': string(section.get('title'), limit=150), 'start_ms': start, 'end_ms': end}
        section_map[section['id']] = clean
        normalized_sections.append(clean)
    by_id = {e['id']: e for e in evidence}
    normalized_findings = []
    seen = set()
    for fact in findings:
        if not isinstance(fact, dict) or not isinstance(fact.get('id'), str) or not KEY.fullmatch(fact['id']) or fact['id'] in seen:
            raise BridgeError('INVALID_FINDING_ID')
        seen.add(fact['id'])
        section = section_map.get(fact.get('section_id'))
        refs = fact.get('evidence_ids')
        if not section or not isinstance(refs, list) or not refs or len(refs) > 20 or any(not isinstance(r, str) or r not in by_id for r in refs):
            raise BridgeError('UNGROUNDED_FINDING')
        for ref in refs:
            ev = by_id[ref]
            if not section['start_ms'] <= ev['start_ms'] < section['end_ms']:
                raise BridgeError('CROSS_SECTION_EVIDENCE')
        kind = string(fact.get('kind'), limit=60)
        if kind not in ('ingredient', 'instruction', 'measurement', 'timing', 'technique', 'observation', 'evaluation'):
            raise BridgeError('INVALID_FINDING_KIND')
        clean = {'id': fact['id'], 'section_id': section['id'], 'kind': kind,
                 'label': string(fact.get('label'), limit=250), 'value': string(fact.get('value'), limit=2000),
                 'unit': fact.get('unit') or '', 'evidence_ids': list(dict.fromkeys(refs)),
                 'verification': 'MODEL_PROPOSAL_SOURCE_LINKED_NOT_INDEPENDENTLY_VERIFIED'}
        if not isinstance(clean['unit'], str) or len(clean['unit']) > 100:
            raise BridgeError('INVALID_UNIT')
        normalized_findings.append(clean)
    return normalized_sections, normalized_findings, origin


def normalize_changes(changes: dict | None, finding_ids: set[str]) -> list[dict]:
    if changes is None:
        return []
    if changes.get('contract') != OVERRIDE_CONTRACT or not isinstance(changes.get('changes'), list) or len(changes['changes']) > 500:
        raise BridgeError('INVALID_CHANGES')
    result = []
    for change in changes['changes']:
        if not isinstance(change, dict) or change.get('finding_id') not in finding_ids:
            raise BridgeError('UNKNOWN_CHANGE_TARGET')
        result.append({'finding_id': change['finding_id'], 'proposed_change': string(change.get('proposed_change'), limit=2000),
                       'authority': 'OPERATOR_DECLARED_NOT_SOURCE_VERIFIED',
                       'approval': 'REQUIRES_SEPARATE_OPERATOR_CONFIRMATION'})
    return result


def stamp(ms: int) -> str:
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}'


def safe_md(s: str) -> str:
    return re.sub(r'([\\`*_[\]<>!|])', r'\\\1', s.replace('\n', ' '))


def csv_safe(s: object) -> str:
    value = str(s)
    if value.lstrip().startswith(('=', '+', '-', '@')) or value[:1] in ('\t', '\r', '\n'):
        return "'" + value
    return value


def compose(video_id: str, evidence: list[dict], sections: list[dict], findings: list[dict], changes: list[dict], agent: dict | None, hashes: dict) -> dict[str, bytes]:
    url = 'https://www.youtube.com/watch?v=' + video_id
    transcript = ['# Source transcript', '', 'Source: ' + url, '', '> Caption evidence, not independently checked against the audiovisual recording.', '']
    for cue in evidence:
        if cue['kind'] == 'caption':
            link = f'{url}&t={cue["start_ms"] // 1000}s'
            transcript.append(f'- [{stamp(cue["start_ms"])}]({link}) `{cue["id"]}` {safe_md(cue["text"])}')
    summary = ['# Source-grounded analysis proposals', '', 'Source: ' + url,
               '', 'Status: REVIEW_REQUIRED. Claims are agent proposals, not source-verified facts.', '']
    if not agent:
        summary += ['No agent analysis supplied. Transcript evidence only.', '']
    for section in sections:
        summary += [f'## {safe_md(section["title"])} ({stamp(section["start_ms"])}–{stamp(section["end_ms"])})', '']
        for fact in findings:
            if fact['section_id'] != section['id']:
                continue
            links = ', '.join(f'[{ref}]({url}&t={next(e["start_ms"] for e in evidence if e["id"] == ref) // 1000}s)' for ref in fact['evidence_ids'])
            summary.append(f'- **{safe_md(fact["kind"])} — {safe_md(fact["label"])}:** {safe_md(fact["value"])} {safe_md(fact["unit"])} ({links})')
        summary.append('')
    if changes:
        summary += ['## Operator-proposed adjustments (NOT video evidence)', '']
        for c in changes:
            summary.append(f'- To `{c["finding_id"]}`: {safe_md(c["proposed_change"])} — separate confirmation required')
    table = io.StringIO(newline='')
    writer = csv.writer(table)
    writer.writerow(['finding_id', 'section_id', 'kind', 'label', 'value', 'unit', 'evidence_ids', 'verification'])
    for f in findings:
        writer.writerow([csv_safe(f.get(k, '')) if k != 'evidence_ids' else '|'.join(f[k]) for k in ('id','section_id','kind','label','value','unit','evidence_ids','verification')])
    draft = {'contract': CONTRACT, 'status': 'REVIEW_REQUIRED', 'publishable': False,
             'source': {'provider': 'youtube', 'video_id': video_id, 'url': url},
             'sections': sections, 'findings': findings, 'operator_change_proposals': changes,
             'agent': agent, 'proof_ceiling': 'EVIDENCE_IDS_VALIDATED_NOT_AUDIOVISUALLY_VERIFIED'}
    files = {'transcript.md': '\n'.join(transcript).encode('utf-8'),
             'analysis.md': ('\n'.join(summary) + '\n').encode('utf-8'),
             'spreadsheet-import.csv': table.getvalue().encode('utf-8'),
             'website-draft.json': (json.dumps(draft, indent=2, ensure_ascii=False) + '\n').encode('utf-8')}
    manifest = {'contract': CONTRACT, 'status': 'BUNDLE_COMPILED_REVIEW_REQUIRED',
                'source': draft['source'], 'agent': agent,
                'input_sha256': hashes, 'files': [{'name': n, 'bytes': len(b), 'sha256': hashlib.sha256(b).hexdigest()} for n,b in sorted(files.items())],
                'counts': {'captions': sum(e['kind']=='caption' for e in evidence), 'frames': sum(e['kind']=='frame' for e in evidence), 'findings': len(findings), 'operator_change_proposals': len(changes)},
                'proof_ceiling': draft['proof_ceiling'], 'publication': 'NOT_AUTHORIZED_OR_ATTEMPTED'}
    files['manifest.json'] = (json.dumps(manifest, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    return files


def run(evidence_file: Path, report_file: Path | None, changes_file: Path | None, output: Path) -> dict:
    root = Path(__file__).resolve().parents[2]
    target = output.resolve()
    if target == root or root in target.parents or target.exists():
        raise BridgeError('UNSAFE_OR_EXISTING_OUTPUT_DIRECTORY')
    packet, ev_hash = load(evidence_file)
    report, rp_hash = load(report_file) if report_file else (None, None)
    changes, ch_hash = load(changes_file) if changes_file else (None, None)
    video_id, evidence = normalize_evidence(packet)
    sections, findings, agent = normalize_report(report, video_id, evidence)
    proposals = normalize_changes(changes, {f['id'] for f in findings})
    hashes = {'source_evidence': ev_hash, 'agent_report': rp_hash, 'operator_change_proposals': ch_hash}
    files = compose(video_id, evidence, sections, findings, proposals, agent, hashes)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.evidence-stage-', dir=target.parent) as staging:
        folder = Path(staging) / 'bundle'
        folder.mkdir()
        for name, data in files.items():
            (folder / name).write_bytes(data)
        os.replace(folder, target)
    return {'status': 'BUNDLE_COMPILED_REVIEW_REQUIRED', 'manifest': str(target / 'manifest.json'), 'files': len(files)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('--agent-report', type=Path)
    parser.add_argument('--operator-changes', type=Path)
    parser.add_argument('--out-dir', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = run(args.evidence, args.agent_report, args.operator_changes, args.out_dir)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (BridgeError, OSError) as exc:
        reason = str(exc) if isinstance(exc, BridgeError) else 'LOCAL_IO_ERROR'
        print(json.dumps({'status': 'BLOCKED', 'reason': reason}, sort_keys=True))
        return 2

if __name__ == '__main__':
    sys.exit(main())
