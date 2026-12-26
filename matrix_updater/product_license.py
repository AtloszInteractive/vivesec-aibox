"""Offline license/1 verification and appliance machine identity."""
import base64
import datetime as dt
import hashlib
import json
import re
import subprocess
from pathlib import Path

MAX_BYTES = 256 * 1024
PRODUCT = "vivesec-aibox"


def canonical(value):
    def validate(item):
        if item is None or isinstance(item, (bool, str)):
            return
        if isinstance(item, int):
            if abs(item) > 2 ** 53:
                raise ValueError("integer_range")
            return
        if isinstance(item, list):
            for child in item:
                validate(child)
            return
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str) or not key.isascii():
                    raise ValueError("non_ascii_key")
                validate(child)
            return
        raise ValueError("invalid_value")
    validate(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def signing_bytes(doc):
    if not isinstance(doc, dict):
        raise ValueError("invalid_document")
    return canonical({key: value for key, value in doc.items() if key != "signature"})


def key_id(raw):
    return hashlib.sha256(raw).hexdigest()[:16]


def decode64(text):
    text = text.strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)


def machine_ids(net_dir=Path("/sys/class/net"), serial_path=Path("/sys/class/dmi/id/product_serial"),
                permanent=None):
    """List physical interface MAC addresses and the DMI product serial, if available."""
    def read(path):
        try:
            return path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return ""

    def ethtool(name):
        try:
            result = subprocess.run(["ethtool", "-P", name], capture_output=True, text=True, timeout=2,
                                    check=False)
            return result.stdout.partition(": ")[2].strip() if result.returncode == 0 else ""
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return ""

    permanent = permanent or ethtool
    ids = set()
    try:
        interfaces = list(Path(net_dir).iterdir())
    except OSError:
        interfaces = []
    for interface in interfaces:
        if not (interface / "device").exists():
            continue
        mac = (permanent(interface.name) or "").lower()
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac) or mac == "00:00:00:00:00:00":
            mac = read(interface / "address").lower()
        if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac) and mac != "00:00:00:00:00:00":
            ids.add("mac:" + mac)
    serial = read(Path(serial_path))
    if serial:
        ids.add("serial:" + serial)
    return sorted(ids)


def _date(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("invalid_date")
    return dt.date.fromisoformat(value.strip()[:10])


def evaluate(doc, trusted_keys, today=None, product=PRODUCT, ids=None):
    """Return a JSON-safe summary; no malformed document escapes as an exception."""
    today = today or dt.date.today()
    result = {"state": "invalid", "reason": "invalid_document", "license_id": "", "licensee": "",
              "expires": None, "grace_until": None, "days_left": None, "bound": False,
              "machine_ids": list(ids or [])}
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if not isinstance(doc, dict):
            return result
        signature = doc.get("signature")
        if not isinstance(signature, dict) or signature.get("alg") != "Ed25519":
            result["reason"] = "invalid_signature"
            return result
        kid = str(signature.get("kid") or "")
        public = (trusted_keys or {}).get(kid)
        if not public:
            result["reason"] = "untrusted_key"
            return result
        raw = decode64(public)
        if key_id(raw) != kid:
            result["reason"] = "untrusted_key"
            return result
        try:
            Ed25519PublicKey.from_public_bytes(raw).verify(decode64(str(signature.get("sig") or "")),
                                                            signing_bytes(doc))
        except Exception:
            result["reason"] = "invalid_signature"
            return result
        if doc.get("format") != "license/1":
            result["reason"] = "invalid_format"
            return result
        products = doc.get("products")
        if "products" in doc and not isinstance(products, dict):
            return result
        start, expires = _date(doc.get("not_before")), _date(doc.get("expires"))
        grace = doc.get("grace_days", 0)
        grace = grace if isinstance(grace, int) and not isinstance(grace, bool) and grace >= 0 else 0
        grace_end = expires + dt.timedelta(days=grace) if expires else None
        result.update({"license_id": str(doc.get("license_id") or ""),
                       "licensee": str((doc.get("licensee") if isinstance(doc.get("licensee"), dict) else {})
                                       .get("name") or ""),
                       "expires": expires.isoformat() if expires else None,
                       "grace_until": grace_end.isoformat() if grace_end and grace else None,
                       "days_left": (expires - today).days if expires else None})
        if start and today < start:
            result.update(state="not_yet_valid", reason="not_yet_valid")
        elif expires and today > expires:
            result.update(state="grace" if today <= grace_end else "expired",
                          reason="grace" if today <= grace_end else "expired")
        else:
            result.update(state="valid", reason="ok")
        if product is not None:
            section = products.get(product) if isinstance(products, dict) else None
            if not isinstance(section, dict):
                result.update(state="invalid", reason="product_missing")
            elif "machines" in section:
                result["bound"] = True
                machines = section["machines"]
                current = set(result["machine_ids"])
                match = (isinstance(machines, list) and all(isinstance(item, str) for item in machines)
                         and any((item.startswith("serial:") and item in current) or
                                 (item.startswith("mac:") and item.lower() in current) for item in machines))
                if not match:
                    result.update(state="invalid", reason="machine_mismatch")
        return result
    except Exception:
        return result


def verify_bytes(raw, trusted_keys, today=None, product=PRODUCT, ids=None):
    if len(raw) > MAX_BYTES:
        result = evaluate(None, {}, today=today, ids=ids)
        result["reason"] = "too_large"
        return result
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError, RecursionError):
        result = evaluate(None, {}, today=today, ids=ids)
        result["reason"] = "invalid_json"
        return result
    return evaluate(doc, trusted_keys, today=today, product=product, ids=ids)


def load(path, trusted_keys, today=None, product=PRODUCT, ids=None):
    try:
        with open(path, "rb") as handle:
            return verify_bytes(handle.read(MAX_BYTES + 1), trusted_keys, today, product, ids)
    except FileNotFoundError:
        result = evaluate(None, {}, today=today, ids=ids)
        result.update(state="missing", reason="missing")
        return result
    except OSError:
        result = evaluate(None, {}, today=today, ids=ids)
        result["reason"] = "unreadable"
        return result