"""S3 ARMORY tests (campaign/TARGET.md A1-A7).

Mesh checking, parameter validation and previews run everywhere. Rendering needs OpenSCAD and slicing needs
OrcaSlicer (set OPENSCAD / ORCA_SLICER, or install them on PATH); those tests skip when the tool is missing.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
from armory import build as armory  # noqa: E402

spec = importlib.util.spec_from_file_location("forge_armory_test", ROOT / "forge" / "forge.py")
forge = importlib.util.module_from_spec(spec)
sys.modules["forge_armory_test"] = forge
spec.loader.exec_module(forge)

HAVE_OPENSCAD = bool(armory.find_openscad())
HAVE_ORCA = bool(armory.find_orca())
needs_openscad = unittest.skipUnless(HAVE_OPENSCAD, "OpenSCAD not installed (set OPENSCAD)")
needs_orca = unittest.skipUnless(HAVE_OPENSCAD and HAVE_ORCA, "OrcaSlicer not installed (set ORCA_SLICER)")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def cube(size=10.0, offset=(0.0, 0.0, 0.0)):
    """12 outward-facing triangles of an axis-aligned cube."""
    ox, oy, oz = offset
    v = [(ox + x * size, oy + y * size, oz + z * size) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    tris = []
    for d, c, b, a in faces:                                    # wound so normals point outwards
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
    return tris


def binary_stl(tris):
    out = bytearray(b"\0" * 80 + struct.pack("<I", len(tris)))
    for t in tris:
        out += struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0)
    return bytes(out)


class MeshTests(unittest.TestCase):
    def test_closed_cube(self):
        r = armory.mesh_report(cube())
        self.assertTrue(r["closed"] and r["oriented"])
        self.assertEqual((r["volume_mm3"], r["bbox_mm"]), (1000.0, [10.0, 10.0, 10.0]))

    def test_open_flipped_and_nonmanifold(self):
        self.assertFalse(armory.mesh_report(cube()[:-1])["closed"])
        flipped = cube()
        a, b, c = flipped[0]
        flipped[0] = (a, c, b)
        self.assertFalse(armory.mesh_report(flipped)["oriented"])
        touching = cube() + cube(offset=(10, 10, 0))            # two cubes sharing only one edge
        r = armory.mesh_report(touching)
        self.assertFalse(r["closed"])
        self.assertGreater(r["nonmanifold_edges"], 0)

    def test_read_binary_and_ascii_stl(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = Path(tmp) / "b.stl"
            b.write_bytes(binary_stl(cube()))
            self.assertEqual(len(armory.read_stl(b)), 12)
            a = Path(tmp) / "a.stl"
            a.write_text("solid x\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join(
                f"vertex {p[0]} {p[1]} {p[2]}\n" for p in t) + "endloop\nendfacet\n" for t in cube()) + "endsolid x\n")
            self.assertTrue(armory.mesh_report(armory.read_stl(a))["closed"])
            bad = Path(tmp) / "bad.stl"
            bad.write_bytes(b"\x00\x01garbage")
            with self.assertRaises(armory.ArmoryError):
                armory.read_stl(bad)

    def test_preview_is_a_valid_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "p.png"
            armory.preview_png(cube(), out, size=(64, 48))
            data = out.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (64, 48))
            raw = zlib.decompress(data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8])
            self.assertEqual(len(raw), 48 * (1 + 64 * 4))
            self.assertTrue(any(raw[i] for i in range(1, len(raw), 4)))   # something was drawn

    def test_fits(self):
        printers = armory.load_printers()
        self.assertTrue(armory.fits({"bbox_mm": [210, 210, 200]}, printers["ad5m"]))
        self.assertFalse(armory.fits({"bbox_mm": [230, 10, 10]}, printers["ad5m"]))
        self.assertTrue(armory.fits({"bbox_mm": [230, 10, 10]}, printers["kobra-s1"]))


class SpecTests(unittest.TestCase):
    def test_every_part_spec_is_valid(self):
        parts = armory.load_parts()
        self.assertGreaterEqual(len(parts), 13)
        for pid, part in parts.items():
            self.assertEqual(armory.validate_spec(part, part["_dir"]), [], pid)
            self.assertTrue(part["_scad"].is_file(), pid)

    def test_every_part_and_piece_has_a_current_bundled_preview(self):
        index = armory.bundled_previews()
        for pid, part in armory.load_parts().items():
            entry = index.get(pid)
            self.assertIsNotNone(entry, f"{pid} has no bundled preview: run python armory/build.py previews {pid}")
            self.assertEqual(entry["source"], armory.source_digest(part),
                             f"{pid} changed since its preview was made: run python armory/build.py previews {pid}")
            self.assertEqual(sorted(entry["pieces"]), sorted(v["id"] for v in armory.variants(part)), pid)
            for piece in entry["pieces"].values():
                png = armory.PREVIEWS / piece["png"]
                self.assertTrue(armory.PREVIEW_NAME.match(piece["png"]), piece["png"])
                self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n", png)
                self.assertTrue(all(v > 0 for v in piece["bbox_mm"]), piece)
        self.assertEqual({p.name for p in armory.PREVIEWS.glob("*.png")},
                         {piece["png"] for e in index.values() for piece in e["pieces"].values()})

    def test_preview_renderer_draws_a_cube_with_outlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "c.png"
            armory.preview_png(cube(), out, size=(120, 90))
            data = out.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            w, h = struct.unpack(">II", data[16:24])
            self.assertEqual((w, h), (120, 90))
            raw = zlib.decompress(data[data.index(b"IDAT") + 4:])
            pixels = [raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)] for y in range(h)]
            opaque = sum(1 for row in pixels for i in range(3, len(row), 4) if row[i] == 255)
            dark = sum(1 for row in pixels for i in range(0, len(row), 4) if row[i + 3] == 255 and row[i] < 80)
            self.assertGreater(opaque, 1500)
            self.assertGreater(dark, 40)          # outlines drawn

    def test_check_params(self):
        part = armory.load_parts()["funnel"]
        self.assertEqual(armory.check_params(part, {"top_d": "120"}), {"top_d": 120.0})
        for bad in ({"top_d": 5}, {"top_d": 900}, {"top_d": True}, {"top_d": "1; import"}, {"nope": 1},
                    {"top_d": float("nan")}, {"top_d": None}):
            with self.assertRaises(armory.ArmoryError, msg=bad):
                armory.check_params(part, bad)
        with self.assertRaises(armory.ArmoryError):
            armory.check_params(part, ["top_d"])

    def test_scad_values_cannot_inject_code(self):
        self.assertEqual(armory.scad_value(12.0), "12")
        self.assertEqual(armory.scad_value(1.5), "1.5")
        self.assertEqual(armory.scad_value("base"), '"base"')
        for bad in ('base"; import("x")', "a\nb", "x;y"):
            with self.assertRaises(armory.ArmoryError):
                armory.scad_value(bad)

    def test_profiles_are_complete(self):
        for key in armory.load_printers():
            for name in ["machine.json", "process.json"] + [f"filament-{m}.json" for m in armory.MATERIALS]:
                data = json.loads((armory.PROFILES / key / name).read_text())
                self.assertNotIn("inherits", data, f"{key}/{name} must be flattened")
                self.assertIn("name", data)


@needs_openscad
class RenderTests(unittest.TestCase):
    """A1 and A2: every part renders closed at default, minimum and maximum parameters; defaults fit both printers."""

    def test_every_part_default_min_max(self):
        printers = armory.load_printers()
        for pid, part in armory.load_parts().items():
            params = part.get("params") or {}
            cases = {"default": {k: float(p["default"]) for k, p in params.items()}}
            if params:
                cases["min"] = {k: float(p["min"]) for k, p in params.items()}
                cases["max"] = {k: float(p["max"]) for k, p in params.items()}
            for label, values in cases.items():
                for variant in armory.variants(part):
                    with self.subTest(part=pid, case=label, variant=variant["id"]), tempfile.TemporaryDirectory() as t:
                        rep = armory.render(part, values, Path(t) / "x.stl", variant=variant["id"])
                        self.assertTrue(rep["closed"] and rep["oriented"] and rep["volume_mm3"] > 0)
                        if label == "default":
                            self.assertTrue(all(armory.fits(rep, p) for p in printers.values()), rep["bbox_mm"])

    def test_render_failure_is_reported(self):
        part = dict(armory.load_parts()["funnel"])
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.scad"
            broken.write_text("cube([10,10,10]\n")
            part["_scad"] = broken
            with self.assertRaises(armory.ArmoryError):
                armory.render(part, {}, Path(tmp) / "x.stl")
            self.assertFalse((Path(tmp) / "x.stl").exists())

    def test_missing_openscad(self):
        with mock.patch.dict(os.environ, {"OPENSCAD": "/nonexistent/openscad"}):
            with self.assertRaises(armory.ToolMissing):
                armory.render(armory.load_parts()["funnel"], {}, Path(tempfile.gettempdir()) / "never.stl")


@needs_orca
class SliceTests(unittest.TestCase):
    """A3: OrcaSlicer CLI with the vendored profiles produces G-code for both printers."""

    def test_both_printers_both_materials(self):
        part = armory.load_parts()["guy-line-tensioner"]
        printers = armory.load_printers()
        with tempfile.TemporaryDirectory() as tmp:
            stl = Path(tmp) / "t.stl"
            armory.render(part, {}, stl)
            for key, info in printers.items():
                for material in armory.MATERIALS:
                    out = Path(tmp) / f"{key}-{material}.gcode"
                    stats = armory.slice_stl(stl, key, material, out)
                    self.assertEqual(stats["printer_model"], info["title"])
                    self.assertGreater(stats["time_s"], 30)
                    self.assertGreater(stats["weight_g"], 0.1)
                    self.assertIn("G1", out.read_text(errors="replace")[:200000])


@needs_openscad
class PublishTests(unittest.TestCase):
    """A4 + A5 + A6: publishing into a Vault, the ledger, the app catalogue and custom renders."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="armory-"))
        cls.vault, _, _ = forge.Vault.create(cls.tmp / "vault", "ARMORY TEST")
        out = io.StringIO()
        armory.publish(cls.vault.root, part_ids=["funnel", "field-node-case", "pot-hook"], slice_parts=HAVE_ORCA,
                       log=lambda m: out.write(m + "\n"))
        stl = cls.tmp / "my hook.stl"
        stl.write_bytes(binary_stl(cube()))
        assert forge.main(["add", str(cls.vault.root), str(stl), "--to", "prints"], out=out) == 0, out.getvalue()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_vault_verifies_and_ledger_covers_every_file(self):
        out = io.StringIO()
        self.assertEqual(forge.main(["verify", str(self.vault.root), "--strict"], out=out), 0, out.getvalue())
        records = forge.Vault.open(self.vault.root).index["items"][armory.ARMORY_ITEM]["files"]
        ledger = (self.vault.root / "armory" / "parts" / "LEDGER.tsv").read_text().splitlines()[1:]
        listed = {row.split("\t")[1]: row.split("\t")[2] for row in ledger}
        for rec in records:
            name = rec["path"][len("armory/parts/"):]
            if name in ("manifest.json", "LEDGER.tsv"):
                continue
            self.assertEqual(listed.get(name), rec["sha256"], name)
        self.assertTrue(all(row.split("\t")[3] for row in ledger))       # licence column filled

    def test_partial_rebuild_keeps_other_parts(self):
        armory.publish(self.vault.root, part_ids=["pot-hook"], slice_parts=False, log=lambda m: None)
        manifest = json.loads((self.vault.root / "armory" / "parts" / "manifest.json").read_text())
        self.assertEqual(sorted(p["id"] for p in manifest["parts"]), ["field-node-case", "funnel", "pot-hook"])
        out = io.StringIO()
        self.assertEqual(forge.main(["verify", str(self.vault.root), "--strict"], out=out), 0, out.getvalue())

    def server(self):
        host = app.Blackbox(str(self.tmp / f"app-{id(self)}.sqlite3"), vault=str(self.vault.root),
                            kiwix_url="http://127.0.0.1:9", ollama_url="http://127.0.0.1:9")
        srv = app.Server(("127.0.0.1", 0), host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def call(self, url, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
        try:
            with OPENER.open(req, timeout=600) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def test_catalogue_lists_published_parts_and_own_files(self):
        base = self.server()
        code, _, body = self.call(base + "/api/armory")
        cat = json.loads(body)
        self.assertEqual(code, 200)
        self.assertTrue(cat["published"])
        funnel = next(p for p in cat["parts"] if p["id"] == "funnel")
        code, headers, data = self.call(base + funnel["outputs"][0]["preview"])
        self.assertEqual((code, headers["Content-Type"], data[:4]), (200, "image/png", b"\x89PNG"))
        code, _, data = self.call(base + funnel["outputs"][0]["stl"])
        self.assertEqual(code, 200)
        self.assertTrue(armory.mesh_report(armory.read_stl(self._write(data)))["closed"])
        case = next(p for p in cat["parts"] if p["id"] == "field-node-case")
        self.assertEqual([o["variant"] for o in case["outputs"]], ["base", "lid"])
        unpublished = next(p for p in cat["parts"] if p["id"] == "tent-stake")
        self.assertEqual(unpublished["outputs"], [])
        self.assertEqual([f["name"] for f in cat["user_files"]], ["my hook.stl"])
        self.assertEqual(self.call(base + cat["user_files"][0]["url"])[0], 200)
        if HAVE_ORCA:
            self.assertEqual({g["printer"] for g in funnel["outputs"][0]["gcode"]}, {"ad5m", "kobra-s1"})

    def _write(self, data):
        path = self.tmp / f"dl-{hashlib.sha256(data).hexdigest()[:8]}.stl"
        path.write_bytes(data)
        return path

    def test_custom_render(self):
        base = self.server()
        code, headers, data = self.call(base + "/api/armory/render", {"part": "hose-barb-coupler",
                                                                        "params": {"hose_a": 9, "hose_b": 16}})
        self.assertEqual(code, 200, data[:200])
        self.assertIn('filename="hose-barb-coupler-custom.stl"', headers["Content-Disposition"])
        rep = armory.mesh_report(armory.read_stl(self._write(data)))
        self.assertTrue(rep["closed"])
        self.assertAlmostEqual(rep["bbox_mm"][0], 16 * 1.15 + 4, delta=0.5)   # collar sized for the larger hose
        for bad in ({"part": "hose-barb-coupler", "params": {"hose_a": 99}},
                    {"part": "hose-barb-coupler", "params": {"evil": 1}},
                    {"part": "nope"}, {"part": "funnel", "printer": "prusa"},
                    {"part": "field-node-case", "variant": "roof"}):
            self.assertEqual(self.call(base + "/api/armory/render", bad)[0], 400, bad)
        with mock.patch.dict(os.environ, {"OPENSCAD": "/nonexistent/openscad"}):
            code, _, body = self.call(base + "/api/armory/render", {"part": "funnel"})
        self.assertEqual(code, 503)
        self.assertIn("OpenSCAD", json.loads(body)["error"])

    def test_bundled_previews_and_live_preview(self):
        base = self.server()
        cat = json.loads(self.call(base + "/api/armory")[2])
        stake = next(p for p in cat["parts"] if p["id"] == "tent-stake")
        self.assertEqual(stake["outputs"], [])                        # not published to this Vault...
        self.assertEqual(len(stake["pictures"]), 1)                    # ...but it still has a picture
        code, headers, data = self.call(base + stake["pictures"][0]["url"])
        self.assertEqual((code, headers["Content-Type"], data[:4]), (200, "image/png", b"\x89PNG"))
        box = next(p for p in cat["parts"] if p["id"] == "project-box")
        self.assertEqual([x["variant"] for x in box["pictures"]], ["base", "lid"])
        for bad in ("/armory/previews/../app.py", "/armory/previews/nope.png", "/armory/previews/x.svg"):
            self.assertEqual(self.call(base + bad)[0], 404, bad)
        code, headers, data = self.call(base + "/api/armory/preview", {"part": "ration-scoop", "params": {"volume_ml": 250},
                                                                         "variant": ""})
        self.assertEqual((code, headers["Content-Type"], data[:4]), (200, "image/png", b"\x89PNG"))
        size = json.loads(headers["X-Part-Size"])
        self.assertTrue(size["fits"]["ad5m"])
        self.assertAlmostEqual(size["bbox_mm"][2], 2.4 + 0.6 * (250000 / (0.15 * 3.14159265)) ** (1 / 3), delta=0.3)
        for bad in ({"part": "ration-scoop", "params": {"volume_ml": 9000}}, {"part": "nope"},
                    {"part": "project-box", "variant": "roof"}):
            self.assertEqual(self.call(base + "/api/armory/preview", bad)[0], 400, bad)

    @needs_orca
    def test_custom_gcode(self):
        base = self.server()
        code, headers, data = self.call(base + "/api/armory/render", {"part": "guy-line-tensioner",
                                                                        "params": {"cord_d": 4}, "printer": "kobra-s1",
                                                                        "material": "pla"})
        self.assertEqual(code, 200, data[:200])
        self.assertIn("printer_model = Anycubic Kobra S1", data.decode(errors="replace"))
        code, _, body = self.call(base + "/api/armory/render", {"part": "funnel", "params": {"top_d": 200},
                                                                 "printer": "ad5m"})
        self.assertEqual(code, 200 if armory.fits({"bbox_mm": [200, 200, 166]}, armory.load_printers()["ad5m"]) else 400)


ORCA_231_COMMENTS = """; total layer number: 435
; filament used [mm] = 11443.41
; filament used [cm3] = 27.52
; filament used [g] = 34.96
; total filament used [g] = 34.96
; total layers count = 435
; estimated printing time (normal mode) = 1h 26m 21s
; printer_model = Flashforge Adventurer 5M
"""   # from a real OrcaSlicer 2.3.1 slice of the funnel with the vendored AD5M PETG profiles


class OldSlicerTests(unittest.TestCase):
    """OrcaSlicer 2.3.x has no --export-statistics; its G-code comments carry the same figures."""

    def test_statistics_from_gcode_comments(self):
        self.assertEqual(armory.gcode_stats(ORCA_231_COMMENTS),
                         {"time": 5181.0, "weight": 34.96, "filaments": [{"length": 11443.41}], "layer_count": 435})
        two = "; filament used [mm] = 100.5, 20.0\n; filament used [g] = 3.0, 1.0\n; estimated printing time (normal mode) = 2d 3m\n"
        self.assertEqual(armory.gcode_stats(two), {"time": 172980.0, "weight": 4.0,
                                                  "filaments": [{"length": 100.5}, {"length": 20.0}]})
        self.assertEqual(armory.gcode_stats("; total filament used [g] = 0.00\n")["weight"], 0.0)

    def test_slicer_without_statistics_flag_is_retried_once(self):
        tmp = Path(tempfile.mkdtemp(prefix="old-orca-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        calls = tmp / "calls.txt"
        script = tmp / "fake_orca.py"
        script.write_text(f"""import sys
from pathlib import Path
args = sys.argv[1:]
with open({str(calls)!r}, "a") as f:
    f.write(" ".join(args) + "\\n")
if "--export-statistics" in args:
    sys.stderr.write("Invalid option --export-statistics\\n")
    sys.exit(1)
out = Path(args[args.index("--outputdir") + 1])
(out / "plate_1.gcode").write_text("G28\\n" + {ORCA_231_COMMENTS!r})
""")
        if os.name == "nt":
            fake = tmp / "fake_orca.cmd"
            fake.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
        else:
            fake = tmp / "fake_orca"
            fake.write_text(f"#!{sys.executable}\n" + script.read_text())
            fake.chmod(0o755)
        stl = tmp / "t.stl"
        stl.write_text("solid t\nendsolid t\n")
        armory._NO_STATISTICS_FLAG.discard(str(fake))
        info = armory.slice_stl(stl, "ad5m", "petg", tmp / "out" / "t.gcode", orca=str(fake))
        self.assertEqual((info["time_s"], info["weight_g"], info["filament_mm"], info["layers"]), (5181.0, 34.96, 11443.4, 435))
        self.assertEqual(info["printer_model"], "Flashforge Adventurer 5M")
        self.assertEqual(len(calls.read_text().splitlines()), 2)       # rejected once, then without the flag
        armory.slice_stl(stl, "ad5m", "pla", tmp / "out" / "t2.gcode", orca=str(fake))
        self.assertEqual(len(calls.read_text().splitlines()), 3)       # remembered: no second rejection
        self.assertNotIn("--export-statistics", calls.read_text().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
