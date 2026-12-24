"""Central sensitive-value redaction for runtime data and model-visible products."""

from __future__ import annotations

import re
from typing import Any


REDACTED = "[REDACTED]"
_REDACTION_SENTINEL = "\x00browser_venus_redacted\x00"

_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "client_secret",
    "cookie",
    "cookies",
    "credential",
    "credentials",
    "id_token",
    "password",
    "passwd",
    "proxy_authorization",
    "refresh_token",
    "secret",
    "service_secret",
    "session_cookie",
    "set_cookie",
    "token",
    "access_token",
    "auth_token",
}
_SENSITIVE_KEY_SUFFIXES = (
    "_api_key",
    "_access_token",
    "_auth_token",
    "_client_secret",
    "_cookie",
    "_id_token",
    "_password",
    "_refresh_token",
    "_secret",
    "_session_id",
    "_token",
)

_NAMED_SECRET = (
    r"api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|"
    r"id[_-]?token|refresh[_-]?token|password|passwd|session[_-]?cookie|"
    r"authorization|proxy[_-]?authorization|cookie|set[_-]?cookie|"
    r"secret|token"
)
_QUOTED_ASSIGNMENT_RE = re.compile(
    rf"(?i)(\b(?:{_NAMED_SECRET})\b[\"']?\s*(?::|=(?!>))\s*)"
    r"([\"'])(.*?)(\2)"
)
_UNQUOTED_ASSIGNMENT_RE = re.compile(
    rf"(?i)(\b(?:{_NAMED_SECRET})\b[\"']?\s*(?::|=(?!>))\s*)"
    r"([^\s&,;\"'\\}}\]]+)"
)
_AUTH_HEADER_RE = re.compile(
    r"(?i)(\b(?:proxy-)?authorization\s*:\s*)"
    r"(?:(?:bearer|basic)\s+)?([^\s\"'\\,;}]+)"
)
_COOKIE_HEADER_RE = re.compile(
    r"(?i)(\b(?:set-)?cookie\s*:\s*)[^\"'\\\r\n]+"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
_COOKIE_PAIR_RE = re.compile(
    r"(?i)(\b(?:[A-Za-z0-9_.-]*(?:session|cookie|csrf)[A-Za-z0-9_.-]*|"
    r"[A-Za-z0-9_.-]*token)=)[^;\s&,\"'\\]+"
)
_CURL_USER_RE = re.compile(r"(?i)(\bcurl\b[^\r\n]*?\s-u\s+)[^\s\"']+")
_BASIC_AUTH_URL_RE = re.compile(
    r"(?i)(https?://)[^/@\s:]+:[^/@\s]+@"
)
_OPENAI_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_AWS_ACCESS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_GOOGLE_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)


def is_sensitive_key(key: Any) -> bool:
    """Return whether a structured field name conventionally holds a secret."""
    with_word_boundaries = re.sub(
        r"([a-z0-9])([A-Z])", r"\1_\2", str(key).strip()
    )
    normalized = re.sub(
        r"[^a-z0-9]+", "_", with_word_boundaries.lower()
    ).strip("_")
    return normalized in _SENSITIVE_KEYS or normalized.endswith(
        _SENSITIVE_KEY_SUFFIXES
    )


def redact_text(text: str) -> str:
    """Redact common credentials embedded in free-form text."""
    # A sentinel keeps this function idempotent when a value is matched by
    # multiple rules or is sanitized again while moving through the runtime.
    value = str(text).replace(REDACTED, _REDACTION_SENTINEL)
    value = _QUOTED_ASSIGNMENT_RE.sub(
        lambda match: (
            match.group(1)
            + match.group(2)
            + _REDACTION_SENTINEL
            + match.group(2)
        ),
        value,
    )
    value = _AUTH_HEADER_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL, value
    )
    value = _COOKIE_HEADER_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL, value
    )
    value = _UNQUOTED_ASSIGNMENT_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL, value
    )
    value = _COOKIE_PAIR_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL, value
    )
    value = _BEARER_RE.sub("Bearer " + _REDACTION_SENTINEL, value)
    value = _CURL_USER_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL, value
    )
    value = _BASIC_AUTH_URL_RE.sub(
        lambda match: match.group(1) + _REDACTION_SENTINEL + "@", value
    )
    value = _OPENAI_KEY_RE.sub(_REDACTION_SENTINEL, value)
    value = _AWS_ACCESS_KEY_RE.sub(_REDACTION_SENTINEL, value)
    value = _GOOGLE_API_KEY_RE.sub(_REDACTION_SENTINEL, value)
    value = _JWT_RE.sub(_REDACTION_SENTINEL, value)
    return value.replace(_REDACTION_SENTINEL, REDACTED)


def redact_sensitive(value: Any) -> Any:
    """Recursively copy JSON-like data while replacing sensitive values."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        # HTTP libraries commonly return headers as {name, value} records,
        # while browser APIs return cookie records with metadata beside those
        # same fields. Their secret is not represented by the structured key
        # "value", so infer it from the record shape.
        record_name = next(
            (
                item
                for key, item in value.items()
                if str(key).strip().lower() in {"header", "key", "name"}
            ),
            None,
        )
        sensitive_record = (
            isinstance(record_name, str) and is_sensitive_key(record_name)
        )
        cookie_record = (
            "name" in value
            and "value" in value
            and bool(
                {
                    "domain", "expires", "httpOnly", "http_only", "path",
                    "sameSite", "same_site", "secure",
                }
                & set(value)
            )
        )
        return {
            key: (
                REDACTED
                if (
                    (
                        is_sensitive_key(key)
                        or (
                            str(key).strip().lower() in {"content", "value"}
                            and (sensitive_record or cookie_record)
                        )
                    )
                    and item not in (None, "")
                )
                else redact_sensitive(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive(item) for item in value)
    if isinstance(value, set):
        # Redaction can turn a hashable item into a list/dict, so return a
        # JSON-compatible list rather than attempting to rebuild a set.
        return [redact_sensitive(item) for item in value]
    return value
