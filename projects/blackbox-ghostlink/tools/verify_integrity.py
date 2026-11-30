#!/usr/bin/env python3
"""Generate and check the complete source/release inventory, without network access.

Hashes detect corruption, not a maliciously replaced manifest. Authenticate release
archives separately. In a Git checkout the inventory is tracked and non-ignored
files; in an extracted archive every file except local runtime caches is checked.
"""
from __future__ import annotations
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'SHA256SUMS'
IGNORED_DIRS = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache', '.venv'}


def inventory(root=ROOT):
    root = Path(root).resolve()
    # Git provides a deliberate allowlist, including force-added font assets and
    # new non-ignored source files, while excluding local secrets and datasets.
    try:
        proc = subprocess.run(['git', '-C', str(root), 'ls-files', '--cached', '--others',
                               '--exclude-standard', '-z', '--', '.'],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        return {p for p in proc.stdout.decode('utf-8').split('\0') if p and p != MANIFEST}
    except (OSError, subprocess.CalledProcessError):
        return {p.relative_to(root).as_posix() for p in root.rglob('*')
                if (p.is_file() or p.is_symlink()) and p.name != MANIFEST
                and not any(part in IGNORED_DIRS for part in p.relative_to(root).parts)}


def digest_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def generate(root=ROOT):
    root = Path(root).resolve()
    lines = []
    for relative in sorted(inventory(root)):
        candidate = root / relative
        if candidate.is_symlink() or not candidate.is_file() or not candidate.resolve().is_relative_to(root):
            raise ValueError('Unsafe or missing inventory file: ' + relative)
        if '\n' in relative or '\r' in relative:
            raise ValueError('Invalid inventory filename: ' + repr(relative))
        lines.append(f'{digest_file(candidate)}  {relative}')
    if not lines:
        raise ValueError('Refusing to generate an empty release inventory')
    (root / MANIFEST).write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    return len(lines)


def verify(root=ROOT):
    root = Path(root).resolve()
    manifest = (root / MANIFEST).read_text(encoding='utf-8')
    errors, observed = [], set()
    for line in manifest.splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  ([^\n\r]+)', line)
        if not match:
            errors.append('Malformed manifest entry')
            continue
        digest, relative = match.groups()
        path = root / relative
        candidate = path.resolve()
        if not candidate.is_relative_to(root) or candidate == root or relative in observed or path.is_symlink():
            errors.append('Invalid path in manifest: ' + relative)
            continue
        observed.add(relative)
        if not candidate.is_file():
            errors.append('Missing ' + relative)
        elif digest_file(candidate) != digest:
            errors.append('Modified ' + relative)
    if not observed:
        errors.append('Empty manifest')
    errors.extend('Unlisted ' + relative for relative in sorted(inventory(root) - observed))
    return len(observed), errors


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--generate']:
            print(f'Generated {generate()} file hashes')
            sys.exit(0)
        if sys.argv[1:]:
            raise ValueError('Usage: verify_integrity.py [--generate]')
        total, errors = verify()
    except (OSError, ValueError) as exc:
        print('Verification failed:', exc, file=sys.stderr)
        sys.exit(1)
    if errors:
        for error in errors:
            print('FAIL:', error, file=sys.stderr)
        sys.exit(1)
    print(f'PASS: {total} files match the complete SHA256SUMS inventory')
