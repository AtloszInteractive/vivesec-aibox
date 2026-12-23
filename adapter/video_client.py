"""Loopback-only client for the local video service."""
import http.client
import ipaddress
import json
import logging
import os
import re
import select
from urllib.parse import urlsplit

_LOG = logging.getLogger(__name__)


class VideoUnavailable(Exception):
    """The service is unavailable or returned a server error."""
    def __init__(self, message, *, code=None, status=None):
        self.code = code
        self.status = status
        super().__init__(message)


class VideoError(Exception):
    def __init__(self, code, status=None):
        self.code = code
        self.status = status
        super().__init__(code)


def parse_url(raw):
    parts = urlsplit((raw or "").strip())
    if (parts.scheme != "http" or not parts.hostname or parts.path not in ("", "/")
            or parts.query or parts.fragment or parts.username is not None
            or parts.password is not None):
        raise ValueError("invalid video service URL")
    host = parts.hostname
    try:
        address = ipaddress.ip_address(host)
        loopback = (getattr(address, "ipv4_mapped", None) or address).is_loopback
    except ValueError:
        loopback = host.casefold() == "localhost"
    if not loopback:
        raise ValueError("video service must be on loopback")
    if host.casefold() == "localhost":
        host = "127.0.0.1"
    port = parts.port if parts.port is not None else 80
    if not 1 <= port <= 65535:
        raise ValueError("invalid port")
    return host, port


def _id(video_id):
    if not isinstance(video_id, str) or not re.fullmatch(r"[0-9a-f]{32}", video_id):
        raise VideoError("not_found", 404)
    return video_id


class VideoClient:
    def __init__(self, url="", key="", timeout=30):
        self.address = None
        try:
            if url and key:
                self.address = parse_url(url)
        except ValueError:
            _LOG.warning("invalid ADAPTER_VIDEO_URL; video routes disabled")
        self.key = key
        self.timeout = timeout

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        if (env.get("ADAPTER_VIDEO") or "").strip().lower() != "on":
            return cls()
        try:
            with open(env.get("ADAPTER_VIDEO_KEY_FILE") or "", encoding="utf-8") as f:
                key = f.read(4097).strip()
            if (not 32 <= len(key) <= 4096
                    or any(ord(char) < 33 or ord(char) > 126 for char in key)):
                _LOG.warning("invalid video service key file contents; video routes disabled")
                return cls()
        except (OSError, ValueError):
            _LOG.warning("cannot read ADAPTER_VIDEO_KEY_FILE; video routes disabled")
            return cls()
        if not (env.get("ADAPTER_VIDEO_URL") or "").strip():
            _LOG.warning("missing ADAPTER_VIDEO_URL; video routes disabled")
        return cls(env.get("ADAPTER_VIDEO_URL", ""), key)

    @property
    def enabled(self):
        return self.address is not None

    def _request(self, method, path, body=None, headers=None, stream=None, size=0,
                 missing=False, binary=False):
        if not self.enabled:
            raise VideoUnavailable("video service disabled")
        conn = http.client.HTTPConnection(*self.address, timeout=self.timeout)
        try:
            headers = dict(headers or {})
            if path != "/health":
                headers["X-Video-Key"] = self.key
            if stream is None:
                conn.request(method, path, body=body, headers=headers)
            else:
                headers["Content-Length"] = str(size)
                conn.putrequest(method, path)
                for name, value in headers.items():
                    conn.putheader(name, value)
                conn.endheaders()
                left = size
                while left:
                    # The service can refuse before receiving the entire body.
                    if select.select([conn.sock], [], [], 0)[0]:
                        break
                    chunk = stream.read(min(left, 64 * 1024))
                    if not chunk:
                        raise VideoUnavailable("video stream ended early")
                    try:
                        conn.send(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    left -= len(chunk)
            response = conn.getresponse()
            data = response.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise VideoUnavailable("video service response too large")
            if missing and response.status == 404:
                return None
            if response.status >= 400:
                try:
                    code = json.loads(data).get("error", "invalid_response")
                except (ValueError, AttributeError, UnicodeError):
                    code = "invalid_response"
                if response.status >= 500:
                    raise VideoUnavailable("video service error", code=code, status=response.status)
                raise VideoError(code, response.status)
            if binary:
                return data
            try:
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise ValueError("expected an object")
                return result
            except ValueError:
                raise VideoUnavailable("invalid video service response")
        except (OSError, http.client.HTTPException) as exc:
            raise VideoUnavailable("video service unreachable") from exc
        finally:
            conn.close()

    def health(self):
        return self._request("GET", "/health")

    def put(self, video_id, stream, size, transcript=False, language="auto"):
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise ValueError("invalid video size")
        return self._request("PUT", "/videos/" + _id(video_id), stream=stream, size=size,
                             headers={"X-Video-Transcript": "on" if transcript else "off",
                                      "X-Video-Language": language})

    def status(self, video_id):
        return self._request("GET", "/videos/" + _id(video_id), missing=True)

    def list(self):
        result = self._request("GET", "/videos")
        if not isinstance(result, dict) or not isinstance(result.get("videos"), list):
            raise VideoUnavailable("invalid video service response")
        return result["videos"]

    def delete(self, video_id):
        result = self._request("DELETE", "/videos/" + _id(video_id))
        if type(result.get("deleted")) is not bool:
            raise VideoUnavailable("invalid video service deletion response")
        return result["deleted"]

    def search(self, video_ids, query, sources, top):
        body = json.dumps({"video_ids": video_ids, "query": query, "sources": sources,
                           "top": top}).encode("utf-8")
        result = self._request("POST", "/search", body=body, headers={"Content-Type": "application/json"})
        if any(not isinstance(result.get(key), list) for key in ("image", "speech", "skipped")):
            raise VideoUnavailable("invalid video service search response")
        return result

    def thumb(self, video_id, number):
        if not isinstance(number, int) or isinstance(number, bool) or number < 0:
            return None
        return self._request("GET", "/videos/%s/thumbs/%d" % (_id(video_id), number),
                             missing=True, binary=True)

    def transcript(self, video_id):
        result = self._request("GET", "/videos/" + _id(video_id) + "/transcript")
        if not isinstance(result.get("segments"), list):
            raise VideoUnavailable("invalid video service transcript response")
        return result
