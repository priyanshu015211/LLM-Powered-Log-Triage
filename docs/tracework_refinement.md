# Tracework — dataset diagnostics and UI refinement

Prepared 12 December 2026. This update applies to the supplied Tracework project plus the incident-demo update. It keeps the existing FastAPI and vanilla JavaScript stack.

## Install the update

1. Stop the running Uvicorn process with **Ctrl+C**.
2. Extract **Tracework-Premium-UI-Fix.zip** into a separate folder.
3. Open your existing project root: the folder containing `app`, `data`, `requirements-dashboard.txt`, and `README.md`.
4. Merge the update's `app`, `data`, `tests`, `scripts`, and `docs` folders into that project, replacing only the files supplied in the update. Do not delete the existing folders first. This is an overlay, not a standalone project.
5. Merge these two exceptions into the end of your existing `.gitignore`. The supplied version includes them, but keep any additional ignore rules you have added locally:

```gitignore
!/data/synthetic_review1_incident.log
!/data/demo_incidents/presentation.log
```

6. Restart the server from the project root in your existing Python environment:

```powershell
python -m uvicorn app.web_api:app --host 127.0.0.1 --port 8000
```

7. Open **http://localhost:8000** and hard-refresh with **Ctrl+Shift+R**. Use the same hostname and port you used before: browser case storage is scoped to the origin, so `localhost:8000` and `127.0.0.1:8000` have separate case storage.

There are no new application dependencies or Node build steps. The update does not include `.env`, `app/investigation_api.py`, or `src/llm/client.py`, so it leaves your existing Gemini backend configuration in place. The server must be restarted for the Python fixes to take effect; a browser refresh alone only reloads the frontend.

### Patch alternative

If you prefer reviewing a Git diff, apply **tracework-premium-ui.patch** from the project root:

```powershell
git apply --check "$env:USERPROFILE\Downloads\tracework-premium-ui.patch"
git apply "$env:USERPROFILE\Downloads\tracework-premium-ui.patch"
```

The patch is based on the previously supplied Tracework archive with the incident-demo update applied. If `--check` reports a conflict, review the affected files and merge the changes instead of forcing the patch. The ZIP includes the two unchanged demo log fixtures for recovery; copy them from the ZIP if they are missing, even when using the patch.

## What caused the misleading warning

The screenshot's red sentence came from one catch-all backend handler. That handler returned the same text for several different problems: a missing fixture, invalid prepared JSON, a checksum mismatch, missing ground-truth isolation declarations, and an input exceeding the workspace limits.

The frontend then treated every failed dataset request as a disconnected API. It restored the previous source, but did not explain that it had done so. That is how a page could show the 10-event practice dataset and “API unavailable” even though the server had successfully answered with an HTTP 422 validation error.

The screenshot cannot identify which file or limit failed on your computer. Both synthetic fixtures were present in the supplied archives. Two concrete risks in the code were corrected or made diagnosable:

- `*.log` was ignored without exceptions for the two required synthetic fixtures. These files can disappear from a subsequent Git checkout if they were never added. The update includes both files and the explicit exceptions.
- Prepared RCAEval windows can exceed the dashboard's limits. The preparation script defaults to 600 seconds before and after the event; the interactive view permits at most 2 MiB per file, 2,000 physical log lines, and 2,000 dependency edges. A valid research artifact can still be too large for this view.

The yellow **synthetic data** notice was a correct provenance label. It remains visible in a more compact form with an expandable explanation.

## Corrected behavior

| Situation | Updated behavior |
|---|---|
| Dataset validation fails | Show the specific reason, the failed source, recovery guidance, and Retry. The local server remains marked online because it responded. |
| A source switch fails | Retain the previous data and filters and explicitly name the source still displayed. |
| Refresh removes the current source from the catalog | Keep a clearly labeled retained-session option selected. |
| Local server cannot be reached | Show Server offline and suggest checking the running Uvicorn terminal. |
| A missing presentation log is requested | Return an actionable HTTP 422 identifying `data/demo_incidents/presentation.log`, instead of an unhandled server error. |
| Files do not match their prepared manifest | Reject them and ask for consistent artifacts from the same preparation run. Checksums are not bypassed or rewritten. |
| Upload finishes while a source switch is pending | Keep the imported file active; discard the stale source response and clear the loading indicator. |
| Model configuration is inspected | Keep provider configuration separate from local server connectivity. Consent copy refers to the configured provider rather than assuming OpenAI. |

The connection badge can be clicked to recheck the local server. It is also refreshed by API responses and when the browser regains focus. It does not test Gemini credentials, model availability, quota, or billing.

### New error details

The backend returns structured errors with `code`, `message`, `recovery`, `dataset_id`, and, where relevant, a project-relative `artifact` filename. Missing files, malformed manifests, invalid dependency records, checksum failures, ground-truth isolation failures, and byte/line/edge limits have separate codes. Absolute server paths and parser exception contents are not exposed.

