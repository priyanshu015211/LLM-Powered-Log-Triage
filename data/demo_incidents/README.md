# Tracework presentation dataset

These 122 records are entirely synthetic, written for a fictional microservice environment. They contain routine background events, three isolated warning events and three clustered failure/security scenarios. All timestamps are interpreted as UTC by the project parser. No real credentials, customer data or actual company incidents are represented.

1. Restart the FastAPI server after installing the update.
2. Open Incidents, click Load presentation data, and click Detect incidents with the default 45-second gap and minimum 3 signals.
3. Expect three candidate cases. Open a case to view its event window and preselected candidate events. Repeat scanning does not duplicate identical clusters for the same dataset fingerprint.
4. In Investigation, retrieve evidence and explicitly annotate relevant links. In Root cause analysis, build the evidence package locally or use the configured LLM with consent. Compare with ground_truth.json only after generating your own conclusions.

The detector reads event timestamps and severity, not the answer key. At least one error is required per cluster. The simple temporal heuristic can merge unrelated failures or miss attacks that do not emit warning/error logs; it does not prove root cause or malicious activity. Severity is a heuristic signal, not business impact. The answer key is for offline comparison only. Do not upload it as model context. Existing Gemini/OpenAI configuration is unchanged.
