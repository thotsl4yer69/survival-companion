#!/usr/bin/env python3
"""ARMORY - the BLACKBOX survival 3D-print library: render, check, preview, pre-slice, publish.

    python armory/build.py check                          render every part at default/min/max and check the meshes
    python armory/build.py build --vault E:\\BLACKBOX      STL + preview + G-code for both printers, into the Vault
    python armory/build.py build --out build/armory --no-slice
    python armory/build.py render funnel -D top_d=140 -o funnel.stl
    python armory/build.py render funnel -D top_d=140 --printer ad5m -o funnel.gcode
    python armory/build.py profiles --orca-src OrcaSlicer   re-vendor printer profiles from an OrcaSlicer checkout

Parts are parametric OpenSCAD files described by armory/parts/<id>/part.json. G-code is produced by the
OrcaSlicer CLI with the vendored, flattened system profiles of the owner's printers (armory/profiles), so any
installed OrcaSlicer 2.x works. Python 3.9+ standard library; OpenSCAD and OrcaSlicer are external programs
(set OPENSCAD / ORCA_SLICER if they are not on PATH or in their default install folders).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
PARTS = HERE / "parts"
PROFILES = HERE / "profiles"
VERSION = "0.5.1"
ARMORY_ITEM = "armory-parts"
VAULT_BASE = "armory/parts"
PART_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
PARAM_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,31}$")
MATERIALS = ("pla", "petg")
RENDER_TIMEOUT = 300
SLICE_TIMEOUT = 600

Triangle = Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]


class ArmoryError(Exception):
    pass


class ToolMissing(ArmoryError):
    pass


# --------------------------------------------------------------------------- parts

def load_printers() -> Dict[str, dict]:
    return json.loads((PROFILES / "printers.json").read_text(encoding="utf-8"))


def load_parts(root: Path = PARTS) -> Dict[str, dict]:
    parts: Dict[str, dict] = {}
    for spec_path in sorted(root.glob("*/part.json")):
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        problems = validate_spec(spec, spec_path.parent)
        if problems:
            raise ArmoryError(f"{spec_path}: " + "; ".join(problems))
        spec["_dir"] = spec_path.parent
        spec["_scad"] = (spec_path.parent / spec["scad"]).resolve()
        parts[spec["id"]] = spec
    return parts


def validate_spec(spec: dict, folder: Path) -> List[str]:
    problems = []
    if not PART_ID.match(str(spec.get("id", ""))) or spec.get("id") != folder.name:
        problems.append("id must match the folder name (a-z, 0-9, -)")
    for key in ("title", "category", "description", "scad", "licence", "author", "version"):
        if not isinstance(spec.get(key), str) or not spec.get(key):
            problems.append(f"missing {key}")
    if isinstance(spec.get("scad"), str) and not (folder / spec["scad"]).is_file():
        problems.append(f"scad file not found: {spec['scad']}")
    if spec.get("print", {}).get("material", "").lower() not in MATERIALS:
        problems.append(f"print.material must be one of {MATERIALS}")
    for name, p in (spec.get("params") or {}).items():
        if not PARAM_NAME.match(name):
            problems.append(f"bad parameter name {name!r}")
            continue
        try:
            lo, hi, default = float(p["min"]), float(p["max"]), float(p["default"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"parameter {name} needs numeric min, max and default")
            continue
        if not lo <= default <= hi:
            problems.append(f"parameter {name}: default outside min..max")
    for v in spec.get("variants") or []:
        if not PART_ID.match(str(v.get("id", ""))) or not isinstance(v.get("defines"), dict):
            problems.append("variants need an id and a defines object")
    return problems


def check_params(spec: dict, values: dict) -> Dict[str, float]:
    """Validated numeric parameters: unknown names, non-numbers and out-of-range values are refused."""
    if not isinstance(values, dict):
        raise ArmoryError("parameters must be an object")
    declared = spec.get("params") or {}
    out: Dict[str, float] = {}
    for name, raw in values.items():
        if name not in declared:
            raise ArmoryError(f"{spec['id']} has no parameter {name!r}")
        if isinstance(raw, bool):
            raise ArmoryError(f"{name} must be a number")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ArmoryError(f"{name} must be a number") from None
        p = declared[name]
        if not math.isfinite(value) or not float(p["min"]) <= value <= float(p["max"]):
            raise ArmoryError(f"{name} must be between {p['min']} and {p['max']} {p.get('unit', '')}".rstrip())
        out[name] = value
    return out


def variants(spec: dict) -> List[dict]:
    return spec.get("variants") or [{"id": "", "defines": {}}]


def output_name(spec: dict, variant: str) -> str:
    return spec["id"] + (f"-{variant}" if variant else "")


# --------------------------------------------------------------------------- external tools

def _first_existing(candidates: Sequence[Optional[str]]) -> Optional[str]:
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def find_openscad() -> Optional[str]:
    if os.environ.get("OPENSCAD"):
        return os.environ["OPENSCAD"] if Path(os.environ["OPENSCAD"]).is_file() else None
    return shutil.which("openscad") or _first_existing([
        r"C:\Program Files\OpenSCAD\openscad.exe", r"C:\Program Files (x86)\OpenSCAD\openscad.exe",
        "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"])


def find_orca() -> Optional[str]:
    if os.environ.get("ORCA_SLICER"):
        return os.environ["ORCA_SLICER"] if Path(os.environ["ORCA_SLICER"]).is_file() else None
    return shutil.which("orca-slicer") or shutil.which("OrcaSlicer") or _first_existing([
        r"C:\Program Files\OrcaSlicer\orca-slicer.exe", r"C:\Program Files\OrcaSlicer\OrcaSlicer.exe",
        "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"])


def _run(argv: List[str], timeout: int, what: str, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    kwargs = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        return subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout,
                              cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL, **kwargs)
    except subprocess.TimeoutExpired:
        raise ArmoryError(f"{what} took longer than {timeout} s") from None
    except OSError as err:
        raise ToolMissing(f"cannot run {what}: {err}") from None


def scad_value(value) -> str:
    if isinstance(value, str):
        if not re.fullmatch(r"[A-Za-z0-9_ -]{0,40}", value):
            raise ArmoryError("variant text values must be plain words")
        return '"' + value + '"'
    number = float(value)
    return repr(int(number)) if number.is_integer() else repr(number)


def render(spec: dict, params: Dict[str, float], out_stl: Path, *, variant: str = "",
           openscad: Optional[str] = None, timeout: int = RENDER_TIMEOUT) -> dict:
    """Render one part with OpenSCAD and check the mesh. Returns the mesh report."""
    tool = openscad or find_openscad()
    if not tool:
        raise ToolMissing("OpenSCAD is not installed (https://openscad.org); set OPENSCAD to its path")
    defines = dict(next((v["defines"] for v in variants(spec) if v["id"] == variant), {}))
    defines.update(params)
    out_stl.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_stl.with_name(out_stl.name + ".tmp.stl")
    argv = [tool, "-o", str(tmp), "--export-format", "binstl"]
    for key, value in defines.items():
        argv += ["-D", f"{key}={scad_value(value)}"]
    argv.append(str(spec["_scad"]))
    started = time.monotonic()
    result = _run(argv, timeout, "OpenSCAD", cwd=spec["_scad"].parent)
    if result.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 84:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise ArmoryError(f"OpenSCAD failed for {spec['id']}: {(result.stderr or result.stdout).strip()[-400:]}")
    warnings = [line for line in (result.stderr or "").splitlines() if "WARNING" in line.upper()]
    report = mesh_report(read_stl(tmp))
    report["render_seconds"] = round(time.monotonic() - started, 2)
    report["warnings"] = warnings[:10]
    if not report["closed"] or not report["oriented"] or report["volume_mm3"] <= 0:
        tmp.unlink()
        raise ArmoryError(f"{spec['id']} mesh is not a closed solid: {report['open_edges']} open edge(s), "
                          f"{report['nonmanifold_edges']} non-manifold edge(s), volume {report['volume_mm3']}")
    os.replace(tmp, out_stl)
    return report


# --------------------------------------------------------------------------- meshes

def read_stl(path: Path) -> List[Triangle]:
    data = Path(path).read_bytes()
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if 84 + count * 50 == len(data):
            tris = []
            for i in range(count):
                v = struct.unpack_from("<12f", data, 84 + i * 50)
                tris.append(((v[3], v[4], v[5]), (v[6], v[7], v[8]), (v[9], v[10], v[11])))
            return tris
    text = data.decode("ascii", errors="replace")
    if not text.lstrip().startswith("solid"):
        raise ArmoryError(f"{Path(path).name} is not an STL file")
    verts = [tuple(float(x) for x in m) for m in re.findall(
        r"vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", text)]
    if len(verts) % 3:
        raise ArmoryError(f"{Path(path).name}: truncated ASCII STL")
    return [(verts[i], verts[i + 1], verts[i + 2]) for i in range(0, len(verts), 3)]


def mesh_report(tris: List[Triangle]) -> dict:
    """Watertight (every edge shared by exactly two faces), consistently oriented, positive volume, bounding box."""
    if not tris:
        return {"triangles": 0, "closed": False, "oriented": False, "open_edges": 0, "nonmanifold_edges": 0,
                "volume_mm3": 0.0, "bbox_mm": [0, 0, 0], "min_mm": [0, 0, 0]}

    def key(p):
        return (round(p[0], 4), round(p[1], 4), round(p[2], 4))
    directed: Dict[tuple, int] = {}
    volume = 0.0
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    degenerate = 0
    for a, b, c in tris:
        ka, kb, kc = key(a), key(b), key(c)
        if ka == kb or kb == kc or ka == kc:
            degenerate += 1
            continue
        for e in ((ka, kb), (kb, kc), (kc, ka)):
            directed[e] = directed.get(e, 0) + 1
        volume += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                   + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        for p in (a, b, c):
            for i in range(3):
                lo[i] = min(lo[i], p[i])
                hi[i] = max(hi[i], p[i])
    open_edges = nonmanifold = misoriented = 0
    for (u, v), n in directed.items():
        back = directed.get((v, u), 0)
        if n > 1:
            misoriented += 1
        if back == 0:
            open_edges += 1
        elif n + back > 2:
            nonmanifold += 1
    return {"triangles": len(tris), "degenerate": degenerate, "closed": open_edges == 0 and nonmanifold == 0,
            "oriented": misoriented == 0, "open_edges": open_edges, "nonmanifold_edges": nonmanifold,
            "volume_mm3": round(volume, 1), "bbox_mm": [round(hi[i] - lo[i], 2) for i in range(3)],
            "min_mm": [round(x, 2) for x in lo]}


def fits(report: dict, printer: dict) -> bool:
    return all(report["bbox_mm"][i] <= printer["bed_mm"][i] - (2 if i < 2 else 0) for i in range(3))


def preview_png(tris: List[Triangle], out: Path, size: Tuple[int, int] = (480, 360)) -> None:
    """Shaded isometric preview in pure Python (no OpenGL needed), written as an RGBA PNG.

    Rendered at twice the size and averaged down (anti-aliasing), lit by a key and a fill light, with dark
    outlines where depth jumps (silhouettes) or the surface folds (creases), so small features read clearly.
    """
    ss = 2
    w, h = size[0] * ss, size[1] * ss
    az, el = math.radians(-45), math.radians(32)
    ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)

    def view(p):
        x, y, z = p
        x1, y1 = x * ca - y * sa, x * sa + y * ca            # turn around Z
        return (x1, y1 * se + z * ce, -y1 * ce + z * se)     # tilt: screen x, screen y (up), depth (towards viewer)
    vt = [tuple(view(p) for p in t) for t in tris]
    xs = [p[0] for t in vt for p in t]
    ys = [p[1] for t in vt for p in t]
    if not xs:
        raise ArmoryError("empty mesh")
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    scale = 0.88 * min(w / max(span_x, 1e-6), h / max(span_y, 1e-6))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    n = w * h
    zbuf = [-math.inf] * n
    shade_buf = [0.0] * n
    nrm = [None] * n
    key, fill = (0.42, 0.62, 0.66), (-0.7, 0.15, 0.7)
    for t in vt:
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = t
        ux, uy, uz = x1 - x0, y1 - y0, z1 - z0
        vx, vy, vz = x2 - x0, y2 - y0, z2 - z0
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        norm = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        if nz <= 0:
            continue                                         # facing away
        nx, ny, nz = nx / norm, ny / norm, nz / norm
        shade = 0.30 + 0.58 * max(0.0, nx * key[0] + ny * key[1] + nz * key[2]) + 0.22 * max(0.0, nx * fill[0] + ny * fill[1] + nz * fill[2])
        normal = (nx, ny, nz)
        px = [((x - cx) * scale + w / 2, h / 2 - (y - cy) * scale) for x, y, _ in t]
        zs = (z0, z1, z2)
        minx, maxx = max(int(min(p[0] for p in px)), 0), min(int(max(p[0] for p in px)) + 1, w - 1)
        miny, maxy = max(int(min(p[1] for p in px)), 0), min(int(max(p[1] for p in px)) + 1, h - 1)
        (ax, ay), (bx, by), (qx, qy) = px
        area = (bx - ax) * (qy - ay) - (by - ay) * (qx - ax)
        if abs(area) < 1e-9:
            continue
        for py in range(miny, maxy + 1):
            sy = py + 0.5
            row = py * w
            for pxl in range(minx, maxx + 1):
                sx = pxl + 0.5
                w0 = ((bx - sx) * (qy - sy) - (by - sy) * (qx - sx)) / area
                w1 = ((qx - sx) * (ay - sy) - (qy - sy) * (ax - sx)) / area
                w2 = 1.0 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * zs[0] + w1 * zs[1] + w2 * zs[2]
                i = row + pxl
                if z > zbuf[i]:
                    zbuf[i] = z
                    shade_buf[i] = shade
                    nrm[i] = normal
    # outlines: a jump in depth (silhouette, overlap) or a fold of more than ~35 degrees
    step = 2.2 / scale                                       # about two pixels of depth, in model units
    edge = bytearray(n)
    for py in range(1, h - 1):
        row = py * w
        for pxl in range(1, w - 1):
            i = row + pxl
            zi = zbuf[i]
            if zi == -math.inf:
                continue
            ni = nrm[i]
            for j in (i - 1, i + 1, i - w, i + w):
                zj = zbuf[j]
                if zj == -math.inf or abs(zj - zi) > step * 4:
                    edge[i] = 1
                    break
                nj = nrm[j]
                if ni[0] * nj[0] + ni[1] * nj[1] + ni[2] * nj[2] < 0.82:
                    edge[i] = 1
                    break
    base, ink = (222, 214, 196), (38, 46, 42)
    W, H = size
    rgba = bytearray(W * H * 4)
    for oy in range(H):
        for ox in range(W):
            r = g = b = a = 0.0
            for dy in range(ss):
                row = (oy * ss + dy) * w
                for dx in range(ss):
                    i = row + ox * ss + dx
                    if zbuf[i] == -math.inf:
                        continue
                    if edge[i]:
                        c = ink
                    else:
                        sh = shade_buf[i]
                        c = (base[0] * sh, base[1] * sh, base[2] * sh)
                    r += c[0]
                    g += c[1]
                    b += c[2]
                    a += 1
            if a:
                o = (oy * W + ox) * 4
                rgba[o] = min(255, int(r / a))
                rgba[o + 1] = min(255, int(g / a))
                rgba[o + 2] = min(255, int(b / a))
                rgba[o + 3] = int(255 * a / (ss * ss))
    w, h = W, H
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)


# --------------------------------------------------------------------------- bundled previews

PREVIEWS = HERE / "previews"
PREVIEW_NAME = re.compile(r"^[a-z0-9-]+(--[a-z0-9-]+)?\.png$")


def part_sources(spec: dict) -> List[Path]:
    """Every file a part's shape depends on: its folder, plus files its SCAD pulls in with use/include."""
    folder = spec["_scad"].parent
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in (".json", ".scad"))
    for m in re.finditer(r"(?:use|include)\s*<([^>]+)>", spec["_scad"].read_text(encoding="utf-8")):
        target = (folder / m.group(1)).resolve()
        if target.is_file():
            files.append(target)
    return files


