"""MAP: offline place index and search from the Vault's PMTiles maps, the /api/places endpoints, grid references.

Uses tests/fixtures/maps/longgully_z10-13.pmtiles (a real Protomaps extract of Bendigo, Victoria) and a
lower-zoom copy of it written by tests/pmtiles_writer.py.
"""
import gzip
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import app  # noqa: E402
import places  # noqa: E402
import pmtiles_writer  # noqa: E402

FIXTURE = HERE / "fixtures" / "maps" / "longgully_z10-13.pmtiles"
TOKEN = "maps-test-token-0123456789abcdef"


def map_vault(root: Path, *, coarse: bool = True) -> Path:
    vault = root / "BLACKBOX"
    (vault / "maps").mkdir(parents=True)
    shutil.copyfile(FIXTURE, vault / "maps" / "longgully.pmtiles")
    if coarse:
        pmtiles_writer.copy_zooms(FIXTURE, vault / "maps" / "region-z11.pmtiles", {10, 11}, name="Region overview")
    files = []
    for p in sorted((vault / "maps").glob("*.pmtiles")):
        data = p.read_bytes()
        files.append({"path": f"maps/{p.name}", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    (vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "label": "MAP TEST",
                                                  "items": {"maps": {"kind": "pmtiles", "files": files}}}))
    return vault


class PlacesIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.vault = map_vault(cls.tmp)
        cls.maps = sorted((cls.vault / "maps").glob("*.pmtiles"))
        cls.db = cls.tmp / "places.sqlite3"
        cls.summary = places.build_index(cls.maps, cls.db)
        cls.places = places.Places(cls.db, lambda: cls.maps)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_index_holds_towns_streets_and_services(self):
        self.assertGreater(self.summary["count"], 150)
        con = sqlite3.connect(self.db)
        kinds = {k for (k,) in con.execute("SELECT DISTINCT kind FROM places")}
        con.close()
        for k in ("city", "suburb", "road", "hospital", "stream", "peak"):
            self.assertIn(k, kinds)
        # the most detailed map is read first, so its rows win
        self.assertEqual(self.summary["maps"][0], "longgully.pmtiles")

    def test_search_ranks_exact_names_first(self):
        r = self.places.search("bendigo")
        self.assertEqual(r["results"][0]["name"], "Bendigo")
        self.assertEqual(r["results"][0]["kind"], "city")
        r = self.places.search("hargreaves st")         # abbreviation expanded, last word as a prefix
        self.assertEqual(r["results"][0]["name"], "Hargreaves Street")
        top = r["results"][0]
        self.assertIn("Bendigo", (top["near"], top["area"]))   # "Hargreaves Street, Bendigo" (or "<suburb>, Bendigo")
        r = self.places.search("hargreaves st bendigo")  # the town name narrows it too
        self.assertEqual(r["results"][0]["name"], "Hargreaves Street")
        suburb = next(x for x in self.places.search("long gully")["results"] if x["kind"] == "suburb")
        self.assertEqual((suburb["near"], suburb["area"]), ("", "Bendigo"))   # a suburb reads "Long Gully, Bendigo"
        r = self.places.search("long gul")
        self.assertIn("Long Gully", [x["name"] for x in r["results"]])

    def test_search_with_a_position_gives_distance_and_bearing(self):
        r = self.places.search("camp hill", -36.7570, 144.2794)
        top = r["results"][0]
        self.assertEqual(top["name"], "Camp Hill")
        self.assertLess(top["distance_km"], 5)
        self.assertIn(top["bearing"], places.COMPASS)

    def test_coordinates_are_recognised(self):
        self.assertEqual(self.places.search("-36.757, 144.279")["coordinates"], {"lat": -36.757, "lon": 144.279})
        dms = places.parse_coordinates("36°45'25\"S 144°16'46\"E")
        self.assertAlmostEqual(dms[0], -36.756944, places=5)
        self.assertAlmostEqual(dms[1], 144.279444, places=5)
        self.assertIsNone(places.parse_coordinates("95, 200"))
        self.assertIsNone(places.parse_coordinates("Bendigo"))

    def test_nearest_hospital_is_sorted_by_distance(self):
        r = self.places.nearest("hospital", -36.7590, 144.2700)
        self.assertGreaterEqual(len(r["results"]), 2)
        self.assertIn(r["results"][0]["kind"], ("hospital",))            # hospitals first in an emergency
        d = [x["distance_km"] for x in r["results"] if x["kind"] == "hospital"]
        self.assertEqual(d, sorted(d))
        d = [x["distance_km"] for x in self.places.nearest("fuel", -36.7590, 144.2700)["results"]]
        self.assertEqual(d, sorted(d))
        self.assertTrue(all(x["kind"] in places.ESSENTIALS["hospital"] for x in r["results"]))
        with self.assertRaises(ValueError):
            self.places.nearest("unicorns", -36.7, 144.2)

    def test_hostile_queries_do_not_break_fts(self):
        for q in ('"', "a OR", "NEAR(", "*", "st -", "'); DROP TABLE places;--", "x" * 500):
            r = self.places.search(q)
            self.assertIsInstance(r["results"], list)

    def test_an_index_in_an_older_format_is_not_used(self):
        old = self.tmp / "old.sqlite3"
        shutil.copyfile(self.db, old)
        con = sqlite3.connect(old)
        con.execute("UPDATE meta SET value = 'v1|x' WHERE key = 'signature'")
        con.commit()
        con.close()
        r = places.Places(old, lambda: self.maps).search("bendigo")
        self.assertEqual(r["results"], [])
        self.assertTrue(r["index"]["stale"])

    def test_status_and_staleness(self):
        st = self.places.status()
        self.assertTrue(st["ready"])
        self.assertFalse(st["stale"])
        stale = places.Places(self.db, lambda: self.maps[:1])
        self.assertTrue(stale.status()["stale"])

    def test_damaged_tiles_are_skipped(self):
        with places.PMTiles(FIXTURE) as a:
            tiles = {}
            for tid, run, ln, off in a.entries():
                z, x, y = places.zxy_from_tile_id(tid)
                a._f.seek(a.data_off + off)
                tiles[(z, x, y)] = a._f.read(ln)
        top = max(tiles)
        tiles[top] = gzip.compress(b"\xff\xff\xff not a vector tile")
        bad = self.tmp / "damaged.pmtiles"
        pmtiles_writer.write(bad, tiles, metadata={"name": "damaged"}, bounds=(144.25, -36.77, 144.28, -36.74))
        with places.PMTiles(bad) as damaged:
            rows = list(places.harvest(damaged))
        self.assertGreater(len(rows), 50)
        junk = self.tmp / "not.pmtiles"
        junk.write_bytes(b"x" * 200)
        with self.assertRaises(places.MapFormatError):
            places.PMTiles(junk)

    def test_tile_ids_round_trip(self):
        for z, x, y in ((0, 0, 0), (1, 1, 0), (10, 921, 631), (13, 7378, 5053), (15, 29512, 20214)):
            self.assertEqual(places.zxy_from_tile_id(places.tile_id_for(z, x, y)), (z, x, y))


class PlacesApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.vault = map_vault(cls.tmp)
        cls.host = app.Blackbox(str(cls.tmp / "app.sqlite3"), token=TOKEN, vault=str(cls.vault),
                                kiwix_url="http://127.0.0.1:9", ollama_url="http://127.0.0.1:9")
        cls.server = app.Server(("127.0.0.1", 0), cls.host)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.host.places.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def get(self, path, token=True):
        req = urllib.request.Request(self.base + path, headers={"Authorization": "Bearer " + TOKEN} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait_ready(self):
        deadline = time.time() + 60
        while time.time() < deadline:
            code, st = self.get("/api/places/status")
            self.assertEqual(code, 200)
            if st.get("ready") and st.get("state") != "building":
                return st
            time.sleep(0.2)
        self.fail("place index never became ready")

    def test_status_builds_the_index_in_the_background(self):
        st = self.wait_ready()
        self.assertGreater(st["count"], 150)
        self.assertEqual(st["essentials"]["hospital"], "Hospital or clinic")
        self.assertTrue((self.tmp / "places.sqlite3").is_file())     # next to the app database

    def test_search_and_nearest(self):
        self.wait_ready()
        code, r = self.get("/api/places?q=bendigo%20health&lat=-36.757&lon=144.279")
        self.assertEqual(code, 200)
        self.assertEqual(r["results"][0]["name"], "Bendigo Health")
        self.assertIn("distance_km", r["results"][0])
        code, r = self.get("/api/places?near=hospital&lat=-36.759&lon=144.27")
        self.assertEqual((code, r["label"]), (200, "Hospital or clinic"))
        self.assertTrue(r["results"])
        code, r = self.get("/api/places?q=-36.75,144.28")
        self.assertEqual(r["coordinates"], {"lat": -36.75, "lon": 144.28})

    def test_bad_requests(self):
        self.assertEqual(self.get("/api/places?q=x", token=False)[0], 401)
        self.assertEqual(self.get("/api/places?q=x&lat=91&lon=0")[0], 400)
        self.assertEqual(self.get("/api/places?q=x&lat=abc&lon=0")[0], 400)
        self.assertEqual(self.get("/api/places?q=x&lat=-36")[0], 400)
        self.assertEqual(self.get("/api/places?near=hospital")[0], 400)
        self.assertEqual(self.get("/api/places?near=dragons&lat=-36&lon=144")[0], 400)

    def test_maps_catalogue_lists_both_maps_most_detailed_first(self):
        code, c = self.get("/api/maps")
        self.assertEqual(code, 200)
        self.assertEqual([m["file"] for m in c["maps"]], ["maps/longgully.pmtiles", "maps/region-z11.pmtiles"])
        self.assertTrue(all(m["url"].startswith("/library/d/") for m in c["maps"]))


@unittest.skipUnless(shutil.which("node"), "needs Node.js to run map.js's grid maths")
class GridReferenceTests(unittest.TestCase):
    """map.js converts to MGA2020 / UTM itself (the page works offline); checked against PROJ (pyproj) values."""

    def test_mga_and_utm_match_proj(self):
        script = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const geo = src.slice(src.indexOf('// ---- geometry helpers'), src.indexOf('// ---- style'));
const f = new Function(geo.replace(/export /g, '') + '; return {toGrid, gridText};')();
const pts = [[-37.8136,144.9631],[-36.7570,144.2794],[-33.8688,151.2093],[-31.95,115.86],[-37.0,141.01],[-12.46,130.84],[51.5,-0.12]];
console.log(JSON.stringify({grid: pts.map(([a,b]) => f.toGrid(a,b)), text: [f.gridText(-36.757,144.2794), f.gridText(51.5,-0.12)]}));
"""
        out = json.loads(subprocess.run(["node", "-e", script, str(ROOT / "map.js")], capture_output=True, text=True,
                                        check=True, timeout=30).stdout)
        expected = [(55, 320704.446, 5812911.700), (55, 257137.446, 5928631.875), (56, 334368.634, 6250948.345),
                    (50, 392259.362, 6464539.164), (54, 500889.761, 5905127.583), (52, 699986.070, 8621886.607),
                    (30, 699889.807, 5709362.293)]
        for got, (zone, e, n) in zip(out["grid"], expected):
            self.assertEqual(got["zone"], zone)
            self.assertAlmostEqual(got["easting"], e, delta=0.01)
            self.assertAlmostEqual(got["northing"], n, delta=0.01)
        self.assertEqual(out["text"][0], "MGA zone 55 · 257137 E 5928632 N")
        self.assertEqual(out["text"][1], "UTM 30U · 699890 E 5709362 N")


if __name__ == "__main__":
    unittest.main()
