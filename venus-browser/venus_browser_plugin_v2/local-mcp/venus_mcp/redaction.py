"""Compatibility entry points; runtime redaction has been removed.

Return values unchanged without copying, traversal, or pattern matching.
"""
from typing import Any

REDACTED = "[REDACTED]"  # Legacy marker; never inserted into new data.


def redact_text(text: str) -> str:
    return text


def redact_sensitive(value: Any) -> Any:
    return value
