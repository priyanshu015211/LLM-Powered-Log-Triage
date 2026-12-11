from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from src.datasets.privacy import redact_log_message
from src.log_intelligence import IngestConfig, ingest_file, ingest_lines, make_event_id
from src.graphs.temporal_graph import DEFAULT_MAX_TEMPORAL_EDGES, TemporalEventGraph
from experiments.rca_experiment_runner import _resolve_configured_path, run_rca_experiment, ExperimentConfig
from src.llm.client import OpenAIChatClient


def test_redacts_json_credentials_recursively_and_preserves_json() -> None:
    raw = json.dumps({
        "message": "request failed",
        "credentials": {"password": "FAKE_PASSWORD_VALUE", "api_key": "FAKE_API_VALUE"},
        "metadata": [{"Authorization": "Bearer FAKE_BEARER_VALUE_123456"}],
    })
    redacted, counts = redact_log_message(raw)
    parsed = json.loads(redacted)
    assert parsed["credentials"]["password"] == "<SECRET>"
    assert parsed["credentials"]["api_key"] == "<SECRET>"
    assert parsed["metadata"][0]["Authorization"] == "<SECRET>"
    assert all(secret not in redacted for secret in ("FAKE_PASSWORD_VALUE", "FAKE_API_VALUE", "FAKE_BEARER_VALUE"))
    assert counts["credential_field"] >= 3


@pytest.mark.parametrize(
    "line,secret",
    [
        ("Authorization: Bearer fake-demo-token-123456", "fake-demo-token-123456"),
        ("Cookie: session=fake-cookie-value; Path=/", "fake-cookie-value"),
        ("api_key=FAKE_API_KEY_12345", "FAKE_API_KEY_12345"),
        (r'payload={"password":"FAKE_JSON_PASSWORD"}', "FAKE_JSON_PASSWORD"),
    ],
)
def test_redacts_common_unstructured_credential_forms(line: str, secret: str) -> None:
    redacted, _ = redact_log_message(line)
    assert secret not in redacted


def test_integrated_ingestion_redacts_all_persisted_text_but_preserves_event_ids() -> None:
    original = "2026-12-11 12:00:00 [ERROR] api: password=FAKE_PASSWORD Authorization: Bearer FAKE_BEARER_TOKEN_123456"
    result = ingest_lines([original], "privacy.log", IngestConfig(parser="project"))
    assert len(result.events) == 1
    event = result.events[0]
    assert event.event_id == make_event_id("privacy.log", 1, original)
    for value in (event.raw, event.message, event.template, *event.parameters, *event.attributes.values()):
        assert "FAKE_PASSWORD" not in value
        assert "FAKE_BEARER_TOKEN_123456" not in value
    assert result.redaction_counts


def test_ingestion_fails_closed_for_oversized_file(tmp_path: Path) -> None:
    log_path = tmp_path / "large.log"
    log_path.write_text("2026-12-11 12:00:00 [INFO] api: hello\n", encoding="utf-8")
    with pytest.raises(ValueError, match="max_input_bytes"):
        ingest_file(log_path, IngestConfig(parser="project", max_input_bytes=1))


def test_temporal_window_has_default_edge_budget() -> None:
    graph = TemporalEventGraph(max_gap_seconds=30, edge_strategy="window")
    assert graph.max_edges == DEFAULT_MAX_TEMPORAL_EDGES == 1_000_000


def test_legacy_windows_relative_dataset_path_resolves_portably(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    expected = (repo_root / "data" / "synthetic_rca_fixture.json").resolve()
    assert _resolve_configured_path(r"data\synthetic_rca_fixture.json", repo_root) == expected


def test_new_experiment_config_persists_portable_repo_relative_path(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg = ExperimentConfig(
        experiment_name="portable path regression", run_kind="baseline",
        target_name="keyword_severity", dataset_path=r"data\synthetic_rca_fixture.json",
    )
    out_dir, manifest = run_rca_experiment(cfg, out_root=tmp_path, experiment_id="portable_path")
    saved = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    assert saved["dataset_path"] == "data/synthetic_rca_fixture.json"
    assert manifest["status"] == "completed"


def test_openai_sdk_constructor_disables_hidden_retries_by_default(monkeypatch) -> None:
    calls = {}

    class FakeSDKClient:
        def __init__(self, **kwargs):
            calls.update(kwargs)

    fake_module = types.ModuleType("openai")
    fake_module.OpenAI = FakeSDKClient
    monkeypatch.setitem(sys.modules, "openai", fake_module)
    monkeypatch.setenv("OPENAI_API_KEY", "FAKE_TEST_KEY")

    client = OpenAIChatClient(timeout_seconds=7.0)

    assert calls["max_retries"] == 0
    assert calls["timeout"] == 7.0
    assert client.max_retries == 0


def test_openai_sdk_retry_override_must_be_non_negative_integer() -> None:
    for value in (-1, True, 1.5):
        with pytest.raises(ValueError, match="max_retries"):
            OpenAIChatClient(max_retries=value, client=object())


def test_pipeline_persisted_artifacts_never_contain_input_credentials(tmp_path: Path) -> None:
    from src.log_intelligence import PipelineConfig, run_pipeline

    log_path = tmp_path / "credential_demo.log"
    original_lines = [
        "2026-12-11 12:00:00 [ERROR] api: password=FAKE_PIPELINE_PASSWORD_VALUE",
        "2026-12-11 12:00:01 [ERROR] worker: Authorization: Bearer FAKE_PIPELINE_BEARER_VALUE_123456",
    ]
    log_path.write_text("\n".join(original_lines) + "\n", encoding="utf-8")
    output_dir = tmp_path / "artifacts"
    run_pipeline(
        log_path,
        output_dir,
        PipelineConfig(ingest=IngestConfig(parser="project")),
    )

    for name in ("events.jsonl", "parse_failures.jsonl", "templates.json", "clusters.json", "run_manifest.json"):
        path = output_dir / name
        if path.exists():
            payload = path.read_text(encoding="utf-8")
            assert "FAKE_PIPELINE_PASSWORD_VALUE" not in payload
            assert "FAKE_PIPELINE_BEARER_VALUE_123456" not in payload

    events = [json.loads(line) for line in (output_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(events) == 2
    assert events[0]["event_id"] == make_event_id("credential_demo.log", 1, original_lines[0])


def test_ingest_lines_stops_consuming_generator_at_byte_budget() -> None:
    consumed = []
    def lines():
        for value in ("a", "b", "c", "must-not-be-read"):
            consumed.append(value)
            yield value
    with pytest.raises(ValueError, match="max_input_bytes"):
        ingest_lines(lines(), "bounded.log", IngestConfig(parser="project", max_input_bytes=2))
    assert consumed == ["a", "b", "c"]


def test_temporal_window_enforces_explicit_edge_budget() -> None:
    from datetime import datetime, timezone, timedelta
    from src.graphs.temporal_graph import TemporalGraphLimitError

    origin = datetime(2026, 12, 11, tzinfo=timezone.utc)
    events = [
        {"event_id": f"e{i}", "timestamp_iso": (origin + timedelta(seconds=i)).isoformat()}
        for i in range(3)
    ]
    graph = TemporalEventGraph(max_gap_seconds=10, edge_strategy="window", max_edges=1)
    with pytest.raises(TemporalGraphLimitError, match="max_edges=1"):
        graph.build(events)
    assert graph.graph.number_of_edges() == 0
