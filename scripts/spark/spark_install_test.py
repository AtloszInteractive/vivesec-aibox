import hashlib
import json
import os
import subprocess
import tempfile
import threading
import socket
import sys
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock

import firewall_lan
import spark_install as si
import video_proxy


class FilesTest(unittest.TestCase):
    """Some folders are written by containers too: the installer must not write through their links."""

    @unittest.skipUnless(os.name == "posix", "symlink handling of the box")
    def test_a_link_is_replaced_not_written_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp, "victim")
            victim.write_text("keep")
            for name in ("acl-rules.json", "tunnel.key"):
                os.symlink(victim, Path(tmp, name))
            si.write_file(Path(tmp, "acl-rules.json"), "{}\n", 0o600)
            si.ensure_key(Path(tmp, "tunnel.key"))
            self.assertEqual(victim.read_text(), "keep")
            self.assertFalse(Path(tmp, "tunnel.key").is_symlink())
            self.assertEqual(len(Path(tmp, "tunnel.key").read_text().strip()), 64)

    def test_a_short_key_is_replaced_and_a_good_one_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp, "k")
            key.write_text("short")
            si.ensure_key(key)
            first = key.read_text()
            self.assertEqual(len(first.strip()), 64)
            si.ensure_key(key)
            self.assertEqual(key.read_text(), first)


class LicenseWarningTest(unittest.TestCase):
    def test_not_checked_missing_libraries_and_distinct_probe_failures(self):
        conf = {"MATRIX_LICENSE": "required"}
        before = list(sys.path)
        library = mock.Mock()
        library.__str__ = mock.Mock(return_value="isolated-library")
        library.is_dir.return_value = False
        with mock.patch.object(si, "UPDATER_LIB", library), mock.patch.object(si, "run") as probe, \
             mock.patch.object(si, "log") as log:
            si.license_warning(conf)
            probe.assert_not_called()
            self.assertIn("not checked yet", log.call_args.args[0])
            library.is_dir.return_value = True
            for stdout, code, expected in (("valid", 0, None), ("grace", 0, None),
                                            ("expired", 0, "no usable licence"),
                                            ("", 1, "could not be checked")):
                log.reset_mock()
                probe.return_value = SimpleNamespace(stdout=stdout, returncode=code)
                si.license_warning(conf)
                if expected:
                    self.assertIn(expected, log.call_args.args[0])
                else:
                    log.assert_not_called()
                self.assertIn("-S", probe.call_args.args)
                self.assertEqual(probe.call_args.kwargs["env"]["PYTHONPATH"], "isolated-library")
        self.assertEqual(sys.path, before)

    def test_real_probe_checks_signed_licence_with_isolated_python(self):
        try:
            import base64
            import hashlib
            import cryptography
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest("cryptography not installed")
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            key = Ed25519PrivateKey.generate()
            raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            kid = hashlib.sha256(raw).hexdigest()[:16]
            keys = base / "keys.json"
            keys.write_text(json.dumps({"keys": {kid: base64.b64encode(raw).decode()}}))
            body = {"format": "license/1", "expires": "2999-12-01", "products": {"vivesec-aibox": {}}}
            canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            body["signature"] = {"alg": "Ed25519", "kid": kid,
                                 "sig": base64.b64encode(key.sign(canonical)).decode()}
            license_file = base / "license.json"
            license_file.write_text(json.dumps(body))
            library = Path(cryptography.__file__).resolve().parent.parent
            before = list(sys.path)
            with mock.patch.object(si, "UPDATER_LIB", library), mock.patch.object(si, "LICENSE_KEYS", keys), \
                 mock.patch.object(si, "LICENSE_FILE", license_file), mock.patch.object(si, "ROOT", base), \
                 mock.patch.object(si, "log") as log:
                si.license_warning({"MATRIX_LICENSE": "required"})
                log.assert_not_called()
                body["expires"] = "2998-12-01"
                license_file.write_text(json.dumps(body))
                si.license_warning({"MATRIX_LICENSE": "required"})
                self.assertIn("no usable licence", log.call_args.args[0])
            self.assertEqual(sys.path, before)


class SettingsTest(unittest.TestCase):
    def test_product_license_mode(self):
        self.assertEqual(si.settings(env={})[0]["MATRIX_LICENSE"], "off")
        self.assertEqual(si.settings("MATRIX_LICENSE=required", env={})[0]["MATRIX_LICENSE"], "required")
        with self.assertRaises(si.InstallError):
            si.settings("MATRIX_LICENSE=typo", env={})

    def test_video_settings_are_validated(self):
        conf, _ = si.settings("", env={})
        self.assertEqual((conf["MATRIX_VIDEO"], conf["MATRIX_VIDEO_PORT"], conf["MATRIX_VIDEO_THREADS"]),
                         ("off", 8087, 10))
        conf, _ = si.settings("MATRIX_VIDEO=main\nMATRIX_VIDEO_THREADS=12\n"
                              "ADAPTER_VIDEO_MAX_BYTES=209715200\nADAPTER_VIDEO_MAX_SECONDS=600\n", env={})
        self.assertEqual((conf["MATRIX_VIDEO"], conf["MATRIX_VIDEO_THREADS"]), ("main", 12))
        for text in ("MATRIX_VIDEO=unknown", "MATRIX_VIDEO_THREADS=0", "MATRIX_VIDEO_THREADS=257",
                     "MATRIX_VIDEO_PORT=8088", "ADAPTER_VIDEO=on", "ADAPTER_VIDEO_URL=http://localhost",
                     "ADAPTER_VIDEO_KEY_FILE=/tmp/key", "ADAPTER_VIDEO_DIR=/tmp/video",
                     "ADAPTER_VIDEO_TRANSCRIPT=yes", "ADAPTER_VIDEO_LANGUAGE=xx",
                     "ADAPTER_VIDEO_MAX_BYTES=0", "ADAPTER_VIDEO_MAX_BYTES=1099511627777",
                     "ADAPTER_VIDEO_MAX_SECONDS=86401"):
            with self.subTest(text=text):
                self.assertRaises(si.InstallError, si.settings, text, {})

    def test_video_instance_settings_do_not_override_installer_wiring(self):
        base = "MATRIX_RAG_PORT=8190\nMATRIX_ADAPTER_PORT=8188\nMATRIX_UI_PORT=8180\n"
        conf, _ = si.settings("MATRIX_INSTANCES=office\nMATRIX_VIDEO=office\n", env={},
                              read_instance=lambda _: base + "ADAPTER_VIDEO_LANGUAGE=hu\n")
        self.assertEqual(conf["MATRIX_VIDEO"], "office")
        for line in ("ADAPTER_VIDEO=on", "ADAPTER_VIDEO_URL=http://localhost",
                     "ADAPTER_VIDEO_KEY_FILE=/tmp/key", "ADAPTER_VIDEO_DIR=/tmp/video",
                     "ADAPTER_VIDEO_MAX_SECONDS=0"):
            with self.subTest(line=line):
                self.assertRaises(si.InstallError, si.settings, "MATRIX_INSTANCES=office\n", {},
                                  lambda _: base + line + "\n")

    def test_defaults_are_safe(self):
        conf, warnings = si.settings("", env={})
        self.assertEqual((conf["MATRIX_TUNNEL_PKI"], conf["MATRIX_TUNNEL_FIREWALL"]), ("off", "off"))
        self.assertEqual((conf["MATRIX_ADAPTER_PORT"], conf["MATRIX_TUNNEL_PORT"]), (8088, 7476))
        self.assertFalse(conf["MATRIX_ACCEPT_EMBED_CHANGE"])
        self.assertEqual(warnings, [])

    def test_file_then_environment(self):
        text = "# comment\nMATRIX_TUNNEL_PKI=files\nMATRIX_GEN_MODEL='qwen3.6:35b'  # inline\n"
        conf, _ = si.settings(text, env={"MATRIX_TUNNEL_PKI": "partner-dev", "OTHER": "x"})
        self.assertEqual((conf["MATRIX_TUNNEL_PKI"], conf["MATRIX_GEN_MODEL"]), ("partner-dev", "qwen3.6:35b"))

    def test_unknown_modes_fall_back_to_off(self):
        conf, warnings = si.settings("MATRIX_TUNNEL_PKI=partner\nMATRIX_TUNNEL_FIREWALL=open\n", env={})
        self.assertEqual((conf["MATRIX_TUNNEL_PKI"], conf["MATRIX_TUNNEL_FIREWALL"]), ("off", "off"))
        self.assertEqual(len(warnings), 2)

    def test_the_other_products_ports_and_bad_values_are_refused(self):
        for text in ("MATRIX_TUNNEL_PORT=443", "MATRIX_UI_PORT=8443", "MATRIX_RAG_PORT=11434",
                     "MATRIX_ADAPTER_PORT=80", "MATRIX_UI_PORT=8088", "MATRIX_UI_PORT=x",
                     "MATRIX_OLLAMA_URL=http://10.0.0.5:11434", "MATRIX_NUM_CTX=big", "not a line"):
            self.assertRaises(si.InstallError, si.settings, text, {})

    def test_updates_are_off_unless_an_https_channel_is_given(self):
        conf, _ = si.settings("", env={})
        self.assertEqual((conf["MATRIX_UPDATE"], conf["MATRIX_UPDATE_CHANNEL"]), ("off", "stable"))
        for text in ("MATRIX_UPDATE=on", "MATRIX_UPDATE=on\nMATRIX_UPDATE_URL=http://updates.example/matrix"):
            self.assertRaises(si.InstallError, si.settings, text, {})
        conf, warnings = si.settings("MATRIX_UPDATE=on\nMATRIX_UPDATE_CHANNEL=beta\n", env={})
        self.assertEqual((conf["MATRIX_UPDATE"], len(warnings)), ("off", 1))
        conf, _ = si.settings("MATRIX_UPDATE=on\nMATRIX_UPDATE_URL=https://updates.example/matrix/\n", env={})
        self.assertEqual(conf["MATRIX_UPDATE_URL"], "https://updates.example/matrix")
        units = si.updater_units(conf)
        self.assertIn("PathExists=/var/lib/vivesec-matrix/adapter/updates/request.json",
                      units["vivesec-matrix-updater-request.path"])
        office = si.settings("MATRIX_INSTANCES=office\n", env={}, read_instance={"office": OFFICE}.get)[0]
        self.assertIn("PathExists=/var/lib/vivesec-matrix/adapter/updates/request.json\n"
                      "PathExists=/var/lib/vivesec-matrix/instances/office/adapter/updates/request.json\n",
                      si.updater_units(office)["vivesec-matrix-updater-request.path"])
        self.assertIn("Environment=PYTHONPATH=/opt/vivesec-matrix/updater/lib",
                      units["vivesec-matrix-updater-check.service"])
        self.assertIn("/usr/bin/python3 -S ", units["vivesec-matrix-updater-request.service"])

    def test_virus_definition_requests_are_watched_whatever_the_updater(self):
        conf, _ = si.settings("", env={})
        self.assertEqual(conf["MATRIX_CLAMAV_ONLINE"], "on")
        conf, warnings = si.settings("MATRIX_CLAMAV_ONLINE=sometimes\n", env={})
        self.assertEqual((conf["MATRIX_CLAMAV_ONLINE"], len(warnings)), ("off", 1))
        office = si.settings("MATRIX_INSTANCES=office\n", env={}, read_instance={"office": OFFICE}.get)[0]
        units = si.clamav_defs_units(office)
        self.assertIn("PathExists=/var/lib/vivesec-matrix/adapter/updates/clamav-request.json\n"
                      "PathExists=/var/lib/vivesec-matrix/instances/office/adapter/updates/clamav-request.json\n",
                      units[si.CLAMAV_DEFS_PATH])
        self.assertIn("ExecStart=/usr/bin/python3 -S -B /opt/vivesec-matrix-kit/src/matrix_updater/clamav_defs.py "
                      "request", units["vivesec-matrix-clamav-defs.service"])
        self.assertIn(si.CLAMAV_DEFS_PATH, si.VAULT_REARM)
        self.assertIn("vivesec-matrix-clamav-defs.service", si.VAULT_DEPENDENTS)
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            fake_run = lambda *args, **_: calls.append(args)  # noqa: E731
            with mock.patch.multiple(si, ROOT=Path(tmp), UNIT_DIR=Path(tmp), run=fake_run,
                                     prepare_update_share=lambda share: None):
                si.phase_updater(conf)  # MATRIX_UPDATE=off
                self.assertTrue((Path(tmp) / si.CLAMAV_DEFS_PATH).is_file())
                self.assertIn(("systemctl", "enable", si.CLAMAV_DEFS_PATH), calls)
                self.assertTrue(any(call[-1] == "publish" for call in calls))
                calls.clear()
                si.watch_instance_updates(office)  # the updater is off, the definitions' unit is there
            self.assertIn("instances/office/adapter/updates/clamav-request.json",
                          (Path(tmp) / si.CLAMAV_DEFS_PATH).read_text())
            self.assertIn(("systemctl", "restart", si.CLAMAV_DEFS_PATH), calls)

    def test_time_zone_requests_are_watched_on_every_instance_whatever_the_updater(self):
        office = si.settings("MATRIX_INSTANCES=office\n", env={}, read_instance={"office": OFFICE}.get)[0]
        units = si.timezone_units(office)
        self.assertIn("PathExists=/var/lib/vivesec-matrix/adapter/updates/timezone-request.json\n"
                      "PathExists=/var/lib/vivesec-matrix/instances/office/adapter/updates/timezone-request.json\n",
                      units[si.TIMEZONE_PATH])
        self.assertIn("ExecStart=/usr/bin/python3 -S -B /opt/vivesec-matrix-kit/src/matrix_updater/box_timezone.py "
                      "request", units["vivesec-matrix-timezone.service"])
        self.assertIn(si.TIMEZONE_PATH, si.VAULT_REARM + si.VAULT_TRIGGERS)
        self.assertIn("vivesec-matrix-timezone.service", si.VAULT_DEPENDENTS)
        self.assertTrue((si.SRC / si.TIMEZONE_TOOL).is_file())
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            fake_run = lambda *args, **_: calls.append(args)  # noqa: E731
            with mock.patch.multiple(si, ROOT=Path(tmp), UNIT_DIR=Path(tmp), run=fake_run,
                                     prepare_update_share=lambda share: None):
                si.phase_updater(office)  # MATRIX_UPDATE=off
                self.assertIn(("systemctl", "enable", si.TIMEZONE_PATH), calls)
                self.assertTrue(any(call[-2:] == (str(si.SRC / si.TIMEZONE_TOOL), "publish") for call in calls))
                calls.clear()
                si.watch_instance_updates(office)
            self.assertIn(("systemctl", "restart", si.TIMEZONE_PATH), calls)
            self.assertEqual(calls[-1][-1], "publish")

    def test_power_control_is_on_unless_turned_off_and_unclear_values_stop(self):
        conf, _ = si.settings("", env={})
        self.assertEqual((conf["MATRIX_POWER_CONTROL"], conf["MATRIX_POWER_DRAIN_MINUTES"],
                          conf["MATRIX_POWER_BUTTON"]), ("on", 60, "on"))
        conf, _ = si.settings("MATRIX_POWER_CONTROL=Off\nMATRIX_POWER_DRAIN_MINUTES=15\nMATRIX_POWER_BUTTON=OFF\n",
                              env={})
        self.assertEqual((conf["MATRIX_POWER_CONTROL"], conf["MATRIX_POWER_DRAIN_MINUTES"],
                          conf["MATRIX_POWER_BUTTON"]), ("off", 15, "off"))
        for text in ("MATRIX_POWER_CONTROL=yes", "MATRIX_POWER_DRAIN_MINUTES=0", "MATRIX_POWER_DRAIN_MINUTES=1441",
                     "MATRIX_POWER_DRAIN_MINUTES=soon", "MATRIX_POWER_BUTTON=1"):
            self.assertRaises(si.InstallError, si.settings, text, {})
        office = si.settings("MATRIX_INSTANCES=office\n", env={}, read_instance={"office": OFFICE}.get)[0]
        units = si.power_units(office)
        self.assertIn("PathExists=/var/lib/vivesec-matrix/adapter/power/request.json\n"
                      "PathExists=/var/lib/vivesec-matrix/instances/office/adapter/power/request.json\n",
                      units[si.POWER_REQUEST_PATH])
        self.assertIn("/usr/bin/python3 -S -B /opt/vivesec-matrix-kit/src/matrix_updater/power.py request",
                      units["vivesec-matrix-power-request.service"])
        self.assertNotIn("PYTHONPATH", units["vivesec-matrix-power-status.service"])  # no updater libraries
        # Every power unit waits for the encrypted volume, but the button: closed, a press must still power off.
        self.assertEqual(set(units) - {si.POWER_BUTTON_UNIT},
                         {unit for unit in si.VAULT_DEPENDENTS + si.VAULT_TRIGGERS if "-power-" in unit})
        self.assertIn("ExecStart=/usr/bin/systemd-inhibit --what=handle-power-key --mode=block ",
                      units[si.POWER_BUTTON_UNIT])
        self.assertTrue(units[si.POWER_BUTTON_UNIT].split("ExecStart=")[1].split("\n")[0].endswith("power.py button"))
        self.assertIn("After=docker.service", units[si.POWER_WATCH_UNIT])
        self.assertIn("power.py stopping\n", units[si.POWER_WATCH_UNIT])
        self.assertIn("ADAPTER_POWER_DIR=/data/power", si.adapter_args(office, "k"))
        self.assertLess(si.PHASES.index("updater"), si.PHASES.index("power"))

    def test_vault_is_off_unless_asked_and_unclear_values_stop(self):
        conf, _ = si.settings("", env={})
        self.assertEqual((conf["MATRIX_VAULT"], conf["MATRIX_VAULT_UNLOCK"]), ("off", "keyfile"))
        conf, _ = si.settings("MATRIX_VAULT=ON\nMATRIX_VAULT_SIZE=2t\n", env={})
        self.assertEqual((conf["MATRIX_VAULT"], conf["MATRIX_VAULT_SIZE"]), ("on", "2T"))
        for text in ("MATRIX_VAULT=yes", "MATRIX_VAULT=on\nMATRIX_VAULT_UNLOCK=passphrase",
                     "MATRIX_VAULT=on\nMATRIX_VAULT_SIZE=big", "MATRIX_VAULT=on\nMATRIX_VAULT_SIZE=0G",
                     "MATRIX_VAULT=on\nMATRIX_VAULT_RECOVERY_OUT=relative.txt",
                     "MATRIX_VAULT=on\nMATRIX_VAULT_RECOVERY_OUT=/var/lib/vivesec-matrix/key.txt",
                     "MATRIX_VAULT=on\nMATRIX_VAULT_RECOVERY_OUT=/root/../etc/key"):
            self.assertRaises(si.InstallError, si.settings, text, {})

    def test_vault_conf_replaces_only_its_own_lines(self):
        conf, _ = si.settings("MATRIX_VAULT=on\nMATRIX_VAULT_SIZE=1T\n", env={})
        values = si.vault_settings(conf)
        text = si.vault_conf_text("AIBOX_X=1\nAIBOX_VAULT_SIZE=old\n", values)
        self.assertIn("AIBOX_X=1\n", text)
        self.assertEqual(text.count("AIBOX_VAULT_SIZE="), 1)
        self.assertIn("AIBOX_VAULT_SIZE=1T\n", text)
        self.assertIn("AIBOX_VAULT_LINKS=/var/lib/vivesec-matrix\n", text)
        self.assertIn("AIBOX_VAULT_REARM=vivesec-matrix-updater-request.path vivesec-matrix-clamav-defs.path "
                      "vivesec-matrix-power-request.path vivesec-matrix-timezone.path\n", text)
        self.assertIn("Requires=aibox-vault.service", si.vault_dropin_text())

    def test_graph_is_off_unless_asked_and_unknown_values_fall_back(self):
        self.assertEqual(si.settings("", env={})[0]["MATRIX_GRAPH"], "off")
        conf, warnings = si.settings("MATRIX_GRAPH=yes\n", env={})
        self.assertEqual((conf["MATRIX_GRAPH"], len(warnings)), ("off", 1))
        for text in ("MATRIX_GRAPH_PORT=11434", "MATRIX_NEO4J_PORT=8088", "MATRIX_GRAPH_ADMINS=' , '",
                     "MATRIX_GRAPH_PROFILE='../x'"):
            self.assertRaises(si.InstallError, si.settings, text, {})

    def test_own_ollama_needs_a_loopback_port_of_its_own_and_unclear_modes_stop(self):
        conf, _ = si.settings("", env={})
        self.assertEqual((conf["MATRIX_OLLAMA"], conf["MATRIX_OLLAMA_PORT"]), ("shared", None))
        conf, _ = si.settings("MATRIX_OLLAMA=Own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435/\n", env={})
        self.assertEqual((conf["MATRIX_OLLAMA"], conf["MATRIX_OLLAMA_PORT"]), ("own", 11435))
        for text in ("MATRIX_OLLAMA=yes", "MATRIX_OLLAMA=own",
                     "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://localhost:11435",
                     "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:8088",
                     "MATRIX_OLLAMA_IMAGE='ollama/ollama;rm'"):
            self.assertRaises(si.InstallError, si.settings, text, {})

    def test_own_ollama_runs_on_the_gpu_on_loopback_with_the_adapters_context(self):
        conf, _ = si.settings("MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n", env={})
        args = si.ollama_args(conf)
        self.assertIn("nvidia.com/gpu=all", args)
        self.assertIn("OLLAMA_HOST=127.0.0.1:11435", args)
        self.assertIn("OLLAMA_CONTEXT_LENGTH=65536", args)
        self.assertIn("/var/lib/vivesec-matrix-ollama:/models", args)
        self.assertIn("/etc/vivesec-matrix/ollama-gai.conf:/etc/gai.conf:ro", args)
        self.assertIn("GODEBUG=netdns=cgo", args)
        # The adapter reaches it through the GPU gate; the RAG's embedding calls go to it directly.
        self.assertIn("OLLAMA_URL=http://127.0.0.1:8094", si.adapter_args(conf, "k"))
        self.assertIn("OLLAMA_URL=http://127.0.0.1:11435", si.rag_args(conf, "k"))

    def test_a_changed_embedding_model_is_refused_unless_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "embed-model.json"
            conf, _ = si.settings("", env={})
            models = {"bge-m3:latest": "b" * 64}
            self.assertIsNone(si.embed_change_problem(models, conf, record))
            record.write_text(json.dumps({"model": "bge-m3:latest", "digest": "a" * 64}))
            self.assertIn("changed", si.embed_change_problem(models, conf, record))
            self.assertIsNone(si.embed_change_problem({"bge-m3:latest": "a" * 64}, conf, record))
            conf, _ = si.settings("MATRIX_ACCEPT_EMBED_CHANGE=yes", env={})
            self.assertIsNone(si.embed_change_problem(models, conf, record))


