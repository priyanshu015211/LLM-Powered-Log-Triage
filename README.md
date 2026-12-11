# LLM-Powered Log Triage

A research framework for investigating root causes in distributed systems using structured log intelligence, temporal and service-dependency relationships, evidence-grounded reasoning, and reproducible evaluation.

The project focuses on evaluating whether structured, evidence-grounded reasoning can improve the reliability and efficiency of root-cause analysis (RCA). It is not presented as a system that automatically discovers a correct root cause in every incident.

## Project Overview

The project brings together the following areas:

- Log ingestion, normalization, parsing, and event extraction.
- Template extraction, TF-IDF/SVD representations, and semantic grouping.
- Temporal event graphs and service-dependency graphs.
- Evidence construction and validation.
- LLM-assisted hypothesis generation and RCA ranking (integration in progress).
- Offline evaluation, baselines, robustness experiments, and performance analysis.
- Artifact-driven visualization and experiment inspection.

## Repository Structure

The repository is organized around the following major areas:

```text
src/
  preprocessing/       # Log preprocessing and normalization
  graphs/              # Temporal and service-dependency graphs
  evidence/            # Evidence construction and validation schemas
  evaluation/          # Blind predictions, scoring, and experiment evaluation
  pipeline/            # Incident pipeline components

evaluation/            # Evaluation schemas, metrics, baselines, and adapters
experiments/            # Experiment and ablation runners
scripts/                # Verification and dataset-analysis utilities
tests/                  # Automated tests
app/                    # JavaScript research console, FastAPI, original Streamlit dashboard
data/                   # Local datasets (do not commit private/raw data)
artifacts/              # Generated run and analysis artifacts (usually local)
```

## Setup

### Requirements

- Python 3.10–3.12 (3.12 recommended).
- Git.
- A virtual environment is recommended.

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Configuration

Create a local `.env` file only when a workflow requires an external model provider:

```env
OPENAI_API_KEY=your_api_key_here
LLM_MODEL=your_model_name
```

Never commit `.env`, API keys, or other credentials. For workflows that do not explicitly load `.env`, export `OPENAI_API_KEY` in the process environment. Prefer offline tests and injected/fake model or pipeline clients when testing functionality that does not require a provider call.

## Tracework — JavaScript investigation workspace (recommended dashboard)

Tracework is the responsive local observability and investigation interface for the existing research framework. It uses vanilla JavaScript, HTML and CSS with FastAPI, rather than a separate Node build. The light, blue-accented interface follows the supplied dashboard reference; the original Streamlit application and research modules remain available.

From the repository root, using Python 3.10–3.12:

```bash
python -m pip install -r requirements-dashboard.txt
python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. The default view is the saved historical OpenStack report, not live telemetry. Install the full sample or choose the clearly labeled synthetic practice incident to explore row-level workflows.

| Workspace | Implemented behavior |
|---|---|
| Overview | Source-derived counts, severity breakdown, parse accounting, timelines, service onset signals |
| Log explorer | Search, service/severity/time/exclusion filters, ALL/ANY field-condition builder, pagination, event inspection, import/export |
| Incidents | Create, reopen, filter, resolve and delete local case metadata |
| Investigation | Chronological events, explicit candidate selection, existing TF-IDF retrieval, operator-assigned supporting/contradicting temporal evidence |
| Service topology | Provenance-labeled edges, node inspection, pan, zoom, service log drilldown |
| Root cause analysis | Evidence-package preview, optional actual LLM hypothesis generation, deterministic verification, rank decomposition, JSON and Markdown exports |
| AI investigator | Optional LLM question answering with retrieved evidence and validated event-reference IDs |
| Evaluation | Run integrity status, verified metric comparison, baseline/ablation registry, robustness/performance artifact inspection |
| Settings | Dataset management, source links, model configuration status and setup instructions |

### Investigation walkthrough

1. Select a dataset with raw events (the synthetic practice dataset is available for workflow testing only), or import a log file.
2. Create an incident, select candidate events in the timeline or event details, then retrieve related logs.
3. Explicitly classify related records as supporting or contradicting a candidate. Timing and lexical similarity do not establish causation.
4. Open Root cause analysis and build the evidence package. Inspect its candidate/evidence references before opting into a provider call.
5. To use the actual model, install the dashboard requirements and configure the server environment. Example for Windows PowerShell:

```powershell
$env:OPENAI_API_KEY = "your-key"
$env:LOG_TRIAGE_MODEL = "gpt-4o-mini"
python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

