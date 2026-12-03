#!/usr/bin/env python3
"""Bounded, pure-Python ISO-BMFF (MP4/MOV/M4A) container engine.

Probe, demux, remux, mux and audio-track extraction without any external media
executable or codec library. Samples are copied byte-for-byte: no bitstream is
ever decoded, so untrusted codec payloads never reach a decoder here.

Supported inputs: progressive (moov + stbl) and fragmented (moof/traf/trun)
MP4-family files with one sample description per track. Encrypted tracks and
multi-description tracks are refused with a typed status, never guessed at.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterator

CONTRACT = "automation.media-container-engine/v1"
MAX_FILE_BYTES = 8 * 1024**3
MAX_BOXES = 250_000
MAX_DEPTH = 12
MAX_TABLE_BYTES = 128 * 1024 * 1024
MAX_SAMPLES_PER_TRACK = 4_000_000
MAX_TRACKS = 16
MAX_GOP_SAMPLES = 1_200
CONTAINERS = frozenset({b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"dinf", b"mvex", b"moof", b"traf"})
ENCRYPTED_ENTRIES = frozenset({b"encv", b"enca", b"encs", b"enct", b"drms", b"drmi"})
KIND = {b"vide": "video", b"soun": "audio", b"text": "text", b"sbtl": "subtitle", b"subt": "subtitle"}


class MediaFormatError(ValueError):
    """Typed, path-free failure. ``status`` is safe to persist in receipts."""

    def __init__(self, status: str):
        self.status = status
        super().__init__(status)


@dataclass
class Box:
    kind: bytes
    start: int
    header: int
    size: int

    @property
    def payload(self) -> int:
        return self.start + self.header

    @property
    def end(self) -> int:
        return self.start + self.size


@dataclass
class Track:
    track_id: int
    handler: bytes = b""
    timescale: int = 0
    language: int = 0x55C4  # 'und'
    width: int = 0
    height: int = 0
    stsd: bytes = b""
    codec: str = ""
    edits: list[tuple[int, int, int]] = field(default_factory=list)  # (movie-ts duration, media_time, rate)
    offsets: array = field(default_factory=lambda: array("Q"))
    sizes: array = field(default_factory=lambda: array("L"))
    durations: array = field(default_factory=lambda: array("L"))
    ctos: array = field(default_factory=lambda: array("l"))
    non_sync: set[int] = field(default_factory=set)
    all_sync: bool = True
    trex: tuple[int, int, int, int] = (1, 0, 0, 0)  # sdi, duration, size, flags

    @property
    def kind(self) -> str:
        return KIND.get(self.handler, "other")

    @property
    def count(self) -> int:
        return len(self.sizes)

    def is_sync(self, i: int) -> bool:
        return self.all_sync or i not in self.non_sync

    def add(self, offset: int, size: int, duration: int, cto: int, sync: bool) -> None:
        if len(self.sizes) >= MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("SAMPLE_COUNT_LIMIT")
        if not sync:
            self.non_sync.add(len(self.sizes))
        self.offsets.append(offset)
        self.sizes.append(size)
        self.durations.append(duration)
        self.ctos.append(cto)


@dataclass
class Movie:
    size: int
    major_brand: str
    timescale: int
    duration: int
    fragmented: bool
    tracks: list[Track]

    def first(self, kind: str) -> Track | None:
        return next((t for t in self.tracks if t.kind == kind and t.count), None)


# --------------------------------------------------------------------------- reading

def _read_exact(fh: BinaryIO, offset: int, length: int) -> bytes:
    if length < 0 or length > MAX_TABLE_BYTES:
        raise MediaFormatError("TABLE_SIZE_LIMIT")
    fh.seek(offset)
    data = fh.read(length)
    if len(data) != length:
        raise MediaFormatError("TRUNCATED_BOX")
    return data


class _Budget:
    def __init__(self) -> None:
        self.boxes = 0

    def tick(self) -> None:
        self.boxes += 1
        if self.boxes > MAX_BOXES:
            raise MediaFormatError("BOX_COUNT_LIMIT")


def _boxes(fh: BinaryIO, start: int, end: int, budget: _Budget) -> Iterator[Box]:
    offset = start
    while offset < end:
        if end - offset < 8:
            # Some muxers pad a parent with <8 trailing zero bytes.
            if _read_exact(fh, offset, end - offset).strip(b"\0"):
                raise MediaFormatError("TRUNCATED_BOX_HEADER")
            return
        budget.tick()
        size32, kind = struct.unpack(">I4s", _read_exact(fh, offset, 8))
        header = 8
        if size32 == 1:
            size = struct.unpack(">Q", _read_exact(fh, offset + 8, 8))[0]
            header = 16
        elif size32 == 0:
            size = end - offset
        else:
            size = size32
        if not all(32 <= c <= 126 or c == 0xA9 for c in kind):
            raise MediaFormatError("INVALID_BOX_TYPE")
        if size < header or size > end - offset:
            raise MediaFormatError("INVALID_BOX_BOUNDARY")
        yield Box(kind, offset, header, size)
        offset += size


def _children(fh: BinaryIO, box: Box, budget: _Budget, skip: int = 0) -> dict[bytes, list[Box]]:
    found: dict[bytes, list[Box]] = {}
    for child in _boxes(fh, box.payload + skip, box.end, budget):
        found.setdefault(child.kind, []).append(child)
    return found


def _one(found: dict[bytes, list[Box]], kind: bytes, required: bool = True) -> Box | None:
    items = found.get(kind, [])
    if len(items) > 1:
        raise MediaFormatError("DUPLICATE_" + kind.decode("ascii", "replace").upper().strip() + "_BOX")
    if not items and required:
        raise MediaFormatError("MISSING_" + kind.decode("ascii", "replace").upper().strip() + "_BOX")
    return items[0] if items else None


def _full(fh: BinaryIO, box: Box) -> tuple[int, int, bytes]:
    data = _read_exact(fh, box.payload, box.size - box.header)
    if len(data) < 4:
        raise MediaFormatError("TRUNCATED_FULL_BOX")
    return data[0], int.from_bytes(data[1:4], "big"), data[4:]


def _table(body: bytes, count_at: int, entry: int, fmt: str, label: str) -> list[tuple]:
    if len(body) < count_at + 4:
        raise MediaFormatError("TRUNCATED_" + label)
    count = struct.unpack_from(">I", body, count_at)[0]
    start = count_at + 4
    if count > MAX_SAMPLES_PER_TRACK or len(body) < start + count * entry:
        raise MediaFormatError("INVALID_" + label)
    return list(struct.iter_unpack(fmt, body[start:start + count * entry]))


def _parse_mvhd(fh, box) -> tuple[int, int]:
    version, _, body = _full(fh, box)
    if version == 1:
        if len(body) < 28:
            raise MediaFormatError("TRUNCATED_MVHD")
        _, _, timescale, duration = struct.unpack_from(">QQIQ", body)
    else:
        if len(body) < 16:
            raise MediaFormatError("TRUNCATED_MVHD")
        _, _, timescale, duration = struct.unpack_from(">IIII", body)
    if timescale == 0:
        raise MediaFormatError("INVALID_TIMESCALE")
    return timescale, (0 if duration in (0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF) else duration)


def _parse_trak(fh, trak: Box, budget: _Budget) -> Track:
    kids = _children(fh, trak, budget)
    version, _, body = _full(fh, _one(kids, b"tkhd"))
    if version == 1:
        if len(body) < 92:
            raise MediaFormatError("TRUNCATED_TKHD")
        track_id = struct.unpack_from(">I", body, 16)[0]
        w, h = struct.unpack_from(">II", body, 84)
    else:
        if len(body) < 80:
            raise MediaFormatError("TRUNCATED_TKHD")
        track_id = struct.unpack_from(">I", body, 8)[0]
        w, h = struct.unpack_from(">II", body, 72)
    track = Track(track_id=track_id, width=w >> 16, height=h >> 16)

    edts = _one(kids, b"edts", required=False)
    if edts:
        elst = _one(_children(fh, edts, budget), b"elst", required=False)
        if elst:
            v, _, eb = _full(fh, elst)
            fmt, size = (">QqHH", 20) if v == 1 else (">IiHH", 12)
            track.edits = [(d, m, r) for d, m, r, _ in _table(eb, 0, size, fmt, "ELST")][:64]

    mdia_kids = _children(fh, _one(kids, b"mdia"), budget)
    version, _, body = _full(fh, _one(mdia_kids, b"mdhd"))
    if version == 1:
        if len(body) < 30:
            raise MediaFormatError("TRUNCATED_MDHD")
        track.timescale = struct.unpack_from(">I", body, 16)[0]
        track.language = struct.unpack_from(">H", body, 28)[0]
    else:
        if len(body) < 18:
            raise MediaFormatError("TRUNCATED_MDHD")
        track.timescale = struct.unpack_from(">I", body, 8)[0]
        track.language = struct.unpack_from(">H", body, 16)[0]
    if track.timescale == 0:
        raise MediaFormatError("INVALID_TIMESCALE")
    _, _, body = _full(fh, _one(mdia_kids, b"hdlr"))
    if len(body) < 8:
        raise MediaFormatError("TRUNCATED_HDLR")
    track.handler = body[4:8]

    stbl = _one(_children(fh, _one(mdia_kids, b"minf"), budget), b"stbl")
    st = _children(fh, stbl, budget)
    stsd = _one(st, b"stsd")
    track.stsd = _read_exact(fh, stsd.payload, stsd.size - stsd.header)
    if len(track.stsd) < 16:
        raise MediaFormatError("TRUNCATED_STSD")
    entries = struct.unpack_from(">I", track.stsd, 4)[0]
    entry_kind = track.stsd[12:16]
    track.codec = entry_kind.decode("ascii", "replace")
    if entry_kind in ENCRYPTED_ENTRIES:
        raise MediaFormatError("ENCRYPTED_TRACK_UNSUPPORTED")
    if entries != 1:
        raise MediaFormatError("MULTIPLE_SAMPLE_DESCRIPTIONS_UNSUPPORTED")
    _build_progressive(fh, track, st)
    return track


def _build_progressive(fh, track: Track, st: dict[bytes, list[Box]]) -> None:
    stsz = _one(st, b"stsz", required=False)
    stz2 = _one(st, b"stz2", required=False)
    if stsz:
        _, _, body = _full(fh, stsz)
        if len(body) < 8:
            raise MediaFormatError("TRUNCATED_STSZ")
        uniform, count = struct.unpack_from(">II", body)
        if count > MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("SAMPLE_COUNT_LIMIT")
        if uniform:
            sizes = [uniform] * count
        else:
            if len(body) < 8 + 4 * count:
                raise MediaFormatError("INVALID_STSZ")
            sizes = list(struct.unpack_from(">%dI" % count, body, 8))
    elif stz2:
        _, _, body = _full(fh, stz2)
        if len(body) < 8:
            raise MediaFormatError("TRUNCATED_STZ2")
        field_size, count = body[3], struct.unpack_from(">I", body, 4)[0]
        if field_size not in (4, 8, 16) or count > MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("INVALID_STZ2")
        raw = body[8:]
        if len(raw) * 8 < count * field_size:
            raise MediaFormatError("INVALID_STZ2")
        if field_size == 16:
            sizes = list(struct.unpack_from(">%dH" % count, raw))
        elif field_size == 8:
            sizes = list(raw[:count])
        else:
            sizes = [(raw[i // 2] >> (4 if i % 2 == 0 else 0)) & 0xF for i in range(count)]
    else:
        sizes = []
    if not sizes:
        return  # Typical for fragmented inputs: samples live in moof/trun.

    chunk_box = _one(st, b"stco", required=False) or _one(st, b"co64", required=False)
    if chunk_box is None:
        raise MediaFormatError("MISSING_CHUNK_OFFSETS")
    _, _, body = _full(fh, chunk_box)
    chunks = [c[0] for c in _table(body, 0, 4 if chunk_box.kind == b"stco" else 8,
                                     ">I" if chunk_box.kind == b"stco" else ">Q", "CHUNK_OFFSETS")]
    _, _, body = _full(fh, _one(st, b"stsc"))
    stsc = _table(body, 0, 12, ">III", "STSC")
    _, _, body = _full(fh, _one(st, b"stts"))
    stts = _table(body, 0, 8, ">II", "STTS")
    ctts_box = _one(st, b"ctts", required=False)
    ctts: list[tuple[int, int]] = []
    if ctts_box:
        v, _, body = _full(fh, ctts_box)
        ctts = _table(body, 0, 8, ">Ii" if v == 1 else ">II", "CTTS")
    stss_box = _one(st, b"stss", required=False)
    sync: set[int] | None = None
    if stss_box:
        _, _, body = _full(fh, stss_box)
        sync = {s[0] - 1 for s in _table(body, 0, 4, ">I", "STSS")}

    count = len(sizes)
    durations: list[int] = []
    for n, delta in stts:
        durations.extend([delta] * n)
        if len(durations) > count + MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("INVALID_STTS")
    if len(durations) < count:
        durations.extend([durations[-1] if durations else 0] * (count - len(durations)))
    offsets_cto: list[int] = []
    for n, off in ctts:
        offsets_cto.extend([off - (1 << 32) if off >= 1 << 31 else off] * n)
        if len(offsets_cto) > count + MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("INVALID_CTTS")
    offsets_cto.extend([0] * (count - len(offsets_cto)))

    # Expand stsc runs into per-sample file offsets.
    if not stsc or stsc[0][0] != 1:
        raise MediaFormatError("INVALID_STSC")
    sample = 0
    for i, (first, per_chunk, sdi) in enumerate(stsc):
        if sdi != 1:
            raise MediaFormatError("MULTIPLE_SAMPLE_DESCRIPTIONS_UNSUPPORTED")
        last = stsc[i + 1][0] - 1 if i + 1 < len(stsc) else len(chunks)
        if last < first or last > len(chunks) or per_chunk == 0 or per_chunk > MAX_SAMPLES_PER_TRACK:
            raise MediaFormatError("INVALID_STSC")
        for chunk in range(first - 1, last):
            pos = chunks[chunk]
            for _ in range(per_chunk):
                if sample >= count:
                    break
                track.add(pos, sizes[sample], durations[sample], offsets_cto[sample],
                          sync is None or sample in sync)
                pos += sizes[sample]
                sample += 1
    if sample != count:
        raise MediaFormatError("SAMPLE_TABLE_MISMATCH")
    track.all_sync = not track.non_sync


def _parse_fragment(fh, moof: Box, tracks: dict[int, Track], budget: _Budget) -> None:
    kids = _children(fh, moof, budget)
    data_cursor: int | None = None
    for traf in kids.get(b"traf", []):
        tk = _children(fh, traf, budget)
        _, flags, body = _full(fh, _one(tk, b"tfhd"))
        if len(body) < 4:
            raise MediaFormatError("TRUNCATED_TFHD")
        track_id = struct.unpack_from(">I", body)[0]
        track = tracks.get(track_id)
        if track is None:
            raise MediaFormatError("FRAGMENT_FOR_UNKNOWN_TRACK")
        sdi, d_dur, d_size, d_flags = track.trex
        pos = 4
        base = None

        def take(fmt: str) -> int:
            nonlocal pos
            n = struct.calcsize(fmt)
            if len(body) < pos + n:
                raise MediaFormatError("TRUNCATED_TFHD")
            value = struct.unpack_from(fmt, body, pos)[0]
            pos += n
            return value

        if flags & 0x1:
            base = take(">Q")
        if flags & 0x2:
            sdi = take(">I")
        if flags & 0x8:
            d_dur = take(">I")
        if flags & 0x10:
            d_size = take(">I")
        if flags & 0x20:
            d_flags = take(">I")
        if sdi != 1:
            raise MediaFormatError("MULTIPLE_SAMPLE_DESCRIPTIONS_UNSUPPORTED")
        if base is None:
            base = moof.start if (flags & 0x20000 or data_cursor is None) else data_cursor
        cursor = base
        for trun in tk.get(b"trun", []):
            version, tflags, rb = _full(fh, trun)
            if len(rb) < 4:
                raise MediaFormatError("TRUNCATED_TRUN")
            count = struct.unpack_from(">I", rb)[0]
            p = 4
            if tflags & 0x1:
                cursor = base + struct.unpack_from(">i", rb, p)[0]
                p += 4
            first_flags = None
            if tflags & 0x4:
                first_flags = struct.unpack_from(">I", rb, p)[0]
                p += 4
            fields = [(0x100, "dur"), (0x200, "size"), (0x400, "flags"), (0x800, "cto")]
            present = [name for bit, name in fields if tflags & bit]
            per = 4 * len(present)
            if count > MAX_SAMPLES_PER_TRACK or len(rb) < p + per * count:
                raise MediaFormatError("INVALID_TRUN")
            for i in range(count):
                values = dict(zip(present, struct.unpack_from(">" + "I" * len(present), rb, p + i * per)))
                dur = values.get("dur", d_dur)
                size = values.get("size", d_size)
                sflags = values.get("flags", first_flags if i == 0 and first_flags is not None else d_flags)
                cto = values.get("cto", 0)
                if version == 1 and cto >= 1 << 31:
                    cto -= 1 << 32
                track.add(cursor, size, dur, cto, not (sflags & 0x10000))
                cursor += size
            if cursor < 0:
                raise MediaFormatError("INVALID_TRUN_OFFSET")
        data_cursor = cursor


def parse(path: Path) -> Movie:
    """Parse and validate container structure. Raises MediaFormatError."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise MediaFormatError("INVALID_INPUT")
    length = path.stat().st_size
    if length < 16 or length > MAX_FILE_BYTES:
        raise MediaFormatError("INVALID_SIZE")
    budget = _Budget()
    with path.open("rb") as fh:
        top = list(_boxes(fh, 0, length, budget))
        if not top or top[0].kind not in (b"ftyp", b"wide", b"free", b"skip", b"moov", b"mdat"):
            raise MediaFormatError("NOT_ISO_BMFF")
        brand = ""
        ftyp = next((b for b in top if b.kind == b"ftyp"), None)
        if ftyp and ftyp.size >= ftyp.header + 4:
            brand = _read_exact(fh, ftyp.payload, 4).decode("ascii", "replace")
        moovs = [b for b in top if b.kind == b"moov"]
        if len(moovs) != 1:
            raise MediaFormatError("MISSING_MOOV_BOX" if not moovs else "DUPLICATE_MOOV_BOX")
        moov_kids = _children(fh, moovs[0], budget)
        timescale, duration = _parse_mvhd(fh, _one(moov_kids, b"mvhd"))
        traks = moov_kids.get(b"trak", [])
        if not traks or len(traks) > MAX_TRACKS:
            raise MediaFormatError("INVALID_TRACK_COUNT")
        tracks = {}
        for trak in traks:
            track = _parse_trak(fh, trak, budget)
            if track.track_id in tracks or track.track_id == 0:
                raise MediaFormatError("DUPLICATE_TRACK_ID")
            tracks[track.track_id] = track
        mvex = _one(moov_kids, b"mvex", required=False)
        if mvex:
            for trex in _children(fh, mvex, budget).get(b"trex", []):
                _, _, body = _full(fh, trex)
                if len(body) < 20:
                    raise MediaFormatError("TRUNCATED_TREX")
                tid, sdi, dur, size, flags = struct.unpack_from(">IIIII", body)
                if tid in tracks:
                    tracks[tid].trex = (sdi, dur, size, flags)
        moofs = [b for b in top if b.kind == b"moof"]
        if moofs and any(t.count for t in tracks.values()):
            raise MediaFormatError("MIXED_PROGRESSIVE_AND_FRAGMENTED_SAMPLES")
        for moof in moofs:
            _parse_fragment(fh, moof, tracks, budget)
        for t in tracks.values():
            t.all_sync = not t.non_sync
            for off, size in zip(t.offsets, t.sizes):
                if off + size > length:
                    raise MediaFormatError("SAMPLE_OUTSIDE_FILE")
    movie = Movie(length, brand, timescale, duration, bool(moofs), list(tracks.values()))
    if not movie.duration:
        movie.duration = max((round(sum(t.durations) * timescale / t.timescale) for t in movie.tracks), default=0)
    return movie


