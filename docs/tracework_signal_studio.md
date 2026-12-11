# Tracework Signal Studio update

This update adds a focused synthetic dataset with explicit triage signals and refines the workspace with softer surfaces, system typography, a floating application frame, clearer navigation, and an overview that places signals beside event activity.

The new **Signal showcase — 6 scenarios (synthetic)** contains **474 log events**, including **60 warning/error signals** across **8 services**. The existing detector finds **6 incident candidates** with its default settings. The earlier **Incident lab — 12 scenarios** remains available and its telemetry is unchanged.

## Install the update

Use **Tracework-Signal-Studio-Update.zip** as a cumulative overlay on your current Tracework project. It works with the earlier **Premium UI Fix** version shown in your screenshot and with the subsequent **Charts / Incident Lab** update. All of those chart and incident-lab additions are included, so this ZIP is the only update download you need for this step.

1. Stop the running server with **Ctrl+C**.
2. Extract the update ZIP into a temporary folder.
3. Copy its `app/`, `data/`, `scripts/`, `tests/`, and `docs/` contents into the matching folders in your existing project. Merge the folders and replace the included updated files. The extracted overlay is not a complete replacement for your project directory.
4. Restart from the project root, using the Python environment that already runs Tracework:

```powershell
python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

If your environment is named `.venv`, you can run its interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000** and press **Ctrl+Shift+R**. Keep the same browser profile, hostname, and port as before to retain your locally saved cases. `localhost:8000` and `127.0.0.1:8000` have separate browser storage.

The update preserves the `tracework-cases-v2` storage key. It does not contain `.env`, `app/investigation_api.py`, `src/llm/`, or dependency-manifest replacements. Your existing Gemini/provider configuration remains in those files. The included `app/web_api.py` adds the new dataset catalog entry and loader; merge those additions if you have made other custom changes to that file.

### Alternative: apply the patch

**tracework-signal-studio.patch** is an alternative based on the earlier **Premium UI Fix** files. If you already installed Charts / Incident Lab, use the ZIP overlay unless the patch check succeeds against your current files. Check before applying:

```powershell
git apply --check "C:\path\to\tracework-signal-studio.patch"
git apply "C:\path\to\tracework-signal-studio.patch"
```

Run the second command only after the check succeeds. A failed check means your files differ from the patch baseline and need a reviewed merge. Use the ZIP overlay or the patch once, then restart and hard-refresh.

## Load the showcase

On **Overview**, click **Load signal showcase**. The same source is available in the **Data source** selector and on the **Incidents** page.

The new version remembers your last successfully loaded catalog source. A browser with no saved source preference opens the showcase by default. Imported raw files remain session-local; their contents are not stored as a source preference.

Immediately after loading, the overview should show:

| Measurement | Expected result |
| --- | ---: |
| Parsed events | 474 |
| Warning / error signals | 60 |
| Observed services | 8 |
| Candidate propagation paths | 66 |
| Parse failures | 0 |

Triage signals do not require creating an incident first. The signal board reads the current events directly. **All signals** includes WARN, ERROR, CRITICAL, and FATAL records. **Error signals** includes ERROR, CRITICAL, and FATAL records; the showcase has **22** of those.

The board groups records by service, displays a representative event at the highest recorded severity, and initially shows three services. Click **Show all 8 services with signals** to see the rest. These are observed log levels, not automatic conclusions about root cause or business impact.

## What each signal action does

| Action | Result |
| --- | --- |
| **Inspect** | Opens the representative event's original record, timestamp, message, and identifier. |
| **Explore logs** | Opens Log explorer filtered to that service and the selected signal mode. Previous log filters are cleared first. |
| **Investigate** | Runs the existing detector at 45 seconds / 3 signals, then opens the candidate group containing that representative event. An already saved matching case is reused. |

If no qualifying detector group contains the chosen event, **Investigate** creates or reopens a labeled **manual signal review** containing that event. This supports reviewing an isolated warning without assigning it a detected-incident label.

Investigating one signal opens **one case**. To save all six detector groups, open **Incidents**, keep **Maximum gap (seconds) = 45** and **Minimum signals = 3**, then click **Detect incidents**. Repeated detection with unchanged data and settings reuses matching cases.

Opening an `Open` case changes it to `Investigating`. A previously resolved case retains its status. The incident register defaults to **This dataset**; choose **All datasets** to find older cases.

## Walk through a database investigation

1. On **Overview**, click **Load signal showcase**.
2. In **Triage signals**, select **Show all 8 services with signals**.
3. Find the **database** card and click **Inspect**. Its representative ERROR record occurs at **10:01:08 UTC on 3 December 2026** and describes a connection-acquisition timeout.
4. Close the event dialog, then click that card's **Investigate** button. The database error burst opens with its timeline and selected candidate events.
5. In **Evidence retrieval**, enter `connection pool` and click **Retrieve evidence**.
6. Find the earlier database warning at **10:01:00 UTC**, which mentions pool usage `96/100` and `oldest lease age=181s`.
7. In that result's **Candidate** selector, choose the database error at 10:01:08. The candidate and evidence must be distinct event IDs.
8. Assess whether the warning supports the error candidate. Choose **supporting** under **Operator assessment** when appropriate, then click **Attach evidence**. Use **contradicting** for a record that challenges your hypothesis.
9. Open **Root cause analysis** and click **Build evidence package**.

The package step runs on your local server and requires no model-provider key. It checks and assembles your selected candidates and annotations. Use **Export package JSON** to save the package, or **Download investigation report** for the case report.

For model-assisted hypotheses, keep your existing backend provider integration, check **Settings & data**, review the evidence and consent checkbox, then use **Generate & verify hypotheses**. The local package workflow has been tested without provider calls. This update does not establish that a live Gemini request succeeds with your local credentials or adapter.

## Why the Linux screenshot showed no signals

The supplied Linux syslog sample does not have an explicit severity field. Its parser deliberately preserves that field as unknown. The saved report contains **1,992 records with missing severity**, so it has no explicit warning/error onset entries.

Messages may still describe events worth investigating. The new empty state explains the missing severity, keeps raw-log browsing available when those records are loaded, and provides **Load signal showcase** for a presentation-ready source with explicit levels. Public Linux logs are left unchanged.

Archived reports show their saved aggregate observations. Event inspection and investigation require the corresponding raw logs; archived counts are not turned into invented event records.

## Showcase contents and interpretation

The telemetry covers **2026-12-03 10:00:00–10:18:04 UTC** and occupies **97,261 bytes**, within the existing **2 MiB / 2,000-line** workspace limits.

| Record level | Count |
| --- | ---: |
| INFO | 414 |
| WARN | 38 |
| ERROR | 21 |
| FATAL | 1 |
| Total | 474 |

The eight services are `api`, `auth`, `cache`, `database`, `dns`, `gateway`, `queue`, and `worker`. All eight have explicit signal records. The detector groups their observations into six separate time windows:

| First signal, UTC | Designed synthetic scenario | First root-service ERROR, UTC | Detector label |
| --- | --- | --- | --- |
| 10:01:00 | Database connection pool exhaustion | 10:01:08 | High |
| 10:04:00 | Cache eviction pressure | 10:04:08 | Medium |
| 10:07:00 | Signing-key mismatch | 10:07:08 | Medium |
| 10:10:00 | DNS resolver timeouts | 10:10:08 | High |
| 10:13:00 | Queue backlog and capacity exhaustion | 10:13:08 | High |
| 10:16:00 | Worker heap exhaustion | 10:16:08 | Critical |

Each burst has eight signal records. The file also includes 390 routine request-stage records, 6 observations before the bursts, 18 recovery records, and 12 extra warnings outside the error windows. Warning-only distractors do not pass the detector's requirement for at least one ERROR, CRITICAL, or FATAL event.

The graph derives **7 heuristic request-order relationships** and **66 candidate propagation paths**. They are computed from the telemetry, not entered as display values. They do not establish confirmed service calls or causal explanations. Detector labels are heuristics, not measured business impact.

`data/demo_incidents/signal_showcase_ground_truth.json` is a separate teaching answer key. The application, detector, retrieval, and provider workflows do not load it. Compare the intended scenarios only after conducting your investigation. This fictional dataset is for workflow practice and cannot support a claim of real-world RCA accuracy.

To reproduce the telemetry and key in a fresh or empty folder:

```powershell
python -m scripts.generate_signal_showcase --out outputs/signal-showcase-reproduction
```

The generator refuses a nonempty folder unless you explicitly use `--overwrite`. That option writes only the two showcase files and preserves unrelated files.

## Verification

The focused backend suite passed **58 tests**. It covers the new dataset, earlier incident lab, actual parsing and graph generation, six default detections, warning-only exclusions, matching event identifiers, answer-key isolation, specific missing-file recovery, and local evidence-package construction. Two existing third-party dependency deprecation warnings were reported.

```powershell
python -m pytest -q tests/test_signal_showcase.py tests/test_incident_lab.py tests/test_web_api.py tests/test_dataset_diagnostics.py tests/test_incident_detection.py tests/test_investigation_api.py
```

Browser verification passed **13 grouped workflow checks** against the real local FastAPI application with its Content Security Policy enabled. Follow-up checks confirmed that the final compact signal cards fit the target widths and that loading the showcase keeps its heading below the sticky toolbar. No uncaught JavaScript errors, failed assets, or provider calls were observed. The new check script can be run with the optional development dependencies:

```powershell
python -m pip install playwright
python -m playwright install chromium
python -m scripts.verify_tracework_studio --serve
```

The delivery's `docs/tracework_signal_studio_verification.json` records the completed checks. Playwright is an optional development dependency; the website does not need it to run.

## Four meaningful commits for this latest update

These groups cover the **Signal Studio changes only**, for a repository where the previous chart/incident-lab update has already been committed. Review any unrelated local changes in the same files before staging. The commands do not push a branch.

```powershell
git status --short
git diff --check

git add -- app/web_api.py scripts/generate_signal_showcase.py data/demo_incidents/signal_showcase.jsonl data/demo_incidents/signal_showcase_ground_truth.json data/demo_incidents/README.md tests/test_signal_showcase.py
git commit -m "feat(data): add synthetic showcase with explicit triage signals"

git add -- app/web/app.js app/web/workspace.js app/web/signals.js
git commit -m "feat(triage): open evidence investigations directly from service signals"

git add -- app/web/index.html app/web/studio.css
git commit -m "style(ui): refine the workspace and prioritize triage signals"

git add -- scripts/verify_tracework_ui.py scripts/verify_tracework_visuals.py scripts/verify_tracework_studio.py docs/tracework_signal_studio.md docs/tracework_signal_studio_verification.json
git commit -m "test(ui): verify signal drilldowns and document the studio workflow"
```

If the previous chart/incident-lab update has not been committed, review `git status --short` and the complete diff before grouping the cumulative changes. The four groups above assume that previous work is already committed.