class VaultPhaseTest(unittest.TestCase):
    """The vault phase must not order a timer or path unit after aibox-vault (an ordering
    cycle: systemd then drops paths.target at boot and docker's stop at shutdown), and
    must not stop the unit that runs it (the updater)."""

    UPDATER = "vivesec-matrix-updater-request.service"

    def run_phase(self, settled, me=UPDATER):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        units = tmp / "units"
        for unit in si.VAULT_DEPENDENTS + si.VAULT_TRIGGERS:
            (units / unit).parent.mkdir(parents=True, exist_ok=True)
            (units / unit).write_text("[Unit]\n")
        old = units / "vivesec-matrix-updater-request.path.d"
        old.mkdir()
        (old / si.VAULT_DROPIN).write_text("[Unit]\nAfter=aibox-vault.service\n")
        kept = units / "vivesec-matrix-pki-sync.timer.d"
        kept.mkdir()
        (kept / si.VAULT_DROPIN).write_text("[Unit]\nAfter=aibox-vault.service\n")
        (kept / "local.conf").write_text("[Timer]\n")
        (tmp / "vault.img").write_text("")
        root = mock.MagicMock()
        root.is_symlink.return_value = settled
        root.name = "vivesec-matrix"
        root.parent.glob.return_value = []
        calls = []
        conf, _ = si.settings("MATRIX_VAULT=on\n", env={})
        with mock.patch.multiple(si, UNIT_DIR=units, ROOT=root, VAULT_IMAGE=tmp / "vault.img",
                                 VAULT_MOUNT=tmp / "mnt", VAULT_CONF=tmp / "standalone.conf"), \
                mock.patch.object(si.os.path, "ismount", return_value=settled), \
                mock.patch.object(si, "unit_active", return_value=True), \
                mock.patch.object(si, "own_unit", return_value=me), \
                mock.patch.object(si, "vault_tool", side_effect=lambda *a: calls.append(("vault",) + a)), \
                mock.patch.object(si, "run", side_effect=lambda *a, **k: calls.append(a)):
            si.phase_vault(conf)
        dropins = sorted(p.parent.name[:-2] for p in units.glob("*.d/" + si.VAULT_DROPIN))
        return calls, dropins, units

    def test_only_services_get_the_drop_in_and_old_ones_go(self):
        _, dropins, units = self.run_phase(settled=True)
        self.assertEqual(dropins, sorted(si.VAULT_DEPENDENTS))
        self.assertFalse((units / "vivesec-matrix-updater-request.path.d").exists())
        self.assertTrue((units / "vivesec-matrix-pki-sync.timer.d" / "local.conf").is_file())

    def test_an_installed_volume_stops_nothing(self):
        calls, _, _ = self.run_phase(settled=True)
        self.assertNotIn("stop", [c[1] for c in calls if c[0] == "systemctl"])
        self.assertIn(("vault", "migrate"), calls)

    def test_moving_the_data_stops_its_users_but_never_the_running_updater(self):
        calls, _, _ = self.run_phase(settled=False)
        stopped = [c[2] for c in calls if c[:2] == ("systemctl", "stop")]
        self.assertIn("vivesec-matrix-tunnel.service", stopped)
        self.assertIn("vivesec-matrix-updater-request.path", stopped)
        self.assertNotIn(self.UPDATER, stopped)
        self.assertEqual(sorted(stopped), sorted(c[2] for c in calls if c[:2] == ("systemctl", "start")))

    def test_own_unit_reads_the_cgroup(self):
        for text, unit in (("0::/system.slice/vivesec-matrix-updater-request.service\n", self.UPDATER),
                           ("0::/user.slice/user-1000.slice/session-3.scope\n", "")):
            with mock.patch.object(si.Path, "read_text", return_value=text):
                self.assertEqual(si.own_unit(), unit)


