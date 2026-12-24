import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import license_tool as tool


class LicenseToolTest(unittest.TestCase):
    def test_keygen_sign_and_verify(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as output:
            base = Path(folder)
            key = base / "issuer.pem"
            with mock.patch.object(tool.getpass, "getpass", side_effect=["password", "password"]):
                self.assertEqual(tool.run(type("A", (), {"command": "keygen", "out": str(key)})()), 0)
            self.assertIn(b"ENCRYPTED PRIVATE KEY", key.read_bytes())
            if os.name == "posix":
                self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            trust = base / "keys.json"; trust.write_text(output.getvalue())
            doc = base / "unsigned.json"
            doc.write_text(json.dumps({"format": "license/1", "products": {"vivesec-aibox": {}}}))
            signed = base / "signed.json"
            with mock.patch.object(tool.getpass, "getpass", return_value="password"):
                self.assertEqual(tool.run(type("A", (), {"command": "sign", "key": str(key), "file": str(doc),
                                                          "out": str(signed)})()), 0)
            self.assertEqual(tool.run(type("A", (), {"command": "verify", "file": str(signed),
                                                      "trust": str(trust)})()), 0)
            with mock.patch.object(tool.getpass, "getpass", side_effect=["password", "password"]):
                with self.assertRaises(FileExistsError):
                    tool.run(type("A", (), {"command": "keygen", "out": str(key)})())


if __name__ == "__main__":
    unittest.main()