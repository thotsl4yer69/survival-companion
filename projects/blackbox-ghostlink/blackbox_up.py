#!/usr/bin/env python3
"""blackbox_up - start BLACKBOX from a Vault on this machine (Windows desktop or Jetson Orin).

    python blackbox_up.py                       find the Vault, start kiwix-serve, Ollama (if needed) and the app
    python blackbox_up.py --vault E:\\BLACKBOX --open
    python blackbox_up.py --check               show what would run; start nothing
    python blackbox_up.py --services kiwix      only the offline library server (used by the systemd unit)

Runtimes come from the Vault's runtimes/ folder (verified against vault.json before first use) and are
unpacked into a per-user cache, so the Vault itself can stay mounted read-only. Ctrl+C stops everything.
Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import library  # noqa: E402

VERSION = "0.5.2"
SERVICES = ("kiwix", "ollama", "app")
MAX_CMDLINE = 24000
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LaunchError(Exception):
    pass


def log(message: str) -> None:
    print(f"[blackbox] {message}", flush=True)


# --------------------------------------------------------------------------- discovery

def data_dirs() -> Tuple[Path, Path]:
    """(runtime cache, state) directories, outside the Vault."""
    if os.environ.get("BLACKBOX_RUNTIME_DIR"):
        cache = Path(os.environ["BLACKBOX_RUNTIME_DIR"])
    elif os.name == "nt":
        cache = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "BLACKBOX" / "runtime"
    else:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "blackbox" / "runtime"
    if os.environ.get("BLACKBOX_STATE_DIR"):     # logs, Ollama's home, kiwix library.xml, default database
        state = Path(os.environ["BLACKBOX_STATE_DIR"])
    elif os.name == "nt":
        state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "BLACKBOX"
    else:
        state = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "blackbox"
    return cache, state


def candidate_roots() -> List[Path]:
    roots: List[Path] = []
    if os.name == "nt":
        import ctypes
        import string
        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel.SetErrorMode(0x0001 | 0x8000)  # no "insert a disk" dialogs for empty card readers
        mask = kernel.GetLogicalDrives()
        roots = [Path(f"{letter}:\\") for i, letter in enumerate(string.ascii_uppercase) if mask >> i & 1 and i >= 2]
    else:
        for pattern in ("/media/*/*", "/media/*", "/run/media/*/*", "/mnt/*"):
            import glob
            roots += [Path(p) for p in sorted(glob.glob(pattern)) if os.path.isdir(p)]
    return roots


def find_vault(explicit: Optional[str]) -> Optional[Path]:
    if explicit:
        found = library.find_vault(explicit)
        if not found:
            raise LaunchError(f"{explicit} is not a BLACKBOX Vault (no vault.json); run `forge init` first")
        return found
    if os.environ.get("BLACKBOX_VAULT"):
        return find_vault(os.environ["BLACKBOX_VAULT"])
    for root in candidate_roots():
        with contextlib.suppress(OSError):
            found = library.find_vault(str(root))
            if found:
                return found
    return None


def platform_key() -> Optional[str]:
    machine = platform.machine().lower()
    if os.name == "nt":
        return "windows-amd64" if machine in ("amd64", "x86_64") else None
    if sys.platform.startswith("linux"):
        if machine in ("x86_64", "amd64"):
            return "linux-amd64"
        if machine in ("aarch64", "arm64"):
            return "linux-arm64"
    return None


def is_jetson() -> bool:
    if Path("/etc/nv_tegra_release").exists():
        return True
    with contextlib.suppress(OSError):
        return "jetson" in Path("/proc/device-tree/model").read_text(errors="ignore").lower()
    return False


class Vault:
    def __init__(self, root: Path):
        self.root = root
        self.files = library.VaultFiles(root)
        self.index, self.records = self.files.load()

    def path(self, rel: str) -> Path:
        return self.root.joinpath(*rel.split("/"))

    def zims(self) -> List[Path]:
        return [self.path(rel) for rel in sorted(self.records)
                if rel.startswith("knowledge/zim/") and rel.endswith(".zim") and self.path(rel).is_file()]

    def runtime(self, folder: str, prefix: str) -> Optional[Tuple[str, dict]]:
        """Newest tracked archive under runtimes/<folder>/ whose file name starts with prefix."""
        found = sorted((rel, rec) for rel, rec in self.records.items()
                       if rel.startswith(f"runtimes/{folder}/") and rel.rsplit("/", 1)[-1].startswith(prefix))
        return found[-1] if found else None


def receiver_env(vault: Vault, key: Optional[str], cache: Path, notes: List[str], check: bool = False) -> Dict[str, str]:
    """The RTL-SDR tools for the Receiver page: the Vault's Windows build (verified and unpacked like every
    runtime) and Zadig for the one-time WinUSB driver step. On Linux the tools come from the rtl-sdr package."""
    env: Dict[str, str] = {}
    if key != "windows-amd64":
        return env
    found = vault.runtime("windows-amd64", "rtl-sdr-")
    if found:
        if check:
            notes.append(f"receiver tools will be unpacked from {found[0]}")
        else:
            dest = unpack(vault, found[0], found[1], cache)
            tool = next((p for p in sorted(dest.rglob("*"), key=lambda p: len(p.parts))
                         if p.is_file() and p.name.lower() in ("rtl_fm.exe", "rtl_fm")), None)
            if tool:
                env["BLACKBOX_SDR_DIR"] = str(tool.parent)
                notes.append(f"Receiver (RTL-SDR) tools from {found[0]}")
            else:
                notes.append(f"{found[0]} holds no rtl_fm: the Receiver page will ask for the tools")
    else:
        notes.append("no RTL-SDR tools in the Vault (FORGE.cmd fetch <Vault> --only rt-rtlsdr-windows adds them)")
    r433 = vault.runtime("windows-amd64", "rtl_433-win")
    if r433 and not check:
        dest = unpack(vault, r433[0], r433[1], cache)
        tool = next((p for p in sorted(dest.rglob("*"), key=lambda p: len(p.parts))
                     if p.is_file() and p.name.lower() in ("rtl_433.exe", "rtl_433")), None)
        if tool:
            env["BLACKBOX_RTL433"] = str(tool)
    zadig = vault.runtime("windows-amd64", "zadig")
    if zadig and vault.path(zadig[0]).is_file():
        env["BLACKBOX_ZADIG"] = str(vault.path(zadig[0]))
    return env


# --------------------------------------------------------------------------- runtime unpacking

def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _safe_members(tar: tarfile.TarFile, dest: Path):
    for member in tar:
        name = member.name
        while name.startswith("./"):
            name = name[2:]
        name = name.rstrip("/")
        if name in ("", "."):
            continue
        if name.startswith("/") or ".." in Path(name).parts or ":" in name:
            raise LaunchError(f"refused unsafe path in runtime archive: {member.name}")
        target = dest / name
        if member.issym() or member.islnk():
            # Relative links without "..": they can only point inside their own folder's subtree, so no
            # chain of links (a -> ., p -> a/a/../..) can lead out of the runtime folder.
            link = member.linkname.replace("\\", "/")
            if not link or link.startswith("/") or ":" in link or ".." in link.split("/"):
                raise LaunchError(f"refused link in runtime archive: {member.name} -> {member.linkname}")
            if member.islnk() and not _inside(dest, dest / link):
                raise LaunchError(f"refused hard link leaving the runtime folder: {member.name}")
        elif not (member.isfile() or member.isdir()):
            continue   # devices, fifos: never needed
        if not _inside(dest, target.parent):              # resolved against what is on disk right now
            raise LaunchError(f"refused path leaving the runtime folder: {member.name}")
        member.name = name
        yield member


def _extract_tar(stream_or_path, dest: Path, mode: str) -> None:
    with tarfile.open(name=None if not isinstance(stream_or_path, (str, Path)) else str(stream_or_path),
                      fileobj=None if isinstance(stream_or_path, (str, Path)) else stream_or_path, mode=mode) as tar:
        for member in _safe_members(tar, dest):
            if hasattr(tarfile, "data_filter"):
                tar.extract(member, dest, filter="data")       # Python's own guard as a second layer
            else:
                tar.extract(member, dest)


def _extract_zip(path: Path, dest: Path) -> None:
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts or ":" in name:
                raise LaunchError(f"refused unsafe path in runtime archive: {info.filename}")
            target = dest / name
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            mode = info.external_attr >> 16
            if os.name == "posix" and mode & 0o111:
                target.chmod(0o755)


def _extract_zst(path: Path, dest: Path) -> None:
    try:
        from compression import zstd  # type: ignore  # Python 3.14+
        with zstd.open(path, "rb") as stream:
            _extract_tar(stream, dest, "r|")
        return
    except ImportError:
        pass
    tool = shutil.which("zstd") or shutil.which("unzstd")
    if not tool:
        raise LaunchError(f"{path.name} is zstd-compressed and this system has no zstd tool; install it "
                          "(sudo apt install zstd) or use Python 3.14+")
    proc = subprocess.Popen([tool, "-dc", str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        _extract_tar(proc.stdout, dest, "r|")
    finally:
        proc.stdout.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise LaunchError(f"zstd failed on {path.name}: {err.strip()[:200]}")


def unpack(vault: Vault, rel: str, rec: dict, cache: Path, into: Optional[Path] = None) -> Path:
    """Rebuild the executable cache from the verified archive on every launch.

    A writable cache marker is not an integrity boundary: its contents and the
    binaries can both be changed after the previous launch.
    """
    archive = vault.path(rel)
    if not archive.is_file() or archive.stat().st_size != rec["size"]:
        raise LaunchError(f"{rel} is missing or the wrong size; run `forge verify` on the Forge PC")
    dest = into or cache / f"{archive.name.split('.')[0]}-{rec['sha256'][:12]}"
    marker = dest / f".blackbox-unpacked-{rec['sha256'][:12]}"
    log(f"verifying {rel} ({rec['size'] / 2**20:.0f} MiB) before unpacking…")
    digest = hashlib.sha256()
    with open(archive, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != rec["sha256"]:
        raise LaunchError(f"{rel} does not match its SHA-256 in vault.json; run `forge fetch` to repair it")
    staging = dest.with_name(dest.name + ".partial") if into is None else dest
    if into is None:
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        _extract_zip(archive, staging)
    elif name.endswith((".tar.gz", ".tgz")):
        _extract_tar(archive, staging, "r:gz")
    elif name.endswith(".tar.zst"):
        _extract_zst(archive, staging)
    else:
        raise LaunchError(f"unknown runtime archive type: {archive.name}")
    if into is None:
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
    marker = dest / f".blackbox-unpacked-{rec['sha256'][:12]}"
    marker.write_text(rel + "\n", encoding="utf-8")
    return dest


def ollama_env(base_env: dict, models: Path, state: Path, port: int) -> dict:
    """Environment for the Vault's own Ollama: Vault models, loopback only, no cloud, its own home.

    OLLAMA_NO_CLOUD: Ollama 0.40 otherwise fetches a cloud model list from ollama.com at start and every few
    hours. The private home keeps its key and caches out of the user's own ~/.ollama (Ollama reads HOME on
    Linux and USERPROFILE on Windows).
    """
    home = state / "ollama-home"
    home.mkdir(parents=True, exist_ok=True)
    return dict(base_env, OLLAMA_MODELS=str(models), OLLAMA_NOPRUNE="1", OLLAMA_NO_CLOUD="1",
                OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_KEEP_ALIVE="30m", OLLAMA_MAX_LOADED_MODELS="1",
                OLLAMA_NUM_PARALLEL="1", HOME=str(home), USERPROFILE=str(home))


def find_binary(base: Path, name: str) -> Optional[Path]:
    exe = name + (".exe" if os.name == "nt" else "")
    hits = sorted((p for p in base.rglob(exe) if p.is_file()), key=lambda p: len(p.parts))
    if hits and os.name == "posix":
        hits[0].chmod(hits[0].stat().st_mode | 0o755)
    return hits[0] if hits else None


# --------------------------------------------------------------------------- processes

def _kill_with_parent():
    """Linux: children receive SIGTERM if the launcher dies abruptly (no orphaned servers)."""
    if sys.platform.startswith("linux"):
        with contextlib.suppress(Exception):
            import ctypes
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


class _WindowsJob:
    """Windows: a job object that kills every child when the launcher's handle closes (even on a crash)."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        self.k32 = k32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.CreateJobObjectW(None, None)
        if not handle:
            return

        class BasicLimit(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                         "OtherOperationCount", "ReadTransferCount",
                                                         "WriteTransferCount", "OtherTransferCount")]

        class ExtendedLimit(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BasicLimit), ("IoInfo", IoCounters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        info = ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.handle = handle

    def close(self) -> None:
        """Terminate every process still in the job (children of children included)."""
        if self.handle:
            self.k32.TerminateJobObject(self.handle, 1)
            self.k32.CloseHandle(self.handle)
            self.handle = None

    def add(self, proc: subprocess.Popen) -> None:
        if not self.handle:
            return
        ph = self.k32.OpenProcess(0x0001 | 0x0100, False, proc.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
        if ph:
            self.k32.AssignProcessToJobObject(self.handle, ph)
            self.k32.CloseHandle(ph)


def http_ok(url: str, timeout: float = 2.0) -> Optional[bytes]:
    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            return resp.read(1 << 20) if resp.status == 200 else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


class Service:
    def __init__(self, name: str, argv: List[str], env: Dict[str, str], health: str, log_path: Path,
                 start_timeout: float):
        self.name, self.argv, self.env, self.health = name, argv, env, health
        self.log_path, self.start_timeout = log_path, start_timeout
        self.proc: Optional[subprocess.Popen] = None
        self.restarts: List[float] = []
        self.next_start = 0.0
        self.failed = False

    def start(self, job: _WindowsJob) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if self.log_path.is_file() and self.log_path.stat().st_size > (5 << 20):
            self.log_path.replace(self.log_path.with_suffix(".old.log"))
        logf = open(self.log_path, "ab")
        kwargs: dict = {"env": self.env, "stdout": logf, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # CREATE_NO_WINDOW
        else:
            kwargs["preexec_fn"] = _kill_with_parent
            kwargs["start_new_session"] = True
        try:
            self.proc = subprocess.Popen(self.argv, **kwargs)
        finally:
            logf.close()
        job.add(self.proc)

    def wait_healthy(self) -> bool:
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            if self.proc and self.proc.poll() is not None:
                return False
            if http_ok(self.health) is not None:
                return True
            time.sleep(0.4)
        return False

    def stop(self) -> None:
        """Stop the service and everything it started (Ollama's model runners, for example)."""
        proc, self.proc = self.proc, None
        if not proc:
            return
        group = os.name == "posix"           # each service runs in its own session: signal the whole group

        def signal_all(sig):
            with contextlib.suppress(OSError):
                if group:
                    os.killpg(proc.pid, sig)
                elif sig == signal.SIGTERM:
                    proc.terminate()
                else:
                    proc.kill()
        if proc.poll() is None or group:
            signal_all(signal.SIGTERM)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            pass
        if group:
            signal_all(signal.SIGKILL)       # any child that ignored SIGTERM
        elif proc.poll() is None:
            signal_all(signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(5)

    def tail(self, lines: int = 12) -> str:
        with contextlib.suppress(OSError):
            return "\n".join(self.log_path.read_text(errors="replace").splitlines()[-lines:])
        return ""


# --------------------------------------------------------------------------- plan

def build_plan(args, vault: Optional[Vault], cache: Path, state: Path) -> Tuple[List[Service], List[str], dict]:
    """Decide what to start. Returns (services to start, notes, URLs). Unpacks runtimes when needed."""
    wanted = [s.strip() for s in args.services.split(",") if s.strip()]
    unknown = set(wanted) - set(SERVICES)
    if unknown:
        raise LaunchError(f"unknown service(s): {', '.join(sorted(unknown))} (choose from {', '.join(SERVICES)})")
    key = platform_key()
    notes: List[str] = []
    services: List[Service] = []
    logs = state / "logs"
    kiwix_url = f"http://127.0.0.1:{args.kiwix_port}"
    ollama_url = f"http://127.0.0.1:{args.ollama_port}"
    urls = {"kiwix": kiwix_url, "ollama": ollama_url, "app": f"http://{args.host}:{args.port}"}
    base_env = dict(os.environ)
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        base_env.pop(var, None)     # everything here is local; never route it through a proxy

    if "kiwix" in wanted:
        if http_ok(kiwix_url + "/catalog/v2/entries?count=1"):
            if not getattr(args, "reuse_existing_services", False):
                raise LaunchError(f"kiwix-serve already answering at {kiwix_url}; stop it, use a different "
                                  "port, or explicitly choose --reuse-existing-services")
            notes.append(f"WARNING: using existing kiwix-serve at {kiwix_url}; its Vault is not verified")
        elif not vault or not vault.zims():
            notes.append("no ZIM files in the Vault: the offline library will be empty")
        else:
            binary = None
            folder = {"windows-amd64": "windows-amd64", "linux-amd64": "linux-amd64",
                      "linux-arm64": "linux-arm64"}.get(key or "")
            found = vault.runtime(folder, "kiwix-tools") if folder else None
            if found and not args.check:
                binary = find_binary(unpack(vault, found[0], found[1], cache), "kiwix-serve")
            elif found:
                binary = Path("<unpacked from " + found[0] + ">")
            if not binary and shutil.which("kiwix-serve"):
                binary = Path(shutil.which("kiwix-serve"))
            if not binary:
                raise LaunchError(f"no kiwix-serve for {key or platform.machine()}: add the kiwix runtime to the "
                                  "Vault (forge fetch … --only rt-kiwix-…) or install kiwix-tools")
            zims = [str(z) for z in vault.zims()]
            argv = [str(binary), "--address=127.0.0.1", f"--port={args.kiwix_port}", "--blockexternal",
                    "--skipInvalid", f"--attachToProcess={os.getpid()}"]
            if sum(len(z) + 3 for z in zims) > MAX_CMDLINE:
                manage = binary.with_name("kiwix-manage" + (".exe" if os.name == "nt" else ""))
                lib_xml = state / "library.xml"
                if not args.check:
                    lib_xml.unlink(missing_ok=True)
                    for start in range(0, len(zims), 50):
                        subprocess.run([str(manage), str(lib_xml), "add"] + zims[start:start + 50], check=True,
                                       stdout=subprocess.DEVNULL)
                argv += ["--library", str(lib_xml)]
            else:
                argv += zims
            services.append(Service("kiwix", argv, base_env, kiwix_url + "/catalog/v2/entries?count=1",
                                    logs / "kiwix-serve.log", args.timeout))
            notes.append(f"kiwix-serve will serve {len(zims)} ZIM file(s) on {kiwix_url}")

    if "ollama" in wanted:
        running = http_ok(ollama_url + "/api/version")
        if running:
            if not getattr(args, "reuse_existing_services", False):
                raise LaunchError(f"Ollama already answering at {ollama_url}; stop it, use a different "
                                  "port, or explicitly choose --reuse-existing-services")
            notes.append(f"WARNING: using existing Ollama at {ollama_url}; model store and offline "
                         "settings are not verified")
        elif not vault:
            notes.append("Ollama not running and no Vault: answers will quote sources without a model")
        else:
            binary = None
            if key == "windows-amd64":
                found = vault.runtime("windows-amd64", "ollama-windows")
                if found and not args.check:
                    binary = find_binary(unpack(vault, found[0], found[1], cache), "ollama")
            elif key in ("linux-amd64", "linux-arm64"):
                found = vault.runtime(key, "ollama-linux")
                if found and not args.check:
                    dest = unpack(vault, found[0], found[1], cache)
                    if key == "linux-arm64" and is_jetson():
                        overlay = vault.runtime("linux-arm64-jetpack6", "ollama-linux-arm64-jetpack6")
                        if overlay:
                            unpack(vault, overlay[0], overlay[1], cache, into=dest)
                        else:
                            notes.append("Jetson detected but the jetpack6 Ollama overlay is not in the Vault: "
                                         "the model will run on the CPU")
                    binary = find_binary(dest, "ollama")
            else:
                found = None
            if args.check and found:
                binary = Path("<unpacked from " + found[0] + ">")
            if not binary and shutil.which("ollama"):
                binary = Path(shutil.which("ollama"))
            if binary:
                env = ollama_env(base_env, vault.path("ai/ollama"), state, args.ollama_port)
                services.append(Service("ollama", [str(binary), "serve"], env, ollama_url + "/api/version",
                                        logs / "ollama.log", args.timeout))
                notes.append(f"Ollama will load models from {vault.path('ai/ollama')} on {ollama_url}")
            else:
                notes.append("no Ollama runtime for this machine in the Vault: answers will quote sources only")

    if "app" in wanted:
        if http_ok(urls["app"].replace("0.0.0.0", "127.0.0.1") + "/api/health"):
            raise LaunchError(f"something is already answering on port {args.port}; stop it or use --port")
        env = dict(base_env, BLACKBOX_KIWIX_URL=kiwix_url, BLACKBOX_OLLAMA_URL=ollama_url,
                   BLACKBOX_HOST=args.host, BLACKBOX_PORT=str(args.port),
                   BLACKBOX_DB=os.environ.get("BLACKBOX_DB") or str(state / "blackbox.sqlite3"))
        if vault:
            env["BLACKBOX_VAULT"] = str(vault.root)
            env.update(receiver_env(vault, key, cache, notes, check=args.check))
        if args.model:
            env["BLACKBOX_OLLAMA_MODEL"] = args.model
        health = f"http://127.0.0.1:{args.port}/api/health" if args.host in ("0.0.0.0", "127.0.0.1", "localhost") \
            else f"http://{args.host}:{args.port}/api/health"
        services.append(Service("app", [sys.executable, str(ROOT / "app.py")], env, health, logs / "app.log", 30))
    return services, notes, urls


# --------------------------------------------------------------------------- run

class Stop(Exception):
    pass


def _on_signal(signum, frame):
    raise Stop()


def run(services: List[Service], urls: dict, open_browser: bool) -> int:
    job = _WindowsJob()
    started: List[Service] = []
    try:
        for svc in services:
            log(f"starting {svc.name}…")
            started.append(svc)              # before start(): a Ctrl+C in between still stops it
            svc.start(job)
            if not svc.wait_healthy():
                log(f"{svc.name} did not become healthy; last log lines:\n{svc.tail()}")
                return 1
            log(f"{svc.name} is up")
        if any(s.name == "app" for s in services):
            log(f"BLACKBOX is ready: {urls['app']}  (Ctrl+C to stop)")
            if open_browser:
                import webbrowser
                webbrowser.open(urls["app"].replace("0.0.0.0", "127.0.0.1"))
        else:
            log("services are up (Ctrl+C to stop)")
        while True:
            time.sleep(2)
            for svc in started:
                if svc.failed or not svc.proc or svc.proc.poll() is None:
                    continue
                code = svc.proc.returncode
                now = time.monotonic()
                svc.restarts = [t for t in svc.restarts if now - t < 600]
                if len(svc.restarts) >= 5:
                    log(f"{svc.name} keeps exiting (code {code}); giving up on it. Log: {svc.log_path}")
                    svc.failed = True
                    if svc.name == "app":
                        return 1
                    continue
                delay = min(60, 2 ** len(svc.restarts))
                log(f"{svc.name} exited with code {code}; restarting in {delay}s")
                time.sleep(delay)
                svc.restarts.append(time.monotonic())
                svc.start(job)
    except (Stop, KeyboardInterrupt):
        log("stopping…")
        return 0
    finally:
        for svc in reversed(started):
            svc.stop()
        job.close()
        log("all services stopped")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="blackbox_up", description=__doc__.split("\n\n")[0])
    p.add_argument("--vault", help="Vault folder or drive (default: BLACKBOX_VAULT, then search the drives)")
    p.add_argument("--services", default=",".join(SERVICES), help="comma list of kiwix,ollama,app (default: all)")
    p.add_argument("--host", default=os.environ.get("BLACKBOX_HOST", "127.0.0.1"),
                   help="app address; LAN use needs BLACKBOX_TOKEN of 24+ characters")
    p.add_argument("--port", type=int, default=int(os.environ.get("BLACKBOX_PORT", "8765")))
    p.add_argument("--kiwix-port", type=int, default=8790)
    p.add_argument("--ollama-port", type=int, default=11434)
    p.add_argument("--model", help="answer model (default: best installed, qwen3:4b-instruct-2507 first)")
    p.add_argument("--timeout", type=float, default=180, help="seconds to wait for kiwix-serve/Ollama to start")
    p.add_argument("--open", action="store_true", help="open the dashboard in the browser when ready")
    p.add_argument("--reuse-existing-services", action="store_true",
                   help="explicitly reuse existing Kiwix/Ollama (their Vault and isolation are not verified)")
    p.add_argument("--check", action="store_true", help="show the plan and exit")
    p.add_argument("--version", action="version", version=f"blackbox_up {VERSION}")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    for sig in ("SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, sig) and threading.current_thread() is threading.main_thread():
            signal.signal(getattr(signal, sig), _on_signal)
    cache, state = data_dirs()
    try:
        root = find_vault(args.vault)
        vault = Vault(root) if root else None
        log(f"Vault: {root} ({vault.index.get('label', '')})" if vault else
            "no Vault found (plug in the Vault drive or pass --vault); running with local notes only")
        services, notes, urls = build_plan(args, vault, cache, state)
    except (LaunchError, subprocess.CalledProcessError, OSError) as err:
        log(f"cannot start: {err}")
        return 1
    for note in notes:
        log(note)
    if args.check:
        for svc in services:
            log(f"would run {svc.name}: {' '.join(svc.argv[:6])}{' …' if len(svc.argv) > 6 else ''}")
        log(f"runtime cache: {cache}; data: {state}")
        return 0
    if not services:
        log("nothing to start")
        return 0
    return run(services, urls, args.open)


if __name__ == "__main__":
    sys.exit(main())
