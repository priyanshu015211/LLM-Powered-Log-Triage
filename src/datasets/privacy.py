"""Backward-compatible dataset privacy API backed by shared security utilities."""
from src.security.privacy import RedactionStream, redact_log_message

__all__ = ["RedactionStream", "redact_log_message"]
