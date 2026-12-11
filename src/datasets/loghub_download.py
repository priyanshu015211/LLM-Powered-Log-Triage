"""Bounded, checksum-pinned LogHub sample acquisition shared by the CLI and UI."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import urllib.request

BASE = 'https://raw.githubusercontent.com/logpai/loghub/master'
URLS = {'openstack': f'{BASE}/OpenStack/OpenStack_2k.log',
        'linux': f'{BASE}/Linux/Linux_2k.log'}
MAX_SAMPLE_BYTES = 2 * 1024 * 1024
LICENSE = Path(__file__).resolve().parents[2] / 'data' / 'loghub_excerpts' / 'LICENSE'


def install_sample(kind: str, target: Path, pinned_sha256: str) -> bool:
    """Return True if downloaded, False if already verified. Never install mismatching bytes."""
    url = URLS[kind]
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size <= MAX_SAMPLE_BYTES:
        if hashlib.sha256(target.read_bytes()).hexdigest() == pinned_sha256:
            (target.parent / 'LICENSE').write_bytes(LICENSE.read_bytes())
            return False
    with urllib.request.urlopen(url, timeout=20) as response:  # fixed upstream URLs only
        data = response.read(MAX_SAMPLE_BYTES + 1)
    if len(data) > MAX_SAMPLE_BYTES or hashlib.sha256(data).hexdigest() != pinned_sha256:
        raise ValueError('Downloaded data does not match pinned SHA-256; no file was installed.')
    (target.parent / 'LICENSE').write_bytes(LICENSE.read_bytes())
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
    try:
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return True
