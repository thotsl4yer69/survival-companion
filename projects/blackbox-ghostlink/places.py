"""places - offline place search for BLACKBOX, built from the Vault's own vector maps.

The PMTiles maps already carry every named town, suburb, street, park, lake, hospital, fuel stop and water tap
OpenStreetMap knows about. This module reads them once (PMTiles v3 directories + Mapbox Vector Tile features,
both decoded here with the standard library), keeps one row per named thing, and searches that with SQLite FTS5.

    python places.py build VAULT [--db data/places.sqlite3]
    python places.py search "hargreaves st" [--near -36.76,144.28]

Nothing leaves the machine: the index is a local SQLite file rebuilt whenever the Vault's maps change.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import struct
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

INDEX_VERSION = 3
MAX_RESULTS = 20

# --------------------------------------------------------------------------- PMTiles v3


class MapFormatError(ValueError):
    pass


def _varint(buf: bytes, pos: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise MapFormatError("truncated varint")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise MapFormatError("varint too long")


def _decompress(blob: bytes, method: int) -> bytes:
    if method in (0, 1):
        return blob
    if method == 2:
        return zlib.decompress(blob, 47)          # gzip or zlib header, auto-detected
    raise MapFormatError(f"unsupported PMTiles compression {method} (only none and gzip are supported)")


def zxy_from_tile_id(tile_id: int) -> Tuple[int, int, int]:
    """PMTiles tile id (zoom level offset + Hilbert index) to z/x/y."""
    acc = 0
    for z in range(32):
        count = 1 << (2 * z)
        if tile_id < acc + count:
            pos = tile_id - acc
            n = 1 << z
            x = y = 0
            s = 1
            t = pos
            while s < n:
                rx = 1 & (t // 2)
                ry = 1 & (t ^ rx)
                if ry == 0:
                    if rx == 1:
                        x, y = s - 1 - x, s - 1 - y
                    x, y = y, x
                x += s * rx
                y += s * ry
                t //= 4
                s *= 2
            return z, x, y
        acc += count
    raise MapFormatError("tile id out of range")


def tile_id_for(z: int, x: int, y: int) -> int:
    acc = sum(1 << (2 * i) for i in range(z))
    n = 1 << z
    d = 0
    s = n // 2
    while s > 0:
        rx = 1 if (x & s) > 0 else 0
        ry = 1 if (y & s) > 0 else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s //= 2
    return acc + d


class PMTiles:
    """Read-only PMTiles v3 archive."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._f = open(self.path, "rb")
        raw = self._f.read(127)
        if len(raw) < 127 or raw[:7] != b"PMTiles" or raw[7] != 3:
            self._f.close()
            raise MapFormatError(f"{self.path.name} is not a PMTiles v3 archive")
        (self.root_off, self.root_len, self.meta_off, self.meta_len, self.leaf_off, self.leaf_len,
         self.data_off, self.data_len) = struct.unpack_from("<8Q", raw, 8)
        self.internal, self.tile_comp, self.tile_type, self.minzoom, self.maxzoom = struct.unpack_from("<5B", raw, 97)
        self.bounds = tuple(v / 1e7 for v in struct.unpack_from("<4i", raw, 102))

    def close(self) -> None:
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _read(self, offset: int, length: int) -> bytes:
        self._f.seek(offset)
        data = self._f.read(length)
        if len(data) != length:
            raise MapFormatError(f"{self.path.name} is truncated")
        return data

    def metadata(self) -> dict:
        if not self.meta_len:
            return {}
        try:
            return json.loads(_decompress(self._read(self.meta_off, self.meta_len), self.internal))
        except (ValueError, zlib.error):
            return {}

    @staticmethod
    def _entries(blob: bytes) -> List[Tuple[int, int, int, int]]:
        n, pos = _varint(blob, 0)
        if n > 10_000_000:
            raise MapFormatError("implausible directory size")
        ids, runs, lens, offs = [0] * n, [0] * n, [0] * n, [0] * n
        last = 0
        for i in range(n):
            v, pos = _varint(blob, pos)
            last += v
            ids[i] = last
        for i in range(n):
            runs[i], pos = _varint(blob, pos)
        for i in range(n):
            lens[i], pos = _varint(blob, pos)
        for i in range(n):
            v, pos = _varint(blob, pos)
            offs[i] = offs[i - 1] + lens[i - 1] if (v == 0 and i > 0) else v - 1
        return list(zip(ids, runs, lens, offs))

    def entries(self) -> Iterator[Tuple[int, int, int, int]]:
        """(tile_id, run_length, length, offset into tile data) for every tile run, in tile id order."""
        stack = [(self.root_off, self.root_len)]
        depth = 0
        while stack:
            off, length = stack.pop(0)
            depth += 1
            if depth > 200_000:
                raise MapFormatError("too many leaf directories")
            for tid, run, ln, o in self._entries(_decompress(self._read(off, length), self.internal)):
                if run == 0:
                    stack.append((self.leaf_off + o, ln))
                else:
                    yield tid, run, ln, o

    def tile_data(self, offset: int, length: int) -> bytes:
        return _decompress(self._read(self.data_off + offset, length), self.tile_comp)