class ContainerArgsTest(unittest.TestCase):
    def setUp(self):
        self.conf, _ = si.settings("", env={})

    def env_of(self, args):
        return dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "-e")

    def test_a_release_kit_brings_its_images_and_a_source_kit_builds(self):
        self.assertEqual(si.kit_images({"label": "26.10.1-dev+abc"}), {})
        image_id = "sha256:" + "c" * 64
        self.assertEqual(si.kit_images({"images": [{"name": "vivesec-graph", "id": image_id}]}),
                         {"vivesec-graph": image_id})
        for bad in ({"name": "graph", "id": image_id}, {"name": "vivesec-graph", "id": "latest"}):
            self.assertRaises(si.InstallError, si.kit_images, {"images": [bad]})

    def test_a_release_image_is_found_in_either_docker_image_store(self):
        image_id, local = "sha256:" + "c" * 64, "sha256:" + "d" * 64

        def store(images):
            def fake_run(*args, **kwargs):
                found = images.get(args[-1])
                return subprocess.CompletedProcess(args, 0 if found else 1, (found or "") + "\n", "")
            return mock.patch.object(si, "run", side_effect=fake_run)

        with store({image_id: image_id}):
            self.assertEqual(si.release_image("vivesec-graph", image_id), image_id)
        # The containerd store: another id, the updater's tag names it.
        with store({"vivesec-graph:id-" + "c" * 64: local}):
            self.assertEqual(si.release_image("vivesec-graph", image_id), local)
        with store({"vivesec-rag:id-" + "c" * 64: local}):
            self.assertIsNone(si.release_image("vivesec-graph", image_id))

    def test_adapter_behaviour_comes_from_matrix_conf_but_not_its_wiring(self):
        text = "ADAPTER_APP_MODE=analyst\nADAPTER_CASE_REF_PATTERN='(?:19|20)\\d{2}/\\d{1,7}'\n"
        conf, _ = si.settings(text, env={"ADAPTER_APP_MODE": "full"})
        env = self.env_of(si.adapter_args(conf, "k" * 64))
        self.assertEqual(env["ADAPTER_APP_MODE"], "analyst")
        self.assertEqual(env["ADAPTER_CASE_REF_PATTERN"], "(?:19|20)\\d{2}/\\d{1,7}")
        self.assertNotIn("GRAPH_URL", env)
        for owned in ("ADAPTER_HOST=0.0.0.0", "ADAPTER_IDENTITY_MODE=off", "ADAPTER_TLS=on",
                      "ADAPTER_SESSION_DIR=/tmp", "ADAPTER_INTEGRATION=vivesec", "ADAPTER_GRAPH_ADMINS=x"):
            self.assertRaises(si.InstallError, si.settings, owned, {})

    def test_adapter_is_standalone_on_loopback_and_keeps_off_the_pairing_surfaces(self):
        env = self.env_of(si.adapter_args(self.conf, "k" * 64))
        self.assertEqual((env["ADAPTER_HOST"], env["ADAPTER_PORT"]), ("127.0.0.1", "8088"))
        self.assertEqual((env["ADAPTER_TLS"], env["ADAPTER_DISCOVERY"]), ("off", "off"))
        self.assertEqual((env["ADAPTER_INTEGRATION"], env["ADAPTER_IDENTITY_MODE"]), ("standalone", "require"))
        self.assertEqual(env["ADAPTER_NUM_CTX"], "65536")
        self.assertEqual(env["OLLAMA_URL"], "http://127.0.0.1:8094")
        self.assertTrue(all(value.startswith("/data") for key, value in env.items()
                            if key.endswith(("_DIR", "_PATH"))
                            and key not in ("ADAPTER_DRIVE_PREFIX", "ADAPTER_COMPANY_DIR")))

    def test_the_deck_renderer_is_on_in_its_own_locked_container_and_off_takes_it_away(self):
        env = self.env_of(si.adapter_args(self.conf, "k" * 64))
        self.assertEqual(env["ADAPTER_DECK_RENDER_URL"], "http://127.0.0.1:8086")
        args = si.deck_render_args(self.conf)
        self.assertIn("127.0.0.1:8086:8086", args)
        for flag in ("--read-only", "--cap-drop", "no-new-privileges", "--memory", "--pids-limit"):
            self.assertIn(flag, args)
        self.assertNotIn("host", args)
        calls = []

        def fake_run(*args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")

        with mock.patch.object(si, "kit_info", return_value={"images": [
                {"name": "vivesec-deck-render", "id": "sha256:" + "c" * 64}]}), \
                mock.patch.object(si, "run", side_effect=fake_run), \
                mock.patch.object(si, "wait_for"):
            si.phase_render(self.conf)
        started = [call for call in calls if call[:2] == ("docker", "run")][0]
        self.assertEqual(started[started.index("--network") + 1], "bridge")
        self.assertEqual(started[-1], "vivesec-deck-render:latest")
        conf, warnings = si.settings("MATRIX_DECK_RENDER=maybe\n", env={})
        self.assertEqual((conf["MATRIX_DECK_RENDER"], len(warnings)), ("off", 1))
        self.assertNotIn("ADAPTER_DECK_RENDER_URL", self.env_of(si.adapter_args(conf, "k" * 64)))
        calls.clear()
        with mock.patch.object(si, "run", side_effect=fake_run):
            si.phase_render(conf)
        self.assertIn(("docker", "rm", "-f", "vivesec-deck-render"), calls)
        self.assertRaises(si.InstallError, si.settings, "ADAPTER_DECK_RENDER_URL=http://x", {})

    def test_ui_listens_on_loopback_only(self):
        env = self.env_of(si.ui_args(self.conf))
        self.assertEqual((env["HOST"], env["NITRO_HOST"], env["ADAPTER_INTEGRATION"]),
                         ("127.0.0.1", "127.0.0.1", "standalone"))
        self.assertNotIn("ADAPTER_DEMO_USER", env)

    def test_the_adapter_runs_in_the_host_time_zone(self):
        with mock.patch.object(si, "host_timezone", return_value="Europe/Budapest"):
            self.assertEqual(self.env_of(si.adapter_args(self.conf, "k" * 64))["TZ"], "Europe/Budapest")
        with mock.patch.object(si, "host_timezone", return_value=None):
            self.assertNotIn("TZ", self.env_of(si.adapter_args(self.conf, "k" * 64)))

    def test_matrix_timezone_wins_over_the_host_and_is_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            zones = Path(tmp)
            (zones / "Europe").mkdir()
            (zones / "Europe" / "Berlin").write_bytes(b"TZif")
            with mock.patch.object(si, "ZONEINFO", zones):
                conf, _ = si.settings("MATRIX_TIMEZONE=Europe/Berlin\n", env={})
                self.assertEqual(conf["MATRIX_TIMEZONE"], "Europe/Berlin")
                with mock.patch.object(si, "host_timezone", return_value="Etc/UTC"):
                    self.assertEqual(self.env_of(si.adapter_args(conf, "k" * 64))["TZ"], "Europe/Berlin")
                for bad in ("Europe/BerlĂ­n", "Mars/Base", "../etc/passwd", "UTC; reboot"):
                    with self.assertRaises(si.InstallError, msg=bad):
                        si.settings("MATRIX_TIMEZONE=%s\n" % bad, env={})
        conf, _ = si.settings("", env={})
        self.assertEqual(conf["MATRIX_TIMEZONE"], "")

    def test_matrix_timezone_sets_the_host_only_when_it_differs(self):
        calls = []
        conf = dict(self.conf, MATRIX_TIMEZONE="Europe/Berlin")
        with mock.patch.object(si, "run", side_effect=lambda *a, **k: calls.append(a)), \
                mock.patch.object(si, "host_timezone", return_value="Etc/UTC"):
            si.phase_timezone(conf)
            si.phase_timezone(dict(conf, MATRIX_TIMEZONE=""))
        self.assertEqual(calls, [("timedatectl", "set-timezone", "Europe/Berlin")])
        calls.clear()
        with mock.patch.object(si, "run", side_effect=lambda *a, **k: calls.append(a)), \
                mock.patch.object(si, "host_timezone", return_value="Europe/Berlin"):
            si.phase_timezone(conf)
        self.assertEqual(calls, [])

    def test_verify_warns_about_utc_and_about_a_container_that_differs(self):
        instances = [{"id": "matrix"}]
        with mock.patch.object(si, "container_name", return_value="vivesec-adapter"):
            utc = si.timezone_warnings({"MATRIX_TIMEZONE": ""}, instances, "Etc/UTC", lambda i: "Etc/UTC")
            self.assertEqual(len(utc), 1)
            self.assertIn("UTC", utc[0])
            self.assertEqual(si.timezone_warnings({"MATRIX_TIMEZONE": ""}, instances, "Europe/Berlin",
                                                  lambda i: "Europe/Berlin"), [])
            differs = si.timezone_warnings({"MATRIX_TIMEZONE": ""}, instances, "Europe/Berlin", lambda i: None)
            self.assertEqual(len(differs), 1)
            self.assertIn("vivesec-adapter", differs[0])
            host = si.timezone_warnings({"MATRIX_TIMEZONE": "Europe/Berlin"}, instances, "Etc/UTC",
                                        lambda i: "Europe/Berlin")
            self.assertTrue(any("MATRIX_TIMEZONE" in line for line in host))

    def test_the_host_time_zone_is_read_from_etc_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            etc = Path(tmp)
            self.assertIsNone(si.host_timezone(etc))
            for bad in ("../../etc/passwd", "Europe/Budapest; rm -rf /", "", "x" * 80):
                (etc / "timezone").write_text(bad + "\n", encoding="utf-8")
                self.assertIsNone(si.host_timezone(etc), bad)
            (etc / "timezone").write_text("Europe/Budapest\n", encoding="utf-8")
            self.assertEqual(si.host_timezone(etc), "Europe/Budapest")

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_the_host_time_zone_follows_the_localtime_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            zone = Path(tmp) / "zoneinfo" / "posix" / "America" / "Argentina" / "Cordoba"
            zone.parent.mkdir(parents=True)
            zone.write_bytes(b"TZif")
            etc = Path(tmp) / "etc"
            etc.mkdir()
            (etc / "localtime").symlink_to(zone)
            self.assertEqual(si.host_timezone(etc), "America/Argentina/Cordoba")
            # timedatectl set-timezone moves only the link: an old /etc/timezone must not win.
            (etc / "timezone").write_text("Europe/Budapest\n", encoding="utf-8")
            self.assertEqual(si.host_timezone(etc), "America/Argentina/Cordoba")


OFFICE = "MATRIX_RAG_PORT=8190\nMATRIX_ADAPTER_PORT=8188\nMATRIX_UI_PORT=8180\nADAPTER_APP_MODE=workspace\n"
PAIRED = "MATRIX_INTEGRATION=vivesecbox\nMATRIX_TLS_PORT=8189\n"


class InstancesTest(unittest.TestCase):
    def settings(self, conf="", **files):
        return si.settings(conf, env={}, read_instance=files.get)[0]

    def env_of(self, args):
        return dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "-e")

    def args_of(self, conf, instance=None):
        return (si.adapter_args(conf, "k", instance), si.rag_args(conf, "k", instance), si.ui_args(conf, instance))

    def test_the_first_instance_is_unchanged_by_another_one(self):
        alone = self.settings("ADAPTER_APP_MODE=analyst\n")
        both = self.settings("ADAPTER_APP_MODE=analyst\nMATRIX_INSTANCES=office\n", office=OFFICE)
        self.assertEqual(alone["INSTANCES"], [])
        self.assertEqual(self.args_of(alone), self.args_of(both))
        first = si.main_instance(both)
        self.assertEqual([si.container_name(first, s) for s in si.INSTANCE_SERVICES],
                         ["vivesec-rag", "vivesec-adapter", "vivesec-ui"])
        self.assertEqual(si.instance_root(first), si.ROOT)
        self.assertIn("ADAPTER_UPDATES_DIR=/data/updates", self.args_of(both)[0])

    def test_a_second_instance_has_its_own_containers_ports_and_data(self):
        conf = self.settings("ADAPTER_APP_MODE=analyst\nMATRIX_GRAPH=off\nMATRIX_INSTANCES=office\n", office=OFFICE)
        office = conf["INSTANCES"][0]
        self.assertEqual([si.container_name(office, s) for s in si.INSTANCE_SERVICES],
                         ["vivesec-rag-office", "vivesec-adapter-office", "vivesec-ui-office"])
        root = si.ROOT / "instances" / "office"
        adapter, rag, ui = self.args_of(conf, office)
        env = self.env_of(adapter)
        self.assertEqual(adapter[:2], ["-v", "%s:/data" % (root / "adapter")])
        self.assertEqual((env["ADAPTER_PORT"], env["RAG_URL"]), ("8188", "http://127.0.0.1:8190"))
        # Its own behaviour lines, not the Matrix's; its own update folder in its own data folder.
        self.assertEqual((env["ADAPTER_APP_MODE"], env["ADAPTER_UPDATES_DIR"]), ("workspace", "/data/updates"))
        # The machine's services are shared.
        self.assertEqual((env["ADAPTER_CLAMD"], env["OLLAMA_URL"]), ("127.0.0.1:3310", "http://127.0.0.1:8094"))
        self.assertIn("%s/identity-hs256.key:/run/aibox-auth/identity-hs256.key:ro" % (si.ROOT / "auth"), adapter)
        self.assertEqual(rag[:2], ["-v", "%s:/data/rag" % (root / "rag")])
        self.assertEqual(self.env_of(rag)["RAG_PORT"], "8190")
        env = self.env_of(ui)
        self.assertEqual((env["PORT"], env["HOST"], env["ADAPTER_URL"], env["AUTH_URL"]),
                         ("8180", "127.0.0.1", "http://127.0.0.1:8188", "http://127.0.0.1:8097"))

    def test_the_office_ai_runs_its_agent_and_the_matrix_does_not(self):
        conf = self.settings("MATRIX_INSTANCES=office,docs\n", office=OFFICE,
                             docs="MATRIX_RAG_PORT=8290\nMATRIX_ADAPTER_PORT=8288\nMATRIX_UI_PORT=8280\n"
                                  "ADAPTER_APP_MODE=analyst\n")
        office, docs = conf["INSTANCES"]
        self.assertEqual(self.env_of(si.adapter_args(conf, "k", office))["ADAPTER_OFFICE_AGENT"], "on")
        # The Matrix (first instance) stays off even in workspace mode; an analyst instance too.
        self.assertNotIn("ADAPTER_OFFICE_AGENT", self.env_of(si.adapter_args(conf, "k")))
        self.assertNotIn("ADAPTER_OFFICE_AGENT", self.env_of(si.adapter_args(conf, "k", docs)))
        # An explicit off in the instance's configuration still turns it off.
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + "ADAPTER_OFFICE_AGENT=off\n")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k", conf["INSTANCES"][0]))["ADAPTER_OFFICE_AGENT"], "off")

    def test_the_matrix_creates_the_rooms_new_tunnel_users_start_in(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE)
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_DEFAULT_ROOMS"],
                         "/storage/drives/common/")
        self.assertNotIn("ADAPTER_DEFAULT_ROOMS", self.env_of(si.adapter_args(conf, "k", conf["INSTANCES"][0])))
        conf = self.settings("MATRIX_TUNNEL_DEFAULT_DRIVES=\n")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_DEFAULT_ROOMS"], "")

    def test_ports_collide_with_nothing(self):
        own = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n"
        for conf, port_line in (("", "MATRIX_UI_PORT=8088"), ("", "MATRIX_UI_PORT=7476"),
                                ("", "MATRIX_UI_PORT=8443"), ("", "MATRIX_UI_PORT=8190"),
                                ("", "MATRIX_UI_PORT=80"), (own, "MATRIX_UI_PORT=11435")):
            office = OFFICE.replace("MATRIX_UI_PORT=8180", port_line)
            self.assertRaises(si.InstallError, self.settings, conf + "MATRIX_INSTANCES=office\n", office=office)
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office,legal\n",
                          office=OFFICE, legal=OFFICE)
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                          office="MATRIX_RAG_PORT=8190\nMATRIX_ADAPTER_PORT=8188\n")

    def test_an_instance_may_not_set_what_the_machine_or_the_installer_owns(self):
        for line in ("MATRIX_GEN_MODEL=other", "MATRIX_NUM_CTX=8192", "MATRIX_OLLAMA_URL=http://127.0.0.1:1",
                     "MATRIX_AUTH_PORT=9097", "ADAPTER_HOST=0.0.0.0", "ADAPTER_SESSION_DIR=/tmp",
                     "ADAPTER_IDENTITY_MODE=off", "ADAPTER_INTEGRATION=vivesecbox", "OTHER=x",
                     "MATRIX_GRAPH=on", "MATRIX_INTEGRATION=paired"):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                              office=OFFICE + line + "\n")

    def test_bad_or_missing_instances_stop(self):
        for names in ("Office", "o", "main", "prev", "../etc", "office,office", "1office", "office;rm"):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES='%s'\n" % names, office=OFFICE)
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=legal\n", office=OFFICE)
        self.assertEqual(self.settings("MATRIX_INSTANCES=' '\n")["INSTANCES"], [])

    def test_only_one_instance_pairs(self):
        legal = "MATRIX_RAG_PORT=8290\nMATRIX_ADAPTER_PORT=8288\nMATRIX_UI_PORT=8280\n"
        conf = self.settings("MATRIX_INSTANCES=office legal\n", office=OFFICE + PAIRED, legal=legal)
        self.assertEqual([i["integration"] for i in conf["INSTANCES"]], ["vivesecbox", "standalone"])
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office legal\n",
                          office=OFFICE + PAIRED, legal=legal + PAIRED.replace("8189", "8289"))

    def test_the_paired_instance_names_its_ports_and_discovery_clearly(self):
        for bad in ("MATRIX_INTEGRATION=vivesecbox\n",                      # no mutual TLS port
                    PAIRED.replace("8189", "443"), PAIRED.replace("8189", "8188"),
                    PAIRED.replace("8189", "7476"), PAIRED + "MATRIX_DISCOVERY=auto\n"):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n", office=OFFICE + bad)
        for stray in ("MATRIX_TLS_PORT=8189\n", "MATRIX_DISCOVERY=off\n"):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n", office=OFFICE + stray)
        office = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)["INSTANCES"][0]
        self.assertEqual((office["MATRIX_TLS_PORT"], office["discovery"]), (8189, "off"))

    def test_the_paired_adapter_serves_the_vivesecbox_and_signs_local_accounts_in(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED + "MATRIX_DISCOVERY=on\n")
        adapter = si.adapter_args(conf, "k", conf["INSTANCES"][0])
        env = self.env_of(adapter)
        self.assertEqual((env["ADAPTER_INTEGRATION"], env["ADAPTER_HOST"], env["ADAPTER_PORT"]),
                         ("vivesecbox", "0.0.0.0", "8188"))
        self.assertEqual((env["ADAPTER_TLS"], env["ADAPTER_TLS_PORT"], env["ADAPTER_HTTP_SCOPE"]),
                         ("on", "8189", "pairing"))
        self.assertEqual((env["ADAPTER_DISCOVERY"], env["ADAPTER_IDENTITY_MODE"], env["ADAPTER_STORAGE_MODE"]),
                         ("on", "off", "off"))
        # The pairing certificate lands in the instance's data folder (on the encrypted volume).
        self.assertEqual((adapter[:2], env["ADAPTER_PKI_DIR"]),
                         (["-v", "%s:/data" % (si.ROOT / "instances" / "office" / "adapter")], "/data/pki"))
        self.assertNotIn("ADAPTER_DIRECTORY", env)
        # The web channel: tokens of the office app only, local rooms, the linked user's drives.
        auth = si.ROOT / "auth"
        self.assertEqual((env["ADAPTER_IDENTITY_AUDIENCE"], env["ADAPTER_IDENTITY_APP"]),
                         ("vivesec-aibox-adapter-office", "office"))
        self.assertEqual((env["ADAPTER_AUTH_URL"], env["ADAPTER_LINK_KEY_FILE"], env["ADAPTER_LOCAL_PREFIX"]),
                         ("http://127.0.0.1:8097", "/run/aibox-auth/link.key", "/storage/local"))
        self.assertEqual(env["ADAPTER_ENTITLEMENTS"], "/run/aibox-entitlements/entitlements.json")
        for mount in ("%s/identity-hs256.key:/run/aibox-auth/identity-hs256.key:ro" % auth,
                      "%s/link.key:/run/aibox-auth/link.key:ro" % auth,
                      "%s:/run/aibox-entitlements:ro" % (si.ROOT / "instances" / "office" / "entitlements")):
            self.assertIn(mount, adapter)
        for owned in ("ADAPTER_HTTP_SCOPE=full", "ADAPTER_WEB_IDENTITY_MODE=off", "ADAPTER_ENTITLEMENTS=/x",
                      "ADAPTER_LOCAL_PREFIX=/storage/drives", "ADAPTER_LINK_KEY_FILE=/x", "ADAPTER_AUTH_URL=http://x"):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                              office=OFFICE + PAIRED + owned + "\n")

    def test_every_instance_is_an_app_of_the_sign_in_service(self):
        legal = "MATRIX_RAG_PORT=8290\nMATRIX_ADAPTER_PORT=8288\nMATRIX_UI_PORT=8280\n"
        self.assertEqual(si.auth_app_env(self.settings()),
                         {"AUTH_VIVEFLOW_URL": "", "AUTH_VIVEFLOW_KEY_FILE": "", "AUTH_VIVEFLOW_PORT": "0",
                          "AUTH_APPS": "main", "AUTH_PAIRED_APPS": "", "AUTH_LINK_KEY_FILE": "",
                          "AUTH_TUNNEL_PAIRED_BOX": "off", "AUTH_PRINCIPAL_APPS": "main",
                          "AUTH_PRINCIPAL_KEY_FILE": "/data/auth/principal.key"})
        conf = self.settings("MATRIX_INSTANCES=office legal\n", office=OFFICE + PAIRED, legal=legal)
        self.assertEqual(si.auth_app_env(conf), {"AUTH_VIVEFLOW_URL": "", "AUTH_VIVEFLOW_KEY_FILE": "",
                                                 "AUTH_VIVEFLOW_PORT": "0",
                                                 "AUTH_APPS": "main,office,legal", "AUTH_PAIRED_APPS": "office",
                                                 "AUTH_LINK_KEY_FILE": "/data/auth/link.key",
                                                 "AUTH_TUNNEL_PAIRED_BOX": "off", "AUTH_PRINCIPAL_APPS": "main",
                                                 "AUTH_PRINCIPAL_KEY_FILE": "/data/auth/principal.key"})
        # The tunnel front checks the paired ViVeSecBox: its users are that box's (Y2).
        self.assertEqual(si.auth_app_env(self.settings("MATRIX_INSTANCES=office\nMATRIX_TUNNEL_PKI=paired\n",
                                                       office=OFFICE + PAIRED))["AUTH_TUNNEL_PAIRED_BOX"], "on")
        main, office, legal = (self.env_of(si.ui_args(conf, instance)) for instance in si.all_instances(conf))
        self.assertNotIn("AUTH_APP", main)
        self.assertNotIn("AUTH_GATE", main)
        self.assertEqual((office["AUTH_APP"], office["AUTH_GATE"]), ("office", "on"))
        self.assertEqual(legal["AUTH_APP"], "legal")
        self.assertNotIn("AUTH_GATE", legal)
        legal = self.env_of(si.adapter_args(conf, "k", conf["INSTANCES"][1]))
        self.assertEqual((legal["ADAPTER_IDENTITY_APP"], legal["ADAPTER_IDENTITY_MODE"]), ("legal", "require"))
        self.assertNotIn("ADAPTER_ENTITLEMENTS", legal)

    def test_the_matrix_adapter_asks_its_accounts_with_the_principal_key_once_it_exists(self):
        conf = self.settings()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(si, "ROOT", Path(tmp)):
            self.assertNotIn("ADAPTER_AUTH_URL", self.env_of(si.adapter_args(conf, "k")))
            (Path(tmp) / "auth").mkdir()
            (Path(tmp) / "auth" / "principal.key").write_text("k" * 64)
            adapter = si.adapter_args(conf, "k")
            env = self.env_of(adapter)
            self.assertEqual((env["ADAPTER_AUTH_URL"], env["ADAPTER_LINK_KEY_FILE"]),
                             ("http://127.0.0.1:8097", "/run/aibox-auth/principal.key"))
            self.assertNotIn("ADAPTER_IDENTITY_APP", env)
            self.assertIn("%s/principal.key:/run/aibox-auth/principal.key:ro" % (si.ROOT / "auth"), adapter)

    def core_root(self, tmp, keys=("identity-hs256.key", "service.key", "link.key")):
        root = Path(tmp)
        (root / "auth").mkdir()
        for name in keys:
            (root / "auth" / name).write_text("k\n")
        (root / "instances" / "office" / "secrets").mkdir(parents=True)
        (root / "instances" / "office" / "secrets" / "rag-api-key").write_text("r\n")
        return root

    def test_core_starts_the_paired_instance(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
        conf["ONLY_INSTANCE"] = "office"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.core_root(tmp)
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "replace_container") as replace, \
                    mock.patch.object(si, "KIT", root / "kit"), mock.patch.object(si, "OPT", root / "opt"), \
                    mock.patch.object(si, "auth_apps_running", return_value=["main", "office"]), \
                    mock.patch.object(si, "http_status", return_value=(200, b"")):
                si.phase_core(conf)
            # Nothing granted until root fills it in.
            entitlements = root / "instances" / "office" / "entitlements" / "entitlements.json"
            self.assertEqual(entitlements.read_text(), "{}\n")
        self.assertEqual([call.args[0] for call in replace.call_args_list],
                         ["vivesec-rag-office", "vivesec-adapter-office", "vivesec-ui-office"])
        self.assertIn("ADAPTER_HTTP_SCOPE=pairing", replace.call_args_list[1].args[2])

    def office_app(self, directory, kind="vivesec-office-app", digest=None):
        directory.mkdir(parents=True)
        bundle = b'{"format":1,"html":"<p>","script":""}'
        (directory / "bundle.json").write_bytes(bundle)
        manifest = {"format": 1, "kind": kind, "label": "26.10.2",
                    "bundle": {"sha256": digest or hashlib.sha256(bundle).hexdigest(), "bytes": len(bundle)}}
        (directory / "manifest.json").write_text(json.dumps(manifest))
        return bundle

    def core_with_kit(self, office_conf, kit_app=None, installed=False):
        """phase_core of the paired instance with a kit (and /opt) in a temp folder."""
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED + office_conf)
        conf["ONLY_INSTANCE"] = "office"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.core_root(tmp.name)
        kit, opt = root / "kit", root / "opt"
        if kit_app is not None:
            self.office_app(kit / "office-app", **kit_app)
        if installed:
            self.office_app(opt / "office-app")
        with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "KIT", kit), \
                mock.patch.object(si, "OPT", opt), mock.patch.object(si, "replace_container") as replace, \
                mock.patch.object(si, "auth_apps_running", return_value=["main", "office"]), \
                mock.patch.object(si, "http_status", return_value=(200, b"")):
            try:
                si.phase_core(conf)
                error = None
            except si.InstallError as e:
                error = e
        adapter = replace.call_args_list[1].args[2] if len(replace.call_args_list) > 1 else None
        return error, adapter, opt / "office-app"

    def test_the_paired_instance_names_the_tiles_ui_version(self):
        office = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)["INSTANCES"][0]
        self.assertEqual(office["ui_version"], "latest")
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED + "MATRIX_UI_VERSION=office\n")
        with mock.patch.object(si, "OPT", Path(tempfile.gettempdir()) / "no-such-opt"):
            self.assertEqual(self.env_of(si.adapter_args(conf, "k", conf["INSTANCES"][0]))["ADAPTER_UI_VERSION"],
                             "office")
        for bad in ("../x", "a b", ".office", "office/", "x" * 65):
            self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                              office=OFFICE + PAIRED + "MATRIX_UI_VERSION='%s'\n" % bad)
        # Only the paired instance shows on the tile; the installer owns the adapter's setting.
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                          office=OFFICE + "MATRIX_UI_VERSION=office\n")
        self.assertRaises(si.InstallError, self.settings, "MATRIX_INSTANCES=office\n",
                          office=OFFICE + PAIRED + "ADAPTER_UI_VERSION=office\n")
        self.assertRaises(si.InstallError, self.settings, "ADAPTER_UI_VERSION=office\n")
        self.assertNotIn("ADAPTER_UI_VERSION", self.env_of(si.adapter_args(self.settings(), "k")))

    def test_the_office_tile_reaches_the_matrix_only_when_the_front_trusts_the_pairing(self):
        mount = "%s:/run/aibox-matrix/relay.key:ro" % si.relay_key()
        with mock.patch.object(si, "OPT", Path(tempfile.gettempdir()) / "no-such-opt"):
            conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
            adapter = si.adapter_args(conf, "k", conf["INSTANCES"][0])
            self.assertNotIn("ADAPTER_MATRIX_RELAY_URL", self.env_of(adapter))
            self.assertNotIn(mount, adapter)
            self.assertNotIn("relay.key", si.gateway_unit(conf))
            conf = self.settings("MATRIX_TUNNEL_PKI=paired\nMATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
            adapter = si.adapter_args(conf, "k", conf["INSTANCES"][0])
            env = self.env_of(adapter)
            self.assertEqual((env["ADAPTER_MATRIX_RELAY_URL"], env["ADAPTER_MATRIX_RELAY_KEY_FILE"]),
                             ("http://127.0.0.1:%d" % conf["MATRIX_GATEWAY_PORT"], "/run/aibox-matrix/relay.key"))
            self.assertIn(mount, adapter)
            self.assertNotIn("ADAPTER_MATRIX_RELAY_URL", self.env_of(si.adapter_args(conf, "k")))
        unit = si.gateway_unit(conf)
        self.assertIn("LoadCredential=relay.key:%s\n" % si.relay_key(), unit)
        self.assertIn("Environment=MATRIX_TUNNEL_RELAY_KEY_FILE=%d/relay.key\n", unit)
        self.assertRaises(si.InstallError, self.settings, "MATRIX_TUNNEL_PKI=paired\nMATRIX_INSTANCES=office\n",
                          office=OFFICE + PAIRED + "ADAPTER_MATRIX_RELAY_URL=http://127.0.0.1:1\n")

    def test_core_installs_the_office_app_for_the_paired_adapter(self):
        error, adapter, installed = self.core_with_kit("MATRIX_UI_VERSION=office\n", kit_app={})
        self.assertIsNone(error)
        self.assertEqual(json.loads((installed / "manifest.json").read_text())["kind"], "vivesec-office-app")
        self.assertEqual(si.office_app_problem(installed), "")
        env = self.env_of(adapter)
        self.assertEqual((env["ADAPTER_UI_VERSION"], env["ADAPTER_UI_APP_DIR"]), ("office", "/ui-app"))
        self.assertIn("%s:/ui-app:ro" % installed, adapter)

    def test_a_kit_without_the_office_app_keeps_the_tile_on_latest(self):
        error, adapter, installed = self.core_with_kit("", installed=True)
        self.assertIsNone(error)
        # The bundle of an older kit would not match this kit's adapter: it goes, the folder is empty (404).
        self.assertFalse(installed.exists())
        env = self.env_of(adapter)
        self.assertEqual((env["ADAPTER_UI_VERSION"], env["ADAPTER_UI_APP_DIR"]), ("latest", ""))
        self.assertFalse(any(arg.endswith(":/ui-app:ro") for arg in adapter))
        # A UI version the kit cannot serve would leave the tile empty: nothing is started.
        error, adapter, _ = self.core_with_kit("MATRIX_UI_VERSION=office\n")
        self.assertRegex(str(error), "--office-app")
        self.assertIsNone(adapter)

    def test_core_refuses_a_broken_office_app(self):
        for kit_app in ({"kind": "vivesec-matrix-app"}, {"digest": "0" * 64}):
            error, adapter, installed = self.core_with_kit("MATRIX_UI_VERSION=office\n", kit_app=kit_app)
            self.assertIsInstance(error, si.InstallError)
            self.assertIsNone(adapter)
            self.assertFalse(installed.exists())

    def test_verify_checks_the_tile_of_the_paired_instance(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED + "MATRIX_UI_VERSION=office\n")
        conf["ONLY_INSTANCE"] = "office"

        def answers(ui_version, manifest_status):
            def http_status(url, **kwargs):
                if url.endswith("/api/v1/ui-version"):
                    return 200, ui_version
                if url.endswith("/api/v1/ui/app/manifest"):
                    return manifest_status, b""
                if url.endswith("/ui/scope"):
                    return 401, b""
                if url.endswith("/index/get/children"):
                    return 403, b""
                return 200, b""
            return http_status

        with tempfile.TemporaryDirectory() as tmp:
            opt = Path(tmp) / "opt"
            self.office_app(opt / "office-app")
            for ui_version, manifest_status, ok in ((b"office", 404, True), (b"latest", 404, False),
                                                    (b"office", 200, False)):
                with mock.patch.object(si, "ROOT", Path(tmp)), mock.patch.object(si, "OPT", opt), \
                        mock.patch.object(si, "stale_services", return_value=[]), \
                        mock.patch.object(si, "container_env", return_value=None), \
                        mock.patch.object(si, "http_status", side_effect=answers(ui_version, manifest_status)):
                    if ok:
                        si.phase_verify(conf)
                    else:
                        self.assertRaisesRegex(si.InstallError, "1 check", si.phase_verify, conf)
            (opt / "office-app" / "bundle.json").write_text("{}")
            with mock.patch.object(si, "ROOT", Path(tmp)), mock.patch.object(si, "OPT", opt), \
                    mock.patch.object(si, "stale_services", return_value=[]), \
                    mock.patch.object(si, "container_env", return_value=None), \
                    mock.patch.object(si, "http_status", side_effect=answers(b"office", 404)):
                self.assertRaisesRegex(si.InstallError, "1 check", si.phase_verify, conf)

    def test_core_keeps_an_instance_down_the_sign_in_service_does_not_serve(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
        conf["ONLY_INSTANCE"] = "office"
        for keys, apps in ((("identity-hs256.key", "service.key"), ["main", "office"]),
                           (("identity-hs256.key", "service.key", "link.key"), ["main"]),
                           (("identity-hs256.key", "service.key", "link.key"), None)):
            with tempfile.TemporaryDirectory() as tmp:
                root = self.core_root(tmp, keys)
                with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "replace_container") as replace, \
                        mock.patch.object(si, "auth_apps_running", return_value=apps), \
                        mock.patch.object(si, "http_status", return_value=(200, b"")):
                    self.assertRaises(si.InstallError, si.phase_core, conf)
                replace.assert_not_called()

    def test_core_starts_nothing_without_the_gpu_gate(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
        conf["ONLY_INSTANCE"] = "office"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.core_root(tmp)
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "replace_container") as replace, \
                    mock.patch.object(si, "auth_apps_running", return_value=["main", "office"]), \
                    mock.patch.object(si, "http_status", return_value=(0, b"")):
                self.assertRaisesRegex(si.InstallError, "--only gate", si.phase_core, conf)
            replace.assert_not_called()

    def test_core_starts_nothing_before_the_sign_in_keys_exist(self):
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE)
        conf["ONLY_INSTANCE"] = "office"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "auth").mkdir()
            (root / "auth" / "identity-hs256.key").write_text("k\n")
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "replace_container") as replace, \
                    mock.patch.object(si, "http_status", return_value=(200, b"")):
                self.assertRaises(si.InstallError, si.phase_core, conf)
            replace.assert_not_called()
            self.assertFalse((root / "auth" / "service.key").exists())

    def test_an_instance_run_leaves_the_machine_alone(self):
        def args(**values):
            return mock.Mock(**dict({"instance": None, "only": None}, **values))

        self.assertEqual(si.run_phases(args()), list(si.PHASES))
        self.assertEqual(si.run_phases(args(instance="office")), ["preflight", "firewall", "dirs", "core", "verify"])
        self.assertEqual(si.run_phases(args(instance="office", only="core")), ["core"])
        for phase in ("auth", "gate", "tunnel", "web", "images", "graph", "updater"):
            self.assertRaises(si.InstallError, si.run_phases, args(instance="office", only=phase))
        conf = self.settings("MATRIX_INSTANCES=office\n", office=OFFICE)
        conf["ONLY_INSTANCE"] = "office"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "secrets").mkdir()
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "machine_dirs") as machine:
                si.phase_dirs(conf)
            machine.assert_not_called()
            self.assertEqual(len((root / "instances" / "office" / "secrets" / "rag-api-key").read_text().strip()), 64)
            self.assertEqual(sorted(p.name for p in (root / "instances" / "office").iterdir()),
                             ["adapter", "rag", "secrets"])

    @unittest.skipUnless(os.name == "posix", "folder descriptors of the box")
    def test_an_instance_run_makes_the_updater_watch_its_folder(self):
        conf = self.settings("MATRIX_UPDATE=on\nMATRIX_UPDATE_URL=https://updates.example/m\n"
                             "MATRIX_INSTANCES=office\n", office=OFFICE)
        conf["ONLY_INSTANCE"] = "office"
        with tempfile.TemporaryDirectory() as tmp:
            root, units = Path(tmp) / "data", Path(tmp) / "units"
            (root / "secrets").mkdir(parents=True)
            units.mkdir()
            calls = []
            fake_run = lambda *args, **_: calls.append(args)  # noqa: E731
            with mock.patch.multiple(si, ROOT=root, UNIT_DIR=units, run=fake_run):
                si.phase_dirs(conf)
                self.assertEqual(calls, [])  # no updater set up: nothing to watch
                path_unit = units / "vivesec-matrix-updater-request.path"
                path_unit.write_text("[Path]\nPathExists=%s/adapter/updates/request.json\n" % root)
                # A link the Matrix adapter left in place of the office folder is replaced, never followed.
                (root / "instances" / "office" / "adapter" / "updates").symlink_to(Path(tmp))
                si.phase_dirs(conf)
            text = path_unit.read_text()
            self.assertIn("PathExists=%s/instances/office/adapter/updates/request.json" % root.as_posix(), text)
            self.assertIn("PathExists=%s/adapter/updates/request.json" % root.as_posix(), text)
            share = root / "instances" / "office" / "adapter" / "updates"
            self.assertTrue(share.is_dir() and not share.is_symlink())
            self.assertEqual(calls, [("systemctl", "daemon-reload"),
                                     ("systemctl", "restart", "vivesec-matrix-updater-request.path")])


