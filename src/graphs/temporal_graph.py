"""Build candidate temporal relationships from canonical LogEvent records.

Events without timestamps are retained as nodes but do not participate in temporal
ordering. Edges represent candidate chronology, not proof of causality.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Mapping, Sequence

import networkx as nx

_UNSET = object()
DEFAULT_MAX_TEMPORAL_EDGES = 1_000_000


def _get(event: Any, key: str, default: Any = None) -> Any:
    if isinstance(event, Mapping):
        return event.get(key, default)
    return getattr(event, key, default)


def _coerce_datetime(value: Any, event_id: Any, field: str) -> datetime:
    """Convert one timestamp value (ISO string or datetime) to a datetime, validating its zone."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(
                value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
            )
        except ValueError as exc:
            raise ValueError(f"Event {event_id!r} has invalid timestamp {value!r}") from exc
    if not isinstance(value, datetime):
        raise ValueError(f"Event {event_id!r} timestamp must be datetime, ISO string, or None")
    try:
        offset = value.utcoffset()
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"Event {event_id!r} has invalid timestamp timezone") from exc
    if value.tzinfo is not None and offset is None:
        raise ValueError(f"Event {event_id!r} has invalid timestamp timezone")
    return value


def event_timestamp(event: Any, event_id: Any) -> datetime | None:
    """Return the event's timestamp, or ``None`` when it has none. Raises ``ValueError`` if invalid.

    ``timestamp_iso`` is the authoritative field (Member 1's canonical record contract) and must
    carry an explicit UTC offset. The legacy ``timestamp`` field is used only when
    ``timestamp_iso`` is absent. When *both* are present they must denote the same instant;
    a disagreement is an error rather than a silent preference for one of them. (A naive legacy
    value has no instant to compare, so it is ignored in favour of ``timestamp_iso``.)
    """
    iso_value = _get(event, "timestamp_iso")
    legacy_value = _get(event, "timestamp")
    if iso_value is not None:
        stamp = _coerce_datetime(iso_value, event_id, "timestamp_iso")
        # Canonical timestamp_iso strings must carry an explicit UTC offset.
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError(f"Event {event_id!r} timestamp_iso must include a UTC offset")
        if legacy_value is not None:
            other = _coerce_datetime(legacy_value, event_id, "timestamp")
            if other.utcoffset() is not None and other != stamp:
                raise ValueError(
                    f"Event {event_id!r} has inconsistent timestamps: timestamp_iso="
                    f"{stamp.isoformat()!r} but timestamp={other.isoformat()!r}; "
                    "timestamp_iso is authoritative, so both must denote the same instant"
                )
        return stamp
    if legacy_value is None:
        return None
    # Naive datetimes remain supported only for legacy ``timestamp`` dictionaries.
    return _coerce_datetime(legacy_value, event_id, "timestamp")


_timestamp = event_timestamp  # backward-compatible private alias


def _context(event: Any) -> dict[str, str]:
    attrs = _get(event, "attributes", {}) or {}
    result: dict[str, str] = {}
    for key in ("incident_id", "request_id", "trace_id", "correlation_id"):
        value = _get(event, key) or (attrs.get(key) if isinstance(attrs, Mapping) else None)
        if value is not None and str(value).strip():
            result[key] = str(value).strip()
    return result


class TemporalGraphLimitError(ValueError):
    """Raised when building the temporal graph would exceed the configured edge budget."""


