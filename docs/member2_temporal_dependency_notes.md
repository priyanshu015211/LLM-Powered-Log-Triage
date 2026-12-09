# Member 2 — temporal & dependency reasoning: contracts, limits and validation

## Edge-direction conventions (do not mix these up)

| Object | Direction | Example |
|---|---|---|
| Service dependency graph | consumer → provider | `checkout → database` |
| Temporal graph | earlier event → later event | `db-error → checkout-error` |
| Propagation path | provider (earlier) → consumer (later) | `database → checkout` |
| Temporal evidence annotation | provider event → consumer event | source = db event, target = checkout event |
| Dependency evidence annotation | consumer event → provider event | source = checkout event, target = db event |

In both annotations `candidate_event_id` is the **earlier provider-side event**.

## Input validation (`run_member2`)

`run_member2` calls `validate_records` first and raises `Member2InputError` (a `ValueError` carrying
the full `data_quality` report) **before any graph is built** when:

- event IDs are missing, blank, not strings (including unhashable values) or duplicated;
- a record is not a mapping;
- a timestamp is malformed (unparseable, blank string, no UTC offset, or `timestamp` and
  `timestamp_iso` disagree).

Missing timestamps / services / severities are *not* fatal: those events stay in the graph but cannot
take part in ordering or propagation. `data_quality_report` never raises on malformed input; it
reports `missing_*`, `invalid_*`, `duplicate_event_ids` and `usable_for_propagation` separately.
`timestamp_iso` (Member 1's canonical field) is authoritative; legacy `timestamp` is only a fallback.

## Dependency sources and trust

| `source` | Trust | Notes |
|---|---|---|
| `configured_dependency_map` (JSON/CSV) | highest | reviewed by a human |
| `trace_parent_child_call` | high | real parent→child span calls |
| `inferred_from_log_messages` | **heuristic** | a message naming a service is not proof of a call |
| `inferred_from_request_flow` | **heuristic** | request order is not proof of a call (async work, concurrency, retries, background jobs, reused request IDs) |

`confidence` on heuristic edges is a saturating function of the observation count, **not a calibrated
probability**. Use `min_observations` to drop one-off coincidences, and prefer trace-derived edges when
available. `is_heuristic_source()` / `HEURISTIC_SOURCES` identify the heuristic tiers.

Request-flow inference orders events by real UTC instant, treats events at the same instant as a tie
(no direction is invented, and service-name order is never a tie-breaker), and only counts a transition
between two consecutive single-service tiers.

## Temporal `window` strategy: scaling

Edges grow roughly as `n × (events per window)`. Measured on synthetic logs, 60 s window, 4 services
(`python -m scripts.benchmark_temporal_window`; raw results in `artifacts/benchmarks/`):

| events | events/s | adjacent edges | window edges | window build (s) | window peak mem |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 1 | 999 | 58,170 | 0.23 | 24.9 MB |
| 1,000 | 5 | 999 | 254,850 | 1.29 | — |
| 1,000 | 20 | 999 | 499,500 | 2.81 | — |
| 2,000 | 1 | 1,999 | 118,170 | 0.43 | 50.7 MB |
| 2,000 | 5 | 1,999 | 554,850 | 2.08 | — |
| 5,000 | 1 | 4,999 | 298,170 | 1.56 | — |
| 2,000 | 20 | 1,999 | > 1,000,000 | guard tripped | — |
| 5,000 | 5 / 20 | 4,999 | > 1,000,000 | guard tripped | — |

Memory is ≈ 430 bytes/edge (Python heap, measured with `tracemalloc` up to 150k edges; larger rows are
extrapolated, not measured). `Member2Config.max_temporal_edges` (default 1,000,000 ≈ 0.4–0.5 GB) makes
dense input fail fast with `TemporalGraphLimitError` instead of exhausting memory; use a smaller
`max_gap_seconds` or `edge_strategy="adjacent"` for such logs.

## Real LogHub validation (`python -m examples.run_real_loghub`)

Datasets are downloaded with `python -m scripts.download_loghub_samples` and checked against pinned
SHA-256 hashes (they are git-ignored). Reports are written to `artifacts/real_loghub/`.

| | OpenStack 2k | Linux 2k |
|---|---|---|
| SHA-256 | `025a1bc6…629f2f` | `b3e20bc1…e8e173` |
| lines → events / failures | 2000 → 2000 / 0 | 2000 → 1992 / 8 (`no_match`: `syslogd 1.4.1: restart.`) |
| line accounting | OK | OK |
| missing timestamp / service / severity | 0 / 0 / 0 | 0 / 0 / 1992 (syslog has no severity — never invented) |
| heuristic dependencies | `nova-api → nova-compute` (43 obs.) | none |
| propagation paths | 0 | 0 |

Both zero-path results are genuine negative findings (every OpenStack WARN is in the provider service
and none in the consumer; Linux has no dependency evidence), not parser gaps. LogHub has no ground-truth
root causes, so none of this is an RCA accuracy measurement.

## Known limitations

- Linux syslog has no year; the configured `default_year` (validated, 1970–2100) is recorded per event as
  `attributes["assumed_year"]` plus the `year_assumed` warning. A log that spans a New Year boundary will
  be mis-ordered across it.
- OpenStack timestamps carry no zone; UTC is assumed (`timestamp_tz_assumed`).
- Lines that match neither parser, and impossible dates (e.g. `Feb 30`, or `Feb 29` in a non-leap default
  year), are reported as parse failures rather than forced into events.
