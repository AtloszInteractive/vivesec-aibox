"""Load the generation model before the user's first question needs it (36/4, M1-4).

The Ollama unloads an idle model after its keep-alive (OLLAMA_KEEP_ALIVE, 5 minutes on the
Spark); loading it again took 65-90 s on the dev Spark after a long pause, longer after a fresh
install. The first question after a pause paid that on top of its own calls and ran past the
tester's 300 s.

When the UI opens (its status probe, the chat starters) or a question is asked, nudge() asks
the model server which models are loaded (GET /api/ps, which the machine GPU gate passes) and,
when the generation model is not among them, loads it with an empty /api/generate: the same
model and context size as the answer calls (another context size would load it again), through
OLLAMA_URL (the machine gate) as a "chat" call, in a thread of its own. loading() is true while
that runs; the poll shows it as the "model_loading" phase.

Ollama is checked at most once per CHECK_SECONDS, with one load at a time. A model server that
does not answer /api/ps (an older broker) is never loaded blindly. OpenAI-compatible servers
are only checked via /v1/models, at most once per OPENAI_CHECK_SECONDS; they load themselves.
ADAPTER_WARMUP=off turns the checks off."""
import errno
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import gpu_gate

CHECK_SECONDS = 60.0
OPENAI_CHECK_SECONDS = 3.0
PS_TIMEOUT = 3.0
LOAD_TIMEOUT = 600.0
OFF = ("off", "false", "0", "no")


def enabled_from_env():
    """On unless ADAPTER_WARMUP says off (an unknown value keeps it on: it only loads the
    model the next question would load anyway)."""
    return (os.environ.get("ADAPTER_WARMUP", "on") or "on").strip().lower() not in OFF


def _model_key(name):
    name = (name or "").strip().lower()
    return name if ":" in name else name + ":latest"


def _get_json(url, timeout):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(url, payload, headers, timeout):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=dict(headers, **{"Content-Type": "application/json"}))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


class Warmup:
    def __init__(self, base_url, model, num_ctx=None, enabled=True, available=None,
                 clock=time.monotonic, get_json=_get_json, post_json=_post_json,
                 start=None, api="ollama"):
        self.api = api
        self.base_url = (base_url or "").rstrip("/")
        self.model = model or ""
        self.num_ctx = num_ctx
        self.enabled = bool(enabled and self.base_url and self.model)
        # Whether generation is on at all (ADAPTER_GENERATE): asked at each nudge.
        self.available = available or (lambda: True)
        self.clock = clock
        self.get_json = get_json
        self.post_json = post_json
        self.start = start or (lambda target: threading.Thread(
            target=target, daemon=True, name="adapter-model-warmup").start())
        self._lock = threading.Lock()
        self._busy = False
        self._loading = bool(self.api == "openai" and self.enabled and self.available())
        self._last_check = None
        self.loads = 0

    def loading(self):
        """Whether the generation model is being loaded now."""
        return self._loading

    def nudge(self):
        """Check at the backend-specific interval; load an unloaded Ollama model.
        Never blocks; True when a check was started."""
        if not self.enabled:
            return False
        with self._lock:
            now = self.clock()
            interval = OPENAI_CHECK_SECONDS if self.api == "openai" else CHECK_SECONDS
            if self._busy or (self._last_check is not None
                              and now - self._last_check < interval):
                return False
            self._busy = True
            self._last_check = now
        try:
            self.start(self._run)
        except Exception:  # noqa: BLE001
            with self._lock:
                self._busy = False
            return False
        return True

    def loaded(self):
        """Whether the model is loaded, or None when the probe cannot say."""
        if self.api == "openai":
            try:
                listed = self.get_json(self.base_url + "/v1/models", PS_TIMEOUT)
                return True if isinstance(listed, dict) and isinstance(listed.get("data"), list) else None
            except urllib.error.HTTPError as error:
                return False if error.code in (502, 503, 504) else None
            except Exception as error:  # noqa: BLE001
                reason = error.reason if isinstance(error, urllib.error.URLError) else error
                if isinstance(reason, (ConnectionRefusedError, ConnectionResetError)) or (
                        isinstance(reason, OSError) and reason.errno in
                        (errno.ECONNREFUSED, errno.ECONNRESET, 10061, 10054)):
                    return False
                return None
        try:
            listed = self.get_json(self.base_url + "/api/ps", PS_TIMEOUT)
        except Exception:  # noqa: BLE001
            return None
        models = listed.get("models") if isinstance(listed, dict) else None
        if not isinstance(models, list):
            return None
        want = _model_key(self.model)
        return any(isinstance(m, dict) and want in (_model_key(m.get("name")),
                                                    _model_key(m.get("model")))
                   for m in models)

    def _run(self):
        try:
            if self.api == "openai":
                if not self.available():
                    self._loading = False
                    return
                loaded = self.loaded()
                if loaded is not None:
                    self._loading = not loaded
                return
            if not self.available() or self.loaded() is not False:
                return
            payload = {"model": self.model, "prompt": "", "stream": False}
            if self.num_ctx:
                payload["options"] = {"num_ctx": self.num_ctx}
            self._loading = True
            started = self.clock()
            with gpu_gate.work_class("chat"):
                headers = gpu_gate.call_headers()
            self.post_json(self.base_url + "/api/generate", payload, headers, LOAD_TIMEOUT)
            self.loads += 1
            sys.stderr.write("[adapter] model warm-up: %s loaded in %.1fs\n"
                             % (self.model, self.clock() - started))
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("[adapter] model warm-up failed: %s\n" % e)
        finally:
            if self.api != "openai":
                self._loading = False
            with self._lock:
                self._busy = False