class TemporalEventGraph:
    """Construct a time-windowed graph of candidate temporal relationships.

    Temporal edges point from an earlier event to a later event. By default,
    only consecutive timestamped records no more than 60 seconds apart are
    connected. ``max_gap_seconds=None`` explicitly disables the gap limit.

    Edge strategies:

    * ``"adjacent"`` (default, backward compatible): link each event only to
      the next event in sorted order.
    * ``"window"``: link every earlier event to every strictly later event
      within ``max_gap_seconds``. Unlike ``"adjacent"``, an unrelated event that
      happens to sit between two related events can neither block nor bridge
      them, which is required to detect multi-hop propagation. A finite window
      is mandatory for this strategy (it would otherwise be O(n^2) over the
      whole log).

    Scaling: ``adjacent`` adds at most n-1 edges. ``window`` adds one edge per eligible
    (earlier, later) pair inside the window, i.e. roughly ``n * d`` edges where ``d`` is the
    mean number of events per window, so a dense burst (thousands of events inside one window)
    grows quadratically in that burst size. ``max_edges`` defaults to 1,000,000 as a resource guard; pass None explicitly to disable it. Building stops with
    ``TemporalGraphLimitError`` (and leaves an empty graph) instead of exhausting memory.
    ``scripts/benchmark_temporal_window.py`` measures nodes, edges, runtime and peak memory.

    ``timestamp_iso`` is the authoritative timestamp field; see ``event_timestamp``.
    """
    STRATEGIES = ("adjacent", "window")

    def __init__(
        self,
        max_gap_seconds: float | None = 60.0,
        edge_strategy: str = "adjacent",
        max_edges: int | None = DEFAULT_MAX_TEMPORAL_EDGES,
    ) -> None:
        self._validate_gap(max_gap_seconds)
        self._validate_strategy(edge_strategy, max_gap_seconds)
        if max_edges is not None and (
            isinstance(max_edges, bool) or not isinstance(max_edges, int) or max_edges < 0
        ):
            raise ValueError("max_edges must be a non-negative integer or None")
        self.max_gap_seconds = max_gap_seconds
        self.edge_strategy = edge_strategy
        self.max_edges = max_edges
        self.graph = nx.DiGraph()

    @classmethod
    def _validate_strategy(cls, strategy: str, window: float | None) -> None:
        if strategy not in cls.STRATEGIES:
            raise ValueError(f"edge_strategy must be one of {cls.STRATEGIES}")
        if strategy == "window" and window is None:
            raise ValueError("edge_strategy='window' requires a finite max_gap_seconds")

    @staticmethod
    def _validate_gap(value: float | None) -> None:
        if value is None:
            return
        error = "max_gap_seconds must be a finite non-negative number or None"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(error)
        try:
            normalized = float(value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(error) from exc
        if not math.isfinite(normalized) or normalized < 0:
            raise ValueError(error)

    def build(
        self,
        events: Sequence[Any],
        *,
        max_gap_seconds: float | None | object = _UNSET,
        edge_strategy: str | None = None,
        include_edges: bool = True,
    ) -> nx.DiGraph:
        """Build nodes and, unless disabled, candidate temporal edges.

        ``include_edges=False`` is intended for temporal ablations: timestamps are still
        parsed and nodes are retained, but no candidate-pair generation or edge-budget
        enforcement takes place.
        """
        # Omitted means use the constructor default; explicit None disables the gap limit.
        window = self.max_gap_seconds if max_gap_seconds is _UNSET else max_gap_seconds
        strategy = self.edge_strategy if edge_strategy is None else edge_strategy
        self._validate_gap(window)
        self._validate_strategy(strategy, window)
        self.graph.clear()
        if not events:
            return self.graph

        rows: list[dict[str, Any]] = []
        explicit_ids: set[str] = set()
        for event in events:
            supplied_id = _get(event, "event_id")
            if supplied_id is not None:
                if not isinstance(supplied_id, str) or not supplied_id.strip():
                    raise ValueError("event_id must be a non-blank string")
                if supplied_id in explicit_ids:
                    raise ValueError(f"duplicate event_id: {supplied_id}")
                explicit_ids.add(supplied_id)

        generated_ids: set[str] = set()
        for index, event in enumerate(events):
            event_id = _get(event, "event_id")
            if event_id is None:
                if not isinstance(event, Mapping):
                    raise ValueError("LogEvent must provide event_id")
                event_id = f"E{index}"
                while event_id in explicit_ids or event_id in generated_ids:
                    event_id += "_generated"
                generated_ids.add(event_id)
            stamp = event_timestamp(event, event_id)
            rows.append({
                "id": event_id, "event": event, "stamp": stamp,
                "index": index, "context": _context(event),
            })

        awareness = {
            r["stamp"].utcoffset() is not None
            for r in rows if r["stamp"] is not None
        }
        if len(awareness) > 1:
            raise ValueError("event timestamps must not mix timezone-aware and naive values")
        for row in rows:
            stamp = row["stamp"]
            if stamp is not None and stamp.utcoffset() is not None:
                row["stamp"] = stamp.astimezone(timezone.utc)

        for row in rows:
            event, stamp = row["event"], row["stamp"]
            self.graph.add_node(
                row["id"], timestamp=stamp, timestamp_iso=_get(event, "timestamp_iso"),
                temporal_unavailable=stamp is None,
                level=_get(event, "level", _get(event, "severity")),
                severity=_get(event, "severity", _get(event, "level")),
                service=_get(event, "service"), message=_get(event, "message"),
                source_file=_get(event, "source_file"), line_number=_get(event, "line_number"),
                template=_get(event, "template"), template_id=_get(event, "template_id"),
                event_id=row["id"], correlation_context=row["context"],
            )

        # Ablation runs still need validated event nodes and their attributes, but
        # must not enumerate candidate pairs or consume the temporal-edge budget.
        if not include_edges:
            return self.graph

        timed = sorted(
            (r for r in rows if r["stamp"] is not None),
            key=lambda r: (r["stamp"], r["index"]),
        )
        if strategy == "adjacent":
            candidate_pairs = zip(timed, timed[1:])
        else:
            candidate_pairs = self._window_pairs(timed, window)
        added = 0  # local counter: DiGraph.number_of_edges() is O(n), too slow per edge
        for current, following in candidate_pairs:
            delta = (following["stamp"] - current["stamp"]).total_seconds()
            # Equal timestamps provide no precedence evidence.
            if delta <= 0:
                continue
            if not math.isfinite(delta):
                raise ValueError("timestamp difference must be finite")
            if window is not None and delta > window:
                continue
            a, b = current["context"], following["context"]
            shared_keys = set(a) & set(b)
            if any(a[k] != b[k] for k in shared_keys):
                continue
            shared = {k: a[k] for k in shared_keys}
            if self.max_edges is not None and added >= self.max_edges:
                self.graph.clear()
                raise TemporalGraphLimitError(
                    f"temporal graph would exceed max_edges={self.max_edges}; use a smaller "
                    "max_gap_seconds, the 'adjacent' strategy, or raise the limit"
                )
            self.graph.add_edge(
                current["id"], following["id"],
                time_delta_seconds=delta,
                relationship="temporal_precedence",
                relationship_type="temporal_precedence",
                same_incident_window=True if shared else None,
                correlation_evidence=shared,
                temporal_order="before",
                candidate_relationship=True,
                edge_strategy=strategy,
            )
            added += 1
        return self.graph

    @staticmethod
    def _window_pairs(timed: list[dict[str, Any]], window: float | None):
        """Yield (earlier, later) pairs whose gap is within ``window`` seconds.

        ``timed`` is sorted, so a sliding start index keeps this O(n + edges).
        """
        start = 0
        for j, later in enumerate(timed):
            while start < j and (later["stamp"] - timed[start]["stamp"]).total_seconds() > window:
                start += 1
            for i in range(start, j):
                yield timed[i], later

    def get_graph(self) -> nx.DiGraph:
        return self.graph
