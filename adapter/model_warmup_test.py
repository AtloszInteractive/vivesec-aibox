"""36/4 (M1-4): the generation model is loaded before the first answer needs it."""
import errno
import socket
import threading
import urllib.error
import unittest

import gpu_gate
import model_warmup


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class WarmupTest(unittest.TestCase):
    def make(self, listed, **kwargs):
        self.clock = Clock()
        self.gets, self.posts = [], []

        def get_json(url, timeout):
            self.gets.append(url)
            if isinstance(listed, Exception):
                raise listed
            return listed

        def post_json(url, payload, headers, timeout):
            self.posts.append((url, payload, headers))
            return {"done": True, "done_reason": "load"}

        options = dict(get_json=get_json, post_json=post_json, clock=self.clock,
                       start=lambda target: target())
        options.update(kwargs)
        return model_warmup.Warmup("http://127.0.0.1:8094/", "qwen4:35b-a3b", 65536, **options)

    def test_an_unloaded_model_is_loaded_through_the_gate_as_chat(self):
        warmup = self.make({"models": [{"name": "bge-m3:latest", "model": "bge-m3:latest"}]})
        self.assertTrue(warmup.nudge())
        self.assertEqual(["http://127.0.0.1:8094/api/ps"], self.gets)
        # The same model and context size as the answer calls: another num_ctx loads it again.
        self.assertEqual([("http://127.0.0.1:8094/api/generate",
                           {"model": "qwen4:35b-a3b", "prompt": "", "stream": False,
                            "options": {"num_ctx": 65536}},
                           {gpu_gate.CLASS_HEADER: "chat"})], self.posts)
        self.assertFalse(warmup.loading())

    def test_a_loaded_model_is_left_alone(self):
        warmup = self.make({"models": [{"name": "qwen4:35b-a3b", "model": "qwen4:35b-a3b"}]})
        warmup.nudge()
        self.assertEqual([], self.posts)

    def test_an_untagged_model_name_matches_latest(self):
        warmup = self.make({"models": [{"name": "mistral:latest"}]})
        warmup.model = "mistral"
        warmup.nudge()
        self.assertEqual([], self.posts)

    def test_a_server_that_does_not_list_its_models_is_not_loaded_blindly(self):
        for listed in (OSError("404"), {"error": "not found"}):
            warmup = self.make(listed)
            warmup.nudge()
            self.assertEqual([], self.posts)

    def test_checks_are_spaced_out(self):
        warmup = self.make({"models": []})
        self.assertTrue(warmup.nudge())
        self.clock.now += model_warmup.CHECK_SECONDS - 1
        self.assertFalse(warmup.nudge())
        self.clock.now += 2
        self.assertTrue(warmup.nudge())
        self.assertEqual(2, len(self.gets))

    def test_openai_readiness_is_rechecked_without_loading(self):
        warmup = self.make(ConnectionRefusedError("loading"), api="openai")
        self.assertTrue(warmup.loading())
        warmup.nudge()
        self.assertTrue(warmup.loading())
        self.assertFalse(warmup.nudge())
        self.clock.now += model_warmup.OPENAI_CHECK_SECONDS
        warmup.get_json = lambda *_: {"data": []}
        self.assertTrue(warmup.nudge())
        self.assertFalse(warmup.loading())
        self.assertEqual([], self.posts)

    def test_openai_only_definite_unavailability_means_loading(self):
        unavailable = [ConnectionRefusedError(), ConnectionResetError(),
                       OSError(errno.ECONNREFUSED, "refused"), OSError(errno.ECONNRESET, "reset"),
                       OSError(10061, "refused"), OSError(10054, "reset"),
                       urllib.error.URLError(ConnectionRefusedError()),
                       urllib.error.URLError(ConnectionResetError())]
        unavailable.extend(urllib.error.HTTPError("http://gate", code, "error", {}, None)
                           for code in (502, 503, 504))
        unknown = [TimeoutError(), socket.timeout(), urllib.error.URLError(socket.timeout()),
                   OSError("other"), socket.gaierror("DNS failure"), ValueError("bad JSON"),
                   urllib.error.URLError("unrecognized reason"),
                   urllib.error.HTTPError("http://gate", 500, "error", {}, None),
                   urllib.error.HTTPError("http://gate", 404, "error", {}, None)]
        for failure, expected in [(e, False) for e in unavailable] + [(e, None) for e in unknown]:
            with self.subTest(failure=repr(failure)):
                warmup = self.make(failure, api="openai")
                self.assertIs(warmup.loaded(), expected)
        for invalid in ({}, {"data": None}, []):
            self.assertIsNone(self.make(invalid, api="openai").loaded())

    def test_openai_unknown_keeps_previous_loading_state(self):
        warmup = self.make(TimeoutError(), api="openai")
        warmup.nudge()
        self.assertTrue(warmup.loading())
        warmup.get_json = lambda *_: {"data": []}
        self.clock.now += model_warmup.OPENAI_CHECK_SECONDS
        warmup.nudge()
        self.assertFalse(warmup.loading())
        def timeout(*_):
            raise urllib.error.URLError(socket.timeout("busy"))
        warmup.get_json = timeout
        self.clock.now += model_warmup.OPENAI_CHECK_SECONDS
        warmup.nudge()
        self.assertFalse(warmup.loading())
        def refused(*_):
            raise ConnectionRefusedError("down")
        warmup.get_json = refused
        self.clock.now += model_warmup.OPENAI_CHECK_SECONDS
        warmup.nudge()
        self.assertTrue(warmup.loading())
        warmup.get_json = timeout
        self.clock.now += model_warmup.OPENAI_CHECK_SECONDS
        warmup.nudge()
        self.assertTrue(warmup.loading())
        self.assertEqual([], self.posts)

    def test_off_or_generation_off_does_nothing(self):
        warmup = self.make({"models": []}, enabled=False)
        self.assertFalse(warmup.nudge())
        warmup = self.make({"models": []}, available=lambda: False)
        warmup.nudge()
        self.assertEqual([], self.gets)
        self.assertEqual([], self.posts)

    def test_loading_is_true_while_the_model_loads(self):
        release, seen = threading.Event(), []
        warmup = self.make({"models": []}, start=lambda target: threading.Thread(
            target=target, daemon=True).start())

        def post_json(url, payload, headers, timeout):
            seen.append(warmup.loading())
            release.wait(2)
            return {}

        warmup.post_json = post_json
        warmup.nudge()
        for _ in range(100):
            if seen:
                break
            threading.Event().wait(0.01)
        self.assertEqual([True], seen)
        self.assertTrue(warmup.loading())
        # One load at a time, whatever the clock says.
        self.clock.now += model_warmup.CHECK_SECONDS * 2
        self.assertFalse(warmup.nudge())
        release.set()
        for _ in range(100):
            if not warmup.loading():
                break
            threading.Event().wait(0.01)
        self.assertFalse(warmup.loading())

    def test_a_failed_load_is_tried_again_later(self):
        warmup = self.make({"models": []})

        def post_json(url, payload, headers, timeout):
            raise OSError("connection refused")

        warmup.post_json = post_json
        warmup.nudge()
        self.assertFalse(warmup.loading())
        self.clock.now += model_warmup.CHECK_SECONDS
        self.assertTrue(warmup.nudge())

    def test_env_switch(self):
        import os
        previous = os.environ.get("ADAPTER_WARMUP")
        try:
            for raw, expected in (("off", False), ("0", False), ("on", True), ("bogus", True),
                                  ("", True)):
                os.environ["ADAPTER_WARMUP"] = raw
                self.assertEqual(expected, model_warmup.enabled_from_env(), raw)
        finally:
            if previous is None:
                os.environ.pop("ADAPTER_WARMUP", None)
            else:
                os.environ["ADAPTER_WARMUP"] = previous


if __name__ == "__main__":
    unittest.main()