def source_digest(spec: dict) -> str:
    h = hashlib.sha256()
    for f in part_sources(spec):
        h.update(f.name.encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def preview_name(spec: dict, variant: str) -> str:
    return f"{spec['id']}--{variant}.png" if variant else f"{spec['id']}.png"


def bundle_previews(part_ids: Optional[List[str]] = None, out: Path = PREVIEWS, log=print) -> dict:
    """Render every part (and piece) at its default size into out/ and record what each image was made from,
    so the page shows every part before the Vault build and a test notices a stale image."""
    parts = load_parts()
    index_path = out / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    chosen = part_ids or sorted(parts)
    out.mkdir(parents=True, exist_ok=True)
    for pid in chosen:
        spec = parts[pid]
        defaults = {k: float(v["default"]) for k, v in (spec.get("params") or {}).items()}
        entry = {"source": source_digest(spec), "pieces": {}}
        for variant in variants(spec):
            with tempfile.TemporaryDirectory(prefix="armory-preview-") as tmp:
                stl = Path(tmp) / "x.stl"
                rep = render(spec, defaults, stl, variant=variant["id"])
                name = preview_name(spec, variant["id"])
                preview_png(read_stl(stl), out / name)
            entry["pieces"][variant["id"]] = {"png": name, "bbox_mm": rep["bbox_mm"],
                                              "volume_cm3": round(rep["volume_mm3"] / 1000, 1)}
            log(f"  {name}: {rep['bbox_mm']} mm")
        index[pid] = entry
    for stale in [k for k in index if k not in parts]:
        del index[stale]
    # bytes, not text: Windows text mode would write CRLF, and SHA256SUMS hashes the LF file git stores
    index_path.write_bytes((json.dumps(index, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    keep = {piece["png"] for e in index.values() for piece in e["pieces"].values()}
    for png in out.glob("*.png"):
        if png.name not in keep:
            png.unlink()
    return index


def bundled_previews() -> dict:
    try:
        return json.loads((PREVIEWS / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def preview_bytes(spec: dict, params: Dict[str, float], variant: str = "", timeout: int = 120) -> Tuple[bytes, dict]:
    """A PNG of a part at the given parameters (for the Customise panel)."""
    with tempfile.TemporaryDirectory(prefix="armory-live-") as tmp:
        stl = Path(tmp) / "x.stl"
        rep = render(spec, params, stl, variant=variant, timeout=timeout)
        png = Path(tmp) / "x.png"
        preview_png(read_stl(stl), png)
        return png.read_bytes(), rep


# --------------------------------------------------------------------------- slicing

# OrcaSlicer before 2.5 has no --export-statistics (2.3.1: "Invalid option --export-statistics"); the same
# figures are in the G-code comments. Remembered per slicer path so it is only tried once.
_NO_STATISTICS_FLAG: set = set()
_GCODE_STATS = {
    "time": re.compile(r"^; estimated printing time \(normal mode\) = (.+)$", re.M),
    "weight": re.compile(r"^; total filament used \[g\] = ([\d.]+)|^; filament used \[g\] = ([\d.,\s]+)$", re.M),
    "length": re.compile(r"^; filament used \[mm\] = ([\d.,\s]+)$", re.M),
    "layers": re.compile(r"^; total layers count = (\d+)|^; total layer number: (\d+)", re.M),
}


def duration_s(text: str) -> float:
    """'1d 2h 26m 21s' (any subset) -> seconds."""
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text)
    if not parts:
        raise ValueError(f"no duration in {text!r}")
    return sum(float(n) * units[u] for n, u in parts)


def gcode_stats(gcode_text: str) -> dict:
    """Print time, filament weight/length and layers from OrcaSlicer's G-code comments."""
    out: dict = {}
    m = _GCODE_STATS["time"].search(gcode_text)
    if m:
        out["time"] = duration_s(m.group(1))
    m = _GCODE_STATS["weight"].search(gcode_text)
    if m:
        out["weight"] = float(m.group(1)) if m.group(1) is not None else \
            sum(float(x) for x in re.split(r"[,\s]+", m.group(2).strip()) if x)
    m = _GCODE_STATS["length"].search(gcode_text)
    if m:
        out["filaments"] = [{"length": float(x)} for x in re.split(r"[,\s]+", m.group(1).strip()) if x]
    m = _GCODE_STATS["layers"].search(gcode_text)
    if m:
        out["layer_count"] = int(m.group(1) or m.group(2))
    return out


def slice_stl(stl: Path, printer: str, material: str, out_gcode: Path, *, orca: Optional[str] = None,
              timeout: int = SLICE_TIMEOUT) -> dict:
    """Slice with OrcaSlicer using the vendored profiles. Returns print time, filament use and the G-code path."""
    tool = orca or find_orca()
    if not tool:
        raise ToolMissing("OrcaSlicer is not installed (https://github.com/OrcaSlicer/OrcaSlicer); "
                          "set ORCA_SLICER to its path")
    printers = load_printers()
    if printer not in printers:
        raise ArmoryError(f"unknown printer {printer!r} (choose from {', '.join(printers)})")
    if material not in MATERIALS:
        raise ArmoryError(f"unknown material {material!r}")
    folder = PROFILES / printer
    with tempfile.TemporaryDirectory(prefix="armory-slice-") as tmp:
        argv = [tool, "--load-settings", f"{folder / 'machine.json'};{folder / 'process.json'}",
                "--load-filaments", str(folder / f"filament-{material}.json"), "--arrange", "1", "--orient", "0",
                "--slice", "0", "--export-statistics", "--outputdir", tmp, str(stl)]
        if tool in _NO_STATISTICS_FLAG:
            argv.remove("--export-statistics")
        result = _run(argv, timeout, "OrcaSlicer")
        if result.returncode != 0 and "--export-statistics" in argv and \
                "export-statistics" in (result.stderr or "") + (result.stdout or ""):
            _NO_STATISTICS_FLAG.add(tool)
            argv.remove("--export-statistics")
            result = _run(argv, timeout, "OrcaSlicer")
        gcode = Path(tmp) / "plate_1.gcode"
        status = {}
        with contextlib.suppress(OSError, ValueError):
            status = json.loads((Path(tmp) / "result.json").read_text(encoding="utf-8"))
        if result.returncode != 0 or not gcode.is_file():
            reason = status.get("error_string") or (result.stderr or result.stdout).strip()[-300:]
            raise ArmoryError(f"OrcaSlicer could not slice {stl.name} for {printer}: {reason}")
        stats = {}
        with contextlib.suppress(OSError, ValueError, KeyError):
            stats = json.loads((Path(tmp) / "plate_1.statistics.json").read_text(encoding="utf-8"))["summary"]
        out_gcode.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(gcode, out_gcode)
    text = out_gcode.read_text(errors="replace")
    head = text[-40000:]
    if not stats.get("time"):
        with contextlib.suppress(ValueError):
            stats = {**gcode_stats(text[:60000] + "\n" + text[-600000:]), **{k: v for k, v in stats.items() if v}}
    model = re.search(r"^; printer_model = (.+)$", head, re.M)
    return {"printer": printer, "material": material, "gcode": out_gcode.name,
            "time_s": round(float(stats.get("time", 0)), 1), "weight_g": round(float(stats.get("weight", 0)), 2),
            "filament_mm": round(sum(float(f.get("length", 0)) for f in stats.get("filaments", [])), 1),
            "layers": stats.get("layer_count"), "printer_model": model.group(1).strip() if model else "",
            "warnings": status.get("warnings", [])}


# --------------------------------------------------------------------------- build + publish

def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build(out: Path, *, part_ids: Optional[List[str]] = None, slice_parts: bool = True,
          printers: Optional[List[str]] = None, log=print, progress=None) -> dict:
    """Render, check, preview and (optionally) slice every part into `out`. Writes manifest.json and LEDGER.tsv."""
    parts = load_parts()
    chosen = part_ids or sorted(parts)
    unknown = [p for p in chosen if p not in parts]
    if unknown:
        raise ArmoryError(f"unknown part(s): {', '.join(unknown)}")
    printer_info = load_printers()
    printers = printers or list(printer_info)
    openscad = find_openscad()
    if not openscad:
        raise ToolMissing("OpenSCAD is not installed (https://openscad.org); set OPENSCAD to its path")
    orca = find_orca() if slice_parts else None
    if slice_parts and not orca:
        log("OrcaSlicer not found: building STL files and previews only (set ORCA_SLICER to pre-slice)")
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"version": VERSION, "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "printers": {k: {"title": v["title"], "bed_mm": v["bed_mm"]} for k, v in printer_info.items()
                             if k in printers}, "parts": []}
    ledger = ["part\tfile\tsha256\tlicence\tcommercial\tauthor\tversion\tsource_sha256\n"]
    for number, pid in enumerate(chosen):
        if progress:
            progress({"done": number, "total": len(chosen), "part": pid, "title": parts[pid]["title"],
                      "slicing": bool(orca)})
        spec = parts[pid]
        folder = out / pid
        folder.mkdir(parents=True, exist_ok=True)
        material = spec["print"]["material"].lower()
        defaults = {k: float(v["default"]) for k, v in (spec.get("params") or {}).items()}
        entry = {k: spec[k] for k in ("id", "title", "category", "description", "licence", "commercial", "author",
                                      "version")}
        entry.update(params=spec.get("params") or {}, print=spec["print"], outputs=[],
                     customisable=bool(spec.get("params")))
        source = spec["_scad"].read_bytes()
        entry["source_sha256"] = hashlib.sha256(source).hexdigest()
        shutil.copyfile(spec["_scad"], folder / "part.scad")
        (folder / "part.json").write_text(json.dumps({k: v for k, v in spec.items() if not k.startswith("_")},
                                                     indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for variant in variants(spec):
            name = output_name(spec, variant["id"])
            stl = folder / f"{name}.stl"
            report = render(spec, defaults, stl, variant=variant["id"], openscad=openscad)
            preview_png(read_stl(stl), folder / f"{name}.png")
            output = {"variant": variant["id"], "stl": stl.name, "preview": f"{name}.png", "mesh": report,
                      "fits": {p: fits(report, printer_info[p]) for p in printers}, "gcode": []}
            if orca:
                for printer in printers:
                    if not output["fits"][printer]:
                        log(f"  {name}: too big for {printer}, not sliced")
                        continue
                    gcode = folder / f"{name}__{printer}__{material}.gcode"
                    output["gcode"].append(slice_stl(stl, printer, material, gcode, orca=orca))
            entry["outputs"].append(output)
            log(f"  {name}: {report['triangles']} triangles, {report['bbox_mm']} mm, "
                f"{report['volume_mm3'] / 1000:.1f} cm3" + "".join(
                    f", {g['printer']} {g['time_s'] / 60:.0f} min {g['weight_g']} g" for g in output["gcode"]))
        for f in sorted(folder.iterdir()):
            ledger.append("\t".join([pid, f"{pid}/{f.name}", sha256(f), spec["licence"], spec["commercial"],
                                     spec["author"], spec["version"], entry["source_sha256"]]) + "\n")
        manifest["parts"].append(entry)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "LEDGER.tsv").write_text("".join(ledger), encoding="utf-8")
    if progress:
        progress({"done": len(chosen), "total": len(chosen), "part": "", "title": "", "slicing": bool(orca)})
    return manifest


def _load_forge():
    import importlib.util
    path = HERE.parent / "forge" / "forge.py"
    spec = importlib.util.spec_from_file_location("forge_for_armory", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["forge_for_armory"] = module
    spec.loader.exec_module(module)
    return module


def publish(vault_root: Path, *, part_ids: Optional[List[str]] = None, slice_parts: bool = True, log=print,
            progress=None) -> int:
    """Build into a staging folder, then copy into the Vault under armory/parts/ with SHA-256 records."""
    forge = _load_forge()
    vault = forge.Vault.open(Path(vault_root))
    with vault.lock():
        vault = forge.Vault.open(vault.root)
        staging = vault.meta / "armory-build"
        shutil.rmtree(staging, ignore_errors=True)
        manifest = build(staging, part_ids=part_ids, slice_parts=slice_parts, log=log, progress=progress)
        old = vault.index["items"].get(ARMORY_ITEM, {})
        files = {rec["path"]: rec for rec in old.get("files", [])} if part_ids else {}
        if part_ids:                                    # partial rebuild: keep the other parts, merge the manifest
            with contextlib.suppress(OSError, ValueError):
                previous = json.loads(forge.os_path(vault.root, f"{VAULT_BASE}/manifest.json").read_text("utf-8"))
                keep = [p for p in previous.get("parts", []) if p["id"] not in part_ids]
                manifest["parts"] = sorted(keep + manifest["parts"], key=lambda p: p["id"])
                (staging / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                                       encoding="utf-8")
            for rel in [r for r in files if any(r.startswith(f"{VAULT_BASE}/{p}/") for p in part_ids)]:
                files.pop(rel)
            ledger_rows = []
            with contextlib.suppress(OSError):
                ledger_rows = [l for l in forge.os_path(vault.root, f"{VAULT_BASE}/LEDGER.tsv").read_text(
                    "utf-8").splitlines(True)[1:] if l.split("\t", 1)[0] not in part_ids]
            new_rows = (staging / "LEDGER.tsv").read_text("utf-8").splitlines(True)
            (staging / "LEDGER.tsv").write_text(new_rows[0] + "".join(sorted(ledger_rows + new_rows[1:])), "utf-8")
        for path in sorted(p for p in staging.rglob("*") if p.is_file()):
            rel = f"{VAULT_BASE}/{path.relative_to(staging).as_posix()}"
            forge.check_relpath(rel)
            dest = forge.os_path(vault.root, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            digest = sha256(path)
            if not (dest.is_file() and rel in files and files[rel]["sha256"] == digest):
                tmp = dest.with_name(f".{dest.name}.tmp-{os.getpid()}")
                shutil.copyfile(path, tmp)
                with open(tmp, "rb+") as f:
                    os.fsync(f.fileno())
                forge.replace_file(tmp, dest)
            files[rel] = {"path": rel, "sha256": digest, "size": dest.stat().st_size,
                          "integrity": "derived-sha256", "source": "armory build"}
        current = set(files)
        for rec in old.get("files", []):              # remove outputs of parts or printers no longer built
            if rec["path"] not in current:
                with contextlib.suppress(FileNotFoundError):
                    forge.os_path(vault.root, rec["path"]).unlink()
        vault.record_item(ARMORY_ITEM, {
            "kind": "derived", "title": "ARMORY survival print library (STL, previews, pre-sliced G-code)",
            "category": "armory", "licence": "See armory/parts/LEDGER.tsv (per part)", "commercial": "check",
            "version": manifest["built_utc"], "fetched_utc": manifest["built_utc"],
            "files": [files[k] for k in sorted(files)]})
        vault.write_manifest()
        shutil.rmtree(staging, ignore_errors=True)
    log(f"ARMORY published: {len(manifest['parts'])} part(s), {len(files)} file(s) under {VAULT_BASE}/")
    return 0


def vendor_profiles(orca_src: Path, log=print) -> None:
    """Flatten the owner's printer/process/filament system presets from an OrcaSlicer source checkout."""
    import glob
    root = Path(orca_src) / "resources" / "profiles"
    if not root.is_dir():
        raise ArmoryError(f"{orca_src} is not an OrcaSlicer source checkout (no resources/profiles)")
    names: Dict[str, str] = {}
    for f in glob.glob(str(root / "**" / "*.json"), recursive=True):
        with contextlib.suppress(OSError, ValueError):
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("name"), str):
                names.setdefault(d["name"], f)

    def flat(name, depth=0):
        if depth > 20 or name not in names:
            raise ArmoryError(f"profile {name!r} not found in {root}")
        d = json.loads(Path(names[name]).read_text(encoding="utf-8"))
        parent = d.get("inherits")
        merged = dict(flat(parent, depth + 1)) if parent else {}
        merged.update(d)
        merged.pop("inherits", None)
        return merged
    printers = load_printers()
    for key, info in printers.items():
        folder = PROFILES / key
        folder.mkdir(parents=True, exist_ok=True)
        presets = {"machine.json": info["machine"], "process.json": info["process"]}
        presets.update({f"filament-{m}.json": info["filaments"][m] for m in MATERIALS})
        for fname, preset in presets.items():
            (folder / fname).write_text(json.dumps(flat(preset), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            log(f"  {key}/{fname} <- {preset}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="armory", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the parts")
    pv = sub.add_parser("previews", help="re-render the bundled preview images (armory/previews)")
    pv.add_argument("parts", nargs="*")
    check = sub.add_parser("check", help="render every part at default, minimum and maximum parameters")
    check.add_argument("parts", nargs="*")
    b = sub.add_parser("build", help="STL + preview + G-code for every part")
    b.add_argument("--vault", type=Path, help="publish into this Vault (armory/parts/)")
    b.add_argument("--out", type=Path, help="write to this folder instead")
    b.add_argument("--parts", nargs="+")
    b.add_argument("--no-slice", action="store_true")
    r = sub.add_parser("render", help="render one part with custom parameters (STL, or G-code with --printer)")
    r.add_argument("part")
    r.add_argument("-D", dest="defines", action="append", default=[], metavar="NAME=VALUE")
    r.add_argument("--variant", default="")
    r.add_argument("--printer", help="slice for ad5m or kobra-s1 and write G-code")
    r.add_argument("--material", choices=MATERIALS)
    r.add_argument("-o", "--output", type=Path, required=True)
    v = sub.add_parser("profiles", help="re-vendor the printer profiles from an OrcaSlicer source checkout")
    v.add_argument("--orca-src", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "list":
            for pid, spec in load_parts().items():
                params = ", ".join(f"{k}={v['default']}{v.get('unit', '')}" for k, v in (spec.get("params") or {}).items())
                print(f"{pid:22} {spec['category']:10} {spec['title']}  [{params}]")
            return 0
        if args.cmd == "previews":
            bundle_previews(args.parts or None)
            return 0
        if args.cmd == "check":
            parts = load_parts()
            failures = 0
            for pid in args.parts or sorted(parts):
                spec = parts[pid]
                cases = {"default": {k: float(p["default"]) for k, p in (spec.get("params") or {}).items()}}
                if spec.get("params"):
                    cases["min"] = {k: float(p["min"]) for k, p in spec["params"].items()}
                    cases["max"] = {k: float(p["max"]) for k, p in spec["params"].items()}
                for label, values in cases.items():
                    for variant in variants(spec):
                        with tempfile.TemporaryDirectory() as tmp:
                            try:
                                rep = render(spec, values, Path(tmp) / "x.stl", variant=variant["id"])
                                print(f"PASS {output_name(spec, variant['id']):24} {label:7} {rep['bbox_mm']} "
                                      f"{rep['triangles']} tris {rep['render_seconds']} s")
                            except ArmoryError as err:
                                failures += 1
                                print(f"FAIL {output_name(spec, variant['id']):24} {label:7} {err}")
            return 1 if failures else 0
        if args.cmd == "build":
            if args.vault:
                return publish(args.vault, part_ids=args.parts, slice_parts=not args.no_slice)
            build(args.out or HERE.parent / "build" / "armory", part_ids=args.parts, slice_parts=not args.no_slice)
            return 0
        if args.cmd == "render":
            parts = load_parts()
            if args.part not in parts:
                raise ArmoryError(f"unknown part {args.part!r}")
            spec = parts[args.part]
            values = dict(kv.split("=", 1) for kv in args.defines if "=" in kv)
            params = {k: float(p["default"]) for k, p in (spec.get("params") or {}).items()}
            params.update(check_params(spec, values))
            if args.printer:
                with tempfile.TemporaryDirectory() as tmp:
                    stl = Path(tmp) / "part.stl"
                    render(spec, params, stl, variant=args.variant)
                    info = slice_stl(stl, args.printer, args.material or spec["print"]["material"].lower(), args.output)
                print(f"{args.output}: {info['time_s'] / 60:.0f} min, {info['weight_g']} g")
            else:
                rep = render(spec, params, args.output, variant=args.variant)
                print(f"{args.output}: {rep['triangles']} triangles, {rep['bbox_mm']} mm")
            return 0
        if args.cmd == "profiles":
            vendor_profiles(args.orca_src)
            return 0
    except ToolMissing as err:
        print(f"armory: {err}", file=sys.stderr)
        return 3
    except ArmoryError as err:
        print(f"armory: {err}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
