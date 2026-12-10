"""Line parsers for real LogHub samples that Member 1's built-in parsers do not cover.

Plugged in through Member 1's supported ``ingest_lines(..., parsers=...)`` hook, so
``src/log_intelligence.py`` is not modified and normalization/ID assignment is unchanged.

* ``openstack``: ``<file> YYYY-MM-DD HH:MM:SS.fff <pid> LEVEL <component> [req-<id> ...] message``.
  ``service`` is the log *file* prefix (``nova-api``, ``nova-compute``, ``nova-scheduler``),
  i.e. the deployed process, not the Python logger name. The ``req-...`` id is kept as
  ``attributes["request_id"]``. Source timestamps carry no zone: UTC is assumed (flagged).
* ``linux_syslog``: syslog with ``service(sub)[pid]:`` tags, e.g. ``sshd(pam_unix)[19939]``,
  which the built-in syslog parser rejects. Syslog has no severity and no year: severity is
  left missing (never invented) and ``default_year`` is an explicit, flagged assumption.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Mapping

from src.log_intelligence import (
    IngestConfig, IngestResult, ParsedRecord, ParseError, _finalize, ingest_lines,
    parse_with_format, read_lines,
)

_REQ = re.compile(r"\[(req-[0-9a-fA-F-]{8,})\b")


MIN_DEFAULT_YEAR, MAX_DEFAULT_YEAR = 1970, 2100   # same range Member 1's IngestConfig accepts


def validate_default_year(year: object) -> int:
    """Return ``year`` if it is a plain int in [1970, 2100]; otherwise raise ``ValueError``."""
    if isinstance(year, bool) or not isinstance(year, int) or not MIN_DEFAULT_YEAR <= year <= MAX_DEFAULT_YEAR:
        raise ValueError(
            f"default_year must be an integer between {MIN_DEFAULT_YEAR} and {MAX_DEFAULT_YEAR}, got {year!r}"
        )
    return year


class OpenStackParser:
    name = "openstack"
    _pattern = re.compile(
        r"^(?P<file>\S+?)\.log\S*\s+"
        r"(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+(?P<pid>\d+)\s+"
        r"(?P<level>[A-Z]+)\s+(?P<component>[\w.:\-]+)\s+(?P<message>.*)$"
    )

    def parse(self, line: str) -> ParsedRecord:
        m = self._pattern.match(line.strip())
        if m is None:
            raise ParseError("no_match")
        ts_text = m["ts"]
        fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in ts_text else "%Y-%m-%d %H:%M:%S"
        ts = parse_with_format(ts_text, fmt)
        if ts is None:
            # Impossible date/time or unsupported precision (> 6 fractional digits): report the
            # line as a parse failure instead of emitting an event with no usable timestamp.
            raise ParseError("invalid_timestamp")
        attrs = {"pid": m["pid"], "component": m["component"]}
        req = _REQ.search(m["message"])
        if req:
            attrs["request_id"] = req.group(1)
        return _finalize(
            message=m["message"], ts=ts, ts_present=True,
            level_raw=m["level"], service=m["file"], attributes=attrs,
        )


class LinuxSyslogParser:
    name = "linux_syslog"
    _pattern = re.compile(
        r"^(?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+"
        r"(?P<host>\S+)\s+(?P<service>[\w./-]+)(?:\((?P<sub>[^)]*)\))?(?:\[(?P<pid>\d+)\])?:\s*(?P<message>.*)$"
    )

    def __init__(self, default_year: int):
        self.default_year = validate_default_year(default_year)

    def parse(self, line: str) -> ParsedRecord:
        m = self._pattern.match(line.strip())
        if m is None:
            raise ParseError("no_match")
        ts = parse_with_format(f"{self.default_year} {m['mon']} {m['day']} {m['time']}", "%Y %b %d %H:%M:%S")
        if ts is None:
            # e.g. "Feb 30", month abbreviation that is not a month, or Feb 29 in a non-leap
            # default year: a failure, never a silently timestamp-less event.
            raise ParseError("invalid_timestamp")
        # The year is not in the log line; record the assumption on the event itself.
        attrs = {"host": m["host"], "assumed_year": str(self.default_year)}
        for key in ("pid", "sub"):
            if m[key]:
                attrs[key] = m[key]
        return _finalize(
            message=m["message"], ts=ts, ts_present=True, level_raw=None,
            service=m["service"], attributes=attrs, extra_warnings=("year_assumed",),
        )


def ingest_loghub(path: str | Path, kind: str, *, default_year: int = 2005) -> IngestResult:
    """Ingest a real LogHub sample. ``kind``: ``openstack`` or ``linux_syslog``.

    ``default_year`` is used only by ``linux_syslog`` (LogHub Linux was collected in 2005).
    """
    default_year = validate_default_year(default_year)
    parsers: Mapping[str, object] = {
        "openstack": OpenStackParser(),
        "linux_syslog": LinuxSyslogParser(default_year),
    }
    if kind not in parsers:
        raise ValueError(f"unknown kind {kind!r}; choose from {sorted(parsers)}")
    p = Path(path)
    cfg = IngestConfig(parser=kind, default_year=default_year)
    return ingest_lines(read_lines(p, cfg), p.name, cfg, parsers=dict(parsers))
