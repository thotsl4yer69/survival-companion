"""RECEIVER: RTL-SDR detection, the one-owner tuner, audio, recordings, band scans, ADS-B decoding, the HTTP API.

The rtl-sdr tools are stood in for by tests/fixtures/sdr/fake_rtl.py (a real child process per tool, like the
real ones). ADS-B frames are the worked examples from Junzi Sun, "The 1090 Megahertz Riddle" (2nd ed.).
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import app  # noqa: E402
import sdr  # noqa: E402

FAKE = HERE / "fixtures" / "sdr" / "fake_rtl.py"
TOKEN = "sdr-test-token-0123456789abcdefgh"


def fake_tools(folder: Path, tools=sdr.TOOL_NAMES) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in tools:
        if os.name == "nt":
            (folder / f"{name}.cmd").write_text(f'@"{sys.executable}" "{FAKE}" {name} %*\r\n')
        else:
            script = folder / name
            script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" {name} "$@"\n')
            script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return folder


def alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            kernel.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259                                # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for(fn, timeout=10.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    return fn()


PLUGGED = [{"vid": "0bda", "pid": "2838", "name": "RTL2838", "product": "Bulk-In, Interface", "driver": "WinUSB",
            "driver_ok": True, "where": "USB\\VID_0BDA&PID_2838&MI_00\\x"}]


class DetectionTests(unittest.TestCase):
    def test_windows_device_rows(self):
        rows = [
            {"Name": "Bulk-In, Interface", "PNPDeviceID": "USB\\VID_0BDA&PID_2838&MI_00\\6&1&0&0000", "Service": "WinUSB", "ConfigManagerErrorCode": 0},
            {"Name": "USB Composite Device", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\00000001", "Service": "usbccgp", "ConfigManagerErrorCode": 0},
            {"Name": "Bulk-In, Interface", "PNPDeviceID": "USB\\VID_0BDA&PID_2838&MI_01\\6&1&0&0001", "Service": "", "ConfigManagerErrorCode": 28},
            {"Name": "Logitech mouse", "PNPDeviceID": "USB\\VID_046D&PID_C077\\5&2", "Service": "HidUsb", "ConfigManagerErrorCode": 0},
        ]
        devs = sdr.parse_windows_devices(json.dumps(rows))
        self.assertEqual(len(devs), 1)
        self.assertTrue(devs[0]["driver_ok"])
        self.assertEqual(devs[0]["driver"], "WinUSB")

    def test_windows_dvb_driver_no_driver_and_unplugged(self):
        dvb = [{"Name": "RTL2832UUSB", "PNPDeviceID": "USB\\VID_0BDA&PID_2838&MI_00\\x", "Service": "RTL2832UBDA", "ConfigManagerErrorCode": 0}]
        self.assertFalse(sdr.parse_windows_devices(json.dumps(dvb))[0]["driver_ok"])
        none = [{"Name": "Bulk-In, Interface", "PNPDeviceID": "USB\\VID_0BDA&PID_2838&MI_00\\x", "Service": None, "ConfigManagerErrorCode": 28}]
        d = sdr.parse_windows_devices(json.dumps(none))[0]
        self.assertFalse(d["driver_ok"])
        self.assertEqual(d["error_code"], 28)
        gone = [{"Name": "Bulk-In, Interface", "PNPDeviceID": "USB\\VID_0BDA&PID_2838&MI_00\\x", "Service": "WinUSB", "ConfigManagerErrorCode": 45}]
        self.assertEqual(sdr.parse_windows_devices(json.dumps(gone)), [])
        only_parent = [{"Name": "USB Composite Device", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\1", "Service": "usbccgp", "ConfigManagerErrorCode": 0}]
        d = sdr.parse_windows_devices(json.dumps(only_parent))[0]
        self.assertFalse(d["driver_ok"])
        self.assertEqual(sdr.parse_windows_devices(""), [])
        self.assertEqual(sdr.parse_windows_devices("not json"), [])
        single = {"Name": "Bulk-In, Interface", "PNPDeviceID": "USB\\VID_0BDA&PID_2832\\9", "Service": "WinUSB", "ConfigManagerErrorCode": 0}
        self.assertTrue(sdr.parse_windows_devices(json.dumps(single))[0]["driver_ok"])

    @unittest.skipIf(os.name == "nt", "sysfs names (1-2:1.0) cannot be files on Windows")
    def test_linux_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = root / "1-2"
            dev.mkdir()
            (dev / "idVendor").write_text("0bda\n")
            (dev / "idProduct").write_text("2838\n")
            (dev / "product").write_text("RTL2838UHIDIR\n")
            (dev / "serial").write_text("00000001\n")
            drivers = root / "drivers" / "dvb_usb_rtl28xxu"
            drivers.mkdir(parents=True)
            iface = dev / "1-2:1.0"           # interfaces live inside the device directory, as in /sys
            iface.mkdir()
            try:
                (iface / "driver").symlink_to(drivers)
            except (OSError, NotImplementedError):
                self.skipTest("no symlinks here")
            (root / "1-3").mkdir()
            (root / "1-3" / "idVendor").write_text("046d\n")
            (root / "1-3" / "idProduct").write_text("c077\n")
            devs = sdr.usb_devices_linux(root)
            self.assertEqual(len(devs), 1)
            self.assertEqual(devs[0]["driver"], "dvb_usb_rtl28xxu")
            self.assertFalse(devs[0]["driver_ok"])
            self.assertEqual(devs[0]["product"], "RTL2838UHIDIR")

    def test_rtl_test_output(self):
        ok = sdr.parse_rtl_test("Found 1 device(s):\n  0:  Realtek, RTL2838UHIDIR, SN: 00000001\nFound Rafael Micro R828D tuner\n"
                                "RTL-SDR Blog V4 Detected\nSupported gain values (3): 0.0 20.7 49.6 \n")
        self.assertEqual((ok["found"], ok["tuner"], ok["v4"], ok["gains"], ok["error"]), (1, "Rafael Micro R828D", True, [0.0, 20.7, 49.6], ""))
        self.assertEqual(sdr.parse_rtl_test("No supported devices found.")["error"], "no-device")
        self.assertEqual(sdr.parse_rtl_test("usb_claim_interface error -6")["error"], "busy")
        self.assertEqual(sdr.parse_rtl_test("usb_open error -12\nPlease fix the device permissions")["error"], "driver")
        self.assertEqual(sdr.parse_rtl_test("usb_open error -3\nPlease fix the device permissions")["error"], "permission")

    def test_advice_walks_the_person_through_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            rx = sdr.Receiver(Path(tmp), sdr_dir=str(Path(tmp) / "none"), usb_lister=lambda: [])
            with mock.patch.object(sdr.shutil, "which", return_value=None):
                st = rx.status()
            self.assertEqual(st["state"], "no-tools")
            tools = {"rtl_fm": "x", "rtl_test": "x"}
            rx.windows = True
            self.assertEqual(rx.advice(tools, [], {})[0], "unplugged")
            dvb = [dict(PLUGGED[0], driver="RTL2832UBDA", driver_ok=False)]
            state, head, steps = rx.advice(tools, dvb, {})
            self.assertEqual(state, "driver")
            self.assertTrue(any("Zadig" in s for s in steps))
            self.assertTrue(any("Interface 0" in s for s in steps))
            self.assertEqual(rx.advice(tools, PLUGGED, {"error": "busy", "found": 1})[0], "busy")
            state, head, _ = rx.advice(tools, PLUGGED, {"found": 1, "v4": True, "tuner": "Rafael Micro R828D"})
            self.assertEqual(state, "ready")
            self.assertIn("V4", head)
            rx.windows = False
            linux_dvb = [dict(PLUGGED[0], driver="dvb_usb_rtl28xxu", driver_ok=False)]
            state, _, steps = rx.advice(tools, linux_dvb, {})
            self.assertEqual(state, "driver")
            self.assertTrue(any("blacklist dvb_usb_rtl28xxu" in s for s in steps))

    def test_uhf_cb_channels(self):
        self.assertEqual(sdr.uhf_cb_channel(5), 476_525_000)
        self.assertEqual(sdr.uhf_cb_channel(35), 477_275_000)
        self.assertEqual(sdr.uhf_cb_channel(40), 477_400_000)
        self.assertEqual(sdr.uhf_cb_channel(41), 476_437_500)
        self.assertEqual(sdr.uhf_cb_channel(80), 477_412_500)
        with self.assertRaises(ValueError):
            sdr.uhf_cb_channel(81)
        p = sdr.presets()
        self.assertEqual(len(p["cb"]), 80)
        self.assertEqual(p["cb"][4]["note"], "emergency")


class AdsbTests(unittest.TestCase):
    def test_identification(self):
        m = sdr.decode_frame("8D4840D6202CC371C32CE0576098")
        self.assertEqual((m["icao"], m["tc"], m["callsign"]), ("4840D6", 4, "KLM1023"))

    def test_crc_rejects_damaged_and_short_frames(self):
        self.assertEqual(sdr.mode_s_crc(bytes.fromhex("8D4840D6202CC371C32CE0576098")), 0)
        self.assertIsNone(sdr.decode_frame("8D4840D6202CC371C32CE0576099"))
        self.assertIsNone(sdr.decode_frame("5D4840D6E1F7A4"))
        self.assertIsNone(sdr.decode_frame("garbage"))

    def test_global_cpr_position_and_altitude(self):
        even = sdr.decode_frame("8D40621D58C382D690C8AC2863A7")
        odd = sdr.decode_frame("8D40621D58C386435CC412692AD6")
        self.assertEqual((even["altitude_ft"], even["odd"], odd["odd"]), (38000, False, True))
        lat, lon = sdr.cpr_global(even["cpr"], odd["cpr"], newest_odd=False)
        self.assertAlmostEqual(lat, 52.25720, places=4)
        self.assertAlmostEqual(lon, 3.91937, places=4)
        lat, lon = sdr.cpr_local(even["cpr"], False, 52.258, 3.918)
        self.assertAlmostEqual(lat, 52.25720, places=4)
        self.assertAlmostEqual(lon, 3.91937, places=4)
        self.assertEqual(sdr.cpr_nl(0), 59)
        self.assertEqual(sdr.cpr_nl(52.2572), 36)
        self.assertEqual(sdr.cpr_nl(88), 1)

    def test_velocity(self):
        v = sdr.decode_frame("8D485020994409940838175B284F")
        self.assertAlmostEqual(v["speed_kt"], 159.20, places=1)
        self.assertAlmostEqual(v["track"], 182.88, places=1)
        self.assertEqual(v["vertical_fpm"], -832)

    def test_table_pairs_frames_and_forgets_old_aircraft(self):
        now = [1000.0]
        t = sdr.AircraftTable(clock=lambda: now[0])
        for f in ("*8D40621D58C382D690C8AC2863A7;", "*8D40621D58C386435CC412692AD6;", "*8D4840D6202CC371C32CE0576098;"):
            t.feed(f)
        rows = {r["icao"]: r for r in t.snapshot()}
        self.assertAlmostEqual(rows["40621D"]["lat"], 52.2658, places=3)    # odd frame newest
        self.assertEqual(rows["4840D6"]["callsign"], "KLM1023")
        self.assertNotIn("lat", rows["4840D6"])
        t.feed("*8D4840D6202CC371C32CE0576099;")
        self.assertEqual(t.bad, 1)
        now[0] += 500
        self.assertEqual(t.snapshot(), [])

    def test_pairs_too_far_apart_in_time_are_not_combined(self):
        now = [0.0]
        t = sdr.AircraftTable(clock=lambda: now[0])
        t.feed("*8D40621D58C382D690C8AC2863A7;")
        now[0] = 30.0
        t.feed("*8D40621D58C386435CC412692AD6;")
        self.assertNotIn("lat", t.snapshot()[0])


class ScanParsingTests(unittest.TestCase):
    def test_rtl_power_rows_peaks_and_downsampling(self):
        rows = ["2026-11-30, 14:00:00, 100000000, 100500000, 50000.00, 10, -40, -41, -40, -12, -40, -40, -41, -40, -39, -40",
                "2026-11-30, 14:00:01, 100500000, 101000000, 50000.00, 10, -40, -40, -40, -40, -40, -15, -40, -40, -40, nan",
                "junk line"]
        f, d = sdr.parse_rtl_power(rows)
        self.assertEqual(len(f), 19)
        self.assertEqual(f, sorted(f))
        peaks = sdr.find_peaks(f, d, 100_000)
        self.assertEqual([p["hz"] for p in peaks], [100_200_000, 100_800_000])
        self.assertGreater(peaks[0]["above_floor_db"], 20)
        many = list(range(5000))
        ds = sdr.downsample([float(x) for x in many], [float(x % 7) for x in many], 100)
        self.assertEqual(len(ds), 100)
        self.assertTrue(all(v[1] == 6.0 for v in ds))


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.tools = fake_tools(self.tmp / "tools")
        self.log = self.tmp / "argv.log"
        self.pids = self.tmp / "pids.log"
        self.env = mock.patch.dict(os.environ, {"FAKE_SDR_LOG": str(self.log), "FAKE_SDR_PIDS": str(self.pids), "FAKE_SDR_STATE": "ok",
                                                "FAKE_SDR_PEAKS": "96100000,103900000"})
        self.env.start()
        self.rx = sdr.Receiver(self.tmp / "state", sdr_dir=str(self.tools), usb_lister=lambda: list(PLUGGED))

    def tearDown(self):
        self.rx.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def runs(self, tool=None, count=1):
        """argv of every fake tool run so far; with tool, wait until that tool has started count times."""
        def read():
            return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []
        if tool:
            wait_for(lambda: sum(1 for r in read() if r[0] == tool) >= count, 10)
            return [r for r in read() if r[0] == tool]
        return read()

    def test_ready_status_from_the_probe(self):
        st = self.rx.status(check=True)
        self.assertEqual(st["state"], "ready", st)
        self.assertIn("V4", st["headline"])
        self.assertEqual(len(st["probe"]["gains"]), 29)
        self.assertTrue(all(st["tools"].values()))

    def test_listen_streams_audio_records_and_retunes(self):
        self.rx.status(check=True)
        d = self.rx.listen(476_525_000, "nfm", squelch=40, gain=29.7, ppm=-3)
        self.assertEqual((d["mode"], d["rate"]), ("nfm", 24000))
        argv = self.runs("rtl_fm")[-1]
        self.assertEqual(argv[argv.index("-f") + 1], "476525000")
        self.assertEqual(argv[argv.index("-g") + 1], "29.7")
        self.assertEqual(argv[argv.index("-p") + 1], "-3")
        self.assertEqual(argv[argv.index("-l") + 1], "40")
        self.assertEqual(argv[-1], "-")
        q, rate = self.rx.subscribe()
        chunk = q.get(timeout=10)
        self.assertGreater(len(chunk), 1000)
        self.assertEqual(len(chunk) % 2, 0)
        self.assertTrue(wait_for(lambda: self.rx.status()["level_db"] > -30, 5), self.rx.status()["level_db"])
        rec = self.rx.record(True)
        self.assertTrue(rec["name"].endswith("-476.5250MHz-nfm.wav"))
        time.sleep(0.6)
        with self.assertRaises(sdr.SdrError):
            self.rx.recording_path(rec["name"])                  # still being written
        self.rx.record(False)
        listed = self.rx.recordings()
        self.assertEqual(listed[0]["name"], rec["name"])
        with wave.open(str(self.rx.recording_path(rec["name"])), "rb") as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (24000, 1, 2))
            self.assertGreater(w.getnframes(), 2400)
        # retuning ends the old stream for its listeners and starts a new rtl_fm
        self.rx.listen(98_500_000, "wfm")
        while True:
            item = q.get(timeout=10)
            if item is None:
                break
        self.assertEqual(self.rx.status()["detail"]["rate"], 32000)
        self.assertEqual(len(self.runs("rtl_fm", 2)), 2)
        self.assertNotIn("-l", self.runs("rtl_fm", 2)[-1])        # no squelch on broadcast FM
        self.rx.stop()
        self.assertEqual(self.rx.status()["mode"], "idle")
        self.rx.delete_recording(rec["name"])
        self.assertEqual(self.rx.recordings(), [])
        self.assertEqual(self.rx.settings["last"], {"hz": 98_500_000, "mode": "wfm"})
        again = sdr.Receiver(self.tmp / "state", sdr_dir=str(self.tools), usb_lister=lambda: [])
        self.assertEqual(again.settings["ppm"], -3)                # settings survive a restart

    def test_validation(self):
        with self.assertRaises(sdr.SdrError):
            self.rx.listen(5_000_000_000, "nfm")
        with self.assertRaises(sdr.SdrError):
            self.rx.listen(476_525_000, "morse")
        with self.assertRaises(sdr.SdrError):
            self.rx.listen(7_100_000, "wfm")
        with self.assertRaises(sdr.SdrError):
            self.rx.subscribe()
        with self.assertRaises(sdr.SdrError):
            self.rx.record(True)
        with self.assertRaises(sdr.SdrError):
            self.rx.update_settings({"ppm": 999})
        with self.assertRaises(sdr.SdrError):
            self.rx.recording_path("../../etc/passwd.wav")
        with self.assertRaises(sdr.SdrError):
            self.rx.scan("", 100_000_000, 300_000_000)

    def test_hf_uses_direct_sampling_unless_v4(self):
        self.rx._probe = (time.monotonic(), {"v4": False})
        self.rx.listen(7_100_000, "lsb")
        self.assertIn("direct2", self.runs("rtl_fm")[-1])
        self.rx.stop()
        self.rx._probe = (time.monotonic(), {"v4": True})
        self.rx.listen(7_100_000, "lsb")
        self.assertNotIn("direct2", self.runs("rtl_fm", 2)[-1])

    def test_band_scan_finds_the_strong_stations(self):
        d = self.rx.scan("fm")
        self.assertEqual(d["hops"], 11)
        view = wait_for(lambda: (lambda v: v if not v["running"] and v["result"] else None)(self.rx.scan_view()), 20)
        self.assertTrue(view, self.rx.scan_view())
        res = view["result"]
        self.assertEqual({p["hz"] for p in res["peaks"]}, {96_100_000, 103_900_000})
        self.assertEqual(res["listen_mode"], "wfm")
        self.assertLessEqual(len(res["spectrum"]), 900)
        self.assertEqual(self.rx.status()["mode"], "idle")      # rtl_power exits after one sweep
        self.assertEqual(self.rx.status()["error"], "")
        argv = self.runs("rtl_power")[-1]
        self.assertEqual(argv[:3], ["rtl_power", "-f", "87500000:108000000:50000"])
        self.assertIn("-1", argv)

    def test_aircraft(self):
        self.rx.track_aircraft((52.0, 4.0))
        view = wait_for(lambda: (lambda v: v if {"4840D6", "485020", "40621D"} <= {a["icao"] for a in v["aircraft"]}
                                 and any("lat" in a for a in v["aircraft"]) and v["bad_frames"] else None)(self.rx.aircraft_view()), 10)
        self.assertTrue(view)
        planes = {a["icao"]: a for a in view["aircraft"]}
        self.assertEqual(planes["4840D6"]["callsign"], "KLM1023")
        self.assertAlmostEqual(planes["485020"]["speed_kt"], 159.2, places=1)
        self.assertEqual(planes["40621D"]["altitude_ft"], 38000)
        self.assertGreater(view["bad_frames"], 0)

    def test_sensors(self):
        self.rx.listen_sensors()
        view = wait_for(lambda: (lambda v: v if len(v["devices"]) == 2 else None)(self.rx.sensors_view()), 10)
        self.assertTrue(view)
        self.assertEqual({d["model"] for d in view["devices"]}, {"Acurite-Tower", "Fineoffset-WH51"})
        self.assertEqual(self.runs("rtl_433")[-1][:3], ["rtl_433", "-F", "json"])

    def test_stop_ends_the_tool_itself_not_just_its_wrapper(self):
        # On Windows the fake tools run as cmd.exe -> python, like a .cmd wrapper around a real tool; stopping must end
        # the process that holds the dongle, or the next activity finds it busy.
        self.rx.listen_sensors()
        line = wait_for(lambda: self.pids.exists() and next((x for x in self.pids.read_text().splitlines()
                                                             if x.startswith("rtl_433 ")), None), 10)
        self.assertTrue(line)
        pid = int(line.split()[1])
        self.assertTrue(alive(pid))
        self.rx.stop()
        self.assertTrue(wait_for(lambda: not alive(pid), 10), f"rtl_433 (pid {pid}) still running after stop")
        self.assertEqual(self.rx.status()["mode"], "idle")

    def test_one_activity_at_a_time(self):
        self.rx.listen(156_800_000, "nfm")
        q, _ = self.rx.subscribe()
        self.rx.track_aircraft()
        ended = False
        deadline = time.time() + 5
        while time.time() < deadline:
            if q.get(timeout=5) is None:
                ended = True
                break
        self.assertTrue(ended, "the listener was not told the channel ended")
        self.assertEqual(self.rx.status()["mode"], "aircraft")
        self.assertEqual(len(self.runs("rtl_adsb")), 1)

    def test_unplugged_dongle_reports_why_it_stopped(self):
        with mock.patch.dict(os.environ, {"FAKE_SDR_STATE": "none"}):
            self.rx.listen(476_525_000, "nfm")
            self.assertTrue(wait_for(lambda: self.rx.status()["mode"] == "idle", 10))
        self.assertIn("not plugged in", self.rx.status()["error"])

    def test_busy_dongle(self):
        with mock.patch.dict(os.environ, {"FAKE_SDR_STATE": "busy"}):
            st = self.rx.status(check=True)
        self.assertEqual(st["state"], "busy")

    def test_favourites(self):
        favs = self.rx.add_favourite("Home repeater", 477_275_000, "nfm")
        self.assertEqual(favs, [{"name": "Home repeater", "hz": 477_275_000, "mode": "nfm"}])
        self.rx.add_favourite("Home repeater renamed", 477_275_000, "nfm")
        self.assertEqual(len(self.rx.settings["favourites"]), 1)
        self.assertEqual(self.rx.remove_favourite(0), [])
        with self.assertRaises(sdr.SdrError):
            self.rx.add_favourite("", 1, "nfm")


class ReceiverApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        tools = fake_tools(cls.tmp / "tools")
        cls.env = mock.patch.dict(os.environ, {"BLACKBOX_SDR_DIR": str(tools), "FAKE_SDR_STATE": "ok",
                                               "BLACKBOX_STATE_DIR": str(cls.tmp / "state"), "FAKE_SDR_PEAKS": "476525000"})
        cls.env.start()
        cls.host = app.Blackbox(str(cls.tmp / "app.sqlite3"), token=TOKEN, kiwix_url="http://127.0.0.1:9",
                                ollama_url="http://127.0.0.1:9")
        cls.host.receiver.usb_lister = lambda: list(PLUGGED)
        cls.server = app.Server(("127.0.0.1", 0), cls.host)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.host.receiver.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tearDown(self):
        self.host.receiver.stop()

    def call(self, path, body=None, method=None, token=True, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": "Bearer " + TOKEN} if token else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method or ("POST" if data is not None else "GET"))
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                payload = r.read()
                return r.status, (payload if raw else json.loads(payload))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_status_check_and_presets(self):
        code, st = self.call("/api/sdr/check", {})
        self.assertEqual((code, st["state"]), (200, "ready"))
        code, p = self.call("/api/sdr/presets")
        self.assertEqual(code, 200)
        self.assertEqual(p["groups"][0]["items"][0]["hz"], 476_525_000)
        self.assertIn("fm", p["bands"])
        self.assertEqual(self.call("/api/sdr/status", token=False)[0], 401)

    def test_listen_audio_stream_record_and_download(self):
        code, d = self.call("/api/sdr/listen", {"mhz": 476.525, "mode": "nfm", "gain": "auto"})
        self.assertEqual((code, d["hz"]), (200, 476_525_000))
        req = urllib.request.Request(self.base + "/api/sdr/audio", headers={"Authorization": "Bearer " + TOKEN})
        with urllib.request.urlopen(req, timeout=15) as r:
            self.assertEqual(r.headers["X-Sample-Rate"], "24000")
            self.assertEqual(r.headers["Content-Type"], "application/octet-stream")
            first = r.read(9600)
        self.assertEqual(len(first), 9600)
        code, rec = self.call("/api/sdr/record", {"on": True})
        self.assertEqual(code, 200)
        time.sleep(0.5)
        self.call("/api/sdr/record", {"on": False})
        code, listed = self.call("/api/sdr/recordings")
        name = listed["recordings"][0]["name"]
        code, wav = self.call("/api/sdr/recordings/" + name, raw=True)
        self.assertEqual(code, 200)
        self.assertEqual(wav[:4], b"RIFF")
        self.assertEqual(self.call("/api/sdr/recordings/" + name, method="DELETE")[0], 200)
        self.assertEqual(self.call("/api/sdr/recordings/" + name)[0], 404)
        code, st = self.call("/api/sdr/stop", {})
        self.assertEqual(st["mode"], "idle")
        self.assertEqual(self.call("/api/sdr/audio")[0], 409)

    def test_scan_aircraft_settings_and_favourites(self):
        self.assertEqual(self.call("/api/sdr/scan", {"band": "uhfcb"})[0], 202)
        view = wait_for(lambda: (lambda v: v if not v["running"] and v["result"] else None)(self.call("/api/sdr/scan")[1]), 20)
        self.assertIn(476_525_000, [p["hz"] for p in view["result"]["peaks"]])
        self.assertEqual(self.call("/api/sdr/aircraft", {"lat": 52.0, "lon": 4.0})[0], 202)
        planes = wait_for(lambda: self.call("/api/sdr/aircraft")[1]["aircraft"], 10)
        self.assertTrue(planes)
        code, s = self.call("/api/sdr/settings", {"ppm": 12, "gain": 40.2}, method="PATCH")
        self.assertEqual((code, s["ppm"], s["gain"]), (200, 12, 40.2))
        self.assertEqual(self.call("/api/sdr/settings", {"ppm": 1000}, method="PATCH")[0], 400)
        code, f = self.call("/api/sdr/favourites", {"name": "Ch 18", "mhz": 476.85, "mode": "nfm"})
        self.assertEqual((code, f["favourites"][0]["hz"]), (201, 476_850_000))
        self.assertEqual(self.call("/api/sdr/favourites/0", method="DELETE")[1], {"favourites": []})
        self.assertEqual(self.call("/api/sdr/favourites/7", method="DELETE")[0], 404)

    def test_bad_requests(self):
        for body in ({"mhz": 9000, "mode": "nfm"}, {"mhz": "abc", "mode": "nfm"}, {"mhz": 476.525, "mode": "cw"},
                     {"mode": "nfm"}, {"mhz": True, "mode": "nfm"}):
            self.assertEqual(self.call("/api/sdr/listen", body)[0], 400, body)
        self.assertEqual(self.call("/api/sdr/scan", {"band": "nope"})[0], 400)
        self.assertEqual(self.call("/api/sdr/record", {"on": "yes"})[0], 400)
        self.assertEqual(self.call("/api/sdr/listen", {"mhz": 476.525, "mode": "nfm"}, token=False)[0], 401)
        self.assertEqual(self.call("/api/sdr/recordings/..%2F..%2Fapp.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
