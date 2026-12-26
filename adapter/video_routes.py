"""Video HTTP routes. All access decisions go through _authorized."""
import datetime
import logging
import os
import re
import stat

import drivestore
from scheduler import QueueFull
from video_client import VideoError, VideoUnavailable
from video_store import file_version
import video_summary
import video_terms

_PREFIX = "/api/v1/ui/video/"
_ID = re.compile(r"[0-9a-f]{32}\Z")
_RANGE = re.compile(r"bytes=(\d*)-(\d*)\Z")
_LOCAL_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?\Z")
_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
_STREAM_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
_LOG = logging.getLogger(__name__)


def is_path(path):
    return path.startswith(_PREFIX) or path == _PREFIX.rstrip("/")


def _error(handler, code, name):
    handler._send(code, {"ok": False, "error": name})


def _authorized(record, ctx, store, holds):
    """Fail closed on every record, including the current on-disk version."""
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        return False
    if not _ID.fullmatch(record["id"]):
        return False
    path = record.get("path")
    if not isinstance(path, str):
        return False
    try:
        canonical = store.canonical(path)
        if (canonical != path or drivestore.extension_of(path) not in _STREAM_TYPES or
                not ctx["scope"].contains_path(path) or
                not holds(path) or not ctx["visible"](path)):
            return False
        size, mtime = record.get("size"), record.get("mtime")
        if type(size) is not int or type(mtime) is not int or size < 0:
            return False
        version = store.file_version(path)
        return version is not None and version[:2] == file_version(record)
    except (drivestore.StoreError, OSError, ValueError, TypeError, KeyError):
        return False


def _current(library, record, ctx, store, holds):
    """Also check the register again after a potentially slow service request."""
    for candidate in library.records():
        if (candidate.get("id") == record["id"] and
                all(candidate.get(k) == record.get(k) for k in ("path", "size", "mtime", "revision")) and
                _authorized(candidate, ctx, store, holds)):
            return candidate
    return None


def _video(record):
    status = record.get("status")
    status = status if isinstance(status, dict) else {}
    info = status.get("video") if isinstance(status.get("video"), dict) else {}
    path = record["path"]
    return {"id": record["id"], "path": path, "name": path.rsplit("/", 1)[-1],
            "size": record["size"], "modified": record["mtime"] // 1000000,
            "state": status.get("state", "waiting"), "progress": status.get("progress", 0),
            "reason": status.get("reason"), "seconds": info.get("seconds"),
            "stale": status.get("stale") is True,
            "transcript": status.get("transcript"), "language": status.get("language"),
            "camera": record.get("camera") or "", "recorded_at": record.get("recorded_at"),
            "labels": status.get("labels") or []}


def _folder(handler, ctx, store, raw):
    if not isinstance(raw, str) or not raw:
        _error(handler, 400, "invalid_request")
        return None
    try:
        path = store.canonical(raw)
    except (drivestore.StoreError, ValueError, TypeError):
        _error(handler, 400, "invalid_request")
        return None
    if not ctx["scope"].contains_path(path):
        _error(handler, 403, "path outside the request scope")
        return None
    if not ctx["visible"](path):
        _error(handler, 404, "not-found")
        return None
    return path


