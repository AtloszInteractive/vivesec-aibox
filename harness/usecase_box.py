"""A standalone box as the use case evaluation drives it (stdlib only).

`adapter_client.py` speaks the ViVeSecBox sync surface; a standalone box
(Matrix AI on the Spark) keeps the files itself, so a case goes through the
same calls the web UI makes:

    POST /api/v1/ui/store/mkdir            {path}
    POST /api/v1/ui/store/upload           raw body, X-Store-Path (percent-encoded)
    GET  /api/v1/ui/store/uploads          scan and index state of the caller's uploads
    POST /api/v1/ui/store/delete           {path}: from the index, the graph and the disk
    POST /api/v1/ui/conversations/create   a thread per case: no history carries over
    POST /api/v1/ui/conversations/delete
    POST /api/v1/ui/ask + /api/v1/ui/poll
    POST /api/v1/ui/task/suggest, /dismiss   E30 A8b: task recognition and proposal
Identity is what the adapter asks of every user request: VVS-User, VVS-Drive
(the room) and, with ADAPTER_IDENTITY_MODE=require, the identity token of the
box's auth service in VVS-Identity. The harness holds no key: the operator
names a command that prints a token (`--token-command`); it is run again
shortly before the token expires and its output is never logged.
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from adapter_client import encode_vvs_drive

FINAL_UPLOAD_STATES = ("indexed", "stored", "infected", "rejected", "failed", "cancelled")


class BoxError(Exception):
    pass


def _language_names() -> dict:
    """{code: name} from the adapter's own table (aggregate.LANG_CODES), loaded by path so
    the adapter does not join sys.path (harness/corpus.py and adapter/corpus.py clash)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "adapter", "aggregate.py")
    spec = importlib.util.spec_from_file_location("adapter_aggregate_langs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {code: name for name, code in module.LANG_CODES.items()}


def answer_language(value: str | None) -> str | None:
    """The language NAME the adapter's request `lang` expects ("Hungarian"), from a code
    ("hu", "HU") or a name in any case. Empty stays None (the adapter detects it); an
    unknown value raises BoxError, as a wrong one silently skips the language-specific
    steps and writes the box's notes in English."""
    text = str(value or "").strip()
    if not text:
        return None
    names = _language_names()
    for code, name in names.items():
        if text.lower() in (code, name.lower()):
            return name
    raise BoxError("unknown language %r (use %s)" % (
        text, ", ".join("%s/%s" % pair for pair in sorted(names.items()))))


def language_argument(value: str) -> str:
    """argparse type of --lang: the language name, or a usage error."""
    try:
        return answer_language(value) or ""
    except BoxError as error:
        raise argparse.ArgumentTypeError(str(error))


def _expiry(token: str, now: float) -> float:
    """`exp` of a JWT, read only to know when to ask for the next one."""
    try:
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError):
        return now


def _shell(command: str) -> str:
    done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise BoxError("the token command failed (exit %d)" % done.returncode)
    return done.stdout


class TokenCommand:
    def __init__(self, command: str, run: Callable = _shell, clock: Callable = time.time,
                 margin: float = 30.0):
        self.command, self._run, self._clock, self._margin = command, run, clock, margin
        self._token, self._expires = "", 0.0

    def __call__(self) -> str:
        now = self._clock()
        if self._token and now < self._expires - self._margin:
            return self._token
        token = self._run(self.command).strip()
        if not token:
            raise BoxError("the token command printed nothing")
        self._token, self._expires = token, _expiry(token, now)
        return token