class SharedCompanyProfileTest(unittest.TestCase):
    """R-K7: the instances share one company profile; their own ones are taken into it."""

    def settings(self, only=None):
        conf = si.settings("MATRIX_INSTANCES=office\n", env={}, read_instance={"office": OFFICE + PAIRED}.get)[0]
        if only:
            conf["ONLY_INSTANCE"] = only
        return conf

    def mounts_of(self, args):
        return [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]

    def test_every_adapter_mounts_the_one_folder(self):
        conf = self.settings()
        for instance in si.all_instances(conf):
            args = si.adapter_args(conf, "k", instance)
            self.assertIn("ADAPTER_COMPANY_DIR=/company", args)
            self.assertIn("%s:/company" % (si.ROOT / "company"), self.mounts_of(args))
        self.assertRaises(si.InstallError, si.settings, "ADAPTER_COMPANY_DIR=/tmp\n", {})

    @staticmethod
    def own_profile(root, value, fact_id):
        folder = root / "adapter" / "templates" / "company"
        folder.mkdir(parents=True)
        fact = {"id": fact_id, "group": "legal", "field": "name", "label": "", "value": value,
                "classification": "public", "state": "effective"}
        (folder / "profile.json").write_text(json.dumps({"revision": 2, "facts": [fact]}), encoding="utf-8")
        return folder / "profile.json"

    def test_the_own_profiles_are_taken_in_once_the_matrix_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = self.own_profile(root, "FenyĹ‘liget Kft.", "a" * 16)
            self.own_profile(root / "instances" / "office", "MĂˇs Kft.", "b" * 16)
            before = main.read_bytes()
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "log") as log:
                # An --instance run of the Office AI still takes the Matrix's profile first.
                si.prepare_company(self.settings(only="office"))
                si.prepare_company(self.settings())
            lines = [call.args[0] for call in log.call_args_list]
            self.assertEqual(lines, ["COMPANY_PROFILE main: 1 facts taken (0 as drafts), 0 already there",
                                     "COMPANY_PROFILE office: 1 facts taken (1 as drafts), 0 already there",
                                     "COMPANY_PROFILE main: nothing new", "COMPANY_PROFILE office: nothing new"])
            shared = json.loads((root / "company" / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual([(f["value"], f["state"]) for f in shared["facts"]],
                             [("FenyĹ‘liget Kft.", "effective"), ("MĂˇs Kft.", "draft")])
            self.assertEqual(main.read_bytes(), before)
            if os.name == "posix":
                self.assertEqual((root / "company").stat().st_mode & 0o777, 0o700)

    def test_no_own_profile_no_tool_and_a_bad_one_does_not_stop_the_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "run") as run:
                si.prepare_company(self.settings())
            run.assert_not_called()
            self.assertTrue((root / "company").is_dir())
            self.own_profile(root, "x", "c" * 16).write_text("{broken", encoding="utf-8")
            with mock.patch.object(si, "ROOT", root), mock.patch.object(si, "log") as log:
                si.prepare_company(self.settings())
            self.assertIn("COMPANY_PROFILE_WARN", log.call_args_list[-1].args[0])
            self.assertFalse((root / "company" / "profile.json").exists())
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "company").write_text("not a folder")
            with mock.patch.object(si, "ROOT", Path(tmp)):
                self.assertRaisesRegex(si.InstallError, "not a folder", si.prepare_company, self.settings())


