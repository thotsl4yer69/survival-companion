"""Write small PMTiles v3 archives for tests (a lower-zoom copy of a fixture map, a damaged map).

Only what the tests need: one root directory (no leaf directories), run length 1, gzip internal compression.
"""
from __future__ import annotations

import gzip
import json
import struct
import sys
from pathlib import Path
from typing import Dict, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import places  # noqa: E402


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def write(path: Path, tiles: Dict[Tuple[int, int, int], bytes], *, metadata: dict, bounds, tile_compression: int = 2) -> Path:
    """tiles: (z, x, y) -> tile bytes exactly as they are stored (already compressed with tile_compression)."""
    entries = sorted((places.tile_id_for(z, x, y), data) for (z, x, y), data in tiles.items())
    blob = bytearray()
    offsets: Dict[bytes, int] = {}
    rows = []
    for tid, data in entries:
        if data not in offsets:
            offsets[data] = len(blob)
            blob += data
        rows.append((tid, 1, len(data), offsets[data]))
    d = bytearray(_varint(len(rows)))
    last = 0
    for tid, *_ in rows:
        d += _varint(tid - last)
        last = tid
    for _, run, *_ in rows:
        d += _varint(run)
    for _, _, ln, _ in rows:
        d += _varint(ln)
    prev_end = None
    for _, _, ln, off in rows:
        d += _varint(0 if prev_end is not None and off == prev_end else off + 1)
        prev_end = off + ln
    root = gzip.compress(bytes(d))
    meta = gzip.compress(json.dumps(metadata).encode())
    zooms = [z for z, _, _ in tiles]
    root_off = 127
    meta_off = root_off + len(root)
    data_off = meta_off + len(meta)
    w, s, e, n = bounds
    header = b"PMTiles" + bytes([3]) + struct.pack(
        "<11Q", root_off, len(root), meta_off, len(meta), data_off, 0, data_off, len(blob),
        len(rows), len(rows), len(offsets))
    header += struct.pack("<6B", 0, 2, tile_compression, 1, min(zooms), max(zooms))
    header += struct.pack("<4i", *(int(round(v * 1e7)) for v in (w, s, e, n)))
    header += struct.pack("<B2i", min(zooms), int(round((w + e) / 2 * 1e7)), int(round((s + n) / 2 * 1e7)))
    assert len(header) == 127, len(header)
    Path(path).write_bytes(header + root + meta + bytes(blob))
    return Path(path)


def copy_zooms(src: Path, dest: Path, zooms, **meta_overrides) -> Path:
    """A copy of src holding only the given zoom levels (tile bytes untouched)."""
    with places.PMTiles(src) as a:
        tiles = {}
        for tid, run, ln, off in a.entries():
            for k in range(run):
                z, x, y = places.zxy_from_tile_id(tid + k)
                if z in zooms:
                    a._f.seek(a.data_off + off)
                    tiles[(z, x, y)] = a._f.read(ln)
        meta = dict(a.metadata(), **meta_overrides)
        return write(dest, tiles, metadata=meta, bounds=a.bounds, tile_compression=a.tile_comp)