def _under(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _locally_rejected(record):
    status = record.get("status")
    return isinstance(status, dict) and status.get("reason") == "too_long"


def _has_current_analysis(record):
    status = record.get("status")
    return (isinstance(status, dict) and status.get("state") == "ready"
            and not status.get("stale") and not _locally_rejected(record))


def _service_error(handler, exc):
    if isinstance(exc, VideoUnavailable):
        _error(handler, 503, "video_unavailable")
    elif isinstance(exc, VideoError):
        code = exc.code
        if code in ("not_ready", "not_failed"):
            _error(handler, 409, code)
        elif code in ("not_found", "not-found"):
            _error(handler, 404, "not-found")
        else:
            _error(handler, 400, "invalid_request")
    else:
        _LOG.error("video storage operation failed")
        _error(handler, 503, "video_unavailable")


def _stream(handler, record, ctx, store, holds, library):
    try:
        opened = store.open_file(record["path"])
    except (drivestore.StoreError, OSError):
        opened = None
    if opened is None:
        _error(handler, 404, "not-found")
        return
    handle, _ = opened
    with handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or not _current(library, record, ctx, store, holds) or
                (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino) !=
                store.file_version(record["path"])):
            _error(handler, 404, "not-found")
            return
        size = info.st_size
        first, last, status = 0, size - 1, 200
        ranges = handler.headers.get_all("Range", [])
        match = _RANGE.fullmatch(ranges[0]) if len(ranges) == 1 and len(ranges[0]) < 100 else None
        content_type = _STREAM_TYPES[drivestore.extension_of(record["path"])]
        if match and (match.group(1) or match.group(2)):
            a, b = match.groups()
            # A reversed explicit range is malformed, not unsatisfiable.
            if not (a and b and int(a) > int(b)):
                if a:
                    first, last = int(a), min(int(b), size - 1) if b else size - 1
                else:
                    length = int(b)
                    first, last = max(0, size - length), size - 1
                if first >= size or (not a and int(b) == 0) or size == 0:
                    handler.send_response(416)
                    handler.send_header("Content-Range", "bytes */%d" % size)
                    handler.send_header("Accept-Ranges", "bytes")
                    handler.send_header("Content-Type", content_type)
                    handler.send_header("Content-Length", "0")
                    for key, value in _HEADERS.items():
                        handler.send_header(key, value)
                    handler.end_headers()
                    return
                status = 206
        length = max(0, last - first + 1)
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(length))
        handler.send_header("Accept-Ranges", "bytes")
        if status == 206:
            handler.send_header("Content-Range", "bytes %d-%d/%d" % (first, last, size))
        for key, value in _HEADERS.items():
            handler.send_header(key, value)
        handler.end_headers()
        handle.seek(first)
        while length:
            data = handle.read(min(length, 1024 * 1024))
            if not data:
                break
            handler.wfile.write(data)
            length -= len(data)


