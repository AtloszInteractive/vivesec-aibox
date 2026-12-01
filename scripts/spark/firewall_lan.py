#!/usr/bin/env python3
"""The `lan` set of the Matrix host firewall (MATRIX_FIREWALL=on, spark_install.py).

`lan` in MATRIX_FIREWALL_ADMIN/_BOX/_USERS means the IPv4 networks the machine's physical
interfaces are on now: the set follows the address the machine has where it stands, not
the one it had at installation (like the Dokumentum AI's prep firewall). Until an
interface has an address the set is empty, so what only `lan` may reach stays closed.

    firewall_lan.py load FILE   the table of FILE with the set filled, in one nft transaction
                                (vivesec-matrix-firewall.service, at boot and on reload)
    firewall_lan.py refresh     refill the set (vivesec-matrix-firewall-lan.timer); nothing
                                while the table is not loaded (stopped by hand: it stays off)

Stdlib only; spark_install.py installs it to /opt/vivesec-matrix/firewall/.
"""
import ipaddress
import subprocess
import sys
from pathlib import Path

TABLE = "inet vivesec_matrix"
LAN_SET = "lan4"


def run(*args, stdin=None):
    return subprocess.run(args, input=stdin, capture_output=True, text=True, check=False)


def lan_networks(routes=None, net_dir=Path("/sys/class/net")):
    """The IPv4 networks directly on a physical interface (one with a device behind it, so not
    lo, docker0, veth, bridges or VPNs), overlaps merged: an nft interval set refuses them."""
    if routes is None:
        routes = run("ip", "-4", "route", "show", "scope", "link", "proto", "kernel").stdout
    networks = []
    for line in routes.splitlines():
        fields = line.split()
        if "dev" not in fields[:-1]:
            continue
        if not (Path(net_dir) / fields[fields.index("dev") + 1] / "device").exists():
            continue
        try:
            network = ipaddress.ip_network(fields[0], strict=False)
        except ValueError:
            continue
        if network.version == 4 and not network.is_loopback and not network.is_link_local:
            networks.append(network)
    return list(ipaddress.collapse_addresses(networks))


def lan_addresses(listing=None, net_dir=Path("/sys/class/net")):
    """The machine's own IPv4 addresses on the physical interfaces (as lan_networks picks them),
    sorted: the addresses the web front answers to when MATRIX_WEB_IPS is unset."""
    if listing is None:
        try:
            listing = run("ip", "-4", "-o", "address", "show", "scope", "global").stdout
        except OSError:
            listing = ""
    found = set()
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) < 4 or fields[2] != "inet":
            continue
        if not (Path(net_dir) / fields[1].split("@")[0] / "device").exists():
            continue
        try:
            address = ipaddress.ip_interface(fields[3]).ip
        except ValueError:
            continue
        if not address.is_loopback and not address.is_link_local:
            found.add(address)
    return [str(address) for address in sorted(found)]


def set_commands(networks):
    text = "flush set %s %s\n" % (TABLE, LAN_SET)
    if networks:
        text += "add element %s %s { %s }\n" % (TABLE, LAN_SET, ", ".join(map(str, networks)))
    return text


def nft(text):
    result = run("nft", "-f", "-", stdin=text)
    if result.returncode:
        sys.stderr.write(result.stderr)
    return result.returncode


def load(path):
    rules = Path(path).read_text()
    if nft(rules + set_commands(lan_networks())) == 0:
        return 0
    # Never leave the machine without its table: closed for `lan` until the next refresh.
    sys.stderr.write("loading with the lan set failed; loaded with an empty one\n")
    return nft(rules)


def refresh():
    if run("nft", "list", "set", *TABLE.split(), LAN_SET).returncode:
        return 0
    return nft(set_commands(lan_networks()))


def main(argv):
    if len(argv) == 2 and argv[0] == "load":
        return load(argv[1])
    if argv == ["refresh"]:
        return refresh()
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
