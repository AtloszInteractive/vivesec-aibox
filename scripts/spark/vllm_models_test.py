"""vLLM model pins, release selection, and download safety."""
import hashlib
import copy
import shutil
import uuid
from contextlib import ExitStack
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import subprocess
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pack_release as pr
import pack_models
import pack_usb
import pack_vllm_models as pack
import spark_install as si
import vllm_models as vm
import vllm_start

sys.path.insert(0, str(Path(__file__).resolve().parent / "usb"))
import usb_models  # noqa: E402


def pin_for(path="weights/model.safetensors"):
    model = vm.MODELS["bge-m3"]
    name = vm.pin_name(model)
    manifest = json.dumps({"schemaVersion": 2,
                           "config": {"digest": "sha256:" + "a" * 64, "size": 1, "path": "config.json"},
                           "layers": [{"digest": "sha256:" + "b" * 64, "size": 2, "path": path}]},
                          sort_keys=True, separators=(",", ":"))
    return {"name": name, "manifest": si.model_manifest(name), "sha256": hashlib.sha256(manifest.encode()).hexdigest(),
            "bytes": 3, "manifest_json": manifest}


class RangeHandler(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.__class__.seen.append(self.headers.get("Range"))
        self.send_response(206)
        self.end_headers()
        self.wfile.write(b"def")


class KeptBytes(io.BytesIO):
    def __exit__(self, *args):
        return False


class DownloadTest(unittest.TestCase):
    def test_partial_download_resumes_from_a_local_mirror(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        RangeHandler.seen = []
        part = mock.MagicMock()
        part.is_file.return_value = True
        part.stat.return_value.st_size = 3
        buffer = KeptBytes(b"abc")
        buffer.seek(0, 2)
        with mock.patch("builtins.open", return_value=buffer):
            si.download_blob("http://127.0.0.1:%d/blob" % server.server_port, part, 6)
        self.assertEqual(buffer.getvalue(), b"abcdef")
        self.assertEqual(RangeHandler.seen, ["bytes=3-"])


class ModelPinsTest(unittest.TestCase):
    def test_pins_and_hosts(self):
        pin = pin_for()
        self.assertEqual(si.kit_models({"models": [pin]}), [pin])
        self.assertEqual(si.model_dirs(pin), (si.VLLM_DIR, si.VLLM_INCOMING))
        self.assertEqual(si.model_dirs({"manifest": "registry.ollama.ai/library/bge-m3/latest"}),
                         (si.OLLAMA_DIR, si.OLLAMA_INCOMING))
        self.assertEqual(vm.model_dir(pin).name, "bge-m3-5617a9f61b02")

    def test_rejects_bad_or_overlapping_paths_and_bad_hashes(self):
        for path in ("../escape", "/absolute", "a/../b", "a//b", "a\\b", "C:/escape", "config.json/child", ""):
            with self.subTest(path=path), self.assertRaises(si.InstallError):
                si.kit_models({"models": [pin_for(path)]})
        pin = pin_for()
        pin["manifest_json"] += " "
        with self.assertRaises(si.InstallError):
            si.kit_models({"models": [pin]})

    def test_hugging_face_and_mirror_urls(self):
        pin = pin_for("dir/file name.bin")
        blob = "sha256-" + "b" * 64
        url = si.model_blob_url(pin, "registry", pin["manifest_json"], blob)
        self.assertEqual(url, "https://huggingface.co/BAAI/bge-m3/resolve/"
                              "5617a9f61b028005a4858fdac845db406aefb181/dir/file%20name.bin")
        self.assertEqual(si.model_blob_url(pin, "http://mirror", pin["manifest_json"], blob),
                         "http://mirror/blobs/" + blob)

    def test_tampered_existing_blob_is_not_accepted(self):
        pin = pin_for()
        with mock.patch.object(Path, "is_file", return_value=True), \
                mock.patch.object(Path, "is_symlink", return_value=False), \
                mock.patch.object(Path, "read_bytes", return_value=pin["manifest_json"].encode()), \
                mock.patch.object(Path, "stat", return_value=SimpleNamespace(st_size=1)), \
                mock.patch.object(si, "file_sha256", return_value="0" * 64):
            self.assertFalse(si.model_in_place(Path("model-store"), pin))

    def test_materialize_rejects_an_extra_file_before_use(self):
        pin = pin_for()
        dest = vm.model_dir(pin, Path("model-store"))
        extra = dest / "untrusted.py"
        def stat(path, **kwargs):
            size = 2 if path.name == "sha256-" + "b" * 64 else 1
            return SimpleNamespace(st_size=size, st_uid=0)
        def sha(path):
            return path.name[7:] if path.name.startswith("sha256-") else pin["sha256"]
        def is_dir(path):
            return path == dest
        with mock.patch.object(Path, "is_file", return_value=True), \
                mock.patch.object(Path, "is_symlink", return_value=False), \
                mock.patch.object(Path, "exists", return_value=True), \
                mock.patch.object(Path, "is_dir", autospec=True, side_effect=is_dir), \
                mock.patch.object(Path, "read_bytes", return_value=pin["manifest_json"].encode()), \
                mock.patch.object(Path, "stat", autospec=True, side_effect=stat), \
                mock.patch.object(Path, "rglob", return_value=iter([extra])), \
                mock.patch.object(vm, "file_sha256", side_effect=sha), \
                mock.patch.object(vm.os, "chmod"), mock.patch.object(vm.os, "chown", create=True), \
                mock.patch.object(vm.os, "geteuid", return_value=0, create=True):
            with self.assertRaisesRegex(vm.ModelStoreError, "unpinned files"):
                vm.materialize(pin, Path("model-store"))

    def test_broken_store_is_an_install_error_when_executed_as_script(self):
        code = r"""
import hashlib, json, os, runpy, sys
from pathlib import Path
sys.argv = ["spark_install.py", "--list"]
exit_ = sys.exit
sys.exit = lambda value: None
try:
    namespace = runpy.run_path("spark_install.py", run_name="__main__")
finally:
    sys.exit = exit_
g = namespace["main"].__globals__
model = g["vllm_models"].MODELS["bge-m3"]
name = g["vllm_models"].pin_name(model)
text = json.dumps({"schemaVersion": 2, "config": {"digest": "sha256:" + "a" * 64,
                  "size": 1, "path": "config.json"}, "layers": []})
pin = {"name": name, "manifest": g["model_manifest"](name),
       "manifest_json": text, "sha256": hashlib.sha256(text.encode()).hexdigest(), "bytes": 1}
g["load_settings"] = lambda: {}
g["model_dirs"] = lambda pin: (Path("nonexistent-vllm-model-store"), Path("unused-incoming"))
g["model_in_place"] = lambda *args: True
g["PHASE_FUNCTIONS"] = {"ollama": lambda conf: g["place_release_models"]([pin], "off")}
g["mark_done"] = lambda phase: None
os.geteuid = lambda: 0
result = g["main"](["--only", "ollama"])
assert result == 1, result
assert "spark_install" not in sys.modules
"""
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parent,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ERROR vLLM model store:", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_prefetch_selects_vllm_store_and_accepts_install(self):
        pin = pin_for()
        info = {"model_server": "vllm", "models": [pin]}
        with mock.patch.object(si, "kit_info", return_value=info), \
                mock.patch.object(si, "model_in_place", return_value=False) as present, \
                mock.patch.object(si, "model_staged", return_value=False), \
                mock.patch.object(si, "fetch_model", return_value=0) as fetch, \
                mock.patch.object(si, "log"):
            si.fetch_release_models({"MATRIX_OLLAMA": "own", "MATRIX_PARTNER": "absent", "MATRIX_MODEL_SOURCE": "registry"})
            present.assert_called_once_with(si.VLLM_DIR, pin)
            fetch.assert_called_once_with(pin, "registry")
        si.require_supported_model_server(info)

    def test_place_release_model_uses_vllm_store_and_materializes(self):
        pin = pin_for()
        with mock.patch.object(si, "model_in_place", return_value=False), \
                mock.patch.object(si, "model_staged", return_value=True), \
                mock.patch.object(si, "place_model") as place, \
                mock.patch.object(vm, "materialize") as materialize, \
                mock.patch.object(si.shutil, "rmtree") as cleanup, mock.patch.object(si, "log"):
            si.place_release_models([pin], "registry")
        place.assert_called_once_with(pin, si.VLLM_INCOMING, si.VLLM_DIR, move=True)
        materialize.assert_called_once_with(pin, si.VLLM_DIR)
        cleanup.assert_called_once_with(si.VLLM_INCOMING, ignore_errors=True)

    def test_model_store_failure_is_wrapped_and_staging_is_kept(self):
        pin = pin_for()
        with mock.patch.object(si, "model_in_place", return_value=True), \
                mock.patch.object(vm, "materialize", side_effect=vm.ModelStoreError("broken")), \
                mock.patch.object(si.shutil, "rmtree") as cleanup:
            with self.assertRaisesRegex(si.InstallError, "vLLM model store: broken"):
                si.place_release_models([pin], "off")
            cleanup.assert_not_called()

    def test_https_redirect_cannot_downgrade(self):
        req = urllib.request.Request("https://huggingface.co/model")
        with self.assertRaisesRegex(si.InstallError, "HTTPS"):
            si.HttpsOnlyRedirect().redirect_request(req, None, 302, "Found", {}, "http://cdn.example/file")

    def test_tree_api_follows_pagination_and_excludes_bge_folders(self):
        def page(rows, link=""):
            response = mock.MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = json.dumps(rows).encode()
            response.headers = {"Link": link}
            return response
        opener = mock.MagicMock()
        opener.open.side_effect = [page([{"type": "file", "path": "config.json"},
                                       {"type": "file", "path": "onnx/a"}],
                                      '<https://huggingface.co/next>; rel="next"'),
                                   page([{"type": "file", "path": "weights"}])]
        with mock.patch.object(pack.urllib.request, "build_opener", return_value=opener):
            files = pack.tree(vm.MODELS["bge-m3"])
        self.assertEqual(set(files), {"config.json", "weights"})
        self.assertEqual(opener.open.call_count, 2)

    def test_git_blob_and_sha256_are_verified_as_different_formats(self):
        data = b"model metadata"
        path = mock.MagicMock()
        path.stat.return_value.st_size = len(data)
        with mock.patch("builtins.open", return_value=io.BytesIO(data)):
            size, sha256, git = pack.file_hashes(path)
        self.assertEqual(size, len(data))
        self.assertEqual(sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(git, hashlib.sha1(("blob %d\0" % len(data)).encode() + data).hexdigest())

    def test_hugging_face_snapshot_mismatch_fails_before_writing(self):
        model = vm.MODELS["bge-m3"]
        local = {"config.json": Path("source-config")}
        with mock.patch.object(pack, "local_files", return_value=local), \
                mock.patch.object(pack, "tree", return_value={}), \
                mock.patch.object(pack.os, "geteuid", return_value=0, create=True):
            with self.assertRaisesRegex(si.InstallError, "extra"):
                pack.add("bge-m3", Path("source"))
        with mock.patch.object(pack, "local_files", return_value=local), \
                mock.patch.object(pack, "tree", return_value={"config.json": {"size": 1, "lfs": {"oid": "b" * 64}}}), \
                mock.patch.object(pack, "file_hashes", return_value=(1, "a" * 64, "c" * 40)), \
                mock.patch.object(pack.os, "geteuid", return_value=0, create=True):
            with self.assertRaisesRegex(si.InstallError, "differs"):
                pack.add("bge-m3", Path("source"))
        self.assertTrue(pack.excluded("onnx/model.onnx", model))
        self.assertFalse(pack.excluded("onnx-other/model", model))

    def test_fat32_rejected_for_one_large_blob(self):
        pin = pin_for()
        folder = mock.MagicMock()
        with mock.patch.object(si, "model_in_place", return_value=False), \
                mock.patch.object(si, "pinned_manifest", return_value=pin["manifest_json"]), \
                mock.patch.object(usb_models, "missing_blobs", return_value=[("sha256-" + "b" * 64, 5 << 30)]), \
                mock.patch.object(usb_models, "file_system", return_value="fat32"):
            with self.assertRaisesRegex(si.InstallError, "FAT32.*exFAT or ext4"):
                usb_models.fill(si, [pin], folder, "registry")


class VllmSettingsTest(unittest.TestCase):
    OWN = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\nMATRIX_PARTNER=absent\n"

    def test_defaults_and_explicit_gate_limits(self):
        conf, _ = si.settings(self.OWN, env={}, model_server="vllm")
        self.assertEqual((conf["MATRIX_EMBED_PORT"], conf["MATRIX_LLM_PORT"]), (8091, 8093))
        self.assertEqual((conf["MATRIX_GPU_GATE_SLOTS"], conf["MATRIX_GPU_GATE_MAX_TASK"],
                          conf["MATRIX_GPU_GATE_MAX_BACKGROUND"]), (12, 6, 2))
        self.assertEqual((conf["MATRIX_EMBED_MEMORY"], conf["MATRIX_LLM_MEMORY"]), ("0.1", "0.5"))
        self.assertEqual((conf["MATRIX_LLM_MAX_LEN"], conf["MATRIX_LLM_MAX_SEQS"],
                          conf["MATRIX_VLLM_START_WAIT"]), (131072, 12, 600))
        conf, _ = si.settings(self.OWN + "MATRIX_GPU_GATE_SLOTS=8\nMATRIX_GPU_GATE_MAX_TASK=4\n"
                              "MATRIX_GPU_GATE_MAX_BACKGROUND=3\n", env={}, model_server="vllm")
        self.assertEqual((conf["MATRIX_GPU_GATE_SLOTS"], conf["MATRIX_GPU_GATE_MAX_TASK"],
                          conf["MATRIX_GPU_GATE_MAX_BACKGROUND"]), (8, 4, 3))

    def test_gate_adapter_and_rag_use_separate_upstreams(self):
        conf, _ = si.settings(self.OWN, env={}, model_server="vllm")
        unit = si.gate_unit(conf)
        self.assertIn("MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:8093", unit)
        self.assertIn("MATRIX_GPU_GATE_EMBED_UPSTREAM=http://127.0.0.1:8091", unit)
        adapter = si.adapter_args(conf, "key")
        for item in ("ADAPTER_LLM_API=openai", "ADAPTER_TASK_EXCLUSIVE=off", "ADAPTER_GPU_SLOTS=12",
                     "OLLAMA_URL=http://127.0.0.1:8094"):
            self.assertIn(item, adapter)
        rag = si.rag_args(conf, "key")
        for item in ("OLLAMA_URL=http://127.0.0.1:8091", "VIVESEC_BACKEND=ollama", "VIVESEC_EMBED_API=openai"):
            self.assertIn(item, rag)
        conf, _ = si.settings(self.OWN + "ADAPTER_TASK_EXCLUSIVE=on\n", env={}, model_server="vllm")
        self.assertIn("ADAPTER_TASK_EXCLUSIVE=on", si.adapter_args(conf, "key"))

    def test_vllm_container_specs_match_the_measured_variant(self):
        conf, _ = si.settings(self.OWN, env={}, model_server="vllm")
        for served in ("bge-m3", "qwen4:35b-a3b"):
            name = vm.pin_name(vm.MODELS[served])
            pin = {"name": name, "manifest": si.model_manifest(name)}
            container, args, command = si.vllm_container_spec(conf, served, pin)
            self.assertIn("--ipc=host", args)
            self.assertIn("nvidia.com/gpu=all", args)
            self.assertIn("HF_HUB_OFFLINE=1", args)
            self.assertIn("VLLM_NO_USAGE_STATS=1", args)
            self.assertNotIn("--privileged", args)
            self.assertTrue(any(value.endswith(":ro") for value in args))
            self.assertIn(container, " ".join(args))
            self.assertIn("127.0.0.1", command)
            self.assertIn(served, command)
            if served == "bge-m3":
                self.assertEqual(container, "vivesec-vllm-embed")
                self.assertIn("--no-enable-prefix-caching", command)
                self.assertIn("8091", command)
                continue
            self.assertEqual(container, "vivesec-vllm-llm")
            for value in ("VLLM_USE_RUST_FRONTEND=1",):
                self.assertIn(value, args)
            for value in ("--trust-remote-code", "--enable-prefix-caching", "--disable-flashinfer-autotune",
                          "--reasoning-parser", "qwen4", "131072", "12", "8192", "priority", "nvfp4", "fp8"):
                self.assertIn(value, command)
            self.assertEqual(command[command.index("--tool-call-parser") + 1], "qwen4")
            xgrammar = json.loads(command[command.index("--structured-outputs-config") + 1])
            mtp = json.loads(command[command.index("--speculative-config") + 1])
            self.assertEqual(xgrammar, {"backend": "xgrammar", "disable_any_whitespace": True})
            self.assertEqual(mtp, {"method": "mtp", "draft_sample_method": "probabilistic",
                                   "rejection_sample_method": "standard", "num_speculative_tokens": 3,
                                   "index_share_for_mtp_iteration": True})
            self.assertNotIn("--watermark-config", command)

    def test_bad_values_and_ineligible_boxes_fail(self):
        for extra in ("MATRIX_EMBED_MEMORY=nan", "MATRIX_EMBED_MEMORY=0.02", "MATRIX_LLM_MEMORY=0.81",
                      "MATRIX_EMBED_MEMORY=0.3\nMATRIX_LLM_MEMORY=0.6", "MATRIX_LLM_MAX_SEQS=33",
                      "MATRIX_LLM_MAX_SEQS=0", "MATRIX_LLM_MAX_LEN=65535", "MATRIX_VLLM_START_WAIT=0",
                      "MATRIX_EMBED_PORT=8093", "MATRIX_LLM_PORT=8088", "MATRIX_LLM_PORT=11435",
                      "MATRIX_LLM_PORT=22", "MATRIX_LLM_PORT=not-a-port"):
            with self.subTest(extra=extra), self.assertRaises(si.InstallError):
                si.settings(self.OWN + extra + "\n", env={}, model_server="vllm")
        for text in ("", self.OWN.replace("MATRIX_PARTNER=absent", "MATRIX_PARTNER=present")):
            with self.assertRaises(si.InstallError):
                si.settings(text, env={}, model_server="vllm")
        with self.assertRaises(si.InstallError):
            si.settings(self.OWN, env={}, model_server="unknown")

    def test_ports_collide_with_web_and_instance_ports(self):
        with self.assertRaises(si.InstallError):
            si.settings(self.OWN + "MATRIX_WEB_PORT=8091\n", env={}, model_server="vllm")
        with self.assertRaises(si.InstallError):
            si.settings(self.OWN + "MATRIX_INSTANCES=office\n", env={}, model_server="vllm",
                        read_instance={"office": "MATRIX_RAG_PORT=8093\nMATRIX_ADAPTER_PORT=8188\n"
                                                  "MATRIX_UI_PORT=8180\n"}.get)

    def test_old_ollama_does_not_validate_vllm_only_settings(self):
        conf, _ = si.settings("MATRIX_LLM_PORT=invalid\nMATRIX_LLM_MEMORY=nonsense\n", env={})
        self.assertEqual(conf["MODEL_SERVER"], "ollama")
        self.assertEqual(conf["MATRIX_GPU_GATE_SLOTS"], 1)


class VllmRebootTest(unittest.TestCase):
    def test_boot_starts_and_waits_in_order(self):
        calls = []
        with mock.patch.object(vllm_start, "state", side_effect=[(False, 0), (False, 0)]), \
                mock.patch.object(vllm_start, "start", side_effect=lambda name: calls.append(("start", name))), \
                mock.patch.object(vllm_start, "wait_ready", side_effect=lambda name, port, wait:
                                  calls.append(("ready", name, port, wait))):
            vllm_start.reconcile(8091, 8093, 600)
        self.assertEqual(calls, [("start", vllm_start.EMBED), ("ready", vllm_start.EMBED, 8091, 600),
                                 ("start", vllm_start.LLM), ("ready", vllm_start.LLM, 8093, 600)])

    def test_reconcile_with_a_fake_docker_implementation(self):
        running = {vllm_start.EMBED: False, vllm_start.LLM: False}
        calls = []
        def docker(args, **kwargs):
            operation, name = args[1], args[-1]
            calls.append((operation, name))
            if operation == "start":
                running[name] = True
            output = ("true" if running[name] else "false") + " 0" if operation == "inspect" else ""
            return SimpleNamespace(returncode=0, stdout=output, stderr="")
        with mock.patch.object(vllm_start.subprocess, "run", side_effect=docker), \
                mock.patch.object(vllm_start, "healthy", return_value=True):
            vllm_start.reconcile(8091, 8093, 600)
        starts = [call for call in calls if call[0] == "start"]
        self.assertEqual(starts, [("start", vllm_start.EMBED), ("start", vllm_start.LLM)])
        self.assertLess(calls.index(starts[0]), calls.index(starts[1]))

    def test_embed_crash_stops_llm_before_recovery(self):
        calls = []
        def docker(*args):
            calls.append(args)
            return SimpleNamespace(returncode=0)
        with mock.patch.object(vllm_start, "state", side_effect=[(False, 0), (True, 0)]), \
                mock.patch.object(vllm_start, "docker", side_effect=docker), \
                mock.patch.object(vllm_start, "start", side_effect=lambda name: calls.append(("start", name))), \
                mock.patch.object(vllm_start, "wait_ready", side_effect=lambda name, port, wait:
                                  calls.append(("ready", name))):
            vllm_start.reconcile(8091, 8093, 600)
        self.assertEqual(calls, [("stop", "-t", "30", vllm_start.LLM), ("start", vllm_start.EMBED),
                                 ("ready", vllm_start.EMBED), ("start", vllm_start.LLM),
                                 ("ready", vllm_start.LLM)])

    def test_unit_bounds_recovery_and_shutdown(self):
        conf, _ = si.settings(VllmSettingsTest.OWN, env={}, model_server="vllm")
        unit = si.vllm_start_unit(conf)
        for value in ("After=docker.service", "Type=simple", "Restart=on-failure", "RestartSec=60",
                      "StartLimitIntervalSec=1800", "StartLimitBurst=3", "TimeoutStopSec=90",
                      "/vllm/start.py --embed-port 8091 --llm-port 8093 --wait 600"):
            self.assertIn(value, unit)
        self.assertNotIn("RemainAfterExit", unit)
        # needrestart restarts the supervisor after a library update: the models must go on.
        self.assertNotIn("ExecStop", unit)

    def test_exit_and_restart_fail_before_http(self):
        for later in ((False, 0), (True, 1)):
            with self.subTest(state=later), mock.patch.object(vllm_start, "state", side_effect=[(True, 0), later]), \
                    mock.patch.object(vllm_start, "healthy") as health, \
                    mock.patch.object(vllm_start, "logs", return_value="model log"):
                with self.assertRaisesRegex(vllm_start.StartError, "model log"):
                    vllm_start.wait_ready(vllm_start.EMBED, 8091, 600)
                health.assert_not_called()


class VllmProbeTest(unittest.TestCase):
    def responses(self):
        def answer(body):
            return 200, json.dumps(body).encode()
        return [answer({"data": [{"id": "bge-m3"}]}), answer({"data": [{"id": "qwen4:35b-a3b"}]}),
                answer({"choices": [{"message": {"content": "x"}}]}),
                answer({"choices": [{"message": {"content": '{"ok":true}'}}]}),
                answer({"choices": [{"message": {"tool_calls": [
                    {"function": {"name": "probe", "arguments": '{"ok":true}'}}]}}]}),
                answer({"data": [{"index": 0, "embedding": [0.0] * 1024}]})]

    def test_probes_require_the_served_models_and_all_interfaces(self):
        conf, _ = si.settings(VllmSettingsTest.OWN, env={}, model_server="vllm")
        with mock.patch.object(si, "http_status", side_effect=self.responses()) as http:
            si.vllm_probes(conf)
        self.assertEqual(http.call_count, 6)
        calls = http.call_args_list
        self.assertTrue(calls[0].args[0].endswith(":8091/v1/models"))
        self.assertTrue(calls[1].args[0].endswith(":8093/v1/models"))
        self.assertEqual(json.loads(calls[2].kwargs["body"])["max_tokens"], 1)
        self.assertEqual(json.loads(calls[3].kwargs["body"])["response_format"]["type"], "json_schema")
        self.assertEqual(json.loads(calls[4].kwargs["body"])["tool_choice"], "required")
        self.assertTrue(calls[5].args[0].endswith(":8091/v1/embeddings"))

    def test_probe_rejects_bad_json_schema_tool_call_and_wrong_embedding_size(self):
        conf, _ = si.settings(VllmSettingsTest.OWN, env={}, model_server="vllm")
        for index, value in ((3, (500, b"error")),
                             (3, (200, b'{"choices":[{"message":{"content":"{}"}}]}')),
                             (4, (400, b'{"error":"tool parsing is disabled by frontend configuration"}')),
                             (4, (200, b'{"choices":[{"message":{"content":"<tool_call>"}}]}')),
                             (5, (200, b'{"data":[{"index":0,"embedding":[1]}]}'))):
            responses = self.responses()
            responses[index] = value
            with self.subTest(index=index, value=value), mock.patch.object(si, "http_status", side_effect=responses):
                with self.assertRaises(si.InstallError):
                    si.vllm_probes(conf)


class WatchTest(unittest.TestCase):
    def watch(self, answers):
        """Every item answers one round: True (both run), None (Docker does not answer), False (a container is gone)."""
        rounds = iter([True] + answers)
        current = {}

        def state(name):
            if name == vllm_start.EMBED:
                current["answer"] = next(rounds)
            if current["answer"] is None:
                raise vllm_start.StartError("docker inspect: timeout")
            return current["answer"], 0
        with mock.patch.object(vllm_start, "state", side_effect=state), \
                mock.patch.object(vllm_start, "logs", return_value=""), \
                mock.patch.object(vllm_start.time, "sleep"):
            vllm_start.watch()

    def test_a_docker_daemon_that_misses_answers_does_not_stop_working_models(self):
        misses = [None] * (vllm_start.WATCH_MISSES - 1)
        with self.assertRaisesRegex(vllm_start.StartError, "exited or restarted"):
            self.watch(misses + [True] + misses + [True, False])

    def test_a_docker_daemon_that_stays_silent_ends_the_watch(self):
        with self.assertRaisesRegex(vllm_start.StartError, "timeout"):
            self.watch([True] + [None] * vllm_start.WATCH_MISSES)


class ContainerStartTest(unittest.TestCase):
    def run_result(self, state="true 0"):
        def run(*args, **kwargs):
            if args[:3] == ("docker", "container", "inspect"):
                return SimpleNamespace(returncode=1, stdout="", stderr="")
            if args[:2] == ("docker", "inspect"):
                return SimpleNamespace(returncode=0, stdout=state, stderr="")
            if args[:2] == ("docker", "logs"):
                return SimpleNamespace(returncode=0, stdout="startup log", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return run

    def test_existing_default_docker_call_is_unchanged(self):
        with mock.patch.object(si, "run", side_effect=self.run_result()) as run, \
                mock.patch.object(si, "http_status", return_value=(200, b"")):
            si.replace_container("service", "image", ["-e", "X=Y"], "http://localhost/health")
        self.assertEqual(run.call_args_list, [
            mock.call("docker", "container", "inspect", "service", check=False),
            mock.call("docker", "run", "-d", "--name", "service", "--network", "host", "--restart",
                      "unless-stopped", "-e", "X=Y", "image")])

    def test_custom_command_follows_image_and_stopped_or_restarted_fails(self):
        for state in ("false 0", "true 1"):
            with self.subTest(state=state), mock.patch.object(si, "run", side_effect=self.run_result(state)) as run, \
                    mock.patch.object(si, "http_status") as http:
                with self.assertRaisesRegex(si.InstallError, "startup log"):
                    si.replace_container("service", "image", ["-e", "X=Y"], "http://localhost/health",
                                         restart="no", command=("--port", "8091"), fail_fast=True)
                run.assert_any_call("docker", "run", "-d", "--name", "service", "--network", "host", "--restart",
                                    "no", "-e", "X=Y", "image", "--port", "8091")
                run.assert_any_call("docker", "rm", "-f", "service", check=False)
                http.assert_not_called()


class VllmSupervisorTest(unittest.TestCase):
    def test_running_container_crashes_fail_watch_and_stop_both(self):
        running={vllm_start.EMBED:True,vllm_start.LLM:True}
        calls=[]
        def docker(*args):
            calls.append(args)
            name=args[-1]
            if args[0]=="inspect":
                return SimpleNamespace(returncode=0,stdout=("true" if running[name] else "false")+" 0",stderr="")
            if args[0]=="stop":
                running[name]=False
            return SimpleNamespace(returncode=0,stdout="crash log",stderr="")
        def crash(_):
            running[vllm_start.EMBED]=False
        with mock.patch.object(vllm_start,"docker",side_effect=docker),mock.patch.object(vllm_start.time,"sleep",side_effect=crash):
            with self.assertRaisesRegex(vllm_start.StartError,"crash log"):
                try:
                    vllm_start.watch()
                except vllm_start.StartError:
                    vllm_start.stop_pair()
                    raise
        self.assertEqual([c for c in calls if c[0]=="stop"],[("stop","-t","30",vllm_start.LLM),("stop","-t","30",vllm_start.EMBED)])

    def test_supervisor_leaves_retry_timing_to_systemd(self):
        folder=Path.cwd()/("vllm-start-test-"+uuid.uuid4().hex); folder.mkdir(); self.addCleanup(shutil.rmtree,folder)
        lock=mock.Mock(); lock.LOCK_EX=1; lock.LOCK_NB=2
        with mock.patch.object(vllm_start,"LOCK",str(folder/"lock")),mock.patch.object(vllm_start,"fcntl",lock), \
                mock.patch.object(vllm_start,"reconcile",side_effect=vllm_start.StartError("startup crash")) as start, \
                mock.patch.object(vllm_start,"stop_pair") as stop,mock.patch.object(vllm_start.time,"sleep") as sleep, \
                mock.patch.object(vllm_start.sys,"stderr"):
            self.assertEqual(vllm_start.main(["--embed-port","8091","--llm-port","8093"]),1)
            start.assert_called_once(); stop.assert_called_once(); sleep.assert_not_called()
        conf,_=si.settings(VllmSettingsTest.OWN,env={},model_server="vllm")
        unit=si.vllm_start_unit(conf)
        # At most three attempts in half an hour; the program itself never retries a failed start.
        self.assertIn("StartLimitBurst=3",unit); self.assertIn("StartLimitIntervalSec=1800",unit)
        self.assertIn("RestartSec=60",unit)


    def test_deleted_container_recovery_uses_immutable_image_and_exact_docker_config(self):
        info={"Image":"sha256:"+"a"*64,"Config":{"Image":"mutable:latest","Cmd":["--port","8091"],
              "Entrypoint":["python3","-m","vllm"],"Env":["HF_HUB_OFFLINE=1"],"Labels":{"pin":"digest"}},
              "HostConfig":{"NetworkMode":"host","IpcMode":"host","Binds":["/models:/models:ro"],
                            "RestartPolicy":{"Name":"no"},"Devices":[{"PathOnHost":"nvidia.com/gpu=all"}]}}
        connection=mock.Mock(); connection.getresponse.return_value.status=201
        connection.getresponse.return_value.read.return_value=b'{"Id":"restored"}'
        with mock.patch.object(si.http.client,"HTTPConnection",return_value=connection),mock.patch.object(si.socket,"socket"), \
                mock.patch.object(si.socket,"AF_UNIX",1,create=True),mock.patch.dict(si.os.environ,{"DOCKER_HOST":"unix:///local-fake-docker.sock"}):
            si.restore_deleted_container("vivesec-vllm-embed",info)
        args=connection.request.call_args
        self.assertEqual(args.args[:2],("POST","/containers/create?name=vivesec-vllm-embed"))
        payload=json.loads(args.kwargs["body"])
        self.assertEqual(payload,dict(info["Config"],Image=info["Image"],HostConfig=info["HostConfig"]))
        connection.close.assert_called_once()


class FakeModelHost:
    IMAGE = "sha256:" + "d" * 64

    def __init__(self):
        self.containers = {}
        self.active = set()
        self.enabled = set()
        self.loaded = set()  # units systemd has loaded before; empty: the first installation
        self.calls = []
        self.fail_at = None
        self.interrupt = False
        self.fail_after = False

    def mutates(self, args):
        return args[0] == "docker" and args[1] in ("rename", "update", "stop", "start", "rm", "run") or args[0] == "systemctl" and args[1] in ("stop", "start", "disable", "enable")

    def raise_failure(self, args):
        if self.interrupt:
            raise KeyboardInterrupt("interrupted test")
        raise si.InstallError("injected " + str(args))

    def event(self, args):
        self.calls.append(args)
        if len(self.calls) == self.fail_at and not (self.fail_after and self.mutates(args)):
            self.raise_failure(args)

    def add(self, name, image="old-image", running=True, restart="unless-stopped", args=(), command=(), label=None):
        self.containers[name] = {"Name": "/" + name, "Image": image, "RestartCount": 0,
            "State": {"Running": running},
            "Config": {"Image": image, "Cmd": list(command), "Env": [args[i+1] for i, x in enumerate(args) if x == "-e"],
                       "Labels": {si.VLLM_SPEC_LABEL: label} if label else {}},
            "HostConfig": {"RestartPolicy": {"Name": restart, "MaximumRetryCount": 0}, "NetworkMode": "host",
                           "IpcMode": "host", "Binds": [args[i+1] for i, x in enumerate(args) if x == "-v"]}}

    def run(self, *args, **kwargs):
        self.event(args)
        output = ""
        if args[:3] == ("docker", "container", "inspect"):
            if args[-1] not in self.containers:
                return SimpleNamespace(returncode=1, stdout="", stderr="No such container")
            output = json.dumps([self.containers[args[-1]]])
        elif args[:2] == ("docker", "inspect"):
            item = self.containers[args[-1]]
            output = ("true" if item["State"]["Running"] else "false") + " " + str(item["RestartCount"])
        elif args[:3] == ("docker", "image", "inspect"):
            output = self.IMAGE
        elif args[:2] == ("docker", "rename"):
            item = self.containers.pop(args[2]); item["Name"] = "/" + args[3]; self.containers[args[3]] = item
        elif args[:2] == ("docker", "update"):
            policy = args[3].split(":")
            self.containers[args[-1]]["HostConfig"]["RestartPolicy"] = {"Name": policy[0], "MaximumRetryCount": int(policy[1]) if len(policy)>1 else 0}
        elif args[:2] == ("docker", "stop"):
            self.containers[args[-1]]["State"]["Running"] = False
        elif args[:2] == ("docker", "start"):
            self.containers[args[-1]]["State"]["Running"] = True
        elif args[:2] == ("docker", "rm"):
            self.containers.pop(args[-1], None)
        elif args[:2] == ("docker", "run"):
            name = args[args.index("--name") + 1]
            i = args.index(self.IMAGE)
            label = args[args.index("--label") + 1].split("=",1)[1] if "--label" in args else None
            self.add(name, image=self.IMAGE, restart=args[args.index("--restart")+1], args=args[:i], command=args[i+1:], label=label)
        elif args[:2] == ("docker", "logs"):
            output = "inference compute library=CUDA GPU"
        elif args[:2] == ("systemctl", "reset-failed") and args[2] not in self.loaded:
            # As systemd answers for a unit it has never loaded.
            if kwargs.get("check", True):
                raise si.InstallError("systemctl reset-failed %s failed (1)" % args[2])
            return SimpleNamespace(returncode=1, stdout="", stderr="Unit %s not loaded." % args[2])
        elif args[:2] == ("systemctl", "stop"):
            self.active.discard(args[-1])
            if args[-1] == si.VLLM_UNIT:
                for name in si.VLLM_CONTAINERS:
                    if name in self.containers:
                        self.containers[name]["State"]["Running"] = False
        elif args[:2] == ("systemctl", "start"):
            self.active.add(args[-1])
        elif args[:2] == ("systemctl", "disable"):
            self.enabled.discard(args[-1])
        elif args[:2] == ("systemctl", "enable"):
            self.enabled.add(args[-1])
        if self.fail_after and len(self.calls) == self.fail_at and self.mutates(args):
            self.raise_failure(args)
        return SimpleNamespace(returncode=0, stdout=output, stderr="")


class ModelSwitchTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path.cwd() / ("vllm-switch-test-" + uuid.uuid4().hex)
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree, self.folder)
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.host = FakeModelHost()
        self.conf, _ = si.settings(VllmSettingsTest.OWN + "MATRIX_GEN_MODEL=qwen4:35b-a3b\n", env={}, model_server="vllm")
        self.pins = [pin_for()]
        gen = dict(pin_for(), name=vm.pin_name(vm.MODELS["qwen4:35b-a3b"]))
        gen["manifest"] = si.model_manifest(gen["name"]); self.pins.append(gen)
        self.info = {"model_server": "vllm", "generation_model": "qwen4:35b-a3b", "models": self.pins,
                     "images": [{"name":"vivesec-vllm", "id":self.host.IMAGE}]}
        paths = {"ROOT":self.folder/"root", "UNIT_DIR":self.folder/"units", "OPT":self.folder/"opt",
                 "VLLM_DIR":self.folder/"vllm", "VLLM_INCOMING":self.folder/"incoming-vllm",
                 "OLLAMA_DIR":self.folder/"ollama", "OLLAMA_INCOMING":self.folder/"incoming-ollama",
                 "OLLAMA_GAI":self.folder/"gai.conf", "EMBED_RECORD":self.folder/"embed.json"}
        self.stack.enter_context(mock.patch.multiple(si, **paths))
        self.patch("run", side_effect=self.host.run)
        self.patch("restore_deleted_container", side_effect=lambda name,info:self.host.containers.__setitem__(name,copy.deepcopy(info)))
        self.patch("kit_info", side_effect=lambda:self.info)
        self.patch("ollama_cdi_ready", side_effect=lambda:self.event("cdi", True))
        self.patch("place_release_models", side_effect=lambda *a:self.event("models"))
        self.patch("release_image", side_effect=lambda *a:self.event("image", self.host.IMAGE))
        self.patch("memory_info", side_effect=lambda:self.event("memory", (128 << 30, 110 << 30)))
        self.patch("unit_active", side_effect=lambda name:name in self.host.active)
        self.patch("unit_enabled", side_effect=lambda name:name in self.host.enabled)
        self.patch("container_running", side_effect=lambda name:self.host.containers.get(name,{}).get("State",{}).get("Running",False))
        self.patch("vllm_trace", side_effect=lambda:any(name in self.host.containers for name in si.VLLM_CONTAINERS) or (si.UNIT_DIR/si.VLLM_UNIT).exists())
        self.patch("http_status", side_effect=self.http)
        self.patch("log")
        self.old = None

    def patch(self, name, **kwargs):
        return self.stack.enter_context(mock.patch.object(si, name, **kwargs))

    def event(self, name, result=None):
        self.host.event((name,)); return result

    def http(self, url, **kwargs):
        self.host.event(("http", url))
        if url.endswith("/api/tags"):
            return 200, json.dumps({"models":[{"name":"bge-m3:latest","digest":"a"*64},
                {"name":"qwen4:35b-a3b","digest":"b"*64}]}).encode()
        if url.endswith("/v1/models"):
            name = "bge-m3" if ":8091/" in url else "qwen4:35b-a3b"
            return 200, json.dumps({"data":[{"id":name}]}).encode()
        if url.endswith("/v1/chat/completions"):
            if "tools" in json.loads(kwargs["body"]):
                call = {"function": {"name": "probe", "arguments": '{"ok":true}'}}
                return 200, json.dumps({"choices":[{"message":{"tool_calls":[call]}}]}).encode()
            content = '{"ok":true}' if "response_format" in json.loads(kwargs["body"]) else "x"
            return 200, json.dumps({"choices":[{"message":{"content":content}}]}).encode()
        if url.endswith("/v1/embeddings"):
            return 200, json.dumps({"data":[{"index":0,"embedding":[0.0]*1024}]}).encode()
        return 200,b"{}"

    def seed(self, server):
        self.host.containers.clear(); self.host.active.clear(); self.host.enabled.clear(); self.host.calls.clear()
        shutil.rmtree(si.UNIT_DIR,ignore_errors=True); shutil.rmtree(si.OPT,ignore_errors=True)
        self.host.add(si.OLLAMA_CONTAINER, running=server=="ollama", restart="always")
        record = {"server":server, "model":"bge-m3:latest" if server=="ollama" else "bge-m3",
                  "digest":"a"*64 if server=="ollama" else self.pins[0]["sha256"], "ollama_digests":["a"*64]}
        si.EMBED_RECORD.write_text(json.dumps(record))
        if server=="vllm":
            for served,pin in zip(("bge-m3","qwen4:35b-a3b"),self.pins):
                name,args,command=si.vllm_container_spec(self.conf,served,pin)
                self.host.add(name, image="previous-vllm", restart="no", args=args, command=command)
            si.write_file(si.UNIT_DIR/si.VLLM_UNIT,si.vllm_start_unit(self.conf))
            si.write_file(si.OPT/"vllm"/"start.py",Path(vllm_start.__file__).read_text())
            self.host.active.add(si.VLLM_UNIT); self.host.enabled.add(si.VLLM_UNIT)
        self.old = copy.deepcopy(self.host.containers)
        self.old_files = {path:path.read_bytes() for root in (si.UNIT_DIR,si.OPT) for path in root.rglob("*") if path.is_file()}
        self.old_record = si.EMBED_RECORD.read_bytes()

    def run_switch(self, target):
        if target=="ollama":
            conf,_=si.settings(VllmSettingsTest.OWN+"MATRIX_GEN_MODEL=qwen4:35b-a3b\n",env={})
            self.info={"images":[{"name":si.OLLAMA_CONTAINER,"id":self.host.IMAGE}],"models":[]}
        else:
            conf=self.conf
        si.phase_ollama(conf)

    def assert_restored(self):
        self.assertEqual(self.host.containers,self.old)
        self.assertEqual(self.host.active, {si.VLLM_UNIT} if si.VLLM_CONTAINERS[0] in self.old else set())
        self.assertEqual(self.host.enabled,self.host.active)
        files={path:path.read_bytes() for root in (si.UNIT_DIR,si.OPT) for path in root.rglob("*") if path.is_file()}
        self.assertEqual(files,self.old_files)
        self.assertEqual(si.EMBED_RECORD.read_bytes(),self.old_record)

    def test_every_failure_and_interrupt_restores_each_previous_server(self):
        for previous,target in (("ollama","vllm"),("vllm","vllm"),("vllm","ollama")):
            self.seed(previous); self.run_switch(target)
            # Include interrupted final deletions: recovery recreates a deleted saved container.
            calls=self.host.calls[:]
            for index in range(1,len(calls)+1):
                for interrupt in (False,True):
                    for after in (False,True):
                        with self.subTest(previous=previous,target=target,index=index,interrupt=interrupt,after=after):
                            self.seed(previous)
                            self.info={"model_server":"vllm","models":self.pins,"images":[{"name":"vivesec-vllm","id":self.host.IMAGE}]}
                            self.host.fail_at=index; self.host.interrupt=interrupt; self.host.fail_after=after
                            with self.assertRaises(si.InstallError):
                                self.run_switch(target)
                            self.host.fail_at=None
                            self.assert_restored()

    def test_success_orders_servers_and_second_run_keeps_them(self):
        self.seed("ollama"); self.run_switch("vllm")
        starts=[c for c in self.host.calls if c[:2]==("docker","run")]
        self.assertEqual([c[c.index("--name")+1] for c in starts],list(si.VLLM_CONTAINERS))
        self.assertFalse(self.host.containers[si.OLLAMA_CONTAINER]["State"]["Running"])
        self.assertEqual(self.host.containers[si.OLLAMA_CONTAINER]["HostConfig"]["RestartPolicy"]["Name"],"no")
        self.assertEqual(self.host.active,{si.VLLM_UNIT})
        self.host.calls.clear(); self.run_switch("vllm")
        self.assertFalse(any(c[:2] in (("docker","run"),("docker","start"),("docker","rename"),("systemctl","stop")) for c in self.host.calls))

    def test_switch_back_removes_pair_only_after_ollama_checks(self):
        self.seed("vllm"); self.run_switch("ollama")
        self.assertEqual(set(self.host.containers),{si.OLLAMA_CONTAINER})
        self.assertTrue(self.host.containers[si.OLLAMA_CONTAINER]["State"]["Running"])
        self.assertFalse(self.host.enabled)
        self.assertFalse((si.UNIT_DIR/si.VLLM_UNIT).exists())
        checks=[i for i,c in enumerate(self.host.calls) if c[0]=="http" and c[1].endswith("/api/tags")]
        removes=[i for i,c in enumerate(self.host.calls) if c[:2]==("docker","rm")]
        self.assertLess(max(checks),min(removes))

    def test_memory_failure_does_not_leave_ollama_parked(self):
        self.seed("ollama")
        with mock.patch.object(si,"memory_info",return_value=(128<<30,40<<30)),self.assertRaisesRegex(si.InstallError,"free unified memory"):
            self.run_switch("vllm")
        self.assert_restored()

    def test_exit_or_restart_fails_immediately_with_log_tail(self):
        for output in ("false 0","true 1"):
            with self.subTest(output=output),mock.patch.object(si,"run",side_effect=[
                    SimpleNamespace(returncode=0,stdout="true 0",stderr=""),
                    SimpleNamespace(returncode=0,stdout=output,stderr=""),
                    SimpleNamespace(returncode=0,stdout="last log",stderr=""),
                    SimpleNamespace(returncode=0,stdout="last log",stderr="")]),mock.patch.object(si,"http_status") as http:
                with self.assertRaisesRegex(si.InstallError,"last log"):
                    si.wait_vllm(si.VLLM_CONTAINERS[0],8091,600)
                http.assert_not_called()

    def test_embed_record_round_trip_and_unknown_digests(self):
        self.seed("ollama")
        si.write_embed_record({},self.conf)
        record=json.loads(si.EMBED_RECORD.read_text())
        self.assertEqual((record["server"],record["name"],record["digest"]),("vllm","bge-m3",self.pins[0]["sha256"]))
        ollama,_=si.settings(VllmSettingsTest.OWN,env={})
        self.assertIsNone(si.embed_change_problem({"bge-m3:latest":"a"*64},ollama))
        self.assertIn("changed",si.embed_change_problem({"bge-m3:latest":"f"*64},ollama))
        si.write_embed_record({"bge-m3:latest":"a"*64},ollama)
        self.assertIsNone(si.embed_change_problem({},self.conf))
        self.assertIn("changed",si.embed_change_problem({"bge-m3:latest":"f"*64},ollama))
        record["name"]=record["model"]="another"; si.EMBED_RECORD.write_text(json.dumps(record))
        self.assertIn("changed",si.embed_change_problem({},self.conf))

    def test_way_back_accepts_only_the_kit_known_ollama_digest(self):
        self.seed("vllm")
        record=json.loads(si.EMBED_RECORD.read_text()); record.pop("ollama_digests"); si.EMBED_RECORD.write_text(json.dumps(record))
        ollama,_=si.settings(VllmSettingsTest.OWN,env={})
        self.info={"models":[{"name":"bge-m3","manifest":si.model_manifest("bge-m3"),"sha256":"c"*64,"bytes":0}]}
        self.assertIsNone(si.embed_change_problem({"bge-m3:latest":"c"*64},ollama))
        self.assertIn("changed",si.embed_change_problem({"bge-m3:latest":"a"*64},ollama))

    def test_original_ollama_only_command_sequence_is_preserved(self):
        self.seed("ollama")
        # Reference: the committed phase_ollama on an own server with its models and image loaded.
        self.host.containers.clear(); self.run_switch("ollama")
        docker=[c for c in self.host.calls if c[0] in ("docker","systemctl")]
        conf,_=si.settings(VllmSettingsTest.OWN+"MATRIX_GEN_MODEL=qwen4:35b-a3b\n",env={})
        self.assertEqual(docker,[
            ("docker","container","inspect",si.OLLAMA_CONTAINER),
            ("docker","run","-d","--name",si.OLLAMA_CONTAINER,"--network","host","--restart","unless-stopped",*si.ollama_args(conf),self.host.IMAGE),
            ("docker","logs",si.OLLAMA_CONTAINER),("docker","logs",si.OLLAMA_CONTAINER)])


    def test_supervisor_file_install_failures_restore_the_previous_pair(self):
        for previous in ("ollama","vllm"):
            for index in (1,2):
                for error in (si.InstallError,KeyboardInterrupt,SystemExit):
                    with self.subTest(previous=previous,index=index,error=error):
                        self.seed(previous)
                        original=si.write_file
                        count=[0]
                        def write(*args,**kwargs):
                            count[0]+=1
                            if count[0]==index:
                                raise error("file interruption")
                            return original(*args,**kwargs)
                        with mock.patch.object(si,"write_file",side_effect=write),self.assertRaises(si.InstallError):
                            self.run_switch("vllm")
                        self.assert_restored()

    def test_verify_checks_live_routes_loopback_and_reembedding_is_informational(self):
        self.seed("ollama"); self.run_switch("vllm")
        def run(*args,**kwargs):
            if args[0]=="ss":
                port=args[-1].split(":")[-1]
                return SimpleNamespace(returncode=0,stdout="LISTEN 0 128 127.0.0.1:"+port+" 0.0.0.0:*",stderr="")
            if args[:2]==("systemctl","show"):
                return SimpleNamespace(returncode=0,stdout="MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:8093 MATRIX_GPU_GATE_EMBED_UPSTREAM=http://127.0.0.1:8091",stderr="")
            return self.host.run(*args,**kwargs)
        values={"ADAPTER_LLM_API":"openai","OLLAMA_URL":si.gate_url(self.conf),
                "VIVESEC_EMBED_API":"openai","VIVESEC_BACKEND":"ollama"}
        def env(name,key):
            return "http://127.0.0.1:8091" if name=="vivesec-rag" and key=="OLLAMA_URL" else values.get(key)
        self.host.active.add(si.GATE_UNIT); self.host.enabled.add(si.GATE_UNIT)
        checks=[]
        with mock.patch.object(si,"run",side_effect=run),mock.patch.object(si,"gate_slots_running",return_value=12), \
                mock.patch.object(si,"container_env",side_effect=env),mock.patch.object(si,"vllm_probes") as probes, \
                mock.patch.object(si,"http_status",return_value=(200,b'{"reembedding":{"corpora":[{"error":"disk full"}]}}')):
            si.verify_vllm(self.conf,lambda label,ok,*detail:checks.append((label,ok)))
        self.assertTrue(all(ok for _,ok in checks),checks)
        self.assertEqual(probes.call_args_list,[mock.call(self.conf),mock.call(self.conf,llm_url=si.gate_url(self.conf),embedding_url=si.gate_url(self.conf))])
        checks.clear()
        with mock.patch.object(si,"run",side_effect=run),mock.patch.object(si,"gate_slots_running",return_value=12), \
                mock.patch.object(si,"container_env",side_effect=env),mock.patch.object(si,"vllm_probes",side_effect=si.InstallError("JSON schema failed")):
            si.verify_vllm(self.conf,lambda label,ok,*detail:checks.append((label,ok)))
        self.assertTrue(any(not ok for label,ok in checks if "JSON schema" in label))

    def test_preflight_checks_the_vllm_ports_without_querying_ollama(self):
        self.seed("ollama")
        # All platform/system dependencies are mocked; no installer action uses a system path.
        kit=self.folder/"kit"; kit.mkdir(); (kit/"KIT.json").write_text(json.dumps(self.info))
        conf=dict(self.conf,MATRIX_FIREWALL="off",MATRIX_DECK_RENDER="off",MATRIX_VIDEO="off")
        with mock.patch.object(si,"KIT",kit),mock.patch.object(si.os,"uname",return_value=SimpleNamespace(machine="aarch64"),create=True), \
                mock.patch.object(si.shutil,"which",return_value="tool"),mock.patch.object(Path,"is_file",return_value=True), \
                mock.patch.object(si,"partner_units_left",return_value=[]),mock.patch.object(si,"model_in_place",return_value=True), \
                mock.patch.object(si.shutil,"disk_usage",return_value=SimpleNamespace(free=200<<30)), \
                mock.patch.object(si,"listening_ports",return_value={8091}),mock.patch.object(si,"ollama_models") as ollama:
            with self.assertRaisesRegex(si.InstallError,"8091.*vivesec-vllm-embed"):
                si.phase_preflight(conf)
            ollama.assert_not_called()

    def test_ollama_environment_is_restored_and_graph_uses_broker(self):
        ollama,_=si.settings(VllmSettingsTest.OWN+"MATRIX_GEN_MODEL=qwen4:35b-a3b\n",env={})
        for args in (si.adapter_args(ollama,"key"),si.rag_args(ollama,"key")):
            self.assertNotIn("ADAPTER_LLM_API=openai",args); self.assertNotIn("VIVESEC_EMBED_API=openai",args)
        self.assertIn("OLLAMA_URL=http://127.0.0.1:11435",si.rag_args(ollama,"key"))
        self.assertNotIn("MATRIX_GPU_GATE_EMBED_UPSTREAM",si.gate_unit(ollama))
        graph=self.folder/"graph-secrets"; graph.mkdir()
        for name in ("graph_api_key","neo4j_auth","neo4j_password","person_key_salt"):
            (graph/name).write_text("key")
        with mock.patch.object(si,"GRAPH_SECRETS",graph),mock.patch.object(si,"kit_images",return_value={"vivesec-graph":self.host.IMAGE}), \
                mock.patch.object(si,"ensure_key"),mock.patch.object(si,"wait_for"),mock.patch.object(si,"replace_container") as replace, \
                mock.patch.object(si,"neo4j_problems",return_value=[]),mock.patch.object(si,"run",return_value=SimpleNamespace(returncode=1,stdout="",stderr="")), \
                mock.patch.object(si,"write_file"):
            si.phase_graph(dict(self.conf,MATRIX_GRAPH="on"))
        args=replace.call_args.args[2]
        self.assertIn("GRAPH_LLM_API=openai",args)
        self.assertIn("GRAPH_LLM_URL=http://127.0.0.1:8099",args)


    def test_cleanup_file_failures_and_fresh_install_failure_are_reversible(self):
        for target in ("vllm","ollama"):
            self.seed("vllm")
            original=Path.unlink
            failed=[False]
            def unlink(path,*args,**kwargs):
                if path.parent==si.UNIT_DIR and not failed[0]:
                    failed[0]=True
                    raise OSError("unit removal failed")
                return original(path,*args,**kwargs)
            with mock.patch.object(Path,"unlink",unlink),self.assertRaises(si.InstallError):
                self.run_switch(target)
            self.assert_restored()
        self.seed("ollama"); self.host.containers.clear(); si.EMBED_RECORD.unlink()
        self.old={}; self.old_record=None
        with mock.patch.object(si,"vllm_probes",side_effect=si.InstallError("schema failed")),self.assertRaises(si.InstallError):
            self.run_switch("vllm")
        self.assertEqual(self.host.containers,{})
        self.assertFalse(self.host.active); self.assertFalse(self.host.enabled)

    def test_retry_policy_and_invalid_records_are_not_lost_or_guessed(self):
        self.seed("ollama")
        self.host.containers[si.OLLAMA_CONTAINER]["HostConfig"]["RestartPolicy"]={"Name":"on-failure","MaximumRetryCount":7}
        self.old=copy.deepcopy(self.host.containers)
        with mock.patch.object(si,"vllm_probes",side_effect=SystemExit("interrupted")),self.assertRaises(si.InstallError):
            self.run_switch("vllm")
        self.assert_restored()
        for value in ("[]","not json",'{"model":null}', '{"ollama_digests":[1]}'):
            si.EMBED_RECORD.write_text(value)
            with self.subTest(record=value),self.assertRaisesRegex(si.InstallError,"invalid embedding record"):
                si.embed_change_problem({},self.conf)
        self.seed("vllm")
        record=json.loads(si.EMBED_RECORD.read_text()); record["digest"]="f"*64; si.EMBED_RECORD.write_text(json.dumps(record))
        self.assertIn("changed",si.embed_change_problem({},self.conf))


class ReleaseSelectionTest(unittest.TestCase):
    def test_digest_min_from_and_ollama_default(self):
        image = "vllm/vllm-openai@sha256:" + "c" * 64
        self.assertIsNone(pr.check_model_server_request({}, None))
        with self.assertRaisesRegex(SystemExit, "sha256"):
            pr.check_model_server_request({"MATRIX_VLLM_IMAGE": "vllm/vllm-openai:nightly"}, "26.12.1")
        with self.assertRaisesRegex(SystemExit, "min-from"):
            pr.check_model_server_request({"MATRIX_VLLM_IMAGE": image}, None)
        self.assertTrue(pr.check_model_server_request({"MATRIX_VLLM_IMAGE": image}, "26.12.1"))
        self.assertTrue(pr.check_model_server_request({"MATRIX_VLLM_IMAGE": "registry.local:5000/vllm@sha256:" + "a" * 64}, "26.12.1"))
        self.assertEqual(pr.public_images({"MATRIX_VLLM_IMAGE": image})["vivesec-vllm"], image)

    def test_vllm_kit_metadata_is_opt_in(self):
        directory = mock.MagicMock()
        directory.__truediv__.return_value.read_text.return_value = json.dumps({"version": "26.12.1"})
        directory.rglob.return_value = []
        archive = mock.MagicMock()
        manager = mock.MagicMock()
        manager.__enter__.return_value = archive
        with mock.patch.object(pr, "Path", return_value=directory), \
                mock.patch.object(pr.tarfile, "open", return_value=manager):
            old = pr.release_kit("kit", "out", "26.12.1.1", {}, generation_model="qwen4:35b-a3b")
            self.assertNotIn("model_server", old)
            new = pr.release_kit("kit", "out", "26.12.1.1", {}, generation_model="qwen4:35b-a3b",
                                 model_server="vllm")
            self.assertEqual(new["model_server"], "vllm")
            self.assertEqual(new["generation_model"], old["generation_model"])

    def test_main_sets_reindex_and_model_server_only_for_vllm(self):
        image = "vllm/vllm-openai@sha256:" + "a" * 64
        kit = {"version": "26.12.1", "label": "26.12.1-dev+abc"}
        base = {"MATRIX_GEN_MODEL": "qwen4:35b-a3b", "MATRIX_EMBED_MODEL": "bge-m3",
                "MATRIX_OLLAMA_IMAGE": "ollama/ollama:0.40.21"}
        for use_vllm in (False, True):
            conf = dict(base)
            if use_vllm:
                conf["MATRIX_VLLM_IMAGE"] = image
            name = "vivesec-vllm" if use_vllm else "vivesec-ollama"
            args = ["--version", "26.12.1.1", "--min-from", "26.12.1", "--notes-en", "notes", "--out", "release"]
            with self.subTest(vllm=use_vllm), \
                    mock.patch.object(si, "kit_info", return_value=kit), \
                    mock.patch.object(si, "kit_images", return_value={}), \
                    mock.patch.object(si, "load_settings", return_value=conf), \
                    mock.patch.object(si, "log"), \
                    mock.patch.object(pr, "model_pins", return_value=[]), \
                    mock.patch.object(pr, "build_images", return_value={name: "image"}), \
                    mock.patch.object(pr, "save_image", return_value=Path("release/images/image.tar.gz")), \
                    mock.patch.object(pr, "image_id", return_value="sha256:" + "b" * 64), \
                    mock.patch.object(pr, "release_kit") as packed, \
                    mock.patch.object(pr, "release_json", wraps=pr.release_json) as metadata, \
                    mock.patch.object(Path, "exists", return_value=True), \
                    mock.patch.object(Path, "iterdir", return_value=iter([])), \
                    mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "write_text"), \
                    mock.patch.object(Path, "stat", return_value=SimpleNamespace(st_size=1)):
                self.assertEqual(pr.main(args), 0)
                self.assertEqual(metadata.call_args.args[2].reindex, use_vllm)
                self.assertEqual(packed.call_args.kwargs.get("model_server"), "vllm" if use_vllm else None)
                self.assertEqual(set(metadata.call_args.args[3]), {name})

    def test_pack_models_uses_both_server_stores_on_the_same_stick(self):
        hf = pin_for()
        ollama = {"name": "old", "manifest": "registry.ollama.ai/library/old/latest", "bytes": 1}
        with mock.patch.object(pack_models, "kit_pins", return_value=("release", [hf, ollama])), \
                mock.patch.object(pack_models, "filesystem", return_value="exfat"), \
                mock.patch.object(pack_models.shutil, "disk_usage", return_value=SimpleNamespace(free=100)), \
                mock.patch.object(Path, "mkdir"), mock.patch.object(si, "place_model", return_value=0) as place, \
                mock.patch.object(si, "log"):
            self.assertEqual(pack_models.main(["--kit", "kit", "--out", "models"]), 0)
        self.assertEqual(place.call_args_list, [mock.call(hf, si.VLLM_DIR, Path("models")),
                                               mock.call(ollama, si.OLLAMA_DIR, Path("models"))])

    def test_pack_models_rejects_fat32_before_copying(self):
        pin = dict(pin_for(), bytes=5 << 30)
        with mock.patch.object(pack_models, "kit_pins", return_value=("release", [pin])), \
                mock.patch.object(pack_models, "filesystem", return_value="vfat"), \
                mock.patch.object(si, "place_model") as place:
            with self.assertRaisesRegex(SystemExit, "FAT32.*exFAT or ext4"):
                pack_models.main(["--kit", "kit", "--out", "models"])
            place.assert_not_called()

    def test_usb_conf_requires_an_own_box_without_partner(self):
        pin = pin_for()
        with self.assertRaisesRegex(SystemExit, "MATRIX_OLLAMA=own"):
            pack_usb.check_conf("", [pin], True, offline=True)
        conf = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\nMATRIX_PARTNER=absent\n"
        self.assertEqual(pack_usb.check_conf(conf, [pin], True, offline=True)["MATRIX_PARTNER"], "absent")

    def test_pins_vllm_store_not_ollama(self):
        conf = {"MATRIX_VLLM_IMAGE": "vllm@sha256:" + "a" * 64,
                "MATRIX_GEN_MODEL": "qwen4:35b-a3b", "MATRIX_EMBED_MODEL": "bge-m3"}
        with mock.patch.object(si, "model_pin", side_effect=lambda root, name: (root, name)):
            pins = pr.model_pins(conf)
        self.assertEqual([x[0] for x in pins], [vm.VLLM_DIR, vm.VLLM_DIR])
        self.assertEqual([x[1] for x in pins], [vm.pin_name(vm.MODELS[n]) for n in ("qwen4:35b-a3b", "bge-m3")])


if __name__ == "__main__":
    unittest.main()