def _search(handler, payload, ctx, library, store, holds, log_query):
    query = payload.get("query")
    ids, sources, top = payload.get("ids"), payload.get("sources", ["image", "speech"]), payload.get("top", 20)
    if (not isinstance(query, str) or not query.strip() or len(query) > 300 or
            ("ids" in payload and (not isinstance(ids, list) or
                                   any(not isinstance(i, str) for i in ids))) or
            not isinstance(sources, list) or not sources or
            any(s not in ("image", "speech") for s in sources) or
            len(set(sources)) != len(sources) or
            type(top) is not int or not 1 <= top <= 50):
        _error(handler, 400, "invalid_request")
        return
    def audit(bound, result):
        if log_query(ctx["user"], ctx["scope"].active_drive, ctx["scope"],
                     "video:search", bound, query, result, access=ctx["access"]):
            return True
        _error(handler, 503, "query log unavailable")
        return False

    if not video_terms.allowed(query):
        bound = handler._purpose_for(payload)
        if bound is not None and audit(bound, {"ok": False, "error": "query_not_allowed"}):
            _error(handler, 422, "query_not_allowed")
        return
    folder = None
    if "path" in payload:
        folder = _folder(handler, ctx, store, payload["path"])
        if folder is None:
            return
    bound = handler._purpose_for(payload)
    if bound is None:
        return
    wanted = set(ids) if ids is not None else None
    records = {r["id"]: r for r in library.records()
               if _authorized(r, ctx, store, holds)
               and (wanted is None or r["id"] in wanted)
               and (folder is None or _under(r["path"], folder))}
    if len(records) > 5000:
        _error(handler, 409, "too_many_videos")
        return
    records = {i: r for i, r in records.items() if not _locally_rejected(r)}
    response = {"image": [], "speech": [], "searched": 0, "not_ready": 0}
    if records:
        try:
            result = library.client.search(list(records), query, sources, top)
        except (VideoError, VideoUnavailable):
            if not audit(bound, {"ok": False}):
                return
            raise
        fresh = {r["id"]: r for r in library.records()
                 if r.get("id") in records and
                 all(r.get(k) == records[r["id"]].get(k) for k in ("path", "size", "mtime", "revision"))
                 and not _locally_rejected(r) and _authorized(r, ctx, store, holds)}
        ready = {i: record for i, record in fresh.items() if _has_current_analysis(record)}
        for source in sources:
            for hit in result.get(source, []):
                if (not isinstance(hit, dict) or not isinstance(hit.get("video_id"), str)
                        or hit["video_id"] not in ready):
                    continue
                record = ready[hit["video_id"]]
                view = _video(record)
                keys = ("start", "end", "at", "score", "thumb") if source == "image" else (
                    "start", "end", "text")
                item = {key: view[key] for key in ("id", "path", "name", "camera", "recorded_at")}
                item.update({key: hit[key] for key in keys if key in hit})
                response[source].append(item)
                if len(response[source]) == top:
                    break
        response["searched"] = min(len(ready), max(0, result.get("searched", 0))) \
            if type(result.get("searched")) is int else 0
        skipped = {item["id"] for item in result.get("skipped", [])
                   if isinstance(item, dict) and isinstance(item.get("id"), str)
                   and item["id"] in fresh and item.get("why") in ("unknown", "not_ready", "stale")}
        response["not_ready"] = len((fresh.keys() - ready.keys()) | skipped)
    if audit(bound, {"ok": True, "searched": response["searched"],
                     "image": len(response["image"]), "speech": len(response["speech"])}):
        handler._send(200, dict(ok=True, **response))


