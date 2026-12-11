# Tracework: interactive charts and the incident lab

This update refines the existing Tracework interface, adds interactive charts, and makes the path from an incident to its investigation explicit. The new **Incident lab — 12 scenarios (synthetic)** dataset contains 956 log events and produces 12 incident candidates with the existing detector's default settings.

The lab is fictional demonstration data. Its counts, service relationships, and candidate paths are calculated by the application from the supplied telemetry. Detection and propagation are heuristics; neither establishes a confirmed root cause.

## 1. Install the update

Use **Tracework-Charts-Incident-Lab-Update.zip** as an overlay on the project that already contains the latest **Premium UI Fix** update. Keep using your existing project and Python environment.

1. Stop the running Uvicorn process with **Ctrl+C** in its terminal.
2. Extract the update ZIP into a temporary folder. Locate the update's `app/`, `data/`, `scripts/`, `tests/`, and `docs/` folders.
3. Copy the updated files into the corresponding folders in your existing project. Merge the folders; do not replace the entire project directory with the extracted update.
4. Keep your existing `.env`, virtual environment, installed public datasets, and provider integration. The update does not require a new API key or a provider change. Its frontend files and new dataset do not configure Gemini.
5. The overlay updates `app/web_api.py` to register the new dataset. If you have made additional local changes to that file, merge its dataset catalog, loader, and recovery additions into your version. Preserve custom provider work in files such as `app/investigation_api.py` and `src/llm/`.

If you prefer applying a patch, **tracework-charts-incident-lab.patch** is the alternative to copying the overlay files. From your project root, first check whether the patch matches your version:

```powershell
git apply --check "C:\path\to\tracework-charts-incident-lab.patch"
git apply "C:\path\to\tracework-charts-incident-lab.patch"
```

Use the second command only if the check succeeds. A failed check means your files differ from the patch's baseline; review and merge the changes. Apply either the ZIP overlay or the patch once.

### Restart on Windows

In PowerShell, open the folder containing `app/web_api.py` and run:

