"""Offline deployment regression tests independent of the Streamlit SDK."""
import json
from pathlib import Path

import pytest

from evaluation.dashboard_data import load_dashboard_snapshot


@pytest.mark.parametrize('version', [[], {}, 1, None])
def test_invalid_manifest_version_does_not_crash_dashboard(tmp_path, version):
    run = tmp_path / 'broken'
    run.mkdir()
    (run / 'manifest.json').write_text(json.dumps({'manifest_schema_version': version}), encoding='utf-8')
    snapshot = load_dashboard_snapshot(tmp_path)
    assert snapshot.experiments[0].status == 'corrupted'
    assert any('integrity verification failed' in warning for warning in snapshot.warnings)


def test_dashboard_does_not_discover_external_experiment_container(tmp_path):
    root = tmp_path / 'artifacts'
    root.mkdir()
    external = tmp_path / 'outside'
    external.mkdir()
    try:
        (root / 'experiments').symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip('Symlink creation unavailable')
    snapshot = load_dashboard_snapshot(root)
    assert not snapshot.experiments
    assert any('outside artifact root' in warning for warning in snapshot.warnings)


def test_member1_workflow_matches_maintained_template():
    root = Path(__file__).resolve().parents[1]
    assert (root / '.github/workflows/member1-tests.yml').read_bytes() == (root / 'log_intel/ci/member1-tests.yml').read_bytes()