Use the consent checkbox before each provider workflow. The adapter calls the existing `EvidenceBuilder`, `HypothesisGenerator`, `EvidenceVerifier` and `rank_hypotheses` directly over server-held parsed events. The UI does not execute the entire artifact-writing `run_incident_pipeline` or the full research experiment runner. Only explicitly annotated temporal evidence contributes to the interactive RCA workflow; retrieval is lexical, not embedding-based. The provider may abstain, reject a request or return an invalid response. No fallback fabricated hypotheses are displayed. Citation and relationship validation does not establish semantic or causal truth; heuristic scores are not probabilities. Provider charges may apply.

The AI investigator answers individual questions using bounded retrieved context, not an autonomous agent. Case metadata (including title and event IDs) persists in browser localStorage; raw logs are not persisted there. Parsed event snapshots stay in bounded server memory (eight snapshots) and in the current browser page. Re-import the same data or reload the dataset if the session expires. Results and chat are session-only; export before refreshing. Do not use sensitive case titles or private logs without reviewing data-handling requirements. Server-side credentials are never exposed. Keep this application on localhost; it has no multi-user authentication.

### Real LogHub data

- The existing `artifacts/real_loghub/` contains saved results from 2,000 OpenStack lines and 2,000 Linux lines. Those reports are usable offline, but are clearly marked as archived aggregates when raw files are absent.
- `data/loghub_excerpts/` includes **three genuine upstream log lines**, labeled as excerpts, not a benchmark. Attribution and the upstream license are included.
- For the complete datasets, click **Download verified sample** in the UI, or run this in another terminal from the repository root:

```bash
python -m scripts.download_loghub_samples
```

The downloader fetches both full samples into `data/real_loghub/`, rejects any file that does not match the original pinned SHA-256, and retains the LogHub license. Refresh the dataset in the console to load complete row-level logs and recompute metrics. To regenerate the original research reports separately, run `python -m examples.run_real_loghub`.

