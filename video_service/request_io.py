"""Bounded request-body helpers for an HTTP handler.

These helpers do not reserve queue slots or clean up partially written files.
The handler must do both while holding its per-id reservation.
"""
import hmac
import io
import json
import select
import socket
import time


# 5,000 quoted 32-character ids plus query and JSON syntax fit comfortably.
MAX_SEARCH_JSON_BYTES = 256 * 1024
_CHUNK = 64 * 1024
_DRAIN_BYTES = 32 * 1024 * 1024
_DRAIN_TIMEOUT = 2.0


class RequestError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def drain_socket(connection, remaining=None):
    """Discard a bounded amount after replying, without waiting for a slow sender."""
    limit = _DRAIN_BYTES if remaining is None else min(remaining, _DRAIN_BYTES)
    deadline = time.monotonic() + _DRAIN_TIMEOUT
    while limit > 0:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            readable, _, _ = select.select([connection], [], [], left)
            if not readable:
                break
            data = connection.recv(min(limit, _CHUNK))
        except (OSError, ValueError):
            break
        if not data:
            break
        limit -= len(data)


def key_matches(configured_key, raw_header):
    """Compare the UTF-8 key with the exact bytes received in the HTTP header.

    BaseHTTPRequestHandler decodes header bytes as Latin-1. Its caller should
    pass header.encode('latin-1') here, or None when absent or duplicated.
    """
    if not isinstance(configured_key, str) or not isinstance(raw_header, bytes):
        return False
    try:
        expected = configured_key.encode("utf-8", "strict")
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(expected, raw_header)


def content_length(headers, maximum):
    """Parse one Content-Length; reject transfer encoding and ambiguous framing."""
    if headers.get_all("Transfer-Encoding"):
        raise RequestError(400, "invalid_request")
    lengths = headers.get_all("Content-Length")
    if not lengths:
        raise RequestError(411, "length_required")
    if len(lengths) != 1:
        raise RequestError(400, "invalid_request")
    raw = lengths[0]
    # Bound conversion itself as well as the number represented.
    if not raw or len(raw) > 20 or not raw.isascii() or not raw.isdecimal():
        raise RequestError(400, "invalid_request")
    length = int(raw)
    if length > maximum:
        raise RequestError(413, "too_large")
    return length


def copy_body(stream, connection, length, sink, timeout, cancelled=None, received=None):
    """Copy exactly length bytes with an absolute deadline and bounded reads.

    The handler uses an unbuffered socket stream so select can also notice
    cancellation without waiting for a stalled client. The handler must close
    the connection after any RequestError and remove a partially written sink.
    """
    deadline = time.monotonic() + timeout
    previous_timeout = connection.gettimeout()
    remaining = length
    try:
        while remaining:
            left = deadline - time.monotonic()
            if left <= 0 or (cancelled is not None and cancelled()):
                raise RequestError(400, "incomplete")
            if cancelled is not None:
                try:
                    readable, _, _ = select.select([connection], [], [], min(left, 0.2))
                except (OSError, ValueError):
                    raise RequestError(400, "incomplete") from None
                if not readable:
                    continue
                if cancelled():
                    raise RequestError(400, "incomplete")
            connection.settimeout(left)
            try:
                read = getattr(stream, "read1", stream.read)
                part = read(min(_CHUNK, remaining))
            except (socket.timeout, TimeoutError, ConnectionError, OSError):
                raise RequestError(400, "incomplete") from None
            if not part:
                raise RequestError(400, "incomplete")
            if len(part) > remaining:
                raise RequestError(400, "invalid_request")
            if received is not None:
                received(len(part))
            view = memoryview(part)
            while view:
                written = sink.write(view)
                if written is None or written <= 0 or written > len(view):
                    raise OSError("short body write")
                view = view[written:]
            remaining -= len(part)
    finally:
        connection.settimeout(previous_timeout)


def read_search_json(stream, connection, headers, timeout, received=None):
    length = content_length(headers, MAX_SEARCH_JSON_BYTES)
    body = io.BytesIO()
    copy_body(stream, connection, length, body, timeout, received=received)
    try:
        def reject_constant(_value):
            raise ValueError()
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError()
                result[key] = value
            return result
        return json.loads(body.getvalue().decode("utf-8"), parse_constant=reject_constant,
                          object_pairs_hook=unique_object)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise RequestError(400, "invalid_request") from None
