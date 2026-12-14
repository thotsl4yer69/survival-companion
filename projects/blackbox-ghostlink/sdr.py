"""sdr - the BLACKBOX receiver: a USB RTL-SDR dongle, receive only.

One dongle does one thing at a time, so one Receiver object owns it:

    listen    rtl_fm demodulates a channel; 16-bit mono PCM is fanned out to every browser that is listening
              (and to a WAV recording when one is running)
    scan      rtl_power sweeps a band once; the page gets a spectrum and the strongest channels
    aircraft  rtl_adsb hands over raw Mode S frames; this module decodes ADS-B (identity, CPR position,
              altitude, velocity) and keeps a table the map can draw
    sensors   rtl_433 (when installed) decodes 433 MHz weather stations, tyre sensors and the like

The tools come from the Vault (runtimes/windows-amd64/rtl-sdr-64bit-*.zip, unpacked by the launcher into
BLACKBOX_SDR_DIR), or from PATH (apt install rtl-sdr rtl-433 on the Orin). Finding the dongle and its driver
does not need the tools: USB is read from sysfs on Linux and from Windows' device list on Windows, so the page
can say exactly what is missing (plug it in, install the WinUSB driver with Zadig, unload the DVB-T driver).

An RTL-SDR cannot transmit. Nothing here opens a network connection.
"""
from __future__ import annotations

import collections
import json
import math
import os
import queue
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path
from typing import Callable, Deque, Dict, Iterable, List, Optional, Tuple

# ----------------------------------------------------------------------------------------------- reference data

# RTL2832U dongles librtlsdr knows (vendor, product): name. The first two are by far the most common.
KNOWN_USB = {
    (0x0BDA, 0x2838): "RTL2838 (RTL-SDR Blog V3/V4 and most dongles)",
    (0x0BDA, 0x2832): "RTL2832U",
    (0x0CCD, 0x00A9): "Terratec Cinergy T Stick Black",
    (0x0CCD, 0x00B3): "Terratec NOXON DAB/DAB+",
    (0x0CCD, 0x00D3): "Terratec Cinergy T Stick RC (Rev.3)",
    (0x185B, 0x0620): "Compro Videomate U620F",
    (0x185B, 0x0650): "Compro Videomate U650F",
    (0x1F4D, 0xB803): "GTek T803",
    (0x1B80, 0xD3A4): "Twintech UT-40",
    (0x1D19, 0x1101): "Dexatek DK DVB-T",
    (0x1554, 0x5020): "PixelView PV-DT235U",
    (0x15F4, 0x0131): "HanfTek DAB+FM+DVB-T",
    (0x0458, 0x707F): "Genius TVGo DVB-T03",
}

# rtl_fm settings per mode: (arguments, output sample rate). Arguments mirror rtl_fm's own presets.
MODES = {
    "wfm": (["-M", "fm", "-s", "170k", "-o", "4", "-A", "fast", "-r", "32k", "-E", "deemp"], 32000),
    "nfm": (["-M", "fm", "-s", "12k", "-r", "24k"], 24000),
    "am": (["-M", "am", "-s", "12k", "-r", "24k", "-E", "dc"], 24000),
    "usb": (["-M", "usb", "-s", "12k", "-r", "24k"], 24000),
    "lsb": (["-M", "lsb", "-s", "12k", "-r", "24k"], 24000),
}
MODE_LABELS = {"wfm": "FM broadcast", "nfm": "Narrow FM", "am": "AM", "usb": "Upper sideband", "lsb": "Lower sideband"}

# Bands the page can sweep: (label, start Hz, stop Hz, bin Hz, channel grid Hz, listening mode)
BANDS = {
    "fm": ("FM broadcast (87.5-108 MHz)", 87_500_000, 108_000_000, 50_000, 100_000, "wfm"),
    "uhfcb": ("UHF CB (476.4-477.4 MHz)", 476_400_000, 477_425_000, 6_250, 12_500, "nfm"),
    "marine": ("Marine VHF (156-162 MHz)", 156_000_000, 162_050_000, 12_500, 25_000, "nfm"),
    "air": ("Air band (118-137 MHz)", 118_000_000, 137_000_000, 12_500, 25_000, "am"),
    "2m": ("2 m amateur (144-148 MHz)", 144_000_000, 148_000_000, 12_500, 12_500, "nfm"),
    "70cm": ("70 cm amateur (430-450 MHz)", 430_000_000, 450_000_000, 12_500, 12_500, "nfm"),
}


def uhf_cb_channel(n: int) -> int:
    """UHF CB channel 1-80 to Hz (Australian 80-channel plan, 12.5 kHz steps)."""
    if 1 <= n <= 40:
        return 476_425_000 + (n - 1) * 25_000
    if 41 <= n <= 80:
        return 476_437_500 + (n - 41) * 25_000
    raise ValueError("UHF CB channels are 1 to 80")


# 5 and 35 (emergency) and 22/23 (data only) are set by the ACMA class licence; 11 (calling) and 40 (road) are the
# customary uses the licence and radio makers describe; 10 and 18 are common custom only.
CB_NOTES = {5: "emergency", 35: "emergency (repeater input)", 11: "calling", 18: "caravans (custom)",
            10: "4WD convoys (custom)", 40: "road (trucks)", 22: "data only, no voice", 23: "data only, no voice",
            61: "reserved", 62: "reserved", 63: "reserved"}
for _n in list(range(1, 9)) + list(range(41, 49)):
    CB_NOTES.setdefault(_n, "repeater output")
for _n in list(range(31, 39)) + list(range(71, 79)):
    CB_NOTES.setdefault(_n, "repeater input")

