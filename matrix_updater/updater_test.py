import datetime as dt
import functools
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import unittest
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts" / "release"))
sys.path.insert(0, str(HERE.parent / "scripts" / "spark"))

import updater as up  # noqa: E402
import pack_usb  # noqa: E402

try:
    import tuf  # noqa: F401
    import matrix_repo as repo_tool  # noqa: E402
except ImportError:  # python-tuf is a host dependency; the stdlib-only CI skips these
    repo_tool = None

ADAPTER_ID = "sha256:" + "a" * 64
GRAPH_ID = "sha256:" + "b" * 64
OLD_ADAPTER = "sha256:" + "1" * 64
OLD_GRAPH = "sha256:" + "2" * 64
PASSPHRASE = "correct horse battery staple"


class FakeHost:
    """docker, cp and the installer as the updater sees them."""

    def __init__(self, images, codes=None, containerd=False):
        self.images = dict(images)
        self.codes = list(codes or [])
        self.commands, self.installers = [], []
        self.log_path = None
        self.on_install = None
        # The containerd image store names a loaded image by its manifest digest, not the release's id.
        self.containerd = containerd

    def run(self, args, timeout=None):
        args = [str(arg) for arg in args]
        if args[0] == "python3":
            kit = Path(args[1]).parents[3]
            self.installers.append(json.loads((kit / "KIT.json").read_text())["label"])
            if self.on_install and len(self.installers) == 1:
                self.on_install()
            return self.codes.pop(0) if self.codes else 0
        self.commands.append(args)
        if args[:2] == ["docker", "tag"]:
            self.images[args[3]] = self.images.get(args[2], args[2])
        elif args[0] == "cp":
            shutil.copytree(args[3], args[4])
        return 0

    def load(self, path):
        self.commands.append(["docker", "load", "-i", str(path)])
        name, image_id = Path(path).read_text().split()[:2]
        if self.containerd:
            image_id = "sha256:" + hashlib.sha256(image_id.encode()).hexdigest()
        self.images[image_id] = image_id
        return [image_id]

    def containerd_store(self):
        return self.containerd

    def image_id(self, ref):
        return self.images.get(ref)

    def video_storage_paths(self):
        return [Path(tempfile.gettempdir())]


class VllmUpdateTest(unittest.TestCase):
    def setUp(self):
        self.folder=Path.cwd()/("vllm-update-test-"+uuid.uuid4().hex); self.folder.mkdir()
        self.addCleanup(shutil.rmtree,self.folder)
        self.settings=up.Settings({},root=self.folder/"root",state_dir=self.folder/"state",kit_dir=self.folder/"kit",
            ollama_dirs=(self.folder/"ollama",self.folder/"ollama-incoming"),
            vllm_dirs=(self.folder/"vllm",self.folder/"vllm-incoming"))
        self.data=b'config'
        self.blob="sha256:"+hashlib.sha256(self.data).hexdigest()
        text=json.dumps({"schemaVersion":2,"config":{"path":"config.json","digest":self.blob,"size":len(self.data)},"layers":[]})
        self.pin={"name":"huggingface.co/BAAI/bge-m3:"+"a"*40,"manifest":"huggingface.co/BAAI/bge-m3/"+"a"*40,
                  "sha256":hashlib.sha256(text.encode()).hexdigest(),"manifest_json":text,"bytes":len(self.data)}

    def place(self,root,pin=None):
        pin=pin or self.pin
        path=root/"manifests"/pin["manifest"]; path.parent.mkdir(parents=True,exist_ok=True); path.write_text(pin["manifest_json"],newline="")
        blob=root/"blobs"/self.blob.replace(":","-"); blob.parent.mkdir(parents=True,exist_ok=True); blob.write_bytes(self.data)
        return path,blob

    def test_huggingface_pins_use_their_own_installed_and_incoming_stores(self):
        self.place(self.settings.ollama_dirs[0]); self.assertFalse(up.model_present(self.settings,self.pin))
        for root in self.settings.vllm_dirs:
            path,blob=self.place(root)
            self.assertTrue(up.model_present(self.settings,self.pin))
            blob.unlink(); self.assertFalse(up.model_present(self.settings,self.pin))
            path.unlink()
        with self.assertRaises(up.UpdateError):
            up.model_present(self.settings,dict(self.pin,manifest="huggingface.co/../etc/passwd"))

    def test_legacy_ollama_presence_uses_only_its_original_store(self):
        pin=dict(self.pin,name="bge-m3",manifest="registry.ollama.ai/library/bge-m3/latest")
        self.place(self.settings.vllm_dirs[0],pin); self.assertFalse(up.model_present(self.settings,pin))
        self.place(self.settings.ollama_dirs[1],pin); self.assertTrue(up.model_present(self.settings,pin))

    def kit(self):
        path=self.folder/"kit.tgz"
        import io
        with tarfile.open(path,"w:gz") as archive:
            data=json.dumps({"model_server":"vllm","models":[self.pin]}).encode()
            info=tarfile.TarInfo("KIT.json"); info.size=len(data); archive.addfile(info,io.BytesIO(data))
        return path

    def test_r1_prefetch_executes_its_installer_without_importing_spark(self):
        kit=self.kit(); self.assertEqual(up.kit_model_pins(kit),[self.pin])
        installer=self.settings.kit_dir/"src"/"scripts"/"spark"/"spark_install.py"
        installer.parent.mkdir(parents=True); installer.write_text("def fetch_release_models(): pass\nVLLM_INCOMING = None\n")
        with mock.patch.object(up.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout="",stderr="")) as run:
            self.assertTrue(up.fetch_release_models(self.settings,kit))
        self.assertEqual(run.call_args.args[0],["python3",str(installer),"models","--kit",str(kit)])
        installer.write_text("def fetch_release_models(): pass\n")
        with mock.patch.object(up.subprocess,"run") as run:
            self.assertFalse(up.fetch_release_models(self.settings,kit)); run.assert_not_called()

    def test_download_and_load_budget_combine_image_and_model_bytes_on_one_disk(self):
        image={"name":up.VLLM_IMAGE,"target":"images/vllm.tar","length":28<<30}
        model=dict(self.pin,bytes=50<<30)
        client=mock.Mock(); client.get_targetinfo.return_value=SimpleNamespace(length=28<<30); client.find_cached_target.return_value=None
        host=mock.Mock(); host.model_storage_paths.return_value=[self.folder,self.folder/"containerd"]
        for free,ok in ((108<<30,False),(109<<30,True)):
            with self.subTest(free=free),mock.patch.object(up.shutil,"disk_usage",return_value=SimpleNamespace(free=free)), \
                    mock.patch.object(up.tempfile,"gettempdir",return_value=str(self.folder)):
                if ok:
                    up.check_vllm_download_space(client,self.settings,[image],[model])
                    up.check_vllm_load_space(host,self.settings,[image],[model])
                else:
                    with self.assertRaisesRegex(up.UpdateError,"109 GiB"):
                        up.check_vllm_download_space(client,self.settings,[image],[model])
                    with self.assertRaisesRegex(up.UpdateError,"109 GiB"):
                        up.check_vllm_load_space(host,self.settings,[image],[model])
        client.find_cached_target.return_value="cached"
        with mock.patch.object(up.shutil,"disk_usage",return_value=SimpleNamespace(free=53<<30)):
            up.check_vllm_download_space(client,self.settings,[image],[model])

    def test_install_and_rollback_each_get_the_extended_timeout(self):
        host=up.Host()
        with mock.patch.object(up.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(up.run_installer(self.settings,host),0)
        self.assertEqual(run.call_args.kwargs["timeout"],4*3600)
        with mock.patch.object(up.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout="",stderr="")) as run:
            host.load(self.folder/"image")
        self.assertEqual(run.call_args.kwargs["timeout"],4*3600)


