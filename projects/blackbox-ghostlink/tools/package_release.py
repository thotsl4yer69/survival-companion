#!/usr/bin/env python3
"""Package the complete, verified source inventory; excludes Git-ignored data."""
from __future__ import annotations
import hashlib
import sys
import zipfile
from pathlib import Path
try:
    from . import verify_integrity
except ImportError:
    import verify_integrity

ROOT = Path(__file__).resolve().parents[1]


def files_to_package():
    _, errors = verify_integrity.verify(ROOT)
    if errors:
        raise ValueError('Release integrity failed: ' + '; '.join(errors[:10]))
    for line in (ROOT / 'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        yield ROOT / line.split('  ', 1)[1]


def create(output):
    output = Path(output).resolve()
    if output.is_relative_to(ROOT):
        raise ValueError('Output must be outside source root')
    inputs = list(files_to_package())
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in inputs:
            z.write(p, arcname='blackbox_ghostlink/' + p.relative_to(ROOT).as_posix())
        z.write(ROOT / 'SHA256SUMS', arcname='blackbox_ghostlink/SHA256SUMS')
    with zipfile.ZipFile(output) as z:
        bad = z.testzip()
        if bad or len(z.infolist()) != len(inputs) + 1:
            raise IOError('Archive integrity failed: ' + str(bad))
    digest = verify_integrity.digest_file(output)
    output.with_suffix(output.suffix + '.sha256').write_text(f'{digest}  {output.name}\n', encoding='utf-8')
    print(f'Built {output.name}: {len(inputs) + 1} files, {output.stat().st_size} bytes, SHA256 {digest}')
    return output


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('Usage: python3 tools/package_release.py /absolute/path/BLACKBOX_GHOSTLINK.zip', file=sys.stderr)
        sys.exit(2)
    create(sys.argv[1])