LogHub datasets are freely available for research or academic work subject to the upstream [license](https://github.com/logpai/loghub/blob/master/LICENSE). Cite Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, and Michael R. Lyu, *Loghub: A Large Collection of System Log Datasets for AI-driven Log Analytics*, ISSRE 2023. Source: https://github.com/logpai/loghub. These historical samples have no verified RCA ground truth. Missing Linux severity remains unknown; heuristic dependency scores are not causal probabilities. No real-world accuracy is inferred from the saved synthetic evaluation runs.

Keep the server bound to localhost; the console is not an authenticated production web service. Uploads are processed in memory and passed through existing redaction. They are not sent to an LLM during ingestion; optional provider calls require explicit consent. Redaction is heuristic; review outputs before distributing. The graph has a 100,000-edge safety limit; metrics are marked unavailable if it is exceeded. Browser uploads are held for the current page session; export before refreshing.

### RCAEval incident telemetry (recommended for RCA research)

RCAEval contains controlled fault-injection benchmark cases, not naturally occurring production outages. RE2 and RE3 supply logs and other telemetry; root-cause labels are provided separately. To obtain the repository's existing pilot case from the upstream Hugging Face dataset:

```bash
python -m pip install huggingface-hub pyarrow
python -m scripts.download_rcaeval_index
python -m scripts.download_rcaeval_case
python -m scripts.prepare_rcaeval_pilot --before-seconds 30 --after-seconds 30
```

The index downloader now downloads and validates `cases.parquet` instead of repeating the case download. The case downloader retains its existing selected RE2-OB case; it separates ground truth from telemetry. The preparation script normalizes log and trace records and writes a manifest. Refresh the dashboard catalog to see **RCAEval prepared pilot**. The dashboard checks the prepared log and dependency artifact checksums against the local adapter manifest, uses trace-derived caller/callee edges, and does not read ground-truth labels. This checks local consistency, not independent upstream authenticity. If the normalized log exceeds 2,000 lines or 2 MiB, prepare a narrower window into an empty output folder or import a smaller, explicitly identified subset. Do not use a truncated window as a full benchmark case.

Sources: [RCAEval repository](https://github.com/phamquiluan/RCAEval), [Hugging Face data](https://huggingface.co/datasets/phamquiluan/RCAEval), [Zenodo archives](https://zenodo.org/records/14590730). For actual production incident narratives rather than benchmark telemetry, see [Cloudflare postmortems](https://blog.cloudflare.com/tag/post-mortem/) and [public postmortem collection](https://github.com/danluu/post-mortems). Written postmortems are not raw logs and must not be converted into fabricated telemetry.

### Verification and current limitations

The updated dashboard and core evidence/LLM/ranking/retrieval tests passed 101 tests, with two full-LogHub tests skipped because raw downloads were unavailable. Chromium interaction tests against the FastAPI TestClient exercised the local workflows and a 390px viewport. Direct browser navigation was blocked by the testing environment; the harness forwarded requests to the actual API. The SDK/provider success path was tested using injected test doubles, not a live model. DNS restrictions prevented downloading LogHub and RCAEval files or installing missing packages. RCAEval manifest/trace loading was tested with a local test fixture, not the complete upstream case. Three pre-existing experiment bundles remain unverified and their results are withheld in the UI. No new real-world RCA accuracy is claimed.

The previous Streamlit dashboard is still available for the complete legacy evaluation views (`python -m streamlit run app/dashboard.py`, after installing full requirements).

## Usage

The repository contains component-level workflows and experiment entry points. Examples include:

Run the existing experiment runner:

```bash
python -m experiments.run_experiments --help
```

Launch the evaluation dashboard (if the local dependencies and required artifacts are available):

```bash
python -m streamlit run app/dashboard.py
```

Set `TRIAGE_ARTIFACT_ROOT` in the server environment to select an alternative trusted artifact directory. The dashboard is read-only and does not allow browser users to select arbitrary server paths. For remote deployment, use authentication and a trusted artifact directory containing no private logs.

The unified incident pipeline and main application are still subject to integration; do not assume that every workflow is runnable end to end just because an individual component or test exists.

## Blind Prediction and Service-Level Scoring

This feature adds a label-separated evaluation path for service-level RCA predictions. It is additive to the existing evaluator: `src/evaluation/live_llm_experiment.py` and its event-level behavior are retained for backward compatibility.

### Service mapping

`run_incident_pipeline` writes an `incident_timeline.json` artifact. Each timeline event contains an `event_id` and a `service` value. The prediction stage uses this mapping to translate ranked event IDs and plan candidate event IDs into service names. Service names are deduplicated while preserving the order in which their first-ranked event appears.

Service matching during scoring is exact and case-sensitive. The scoring code does not silently normalize service names or merge aliases.

### Prediction stage: label-free specification

The prediction specification must contain only information available to the prediction stage. It must not contain benchmark labels, faulty-service names, ground-truth event IDs, or other evaluation-only fields.

Example `benchmarks/rcaeval/prediction_spec.json`:

```json
{
  "schema_version": 1,
  "experiment_id": "rcaeval-pilot-1",
  "dataset_name": "RCAEval",
  "dataset_version": "<record-the-dataset-version>",
  "dataset_split": "test",
  "cases": [
    {
      "case_id": "case-001",
      "log_path": "logs/case-001.log",
      "plan_path": "plans/case-001.json"
    }
  ]
}
```

Paths in the specification are resolved by the prediction implementation according to its configuration-loading rules. Record the dataset version and split used for each experiment.

The prediction bundle contains:

- `predictions.json`
- `prediction_manifest.json`

The manifest records hashes for produced artifacts and includes `ground_truth_accessed: false`. Hash verification detects unsignaled artifact changes, but a SHA-256 manifest is not a cryptographic signature against an actor who can rewrite both the artifact and its manifest.

Production execution must be explicitly opted into through `allow_live_api=True`. Tests should inject a fake `pipeline_runner`; the test suite for this patch uses a fake runner and makes no provider calls. The existing evaluator and its tests remain in place.

Example intentional production invocation from Python:

```python
from src.evaluation.blind_predictions import run_blind_predictions

run_blind_predictions(
    "benchmarks/rcaeval/prediction_spec.json",
    "artifacts/rcaeval-pilot-1/predictions",
    model="<explicit-model-id>",
    allow_live_api=True,
)
```

Do not place benchmark labels in the prediction specification or incident plans.

### Scoring stage: separate benchmark labels

Ground-truth labels must be stored separately from the prediction specification and must only be loaded after the prediction bundle has been generated and frozen.

Example `benchmarks/rcaeval/service_benchmark.json`:

```json
{
  "schema_version": 1,
  "benchmark_name": "RCAEval",
  "benchmark_version": "<record-the-dataset-version>",
  "benchmark_split": "test",
  "cases": [
    {
      "case_id": "case-001",
      "faulty_services": ["service-name-from-the-benchmark"],
      "ground_truth_source": "RCAEval service-level annotation"
    }
  ]
}
```

`ground_truth_candidate_event_ids` and `event_ground_truth_source` may be added only for cases with independently annotated event labels. Both fields must be supplied together.

Score only after the prediction bundle has been frozen:

```python
from src.evaluation.service_scoring import score_frozen_predictions

result = score_frozen_predictions(
    "artifacts/rcaeval-pilot-1/predictions/predictions.json",
    "benchmarks/rcaeval/service_benchmark.json",
    "artifacts/rcaeval-pilot-1/scoring",
)
print(result["summary"])
```

The scorer verifies prediction artifact hashes before reading benchmark labels and requires an exact match between prediction and benchmark case IDs. Failed or empty rankings remain misses in Top-k and MRR denominators.

### Metrics

- **Service Top-1 / Top-3 accuracy:** whether any annotated faulty service appears among the first one or three unique ranked service names.
- **Service MRR:** reciprocal rank of the first predicted faulty service, averaged over all benchmark cases.
- **Faulty-service candidate coverage:** whether at least one annotated faulty service appears in the service set mapped from the incident plan's `candidate_event_ids`.
- **Event ranking metrics:** calculated only for cases with both independent event labels and a documented event annotation source; otherwise omitted.

### Evaluation integrity

The prediction and scoring stages must remain separate. Do not expose ground-truth labels to the prediction stage, select candidate evidence using ground-truth labels, or alter predictions after labels have been opened. Preserve prediction artifacts and their manifest before scoring.

## Testing

Run the focused blind service-evaluation tests:

```bash
python -m pytest -q tests/test_blind_service_evaluation.py
```

Run the complete test suite:

```bash
python -m pytest -q
```

The blind-prediction tests inject a fake pipeline runner and do not make provider calls. A passing unit-test suite does not, by itself, demonstrate that a production prediction specification is configured or that a full benchmark experiment has completed.

### Running the RCAEval prediction preflight

The repository includes `scripts/smoke_blind_predictions.py`. Run it from the repository root to validate the label-free spec and locally prepared incident plan; the default mode makes no provider calls. A live prediction run requires the explicit `--allow-live-api` flag. See [`benchmarks/rcaeval/README.md`](benchmarks/rcaeval/README.md) for the required local files and workflow.


## RCAEval Data Verification and Analysis

The repository includes utilities for verifying prepared RCAEval inputs and investigating incident logs and traces. For example:

```powershell
python scripts/verify_rcaeval_event_ids.py
```

The verifier checks event-ID parity and service-mapping parity between the prepared event catalog and the ingestion parser. Incident-analysis scripts are provided under `scripts/` for examining log failure windows, frontend error context, and trace timing.

Use only prepared, approved, and appropriately redacted data for public demonstrations. Do not commit raw benchmark files, private data, or ground-truth files unless the repository's data licensing and evaluation protocol explicitly permit it.

## Research Reproducibility

Every experiment should record:

```text
Dataset version
Dataset split
Random seed
Embedding model
LLM/model version
Prompt version
Ranking configuration
Temperature
Number of LLM calls
Token usage
Runtime
Hardware
Software environment
```

Store experiment results as machine-readable files when appropriate:

```text
results/
+-- baseline_results.csv
+-- ablation_results.csv
+-- robustness_results.csv
+-- cost_results.csv
```

## Security and Privacy

Logs can contain sensitive operational information. Never commit:

- Production logs.
- API keys or passwords.
- Authentication tokens or session cookies.
- Personal identifiers.
- Private infrastructure information.
- Unredacted datasets or benchmark ground truth that should remain local.

Recommended `.gitignore` entries include:

```gitignore
.env
.venv/
__pycache__/
*.pyc
data/raw/
results/private/
*.log
```

For public demonstrations, use synthetic or anonymized logs. If external LLM APIs are used, document whether log content is transmitted externally and ensure that such use is permitted by the dataset and privacy requirements.

## Team Structure

This is a four-member research project.

### Member 1 — Log Intelligence & Data

Responsible for:

- Dataset preparation.
- Log ingestion.
- Parsing.
- Event extraction.
- Embeddings.
- Semantic clustering.

### Member 2 — Temporal & Dependency Reasoning

Responsible for:

- Temporal event graph.
- Service dependency graph.
- Propagation analysis.
- Temporal and dependency features.

### Member 3 — LLM & Evidence Grounding

Responsible for:

- LLM integration.
- Prompt engineering.
- Structured output.
- Evidence builder.
- Evidence verification.
- Contradiction analysis.
- RCA ranking.

### Member 4 — Evaluation & System

Responsible for:

- Baselines.
- Evaluation framework.
- Metrics.
- Ablation experiments.
- Robustness experiments.
- Cost and latency analysis.
- Dashboard.
- Research visualizations.

All team members contribute to research methodology, experimentation, analysis, documentation, and the final paper.

## 10-Week Development Plan

| Week | Main milestone |
|---|---|
| 1 | Dataset, schema, research protocol |
| 2 | Parsing and event extraction |
| 3 | Embeddings and semantic grouping |
| 4 | Temporal and dependency graphs |
| 5 | Evidence builder |
| 6 | LLM hypothesis generation |
| 7 | Evidence verification and RCA ranking |
| 8 | Baselines and evaluation |
| 9 | Ablation and robustness experiments |
| 10 | Dashboard, results, paper, final integration |

## Development Roadmap

### Phase 1 — Foundation

- [ ] Improve parser.
- [ ] Define common log schema.
- [ ] Add ingestion.
- [ ] Add unit tests.

### Phase 2 — Event Intelligence

- [ ] Event extraction.
- [ ] Embeddings.
- [ ] Semantic clustering.

### Phase 3 — Structured Relationships

- [ ] Temporal event graph.
- [ ] Service dependency graph.

### Phase 4 — Evidence-Grounded LLM

- [ ] LLM client.
- [ ] Structured prompts.
- [ ] JSON schema.
- [ ] Hypothesis generation.
- [ ] Evidence citation.
- [ ] Evidence verification.

### Phase 5 — Ranking

- [ ] Evidence scoring.
- [ ] Contradiction penalty.
- [ ] Candidate ranking.

### Phase 6 — Interface

- [ ] Dashboard.
- [ ] Timeline.
- [ ] Evidence explorer.

### Phase 7 — Research Evaluation

- [ ] Dataset experiments.
- [ ] Baselines.
- [ ] Metrics.
- [ ] Ablation.
- [ ] Robustness.
- [ ] Cost and latency experiments.

### Phase 8 — Paper

- [ ] Literature review.
- [ ] Methodology.
- [ ] Experimental results.
- [ ] Error analysis.
- [ ] Limitations.
- [ ] Reproducibility package.

## Contributing

Contributions are welcome through pull requests.

### Workflow

```text
Fork / Clone
     |
     v
Create Feature Branch
     |
     v
Implement Change
     |
     v
Run Tests
     |
     v
Create Pull Request
     |
     v
CI Checks
     |
     v
Code Review
     |
     v
Merge into main
```

Recommended branch names:

```text
feature/log-parsing
feature/event-extraction
feature/semantic-grouping
feature/temporal-graph
feature/evidence-verification
feature/rca-ranking
feature/evaluation
feature/dashboard
```

### Before Opening a Pull Request

```bash
python -m pytest -q
```

Ensure that:

- Tests pass.
- No secrets are committed.
- New functionality has tests.
- Documentation is updated where required.
- Research claims are supported by actual results.

## Research Integrity

This project follows an experimental research methodology:

- Results are not predetermined.
- Metrics must be calculated from actual experiments.
- Failed experiments should not be hidden.
- Baselines should use comparable evaluation conditions.
- Ground-truth labels must come from documented sources or a clearly described annotation process.
- LLM-generated explanations must not automatically be treated as ground truth.
- Research claims must be supported by measured results.
- Illustrative scores must never be presented as experimental results.

## Current Status

> **Status: Partial Research Release — Core Ingestion, Graphs, Evidence Builder, Member 3 LLM/Verification/Ranking modules, and Member 4 Evaluation Phases 1–5 (with Dashboard) are implemented; unified end-to-end LLM RCA integration and real labelled benchmark execution remain pending.**

### Currently Implemented

- Log ingestion, multi-format parsing, template extraction, TF-IDF/SVD embeddings, and semantic clustering (`src/log_intelligence.py`, `src/preprocessing/`).
- Temporal event graph, service dependency graph, and propagation features (`src/graphs/`).
- Canonical `EventStore`, `EvidenceBuilder`, graph adapter, and validated evidence schemas (`src/evidence/`).
- Member 3 LLM client/hypothesis schemas (`src/llm/`), event/dependency retrieval (`src/retrieval/`), evidence verification (`src/verification/evidence_verifier.py`), RCA ranking (`src/rca/ranking.py`), incident runner (`src/pipeline/incident_runner.py`), and blind service-prediction/scoring modules (`src/evaluation/blind_predictions.py`, `src/evaluation/service_scoring.py`).
- Python 3.12 CI configuration (`.github/workflows/pr-checks.yml` running `pytest -q` with `requirements.txt`).
- RCAEval event-ID and service-mapping parity verification utility (`scripts/verify_rcaeval_event_ids.py`).

#### Member 4 Evaluation & System (Phases 1–5 Complete)

- **Evaluation schemas & dataset loading:** Versioned RCA schemas, fixture auditing, and split validation (`evaluation/schemas.py`, `evaluation/dataset_loader.py`).
- **Label-free prediction adapter:** `IncidentInput` / `GroundTruth` separation with recursive forbidden-context guards (`evaluation/pipeline_adapter.py`).
- **Deterministic baselines vs. pending LLM baselines:** Operational deterministic baselines B1 (`MajorityServiceBaseline`), B2 (`FirstErrorTimestampBaseline`), and B3 (`KeywordSeverityHeuristicBaseline`) are integrated and runnable; integrated LLM baselines (`B1_direct_llm`, `B2_semantic_only_llm`, `B3_evidence_grounded_llm`) remain explicitly gated in `PENDING_RCA_BASELINES` (`evaluation/baselines.py`).
- **Metrics & per-case failure accounting:** Clustering, RCA, classification, evidence-integrity, efficiency, and per-case failure-rate metrics (`n_incidents`, `n_succeeded`, `n_failed`, `n_scored`, `n_scoring_failed`, `prediction_success_rate`, `prediction_failure_rate`) (`evaluation/metrics.py`).
- **Experiment runner & reproducibility:** Config-driven baseline/ablation runner with `manifest.json`, `checksums.json`, `reproduce_experiment`, and SHA-256 verification (`experiments/run_experiments.py`, `experiments/rca_experiment_runner.py`, `experiments/verify_run_artifacts.py`), plus robustness and performance suites (`evaluation/robustness.py`, `evaluation/performance.py`).
- **Offline RCAEval loader:** Safe multi-case importer with privacy redaction (`src/datasets/privacy.py`), deterministic grouped splits, related-case leakage checks, and complete bundle SHA-256 checksum propagation (`evaluation/rcaeval_loader.py`).
- **Evaluation dashboard:** Artifact-driven Streamlit and Plotly dashboard displaying failure metrics and per-case outcomes (`app/dashboard.py`, `evaluation/dashboard_data.py`).

### Remaining / Pending Integration

- [ ] Unified end-to-end LLM RCA pipeline integration into the evaluation runner (LLM baselines remain gated in `PENDING_RCA_BASELINES`; `incident_runner.py` and `blind_predictions.py` do not yet establish a complete unified LLM RCA pipeline).
- [ ] Timeline generation (`src/timeline/`) and main application entry point (`app/app.py`).
- [ ] Real public benchmark acquisition (LogHub Linux / RCAEval RE2), upstream license verification, and real labelled benchmark execution (synthetic test fixtures are not real benchmark results).
- [ ] Complete end-to-end blind prediction run and post-freeze scoring on verified real benchmark data.
- [ ] Freeze end-to-end blind prediction artifacts before scoring.
- [ ] Complete independent benchmark-label preparation and post-freeze scoring.

> The repository does not claim LLM RCA performance or real-benchmark RCA accuracy until the pending integrations, license verifications, and real labelled benchmark runs have been completed and evaluated.

## Research Positioning

This project is positioned as:

> **A research framework for evaluating whether structured, evidence-grounded reasoning improves the reliability and efficiency of LLM-based root-cause analysis for distributed-system incidents.**

It is intentionally not positioned as:

> "An LLM that automatically finds the root cause."

The primary research contribution is the evidence-grounded RCA methodology and its experimental evaluation, while the dashboard serves as the demonstration and analysis interface.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.

---

<p align="center">
  <b>Evidence • Reasoning • Verification • Reproducibility</b>
</p>