# --------------------------------------------------------------------------- Mapbox Vector Tiles


def _fields(buf: bytes, start: int = 0, end: Optional[int] = None) -> Iterator[Tuple[int, int, object]]:
    """Protobuf fields: (field number, wire type, value). Length-delimited values are (start, end) slices."""
    pos = start
    end = len(buf) if end is None else end
    while pos < end:
        key, pos = _varint(buf, pos)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(buf, pos)
        elif wire == 2:
            length, pos = _varint(buf, pos)
            value = (pos, pos + length)
            pos += length
        elif wire == 5:
            value = buf[pos:pos + 4]
            pos += 4
        elif wire == 1:
            value = buf[pos:pos + 8]
            pos += 8
        else:
            raise MapFormatError(f"unsupported protobuf wire type {wire}")
        if pos > end:
            raise MapFormatError("truncated protobuf")
        yield field, wire, value


def _packed(buf: bytes, span: Tuple[int, int]) -> List[int]:
    out = []
    pos, end = span
    while pos < end:
        v, pos = _varint(buf, pos)
        out.append(v)
    return out


def _value(buf: bytes, span: Tuple[int, int]):
    for field, wire, v in _fields(buf, *span):
        if field == 1 and wire == 2:
            return buf[v[0]:v[1]].decode("utf-8", "replace")
        if field == 2 and wire == 5:
            return struct.unpack("<f", v)[0]
        if field == 3 and wire == 1:
            return struct.unpack("<d", v)[0]
        if field in (4, 5) and wire == 0:
            return v - (1 << 64) if field == 4 and v >= 1 << 63 else v
        if field == 6 and wire == 0:
            return (v >> 1) ^ -(v & 1)
        if field == 7 and wire == 0:
            return bool(v)
    return None