def probe(path: Path) -> dict:
    movie = parse(path)
    tracks = []
    for t in movie.tracks:
        entry = {"id": t.track_id, "kind": t.kind, "codec": t.codec, "samples": t.count,
                 "timescale": t.timescale, "duration_seconds": round(sum(t.durations) / t.timescale, 6)}
        if t.kind == "video":
            entry.update(width=t.width, height=t.height,
                         sync_samples=t.count - len(t.non_sync))
        tracks.append(entry)
    return {"contract": CONTRACT, "status": "CONTAINER_PARSED", "container": "iso-bmff",
            "major_brand": movie.major_brand, "fragmented": movie.fragmented, "bytes": movie.size,
            "duration_seconds": round(movie.duration / movie.timescale, 6), "tracks": tracks,
            "proof_ceiling": "CONTAINER_STRUCTURE_AND_SAMPLE_TABLES_ONLY_NOT_CODEC_PAYLOAD_SAFETY"}


# --------------------------------------------------------------------------- writing

def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I4s", 8 + len(body), kind) + body


def _fullbox(kind: bytes, version: int, flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack(">I", (version << 24) | flags), *parts)


_MATRIX = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)


@dataclass
class _Plan:
    source: Path
    track: Track
    first: int  # sample index range [first, last)
    last: int
    new_id: int
    chunks: list[tuple[int, int]] = field(default_factory=list)  # (first sample, count)
    chunk_offsets: list[int] = field(default_factory=list)

    def duration(self) -> int:
        return sum(self.track.durations[self.first:self.last])


