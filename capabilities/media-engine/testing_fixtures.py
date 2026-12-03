"""Synthetic ISO-BMFF fixtures for offline tests. Payload bytes are not decodable media.

Produces structurally valid MP4/M4A containers with real sample tables so that
container code paths (probe, mux, extract) are exercised without any encoder.
"""
from __future__ import annotations

import struct
import tempfile
from pathlib import Path

import media_isobmff as m


def _entry(fourcc: bytes) -> bytes:
    body = struct.pack(">I4s", 16, fourcc) + b"\0" * 8
    return struct.pack(">II", 0, 1) + body


def write_synthetic(path: Path, *, video: bool = True, audio: bool = True, seconds: int = 2,
                    width: int = 160, height: int = 90) -> Path:
    path = Path(path)
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "samples.bin"
        plans, cursor, new_id = [], 0, 1
        with blob.open("wb") as out:
            for kind, enabled in (("video", video), ("audio", audio)):
                if not enabled:
                    continue
                if kind == "video":
                    t = m.Track(track_id=new_id, handler=b"vide", timescale=1000, width=width, height=height,
                                stsd=_entry(b"avc1"), codec="avc1")
                    count, duration = seconds * 10, 100
                else:
                    t = m.Track(track_id=new_id, handler=b"soun", timescale=48000, stsd=_entry(b"mp4a"), codec="mp4a")
                    count, duration = seconds * 47, 1024
                for i in range(count):
                    payload = (kind[0].encode() + i.to_bytes(4, "big")) * 4
                    out.write(payload)
                    t.add(cursor, len(payload), duration, 0, kind == "audio" or i % 10 == 0)
                    cursor += len(payload)
                t.all_sync = not t.non_sync
                plans.append(m._Plan(blob, t, 0, t.count, new_id))
                new_id += 1
        m.write(plans, path, brand=b"isom" if video else b"M4A ")
    return path