PRESETS = [
    {"group": "Emergency and safety", "items": [
        {"name": "UHF CB 5", "note": "Emergency", "hz": uhf_cb_channel(5), "mode": "nfm"},
        {"name": "UHF CB 35", "note": "Emergency, repeater input", "hz": uhf_cb_channel(35), "mode": "nfm"},
        {"name": "Marine 16", "note": "Distress, safety and calling", "hz": 156_800_000, "mode": "nfm"},
        {"name": "Marine 67", "note": "Safety calls and weather broadcasts", "hz": 156_375_000, "mode": "nfm"},
        {"name": "Air 121.5", "note": "Aviation emergency", "hz": 121_500_000, "mode": "am"},
    ]},
    {"group": "UHF CB", "items": [
        {"name": "UHF CB 40", "note": "Road and trucks", "hz": uhf_cb_channel(40), "mode": "nfm"},
        {"name": "UHF CB 18", "note": "Caravans (by custom)", "hz": uhf_cb_channel(18), "mode": "nfm"},
        {"name": "UHF CB 10", "note": "4WD convoys (by custom)", "hz": uhf_cb_channel(10), "mode": "nfm"},
        {"name": "UHF CB 11", "note": "Calling", "hz": uhf_cb_channel(11), "mode": "nfm"},
    ]},
    {"group": "Air and amateur", "items": [
        {"name": "Air 123.45", "note": "Air to air", "hz": 123_450_000, "mode": "am"},
        {"name": "APRS 145.175", "note": "Amateur packet (data tones)", "hz": 145_175_000, "mode": "nfm"},
    ]},
]

LIMITS = (500_000, 1_766_000_000)        # what an R820T/R828D tunes (V4 and direct sampling add HF below)
HF_LIMIT = 28_800_000
MAX_RECORDING_BYTES = 2_000_000_000


class SdrError(ValueError):
    """A request the receiver cannot do (shown to the person as is)."""


# ----------------------------------------------------------------------------------------------- tools and USB

TOOL_NAMES = ("rtl_test", "rtl_fm", "rtl_power", "rtl_adsb", "rtl_433")


def find_tool(name: str, sdr_dir: Optional[str] = None) -> Optional[str]:
    """The Vault's unpacked tools first (BLACKBOX_SDR_DIR), then PATH."""
    explicit = os.environ.get("BLACKBOX_RTL433") if name == "rtl_433" else None
    if explicit and Path(explicit).is_file():
        return explicit
    folder = sdr_dir if sdr_dir is not None else os.environ.get("BLACKBOX_SDR_DIR", "")
    names = [name + ".exe", name + ".cmd", name] if os.name == "nt" else [name]
    if folder:
        for n in names:
            p = Path(folder) / n
            if p.is_file() and (os.name == "nt" or os.access(p, os.X_OK)):
                return str(p)
    for n in names:
        found = shutil.which(n)
        if found:
            return found
    return None


