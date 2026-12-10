"""Regression tests for the Member 1 post-merge hardening patch."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from log_intel.clustering import ClusterConfig
from log_intel.config import ConfigError, config_from_dict
from log_intel.heldout import InductiveClusterer
from log_intel.redaction import Redactor


def test_heldout_zero_vectors_are_novel_for_kmeans_and_agglomerative() -> None:
    train = np.asarray([[1.0, 0.0], [0.0, 1.0], [0.8, 0.2]], dtype=float)
    configs = [
        ClusterConfig(method="kmeans", n_clusters=2, seed=7),
        ClusterConfig(method="agglomerative", distance_threshold=0.8),
    ]
    for cfg in configs:
        clusterer = InductiveClusterer(train, cfg)
        assert clusterer.assign(np.zeros(2), "template-zero") == "novel:template-zero"


def test_heldout_assignment_rejects_non_finite_or_wrong_shape_vectors() -> None:
    clusterer = InductiveClusterer(
        np.asarray([[1.0, 0.0], [0.0, 1.0]], dtype=float),
        ClusterConfig(method="kmeans", n_clusters=2),
    )
    with pytest.raises(ValueError, match="NaN/Inf"):
        clusterer.assign(np.asarray([np.nan, 0.0]), "bad")
    with pytest.raises(ValueError, match="matching the training"):
        clusterer.assign(np.asarray([1.0, 0.0, 0.0]), "wrong-width")


def test_config_rejects_duplicate_input_basenames() -> None:
    with pytest.raises(ConfigError, match="unique basenames"):
        config_from_dict(
            {
                "input": {
                    "paths": [
                        "logs/service-a/application.log",
                        r"logs\service-b\application.log",
                    ]
                }
            }
        )


@pytest.mark.parametrize(
    "cfg",
    [
        ClusterConfig(method="dbscan", eps=float("nan")),
        ClusterConfig(method="dbscan", eps=float("inf")),
        ClusterConfig(method="dbscan", eps=0.0),
        ClusterConfig(method="dbscan", min_samples=True),
        ClusterConfig(method="kmeans", n_clusters=True),
        ClusterConfig(method="kmeans", n_clusters=0),
        ClusterConfig(method="agglomerative", distance_threshold=float("nan")),
    ],
)
def test_cluster_config_rejects_invalid_numeric_values(cfg: ClusterConfig) -> None:
    with pytest.raises(ValueError):
        cfg.validate()


def test_jsonl_leak_scanner_tracks_pem_across_physical_records(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    rows = [
        {"message": "-----BEGIN PRIVATE KEY-----"},
        {"message": "PRIVATE_KEY_BODY_SENTINEL_123456789"},
        {"message": "-----END PRIVATE KEY-----"},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    # The scanner should identify the start, body, and end records as needing redaction.
    # The body line alone does not match a stateless credential regex.
    assert Redactor().scan_file(str(path)) >= 3


def test_root_ci_workflow_uses_current_member1_directory() -> None:
    workflow = Path(__file__).parents[2] / ".github" / "workflows" / "member1-tests.yml"
    content = workflow.read_text(encoding="utf-8")
    assert 'paths: ["log_intel/**", ".github/workflows/member1-tests.yml"]' in content
    assert "working-directory: log_intel" in content
    assert "path: log_intel/runs/ci/REPORT.md" in content