def dispatch(handler, method, path, library, store, holds, scheduler, log_query):
    """Return True after handling a video URL, False for unrelated URLs."""
    if not is_path(path):
        return False
    if not library or not library.enabled:
        _error(handler, 404, "not-found")
        return True
    action = path[len(_PREFIX):]
    get_match = re.fullmatch(r"([^/]+)/(stream|thumb/(\d+))", action)
    if not ((method == "POST" and action in
             ("list", "get", "meta", "search", "transcript", "summary", "retry")) or
            (method == "GET" and get_match)):
        _error(handler, 404, "not-found")
        return True
    try:
        ctx = handler._store_context()
        if ctx is None or handler._locked_guard():
            return True
        if method == "POST":
            try:
                payload = handler._read_json()
            except (ValueError, UnicodeError):
                _error(handler, 400, "invalid_request")
                return True
            if not isinstance(payload, dict):
                _error(handler, 400, "invalid_request")
                return True
        else:
            payload = {}
        if action == "list":
            folder = None
            if "path" in payload:
                folder = _folder(handler, ctx, store, payload["path"])
                if folder is None:
                    return True
            records = [_video(r) for r in library.records() if _authorized(r, ctx, store, holds)
                       and (folder is None or _under(r["path"], folder))]
            records.sort(key=lambda r: (r["modified"], r["id"]), reverse=True)
            handler._send(200, {"ok": True, "videos": records})
            return True
        if action == "search":
            _search(handler, payload, ctx, library, store, holds, log_query)
            return True
        video_id = get_match.group(1) if get_match else payload.get("id")
        if not isinstance(video_id, str) or not _ID.fullmatch(video_id):
            _error(handler, 404, "not-found")
            return True
        record = next((r for r in library.records()
                       if r.get("id") == video_id and _authorized(r, ctx, store, holds)), None)
        if record is None:
            _error(handler, 404, "not-found")
            return True
        if action in ("meta", "retry"):
            if not ctx["writer"]:
                _error(handler, 403, "not_allowed")
                return True
        if get_match and get_match.group(2) == "stream":
            _stream(handler, record, ctx, store, holds, library)
        elif get_match:
            if not _has_current_analysis(record) or len(get_match.group(3)) > 10:
                _error(handler, 404, "not-found")
                return True
            data = library.client.thumb(video_id, int(get_match.group(3)))
            current = _current(library, record, ctx, store, holds)
            if data is None or not current or not _has_current_analysis(current):
                _error(handler, 404, "not-found")
            else:
                handler._send_bytes(200, "image/jpeg", data, _HEADERS)
        elif action == "get":
            handler._send(200, {"ok": True, "video": _video(record)})
        elif action == "meta":
            camera, timestamp = payload.get("camera"), payload.get("recorded_at")
            valid = isinstance(camera, str) and len(camera) <= 100 and not any(
                ord(c) < 32 or 127 <= ord(c) <= 159 for c in camera)
            if timestamp is not None:
                try:
                    valid = valid and isinstance(timestamp, str) and bool(_LOCAL_TIME.fullmatch(timestamp))
                    if valid:
                        datetime.datetime.fromisoformat(timestamp)
                except ValueError:
                    valid = False
            if not valid:
                _error(handler, 400, "invalid_request")
                return True
            updated = library.update_meta(video_id, camera, timestamp)
            updated = updated and _current(library, updated, ctx, store, holds)
            if not updated:
                _error(handler, 404, "not-found")
            else:
                handler._send(200, {"ok": True, "video": _video(updated)})
        elif action == "retry":
            status = record.get("status") or {}
            if status.get("state") != "failed" and not status.get("stale"):
                _error(handler, 409, "not_failed")
                return True
            token = video_summary.invalidate(library, video_id, busy=True)
            try:
                updated = library.retry(video_id)
            finally:
                video_summary.finish_retry(library, video_id, token)
            updated = updated and _current(library, updated, ctx, store, holds)
            if not updated:
                _error(handler, 404, "not-found")
            else:
                handler._send(200, {"ok": True, "video": _video(updated)})
        elif action == "transcript":
            if not _has_current_analysis(record):
                _error(handler, 409, "not_ready")
                return True
            result = library.client.transcript(video_id)
            current = _current(library, record, ctx, store, holds)
            if not current:
                _error(handler, 404, "not-found")
            elif not _has_current_analysis(current) or not result.get("segments"):
                _error(handler, 409, "not_ready")
            else:
                handler._send(200, {"ok": True, "language": result.get("language"),
                                    "segments": result.get("segments", [])})
        elif action == "summary":
            if "start" in payload and type(payload["start"]) is not bool:
                _error(handler, 400, "invalid_request")
                return True
            if not _has_current_analysis(record) or (record.get("status") or {}).get(
                    "transcript") in ("off", "pending", "none", "failed"):
                _error(handler, 409, "not_ready")
                return True
            if payload.get("start"):
                transcript = library.client.transcript(video_id)
                current = _current(library, record, ctx, store, holds)
                if not current:
                    _error(handler, 404, "not-found")
                    return True
                if not _has_current_analysis(current):
                    _error(handler, 409, "not_ready")
                    return True
                try:
                    started = video_summary.start(
                        library, current, transcript, scheduler, ctx["user"], ctx["scope"].active_drive,
                        still_current=lambda: bool(_current(library, current, ctx, store, holds)))
                    if not started:
                        _error(handler, 404, "not-found")
                        return True
                except ValueError:
                    _error(handler, 409, "not_ready")
                    return True
                except QueueFull:
                    _error(handler, 503, "queue_full")
                    return True
            handler._send(200, dict(ok=True, **video_summary.read(library, record)))
    except (BrokenPipeError, ConnectionResetError):
        handler.close_connection = True
    except (VideoUnavailable, VideoError, OSError) as exc:
        _service_error(handler, exc)
    return True
