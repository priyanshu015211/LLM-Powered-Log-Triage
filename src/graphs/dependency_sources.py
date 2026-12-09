"""Where service-dependency information comes from (convention: consumer -> provider).

Every edge records its provenance in the ``source`` field. Three trust tiers exist and
must not be mixed up when interpreting results:

* **Configured / trace-derived** (``configured_dependency_map``, ``trace_parent_child_call``):
  a reviewed file or real parent->child span calls. Highest trust.
* ``inferred_from_log_messages`` -- HEURISTIC. A service's log message *names* another known
  service (e.g. checkout logs "Request to database timed out" => checkout -> database). A
  mention is not proof of a call (incidental mentions, quoted hostnames, shared vocabulary).
* ``inferred_from_request_flow`` -- HEURISTIC. Consecutive service switches inside one request
  ID are read as caller -> callee. Order is not proof of a call: asynchronous work, concurrent
  fan-out, retries, background jobs and request IDs shared across operations all break it.

The ``confidence`` attached to heuristic edges is a saturating function of the observation
count (``n / (n + 1)`` with a cap). It is a **ranking heuristic, not a calibrated
probability**. Prefer trace-derived dependencies whenever they are available, and use
``min_observations`` to drop one-off coincidences. ``is_heuristic_source`` tells the tiers apart.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

INFERRED_SOURCE = "inferred_from_log_messages"
TRACE_SOURCE = "trace_parent_child_call"
REQUEST_FLOW_SOURCE = "inferred_from_request_flow"
MAX_REQUEST_FLOW_CONFIDENCE = 0.8
MAX_INFERRED_CONFIDENCE = 0.9

#: Sources whose edges are guesses from log content, not reviewed or trace-observed topology.
HEURISTIC_SOURCES = frozenset({INFERRED_SOURCE, REQUEST_FLOW_SOURCE})


def is_heuristic_source(source: str) -> bool:
    """True for edges inferred from log text / request order rather than configured or traced."""
    return source in HEURISTIC_SOURCES


def _clean_service_name(value: Any, *, field: str, where: str) -> str:
    """Require a string, strip it, and reject empty / whitespace-only names."""
    if not isinstance(value, str):
        raise ValueError(f"{where}: '{field}' must be a string, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{where}: '{field}' must not be empty or whitespace-only")
    return cleaned


def _clean_confidence(value: Any, *, where: str) -> float:
    """Parse a confidence from JSON (number) or CSV (text); require finite and 0 <= c <= 1."""
    error = f"{where}: 'confidence' must be a finite number between 0 and 1, got {value!r}"
    if isinstance(value, bool):
        raise ValueError(error)
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError as exc:
            raise ValueError(error) from exc
    elif isinstance(value, (int, float)):
        try:
            number = float(value)
        except (OverflowError, ValueError) as exc:
            raise ValueError(error) from exc
    else:
        raise ValueError(error)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise ValueError(error)
    return number


def _parse_instant(value: Any) -> datetime | None:
    """Parse an ISO-8601 string into a timezone-aware UTC datetime, else ``None``.

    Naive timestamps are rejected (``None``): without an offset they do not identify an instant
    and cannot be compared with aware ones.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
        offset = parsed.utcoffset()
    except (ValueError, OverflowError):
        return None
    if offset is None:
        return None
    try:
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def load_dependency_file(path: str | Path) -> list[dict[str, Any]]:
    """Load dependencies from ``.json`` (list or ``{"dependencies": [...]}``) or ``.csv``
    (columns ``consumer,provider`` plus optional ``source,confidence``).

    Raises ``ValueError`` with a descriptive message for any structural problem: a JSON document
    that is not a list/object, an object without a ``dependencies`` list, rows that are not
    objects, blank or non-string service names, and confidences that are non-numeric, non-finite
    or outside ``[0, 1]`` (validated identically for JSON and CSV).
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{p.name}: invalid JSON ({exc})") from exc
        if isinstance(data, Mapping):
            if "dependencies" not in data:
                raise ValueError(f"{p.name}: JSON object must contain a 'dependencies' list")
            rows = data["dependencies"]
        else:
            rows = data
        if not isinstance(rows, list):
            raise ValueError(
                f"{p.name}: dependencies must be a list of objects, got {type(rows).__name__}"
            )
    elif suffix == ".csv":
        with p.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            fields = set(reader.fieldnames or [])
            if not {"consumer", "provider"} <= fields:
                raise ValueError(f"{p.name}: CSV must have 'consumer' and 'provider' columns")
            rows = list(reader)
    else:
        raise ValueError(f"unsupported dependency file type: {p.suffix!r} (use .json or .csv)")

    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        where = f"dependency row {i}"
        if not isinstance(row, Mapping):
            raise ValueError(f"{where}: must be an object with 'consumer' and 'provider'")
        if "consumer" not in row or "provider" not in row:
            raise ValueError(f"{where}: needs non-empty 'consumer' and 'provider'")
        item: dict[str, Any] = {
            "consumer": _clean_service_name(row["consumer"], field="consumer", where=where),
            "provider": _clean_service_name(row["provider"], field="provider", where=where),
        }
        item["source"] = str(row.get("source") or "configured_dependency_map")
        if row.get("confidence") not in (None, ""):
            item["confidence"] = _clean_confidence(row["confidence"], where=where)
        out.append(item)
    return out


def infer_dependencies_from_messages(
    events: Iterable[Mapping[str, Any]],
    known_services: Sequence[str] | None = None,
    *,
    min_observations: int = 1,
) -> list[dict[str, Any]]:
    """Infer ``consumer -> provider`` edges from messages that name another service.

    HEURISTIC: a message that names another service is not proof that this service calls it.
    ``confidence = min(0.9, n / (n + 1))`` for n observations is a ranking heuristic, not a
    calibrated probability; ``observation_count = n``. Raise ``min_observations`` to drop
    one-off incidental mentions. Self-mentions are ignored. Matching is case-insensitive on
    whole words (``database`` does not match ``databases`` or ``database-backup``).
    """
    if min_observations < 1:
        raise ValueError("min_observations must be >= 1")
    records = [e for e in events if isinstance(e, Mapping)]
    services = sorted(
        {str(s).strip() for s in (known_services or [r.get("service") for r in records])
         if isinstance(s, str) and s.strip()}
    )
    patterns = {s: re.compile(rf"(?<![\w-]){re.escape(s)}(?![\w-])", re.IGNORECASE) for s in services}
    counts: Counter[tuple[str, str]] = Counter()
    for r in records:
        consumer, message = r.get("service"), r.get("message")
        if not isinstance(consumer, str) or not consumer.strip() or not isinstance(message, str):
            continue
        for provider, pat in patterns.items():
            if provider != consumer.strip() and pat.search(message):
                counts[(consumer.strip(), provider)] += 1
    return [
        {"consumer": c, "provider": p, "source": INFERRED_SOURCE,
         "confidence": round(min(MAX_INFERRED_CONFIDENCE, n / (n + 1)), 6), "observation_count": n}
        for (c, p), n in sorted(counts.items()) if n >= min_observations
    ]


def load_trace_dependencies(path: str | Path) -> list[dict[str, Any]]:
    """Load real, trace-derived dependencies written by the RCAEval adapter
    (``service_dependencies.json``: parent span service calls child span service).

    The file's own convention (``consumer_service -> dependency_service``) must match this
    project's ``consumer -> provider``; anything else is rejected rather than silently flipped.
    ``confidence = min(0.99, n / (n + 1))`` from ``call_count`` n; ``observation_count = n``.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, Mapping) or not isinstance(data.get("edges"), list):
        raise ValueError("trace dependency file must be an object with an 'edges' list")
    convention = data.get("direction_convention")
    if convention != "consumer_service -> dependency_service":
        raise ValueError(f"unsupported direction_convention: {convention!r}")
    out: list[dict[str, Any]] = []
    for i, edge in enumerate(data["edges"]):
        if not isinstance(edge, Mapping):
            raise ValueError(f"edge {i} must be an object")
        consumer, provider = edge.get("consumer_service"), edge.get("dependency_service")
        count = edge.get("call_count")
        if not (isinstance(consumer, str) and consumer.strip() and isinstance(provider, str) and provider.strip()):
            raise ValueError(f"edge {i} needs consumer_service and dependency_service")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"edge {i} needs integer call_count >= 1")
        if consumer.strip() == provider.strip():
            continue
        out.append({"consumer": consumer.strip(), "provider": provider.strip(), "source": TRACE_SOURCE,
                    "confidence": round(min(0.99, count / (count + 1)), 6), "observation_count": count})
    return out


