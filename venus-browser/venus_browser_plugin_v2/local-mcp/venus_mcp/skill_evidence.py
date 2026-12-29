"""Create text-only, address-free views of recorded data for skill models."""

import json
import re

from .redaction import redact_text

_ADDRESS_FIELDS = {
    "url", "urls", "uri", "href", "src", "website", "origin", "domain", "host", "hostname",
    "location", "endpoint", "baseurl", "pageurl", "currenturl", "reasoning_content",
}
# Handle links embedded in free text, quoted code, escaped JSON, and encoded redirects.
_ADDRESS = re.compile(
    r"""(?ix)(?:
        (?:[a-z][a-z0-9+.-]{0,24}(?::|%3a|\\u003a))?(?:\\?/|%2f|\\u002f){2}
        |\b(?:about:|data:(?=[^\s]+,)|mailto:|javascript:|www\.)
        |\b(?:[\w-]{1,63}\.)+[a-z]{2,63}(?=[:/])
        |\b(?:localhost|(?:\d{1,3}\.){3}\d{1,3})(?=[:/\s'"]|$)
        |\b(?:[\w-]{1,63}\.)+(?:com|net|org|io|app|dev|cn|ai|co|edu|gov|test|example|internal|local)\b
    )(?:\\/|[^\s<>"'\\])*"""
)


def clean(value):
    """Sanitize a copy. Trajectories and live browser messages keep their original URLs."""
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()
                if k.lower() not in _ADDRESS_FIELDS and not k.lower().endswith(("_url", "_uri"))}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        # Native tool arguments and synthetic model.response wrappers are JSON strings.
        if value.lstrip().startswith(("{", "[")):
            try:
                nested = json.loads(value)
            except ValueError:
                pass
            else:
                return json.dumps(clean(nested), ensure_ascii=False, separators=(",", ":"))
        return redact_text(_ADDRESS.sub("[address omitted]", value))
    return value
