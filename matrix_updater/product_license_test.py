import base64
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import product_license as lic


class ProductLicenseTest(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.kid = lic.key_id(raw)
        self.keys = {self.kid: base64.b64encode(raw).decode()}
        self.day = dt.date(2027, 6, 1)
        self.doc = {"format": "license/1", "license_id": "L1", "licensee": {"name": "Buyer"},
                    "not_before": "2027-01-01", "expires": "2027-06-01", "grace_days": 2,
                    "products": {lic.PRODUCT: {}}}

    def signed(self):
        doc = dict(self.doc)
        doc["signature"] = {"alg": "Ed25519", "kid": self.kid,
                            "sig": base64.b64encode(self.key.sign(lic.signing_bytes(doc))).decode()}
        return doc

    def result(self, doc=None, day=None, ids=None, keys=None):
        return lic.evaluate(doc or self.signed(), self.keys if keys is None else keys,
                            today=day or self.day, ids=ids or [])

    def test_signature_tampering_reformatting_and_rotation(self):
        doc = self.signed()
        self.assertEqual(self.result(doc)["state"], "valid")
        raw = json.dumps(doc, indent=4, ensure_ascii=True).encode()
        self.assertEqual(lic.verify_bytes(raw, self.keys, self.day)["state"], "valid")
        doc["licensee"]["name"] = "Changed"
        self.assertEqual(self.result(doc)["reason"], "invalid_signature")
        doc = self.signed(); doc["signature"]["kid"] = "unknown"
        self.assertEqual(self.result(doc)["reason"], "untrusted_key")
        second = Ed25519PrivateKey.generate()
        other = second.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        other_kid = lic.key_id(other)
        keys = dict(self.keys, **{other_kid: base64.b64encode(other).decode()})
        self.assertEqual(self.result(keys=keys)["state"], "valid")
        rotated = dict(self.doc)
        rotated["signature"] = {"alg": "Ed25519", "kid": other_kid,
                                "sig": base64.b64encode(second.sign(lic.signing_bytes(rotated))).decode()}
        self.assertEqual(self.result(doc=rotated, keys=keys)["state"], "valid")

    def test_date_boundaries_and_machine_binding(self):
        for day, state in (("2026-12-31", "not_yet_valid"), ("2027-01-01", "valid"),
                           ("2027-06-01", "valid"), ("2027-06-02", "grace"),
                           ("2027-06-03", "grace"), ("2027-06-04", "expired")):
            self.assertEqual(self.result(day=dt.date.fromisoformat(day))["state"], state)
        for machines, ids, state in (([], [], "invalid"), (["other:x"], ["other:x"], "invalid"),
                                      (["serial:abc"], ["serial:abc"], "valid"),
                                      (["mac:AA:BB:CC:DD:EE:FF"], ["mac:aa:bb:cc:dd:ee:ff"], "valid"),
                                      (["serial:other"], ["serial:abc"], "invalid")):
            self.doc["products"][lic.PRODUCT]["machines"] = machines
            result = self.result(ids=ids)
            self.assertEqual(result["state"], state)
            self.assertTrue(result["bound"])
        self.doc["products"] = {"other": {}}
        self.assertEqual(self.result()["reason"], "product_missing")

    def test_invalid_inputs_and_physical_ids(self):
        self.assertEqual(lic.verify_bytes(b"not json", self.keys)["reason"], "invalid_json")
        self.assertEqual(lic.verify_bytes(b" " * (lic.MAX_BYTES + 1), self.keys)["reason"], "too_large")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "eth0" / "device").mkdir(parents=True)
            (root / "eth0" / "address").write_text("11:22:33:44:55:66")
            (root / "veth0").mkdir()
            (root / "veth0" / "address").write_text("22:22:22:22:22:22")
            serial = root / "serial"; serial.write_text("abc")
            self.assertEqual(lic.machine_ids(root, serial, permanent=lambda _: "aa:bb:cc:dd:ee:ff"),
                             ["mac:aa:bb:cc:dd:ee:ff", "serial:abc"])
            self.assertEqual(lic.load(root / "missing", self.keys)["state"], "missing")


if __name__ == "__main__":
    unittest.main()