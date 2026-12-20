import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pack_usb as pu
import spark_install as si

IMAGE = "sha256:" + "d" * 64
CONF = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\nMATRIX_UPDATE=on\n" \
       "MATRIX_UPDATE_URL=https://updates.example/matrix\nMATRIX_UPDATE_CHANNEL=pilot\n"


def ollama(root, name, layers):
    (root / "blobs").mkdir(parents=True, exist_ok=True)
    entries = []
    for content in layers:
        digest = hashlib.sha256(content).hexdigest()
        (root / "blobs" / ("sha256-" + digest)).write_bytes(content)
        entries.append({"digest": "sha256:" + digest, "size": len(content)})
    manifest = root / "manifests" / si.model_manifest(name)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"config": entries[0], "layers": entries[1:]}))


def kit(path, info):
    with tarfile.open(path, "w:gz") as archive:
        data = json.dumps(info).encode()
        member = tarfile.TarInfo("KIT.json")
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))


class UsbKitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.models = self.tmp / "ollama"
        ollama(self.models, "bge-m3", [b"config", b"weights" * 100])
        self.pin = si.model_pin(self.models, "bge-m3")
        self.kit = self.tmp / "matrix-kit.tgz"
        kit(self.kit, {"label": "26.12.1.1", "images": [{"name": "vivesec-rag", "id": IMAGE}],
                       "models": [self.pin]})
        self.conf = self.tmp / "matrix.conf"
        self.conf.write_text(CONF)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def pack(self, *extra):
        with mock.patch("builtins.print"):
            return pu.main(["--kit", str(self.kit), "--conf", str(self.conf)] + list(extra))

    def test_a_zip_without_models_has_them_downloaded_onto_the_stick(self):
        self.pack("--out", str(self.tmp / "usb.zip"))
        with zipfile.ZipFile(self.tmp / "usb.zip") as archive:
            names = set(archive.namelist())
            readme = archive.read("matrix-usb-26.12.1.1/README.txt").decode()
            scripts = {name: archive.read("matrix-usb-26.12.1.1/" + name) for name in pu.STICK_SCRIPTS}
        self.assertEqual([name for name, data in scripts.items() if not name.endswith(".docx") and b"\r" in data], [])
        self.assertEqual(names, {"matrix-usb-26.12.1.1/" + name for name in pu.STICK_SCRIPTS + (
            "matrix.conf", "README.txt", "matrix-kit-26.12.1.1.tgz")})
        self.assertIn("bge-m3", readme)
        self.assertIn("python usb_models.py", readme)
        self.assertIn("online", readme)

    def test_models_go_on_the_stick_checked(self):
        self.pack("--models", str(self.models), "--out", str(self.tmp / "full.zip"))
        with zipfile.ZipFile(self.tmp / "full.zip") as archive:
            names = archive.namelist()
        self.assertIn("matrix-usb-26.12.1.1/matrix-models/manifests/" + self.pin["manifest"], names)
        stick = self.tmp / "stick"
        self.pack("--models", str(self.models), "--out", str(stick))
        self.assertTrue(si.model_in_place(stick / "matrix-models", self.pin))
        self.assertTrue((stick / "matrix-kit-26.12.1.1.tgz").is_file())
        blob = max((self.models / "blobs").iterdir(), key=lambda p: p.stat().st_size)
        blob.write_bytes(b"X" * blob.stat().st_size)
        self.assertRaises(SystemExit, self.pack, "--models", str(self.models), "--out", str(self.tmp / "bad.zip"))

    def test_the_instances_matrix_conf_names_go_on_the_stick(self):
        here = Path(pu.__file__).resolve().parent / "usb" / "standalone"
        self.conf.write_text((here / "matrix.conf").read_text(encoding="utf-8")
                             .replace("https://CHANNEL-URL", "https://updates.example/m"), encoding="utf-8")
        office = str(here / "instances" / "office.conf")
        self.assertRaises(SystemExit, self.pack, "--out", str(self.tmp / "x.zip"))  # names office, which is missing
        self.pack("--instance", office, "--out", str(self.tmp / "paired.zip"))
        with zipfile.ZipFile(self.tmp / "paired.zip") as archive:
            self.assertIn("matrix-usb-26.12.1.1/instances/office.conf", archive.namelist())
        self.conf.write_text(CONF)
        self.assertRaises(SystemExit, self.pack, "--instance", office, "--out", str(self.tmp / "y.zip"))

    def test_refused(self):
        build = self.tmp / "build.tgz"
        kit(build, {"label": "26.12.1-dev+abc"})
        with mock.patch("builtins.print"):
            self.assertRaises(SystemExit, pu.main, ["--kit", str(build), "--conf", str(self.conf),
                                                    "--out", str(self.tmp / "x.zip")])
        for text in (CONF.replace("updates.example/matrix", "CHANNEL-URL"), CONF.replace("MATRIX_UPDATE=on", ""),
                     CONF + "MATRIX_MODEL_SOURCE=off\n", "MATRIX_VAULT=maybe\n"):
            self.conf.write_text(text)
            self.assertRaises(SystemExit, self.pack, "--out", str(self.tmp / "x.zip"))
        self.conf.write_text(CONF)
        stick = self.tmp / "stick"
        stick.mkdir()
        (stick / "matrix-kit-26.11.1.1.tgz").write_bytes(b"old")
        self.assertRaises(SystemExit, self.pack, "--out", str(stick))
        # Online and offline options do not mix; an offline stick cannot download from the registry.
        self.assertRaises(SystemExit, self.pack, "--repo", str(self.tmp), "--out", str(self.tmp / "x.zip"))
        self.assertRaises(SystemExit, pu.check_conf, CONF.replace("MATRIX_UPDATE=on", ""), [self.pin], False, True)
        pu.check_conf(CONF.replace("MATRIX_UPDATE=on", "") + "MATRIX_MODEL_SOURCE=http://10.0.0.5/mm\n",
                      [self.pin], False, True)


if __name__ == "__main__":
    unittest.main()
