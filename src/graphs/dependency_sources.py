"""Where service-dependency information comes from (convention: consumer -> provider).

Two sources, both recorded in each edge's ``source`` field:

* ``configured`` — a reviewed file (JSON or CSV). Highest trust.
* ``inferred_from_log_messages`` — a service's log message names another known service
  (e.g. checkout logs "Request to database timed out" => checkout -> database).
  This is a HEURISTIC, capped at confidence 0.9, and should be reviewed by a human.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

INFERRED_SOURCE = "inferred_from_log_messages"
TRACE_SOURCE = "trace_parent_child_call"
REQUEST_FLOW_SOURCE = "inferred_from_request_flow"
MAX_REQUEST_FLOW_CONFIDENCE = 0.8
MAX_INFERRED_CONFIDENCE = 0.9


def load_dependency_file(path: str | Path) -> list[dict[str, Any]]:
    """Load dependencies from ``.json`` (list or ``{"dependencies": [...]}``) or ``.csv``
    (columns ``consumer,provider`` plus optional ``source,confidence``)."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data["dependencies"] if isinstance(data, Mapping) else data
    elif p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    else:
        raise ValueError(f"unsupported dependency file type: {p.suffix!r} (use .json or .csv)")
    if not isinstance(rows, list):
        raise ValueError("dependency file must contain a list of dependencies")
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping) or not row.get("consumer") or not row.get("provider"):
            raise ValueError(f"dependency row {i} needs non-empty 'consumer' and 'provider'")
        item: dict[str, Any] = {"consumer": str(row["consumer"]).strip(), "provider": str(row["provider"]).strip()}
        item["source"] = str(row.get("source") or "configured_dependency_map")
        if row.get("confidence") not in (None, ""):
            item["confidence"] = float(row["confidence"])
        out.append(item)
    return out


def infer_dependencies_from_messages(
    events: Iterable[Mapping[str, Any]],
    known_services: Sequence[str] | None = None,
    *,
    min_observations: int = 1,
) -> list[dict[str, Any]]:
    """Infer ``consumer -> provider`` edges from messages that name another service.

    ``confidence = min(0.9, n / (n + 1))`` for n observations; ``observation_count = n``.
    Self-mentions are ignored. Matching is case-insensitive on whole words.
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

    For each request ID seen in more than one service, events are ordered by timestamp and every
    consecutive switch ``A -> B`` counts as one observation that A (earlier) invoked B (later).
    This is a HEURISTIC: later-in-request is not proof of a call. ``confidence =
    min(0.8, n / (n + 1))``; ``observation_count = n``. Events without a timestamp, service or
    ID are ignored. The ID is read from the top level or from ``attributes``.
    """
    if min_observations < 1:
        raise ValueError("min_observations must be >= 1")
    flows: dict[str, list[tuple[str, str]]] = {}
    for r in events:
        if not isinstance(r, Mapping):
            continue
        attrs = r.get("attributes") if isinstance(r.get("attributes"), Mapping) else {}
        rid = r.get(id_key) or attrs.get(id_key)
        stamp, service = r.get("timestamp_iso"), r.get("service")
        if not (isinstance(rid, str) and rid and isinstance(stamp, str) and stamp
                and isinstance(service, str) and service.strip()):
            continue
        flows.setdefault(rid, []).append((stamp, service.strip()))
    counts: Counter[tuple[str, str]] = Counter()
    for items in flows.values():
        items.sort()
        for (_, a), (_, b) in zip(items, items[1:]):
            if a != b:
                counts[(a, b)] += 1
    return [
        {"consumer": c, "provider": p, "source": REQUEST_FLOW_SOURCE,
         "confidence": round(min(MAX_REQUEST_FLOW_CONFIDENCE, n / (n + 1)), 6), "observation_count": n}
        for (c, p), n in sorted(counts.items()) if n >= min_observations
    ]
