"""vLLM model pins, release selection, and download safety."""
import hashlib
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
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
                mock.patch.object(si, "file_sha256", side_effect=sha), \
                mock.patch.object(vm.os, "chmod"), mock.patch.object(vm.os, "chown", create=True), \
                mock.patch.object(vm.os, "geteuid", return_value=0, create=True):
            with self.assertRaisesRegex(si.InstallError, "unpinned files"):
                vm.materialize(pin, Path("model-store"))

    def test_prefetch_selects_vllm_store_and_leaves_install_brake(self):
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
        with self.assertRaises(si.InstallError):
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
