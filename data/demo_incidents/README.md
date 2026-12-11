# Tracework synthetic demonstration datasets

## Signal showcase — 6 scenarios

`signal_showcase.jsonl` is a focused, fictional dataset with **474 events** across **8 services**, from **2026-12-03 10:00:00 through 10:18:04 UTC**. Its 414 INFO, 38 WARN, 21 ERROR and 1 FATAL records provide **60 explicit triage signals** and an observed warning/error onset for every service. Counts are computed from the telemetry; no labels are added to public logs.

Select **Signal showcase — 6 scenarios (synthetic)**. Triage signals are available immediately after loading. **Detect incidents** at the default **45-second gap / 3-signal minimum** produces **6 candidate cases**: 3 High, 2 Medium and 1 Critical. The dataset has **8 services with signals**; the detector groups their observations into **6 time-separated incident candidates**.

The six designed scenarios are database connection pool exhaustion, cache eviction pressure, signing-key mismatch, DNS resolver timeouts, queue backlog/capacity exhaustion, and worker heap exhaustion. The file includes 390 routine request-stage records, 6 pre-signal observations, 18 recovery observations, 48 signals inside failure windows, and 12 additional warnings. Warning-only noise must not be classified as an incident by the current detector.

The existing graph pipeline derives **7 request-order relationships** and **66 candidate propagation paths**. These remain heuristic observations, not captured distributed traces or proven causes. The `signal_showcase_ground_truth.json` teaching key is separate and is not opened by the application. Compare it after investigating; do not import it as logs or send it as model evidence.

Reproduce both files into a fresh or empty directory:

```bash
python -m scripts.generate_signal_showcase --out outputs/signal-showcase-reproduction
```

The generator refuses a nonempty output directory unless `--overwrite` is explicitly supplied. That option overwrites only the two showcase files and preserves unrelated files.

### Why the historical Linux sample can show no triage signals

The Linux syslog sample has no explicit severity field. Its parser intentionally retains severity as unknown, so the warning/error onset panel can legitimately be empty even when messages describe failures. The sample is not relabeled or modified by this update. Select this synthetic showcase or the incident lab when you need explicit severities for a presentation.

## Incident lab — 12 scenarios

`incident_lab.jsonl` adds **956 fictional log records** across **12 services**, from **2026-12-02 09:00:00 through 09:39:51 UTC**. It fits the current 2 MiB / 2,000-line workspace limits. It includes 800 routine request-stage records, 12 separated failure bursts, recovery observations, isolated warnings, and warning-only distractors.

Select **Incident lab — 12 scenarios (synthetic)** and use **Detect incidents** with a **45-second maximum gap** and **3 minimum warning/error signals**. The existing detector finds **12 candidate cases**: 7 High, 3 Medium, and 2 Critical. Each burst has eight signals. These are heuristic labels, not measured impact or proof of root cause.

The designed scenarios are database connection exhaustion, cache memory pressure, signing-key rotation mismatch, DNS resolver timeouts, a message-broker leader failure, inventory version conflicts, storage capacity exhaustion, an open payment circuit breaker, worker CPU saturation, database lock contention, stale session-cache generations, and worker heap exhaustion. They describe a fictional service environment, not attacks or outages at real companies.

The existing pipeline derives **20 heuristic service dependencies** from shared request IDs. It currently produces **178 candidate propagation paths** from the temporal and dependency graphs. These values are computed from the log records, not inserted into the UI. Request order is not a verified service call, and a candidate path is not causal proof.

`incident_lab_ground_truth.json` is a separate teaching answer key. The application, detector, retrieval, and provider workflows do not open this file. Compare it only after conducting your own investigation; do not import it as telemetry or send it as model evidence. The synthetic fixture is not a valid basis for claiming real-world RCA accuracy.

Reproduce the telemetry and key into a fresh folder:

```bash
python -m scripts.generate_incident_lab --out outputs/incident-lab-reproduction
```

The generator refuses to overwrite existing output unless `--overwrite` is explicitly passed. Its deterministic timestamps, content and ordering preserve the same event identifiers when loaded under the same source filename.

## Presentation dataset — three scenarios

These 122 records are entirely synthetic, written for a fictional microservice environment. They contain routine background events, three isolated warning events and three clustered failure/security scenarios. All timestamps are interpreted as UTC by the project parser. No real credentials, customer data or actual company incidents are represented.

1. Restart the FastAPI server after installing the update.
2. Open Incidents, click Load presentation data, and click Detect incidents with the default 45-second gap and minimum 3 signals.
3. Expect three candidate cases. Open a case to view its event window and preselected candidate events. Repeat scanning does not duplicate identical clusters for the same dataset fingerprint.
4. In Investigation, retrieve evidence and explicitly annotate relevant links. In Root cause analysis, build the evidence package locally or use the configured LLM with consent. Compare with ground_truth.json only after generating your own conclusions.

The detector reads event timestamps and severity, not the answer key. At least one error is required per cluster. The simple temporal heuristic can merge unrelated failures or miss attacks that do not emit warning/error logs; it does not prove root cause or malicious activity. Severity is a heuristic signal, not business impact. The answer key is for offline comparison only. Do not upload it as model context. Existing Gemini/OpenAI configuration is unchanged.