def infer_dependencies_from_request_flow(
    events: Iterable[Mapping[str, Any]],
    *,
    id_key: str = "request_id",
    min_observations: int = 2,
) -> list[dict[str, Any]]:
    """Infer ``consumer -> provider`` edges from shared request IDs (no traces needed).

    HEURISTIC. For each request ID, events are ordered by their real instant (timestamps are
    parsed to timezone-aware UTC, so mixed UTC offsets and date boundaries order correctly).
    Events sharing the *same instant* are grouped into one tier. A transition ``A -> B`` is
    counted (one observation that A invoked B) only between two consecutive tiers that each
    contain exactly one distinct service. Tiers with several services, and events with the same
    timestamp, carry no precedence evidence, so no direction is invented for them (in particular
    service-name order is never used as a tie-breaker).

    Later-in-request is not proof of a call (asynchronous work, concurrent calls, retries,
    background jobs, request IDs reused across operations); treat the result as a candidate
    topology and prefer trace-derived dependencies when available. ``confidence =
    min(0.8, n / (n + 1))`` is a ranking heuristic, not a calibrated probability;
    ``observation_count = n``. Events with a missing/invalid/offset-less timestamp, or without a
    service or request ID, are ignored. The ID is read from the top level or from ``attributes``.
    """
    if min_observations < 1:
        raise ValueError("min_observations must be >= 1")
    flows: dict[str, list[tuple[datetime, str]]] = {}
    for r in events:
        if not isinstance(r, Mapping):
            continue
        attrs = r.get("attributes") if isinstance(r.get("attributes"), Mapping) else {}
        rid = r.get(id_key) or attrs.get(id_key)
        service = r.get("service")
        instant = _parse_instant(r.get("timestamp_iso"))
        if not (isinstance(rid, str) and rid and instant is not None
                and isinstance(service, str) and service.strip()):
            continue
        flows.setdefault(rid, []).append((instant, service.strip()))
    counts: Counter[tuple[str, str]] = Counter()
    for items in flows.values():
        tiers: dict[datetime, set[str]] = {}
        for instant, service in items:
            tiers.setdefault(instant, set()).add(service)
        ordered = [tiers[k] for k in sorted(tiers)]
        for earlier, later in zip(ordered, ordered[1:]):
            if len(earlier) == 1 and len(later) == 1:
                (a,), (b,) = earlier, later
                if a != b:
                    counts[(a, b)] += 1
    return [
        {"consumer": c, "provider": p, "source": REQUEST_FLOW_SOURCE,
         "confidence": round(min(MAX_REQUEST_FLOW_CONFIDENCE, n / (n + 1)), 6), "observation_count": n}
        for (c, p), n in sorted(counts.items()) if n >= min_observations
    ]
