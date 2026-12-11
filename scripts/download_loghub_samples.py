"""Download both full LogHub 2k research samples, verified against pinned SHA-256 values.

    python -m scripts.download_loghub_samples

Files and the upstream license are kept locally in data/real_loghub/ (ignored by Git).
"""
from __future__ import annotations

import sys
from examples.run_real_loghub import DATASETS, DATA_DIR
from src.datasets.loghub_download import install_sample


def main() -> int:
    status = 0
    for kind, spec in DATASETS.items():
        target = DATA_DIR / spec['file']
        try:
            downloaded = install_sample(kind, target, spec['sha256'])
            print(f'{target.name}: SHA-256 OK ({"downloaded" if downloaded else "already present"})')
        except (OSError, ValueError) as error:
            print(f'{target.name}: download/verification failed: {error}', file=sys.stderr)
            status = 1
    return status


if __name__ == '__main__':
    sys.exit(main())
