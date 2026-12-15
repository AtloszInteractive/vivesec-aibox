"""The deck renderer's client (deck_render/server.py): the PNG picture of each slide of a deck.

The adapter asks for them after it wrote a presentation: the previews a user sees before the
download and what the model looks at in the visual check. Pure stdlib (http.client).

    ADAPTER_DECK_RENDER_URL      http://<loopback>:<port> of the renderer; empty (default): off,
                                 no pictures. A host that is not loopback is refused (the deck
                                 never leaves the box to be drawn somewhere else).
    ADAPTER_DECK_RENDER_TIMEOUT  seconds for one deck (default 240: the renderer may first wait
                                 for another deck, then LibreOffice takes its time)

Every failure (off, refused, unreachable, busy, a deck it cannot draw) gives None: pictures are
an extra and the deck itself is never held back for them.
"""
import base64
import http.client
import ipaddress
import json
import os
import sys
import threading
from urllib.parse import urlsplit

import llm

DEFAULT_TIMEOUT = 240.0
MAX_REPLY = 200 * 1024 * 1024


def _warn(text):
    print("[deck_render] %s" % text, file=sys.stderr, flush=True)


def _loopback(host):
    if host.casefold() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def parse_url(raw):
    """(host, port) of an http://<loopback>:<port> URL; ValueError for anything else."""
    parts = urlsplit((raw or "").strip())
    if parts.scheme != "http" or not parts.hostname or parts.path not in ("", "/") or parts.query:
        raise ValueError("not an http://host:port URL")
    if not _loopback(parts.hostname):
        raise ValueError("the renderer must be on loopback (got %r)" % parts.hostname)
    return parts.hostname, parts.port or 80


class DeckRenderer:
    def __init__(self, url="", timeout=DEFAULT_TIMEOUT):
        self.address = None
        self.problem = None
        if (url or "").strip():
            try:
                self.address = parse_url(url)
            except ValueError as error:
                self.problem = str(error)
                _warn("ADAPTER_DECK_RENDER_URL refused (%s): no slide pictures" % error)
        self.timeout = timeout

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        raw = (env.get("ADAPTER_DECK_RENDER_TIMEOUT") or "").strip()
        try:
            timeout = float(raw) if raw else DEFAULT_TIMEOUT
        except ValueError:
            timeout = 0
        if not 0 < timeout <= 3600:
            _warn("ADAPTER_DECK_RENDER_TIMEOUT=%r is not 0..3600 seconds -> %d" % (raw, DEFAULT_TIMEOUT))
            timeout = DEFAULT_TIMEOUT
        return cls(env.get("ADAPTER_DECK_RENDER_URL"), timeout)

    @property
    def enabled(self):
        return self.address is not None

    def _request(self, method, path, body=None, headers=None, abort=None, seconds=None):
        """`abort` (an Event): when it is set the connection is cut, so the call ends at
        once; `seconds` lowers the time-out below the renderer's own."""
        timeout = self.timeout if not seconds else max(1.0, min(self.timeout, seconds))
        conn = http.client.HTTPConnection(self.address[0], self.address[1], timeout=timeout)
        finished = threading.Event()

        def cut():
            while not finished.is_set():
                if abort.wait(0.1):
                    while not finished.is_set():
                        sock = conn.sock
                        if sock is not None:
                            llm._hang_up(conn)
                            return
                        finished.wait(0.02)
                    return

        if abort is not None:
            threading.Thread(target=cut, name="deck-render-abort", daemon=True).start()
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            data = response.read(MAX_REPLY + 1)
            return response.status, data
        finally:
            finished.set()
            conn.close()

    def healthy(self):
        if not self.enabled:
            return False
        try:
            status, _ = self._request("GET", "/health")
        except (OSError, http.client.HTTPException):
            return False
        return status == 200

    def render(self, data, width=None, abort=None, seconds=None):
        """[PNG bytes of each slide] of the .pptx `data`, or None. `abort` and `seconds`
        bound the call (the task's deck phase): cut when the event is set, and within the
        seconds."""
        if not self.enabled or not data:
            return None
        if abort is not None and abort.is_set():
            return None
        headers = {"Content-Type": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
        if width:
            headers["X-Render-Width"] = str(int(width))
        try:
            status, body = self._request("POST", "/render", data, headers, abort, seconds)
        except (OSError, http.client.HTTPException) as error:
            _warn("renderer unreachable: %s" % type(error).__name__)
            return None
        if status != 200 or len(body) > MAX_REPLY:
            reason = ""
            try:
                reason = json.loads(body.decode("utf-8")).get("error", "")
            except (ValueError, AttributeError, UnicodeDecodeError):
                pass
            _warn("renderer answered %s %s" % (status, reason))
            return None
        try:
            pages = [base64.b64decode(page, validate=True) for page in json.loads(body.decode("utf-8"))["pages"]]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            _warn("renderer answered something that is not a list of pictures")
            return None
        if not pages or not all(page.startswith(b"\x89PNG\r\n\x1a\n") for page in pages):
            _warn("renderer answered something that is not a list of pictures")
            return None
        return pages
