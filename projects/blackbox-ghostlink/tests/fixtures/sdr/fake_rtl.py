"""A stand-in for the rtl-sdr tools (rtl_test, rtl_fm, rtl_power, rtl_adsb, rtl_433) for tests.

    python fake_rtl.py <tool> [the tool's own arguments]

FAKE_SDR_STATE: ok (default) | none (no dongle) | busy (another program has it)
FAKE_SDR_LOG:   a file each run appends its argv to (JSON, one line per run)
FAKE_SDR_PEAKS: comma-separated Hz values rtl_power reports as strong carriers
FAKE_SDR_PIDS:  a file each run appends "<tool> <pid>" to, so tests can check the tool really stopped
"""
import json
import math
import os
import struct
import sys
import time

tool, args = sys.argv[1], sys.argv[2:]
state = os.environ.get("FAKE_SDR_STATE", "ok")
if os.environ.get("FAKE_SDR_LOG"):
    with open(os.environ["FAKE_SDR_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps([tool] + args) + "\n")
if os.environ.get("FAKE_SDR_PIDS"):
    with open(os.environ["FAKE_SDR_PIDS"], "a", encoding="utf-8") as f:
        f.write(f"{tool} {os.getpid()}\n")
err = sys.stderr
out = sys.stdout.buffer

FOUND = "Found 1 device(s):\n  0:  Realtek, RTL2838UHIDIR, SN: 00000001\n\nUsing device 0: Generic RTL2832U OEM\n"
if state == "none":
    err.write("No supported devices found.\n")
    sys.exit(1)
if state == "busy":
    err.write(FOUND + "usb_claim_interface error -6\nFailed to open rtlsdr device #0.\n")
    sys.exit(1)


def arg(flag, default=None):
    return args[args.index(flag) + 1] if flag in args else default


def rate_of(text):
    text = str(text).lower()
    return int(float(text[:-1]) * 1000) if text.endswith("k") else int(float(text))


if tool == "rtl_test":
    gains = "0.0 0.9 1.4 2.7 3.7 7.7 8.7 12.5 14.4 15.7 16.6 19.7 20.7 22.9 25.4 28.0 29.7 32.8 33.8 36.4 37.2 38.6 40.2 42.1 43.4 43.9 44.5 48.0 49.6"
    err.write(FOUND + "Found Rafael Micro R828D tuner\nRTL-SDR Blog V4 Detected\n"
              f"Supported gain values (29): {gains} \nSampling at 2048000 S/s.\nNo E4000 tuner found, aborting.\n")
    sys.exit(0)

if tool == "rtl_fm":
    rate = rate_of(arg("-r", arg("-s", "24k")))
    err.write(FOUND + "Found Rafael Micro R828D tuner\nTuner gain set to automatic.\nTuned to %s Hz.\n" % arg("-f"))
    err.flush()
    n = 0
    chunk = rate // 20
    while True:
        frames = struct.pack("<%dh" % chunk, *(int(8000 * math.sin(2 * math.pi * 1000 * (n + i) / rate)) for i in range(chunk)))
        n += chunk
        try:
            out.write(frames)
            out.flush()
        except (BrokenPipeError, OSError):
            sys.exit(0)
        time.sleep(0.05)

if tool == "rtl_power":
    start, stop, step = (float(x) for x in arg("-f").split(":"))
    peaks = [float(p) for p in os.environ.get("FAKE_SDR_PEAKS", "").split(",") if p]
    hop = 2_000_000.0
    low = start
    while low < stop:
        high = min(low + hop, stop)
        bins = max(1, int((high - low) / step))
        dbs = []
        for i in range(bins):
            f = low + i * step
            db = -42.0 + 0.3 * math.sin(i)
            for p in peaks:
                if abs(f - p) < step:
                    db = -12.0
            dbs.append(f"{db:.2f}")
        sys.stdout.write(f"2026-11-30, 14:00:00, {int(low)}, {int(high)}, {step:.2f}, 100, " + ", ".join(dbs) + "\n")
        sys.stdout.flush()
        low = high
        time.sleep(0.02)
    sys.exit(0)

if tool == "rtl_adsb":
    frames = ["*8D4840D6202CC371C32CE0576098;", "*8D40621D58C382D690C8AC2863A7;", "*8D40621D58C386435CC412692AD6;",
              "*8D485020994409940838175B284F;", "*8D4840D6202CC371C32CE0576099;", "*5D4840D6E1F7A4;"]
    while True:
        for fr in frames:
            sys.stdout.write(fr + "\n")
            sys.stdout.flush()
            time.sleep(0.02)
        time.sleep(0.3)

if tool == "rtl_433":
    events = [{"time": "2026-11-30T14:00:00", "model": "Acurite-Tower", "id": 1234, "channel": "A", "temperature_C": 21.5,
               "humidity": 48, "battery_ok": 1},
              {"time": "2026-11-30T14:00:05", "model": "Fineoffset-WH51", "id": "0d1a2b", "moisture": 37}]
    for e in events:
        sys.stdout.write(json.dumps(e) + "\n")
        sys.stdout.flush()
    while True:
        time.sleep(1)

err.write(f"fake_rtl: unknown tool {tool}\n")
sys.exit(2)