def _no_window() -> dict:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def end_process(proc: subprocess.Popen, grace: float = 3.0) -> None:
    """Stop a tool and anything it started. A tool run through a .cmd/.bat wrapper or a Python launcher on Windows is
    a grandchild of the process we hold; TerminateProcess on the wrapper alone would leave it holding the dongle."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, **_no_window())
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.terminate()
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=grace)
    except OSError:
        pass


def usb_devices_linux(root: Path = Path("/sys/bus/usb/devices")) -> List[dict]:
    out = []
    if not root.is_dir():
        return out
    for dev in sorted(root.iterdir()):
        try:
            vid = int((dev / "idVendor").read_text().strip(), 16)
            pid = int((dev / "idProduct").read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        if (vid, pid) not in KNOWN_USB:
            continue
        def read(name):
            try:
                return (dev / name).read_text(errors="replace").strip()
            except OSError:
                return ""
        driver = ""
        for iface in sorted(dev.glob(dev.name + ":*")):
            link = iface / "driver"
            if link.exists():
                driver = os.path.basename(os.path.realpath(link))
                break
        out.append({"vid": f"{vid:04x}", "pid": f"{pid:04x}", "name": KNOWN_USB[(vid, pid)],
                    "product": read("product"), "manufacturer": read("manufacturer"), "serial": read("serial"),
                    "driver": driver, "driver_ok": driver in ("", "usbfs"), "where": dev.name})
    return out


WINDOWS_QUERY = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPDeviceID -like 'USB\\VID_*' } | "
    "Select-Object Name,PNPDeviceID,Service,ConfigManagerErrorCode | ConvertTo-Json -Compress")


def parse_windows_devices(raw: str) -> List[dict]:
    """Win32_PnPEntity rows (JSON) to RTL-SDR devices. Interface 0 (MI_00) is the one that needs WinUSB."""
    try:
        rows = json.loads(raw or "[]")
    except ValueError:
        return []
    if isinstance(rows, dict):
        rows = [rows]
    found: Dict[str, dict] = {}
    for row in rows:
        pnp = str(row.get("PNPDeviceID") or "")
        m = re.match(r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(&MI_(\d\d))?\\(.*)", pnp, re.I)
        if not m:
            continue
        vid, pid = int(m.group(1), 16), int(m.group(2), 16)
        if (vid, pid) not in KNOWN_USB:
            continue
        iface = m.group(4)
        if row.get("ConfigManagerErrorCode") == 45:        # remembered but not plugged in
            continue
        key = f"{vid:04x}:{pid:04x}"
        dev = found.setdefault(key, {"vid": f"{vid:04x}", "pid": f"{pid:04x}", "name": KNOWN_USB[(vid, pid)],
                                     "product": "", "driver": "", "driver_ok": False, "where": pnp, "error_code": 0})
        if iface is None and dev["driver"]:
            continue                                        # the composite parent (usbccgp) says nothing useful
        if iface not in (None, "00"):
            continue
        service = str(row.get("Service") or "")
        if iface is None and service.lower() == "usbccgp":
            continue
        dev.update(product=str(row.get("Name") or ""), driver=service, where=pnp,
                   error_code=int(row.get("ConfigManagerErrorCode") or 0))
        dev["driver_ok"] = service.lower() in ("winusb", "libusbk", "libusb0") and dev["error_code"] == 0
    for dev in found.values():
        if not dev["driver"] and not dev["error_code"]:
            dev["error_code"] = 28                          # no interface-0 row with a driver: Windows has none
    return list(found.values())


def usb_devices_windows(timeout: float = 12.0) -> List[dict]:
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_QUERY],
                              capture_output=True, text=True, timeout=timeout, **_no_window())
    except (OSError, subprocess.TimeoutExpired):
        return []
    return parse_windows_devices(proc.stdout)


def usb_devices() -> List[dict]:
    if os.name == "nt":
        return usb_devices_windows()
    if sys.platform.startswith("linux"):
        return usb_devices_linux()
    return []


def parse_rtl_test(text: str) -> dict:
    """What rtl_test -t printed: device, tuner, gains, or why it could not open the dongle."""
    out: dict = {"found": 0, "tuner": "", "v4": False, "gains": [], "name": "", "error": ""}
    m = re.search(r"Found (\d+) device", text)
    if m:
        out["found"] = int(m.group(1))
    m = re.search(r"^\s*0:\s*(.+)$", text, re.M)
    if m:
        out["name"] = m.group(1).strip()
    m = re.search(r"Found (.+?) tuner", text)
    if m:
        out["tuner"] = m.group(1).strip()
    out["v4"] = "Blog V4" in text
    m = re.search(r"Supported gain values \(\d+\):\s*([0-9. ]+)", text)
    if m:
        out["gains"] = [float(g) for g in m.group(1).split()]
    if "No supported devices found" in text:
        out["error"] = "no-device"
    elif re.search(r"usb_claim_interface error -6|LIBUSB_ERROR_BUSY|Device or resource busy", text):
        out["error"] = "busy"
    elif re.search(r"usb_open error -12|LIBUSB_ERROR_NOT_SUPPORTED", text):
        out["error"] = "driver"
    elif re.search(r"usb_open error -3|LIBUSB_ERROR_ACCESS|permissions", text):
        out["error"] = "permission"
    elif re.search(r"Failed to open rtlsdr device", text):
        out["error"] = "open-failed"
    return out


# ----------------------------------------------------------------------------------------------- ADS-B decoder

CRC_POLY = 0xFFF409
CHARSET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ##### ###############0123456789######"


def mode_s_crc(frame: bytes) -> int:
    """Remainder of the Mode S parity check over the whole frame: 0 for an intact DF17/18 squitter."""
    bits = int.from_bytes(frame, "big")
    n = len(frame) * 8
    poly = (1 << 24) | CRC_POLY
    for i in range(n - 1, 23, -1):
        if bits & (1 << i):
            bits ^= poly << (i - 24)
    return bits & 0xFFFFFF


def cpr_nl(lat: float) -> int:
    """Number of longitude zones at a latitude (ICAO Annex 10 closed form, NZ = 15)."""
    if lat == 0:
        return 59
    a = abs(lat)
    if a == 87:
        return 2
    if a > 87:
        return 1
    nz = 15
    t = 1 - math.cos(math.pi / (2 * nz))
    return int(math.floor(2 * math.pi / math.acos(1 - t / (math.cos(math.pi / 180 * a) ** 2))))


def cpr_global(even: Tuple[int, int], odd: Tuple[int, int], newest_odd: bool) -> Optional[Tuple[float, float]]:
    """Airborne position from an even and an odd frame (17-bit CPR values). None if they straddle a zone edge."""
    lat_e, lon_e = even[0] / 131072, even[1] / 131072
    lat_o, lon_o = odd[0] / 131072, odd[1] / 131072
    j = math.floor(59 * lat_e - 60 * lat_o + 0.5)
    rlat_e = 360 / 60 * ((j % 60) + lat_e)
    rlat_o = 360 / 59 * ((j % 59) + lat_o)
    if rlat_e >= 270:
        rlat_e -= 360
    if rlat_o >= 270:
        rlat_o -= 360
    if cpr_nl(rlat_e) != cpr_nl(rlat_o):
        return None
    lat = rlat_o if newest_odd else rlat_e
    nl = cpr_nl(lat)
    ni = max(nl - (1 if newest_odd else 0), 1)
    m = math.floor(lon_e * (nl - 1) - lon_o * nl + 0.5)
    lon = 360 / ni * ((m % ni) + (lon_o if newest_odd else lon_e))
    if lon >= 180:
        lon -= 360
    return lat, lon


def cpr_local(cpr: Tuple[int, int], odd: bool, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    """Position from one frame and a reference within about 180 nautical miles."""
    lat_c, lon_c = cpr[0] / 131072, cpr[1] / 131072
    dlat = 360 / (59 if odd else 60)
    j = math.floor(ref_lat / dlat) + math.floor(0.5 + (ref_lat % dlat) / dlat - lat_c)
    lat = dlat * (j + lat_c)
    dlon = 360 / max(cpr_nl(lat) - (1 if odd else 0), 1)
    m = math.floor(ref_lon / dlon) + math.floor(0.5 + (ref_lon % dlon) / dlon - lon_c)
    lon = dlon * (m + lon_c)
    return lat, lon


def decode_frame(hexframe: str) -> Optional[dict]:
    """One DF17/DF18 extended squitter to a dict, or None for anything else or a damaged frame."""
    h = hexframe.strip().strip("*;@").strip()
    if len(h) != 28 or not re.fullmatch(r"[0-9A-Fa-f]{28}", h):
        return None
    frame = bytes.fromhex(h)
    df = frame[0] >> 3
    if df not in (17, 18) or mode_s_crc(frame) != 0:
        return None
    icao = frame[1:4].hex().upper()
    me = int.from_bytes(frame[4:11], "big")           # 56 bits

    def bits(start: int, length: int) -> int:          # 1-based bit positions inside ME, as the standard numbers them
        return (me >> (56 - (start - 1) - length)) & ((1 << length) - 1)

    tc = bits(1, 5)
    out: dict = {"icao": icao, "df": df, "tc": tc}
    if 1 <= tc <= 4:
        name = "".join(CHARSET[bits(9 + 6 * i, 6)] for i in range(8))
        out["callsign"] = name.replace("#", "").strip()
        out["type"] = "ident"
    elif 9 <= tc <= 18 or 20 <= tc <= 22:
        out["type"] = "position"
        alt = bits(9, 12)
        if 9 <= tc <= 18 and alt:
            if alt & 0x10:                                 # Q bit: 25 ft steps
                n = ((alt & 0xFE0) >> 1) | (alt & 0x0F)
                out["altitude_ft"] = n * 25 - 1000
        elif 20 <= tc <= 22 and alt:
            out["altitude_ft"] = round(alt * 3.28084)      # GNSS height in metres
        out["odd"] = bool(bits(22, 1))
        out["cpr"] = (bits(23, 17), bits(40, 17))
    elif tc == 19:
        st = bits(6, 3)
        if st in (1, 2):
            s_ew, v_ew = bits(14, 1), bits(15, 10)
            s_ns, v_ns = bits(25, 1), bits(26, 10)
            if v_ew and v_ns:
                scale = 4 if st == 2 else 1
                vx = (v_ew - 1) * scale * (-1 if s_ew else 1)
                vy = (v_ns - 1) * scale * (-1 if s_ns else 1)
                out["speed_kt"] = math.hypot(vx, vy)
                out["track"] = (math.degrees(math.atan2(vx, vy)) + 360) % 360
            s_vr, vr = bits(37, 1), bits(38, 9)
            if vr:
                out["vertical_fpm"] = (vr - 1) * 64 * (-1 if s_vr else 1)
            out["type"] = "velocity"
        else:
            out["type"] = "velocity-air"
    else:
        out["type"] = "other"
    return out


class AircraftTable:
    """Aircraft heard in the last few minutes, built up frame by frame."""

    PAIR_SECONDS = 10.0
    FORGET_SECONDS = 180.0

    def __init__(self, ref: Optional[Tuple[float, float]] = None, clock: Callable[[], float] = time.monotonic):
        self.planes: Dict[str, dict] = {}
        self.ref = ref
        self.clock = clock
        self.frames = 0
        self.bad = 0
        self.lock = threading.Lock()

    def feed(self, line: str) -> Optional[dict]:
        msg = decode_frame(line)
        with self.lock:
            if msg is None:
                if line.strip().startswith("*"):
                    self.bad += 1
                return None
            self.frames += 1
            now = self.clock()
            p = self.planes.setdefault(msg["icao"], {"icao": msg["icao"], "messages": 0, "first": now})
            p["messages"] += 1
            p["seen"] = now
            kind = msg["type"]
            if kind == "ident":
                p["callsign"] = msg["callsign"]
            elif kind == "velocity":
                for k in ("speed_kt", "track", "vertical_fpm"):
                    if k in msg:
                        p[k] = msg[k]
            elif kind == "position":
                if "altitude_ft" in msg:
                    p["altitude_ft"] = msg["altitude_ft"]
                self._position(p, msg, now)
            return msg

    def _position(self, p: dict, msg: dict, now: float) -> None:
        slot = "odd" if msg["odd"] else "even"
        p[slot] = (msg["cpr"], now)
        pos = None
        other = p.get("even" if msg["odd"] else "odd")
        if "lat" in p and now - p.get("pos_time", 0) < 60:
            pos = cpr_local(msg["cpr"], msg["odd"], p["lat"], p["lon"])
            if abs(pos[0] - p["lat"]) > 2 or abs(pos[1] - p["lon"]) > 2:
                pos = None
        if pos is None and other and now - other[1] <= self.PAIR_SECONDS:
            even = msg["cpr"] if not msg["odd"] else other[0]
            odd = msg["cpr"] if msg["odd"] else other[0]
            pos = cpr_global(even, odd, newest_odd=msg["odd"])
        if pos is None and self.ref and "lat" not in p:
            guess = cpr_local(msg["cpr"], msg["odd"], *self.ref)
            # Without a pair, a single frame is only trusted close to the receiver (it is ambiguous beyond ~180 NM).
            if abs(guess[0] - self.ref[0]) < 2.5 and abs(guess[1] - self.ref[1]) < 3.5:
                pos = guess
        if pos and -90 <= pos[0] <= 90 and -180 <= pos[1] <= 180:
            p["lat"], p["lon"], p["pos_time"] = round(pos[0], 5), round(pos[1], 5), now

    def snapshot(self) -> List[dict]:
        now = self.clock()
        with self.lock:
            for icao in [k for k, v in self.planes.items() if now - v["seen"] > self.FORGET_SECONDS]:
                del self.planes[icao]
            rows = []
            for p in self.planes.values():
                row = {k: p[k] for k in ("icao", "callsign", "altitude_ft", "speed_kt", "track", "vertical_fpm",
                                          "lat", "lon", "messages") if k in p}
                for k in ("speed_kt", "track"):
                    if k in row:
                        row[k] = round(row[k], 1)
                row["age_s"] = round(now - p["seen"], 1)
                row["position_age_s"] = round(now - p["pos_time"], 1) if "pos_time" in p else None
                rows.append(row)
        rows.sort(key=lambda r: r["age_s"])
        return rows


# ----------------------------------------------------------------------------------------------- band scan

def parse_rtl_power(lines: Iterable[str]) -> Tuple[List[float], List[float]]:
    """rtl_power CSV rows (date, time, Hz low, Hz high, Hz step, samples, dB...) to sorted (Hz, dB) lists."""
    points: Dict[int, float] = {}
    for line in lines:
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 7:
            continue
        try:
            low, step = float(parts[2]), float(parts[4])
            dbs = [float(x) for x in parts[6:] if x and x.lower() != "nan"]
        except ValueError:
            continue
        for i, db in enumerate(dbs):
            if math.isfinite(db):
                points[int(round(low + i * step))] = db
    freqs = sorted(points)
    return [float(f) for f in freqs], [points[f] for f in freqs]


def find_peaks(freqs: List[float], dbs: List[float], grid: int, threshold_db: float = 6.0, limit: int = 25) -> List[dict]:
    """Channels standing clear of the noise floor, snapped to the band's channel grid."""
    if len(dbs) < 5:
        return []
    floor = statistics.median(dbs)
    best: Dict[int, Tuple[float, float]] = {}
    for f, db in zip(freqs, dbs):
        if db < floor + threshold_db:
            continue
        ch = int(round(f / grid) * grid)
        if ch not in best or db > best[ch][0]:
            best[ch] = (db, f)
    # keep only local maxima: a strong carrier leaks into neighbouring channels
    peaks = []
    for ch, (db, _) in best.items():
        if all(best.get(ch + d * grid, (-999,))[0] <= db for d in (-2, -1, 1, 2)):
            peaks.append({"hz": ch, "db": round(db, 1), "above_floor_db": round(db - floor, 1)})
    peaks.sort(key=lambda p: -p["db"])
    return peaks[:limit]


