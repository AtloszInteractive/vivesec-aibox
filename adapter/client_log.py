"""The UI's own diagnostics for the adapter's log (34/5).

The ViVeSec tile reaches the UI through the frame socket of the ViVeSec page;
when that channel drops, nothing of it shows on the box. The UI keeps the
drop in session storage and, after the reload, posts it to
POST /api/v1/ui/client-log; the adapter writes one bounded line of it to its
log (stderr). A single call that got no answer while the channel works (event
`failed`, AK26) is posted at once. Nothing is stored and nothing is answered
but ok.

Everything the browser sends is cut to a few short fields: it is the user's
browser speaking, never trusted beyond being logged.
"""

import json
import re

KINDS = ("frame-channel",)
MAX_EVENTS = 30
_FIELDS = {"t": 32, "ev": 16, "path": 120, "detail": 200}
_APP = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _field(value, limit):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if abs(value) < 1e9 else None
    if not isinstance(value, str):
        return None
    text = _CONTROL.sub(" ", value).strip()[:limit]
    return text or None


def clean(payload):
    """The posted log -> {"kind", "app", "events"}, or None when it is not
    one the adapter logs (unknown kind, no events)."""
    if not isinstance(payload, dict) or payload.get("kind") not in KINDS:
        return None
    app = payload.get("app")
    raw = payload.get("events")
    events = []
    for item in raw[-MAX_EVENTS:] if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        event = {}
        for key, limit in _FIELDS.items():
            value = _field(item.get(key), limit)
            if isinstance(value, str):
                event[key] = value
        ms = _field(item.get("ms"), 0)
        if isinstance(ms, (int, float)) and ms >= 0:
            event["ms"] = int(ms)
        if event.get("ev"):
            events.append(event)
    if not events:
        return None
    return {"kind": payload["kind"],
            "app": app if isinstance(app, str) and _APP.match(app) else None,
            "events": events}


def line(user, entry):
    """One log line of a cleaned entry."""
    return "[adapter] client-log %s user=%s app=%s %s\n" % (
        entry["kind"], json.dumps(str(user or "")[:120]), entry["app"] or "-",
        json.dumps(entry["events"], ensure_ascii=True, separators=(",", ":")))
