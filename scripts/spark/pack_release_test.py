import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pack_release as pr
import spark_install as si

IMAGE = "sha256:" + "d" * 64


class ReleaseKitTest(unittest.TestCase):
    def test_the_release_kit_lists_its_images_and_carries_the_release_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "kit"
            (kit / "src" / "scripts" / "spark").mkdir(parents=True)
            (kit / "src" / "scripts" / "spark" / "spark_install.py").write_text("# installer\n")
            (kit / "ui-output.tgz").write_bytes(b"ui")
            (kit / "src" / "video_service").mkdir()
            (kit / "src" / "video_service" / "Dockerfile").write_text("source")
            (kit / "KIT.json").write_text(json.dumps({"format": 1, "label": "26.11.1-dev+abc",
                                                      "version": "26.11.1", "commit": "c" * 40}))
            pin = {"name": "bge-m3", "manifest": si.model_manifest("bge-m3"), "sha256": "a" * 64, "bytes": 5}
            pr.release_kit(kit, Path(tmp) / "out.tgz", "26.11.1.2", {"vivesec-graph": IMAGE}, [pin], "bge-m3")
            with tarfile.open(Path(tmp) / "out.tgz") as archive:
                names = archive.getnames()
                info = json.load(archive.extractfile("KIT.json"))
        self.assertNotIn("ui-output.tgz", names)
        self.assertIn("src/scripts/spark/spark_install.py", info["files"])
        self.assertEqual((info["label"], info["build_label"]), ("26.11.1.2", "26.11.1-dev+abc"))
        self.assertEqual(si.kit_images(info), {"vivesec-graph": IMAGE})
        self.assertEqual(si.kit_models(info), [pin])
        self.assertEqual(info["generation_model"], "bge-m3")
        self.assertIs(info["video_image"], False)
        self.assertNotIn("src/video_service/Dockerfile", names)

    def test_video_image_is_explicit_in_release_kit_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "kit"
            kit.mkdir()
            (kit / "KIT.json").write_text(json.dumps({"format": 1, "version": "26.11.1"}))
            for included in (False, True):
                images = {"vivesec-adapter": IMAGE}
                if included:
                    images["vivesec-video"] = IMAGE
                dest = Path(tmp) / ("with.tgz" if included else "without.tgz")
                info = pr.release_kit(kit, dest, "26.11.1.1", images,
                                      video_bytes=123 if included else None)
                self.assertIs(info["video_image"], included)
                self.assertEqual(info.get("video_image_bytes"), 123 if included else None)
                self.assertEqual("vivesec-video" in si.kit_images(info), included)
                with tarfile.open(dest) as archive:
                    self.assertIs(json.load(archive.extractfile("KIT.json"))["video_image"], included)
            with self.assertRaisesRegex(SystemExit, "positive inspected size"):
                pr.release_kit(kit, Path(tmp) / "bad.tgz", "26.11.1.1",
                               {"vivesec-video": IMAGE})

    def test_optional_video_tags_the_prebuilt_latest_without_building_it(self):
        auth = SimpleNamespace(settings=lambda: {}, build=lambda *_: "auth:built")
        with mock.patch.dict("sys.modules", {"auth_deploy": auth}), \
                mock.patch.object(si, "phase_images"), mock.patch.object(si, "build_graph_image", return_value="graph"), \
                mock.patch.object(si, "build_render_image", return_value="render"), \
                mock.patch.object(si, "run") as run:
            without = pr.build_images("kit", "src", {}, video_image=False)
            self.assertNotIn(pr.VIDEO_IMAGE, without)
            run.reset_mock()
            with_video = pr.build_images("kit", "src", {}, video_image=True)
            self.assertIn(pr.VIDEO_IMAGE, with_video)
            run.assert_any_call("docker", "tag", "vivesec-video:latest", with_video["vivesec-video"])
            self.assertFalse(any(call.args[:2] == ("docker", "build") for call in run.call_args_list))

    def test_viveflow_goes_in_by_name_and_only_as_the_installer_runs_it(self):
        auth = SimpleNamespace(settings=lambda: {}, build=lambda *_: "auth:built")
        with mock.patch.dict("sys.modules", {"auth_deploy": auth}), \
                mock.patch.object(si, "phase_images"), mock.patch.object(si, "build_graph_image", return_value="graph"), \
                mock.patch.object(si, "build_render_image", return_value="render"), \
                mock.patch.object(si, "run") as run:
            self.assertNotIn("vivesec-superagent", pr.build_images("kit", "src", {}))
            tagged = pr.build_images("kit", "src", {}, viveflow_image="viveflow:1.3.20")
            self.assertRegex(tagged["vivesec-superagent"], r"^vivesec-superagent:release-")
            run.assert_any_call("docker", "tag", "viveflow:1.3.20", tagged["vivesec-superagent"])
        with mock.patch.object(pr, "check_video_space") as space:
            for found, fits in (("arm64 1000:3000", True), ("amd64 1000:3000", False), ("arm64 ", False), ("", False)):
                result = SimpleNamespace(returncode=0 if found else 1, stdout=found + "\n")
                with mock.patch.object(si, "run", return_value=result):
                    if fits:
                        pr.check_viveflow_image("out", "viveflow:1.3.20")
                    else:
                        self.assertRaises(SystemExit, pr.check_viveflow_image, "out", "viveflow:1.3.20")
            space.assert_called_once_with("out", "viveflow:1.3.20")

    def test_video_space_checks_image_and_output_filesystem(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = SimpleNamespace(returncode=0, stdout=str(5 << 30))
            with mock.patch.object(si, "run", return_value=result) as run, \
                    mock.patch.object(pr.shutil, "disk_usage", return_value=SimpleNamespace(free=6 << 30)):
                pr.check_video_space(Path(tmp) / "new")
                run.assert_called_once_with("docker", "image", "inspect", "-f", "{{.Size}}",
                                            "vivesec-video:latest", check=False)
            with mock.patch.object(si, "run", return_value=result), \
                    mock.patch.object(pr.shutil, "disk_usage", return_value=SimpleNamespace(free=(6 << 30) - 1)):
                with self.assertRaisesRegex(SystemExit, "not enough disk"):
                    pr.check_video_space(tmp)
            with mock.patch.object(si, "run", return_value=SimpleNamespace(returncode=1, stdout="")):
                with self.assertRaisesRegex(SystemExit, "prebuilt"):
                    pr.check_video_space(tmp)

    def test_release_switch_controls_space_check_and_image_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "wheels").mkdir()
            trusted = root / "src" / "matrix_updater" / "trusted_root.json"
            trusted.parent.mkdir(parents=True)
            trusted.write_text("{}")
            kit = {"version": "26.11.1", "label": "26.11.1-dev+abc"}
            conf = {"MATRIX_GEN_MODEL": "model"}
            with mock.patch.object(si, "KIT", root), mock.patch.object(si, "SRC", root / "src"), \
                    mock.patch.object(si, "kit_info", return_value=kit), \
                    mock.patch.object(si, "kit_images", return_value={}), \
                    mock.patch.object(si, "load_settings", return_value=conf), \
                    mock.patch.object(pr, "model_pins", return_value=[]), \
                    mock.patch.object(pr, "public_images", return_value={"vivesec-ollama": "ollama"}), \
                    mock.patch.object(pr, "check_video_space") as space, \
                    mock.patch.object(pr, "build_images", return_value={}) as build, \
                    mock.patch.object(pr, "release_kit"), \
                    mock.patch.object(pr, "release_json", return_value={}), mock.patch.object(si, "log"):
                base = ["--version", "26.11.1.1", "--notes-en", "notes"]
                pr.main(base + ["--out", str(root / "without")])
                space.assert_not_called()
                self.assertIs(build.call_args.kwargs["video_image"], False)
                pr.main(base + ["--out", str(root / "with"), "--video-image"])
                space.assert_called_once_with(root / "with")
                self.assertIs(build.call_args.kwargs["video_image"], True)
                # This configuration packs Ollama: ViveFlow would never start on such a box.
                with self.assertRaisesRegex(SystemExit, "needs a vLLM release"):
                    pr.main(base + ["--out", str(root / "viveflow"), "--viveflow-image", "viveflow:1.3.20"])

    def test_the_ollama_image_is_the_build_sparks_and_must_run_its_model(self):
        conf, _ = si.settings("", env={})
        self.assertEqual(pr.public_images(conf)["vivesec-ollama"], "ollama/ollama:0.40.18")
        conf, _ = si.settings("MATRIX_GEN_MODEL=qwen4:35b-a3b\n", env={})
        self.assertEqual(pr.public_images(conf)["vivesec-ollama"], "ollama/ollama:0.40.21")
        conf, _ = si.settings("MATRIX_GEN_MODEL=qwen4:35b-a3b\nMATRIX_OLLAMA_IMAGE=ollama/ollama:0.40.18\n", env={})
        self.assertRaises(SystemExit, pr.public_images, conf)

    def test_versions(self):
        dev = {"version": "26.11.1", "label": "26.11.1-dev+abc"}
        pr.check_version("26.11.1.2", dev)
        for version in ("26.11.1", "26.12.1.1", "latest"):  # a release needs the release tag
            self.assertRaises(SystemExit, pr.check_version, version, dev)
        pr.check_version("26.11.1", {"version": "26.11.1", "label": "26.11.1"})


class UnsupportedVllmReleaseTest(unittest.TestCase):
    def test_vllm_request_does_not_silently_create_an_ollama_release(self):
        pr.check_model_server_request({}, None)
        pin = "vllm/vllm-openai@sha256:" + "a" * 64
        with self.assertRaisesRegex(SystemExit, "@sha256"):
            pr.check_model_server_request({"MATRIX_VLLM_IMAGE": "vllm/vllm-openai:nightly"}, "26.12.1")
        with self.assertRaisesRegex(SystemExit, "--min-from"):
            pr.check_model_server_request({"MATRIX_VLLM_IMAGE": pin}, None)
        self.assertTrue(pr.check_model_server_request({"MATRIX_VLLM_IMAGE": pin}, "26.12.1"))
        images = pr.public_images({"MATRIX_VLLM_IMAGE": pin})
        self.assertEqual(images["vivesec-vllm"], pin)
        self.assertNotIn("vivesec-ollama", images)


if __name__ == "__main__":
    unittest.main()