class GpuGateConfigTest(unittest.TestCase):
    def test_the_gate_runs_on_loopback_in_front_of_the_ollama(self):
        conf, _ = si.settings("MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n", env={})
        unit = si.gate_unit(conf)
        self.assertIn("Environment=MATRIX_GPU_GATE_PORT=8094 MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:11435\n", unit)
        self.assertIn("Environment=MATRIX_GPU_GATE_GRACE=2 MATRIX_GPU_GATE_MAX_WAIT=240\n", unit)
        self.assertIn("ExecStart=/usr/bin/python3 -I -B /opt/vivesec-matrix/model_gate/gate.py\n", unit)
        for line in ("DynamicUser=yes", "Restart=always", "IPAddressDeny=any", "IPAddressAllow=localhost"):
            self.assertIn(line + "\n", unit)
        self.assertLess(si.PHASES.index("gate"), si.PHASES.index("core"))

    def test_unclear_gate_values_stop(self):
        conf, _ = si.settings("MATRIX_GPU_GATE_GRACE=0.5\nMATRIX_GPU_GATE_MAX_WAIT=60\n", env={})
        self.assertEqual((conf["MATRIX_GPU_GATE_GRACE"], conf["MATRIX_GPU_GATE_MAX_WAIT"]), ("0.5", "60"))
        for line in ("MATRIX_GPU_GATE_GRACE=-1", "MATRIX_GPU_GATE_GRACE=soon", "MATRIX_GPU_GATE_MAX_WAIT=0",
                     "MATRIX_GPU_GATE_MAX_WAIT=7200", "MATRIX_GPU_GATE_PORT=8088", "MATRIX_GPU_GATE_PORT=11434",
                     "MATRIX_GPU_GATE_PORT=x"):
            self.assertRaises(si.InstallError, si.settings, line + "\n", {})

    def test_slots_reach_the_gate_the_own_ollama_and_the_adapters(self):
        own = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n"
        conf, warnings = si.settings(own, env={})
        self.assertEqual((4, 3, 1, 2), (conf["MATRIX_GPU_GATE_SLOTS"], conf["MATRIX_GPU_GATE_MAX_TASK"],
                                        conf["MATRIX_GPU_GATE_MAX_BACKGROUND"], conf["MATRIX_HEAVY_WORKERS"]))
        self.assertIn("Environment=MATRIX_GPU_GATE_SLOTS=4 MATRIX_GPU_GATE_MAX_TASK=3 "
                      "MATRIX_GPU_GATE_MAX_BACKGROUND=1\n", si.gate_unit(conf))
        self.assertIn("OLLAMA_NUM_PARALLEL=4", si.ollama_args(conf))
        args = si.adapter_args(conf, "k")
        for item in ("ADAPTER_GPU_SLOTS=4", "ADAPTER_GPU_MAX_BACKGROUND=1", "ADAPTER_HEAVY_WORKERS=2"):
            self.assertIn(item, args)
        # Limits above the shared slots are cut to them.
        conf, _ = si.settings(own + "MATRIX_GPU_GATE_SLOTS=2\nMATRIX_GPU_GATE_MAX_TASK=5\n", env={})
        self.assertEqual((2, 1), (conf["MATRIX_GPU_GATE_SLOTS"], conf["MATRIX_GPU_GATE_MAX_TASK"]))
        # A shared Ollama is not ours to reconfigure: one call at a time, with a warning when asked for more.
        conf, warnings = si.settings("", env={})
        self.assertEqual((1, []), (conf["MATRIX_GPU_GATE_SLOTS"], warnings))
        conf, warnings = si.settings("MATRIX_GPU_GATE_SLOTS=3\n", env={})
        self.assertEqual(1, conf["MATRIX_GPU_GATE_SLOTS"])
        self.assertTrue(any("MATRIX_GPU_GATE_SLOTS=3 -> 1" in warning for warning in warnings))
        for line in ("MATRIX_GPU_GATE_SLOTS=0", "MATRIX_GPU_GATE_SLOTS=17", "MATRIX_GPU_GATE_SLOTS=many",
                     "MATRIX_GPU_GATE_MAX_TASK=0", "MATRIX_GPU_GATE_MAX_BACKGROUND=", "MATRIX_HEAVY_WORKERS=9"):
            self.assertRaises(si.InstallError, si.settings, own + line + "\n", {})
    def test_front_requires_the_client_certificate_and_sets_the_trust_headers(self):
        conf, _ = si.settings("", env={})
        text = si.front_conf(conf, "f" * 64)
        self.assertIn("listen 7476 ssl;", text)
        self.assertIn("ssl_verify_client on;", text)
        self.assertIn('proxy_set_header X-Matrix-Forward-Key "%s";' % ("f" * 64), text)
        self.assertIn("proxy_set_header X-Matrix-Client-Verify $ssl_client_verify;", text)
        self.assertIn("location ^~ /api/v1/matrix/", text)
        self.assertIn("location / { return 404; }", text)

    def test_gateway_unit_takes_its_keys_as_credentials(self):
        conf, _ = si.settings("", env={})
        unit = si.gateway_unit(conf)
        self.assertIn("DynamicUser=yes", unit)
        self.assertEqual(unit.count("LoadCredential="), 3)
        self.assertIn("MATRIX_TUNNEL_FORWARD_KEY_FILE=%d/forward.key", unit)
        self.assertIn("Environment=MATRIX_TUNNEL_APPS= MATRIX_TUNNEL_ROOM_CHOICE=off\n", unit)

    def test_gateway_routes_the_further_apps_and_names_them(self):
        conf, warnings = si.settings('MATRIX_INSTANCES=office\nMATRIX_TUNNEL_ROOM_CHOICE=Query\n'
                                     'MATRIX_APP_LABELS="main=Matrix AI, office = Iroda  AI"\n',
                                     env={}, read_instance={"office": OFFICE}.get)
        unit = si.gateway_unit(conf)
        self.assertIn("Environment=MATRIX_TUNNEL_APPS=office=http://127.0.0.1:8188 MATRIX_TUNNEL_ROOM_CHOICE=query\n",
                      unit)
        self.assertIn('Environment="MATRIX_APP_LABELS=main=Matrix AI,office=Iroda AI"\n', unit)
        self.assertEqual(InstancesTest.env_of(None, si.ui_args(conf))["MATRIX_APP_LABELS"],
                         "main=Matrix AI,office=Iroda AI")
        conf, warnings = si.settings("MATRIX_TUNNEL_ROOM_CHOICE=always\n", env={})
        self.assertEqual(conf["MATRIX_TUNNEL_ROOM_CHOICE"], "off")
        self.assertIn("unknown MATRIX_TUNNEL_ROOM_CHOICE='always' -> off", warnings)
        for labels in ("legal=Legal", "main", "main=a,main=b", 'main=50%', "main=" + "x" * 41, "main=$HOME"):
            self.assertRaisesRegex(si.InstallError, "MATRIX_APP_LABELS", si.settings,
                                   "MATRIX_APP_LABELS='%s'\n" % labels, {})

    def test_the_front_can_take_the_own_pairing_certificate(self):
        self.assertRaisesRegex(si.InstallError, "no instance", si.settings, "MATRIX_TUNNEL_PKI=paired\n", {})
        conf, _ = si.settings("MATRIX_TUNNEL_PKI=paired\nMATRIX_INSTANCES=office\n", env={},
                              read_instance={"office": OFFICE + PAIRED}.get)
        script = si.pki_sync_script(conf)
        self.assertIn("SRC=%s\n" % (si.ROOT / "instances" / "office" / "adapter" / "pki"), script)
        self.assertIn('[ -f "$SRC/initialized" ] && [ ! -L "$SRC/initialized" ] || drop "not paired"', script)
        self.assertNotIn(si.PARTNER_ADAPTER_UNIT, script)
        # The container writes that folder: a link in it is never followed.
        self.assertIn('[ -s "$SRC/$f" ] && [ ! -L "$SRC/$f" ] || drop', script)
        conf, _ = si.settings("MATRIX_TUNNEL_PKI=partner-dev\n", env={})
        script = si.pki_sync_script(conf)
        self.assertIn("SRC=%s\n" % si.PARTNER_PKI, script)
        self.assertIn("systemctl is-active --quiet %s || drop" % si.PARTNER_ADAPTER_UNIT, script)


