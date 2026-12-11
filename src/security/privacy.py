"""Conservative, structure-aware redaction for log data before persistence or model use.

The redactor is intentionally applied at the ingestion boundary. Event IDs continue
 to hash the original physical line for label compatibility, but original text is
never retained in events, parse failures, templates, or downstream artifacts.
This is heuristic protection, not a substitute for access control or review.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

# Match credential-related key names even when product/vendor prefixes are present.
_SENSITIVE_KEY_RE = re.compile(
    r"(?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|"
    r"private[_-]?key|authorization|proxy[_-]?authorization|credential|cookie|session[_-]?id|sessionid|email|"
    r"credit[_-]?card|card[_-]?(?:number|no)|cvv|cvc|pan|expiration|expiry)",
    re.IGNORECASE,
)
_SENSITIVE_KEY_PATTERN = (
    r"(?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|apikey|"
    r"access[_-]?key|private[_-]?key|authorization|proxy[_-]?authorization|"
    r"credential|cookie|session[_-]?id|sessionid|email|credit[_-]?card|"
    r"card[_-]?(?:number|no)|cvv|cvc|pan|expiration|expiry)"
)
_FIELD_RE = re.compile(
    r"(?P<key>(?:\"[^\"]{0,128}" + _SENSITIVE_KEY_PATTERN + r"[^\"]{0,128}\"|"
    r"'[^']{0,128}" + _SENSITIVE_KEY_PATTERN + r"[^']{0,128}'|"
    r"[A-Za-z0-9_.-]{0,64}" + _SENSITIVE_KEY_PATTERN + r"[A-Za-z0-9_.-]{0,64}))"
    r"(?P<sep>\s*[:=]\s*)"
    r"(?P<value>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\r\n,;}\]]+)",
    re.IGNORECASE,
)

_HEADER_RE = re.compile(
    r"(?P<prefix>\b(?:authorization|proxy-authorization|cookie|set-cookie)\s*[:=]\s*)"
    r"(?P<value>[^\r\n]*)",
    re.IGNORECASE,
)
_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", re.IGNORECASE)
_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.IGNORECASE,
)
_BUILTIN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")),
    ("bearer_token", re.compile(r"\b(?:Bearer|Basic)[ \t]+[A-Za-z0-9._~+/-]{8,}=*", re.IGNORECASE)),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,}\b")),
    ("url_credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@", re.IGNORECASE)),
)
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)


def _marker_for_key(key: str) -> tuple[str, str]:
    lowered = key.lower()
    if "email" in lowered:
        return "<EMAIL>", "email_field"
    if "card" in lowered or "pan" in lowered:
        if "cvv" in lowered or "cvc" in lowered:
            return "<PAYMENT_SECURITY_CODE>", "payment_security_code_field"
        if "expiration" in lowered or "expiry" in lowered:
            return "<PAYMENT_EXPIRY>", "payment_expiry_field"
        return "<PAYMENT_CARD>", "payment_card_field"
    if "cvv" in lowered or "cvc" in lowered:
        return "<PAYMENT_SECURITY_CODE>", "payment_security_code_field"
    if "expiration" in lowered or "expiry" in lowered:
        return "<PAYMENT_EXPIRY>", "payment_expiry_field"
    return "<SECRET>", "credential_field"


def _redact_text(text: str, counts: Counter[str]) -> str:
    """Redact common secret-bearing text formats without attempting to parse logs."""
    def pem_sub(match: re.Match[str]) -> str:
        counts["private_key"] += 1
        return "<PRIVATE_KEY>"

    text = _PEM_BLOCK_RE.sub(pem_sub, text)
    # A PEM BEGIN with no END on this physical line is fail-closed: discard the
    # remainder of the line. Stateful multi-line handling lives in RedactionStream.
    begin = _PEM_BEGIN_RE.search(text)
    if begin:
        counts["private_key"] += 1
        text = text[:begin.start()] + "<PRIVATE_KEY>"

    def header_sub(match: re.Match[str]) -> str:
        if match.group("value").strip():
            counts["credential_header"] += 1
        return match.group("prefix") + "<SECRET>"

    text = _HEADER_RE.sub(header_sub, text)

    def field_sub(match: re.Match[str]) -> str:
        raw_key = match.group("key")
        key = raw_key.strip("\"'")
        if not _SENSITIVE_KEY_RE.search(key):
            return match.group(0)
        marker, count_name = _marker_for_key(key)
        raw_value = match.group("value")
        unquoted_value = raw_value.strip().strip("\"'")
        # Embedded JSON may already have replaced this value structurally. Avoid
        # counting/re-writing the safe marker a second time.
        if re.fullmatch(r"<(?:SECRET|EMAIL|PAYMENT_CARD|PAYMENT_SECURITY_CODE|PAYMENT_EXPIRY|UUID|[A-Z0-9_]+)>", unquoted_value):
            return match.group(0)
        counts[count_name] += 1
        quote = raw_value[0] if raw_value[:1] in {"'", '"'} else ""
        return f"{raw_key}{match.group('sep')}{quote}{marker}{quote}"

    text = _FIELD_RE.sub(field_sub, text)
    for name, pattern in _BUILTIN_PATTERNS:
        text, n = pattern.subn(f"<{name.upper()}>", text)
        counts[name] += n
    text, n = _EMAIL_RE.subn("<EMAIL>", text)
    counts["email_address"] += n
    def uuid_sub(match: re.Match[str]) -> str:
        # OpenStack request IDs are correlation metadata, not credentials. Keep
        # their canonical req-UUID form intact so parsers and joins still work.
        if match.start() >= 4 and text[match.start() - 4:match.start()].lower() == "req-":
            return match.group(0)
        counts["uuid"] += 1
        return "<UUID>"

    text = _UUID_RE.sub(uuid_sub, text)
    return text


def _redact_json_value(value: Any, counts: Counter[str]) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            is_container_wrapper = key_text.strip().lower() in {"credential", "credentials", "auth", "authentication"}
            if _SENSITIVE_KEY_RE.search(key_text) and not is_container_wrapper:
                marker, count_name = _marker_for_key(key_text)
                counts[count_name] += 1
                redacted[key] = marker
            else:
                # Traverse generic credential/auth containers, preserving harmless
                # structure while masking sensitive child keys.
                redacted[key] = _redact_json_value(item, counts)
        return redacted
    if isinstance(value, list):
        return [_redact_json_value(item, counts) for item in value]
    if isinstance(value, str):
        return _redact_text(value, counts)
    return value


def _redact_embedded_json(text: str, counts: Counter[str]) -> str:
    """Redact complete JSON objects/arrays embedded in otherwise plain log text."""
    output: list[str] = []
    index = 0
    while index < len(text):
        if text[index] not in "[{":
            output.append(text[index])
            index += 1
            continue
        start = index
        stack: list[str] = []
        in_string = False
        escaped = False
        end = None
        for cursor in range(index, len(text)):
            char = text[cursor]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char in "[{":
                stack.append(char)
            elif char in "]}":
                if not stack:
                    break
                opener = stack.pop()
                if (opener, char) not in {("[", "]"), ("{", "}")}:
                    break
                if not stack:
                    end = cursor + 1
                    break
        if end is None:
            output.append(text[index])
            index += 1
            continue
        fragment = text[start:end]
        try:
            parsed = json.loads(fragment)
        except json.JSONDecodeError:
            output.append(text[index])
            index += 1
            continue
        clean = _redact_json_value(parsed, counts)
        output.append(json.dumps(clean, ensure_ascii=False, separators=(",", ":")))
        index = end
    return "".join(output)


def redact_log_message(message: str) -> tuple[str, dict[str, int]]:
    """Redact credential fields, provider tokens, email addresses and UUIDs.

    Valid JSON objects/arrays are redacted structurally, including nested fields
    and escaped values, then serialized back to valid JSON. Other log text uses
    conservative key/value and token patterns. Counts are safe aggregate metadata.
    """
    if not isinstance(message, str):
        raise TypeError("message must be a string")
    counts: Counter[str] = Counter()
    stripped = message.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(message)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, (dict, list)):
            clean = _redact_json_value(parsed, counts)
            redacted = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
            return redacted, dict(sorted((k, v) for k, v in counts.items() if v))
    embedded = _redact_embedded_json(message, counts)
    redacted = _redact_text(embedded, counts)
    return redacted, dict(sorted((k, v) for k, v in counts.items() if v))


class RedactionStream:
    """Small stateful adapter that discards PEM body lines spanning log records."""

    def __init__(self) -> None:
        self._inside_private_key = False

    def redact(self, line: str) -> tuple[str, dict[str, int]]:
        if not isinstance(line, str):
            raise TypeError("line must be a string")
        counts: Counter[str] = Counter()
        if self._inside_private_key:
            end = re.search(r"-----END [A-Z0-9 ]*PRIVATE KEY-----", line, re.IGNORECASE)
            if end:
                self._inside_private_key = False
                suffix = line[end.end():]
                clean = _redact_text(suffix, counts)
                counts["private_key_body_line"] += 1
                return clean, dict(sorted((k, v) for k, v in counts.items() if v))
            counts["private_key_body_line"] += 1
            return "", dict(counts)
        begin = _PEM_BEGIN_RE.search(line)
        if begin:
            end = re.search(r"-----END [A-Z0-9 ]*PRIVATE KEY-----", line[begin.end():], re.IGNORECASE)
            if end:
                redacted = line[:begin.start()] + "<PRIVATE_KEY>" + line[begin.end() + end.end():]
                counts["private_key"] += 1
                redacted = _redact_text(redacted, counts)
            else:
                self._inside_private_key = True
                redacted = line[:begin.start()] + "<PRIVATE_KEY>"
                counts["private_key"] += 1
            return redacted, dict(sorted((k, v) for k, v in counts.items() if v))
        return redact_log_message(line)
