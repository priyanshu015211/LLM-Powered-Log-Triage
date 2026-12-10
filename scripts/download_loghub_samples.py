"""Download the LogHub 2k samples used by the real-data validation (not committed to git).

    python -m scripts.download_loghub_samples

Files land in ``data/real_loghub/`` and are verified against the SHA-256 pinned in
``examples/run_real_loghub.py`` so results are reproducible.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

from examples.run_real_loghub import DATASETS, DATA_DIR

BASE = "https://raw.githubusercontent.com/logpai/loghub/master"
URLS = {"openstack": f"{BASE}/OpenStack/OpenStack_2k.log", "linux": f"{BASE}/Linux/Linux_2k.log"}


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    status = 0
    for kind, spec in DATASETS.items():
        target = DATA_DIR / spec["file"]
        if not target.exists():
            with urllib.request.urlopen(URLS[kind], timeout=60) as resp:   # noqa: S310 (fixed https URL)
                target.write_bytes(resp.read())
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        ok = digest == spec["sha256"]
        print(f"{target.name}: sha256 {'OK' if ok else 'MISMATCH ' + digest}")
        status |= 0 if ok else 1
    return status


if __name__ == "__main__":
    sys.exit(main())