class Handler(SimpleHTTPRequestHandler):
    agents = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        Handler.agents.append(self.headers.get("User-Agent", ""))
        super().do_GET()


@unittest.skipIf(repo_tool is None, "python-tuf not installed")
class UpdateChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo, self.keys = base / "repo", base / "keys"
        trusted = repo_tool.init(self.repo, self.keys, passphrase=PASSPHRASE)
        self.kit = base / "kit"
        (self.kit / "src" / "matrix_updater").mkdir(parents=True)
        (self.kit / "src" / "matrix_updater" / "trusted_root.json").write_bytes(trusted.read_bytes())
        self.set_installed("26.10.1-dev+4d28a33")
        handler = functools.partial(Handler, directory=str(self.repo))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        self.base = base
        Handler.agents = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def set_installed(self, label):
        (self.kit / "KIT.json").write_text(json.dumps({"label": label}))

    def release(self, version, min_from=None, images=(("vivesec-adapter", ADAPTER_ID), ("vivesec-graph", GRAPH_ID)),
                channel="stable", snapshot=False, models=()):
        out = self.base / ("release-" + version)
        (out / "images").mkdir(parents=True, exist_ok=True)
        kit_src = out / "kit-src"
        (kit_src / "src" / "scripts" / "spark").mkdir(parents=True, exist_ok=True)
        (kit_src / "src" / "scripts" / "spark" / "spark_install.py").write_text("# installer\n")
        (kit_src / "src" / "matrix_updater").mkdir(parents=True, exist_ok=True)
        (kit_src / "src" / "matrix_updater" / "trusted_root.json").write_bytes(
            (self.repo / "trusted_root.json").read_bytes())
        kit = {"label": version, "images": [
            {"name": name, "id": image_id} for name, image_id in images], "models": list(models)}
        if any(name == "vivesec-video" for name, _ in images):
            kit.update({"video_image": True, "video_image_bytes": 100})
        (kit_src / "KIT.json").write_text(json.dumps(kit))
        with tarfile.open(out / "matrix-kit.tgz", "w:gz") as archive:
            archive.add(kit_src / "KIT.json", "KIT.json")
            archive.add(kit_src / "src", "src")
        entries = []
        for name, image_id in images:
            (out / "images" / (name + ".tar.zst")).write_bytes(("%s %s %s\n" % (name, image_id, version)).encode() * 100)
            entries.append({"name": name, "id": image_id, "file": "images/%s.tar.zst" % name})
        (out / "release.json").write_text(json.dumps({
            "format": 1, "product": "matrix", "version": version, "label": version, "commit": "c" * 40,
            "min_from": min_from, "security": False, "notes": {"hu": "JavĂ­tĂˇsok", "en": "Fixes"},
            "compat": {"snapshot": snapshot, "reindex": False}, "kit": {"file": "matrix-kit.tgz"},
            "images": entries}))
        return repo_tool.publish(self.repo, self.keys, channel, out, PASSPHRASE)

    def settings(self, state="state", **values):
        values = {"MATRIX_UPDATE": "on", "MATRIX_UPDATE_URL": self.url, **values}
        return up.Settings(values, state_dir=self.base / state, share_dir=self.base / (state + "-share"),
                           kit_dir=self.kit, allow_http=True, root=self.base / "data",
                           ollama_dirs=(self.base / "ollama", self.base / "incoming"))

    def test_a_release_is_ready_only_once_its_models_are_on_the_box(self):
        manifest = b'{"config":{},"layers":[]}'
        pin = {"name": "bge-m3", "manifest": "registry.ollama.ai/library/bge-m3/latest",
               "sha256": hashlib.sha256(manifest).hexdigest(), "bytes": 5 << 30}
        self.release("26.11.1", models=[pin])
        settings = self.settings(MATRIX_OLLAMA="own")
        fetched = []

        def pending(_settings, kit):
            fetched.append(kit)
            raise up.DownloadPending("the models are still downloading")
        state = up.check(settings, has_image=lambda _: False, fetch_models=pending)
        self.assertEqual((state["status"], state["available"]["models"]), ("downloading", ["bge-m3"]))
        self.assertGreater(state["available"]["download_bytes"], 5 << 30)
        self.assertIsNone(state["error"])
        self.assertTrue(Path(fetched[0]).read_bytes().startswith(b"\x1f\x8b"))  # the downloaded new kit
        host = FakeHost({})
        self.assertIn("not ready", self.request(settings, host, action="install", version="26.11.1")["error"])
        self.assertEqual(host.installers, [])
        failing = up.check(settings, has_image=lambda _: False,
                           fetch_models=lambda *_: (_ for _ in ()).throw(up.UpdateError("HTTP 404")))
        self.assertEqual(failing["status"], "error")
        state = up.check(settings, has_image=lambda _: False, fetch_models=lambda *_: True)
        self.assertEqual(state["status"], "ready")
        self.assertNotIn("note", state)
        # The box holds them already, or shares the Dokumentum AI's Ollama: nothing to fetch.
        incoming = self.base / "incoming" / "manifests" / pin["manifest"]
        incoming.parent.mkdir(parents=True)
        incoming.write_bytes(manifest)
        refuse = lambda *_: self.fail("no model download expected")  # noqa: E731
        self.assertEqual(up.check(self.settings("s2", MATRIX_OLLAMA="own"), has_image=lambda _: False,
                                  fetch_models=refuse)["status"], "ready")
        self.assertEqual(up.check(self.settings("s3"), has_image=lambda _: False, fetch_models=refuse)["status"],
                         "ready")
        # An installed installer from before `models --kit`: the new one downloads them while it installs.
        self.assertFalse(up.fetch_release_models(settings, self.base / "release-26.11.1" / "matrix-kit.tgz"))

    def request(self, settings, host, **request):
        (settings.share_dir / "request.json").write_text(json.dumps(dict(request, by="admin")))
        return up.handle_request(settings, host)

    def test_an_approved_release_is_installed(self):
        self.release("26.11.1")
        settings = self.settings()
        host = FakeHost({"vivesec-adapter:latest": OLD_ADAPTER, "vivesec-graph:latest": OLD_GRAPH})
        self.assertEqual(up.check(settings, has_image=lambda _: False)["status"], "ready")
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.1"), state.get("error"))
        self.assertEqual(host.installers, ["26.11.1"])
        loaded = [c[3] for c in host.commands if c[:2] == ["docker", "load"]]
        self.assertEqual([any(name in path for path in loaded) for name in ("vivesec-adapter", "vivesec-graph")],
                         [True, True])
        self.assertEqual(json.loads((self.base / "kit.prev" / "KIT.json").read_text())["label"],
                         "26.10.1-dev+4d28a33")
        self.assertEqual(state["last"]["previous"]["images"]["vivesec-adapter"], OLD_ADAPTER)
        self.assertFalse((settings.share_dir / "request.json").exists())
        self.assertEqual(up.check(settings, has_image=lambda _: True)["status"], "current")

    def test_a_failing_install_brings_the_previous_version_back(self):
        self.release("26.11.1")
        settings = self.settings()
        host = FakeHost({"vivesec-adapter:latest": OLD_ADAPTER, "vivesec-graph:latest": OLD_GRAPH}, codes=[1, 0])
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "failed")
        self.assertEqual(host.installers, ["26.11.1", "26.10.1-dev+4d28a33"])
        self.assertEqual((host.images["vivesec-adapter:latest"], host.images["vivesec-graph:latest"]),
                         (OLD_ADAPTER, OLD_GRAPH))
        self.assertEqual(state["installed"], "26.10.1-dev+4d28a33")
        self.assertEqual(state["available"]["version"], "26.11.1")  # may be approved again

    def test_video_load_and_rollback_to_old_installer_keeps_unsnapshotted_data(self):
        video_id = "sha256:" + "c" * 64
        self.release("26.11.1", images=(("vivesec-video", video_id),), snapshot=True)
        settings = self.settings(MATRIX_INSTANCES="office")
        for folder in ("video", "instances/office/video", "adapter"):
            path = settings.root / folder
            path.mkdir(parents=True)
            (path / "state").write_text("before")
        old_video = "sha256:" + "e" * 64
        host = FakeHost({"vivesec-video:latest": old_video}, codes=[1, 0])

        def partial_install():
            host.images["vivesec-video:latest"] = video_id
            (settings.root / "video" / "state").write_text("requeued")
        host.on_install = partial_install
        self.assertEqual(up.check(settings, has_image=lambda _: False)["status"], "ready")
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "failed", state.get("error"))
        self.assertEqual(host.installers, ["26.11.1", "26.10.1-dev+4d28a33"])
        self.assertTrue(any(c[:2] == ["docker", "load"] for c in host.commands))
        self.assertEqual(host.images["vivesec-video:latest"], old_video)
        snapshot = Path(state["last"]["snapshot"])
        self.assertFalse((snapshot / "video").exists())
        self.assertFalse((snapshot / "instances" / "office" / "video").exists())
        self.assertEqual((settings.root / "video" / "state").read_text(), "requeued")
        self.assertEqual((settings.root / "instances" / "office" / "video" / "state").read_text(), "before")

    def test_video_disk_failure_precedes_snapshot_and_image_load(self):
        self.release("26.11.1", images=(("vivesec-video", ADAPTER_ID),), snapshot=True)
        settings = self.settings()
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        with mock.patch.object(up.shutil, "disk_usage", return_value=SimpleNamespace(free=0)):
            state = self.request(settings, host, action="install", version="26.11.1")
        self.assertIn("not enough Docker storage", state["error"])
        self.assertEqual((host.commands, host.installers), ([], []))
        self.assertEqual(up.installed_version(self.kit), "26.10.1-dev+4d28a33")

    def test_a_format_change_copies_the_data_and_a_rollback_can_restore_it(self):
        self.release("26.11.1", snapshot=True)
        data = self.base / "data" / "adapter"
        data.mkdir(parents=True)
        (data / "meta.json").write_text("before")
        settings = self.settings()
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertTrue(any(c[:2] == ["docker", "stop"] for c in host.commands))
        (data / "meta.json").write_text("after")
        state = self.request(settings, host, action="rollback", restore_data=True)
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertEqual((data / "meta.json").read_text(), "before")
        self.assertEqual(Path(state["last"]["replaced_data"], "adapter", "meta.json").read_text(), "after")
        self.assertEqual(state["installed"], "26.10.1-dev+4d28a33")

    def test_a_failing_install_after_a_data_copy_puts_the_data_back(self):
        self.release("26.11.1", snapshot=True)
        data = self.base / "data" / "adapter"
        data.mkdir(parents=True)
        (data / "meta.json").write_text("before")
        settings = self.settings()
        host = FakeHost({}, codes=[1, 0])
        host.on_install = lambda: (data / "meta.json").write_text("migrated")
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "failed")
        self.assertIn("data as before", state["error"])
        self.assertEqual((data / "meta.json").read_text(), "before")
        self.assertEqual(state["installed"], "26.10.1-dev+4d28a33")
        # Going back once more (the kit is the previous one already) runs the previous installer only.
        state = self.request(settings, host, action="rollback", restore_data=True)
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertEqual(host.installers, ["26.11.1", "26.10.1-dev+4d28a33", "26.10.1-dev+4d28a33"])

    def test_the_data_copy_and_its_restore_cover_every_instance(self):
        self.release("26.11.1", snapshot=True)
        data = self.base / "data"
        for folder in ("adapter", "company", "instances/office/adapter", "instances/office/rag"):
            (data / folder).mkdir(parents=True)
            (data / folder / "meta.json").write_text("before " + folder)
        for folder, name in (("secrets", "rag-api-key"), ("entitlements", "entitlements.json")):
            (data / "instances" / "office" / folder).mkdir()
            (data / "instances" / "office" / folder / name).write_text("kept")
        settings = self.settings(MATRIX_INSTANCES="office")
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertEqual(state["last"]["instances"], ["office"])
        stopped = [c[4] for c in host.commands if c[:2] == ["docker", "stop"]]
        started = [c[2] for c in host.commands if c[:2] == ["docker", "start"]]
        self.assertEqual(stopped[:2], ["vivesec-ui", "vivesec-ui-office"])
        self.assertIn("vivesec-adapter-office", stopped)
        self.assertIn("vivesec-rag-office", stopped)
        self.assertEqual(started, list(reversed(stopped)))
        copy = Path(state["last"]["snapshot"])
        self.assertEqual(sorted(p.relative_to(copy).as_posix() for p in copy.rglob("meta.json")),
                         ["adapter/meta.json", "company/meta.json", "instances/office/adapter/meta.json",
                          "instances/office/rag/meta.json"])
        self.assertFalse((copy / "instances" / "office" / "secrets").exists())
        for folder in ("adapter", "company", "instances/office/adapter", "instances/office/rag"):
            (data / folder / "meta.json").write_text("after")
        (data / "instances" / "office" / "entitlements" / "entitlements.json").write_text("granted since")
        state = self.request(settings, host, action="rollback", restore_data=True)
        self.assertEqual(state["status"], "current", state.get("error"))
        for folder in ("adapter", "company", "instances/office/adapter", "instances/office/rag"):
            self.assertEqual((data / folder / "meta.json").read_text(), "before " + folder)
        self.assertEqual((data / "instances" / "office" / "secrets" / "rag-api-key").read_text(), "kept")
        self.assertEqual((data / "instances" / "office" / "entitlements" / "entitlements.json").read_text(),
                         "granted since")
        replaced = Path(state["last"]["replaced_data"])
        self.assertEqual((replaced / "instances" / "office" / "rag" / "meta.json").read_text(), "after")
        self.assertEqual(host.installers, ["26.11.1", "26.10.1-dev+4d28a33"])

    def test_viveflow_s_data_is_copied_with_its_unit_stopped_and_comes_back(self):
        self.release("26.11.1", snapshot=True)
        chats = self.base / "data" / "superagent" / "data" / "sessions"
        chats.mkdir(parents=True)
        (chats / "1.json").write_text("before")
        settings = self.settings()
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "current", state.get("error"))
        steps = [c for c in host.commands if up.VIVEFLOW_UNIT in c or up.VIVEFLOW_CONTAINER in c or c[0] == "cp"]
        # The unit starts the container again within seconds: it must stop first and start last.
        self.assertEqual([c[:2] for c in steps], [["systemctl", "stop"], ["docker", "stop"], ["cp", "-a"], ["systemctl", "start"]])
        (chats / "1.json").write_text("after")
        host.commands.clear()
        self.request(settings, host, action="rollback", restore_data=True)
        self.assertEqual((chats / "1.json").read_text(), "before")
        self.assertEqual(host.commands[0], ["systemctl", "stop", up.VIVEFLOW_UNIT])

    def test_a_bad_instance_name_stops_the_install_before_anything_changes(self):
        self.release("26.11.1", snapshot=True)
        settings = self.settings(MATRIX_INSTANCES="office main")
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "ready")
        self.assertIn("MATRIX_INSTANCES", state["error"])
        self.assertEqual((host.commands, host.installers), ([], []))
        self.assertEqual(up.installed_version(self.kit), "26.10.1-dev+4d28a33")

    def test_a_broken_box_is_offered_only_a_fix(self):
        self.release("26.11.1")
        settings = self.settings()
        host = FakeHost({"vivesec-adapter:latest": OLD_ADAPTER, "vivesec-graph:latest": OLD_GRAPH}, codes=[1, 1])
        up.check(settings, has_image=lambda _: False)
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "broken")
        # Nothing newer than the release that failed: the state and its reason stay.
        state = up.check(settings, has_image=lambda _: False)
        self.assertEqual(state["status"], "broken")
        self.assertIn("did not start either", state["error"])
        self.server.shutdown()  # an unreachable channel does not hide it either
        self.server.server_close()
        self.assertEqual(up.check(settings, has_image=lambda _: False)["status"], "broken")
        self.server = ThreadingHTTPServer(("127.0.0.1", self.server.server_port),
                                          functools.partial(Handler, directory=str(self.repo)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        # A fix is offered and installs over the version that is in place.
        self.release("26.11.2")
        state = up.check(settings, has_image=lambda _: False)
        self.assertEqual((state["status"], state["available"]["version"]), ("ready", "26.11.2"))
        host.codes = [0]
        state = self.request(settings, host, action="install", version="26.11.2")
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.2"), state.get("error"))
        self.assertEqual(state["last"]["previous"]["label"], "26.10.1-dev+4d28a33")

    def test_an_interrupted_install_stays_visible(self):
        self.release("26.11.1")
        settings = self.settings()
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        state = up.read_state(settings)
        state.update({"status": "installing", "step": "install",
                      "last": {"version": "26.11.1", "previous": {"label": "26.10.1-dev+4d28a33", "images": {}}}})
        up.save_state(settings, state)
        state = up.check(settings, has_image=lambda _: False)
        self.assertEqual((state["status"], state["interrupted"]), ("failed", True))
        self.assertIn("interrupted while installing (install)", state["error"])
        self.assertEqual(up.check(settings, has_image=lambda _: False)["status"], "failed")
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertIn("roll back first", state["error"])
        self.assertEqual(host.installers, [])
        state = self.request(settings, host, action="rollback")
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertNotIn("interrupted", state)

    def test_every_instance_sees_the_state_and_may_ask(self):
        self.release("26.11.1")
        office = self.base / "data" / "instances" / "office" / "adapter"
        office.mkdir(parents=True)
        settings = self.settings(MATRIX_INSTANCES="office")
        self.assertEqual(up.check(settings, has_image=lambda _: False)["status"], "ready")
        for folder in (settings.share_dir, office / "updates"):
            shown = json.loads((folder / "state.json").read_text())
            self.assertEqual((shown["status"], shown["instances"]), ("ready", ["office"]))
            self.assertNotIn("files", shown["available"])
        # The Office AI's administrator installs: one release, every instance (one installer run).
        host = FakeHost({})
        (office / "updates" / "request.json").write_text(
            json.dumps({"action": "install", "version": "26.11.1", "by": "local:officeadmin"}))
        state = up.handle_request(settings, host)
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.1"), state.get("error"))
        self.assertEqual((state["request"]["instance"], state["request"]["by"]), ("office", "local:officeadmin"))
        self.assertEqual(host.installers, ["26.11.1"])
        self.assertFalse((office / "updates" / "request.json").exists())
        self.assertEqual(json.loads((office / "updates" / "state.json").read_text())["installed"], "26.11.1")
        # A configured instance without its data folder yet: the Matrix's folder only, nothing made up.
        lonely = self.settings("s2", MATRIX_INSTANCES="office sales")
        self.assertEqual([name for name, _ in lonely.share_dirs()], ["main", "office"])

    def test_two_requests_at_once_act_once(self):
        self.release("26.11.1")
        office = self.base / "data" / "instances" / "office" / "adapter" / "updates"
        office.mkdir(parents=True)
        settings = self.settings(MATRIX_INSTANCES="office")
        up.check(settings, has_image=lambda _: False)
        (office / "request.json").write_text(json.dumps({"action": "install", "version": "26.11.1", "by": "a"}))
        os.utime(office / "request.json", (1, 1))  # the older one
        (settings.share_dir / "request.json").write_text(json.dumps({"action": "rollback", "by": "b"}))
        host = FakeHost({})
        state = up.handle_request(settings, host)
        self.assertEqual((state["status"], state["request"]["instance"]), ("current", "office"), state.get("error"))
        self.assertEqual(host.installers, ["26.11.1"])
        self.assertFalse((settings.share_dir / "request.json").exists())  # dropped, not queued
        self.assertEqual(up.handle_request(settings, host)["installed"], "26.11.1")
        self.assertEqual(host.installers, ["26.11.1"])

    def test_a_request_written_while_installing_is_dropped(self):
        self.release("26.11.1")
        settings = self.settings()
        up.check(settings, has_image=lambda _: False)
        host = FakeHost({})
        host.on_install = lambda: (settings.share_dir / "request.json").write_text(
            json.dumps({"action": "rollback", "by": "admin"}))
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertEqual(state["status"], "current", state.get("error"))
        self.assertFalse((settings.share_dir / "request.json").exists())
        self.assertEqual(up.handle_request(settings, host)["installed"], "26.11.1")
        self.assertEqual(host.installers, ["26.11.1"])

    def test_request_fields_are_checked_before_they_are_kept(self):
        settings = self.settings()
        settings.share_dir.mkdir(parents=True)
        (settings.share_dir / "request.json").write_text(json.dumps(
            {"action": "x /tmp/p.so y", "version": "26.11.1 /etc", "by": "a b"}))
        state = up.handle_request(settings, FakeHost({}))
        self.assertEqual({k: state["request"][k] for k in ("action", "version", "by")},
                         {"action": None, "version": None, "by": None})
        self.assertFalse((settings.share_dir / "request.json").exists())

    def test_check_now_starts_the_timer_unit_and_installs_nothing(self):
        settings = self.settings()
        settings.share_dir.mkdir(parents=True)
        host = FakeHost({})
        state = self.request(settings, host, action="check")
        self.assertEqual(host.commands, [["systemctl", "start", "--no-block", up.CHECK_UNIT]])
        self.assertEqual((state["request"]["action"], state.get("error")), ("check", None))
        self.assertEqual(host.installers, [])
        self.assertFalse((settings.share_dir / "request.json").exists())
        host.codes = []
        host.run = lambda args, timeout=None: 1
        self.assertIn("could not start", self.request(settings, host, action="check")["error"])

    @unittest.skipUnless(os.name == "posix", "symlink handling of the box")
    def test_links_in_the_shared_folder_are_not_followed(self):
        settings = self.settings()
        victim = self.base / "victim"
        victim.write_text("keep")
        settings.share_dir.mkdir(parents=True)
        os.symlink(victim, settings.share_dir / "state.json")
        os.symlink(victim, settings.share_dir / "request.json")
        up.handle_request(settings, FakeHost({}))
        self.assertEqual(victim.read_text(), "keep")
        self.assertFalse((settings.share_dir / "state.json").is_symlink())
        self.assertFalse(os.path.lexists(settings.share_dir / "request.json"))

    def test_a_first_installation_from_a_stick_checks_the_kit_and_fetches_the_images(self):
        self.release("26.11.1")
        stick_kit = self.base / "release-26.11.1" / "matrix-kit.tgz"
        settings = up.Settings({"MATRIX_UPDATE": "on", "MATRIX_UPDATE_URL": self.url,
                                "MATRIX_UPDATE_CHANNEL": "stable"}, state_dir=self.base / "fresh",
                               share_dir=self.base / "fresh-share", kit_dir=self.base / "fresh-kit",
                               allow_http=True, root=self.base / "data")
        host = FakeHost({})
        state = up.bootstrap(settings, stick_kit, host)
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.1"), state.get("error"))
        self.assertEqual(host.installers, ["26.11.1"])
        self.assertEqual(len([c for c in host.commands if c[:2] == ["docker", "load"]]), 2)
        # The kit on the stick must be the signed one.
        tampered = self.base / "tampered.tgz"
        tampered.write_bytes(stick_kit.read_bytes()[:-8] + b"\0" * 8)
        with self.assertRaises(up.UpdateError):
            up.bootstrap(settings, tampered, FakeHost({}))

    def test_a_first_installation_works_with_the_containerd_image_store(self):
        self.release("26.11.1")
        stick_kit = self.base / "release-26.11.1" / "matrix-kit.tgz"
        settings = up.Settings({"MATRIX_UPDATE": "on", "MATRIX_UPDATE_URL": self.url,
                                "MATRIX_UPDATE_CHANNEL": "stable"}, state_dir=self.base / "fresh",
                               share_dir=self.base / "fresh-share", kit_dir=self.base / "fresh-kit",
                               allow_http=True, root=self.base / "data")
        host = FakeHost({}, containerd=True)
        state = up.bootstrap(settings, stick_kit, host)
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.1"), state.get("error"))
        self.assertIn("vivesec-adapter:id-" + "a" * 64, host.images)
        # Run again (as after a failed installer): the images loaded before are found by their tag.
        up.bootstrap(settings, stick_kit, host)
        self.assertEqual(len([c for c in host.commands if c[:2] == ["docker", "load"]]), 2)

    def offline_stick(self, version):
        """offline/ as pack_usb.py --offline writes it from the repository."""
        release = pack_usb.repo_release(self.repo, version)
        stick = self.base / ("offline-" + version)
        for path, name in pack_usb.offline_copies(release, None):
            (stick / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, stick / name)
        return release["kit"], stick / "offline"

    def test_an_offline_stick_installs_without_the_channel_and_is_checked_like_it(self):
        self.release("26.11.1")
        kit, offline = self.offline_stick("26.11.1")
        self.server.shutdown()  # no network: nothing may come from the channel
        settings = up.Settings({}, state_dir=self.base / "off", share_dir=self.base / "off-share",
                               kit_dir=self.base / "off-kit", root=self.base / "data")
        host = FakeHost({})
        state = up.bootstrap(settings, kit, host, offline)
        self.assertEqual((state["status"], state["installed"]), ("current", "26.11.1"), state.get("error"))
        self.assertEqual(len([c for c in host.commands if c[:2] == ["docker", "load"]]), 2)
        self.assertTrue(state["last"]["offline"])
        # The next online check starts its trust from the kit's root.
        self.assertEqual((self.base / "off" / "metadata" / "root.json").read_bytes(),
                         (self.repo / "trusted_root.json").read_bytes())
        image = next((offline / "images").iterdir())
        good = image.read_bytes()
        image.write_bytes(good[:-1] + b"X")
        with self.assertRaisesRegex(up.UpdateError, "missing or damaged"):
            up.bootstrap(settings, kit, FakeHost({}), offline)
        image.write_bytes(good)
        # Metadata signed by another key, or a release.json the metadata does not list, is refused.
        targets = json.loads((offline / "targets.json").read_text())
        forged = dict(targets, signed=dict(targets["signed"], version=99))
        (offline / "targets.json").write_text(json.dumps(forged))
        with self.assertRaisesRegex(up.UpdateError, "not signed by this kit's root"):
            up.bootstrap(settings, kit, FakeHost({}), offline)
        (offline / "targets.json").write_text(json.dumps(targets))
        release = json.loads((offline / "release.json").read_text())
        (offline / "release.json").write_text(json.dumps(dict(release, min_from=None, security=True)))
        with self.assertRaisesRegex(up.UpdateError, "not the signed release"):
            up.bootstrap(settings, kit, FakeHost({}), offline)

    def test_bad_requests_change_nothing(self):
        self.release("26.11.1")
        settings = self.settings()
        host = FakeHost({})
        up.check(settings, has_image=lambda _: False)
        for request in ({"action": "install", "version": "26.12.1"}, {"action": "install", "version": "x; rm"},
                        {"action": "format-disk"}):
            state = self.request(settings, host, **request)
            self.assertIn("UpdateError", state["error"])
        kit = up.read_state(settings)["available"]["files"]["kit"]
        Path(kit).write_bytes(b"changed after the download")
        state = self.request(settings, host, action="install", version="26.11.1")
        self.assertIn("changed on disk", state["error"])
        self.assertEqual((host.commands, host.installers), ([], []))

    def test_a_newer_release_is_downloaded_and_offered_but_not_installed(self):
        self.release("26.11.1")
        state = up.check(self.settings(), has_image=lambda image: image["id"] == ADAPTER_ID)
        self.assertEqual((state["status"], state["available"]["version"]), ("ready", "26.11.1"), state)
        files = state["available"]["files"]
        self.assertEqual(list(files["images"]), ["vivesec-graph"])  # the box has the adapter image already
        self.assertTrue(Path(files["kit"]).read_bytes().startswith(b"\x1f\x8b"))  # the kit tgz
        shared = json.loads((self.base / "state-share" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(shared["available"]["notes"]["hu"], "JavĂ­tĂˇsok")
        self.assertNotIn("files", shared["available"])
        self.assertTrue(any(" box=mx-" in agent and " v=26.10.1-dev+4d28a33 " in agent for agent in Handler.agents))

    def test_current_blocked_and_off(self):
        self.release("26.11.1", min_from="26.11.1")
        self.assertEqual(up.check(self.settings(), has_image=lambda _: False)["status"], "blocked")
        self.set_installed("26.11.1")
        self.assertEqual(up.check(self.settings("s2"), has_image=lambda _: False)["status"], "current")
        for values in ({"MATRIX_UPDATE": "yes"}, {"MATRIX_UPDATE_CHANNEL": "beta"}):
            self.assertEqual(up.check(self.settings("s3", **values))["status"], "off")
        plain = up.Settings({"MATRIX_UPDATE": "on", "MATRIX_UPDATE_URL": self.url}, state_dir=self.base / "s4",
                            share_dir=None, kit_dir=self.kit)
        self.assertFalse(plain.enabled)  # http:// is refused outside the tests

    def test_a_tampered_file_is_refused(self):
        out = self.release("26.11.1")
        stored = self.repo / "targets" / "kits" / ("%s.%s" % (out["kit"]["sha256"], out["kit"]["target"][5:]))
        stored.write_bytes(b"evil kit")
        state = up.check(self.settings(), has_image=lambda _: True)
        self.assertEqual(state["status"], "error")
        self.assertNotIn("files", state.get("available") or {})

    def test_expired_metadata_is_refused(self):
        self.release("26.11.1")
        days = dict(repo_tool.EXPIRY_DAYS)
        try:
            repo_tool.EXPIRY_DAYS["timestamp"] = -1
            repo_tool.refresh(self.repo, self.keys, PASSPHRASE)
        finally:
            repo_tool.EXPIRY_DAYS.update(days)
        state = up.check(self.settings(), has_image=lambda _: True)
        self.assertEqual(state["status"], "error")
        self.assertIn("Expired", state["error"])

    def test_publishing_rules(self):
        self.release("26.11.1")
        self.assertRaises(repo_tool.RepoError, self.release, "26.11.1")
        self.assertRaises(repo_tool.RepoError, self.release, "26.10.9")
        self.assertRaises(repo_tool.RepoError, self.release, "26.11.2.1")  # builds only on pilot/labor
        self.release("26.11.2.1", channel="labor")
        # An unchanged image is stored once, whichever release names it, even
        # though docker save wrote it again with other bytes.
        self.release("26.11.2", images=(("vivesec-adapter", ADAPTER_ID),))
        stored = list((self.repo / "targets" / "images").iterdir())
        self.assertEqual(len([p for p in stored if "vivesec-adapter" in p.name]), 1)
        self.assertIn("channel stable 26.11.2", repo_tool.status(self.repo))

    def test_keys_need_their_passphrase_and_development_keys_stay_on_labor(self):
        self.assertRaises(repo_tool.RepoError, repo_tool.refresh, self.repo, self.keys)
        self.assertRaises(repo_tool.RepoError, repo_tool.refresh, self.repo, self.keys, "x" * 20)
        self.assertIn("BEGIN ENCRYPTED PRIVATE KEY", (self.keys / "targets.pem").read_text())
        dev_repo, dev_keys = self.base / "dev-repo", self.base / "dev-keys"
        repo_tool.init(dev_repo, dev_keys)
        self.repo, self.keys = dev_repo, dev_keys
        self.assertRaises(repo_tool.RepoError, self.release, "26.11.1", channel="pilot")
        repo_tool.publish(dev_repo, dev_keys, "labor", self.base / "release-26.11.1")

    def test_a_quiet_repository_stays_valid_with_refresh(self):
        self.release("26.11.1")
        before = repo_tool.current(self.repo)[0].signed.version
        expires = repo_tool.refresh(self.repo, self.keys, PASSPHRASE)
        self.assertGreater(repo_tool.current(self.repo)[0].signed.version, before)
        self.assertGreater(expires, dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=13))
        self.assertEqual(up.check(self.settings(), has_image=lambda _: True)["status"], "ready")


class ImageStoreTest(unittest.TestCase):
    """A release names its images by config digest; Docker's containerd image store does not."""

    def image_file(self, tmp, image_id):
        path = Path(tmp) / "adapter.tar.zst"
        path.write_text("vivesec-adapter %s 26.11.1\n" % image_id)
        return path

    def test_the_load_output_names_the_loaded_images(self):
        ids = {"vivesec-adapter:release-1": "sha256:" + "m" * 64}
        output = "Loaded image: vivesec-adapter:release-1\nLoaded image ID: %s\nnoise\n" % ADAPTER_ID
        self.assertEqual(up.loaded_ids(output, ids.get), ["sha256:" + "m" * 64, ADAPTER_ID])
        self.assertEqual(up.loaded_ids("Loaded image: gone:1\n", ids.get), [])

    def test_the_containerd_store_finds_a_loaded_image_by_its_release_tag(self):
        image = {"name": "vivesec-adapter", "id": ADAPTER_ID}
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeHost({}, containerd=True)
            up.load_image(host, image, self.image_file(tmp, ADAPTER_ID))
        self.assertIsNone(host.image_id(ADAPTER_ID))
        self.assertTrue(up.image_on_box(host.image_id, image))
        self.assertEqual(up.release_tag(image), "vivesec-adapter:id-" + "a" * 64)

    def test_the_classic_store_still_needs_the_release_id(self):
        image = {"name": "vivesec-adapter", "id": ADAPTER_ID}
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeHost({})
            up.load_image(host, image, self.image_file(tmp, ADAPTER_ID))
            self.assertTrue(up.image_on_box(host.image_id, image))
            other = FakeHost({})
            with self.assertRaisesRegex(up.UpdateError, "did not load"):
                up.load_image(other, image, self.image_file(tmp, GRAPH_ID))
        self.assertFalse(up.image_on_box(other.image_id, image))


class VersionTest(unittest.TestCase):
    def test_order(self):
        keys = [up.version_key(v) for v in ("26.10.1-dev+abc", "26.10.1", "26.10.1.3", "26.10.2", "26.11.1")]
        self.assertEqual(keys, sorted(keys))
        self.assertIsNone(up.version_key("latest"))


class VideoUpdateTest(unittest.TestCase):
    def test_video_load_uses_signed_size_and_checks_each_store_filesystem(self):
        image = {"name": "vivesec-video", "id": ADAPTER_ID}
        kit = {"video_image": True, "video_image_bytes": 100,
               "images": [{"name": "vivesec-video", "id": ADAPTER_ID}]}
        host = SimpleNamespace(video_storage_paths=lambda: [Path("/docker"), Path("/layers")])
        needed = (1 << 30) + 200
        with mock.patch.object(up.shutil, "disk_usage",
                               side_effect=[SimpleNamespace(free=needed), SimpleNamespace(free=needed)]):
            up.check_video_load_space(host, kit, image)
        with mock.patch.object(up.shutil, "disk_usage",
                               side_effect=[SimpleNamespace(free=needed), SimpleNamespace(free=needed - 1)]):
            with self.assertRaisesRegex(up.UpdateError, "not enough Docker storage"):
                up.check_video_load_space(host, kit, image)
        for bad in (None, True, 0, "100"):
            with self.subTest(size=bad):
                with self.assertRaisesRegex(up.UpdateError, "valid video image size"):
                    up.check_video_load_space(host, dict(kit, video_image_bytes=bad), image)
        with self.assertRaisesRegex(up.UpdateError, "matching image id"):
            up.check_video_load_space(host, kit, dict(image, id=GRAPH_ID))

    def test_video_store_detection_fails_closed_for_containerd_remote_or_unknown_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "overlay2").mkdir()
            (root / "image" / "overlay2").mkdir(parents=True)
            info = {"DockerRootDir": str(root), "Driver": "overlay2", "DriverStatus": []}
            result = SimpleNamespace(stdout=json.dumps(info))
            with mock.patch.dict(os.environ, {"DOCKER_HOST": "unix:///var/run/docker.sock"}, clear=True), \
                    mock.patch.object(up.subprocess, "run", return_value=result):
                self.assertEqual(up.Host().video_storage_paths(),
                                 [root, root / "overlay2", root / "image" / "overlay2"])
                for bad in (dict(info, Driver="btrfs"),
                            dict(info, DriverStatus=[["driver-type", "io.containerd.snapshotter.v1"]]),
                            dict(info, DockerRootDir="relative")):
                    result.stdout = json.dumps(bad)
                    with self.assertRaisesRegex(up.UpdateError, "cannot determine"):
                        up.Host().video_storage_paths()
            with mock.patch.dict(os.environ, {"DOCKER_HOST": "tcp://example:2375"}, clear=True), \
                    mock.patch.object(up.subprocess, "run") as run:
                with self.assertRaisesRegex(up.UpdateError, "non-local"):
                    up.Host().video_storage_paths()
                run.assert_not_called()

    def test_video_is_never_an_entry_to_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp)
            for name in ("adapter", "video", "instances/office/adapter", "instances/office/video"):
                (copy / name).mkdir(parents=True)
            self.assertEqual({p.as_posix() for p in up.snapshot_entries(copy)},
                             {"adapter", "instances/office/adapter"})

    def test_video_download_checks_signed_length_and_skips_cached_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = up.Settings({}, state_dir=tmp)
            info = SimpleNamespace(length=5 << 30)
            updater = SimpleNamespace(get_targetinfo=lambda _: info, find_cached_target=lambda _: None)
            images = [{"name": "vivesec-video", "target": "images/video"}]
            with mock.patch.object(up.shutil, "disk_usage", return_value=SimpleNamespace(free=11 << 30)):
                up.check_video_download_space(updater, settings, images)
            with mock.patch.object(up.shutil, "disk_usage", return_value=SimpleNamespace(free=1)):
                with self.assertRaisesRegex(up.UpdateError, "not enough disk"):
                    up.check_video_download_space(updater, settings, images)
                updater.find_cached_target = lambda _: "cached"
                up.check_video_download_space(updater, settings, images)
                up.check_video_download_space(updater, settings, [])


class CommandLineTest(unittest.TestCase):
    def test_the_kit_may_come_before_or_after_the_options(self):
        from unittest import mock
        for argv in (["bootstrap", "--log", "L.log", "kit.tgz"], ["bootstrap", "kit.tgz", "--log", "L.log"],
                     ["bootstrap", "--offline", "D", "kit.tgz", "--log", "L.log"]):
            with mock.patch.object(up.Settings, "load", side_effect=SystemExit("parsed")):
                with self.assertRaises(SystemExit, msg=argv) as raised:
                    up.main(argv)
            self.assertEqual(raised.exception.code, "parsed", argv)


class InstanceTest(unittest.TestCase):
    def test_instance_names_are_read_as_the_installer_reads_them(self):
        self.assertEqual(up.instance_names(" office, lab2  hr "), ["office", "lab2", "hr"])
        self.assertEqual(up.instance_names(""), [])
        for raw in ("main", "office office", "Office", "o", "office,../x"):
            with self.assertRaises(up.UpdateError, msg=raw):
                up.instance_names(raw)

    def test_a_data_copy_with_a_foreign_folder_is_not_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy"
            (copy / "instances" / "prev" / "adapter").mkdir(parents=True)
            with self.assertRaises(up.UpdateError):
                up.snapshot_entries(copy)


class ConnectInTurnTest(unittest.TestCase):
    INFOS = [(10, 1, 6, "", "v6a"), (10, 1, 6, "", "v6b"), (2, 1, 6, "", "v4a")]

    def connect_with(self, answering):
        tried = []

        def connect(info, limit):
            tried.append((info[4], limit))
            if info[4] not in answering:
                raise TimeoutError("no route")
            return info[4]
        return tried, connect

    def test_a_dead_ipv6_route_costs_one_short_attempt(self):
        tried, connect = self.connect_with({"v4a"})
        self.assertEqual(up.connect_in_turn(self.INFOS, 30, connect), "v4a")
        self.assertEqual(tried, [("v6a", up.FALLBACK_CONNECT_SECONDS), ("v4a", up.FALLBACK_CONNECT_SECONDS)])

    def test_the_last_address_gets_the_whole_timeout(self):
        tried, connect = self.connect_with(set())
        with self.assertRaises(TimeoutError):
            up.connect_in_turn(self.INFOS, 30, connect)
        self.assertEqual([limit for _, limit in tried], [up.FALLBACK_CONNECT_SECONDS] * 2 + [30])
        self.assertEqual([name for name, _ in tried], ["v6a", "v4a", "v6b"])


if __name__ == "__main__":
    unittest.main()
