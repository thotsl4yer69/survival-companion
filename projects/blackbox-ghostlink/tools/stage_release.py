#!/usr/bin/env python3
"""Copy a verified release to an empty staging directory (no network needed)."""
from pathlib import Path
import shutil
import sys
import verify_integrity


def stage(destination):
    root = verify_integrity.ROOT
    destination = Path(destination).resolve()
    if destination == root or destination.is_relative_to(root):
        raise ValueError('Staging destination must be outside source tree')
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('Staging destination must be empty')
    _, errors = verify_integrity.verify(root)
    if errors:
        raise ValueError('Source integrity failed: ' + '; '.join(errors[:10]))
    destination.mkdir(parents=True, exist_ok=True)
    for line in (root / verify_integrity.MANIFEST).read_text(encoding='utf-8').splitlines():
        relative = line.split('  ', 1)[1]
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, target)
    shutil.copy2(root / verify_integrity.MANIFEST, destination / verify_integrity.MANIFEST)
    _, errors = verify_integrity.verify(destination)
    if errors:
        raise ValueError('Staged integrity failed: ' + '; '.join(errors[:10]))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: stage_release.py EMPTY_DESTINATION')
    try:
        stage(sys.argv[1])
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