def downsample(freqs: List[float], dbs: List[float], n: int = 900) -> List[List[float]]:
    if len(freqs) <= n:
        return [[f, round(d, 1)] for f, d in zip(freqs, dbs)]
    out = []
    size = len(freqs) / n
    for i in range(n):
        a, b = int(i * size), max(int((i + 1) * size), int(i * size) + 1)
        seg = dbs[a:b]
        k = max(range(len(seg)), key=seg.__getitem__)
        out.append([freqs[a + k], round(seg[k], 1)])
    return out


# ----------------------------------------------------------------------------------------------- the receiver

def _clean_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")[:80]


class Receiver:
    """Owns the dongle. Every public method is safe to call from any request thread."""

    PROBE_TTL = 20.0
    USB_TTL = 10.0

    def __init__(self, state_dir: Path, *, sdr_dir: Optional[str] = None, zadig: Optional[str] = None,
                 usb_lister: Callable[[], List[dict]] = usb_devices, reference: Callable[[], Optional[Tuple[float, float]]] = lambda: None):
        self.dir = Path(state_dir) / "receiver"
        self.recordings_dir = self.dir / "recordings"
        self.sdr_dir = sdr_dir if sdr_dir is not None else os.environ.get("BLACKBOX_SDR_DIR", "")
        self.zadig = zadig if zadig is not None else os.environ.get("BLACKBOX_ZADIG", "")
        self.usb_lister = usb_lister
        self.reference = reference
        self.windows = os.name == "nt"
        self.lock = threading.RLock()
        self.proc: Optional[subprocess.Popen] = None
        self.mode = "idle"
        self.detail: dict = {}
        self.error = ""
        self.started = 0.0
        self.stderr_tail: Deque[str] = collections.deque(maxlen=40)
        self.listeners: List["queue.Queue[Optional[bytes]]"] = []
        self.level_db = -120.0
        self.recorder: Optional[wave.Wave_write] = None
        self.recording: Optional[dict] = None
        self.scan_result: Optional[dict] = None
        self.aircraft: Optional[AircraftTable] = None
        self.sensors: Deque[dict] = collections.deque(maxlen=300)
        self._usb: Tuple[float, List[dict]] = (0.0, [])
        self._usb_refreshing = threading.Event()
        self._probe: Tuple[float, dict] = (0.0, {})
        self._generation = 0
        self.settings = self._load_settings()

    # ---- settings (gain, ppm, last channel, favourites) survive restarts
    def _settings_path(self) -> Path:
        return self.dir / "settings.json"

    def _load_settings(self) -> dict:
        base = {"gain": None, "ppm": 0, "squelch": 0, "last": None, "favourites": []}
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                base.update({k: data[k] for k in base if k in data})
        except (OSError, ValueError):
            pass
        return base

    def _save_settings(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self._settings_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")
        os.replace(tmp, self._settings_path())

    def update_settings(self, data: dict) -> dict:
        with self.lock:
            if "gain" in data:
                g = data["gain"]
                if g in (None, "", "auto"):
                    self.settings["gain"] = None
                else:
                    g = float(g)
                    if not (0 <= g <= 60):
                        raise SdrError("Gain is 0 to 60 dB, or auto")
                    self.settings["gain"] = g
            if "ppm" in data:
                ppm = int(data["ppm"])
                if not (-200 <= ppm <= 200):
                    raise SdrError("Frequency correction is -200 to 200 ppm")
                self.settings["ppm"] = ppm
            if "squelch" in data:
                sq = int(data["squelch"])
                if not (0 <= sq <= 1000):
                    raise SdrError("Squelch is 0 (off) to 1000")
                self.settings["squelch"] = sq
            self._save_settings()
            return dict(self.settings)

    def add_favourite(self, name: str, hz: int, mode: str) -> List[dict]:
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
        if not name:
            raise SdrError("Give the channel a name")
        hz = self._check_hz(int(hz))
        if mode not in MODES:
            raise SdrError("Unknown mode")
        with self.lock:
            favs = [f for f in self.settings["favourites"] if f.get("hz") != hz or f.get("mode") != mode]
            favs.append({"name": name, "hz": hz, "mode": mode})
            self.settings["favourites"] = favs[-40:]
            self._save_settings()
            return list(self.settings["favourites"])

    def remove_favourite(self, index: int) -> List[dict]:
        with self.lock:
            favs = self.settings["favourites"]
            if not (0 <= index < len(favs)):
                raise SdrError("No such favourite")
            del favs[index]
            self._save_settings()
            return list(favs)

    # ---- finding the dongle
    def tools(self) -> Dict[str, Optional[str]]:
        return {name: find_tool(name, self.sdr_dir) for name in TOOL_NAMES}

    def usb(self, force: bool = False) -> List[dict]:
        """USB devices. Asking Windows takes a second or two, so a stale list is refreshed in the background
        and the last answer is returned meanwhile; force (Check again) waits for a fresh one."""
        stamp, devices = self._usb
        if force or stamp == 0.0:
            devices = self.usb_lister()
            self._usb = (time.monotonic(), devices)
            return devices
        if time.monotonic() - stamp >= self.USB_TTL and not self._usb_refreshing.is_set():
            self._usb_refreshing.set()

            def refresh():
                try:
                    self._usb = (time.monotonic(), self.usb_lister())
                finally:
                    self._usb_refreshing.clear()
            threading.Thread(target=refresh, daemon=True, name="sdr-usb").start()
        return devices

    def probe(self, force: bool = False) -> dict:
        """Run rtl_test -t (only while the dongle is idle). Cached for a short while."""
        with self.lock:
            if self.mode != "idle":
                return self._probe[1]
            if not force and time.monotonic() - self._probe[0] < self.PROBE_TTL:
                return self._probe[1]
        tool = find_tool("rtl_test", self.sdr_dir)
        if not tool:
            result = {"ran": False}
        else:
            try:
                proc = subprocess.run([tool, "-t"], capture_output=True, text=True, timeout=8, errors="replace",
                                      **_no_window())
                text = (proc.stdout or "") + "\n" + (proc.stderr or "")
            except subprocess.TimeoutExpired as exc:
                text = (exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                text += (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            except OSError as exc:
                text = f"could not run rtl_test: {exc}"
            result = dict(parse_rtl_test(text), ran=True, output=text[-1500:])
        self._probe = (time.monotonic(), result)
        return result

    def advice(self, tools: dict, devices: List[dict], probe: dict) -> Tuple[str, str, List[str]]:
        """(state, headline, steps): what the person sees at the top of the Receiver page."""
        windows = self.windows
        if not tools.get("rtl_fm"):
            if windows:
                return ("no-tools", "The receiver tools are not installed",
                        ["They come with the Vault: on the Forge PC run FORGE.cmd fetch <Vault> --only rt-rtlsdr-windows "
                         "rt-rtl433-windows, then restart BLACKBOX.",
                         "Or put rtl_fm.exe, rtl_power.exe, rtl_test.exe and rtl_adsb.exe (with their DLLs) in a folder "
                         "and set BLACKBOX_SDR_DIR to it."])
            return ("no-tools", "The receiver tools are not installed",
                    ["On the Orin or Linux: sudo apt install rtl-sdr rtl-433, then restart BLACKBOX."])
        if not devices and not probe.get("found"):
            return ("unplugged", "No RTL-SDR is plugged in",
                    ["Plug the dongle straight into a USB port (an unpowered hub can starve it), with its antenna attached.",
                     "Press Check again. It shows here within a few seconds."])
        dev = devices[0] if devices else {}
        if windows and devices and not dev.get("driver_ok"):
            drv = dev.get("driver") or "no driver"
            steps = ["Windows has the dongle on " + ("the TV-tuner (DVB-T) driver" if drv and drv.lower().startswith("rtl")
                                                     else drv) + "; it needs the WinUSB driver once.",
                     ("Run Zadig (in the Vault: " + self.zadig + "). Windows asks for administrator approval.")
                     if self.zadig and Path(self.zadig).is_file()
                     else "Get Zadig from zadig.akeo.ie on a connected computer (one small program) and run it; "
                          "Windows asks for administrator approval.",
                     "In Zadig: Options > List All Devices, choose \"Bulk-In, Interface (Interface 0)\", "
                     "make sure the driver on the right is WinUSB, then Replace Driver (or Install Driver).",
                     "Unplug the dongle, plug it back in, and press Check again."]
            return ("driver", "Install the WinUSB driver for the dongle (one time)", steps)
        if not windows and dev.get("driver") == "dvb_usb_rtl28xxu":
            return ("driver", "Linux has the dongle on its TV-tuner driver",
                    ["Run: echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtlsdr.conf",
                     "Then: sudo modprobe -r dvb_usb_rtl28xxu (or reboot), unplug and replug the dongle, and press Check again."])
        err = probe.get("error")
        if err == "busy":
            return ("busy", "Another program is using the dongle",
                    ["Close SDR#, SDR++, dump1090 or any other radio program, then press Check again."])
        if err == "permission":
            return ("permission", "This user cannot open the dongle",
                    ["On Linux install the rtl-sdr package (it adds the udev rule), add yourself to the plugdev group, "
                     "log out and in, then replug the dongle."])
        if err == "driver":
            return ("driver", "The dongle's driver is not WinUSB",
                    ["Run Zadig as below: Options > List All Devices, Bulk-In, Interface (Interface 0), WinUSB, Replace Driver."])
        if err in ("no-device", "open-failed") and not devices:
            return ("unplugged", "No RTL-SDR answered", ["Replug the dongle and press Check again."])
        name = "RTL-SDR Blog V4" if probe.get("v4") else (probe.get("name") or dev.get("product") or dev.get("name") or "RTL-SDR")
        tuner = probe.get("tuner")
        return ("ready", f"Ready: {name}" + (f" ({tuner} tuner)" if tuner else ""), [])

    def status(self, check: bool = False) -> dict:
        tools = self.tools()
        busy_now = self.mode != "idle"
        devices = self._usb[1] if busy_now else self.usb(force=check)
        probe = self.probe(force=check) if tools.get("rtl_test") else {}
        state, headline, steps = self.advice(tools, devices, probe)
        with self.lock:
            busy = self.mode
            rec = dict(self.recording) if self.recording else None
            if rec:
                rec["seconds"] = round(rec["bytes"] / 2 / rec["rate"], 1)
            out = {
                "state": state if busy == "idle" else "busy-here", "headline": headline, "steps": steps,
                "mode": busy, "detail": dict(self.detail), "error": self.error,
                "running_s": round(time.monotonic() - self.started, 1) if busy != "idle" else 0,
                "level_db": round(self.level_db, 1) if busy == "listen" else None,
                "recording": rec, "listeners": len(self.listeners),
                "tools": {k: bool(v) for k, v in tools.items()}, "usb": devices,
                "probe": {k: probe.get(k) for k in ("found", "name", "tuner", "v4", "gains", "error")},
                "settings": dict(self.settings), "platform": "windows" if self.windows else sys.platform,
            }
        if busy != "idle":
            out["headline"] = {"listen": "Listening", "scan": "Scanning a band", "aircraft": "Tracking aircraft",
                               "sensors": "Listening to 433 MHz sensors"}.get(busy, headline)
        return out

    # ---- running a tool
    def _check_hz(self, hz: int) -> int:
        if not (LIMITS[0] <= hz <= LIMITS[1]) and not (100_000 <= hz < HF_LIMIT):
            raise SdrError("That frequency is outside what an RTL-SDR receives (0.1 MHz to 1766 MHz)")
        return hz

    def _gain_args(self, gain) -> List[str]:
        return [] if gain is None else ["-g", f"{float(gain):g}"]

    def _start(self, mode: str, argv: List[str], detail: dict, reader: Callable[[subprocess.Popen, int], None]) -> None:
        self.stop()
        with self.lock:
            self._generation += 1
            gen = self._generation
            self.error = ""
            self.stderr_tail.clear()
            try:
                self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             bufsize=0, **_no_window())
            except OSError as exc:
                self.proc = None
                raise SdrError(f"Could not start {Path(argv[0]).name}: {exc}") from None
            self.mode, self.detail, self.started = mode, detail, time.monotonic()
            proc = self.proc
        threading.Thread(target=self._read_stderr, args=(proc,), daemon=True, name="sdr-stderr").start()
        threading.Thread(target=self._run_reader, args=(reader, proc, gen), daemon=True, name=f"sdr-{mode}").start()

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self.stderr_tail.append(line)

    def _run_reader(self, reader, proc: subprocess.Popen, gen: int) -> None:
        try:
            reader(proc, gen)
        except Exception as exc:          # noqa: BLE001 - reported on the page; the tuner is freed below
            self.stderr_tail.append(f"reader stopped: {type(exc).__name__}: {exc}")
        proc.wait()
        time.sleep(0.05)
        with self.lock:
            if gen != self._generation:
                return                     # a newer activity replaced this one; it already cleaned up
            code = proc.returncode
            expected = self.mode == "scan" and code == 0
            if not expected:
                tail = "\n".join(self.stderr_tail)
                diag = parse_rtl_test(tail)
                msg = {"no-device": "The dongle is not plugged in (or Windows cannot see it).",
                       "busy": "Another program is using the dongle.",
                       "driver": "The dongle needs the WinUSB driver (see Check).",
                       "permission": "This user cannot open the dongle."}.get(diag["error"], "")
                self.error = msg or (f"{self.mode} stopped (exit {code}): " + (self.stderr_tail[-1] if self.stderr_tail else "no message"))
            self._finish_locked()

    def _finish_locked(self) -> None:
        if self.recorder:
            self._close_recording_locked()
        for q in self.listeners:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
        self.listeners = []
        self.proc = None
        self.mode = "idle"
        self.level_db = -120.0
        self._probe = (0.0, {})

    def stop(self) -> None:
        with self.lock:
            proc = self.proc
            self._generation += 1
            if proc is None:
                return
            self._finish_locked()
        end_process(proc)

    close = stop

    # ---- listen
    def listen(self, hz: int, mode: str, *, squelch: Optional[int] = None, gain=None, ppm: Optional[int] = None) -> dict:
        tool = find_tool("rtl_fm", self.sdr_dir)
        if not tool:
            raise SdrError("rtl_fm is not installed (see Check)")
        if mode not in MODES:
            raise SdrError("Mode must be one of " + ", ".join(MODES))
        hz = self._check_hz(int(hz))
        if hz < HF_LIMIT and mode == "wfm":
            raise SdrError("FM broadcast is 87.5 to 108 MHz; use AM or sideband below 28.8 MHz")
        changes = {k: v for k, v in (("squelch", squelch), ("gain", gain), ("ppm", ppm)) if v is not None}
        if changes:
            self.update_settings(changes)
        args, rate = MODES[mode]
        argv = [tool, "-f", str(hz)] + args + self._gain_args(self.settings["gain"])
        if self.settings["ppm"]:
            argv += ["-p", str(self.settings["ppm"])]
        if self.settings["squelch"] and mode != "wfm":
            argv += ["-l", str(self.settings["squelch"])]
        probe = self._probe[1]
        if hz < HF_LIMIT and not probe.get("v4"):
            argv += ["-E", "direct2"]          # V3 and similar: HF by direct sampling on the Q branch
        argv.append("-")
        detail = {"hz": hz, "mode": mode, "mode_label": MODE_LABELS[mode], "rate": rate}
        with self.lock:
            self.settings["last"] = {"hz": hz, "mode": mode}
        self._save_settings()
        self._start("listen", argv, detail, lambda p, g: self._pump_audio(p, g, rate))
        return detail

    def _pump_audio(self, proc: subprocess.Popen, gen: int, rate: int) -> None:
        chunk = rate // 10 * 2                  # 100 ms of 16-bit mono
        carry = b""
        while True:
            data = proc.stdout.read(chunk)
            if not data:
                return
            data = carry + data
            if len(data) % 2:
                carry, data = data[-1:], data[:-1]
            else:
                carry = b""
            samples = array("h")
            samples.frombytes(data)
            if sys.byteorder == "big":
                samples.byteswap()
            if samples:
                peak = math.sqrt(sum(s * s for s in samples[::4]) / max(1, len(samples[::4])))
                level = 20 * math.log10(max(peak, 1) / 32768)
            else:
                level = -120.0
            with self.lock:
                if gen != self._generation:
                    return
                self.level_db = level if level > self.level_db else self.level_db * 0.7 + level * 0.3
                for q in list(self.listeners):
                    try:
                        q.put_nowait(data)
                    except queue.Full:          # a slow listener skips audio rather than stalling the rest
                        try:
                            q.get_nowait()
                            q.put_nowait(data)
                        except (queue.Empty, queue.Full):
                            pass
                if self.recorder and self.recording:
                    self.recorder.writeframes(data)
                    self.recording["bytes"] += len(data)
                    if self.recording["bytes"] >= MAX_RECORDING_BYTES:
                        self._close_recording_locked()

    def subscribe(self) -> Tuple["queue.Queue[Optional[bytes]]", int]:
        with self.lock:
            if self.mode != "listen":
                raise SdrError("The receiver is not listening to anything")
            q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=30)
            self.listeners.append(q)
            return q, self.detail["rate"]

    def unsubscribe(self, q) -> None:
        with self.lock:
            if q in self.listeners:
                self.listeners.remove(q)

    # ---- recordings
    def record(self, on: bool) -> Optional[dict]:
        with self.lock:
            if not on:
                if self.recorder:
                    self._close_recording_locked()
                return None
            if self.mode != "listen":
                raise SdrError("Start listening first, then record")
            if self.recorder:
                return dict(self.recording)
            self.recordings_dir.mkdir(parents=True, exist_ok=True)
            hz, mode, rate = self.detail["hz"], self.detail["mode"], self.detail["rate"]
            name = _clean_name(time.strftime("%Y%m%d-%H%M%S") + f"-{hz / 1e6:.4f}MHz-{mode}") + ".wav"
            w = wave.open(str(self.recordings_dir / name), "wb")
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            self.recorder = w
            self.recording = {"name": name, "bytes": 0, "rate": rate, "hz": hz, "mode": mode, "started": time.time()}
            return dict(self.recording)

    def _close_recording_locked(self) -> None:
        try:
            if self.recorder:
                self.recorder.close()
        finally:
            self.recorder = None
            self.recording = None

    def recordings(self) -> List[dict]:
        out = []
        if self.recordings_dir.is_dir():
            for p in sorted(self.recordings_dir.glob("*.wav"), reverse=True):
                try:
                    with wave.open(str(p), "rb") as w:
                        seconds = w.getnframes() / max(1, w.getframerate())
                except (wave.Error, EOFError, OSError):
                    seconds = 0
                out.append({"name": p.name, "bytes": p.stat().st_size, "seconds": round(seconds, 1),
                            "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))})
        return out

    def recording_path(self, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}\.wav", name or ""):
            raise SdrError("No such recording")
        p = self.recordings_dir / name
        if not p.is_file():
            raise SdrError("No such recording")
        with self.lock:
            if self.recording and self.recording["name"] == name:
                raise SdrError("That recording is still running; stop it first")
        return p

    def delete_recording(self, name: str) -> None:
        self.recording_path(name).unlink()

    # ---- scan
    def scan(self, band: str = "", start_hz: Optional[int] = None, stop_hz: Optional[int] = None,
             step_hz: Optional[int] = None) -> dict:
        tool = find_tool("rtl_power", self.sdr_dir)
        if not tool:
            raise SdrError("rtl_power is not installed (see Check)")
        if band:
            if band not in BANDS:
                raise SdrError("Unknown band")
            label, start_hz, stop_hz, step_hz, grid, mode = BANDS[band]
        else:
            if start_hz is None or stop_hz is None:
                raise SdrError("Give a band, or a start and stop frequency")
            start_hz, stop_hz = self._check_hz(int(start_hz)), self._check_hz(int(stop_hz))
            if not (0 < stop_hz - start_hz <= 60_000_000):
                raise SdrError("A custom scan covers up to 60 MHz")
            step_hz = int(step_hz or 12_500)
            if not (1_000 <= step_hz <= 1_000_000):
                raise SdrError("Scan step is 1 kHz to 1 MHz")
            label, grid, mode = f"{start_hz / 1e6:.3f}-{stop_hz / 1e6:.3f} MHz", step_hz, "nfm"
        hops = max(1, math.ceil((stop_hz - start_hz) / 2_000_000))
        argv = [tool, "-f", f"{start_hz}:{stop_hz}:{step_hz}", "-i", "1", "-1"] + self._gain_args(self.settings["gain"])
        if self.settings["ppm"]:
            argv += ["-p", str(self.settings["ppm"])]
        argv.append("-")
        detail = {"band": band, "label": label, "start_hz": start_hz, "stop_hz": stop_hz, "step_hz": step_hz,
                  "grid_hz": grid, "listen_mode": mode, "hops": hops, "rows": 0}
        with self.lock:
            self.scan_result = None
        self._start("scan", argv, detail, self._read_scan)
        return detail

    def _read_scan(self, proc: subprocess.Popen, gen: int) -> None:
        lines = []
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("ascii", "replace").strip()
            if line:
                lines.append(line)
                with self.lock:
                    if gen != self._generation:
                        return
                    self.detail["rows"] = len(lines)
        freqs, dbs = parse_rtl_power(lines)
        with self.lock:
            if gen != self._generation:
                return
            d = self.detail
            self.scan_result = {"band": d["band"], "label": d["label"], "start_hz": d["start_hz"], "stop_hz": d["stop_hz"],
                                "listen_mode": d["listen_mode"], "when": time.strftime("%H:%M:%S"),
                                "floor_db": round(statistics.median(dbs), 1) if dbs else None,
                                "spectrum": downsample(freqs, dbs), "peaks": find_peaks(freqs, dbs, d["grid_hz"])}
            if not dbs:
                self.scan_result["note"] = "rtl_power returned no readings"

    def scan_view(self) -> dict:
        with self.lock:
            running = self.mode == "scan"
            progress = None
            if running:
                d = self.detail
                progress = min(99, round(100 * d["rows"] / max(1, d["hops"])))
            return {"running": running, "progress": progress, "result": self.scan_result}

    # ---- aircraft
    def track_aircraft(self, ref: Optional[Tuple[float, float]] = None) -> dict:
        """ref: where the receiver is (lat, lon), so single position frames can be placed straight away."""
        tool = find_tool("rtl_adsb", self.sdr_dir)
        if not tool:
            raise SdrError("rtl_adsb is not installed (see Check)")
        argv = [tool] + self._gain_args(self.settings["gain"] if self.settings["gain"] is not None else 49.6)
        if self.settings["ppm"]:
            argv += ["-p", str(self.settings["ppm"])]
        if ref is None:
            ref = self.reference()
        with self.lock:
            self.aircraft = AircraftTable(ref)
        self._start("aircraft", argv, {"hz": 1_090_000_000, "reference": ref}, self._read_adsb)
        return {"hz": 1_090_000_000}

    def _read_adsb(self, proc: subprocess.Popen, gen: int) -> None:
        table = self.aircraft
        for raw in iter(proc.stdout.readline, b""):
            if gen != self._generation:
                return
            table.feed(raw.decode("ascii", "replace"))

    def aircraft_view(self) -> dict:
        with self.lock:
            table = self.aircraft
            running = self.mode == "aircraft"
        if not table:
            return {"running": running, "aircraft": [], "frames": 0}
        return {"running": running, "aircraft": table.snapshot(), "frames": table.frames, "bad_frames": table.bad}

    # ---- 433 MHz sensors
    def listen_sensors(self) -> dict:
        tool = find_tool("rtl_433", self.sdr_dir)
        if not tool:
            raise SdrError("rtl_433 is not installed. On the Orin: sudo apt install rtl-433. On Windows, put "
                           "rtl_433.exe in the receiver tools folder.")
        argv = [tool, "-F", "json", "-M", "time:iso", "-M", "level"]
        if self.settings["ppm"]:
            argv += ["-p", str(self.settings["ppm"])]
        with self.lock:
            self.sensors.clear()
        self._start("sensors", argv, {"hz": 433_920_000}, self._read_sensors)
        return {"hz": 433_920_000}

    def _read_sensors(self, proc: subprocess.Popen, gen: int) -> None:
        for raw in iter(proc.stdout.readline, b""):
            if gen != self._generation:
                return
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("model"):
                with self.lock:
                    self.sensors.append(event)

    def sensors_view(self) -> dict:
        with self.lock:
            events = list(self.sensors)
            running = self.mode == "sensors"
        latest: Dict[str, dict] = {}
        for e in events:
            key = f"{e.get('model')}|{e.get('id', '')}|{e.get('channel', '')}"
            latest[key] = e
        return {"running": running, "devices": sorted(latest.values(), key=lambda e: str(e.get("time", "")), reverse=True)[:60],
                "events": len(events)}


def presets() -> dict:
    return {"groups": PRESETS, "bands": {k: {"label": v[0], "start_hz": v[1], "stop_hz": v[2], "mode": v[5]} for k, v in BANDS.items()},
            "modes": MODE_LABELS,
            "cb": [{"channel": n, "hz": uhf_cb_channel(n), "note": CB_NOTES.get(n, "")} for n in range(1, 81)]}