@dataclass
class BoxClient:
    base_url: str
    user: str
    room: str                         # /storage/drives/<room>
    token: Callable | None = None
    timeout: float = 60.0
    poll_seconds: int = 25
    sleep: Callable = time.sleep
    clock: Callable = time.monotonic

    def _headers(self) -> dict:
        headers = {"VVS-User": self.user, "VVS-Drive": encode_vvs_drive(self.room)}
        if self.token:
            headers["VVS-Identity"] = self.token()
        return headers

    def _call(self, method: str, path: str, body: bytes | None = None,
              headers: dict | None = None, timeout: float | None = None):
        request = urllib.request.Request(self.base_url.rstrip("/") + path, data=body,
                                         headers=dict(self._headers(), **(headers or {})),
                                         method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.loads(error.read().decode("utf-8"))
            except ValueError:
                return error.code, {"ok": False, "error": "http %s" % error.code}

    def _post(self, path: str, payload: dict, timeout: float | None = None):
        return self._call("POST", path, json.dumps(payload).encode("utf-8"),
                          {"Content-Type": "application/json"}, timeout)

    def _expect(self, what: str, answer, *codes):
        code, body = answer
        if code not in (codes or (200,)):
            raise BoxError("%s: %s" % (what, body.get("error") or "http %s" % code))
        return body

    # ----- the room's files ---------------------------------------------------
    def mkdir(self, path: str) -> None:
        self._expect("mkdir " + path, self._post("/api/v1/ui/store/mkdir", {"path": path}))

    def upload(self, path: str, data: bytes) -> str:
        body = self._expect("upload " + path, self._call(
            "POST", "/api/v1/ui/store/upload", data,
            {"Content-Type": "application/octet-stream", "X-Store-Overwrite": "1",
             "X-Store-Path": urllib.parse.quote(path, safe="/")}), 202)
        return body["upload"]["id"]

    def wait_uploads(self, ids: dict, timeout: float, every: float = 2.0) -> dict:
        """{path: upload record} once every upload is scanned and indexed (or
        refused); what is still on its way at the deadline reads `timeout`."""
        deadline = self.clock() + timeout
        records = {}
        while True:
            body = self._expect("uploads", self._call("GET", "/api/v1/ui/store/uploads"))
            for record in body.get("uploads") or []:
                if record.get("id") in ids:
                    records[ids[record["id"]]] = record
            pending = [path for path in ids.values()
                       if (records.get(path) or {}).get("status") not in FINAL_UPLOAD_STATES]
            if not pending:
                return records
            if self.clock() >= deadline:
                for path in pending:
                    records[path] = dict(records.get(path) or {}, status="timeout")
                return records
            self.sleep(every)

    def delete(self, path: str) -> None:
        self._expect("delete " + path, self._post("/api/v1/ui/store/delete", {"path": path}))

    # ----- one question in a thread of its own ---------------------------------
    def new_conversation(self, title: str) -> str:
        body = self._expect("conversation", self._post("/api/v1/ui/conversations/create",
                                                       {"title": title}))
        return body["conversation"]["id"]

    def delete_conversation(self, conversation_id: str) -> None:
        self._expect("conversation delete", self._post(
            "/api/v1/ui/conversations/delete", {"conversation_id": conversation_id}))

    def ask(self, query: str, lang: str | None, conversation_id: str | None, budget: float):
        """(the answer payload, seconds). A question still running when the
        budget ends is cancelled, so it does not keep the GPU for nobody."""
        payload = {"query": query}
        lang = answer_language(lang)
        if lang:
            payload["lang"] = lang
        if conversation_id:
            payload["conversation_id"] = conversation_id
        started = self.clock()
        body = self._expect("ask", self._post("/api/v1/ui/ask", payload), 202)
        job_id = body["job_id"]
        while self.clock() - started < budget:
            code, poll = self._post("/api/v1/ui/poll",
                                    {"job_id": job_id, "timeout": self.poll_seconds},
                                    timeout=self.poll_seconds + 15)
            if code == 404:
                return {"ok": False, "error": "job expired"}, self.clock() - started
            if poll.get("status") != "pending":
                return poll, self.clock() - started
        self._post("/api/v1/ui/jobs/cancel", {"job_id": job_id})
        return {"ok": False, "error": "answer budget exhausted"}, self.clock() - started

    # ----- a task without a named folder (E30 A8b) ------------------------------
    def suggest(self, query: str, lang: str | None, force: bool = False) -> dict:
        """{kind, by, cues, proposal, card}: is the message a task, and on which
        files; nothing runs."""
        payload = {"query": query, "force": bool(force)}
        lang = answer_language(lang)
        if lang:
            payload["lang"] = lang
        return self._expect("suggest", self._post("/api/v1/ui/task/suggest", payload,
                                                  timeout=max(self.timeout, 660.0)))

    def dismiss(self, proposal_id: str) -> None:
        self._expect("dismiss", self._post("/api/v1/ui/task/dismiss",
                                           {"proposal_id": proposal_id}), 200, 404)