```powershell
Set-Location "C:\path\to\your\Tracework-project"
python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

Use the same Python environment that previously ran Tracework. If that environment is named `.venv`, you can run its interpreter directly without activating it:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

Open **http://localhost:8000** and press **Ctrl+Shift+R** to reload the JavaScript and styles. Continue using the same browser profile, hostname, and port as before: browser case storage for `localhost:8000` is separate from storage for `127.0.0.1:8000` or another port.

The application retains the existing `tracework-cases-v2` storage key. Installing the update does not intentionally clear saved cases. A hard refresh reloads assets without clearing that storage. Avoid clearing site data when you want to keep your cases.

## 2. Load the new dataset and open an investigation

Follow this exact route:

1. Open **Incidents** in the sidebar.
2. Under **Discover incidents**, select **Load incident lab**. You can also select **Incident lab — 12 scenarios (synthetic)** in the **Data source** selector.
3. Keep **Maximum gap (seconds)** at **45** and **Minimum signals** at **3**.
4. Select **Detect incidents**. With the unchanged bundled file, the detector finds **12 candidates**. The incident register moves into view and shows the saved cases.
5. Select **Open investigation** on a case. To follow the example below, select **Open first investigation** in the detection summary; it opens the earliest detected burst, at **09:01:00 UTC on 2 December 2026**.

Loading the dataset populates charts and logs. **Detect incidents** creates case records; it does not automatically open an investigation. Repeating detection with the same settings and unchanged data reuses matching detections instead of creating duplicates.

Opening an `Open` case explicitly changes its status to `Investigating`. Opening an already `Resolved` case keeps its status. You can change status in the incident register. The register defaults to **This dataset**; switch to **All datasets** to find cases from an earlier source. The sidebar count includes saved cases across datasets.

The detector's case titles are generated from the observed burst, such as **database / correlated error burst**. The numbered scenario names in this guide are teaching descriptions, not titles or answers inserted into detection output. Case IDs are generated when you save the cases.

The register displays newly saved cases first, so its first row after a fresh scan is the **09:34 worker** burst. **Open first investigation** in the summary opens the chronologically first detection, the **09:01 database** burst. For the walkthrough, use that summary button or locate the database case with the 09:01 time window.

### Review and attach evidence

For the first database incident:

1. In **Investigation**, inspect the **Event timeline** and the preselected events in **Candidate selection**. The default **Incident window** limits the timeline to the detected burst and its surrounding context. Use **Whole dataset** when you need a broader view.
2. In **Evidence retrieval**, enter `connection pool` into **Evidence query**, then select **Retrieve evidence**.
3. Find the earlier `database` warning around **09:01:00 UTC**, whose message mentions the connection pool and its oldest lease. Use **Inspect event** to check its timestamp, message, and ID.
4. In that result's **Candidate** selector, choose the distinct `database` error from about **09:01:03 UTC**. The warning and the candidate must be different event IDs; an event cannot serve as evidence for itself.
5. Choose **supporting** under **Operator assessment** only after assessing the relationship, then select **Attach evidence**. The warning now appears under **Annotated evidence**. If another record challenges your hypothesis, attach it with **contradicting** instead.
6. Open **Root cause analysis** from the sidebar or the investigation step navigation, then select **Build evidence package**.

**Build evidence package** runs locally and needs no provider key or provider-consent checkbox. It assembles the selected candidates and validated evidence annotations. It does not generate an LLM diagnosis. Use **Export package JSON** to save the resulting package.

The retrieval score measures lexical relevance. A supporting or contradicting label records your explicit assessment; it is not an automatic causal judgment. Check the actual evidence before presenting a conclusion.

### Optional model-assisted analysis

If you already configured Gemini or another supported provider in your backend, keep that integration. Open **Settings & data** to inspect the reported provider configuration. A “Configured” key or “Installed” SDK is configuration status, not proof of a successful provider call.

To request model hypotheses, return to **Root cause analysis**, review the selected evidence, check the consent checkbox, and select **Generate & verify hypotheses**. The UI sends the selected redacted evidence to the configured backend provider workflow. Inspect the returned references, verification report, and ranking limitations before interpreting the hypotheses.

This update's verification exercised local packages and browser workflows. **No live Gemini or other provider call was verified as part of this update.** Model availability, credentials, quotas, and your local adapter determine whether the optional provider step succeeds.

## 3. What is in the incident lab?

The bundled telemetry covers **2026-12-02 09:00:00 through 09:39:51 UTC**. It occupies **189,602 bytes**, within the existing **2 MiB / 2,000-line** workspace limits.

| Measurement | Bundled dataset result |
| --- | ---: |
| Parsed events / physical lines | 956 |
| INFO records | 836 |
| WARN records | 66 |
| ERROR records | 52 |
| FATAL records | 2 |
| Warning / error signals | 120 |
| Parse failures | 0 |
| Observed services | 12 |
| Detected incident candidates at 45 seconds / 3 signals | 12 |
| Heuristic service relationships | 20 |
| Candidate propagation paths with the current graph configuration | 178 |

The 12 services are `auth`, `cache`, `catalog`, `checkout`, `database`, `dns`, `gateway`, `inventory`, `payments`, `queue`, `storage`, and `worker`.

There are 800 routine request-stage records, 36 recovery records, 96 signals inside the 12 failure bursts, and 24 additional warnings. Isolated warnings and warning-only clusters provide examples the detector should exclude. Each qualifying burst contains eight signals, including at least one ERROR or FATAL record.

### Designed scenarios

These are the author's intended synthetic scenarios. Investigators should form hypotheses from telemetry before comparing their findings with the separate answer key.

| First signal, UTC | Designed scenario | Detector severity |
| --- | --- | --- |
| 09:01:00 | Database connection pool exhaustion | High |
| 09:04:00 | Cache memory pressure and eviction storm | High |
| 09:07:00 | Signing-key rotation mismatch | Medium |
| 09:10:00 | DNS resolver timeouts | High |
| 09:13:00 | Message-broker partition unavailable | High |
| 09:16:00 | Inventory optimistic-lock conflicts | Medium |
| 09:19:00 | Storage volume capacity reached | Critical |
| 09:22:00 | Payment circuit breaker opened | High |
| 09:25:00 | Worker CPU saturation and missed leases | High |
| 09:28:00 | Database lock contention | High |
| 09:31:00 | Stale session-cache generation | Medium |
| 09:34:00 | Worker heap exhaustion and restart | Critical |

The detector assigns **7 High, 3 Medium, and 2 Critical** labels from signal composition. Those labels are not measured business impact. These scenarios do not establish that an attack occurred.

The 20 service relationships are inferred from repeated shared request IDs and event order. They are not captured distributed traces or verified calls. The 178 propagation paths are possible sequences produced by the existing graph pipeline, not 178 additional incidents or proven causes. Counts can change if you change the telemetry or graph settings.

### Telemetry and the separate answer key

| File | Purpose |
| --- | --- |
| `data/demo_incidents/incident_lab.jsonl` | Telemetry loaded by the application |
| `data/demo_incidents/incident_lab_ground_truth.json` | Offline teaching comparison after investigation |
| `scripts/generate_incident_lab.py` | Deterministic generator for both files |

The loader, detector, retrieval, and provider workflows do not read the answer key. Do not import it as logs or add it to model evidence. Success on these designed examples is not a real-world accuracy benchmark.

To reproduce the files in a fresh output directory:

```powershell
python -m scripts.generate_incident_lab --out outputs/incident-lab-reproduction
```

The generator refuses to overwrite existing output unless you explicitly supply `--overwrite`.

## 4. Use the new charts

| Area | Interaction | What it represents |
| --- | --- | --- |
| **Severity distribution** | Hover or focus a legend item to inspect its count; select it to open matching logs | Actual parsed severity counts |
| **Event activity** | Switch between **All events** and **Signals**; hover or focus a time bin, then select it | Equal UTC bins with observed counts; warning/error bars are a subset of all events |
| **Services observed** | Select a service row; use **Show all 12 services** to expand the ranking | Per-service event volume and signal share |
| **Service topology** | Select a node or use the service selector; choose **Open service logs** | Recorded consumer-to-provider relationships with provenance |
| **Candidate propagation paths** | Expand a path's details or select **Source event** / **Target event** | Candidate sequences linked to their actual log records |

The activity plot uses the observed bin counts without smoothing that invents peaks between them. Drilldowns clear previous log filters before applying the selected severity, service, or time window. In **Log explorer**, select **Clear** to return to the whole dataset.

Keyboard access is available: use **Tab** to reach controls and chart targets, **Enter** or **Space** to activate them, and **Left/Right**, **Home**, or **End** to move between activity bins. Topology nodes can also be selected with the keyboard. Use the topology zoom buttons and **Reset view**, drag the graph background to pan, or use **Ctrl/Command + scroll** to zoom.

Archived reports can display their saved aggregate counts, but individual-record drilldowns require raw logs. The interface identifies that distinction. The topology layout does not encode temporal or causal order.

The relationship list initially shows six rows; **Show all 20 relationships** reveals the rest for this dataset. Candidate paths also begin with six compact cards. **Show 6 more paths** expands that preview to 12; **Export all evidence** includes all 178 candidate paths and their recorded provenance. The visible preview is not the complete path count.

## 5. If the expected result is missing

| Symptom | Check |
| --- | --- |
| No incident-lab option or old charts | Confirm you copied the update into the folder actually served by Uvicorn, restart the server, then hard-refresh the browser. |
| Dataset loaded but no saved cases | Open **Incidents** and select **Detect incidents**. Selecting a dataset alone does not create cases. |
| Different number of candidates | Confirm the incident-lab source, 45-second gap, 3-signal minimum, and unchanged bundled file. Detector settings intentionally affect grouping. |
| “Already saved” after detection | Matching candidates already exist. Open their cases in the register instead of creating duplicates. |
| Older cases appear missing | Choose **All datasets**, clear the incident search/status filters, and use the same browser origin and profile as before. |
| “Matching raw data required” | Re-select the original bundled source or re-import the same original file. A case is tied to its dataset identity, fingerprint, source, and event IDs. |
| Case limit reached | The workspace stores at most 100 cases. Delete an unneeded case through **More → Delete case**, then detect again. |
| Missing incident-lab file | Restore `data/demo_incidents/incident_lab.jsonl` from the update. The teaching answer key is not required for loading or detection. |
| No LLM result after building a package | **Build evidence package** is the local evidence step. Model hypotheses require a configured provider and the separate consented action. |

An OpenStack sample containing only INFO and WARN records can legitimately produce zero detected incidents: the detector requires at least one ERROR, CRITICAL, or FATAL record in a qualifying group. Use the incident lab for this demonstration; lowering a threshold does not create missing error evidence.

## 6. Verification and meaningful commits

Dataset checks cover deterministic reproduction, workspace limits, parsing, 12 default detections, exclusion of warning-only noise, inferred relationships, candidate paths, answer-key isolation, missing-file recovery, and local evidence packages. Browser checks cover chart drilldowns, keyboard interactions, source switching, saved cases, incident opening, evidence annotation, and local package generation. The accompanying `docs/tracework_charts_incident_lab_verification.json` records the verification outcomes.

To rerun the focused backend checks from the project root:

```powershell
python -m pytest -q tests/test_incident_lab.py tests/test_incident_detection.py tests/test_web_api.py tests/test_dataset_diagnostics.py tests/test_investigation_api.py
```

The optional browser check uses Playwright and a separate local server on port 8012. It creates its own browser context and blocks provider calls:

```powershell
python -m pip install playwright
python -m playwright install chromium
python -m scripts.verify_tracework_visuals --serve
```

Playwright is a development verification dependency, not required to run the website.

If you want separate commits, use meaningful groups after reviewing your working tree. The commands below stage only the named update files. They do not stage `.env` or unrelated provider changes; review any additional local modifications inside a listed file before committing it.

```powershell
git status --short
git diff --check

git add -- app/web_api.py scripts/generate_incident_lab.py data/demo_incidents/incident_lab.jsonl data/demo_incidents/incident_lab_ground_truth.json data/demo_incidents/README.md tests/test_incident_lab.py
git commit -m "feat(data): add reproducible incident lab with twelve scenarios"

git add -- app/web/visuals.js app/web/visuals.css app/web/index.html
git commit -m "feat(ui): add interactive log charts and service topology"

git add -- app/web/app.js app/web/workspace.js app/web/polish.css
git commit -m "feat(workspace): streamline incident selection and investigation entry"

git add -- scripts/verify_tracework_ui.py scripts/verify_tracework_ui_edges.py scripts/verify_tracework_visuals.py docs/tracework_charts_incident_lab.md docs/tracework_charts_incident_lab_verification.json
git commit -m "test(ui): verify chart drilldowns and document the incident workflow"
```