class VideoInstallerTest(unittest.TestCase):
    def test_status_flag_and_vault_docker_restart_dependencies(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\nMATRIX_VAULT=on\n", env={})
        unit = si.video_proxy_unit(conf)
        self.assertIn("Requires=aibox-vault.service", unit)
        self.assertIn("After=aibox-vault.service", unit)
        self.assertIn("PartOf=docker.service", unit)
        self.assertIn("WantedBy=multi-user.target docker.service", unit)
        with mock.patch.object(si, "load_settings", return_value=conf), \
                mock.patch.object(si, "status") as status:
            self.assertEqual(si.main(["--status"]), 0)
            status.assert_called_once_with(conf)

    def test_old_kit_detection_ignores_incomplete_swaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            self.assertFalse(video_proxy.obsolete_kit(kit))
            (kit / "KIT.json").write_text("{}")
            self.assertFalse(video_proxy.obsolete_kit(kit))
            spark = kit / "src" / "scripts" / "spark"
            spark.mkdir(parents=True)
            (spark / "spark_install.py").write_text("# old")
            self.assertTrue(video_proxy.obsolete_kit(kit))
            (spark / "video_proxy.py").write_text("# new")
            self.assertFalse(video_proxy.obsolete_kit(kit))
            (kit / "KIT.json").write_text("{")
            self.assertFalse(video_proxy.obsolete_kit(kit))

    @unittest.skipUnless(os.name == "posix", "cleanup locking and systemd are Linux-only")
    def test_cleanup_is_idempotent_and_preserves_data_and_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            unit = base / "video.service"
            dropin = base / "video.service.d" / "vault.conf"
            proxy = base / "video-proxy.py"
            data = base / "data"
            data.mkdir()
            (data / "index").write_text("keep")
            (data / "key").write_text("keep")
            unit.write_text("unit")
            dropin.parent.mkdir()
            dropin.write_text("dropin")
            proxy.write_text("proxy")
            calls = []
            parked = "vivesec-video-prev-20261223-123456"
            existing = {video_proxy.CONTAINER: True, parked: True}
            real_open = os.open

            def open_lock(path, flags, mode=0o777):
                return real_open(str(base / "lock") if path == "/run/vivesec-video-cleanup.lock" else path,
                                 flags, mode)

            def command(args, **kwargs):
                calls.append(args)
                code, out, err = 0, "", ""
                if args[:3] == ["docker", "container", "inspect"]:
                    if existing.get(args[-1]):
                        out = "true\n"
                    else:
                        code, err = 1, "Error: No such container"
                elif args[:2] == ["docker", "ps"]:
                    out = parked + "\nvivesec-video-prev-other\n"
                elif args[:2] == ["docker", "rm"]:
                    existing[args[-1]] = False
                elif args[:2] in (["systemctl", "is-active"], ["systemctl", "is-enabled"]):
                    code = 1
                return subprocess.CompletedProcess(args, code, out, err)

            with mock.patch.multiple(video_proxy, UNIT_PATH=unit, DROPIN=dropin, PROXY_PATH=proxy), \
                    mock.patch.object(video_proxy.os, "open", side_effect=open_lock), \
                    mock.patch.object(video_proxy.subprocess, "run", side_effect=command):
                video_proxy.cleanup()
                video_proxy.cleanup()
            self.assertEqual(calls.count(["docker", "stop", "-t", "30", video_proxy.CONTAINER]), 1)
            self.assertEqual(calls.count(["docker", "rm", video_proxy.CONTAINER]), 1)
            self.assertEqual(calls.count(["docker", "rm", parked]), 1)
            self.assertNotIn(["docker", "rm", "vivesec-video-prev-other"], calls)
            self.assertFalse(unit.exists())
            self.assertFalse(proxy.exists())
            self.assertEqual((data / "index").read_text(), "keep")
            self.assertEqual((data / "key").read_text(), "keep")

    @unittest.skipUnless(os.name == "posix" and getattr(os, "geteuid", lambda: -1)() == 0,
                         "the real ownership and mode changes require root on Linux")
    def test_key_is_stable_private_and_data_is_uid_private(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\n", env={})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(si, "ROOT", Path(tmp)):
            (Path(tmp) / "secrets").mkdir()
            instance = si.video_instance(conf)
            si.prepare_video_files(instance)
            key = si.video_key(instance)
            first = key.read_text().strip()
            self.assertRegex(first, r"^[0-9a-f]{64}$")
            self.assertEqual(os.stat(key).st_uid, 0)
            self.assertEqual(os.stat(key).st_mode & 0o777, 0o600)
            self.assertEqual(si.video_env_file(instance).read_text(), "VIDEO_KEY=" + first + "\n")
            self.assertEqual(os.stat(si.video_data(instance)).st_uid, 65534)
            self.assertEqual(os.stat(si.video_data(instance)).st_mode & 0o777, 0o700)
            si.prepare_video_files(instance)
            self.assertEqual(key.read_text().strip(), first)

    def test_actual_docker_run_has_isolation_limits_and_no_key_in_arguments(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\nMATRIX_VIDEO_THREADS=12\n"
                              "ADAPTER_VIDEO_MAX_BYTES=200000000\nADAPTER_VIDEO_MAX_SECONDS=500\n", env={})
        image_id = "sha256:" + "a" * 64
        info = {"video_image": True, "images": [{"name": "vivesec-video", "id": image_id}]}
        calls = []

        def fake_run(*args, **kwargs):
            calls.append(args)
            code = 1 if args[:4] == ("docker", "container", "inspect", si.VIDEO_CONTAINER) else 0
            return subprocess.CompletedProcess(args, code, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.multiple(si, ROOT=base / "data", UNIT_DIR=base / "units",
                                     VIDEO_PROXY=base / "opt" / "video-proxy.py",
                                     INSTALLED_KIT=si.KIT,
                                     kit_info=lambda: info, release_image=lambda *a: image_id,
                                     prepare_video_files=lambda instance: None,
                                     wait_for=lambda *args: None, run=fake_run), \
                    mock.patch.dict(os.environ, {"AIBOX_CLAMAV_MAX_MB": "300"}):
                si.phase_video(conf)
                command = next(call for call in calls if call[:3] == ("docker", "run", "-d"))
                self.assertEqual(list(command[5:-1]), si.video_args(conf))
                self.assertEqual(command[-1], "vivesec-video:latest")
                self.assertIn("--network", command)
                self.assertEqual(command[command.index("--network") + 1], "none")
                self.assertNotIn("-p", command)
                self.assertIn("--read-only", command)
                self.assertIn("65534:65534", command)
                self.assertIn("--cap-drop", command)
                self.assertIn("no-new-privileges", command)
                self.assertIn(str(si.VIDEO_MEMORY), command)
                self.assertIn("512", command)
                self.assertIn("--cpus", command)
                self.assertIn("--restart", command)
                self.assertIn("--env-file", command)
                self.assertNotIn("VIDEO_KEY=", " ".join(command))
                self.assertIn("VIDEO_THREADS=12", command)
                self.assertIn("VIDEO_MAX_BYTES=200000000", command)
                self.assertIn("VIDEO_MAX_SECONDS=500", command)
                self.assertEqual((base / "data" / "state" / "video-instance").read_text().strip(), "main")
                unit = (base / "units" / si.VIDEO_UNIT).read_text()
                self.assertIn("PartOf=docker.service", unit)
                self.assertIn("WantedBy=multi-user.target docker.service", unit)
                self.assertIn(" 8087", unit)
                self.assertFalse(any(call and call[0] == "nft" for call in calls))

    def test_selected_instance_gets_key_file_and_shared_limits_only(self):
        office = ("MATRIX_RAG_PORT=8190\nMATRIX_ADAPTER_PORT=8188\nMATRIX_UI_PORT=8180\n"
                  "ADAPTER_VIDEO_MAX_BYTES=190000000\nADAPTER_VIDEO_MAX_SECONDS=300\n")
        conf, _ = si.settings("MATRIX_INSTANCES=office\nMATRIX_VIDEO=office\n", env={},
                              read_instance=lambda _: office)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(si, "ROOT", Path(tmp)):
            instance = si.video_instance(conf)
            key = si.video_key(instance)
            key.parent.mkdir(parents=True)
            key.write_text("a" * 64)
            selected = si.adapter_args(conf, "rag", instance)
            other = si.adapter_args(conf, "rag", si.main_instance(conf))
            self.assertIn("ADAPTER_VIDEO=on", selected)
            self.assertIn("ADAPTER_VIDEO_DIR=/data/videos", selected)
            self.assertIn("%s:/run/aibox-video/video.key:ro" % key, selected)
            self.assertFalse(any("ADAPTER_VIDEO=" in item for item in other))
            self.assertIn("VIDEO_MAX_BYTES=190000000", si.video_args(conf))
            self.assertIn("VIDEO_MAX_SECONDS=300", si.video_args(conf))
            self.assertNotIn("a" * 64, " ".join(selected + si.video_args(conf)))

    def test_clamav_limit_and_release_metadata_fail_closed(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\nADAPTER_VIDEO_MAX_BYTES=314572801\n", env={})
        self.assertIn("below the video limit", si.video_clamav_problem(conf, {"AIBOX_CLAMAV_MAX_MB": "300"}))
        self.assertIsNone(si.video_clamav_problem(conf, {"AIBOX_CLAMAV_MAX_MB": "301"}))
        self.assertIn("1..4000", si.video_clamav_problem(conf, {"AIBOX_CLAMAV_MAX_MB": "bad"}))
        info = {"video_image": False, "images": [{"name": "vivesec-rag", "id": "sha256:" + "a" * 64}]}
        with mock.patch.object(si, "kit_info", return_value=info), \
                mock.patch.object(si, "INSTALLED_KIT", si.KIT), \
                mock.patch.object(si, "video_clamav_problem", return_value=None):
            self.assertRaisesRegex(si.InstallError, "video_image=true", si.phase_video, conf)

    def test_source_build_checks_local_docker_storage_before_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.CompletedProcess([], 0, tmp + "\n", "")
            with mock.patch.object(si, "run", return_value=result), \
                    mock.patch.object(si.shutil, "disk_usage", return_value=mock.Mock(free=si.VIDEO_BUILD_FREE - 1)), \
                    mock.patch.dict(os.environ, {"DOCKER_HOST": "unix:///var/run/docker.sock"}):
                self.assertIn("16 GiB", si.video_build_space_problem())
            with mock.patch.dict(os.environ, {"DOCKER_HOST": "tcp://example:2375"}):
                self.assertIn("local Docker", si.video_build_space_problem())

    def test_off_removes_runtime_and_keeps_data(self):
        conf, _ = si.settings("", env={})
        calls = []

        def fake_run(*args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, unit = base / "data", base / "units"
            (root / "state").mkdir(parents=True)
            (root / "state" / "video-instance").write_text("main")
            (root / "video").mkdir()
            unit.mkdir()
            (unit / si.VIDEO_UNIT).write_text("old")
            with mock.patch.multiple(si, ROOT=root, UNIT_DIR=unit, VIDEO_PROXY=base / "proxy", run=fake_run), \
                    mock.patch.object(si, "log") as log:
                si.phase_video(conf)
                self.assertTrue((root / "video").is_dir())
                self.assertFalse((unit / si.VIDEO_UNIT).exists())
                self.assertTrue(any("data kept at" in call.args[0] for call in log.call_args_list))
                self.assertIn(("docker", "stop", "-t", "30", si.VIDEO_CONTAINER), calls)
                self.assertIn(("docker", "rm", si.VIDEO_CONTAINER), calls)

    def test_failed_start_restores_previous_container_and_proxy_unit(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\n", env={})
        image_id = "sha256:" + "a" * 64
        info = {"video_image": True, "images": [{"name": "vivesec-video", "id": image_id}]}
        calls = []

        def fake_run(*args, **kwargs):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            units = base / "units"
            units.mkdir()
            (units / si.VIDEO_UNIT).write_text("previous unit")
            with mock.patch.multiple(si, ROOT=base / "data", UNIT_DIR=units, VIDEO_PROXY=base / "proxy",
                                     INSTALLED_KIT=si.KIT,
                                     kit_info=lambda: info, release_image=lambda *a: image_id,
                                     prepare_video_files=lambda instance: None, run=fake_run), \
                    mock.patch.object(si, "wait_for", side_effect=si.InstallError("health failed")), \
                    mock.patch.dict(os.environ, {"AIBOX_CLAMAV_MAX_MB": "300"}):
                self.assertRaisesRegex(si.InstallError, "health failed", si.phase_video, conf)
                self.assertEqual((units / si.VIDEO_UNIT).read_text(), "previous unit")
                self.assertTrue(any(call[:2] == ("docker", "start") and "-prev-" not in call[-1]
                                    for call in calls))
                self.assertIn(("docker", "stop", "-t", "30", si.VIDEO_CONTAINER), calls)
                self.assertIn(("docker", "rm", si.VIDEO_CONTAINER), calls)

    def test_live_and_persistent_network_proof_rejects_bridge(self):
        conf, _ = si.settings("MATRIX_VIDEO=main\n", env={})
        host = {"NetworkMode": "none", "PortBindings": {}, "Privileged": False, "PidMode": "",
                "CapAdd": None, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
                "ReadonlyRootfs": True, "Memory": si.VIDEO_MEMORY, "PidsLimit": 512,
                "Tmpfs": {"/tmp": "rw,nosuid,nodev,size=2g"},
                "NanoCpus": 10000000000, "RestartPolicy": {"Name": "unless-stopped"}}
        fields = {"host": json.dumps(host), "networks": json.dumps({"none": {"IPAddress": ""}}),
                  "mounts": json.dumps([{"Destination": "/data", "Source": str(si.ROOT / "video"), "RW": True}]),
                  "pid": "123", "user": "65534:65534"}
        with mock.patch.object(si, "video_inspect", side_effect=lambda field: fields[field]), \
                mock.patch.object(si, "video_uses_host_netns", return_value=False), \
                mock.patch.object(si, "lan_addresses", return_value=["192.168.10.2"]), \
                mock.patch.object(si, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.assertEqual(si.video_isolation_problems(conf), [])
            command = run.call_args.args
            self.assertIn("docker", command)
            self.assertIn("/sys/class/net", command[5])
            self.assertIn("192.168.10.2", command[-1])
            host["NetworkMode"] = "bridge"
            fields["host"] = json.dumps(host)
            self.assertTrue(any("network mode" in item for item in si.video_isolation_problems(conf)))
            host["NetworkMode"] = "none"
            fields["host"] = json.dumps(host)
            run.return_value = subprocess.CompletedProcess([], 1, "", "")
            self.assertTrue(any("probe failed" in item for item in si.video_isolation_problems(conf)))

    def test_loopback_relay_streams_both_directions_and_half_closes(self):
        client, ingress = socket.socketpair()
        egress, service = socket.socketpair()
        worker = threading.Thread(target=video_proxy.relay, args=(ingress, egress), daemon=True)
        try:
            client.settimeout(3)
            service.settimeout(3)
            worker.start()
            client.sendall(b"upload")
            client.shutdown(socket.SHUT_WR)
            self.assertEqual(service.recv(64), b"upload")
            self.assertEqual(service.recv(64), b"")
            service.sendall(b"response")
            service.shutdown(socket.SHUT_WR)
            self.assertEqual(client.recv(64), b"response")
            self.assertEqual(client.recv(64), b"")
            worker.join(3)
            self.assertFalse(worker.is_alive())
        finally:
            for sock in (client, ingress, egress, service):
                sock.close()

    def test_proxy_refuses_host_namespace_or_a_replaced_container(self):
        target = mock.Mock(st_dev=1, st_ino=2)
        host = mock.Mock(st_dev=1, st_ino=2)
        with mock.patch.object(video_proxy, "container_pid", return_value=123), \
                mock.patch.object(video_proxy.os, "open", return_value=42), \
                mock.patch.object(video_proxy.os, "fstat", return_value=target), \
                mock.patch.object(video_proxy.os, "stat", return_value=host), \
                mock.patch.object(video_proxy.os, "close"), \
                mock.patch.object(video_proxy.socket, "create_connection") as connect:
            self.assertRaises(RuntimeError, video_proxy.connect_container)
            connect.assert_not_called()
        host.st_ino = 1
        with mock.patch.object(video_proxy, "container_pid", side_effect=[123, 124]), \
                mock.patch.object(video_proxy.os, "open", return_value=42), \
                mock.patch.object(video_proxy.os, "fstat", return_value=target), \
                mock.patch.object(video_proxy.os, "stat", return_value=host), \
                mock.patch.object(video_proxy.os, "close"), \
                mock.patch.object(video_proxy.socket, "create_connection") as connect:
            self.assertRaises(RuntimeError, video_proxy.connect_container)
            connect.assert_not_called()

    def test_proxy_drops_its_rights_before_it_talks_to_the_container(self):
        calls = mock.Mock()
        calls.setns.return_value = 0
        with mock.patch.object(video_proxy, "container_pid", return_value=123), \
                mock.patch.object(video_proxy.os, "open", return_value=42), \
                mock.patch.object(video_proxy.os, "fstat", return_value=mock.Mock(st_dev=1, st_ino=2)), \
                mock.patch.object(video_proxy.os, "stat", return_value=mock.Mock(st_dev=1, st_ino=1)), \
                mock.patch.object(video_proxy.os, "close"), \
                mock.patch.object(video_proxy.ctypes, "CDLL", return_value=calls), \
                mock.patch.object(video_proxy, "drop_privileges", calls.drop), \
                mock.patch.object(video_proxy.socket, "create_connection", calls.connect):
            video_proxy.connect_container()
        self.assertEqual(["setns", "drop", "connect"], [c[0] for c in calls.mock_calls])

    def test_proxy_can_return_an_early_refusal_before_upload_eof(self):
        client, ingress = socket.socketpair()
        egress, service = socket.socketpair()
        worker = threading.Thread(target=video_proxy.relay, args=(ingress, egress), daemon=True)
        try:
            client.settimeout(3)
            service.settimeout(3)
            worker.start()
            client.sendall(b"partial")
            self.assertEqual(service.recv(64), b"partial")
            service.sendall(b"refused")
            self.assertEqual(client.recv(64), b"refused")
            client.shutdown(socket.SHUT_WR)
            service.shutdown(socket.SHUT_WR)
            worker.join(3)
            self.assertFalse(worker.is_alive())
        finally:
            for sock in (client, ingress, egress, service):
                sock.close()


class WebFrontTest(unittest.TestCase):
    BASE = "MATRIX_WEB_PORT=9443\nMATRIX_WEB_DNS=spark-one\nMATRIX_WEB_IPS=192.168.0.161\n"

    def settings(self, text, **files):
        return si.settings(text, env={}, read_instance=files.get)

    def test_video_only_relaxes_exact_upload_and_streams_playback(self):
        off, _ = self.settings(self.BASE)
        self.assertNotIn("location = /api/v1/ui/store/upload", si.web_conf(off))
        conf, _ = self.settings(self.BASE + "MATRIX_VIDEO=main\nADAPTER_VIDEO_MAX_BYTES=209715200\n")
        text = si.web_conf(conf)
        self.assertIn("client_max_body_size 64m;", text)
        self.assertEqual(text.count("client_max_body_size 210763776;"), 1)
        self.assertIn("location = /api/v1/ui/store/upload {", text)
        self.assertIn('location ~ "^/api/v1/ui/video/[0-9a-f]{32}/stream$" {', text)
        video = si.web_video_locations(conf, "main")
        self.assertEqual(video.count("proxy_request_buffering off;"), 2)
        self.assertEqual(video.count("proxy_buffering off;"), 2)
        self.assertEqual(video.count("proxy_read_timeout 7200s;"), 2)
        self.assertIn('proxy_set_header VVS-User "";', video)

    def test_the_web_front_is_off_unless_a_port_is_given_and_unclear_values_stop(self):
        conf, warnings = self.settings("")
        self.assertIsNone(conf["MATRIX_WEB_PORT"])
        conf, warnings = self.settings(self.BASE)
        self.assertEqual((conf["MATRIX_WEB_PORT"], conf["MATRIX_WEB_PKI"], conf["MATRIX_WEB_DNS"],
                          conf["MATRIX_WEB_IPS"]), (9443, "own", ["spark-one"], ["192.168.0.161"]))
        conf, warnings = self.settings(self.BASE + "MATRIX_WEB_PKI=letsencrypt\n")
        self.assertIsNone(conf["MATRIX_WEB_PORT"])
        self.assertTrue(any("MATRIX_WEB_PKI" in warning for warning in warnings))
        # 8443 is the Dokumentum AI's while it is on the box; 7476 the tunnel's.
        for bad in ("MATRIX_WEB_PORT=8443\n", "MATRIX_WEB_PORT=7476\n", "MATRIX_WEB_PORT=8080\n",
                    "MATRIX_WEB_PORT=https\n", "MATRIX_WEB_DNS='bad_name'\n", "MATRIX_WEB_DNS=-x\n",
                    "MATRIX_WEB_IPS=192.168.0.300\n", "MATRIX_WEB_IPS=fe80::1\n"):
            self.assertRaises(si.InstallError, self.settings, self.BASE + bad)
        office = OFFICE.replace("MATRIX_UI_PORT=8180", "MATRIX_UI_PORT=9443")
        self.assertRaises(si.InstallError, self.settings, self.BASE + "MATRIX_INSTANCES=office\n", office=office)

    def test_one_port_serves_every_instance_and_strips_the_integration_headers(self):
        conf, _ = self.settings(self.BASE + "MATRIX_INSTANCES=office\n", office=OFFICE + PAIRED)
        text = si.web_conf(conf)
        self.assertIn("listen 9443 ssl default_server;", text)
        self.assertIn("return 444;", text)
        self.assertIn("server_name spark-one 192.168.0.161;", text)
        self.assertIn("default 127.0.0.1:8080;", text)
        self.assertIn("office 127.0.0.1:8180;", text)
        for app in ("main", "office"):
            self.assertIn("location = /_app/%s {" % app, text)
            self.assertIn('"matrix_app=%s; Path=/; Max-Age=31536000; Secure; SameSite=Lax"' % app, text)
        self.assertIn('proxy_set_header X-Matrix-Web-Apps "main,office";', text)
        for header in ("VVS-User", "VVS-Drive", "VVS-Other-Drives", "VVS-Session", "VVS-Identity", "Forwarded"):
            self.assertIn('proxy_set_header %s "";' % header, text)
        self.assertIn('proxy_set_header Host "$host:9443";', text)
        self.assertIn("location = /matrix-ca.cer {", text)
        # nginx workers (www-data) cannot enter the 0700 /etc/vivesec-matrix.
        self.assertNotIn("alias /etc/vivesec-matrix", text)
        self.assertIn('"$request_method $uri"', text)
        # Shared host: a Strict-Transport-Security header would bind the Dokumentum AI's names too.
        self.assertNotIn("Strict-Transport-Security", text)
        # Every location with its own add_header repeats the security headers.
        self.assertEqual(text.count("X-Frame-Options DENY"), 1 + 2 + 1)
        conf, _ = self.settings(self.BASE + "MATRIX_WEB_PKI=files\n")
        self.assertNotIn("matrix-ca.cer", si.web_conf(conf))

    def test_the_dev_firewall_lets_in_the_open_ports_only(self):
        conf, _ = self.settings(self.BASE + "MATRIX_TUNNEL_FIREWALL=dropin-dev\nMATRIX_TUNNEL_PKI=files\n")
        self.assertEqual(si.firewall_rules(conf), [(7476, si.FIREWALL_COMMENT), (9443, si.FIREWALL_WEB_COMMENT)])
        helper = si.firewall_helper(conf)
        self.assertIn("add 7476 vivesec-matrix-tunnel\nadd 9443 vivesec-matrix-web\n", helper)
        self.assertIn("insert rule inet vivesec_prep_v2 input ip saddr @lan4 tcp dport $1", helper)
        conf, _ = self.settings(self.BASE)
        self.assertEqual(si.firewall_rules(conf), [(9443, si.FIREWALL_WEB_COMMENT)])
        self.assertEqual(si.firewall_rules(self.settings("")[0]), [])

    def test_a_web_front_added_later_still_waits_for_the_volume(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for vault in ("on", "off"):
            units = tmp / vault
            conf, _ = self.settings(self.BASE + "MATRIX_VAULT=%s\n" % vault)
            with mock.patch.multiple(si, UNIT_DIR=units, WEB_DIR=tmp / "web", WEB_TLS=tmp / "tls",
                                     WEB_ADDRESSES=tmp / "addresses", web_certificate=mock.DEFAULT,
                                     firewall=mock.DEFAULT, run=mock.DEFAULT, pem_fingerprint=mock.DEFAULT):
                si.phase_web(conf)
            dropin = units / (si.WEB_UNIT + ".d") / si.VAULT_DROPIN
            self.assertEqual(dropin.is_file(), vault == "on")
            self.assertFalse((units / si.WEB_REFRESH_TIMER).exists())  # MATRIX_WEB_IPS given: fixed

    def test_unset_ips_mean_the_box_s_addresses_now_and_later(self):
        base = "MATRIX_WEB_PORT=9443\nMATRIX_WEB_DNS=spark-one\n"
        with mock.patch.object(si, "lan_addresses", return_value=["192.168.0.223"]):
            conf, _ = self.settings(base)
        self.assertEqual((conf["WEB_IPS_AUTO"], conf["MATRIX_WEB_IPS"]), (True, ["192.168.0.223"]))
        self.assertIn(r"server_name spark-one 192.168.0.223 ~^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$;", si.web_conf(conf))
        self.assertTrue(si.web_follows_addresses(conf))
        self.assertFalse(si.web_follows_addresses(self.settings(self.BASE)[0]))
        self.assertNotIn("~^", si.web_conf(self.settings(self.BASE)[0]))
        with mock.patch.object(si, "lan_addresses", return_value=[]):
            self.assertFalse(si.web_follows_addresses(self.settings(base + "MATRIX_WEB_PKI=files\n")[0]))
        units = si.web_refresh_units()
        self.assertIn("ExecStart=/usr/bin/python3 -S -B /opt/vivesec-matrix-kit/src/scripts/spark/spark_install.py "
                      "web-refresh", units[si.WEB_REFRESH_UNIT])
        self.assertIn("OnUnitActiveSec=60s", units[si.WEB_REFRESH_TIMER])

    def test_the_certificate_follows_a_new_address_once(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / "tls" / "ca").mkdir(parents=True)
        with mock.patch.object(si, "lan_addresses", return_value=["192.168.0.50"]):
            conf, _ = self.settings("MATRIX_WEB_PORT=9443\n")
        with mock.patch.multiple(si, WEB_TLS=tmp / "tls", WEB_ADDRESSES=tmp / "addresses", WEB_PKI=tmp / "pki",
                                 web_certificate=mock.DEFAULT, run=mock.DEFAULT, pem_fingerprint=mock.DEFAULT) as m:
            (tmp / "addresses").write_text("192.168.0.161\n")
            si.web_refresh(conf)
            si.web_refresh(conf)  # the same addresses: nothing
            self.assertEqual(m["web_certificate"].call_count, 1)
            self.assertEqual((tmp / "addresses").read_text(), "192.168.0.50\n")
            m["run"].assert_called_once_with("systemctl", "reload", si.WEB_UNIT, check=False)
            (tmp / "tls" / "ca").rmdir()  # the vault is closed: wait
            (tmp / "addresses").write_text("\n")
            si.web_refresh(conf)
            self.assertEqual(m["web_certificate"].call_count, 1)

    def test_a_ca_made_for_other_addresses_gives_a_certificate_for_the_names(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("ca", "server", "public"):
            (tmp / "tls" / folder).mkdir(parents=True)
        for name in ("server/server.crt", "server/server.key", "public/aibox-ca.cer"):
            (tmp / "tls" / name).write_text(name)
        with mock.patch.object(si, "lan_addresses", return_value=["10.9.0.2"]):
            conf, _ = self.settings("MATRIX_WEB_PORT=9443\n")
        tries = []

        def tool(conf, command):
            tries.append((command, conf["MATRIX_WEB_IPS"]))
            return subprocess.CompletedProcess([], 0 if conf["MATRIX_WEB_IPS"] == [] else 1, "", "")
        with mock.patch.multiple(si, WEB_TLS=tmp / "tls", WEB_PKI=tmp / "pki", WEB_PUBLIC=tmp / "public",
                                 web_tls_tool=tool, log=mock.DEFAULT) as m:
            si.web_certificate(conf)
        self.assertEqual(tries, [("check", ["10.9.0.2"]), ("renew", ["10.9.0.2"]), ("renew", [])])
        self.assertIn("cannot certify 10.9.0.2", m["log"].call_args[0][0])
        self.assertEqual((tmp / "pki" / "server.crt").read_text(), "server/server.crt")


class PartnerTest(unittest.TestCase):
    """MATRIX_PARTNER=absent: the Dokumentum AI was stopped, its ports become ours (K2)."""
    ABSENT = ("MATRIX_PARTNER=absent\nMATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n"
              "MATRIX_WEB_PORT=8443\nMATRIX_WEB_DNS=spark-one\nMATRIX_INSTANCES=office\n")
    TAKEOVER = OFFICE.replace("8188", "80") + PAIRED.replace("8189", "443") + "MATRIX_DISCOVERY=on\n"

    def settings(self, text, office):
        return si.settings(text, env={}, read_instance={"office": office}.get)

    def test_video_uses_the_same_isolation_with_or_without_the_partner(self):
        for text, office in ((self.ABSENT, self.TAKEOVER),
                             ("MATRIX_INSTANCES=office\n", OFFICE + PAIRED)):
            with self.subTest(settings=text):
                conf, _ = self.settings(text + "MATRIX_VIDEO=office\n", office)
                self.assertEqual(si.video_instance(conf)["id"], "office")
                args = si.video_args(conf)
                self.assertEqual(args[args.index("--network") + 1], "none")

    def test_its_ports_open_only_once_it_is_absent(self):
        conf, warnings = self.settings(self.ABSENT, self.TAKEOVER)
        office = conf["INSTANCES"][0]
        self.assertEqual((conf["MATRIX_WEB_PORT"], office["MATRIX_ADAPTER_PORT"], office["MATRIX_TLS_PORT"]),
                         (8443, 80, 443))
        env = dict(a.split("=", 1) for a in si.adapter_args(conf, "k", office) if a.startswith("ADAPTER_"))
        self.assertEqual((env["ADAPTER_PORT"], env["ADAPTER_TLS_PORT"], env["ADAPTER_DISCOVERY"]), ("80", "443", "on"))
        self.assertEqual(warnings, [])
        present = self.ABSENT.replace("MATRIX_PARTNER=absent", "MATRIX_PARTNER=present")
        self.assertRaises(si.InstallError, self.settings, present, self.TAKEOVER)
        self.assertRaises(si.InstallError, self.settings, present, OFFICE + PAIRED.replace("8189", "443"))

    def test_only_the_paired_instance_takes_80_and_443_and_the_system_keeps_its_ports(self):
        for office in (OFFICE.replace("8188", "80"),                              # not paired
                       OFFICE.replace("8188", "443") + PAIRED.replace("8189", "80"),
                       OFFICE.replace("8180", "81") + PAIRED, OFFICE + PAIRED.replace("8189", "22"),
                       OFFICE.replace("8190", "11000") + PAIRED):
            self.assertRaises(si.InstallError, self.settings, self.ABSENT, office)
        self.assertRaises(si.InstallError, self.settings, self.ABSENT + "MATRIX_UI_PORT=80\n", OFFICE)

    def test_absent_refuses_what_follows_the_dokumentum_ai_and_unclear_means_present(self):
        for text in ("MATRIX_PARTNER=absent\n",                                  # shared Ollama (default)
                     self.ABSENT + "MATRIX_TUNNEL_PKI=partner-dev\n"):
            self.assertRaises(si.InstallError, self.settings, text, self.TAKEOVER)
        conf, warnings = self.settings("MATRIX_PARTNER=gone\nMATRIX_WEB_PORT=9443\n", OFFICE)
        self.assertEqual((conf["MATRIX_PARTNER"], len(warnings)), ("present", 1))
        self.assertRaises(si.InstallError, self.settings, "MATRIX_PARTNER=gone\nMATRIX_WEB_PORT=8443\n", OFFICE)

    def test_a_stopped_but_enabled_unit_is_still_left(self):
        active = {"vivetech-box-gateway.service"}
        states = {si.PARTNER_ADAPTER_UNIT: "enabled", "vivetech-app.service": "static",
                  "vivetech-spark-autostart.timer": "disabled"}

        def fake_run(*args, **kwargs):
            if args[1] == "is-active":
                return subprocess.CompletedProcess(args, 0 if args[-1] in active else 3, "", "")
            return subprocess.CompletedProcess(args, 0, states.get(args[-1], "") + "\n", "")

        with mock.patch.object(si, "run", side_effect=fake_run):
            self.assertEqual(si.partner_units_left(), ["%s (enabled)" % si.PARTNER_ADAPTER_UNIT,
                                                       "vivetech-box-gateway.service (running)"])


class HostFirewallTest(unittest.TestCase):
    """MATRIX_FIREWALL=on: our own nft table lets in only SSH, the ViVeSecBox's ports and the web front."""
    LAN = [si.ipaddress.ip_network("192.168.0.0/24")]
    SOURCES = ("MATRIX_FIREWALL_ADMIN=192.168.0.83\nMATRIX_FIREWALL_BOX='192.168.0.142, fd00::/64'\n"
               "MATRIX_TUNNEL_PKI=paired\n")

    def settings(self, text, office=PartnerTest.TAKEOVER):
        return si.settings(text, env={}, read_instance={"office": office}.get)[0]

    def test_it_is_on_for_the_lan_by_default_and_unclear_values_stop(self):
        conf = self.settings("")
        self.assertEqual(conf["MATRIX_FIREWALL"], "on")
        self.assertEqual(conf["FIREWALL_SOURCES"], {"admin": ["lan"], "box": ["lan"], "users": ["lan"]})
        conf = self.settings("MATRIX_FIREWALL=OFF\nMATRIX_FIREWALL_USERS='10.1.0.0/16,192.168.0.83 lan'\n")
        self.assertEqual((conf["MATRIX_FIREWALL"], conf["MATRIX_FIREWALL_USERS"]),
                         ("off", "10.1.0.0/16 192.168.0.83/32 lan"))
        for line in ("MATRIX_FIREWALL=maybe", "MATRIX_FIREWALL_ADMIN=", "MATRIX_FIREWALL_BOX=192.168.0.5/24",
                     "MATRIX_FIREWALL_USERS=0.0.0.0/0", "MATRIX_FIREWALL_USERS=::/0", "MATRIX_FIREWALL_ADMIN=office-pc"):
            self.assertRaises(si.InstallError, si.settings, line + "\n", {})

    def test_each_source_reaches_only_its_ports(self):
        conf = self.settings(PartnerTest.ABSENT + self.SOURCES)
        text = si.firewall_ruleset(conf)
        self.assertTrue(text.startswith("# Written"))
        self.assertIn("table inet vivesec_matrix {}\ndelete table inet vivesec_matrix\n", text)
        self.assertIn("\tset lan4 {\n\t\ttype ipv4_addr\n\t\tflags interval\n\t}\n", text)
        self.assertIn("type filter hook input priority filter; policy drop;", text)
        for rule in ('ip saddr { 192.168.0.83/32 } tcp dport 22 accept comment "admin"',
                     'ip saddr { 192.168.0.142/32 } tcp dport { 80, 443, 7476 } accept comment "box"',
                     'ip saddr { 192.168.0.142/32 } udp dport 1900 accept comment "box"',
                     'ip6 saddr { fd00::/64 } tcp dport { 80, 443, 7476 } accept comment "box"',
                     'ip saddr @lan4 tcp dport 8443 accept comment "users"'):
            self.assertIn(rule, text)
        # `lan` is IPv4 only, and nothing else (mDNS, the loopback services) is opened.
        self.assertNotIn('ip6 saddr { fd00::/64 } tcp dport 22', text)
        self.assertEqual(text.count(" dport "), 6 + 2)  # 5 above + IPv6 SSDP, then DHCP v4/v6
        self.assertNotIn("5353", text)
        self.assertTrue(text.rstrip().endswith("counter drop\n\t}\n}"))
        no_discovery = self.settings(PartnerTest.ABSENT + self.SOURCES,
                                     PartnerTest.TAKEOVER.replace("MATRIX_DISCOVERY=on\n", ""))
        other = si.firewall_ruleset(no_discovery)
        self.assertNotIn("udp dport 1900", other)
        self.assertNotEqual(si.firewall_marker(other), si.firewall_marker(text))
        # Named networks next to `lan`, overlaps merged: an nft set refuses overlapping intervals.
        conf = self.settings("MATRIX_FIREWALL_USERS='lan 10.1.0.0/16 10.0.0.0/8'\nMATRIX_WEB_PORT=9443\n", OFFICE)
        text = si.firewall_ruleset(conf)
        self.assertIn('ip saddr @lan4 tcp dport 9443 accept comment "users"', text)
        self.assertIn('ip saddr { 10.0.0.0/8 } tcp dport 9443 accept comment "users"', text)

    def test_lan_is_the_ipv4_networks_of_the_physical_interfaces(self):
        routes = ("192.168.0.0/24 dev enP7s7 proto kernel scope link src 192.168.0.161\n"
                  "192.168.0.0/25 dev wlP9s9 proto kernel scope link src 192.168.0.20\n"
                  "172.17.0.0/16 dev docker0 proto kernel scope link src 172.17.0.1 linkdown\n"
                  "169.254.0.0/16 dev enP2p1s0 proto kernel scope link src 169.254.3.4\n"
                  "10.9.0.0/24 dev enP2p1s0 proto kernel scope link src 10.9.0.2\n")
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("enP7s7", "wlP9s9", "enP2p1s0"):
                Path(tmp, name, "device").mkdir(parents=True)
            Path(tmp, "docker0").mkdir()
            self.assertEqual([str(n) for n in si.lan_networks(routes, Path(tmp))], ["10.9.0.0/24", "192.168.0.0/24"])
            self.assertEqual(si.lan_networks("", Path(tmp)), [])
            listing = ("2: enP7s7    inet 192.168.0.223/24 brd 192.168.0.255 scope global dynamic enP7s7\\ valid\n"
                       "3: wlP9s9    inet 192.168.0.20/25 scope global wlP9s9\n"
                       "4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n"
                       "5: enP2p1s0.7@enP2p1s0    inet 10.9.0.2/24 scope global enP2p1s0.7\n")
            Path(tmp, "enP2p1s0.7").mkdir()  # a VLAN: its parent has the device, the link not
            self.assertEqual(si.lan_addresses(listing, Path(tmp)), ["192.168.0.20", "192.168.0.223"])
            self.assertEqual(si.lan_addresses("", Path(tmp)), [])

    def test_the_lan_set_follows_the_address_the_machine_has_now(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rules = tmp / "firewall.nft"
        rules.write_text("RULES\n")
        calls = []

        def fake_run(*args, stdin=None):
            calls.append((args, stdin))
            failed = (args[1] == "list" and not loaded) or (args[1] == "-f" and refuse and "add element" in stdin)
            return subprocess.CompletedProcess(args, 1 if failed else 0, "", "")

        with mock.patch.multiple(firewall_lan, run=fake_run, lan_networks=mock.Mock(return_value=self.LAN)):
            loaded, refuse = True, False
            self.assertEqual(firewall_lan.main(["load", str(rules)]), 0)
            self.assertEqual(calls[-1][1], "RULES\nflush set inet vivesec_matrix lan4\n"
                                           "add element inet vivesec_matrix lan4 { 192.168.0.0/24 }\n")
            # A set nft refuses still leaves the table in place, closed for `lan`.
            refuse = True
            self.assertEqual(firewall_lan.main(["load", str(rules)]), 0)
            self.assertEqual(calls[-1][1], "RULES\n")
            refuse = False
            self.assertEqual(firewall_lan.main(["refresh"]), 0)
            self.assertEqual(calls[-1][1], firewall_lan.set_commands(self.LAN))
            # Stopped by hand: the timer does not bring it back.
            calls.clear()
            loaded = False
            self.assertEqual(firewall_lan.main(["refresh"]), 0)
            self.assertEqual([args[1] for args, _ in calls], ["list"])
        self.assertEqual(firewall_lan.set_commands([]), "flush set inet vivesec_matrix lan4\n")

    def test_ssh_peers_are_read_from_ss(self):
        output = ("0 0 192.168.0.161:22 192.168.0.83:51234\n"
                  "0 0 [::ffff:192.168.0.161]:22 [::ffff:192.168.0.90]:5555\n"
                  "0 0 [fe80::2%enP7s7]:22 [fe80::1%enP7s7]:6000\n"
                  "0 0 127.0.0.1:22 127.0.0.1:4000\n")
        with mock.patch.object(si, "run", return_value=subprocess.CompletedProcess([], 0, output, "")):
            self.assertEqual([str(p) for p in si.ssh_peers()], ["192.168.0.83", "192.168.0.90", "fe80::1"])

    def test_it_will_not_go_on_where_it_would_lock_someone_out(self):
        conf = self.settings(PartnerTest.ABSENT + self.SOURCES)
        peer = si.ipaddress.ip_address
        self.assertEqual(si.firewall_problems(conf, self.LAN, [peer("192.168.0.83")]), [])
        problems = si.firewall_problems(conf, self.LAN, [peer("192.168.0.90"), peer("fe80::1")])
        self.assertEqual(len(problems), 1)
        self.assertIn("192.168.0.90, fe80::1", problems[0])
        # `lan` (the default) lets in the machine's network as it is now.
        conf = self.settings(PartnerTest.ABSENT)
        self.assertEqual(si.firewall_problems(conf, self.LAN, [peer("192.168.0.90")]), [])
        # ... and nobody when it finds no network.
        self.assertEqual(len(si.firewall_problems(conf, [], [])), 3)
        # The Dokumentum AI's ports stay its own business.
        conf = self.settings("MATRIX_WEB_PORT=9443\n", OFFICE)
        self.assertRegex(si.firewall_problems(conf, self.LAN, [])[0], "MATRIX_PARTNER=present")
        self.assertEqual(si.firewall_problems(self.settings("MATRIX_FIREWALL=off\n", OFFICE), [], []), [])

    def test_the_phase_swaps_the_table_in_place_and_off_removes_it(self):
        conf = self.settings(PartnerTest.ABSENT + self.SOURCES)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rules, tool = tmp / "etc" / "firewall.nft", tmp / "opt" / "firewall" / "firewall_lan.py"
        calls = []

        def fake_run(*args, check=True, input_text=None):
            calls.append(args)
            return subprocess.CompletedProcess(args, 1 if args[:2] == ("nft", "-c") and refuse else 0, "", "bad")

        patches = dict(UNIT_DIR=tmp / "units", HOST_FIREWALL_FILE=rules, HOST_FIREWALL_TOOL=tool, run=fake_run,
                       lan_networks=mock.Mock(return_value=self.LAN), ssh_peers=mock.Mock(return_value=[]))
        refuse = True
        with mock.patch.multiple(si, unit_active=mock.Mock(return_value=True), **patches):
            self.assertRaisesRegex(si.InstallError, "nothing changed", si.phase_firewall, conf)
        self.assertFalse(rules.exists() or tool.exists())
        refuse = False
        for active, action in ((False, "start"), (True, "reload")):
            calls.clear()
            with mock.patch.multiple(si, unit_active=mock.Mock(return_value=active), **patches):
                si.phase_firewall(conf)
            self.assertIn(("systemctl", action, si.HOST_FIREWALL_UNIT), calls)
            self.assertNotIn(("systemctl", "restart", si.HOST_FIREWALL_UNIT), calls)
            self.assertIn(("systemctl", "enable", si.HOST_FIREWALL_UNIT, si.HOST_FIREWALL_LAN_TIMER), calls)
        self.assertEqual(rules.read_text(), si.firewall_ruleset(conf))
        self.assertEqual(tool.read_bytes(), (si.HERE / "firewall_lan.py").read_bytes())
        units = tmp / "units"
        self.assertIn("ExecReload=/usr/bin/python3 -I -B %s load %s\n" % (tool.as_posix(), rules.as_posix()),
                      (units / si.HOST_FIREWALL_UNIT).read_text())
        self.assertIn("OnUnitActiveSec=30s\n", (units / si.HOST_FIREWALL_LAN_TIMER).read_text())
        conf["MATRIX_FIREWALL"] = "off"
        with mock.patch.multiple(si, **patches):
            si.phase_firewall(conf)
        self.assertIn(("nft", "delete", "table", "inet", "vivesec_matrix"), calls)
        self.assertEqual(list(units.iterdir()), [])
        self.assertFalse(rules.exists() or tool.exists())

    def test_verify_compares_the_live_table_with_the_settings(self):
        conf = self.settings(PartnerTest.ABSENT + self.SOURCES)
        live = si.firewall_ruleset(conf).split("delete table inet vivesec_matrix\n")[1]
        changed = si.firewall_ruleset(self.settings(PartnerTest.ABSENT))
        filled = "table inet vivesec_matrix {\n\tset lan4 {\n\t\ttype ipv4_addr\n\t\tflags interval\n" \
                 "\t\telements = { %s }\n\t}\n}\n"
        for text, lan_set, failed in ((live, filled % "192.168.0.0/24", []),
                                      (changed, filled % "192.168.0.0/24", ["firewall rules match matrix.conf"]),
                                      (live, filled % "10.0.0.0/24,\n\t\t\t     10.0.1.7",
                                       ["firewall lan set = 192.168.0.0/24"])):
            def fake_run(*args, check=True):
                return subprocess.CompletedProcess(args, 0, lan_set if args[2] == "set" else text, "")

            results = {}
            with mock.patch.multiple(si, run=fake_run, lan_networks=mock.Mock(return_value=self.LAN),
                                     unit_active=mock.Mock(return_value=True), unit_enabled=mock.Mock(return_value=True)):
                si.verify_firewall(conf, lambda name, ok, *hint: results.__setitem__(name, ok))
                if lan_set.count("10.0"):
                    self.assertEqual([str(n) for n in si.live_lan_set()], ["10.0.0.0/24", "10.0.1.7/32"])
            self.assertEqual([name for name, ok in results.items() if not ok], failed)

class Neo4jKeptTest(unittest.TestCase):
    PORT, DATA = 7687, Path("/var/lib/vivesec-matrix/neo4j/data")

    def test_the_installers_own_container_passes(self):
        info = {"HostConfig": {"PortBindings": {"7687/tcp": [{"HostIp": "127.0.0.1", "HostPort": "7687"}]}},
                "Mounts": [{"Source": str(self.DATA), "Destination": "/data"}]}
        self.assertEqual(si.neo4j_problems(info, self.PORT, self.DATA), [])

    def test_a_placeholder_without_port_and_data_is_refused(self):
        # `docker create --name vivesec-neo4j <image>`: no published port, no volume.
        problems = si.neo4j_problems({"HostConfig": {"PortBindings": {}}, "Mounts": []}, self.PORT, self.DATA)
        self.assertEqual(len(problems), 2)
        public = {"HostConfig": {"PortBindings": {"7687/tcp": [{"HostIp": "", "HostPort": "7687"}]}},
                  "Mounts": [{"Source": str(self.DATA), "Destination": "/data"}]}
        self.assertEqual(len(si.neo4j_problems(public, self.PORT, self.DATA)), 1)


class InstanceImagesTest(unittest.TestCase):
    def test_an_instance_left_on_an_old_image_is_named(self):
        images = {"vivesec-rag:latest": "sha256:r2", "vivesec-adapter:latest": "sha256:a2",
                  "vivesec-ui:latest": "sha256:u2"}
        containers = {"vivesec-rag-office": "sha256:r2", "vivesec-adapter-office": "sha256:a1",
                      "vivesec-rag": "sha256:r2", "vivesec-adapter": "sha256:a2", "vivesec-ui": "sha256:u2"}

        def fake_run(*args, **_kw):
            known = images if args[1] == "image" else containers
            found = args[-1] in known
            return subprocess.CompletedProcess(args, 0 if found else 1, known.get(args[-1], "") + "\n", "")

        with mock.patch.object(si, "run", side_effect=fake_run):
            self.assertEqual(si.stale_services({"id": si.MAIN}), [])
            # The adapter runs the previous image, the ui container is missing.
            self.assertEqual(si.stale_services({"id": "office"}), ["adapter", "ui"])


class InstallProbeTest(unittest.TestCase):
    def forget(self, shown):
        calls = []

        def run(*args, **_kw):
            calls.append(args[len(si.AUTH_MANAGE):])
            return subprocess.CompletedProcess(args, 0, stdout=shown, stderr="")

        with mock.patch.object(si, "run", run), mock.patch.object(si, "log"):
            si.forget_old_probe()
        return calls[1:]

    def test_the_old_probe_and_only_its_own_user_are_removed(self):
        auto = "vvs-" + hashlib.sha256(si.OLD_PROBE.encode()).hexdigest()[:10]
        shown = json.dumps({"users": {si.OLD_PROBE: auto, "28744CZP27222": "anna"}})
        self.assertEqual(self.forget(shown), [("tunnel-map", "remove", si.OLD_PROBE), ("delete-user", auto)])
        shown = json.dumps({"users": {si.OLD_PROBE: "anna"}})
        self.assertEqual(self.forget(shown), [("tunnel-map", "remove", si.OLD_PROBE)])
        self.assertEqual(self.forget(json.dumps({"users": {"x": "anna"}})), [])
        self.assertEqual(self.forget(""), [])
        self.assertEqual(self.forget("not json"), [])
        # The new probe is refused by its form, so it can never get a user.
        self.assertNotRegex(si.INSTALL_PROBE, r"^[A-Za-z0-9][A-Za-z0-9._@=+-]{0,127}$")


class ModelSwapTest(unittest.TestCase):
    OWN = "MATRIX_OLLAMA=own\nMATRIX_OLLAMA_URL=http://127.0.0.1:11435\n"

    def env_of(self, args):
        return dict(args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "-e")

    def pin(self, name):
        return {"name": name, "manifest": si.model_manifest(name), "sha256": "a" * 64, "bytes": 1}

    def test_todays_model_keeps_todays_image_context_and_think(self):
        for text in ("", "MATRIX_GEN_MODEL=qwen3.6:35b\n", "MATRIX_GEN_MODEL=some-other:7b\n"):
            conf, _ = si.settings(text, env={})
            self.assertEqual((conf["MATRIX_OLLAMA_IMAGE"], conf["MATRIX_NUM_CTX"]), ("ollama/ollama:0.40.18", "65536"))
            env = self.env_of(si.adapter_args(conf, "k"))
            self.assertEqual(env["ADAPTER_THINK"], "off")
            self.assertNotIn("ADAPTER_THINK_LEVEL", env)
            self.assertEqual((env["ADAPTER_NUM_PREDICT"], env["ADAPTER_PROMPT_PROFILE"]),
                             ("2048", "standard"))
            self.assertNotIn("ADAPTER_CHAT_TOP_K", env)
            self.assertNotIn("ADAPTER_MAX_CONTEXT_TOKENS", env)
            self.assertNotIn("ADAPTER_SPELLCHECK", env)
            self.assertEqual(si.think_levels(conf), set())

    def test_qwen4_brings_its_ollama_and_thinking_level_and_matrix_conf_wins(self):
        conf, _ = si.settings("MATRIX_GEN_MODEL=qwen4:35b-a3b\n", env={})
        self.assertEqual(conf["MATRIX_OLLAMA_IMAGE"], "ollama/ollama:0.40.21")
        env = self.env_of(si.adapter_args(conf, "k"))
        # Measured: qwen4 turns thinking off with think:false; "off" is no level of it.
        self.assertEqual((env["ADAPTER_GEN_MODEL"], env["ADAPTER_THINK"]), ("qwen4:35b-a3b", "off"))
        self.assertEqual(env["ADAPTER_PROMPT_PROFILE"], "strict")
        self.assertEqual(env["ADAPTER_CHAT_TOP_K"], "10")
        self.assertEqual(env["ADAPTER_MAX_CONTEXT_TOKENS"], "8000")
        self.assertEqual(env["ADAPTER_SPELLCHECK"], "fix")
        self.assertNotIn("ADAPTER_THINK_LEVEL", env)
        self.assertEqual(si.think_levels(conf), set())
        conf, _ = si.settings("MATRIX_GEN_MODEL=qwen4:35b-a3b\nMATRIX_OLLAMA_IMAGE=ollama/ollama:0.41.0\n"
                              "MATRIX_NUM_CTX=32768\nADAPTER_THINK_LEVEL=low\n"
                              "ADAPTER_PROMPT_PROFILE=standard\nADAPTER_CHAT_TOP_K=5\n"
                              "ADAPTER_MAX_CONTEXT_TOKENS=4000\nADAPTER_SPELLCHECK=off\n", env={})
        self.assertEqual((conf["MATRIX_OLLAMA_IMAGE"], conf["MATRIX_NUM_CTX"]), ("ollama/ollama:0.41.0", "32768"))
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_SPELLCHECK"], "off")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_THINK_LEVEL"], "low")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_PROMPT_PROFILE"], "standard")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_CHAT_TOP_K"], "5")
        self.assertEqual(self.env_of(si.adapter_args(conf, "k"))["ADAPTER_MAX_CONTEXT_TOKENS"], "4000")
        self.assertEqual(si.think_levels(conf), {"low"})

    def test_an_ollama_too_old_for_the_model_is_named(self):
        for image in ("ollama/ollama:0.40.18", "docker.io/ollama/ollama:v0.39.9"):
            self.assertIn("0.40.21", si.ollama_image_problem("qwen4:35b-a3b", image))
        for model, image in (("qwen4:35b-a3b", "ollama/ollama:0.40.21"), ("qwen4:35b-a3b", "ollama/ollama:1.0.0"),
                             ("qwen4:35b-a3b", "mirror.local/ollama:latest"), ("qwen3.6:35b", "ollama/ollama:0.40.18"),
                             ("qwen3.6:35b", "ollama/ollama:0.40.21")):
            self.assertIsNone(si.ollama_image_problem(model, image), (model, image))

    def test_with_the_own_ollama_the_release_kit_decides_the_generation_model(self):
        info = {"generation_model": "qwen4:35b-a3b", "models": [self.pin("qwen4:35b-a3b"), self.pin("bge-m3")]}
        conf, _ = si.settings(self.OWN + "MATRIX_GEN_MODEL=qwen3.6:35b\nMATRIX_NUM_CTX=65536\n", env={})
        self.assertIn("this release runs qwen4:35b-a3b", si.release_gen_model(conf, info))
        self.assertEqual((conf["MATRIX_GEN_MODEL"], conf["MATRIX_NUM_CTX"]), ("qwen4:35b-a3b", "65536"))
        self.assertNotIn("ADAPTER_THINK_LEVEL", self.env_of(si.adapter_args(conf, "k")))
        # Rolled back to the previous kit: its model again.
        info = {"generation_model": "qwen3.6:35b", "models": [self.pin("qwen3.6:35b"), self.pin("bge-m3")]}
        self.assertIsNotNone(si.release_gen_model(conf, info))
        self.assertEqual(conf["MATRIX_GEN_MODEL"], "qwen3.6:35b")
        self.assertNotIn("ADAPTER_THINK_LEVEL", self.env_of(si.adapter_args(conf, "k")))

    def test_shared_ollama_older_kits_and_unpinned_names_keep_matrix_conf(self):
        info = {"generation_model": "qwen4:35b-a3b", "models": [self.pin("qwen4:35b-a3b")]}
        conf, _ = si.settings("", env={})
        self.assertIsNone(si.release_gen_model(conf, info))
        self.assertEqual(conf["MATRIX_GEN_MODEL"], "qwen3.6:35b")
        conf, _ = si.settings(self.OWN, env={})
        self.assertIsNone(si.release_gen_model(conf, {"models": [self.pin("qwen4:35b-a3b")]}))
        self.assertIsNone(si.release_gen_model(conf, {}))
        self.assertEqual(conf["MATRIX_GEN_MODEL"], "qwen3.6:35b")
        self.assertRaises(si.InstallError, si.release_gen_model, conf,
                          {"generation_model": "qwen4:35b-a3b", "models": [self.pin("bge-m3")]})

    def test_the_thinking_levels_a_model_offers(self):
        def show(body, status=200):
            return mock.patch.object(si, "http_status", return_value=(status, body))

        with show(b'{"thinking": {"values": [false, "low", "medium", "high", "xhigh", "max"], "default": "high"}}'):
            self.assertEqual(si.model_think_values("http://127.0.0.1:11435", "qwen4:35b-a3b"),
                             [False, "low", "medium", "high", "xhigh", "max"])
        for body, status in ((b'{"details": {}}', 200), (b"not json", 200), (b"{}", 404)):
            with show(body, status):
                self.assertIsNone(si.model_think_values("http://127.0.0.1:11435", "m"))


class ReleaseModelsTest(unittest.TestCase):
    def ollama(self, root, name, layers):
        """An Ollama models folder holding one model; returns its blobs by name."""
        root = Path(root)
        (root / "blobs").mkdir(parents=True, exist_ok=True)
        entries = []
        for content in layers:
            digest = hashlib.sha256(content).hexdigest()
            (root / "blobs" / ("sha256-" + digest)).write_bytes(content)
            entries.append({"digest": "sha256:" + digest, "size": len(content)})
        manifest = root / "manifests" / si.model_manifest(name)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"config": entries[0], "layers": entries[1:]}))

    def test_model_names_map_to_ollama_manifests(self):
        self.assertEqual(si.model_manifest("qwen3.6:35b"), "registry.ollama.ai/library/qwen3.6/35b")
        self.assertEqual(si.model_manifest("bge-m3"), "registry.ollama.ai/library/bge-m3/latest")
        self.assertEqual(si.model_manifest("acme/m:1"), "registry.ollama.ai/acme/m/1")
        for bad in ("../x", "a/../../b:1", "x:", "a/b/c/d", ""):
            self.assertRaises(si.InstallError, si.model_manifest, bad)

    def test_a_pinned_model_is_placed_only_from_files_matching_the_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            build, stick, box = Path(tmp) / "build", Path(tmp) / "stick", Path(tmp) / "box"
            self.ollama(build, "bge-m3", [b"config", b"weights" * 100])
            pin = si.model_pin(build, "bge-m3")
            self.assertEqual(si.kit_models({"models": [pin]}), [pin])
            self.assertEqual(si.place_model(pin, build, stick), 6 + 700)
            self.assertTrue(si.model_in_place(stick, pin))
            self.assertEqual(si.place_model(pin, stick, stick), 0)
            blob = next((stick / "blobs").iterdir())
            blob.write_bytes(b"X" * blob.stat().st_size)  # same size, other content
            self.assertRaises(si.InstallError, si.place_model, pin, stick, box, True)
            self.assertFalse((box / "manifests").exists())  # Ollama never sees a partial model
            si.place_model(pin, build, stick)  # a second run repairs the stick
            si.place_model(pin, stick, box, move=True)
            self.assertTrue(si.model_in_place(box, pin))
            self.ollama(stick, "bge-m3", [b"other config", b"other"])
            self.assertRaises(si.InstallError, si.place_model, pin, stick, Path(tmp) / "box2")

    def test_a_dead_ipv6_route_costs_seconds_not_minutes(self):
        import socket
        tried = []

        class Socket:
            def __init__(self, family, kind, proto):
                self.family, self.timeouts = family, []

            def settimeout(self, seconds):
                self.timeouts.append(seconds)

            def connect(self, target):
                tried.append((target[0], self.timeouts[-1]))
                if self.family == socket.AF_INET6:
                    raise TimeoutError("timed out")

            def close(self):
                pass

            def bind(self, address):
                pass
        infos = [(socket.AF_INET6, 1, 6, "", ("2606:4700::1", 443, 0, 0)),
                 (socket.AF_INET6, 1, 6, "", ("2606:4700::2", 443, 0, 0)),
                 (socket.AF_INET, 1, 6, "", ("104.18.16.170", 443))]
        with mock.patch.object(si.socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(si.socket, "socket", Socket):
            sock = si.connect_in_turn(("registry.ollama.ai", 443), 60)
        self.assertEqual(sock.family, socket.AF_INET)
        self.assertEqual(tried, [("2606:4700::1", 5.0), ("104.18.16.170", 5.0)])  # the families take turns
        self.assertEqual(sock.timeouts[-1], 60)
        with mock.patch.object(si.socket, "getaddrinfo", return_value=infos[:2]), \
                mock.patch.object(si.socket, "socket", Socket):
            tried.clear()
            self.assertRaises(OSError, si.connect_in_turn, ("registry.ollama.ai", 443), 60)
        self.assertEqual(tried, [("2606:4700::1", 5.0), ("2606:4700::2", 60)])  # the last one gets the whole time
        original = socket.create_connection
        with si.connections_in_turn():
            self.assertIs(socket.create_connection, si.connect_in_turn)
        self.assertIs(socket.create_connection, original)

    def test_kit_models_refuse_bad_pins(self):
        pin = {"name": "bge-m3", "manifest": si.model_manifest("bge-m3"), "sha256": "a" * 64, "bytes": 1}
        self.assertEqual(si.kit_models({}), [])
        for bad in ({"manifest": "registry.ollama.ai/library/x/latest"}, {"sha256": "A" * 64},
                    {"name": "../x"}, {"bytes": "1"}, {"manifest_json": "{}"}, {"manifest_json": 1}):
            self.assertRaises(si.InstallError, si.kit_models, {"models": [dict(pin, **bad)]})

    def test_model_source_setting(self):
        self.assertEqual(si.settings("", env={})[0]["MATRIX_MODEL_SOURCE"], "registry")
        self.assertEqual(si.settings("MATRIX_MODEL_SOURCE=OFF\n", env={})[0]["MATRIX_MODEL_SOURCE"], "off")
        conf, _ = si.settings("MATRIX_MODEL_SOURCE=http://10.0.0.5:8000/matrix-models/\n", env={})
        self.assertEqual(conf["MATRIX_MODEL_SOURCE"], "http://10.0.0.5:8000/matrix-models")
        for bad in ("ftp://x/models", "yes", "https://x/a b"):
            self.assertRaises(si.InstallError, si.settings, "MATRIX_MODEL_SOURCE=%r\n" % bad, env={})

    def test_registry_urls_and_reencoded_manifests(self):
        pin = {"name": "qwen3.6:35b", "manifest": si.model_manifest("qwen3.6:35b")}
        self.assertEqual(si.model_urls(pin, "registry"),
                         ("https://registry.ollama.ai/v2/library/qwen3.6/manifests/35b",
                          "https://registry.ollama.ai/v2/library/qwen3.6/blobs/sha256:"))
        self.assertEqual(si.model_urls(pin, "https://m.example/mm")[1], "https://m.example/mm/blobs/sha256-")
        layer = {"mediaType": "m", "digest": "sha256:" + "b" * 64, "size": 3}
        served = json.dumps({"schemaVersion": 2, "mediaType": "x", "config": layer, "layers": [layer]},
                            indent=2).encode()
        # Ollama writes the manifest again, compact: the pin is of that form.
        written = json.dumps(json.loads(served), separators=(",", ":")).encode()
        self.assertIn(written, list(si.manifest_candidates(served)))

    def test_a_missing_model_is_downloaded_resumed_and_checked(self):
        import http.server
        import threading

        class Ranged(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = Path(self.translate_path(self.path))
                if not path.is_file():
                    return self.send_error(404)
                data = path.read_bytes()
                start = int(self.headers["Range"][6:-1]) if self.headers.get("Range") else 0
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                self.wfile.write(data[start:])

        with tempfile.TemporaryDirectory() as tmp:
            mirror, box, incoming = Path(tmp) / "mirror", Path(tmp) / "box", Path(tmp) / "incoming"
            self.ollama(mirror, "bge-m3", [b"config", b"weights" * 1000])
            pin = si.model_pin(mirror, "bge-m3")
            old = dict(pin)
            del old["manifest_json"]  # a kit from before 26.12: the manifest comes from the source
            server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), lambda *a: Ranged(*a, directory=str(mirror)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            source = "http://127.0.0.1:%d" % server.server_address[1]
            try:
                weights = max((mirror / "blobs").iterdir(), key=lambda p: p.stat().st_size)
                (incoming / "blobs").mkdir(parents=True)
                (incoming / "blobs" / ("." + weights.name + ".download")).write_bytes(b"weights" * 10)
                with mock.patch.object(si, "log"):
                    self.assertEqual(si.fetch_model(old, source, incoming, box), 6 + 7000)
                self.assertTrue(si.model_staged(pin, incoming))
                si.place_model(pin, incoming, box, move=True)
                self.assertTrue(si.model_in_place(box, pin))
                # The box holds it: nothing is fetched again.
                with mock.patch.object(si, "log"):
                    self.assertEqual(si.fetch_model(pin, source, Path(tmp) / "again", box), 0)
                # A source that serves other bytes is refused, and its file not kept.
                weights.write_bytes(b"X" * weights.stat().st_size)
                with mock.patch.object(si, "log"):
                    self.assertRaises(si.InstallError, si.fetch_model, pin, source, Path(tmp) / "bad", Path(tmp) / "none")
                self.assertFalse((Path(tmp) / "bad" / "manifests").exists())
                self.assertRaises(si.InstallError, si.fetch_model, pin, "off", Path(tmp) / "off", box)
            finally:
                server.shutdown()
                server.server_close()


class UnsupportedModelServerTest(unittest.TestCase):
    def test_ollama_vllm_and_legacy_kits_are_accepted(self):
        si.require_supported_model_server({})
        si.require_supported_model_server({"model_server": "ollama"})
        si.require_supported_model_server({"model_server": "vllm"})
        for server in ("unknown", "", None):
            with self.subTest(server=server), self.assertRaisesRegex(si.InstallError, "model_server"):
                si.require_supported_model_server({"model_server": server})

    def test_prefetch_accepts_vllm_but_rejects_an_unknown_server(self):
        with mock.patch.object(si, "kit_info", return_value={"model_server": "vllm", "models": []}), \
                mock.patch.object(si, "fetch_model") as fetch:
            si.fetch_release_models({"MATRIX_OLLAMA": "own", "MATRIX_PARTNER": "absent"})
            fetch.assert_not_called()
        with mock.patch.object(si, "kit_info", return_value={"model_server": "unknown"}):
            with self.assertRaisesRegex(si.InstallError, "model_server"):
                si.fetch_release_models({"MATRIX_OLLAMA": "own"})


if __name__ == "__main__":
    unittest.main()
