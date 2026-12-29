"""Compact browser URLs before exposing or persisting runtime state."""

from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


# These parameters express search intent or materially change the result page.
# Google-owned request IDs, experiment flags, signatures, and telemetry fields
# are intentionally omitted.
_GOOGLE_SEARCH_PARAMS = frozenset({
    "q",
    "tbm",
    "udm",
    "start",
    "num",
    "hl",
    "gl",
    "lr",
    "cr",
    "safe",
    "tbs",
    "filter",
    "nfpr",
    "as_q",
    "as_epq",
    "as_oq",
    "as_eq",
    "as_sitesearch",
    "as_filetype",
})


def clean_url(value: object) -> str:
    """Return a compact URL suitable for saved state and model context.

    For now only ordinary ``google.com/search`` URLs are changed. Everything
    else is returned byte-for-byte as text so adding this at a persistence
    boundary cannot accidentally alter another site's navigation semantics.
    """
    url = str(value or "")
    if not url:
        return url

    try:
        parsed = urlsplit(url)
    except ValueError:
        return url

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if hostname not in {"google.com", "www.google.com"}:
        return url
    if parsed.path.rstrip("/") != "/search":
        return url

    try:
        parameters = parse_qsl(parsed.query, keep_blank_values=True)
    except ValueError:
        return url

    # A /search URL without q may be an internal Google route. Leave it alone
    # until that route has an explicit cleaning policy.
    if not any(name == "q" for name, _ in parameters):
        return url

    kept = [
        (name, value)
        for name, value in parameters
        if name in _GOOGLE_SEARCH_PARAMS
    ]
    return urlunsplit((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        urlencode(kept, doseq=True),
        "",
    ))


def clean_tool_call_arguments(name: object, arguments: object) -> str:
    """Normalize empty snapshot refs and URL arguments for history persistence."""
    raw = arguments if isinstance(arguments, str) else json.dumps(
        arguments, ensure_ascii=False
    )
    tool_name = str(name).strip().lower()
    if tool_name == "snapshot":
        try:
            values = json.loads(raw)
        except (TypeError, ValueError):
            return raw
        if isinstance(values, dict) and values.get("ref") == "":
            del values["ref"]
            return json.dumps(values, ensure_ascii=False, separators=(",", ":"))
        return raw
    if tool_name != "launch":
        return raw
    try:
        values = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return raw
    if not isinstance(values, dict) or not isinstance(values.get("url"), str):
        return raw
    cleaned = clean_url(values["url"])
    if cleaned == values["url"]:
        return raw
    values["url"] = cleaned
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))
