#!/usr/bin/env python3
"""End-to-end check of blackbox_up.py against a real Vault (acceptance tests K1, K4, K6, K8).

    python tools/launcher_smoke.py --vault E:\\BLACKBOX
    python tools/launcher_smoke.py --vault /media/blackbox/VAULT --services kiwix,ollama,app --expect-model

Starts the launcher on free ports, waits until it reports ready, asks a question through /api/ask,
opens the first cited source, then stops the launcher the way a user would (SIGTERM or Ctrl+Break)
and checks that every service it started has gone. Exit code 0 only if every step passed.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(url: str, payload=None, timeout: float = 30, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=dict(headers or {}, **(
        {"Content-Type": "application/json"} if data else {})))
    with OPENER.open(req, timeout=timeout) as resp:
        return resp.status, dict(resp.headers.items()), resp.read()


def closed(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) != 0


def vault_processes(vault: str):
    """{pid: command line} of processes whose command line mentions the Vault (Linux /proc); None elsewhere."""
    if not Path("/proc").is_dir():
        return None
    real = str(Path(vault).resolve())
    found = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit() and int(entry.name) != os.getpid():
            try:
                cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if real in cmd and "launcher_smoke" not in cmd:
                found[int(entry.name)] = cmd
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", required=True)
    ap.add_argument("--services", default="kiwix,app")
    ap.add_argument("--question", default="How do I make drinking water safe?")
    ap.add_argument("--expect-model", action="store_true", help="require a model-written, cited answer")
    ap.add_argument("--timeout", type=float, default=900)
    args = ap.parse_args()
    ports = {"app": free_port(), "kiwix": free_port(), "ollama": free_port()}
    argv = [sys.executable, str(ROOT / "blackbox_up.py"), "--vault", args.vault, "--services", args.services,
            "--port", str(ports["app"]), "--kiwix-port", str(ports["kiwix"]), "--ollama-port", str(ports["ollama"])]
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    before = vault_processes(args.vault)    # services already running from this Vault are not ours to judge
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, **kwargs)
    lines: "queue.Queue[str]" = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l.decode(errors="replace").rstrip()) for l in proc.stdout],
                     daemon=True).start()
    results = {"ports": ports, "steps": []}

    def step(name, ok, detail=""):
        results["steps"].append({"step": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'} {name} {detail}", flush=True)
        return bool(ok)

    ok = True
    try:
        deadline = time.monotonic() + args.timeout
        ready = False
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                line = lines.get(timeout=1)
            except queue.Empty:
                continue
            print("  | " + line, flush=True)
            if "BLACKBOX is ready" in line:
                ready = True
                break
        if not step("launcher ready", ready):
            return 1
        base = f"http://127.0.0.1:{ports['app']}"
        _, _, raw = call(base + "/api/library/status")
        status = json.loads(raw)
        ok &= step("library status lists ZIMs", status["kiwix"]["reachable"] and status["kiwix"]["books"],
                   f"{len(status['kiwix']['books'])} ZIM(s), index={status['documents'].get('documents')}")
        if "ollama" in args.services:
            ok &= step("answer model available", status["ollama"]["chat_model"], str(status["ollama"]["chat_model"]))
        started = time.monotonic()
        _, _, raw = call(base + "/api/ask", {"question": args.question, "use_model": args.expect_model}, timeout=600)
        answer = json.loads(raw)
        n = len(answer["sources"])
        refs = [r for s in answer["sentences"] for r in s["refs"]]
        ok &= step("cited answer", n and refs and all(1 <= r <= n for r in refs),
                   f"mode={answer['mode']} sources={n} in {time.monotonic() - started:.1f}s")
        if args.expect_model:
            ok &= step("model wrote the answer", answer["mode"] == "model", answer.get("model") or str(answer["notes"]))
        url = next((s["url"] for s in answer["sources"] if s.get("url")), None)
        if url:
            code, headers, body = call(base + url.split("#")[0], headers={"Range": "bytes=0-4095"})
            ok &= step("cited source opens", code in (200, 206) and body, f"HTTP {code} {headers.get('Content-Type')}")
        else:
            ok &= step("cited source opens", False, "no linkable source in the answer")
        print("  answer: " + answer["answer"][:400], flush=True)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as err:
        ok = step("requests", False, repr(err))
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.send_signal(signal.SIGTERM)
            try:
                code = proc.wait(60)
            except subprocess.TimeoutExpired:
                proc.kill()
                code = None
            while not lines.empty():
                print("  | " + lines.get(), flush=True)
            ok &= step("launcher stops cleanly", code == 0, f"exit code {code}")
        time.sleep(1)
        wanted = [s for s in args.services.split(",") if s in ports]
        ok &= step("every service stopped", all(closed(ports[s]) for s in wanted),
                   ", ".join(f"{s}:{'closed' if closed(ports[s]) else 'OPEN'}" for s in wanted))
        if before is not None:              # Linux: nothing the launcher started may survive (model runners too)
            left = [f"{pid}: {cmd[:80]}" for pid, cmd in vault_processes(args.vault).items() if pid not in before]
            ok &= step("no process left running from the Vault", not left, "; ".join(left[:3]))
    print(json.dumps({"ok": bool(ok), **results}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