For an oversized RCAEval pilot, if its raw case is already downloaded, prepare a smaller window and then use **Refresh dataset**:

```powershell
python -m scripts.prepare_rcaeval_pilot --before-seconds 30 --after-seconds 30
```

Thirty seconds each way is a starting point, not a guarantee: dense telemetry may need a smaller window. Keep `normalized_logs.jsonl`, `service_dependencies.json`, and `adapter_manifest.json` together from the same preparation run. Do not manually alter checksums to make changed files pass validation.

## UI changes

- Neutral background and native system fonts, with a clearer heading hierarchy.
- Compact sidebar, understated selected state, and simple line icons instead of boxed icons on every navigation item.
- Softer cards, consistent rounded controls, quieter secondary actions, and more space around the main content.
- Compact source notices with visible synthetic provenance and expandable details.
- Distinct, actionable error messages with retry, retained-data context, and technical details.
- A subtle translucent header, restrained blue accents, and refined dialogs and tables.
- One explicit tablet/mobile layout to resolve the old conflicting breakpoints. Server status stays visible on small screens.
- Visible keyboard focus, a skip-to-workspace link, accessible connection labels, and reduced-motion support.

The existing log explorer, query builder, import/export, incident register, detection, timelines, evidence selection, topology, local evidence preview, optional provider workflows, and evaluation views remain available. Case storage uses the same key and format.

## Presentation workflow

1. Open **Incidents**.
2. Click **Load presentation data**, or select **Presentation incidents (synthetic)** in the source selector.
3. Leave **Maximum gap** at **45 seconds** and **Minimum warning/error signals** at **3**.
4. Click **Detect incidents**.
5. Open a detected case, review the timeline, and use **Build evidence package** in Root cause analysis for the local workflow.

Verified fixture results: **122 parsed events**, **zero parse failures**, and **three heuristic incident candidates**, containing **7, 7, and 6 signals**. Repeating detection does not duplicate the same candidates. Existing local incidents remain, so your total can exceed three. This is synthetic demonstration data, not company attack evidence or a real-world accuracy result.

## Verification

### Backend

```powershell
python -m pytest -q tests/test_dataset_diagnostics.py tests/test_web_api.py tests/test_investigation_api.py tests/test_incident_detection.py
```

Result in the verification environment: **43 passed** on Python 3.12. Two installed-dependency deprecation warnings appeared; these are unrelated to the screenshot's dataset warning.

### Browser

The browser checks passed in two runs: **10 workflow/recovery checks**, then **4 focused regression/rendering checks** after review fixes. The real frontend and FastAPI server were exercised over localhost HTTP with the application's Content Security Policy enabled. Checks cover incident detection and deduplication, log filtering, event dialogs, topology drilldown, local evidence preview, HTTP-error recovery, transport-error recovery, retained source selection, connection accessibility, and upload/source-switch races.

Overview layouts were checked at **320, 390, 768, 820, 1024, and 1440 pixels**. Incidents were also checked at **320 and 390 pixels**. All desktop sidebar actions fit at **1440 × 900**. No uncaught JavaScript errors or page-level horizontal overflow were observed at these sizes.

Optional reproduction (test tools only; not required to run the app):

```powershell
python -m pip install playwright
python -m playwright install chromium
python -m scripts.verify_tracework_ui --serve --output outputs/ui-verification
python -m scripts.verify_tracework_ui_edges --output outputs/ui-verification-edge
```

JavaScript syntax and `git diff --check` also passed. No live Gemini or other model-provider call was made, and no benchmark performance or root-cause accuracy claim is implied by these checks.

## Update contents

| File | Purpose |
|---|---|
| `app/web_api.py` | Structured dataset diagnostics and local health endpoint |
| `app/web/app.js` | Accurate connection state, recoverable errors, retained datasets, compact source notices, refined metric icons |
| `app/web/index.html` | Load the refinement stylesheet; accessible header and content navigation |
| `app/web/polish.css` | Selective visual refinement and responsive layouts |
| `app/web/workspace.js` | Provider-neutral copy and safe follow-up behavior after dataset loading |
| `.gitignore` | Keep the two required synthetic log fixtures trackable |
| `data/synthetic_review1_incident.log` | Original 10-line practice fixture, included for recovery |
| `data/demo_incidents/presentation.log` | Original 122-line presentation fixture, included for recovery |
| `tests/test_dataset_diagnostics.py` | Meaningful error/integrity/limit regressions |
| `scripts/verify_tracework_ui.py` | Optional browser workflow and recovery checks |
| `scripts/verify_tracework_ui_edges.py` | Focused retained-source, accessibility, and upload-race checks |
| `docs/tracework_refinement.md` | This installation and verification guide |

The original `app/web/styles.css` remains required. The new stylesheet is loaded after it to refine the selected surfaces without removing existing component styling.
