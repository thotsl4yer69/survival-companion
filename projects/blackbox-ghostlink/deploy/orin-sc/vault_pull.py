#!/usr/bin/env python3
"""Fill a partial Vault with chosen items, downloading the exact files a full Vault's vault.json lists.

The Orin's Wi-Fi to the PC is slow (~115 KB/s) but its own internet is ~1-2.5 MB/s, so items that have an
upstream URL (ZIMs, runtimes) are fetched here and checked against the sha256 in vault.json; items built on the
PC (the documents index, cut maps, ARMORY) have to be copied from the PC instead, and are listed as such.
Resumable: a .part file is continued with an HTTP Range request.

    python3 vault_pull.py VAULT_DIR --plan zimgit-water zimgit-knots      # sizes only
    python3 vault_pull.py VAULT_DIR zimgit-water zimgit-knots             # download and verify
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

CHUNK = 1 << 20


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, target: Path, size: int, digest: str) -> None:
    part = target.with_name(target.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    if done > size:
        part.unlink()
        done = 0
    if done < size:
        req = urllib.request.Request(url, headers={"User-Agent": "blackbox-vault-pull/1"})
        if done:
            req.add_header("Range", f"bytes={done}-")
        with urllib.request.urlopen(req, timeout=60) as r:
            if done and r.status != 206:
                done = 0          # the server ignored the range: start again
            with part.open("ab" if done else "wb") as out:
                last = -1
                while True:
                    block = r.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    done += len(block)
                    pct = done * 100 // max(size, 1)
                    if pct // 10 != last:
                        last = pct // 10
                        print(f"  {target.name}: {pct}% of {size / 1e6:.0f} MB", flush=True)
    if part.stat().st_size != size:
        raise RuntimeError(f"{target.name}: got {part.stat().st_size} bytes, expected {size}")
    if sha256(part) != digest:
        part.unlink()
        raise RuntimeError(f"{target.name}: sha256 mismatch, download discarded")
    os.replace(part, target)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("vault", type=Path, help="Vault folder holding vault.json")
    p.add_argument("items", nargs="+", help="item ids from vault.json")
    p.add_argument("--plan", action="store_true", help="show what would be fetched or copied, change nothing")
    args = p.parse_args()
    index = json.loads((args.vault / "vault.json").read_text(encoding="utf-8"))
    items = index.get("items", {})
    unknown = [i for i in args.items if i not in items]
    if unknown:
        print("unknown item(s): " + ", ".join(unknown), file=sys.stderr)
        return 2
    total, failures = 0, 0
    for item_id in args.items:
        for f in items[item_id].get("files", []):
            target = (args.vault / f["path"]).resolve()
            if args.vault.resolve() not in target.parents:
                print(f"{item_id}: refusing path outside the Vault: {f['path']}", file=sys.stderr)
                failures += 1
                continue
            src = str(f.get("source", ""))
            have = target.is_file() and target.stat().st_size == f.get("size")
            if have:
                print(f"{item_id}: {f['path']} present")
                continue
            # derived files (map extracts, the documents index, ARMORY) were cut or built from their source on the
            # PC: the URL names what they came from (e.g. a whole-planet map), not the file itself
            derived = f.get("integrity") == "derived-sha256" or "extract" in f
            if derived or not src.startswith("https://") or not f.get("sha256"):
                print(f"{item_id}: {f['path']} ({f.get('size', 0) / 1e6:.0f} MB) is built on the PC: copy it over")
                continue
            total += int(f.get("size") or 0)
            if args.plan:
                print(f"{item_id}: would fetch {f['path']} ({f['size'] / 1e6:.0f} MB) from {src}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                fetch(src, target, int(f["size"]), f["sha256"])
                print(f"{item_id}: {f['path']} verified")
            except Exception as err:  # report each item; keep going with the rest
                print(f"{item_id}: FAILED {err}", file=sys.stderr)
                failures += 1
    print(f"{'to fetch' if args.plan else 'fetched'}: {total / 1e6:.0f} MB; failures: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