def _geometry_point(cmds: List[int], kind: int) -> Optional[Tuple[float, float]]:
    """A representative vertex: the point itself, the middle vertex of a line, the bbox centre of a polygon's outer ring."""
    x = y = 0
    pts: List[Tuple[int, int]] = []
    i, n = 0, len(cmds)
    rings = 0
    while i < n:
        cmd, count = cmds[i] & 7, cmds[i] >> 3
        i += 1
        if cmd == 1:
            rings += 1
            if kind == 3 and rings > 1:        # only the outer ring of the first polygon
                break
        if cmd in (1, 2):
            for _ in range(count):
                if i + 2 > n:
                    i = n
                    break
                dx, dy = cmds[i], cmds[i + 1]
                i += 2
                x += (dx >> 1) ^ -(dx & 1)
                y += (dy >> 1) ^ -(dy & 1)
                pts.append((x, y))
            if (kind == 1 and pts) or len(pts) > 4000:
                break
        # cmd 7 (ClosePath) takes no parameters
    if not pts:
        return None
    if kind == 3:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return pts[len(pts) // 2] if kind == 2 else pts[0]


def decode_layers(tile: bytes, wanted: Iterable[str]) -> Iterator[Tuple[str, dict, Optional[Tuple[float, float]], int, int]]:
    """Features of the wanted layers: (layer, properties, (x, y) in tile units, geometry type, extent)."""
    wanted = set(wanted)
    for field, wire, span in _fields(tile):
        if field != 3 or wire != 2:
            continue
        name = None
        extent = 4096
        keys: List[str] = []
        values: list = []
        features: List[Tuple[int, int]] = []
        for f, w, v in _fields(tile, *span):
            if f == 1 and w == 2:
                name = tile[v[0]:v[1]].decode("utf-8", "replace")
                if name not in wanted:
                    break
            elif f == 2 and w == 2:
                features.append(v)
            elif f == 3 and w == 2:
                keys.append(tile[v[0]:v[1]].decode("utf-8", "replace"))
            elif f == 4 and w == 2:
                values.append(v)
            elif f == 5 and w == 0:
                extent = v or 4096
        if name not in wanted:
            continue
        decoded: Dict[int, object] = {}
        for fspan in features:
            tags: List[int] = []
            geom: List[int] = []
            gtype = 0
            for f, w, v in _fields(tile, *fspan):
                if f == 2 and w == 2:
                    tags = _packed(tile, v)
                elif f == 3 and w == 0:
                    gtype = v
                elif f == 4 and w == 2:
                    geom = _packed(tile, v)
            props = {}
            for k in range(0, len(tags) - 1, 2):
                ki, vi = tags[k], tags[k + 1]
                if ki < len(keys) and vi < len(values):
                    if vi not in decoded:
                        decoded[vi] = _value(tile, values[vi])
                    props[keys[ki]] = decoded[vi]
            if "name" not in props and "name:en" not in props:
                continue
            yield name, props, _geometry_point(geom, gtype), gtype, extent


def tile_lonlat(z: int, x: int, y: int, px: float, py: float, extent: int) -> Tuple[float, float]:
    n = 1 << z
    lon = (x + px / extent) / n * 360.0 - 180.0
    merc = math.pi * (1 - 2 * (y + py / extent) / n)
    lat = math.degrees(math.atan(math.sinh(merc)))
    return lon, lat


# --------------------------------------------------------------------------- what to keep

PLACE_RANK = {"city": 95, "town": 85, "suburb": 70, "quarter": 60, "village": 65, "hamlet": 50, "neighbourhood": 45,
              "locality": 40, "isolated_dwelling": 20, "farm": 15, "country": 90, "region": 80, "state": 80}
POI_LABELS = {
    "hospital": "Hospital", "clinic": "Clinic", "doctors": "Doctor", "pharmacy": "Pharmacy", "dentist": "Dentist",
    "police": "Police station", "fire_station": "Fire station", "ambulance_station": "Ambulance station",
    "fuel": "Fuel", "charging_station": "EV charging", "drinking_water": "Drinking water", "water_point": "Water point",
    "toilets": "Toilets", "shelter": "Shelter", "camp_site": "Camp site", "caravan_site": "Caravan park",
    "alpine_hut": "Hut", "wilderness_hut": "Hut", "supermarket": "Supermarket", "convenience": "Convenience store",
    "hardware": "Hardware", "doityourself": "Hardware", "post_office": "Post office", "townhall": "Town hall",
    "school": "School", "university": "University", "college": "College", "library": "Library",
    "community_centre": "Community centre", "place_of_worship": "Place of worship", "aerodrome": "Airfield",
    "helipad": "Helipad", "station": "Station", "bus_stop": "Bus stop", "ferry_terminal": "Ferry terminal",
    "peak": "Peak", "volcano": "Volcano", "saddle": "Saddle", "spring": "Spring", "waterfall": "Waterfall",
    "cave_entrance": "Cave", "beach": "Beach", "park": "Park", "national_park": "National park",
    "nature_reserve": "Nature reserve", "protected_area": "Protected area", "forest": "Forest", "garden": "Garden",
    "cemetery": "Cemetery", "stadium": "Stadium", "marina": "Marina", "attraction": "Attraction",
    "museum": "Museum", "viewpoint": "Lookout", "picnic_site": "Picnic area", "information": "Information",
    "bank": "Bank", "atm": "ATM", "restaurant": "Restaurant", "cafe": "Cafe", "fast_food": "Fast food",
    "bar": "Bar", "pub": "Pub", "hotel": "Hotel", "motel": "Motel", "zoo": "Zoo", "golf_course": "Golf course",
    "military": "Military area", "lake": "Lake", "reservoir": "Reservoir", "river": "River", "stream": "Creek",
    "canal": "Channel", "water": "Water", "bay": "Bay", "strait": "Strait", "ocean": "Ocean", "sea": "Sea",
    "island": "Island", "islet": "Island", "cape": "Cape", "dam": "Dam", "weir": "Weir",
}
# Things a person in trouble looks for first; "nearby" searches offer these.
ESSENTIALS = {
    "hospital": ("hospital", "clinic", "doctors"), "pharmacy": ("pharmacy",),
    "police": ("police",), "fire": ("fire_station",), "ambulance": ("ambulance_station",),
    "water": ("drinking_water", "water_point", "spring"), "fuel": ("fuel",), "shelter": ("shelter", "alpine_hut", "wilderness_hut", "camp_site"),
    "toilets": ("toilets",), "food": ("supermarket", "convenience"), "hardware": ("hardware", "doityourself"),
}
ESSENTIAL_LABELS = {"hospital": "Hospital or clinic", "pharmacy": "Pharmacy", "police": "Police", "fire": "Fire station",
                    "ambulance": "Ambulance", "water": "Drinking water", "fuel": "Fuel", "shelter": "Shelter or camp",
                    "toilets": "Toilets", "food": "Food shop", "hardware": "Hardware"}
SKIP_POI = {"administrative", "industrial", "residential", "commercial", "construction", "brownfield", "greenfield",
            "retail", "platform", "landfill", "quarry", "railway", "farmland", "farmyard", "allotments", "unknown",
            "bus_stop", "stop", "parking", "bicycle_parking", "parking_space", "vending_machine", "waste_basket",
            "bench", "post_box", "recycling", "charging_point"}
ROAD_KINDS = {"highway": "Highway", "major_road": "Road", "medium_road": "Road", "minor_road": "Street", "path": "Track or path",
              "other": "Road"}
WATER_LINE = {"river": "River", "stream": "Creek", "canal": "Channel", "drain": "Drain", "ditch": "Drain"}


def _label(layer: str, props: dict) -> Tuple[str, str, int]:
    """(kind, display label, rank) for a feature, or ('', '', 0) to drop it."""
    kind = str(props.get("kind") or "")
    detail = str(props.get("kind_detail") or "")
    if layer == "places":
        k = detail or kind
        if k in ("country", "region", "state") or kind in ("country", "region"):
            return k or kind, {"country": "Country", "region": "State", "state": "State"}.get(k or kind, "Region"), PLACE_RANK.get(k, 80)
        rank = PLACE_RANK.get(k, 40)
        pop = props.get("population")
        if isinstance(pop, (int, float)) and pop > 0:
            rank += min(10, int(math.log10(pop + 1) * 2))
        return k or "locality", (k or "locality").replace("_", " ").capitalize(), rank
    if layer == "pois":
        k = detail if detail in POI_LABELS else kind
        if k in SKIP_POI:
            return "", "", 0
        if k in POI_LABELS:
            essential = any(k in v for v in ESSENTIALS.values())
            return k, POI_LABELS[k], 35 if essential else 25
        if not k:
            return "", "", 0
        return k, k.replace("_", " ").capitalize(), 18
    if layer == "roads":
        if kind in ("rail", "ferry", "aerialway"):
            return "", "", 0
        if kind == "path" or detail in ("footway", "cycleway", "track", "bridleway", "steps", "path"):
            return "track", "Track or path", 12
        return "road", ROAD_KINDS.get(kind, "Street"), 22
    if layer == "water":
        k = detail or kind
        if k in WATER_LINE:
            return k, WATER_LINE[k], 30
        if k in POI_LABELS:
            return k, POI_LABELS[k], 32
        return "water", "Water", 26
    if layer == "landuse":
        k = kind
        if k in ("national_park", "nature_reserve", "protected_area", "park", "forest", "cemetery", "golf_course",
                 "military", "garden", "zoo", "beach"):
            return k, POI_LABELS.get(k, k.replace("_", " ").capitalize()), 30 if k in ("national_park", "nature_reserve", "forest") else 24
        return "", "", 0
    if layer == "earth":
        k = kind
        if k in ("island", "islet", "cape"):
            return k, POI_LABELS[k], 28
        return "", "", 0
    return "", "", 0


LAYERS = ("places", "pois", "roads", "water", "landuse", "earth")
# How close two pieces of the same name and kind must be to count as one thing (degrees; 0.02 is about 2 km).
MERGE_CELL = {"road": 0.02, "track": 0.02, "river": 0.05, "stream": 0.03, "canal": 0.03, "water": 0.01}


def _name(props: dict) -> str:
    raw = props.get("name:en") or props.get("name") or ""
    name = re.sub(r"\s+", " ", str(raw)).strip()
    return name[:120]


def map_signature(maps: List[Path]) -> str:
    parts = []
    for m in sorted(maps):
        try:
            st = m.stat()
        except OSError:
            continue
        parts.append(f"{m.name}:{st.st_size}:{int(st.st_mtime)}")
    return f"v{INDEX_VERSION}|" + "|".join(parts)


def harvest(archive: PMTiles, progress: Optional[Callable[[int, int], None]] = None,
            stop: Optional[threading.Event] = None) -> Iterator[Tuple[str, str, str, int, float, float, str]]:
    """Named things in one map: (name, kind, label, rank, lat, lon, layer) at its most detailed zoom level."""
    if archive.tile_type != 1:
        return
    z_top = archive.maxzoom
    runs = [(tid, run, ln, off) for tid, run, ln, off in archive.entries()]
    tops = []
    for tid, run, ln, off in runs:
        z, x, y = zxy_from_tile_id(tid)
        if z == z_top:
            tops.append((tid, ln, off, z, x, y))
    # Low-zoom maps (world, country) only contribute places and big features; streets come from detailed maps.
    wanted = LAYERS if z_top >= 12 else ("places", "earth", "water")
    seen_content = set()
    total = len(tops)
    for done, (tid, ln, off, z, x, y) in enumerate(tops, 1):
        if stop is not None and stop.is_set():
            return
        if progress and (done % 500 == 0 or done == total):
            progress(done, total)
        if (off, ln) in seen_content:          # identical tiles (open ocean, empty farmland) hold the same features
            continue
        seen_content.add((off, ln))
        try:
            data = archive.tile_data(off, ln)
            for layer, props, pt, gtype, extent in decode_layers(data, wanted):
                if pt is None:
                    continue
                kind, label, rank = _label(layer, props)
                if not kind:
                    continue
                name = _name(props)
                if len(name) < 2:
                    continue
                px, py = pt
                if not (-extent * 0.1 <= px <= extent * 1.1 and -extent * 0.1 <= py <= extent * 1.1):
                    continue
                lon, lat = tile_lonlat(z, x, y, px, py, extent)
                yield name, kind, label, rank, lat, lon, layer
        except (MapFormatError, zlib.error, IndexError, struct.error, UnicodeDecodeError):
            continue                              # one damaged tile never stops the index


# --------------------------------------------------------------------------- the index

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS places(id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
  rank INTEGER NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, near TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS places_kind ON places(kind, lat, lon);
CREATE INDEX IF NOT EXISTS places_geo ON places(lat, lon);
CREATE VIRTUAL TABLE IF NOT EXISTS places_fts USING fts5(name, near, area, content='places', content_rowid='id',
  tokenize="unicode61 remove_diacritics 2", prefix='2 3 4');
"""


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    yv = math.sin(dl) * math.cos(p2)
    xv = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(yv, xv)) + 360) % 360


COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def compass(deg: float) -> str:
    return COMPASS[int((deg % 360) / 22.5 + 0.5) % 16]


def build_index(maps: List[Path], db_path: Path, progress: Optional[Callable[[dict], None]] = None,
                stop: Optional[threading.Event] = None) -> dict:
    """Read every map and write a fresh index next to db_path, then swap it in. Returns a summary."""
    started = time.monotonic()
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_name(db_path.name + ".building")
    for p in (tmp, Path(str(tmp) + "-journal"), Path(str(tmp) + "-wal")):
        p.unlink(missing_ok=True)
    # most detailed map first: its spelling and positions win when maps overlap
    ordered = []
    for m in maps:
        try:
            with PMTiles(m) as a:
                ordered.append((-a.maxzoom, str(m)))
        except (MapFormatError, OSError):
            continue
    ordered.sort()
    keep: Dict[Tuple[str, str, int, int], Tuple[str, str, str, int, float, float, str]] = {}
    for index, (_, m) in enumerate(ordered):
        with PMTiles(Path(m)) as archive:
            def tick(done, total, _i=index, _n=len(ordered), _name=Path(m).name):
                if progress:
                    progress({"map": _name, "done": done, "total": total,
                              "percent": round(100 * (_i + done / max(total, 1)) / _n, 1)})
            for name, kind, label, rank, lat, lon, layer in harvest(archive, tick, stop):
                cell = MERGE_CELL.get(kind, 0.003 if layer != "places" else 0.03)
                key = (name.casefold(), kind, int(math.floor(lat / cell)), int(math.floor(lon / cell)))
                if key not in keep:
                    keep[key] = (name, kind, label, rank, lat, lon, Path(m).name)
        if stop is not None and stop.is_set():
            raise InterruptedError("place index build stopped")
    rows = list(keep.values())
    # Where a thing is, in words people use: "Hargreaves Street, Ironbark, Bendigo"; "Long Gully, Bendigo".
    local_kinds = ("suburb", "town", "city", "village")
    area_kinds = ("city", "town")
    place_kinds = ("suburb", "village", "neighbourhood", "quarter", "hamlet", "locality", "isolated_dwelling", "farm")
    grids: Dict[str, Dict[Tuple[int, int], List[Tuple[float, float, str, int]]]] = {"local": {}, "area": {}}
    for name, kind, label, rank, lat, lon, src in rows:
        cell = (int(lat * 10 // 1), int(lon * 10 // 1))
        if kind in local_kinds:
            grids["local"].setdefault(cell, []).append((lat, lon, name, rank))
        if kind in area_kinds:
            grids["area"].setdefault((int(lat * 4 // 1), int(lon * 4 // 1)), []).append((lat, lon, name, rank))

    def closest(which: str, lat: float, lon: float, own: str, max_km: float) -> str:
        best = None
        scale = 10 if which == "local" else 4
        gy, gx = int(lat * scale // 1), int(lon * scale // 1)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for plat, plon, pname, prank in grids[which].get((gy + dy, gx + dx), ()):
                    if pname == own:
                        continue
                    km = haversine_km(lat, lon, plat, plon)
                    d = km - prank * 0.02          # prefer the bigger place at a similar range
                    if km <= max_km and (best is None or d < best[0]):
                        best = (d, pname)
        return best[1] if best else ""

    def where(name: str, kind: str, lat: float, lon: float) -> Tuple[str, str]:
        if kind in ("city", "country", "region", "state"):
            return "", ""
        area = closest("area", lat, lon, name, 30)
        if kind in place_kinds or kind == "town":
            return "", area
        near = closest("local", lat, lon, name, 12)
        return near, ("" if area == near else area)
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO places(name,kind,label,rank,lat,lon,near,area,source) VALUES(?,?,?,?,?,?,?,?,?)",
                        ((n, k, lab, r, round(la, 6), round(lo, 6), *where(n, k, la, lo), s)
                         for n, k, lab, r, la, lo, s in rows))
        con.execute("INSERT INTO places_fts(places_fts) VALUES('rebuild')")
        con.execute("INSERT OR REPLACE INTO meta VALUES('signature', ?)", (map_signature([Path(m) for _, m in ordered]),))
        con.execute("INSERT OR REPLACE INTO meta VALUES('built', ?)", (time.strftime("%Y-%m-%d %H:%M:%S"),))
        con.execute("INSERT OR REPLACE INTO meta VALUES('count', ?)", (str(len(rows)),))
        con.execute("INSERT OR REPLACE INTO meta VALUES('maps', ?)", (json.dumps([Path(m).name for _, m in ordered]),))
        con.commit()
    finally:
        con.close()
    # Windows refuses to replace a file another thread has open; searches hold the old index only briefly.
    for attempt in range(50):
        try:
            os.replace(tmp, db_path)
            break
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.2)
    return {"count": len(rows), "seconds": round(time.monotonic() - started, 1), "maps": [Path(m).name for _, m in ordered]}


COORD = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
DMS = re.compile(r"(\d{1,3})[°\s]+(\d{1,2})?['′\s]*(\d{1,2}(?:\.\d+)?)?[\"″\s]*([NSEW])", re.I)


def parse_coordinates(text: str) -> Optional[Tuple[float, float]]:
    """'-36.76, 144.28' or "36°45'30\"S 144°16'E" to (lat, lon); None when it is not a coordinate."""
    m = COORD.match(text)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
        return None
    parts = DMS.findall(text)
    if len(parts) == 2:
        vals = {}
        for deg, mins, secs, hemi in parts:
            v = int(deg) + int(mins or 0) / 60 + float(secs or 0) / 3600
            hemi = hemi.upper()
            if hemi in "SW":
                v = -v
            vals["lat" if hemi in "NS" else "lon"] = v
        if "lat" in vals and "lon" in vals and -90 <= vals["lat"] <= 90 and -180 <= vals["lon"] <= 180:
            return vals["lat"], vals["lon"]
    return None


ABBREV = {"st": "street", "rd": "road", "ave": "avenue", "av": "avenue", "hwy": "highway", "ct": "court", "cr": "crescent",
          "cres": "crescent", "dr": "drive", "pl": "place", "pde": "parade", "tce": "terrace", "ln": "lane", "gr": "grove",
          "cl": "close", "bvd": "boulevard", "blvd": "boulevard", "fwy": "freeway", "mt": "mount", "nth": "north",
          "sth": "south", "lk": "lake", "ck": "creek", "cct": "circuit", "esp": "esplanade", "sq": "square"}


def fts_query(text: str) -> str:
    words = re.findall(r"[\w']+", text.casefold())
    terms = []
    for i, w in enumerate(words[:8]):
        w = w.replace("'", "")
        if not w:
            continue
        full = ABBREV.get(w)
        last = i == len(words) - 1
        if full:
            terms.append(f'("{w}" OR "{full}")' if not last else f'("{w}"* OR "{full}"*)')
        else:
            terms.append(f'"{w}"*' if last or len(w) < 4 else f'"{w}"')
    return " AND ".join(terms)


class Places:
    """The app's view of the index: background build, search, nearest essentials."""

    def __init__(self, db_path: Path, maps_finder: Callable[[], List[Path]]):
        self.db_path = Path(db_path)
        self.maps_finder = maps_finder
        self.lock = threading.Lock()
        self.state = {"state": "idle"}
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()

    # ---- index lifecycle
    def _meta(self) -> dict:
        if not self.db_path.is_file():
            return {}
        try:
            con = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            try:
                return dict(con.execute("SELECT key, value FROM meta").fetchall())
            finally:
                con.close()
        except sqlite3.Error:
            return {}

    def status(self) -> dict:
        with self.lock:
            st = dict(self.state)
        meta = self._meta()
        if meta:
            st.update(ready=True, count=int(meta.get("count", 0)), built=meta.get("built", ""),
                      maps=json.loads(meta.get("maps", "[]")))
            maps = self.maps_finder()
            st["stale"] = bool(maps) and meta.get("signature") != map_signature(maps)
        else:
            st.update(ready=False, count=0)
        return st

    def ensure(self) -> dict:
        """Start a background build when the maps changed (or there is no index yet). Cheap to call often."""
        maps = self.maps_finder()
        if not maps:
            return self.status()
        meta = self._meta()
        if meta.get("signature") == map_signature(maps):
            return self.status()
        with self.lock:
            if self.thread and self.thread.is_alive():
                return dict(self.state)
            self.state = {"state": "building", "percent": 0.0}
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._build, args=(maps,), name="places-index", daemon=True)
            self.thread.start()
        return self.status()

    def _build(self, maps: List[Path]) -> None:
        def progress(p):
            with self.lock:
                self.state = {"state": "building", "percent": p["percent"], "map": p["map"]}
        try:
            summary = build_index(maps, self.db_path, progress, self.stop_event)
            with self.lock:
                self.state = {"state": "ready", "seconds": summary["seconds"]}
        except InterruptedError:
            with self.lock:
                self.state = {"state": "idle"}
        except Exception as error:   # noqa: BLE001 - reported to the page, never crashes the app
            with self.lock:
                self.state = {"state": "error", "error": f"{type(error).__name__}: {error}"[:300]}

    def close(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    # ---- queries
    def _connect(self) -> Optional[sqlite3.Connection]:
        """The index, or None while there is none in this version's format (an older one is being rebuilt)."""
        if not self.db_path.is_file():
            return None
        con = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT value FROM meta WHERE key='signature'").fetchone()
        except sqlite3.Error:
            row = None
        if not row or not str(row[0]).startswith(f"v{INDEX_VERSION}|"):
            con.close()
            return None
        con.row_factory = sqlite3.Row
        return con

    @staticmethod
    def _row(r: sqlite3.Row, lat: Optional[float], lon: Optional[float]) -> dict:
        out = {"name": r["name"], "kind": r["kind"], "label": r["label"], "lat": r["lat"], "lon": r["lon"], "near": r["near"],
               "area": r["area"]}
        if lat is not None and lon is not None:
            out["distance_km"] = round(haversine_km(lat, lon, r["lat"], r["lon"]), 2)
            out["bearing"] = compass(bearing_deg(lat, lon, r["lat"], r["lon"]))
        return out

    def search(self, text: str, lat: Optional[float] = None, lon: Optional[float] = None, limit: int = 12) -> dict:
        text = (text or "").strip()[:120]
        limit = max(1, min(int(limit), MAX_RESULTS))
        if not text:
            return {"query": text, "results": []}
        coord = parse_coordinates(text)
        if coord:
            return {"query": text, "coordinates": {"lat": coord[0], "lon": coord[1]}, "results": []}
        con = self._connect()
        if con is None:
            return {"query": text, "results": [], "index": self.status()}
        q = fts_query(text)
        if not q:
            return {"query": text, "results": []}
        try:
            rows = con.execute(
                "SELECT p.*, bm25(places_fts, 4.0, 1.0, 1.0) AS score FROM places_fts JOIN places p ON p.id = places_fts.rowid "
                "WHERE places_fts MATCH ? ORDER BY score LIMIT 400", (q,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        finally:
            con.close()
        needle = text.casefold()

        def score(r):
            s = -float(r["score"]) * 2 + r["rank"] / 10
            name = r["name"].casefold()
            if name == needle:
                s += 12
            elif name.startswith(needle):
                s += 6
            if lat is not None and lon is not None:
                s -= min(math.log1p(haversine_km(lat, lon, r["lat"], r["lon"])) * 1.6, 14)
            return s
        ranked = sorted(rows, key=score, reverse=True)
        out, shown = [], set()
        for r in ranked:
            key = (r["name"].casefold(), r["label"], r["near"], r["area"])
            if key in shown:
                continue
            shown.add(key)
            out.append(self._row(r, lat, lon))
            if len(out) >= limit:
                break
        return {"query": text, "results": out}

    def nearest(self, what: str, lat: float, lon: float, limit: int = 6) -> dict:
        kinds = ESSENTIALS.get(what)
        if not kinds:
            raise ValueError(f"unknown kind of place: {what}")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("latitude or longitude out of range")
        con = self._connect()
        if con is None:
            return {"what": what, "label": ESSENTIAL_LABELS[what], "results": [], "index": self.status()}
        try:
            found: List[sqlite3.Row] = []
            for radius in (0.05, 0.15, 0.5, 1.5, 5.0):
                marks = ",".join("?" * len(kinds))
                found = con.execute(
                    f"SELECT * FROM places WHERE kind IN ({marks}) AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                    (*kinds, lat - radius, lat + radius, lon - radius * 1.3, lon + radius * 1.3)).fetchall()
                if len(found) >= limit:
                    break
        finally:
            con.close()
        def weighted(r):
            # In an emergency the hospital matters more than the nearer specialist rooms: hospitals and anything
            # named an emergency department count as a third of their distance, doctors' rooms a little more.
            km = haversine_km(lat, lon, r["lat"], r["lon"])
            if what == "hospital":
                if r["kind"] == "hospital" or re.search(r"\bemergency\b", r["name"], re.I):
                    return km * 0.35
                if r["kind"] == "doctors":
                    return km * 1.2
            return km
        found = sorted(found, key=weighted)[:max(1, min(limit, MAX_RESULTS))]
        return {"what": what, "label": ESSENTIAL_LABELS[what], "results": [self._row(r, lat, lon) for r in found]}


def _vault_maps(vault: Path) -> List[Path]:
    return sorted(p for p in (Path(vault) / "maps").glob("*.pmtiles") if p.is_file())


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("vault")
    b.add_argument("--db", default="places.sqlite3")
    s = sub.add_parser("search")
    s.add_argument("text")
    s.add_argument("--db", default="places.sqlite3")
    s.add_argument("--near")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        maps = _vault_maps(Path(args.vault))
        if not maps:
            print("no .pmtiles maps in", Path(args.vault) / "maps", file=sys.stderr)
            return 1
        last = [0.0]

        def show(p):
            if p["percent"] - last[0] >= 5 or p["percent"] >= 100:
                last[0] = p["percent"]
                print(f"  {p['percent']:5.1f}%  {p['map']}", flush=True)
        print(json.dumps(build_index(maps, Path(args.db), show)))
        return 0
    lat = lon = None
    if args.near:
        lat, lon = (float(v) for v in args.near.split(","))
    print(json.dumps(Places(Path(args.db), lambda: []).search(args.text, lat, lon), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
