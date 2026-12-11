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


def test_dashboard_headline_metrics_exclude_unverified_experiments() -> None:
    from evaluation.dashboard_data import DashboardSnapshot, ExperimentRecord, compute_overview_counts

    def record(experiment_id: str, verification: dict) -> ExperimentRecord:
        return ExperimentRecord(
            experiment_id=experiment_id, experiment_name=experiment_id, run_kind="baseline",
            status="completed", target_name="keyword_severity", started_at_utc=None,
            finished_at_utc=None, dataset_name="synthetic", dataset_type="synthetic",
            is_synthetic=True, schema_version="1.0.0", artifact_dir=experiment_id,
            metrics={"rca_metrics": {"n_incidents": 4, "n_succeeded": 4, "n_failed": 0,
                                     "n_scored": 4, "n_scoring_failed": 0}},
            ablation_diff=None, verification=verification, error_message=None, raw_manifest=None,
        )

    snapshot = DashboardSnapshot(artifact_root=".", experiments=[
        record("trusted", {"ok": True}), record("untrusted", {"ok": False}),
    ])
    overview = compute_overview_counts(snapshot)
    assert overview["total_experiments"] == 2
    assert overview["verified_ok"] == 1
    assert overview["unverified_experiments"] == 1
    assert overview["total_eval_cases"] == 4
    assert overview["total_predictions_succeeded"] == 4
    assert overview["unverified_eval_cases"] == 4
