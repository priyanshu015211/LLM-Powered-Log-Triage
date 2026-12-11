from __future__ import annotations

import sys
from pathlib import Path

from examples.demo_end_to_end_incident import main


def test_default_complete_incident_demo_runs_with_bundled_fixture(tmp_path: Path, monkeypatch) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(repo_root)
    monkeypatch.setattr(sys, "argv", ["demo_end_to_end_incident", "--out", str(tmp_path / "demo_out")])

    assert main() == 0
    assert (tmp_path / "demo_out" / "run_manifest.json").is_file()
    assert (tmp_path / "demo_out" / "incident_timeline.json").is_file()
