# Product licences

`MATRIX_LICENSE=off` is the default and preserves the existing update behaviour.
Set it to `required` only for a standalone sale after the company has generated
its signing key and shipped its public key in `matrix_updater/license_keys.json`.
The shipped key list is intentionally empty. Unknown nonempty values require a
licence in the updater; the installer rejects unknown values.

A usable `license/1` for `products.vivesec-aibox` permits update downloads and
installation through the expiry date and the signed grace period. Afterwards,
all product functions still work, including rollback and initial installation,
but no new update, including a security update, can be downloaded or installed.
The updater remembers the latest date only after a successful TUF metadata
refresh; failed checks, uploads, installation and rollback do not advance it.
Licence checks use the later of today and that stored date to resist clock
rollback. This local safeguard is not a trusted time source.

The administrator can upload a licence on the Updates page, even when there is
no offered release. The root updater validates the signature, product, dates and
optional machine binding before replacing `/etc/vivesec-matrix/license.json`.
A refused upload leaves the previous licence in place. After an accepted upload
the updater starts a background check automatically; if it cannot start, the
page reports this and the administrator can ask for a check again.

The offline issuer tool runs from the source checkout with `cryptography`
installed. Store the encrypted private key and its passphrase securely outside
the checkout, kit and customer machine:

```sh
python scripts/release/license_tool.py keygen --out /secure/issuer.pem
python scripts/release/license_tool.py pubkey --key /secure/issuer.pem
python scripts/release/license_tool.py template > unsigned.json
# Edit unsigned.json and set the holder, expiry and product section.
python scripts/release/license_tool.py sign --key /secure/issuer.pem unsigned.json -o license.json
python scripts/release/license_tool.py verify license.json --trust matrix_updater/license_keys.json
python scripts/release/license_tool.py show license.json
python scripts/release/license_tool.py machine-id
```

Add the printed public key under `keys` in `license_keys.json` before building
the kit; several keys may coexist during rotation. Never add a private key to
the repository. For a machine-bound licence set `machines` in the product
section to a list containing one or more exact `serial:<DMI serial>` or
`mac:<physical MAC>` identifiers from the target box's Updates page or its
`machine-id` command. Omit `machines` for an unbound licence. An empty list
matches no box. Other products and unrecognised fields do not affect this box.