def _rle(values) -> list[list[int]]:
    runs: list[list[int]] = []
    for v in values:
        if runs and runs[-1][1] == v:
            runs[-1][0] += 1
        else:
            runs.append([1, v])
    return runs


def _stbl(p: _Plan) -> bytes:
    t, a, b = p.track, p.first, p.last
    stts = _rle(t.durations[a:b])
    out = [_box(b"stsd", t.stsd),
           _fullbox(b"stts", 0, 0, struct.pack(">I", len(stts)), b"".join(struct.pack(">II", n, d) for n, d in stts))]
    ctos = t.ctos[a:b]
    if any(ctos):
        signed = any(c < 0 for c in ctos)
        runs = _rle(ctos)
        out.append(_fullbox(b"ctts", 1 if signed else 0, 0, struct.pack(">I", len(runs)),
                            b"".join(struct.pack(">Ii" if signed else ">II", n, c) for n, c in runs)))
    if not t.all_sync:
        syncs = [i - a + 1 for i in range(a, b) if t.is_sync(i)]
        out.append(_fullbox(b"stss", 0, 0, struct.pack(">I", len(syncs)), struct.pack(">%dI" % len(syncs), *syncs)))
    stsc = []
    for n, (_, count) in enumerate(p.chunks, 1):
        if not stsc or stsc[-1][1] != count:
            stsc.append((n, count))
    out.append(_fullbox(b"stsc", 0, 0, struct.pack(">I", len(stsc)),
                        b"".join(struct.pack(">III", n, c, 1) for n, c in stsc)))
    sizes = t.sizes[a:b]
    out.append(_fullbox(b"stsz", 0, 0, struct.pack(">II", 0, len(sizes)), struct.pack(">%dI" % len(sizes), *sizes)))
    offsets = p.chunk_offsets or [0] * len(p.chunks)
    out.append(_fullbox(b"co64", 0, 0, struct.pack(">I", len(offsets)), struct.pack(">%dQ" % len(offsets), *offsets)))
    return _box(b"stbl", *out)


