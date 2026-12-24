#!/usr/bin/env python3
"""Issue and inspect offline AI Box license/1 documents."""
import argparse
import base64
import datetime as dt
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "matrix_updater"))
import product_license as license_api  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402


def private_key(path):
    pem = Path(path).read_bytes()
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except TypeError:
        key = serialization.load_pem_private_key(pem, password=getpass.getpass("Key passphrase: ").encode())
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Not an Ed25519 private key")
    return key


def public(key):
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"keys": {license_api.key_id(raw): base64.b64encode(raw).decode("ascii")}}


def run(args):
    if args.command == "keygen":
        password = getpass.getpass("New key passphrase: ")
        if not password or password != getpass.getpass("Repeat passphrase: "):
            raise ValueError("Passphrases must be nonempty and match")
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode()))
        fd = os.open(args.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
        print(json.dumps(public(key), indent=2))
    elif args.command == "pubkey":
        print(json.dumps(public(private_key(args.key)), indent=2))
    elif args.command == "template":
        today = dt.date.today()
        print(json.dumps({"format": "license/1", "license_id": "", "issuer": "",
                          "issued_at": today.isoformat(), "expires": (today + dt.timedelta(days=365)).isoformat(),
                          "grace_days": 14, "licensee": {"name": ""}, "products": {license_api.PRODUCT: {}}},
                         ensure_ascii=False, indent=2))
    elif args.command == "machine-id":
        print("\n".join(license_api.machine_ids()))
    elif args.command == "show":
        print(Path(args.file).read_text(encoding="utf-8-sig"))
    elif args.command == "sign":
        doc = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict) or doc.get("format") != "license/1":
            raise ValueError("Expected a license/1 JSON object")
        body = {key: value for key, value in doc.items() if key != "signature"}
        key = private_key(args.key)
        keys = public(key)["keys"]
        body["signature"] = {"alg": "Ed25519", "kid": next(iter(keys)),
                             "sig": base64.b64encode(key.sign(license_api.canonical(body))).decode("ascii")}
        text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_bytes(text.encode("utf-8"))
        else:
            print(text, end="")
    elif args.command == "verify":
        trust = json.loads(Path(args.trust).read_text(encoding="utf-8"))
        summary = license_api.load(args.file, trust.get("keys", {}), ids=license_api.machine_ids())
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary["state"] in ("valid", "grace") else 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("keygen"); cmd.add_argument("--out", required=True)
    cmd = sub.add_parser("pubkey"); cmd.add_argument("--key", required=True)
    sub.add_parser("template")
    cmd = sub.add_parser("sign"); cmd.add_argument("--key", required=True); cmd.add_argument("file"); cmd.add_argument("-o", "--out")
    cmd = sub.add_parser("show"); cmd.add_argument("file")
    cmd = sub.add_parser("verify"); cmd.add_argument("file"); cmd.add_argument("--trust", required=True)
    sub.add_parser("machine-id")
    try:
        return run(parser.parse_args())
    except (OSError, ValueError, TypeError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())