def _trak(p: _Plan, movie_ts: int, keep_edits: bool, src_movie_ts: int) -> bytes:
    t = p.track
    media_dur = p.duration()
    movie_dur = media_dur * movie_ts // t.timescale
    video, audio = t.kind == "video", t.kind == "audio"
    tkhd = _fullbox(b"tkhd", 1, 3, struct.pack(">QQIIQ", 0, 0, p.new_id, 0, movie_dur), b"\0" * 8,
                    struct.pack(">hhhH", 0, 0, 0x0100 if audio else 0, 0), _MATRIX,
                    struct.pack(">II", (t.width << 16) if video else 0, (t.height << 16) if video else 0))
    parts = [tkhd]
    if keep_edits and t.edits:
        entries = [(d * movie_ts // src_movie_ts if d else movie_dur, m, r) for d, m, r in t.edits]
        parts.append(_box(b"edts", _fullbox(b"elst", 1, 0, struct.pack(">I", len(entries)),
                                            b"".join(struct.pack(">QqHH", d, m, r, 0) for d, m, r in entries))))
    mdhd = _fullbox(b"mdhd", 1, 0, struct.pack(">QQIQHH", 0, 0, t.timescale, media_dur, t.language, 0))
    hdlr = _fullbox(b"hdlr", 0, 0, struct.pack(">I4s12x", 0, t.handler), b"Automation media engine\0")
    if video:
        header = _fullbox(b"vmhd", 0, 1, b"\0" * 8)
    elif audio:
        header = _fullbox(b"smhd", 0, 0, b"\0" * 4)
    else:
        header = _fullbox(b"nmhd", 0, 0)
    dinf = _box(b"dinf", _fullbox(b"dref", 0, 0, struct.pack(">I", 1), _fullbox(b"url ", 0, 1)))
    parts.append(_box(b"mdia", mdhd, hdlr, _box(b"minf", header, dinf, _stbl(p))))
    return _box(b"trak", *parts)


def write(plans: list[_Plan], output: Path, *, brand: bytes, movie_ts: int = 1000,
          keep_edits: bool = True, src_movie_ts: dict | None = None, chunk_seconds: float = 0.5) -> None:
    """Write a progressive, moov-first MP4 from per-track sample ranges."""
    if not plans:
        raise MediaFormatError("NO_TRACKS_SELECTED")
    for p in plans:
        t = p.track
        if p.last <= p.first:
            raise MediaFormatError("EMPTY_TRACK")
        step = max(1, int(chunk_seconds * t.timescale))
        dts, start, budget_end = 0, p.first, step
        p.chunks, run_start = [], p.first
        for i in range(p.first, p.last):
            if dts >= budget_end and i > run_start:
                p.chunks.append((run_start, i - run_start))
                run_start, budget_end = i, dts + step
            dts += t.durations[i]
        p.chunks.append((run_start, p.last - run_start))
    # Interleave chunks by decode-time start.
    order = []
    for k, p in enumerate(plans):
        dts = 0
        starts = {}
        pos = p.first
        for first, count in p.chunks:
            while pos < first:
                dts += p.track.durations[pos]
                pos += 1
            starts[first] = dts / p.track.timescale
        order.extend((starts[f], k, f, c) for f, c in p.chunks)
    order.sort()
    src_ts = src_movie_ts or {}
    ftyp = _box(b"ftyp", brand, struct.pack(">I", 0x200), b"isomiso2mp41" + (b"avc1" if brand != b"M4A " else b"M4A "))

    def moov() -> bytes:
        mvdur = max(p.duration() * movie_ts // p.track.timescale for p in plans)
        mvhd = _fullbox(b"mvhd", 1, 0, struct.pack(">QQIQ", 0, 0, movie_ts, mvdur),
                        struct.pack(">IH10x", 0x10000, 0x0100), _MATRIX, b"\0" * 24,
                        struct.pack(">I", len(plans) + 1))
        return _box(b"moov", mvhd, *[_trak(p, movie_ts, keep_edits, src_ts.get(id(p), movie_ts)) for p in plans])

    moov_size = len(moov())  # offsets are fixed-width co64, so size is stable
    data_start = len(ftyp) + moov_size + 16
    cursor = data_start
    for p in plans:
        p.chunk_offsets = [0] * len(p.chunks)
    index = {(k, f): n for k, p in enumerate(plans) for n, (f, _) in enumerate(p.chunks)}
    for _, k, f, c in order:
        p = plans[k]
        p.chunk_offsets[index[(k, f)]] = cursor
        cursor += sum(p.track.sizes[f:f + c])
    mdat_payload = cursor - data_start
    final_moov = moov()
    if len(final_moov) != moov_size:
        raise MediaFormatError("WRITER_LAYOUT_INCONSISTENT")

    output = Path(output)
    if output.exists() or output.is_symlink():
        raise MediaFormatError("OUTPUT_EXISTS")  # never overwrite a promoted artifact
    tmp = output.with_name("." + output.name + ".partial")
    handles: dict[Path, BinaryIO] = {}
    try:
        with tmp.open("xb") as out:
            out.write(ftyp)
            out.write(final_moov)
            out.write(struct.pack(">I4sQ", 1, b"mdat", 16 + mdat_payload))
            for _, k, f, c in order:
                p = plans[k]
                src = handles.get(p.source)
                if src is None:
                    src = handles[p.source] = p.source.open("rb")
                for i in range(f, f + c):
                    src.seek(p.track.offsets[i])
                    blob = src.read(p.track.sizes[i])
                    if len(blob) != p.track.sizes[i]:
                        raise MediaFormatError("SOURCE_CHANGED_DURING_REMUX")
                    out.write(blob)
            if out.tell() != data_start + mdat_payload:
                raise MediaFormatError("WRITER_LAYOUT_INCONSISTENT")
        os.replace(tmp, output)
    finally:
        for h in handles.values():
            h.close()
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- operations

def _plan(path: Path, movie: Movie, track: Track, new_id: int, first: int = 0, last: int | None = None) -> _Plan:
    return _Plan(Path(path), track, first, track.count if last is None else last, new_id)


def _ts_map(plans: list[_Plan], movies: list[Movie]) -> dict:
    return {id(p): m.timescale for p, m in zip(plans, movies)}


def extract_audio(source: Path, output: Path) -> dict:
    """Copy the first audio track into a standalone progressive M4A. No transcoding."""
    movie = parse(source)
    audio = movie.first("audio")
    if audio is None:
        raise MediaFormatError("NO_AUDIO_TRACK")
    plans = [_plan(source, movie, audio, 1)]
    write(plans, output, brand=b"M4A ", src_movie_ts=_ts_map(plans, [movie]))
    return probe(output)


def mux(video_source: Path, audio_source: Path | None, output: Path) -> dict:
    """Combine the first video track and the first audio track into one MP4.

    When ``audio_source`` is None the video source's own audio track (if any) is
    kept. Used for DASH-style split streams and for normalizing fragmented MP4.
    """
    vmovie = parse(video_source)
    video = vmovie.first("video")
    if video is None:
        raise MediaFormatError("NO_VIDEO_TRACK")
    plans, movies = [_plan(video_source, vmovie, video, 1)], [vmovie]
    if audio_source is not None:
        amovie = parse(audio_source)
        audio = amovie.first("audio")
        if audio is None:
            raise MediaFormatError("NO_AUDIO_TRACK")
        plans.append(_plan(audio_source, amovie, audio, 2))
        movies.append(amovie)
    elif vmovie.first("audio") is not None:
        plans.append(_plan(video_source, vmovie, vmovie.first("audio"), 2))
        movies.append(vmovie)
    write(plans, output, brand=b"isom", src_movie_ts=_ts_map(plans, movies))
    return probe(output)


def presentation_offset(track: Track, movie_ts: int) -> int:
    """Media time shown at presentation time zero, per the first edit list entries."""
    delay, start = 0, 0
    for duration, media_time, _ in track.edits:
        if media_time == -1:
            delay += duration * track.timescale // movie_ts
            continue
        start = media_time
        break
    return start - delay


def cut_gop(source: Path, seconds: float, output: Path) -> dict:
    """Write the single closed group of pictures that displays at ``seconds``.

    Returns the presentation-ordered frame rank to keep after decoding, so a
    decoder backend can select exactly one frame without its own seeking.
    """
    movie = parse(source)
    video = movie.first("video")
    if video is None:
        raise MediaFormatError("NO_VIDEO_TRACK")
    target = round(seconds * video.timescale) + presentation_offset(video, movie.timescale)
    dts, pts = 0, []
    for i in range(video.count):
        pts.append(dts + video.ctos[i])
        dts += video.durations[i]
    shown = [i for i in range(video.count) if pts[i] <= target]
    if not shown:
        shown = [min(range(video.count), key=lambda i: pts[i])]
    wanted = max(shown, key=lambda i: pts[i])
    key = max((i for i in range(wanted + 1) if video.is_sync(i)), default=None)
    if key is None:
        raise MediaFormatError("NO_SYNC_SAMPLE_BEFORE_TARGET")
    end = next((i for i in range(key + 1, video.count) if video.is_sync(i)), video.count)
    if end - key > MAX_GOP_SAMPLES:
        raise MediaFormatError("GOP_TOO_LONG")
    gop = sorted(range(key, end), key=lambda i: pts[i])
    leading = [i for i in gop if pts[i] < pts[key]]
    plans = [_plan(source, movie, video, 1, key, end)]
    write(plans, output, brand=b"isom", keep_edits=False)
    return {"samples": end - key, "rank_all": gop.index(wanted),
            "rank_without_leading": gop.index(wanted) - len(leading) if wanted not in leading else None,
            "leading": len(leading), "codec": video.codec, "width": video.width, "height": video.height}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe").add_argument("--input", type=Path, required=True)
    m = sub.add_parser("mux")
    m.add_argument("--video", type=Path, required=True)
    m.add_argument("--audio", type=Path)
    m.add_argument("--output", type=Path, required=True)
    x = sub.add_parser("extract-audio")
    x.add_argument("--input", type=Path, required=True)
    x.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "probe":
            packet = probe(args.input)
        elif args.command == "mux":
            packet = mux(args.video, args.audio, args.output)
        else:
            packet = extract_audio(args.input, args.output)
    except MediaFormatError as exc:
        print(json.dumps({"contract": CONTRACT, "status": "BLOCKED", "failure": exc.status}))
        return 2
    except OSError:
        print(json.dumps({"contract": CONTRACT, "status": "BLOCKED", "failure": "IO_ERROR"}))
        return 2
    print(json.dumps(packet, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
