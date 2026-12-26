#!/usr/bin/env python3
"""Matrix AI on a DGX Spark next to the Dokumentum AI (E07 M1).

    sudo python3 spark_install.py --list
    sudo python3 spark_install.py --check            preflight only, changes nothing
    sudo python3 spark_install.py                    every phase
    sudo python3 spark_install.py --resume           skip the phases already done
    sudo python3 spark_install.py --only tunnel      one phase
    sudo python3 spark_install.py --instance office  one further instance: preflight, firewall, dirs, core, verify
    sudo python3 spark_install.py status             what runs, read-only
    sudo python3 spark_install.py models             only download the release's models the box lacks

Runs from an unpacked kit (pack_kit.py): <kit>/KIT.json, <kit>/ui-output.tgz and
<kit>/src/ with this file in src/scripts/spark/. A release kit (pack_release.py)
lists its images in KIT.json instead of carrying ui-output.tgz: nothing is built
on the box then, the loaded images are installed. Settings: /etc/vivesec-matrix/
matrix.conf (matrix.conf.example); MATRIX_* variables of the environment win.

Instances: the Matrix is the first one (vivesec-rag, -adapter, -ui, /var/lib/vivesec-matrix).
MATRIX_INSTANCES names further ones, each with /etc/vivesec-matrix/instances/<name>.conf
(instance.conf.example): vivesec-<service>-<name> containers on ports of their own and
/var/lib/vivesec-matrix/instances/<name>/. The dirs, core and verify phases act on every
instance (--instance on one); the other phases install what the machine shares.

The Spark is shared: the Dokumentum AI owns :80, :443 and SSDP (its ViVeSecBox
adapter), :8443, its loopback ports and the Ollama on 127.0.0.1:11434. This
installer never touches their files, units, containers or firewall table. Once
an administrator stopped and disabled its units (MATRIX_PARTNER=absent), its
ports are free: the paired instance may take :80 and :443, the web front :8443;
the preflight refuses to go on while one of those units still runs or is enabled. With
MATRIX_OLLAMA=shared (default) it uses that Ollama read-only (MATRIX_OLLAMA_URL):
it neither pulls nor deletes a model. With MATRIX_OLLAMA=own it runs an Ollama of
its own (vivesec-ollama, loopback, another port) with its models in
/var/lib/vivesec-matrix-ollama. A release kit pins its models in KIT.json: they come
from the release's USB stick (pack_models.py, aibox-usb.sh models) or, when neither
the stick nor the box holds them, are downloaded (MATRIX_MODEL_SOURCE: the model's
registry by default, a copy of the stick's folder on a web server, or off); either
way each file is checked against the pin. A build kit pulls what is missing.
Either way it
remembers the embedding model's digest, so a changed embedding model stops the
installation instead of mixing vectors in one index.

Phases:
    preflight  platform, docker, nginx, the Ollama and its models, free ports
    firewall   MATRIX_FIREWALL=on (default): the machine's own nft table (inet vivesec_matrix, loaded at
               boot): nothing comes in but SSH from MATRIX_FIREWALL_ADMIN, the ViVeSecBox's ports from
               MATRIX_FIREWALL_BOX and the web front from MATRIX_FIREWALL_USERS (each `lan` by default);
               off removes it
    vault      MATRIX_VAULT=on: /var/lib/vivesec-matrix lives in a LUKS2 volume (a file, opened
               at boot without a person); off (default) leaves everything as it is
    ollama     MATRIX_OLLAMA=own: the Matrix's own Ollama (GPU over CDI) and its models;
               shared (default) uses the Dokumentum AI's and removes an own one
    gate       the machine's GPU gate (model_gate/gate.py, loopback MATRIX_GPU_GATE_PORT): every
               adapter's model calls go through it, a chat before agent tasks before background work
    dirs       /var/lib/vivesec-matrix and its secrets (RAG key, tunnel forward key); each
               further instance's folder and RAG key
    images     vivesec-adapter, -rag, -ui built from the kit (10-build-images.sh),
               or the release kit's loaded images tagged :latest
    clamav     upload scanner (clamav_deploy.py), loopback :3310
    render     MATRIX_DECK_RENDER=on (default): the deck renderer (deck_render/, LibreOffice in a
               read-only container of its own, loopback MATRIX_DECK_RENDER_PORT): the slide pictures
               of the decks the adapters write (previews, visual check); off removes it
    auth       sign-in service (auth_deploy.py) with the tunnel sign-in on
    graph      relationship analysis (E26): Neo4j (loopback) + vivesec-graph, built
               and tested from the kit; MATRIX_GRAPH=off leaves it out
    core       vivesec-rag, vivesec-adapter (standalone, loopback, its model calls through the gate), vivesec-ui (loopback),
               and the same for each further instance; the one with MATRIX_INTEGRATION=vivesecbox
               pairs with the ViVeSecBox (pairing over plain HTTP, the rest over mutual TLS)
    superagent MATRIX_SUPERAGENT=on: ViveFlow (AI1Q's SuperAgent) in a container without a network, reached
               and served by one relay (viveflow_relay.py); MATRIX_SUPERAGENT_WEB_SEARCH=on lets it reach
               the Brave search with the customer's own key and nothing else; off (default) removes it.
               The web front serves it on a TLS port of its own (MATRIX_SUPERAGENT_TLS_PORT)
    tunnel     tunnel gateway + front (MATRIX_TUNNEL_PKI), optional dev firewall rule
    web        MATRIX_WEB_PORT: one HTTPS front for the local accounts of every instance (the
               matrix_app cookie, set by /_app/<name>, picks the instance); its certificate from
               the box's own CA (MATRIX_WEB_PKI=own) or from /etc/vivesec-matrix/web-pki (files)
    updater    signed updates (matrix_updater, MATRIX_UPDATE): its libraries from the
               kit's wheels, a check timer and the approval path unit
    power      the box status for the administration pages (every minute) and, with
               MATRIX_POWER_CONTROL=on (default), shutting down or restarting from them
               (matrix_updater/power.py: waits for every instance's jobs, then systemctl);
               MATRIX_POWER_BUTTON=on (default): the power button waits for the jobs too;
               any other shutdown is shown on the pages as well
    verify     every service answers; the gateway refuses what it must refuse
"""
import argparse
from decimal import Decimal
import hashlib
import http.client
import ipaddress
import json
import math
import os
import re
import secrets
import shlex
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import urllib.parse
import zipfile
from pathlib import Path

from firewall_lan import LAN_SET, lan_addresses, lan_networks, set_commands
import vllm_models
HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
KIT = SRC.parent

PHASES = ("preflight", "firewall", "vault", "ollama", "gate", "dirs", "images", "clamav", "render", "video", "auth", "graph",
          "core", "superagent", "tunnel", "web", "updater", "power", "verify")
CONF_FILE = Path("/etc/vivesec-matrix/matrix.conf")
ROOT = Path("/var/lib/vivesec-matrix")
STATE_FILE = ROOT / "install-state"
EMBED_RECORD = ROOT / "state" / "embed-model.json"
OPT = Path("/opt/vivesec-matrix")
GRAPH_SECRETS = ROOT / "graph-secrets"
UNIT_DIR = Path("/etc/systemd/system")
FRONT_DIR = Path("/etc/vivesec-matrix/front")
FILES_PKI = Path("/etc/vivesec-matrix/tunnel-pki")
FRONT_PKI = ROOT / "front-pki"
# The web front (MATRIX_WEB_PORT): its configuration, the public CA certificate (outside the 0700
# /etc/vivesec-matrix: nginx workers run as www-data), a customer's own certificate
# (MATRIX_WEB_PKI=files), the box's own CA (own) and the copy nginx reads.
WEB_DIR = Path("/etc/vivesec-matrix/web")
WEB_PUBLIC = Path("/usr/local/share/vivesec-matrix-web")
WEB_FILES_PKI = Path("/etc/vivesec-matrix/web-pki")
WEB_TLS = ROOT / "web-tls"
WEB_PKI = ROOT / "web-pki"
WEB_UNIT = "vivesec-matrix-web.service"
# MATRIX_WEB_IPS unset: the certificate follows the box's addresses (DHCP); the last ones it was made for.
WEB_REFRESH_UNIT = "vivesec-matrix-web-refresh.service"
WEB_REFRESH_TIMER = "vivesec-matrix-web-refresh.timer"
WEB_ADDRESSES = WEB_PKI / "addresses"
INSTALLED_KIT = Path("/opt/vivesec-matrix-kit")
WEB_CA_NAME = "matrix-ca.cer"
TLS_TOOL = SRC / "scripts" / "jetson" / "standalone" / "tls-pki.sh"
VAULT_TOOL = SRC / "scripts" / "jetson" / "standalone" / "vault.py"
VAULT_CONF = Path("/etc/aibox/standalone.conf")
VAULT_IMAGE = Path("/var/lib/vivesec-matrix-vault.img")
VAULT_MOUNT = Path("/var/lib/vivesec-matrix-vault")
VAULT_NAME = "matrix_vault"
VAULT_UNIT = "aibox-vault.service"
# Every service that reads or writes ROOT starts only once the volume is open.
VAULT_DEPENDENTS = ("vivesec-matrix-tunnel.service", "vivesec-matrix-front.service", WEB_UNIT,
                    "vivesec-matrix-video-proxy.service", "vivesec-matrix-superagent.service",
                    "vivesec-matrix-pki-sync.service", "vivesec-matrix-updater-check.service",
                    "vivesec-matrix-updater-request.service", "vivesec-matrix-clamav-defs.service",
                    "vivesec-matrix-timezone.service", "vivesec-matrix-power-request.service", "vivesec-matrix-power-status.service",
                    "vivesec-matrix-power-boot.service", "vivesec-matrix-power-watch.service")
# Their timers and path unit only start those services, so they need no drop-in, and must not get
# one: timers.target and paths.target come before basic.target, every service (aibox-vault too)
# after it, so ordering a timer or path unit after aibox-vault is a cycle. systemd breaks it by
# dropping a job of its own choice: paths.target at boot, docker's stop at shutdown (the
# Dokumentum AI's containers then die uncleanly). They are only stopped while the data moves.
VAULT_TRIGGERS = ("vivesec-matrix-pki-sync.timer", "vivesec-matrix-updater-check.timer",
                  "vivesec-matrix-updater-request.path", "vivesec-matrix-clamav-defs.path",
                  "vivesec-matrix-timezone.path", "vivesec-matrix-power-status.timer",
                  "vivesec-matrix-power-request.path")
# A path unit started at boot, before the volume opened, watches the folder below the mount point
# and never sees the requests written on the volume: vault.py restarts it once mounted.
VAULT_REARM = ("vivesec-matrix-updater-request.path", "vivesec-matrix-clamav-defs.path",
               "vivesec-matrix-power-request.path", "vivesec-matrix-timezone.path")
VAULT_DROPIN = "vivesec-matrix-vault.conf"
PARTNER_PKI = Path("/run/vivetech-vivesec-adapter/pki")
PARTNER_ADAPTER_UNIT = "vivetech-vivesec-adapter.service"
OLLAMA_CONTAINER = "vivesec-ollama"
# Outside the encrypted volume: public model weights, and the Ollama may start before the volume opens.
OLLAMA_DIR = Path("/var/lib/vivesec-matrix-ollama")
# A release's models, copied from its USB stick by aibox-usb.sh (same disk as OLLAMA_DIR):
# nothing in it is trusted until the ollama phase checked it against the signed kit.
OLLAMA_INCOMING = Path("/var/lib/vivesec-matrix-ollama.incoming")
VLLM_DIR = vllm_models.VLLM_DIR
VLLM_INCOMING = vllm_models.VLLM_INCOMING
OLLAMA_PULL_TIMEOUT = 6 * 3600
# MATRIX_MODEL_SOURCE: where a release's pinned models come from when neither the box nor its stick
# holds them. registry: the registry the model is named after (registry.ollama.ai); an http(s):// URL:
# a copy of a stick's models/ folder on a web server; off: the stick only. Whatever the source,
# every file is checked against the signed kit's pins before Ollama sees it.
MODEL_SOURCE_REGISTRY = "registry"
MODEL_SOURCE_URL = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/%-]*)?$")
MODEL_MANIFEST_ACCEPT = "application/vnd.docker.distribution.manifest.v2+json"
MODEL_DOWNLOAD_TIMEOUT = 60
MODEL_DOWNLOAD_TRIES = 8
MODEL_PROGRESS_EVERY = 30
# Every address but the last gets this long to connect (as the updater's connect_in_turn): where a router
# announces IPv6 that reaches nothing, a download would otherwise wait a minute per IPv6 address of the CDN.
MODEL_CONNECT_FALLBACK = 5.0
# The model CDN publishes IPv6 addresses; where IPv6 is a black hole (office routers) Ollama's
# downloads stall instead of falling back. Our container's resolver prefers IPv4, as an
# /etc/gai.conf line would on the host (left alone: it is shared).
OLLAMA_GAI = Path("/etc/vivesec-matrix/ollama-gai.conf")
OLLAMA_GAI_TEXT = "# Written by spark_install.py: the own Ollama prefers IPv4.\nprecedence ::ffff:0:0/96  100\n"
PREP_TABLE = "inet vivesec_prep_v2"
FIREWALL_COMMENT = "vivesec-matrix-tunnel"
FIREWALL_WEB_COMMENT = "vivesec-matrix-web"
# MATRIX_FIREWALL=on: the machine's own firewall, a table of ours next to whatever else filters.
HOST_TABLE = "inet vivesec_matrix"
HOST_FIREWALL_FILE = Path("/etc/vivesec-matrix/firewall.nft")
HOST_FIREWALL_UNIT = "vivesec-matrix-firewall.service"
HOST_FIREWALL_MODES = ("on", "off")
# Who may reach what: SSH, the ViVeSecBox's ports, the web front.
FIREWALL_SOURCE_KEYS = {"admin": "MATRIX_FIREWALL_ADMIN", "box": "MATRIX_FIREWALL_BOX",
                        "users": "MATRIX_FIREWALL_USERS"}
LAN = "lan"

# Ports of the system: never ours, whatever the settings say.
SYSTEM_TCP = (22, 11000)
# Ports of the other product while it is on the machine (MATRIX_PARTNER=present).
PARTNER_TCP = (80, 443, 8443, 8098, 11434, 18083, 18084, 18085, 18086, 18200)
RESERVED_TCP = SYSTEM_TCP + PARTNER_TCP
PARTNER_MODES = ("present", "absent")
# MATRIX_PARTNER=absent: the paired instance answers the ViVeSecBox where the Dokumentum AI adapter did.
PAIRED_LOW_PORTS = {"MATRIX_ADAPTER_PORT": 80, "MATRIX_TLS_PORT": 443}
# Units of the Dokumentum AI that hold its ports or start its stack again (the broker, on an unlock,
# starts the update watcher, the app and its ViVeSecBox adapter). MATRIX_PARTNER=absent needs every one
# stopped and none enabled; they are never deleted.
PARTNER_UNITS = (PARTNER_ADAPTER_UNIT, "vivetech-vivesec-kulcsor.service", "vivetech-app.service",
                 "vivetech-lifecycle-updater.service", "vivetech-box-broker.service", "vivetech-box-agent.service",
                 "vivetech-box-gateway.service", "vivetech-spark-autostart.timer")

DEFAULTS = {
    "MATRIX_PARTNER": "present",
    "MATRIX_OLLAMA": "shared",
    "MATRIX_OLLAMA_URL": "http://127.0.0.1:11434",
    "MATRIX_OLLAMA_IMAGE": "ollama/ollama:0.40.18",
    "MATRIX_EMBED_PORT": "8091",
    "MATRIX_LLM_PORT": "8093",
    "MATRIX_EMBED_MEMORY": "0.1",
    "MATRIX_LLM_MEMORY": "0.5",
    "MATRIX_LLM_MAX_SEQS": "12",
    "MATRIX_LLM_MAX_LEN": "131072",
    "MATRIX_VLLM_START_WAIT": "600",
    "MATRIX_GEN_MODEL": "qwen3.6:35b",
    "MATRIX_EMBED_MODEL": "bge-m3",
    "MATRIX_MODEL_SOURCE": MODEL_SOURCE_REGISTRY,
    "MATRIX_NUM_CTX": "65536",
    "MATRIX_RAG_PORT": "8090",
    "MATRIX_ADAPTER_PORT": "8088",
    "MATRIX_UI_PORT": "8080",
    "MATRIX_AUTH_PORT": "8097",
    "MATRIX_CLAMAV_PORT": "3310",
    # Y1: an administrator may download virus definitions (freshclam, database.clamav.net) from the admin page.
    "MATRIX_CLAMAV_ONLINE": "on",
    "MATRIX_DECK_RENDER": "on",
    "MATRIX_DECK_RENDER_PORT": "8086",
    "MATRIX_VIDEO": "off",
    "MATRIX_VIDEO_PORT": "8087",
    "MATRIX_VIDEO_THREADS": "10",
    "MATRIX_SUPERAGENT": "off",
    "MATRIX_SUPERAGENT_PORT": "8089",
    "MATRIX_SUPERAGENT_TLS_PORT": "8444",
    "MATRIX_SUPERAGENT_WEB_SEARCH": "off",
    # IANA zone of the box ("Europe/Berlin"). Empty: the host's zone stays (no guess; UTC is warned about).
    "MATRIX_TIMEZONE": "",
    "MATRIX_GATEWAY_PORT": "18476",
    "MATRIX_TUNNEL_PORT": "7476",
    "MATRIX_TUNNEL_PKI": "off",
    "MATRIX_TUNNEL_FIREWALL": "off",
    "MATRIX_FIREWALL": "on",
    "MATRIX_FIREWALL_ADMIN": LAN,
    "MATRIX_FIREWALL_BOX": LAN,
    "MATRIX_FIREWALL_USERS": LAN,
    "MATRIX_ACCEPT_EMBED_CHANGE": "no",
    "MATRIX_GRAPH": "off",
    "MATRIX_GRAPH_PROFILE": "",
    "MATRIX_GRAPH_ADMINS": "admin",
    "MATRIX_GRAPH_PORT": "8095",
    "MATRIX_BROKER_PORT": "8099",
    "MATRIX_NEO4J_PORT": "7687",
    "MATRIX_GPU_GATE_PORT": "8094",
    "MATRIX_GPU_GATE_GRACE": "2",
    "MATRIX_GPU_GATE_MAX_WAIT": "240",
    # P9: model calls at once (own Ollama only; a shared one stays at 1), the most of them for office
    # tasks/heavy jobs (empty: all but the chat slot) and for background work, and each adapter's heavy workers.
    "MATRIX_GPU_GATE_SLOTS": "4",
    "MATRIX_GPU_GATE_MAX_TASK": "",
    "MATRIX_GPU_GATE_MAX_BACKGROUND": "1",
    "MATRIX_HEAVY_WORKERS": "2",
    "MATRIX_NEO4J_IMAGE": "neo4j:5-community",
    "MATRIX_GRAPH_START_WAIT": "600",
    "MATRIX_LICENSE": "off",
    "MATRIX_UPDATE": "off",
    "MATRIX_UPDATE_URL": "",
    "MATRIX_UPDATE_CHANNEL": "stable",
    "MATRIX_POWER_CONTROL": "on",
    "MATRIX_POWER_DRAIN_MINUTES": "60",
    "MATRIX_POWER_BUTTON": "on",
    "MATRIX_TUNNEL_AUTOCREATE": "analyst",
    "MATRIX_TUNNEL_OWNER_ADMIN": "on",
    "MATRIX_TUNNEL_DEFAULT_DRIVES": "/storage/drives/common/",
    "MATRIX_TUNNEL_ROOM_CHOICE": "off",
    "MATRIX_APP_LABELS": "",
    "MATRIX_VAULT": "off",
    "MATRIX_VAULT_SIZE": "512G",
    "MATRIX_VAULT_UNLOCK": "keyfile",
    "MATRIX_VAULT_RECOVERY_OUT": "",
    "MATRIX_INSTANCES": "",
    "MATRIX_WEB_PORT": "",
    "MATRIX_WEB_PKI": "own",
    "MATRIX_WEB_DNS": "",
    "MATRIX_WEB_IPS": "",
}
# The generation models the installer knows and what each needs (README "Model swap"). A model not
# listed runs with GEN_MODEL_BASE, the settings of qwen3.6:35b. ollama_image and num_ctx are defaults
# (MATRIX_OLLAMA_IMAGE and MATRIX_NUM_CTX in matrix.conf win); think and think_level become
# ADAPTER_THINK and ADAPTER_THINK_LEVEL (and GRAPH_LLM_THINK_LEVEL; matrix.conf ADAPTER_* lines win);
# min_ollama is the oldest Ollama that runs the model; num_predict and prompt_profile become
# ADAPTER_NUM_PREDICT (the chat answer's token budget) and ADAPTER_PROMPT_PROFILE (the model's
# extra prompt rules: "standard" or "strict", adapter/README.md); chat_top_k, when set, becomes
# ADAPTER_CHAT_TOP_K (the passages of an Office chat question in place of the UI's 5) and
# max_context_tokens ADAPTER_MAX_CONTEXT_TOKENS (the passages' budget; unset: the image's 4000);
# spellcheck, when set, becomes ADAPTER_SPELLCHECK (the spelling guard; unset: the image's off).
GEN_MODEL_BASE = {"ollama_image": DEFAULTS["MATRIX_OLLAMA_IMAGE"], "min_ollama": "",
                  "num_ctx": DEFAULTS["MATRIX_NUM_CTX"], "think": "off", "think_level": "",
                  "num_predict": "2048", "prompt_profile": "standard", "chat_top_k": "",
                  "max_context_tokens": "", "spellcheck": ""}
GEN_MODELS = {
    "qwen3.6:35b": {},
    # On trial (A/B measurement 2026-12-05): /api/show thinking.values [false, low, medium, high,
    # xhigh, max], default high. think:false turns it off (empty thinking); the string "off" is no
    # level of it and gets high, so no think_level. It mixes Chinese characters into Hungarian
    # answers, writes the prompt's labels and long chat answers: the strict prompt rules. Its Office
    # chat answered better from 10 passages than from 5 (chat top_k measurement 2026-12-05). Ten
    # passages of a wide table (rows are never split) came to 5800 on the dev Spark (591 each at most):
    # 8000 keeps them. The budget counts words x 1.3 (dense Hungarian and figures run about 2.5x more
    # real tokens): 8000 stays far below num_ctx. It misspells 5-7 Hungarian words per 1000 whatever
    # the sampling (V4); the spelling guard halves that for 0.3 s an answer (26/1 measurement).
    "qwen4:35b-a3b": {"ollama_image": "ollama/ollama:0.40.21", "min_ollama": "0.40.21",
                      "prompt_profile": "strict", "chat_top_k": "10", "max_context_tokens": "8000",
                      "spellcheck": "fix"},
}
OLLAMA_RELEASE_IMAGE = re.compile(r"^(?:docker\.io/)?ollama/ollama:v?(\d+)\.(\d+)\.(\d+)(?:@sha256:[0-9a-f]{64})?$")
OLLAMA_MODES = ("shared", "own")
WEB_PKI_MODES = ("own", "files")
DNS_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
VAULT_MODES = ("on", "off")
VAULT_UNLOCK_MODES = ("keyfile", "usb")
PKI_MODES = ("off", "files", "partner-dev", "paired")
FIREWALL_MODES = ("off", "dropin-dev")
GRAPH_MODES = ("on", "off")
DECK_RENDER_MODES = ("on", "off")
DECK_RENDER_CONTAINER = "vivesec-deck-render"
DECK_RENDER_IMAGE = "vivesec-deck-render"
VIDEO_CONTAINER = "vivesec-video"
VIDEO_IMAGE = "vivesec-video"
VIDEO_UNIT = "vivesec-matrix-video-proxy.service"
VIDEO_PROXY = OPT / "video-proxy.py"
VIDEO_DEFAULT_BYTES = 209715200
VIDEO_DEFAULT_SECONDS = 600
# Measured peak 5.6 GB (10 minutes of 1080p with transcript, page cache included).
VIDEO_MEMORY = 10 * 1024 ** 3
VIDEO_BUILD_FREE = 16 * 1024 ** 3
SUPERAGENT_CONTAINER = "vivesec-superagent"
SUPERAGENT_IMAGE = "vivesec-superagent"
SUPERAGENT_UNIT = "vivesec-matrix-superagent.service"
SUPERAGENT_RELAY = OPT / "viveflow-relay.py"
# What the box's owner puts in place: license.json, brand/ (brand.json and its pictures) and, for the web
# search, the customer's own Brave key. The key never goes into matrix.conf, a log or a command line.
SUPERAGENT_DIR = Path("/etc/vivesec-matrix/superagent")
SUPERAGENT_KEY_FILE = SUPERAGENT_DIR / "brave-search.key"
SUPERAGENT_BRAND = "vivesec"
SUPERAGENT_APP = "/opt/super-agent-web"
SUPERAGENT_OWNER = (1000, 3000)
SUPERAGENT_ADMIN = "viveflow-breakglass"
SUPERAGENT_SEARCH_HOST = "api.search.brave.com"
SUPERAGENT_MODES = ("on", "off")
# Closed on the TLS port. The integration API (only the box calls it, on loopback) and the password sign-in:
# the box's own sign-in is the only way in, the emergency administrator uses an SSH tunnel. Then the doors
# for other programs: their keys and tokens would outlive a user's sign-out or suspension.
SUPERAGENT_CLOSED = (r"^/(api/integration/|api/auth/(login|oidc)|openapi\.json|docs|redoc|v1/|mcp|a2a|\.well-known/|"
                     r"api/(device|endpoints|triggers|actions|addin)(/|$)|addin/)")
SUPERAGENT_ABOUT = """[product]
name = "ViveFlow"
security_support_until = "2027-11"

[provider]
name = "AI1Q Ltd."
email = "info@ai1q.ai"
security_email = "security@ai1q.ai"
web = "https://ai1q.ai"

[conformity]
ce_marking = false
"""
UPDATE_MODES = ("on", "off")
AUTOCREATE_MODES = ("analyst", "off")
OWNER_ADMIN_MODES = ("on", "off")
# How the ViVeSecBox passes the room the user chose through the tunnel (open question, P4).
ROOM_CHOICE_MODES = ("off", "header", "query")
# The names the app switcher shows (the tile name is not settled): `id=name,...`.
APP_LABEL = re.compile(r"^[^\x00-\x1f\x7f,=%\"'\\$;`<>]{1,40}$")
UPDATE_CHANNELS = ("stable", "pilot", "labor")
PORT_KEYS = ("MATRIX_RAG_PORT", "MATRIX_ADAPTER_PORT", "MATRIX_UI_PORT", "MATRIX_AUTH_PORT",
             "MATRIX_CLAMAV_PORT", "MATRIX_GATEWAY_PORT", "MATRIX_TUNNEL_PORT",
             "MATRIX_GRAPH_PORT", "MATRIX_BROKER_PORT", "MATRIX_NEO4J_PORT", "MATRIX_GPU_GATE_PORT",
             "MATRIX_DECK_RENDER_PORT", "MATRIX_VIDEO_PORT", "MATRIX_SUPERAGENT_PORT")
GRAPH_PORT_KEYS = ("MATRIX_GRAPH_PORT", "MATRIX_BROKER_PORT", "MATRIX_NEO4J_PORT")
# Who may hold each port when it is already in use: our container or our unit.
PORT_OWNERS = {"MATRIX_RAG_PORT": "vivesec-rag", "MATRIX_ADAPTER_PORT": "vivesec-adapter",
               "MATRIX_UI_PORT": "vivesec-ui", "MATRIX_AUTH_PORT": "vivesec-auth",
               "MATRIX_CLAMAV_PORT": "vivesec-clamav", "MATRIX_GATEWAY_PORT": "unit:vivesec-matrix-tunnel",
               "MATRIX_TUNNEL_PORT": "unit:vivesec-matrix-front", "MATRIX_GRAPH_PORT": "vivesec-graph",
               "MATRIX_BROKER_PORT": "vivesec-adapter", "MATRIX_NEO4J_PORT": "vivesec-neo4j",
               "MATRIX_GPU_GATE_PORT": "unit:vivesec-matrix-gpu-gate",
               "MATRIX_DECK_RENDER_PORT": DECK_RENDER_CONTAINER,
               "MATRIX_VIDEO_PORT": "unit:vivesec-matrix-video-proxy",
               "MATRIX_SUPERAGENT_PORT": "unit:vivesec-matrix-superagent"}
# matrix.conf may set adapter behaviour (ADAPTER_APP_MODE, ADAPTER_PURPOSE, ...),
# but not what the installer owns: where it listens, how identity, storage and
# the services it talks to are wired.
ADAPTER_OWNED = re.compile(
    r"^ADAPTER_(HOST|PORT|TLS[A-Z_]*|DISCOVERY[A-Z_]*|HTTP_SCOPE|INTEGRATION|IDENTITY_[A-Z_]+|DIRECTORY|"
    r"WEB_IDENTITY_MODE|AUTH_URL|LINK_KEY_FILE|LOCAL_PREFIX|ENTITLEMENTS|UI_VERSION|MATRIX_RELAY_[A-Z_]+|"
    r"STORAGE_MODE|CLAMD|DECK_RENDER_URL|VIDEO|VIDEO_URL|VIDEO_KEY_FILE|GPU_BROKER_PORT|"
    r"GRAPH_ADMINS|TENANT_ID|DRIVE_PREFIX|ACL_RULES|"
    r"[A-Z_]*_DIR|[A-Z_]*_PATH|NUM_CTX|ANALYZE_NUM_CTX|GEN_MODEL)$")
# Extra instances (MATRIX_INSTANCES): another app (e.g. the Office AI) with its own rag, adapter and ui
# next to the first one, the Matrix. The machine's services (Ollama, auth, ClamAV, tunnel, updater) are shared.
INSTANCES_DIR = Path("/etc/vivesec-matrix/instances")
MAIN = "main"
INSTANCE_ID = re.compile(r"^[a-z][a-z0-9]{1,15}$")
# "main" names the first instance on the command line; parked containers are called <name>-prev-<stamp>.
# "viveflow" is ViveFlow in the app switcher.
RESERVED_INSTANCE_IDS = (MAIN, "prev", "all", "viveflow")
INSTANCE_SERVICES = ("rag", "adapter", "ui")
INSTANCE_PORT_KEYS = ("MATRIX_RAG_PORT", "MATRIX_ADAPTER_PORT", "MATRIX_UI_PORT")
# Only the paired instance (MATRIX_INTEGRATION=vivesecbox): its mutual-TLS port, SSDP discovery and
# the UI version the ViVeSecBox loads on its tile (P8).
PAIRED_KEYS = ("MATRIX_TLS_PORT", "MATRIX_DISCOVERY", "MATRIX_UI_VERSION")
# "latest" is the ViVeSec's own UI; another name (e.g. office) must already be uploaded there with
# the Office AI bootloader, else the tile stays empty.
UI_VERSION_DEFAULT = "latest"
UI_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# The Office AI bundle the paired adapter serves to that bootloader (kit office-app/, pack_kit --office-app).
OFFICE_APP = "office-app"
OFFICE_APP_KIND = "vivesec-office-app"
UI_APP_MOUNT = "/ui-app"
# The company profile every instance shares (R-K7): ROOT/company, in each adapter at this path
# (ADAPTER_COMPANY_DIR). The instances' own profiles (templates/company) are taken into it once.
COMPANY_DIR_NAME = "company"
COMPANY_MOUNT = "/company"
COMPANY_TOOL = SRC / "adapter" / "company_migrate.py"
INSTANCE_KEYS = ("MATRIX_INTEGRATION", "MATRIX_GRAPH") + INSTANCE_PORT_KEYS + PAIRED_KEYS
INTEGRATIONS = ("standalone", "vivesecbox")
PAIRED = "vivesecbox"
DISCOVERY_MODES = ("on", "off")
# The phases that act on each instance; the others install what the machine shares.
INSTANCE_PHASES = ("dirs", "core", "verify")
# The tunnel phase replaces the prototype, so its units may hold these ports until then.
PROTOTYPE_PORT_UNITS = {"MATRIX_GATEWAY_PORT": "matrix-stub.service", "MATRIX_TUNNEL_PORT": "matrix-front.service"}
# The first prototype of the tunnel front (dev Spark, 2026-11-21) is replaced by this installer.
PROTOTYPE_UNITS = ("matrix-pki-sync.timer", "matrix-pki-sync.service", "matrix-stub.service",
                   "matrix-front.service")
PROTOTYPE_FILES = ("/etc/systemd/system/matrix-front.service", "/etc/systemd/system/matrix-stub.service",
                   "/etc/systemd/system/matrix-pki-sync.service", "/etc/systemd/system/matrix-pki-sync.timer",
                   "/etc/systemd/system/vivesec-prep-v2-firewall.service.d/matrix-7476.conf",
                   "/etc/systemd/system/vivesec-prep-v2-refresh.service.d/matrix-7476.conf",
                   "/usr/local/sbin/matrix-pki-sync.sh", "/usr/local/sbin/matrix-7476-fw.sh")
PROTOTYPE_DIRS = ("/etc/matrix-front", "/var/lib/matrix-front", "/usr/local/lib/matrix-front",
                  "/var/log/matrix-front")


class InstallError(Exception):
    pass


def log(message):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), message), flush=True)


# ---------------------------------------------------------------- settings

def parse_conf(text, label="matrix.conf"):
    """KEY=value lines (shell quoting allowed); comments and blanks ignored."""
    values = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, raw = line.partition("=")
        key = key.strip()
        if not sep or not re.match(r"^[A-Z][A-Z0-9_]*$", key):
            raise InstallError("%s line %d is not KEY=value" % (label, number))
        try:
            parts = shlex.split(raw, comments=True)
        except ValueError as e:
            raise InstallError("%s line %d: %s" % (label, number, e))
        values[key] = " ".join(parts)
    return values


def reserved_ports(values):
    """The ports never ours: the system's, and the Dokumentum AI's while it is on the machine."""
    return SYSTEM_TCP if values["MATRIX_PARTNER"] == "absent" else RESERVED_TCP


def port_number(label, key, raw, taken, reserved=RESERVED_TCP, low=None):
    """`raw` as a port of ours: 1024..65535 (or `low`), not in `reserved`, not in `taken` ({port: holder})."""
    raw = raw.strip()
    if not raw.isdigit() or not (1024 <= int(raw) <= 65535 or int(raw) == low):
        raise InstallError("%s%s=%r must be a port number 1024..65535%s"
                           % (label, key, raw, " or %d" % low if low else ""))
    if int(raw) in reserved:
        raise InstallError("%s%s=%s belongs to the Dokumentum AI / the system" % (label, key, raw))
    if int(raw) in taken:
        raise InstallError("%s%s=%s is used twice (%s)" % (label, key, raw, taken[int(raw)]))
    return int(raw)


def instance_settings(name, text, taken, partner="present"):
    """An extra instance from instances/<name>.conf. `taken` ({port: holder}) gets its ports.
    Unlike the machine's modes, anything unclear here stops: a guess could pair or expose an app."""
    label = "instances/%s.conf" % name
    from_file = parse_conf(text, label)
    foreign = sorted(key for key in from_file if key not in INSTANCE_KEYS and not key.startswith("ADAPTER_"))
    if foreign:
        raise InstallError("%s may not set %s: an instance sets only %s and ADAPTER_* behaviour lines; "
                           "the rest is the machine's (matrix.conf)" % (label, ", ".join(foreign),
                                                                         ", ".join(INSTANCE_KEYS)))
    adapter_extra = {key: value for key, value in from_file.items() if key.startswith("ADAPTER_")}
    owned = sorted(key for key in adapter_extra if ADAPTER_OWNED.match(key))
    if owned:
        raise InstallError("%s may not set %s: the installer wires these" % (label, ", ".join(owned)))
    integration = from_file.get("MATRIX_INTEGRATION", "standalone").strip().lower()
    if integration not in INTEGRATIONS:
        raise InstallError("%s: MATRIX_INTEGRATION must be %s, not %r" % (label, " or ".join(INTEGRATIONS),
                                                                          integration))
    graph = from_file.get("MATRIX_GRAPH", "off").strip().lower()
    if graph != "off":
        raise InstallError("%s: MATRIX_GRAPH=%r: an extra instance has no relationship analysis yet "
                           "(only the first one does), set off" % (label, graph))
    paired = integration == PAIRED
    stray = sorted(key for key in PAIRED_KEYS if key in from_file and not paired)
    if stray:
        raise InstallError("%s: %s only for the paired instance (MATRIX_INTEGRATION=vivesecbox)"
                           % (label, ", ".join(stray)))
    discovery = from_file.get("MATRIX_DISCOVERY", "off").strip().lower()
    if discovery not in DISCOVERY_MODES:
        raise InstallError("%s: MATRIX_DISCOVERY must be on or off, not %r" % (label, discovery))
    ui_version = from_file.get("MATRIX_UI_VERSION", UI_VERSION_DEFAULT).strip() or UI_VERSION_DEFAULT
    if not UI_VERSION.match(ui_version):
        raise InstallError("%s: MATRIX_UI_VERSION=%r is not a UI version name (letters, digits, . _ -)"
                           % (label, ui_version))
    instance = {"id": name, "integration": integration, "graph": graph, "adapter_extra": adapter_extra,
                "discovery": discovery, "ui_version": ui_version}
    absent = partner == "absent"
    for key in INSTANCE_PORT_KEYS + (("MATRIX_TLS_PORT",) if paired else ()):
        if not from_file.get(key, "").strip():
            raise InstallError("%s must set %s: the defaults are the first instance's" % (label, key))
        low = PAIRED_LOW_PORTS.get(key) if paired and absent else None
        instance[key] = port_number(label + ": ", key, from_file[key], taken,
                                    SYSTEM_TCP if absent else RESERVED_TCP, low)
        taken[instance[key]] = "%s %s" % (name, key)
    return instance


def main_instance(conf):
    """The first instance (the Matrix): today's containers, ports and data folder."""
    instance = {"id": MAIN, "integration": "standalone", "graph": conf["MATRIX_GRAPH"],
                "adapter_extra": conf["ADAPTER_EXTRA"], "discovery": "off", "ui_version": UI_VERSION_DEFAULT}
    instance.update({key: conf[key] for key in INSTANCE_PORT_KEYS})
    return instance


def all_instances(conf):
    return [main_instance(conf)] + list(conf["INSTANCES"])


def instance_root(instance):
    return ROOT if instance["id"] == MAIN else ROOT / "instances" / instance["id"]


def container_name(instance, service):
    return "vivesec-%s" % service if instance["id"] == MAIN else "vivesec-%s-%s" % (service, instance["id"])


def selected_instances(conf):
    """The instances this run acts on: all of them, or the one --instance names."""
    only = conf.get("ONLY_INSTANCE")
    return [instance for instance in all_instances(conf) if only in (None, instance["id"])]


def paired_instance(conf):
    """The instance that pairs with the ViVeSecBox, None when there is none."""
    return next((instance for instance in conf["INSTANCES"] if instance["integration"] == PAIRED), None)


def paired_pki(instance):
    """Where the paired adapter keeps its pairing certificate (init/commit): its data folder, on the volume."""
    return instance_root(instance) / "adapter" / "pki"


def settings(conf_text="", env=None, read_instance=None, model_server="ollama"):
    """The effective settings. Unknown modes fall back to the safe one (off).
    ADAPTER_* lines of matrix.conf (never of the environment) go to the adapter.
    `read_instance(name)` gives the text of instances/<name>.conf, None when it is missing."""
    env = os.environ if env is None else env
    if model_server not in ("ollama", "vllm"):
        raise InstallError("unknown KIT.json model_server %r" % model_server)
    values = dict(DEFAULTS)
    values["MODEL_SERVER"] = model_server
    from_file = parse_conf(conf_text)
    adapter_extra = {key: value for key, value in from_file.items() if key.startswith("ADAPTER_")}
    owned = sorted(key for key in adapter_extra if ADAPTER_OWNED.match(key))
    if owned:
        raise InstallError("matrix.conf may not set %s: the installer wires these" % ", ".join(owned))
    values.update({key: value for key, value in from_file.items() if key.startswith("MATRIX_")})
    values.update({key: value for key, value in env.items() if key.startswith("MATRIX_")})
    values["ADAPTER_EXTRA"] = adapter_extra
    values["EXPLICIT"] = frozenset(key for key in list(from_file) + list(env) if key.startswith("MATRIX_"))
    if model_server == "vllm":
        for key, default in (("MATRIX_GPU_GATE_SLOTS", "12"), ("MATRIX_GPU_GATE_MAX_TASK", "6"),
                             ("MATRIX_GPU_GATE_MAX_BACKGROUND", "2")):
            if key not in values["EXPLICIT"]:
                values[key] = default
    apply_gen_model(values)
    warnings = []
    values["MATRIX_PARTNER"] = values["MATRIX_PARTNER"].strip().lower()
    if values["MATRIX_PARTNER"] not in PARTNER_MODES:
        # Present keeps its ports reserved: the narrower choice.
        warnings.append("unknown MATRIX_PARTNER=%r -> present" % values["MATRIX_PARTNER"])
        values["MATRIX_PARTNER"] = "present"
    reserved = reserved_ports(values)
    for key, allowed in (("MATRIX_TUNNEL_PKI", PKI_MODES), ("MATRIX_TUNNEL_FIREWALL", FIREWALL_MODES),
                         ("MATRIX_GRAPH", GRAPH_MODES), ("MATRIX_UPDATE", UPDATE_MODES),
                         ("MATRIX_TUNNEL_AUTOCREATE", AUTOCREATE_MODES),
                         ("MATRIX_TUNNEL_OWNER_ADMIN", OWNER_ADMIN_MODES),
                         ("MATRIX_TUNNEL_ROOM_CHOICE", ROOM_CHOICE_MODES),
                         ("MATRIX_CLAMAV_ONLINE", UPDATE_MODES), ("MATRIX_DECK_RENDER", DECK_RENDER_MODES),
                         ("MATRIX_SUPERAGENT_WEB_SEARCH", SUPERAGENT_MODES)):
        values[key] = values[key].strip().lower()
        if values[key] not in allowed:
            warnings.append("unknown %s=%r -> off" % (key, values[key]))
            values[key] = "off"
    # An unclear answer stops: a typo must not remove a program people work in.
    values["MATRIX_SUPERAGENT"] = values["MATRIX_SUPERAGENT"].strip().lower()
    if values["MATRIX_SUPERAGENT"] not in SUPERAGENT_MODES:
        raise InstallError("MATRIX_SUPERAGENT must be on or off, not %r" % values["MATRIX_SUPERAGENT"])
    if values["MATRIX_SUPERAGENT"] == "on" and model_server != "vllm":
        raise InstallError("MATRIX_SUPERAGENT=on needs a vLLM release (its tool calls are only tested there)")
    if values["MATRIX_SUPERAGENT"] == "off" and values["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on":
        warnings.append("MATRIX_SUPERAGENT_WEB_SEARCH=on has no effect with MATRIX_SUPERAGENT=off")
        values["MATRIX_SUPERAGENT_WEB_SEARCH"] = "off"
    values["MATRIX_LICENSE"] = values["MATRIX_LICENSE"].strip().lower()
    if values["MATRIX_LICENSE"] not in ("off", "required"):
        raise InstallError("MATRIX_LICENSE must be off or required")
    channel = values["MATRIX_UPDATE_CHANNEL"].strip().lower()
    values["MATRIX_UPDATE_URL"] = values["MATRIX_UPDATE_URL"].strip().rstrip("/")
    if channel not in UPDATE_CHANNELS:
        warnings.append("unknown MATRIX_UPDATE_CHANNEL=%r -> updates off" % channel)
        values["MATRIX_UPDATE"] = "off"
    values["MATRIX_UPDATE_CHANNEL"] = channel
    if values["MATRIX_UPDATE"] == "on" and not re.match(
            r"^https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$", values["MATRIX_UPDATE_URL"]):
        raise InstallError("MATRIX_UPDATE=on needs MATRIX_UPDATE_URL, an https:// URL")
    # An unclear answer stops: the page must not get (or lose) the power over the machine by a typo.
    values["MATRIX_POWER_CONTROL"] = values["MATRIX_POWER_CONTROL"].strip().lower()
    if values["MATRIX_POWER_CONTROL"] not in ("on", "off"):
        raise InstallError("MATRIX_POWER_CONTROL must be on or off, not %r" % values["MATRIX_POWER_CONTROL"])
    drain = str(values["MATRIX_POWER_DRAIN_MINUTES"]).strip()
    if not drain.isdigit() or not 1 <= int(drain) <= 1440:
        raise InstallError("MATRIX_POWER_DRAIN_MINUTES must be 1-1440 minutes, not %r" % drain)
    values["MATRIX_POWER_DRAIN_MINUTES"] = int(drain)
    values["MATRIX_POWER_BUTTON"] = values["MATRIX_POWER_BUTTON"].strip().lower()
    if values["MATRIX_POWER_BUTTON"] not in ("on", "off"):
        raise InstallError("MATRIX_POWER_BUTTON must be on or off, not %r" % values["MATRIX_POWER_BUTTON"])
    values["MATRIX_VAULT"] = values["MATRIX_VAULT"].strip().lower()
    values["MATRIX_VAULT_UNLOCK"] = values["MATRIX_VAULT_UNLOCK"].strip().lower()
    values["MATRIX_VAULT_SIZE"] = values["MATRIX_VAULT_SIZE"].strip().upper()
    values["MATRIX_VAULT_RECOVERY_OUT"] = values["MATRIX_VAULT_RECOVERY_OUT"].strip()
    # An unclear wish for encryption stops the installation: falling back to "off" would leave data in the clear.
    if values["MATRIX_VAULT"] not in VAULT_MODES:
        raise InstallError("MATRIX_VAULT must be on or off, not %r" % values["MATRIX_VAULT"])
    if values["MATRIX_VAULT"] == "on":
        if values["MATRIX_VAULT_UNLOCK"] not in VAULT_UNLOCK_MODES:
            raise InstallError("MATRIX_VAULT_UNLOCK must be keyfile or usb (a passphrase needs a person at "
                               "every boot: not supported here), not %r" % values["MATRIX_VAULT_UNLOCK"])
        if not re.fullmatch(r"[1-9][0-9]*[GT]", values["MATRIX_VAULT_SIZE"]):
            raise InstallError("MATRIX_VAULT_SIZE must look like 512G or 2T")
        out = values["MATRIX_VAULT_RECOVERY_OUT"]
        if out and (not out.startswith("/") or ".." in out.split("/")
                    or Path(out).is_relative_to(ROOT) or Path(out).is_relative_to(VAULT_MOUNT)):
            raise InstallError("MATRIX_VAULT_RECOVERY_OUT must be an absolute path outside the volume")
    ports = {}
    port_keys = PORT_KEYS + (("MATRIX_EMBED_PORT", "MATRIX_LLM_PORT") if model_server == "vllm" else ())
    for key in port_keys:
        ports[key] = port_number("", key, values[key], {port: name for name, port in ports.items()}, reserved)
    values.update(ports)
    if not values["MATRIX_NUM_CTX"].isdigit():
        raise InstallError("MATRIX_NUM_CTX must be a number")
    # No fallback to UTC for a typo: a wrong zone would run every schedule at the wrong hour.
    values["MATRIX_TIMEZONE"] = values["MATRIX_TIMEZONE"].strip()
    if values["MATRIX_TIMEZONE"] and not zone_known(values["MATRIX_TIMEZONE"]):
        raise InstallError("MATRIX_TIMEZONE must be an IANA time zone name such as Europe/Berlin "
                           "(timedatectl list-timezones), not %r" % values["MATRIX_TIMEZONE"])
    # The GPU gate has no safe fallback: a wrong limit stops the installation (P5).
    for key, low in (("MATRIX_GPU_GATE_GRACE", 0), ("MATRIX_GPU_GATE_MAX_WAIT", 1)):
        raw = str(values[key]).strip()
        if not re.fullmatch(r"\d{1,4}(\.\d{1,3})?", raw) or not low <= float(raw) <= 3600:
            raise InstallError("%s must be a number of seconds (%d-3600), not %r" % (key, low, raw))
        values[key] = raw
    if not values["MATRIX_GRAPH_START_WAIT"].isdigit():
        raise InstallError("MATRIX_GRAPH_START_WAIT must be a number of seconds")
    values["MATRIX_GRAPH_START_WAIT"] = int(values["MATRIX_GRAPH_START_WAIT"])
    admins = [name.strip() for name in values["MATRIX_GRAPH_ADMINS"].split(",") if name.strip()]
    if not admins or not all(re.match(r"^[a-z0-9][a-z0-9._@-]{0,63}$", name) for name in admins):
        raise InstallError("MATRIX_GRAPH_ADMINS must name one or more users")
    values["MATRIX_GRAPH_ADMINS"] = ",".join(admins)
    if values["MATRIX_GRAPH_PROFILE"] and not re.match(r"^[a-z0-9_-]{1,32}$", values["MATRIX_GRAPH_PROFILE"]):
        raise InstallError("MATRIX_GRAPH_PROFILE must be a profile name")
    url = values["MATRIX_OLLAMA_URL"].rstrip("/")
    if not re.match(r"^http://(127\.\d+\.\d+\.\d+|localhost):\d+$", url):
        raise InstallError("MATRIX_OLLAMA_URL must be a loopback http:// URL")
    values["MATRIX_OLLAMA_URL"] = url
    # Like the vault: an unclear wish stops, falling back could start or drop a second model server.
    values["MATRIX_OLLAMA"] = values["MATRIX_OLLAMA"].strip().lower()
    if values["MATRIX_OLLAMA"] not in OLLAMA_MODES:
        raise InstallError("MATRIX_OLLAMA must be shared or own, not %r" % values["MATRIX_OLLAMA"])
    values["MATRIX_OLLAMA_IMAGE"] = values["MATRIX_OLLAMA_IMAGE"].strip()
    if not re.match(r"^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9._-]+)?(@sha256:[0-9a-f]{64})?$",
                    values["MATRIX_OLLAMA_IMAGE"]):
        raise InstallError("MATRIX_OLLAMA_IMAGE must be an image reference")
    values["MATRIX_OLLAMA_PORT"] = None
    if values["MATRIX_OLLAMA"] == "own":
        match = re.match(r"^http://127\.0\.0\.1:(\d+)$", url)
        port = int(match.group(1)) if match else 0
        if not 1024 <= port <= 65535:
            raise InstallError("MATRIX_OLLAMA=own needs MATRIX_OLLAMA_URL=http://127.0.0.1:<port>")
        if port in reserved:
            raise InstallError("MATRIX_OLLAMA=own: port %d belongs to the Dokumentum AI / the system "
                               "(e.g. MATRIX_OLLAMA_URL=http://127.0.0.1:11435)" % port)
        if port in ports.values():
            raise InstallError("MATRIX_OLLAMA_URL port %d is used by another Matrix service" % port)
        values["MATRIX_OLLAMA_PORT"] = port
    if model_server == "vllm":
        if values["MATRIX_OLLAMA"] != "own" or values["MATRIX_PARTNER"] != "absent":
            raise InstallError("vLLM requires MATRIX_OLLAMA=own and MATRIX_PARTNER=absent")
        memories = []
        for key in ("MATRIX_EMBED_MEMORY", "MATRIX_LLM_MEMORY"):
            raw = str(values[key]).strip()
            if not re.fullmatch(r"(?:0|1)(?:\.\d+)?", raw) or not Decimal("0.03") <= Decimal(raw) <= Decimal("0.8"):
                raise InstallError("%s must be between 0.03 and 0.8" % key)
            values[key] = raw
            memories.append(Decimal(raw))
        if sum(memories) > Decimal("0.8"):
            raise InstallError("vLLM memory fractions must total at most 0.8")
        for key, low, high in (("MATRIX_LLM_MAX_SEQS", 1, 32), ("MATRIX_LLM_MAX_LEN", int(values["MATRIX_NUM_CTX"]), None),
                               ("MATRIX_VLLM_START_WAIT", 1, None)):
            raw = str(values[key]).strip()
            try:
                number = int(raw) if re.fullmatch(r"[0-9]+", raw) else -1
            except ValueError:
                number = -1
            if number < low or (high is not None and number > high):
                raise InstallError("%s is outside its permitted range" % key)
            values[key] = number
    gate_slots(values, warnings)
    source = values["MATRIX_MODEL_SOURCE"].strip()
    if source.lower() in (MODEL_SOURCE_REGISTRY, "off"):
        source = source.lower()
    elif MODEL_SOURCE_URL.match(source):
        source = source.rstrip("/")
    else:
        # The files are checked against the pins anyway; an unclear source would only fail later.
        raise InstallError("MATRIX_MODEL_SOURCE must be registry, off or an http(s):// URL of a copy of a "
                           "stick's models/ folder, not %r" % source)
    values["MATRIX_MODEL_SOURCE"] = source
    if values["MATRIX_PARTNER"] == "absent":
        # Fail closed: both would follow a product that is gone (and might come back with another model).
        if values["MATRIX_OLLAMA"] == "shared":
            raise InstallError("MATRIX_PARTNER=absent: there is no Dokumentum AI Ollama to share, "
                               "set MATRIX_OLLAMA=own")
        if values["MATRIX_TUNNEL_PKI"] == "partner-dev":
            raise InstallError("MATRIX_PARTNER=absent: there is no Dokumentum AI pairing to reuse, "
                               "MATRIX_TUNNEL_PKI=partner-dev cannot work (paired or files)")
    values["MATRIX_ACCEPT_EMBED_CHANGE"] = values["MATRIX_ACCEPT_EMBED_CHANGE"].strip().lower() == "yes"
    firewall_settings(values)
    web_settings(values, ports, warnings)
    values["INSTANCES"] = instances_of(values, read_instance)
    superagent_tls_port(values, warnings)
    video_settings(values)
    values["MATRIX_APP_LABELS"] = app_labels(values["MATRIX_APP_LABELS"],
                                             [instance["id"] for instance in all_instances(values)])
    if values["MATRIX_TUNNEL_PKI"] == "paired" and paired_instance(values) is None:
        raise InstallError("MATRIX_TUNNEL_PKI=paired takes the certificate of the paired instance, but no instance "
                           "has MATRIX_INTEGRATION=vivesecbox")
    return values, warnings


def video_settings(values):
    """Validate video settings before any phase can act on them."""
    video = values["MATRIX_VIDEO"].strip().lower()
    ids = {instance["id"] for instance in all_instances(values)}
    if video != "off" and video not in ids:
        raise InstallError("MATRIX_VIDEO must be off or the id of an existing instance")
    values["MATRIX_VIDEO"] = video
    raw = str(values["MATRIX_VIDEO_THREADS"]).strip()
    if not re.fullmatch(r"[0-9]{1,3}", raw) or not 1 <= int(raw) <= 256:
        raise InstallError("MATRIX_VIDEO_THREADS must be an integer from 1 to 256")
    values["MATRIX_VIDEO_THREADS"] = int(raw)
    for instance in all_instances(values):
        extra = instance["adapter_extra"]
        for key, allowed in (("ADAPTER_VIDEO_TRANSCRIPT", ("on", "off")),
                             ("ADAPTER_VIDEO_LANGUAGE", ("auto", "hu", "en", "da", "de"))):
            if key in extra:
                value = extra[key].strip().lower()
                if value not in allowed:
                    raise InstallError("%s: %s has an invalid value" % (instance["id"], key))
                extra[key] = value
        for key, maximum in (("ADAPTER_VIDEO_MAX_BYTES", 1099511627776),
                             ("ADAPTER_VIDEO_MAX_SECONDS", 86400)):
            if key in extra:
                raw = extra[key].strip()
                if not re.fullmatch(r"[0-9]{1,13}", raw) or not 1 <= int(raw) <= maximum:
                    raise InstallError("%s: %s must be an integer from 1 to %d" %
                                       (instance["id"], key, maximum))
                extra[key] = str(int(raw))


def video_instance(conf):
    return next((instance for instance in all_instances(conf)
                 if instance["id"] == conf["MATRIX_VIDEO"]), None)


def video_limits(conf):
    instance = video_instance(conf)
    extra = instance["adapter_extra"] if instance else {}
    return (int(extra.get("ADAPTER_VIDEO_MAX_BYTES", VIDEO_DEFAULT_BYTES)),
            int(extra.get("ADAPTER_VIDEO_MAX_SECONDS", VIDEO_DEFAULT_SECONDS)))


def video_clamav_problem(conf, env=None):
    if conf["MATRIX_VIDEO"] == "off":
        return None
    env = os.environ if env is None else env
    raw = str(env.get("AIBOX_CLAMAV_MAX_MB") or "300").strip()
    if not re.fullmatch(r"[0-9]{1,4}", raw) or not 1 <= int(raw) <= 4000:
        return "AIBOX_CLAMAV_MAX_MB must be 1..4000 for video"
    limit = video_limits(conf)[0]
    if int(raw) * 1024 * 1024 < limit:
        return "ClamAV AIBOX_CLAMAV_MAX_MB=%s is below the video limit %d bytes" % (raw, limit)
    return None


def video_build_space_problem():
    endpoint = os.environ.get("DOCKER_HOST", "")
    if not endpoint:
        result = run("docker", "context", "inspect", "-f", "{{.Endpoints.docker.Host}}", check=False)
        endpoint = result.stdout.strip() if result.returncode == 0 else ""
    if not endpoint.startswith("unix://"):
        return "video source build requires a local Docker endpoint to check disk space"
    result = run("docker", "info", "--format", "{{.DockerRootDir}}", check=False)
    root = Path(result.stdout.strip()) if result.returncode == 0 else None
    if root is None or not root.is_absolute() or not root.is_dir():
        return "cannot determine Docker's local storage directory for the video build"
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        return "cannot check free space at Docker's storage directory %s" % root
    if free < VIDEO_BUILD_FREE:
        return "building the video image needs at least 16 GiB free at %s" % root
    return None


def gate_slots(values, warnings):
    """The model calls running at once (P9): the gate's slots (one of them kept for chat when there are
    more), the Ollama's parallel requests and the adapters' heavy workers. Like the other gate limits,
    a wrong value stops. A shared Ollama is not ours to reconfigure: it gets one call at a time."""
    def count(key, high, empty=None):
        raw = str(values[key]).strip()
        if raw == "" and empty is not None:
            return empty
        if not re.fullmatch(r"\d{1,2}", raw) or not 1 <= int(raw) <= high:
            raise InstallError("%s must be a whole number 1-%d, not %r" % (key, high, raw))
        return int(raw)
    slots = count("MATRIX_GPU_GATE_SLOTS", 16)
    if slots > 1 and values["MATRIX_OLLAMA"] != "own":
        # Only a value set on purpose is worth a warning; the default just means "as many as the Ollama takes".
        if str(values["MATRIX_GPU_GATE_SLOTS"]).strip() != DEFAULTS["MATRIX_GPU_GATE_SLOTS"]:
            warnings.append("MATRIX_OLLAMA=%s: the shared Ollama serves one call at a time, "
                            "MATRIX_GPU_GATE_SLOTS=%d -> 1" % (values["MATRIX_OLLAMA"], slots))
        slots = 1
    shared = max(1, slots - 1)
    values["MATRIX_GPU_GATE_SLOTS"] = slots
    values["MATRIX_GPU_GATE_MAX_TASK"] = min(count("MATRIX_GPU_GATE_MAX_TASK", 16, empty=shared), shared)
    values["MATRIX_GPU_GATE_MAX_BACKGROUND"] = min(count("MATRIX_GPU_GATE_MAX_BACKGROUND", 16), shared)
    values["MATRIX_HEAVY_WORKERS"] = count("MATRIX_HEAVY_WORKERS", 8)


def app_labels(raw, ids):
    """MATRIX_APP_LABELS, normalised (`id=name,...`): the names of the apps in the switcher. A name for an
    app that is not installed, or one with characters a unit file or the shell would read, stops."""
    labels = []
    for entry in raw.split(","):
        if not entry.strip():
            continue
        app, sep, label = entry.partition("=")
        app, label = app.strip(), " ".join(label.split())
        if not sep or app not in ids or not APP_LABEL.match(label) or app in dict(labels):
            raise InstallError("MATRIX_APP_LABELS: %r is not `app=name` for an installed app (%s), a name of up "
                               "to 40 characters without , = %% quotes \\ $ ; ` < >" % (entry.strip(), ", ".join(ids)))
        labels.append((app, label))
    return ",".join("%s=%s" % item for item in labels)


def firewall_settings(values):
    """MATRIX_FIREWALL and its source lists. Like the vault, an unclear wish stops: guessing could
    open the box to everyone or shut its administrator out. FIREWALL_SOURCES: {"admin": [lan or
    networks], ...}; `lan` is resolved on the box (lan_networks)."""
    mode = values["MATRIX_FIREWALL"].strip().lower()
    if mode not in HOST_FIREWALL_MODES:
        raise InstallError("MATRIX_FIREWALL must be on or off, not %r" % mode)
    values["MATRIX_FIREWALL"] = mode
    sources = {}
    for role, key in FIREWALL_SOURCE_KEYS.items():
        items = [item for item in re.split(r"[\s,]+", values[key].strip()) if item]
        if not items:
            raise InstallError("%s must name addresses or networks, or lan (the default)" % key)
        parsed = []
        for item in items:
            if item.lower() == LAN:
                parsed.append(LAN)
                continue
            try:
                network = ipaddress.ip_network(item, strict=True)
            except ValueError:
                raise InstallError("%s: %r is not an IP address or network (host bits set? e.g. 192.168.0.0/24)"
                                   % (key, item))
            if network.prefixlen == 0:
                raise InstallError("%s: %s lets in everyone; set MATRIX_FIREWALL=off instead" % (key, item))
            parsed.append(network)
        values[key] = " ".join(str(item) for item in parsed)
        sources[role] = parsed
    values["FIREWALL_SOURCES"] = sources


def web_settings(values, ports, warnings):
    """MATRIX_WEB_*: the port (None: no web front), its certificate source and the names it answers to.
    An unknown certificate source leaves the front off; a bad port or name stops."""
    raw = values["MATRIX_WEB_PORT"].strip()
    values["MATRIX_WEB_PORT"] = None
    values["MATRIX_WEB_PKI"] = values["MATRIX_WEB_PKI"].strip().lower()
    names = [name.lower() for name in re.split(r"[\s,]+", values["MATRIX_WEB_DNS"].strip()) if name]
    addresses = [item for item in re.split(r"[\s,]+", values["MATRIX_WEB_IPS"].strip()) if item]
    values["MATRIX_WEB_DNS"], values["MATRIX_WEB_IPS"] = names, addresses
    values["WEB_IPS_AUTO"] = False
    if not raw:
        return
    if values["MATRIX_WEB_PKI"] not in WEB_PKI_MODES:
        warnings.append("unknown MATRIX_WEB_PKI=%r -> web front off" % values["MATRIX_WEB_PKI"])
        return
    taken = {port: key for key, port in ports.items()}
    if values["MATRIX_OLLAMA_PORT"]:
        taken[values["MATRIX_OLLAMA_PORT"]] = "MATRIX_OLLAMA_URL"
    values["MATRIX_WEB_PORT"] = port_number("", "MATRIX_WEB_PORT", raw, taken, reserved_ports(values))
    if not names:
        names.append(socket.gethostname().split(".", 1)[0].lower())
    for name in names:
        if len(name) > 253 or not DNS_NAME.match(name):
            raise InstallError("MATRIX_WEB_DNS: %r is not a host name" % name)
    for item in addresses:
        try:
            ipaddress.IPv4Address(item)
        except ValueError:
            raise InstallError("MATRIX_WEB_IPS: %r is not an IPv4 address" % item)
    if not addresses:
        # Unset: the addresses the box has now; an office LAN seldom has a DNS name for it.
        values["WEB_IPS_AUTO"] = True
        addresses.extend(lan_addresses())


def superagent_tls_port(values, warnings):
    """MATRIX_SUPERAGENT_TLS_PORT: ViveFlow's port on the network, None when it stays on loopback (ViveFlow
    off, the setting empty, or no web front, whose certificate and nginx it uses)."""
    raw = values["MATRIX_SUPERAGENT_TLS_PORT"].strip()
    values["MATRIX_SUPERAGENT_TLS_PORT"] = None
    if values["MATRIX_SUPERAGENT"] == "off" or not raw:
        return
    if not values["MATRIX_WEB_PORT"]:
        warnings.append("ViveFlow stays on loopback: its TLS port needs the web front (MATRIX_WEB_PORT)")
        return
    values["MATRIX_SUPERAGENT_TLS_PORT"] = port_number("", "MATRIX_SUPERAGENT_TLS_PORT", raw, taken_ports(values),
                                                       reserved_ports(values))


def taken_ports(values):
    """{port: holder} of the machine's services and of every instance."""
    keys = PORT_KEYS + (("MATRIX_EMBED_PORT", "MATRIX_LLM_PORT") if values.get("MODEL_SERVER") == "vllm" else ())
    taken = {port: key for key, port in values.items() if key in keys}
    if values["MATRIX_OLLAMA_PORT"]:
        taken[values["MATRIX_OLLAMA_PORT"]] = "MATRIX_OLLAMA_URL"
    if values.get("MATRIX_WEB_PORT"):
        taken[values["MATRIX_WEB_PORT"]] = "MATRIX_WEB_PORT"
    for instance in values.get("INSTANCES", ()):
        taken.update({instance[key]: "%s %s" % (instance["id"], key)
                      for key in INSTANCE_PORT_KEYS + ("MATRIX_TLS_PORT",) if key in instance})
    return taken


def instance_names(raw):
    """MATRIX_INSTANCES: names separated by commas or blanks; a bad or doubled one stops."""
    names = [name for name in re.split(r"[\s,]+", raw.strip()) if name]
    for name in names:
        if not INSTANCE_ID.match(name) or name in RESERVED_INSTANCE_IDS:
            raise InstallError("MATRIX_INSTANCES: %r is not an instance name (a-z, then a-z or 0-9, 2-16 long; "
                               "not %s)" % (name, ", ".join(RESERVED_INSTANCE_IDS)))
    if len(set(names)) != len(names):
        raise InstallError("MATRIX_INSTANCES names an instance twice")
    return names


def instances_of(values, read_instance):
    taken = taken_ports(values)
    instances = []
    for name in instance_names(values["MATRIX_INSTANCES"]):
        text = read_instance(name) if read_instance else None
        if text is None:
            raise InstallError("MATRIX_INSTANCES names %s, but %s is missing" % (name, INSTANCES_DIR / (name + ".conf")))
        instances.append(instance_settings(name, text, taken, values["MATRIX_PARTNER"]))
    paired = [instance["id"] for instance in instances if instance["integration"] == "vivesecbox"]
    if len(paired) > 1:
        raise InstallError("only one instance may pair with the ViVeSecBox (MATRIX_INTEGRATION=vivesecbox): %s"
                           % ", ".join(paired))
    return instances


def read_instance_file(name):
    path = INSTANCES_DIR / (name + ".conf")
    return path.read_text(encoding="utf-8") if path.is_file() else None


def gen_model_profile(name):
    """What the generation model needs (GEN_MODELS), over GEN_MODEL_BASE."""
    return dict(GEN_MODEL_BASE, **GEN_MODELS.get(name, {}))


def apply_gen_model(values):
    """The generation model's own defaults for the Ollama image and the context size, where
    matrix.conf (or the environment) does not set them."""
    values["MATRIX_GEN_MODEL"] = values["MATRIX_GEN_MODEL"].strip()
    profile = gen_model_profile(values["MATRIX_GEN_MODEL"])
    for key, field in (("MATRIX_OLLAMA_IMAGE", "ollama_image"), ("MATRIX_NUM_CTX", "num_ctx")):
        if key not in values.get("EXPLICIT", ()):
            values[key] = profile[field]


def ollama_image_problem(model, image):
    """Why `image` cannot run `model`: an ollama/ollama:X.Y.Z older than the model's min_ollama.
    An image without a version tag is not judged here; that Ollama itself refuses the model."""
    need = gen_model_profile(model)["min_ollama"]
    match = OLLAMA_RELEASE_IMAGE.match(image)
    if not need or not match or tuple(map(int, match.groups())) >= tuple(map(int, need.split("."))):
        return None
    return "%s needs Ollama %s or newer, the image is %s (MATRIX_OLLAMA_IMAGE)" % (model, need, image)


def release_gen_model(conf, info):
    """With the own Ollama a release kit decides the generation model: the one it was packed with
    (KIT.json generation_model, pack_release.py), whatever matrix.conf says. An update switches the
    model and a rollback (the previous kit) brings the previous one back. A shared Ollama, a kit
    without generation_model (a build kit, release kits packed before this): matrix.conf's. Returns
    a warning when it differs from matrix.conf."""
    model = info.get("generation_model")
    if not model or conf["MATRIX_OLLAMA"] != "own" or model == conf["MATRIX_GEN_MODEL"]:
        return None
    if model not in [pin["name"] for pin in kit_models(info)]:
        raise InstallError("KIT.json names the generation model %r but does not pin it" % (model,))
    warning = ("MATRIX_GEN_MODEL=%s: this release runs %s (with the own Ollama the release kit decides "
               "the generation model)" % (conf["MATRIX_GEN_MODEL"], model))
    conf["MATRIX_GEN_MODEL"] = model
    apply_gen_model(conf)
    return warning


def think_levels(conf):
    """The thinking levels the adapters of this machine send (ADAPTER_THINK_LEVEL), by the model's
    profile or an instance's ADAPTER_* lines."""
    default = gen_model_profile(conf["MATRIX_GEN_MODEL"])["think_level"]
    levels = set()
    for instance in all_instances(conf):
        level = instance["adapter_extra"].get("ADAPTER_THINK_LEVEL", default).strip().lower()
        if level:
            levels.add(level)
    return levels


def model_think_values(url, model):
    """The thinking controls a model offers (/api/show "thinking.values"); None when it says none."""
    status, body = http_status(url + "/api/show", method="POST", timeout=30,
                               headers={"Content-Type": "application/json"},
                               body=json.dumps({"model": model}).encode())
    try:
        values = (json.loads(body or b"{}").get("thinking") or {}).get("values") if status == 200 else None
    except (ValueError, AttributeError):
        values = None
    return values if isinstance(values, list) else None


def load_settings():
    text = CONF_FILE.read_text(encoding="utf-8") if CONF_FILE.is_file() else ""
    info = kit_info() if (KIT / "KIT.json").is_file() else {}
    values, warnings = settings(text, read_instance=read_instance_file, model_server=info.get("model_server", "ollama"))
    if info:
        require_supported_model_server(info)
        warning = release_gen_model(values, info)
        if warning:
            warnings.append(warning)
    for warning in warnings:
        log("WARNING " + warning)
    return values


# ---------------------------------------------------------------- helpers

def run(*args, check=True, capture=True, env=None, input_text=None):
    result = subprocess.run(args, text=True, capture_output=capture, env=env, input=input_text)
    if check and result.returncode:
        detail = (result.stderr or result.stdout or "")[-2500:] if capture else ""
        raise InstallError("%s failed (%d)\n%s" % (" ".join(args[:3]), result.returncode, detail))
    return result


def http_status(url, timeout=5, method="GET", headers=None, body=None):
    request = urllib.request.Request(url, method=method, headers=headers or {}, data=body)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (OSError, ValueError):
        return 0, b""


def wait_for(probe, seconds, what):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if probe():
            return
        time.sleep(2)
    raise InstallError("%s did not come up within %d s" % (what, seconds))


def write_file(path, text, mode=0o644, owner=None):
    """Replace `path` atomically. Some folders here are written by containers
    (adapter, auth) as well, so nothing in them is followed: the temporary file
    gets a fresh name (O_EXCL, O_NOFOLLOW), its mode and owner are set on the
    descriptor, and the rename replaces a link instead of writing through it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(".%s.%s.tmp" % (path.name, secrets.token_hex(8)))
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            if hasattr(os, "fchmod"):
                os.fchmod(handle.fileno(), mode)
                if owner is not None:
                    os.fchown(handle.fileno(), *owner)
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def ensure_key(path, owner=None):
    """A 64-hex-character secret, created once, readable by its owner only.
    A link or anything but a regular file in its place is replaced, never followed."""
    path = Path(path)
    try:
        info = os.lstat(path)
        usable = stat.S_ISREG(info.st_mode) and info.st_size >= 32
    except FileNotFoundError:
        usable = False
    if usable:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if len(os.read(fd, 4096).strip()) < 32:
                usable = False
            elif hasattr(os, "fchmod"):
                if owner is not None:
                    os.fchown(fd, *owner)
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    if not usable:
        write_file(path, secrets.token_hex(32) + "\n", 0o600, owner)


def listening_ports():
    output = run("ss", "-Hltn").stdout
    ports = set()
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 4 and ":" in fields[3]:
            port = fields[3].rsplit(":", 1)[1]
            if port.isdigit():
                ports.add(int(port))
    return ports


def container_running(name):
    result = run("docker", "container", "inspect", "-f", "{{.State.Running}}", name, check=False)
    return result.returncode == 0 and result.stdout.strip() == "true"


def runs_image(name, ref):
    """Whether container `name` was created from the image `ref` names now."""
    image = run("docker", "image", "inspect", "-f", "{{.Id}}", ref, check=False)
    container = run("docker", "container", "inspect", "-f", "{{.Image}}", name, check=False)
    return (image.returncode == 0 and container.returncode == 0 and bool(image.stdout.strip())
            and container.stdout.strip() == image.stdout.strip())


def stale_services(instance):
    """The services of an instance whose container does not run this kit's image (vivesec-<service>:latest).
    After an update each of them must: an instance left on the old version fails the update as a whole."""
    return [service for service in INSTANCE_SERVICES
            if not runs_image(container_name(instance, service), "vivesec-%s:latest" % service)]


def unit_active(unit):
    return run("systemctl", "is-active", "--quiet", unit, check=False).returncode == 0


def unit_enabled(unit):
    """Starts at boot by itself (static units start only when another one pulls them in)."""
    return run("systemctl", "is-enabled", unit, check=False).stdout.strip() in ("enabled", "enabled-runtime")


def partner_units_left():
    """MATRIX_PARTNER=absent: the Dokumentum AI units that still run or would start at boot."""
    left = []
    for unit in PARTNER_UNITS:
        if unit_active(unit):
            left.append("%s (running)" % unit)
        elif unit_enabled(unit):
            left.append("%s (enabled)" % unit)
    return left


def ollama_models(url):
    status, body = http_status(url + "/api/tags", timeout=10)
    if status != 200:
        raise InstallError("the Ollama at %s does not answer (%s)" % (url, status or "no connection"))
    return {model["name"]: model.get("digest", "") for model in json.loads(body).get("models", [])}


def model_digest(models, name):
    for candidate in (name, name + ":latest"):
        if candidate in models:
            return candidate, models[candidate]
    return None, None


def embed_pin(conf, info=None):
    info = kit_info() if info is None else info
    name = (vllm_models.pin_name(vllm_models.MODELS["bge-m3"])
            if conf.get("MODEL_SERVER") == "vllm" else conf["MATRIX_EMBED_MODEL"])
    return next((pin for pin in kit_models(info) if pin["name"] in (name, name + ":latest")), None)


def embed_identity(models, conf):
    if conf.get("MODEL_SERVER") == "vllm":
        pin = embed_pin(conf)
        if not pin or conf["MATRIX_EMBED_MODEL"] != "bge-m3":
            raise InstallError("vLLM requires the pinned bge-m3 embedding model")
        return "bge-m3", pin["sha256"]
    return model_digest(models, conf["MATRIX_EMBED_MODEL"])


def read_embed_record(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
        for key in ("server", "name", "model", "digest"):
            if key in data and not isinstance(data[key], str):
                raise ValueError("invalid " + key)
        known = data.get("ollama_digests", [])
        if not isinstance(known, list) or not all(isinstance(digest, str) for digest in known):
            raise ValueError("invalid known Ollama digests")
        return data
    except (OSError, ValueError, TypeError) as exc:
        raise InstallError("invalid embedding record %s: %s" % (path, exc)) from exc


def embed_change_problem(models, conf, record=None):
    """A server-only bge-m3 switch is safe because the RAG rebuilds its own vectors."""
    record = Path(record or EMBED_RECORD)
    name, digest = embed_identity(models, conf)
    if not digest or not record.is_file() or conf["MATRIX_ACCEPT_EMBED_CHANGE"]:
        return None
    recorded = read_embed_record(record)
    server = conf.get("MODEL_SERVER", "ollama")
    old_server = recorded.get("server", "ollama")
    old_name = recorded.get("name", recorded.get("model", ""))
    canonical = lambda value: value.removesuffix(":latest") if isinstance(value, str) else ""
    same_name = canonical(old_name) == canonical(name)
    if same_name and old_server == server and recorded.get("digest") == digest:
        return None
    if same_name and canonical(name) == "bge-m3" and {old_server, server} == {"ollama", "vllm"}:
        known = set(recorded.get("ollama_digests") or [])
        if old_server == "ollama" and recorded.get("digest"):
            known.add(recorded["digest"])
        if server == "ollama":
            pin = embed_pin(conf)
            if pin:
                known.add(pin["sha256"])
        ollama_digest = recorded.get("digest") if old_server == "ollama" else digest
        if ollama_digest and ollama_digest in known:
            return None
    return ("the embedding model %s changed (%s/%s -> %s/%s): the index was built with the old one; "
            "reindex first, then set MATRIX_ACCEPT_EMBED_CHANGE=yes once"
            % (name, old_server, str(recorded.get("digest", "?"))[:12], server, digest[:12]))


def write_embed_record(models, conf):
    name, digest = embed_identity(models, conf)
    if not name or not digest:
        raise InstallError("cannot record an unknown embedding model")
    problem = embed_change_problem(models, conf)
    if problem:
        raise InstallError(problem)
    old = read_embed_record(EMBED_RECORD) if EMBED_RECORD.is_file() else {}
    known = set(old.get("ollama_digests") or []) if old.get("name", old.get("model", "")).removesuffix(":latest") == "bge-m3" else set()
    if old.get("server", "ollama") == "ollama" and old.get("model", old.get("name", "")).removesuffix(":latest") == "bge-m3" and old.get("digest"):
        known.add(old["digest"])
    if conf.get("MODEL_SERVER", "ollama") == "ollama" and name.removesuffix(":latest") == "bge-m3":
        known.add(digest)
    # Keep 'model' for R1's record readers; no synthetic Ollama digest is ever recorded.
    data = {"server": conf.get("MODEL_SERVER", "ollama"), "name": name, "model": name, "digest": digest,
            "ollama_digests": sorted(known), "recorded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    write_file(EMBED_RECORD, json.dumps(data) + "\n", 0o600)
    return name, digest


def kit_info():
    return json.loads((KIT / "KIT.json").read_text(encoding="utf-8"))


def require_supported_model_server(info):
    """Never interpret a release for an unsupported model server as an Ollama release."""
    server = info.get("model_server", "ollama")
    if server not in ("ollama", "vllm"):
        raise InstallError("unsupported KIT.json model_server %r" % server)


def kit_images(info):
    """{name: image id} of a release kit that brings built images; {} when this kit builds on the box."""
    images = {}
    for entry in info.get("images") or []:
        name, image_id = entry.get("name", ""), entry.get("id", "")
        if not re.match(r"^vivesec-[a-z0-9-]+$", name) or not re.match(r"^sha256:[0-9a-f]{64}$", image_id):
            raise InstallError("KIT.json lists a bad image %r" % entry)
        images[name] = image_id
    return images


MODEL_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


def model_manifest(name):
    """Where Ollama keeps the manifest of a model, relative to its models folder."""
    if ":" in name.rsplit("/", 1)[-1]:
        base, _, tag = name.rpartition(":")
    else:
        base, tag = name, "latest"
    parts = base.split("/")
    parts = (["registry.ollama.ai", "library"] + parts if len(parts) == 1
             else ["registry.ollama.ai"] + parts if len(parts) == 2 else parts)
    if len(parts) != 3 or not all(MODEL_PART.match(part) for part in parts + [tag]):
        raise InstallError("bad model name %r" % name)
    return "/".join(parts + [tag])


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_blobs(data):
    """[(blob file name, size)] a model manifest names: its config and its layers."""
    try:
        manifest = json.loads(data)
        blobs = [(entry["digest"], int(entry["size"])) for entry in [manifest["config"]] + list(manifest["layers"])]
    except (ValueError, KeyError, TypeError) as e:
        raise InstallError("bad model manifest: %s" % e)
    for digest, size in blobs:
        if not isinstance(digest, str) or not re.match(r"^sha256:[0-9a-f]{64}$", digest) or size < 0:
            raise InstallError("bad model manifest blob %r" % (digest,))
    return [(digest.replace(":", "-"), size) for digest, size in blobs]


def model_pin(models_dir, name):
    """What a release kit records of a model: its manifest by hash (and its text, so a box can download
    the blobs it names); the manifest names its blobs by hash."""
    manifest = Path(models_dir) / "manifests" / model_manifest(name)
    if not manifest.is_file() or (model_manifest(name).startswith("huggingface.co/") and manifest.is_symlink()):
        raise InstallError("%s is not in %s" % (name, models_dir))
    data = manifest.read_bytes()
    blobs = manifest_blobs(data)
    huggingface = model_manifest(name).startswith("huggingface.co/")
    if huggingface:
        try:
            vllm_models.model_dir({"manifest": model_manifest(name)})
            vllm_models.entries(data)
        except ValueError as exc:
            raise InstallError(str(exc)) from exc
    for blob, size in blobs:
        path = Path(models_dir) / "blobs" / blob
        if (not path.is_file() or path.stat().st_size != size or
                (huggingface and (path.is_symlink() or file_sha256(path) != blob[7:]))):
            raise InstallError("%s lacks its blob %s in %s" % (name, blob, models_dir))
    return {"name": name, "manifest": model_manifest(name), "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": sum(size for _, size in blobs), "manifest_json": data.decode("utf-8")}


def kit_models(info):
    """The models a release kit pins; [] for a kit that pins none (the box pulls its models then).
    Kits before 26.12 carry no manifest_json: a download then takes the manifest from the source."""
    models = []
    for entry in info.get("models") or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) \
                or entry.get("manifest") != model_manifest(entry["name"]) \
                or not SHA256_HEX.match(str(entry.get("sha256"))) or not isinstance(entry.get("bytes"), int):
            raise InstallError("KIT.json lists a bad model %r" % (entry,))
        text = entry.get("manifest_json")
        if text is not None and (not isinstance(text, str)
                                 or hashlib.sha256(text.encode("utf-8")).hexdigest() != entry["sha256"]):
            raise InstallError("KIT.json: the manifest text of %s does not match its hash" % entry["name"])
        if entry["manifest"].startswith("huggingface.co/"):
            try:
                vllm_models.model_dir(entry)
                if text is None:
                    raise ValueError("a Hugging Face model needs its pinned manifest")
                rows = vllm_models.entries(text)
                if sum(row["size"] for row in rows) != entry["bytes"]:
                    raise ValueError("manifest byte count differs from the pin")
            except ValueError as exc:
                raise InstallError("KIT.json: %s" % exc) from exc
        models.append(entry)
    return models


def is_huggingface(pin):
    return pin["manifest"].split("/", 1)[0] == "huggingface.co"


def model_dirs(pin):
    return (VLLM_DIR, VLLM_INCOMING) if is_huggingface(pin) else (OLLAMA_DIR, OLLAMA_INCOMING)


def model_blob_url(pin, source, data, blob):
    if is_huggingface(pin) and source == MODEL_SOURCE_REGISTRY:
        _, org, repo, revision = pin["manifest"].split("/")
        rows = vllm_models.entries(data)
        path = next((row["path"] for row in rows if row["digest"].replace(":", "-") == blob), None)
        if path is None:
            raise InstallError("blob is not in the model manifest")
        return "https://huggingface.co/%s/%s/resolve/%s/%s" % (
            org, repo, revision, urllib.parse.quote(path, safe="/"))
    return model_urls(pin, source)[1] + blob.split("-", 1)[1]


def model_in_place(models_dir, pin):
    """The pinned manifest is installed and its blobs have their sizes (each was hashed when placed)."""
    manifest = Path(models_dir) / "manifests" / pin["manifest"]
    if not manifest.is_file() or (is_huggingface(pin) and manifest.is_symlink()):
        return False
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin["sha256"]:
        return False
    for blob, size in manifest_blobs(data):
        path = Path(models_dir) / "blobs" / blob
        if not path.is_file() or path.stat().st_size != size:
            return False
        if is_huggingface(pin) and (path.is_symlink() or file_sha256(path) != blob[7:]):
            return False
    return True


def place_model(pin, source, target, move=False):
    """Put a pinned model from one Ollama models folder into another, every file checked
    against the pin first: the source may be a USB stick. Returns the bytes placed."""
    source, target = Path(source), Path(target)
    manifest = source / "manifests" / pin["manifest"]
    if manifest.is_symlink() or not manifest.is_file():
        raise InstallError("%s is not in %s" % (pin["name"], source))
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin["sha256"]:
        raise InstallError("the manifest of %s in %s is not the release's" % (pin["name"], source))
    if is_huggingface(pin):
        try:
            vllm_models.entries(data)
        except ValueError as exc:
            raise InstallError(str(exc)) from exc
    (target / "blobs").mkdir(parents=True, exist_ok=True)
    placed = 0
    for blob, size in manifest_blobs(data):
        digest = blob.split("-", 1)[1]
        dst = target / "blobs" / blob
        if not dst.is_symlink() and dst.is_file() and dst.stat().st_size == size and file_sha256(dst) == digest:
            continue
        src = source / "blobs" / blob
        if src.is_symlink() or not src.is_file() or src.stat().st_size != size or file_sha256(src) != digest:
            raise InstallError("%s: blob %s in %s is missing or damaged" % (pin["name"], blob, source))
        part = dst.with_name("." + blob + ".part")
        if move:
            shutil.move(str(src), str(part))
        else:
            shutil.copyfile(src, part)
        os.replace(part, dst)
        placed += size
    # The manifest last: Ollama sees the model only once all of its blobs are there.
    path = target / "manifests" / pin["manifest"]
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("." + path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)
    return placed


def model_urls(pin, source):
    """(manifest URL, blob URL without the hex digest) of a pinned model at MATRIX_MODEL_SOURCE."""
    if source == MODEL_SOURCE_REGISTRY:
        host, namespace, model, tag = pin["manifest"].split("/")
        base = "https://%s/v2/%s/%s" % (host, namespace, model)
        return base + "/manifests/" + tag, base + "/blobs/sha256:"
    return source + "/manifests/" + pin["manifest"], source + "/blobs/sha256-"


def manifest_candidates(data):
    """The manifest a registry served, and the forms Ollama may have written it in (it re-encodes it)."""
    yield data
    try:
        manifest = json.loads(data)
        yield json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

        def layer(entry):
            return {key: entry[key] for key in ("mediaType", "digest", "size", "from") if entry.get(key)}
        ordered = {"schemaVersion": manifest["schemaVersion"], "mediaType": manifest["mediaType"],
                   "config": layer(manifest["config"]), "layers": [layer(entry) for entry in manifest["layers"]]}
        yield json.dumps(ordered, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (ValueError, KeyError, TypeError, AttributeError):
        return


def pinned_manifest(pin, source):
    """The manifest bytes the pin names: from the kit, or from the source when the kit predates them."""
    if pin.get("manifest_json"):
        return pin["manifest_json"].encode("utf-8")  # kit_models checked its hash
    url = model_urls(pin, source)[0]
    status, body = http_status(url, timeout=MODEL_DOWNLOAD_TIMEOUT, headers={"Accept": MODEL_MANIFEST_ACCEPT})
    if status != 200:
        raise InstallError("%s: no manifest at %s (%s)" % (pin["name"], url, status or "no connection"))
    for data in manifest_candidates(body):
        if hashlib.sha256(data).hexdigest() == pin["sha256"]:
            return data
    raise InstallError("%s at %s is not the release's model (the tag has moved on): copy the models from the "
                       "release's USB stick (sudo bash aibox-usb.sh models)" % (pin["name"], url))


def connect_in_turn(address, timeout=None, source_address=None, *args, **kwargs):
    """socket.create_connection for the model downloads: the address families take turns (RFC 8305), every
    address but the last gets MODEL_CONNECT_FALLBACK seconds, so a dead IPv6 route costs seconds."""
    host, port = address
    by_family = {}
    for info in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
        by_family.setdefault(info[0], []).append(info)
    queues, ordered = list(by_family.values()), []
    while any(queues):
        for queue in queues:
            if queue:
                ordered.append(queue.pop(0))
    seconds = timeout if isinstance(timeout, (int, float)) else None
    error = None
    for index, (family, kind, proto, _, target) in enumerate(ordered):
        last = index == len(ordered) - 1
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(seconds if last else min(seconds or MODEL_CONNECT_FALLBACK, MODEL_CONNECT_FALLBACK))
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            sock.settimeout(seconds)
            return sock
        except OSError as e:
            sock.close()
            error = e
    raise error or OSError("getaddrinfo returns an empty list for %s" % host)


class connections_in_turn:
    """While the models download, http.client connects through connect_in_turn."""

    def __enter__(self):
        self.original = socket.create_connection
        socket.create_connection = connect_in_turn

    def __exit__(self, *exc):
        socket.create_connection = self.original
        return False


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme.lower() != "https":
            raise InstallError("model registry redirect must use HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_blob(url, part, size, report=None, https_only=False):
    """`url` into `part` until it holds `size` bytes, continuing what an earlier try (or run) left there."""
    error = None
    for attempt in range(1, MODEL_DOWNLOAD_TRIES + 1):
        have = part.stat().st_size if part.is_file() else 0
        if have > size:
            part.unlink()
            have = 0
        if have == size:
            return
        request = urllib.request.Request(url, headers={"Range": "bytes=%d-" % have} if have else {})
        try:
            opener = urllib.request.build_opener(HttpsOnlyRedirect()) if https_only else None
            if https_only and urllib.parse.urlsplit(url).scheme.lower() != "https":
                raise InstallError("model registry URL must use HTTPS")
            open_url = opener.open if opener else urllib.request.urlopen
            with open_url(request, timeout=MODEL_DOWNLOAD_TIMEOUT) as response:
                if have and response.status != 206:
                    have = 0  # the server does not continue a download: from the start
                with open(part, "ab" if have else "wb") as handle:
                    for block in iter(lambda: response.read(1 << 20), b""):
                        handle.write(block)
                        have += len(block)
                        if report:
                            report(have)
            if have == size:
                return
            # Too much: the size check above starts it again; too little: continue from there.
            error = "%d of %d bytes" % (have, size)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410):
                raise InstallError("%s: HTTP %d" % (url, e.code))
            error = "HTTP %d" % e.code
        except (OSError, ValueError, http.client.HTTPException) as e:
            error = str(e) or e.__class__.__name__
        log("MODEL_DOWNLOAD_RETRY %d/%d %s: %s" % (attempt, MODEL_DOWNLOAD_TRIES, url.rsplit("/", 1)[-1][:24], error))
        time.sleep(min(60, 5 * attempt))
    raise InstallError("downloading %s failed: %s (run again to continue where it stopped)" % (url, error))


def download_progress(label, size):
    """A report(have) for download_blob that logs every MODEL_PROGRESS_EVERY seconds."""
    start = last = time.time()

    def report(have):
        nonlocal last
        now = time.time()
        if now - last >= MODEL_PROGRESS_EVERY or have >= size:
            last = now
            log("MODEL_DOWNLOAD %s %d/%d MB (%d%%, %.1f MB/s)" % (label, have >> 20, size >> 20,
                                                                  100 * have // max(size, 1),
                                                                  have / max(now - start, 0.001) / (1 << 20)))
    return report


def fetch_model(pin, source, target=None, installed=None):
    """Download a pinned model from MATRIX_MODEL_SOURCE into `target` (an Ollama models folder,
    OLLAMA_INCOMING), each blob checked by its sha256; blobs `installed` (OLLAMA_DIR) holds are not
    fetched again. place_model checks everything against the pin once more. Returns the bytes fetched."""
    default_installed, default_target = model_dirs(pin)
    target, installed = Path(target or default_target), Path(installed or default_installed)
    if source == "off":
        raise InstallError("%s (%d GB) of this release is not on the box and MATRIX_MODEL_SOURCE=off: copy the "
                           "models from the release's USB stick (sudo bash aibox-usb.sh models)"
                           % (pin["name"], pin["bytes"] >> 30))
    with connections_in_turn():
        return _fetch_model(pin, source, target, installed)


def _fetch_model(pin, source, target, installed):
    data = pinned_manifest(pin, source)
    (target / "blobs").mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o700)

    def held(folder, blob, size):
        path = folder / "blobs" / blob
        return (not path.is_symlink() and path.is_file() and path.stat().st_size == size
                and (not is_huggingface(pin) or file_sha256(path) == blob[7:]))
    missing = [(blob, size) for blob, size in manifest_blobs(data)
               if not held(target, blob, size) and not held(installed, blob, size)]
    if is_huggingface(pin):
        missing = list(dict.fromkeys(missing))
    partial = sum((target / "blobs" / ("." + blob + ".download")).stat().st_size
                  for blob, _ in missing if (target / "blobs" / ("." + blob + ".download")).is_file())
    need = sum(size for _, size in missing) - partial
    free = shutil.disk_usage(target).free
    if need > free:
        raise InstallError("%s has %d GB free, %s needs %d GB more" % (target, free >> 30, pin["name"], need >> 30))
    fetched = 0
    for blob, size in missing:
        digest = blob.split("-", 1)[1]
        part = target / "blobs" / ("." + blob + ".download")
        if is_huggingface(pin) and part.is_symlink():
            raise InstallError("model download staging file is a symlink: %s" % part)
        url = model_blob_url(pin, source, data, blob)
        log("MODEL_DOWNLOAD %s %s (%d MB) from %s" % (pin["name"], blob[:19], size >> 20, url.split("/")[2]))
        if is_huggingface(pin) and source == MODEL_SOURCE_REGISTRY:
            download_blob(url, part, size, download_progress(pin["name"], size), https_only=True)
        else:
            download_blob(url, part, size, download_progress(pin["name"], size))
        if file_sha256(part) != digest:
            part.unlink()
            raise InstallError("%s: blob %s from %s is damaged (sha256); run again to download it anew"
                               % (pin["name"], blob, source))
        os.replace(part, target / "blobs" / blob)
        fetched += size
    path = target / "manifests" / pin["manifest"]
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("." + path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)
    return fetched


def model_staged(pin, folder=None):
    """The pinned manifest waits in OLLAMA_INCOMING (from a stick or a download)."""
    installed, incoming = model_dirs(pin)
    incoming = Path(folder or incoming)
    manifest = incoming / "manifests" / pin["manifest"]
    if not manifest.is_file() or (is_huggingface(pin) and manifest.is_symlink()):
        return False
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin["sha256"]:
        return False
    if is_huggingface(pin):
        for blob, size in manifest_blobs(data):
            paths = [root / "blobs" / blob for root in (incoming, installed)]
            if not any(not p.is_symlink() and p.is_file() and p.stat().st_size == size
                       and file_sha256(p) == blob[7:] for p in paths):
                return False
    return True


def fetch_release_models(conf, kit_tgz=None):
    """`models`: a release kit's pinned models into OLLAMA_INCOMING ahead of its installation: from
    aibox-usb.sh when its stick holds none, from the updater's check (`--kit`, the downloaded new
    release kit) before a release is offered. The ollama phase then only checks and moves them."""
    if kit_tgz:
        try:
            with tarfile.open(kit_tgz, "r:gz") as archive:
                info = json.load(archive.extractfile("KIT.json"))
        except (OSError, KeyError, ValueError, tarfile.TarError, AttributeError) as e:
            raise InstallError("%s is not a release kit: %s" % (kit_tgz, e))
    else:
        info = kit_info()
    if info.get("model_server", "ollama") not in ("ollama", "vllm"):
        raise InstallError("unsupported KIT.json model_server %r" % info.get("model_server"))
    if info.get("model_server") == "vllm" and (conf["MATRIX_OLLAMA"] != "own"
                                                    or conf.get("MATRIX_PARTNER", "present") != "absent"):
        raise InstallError("a vLLM release requires MATRIX_OLLAMA=own and MATRIX_PARTNER=absent")
    pins = kit_models(info)
    if conf["MATRIX_OLLAMA"] != "own" or not pins:
        log("MODELS_NONE (%s)" % ("MATRIX_OLLAMA=shared" if pins else "this kit pins no models"))
        return
    for pin in pins:
        if model_in_place(model_dirs(pin)[0], pin) or model_staged(pin):
            log("MODEL_PRESENT %s" % pin["name"])
            continue
        fetched = fetch_model(pin, conf["MATRIX_MODEL_SOURCE"])
        log("MODEL_FETCHED %s (%d MB downloaded)" % (pin["name"], fetched >> 20))
    log("MODELS_READY %s in %s" % (", ".join(pin["name"] for pin in pins),
                                    ", ".join(sorted({str(model_dirs(pin)[1]) for pin in pins}))))


def release_image(name, image_id):
    """The local id of a release image, None when it is not loaded. A release names an image by its
    config digest, its id in Docker's classic image store only; the containerd image store gives it
    another id, and the updater tags every image it loads <name>:id-<config digest> (release_tag)."""
    for ref in (image_id, "%s:id-%s" % (name, image_id.split(":", 1)[1])):
        result = run("docker", "image", "inspect", "-f", "{{.Id}}", ref, check=False)
        local = result.stdout.strip() if result.returncode == 0 else ""
        if local and (ref != image_id or local == image_id):
            return local
    return None


# ---------------------------------------------------------------- phases

LICENSE_FILE = Path("/etc/vivesec-matrix/license.json")
LICENSE_KEYS = SRC / "matrix_updater" / "license_keys.json"

LICENSE_PROBE = r"""
import datetime
import json
import sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
Ed25519PublicKey.from_public_bytes(bytes(32))
sys.path.insert(0, sys.argv[1])
import product_license
keys = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")).get("keys", {})
today = datetime.date.today()
try:
    state = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    today = max(today, datetime.date.fromisoformat(state.get("license_seen_date", "")))
except (OSError, ValueError, TypeError, AttributeError):
    pass
print(product_license.load(sys.argv[4], keys, today=today, ids=product_license.machine_ids())["state"])
"""


def license_warning(conf):
    if conf.get("MATRIX_LICENSE") != "required":
        return
    if not UPDATER_LIB.is_dir():
        log("MATRIX_LICENSE=required: licence not checked yet (updater libraries are not installed)")
        return
    try:
        probe = run(sys.executable, "-S", "-B", "-c", LICENSE_PROBE, str(SRC / "matrix_updater"),
                    str(LICENSE_KEYS), str(ROOT / "updater" / "state.json"),
                    str(LICENSE_FILE), check=False,
                    env=dict(os.environ, PYTHONPATH=str(UPDATER_LIB), PYTHONDONTWRITEBYTECODE="1"))
        state = probe.stdout.strip()
        if probe.returncode or state not in ("valid", "grace", "expired", "not_yet_valid", "invalid", "missing"):
            log("WARNING MATRIX_LICENSE=required: licence could not be checked (updater library or probe error)")
        elif state not in ("valid", "grace"):
            log("WARNING MATRIX_LICENSE=required: no usable licence; updates are blocked, not installation")
    except (OSError, AttributeError):
        log("WARNING MATRIX_LICENSE=required: licence could not be checked (updater library or probe error)")


def phase_preflight(conf):
    license_warning(conf)
    problems = []
    machine = os.uname().machine
    if machine != "aarch64":
        problems.append("this kit is for the DGX Spark (aarch64), not %s" % machine)
    if not Path("/etc/dgx-release").is_file():
        problems.append("/etc/dgx-release missing: not a DGX OS")
    for tool in ("docker", "nginx", "nft", "ss", "openssl", "systemctl"):
        if shutil.which(tool) is None and not Path("/usr/sbin/" + tool).exists():
            problems.append("%s is not installed" % tool)
    for item in ("KIT.json",):
        if not (KIT / item).is_file():
            problems.append("kit file %s missing next to src/" % item)
    if conf["MATRIX_VAULT"] == "on":
        for tool in ("cryptsetup", "rsync", "fallocate", "mkfs.ext4", "e2fsck", "chattr", "mount", "umount"):
            if shutil.which(tool) is None and not Path("/usr/sbin/" + tool).exists():
                problems.append("MATRIX_VAULT=on needs %s" % tool)
        for name in ("vault.py", "kitlib.py"):
            if not (VAULT_TOOL.parent / name).is_file():
                problems.append("MATRIX_VAULT=on: this kit has no scripts/jetson/standalone/%s" % name)
    if ROOT.is_symlink() and not ROOT.is_dir():
        problems.append("%s is on the encrypted volume, which is closed: sudo aibox-vault unlock" % ROOT)
    info = kit_info() if (KIT / "KIT.json").is_file() else {}
    images = kit_images(info)
    if conf["MATRIX_VIDEO"] != "off":
        problem = video_clamav_problem(conf)
        if problem:
            problems.append(problem)
        if KIT.resolve() != INSTALLED_KIT.resolve():
            problems.append("video requires running the installer from /opt/vivesec-matrix-kit "
                            "so rollback cleanup can follow the installed kit")
        if not (SRC / "scripts" / "spark" / "video_proxy.py").is_file():
            problems.append("video requires scripts/spark/video_proxy.py in the kit")
        if images:
            if info.get("video_image") is not True or VIDEO_IMAGE not in images:
                problems.append("MATRIX_VIDEO requires a release kit packed with the video image "
                                "(KIT.json video_image=true); use a video-enabled release")
        else:
            if not (KIT / "ui-output.tgz").is_file() or not (SRC / "video_service" / "Dockerfile").is_file():
                problems.append("MATRIX_VIDEO needs a source kit with video_service/Dockerfile")
            problem = video_build_space_problem()
            if problem:
                problems.append(problem)
    if conf["MATRIX_SUPERAGENT"] == "on":
        problems += superagent_problems(conf, images)
    if not images and not (KIT / "ui-output.tgz").is_file():
        problems.append("kit file ui-output.tgz missing next to src/")
    if run("docker", "info", check=False).returncode:
        problems.append("docker does not answer")
    else:
        missing = sorted(name for name, image_id in images.items() if not release_image(name, image_id))
        if missing:
            problems.append("release images not loaded: %s (the updater loads them, or docker load)"
                            % ", ".join(missing))
        if conf["MATRIX_GRAPH"] == "on" and images and "vivesec-graph" not in images:
            problems.append("MATRIX_GRAPH=on but this release kit has no vivesec-graph image")
        if conf["MATRIX_DECK_RENDER"] == "on" and images and DECK_RENDER_IMAGE not in images:
            problems.append("MATRIX_DECK_RENDER=on but this release kit has no %s image (set it off)"
                            % DECK_RENDER_IMAGE)
    own = conf["MATRIX_OLLAMA"] == "own"
    if own and not ollama_cdi_ready():
        problems.append("MATRIX_OLLAMA=own needs the GPU as a CDI device (nvidia.com/gpu=all): "
                        "nvidia-ctk cdi list shows none")
    pins = kit_models(kit_info()) if own and (KIT / "KIT.json").is_file() else []
    absent = [pin for pin in pins if not model_in_place(model_dirs(pin)[0], pin) and not model_staged(pin)]
    if absent and conf["MATRIX_MODEL_SOURCE"] == "off":
        problems.append("this release's models %s are not on the box: copy them from its USB stick "
                        "(sudo bash aibox-usb.sh models), or set MATRIX_MODEL_SOURCE=registry"
                        % ", ".join(pin["name"] for pin in absent))
    elif absent:
        for store in {model_dirs(pin)[1] for pin in absent}:
            need = sum(pin["bytes"] for pin in absent if model_dirs(pin)[1] == store)
            disk = existing_parent(store)
            free = shutil.disk_usage(disk).free
            reserve = (3 << 30) if conf.get("MODEL_SERVER") == "vllm" else (1 << 30)
            if free < need + reserve:
                problems.append("this release's models need up to %d GB in %s, %d GB free"
                                % (need >> 30, disk, free >> 30))
        log("models %s are not on the box: the ollama phase downloads them from %s"
            % (", ".join(pin["name"] for pin in absent), conf["MATRIX_MODEL_SOURCE"]))
    models = {}
    if conf.get("MODEL_SERVER") == "vllm":
        if "vivesec-vllm" not in images:
            problems.append("a vLLM kit must carry the signed vivesec-vllm image")
        disk = existing_parent(VLLM_DIR)
        if shutil.disk_usage(disk).free < (2 << 30):
            problems.append("vLLM needs 2 GiB free for runtime caches at %s" % disk)
        if "vivesec-vllm" in images and not release_image("vivesec-vllm", images["vivesec-vllm"]):
            result = run("docker", "info", "-f", "{{.DockerRootDir}}", check=False)
            root = result.stdout.strip()
            if result.returncode or not root.startswith("/"):
                problems.append("cannot determine the vLLM image storage directory")
                root = "/var/lib/docker"
            disk = existing_parent(Path(root))
            model_need = sum(pin["bytes"] for pin in absent) if os.stat(disk).st_dev == os.stat(existing_parent(VLLM_DIR)).st_dev else 0
            if shutil.disk_usage(disk).free < 2 * VLLM_IMAGE_BYTES + (3 << 30) + model_need:
                problems.append("vLLM image load and missing models need up to %d GiB free at %s"
                                % ((2 * VLLM_IMAGE_BYTES + (3 << 30) + model_need) >> 30, disk))
        problem = embed_change_problem({}, conf)
    else:
        if own and not container_running(OLLAMA_CONTAINER):
            log("own Ollama not running yet: the ollama phase starts it with %s, %s (%s)"
                % (conf["MATRIX_GEN_MODEL"], conf["MATRIX_EMBED_MODEL"],
                   "from the release" if pins else "pulled when missing"))
        else:
            try:
                models = ollama_models(conf["MATRIX_OLLAMA_URL"])
            except InstallError as e:
                problems.append(str(e))
        for key in ("MATRIX_GEN_MODEL", "MATRIX_EMBED_MODEL"):
            if models and not own and model_digest(models, conf[key])[0] is None:
                problems.append("the shared Ollama has no %s (%s); this kit does not pull models there"
                                % (conf[key], key))
        problem = embed_change_problem(models, conf)
    if problem:
        problems.append(problem)
    busy = listening_ports()
    if conf.get("MODEL_SERVER") == "vllm":
        for key, name in zip(("MATRIX_EMBED_PORT", "MATRIX_LLM_PORT"), VLLM_CONTAINERS):
            if conf[key] in busy and not container_running(name):
                problems.append("port %d (%s) is taken by something that is not %s" % (conf[key], key, name))
    if conf.get("MODEL_SERVER") != "vllm" and own and conf["MATRIX_OLLAMA_PORT"] in busy and not container_running(OLLAMA_CONTAINER):
        problems.append("port %d (MATRIX_OLLAMA_URL) is taken by something that is not %s"
                        % (conf["MATRIX_OLLAMA_PORT"], OLLAMA_CONTAINER))
    for key in PORT_KEYS:
        if key == "MATRIX_TUNNEL_PORT" and conf["MATRIX_TUNNEL_PKI"] == "off":
            continue
        if key in GRAPH_PORT_KEYS and conf["MATRIX_GRAPH"] == "off":
            continue
        if key == "MATRIX_DECK_RENDER_PORT" and conf["MATRIX_DECK_RENDER"] == "off":
            continue
        if key == "MATRIX_VIDEO_PORT" and conf["MATRIX_VIDEO"] == "off":
            continue
        if key == "MATRIX_SUPERAGENT_PORT" and conf["MATRIX_SUPERAGENT"] == "off":
            continue
        port, owner = conf[key], PORT_OWNERS[key]
        if port not in busy:
            continue
        ours = unit_active(owner[5:] + ".service") if owner.startswith("unit:") else container_running(owner)
        if not ours and key in PROTOTYPE_PORT_UNITS:
            ours = unit_active(PROTOTYPE_PORT_UNITS[key])
        if not ours:
            problems.append("port %d (%s) is taken by something that is not %s" % (port, key, owner))
    for instance in conf["INSTANCES"]:
        keys = INSTANCE_PORT_KEYS + (("MATRIX_TLS_PORT",) if instance["integration"] == PAIRED else ())
        for key, service in zip(keys, INSTANCE_SERVICES + ("adapter",)):
            port, owner = instance[key], container_name(instance, service)
            if port in busy and not container_running(owner):
                problems.append("port %d (%s of instance %s) is taken by something that is not %s"
                                % (port, key, instance["id"], owner))
        # Two SSDP answerers on one machine: the ViVeSecBox could pair with either.
        if instance["discovery"] == "on" and unit_active(PARTNER_ADAPTER_UNIT):
            problems.append("instance %s: MATRIX_DISCOVERY=on while %s answers SSDP (UDP 1900); keep it off "
                            "until the Dokumentum AI adapter is stopped (K2)" % (instance["id"], PARTNER_ADAPTER_UNIT))
    if conf["MATRIX_PARTNER"] == "absent":
        for unit in partner_units_left():
            problems.append("MATRIX_PARTNER=absent, but the Dokumentum AI unit %s: stop and disable it first "
                            "(never delete it), or set MATRIX_PARTNER=present" % unit)
    if conf["MATRIX_TUNNEL_PKI"] == "files":
        for name in ("server.crt", "server.key", "ca.crt"):
            if not (FILES_PKI / name).is_file():
                problems.append("MATRIX_TUNNEL_PKI=files needs %s" % (FILES_PKI / name))
    if conf["MATRIX_WEB_PORT"]:
        if conf["MATRIX_WEB_PORT"] in busy and not unit_active(WEB_UNIT):
            problems.append("port %d (MATRIX_WEB_PORT) is taken by something that is not %s"
                            % (conf["MATRIX_WEB_PORT"], WEB_UNIT))
        port = conf["MATRIX_SUPERAGENT_TLS_PORT"]
        # The web front already holds it when ViveFlow was on before.
        if port and port in busy and not (unit_active(WEB_UNIT) and "listen %d ssl" % port in web_conf_installed()):
            problems.append("port %d (MATRIX_SUPERAGENT_TLS_PORT) is taken by something that is not %s" % (port, WEB_UNIT))
        if conf["MATRIX_WEB_PKI"] == "files":
            for name in ("server.crt", "server.key"):
                if not (WEB_FILES_PKI / name).is_file():
                    problems.append("MATRIX_WEB_PKI=files needs %s" % (WEB_FILES_PKI / name))
        else:
            for path in (TLS_TOOL, TLS_TOOL.parent / "lib.sh"):
                if not path.is_file():
                    problems.append("MATRIX_WEB_PORT: this kit has no %s" % path.relative_to(SRC))
    if conf["MATRIX_TUNNEL_PKI"] == "partner-dev":
        log("WARNING MATRIX_TUNNEL_PKI=partner-dev reuses the Dokumentum AI pairing key: development box only")
    if conf["MATRIX_TUNNEL_PKI"] == "paired" and not (paired_pki(paired_instance(conf)) / "initialized").is_file():
        log("instance %s is not paired yet: the tunnel front stays closed until the ViVeSecBox pairs with it"
            % paired_instance(conf)["id"])
    if conf["MATRIX_TUNNEL_FIREWALL"] == "dropin-dev":
        if run("nft", "list", "table", *PREP_TABLE.split(), check=False).returncode:
            problems.append("MATRIX_TUNNEL_FIREWALL=dropin-dev needs the %s table" % PREP_TABLE)
    if conf["MATRIX_FIREWALL"] == "on":
        problems += firewall_problems(conf, lan_networks(), ssh_peers())
        if shutil.which("ufw") and "Status: active" in run("ufw", "status", check=False).stdout:
            log("WARNING ufw is active too: a port reaches the box only when both firewalls let it in")
    if problems:
        raise InstallError("preflight:\n  - " + "\n  - ".join(problems))
    log("PREFLIGHT_OK kit=%s model_server=%s" % (info.get("label"), conf.get("MODEL_SERVER", "ollama")))


def vault_settings(conf):
    return {"AIBOX_VAULT_FILE": VAULT_IMAGE.as_posix(), "AIBOX_VAULT_SIZE": conf["MATRIX_VAULT_SIZE"],
            "AIBOX_VAULT_NAME": VAULT_NAME, "AIBOX_VAULT_MOUNT": VAULT_MOUNT.as_posix(),
            "AIBOX_VAULT_LINKS": ROOT.as_posix(), "AIBOX_VAULT_UNLOCK": conf["MATRIX_VAULT_UNLOCK"],
            "AIBOX_VAULT_REARM": " ".join(VAULT_REARM)}


def vault_conf_text(existing, values):
    """`existing` with the AIBOX_VAULT_* lines this installer owns replaced; other lines stay."""
    kept = [line for line in existing.splitlines()
            if line.split("=", 1)[0].strip() not in values]
    return "\n".join(kept + ["%s=%s" % item for item in sorted(values.items())]) + "\n"


def vault_dropin_text():
    return ("# Written by spark_install.py: nothing below starts while the encrypted volume is closed.\n"
            "[Unit]\nRequires=%s\nAfter=%s\n" % (VAULT_UNIT, VAULT_UNIT))


def remove_trigger_dropins(unit_dir=None):
    """Drop-ins an earlier installer put on the timers and the path unit (an ordering
    cycle, see VAULT_TRIGGERS). True when one was removed."""
    removed = False
    for unit in VAULT_TRIGGERS:
        dropin = Path(unit_dir or UNIT_DIR) / (unit + ".d") / VAULT_DROPIN
        if dropin.is_file() or dropin.is_symlink():
            dropin.unlink()
            removed = True
            log("VAULT_DROPIN_REMOVED %s (it made an ordering cycle)" % dropin)
            try:
                dropin.parent.rmdir()
            except OSError:
                pass  # other drop-ins stay
    return removed


def vault_tool(*args):
    result = subprocess.run((sys.executable, str(VAULT_TOOL)) + args, text=True)
    if result.returncode:
        raise InstallError("vault.py %s failed (%d)" % (" ".join(args), result.returncode))


def own_unit():
    """The systemd service this process runs in ("" outside one): the updater runs the
    installer from vivesec-matrix-updater-request.service, which must not be stopped."""
    try:
        text = Path("/proc/self/cgroup").read_text()
    except OSError:
        return ""
    units = re.findall(r"/([^/\s]+\.service)(?=/|$)", text, re.M)
    return units[-1] if units else ""


def phase_vault(conf):
    if remove_trigger_dropins():
        run("systemctl", "daemon-reload")
    if conf["MATRIX_VAULT"] != "on":
        log("VAULT_OFF (MATRIX_VAULT=off: %s stays a plain folder)" % ROOT)
        return
    existing = VAULT_CONF.read_text(encoding="utf-8") if VAULT_CONF.is_file() else ""
    VAULT_CONF.parent.mkdir(parents=True, exist_ok=True)
    write_file(VAULT_CONF, vault_conf_text(existing, vault_settings(conf)), 0o600)
    # Only moving the data needs its users stopped; an installed volume (every update) does not.
    settled = VAULT_IMAGE.exists() and os.path.ismount(VAULT_MOUNT) and ROOT.is_symlink()
    me = own_unit()
    stops = [] if settled else [unit for unit in VAULT_TRIGGERS + VAULT_DEPENDENTS
                                if unit != me and (UNIT_DIR / unit).exists() and unit_active(unit)]
    for unit in stops:
        run("systemctl", "stop", unit, check=False)
    if not VAULT_IMAGE.exists():
        args = ["init"]
        out = conf["MATRIX_VAULT_RECOVERY_OUT"]
        if out:
            args += ["--recovery-out", out]
        elif not sys.stdin.isatty():
            raise InstallError("a new volume needs its recovery key kept somewhere: run this on a terminal, "
                               "or set MATRIX_VAULT_RECOVERY_OUT to a file outside the volume")
        vault_tool(*args)
    elif not os.path.ismount(VAULT_MOUNT):
        vault_tool("unlock", "--no-start")
    vault_tool("migrate")
    vault_tool("install-unit")
    for unit in VAULT_DEPENDENTS:
        write_file(UNIT_DIR / (unit + ".d") / VAULT_DROPIN, vault_dropin_text())
    run("systemctl", "daemon-reload")
    leftovers = sorted(ROOT.parent.glob(ROOT.name + ".pre-vault-*"))
    for path in leftovers:
        if {entry.name for entry in path.iterdir()} <= {STATE_FILE.name}:
            shutil.rmtree(path)
            log("VAULT_PLAINTEXT_REMOVED %s (it held nothing but the installer's state)" % path)
        else:
            log("VAULT_PLAINTEXT_LEFT %s: check the box, then sudo python3 %s wipe-plaintext --confirm"
                % (path, VAULT_TOOL))
    for unit in stops:
        run("systemctl", "start", unit, check=False)
    log("VAULT_OK %s on %s (%s unlock)" % (ROOT, VAULT_MOUNT, conf["MATRIX_VAULT_UNLOCK"]))


def ollama_cdi_ready():
    result = run("nvidia-ctk", "cdi", "list", check=False) if shutil.which("nvidia-ctk") else None
    return bool(result and result.returncode == 0 and "nvidia.com/gpu=all" in result.stdout + result.stderr)


def ollama_args(conf):
    """The Matrix's own Ollama: the whole GPU over CDI, loopback only, as many requests at once as the
    GPU gate lets through (MATRIX_GPU_GATE_SLOTS), the context size the adapter asks for."""
    env = {"OLLAMA_HOST": "127.0.0.1:%d" % conf["MATRIX_OLLAMA_PORT"], "OLLAMA_MODELS": "/models",
           "OLLAMA_CONTEXT_LENGTH": conf["MATRIX_NUM_CTX"],
           "OLLAMA_NUM_PARALLEL": str(conf.get("MATRIX_GPU_GATE_SLOTS", 1)),
           "OLLAMA_NO_CLOUD": "1", "GODEBUG": "netdns=cgo"}
    args = ["--device", "nvidia.com/gpu=all", "-v", "%s:/models" % OLLAMA_DIR.as_posix(),
            "-v", "%s:/etc/gai.conf:ro" % OLLAMA_GAI.as_posix()]
    for key, value in sorted(env.items()):
        args += ["-e", "%s=%s" % (key, value)]
    return args


def ollama_pull(url, model):
    log("OLLAMA_PULL %s (one-time download)" % model)
    status, body = http_status(url + "/api/pull", method="POST", timeout=OLLAMA_PULL_TIMEOUT,
                               headers={"Content-Type": "application/json"},
                               body=json.dumps({"model": model, "stream": False}).encode())
    try:
        answer = json.loads(body or b"{}")
    except ValueError:
        answer = {}
    if status != 200 or answer.get("status") != "success":
        raise InstallError("pulling %s into the own Ollama failed (%s): %s"
                           % (model, status or "no connection", answer.get("error") or body[:300]))


def place_release_models(pins, source):
    """Place the release's verified model blobs in their server-specific stores."""
    incoming_used = set()
    for pin in pins:
        installed, incoming = model_dirs(pin)
        incoming_used.add(incoming)
        if not model_in_place(installed, pin):
            if not model_staged(pin):
                log("%s_MODEL_DOWNLOAD %s (%d GB) from %s" %
                    ("VLLM" if is_huggingface(pin) else "OLLAMA", pin["name"], pin["bytes"] >> 30, source))
                fetch_model(pin, source)
            log("%s_MODEL_IMPORT %s (%d GB, every file checked against the kit)" %
                ("VLLM" if is_huggingface(pin) else "OLLAMA", pin["name"], pin["bytes"] >> 30))
            place_model(pin, incoming, installed, move=True)
        if is_huggingface(pin):
            try:
                vllm_models.materialize(pin, installed)
            except vllm_models.ModelStoreError as exc:
                raise InstallError("vLLM model store: %s" % exc) from exc
    for incoming in incoming_used:
        shutil.rmtree(incoming, ignore_errors=True)


def vllm_container_spec(conf, served, pin):
    """The tested vLLM arguments, with the model's manifest-pinned tree mounted read-only."""
    if (served not in vllm_models.MODELS or pin.get("name") != vllm_models.pin_name(vllm_models.MODELS[served])
            or pin.get("manifest") != model_manifest(pin["name"])):
        raise InstallError("the vLLM model does not match the pinned release model %r" % served)
    embed = served == "bge-m3"
    name = "vivesec-vllm-embed" if embed else "vivesec-vllm-llm"
    mount = "/models/bge-m3" if embed else "/models/Qwen4-35B-A3B-NVFP4"
    try:
        folder = vllm_models.model_dir(pin, VLLM_DIR)
    except (ValueError, KeyError) as exc:
        raise InstallError("invalid vLLM model pin: %s" % exc) from exc
    args = ["--device", "nvidia.com/gpu=all", "--ipc=host", "-e", "HF_HUB_OFFLINE=1",
            "-e", "VLLM_NO_USAGE_STATS=1", "-v", "%s:%s:ro" % (folder.as_posix(), mount),
            "-v", "%s:/root/.cache" % (VLLM_DIR / "cache" / name).as_posix()]
    if not embed:
        args += ["-e", "VLLM_USE_RUST_FRONTEND=1"]
    command = [mount, "--served-model-name", served, "--host", "127.0.0.1", "--port",
               str(conf["MATRIX_EMBED_PORT"] if embed else conf["MATRIX_LLM_PORT"]),
               "--gpu-memory-utilization", conf["MATRIX_EMBED_MEMORY"] if embed else conf["MATRIX_LLM_MEMORY"]]
    if embed:
        command += ["--no-enable-prefix-caching"]
    else:
        command += ["--trust-remote-code", "--enable-prefix-caching", "--disable-flashinfer-autotune",
                    "--reasoning-parser", "qwen4", "--tool-call-parser", "qwen4",
                    "--max-model-len", str(conf["MATRIX_LLM_MAX_LEN"]),
                    "--max-num-seqs", str(conf["MATRIX_LLM_MAX_SEQS"]), "--max-num-batched-tokens", "8192",
                    "--scheduling-policy", "priority", "--kv-cache-dtype", "nvfp4",
                    "--attention-config.indexer_kv_dtype", "fp8",
                    "--structured-outputs-config", '{"backend":"xgrammar","disable_any_whitespace":true}',
                    "--speculative-config", '{"method":"mtp","draft_sample_method":"probabilistic",'
                    '"rejection_sample_method":"standard","num_speculative_tokens":3,'
                    '"index_share_for_mtp_iteration":true}']
    return name, args, tuple(command)


VLLM_UNIT = "vivesec-matrix-vllm.service"
VLLM_WATCH_UNIT = "vivesec-matrix-vllm-watch.service"
VLLM_WATCH_TIMER = "vivesec-matrix-vllm-watch.timer"


def vllm_start_unit(conf):
    # One supervisor owns both restart=no containers; bounded systemd retries avoid a crash storm.
    # No ExecStop: Ubuntu's unattended upgrades restart services whose libraries changed (needrestart), and a
    # restarted supervisor finds the running pair and only goes on watching it. The installer stops the containers itself.
    return """[Unit]
Description=Matrix AI vLLM ordered startup and supervision
Requires=docker.service
After=docker.service
StartLimitIntervalSec=1800
StartLimitBurst=3

[Service]
Type=simple
ExecStart=/usr/bin/python3 -I -B {script} --embed-port {embed} --llm-port {llm} --wait {wait}
TimeoutStopSec=90
Restart=on-failure
RestartSec=60

[Install]
WantedBy=multi-user.target
""".format(script=(OPT / "vllm" / "start.py").as_posix(), embed=conf["MATRIX_EMBED_PORT"],
           llm=conf["MATRIX_LLM_PORT"], wait=conf["MATRIX_VLLM_START_WAIT"])


def vllm_probes(conf, llm_url=None, embedding_url=None):
    """Check both served names and the measured text, JSON-schema, tool-call and embedding interfaces."""
    llm = llm_url or "http://127.0.0.1:%d" % conf["MATRIX_LLM_PORT"]
    embed = "http://127.0.0.1:%d" % conf["MATRIX_EMBED_PORT"]

    def request(url, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        status, body = http_status(url, timeout=120, method="GET" if data is None else "POST",
                                   headers={} if data is None else {"Content-Type": "application/json"}, body=data)
        if status != 200:
            raise InstallError("vLLM probe %s failed (%s): %s" % (url, status, body[:300]))
        try:
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("not an object")
            return result
        except (ValueError, TypeError) as exc:
            raise InstallError("vLLM probe %s returned invalid JSON" % url) from exc

    for url, name in ((embed, "bge-m3"), (llm, "qwen4:35b-a3b")):
        data = request(url + "/v1/models").get("data")
        if not isinstance(data, list) or not any(isinstance(item, dict) and item.get("id") == name for item in data):
            raise InstallError("vLLM %s does not list %s" % (url, name))
    common = {"model": "qwen4:35b-a3b", "messages": [{"role": "user", "content": "Respond briefly."}],
              "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0}
    reply = request(llm + "/v1/chat/completions", dict(common, max_tokens=1))
    try:
        if not isinstance(reply["choices"][0]["message"], dict):
            raise ValueError("message is not an object")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise InstallError("vLLM one-token chat returned an invalid response") from exc
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}},
              "required": ["ok"], "additionalProperties": False}
    reply = request(llm + "/v1/chat/completions", dict(common, max_tokens=64,
                    response_format={"type": "json_schema", "json_schema":
                                     {"name": "probe", "strict": True, "schema": schema}}))
    try:
        content = json.loads(reply["choices"][0]["message"]["content"])
        if not isinstance(content, dict) or set(content) != {"ok"} or type(content["ok"]) is not bool:
            raise ValueError("response does not match schema")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise InstallError("vLLM JSON-schema probe returned an invalid response") from exc
    tool = {"type": "function", "function": {"name": "probe", "description": "Report the state.", "parameters": schema}}
    reply = request(llm + "/v1/chat/completions", dict(common, max_tokens=256, tools=[tool], tool_choice="required"))
    try:
        function = reply["choices"][0]["message"]["tool_calls"][0]["function"]
        if function["name"] != "probe" or not isinstance(json.loads(function["arguments"]), dict):
            raise ValueError("not a call of the offered tool")
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise InstallError("vLLM tool-call probe returned an invalid response") from exc
    result = request((embedding_url or embed) + "/v1/embeddings", {"model": "bge-m3", "input": ["probe"]})
    try:
        vectors = result["data"]
        vector = vectors[0]["embedding"]
        if (len(vectors) != 1 or vectors[0].get("index") != 0 or len(vector) != 1024
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in vector)):
            raise ValueError("invalid vector")
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise InstallError("vLLM embedding probe did not return one 1024-dimensional vector") from exc


VLLM_CONTAINERS = ("vivesec-vllm-embed", "vivesec-vllm-llm")
VLLM_SPEC_LABEL = "com.vivesec.model-spec"
VLLM_IMAGE_BYTES = 28 << 30


def vllm_trace():
    if any((UNIT_DIR / unit).exists() for unit in (VLLM_UNIT, VLLM_WATCH_UNIT, VLLM_WATCH_TIMER)):
        return True
    # Read the local Docker inventory without adding commands to the unchanged Ollama-only path.
    endpoint = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    if not endpoint.startswith("unix://"):
        raise InstallError("the Spark model server needs a local Docker endpoint")
    path = endpoint[len("unix://"):]
    if not Path(path).exists():
        return False
    connection = http.client.HTTPConnection("localhost", timeout=10)
    try:
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(10)
        connection.sock.connect(path)
        filters = urllib.parse.quote(json.dumps({"name": list(VLLM_CONTAINERS)}))
        connection.request("GET", "/containers/json?all=1&filters=" + filters)
        response = connection.getresponse()
        if response.status != 200:
            raise InstallError("cannot inspect the local Docker inventory")
        rows = json.loads(response.read())
        return any(name.lstrip("/") in VLLM_CONTAINERS for row in rows for name in row.get("Names", []))
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise InstallError("cannot inspect vLLM containers: %s" % exc) from exc
    finally:
        connection.close()


def inspect_container(name):
    result = run("docker", "container", "inspect", name, check=False)
    if result.returncode:
        if "No such" not in result.stderr:
            raise InstallError("cannot inspect %s: %s" % (name, result.stderr[-600:]))
        return None
    try:
        return json.loads(result.stdout)[0]
    except (ValueError, IndexError, TypeError) as exc:
        raise InstallError("cannot read the state of %s" % name) from exc


def restore_deleted_container(name, info):
    """Final cleanup can be interrupted after a delete; recreate the exact saved Docker configuration."""
    endpoint = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    if not endpoint.startswith("unix://"):
        raise InstallError("model recovery requires a local Docker endpoint")
    config = dict(info["Config"], Image=info["Image"], HostConfig=info["HostConfig"])
    connection = http.client.HTTPConnection("localhost", timeout=30)
    try:
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(30)
        connection.sock.connect(endpoint[len("unix://"):])
        connection.request("POST", "/containers/create?name=" + urllib.parse.quote(name, safe=""),
                           body=json.dumps(config).encode("utf-8"), headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        body = response.read()
        if response.status != 201:
            raise InstallError("recreating %s failed (%d): %s" % (name, response.status, body[:600]))
    except (OSError, http.client.HTTPException) as exc:
        raise InstallError("recreating %s failed: %s" % (name, exc)) from exc
    finally:
        connection.close()


def vllm_signature(image, args, command, pin):
    return hashlib.sha256(json.dumps([image, args, command, pin["sha256"]], separators=(",", ":")).encode()).hexdigest()


def vllm_matches(info, image, args, command, signature):
    if not info:
        return False
    config, host = info.get("Config", {}), info.get("HostConfig", {})
    environment = [args[i + 1] for i, arg in enumerate(args) if arg == "-e"]
    binds = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
    return (info.get("State", {}).get("Running") is True and info.get("Image") == image
            and (config.get("Labels") or {}).get(VLLM_SPEC_LABEL) == signature
            and config.get("Cmd") == list(command) and set(environment) <= set(config.get("Env") or [])
            and sorted(host.get("Binds") or []) == sorted(binds) and host.get("NetworkMode") == "host"
            and host.get("IpcMode") == "host" and host.get("RestartPolicy", {}).get("Name") == "no")


def memory_info():
    try:
        rows = dict((line.split(":", 1)[0], int(line.split()[1]) * 1024)
                    for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith(("MemTotal:", "MemAvailable:")))
        return rows["MemTotal"], rows["MemAvailable"]
    except (OSError, ValueError, KeyError) as exc:
        raise InstallError("cannot determine the Spark's available unified memory") from exc


def existing_parent(path):
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def check_vllm_memory(conf):
    total, available = memory_info()
    needed = math.ceil(total * float(Decimal(conf["MATRIX_EMBED_MEMORY"]) + Decimal(conf["MATRIX_LLM_MEMORY"]))) + (2 << 30)
    log("VLLM_MEMORY available=%d MiB needed=%d MiB" % (available >> 20, needed >> 20))
    if available < needed:
        raise InstallError("not enough free unified memory for both vLLM servers (%d MiB needed, %d MiB available); "
                           "stop other model users first" % (needed >> 20, available >> 20))


def wait_vllm(name, port, seconds):
    initial = run("docker", "inspect", "-f", "{{.State.Running}} {{.RestartCount}}", name, check=False)
    fields = initial.stdout.strip().split()
    if initial.returncode or len(fields) != 2 or fields[0] != "true" or not fields[1].isdigit():
        raise InstallError("%s exited before readiness\n%s" % (name, vllm_logs(name)))
    restarts = fields[1]
    def ready():
        result = run("docker", "inspect", "-f", "{{.State.Running}} {{.RestartCount}}", name, check=False)
        if result.returncode or result.stdout.strip().split() != ["true", restarts]:
            raise InstallError("%s exited or restarted during readiness\n%s" % (name, vllm_logs(name)))
        return http_status("http://127.0.0.1:%d/health" % port)[0] == 200
    try:
        wait_for(ready, seconds, name)
    except InstallError as exc:
        raise InstallError("%s\n%s" % (exc, vllm_logs(name))) from exc


def vllm_logs(name):
    result = run("docker", "logs", "--tail", "30", name, check=False)
    return (result.stdout + result.stderr)[-2000:]


class ModelSwitch:
    """Keep old containers and supervisor files until the entire replacement passed its probes."""
    def __init__(self):
        self.old = {name: inspect_container(name) for name in (OLLAMA_CONTAINER,) + VLLM_CONTAINERS}
        self.units = (VLLM_UNIT, VLLM_WATCH_UNIT, VLLM_WATCH_TIMER)
        self.active = {unit: unit_active(unit) for unit in self.units}
        self.enabled = {unit: unit_enabled(unit) for unit in self.units}
        self.files = {}
        for path in [UNIT_DIR / unit for unit in self.units] + [OPT / "vllm" / "start.py"]:
            self.files[path] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode)) if path.is_file() else None
        self.parked = {}
        self.created = set()
        self.touched_ollama = False
        self.stopped = False

    def stop_unit(self):
        self.stopped = True
        for unit in self.units:
            if self.active[unit] or (UNIT_DIR / unit).exists():
                run("systemctl", "stop", unit)
            if self.enabled[unit]:
                run("systemctl", "disable", unit)

    def park(self, name):
        if self.old[name]:
            previous = name + "-prev-" + secrets.token_hex(6)
            self.parked[name] = previous
            run("docker", "rename", name, previous)
            run("docker", "update", "--restart", "no", previous)
            run("docker", "stop", "-t", "30", previous)

    def stop_ollama(self):
        if self.old[OLLAMA_CONTAINER]:
            self.touched_ollama = True
            run("docker", "update", "--restart", "no", OLLAMA_CONTAINER)
            run("docker", "stop", "-t", "30", OLLAMA_CONTAINER)

    def rollback(self):
        errors = []
        def attempt(action):
            try:
                action()
            except BaseException as exc:
                errors.append(str(exc))
        if self.stopped:
            for unit in self.units:
                attempt(lambda unit=unit: run("systemctl", "stop", unit, check=False))
                attempt(lambda unit=unit: run("systemctl", "disable", unit, check=False))
        def remove_new(name):
            result = run("docker", "rm", "-f", name, check=False)
            if result.returncode and "No such" not in result.stderr:
                raise InstallError("cannot remove replacement %s: %s" % (name, result.stderr[-600:]))
        for name in self.created:
            attempt(lambda name=name: remove_new(name))
        def unpark(name, previous):
            if inspect_container(previous):
                run("docker", "rename", previous, name)
            elif not inspect_container(name):
                restore_deleted_container(name, self.old[name])
        for name, previous in self.parked.items():
            attempt(lambda name=name, previous=previous: unpark(name, previous))
        if self.stopped:
            for path, saved in self.files.items():
                if saved:
                    attempt(lambda path=path, saved=saved: write_file(path, saved[0].decode("utf-8"), saved[1]))
                else:
                    attempt(lambda path=path: path.unlink(missing_ok=True))
            attempt(lambda: run("systemctl", "daemon-reload"))
        for name in (OLLAMA_CONTAINER,) + VLLM_CONTAINERS:
            info = self.old[name]
            if info and (name in self.parked or name in VLLM_CONTAINERS and self.stopped or name == OLLAMA_CONTAINER and self.touched_ollama):
                if name in VLLM_CONTAINERS and name not in self.parked:
                    def restore_missing(name=name, info=info):
                        if not inspect_container(name):
                            restore_deleted_container(name, info)
                    attempt(restore_missing)
                policy = info["HostConfig"]["RestartPolicy"]
                restart = policy["Name"] or "no"
                if restart == "on-failure" and policy.get("MaximumRetryCount"):
                    restart += ":%d" % policy["MaximumRetryCount"]
                attempt(lambda name=name, restart=restart: run("docker", "update", "--restart", restart, name))
                if info["State"]["Running"]:
                    attempt(lambda name=name: run("docker", "start", name))
                    if name in VLLM_CONTAINERS:
                        cmd = info["Config"].get("Cmd") or []
                        if "--port" in cmd:
                            attempt(lambda name=name, cmd=cmd: wait_vllm(name, int(cmd[cmd.index("--port") + 1]), 600))
                else:
                    attempt(lambda name=name: run("docker", "stop", "-t", "30", name))
        if self.stopped:
            for unit in self.units:
                if self.enabled[unit]:
                    attempt(lambda unit=unit: run("systemctl", "enable", unit))
                if self.active[unit]:
                    attempt(lambda unit=unit: run("systemctl", "start", unit))
        log("MODEL_SERVER_ROLLED_BACK" + ("; recovery errors: " + "; ".join(errors) if errors else ""))
        return errors

    def commit(self):
        for previous in self.parked.values():
            run("docker", "rm", previous)


def install_vllm_unit(conf):
    write_file(OPT / "vllm" / "start.py", (HERE / "vllm_start.py").read_text(encoding="utf-8"), 0o755)
    write_file(UNIT_DIR / VLLM_UNIT, vllm_start_unit(conf))
    for unit in (VLLM_WATCH_UNIT, VLLM_WATCH_TIMER):
        (UNIT_DIR / unit).unlink(missing_ok=True)
    run("systemctl", "daemon-reload")
    # systemd answers 1 for a unit it has never loaded: the first installation.
    run("systemctl", "reset-failed", VLLM_UNIT, check=False)
    run("systemctl", "enable", VLLM_UNIT)
    run("systemctl", "start", VLLM_UNIT)
    if not unit_active(VLLM_UNIT) or not unit_enabled(VLLM_UNIT):
        raise InstallError("the vLLM supervisor did not start or is not enabled")


def phase_vllm(conf):
    transaction = None
    try:
        transaction = ModelSwitch()
        if not ollama_cdi_ready():
            raise InstallError("vLLM needs the GPU as a CDI device (nvidia.com/gpu=all)")
        info = kit_info()
        pins = kit_models(info)
        selected = []
        for served in ("bge-m3", "qwen4:35b-a3b"):
            pin = next((pin for pin in pins if pin["name"] == vllm_models.pin_name(vllm_models.MODELS[served])), None)
            if pin is None:
                raise InstallError("KIT.json lacks the pinned vLLM model " + served)
            selected.append((served, pin))
        if conf["MATRIX_GEN_MODEL"] != "qwen4:35b-a3b":
            raise InstallError("a vLLM kit must select generation_model=qwen4:35b-a3b")
        problem = embed_change_problem({}, conf)
        if problem:
            raise InstallError(problem)
        place_release_models(pins, conf["MATRIX_MODEL_SOURCE"])
        image_id = kit_images(info).get("vivesec-vllm")
        image = release_image("vivesec-vllm", image_id) if image_id else None
        if not image:
            raise InstallError("the release's vivesec-vllm image is not loaded")
        specs = []
        for served, pin in selected:
            name, args, command = vllm_container_spec(conf, served, pin)
            specs.append((name, args, command, vllm_signature(image, args, command, pin)))
        reuse = all(vllm_matches(transaction.old[name], image, args, command, signature)
                    for name, args, command, signature in specs)
        unit_same = ((UNIT_DIR / VLLM_UNIT).is_file() and (UNIT_DIR / VLLM_UNIT).read_text(encoding="utf-8") == vllm_start_unit(conf)
                     and (OPT / "vllm" / "start.py").is_file()
                     and (OPT / "vllm" / "start.py").read_bytes() == (HERE / "vllm_start.py").read_bytes()
                     and transaction.active[VLLM_UNIT] and transaction.enabled[VLLM_UNIT])
        if not reuse or not unit_same:
            transaction.stop_unit()
        transaction.stop_ollama()
        if not reuse:
            for name in VLLM_CONTAINERS:
                transaction.park(name)
            check_vllm_memory(conf)
            for name, args, command, signature in specs:
                (VLLM_DIR / "cache" / name).mkdir(parents=True, exist_ok=True)
                transaction.created.add(name)
                run("docker", "run", "-d", "--name", name, "--network", "host", "--restart", "no",
                    "--label", VLLM_SPEC_LABEL + "=" + signature, *args, image, *command)
                port = conf["MATRIX_EMBED_PORT"] if name == VLLM_CONTAINERS[0] else conf["MATRIX_LLM_PORT"]
                wait_vllm(name, port, conf["MATRIX_VLLM_START_WAIT"])
        else:
            for name, port in zip(VLLM_CONTAINERS, (conf["MATRIX_EMBED_PORT"], conf["MATRIX_LLM_PORT"])):
                # A release whose unit still had an ExecStop stopped the pair with it: start the kept containers in order.
                if transaction.stopped:
                    run("docker", "start", name)
                wait_vllm(name, port, conf["MATRIX_VLLM_START_WAIT"])
        vllm_probes(conf)
        if not reuse or not unit_same:
            install_vllm_unit(conf)
        if container_running(OLLAMA_CONTAINER):
            raise InstallError("Ollama must remain stopped while vLLM serves")
        transaction.commit()
        log("VLLM_OK ordered embedding and generation servers; Ollama parked, models kept")
    except BaseException as exc:
        errors = transaction.rollback() if transaction else []
        raise InstallError("vLLM switch failed: %s%s" % (exc, "; recovery errors: " + "; ".join(errors) if errors else "")) from exc


def phase_ollama(conf):
    if conf.get("MODEL_SERVER") == "vllm":
        phase_vllm(conf)
        return
    if not vllm_trace():
        phase_ollama_legacy(conf)
        return
    transaction = None
    try:
        transaction = ModelSwitch()
        transaction.stop_unit()
        for name in VLLM_CONTAINERS:
            if transaction.old[name]:
                run("docker", "update", "--restart", "no", name)
                run("docker", "stop", "-t", "30", name)
        transaction.park(OLLAMA_CONTAINER)
        if conf["MATRIX_OLLAMA"] == "own":
            transaction.created.add(OLLAMA_CONTAINER)
        phase_ollama_legacy(conf)
        if conf["MATRIX_OLLAMA"] == "shared":
            models = ollama_models(conf["MATRIX_OLLAMA_URL"])
            if not all(model_digest(models, conf[key])[0] for key in ("MATRIX_EMBED_MODEL", "MATRIX_GEN_MODEL")):
                raise InstallError("the shared Ollama lacks the configured models")
            problem = embed_change_problem(models, conf)
            if problem:
                raise InstallError(problem)
        for unit in transaction.units:
            (UNIT_DIR / unit).unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        for name in VLLM_CONTAINERS:
            if transaction.old[name]:
                run("docker", "rm", name)
        transaction.commit()
        log("OLLAMA_SWITCH_OK vLLM disabled and removed; all model stores kept")
    except BaseException as exc:
        errors = transaction.rollback() if transaction else []
        raise InstallError("Ollama switch failed: %s%s" % (exc, "; recovery errors: " + "; ".join(errors) if errors else "")) from exc


def phase_ollama_legacy(conf):
    if conf["MATRIX_OLLAMA"] == "shared":
        if run("docker", "container", "inspect", OLLAMA_CONTAINER, check=False).returncode == 0:
            # Its models stay in OLLAMA_DIR for a later switch back.
            run("docker", "rm", "-f", OLLAMA_CONTAINER)
            log("OLLAMA_OWN_REMOVED (MATRIX_OLLAMA=shared; models kept in %s)" % OLLAMA_DIR)
        if OLLAMA_INCOMING.exists():
            log("WARNING %s holds models from a stick, unused with MATRIX_OLLAMA=shared" % OLLAMA_INCOMING)
        log("OLLAMA_SHARED %s" % conf["MATRIX_OLLAMA_URL"])
        return
    if not ollama_cdi_ready():
        raise InstallError("MATRIX_OLLAMA=own needs the GPU as a CDI device (nvidia.com/gpu=all)")
    OLLAMA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(OLLAMA_DIR, 0o700)
    write_file(OLLAMA_GAI, OLLAMA_GAI_TEXT, 0o644)
    info = kit_info()
    pins = kit_models(info)
    if pins:
        place_release_models(pins, conf["MATRIX_MODEL_SOURCE"])
    images = kit_images(info)
    if OLLAMA_CONTAINER in images:
        # The images phase (later) tags :latest; the loaded image is there by its id already.
        image = release_image(OLLAMA_CONTAINER, images[OLLAMA_CONTAINER])
        if not image:
            raise InstallError("release image %s (%s) is not loaded"
                               % (OLLAMA_CONTAINER, images[OLLAMA_CONTAINER][:19]))
    else:
        image = conf["MATRIX_OLLAMA_IMAGE"]
        problem = ollama_image_problem(conf["MATRIX_GEN_MODEL"], image)
        if problem:
            raise InstallError(problem)
        if run("docker", "image", "inspect", image, check=False).returncode:
            run("docker", "pull", "-q", image)
    url = conf["MATRIX_OLLAMA_URL"]
    replace_container(OLLAMA_CONTAINER, image, ollama_args(conf), url + "/api/version")

    def compute_lines():
        logs = run("docker", "logs", OLLAMA_CONTAINER, check=False)
        return [line for line in (logs.stdout + logs.stderr).splitlines() if "inference compute" in line]

    wait_for(lambda: bool(compute_lines()), 60, "the GPU discovery of %s" % OLLAMA_CONTAINER)
    if not any("library=cuda" in line.lower() for line in compute_lines()):
        run("docker", "rm", "-f", OLLAMA_CONTAINER, check=False)
        raise InstallError("the own Ollama sees no GPU (CPU inference is unusable): %s"
                           % compute_lines()[-1][-300:])
    models = ollama_models(url)
    for key in ("MATRIX_EMBED_MODEL", "MATRIX_GEN_MODEL"):
        if model_digest(models, conf[key])[0] is None:
            if pins:
                # A release brings its models; it does not fetch others from the internet.
                raise InstallError("%s is not among this release's models (%s)"
                                   % (conf[key], ", ".join(pin["name"] for pin in pins)))
            ollama_pull(url, conf[key])
    models = ollama_models(url)
    missing = [conf[key] for key in ("MATRIX_GEN_MODEL", "MATRIX_EMBED_MODEL") if model_digest(models, conf[key])[0] is None]
    if missing:
        raise InstallError("the own Ollama still lacks %s after pulling" % ", ".join(missing))
    problem = embed_change_problem(models, conf)
    if problem:
        raise InstallError(problem)
    log("OLLAMA_OWN_OK %s %s on GPU, models %s" % (OLLAMA_CONTAINER, url, ", ".join(
        "%s %s" % (model_digest(models, conf[key])[0], model_digest(models, conf[key])[1][:12])
        for key in ("MATRIX_GEN_MODEL", "MATRIX_EMBED_MODEL"))))


def phase_dirs(conf):
    selected = selected_instances(conf)
    if any(instance["id"] == MAIN for instance in selected):
        machine_dirs(conf)
    elif not (ROOT / "secrets").is_dir():
        raise InstallError("%s is not set up yet: install the first instance before --instance" % ROOT)
    for instance in selected:
        if instance["id"] == MAIN:
            continue
        root = instance_root(instance)
        for path, mode in ((root.parent, 0o711), (root, 0o711), (root / "secrets", 0o700),
                           (root / "adapter", 0o700), (root / "rag", 0o700)):
            path.mkdir(exist_ok=True)
            os.chmod(path, mode)
        ensure_key(root / "secrets" / "rag-api-key")
        log("DIRS_OK instance %s %s" % (instance["id"], root))
    if not any(instance["id"] == MAIN for instance in selected):
        watch_instance_updates(conf)
        watch_instance_power(conf)


def machine_dirs(conf):
    for path, mode in ((ROOT, 0o711), (ROOT / "secrets", 0o700), (ROOT / "adapter", 0o700),
                       (ROOT / "rag", 0o700), (ROOT / "state", 0o700), (ROOT / "build", 0o700),
                       (OPT, 0o755)):
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, mode)
    ensure_key(ROOT / "secrets" / "rag-api-key")
    ensure_key(ROOT / "secrets" / "tunnel-forward.key")
    ensure_key(relay_key())
    models = {} if conf.get("MODEL_SERVER") == "vllm" else ollama_models(conf["MATRIX_OLLAMA_URL"])
    name, digest = write_embed_record(models, conf)
    log("DIRS_OK %s (embedding model %s %s)" % (ROOT, name, digest[:12]))


def phase_images(conf):
    images = kit_images(kit_info())
    if images:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for name, image_id in sorted(images.items()):
            local = release_image(name, image_id)
            if not local:
                raise InstallError("release image %s (%s) is not loaded" % (name, image_id[:19]))
            # The image :latest named before stays one docker tag away, as after a build.
            old = run("docker", "image", "inspect", "-f", "{{.Id}}", name + ":latest", check=False)
            if old.returncode == 0 and old.stdout.strip() != local:
                run("docker", "tag", name + ":latest", "%s:prev-%s" % (name, stamp))
            run("docker", "tag", local, name + ":latest")
        log("IMAGES_OK prebuilt %s" % " ".join(sorted(images)))
        return
    build = ROOT / "build"
    env = dict(os.environ, SOURCE_DIR=str(SRC), UI_BUNDLE=str(KIT / "ui-output.tgz"),
               UI_STAGE=str(build / "ui-src"), RAG_STAGE=str(build / "rag-src"))
    run("bash", str(SRC / "scripts/jetson/install/10-build-images.sh"), env=env, capture=False)
    log("IMAGES_OK")


def phase_clamav(conf):
    env = dict(os.environ, AIBOX_CLAMAV_PORT=str(conf["MATRIX_CLAMAV_PORT"]),
               AIBOX_CLAMAV_DB_DIR=str(ROOT / "clamav"))
    if "vivesec-clamav" in kit_images(kit_info()):
        env["AIBOX_CLAMAV_IMAGE"] = "vivesec-clamav:latest"
    run(sys.executable, str(SRC / "scripts/jetson/standalone/clamav_deploy.py"), "deploy", env=env, capture=False)
    log("CLAMAV_OK")


def deck_render_url(conf):
    return "http://127.0.0.1:%d" % conf["MATRIX_DECK_RENDER_PORT"]


def deck_render_args(conf):
    """The renderer's own network namespace (not the host's: the loopback services, the Ollama and the
    gate among them, are out of its reach), its port on the host's loopback, a read-only root with /tmp
    as its only writable place, no capabilities, bounded memory and processes."""
    return ["-p", "127.0.0.1:%d:8086" % conf["MATRIX_DECK_RENDER_PORT"],
            "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=1g",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", "2g", "--pids-limit", "256"]


def build_render_image():
    """Build vivesec-deck-render from the kit, run its tests and its self-test (a real LibreOffice
    render) inside the image without a network."""
    label = kit_info().get("label", "kit")
    image = "%s:%s" % (DECK_RENDER_IMAGE, re.sub(r"[^A-Za-z0-9_.-]", "_", label))
    run("docker", "build", "-q", "-f", str(SRC / "deck_render" / "Dockerfile"), "-t", image, str(SRC))
    tests = run("docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", image, "-c",
                "python3 -m unittest server_test 2>&1 && python3 server.py selftest 2>&1", check=False)
    if tests.returncode:
        raise InstallError("deck renderer tests failed in %s; nothing changed:\n%s" % (image, tests.stdout[-2000:]))
    log("DECK_RENDER_TESTS_OK " + (tests.stdout.strip().splitlines() or [""])[-1])
    run("docker", "tag", image, DECK_RENDER_IMAGE + ":latest")
    return image


def phase_render(conf):
    if conf["MATRIX_DECK_RENDER"] == "off":
        if run("docker", "container", "inspect", DECK_RENDER_CONTAINER, check=False).returncode == 0:
            run("docker", "rm", "-f", DECK_RENDER_CONTAINER)
        log("DECK_RENDER_SKIPPED (MATRIX_DECK_RENDER=off)")
        return
    if DECK_RENDER_IMAGE in kit_images(kit_info()):
        # Built and tested when the release was packed; the images phase tagged it.
        image = DECK_RENDER_IMAGE + ":latest"
    else:
        image = build_render_image()
    replace_container(DECK_RENDER_CONTAINER, DECK_RENDER_IMAGE + ":latest", deck_render_args(conf),
                      deck_render_url(conf) + "/health", network="bridge")
    log("DECK_RENDER_OK %s 127.0.0.1:%d" % (image, conf["MATRIX_DECK_RENDER_PORT"]))


def video_key(instance):
    return instance_root(instance) / "secrets" / "video.key"


def video_data(instance):
    return instance_root(instance) / "video"


def video_env_file(instance):
    return instance_root(instance) / "secrets" / "video.env"


def prepare_video_files(instance):
    """Keep the secret root-only and the index private to UID 65534 and root."""
    root = instance_root(instance)
    if (root / "secrets").is_symlink() or not (root / "secrets").is_dir():
        raise InstallError("video: run the dirs phase for instance %s first" % instance["id"])
    key = video_key(instance)
    if not key.exists() and not key.is_symlink():
        ensure_key(key)
    try:
        info = os.lstat(key)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
            raise InstallError("video key must be a root-owned regular file")
        fd = os.open(key, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            value = os.read(fd, 128).decode("ascii").strip()
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    except (OSError, UnicodeError) as exc:
        raise InstallError("cannot read the private video key") from exc
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise InstallError("video key is invalid; refusing to replace it")
    # Docker reads this file; neither the key nor its value is passed as an argument.
    write_file(video_env_file(instance), "VIDEO_KEY=" + value + "\n", 0o600, owner=(0, 0))
    data = video_data(instance)
    try:
        data.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(data, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(fd)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, 65534):
                raise InstallError("video data folder has an unexpected owner or type")
            os.fchmod(fd, 0o700)
            os.fchown(fd, 65534, 65534)
        finally:
            os.close(fd)
    except OSError as exc:
        raise InstallError("cannot prepare the private video data directory") from exc


def video_args(conf):
    """Arguments passed to Docker. Ingress is the host loopback proxy, not a Docker bridge."""
    instance = video_instance(conf)
    if instance is None:
        raise InstallError("video is off")
    max_bytes, max_seconds = video_limits(conf)
    return ["--network", "none", "--restart", "unless-stopped",
            "--user", "65534:65534", "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=2g",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", str(VIDEO_MEMORY), "--cpus", str(conf["MATRIX_VIDEO_THREADS"]),
            "--pids-limit", "512", "--mount", "type=bind,src=%s,dst=/data" % video_data(instance),
            "--env-file", str(video_env_file(instance)), "-e", "VIDEO_HOST=127.0.0.1",
            "-e", "VIDEO_PORT=8087", "-e", "VIDEO_THREADS=%s" % conf["MATRIX_VIDEO_THREADS"],
            "-e", "VIDEO_MAX_BYTES=%d" % max_bytes, "-e", "VIDEO_MAX_SECONDS=%d" % max_seconds]


def video_proxy_unit(conf):
    vault = ("Requires=%s\nAfter=%s\n" % (VAULT_UNIT, VAULT_UNIT)) if conf["MATRIX_VAULT"] == "on" else ""
    return """[Unit]
Description=Matrix video loopback ingress to the isolated container
Requires=docker.service
After=docker.service
PartOf=docker.service
{vault}
[Service]
ExecStart=/usr/bin/python3 -S -B {proxy} {port}
Restart=always
RestartSec=2
KillMode=control-group
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX AF_INET
# Namespace entry, then the change to an unprivileged user; nothing else.
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_SYS_PTRACE CAP_SETUID CAP_SETGID CAP_KILL

[Install]
WantedBy=multi-user.target docker.service
""".format(vault=vault, proxy=VIDEO_PROXY, port=conf["MATRIX_VIDEO_PORT"])


def build_video_image():
    if not (KIT / "ui-output.tgz").is_file() or kit_images(kit_info()):
        raise InstallError("video image can be built only from a source kit")
    problem = video_build_space_problem()
    if problem:
        raise InstallError(problem)
    run("docker", "build", "-f", str(SRC / "video_service" / "Dockerfile"), "-t",
        VIDEO_IMAGE + ":latest", str(SRC), capture=False)


def phase_video(conf):
    unit_path = UNIT_DIR / VIDEO_UNIT
    dropin = UNIT_DIR / (VIDEO_UNIT + ".d") / VAULT_DROPIN
    record = ROOT / "state" / "video-instance"
    if conf["MATRIX_VIDEO"] == "off":
        if unit_path.exists():
            run("systemctl", "disable", "--now", VIDEO_UNIT, check=False)
            unit_path.unlink(missing_ok=True)
            run("systemctl", "daemon-reload", check=False)
        VIDEO_PROXY.unlink(missing_ok=True)
        dropin.unlink(missing_ok=True)
        if run("docker", "container", "inspect", VIDEO_CONTAINER, check=False).returncode == 0:
            run("docker", "stop", "-t", "30", VIDEO_CONTAINER, check=False)
            run("docker", "rm", VIDEO_CONTAINER)
        old = record.read_text().strip() if record.is_file() else ""
        folders = {video_data(item) for item in all_instances(conf)
                   if video_data(item).is_dir() and not video_data(item).is_symlink()}
        if old == MAIN or (INSTANCE_ID.fullmatch(old) and old not in RESERVED_INSTANCE_IDS):
            folders.add(ROOT / "video" if old == MAIN else ROOT / "instances" / old / "video")
        for folder in sorted(folders):
            log("VIDEO_OFF data kept at %s; after confirming it is no longer needed: sudo rm -rf -- %s" %
                (folder, shlex.quote(str(folder))))
        if not folders:
            log("VIDEO_OFF no video data folder found")
        return
    problem = video_clamav_problem(conf)
    if problem:
        raise InstallError(problem)
    if KIT.resolve() != INSTALLED_KIT.resolve():
        raise InstallError("video requires the installed kit at /opt/vivesec-matrix-kit for rollback cleanup")
    info = kit_info()
    images = kit_images(info)
    if images:
        if info.get("video_image") is not True or VIDEO_IMAGE not in images:
            raise InstallError("MATRIX_VIDEO requires a release kit with KIT.json video_image=true")
        local = release_image(VIDEO_IMAGE, images[VIDEO_IMAGE])
        if not local:
            raise InstallError("the release video image is not loaded")
        run("docker", "tag", local, VIDEO_IMAGE + ":latest")
    else:
        build_video_image()
    instance = video_instance(conf)
    prepare_video_files(instance)
    proxy_source = SRC / "scripts" / "spark" / "video_proxy.py"
    if not proxy_source.is_file():
        raise InstallError("video proxy is missing from this kit")
    previous_proxy = VIDEO_PROXY.read_text(encoding="utf-8") if VIDEO_PROXY.is_file() else None
    write_file(VIDEO_PROXY, proxy_source.read_text(encoding="utf-8"), 0o755)
    previous_unit = unit_path.read_text(encoding="utf-8") if unit_path.is_file() else None
    previous_dropin = dropin.read_text(encoding="utf-8") if dropin.is_file() else None
    if conf["MATRIX_VAULT"] == "on":
        write_file(dropin, vault_dropin_text())
    else:
        dropin.unlink(missing_ok=True)
    parked = None
    old_exists = run("docker", "container", "inspect", VIDEO_CONTAINER, check=False).returncode == 0
    try:
        if old_exists:
            name = VIDEO_CONTAINER + "-prev-" + time.strftime("%Y%m%d-%H%M%S")
            run("docker", "rename", VIDEO_CONTAINER, name)
            parked = name
            run("docker", "stop", "-t", "30", parked)
        # Install the rollback watcher before creating a restartable container. A killed
        # installer must not leave a container without anything watching the installed kit.
        write_file(unit_path, video_proxy_unit(conf))
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", VIDEO_UNIT)
        run("systemctl", "restart", VIDEO_UNIT)
        run("docker", "run", "-d", "--name", VIDEO_CONTAINER, *video_args(conf), VIDEO_IMAGE + ":latest")
        wait_for(lambda: http_status("http://127.0.0.1:%d/health" % conf["MATRIX_VIDEO_PORT"], timeout=10)[0] == 200,
                 600, VIDEO_CONTAINER)
    except BaseException:
        removed = True
        if not old_exists or parked:
            run("docker", "stop", "-t", "30", VIDEO_CONTAINER, check=False)
            result = run("docker", "rm", VIDEO_CONTAINER, check=False)
            removed = result.returncode == 0 or run(
                "docker", "container", "inspect", VIDEO_CONTAINER, check=False).returncode != 0
        if parked and removed:
            run("docker", "rename", parked, VIDEO_CONTAINER, check=False)
            run("docker", "start", VIDEO_CONTAINER, check=False)
        elif parked:
            log("WARNING video rollback could not remove the new container; the previous container remains parked")
        if previous_proxy is None:
            VIDEO_PROXY.unlink(missing_ok=True)
        else:
            write_file(VIDEO_PROXY, previous_proxy, 0o755)
        if previous_unit is None:
            run("systemctl", "disable", "--now", VIDEO_UNIT, check=False)
            unit_path.unlink(missing_ok=True)
        else:
            write_file(unit_path, previous_unit)
        if previous_dropin is None:
            dropin.unlink(missing_ok=True)
        else:
            write_file(dropin, previous_dropin)
        run("systemctl", "daemon-reload", check=False)
        if previous_unit is not None:
            run("systemctl", "restart", VIDEO_UNIT, check=False)
        raise
    if parked:
        run("docker", "rm", parked, check=False)
    if record.is_file():
        old = record.read_text().strip()
        if old != instance["id"] and (old == MAIN or
                                     (INSTANCE_ID.fullmatch(old) and old not in RESERVED_INSTANCE_IDS)):
            folder = ROOT / "video" if old == MAIN else ROOT / "instances" / old / "video"
            log("VIDEO_MOVED old data kept at %s; delete manually when no longer needed" % folder)
    write_file(record, instance["id"] + "\n", 0o600)
    log("VIDEO_OK instance=%s loopback=127.0.0.1:%d data=%s" %
        (instance["id"], conf["MATRIX_VIDEO_PORT"], video_data(instance)))


AUTH_UID = (10001, 10001)
IDENTITY_AUDIENCE = "vivesec-aibox-adapter"
LINK_KEY = "link.key"
# The Matrix adapter's key for /auth/link/principal (its scheduled runs; AUTH_PRINCIPAL_APPS=main).
PRINCIPAL_KEY = "principal.key"
VIVEFLOW_KEY = "viveflow.key"
LOCAL_PREFIX = "/storage/local"
ENTITLEMENTS_MOUNT = "/run/aibox-entitlements"
RELAY_KEY_MOUNT = "/run/aibox-matrix/relay.key"


def relay_key():
    """The Matrix AI on the Office AI tile: the paired adapter relays /api/v1/ui/matrix/* to the
    gateway with this key (adapter/matrix_relay.py), only when the tunnel front trusts the same pairing."""
    return ROOT / "secrets" / "tunnel-relay.key"


def matrix_relay_on(conf, instance):
    return instance["integration"] == PAIRED and conf["MATRIX_TUNNEL_PKI"] == "paired"


def auth_app_env(conf):
    """The apps of the sign-in service: the Matrix (main) and every further instance, each its own app
    with its own members, roles and rooms. Only the paired one links ViVeSecBox users (the link key)."""
    paired = paired_instance(conf)
    viveflow = conf["MATRIX_SUPERAGENT"] == "on"
    return {"AUTH_VIVEFLOW_URL": superagent_url(conf) if viveflow else "",
            "AUTH_VIVEFLOW_KEY_FILE": "/data/auth/" + VIVEFLOW_KEY if viveflow else "",
            "AUTH_VIVEFLOW_PORT": str(conf["MATRIX_SUPERAGENT_TLS_PORT"] or 0),
            "AUTH_APPS": ",".join(instance["id"] for instance in all_instances(conf)),
            # Empty overrides what an older container had (auth_deploy.py keeps unset AUTH_* lines).
            "AUTH_PAIRED_APPS": paired["id"] if paired else "",
            "AUTH_LINK_KEY_FILE": "/data/auth/" + LINK_KEY if paired else "",
            # The tunnel front checks the paired ViVeSecBox: its users reach their drives in the
            # paired app through the Matrix app switcher too (Y2).
            "AUTH_TUNNEL_PAIRED_BOX": "on" if paired and matrix_relay_on(conf, paired) else "off",
            # The Matrix's scheduled runs ask its accounts' state and rooms without a session.
            "AUTH_PRINCIPAL_APPS": MAIN,
            "AUTH_PRINCIPAL_KEY_FILE": "/data/auth/" + PRINCIPAL_KEY}


def phase_auth(conf):
    auth_dir = ROOT / "auth"
    auth_dir.mkdir(exist_ok=True)
    os.chown(auth_dir, *AUTH_UID)
    os.chmod(auth_dir, 0o700)
    # Created before the service starts, so the tunnel sign-in is on from the first start.
    ensure_key(auth_dir / "tunnel.key", AUTH_UID)
    apps = auth_app_env(conf)
    if apps["AUTH_LINK_KEY_FILE"]:
        ensure_key(auth_dir / LINK_KEY, AUTH_UID)
    ensure_key(auth_dir / PRINCIPAL_KEY, AUTH_UID)
    if conf["MATRIX_SUPERAGENT"] == "on":
        # The sign-in service writes ViveFlow's accounts and opens its sessions (auth_service/viveflow.py).
        (ROOT / "secrets").mkdir(mode=0o700, exist_ok=True)
        source = ROOT / "secrets" / "superagent-integration.key"
        ensure_key(source)
        write_file(auth_dir / VIVEFLOW_KEY, source.read_text(encoding="ascii"), 0o600, AUTH_UID)
    else:
        (auth_dir / VIVEFLOW_KEY).unlink(missing_ok=True)
    env = dict(os.environ, AIBOX_AUTH_DIR=str(auth_dir), AIBOX_AUTH_PORT=str(conf["MATRIX_AUTH_PORT"]),
               AUTH_TUNNEL_KEY_FILE="/data/auth/tunnel.key", **apps,
               # A ViVeSecBox user's first visit creates its own analyst in the default rooms.
               AUTH_TUNNEL_AUTOCREATE=conf["MATRIX_TUNNEL_AUTOCREATE"],
               AUTH_TUNNEL_DEFAULT_DRIVES=conf["MATRIX_TUNNEL_DEFAULT_DRIVES"],
               # The ViVeSecBox owner (VVS-Permissions: owner) is the administrator.
               AUTH_TUNNEL_OWNER_ADMIN=conf["MATRIX_TUNNEL_OWNER_ADMIN"])
    if "vivesec-auth" in kit_images(kit_info()):
        env["AIBOX_AUTH_IMAGE"] = "vivesec-auth:latest"
    run(sys.executable, str(SRC / "scripts/jetson/standalone/auth_deploy.py"), "deploy", str(SRC),
        env=env, capture=False)
    forget_old_probe()
    log("AUTH_OK")


AUTH_MANAGE = ("docker", "exec", "vivesec-auth", "python", "/app/auth_service/manage.py")
INSTALL_PROBE = "matrix install probe"
# Until 26.10.1.5 the verify phase used this valid VVS-User; with autocreate on it
# got a user of its own (vvs-<10 hex of its sha256>), which an administrator may
# even have given rooms, so that every later verify failed.
OLD_PROBE = "matrix-install-probe"


def forget_old_probe():
    shown = run(*AUTH_MANAGE, "tunnel-map", "show", check=False)
    try:
        users = json.loads(shown.stdout or "{}").get("users") or {}
    except ValueError:
        return
    name = users.get(OLD_PROBE)
    if not name:
        return
    run(*AUTH_MANAGE, "tunnel-map", "remove", OLD_PROBE)
    if name == "vvs-" + hashlib.sha256(OLD_PROBE.encode("utf-8")).hexdigest()[:10]:
        run(*AUTH_MANAGE, "delete-user", name, check=False)
    log("removed the user %s of the old install probe" % name)


def is_workspace(instance):
    """As the adapter reads ADAPTER_APP_MODE: unset or empty is workspace."""
    return (instance["adapter_extra"].get("ADAPTER_APP_MODE") or "").strip().lower() in ("", "workspace")


_ZONE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}$")
ZONEINFO = Path("/usr/share/zoneinfo")


def zone_known(name, zoneinfo=None):
    """Is `name` an IANA zone name this machine knows? Where there is no zone database (a build
    machine) only the form is checked; the Spark checks it against /usr/share/zoneinfo."""
    zoneinfo = zoneinfo or ZONEINFO
    if len(name) > 64 or not _ZONE_NAME.match(name):
        return False
    return not zoneinfo.is_dir() or (zoneinfo / name).is_file()


def box_timezone(conf, etc=Path("/etc")):
    """The zone the containers (TZ) and the host run in: MATRIX_TIMEZONE, else the host's own."""
    return conf.get("MATRIX_TIMEZONE") or host_timezone(etc)


UTC_ZONES = frozenset(("UTC", "Etc/UTC", "UCT", "Etc/UCT", "Zulu", "Etc/Zulu", "Universal", "Etc/Universal"))


def timezone_warnings(conf, instances, host=None, container_zone=None):
    """What the verify phase says about the box's time zone (never a failure: a box may be
    meant for UTC). `host`: the host's zone (None: not known); `container_zone(instance)`: the TZ of
    the instance's adapter container (None: unset)."""
    asked = conf.get("MATRIX_TIMEZONE")
    warnings = []
    if asked and host and host != asked:
        warnings.append("the host runs in %s but MATRIX_TIMEZONE=%s (rerun the core phase)" % (host, asked))
    shown = host or asked
    if shown in UTC_ZONES and not asked:
        warnings.append("the box runs in UTC: schedules, case numbers and document stamps follow UTC, not "
                        "the customer's clock; set MATRIX_TIMEZONE=<Area/City> in matrix.conf and rerun "
                        "--only core")
    for instance in instances:
        zone = container_zone(instance) if container_zone else None
        if host and (zone or "UTC") != host and not ({zone or "UTC", host} <= UTC_ZONES):
            warnings.append("%s runs in %s but the host in %s (rerun --only core)"
                            % (container_name(instance, "adapter"), zone or "UTC", host))
    return warnings


def phase_timezone(conf):
    """MATRIX_TIMEZONE on the host as well, so a shell on the box and the containers read the
    same clock. Empty: the host is left as it is."""
    zone = conf.get("MATRIX_TIMEZONE")
    if not zone or host_timezone() == zone:
        return
    run("timedatectl", "set-timezone", zone)
    log("TIMEZONE_SET host %s" % zone)


def host_timezone(etc=Path("/etc")):
    """The host's IANA time zone ('Europe/Budapest'), or None. A container runs in UTC without
    TZ, and the adapter names the files it saves by its local time (a result saved at 00:16 must
    not say 23:16 of the day before). /etc/localtime first: timedatectl set-timezone moves that link but
    leaves an old /etc/timezone behind."""
    names = []
    target = os.path.realpath(str(etc / "localtime")).replace(os.sep, "/")
    if "/zoneinfo/" in target:
        name = target.split("/zoneinfo/", 1)[1]
        names.append(name.split("/", 1)[1] if name.startswith(("posix/", "right/")) else name)
    try:
        names.append((etc / "timezone").read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        pass
    for name in names:
        if len(name) <= 64 and _ZONE_NAME.match(name):
            return name
    return None


def adapter_args(conf, rag_key, instance=None):
    instance = instance or main_instance(conf)
    data = instance_root(instance) / "adapter"
    auth = ROOT / "auth"
    profile = gen_model_profile(conf["MATRIX_GEN_MODEL"])
    env = {
        "ADAPTER_HOST": "127.0.0.1", "ADAPTER_PORT": str(instance["MATRIX_ADAPTER_PORT"]),
        "ADAPTER_TLS": "off", "ADAPTER_DISCOVERY": "off", "ADAPTER_STORAGE_MODE": "off",
        "ADAPTER_INTEGRATION": instance["integration"], "ADAPTER_IDENTITY_MODE": "require",
        "ADAPTER_DIRECTORY": "token", "ADAPTER_IDENTITY_ALGORITHMS": "HS256",
        "ADAPTER_IDENTITY_HS256_SECRET_FILE": "/run/aibox-auth/identity-hs256.key",
        "ADAPTER_IDENTITY_ISSUER": "vivesec-aibox-auth", "ADAPTER_IDENTITY_AUDIENCE": IDENTITY_AUDIENCE,
        "ADAPTER_TENANT_ID": "default", "ADAPTER_DRIVE_PREFIX": "/storage/drives",
        "ADAPTER_META_PATH": "/data/meta.json", "ADAPTER_LIFECYCLE_PATH": "/data/lifecycle.json",
        "ADAPTER_PKI_DIR": "/data/pki", "ADAPTER_FILES_DIR": "/data/generated",
        "ADAPTER_SESSION_DIR": "/data/sessions", "ADAPTER_JOBS_DIR": "/data/jobs",
        "ADAPTER_FEEDBACK_DIR": "/data/feedback", "ADAPTER_STORE_DIR": "/data/files",
        "ADAPTER_TEMPLATES_DIR": "/data/templates", "ADAPTER_ACL_RULES": "/data/acl-rules.json",
        "ADAPTER_QUERY_LOG_DIR": "/data/querylog", "ADAPTER_UPDATES_DIR": "/data/updates",
        "ADAPTER_POWER_DIR": "/data/power",
        "ADAPTER_CLAMD": "127.0.0.1:%d" % conf["MATRIX_CLAMAV_PORT"],
        "ADAPTER_CHAT_POLICY": "locked_hybrid", "ADAPTER_GEN_MODEL": conf["MATRIX_GEN_MODEL"],
        "ADAPTER_GENERATE": "auto", "ADAPTER_THINK": profile["think"],
        "ADAPTER_NUM_PREDICT": profile["num_predict"], "ADAPTER_PROMPT_PROFILE": profile["prompt_profile"],
        # The shared Ollama keeps one context size loaded; asking for another reloads the model.
        "ADAPTER_NUM_CTX": conf["MATRIX_NUM_CTX"], "ADAPTER_ANALYZE_NUM_CTX": conf["MATRIX_NUM_CTX"],
        "ADAPTER_ANALYZE_MAX_CONTEXT_TOKENS": "60000", "ADAPTER_ANALYZE_MAX_CHARS": "100000",
        "RAG_URL": "http://127.0.0.1:%d" % instance["MATRIX_RAG_PORT"], "RAG_API_KEY": rag_key,
        # Every model call goes through the machine's GPU gate (P5); there is no direct way to the Ollama.
        "OLLAMA_URL": gate_url(conf),
        # One company profile for every instance; editable on each one's administration page.
        "ADAPTER_COMPANY_DIR": COMPANY_MOUNT,
    }
    if conf["MATRIX_DECK_RENDER"] == "on":
        # The slide pictures of the decks it writes: previews and the visual check (empty: off).
        env["ADAPTER_DECK_RENDER_URL"] = deck_render_url(conf)
    if profile["think_level"]:
        env["ADAPTER_THINK_LEVEL"] = profile["think_level"]
    if profile["chat_top_k"]:
        env["ADAPTER_CHAT_TOP_K"] = profile["chat_top_k"]
    if profile["max_context_tokens"]:
        env["ADAPTER_MAX_CONTEXT_TOKENS"] = profile["max_context_tokens"]
    if profile["spellcheck"]:
        env["ADAPTER_SPELLCHECK"] = profile["spellcheck"]
    zone = box_timezone(conf)
    if zone:
        # Schedules, work calendar, case numbers and document stamps run in the box's zone.
        env["TZ"] = zone
    if instance["id"] != MAIN:
        # Its own update folder in its own data folder (/data/updates); the updater watches every
        # instance's and one release updates them all (phase_updater).
        # Its own app of the sign-in service: a token of the Matrix (or of another instance) is not valid here.
        env.update({"ADAPTER_IDENTITY_AUDIENCE": "%s-%s" % (IDENTITY_AUDIENCE, instance["id"]),
                    "ADAPTER_IDENTITY_APP": instance["id"]})
    mounts = ["-v", "%s:/data" % data,
              "-v", "%s:%s" % (ROOT / COMPANY_DIR_NAME, COMPANY_MOUNT),
              "-v", "%s/identity-hs256.key:/run/aibox-auth/identity-hs256.key:ro" % auth]
    if conf["MATRIX_VIDEO"] == instance["id"]:
        key = video_key(instance)
        if key.is_symlink() or not key.is_file():
            raise InstallError("video key is missing: run the video phase first")
        max_bytes, max_seconds = video_limits(conf)
        env.update({"ADAPTER_VIDEO": "on", "ADAPTER_VIDEO_URL": "http://127.0.0.1:%d" % conf["MATRIX_VIDEO_PORT"],
                    "ADAPTER_VIDEO_KEY_FILE": "/run/aibox-video/video.key", "ADAPTER_VIDEO_DIR": "/data/videos",
                    "ADAPTER_VIDEO_MAX_BYTES": str(max_bytes), "ADAPTER_VIDEO_MAX_SECONDS": str(max_seconds)})
        mounts += ["-v", "%s:/run/aibox-video/video.key:ro" % key]
    if instance["integration"] == PAIRED:
        # Two channels (P3). The ViVeSecBox pairs over plain HTTP (init/*), then calls, syncs and serves
        # files over mutual TLS and vouches for its users in VVS-* headers (IDENTITY_MODE off there).
        # The box's own web front reaches it over loopback with a sign-in token only (the adapter forces
        # ADAPTER_WEB_IDENTITY_MODE=require): local accounts, their rooms under ADAPTER_LOCAL_PREFIX and,
        # once linked, the drives ADAPTER_ENTITLEMENTS gives their ViVeSecBox user.
        del env["ADAPTER_DIRECTORY"]
        env.update({"ADAPTER_HOST": "0.0.0.0", "ADAPTER_TLS": "on", "ADAPTER_TLS_PORT": str(instance["MATRIX_TLS_PORT"]),
                    "ADAPTER_HTTP_SCOPE": "pairing", "ADAPTER_DISCOVERY": instance["discovery"],
                    "ADAPTER_IDENTITY_MODE": "off",
                    "ADAPTER_AUTH_URL": "http://127.0.0.1:%d" % conf["MATRIX_AUTH_PORT"],
                    "ADAPTER_LINK_KEY_FILE": "/run/aibox-auth/" + LINK_KEY,
                    "ADAPTER_LOCAL_PREFIX": LOCAL_PREFIX,
                    "ADAPTER_ENTITLEMENTS": "%s/entitlements.json" % ENTITLEMENTS_MOUNT})
        # The folder, not the file: root replaces the file atomically and the adapter sees the new one.
        mounts += ["-v", "%s/%s:/run/aibox-auth/%s:ro" % (auth, LINK_KEY, LINK_KEY),
                   "-v", "%s:%s:ro" % (entitlements_dir(instance), ENTITLEMENTS_MOUNT)]
        # The tile (P8): the UI version the ViVeSecBox loads, and the bundle its Office AI bootloader
        # fetches over mutual TLS (/api/v1/ui/app/*). No bundle in the kit: no folder, 404.
        env["ADAPTER_UI_VERSION"] = instance["ui_version"]
        env["ADAPTER_UI_APP_DIR"] = ""
        if (OPT / OFFICE_APP / "manifest.json").is_file():
            env["ADAPTER_UI_APP_DIR"] = UI_APP_MOUNT
            mounts += ["-v", "%s:%s:ro" % (OPT / OFFICE_APP, UI_APP_MOUNT)]
        if matrix_relay_on(conf, instance):
            # The tile's app switcher (P4): the Matrix AI through this adapter, as through the tunnel front.
            env.update({"ADAPTER_MATRIX_RELAY_URL": "http://127.0.0.1:%d" % conf["MATRIX_GATEWAY_PORT"],
                        "ADAPTER_MATRIX_RELAY_KEY_FILE": RELAY_KEY_MOUNT})
            mounts += ["-v", "%s:%s:ro" % (relay_key(), RELAY_KEY_MOUNT)]
    if instance["id"] != MAIN and is_workspace(instance):
        # The Office AI (a further instance in workspace mode) runs its office agent (E30); an explicit
        # ADAPTER_OFFICE_AGENT=off in its configuration still turns it off. The Matrix is never touched.
        env["ADAPTER_OFFICE_AGENT"] = "on"
    if instance["id"] == MAIN:
        # The rooms new tunnel users start in exist from the first start (created once).
        env["ADAPTER_DEFAULT_ROOMS"] = conf["MATRIX_TUNNEL_DEFAULT_DRIVES"]
        if (auth / PRINCIPAL_KEY).is_file():
            # Scheduled runs: the account's state and rooms at every run (/auth/link/principal with the
            # principal key only). Without the key (an older sign-in service) the Matrix does not schedule.
            env.update({"ADAPTER_AUTH_URL": "http://127.0.0.1:%d" % conf["MATRIX_AUTH_PORT"],
                        "ADAPTER_LINK_KEY_FILE": "/run/aibox-auth/" + PRINCIPAL_KEY})
            mounts += ["-v", "%s/%s:/run/aibox-auth/%s:ro" % (auth, PRINCIPAL_KEY, PRINCIPAL_KEY)]
    # P9: the heavy workers, and the graph broker's slots like the machine's GPU gate (which still bounds all).
    env.update({"ADAPTER_HEAVY_WORKERS": str(conf["MATRIX_HEAVY_WORKERS"]),
                "ADAPTER_GPU_SLOTS": str(conf["MATRIX_GPU_GATE_SLOTS"]),
                "ADAPTER_GPU_MAX_BACKGROUND": str(conf["MATRIX_GPU_GATE_MAX_BACKGROUND"])})
    env.update(instance["adapter_extra"])
    if conf.get("MODEL_SERVER") == "vllm":
        env["ADAPTER_LLM_API"] = "openai"
        env.setdefault("ADAPTER_TASK_EXCLUSIVE", "off")
    if instance["graph"] == "on":
        if not (GRAPH_SECRETS / "graph_api_key").is_file():
            raise InstallError("MATRIX_GRAPH=on but the graph phase has not run yet (--only graph)")
        env.update({"GRAPH_URL": "http://127.0.0.1:%d" % conf["MATRIX_GRAPH_PORT"],
                    "GRAPH_API_KEY": (GRAPH_SECRETS / "graph_api_key").read_text().strip(),
                    "ADAPTER_GPU_BROKER_PORT": str(conf["MATRIX_BROKER_PORT"]),
                    "ADAPTER_GRAPH_ADMINS": conf["MATRIX_GRAPH_ADMINS"]})
    args = list(mounts)
    for key, value in sorted(env.items()):
        args += ["-e", "%s=%s" % (key, value)]
    return args


def rag_args(conf, rag_key, instance=None):
    instance = instance or main_instance(conf)
    env = {"RAG_HOST": "127.0.0.1", "RAG_PORT": str(instance["MATRIX_RAG_PORT"]), "RAG_STORE_BACKEND": "sqlite",
           "RAG_INDEX_PATH": "/data/rag/index.db", "RAG_DEFAULT_TENANT": "default", "RAG_API_KEY": rag_key,
           "OLLAMA_URL": conf["MATRIX_OLLAMA_URL"], "VIVESEC_BACKEND": "ollama",
           "VIVESEC_EMBED_MODEL": conf["MATRIX_EMBED_MODEL"]}
    if conf.get("MODEL_SERVER") == "vllm":
        env["OLLAMA_URL"] = "http://127.0.0.1:%d" % conf["MATRIX_EMBED_PORT"]
        env["VIVESEC_EMBED_API"] = "openai"
    args = ["-v", "%s:/data/rag" % (instance_root(instance) / "rag")]
    for key, value in sorted(env.items()):
        args += ["-e", "%s=%s" % (key, value)]
    return args


def ui_args(conf, instance=None):
    instance = instance or main_instance(conf)
    env = {"PORT": str(instance["MATRIX_UI_PORT"]), "HOST": "127.0.0.1", "NITRO_HOST": "127.0.0.1",
           "ADAPTER_URL": "http://127.0.0.1:%d" % instance["MATRIX_ADAPTER_PORT"],
           "ADAPTER_INTEGRATION": instance["integration"],
           "AUTH_URL": "http://127.0.0.1:%d" % conf["MATRIX_AUTH_PORT"],
           "AUTH_SERVICE_KEY_FILE": "/run/aibox-auth/service.key"}
    if instance["id"] != MAIN:
        env["AUTH_APP"] = instance["id"]
    if conf["MATRIX_APP_LABELS"]:
        env["MATRIX_APP_LABELS"] = conf["MATRIX_APP_LABELS"]
    if instance["integration"] == PAIRED:
        # The paired instance's own web UI signs its local accounts in (the embedded one is the ViVeSecBox's).
        env["AUTH_GATE"] = "on"
    args = ["-v", "%s/service.key:/run/aibox-auth/service.key:ro" % (ROOT / "auth")]
    for key, value in sorted(env.items()):
        args += ["-e", "%s=%s" % (key, value)]
    return args


def replace_container(name, image, args, ready_url, wait=120, network="host", restart="unless-stopped",
                      command=(), fail_fast=False):
    """Start `name` anew; the running one is parked and comes back if the new one fails."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    parked = None
    if run("docker", "container", "inspect", name, check=False).returncode == 0:
        parked = "%s-prev-%s" % (name, stamp)
        run("docker", "rename", name, parked)
        run("docker", "stop", "-t", "30", parked, check=False)
    try:
        run("docker", "run", "-d", "--name", name, "--network", network, "--restart", restart,
            *args, image, *command)
        def ready():
            if fail_fast:
                state = run("docker", "inspect", "-f", "{{.State.Running}} {{.RestartCount}}", name, check=False)
                fields = state.stdout.strip().split()
                if state.returncode or fields != ["true", "0"]:
                    raise InstallError("%s stopped or restarted while starting" % name)
            return http_status(ready_url)[0] == 200
        wait_for(ready, wait, name)
    except BaseException:
        logs = run("docker", "logs", "--tail", "30", name, check=False)
        run("docker", "rm", "-f", name, check=False)
        if parked:
            run("docker", "rename", parked, name)
            run("docker", "start", name, check=False)
            log("ROLLED_BACK %s" % name)
        raise InstallError("%s did not start:\n%s" % (name, (logs.stdout + logs.stderr)[-2000:]))
    if parked:
        run("docker", "rm", parked, check=False)


def build_graph_image():
    """Build vivesec-graph from the kit and run its tests inside the image (a kit without images)."""
    label = kit_info().get("label", "kit")
    image = "vivesec-graph:" + re.sub(r"[^A-Za-z0-9_.-]", "_", label)
    run("docker", "build", "-q", "-f", str(SRC / "graph_service" / "Dockerfile"), "-t", image, str(SRC))
    tests = run("docker", "run", "--rm", "--network", "none", "-e", "VIVESEC_BACKEND=fallback",
                "--entrypoint", "sh", image, "-c",
                'cd /app/graph_service && python -m unittest discover -p "*_test.py" 2>&1', check=False)
    if tests.returncode:
        raise InstallError("graph tests failed in %s; nothing changed:\n%s" % (image, tests.stdout[-2000:]))
    log("GRAPH_TESTS_OK " + (tests.stdout.strip().splitlines() or [""])[-1])
    run("docker", "tag", image, "vivesec-graph:latest")
    return image


def tcp_open(host, port, timeout=3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def neo4j_problems(info, port, data_dir):
    """Why a kept vivesec-neo4j container (`docker container inspect` output)
    is not the one this installer creates: bolt on 127.0.0.1:<port>, data bound."""
    problems = []
    bindings = (info.get("HostConfig") or {}).get("PortBindings") or {}
    if not any(b.get("HostIp") == "127.0.0.1" and b.get("HostPort") == str(port)
               for b in bindings.get("7687/tcp") or []):
        problems.append("bolt (7687) is not published on 127.0.0.1:%d" % port)
    if not any(m.get("Destination") == "/data" and m.get("Source") == str(data_dir)
               for m in info.get("Mounts") or []):
        problems.append("%s is not mounted on /data" % data_dir)
    return problems


def phase_graph(conf):
    if conf["MATRIX_GRAPH"] == "off":
        log("GRAPH_SKIPPED (MATRIX_GRAPH=off)")
        return
    GRAPH_SECRETS.mkdir(parents=True, exist_ok=True)
    os.chmod(GRAPH_SECRETS, 0o700)
    for name, size in (("neo4j_password", 24), ("graph_api_key", 24), ("person_key_salt", 32)):
        path = GRAPH_SECRETS / name
        if not path.is_file() or not path.read_text().strip():
            # The person-key salt must stay with the graph data: a new one no
            # longer matches the stored keys of structured records.
            write_file(path, secrets.token_hex(size) + "\n", 0o644)
        # Readable inside the containers (other users); the 0700 directory keeps them private.
        os.chmod(path, 0o644)
    password = (GRAPH_SECRETS / "neo4j_password").read_text().strip()
    write_file(GRAPH_SECRETS / "neo4j_auth", "neo4j/%s" % password, 0o644)
    data = ROOT / "neo4j"
    for sub in ("data", "logs"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    (ROOT / "graph").mkdir(exist_ok=True)

    images = kit_images(kit_info())
    neo4j_image = "vivesec-neo4j:latest" if "vivesec-neo4j" in images else conf["MATRIX_NEO4J_IMAGE"]
    kept = run("docker", "container", "inspect", "vivesec-neo4j", check=False)
    if kept.returncode == 0:
        info = json.loads(kept.stdout)[0]
        problems = neo4j_problems(info, conf["MATRIX_NEO4J_PORT"], data / "data")
        if problems:
            # It may hold graph data, so it is never replaced automatically.
            raise InstallError("the existing vivesec-neo4j container is not the Matrix's Neo4j: %s.\n"
                               "Check it (docker container inspect vivesec-neo4j); if it holds no graph "
                               "data, remove it (docker rm -f vivesec-neo4j) and run the graph phase again."
                               % "; ".join(problems))
        run("docker", "start", "vivesec-neo4j")
        log("NEO4J kept (%s)" % info["Config"].get("Image"))
    else:
        if "vivesec-neo4j" not in images:
            run("docker", "pull", "-q", neo4j_image)
        run("docker", "run", "-d", "--name", "vivesec-neo4j", "--restart", "unless-stopped",
            "-p", "127.0.0.1:%d:7687" % conf["MATRIX_NEO4J_PORT"],
            "-v", "%s:/data" % (data / "data"), "-v", "%s:/logs" % (data / "logs"),
            "-v", "%s:/run/secrets/neo4j_auth:ro" % (GRAPH_SECRETS / "neo4j_auth"),
            "-e", "NEO4J_AUTH_FILE=/run/secrets/neo4j_auth",
            "-e", "NEO4J_server_memory_heap_initial__size=2g", "-e", "NEO4J_server_memory_heap_max__size=2g",
            "-e", "NEO4J_server_memory_pagecache_size=1g", neo4j_image)
    def neo4j_started():
        logs = run("docker", "logs", "vivesec-neo4j", check=False)
        return "Started." in logs.stdout + logs.stderr

    wait_for(neo4j_started, 180, "vivesec-neo4j")
    wait_for(lambda: tcp_open("127.0.0.1", conf["MATRIX_NEO4J_PORT"]), 60,
             "the Neo4j bolt port 127.0.0.1:%d" % conf["MATRIX_NEO4J_PORT"])

    if "vivesec-graph" in images:
        # Built and tested when the release was packed; the images phase tagged it.
        image = "vivesec-graph:latest"
    else:
        image = build_graph_image()
    env = {"GRAPH_HOST": "127.0.0.1", "GRAPH_PORT": str(conf["MATRIX_GRAPH_PORT"]),
           "GRAPH_API_KEY": (GRAPH_SECRETS / "graph_api_key").read_text().strip(),
           "GRAPH_STORE": "neo4j", "GRAPH_NEO4J_URI": "bolt://127.0.0.1:%d" % conf["MATRIX_NEO4J_PORT"],
           "GRAPH_NEO4J_PASSWORD_FILE": "/run/secrets/neo4j_password",
           "GRAPH_PERSON_KEY_SALT_FILE": "/run/secrets/person_key_salt",
           "GRAPH_PROFILE_PATH": "/data/graph/profile.json", "GRAPH_REVIEW_PATH": "/data/graph/review.jsonl",
           "GRAPH_INGEST": "on", "GRAPH_LLM_URL": "http://127.0.0.1:%d" % conf["MATRIX_BROKER_PORT"],
           "GRAPH_LLM_MODEL": conf["MATRIX_GEN_MODEL"], "GRAPH_LLM_NUM_CTX": conf["MATRIX_NUM_CTX"]}
    if conf.get("MODEL_SERVER") == "vllm":
        env["GRAPH_LLM_API"] = "openai"
    level = gen_model_profile(conf["MATRIX_GEN_MODEL"])["think_level"]
    if level:
        env["GRAPH_LLM_THINK_LEVEL"] = level
    if conf["MATRIX_GRAPH_PROFILE"]:
        env["GRAPH_PROFILE"] = conf["MATRIX_GRAPH_PROFILE"]
    args = ["-v", "%s:/data/graph" % (ROOT / "graph"),
            "-v", "%s:/run/secrets/neo4j_password:ro" % (GRAPH_SECRETS / "neo4j_password"),
            "-v", "%s:/run/secrets/person_key_salt:ro" % (GRAPH_SECRETS / "person_key_salt")]
    for key, value in sorted(env.items()):
        args += ["-e", "%s=%s" % (key, value)]
    replace_container("vivesec-graph", "vivesec-graph:latest", args,
                      "http://127.0.0.1:%d/health" % conf["MATRIX_GRAPH_PORT"], conf["MATRIX_GRAPH_START_WAIT"])
    log("GRAPH_OK %s graph=:%d neo4j=127.0.0.1:%d profile=%s" % (image, conf["MATRIX_GRAPH_PORT"],
                                                               conf["MATRIX_NEO4J_PORT"],
                                                               conf["MATRIX_GRAPH_PROFILE"] or "default"))


def entitlements_dir(instance):
    """The paired instance's ADAPTER_ENTITLEMENTS folder ({"<VVS user>": ["/storage/drives/<drive>/"]}),
    kept by root: which ViVeSecBox drives a linked local account reaches on the web channel."""
    return instance_root(instance) / "entitlements"


def seed_entitlements(instance):
    folder = entitlements_dir(instance)
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    path = folder / "entitlements.json"
    if path.is_symlink() or not path.is_file():
        # Nothing granted until an administrator fills it in.
        write_file(path, "{}\n", 0o600)


def auth_apps_running():
    """AUTH_APPS of the running sign-in service, None when it cannot be read."""
    result = run("docker", "container", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}",
                 "vivesec-auth", check=False)
    if result.returncode:
        return None
    for line in result.stdout.splitlines():
        if line.startswith("AUTH_APPS="):
            return [item for item in re.split(r"[\s,]+", line[len("AUTH_APPS="):]) if item]
    return []


def container_env(name, key):
    """The value of `key` in the environment of container `name`, None when unset or unreadable."""
    result = run("docker", "container", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}",
                 name, check=False)
    if result.returncode:
        return None
    for line in result.stdout.splitlines():
        if line.startswith(key + "="):
            return line[len(key) + 1:]
    return None


def gate_slots_running(conf):
    """The slots the running GPU gate reports on /health, None when it does not tell."""
    status, body = http_status(gate_url(conf) + "/health")
    try:
        return int(json.loads(body)["slots"]) if status == 200 else None
    except (ValueError, KeyError, TypeError):
        return None


def phase_core(conf):
    if http_status(gate_url(conf) + "/health")[0] != 200:
        raise InstallError("the GPU gate does not answer on %s: install it first (--only gate)" % gate_url(conf))
    # docker -v makes a missing source a folder, which would break the sign-in service's data.
    needed = ["identity-hs256.key", "service.key"] + ([LINK_KEY] if paired_instance(conf) else [])
    for name in needed:
        path = ROOT / "auth" / name
        if path.is_symlink() or not path.is_file():
            raise InstallError("%s is missing: install the sign-in service first (--only auth)" % path)
    extra = [instance["id"] for instance in selected_instances(conf) if instance["id"] != MAIN]
    if extra:
        # An instance the sign-in service does not know would refuse every local account.
        apps = auth_apps_running()
        missing = [name for name in extra if apps is not None and name not in apps]
        if apps is None or missing:
            raise InstallError("the sign-in service does not serve %s yet: run the auth phase first (--only auth)"
                               % ", ".join(missing or extra))
    prepare_company(conf)
    phase_timezone(conf)
    for instance in selected_instances(conf):
        root = instance_root(instance)
        if not (root / "secrets" / "rag-api-key").is_file():
            raise InstallError("%s has no RAG key yet: run the dirs phase first" % root)
        rag_key = (root / "secrets" / "rag-api-key").read_text().strip()
        (root / "rag").mkdir(exist_ok=True)
        # As auth_deploy.py seeds it: an empty rule set the admin page can edit.
        rules = root / "adapter" / "acl-rules.json"
        # The adapter writes this folder; a link here is replaced, not written through.
        if rules.is_symlink() or not rules.exists():
            write_file(rules, "{}\n", 0o600)
        if instance["integration"] == PAIRED:
            seed_entitlements(instance)
            install_office_app(instance)
        if matrix_relay_on(conf, instance):
            # docker -v would make a missing key a folder.
            ensure_key(relay_key())
        replace_container(container_name(instance, "rag"), "vivesec-rag:latest", rag_args(conf, rag_key, instance),
                          "http://127.0.0.1:%d/health" % instance["MATRIX_RAG_PORT"])
        replace_container(container_name(instance, "adapter"), "vivesec-adapter:latest",
                          adapter_args(conf, rag_key, instance),
                          "http://127.0.0.1:%d/api/v1/version" % instance["MATRIX_ADAPTER_PORT"])
        replace_container(container_name(instance, "ui"), "vivesec-ui:latest", ui_args(conf, instance),
                          "http://127.0.0.1:%d/login" % instance["MATRIX_UI_PORT"])
        paired = ""
        if instance["integration"] == PAIRED:
            paired = " paired: pairing http=0.0.0.0:%d mtls=0.0.0.0:%d discovery=%s" % (
                instance["MATRIX_ADAPTER_PORT"], instance["MATRIX_TLS_PORT"], instance["discovery"])
        log("CORE_OK %srag=:%d adapter=:%d ui=127.0.0.1:%d%s" % (
            "" if instance["id"] == MAIN else "instance %s " % instance["id"], instance["MATRIX_RAG_PORT"],
            instance["MATRIX_ADAPTER_PORT"], instance["MATRIX_UI_PORT"], paired))
    if (UNIT_DIR / TIMEZONE_PATH).is_file():
        # MATRIX_TIMEZONE may have changed by hand: the pages show the zone the containers now run in.
        publish_timezone()


def prepare_company(conf):
    """The company profile the instances share (R-K7), before their adapters start: ROOT/company,
    root-only. Each instance's own profile (templates/company in its adapter data) is taken in by
    the kit's adapter/company_migrate.py, the first instance's first: into an empty folder as it is,
    the others added (a fact in effect that differs from one already in effect comes as a draft).
    Every instance is taken, also on an --instance run, so the Matrix's stays the leading one.
    A profile already taken with the same content is skipped (a rerun or --resume changes nothing);
    the own folders are left as they are, so the previous release still finds them."""
    shared = ROOT / COMPANY_DIR_NAME
    if shared.is_symlink() or (shared.exists() and not shared.is_dir()):
        raise InstallError("%s is not a folder: the company profile cannot be kept there" % shared)
    shared.mkdir(mode=0o700, exist_ok=True)
    os.chmod(shared, 0o700)
    sources = []
    for instance in all_instances(conf):
        own = instance_root(instance) / "adapter" / "templates" / "company"
        if (own / "profile.json").is_file():
            sources.append("%s=%s" % (instance["id"], own))
    if not sources:
        return
    result = run(sys.executable, "-B", str(COMPANY_TOOL), str(shared), *sources, check=False)
    if result.returncode not in (0, 1):
        raise InstallError("taking the company profiles into %s failed (%d)\n%s"
                           % (shared, result.returncode, (result.stderr or result.stdout or "")[-2500:]))
    for line in result.stdout.splitlines():
        log("COMPANY_PROFILE " + line)
    if result.returncode:
        # Not fatal: that profile was not in use either (unreadable); its folder is kept for a fix and a rerun.
        log("COMPANY_PROFILE_WARN a profile could not be read; it stays where it was")


# ---------------------------------------------------------------- gpu gate

GATE_UNIT = "vivesec-matrix-gpu-gate.service"


def gate_url(conf):
    return "http://127.0.0.1:%d" % conf["MATRIX_GPU_GATE_PORT"]


def gate_unit(conf):
    """The machine's GPU gate: loopback only; nothing goes around it."""
    upstream = ("http://127.0.0.1:%d" % conf["MATRIX_LLM_PORT"]
                if conf.get("MODEL_SERVER") == "vllm" else conf["MATRIX_OLLAMA_URL"])
    unit = """[Unit]
Description=Matrix AI GPU gate (model calls by class: chat, then task, then background)
After=network-online.target

[Service]
DynamicUser=yes
Environment=MATRIX_GPU_GATE_PORT={port} MATRIX_GPU_GATE_UPSTREAM={upstream}
Environment=MATRIX_GPU_GATE_GRACE={grace} MATRIX_GPU_GATE_MAX_WAIT={max_wait}
Environment=MATRIX_GPU_GATE_SLOTS={slots} MATRIX_GPU_GATE_MAX_TASK={max_task} MATRIX_GPU_GATE_MAX_BACKGROUND={max_background}
ExecStart=/usr/bin/python3 -I -B {opt}/model_gate/gate.py
Restart=always
RestartSec=2
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
IPAddressDeny=any
IPAddressAllow=localhost

[Install]
WantedBy=multi-user.target
""".format(port=conf["MATRIX_GPU_GATE_PORT"], upstream=upstream, grace=conf["MATRIX_GPU_GATE_GRACE"],
           max_wait=conf["MATRIX_GPU_GATE_MAX_WAIT"], slots=conf["MATRIX_GPU_GATE_SLOTS"],
           max_task=conf["MATRIX_GPU_GATE_MAX_TASK"], max_background=conf["MATRIX_GPU_GATE_MAX_BACKGROUND"],
           opt=OPT.as_posix())
    if conf.get("MODEL_SERVER") == "vllm":
        unit = unit.replace("Environment=MATRIX_GPU_GATE_GRACE=", "Environment=MATRIX_GPU_GATE_EMBED_UPSTREAM=http://127.0.0.1:%d\nEnvironment=MATRIX_GPU_GATE_GRACE=" % conf["MATRIX_EMBED_PORT"])
    return unit


def phase_gate(conf):
    (OPT / "model_gate").mkdir(parents=True, exist_ok=True)
    temp = OPT / "model_gate" / ".gate.py.tmp"
    shutil.copyfile(SRC / "model_gate" / "gate.py", temp)
    os.chmod(temp, 0o644)
    os.replace(temp, OPT / "model_gate" / "gate.py")
    write_file(UNIT_DIR / GATE_UNIT, gate_unit(conf))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", GATE_UNIT)
    # A restart drops the calls waiting in it; the adapters report those as model errors.
    run("systemctl", "restart", GATE_UNIT)
    wait_for(lambda: http_status(gate_url(conf) + "/health")[0] == 200, 30, GATE_UNIT)
    upstream = ("http://127.0.0.1:%d" % conf["MATRIX_LLM_PORT"]
                if conf.get("MODEL_SERVER") == "vllm" else conf["MATRIX_OLLAMA_URL"])
    log("GATE_OK %s -> %s (%d slots, grace %ss, max wait %ss)" % (
        gate_url(conf), upstream, conf["MATRIX_GPU_GATE_SLOTS"],
        conf["MATRIX_GPU_GATE_GRACE"], conf["MATRIX_GPU_GATE_MAX_WAIT"]))


# ---------------------------------------------------------------- tunnel

def gateway_unit(conf):
    auth = ROOT / "auth"
    relay = ""
    if conf["MATRIX_TUNNEL_PKI"] == "paired":
        relay = ("LoadCredential=relay.key:%s\nEnvironment=MATRIX_TUNNEL_RELAY_KEY_FILE=%%d/relay.key\n"
                 % relay_key())
    return """[Unit]
Description=Matrix AI tunnel gateway (ViVeSecBox tunnel -> standalone adapter)
After=docker.service network-online.target

[Service]
DynamicUser=yes
LoadCredential=forward.key:{secrets}/tunnel-forward.key
LoadCredential=service.key:{auth}/service.key
LoadCredential=tunnel.key:{auth}/tunnel.key
{relay}Environment=MATRIX_TUNNEL_PORT={gateway} MATRIX_ADAPTER_URL=http://127.0.0.1:{adapter} MATRIX_AUTH_URL=http://127.0.0.1:{auth_port}
Environment=MATRIX_TUNNEL_FORWARD_KEY_FILE=%d/forward.key AUTH_SERVICE_KEY_FILE=%d/service.key AUTH_TUNNEL_KEY_FILE=%d/tunnel.key
Environment=MATRIX_TUNNEL_APP_DIR={opt}/app
Environment=MATRIX_TUNNEL_APPS={apps} MATRIX_TUNNEL_ROOM_CHOICE={rooms}
Environment="MATRIX_APP_LABELS={labels}"
{viveflow}ExecStart=/usr/bin/python3 -I -B {opt}/matrix_tunnel/gateway.py
Restart=on-failure
RestartSec=3
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX

[Install]
WantedBy=multi-user.target
""".format(secrets=ROOT / "secrets", auth=auth, relay=relay, gateway=conf["MATRIX_GATEWAY_PORT"],
           adapter=conf["MATRIX_ADAPTER_PORT"], auth_port=conf["MATRIX_AUTH_PORT"], opt=OPT,
           apps=tunnel_apps(conf), rooms=conf["MATRIX_TUNNEL_ROOM_CHOICE"], labels=conf["MATRIX_APP_LABELS"],
           viveflow="Environment=MATRIX_VIVEFLOW_URL=%s\n" % superagent_url(conf)
           if conf["MATRIX_SUPERAGENT"] == "on" else "")


def tunnel_apps(conf):
    """MATRIX_TUNNEL_APPS of the gateway: the adapter of every further instance (P4 app switcher)."""
    return ",".join("%s=http://127.0.0.1:%d" % (instance["id"], instance["MATRIX_ADAPTER_PORT"])
                    for instance in conf["INSTANCES"])


def front_conf(conf, forward_key):
    return """# Matrix AI tunnel front: written by spark_install.py, holds the forward key (root 0600).
user www-data;
worker_processes 2;
pid /run/vivesec-matrix-front/nginx.pid;
error_log /var/log/vivesec-matrix-front/error.log warn;
events {{ worker_connections 256; }}
http {{
    access_log /var/log/vivesec-matrix-front/access.log;
    client_body_temp_path /run/vivesec-matrix-front/body;
    proxy_temp_path /run/vivesec-matrix-front/proxy;
    fastcgi_temp_path /run/vivesec-matrix-front/fastcgi;
    uwsgi_temp_path /run/vivesec-matrix-front/uwsgi;
    scgi_temp_path /run/vivesec-matrix-front/scgi;
    server_tokens off;
    server {{
        listen {port} ssl;
        server_name _;
        ssl_certificate {pki}/server.crt;
        ssl_certificate_key {pki}/server.key;
        ssl_client_certificate {pki}/ca.crt;
        ssl_verify_client on;
        ssl_verify_depth 2;
        ssl_protocols TLSv1.2 TLSv1.3;
        client_max_body_size 64m;
        location ^~ /api/v1/matrix/ {{
            proxy_pass http://127.0.0.1:{gateway};
            proxy_http_version 1.1;
            proxy_buffering off;
            proxy_read_timeout 330s;
            proxy_send_timeout 330s;
            # Set here only; whatever a client sends under these names is replaced.
            proxy_set_header X-Matrix-Forward-Key "{key}";
            proxy_set_header X-Matrix-Client-Verify $ssl_client_verify;
            proxy_set_header X-Matrix-Peer $remote_addr;
            proxy_set_header X-Forwarded-For "";
            proxy_set_header Connection "";
        }}
        location / {{ return 404; }}
    }}
}}
""".format(port=conf["MATRIX_TUNNEL_PORT"], pki=FRONT_PKI, gateway=conf["MATRIX_GATEWAY_PORT"], key=forward_key)


FRONT_UNIT = """[Unit]
Description=Matrix AI tunnel front (mutual TLS towards the ViVeSecBox)
After=network-online.target vivesec-matrix-tunnel.service
ConditionPathExists={pki}/server.crt

[Service]
Type=forking
PIDFile=/run/vivesec-matrix-front/nginx.pid
RuntimeDirectory=vivesec-matrix-front
LogsDirectory=vivesec-matrix-front
ExecStartPre=/usr/sbin/nginx -t -q -p /run/vivesec-matrix-front -c {conf}
ExecStart=/usr/sbin/nginx -p /run/vivesec-matrix-front -c {conf}
ExecReload=/usr/sbin/nginx -p /run/vivesec-matrix-front -c {conf} -s reload
ExecStop=/usr/sbin/nginx -p /run/vivesec-matrix-front -c {conf} -s quit

[Install]
WantedBy=multi-user.target
""".format(pki=FRONT_PKI, conf=FRONT_DIR / "nginx.conf")

# partner-dev mirrors the Dokumentum AI pairing PKI, paired the own paired instance's; both fail closed
# when it goes away. The source folder of paired is written by a container: nothing in it is followed.
PKI_SYNC = """#!/bin/sh
# Written by spark_install.py (MATRIX_TUNNEL_PKI={mode}).
SRC={src}
DST={dst}
FILES="server.crt server.key ca.crt"
drop() {{
  if [ -e "$DST/server.crt" ]; then logger -t vivesec-matrix-pki "$1: copy removed, front stopped"; fi
  systemctl stop vivesec-matrix-front.service 2>/dev/null
  rm -f "$DST"/server.crt "$DST"/server.key "$DST"/ca.crt
  exit 0
}}
{guard}
[ -d "$SRC" ] && [ ! -L "$SRC" ] || drop "source folder missing"
for f in $FILES; do [ -s "$SRC/$f" ] && [ ! -L "$SRC/$f" ] || drop "source $f missing"; done
a=$(openssl x509 -in "$SRC/server.crt" -noout -pubkey 2>/dev/null | sha256sum)
b=$(openssl pkey -in "$SRC/server.key" -pubout 2>/dev/null | sha256sum)
[ -n "$a" ] && [ "$a" = "$b" ] || drop "certificate and key do not match"
openssl verify -CAfile "$SRC/ca.crt" "$SRC/server.crt" >/dev/null 2>&1 || drop "server.crt not signed by ca.crt"
changed=0
for f in $FILES; do cmp -s "$SRC/$f" "$DST/$f" || changed=1; done
if [ $changed = 1 ]; then
  mkdir -p "$DST"; chmod 700 "$DST"
  for f in $FILES; do install -m 600 "$SRC/$f" "$DST/.$f.new" && mv -f "$DST/.$f.new" "$DST/$f"; done
  logger -t vivesec-matrix-pki "pairing PKI copied"
  systemctl is-active --quiet vivesec-matrix-front.service && systemctl reload vivesec-matrix-front.service
fi
systemctl is-active --quiet vivesec-matrix-front.service || systemctl start vivesec-matrix-front.service
"""


def pki_sync_script(conf):
    if conf["MATRIX_TUNNEL_PKI"] == "paired":
        src = paired_pki(paired_instance(conf))
        guard = '[ -f "$SRC/initialized" ] && [ ! -L "$SRC/initialized" ] || drop "not paired"'
    else:
        src = PARTNER_PKI
        guard = 'systemctl is-active --quiet %s || drop "pairing adapter not running"' % PARTNER_ADAPTER_UNIT
    return PKI_SYNC.format(mode=conf["MATRIX_TUNNEL_PKI"], src=src, dst=FRONT_PKI, guard=guard)


PKI_SYNC_UNITS = {
    "vivesec-matrix-pki-sync.service": """[Unit]
Description=Matrix AI tunnel front: mirror the pairing PKI (fails closed)

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/vivesec-matrix-pki-sync
""",
    "vivesec-matrix-pki-sync.timer": """[Unit]
Description=Matrix AI tunnel front: check the pairing PKI every 15 s

[Timer]
OnBootSec=20s
OnUnitActiveSec=15s
AccuracySec=2s

[Install]
WantedBy=timers.target
""",
}

FIREWALL_HELPER = """#!/bin/sh
# Written by spark_install.py (MATRIX_TUNNEL_FIREWALL=dropin-dev): development Spark only.
# The ViVeSec prep firewall regenerates its table every 30 s; this adds our ports back.
add() {{
  nft list chain {table} input 2>/dev/null | grep -q "comment \\"$2\\"" && return 0
  nft "insert rule {table} input ip saddr @lan4 tcp dport $1 ct state new accept comment \\"$2\\""
}}
{rules}
"""
FIREWALL_DROPINS = ("vivesec-prep-v2-firewall.service", "vivesec-prep-v2-refresh.service")


def firewall_rules(conf):
    """(port, comment) of every port of ours the dev firewall must let in."""
    rules = []
    if conf["MATRIX_TUNNEL_PKI"] != "off":
        rules.append((conf["MATRIX_TUNNEL_PORT"], FIREWALL_COMMENT))
    if conf.get("MATRIX_WEB_PORT"):
        rules.append((conf["MATRIX_WEB_PORT"], FIREWALL_WEB_COMMENT))
    if conf.get("MATRIX_SUPERAGENT_TLS_PORT"):
        rules.append((conf["MATRIX_SUPERAGENT_TLS_PORT"], "vivesec-matrix-viveflow"))
    return rules


def firewall_helper(conf):
    lines = "\n".join("add %d %s" % rule for rule in firewall_rules(conf))
    return FIREWALL_HELPER.format(table=PREP_TABLE, rules=lines)


def remove_prototype():
    """The hand-made first tunnel front of the dev Spark, if it is still there."""
    found = [unit for unit in PROTOTYPE_UNITS if Path(UNIT_DIR / unit).exists()]
    found += [path for path in PROTOTYPE_FILES + PROTOTYPE_DIRS if Path(path).exists()]
    if not found:
        return
    for unit in PROTOTYPE_UNITS:
        run("systemctl", "disable", "--now", unit, check=False)
    for path in PROTOTYPE_FILES:
        Path(path).unlink(missing_ok=True)
    for path in PROTOTYPE_DIRS:
        shutil.rmtree(path, ignore_errors=True)
    run("systemctl", "daemon-reload")
    for handle in re.findall(r'comment "matrix-7476" # handle (\d+)',
                             run("nft", "-a", "list", "chain", *PREP_TABLE.split(), "input", check=False).stdout):
        run("nft", "delete", "rule", *PREP_TABLE.split(), "input", "handle", handle, check=False)
    log("PROTOTYPE_REMOVED %d item(s)" % len(found))


def validate_pki(directory):
    crt, key, ca = (str(Path(directory) / name) for name in ("server.crt", "server.key", "ca.crt"))
    a = run("openssl", "x509", "-in", crt, "-noout", "-pubkey").stdout
    b = run("openssl", "pkey", "-in", key, "-pubout").stdout
    if a.strip() != b.strip():
        raise InstallError("%s: server.crt and server.key do not belong together" % directory)
    run("openssl", "verify", "-CAfile", ca, crt)


def install_app():
    """The bootloader's UI (kit app/): bundle first, then the manifest naming it,
    so the gateway never announces a bundle that is not there yet."""
    source = KIT / "app"
    if not (source / "manifest.json").is_file():
        log("WARNING the kit has no app/: the Matrix bootloader gets 503 until one is installed")
        return
    target = OPT / "app"
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o755)
    for name in ("bundle.json", "manifest.json"):
        temp = target / ("." + name + ".tmp")
        shutil.copyfile(source / name, temp)
        os.chmod(temp, 0o644)
        os.replace(temp, target / name)
    label = json.loads((target / "manifest.json").read_text(encoding="utf-8")).get("label")
    log("APP_INSTALLED %s" % label)


def office_app_problem(directory):
    """Why `directory` is not an Office AI bundle the adapter can serve, "" when it is."""
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256((directory / "bundle.json").read_bytes()).hexdigest()
    except (OSError, ValueError) as e:
        return "unreadable (%s)" % e
    if not isinstance(manifest, dict) or manifest.get("kind") != OFFICE_APP_KIND:
        return "not an Office AI manifest (kind %r)" % (manifest.get("kind") if isinstance(manifest, dict) else None)
    bundle = manifest.get("bundle")
    if not isinstance(bundle, dict) or bundle.get("sha256") != digest:
        return "bundle.json does not match the manifest's sha256"
    return ""


def install_office_app(instance):
    """The Office AI bundle of the kit (office-app/) for the paired adapter, which serves it to the
    bootloader on the ViVeSecBox tile. Bundle first, then the manifest naming it. A kit without one
    removes the old bundle: it would not match this kit's adapter."""
    source, target = KIT / OFFICE_APP, OPT / OFFICE_APP
    if not (source / "manifest.json").is_file():
        if instance["ui_version"] != UI_VERSION_DEFAULT:
            raise InstallError("MATRIX_UI_VERSION=%s but the kit has no %s/ (pack_kit.py --office-app): "
                               "the tile would stay empty" % (instance["ui_version"], OFFICE_APP))
        if target.exists():
            shutil.rmtree(target)
            log("OFFICE_APP_REMOVED the kit has no %s/" % OFFICE_APP)
        return
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    problem = office_app_problem(source)
    if problem:
        raise InstallError("%s/: %s" % (source, problem))
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o755)
    for name in ("bundle.json", "manifest.json"):
        temp = target / ("." + name + ".tmp")
        shutil.copyfile(source / name, temp)
        os.chmod(temp, 0o644)
        os.replace(temp, target / name)
    log("OFFICE_APP_INSTALLED %s ui-version=%s" % (manifest.get("label"), instance["ui_version"]))


def phase_tunnel(conf):
    remove_prototype()
    (OPT / "matrix_tunnel").mkdir(parents=True, exist_ok=True)
    for name in ("viveflow.py", "gateway.py"):
        shutil.copyfile(SRC / "matrix_tunnel" / name, OPT / "matrix_tunnel" / name)
        os.chmod(OPT / "matrix_tunnel" / name, 0o644)
    install_app()
    if conf["MATRIX_TUNNEL_PKI"] == "paired":
        ensure_key(relay_key())
    write_file(UNIT_DIR / "vivesec-matrix-tunnel.service", gateway_unit(conf))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "vivesec-matrix-tunnel.service")
    run("systemctl", "restart", "vivesec-matrix-tunnel.service")
    gateway = "http://127.0.0.1:%d/api/v1/matrix/init" % conf["MATRIX_GATEWAY_PORT"]
    wait_for(lambda: http_status(gateway)[0] == 403, 30, "vivesec-matrix-tunnel")
    mode = conf["MATRIX_TUNNEL_PKI"]
    if mode == "off":
        for unit in ("vivesec-matrix-front.service", "vivesec-matrix-pki-sync.timer"):
            run("systemctl", "disable", "--now", unit, check=False)
        firewall(conf)
        log("TUNNEL_OK gateway only (MATRIX_TUNNEL_PKI=off: no front)")
        return
    forward_key = (ROOT / "secrets" / "tunnel-forward.key").read_text().strip()
    write_file(FRONT_DIR / "nginx.conf", front_conf(conf, forward_key), 0o600)
    write_file(UNIT_DIR / "vivesec-matrix-front.service", FRONT_UNIT)
    FRONT_PKI.mkdir(parents=True, exist_ok=True)
    os.chmod(FRONT_PKI, 0o700)
    if mode == "files":
        validate_pki(FILES_PKI)
        for name in ("server.crt", "server.key", "ca.crt"):
            shutil.copyfile(FILES_PKI / name, FRONT_PKI / name)
            os.chmod(FRONT_PKI / name, 0o600)
        run("systemctl", "disable", "--now", "vivesec-matrix-pki-sync.timer", check=False)
        for unit in PKI_SYNC_UNITS:
            (UNIT_DIR / unit).unlink(missing_ok=True)
        Path("/usr/local/sbin/vivesec-matrix-pki-sync").unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", "vivesec-matrix-front.service")
        run("systemctl", "restart", "vivesec-matrix-front.service")
    else:
        write_file("/usr/local/sbin/vivesec-matrix-pki-sync", pki_sync_script(conf), 0o755)
        for unit, text in PKI_SYNC_UNITS.items():
            write_file(UNIT_DIR / unit, text)
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", "vivesec-matrix-front.service", "vivesec-matrix-pki-sync.timer")
        run("systemctl", "restart", "vivesec-matrix-pki-sync.timer")
        run("systemctl", "start", "vivesec-matrix-pki-sync.service")
        if unit_active("vivesec-matrix-front.service"):
            run("systemctl", "reload", "vivesec-matrix-front.service")
    firewall(conf)
    log("TUNNEL_OK front :%d (pki=%s, firewall=%s)" % (conf["MATRIX_TUNNEL_PORT"], mode,
                                                       conf["MATRIX_TUNNEL_FIREWALL"]))


def firewall(conf):
    helper = Path("/usr/local/sbin/vivesec-matrix-firewall")
    dropins = [UNIT_DIR / (unit + ".d") / "vivesec-matrix-tunnel.conf" for unit in FIREWALL_DROPINS]
    listing = run("nft", "-a", "list", "chain", *PREP_TABLE.split(), "input", check=False).stdout
    for comment in (FIREWALL_COMMENT, FIREWALL_WEB_COMMENT):
        for handle in re.findall(r'comment "%s" # handle (\d+)' % comment, listing):
            run("nft", "delete", "rule", *PREP_TABLE.split(), "input", "handle", handle, check=False)
    if conf["MATRIX_TUNNEL_FIREWALL"] != "dropin-dev" or not firewall_rules(conf):
        helper.unlink(missing_ok=True)
        for dropin in dropins:
            dropin.unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        return
    write_file(helper, firewall_helper(conf), 0o755)
    for dropin in dropins:
        write_file(dropin, "[Service]\nExecStartPost=-%s\n" % helper)
    run("systemctl", "daemon-reload")
    run(str(helper))


# ---------------------------------------------------------------- host firewall

SSH_PORT = 22
SSDP_PORT = 1900
HOST_FIREWALL_TOOL = OPT / "firewall" / "firewall_lan.py"
HOST_FIREWALL_LAN_UNIT = "vivesec-matrix-firewall-lan.service"
HOST_FIREWALL_LAN_TIMER = "vivesec-matrix-firewall-lan.timer"


def host_firewall_units():
    """{unit: text}. The table loads before the network comes up (the lan set still empty), the
    timer fills the set from the addresses the interfaces have, again every 30 s."""
    values = {"table": HOST_TABLE, "file": HOST_FIREWALL_FILE.as_posix(), "unit": HOST_FIREWALL_UNIT,
              "tool": "/usr/bin/python3 -I -B %s" % HOST_FIREWALL_TOOL.as_posix()}
    return {HOST_FIREWALL_UNIT: """[Unit]
Description=ViVeSec Matrix host firewall (table {table})
DefaultDependencies=no
Wants=network-pre.target
Before=network-pre.target shutdown.target
After=local-fs.target
Conflicts=shutdown.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart={tool} load {file}
ExecReload={tool} load {file}
ExecStop=-/usr/sbin/nft delete table {table}

[Install]
WantedBy=sysinit.target
""".format(**values), HOST_FIREWALL_LAN_UNIT: """[Unit]
Description=ViVeSec Matrix host firewall: the lan set from the interfaces' addresses
After={unit}

[Service]
Type=oneshot
ExecStart={tool} refresh
""".format(**values), HOST_FIREWALL_LAN_TIMER: """[Unit]
Description=ViVeSec Matrix host firewall: refresh the lan set

[Timer]
OnBootSec=15s
OnUnitActiveSec=30s
AccuracySec=5s

[Install]
WantedBy=timers.target
"""}


def ssh_peers():
    """The addresses SSH sessions come from right now (loopback left out)."""
    output = run("ss", "-Htn", "state", "established", "( sport = :%d )" % SSH_PORT, check=False).stdout
    peers = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        try:
            address = ipaddress.ip_address(fields[3].rsplit(":", 1)[0].strip("[]").split("%")[0])
        except ValueError:
            continue
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_loopback:
            peers.append(address)
    return peers


def firewall_ports(conf):
    """{role: {"tcp": [...], "udp": [...]}}: what each source list may reach."""
    box = {"tcp": [], "udp": []}
    paired = paired_instance(conf)
    if paired:
        box["tcp"] += [paired["MATRIX_ADAPTER_PORT"], paired["MATRIX_TLS_PORT"]]
        if paired["discovery"] == "on":
            box["udp"].append(SSDP_PORT)
    if conf["MATRIX_TUNNEL_PKI"] != "off":
        box["tcp"].append(conf["MATRIX_TUNNEL_PORT"])
    users = [conf[key] for key in ("MATRIX_WEB_PORT", "MATRIX_SUPERAGENT_TLS_PORT") if conf.get(key)]
    return {"admin": {"tcp": [SSH_PORT], "udp": []}, "box": box, "users": {"tcp": users, "udp": []}}


def firewall_sources(conf, lan=None):
    """{role: (IPv4 networks, IPv6 networks, uses lan)}, overlaps merged. With `lan` given (the
    checks) its networks are among the IPv4 ones; without (the rules) they come from the lan set."""
    resolved = {}
    for role, items in conf["FIREWALL_SOURCES"].items():
        uses_lan = LAN in items
        networks = [item for item in items if item != LAN] + (list(lan or []) if uses_lan else [])
        resolved[role] = tuple(list(ipaddress.collapse_addresses(n for n in networks if n.version == version))
                               for version in (4, 6)) + (uses_lan,)
    return resolved


def firewall_problems(conf, lan, peers):
    """Why the firewall must not go on as set: it would close the other product's ports, let in nobody
    a role needs, or shut out an administrator who is logged in now."""
    if conf["MATRIX_FIREWALL"] != "on":
        return []
    problems = []
    if conf["MATRIX_PARTNER"] == "present":
        problems.append("MATRIX_FIREWALL=on would close the Dokumentum AI's ports (MATRIX_PARTNER=present): "
                        "set MATRIX_FIREWALL=off while it is on the machine")
    ports = firewall_ports(conf)
    sources = firewall_sources(conf, lan)
    for role, key in FIREWALL_SOURCE_KEYS.items():
        if (ports[role]["tcp"] or ports[role]["udp"]) and not (sources[role][0] or sources[role][1]):
            problems.append("%s=lan, but no physical interface has an IPv4 network now: connect the machine "
                            "or name the addresses" % key)
    admin = sources["admin"][0] + sources["admin"][1]
    outside = sorted({str(peer) for peer in peers if not any(peer in network for network in admin)})
    if outside:
        problems.append("SSH sessions from %s are not in MATRIX_FIREWALL_ADMIN (%s): the next login from there "
                        "would be refused" % (", ".join(outside), conf["MATRIX_FIREWALL_ADMIN"]))
    return problems


def firewall_ruleset(conf):
    """The nft file of MATRIX_FIREWALL=on: one transaction that replaces our table (and nothing else).
    Everything coming in is dropped but loopback, answers, the ICMP and IGMP a network needs, the DHCP
    client and the ports each source list may reach; `lan` is the set firewall_lan.py fills from the
    interfaces' addresses. Its comment carries a digest of the rules for verify."""
    rules = ['iifname "lo" accept',
             "ct state established,related accept",
             "ct state invalid drop",
             "icmp type { echo-request, destination-unreachable, time-exceeded, parameter-problem } accept",
             "icmpv6 type { destination-unreachable, packet-too-big, time-exceeded, parameter-problem, "
             "echo-request, nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert, mld-listener-query } accept",
             # Queries keep a snooping switch sending the SSDP multicast here.
             "ip protocol igmp accept",
             "udp sport 67 udp dport 68 accept",
             "ip6 saddr fe80::/10 udp sport 547 udp dport 546 accept"]
    sources = firewall_sources(conf)
    for role, reach in firewall_ports(conf).items():
        ipv4, ipv6, uses_lan = sources[role]
        matches = (["ip saddr @%s" % LAN_SET] if uses_lan else []) + [
            "%s saddr { %s }" % (family, ", ".join(map(str, networks)))
            for family, networks in (("ip", ipv4), ("ip6", ipv6)) if networks]
        for match in matches:
            for proto in ("tcp", "udp"):
                if reach[proto]:
                    ports = sorted(set(reach[proto]))
                    rules.append('%s %s dport %s accept comment "%s"' % (
                        match, proto, ports[0] if len(ports) == 1 else "{ %s }" % ", ".join(map(str, ports)), role))
    rules.append("counter drop")
    body = "".join("\t\t%s\n" % rule for rule in rules)
    digest = hashlib.sha256(body.encode()).hexdigest()[:16]
    return ("# Written by spark_install.py (MATRIX_FIREWALL=on), loaded by %s.\n"
            "table %s {}\ndelete table %s\ntable %s {\n\tcomment \"spark_install %s\"\n"
            "\tset %s {\n\t\ttype ipv4_addr\n\t\tflags interval\n\t}\n"
            "\tchain input {\n\t\ttype filter hook input priority filter; policy drop;\n%s\t}\n}\n"
            % (HOST_FIREWALL_UNIT, HOST_TABLE, HOST_TABLE, HOST_TABLE, digest, LAN_SET, body))


def firewall_marker(text):
    match = re.search(r'comment "(spark_install [0-9a-f]+)"', text)
    return match.group(1) if match else None


def firewall_summary(conf, lan):
    parts = []
    for role, (ipv4, ipv6, uses_lan) in firewall_sources(conf).items():
        items = (["lan(%s)" % (",".join(map(str, lan)) or "none now")] if uses_lan else []) + list(map(str, ipv4 + ipv6))
        parts.append("%s=%s" % (role, ",".join(items)))
    return " ".join(parts)


def live_lan_set():
    """The networks in the loaded lan set, None when it is not loaded."""
    listing = run("nft", "list", "set", *HOST_TABLE.split(), LAN_SET, check=False)
    if listing.returncode:
        return None
    match = re.search(r"elements = \{([^}]*)\}", listing.stdout)
    items = re.split(r"[\s,]+", match.group(1).strip()) if match else []
    return sorted(ipaddress.ip_network(item, strict=False) for item in items if item)


def phase_firewall(conf):
    units = host_firewall_units()
    if conf["MATRIX_FIREWALL"] == "off":
        for unit in (HOST_FIREWALL_LAN_TIMER, HOST_FIREWALL_UNIT):
            if (UNIT_DIR / unit).exists():
                run("systemctl", "disable", "--now", unit, check=False)
        run("nft", "delete", "table", *HOST_TABLE.split(), check=False)
        for unit in units:
            (UNIT_DIR / unit).unlink(missing_ok=True)
        HOST_FIREWALL_FILE.unlink(missing_ok=True)
        shutil.rmtree(HOST_FIREWALL_TOOL.parent, ignore_errors=True)
        run("systemctl", "daemon-reload")
        log("FIREWALL_OFF (MATRIX_FIREWALL=off: the machine's own firewall decides what comes in)")
        return
    lan = lan_networks()
    problems = firewall_problems(conf, lan, ssh_peers())
    if problems:
        raise InstallError("firewall:\n  - " + "\n  - ".join(problems))
    text = firewall_ruleset(conf)
    checked = run("nft", "-c", "-f", "-", check=False, input_text=text + set_commands(lan))
    if checked.returncode:
        raise InstallError("firewall: nft refuses the rules (nothing changed)\n%s"
                           % (checked.stderr or checked.stdout or "").strip()[-1500:])
    HOST_FIREWALL_TOOL.parent.mkdir(parents=True, exist_ok=True)
    temp = HOST_FIREWALL_TOOL.with_name(".%s.tmp" % HOST_FIREWALL_TOOL.name)
    shutil.copyfile(HERE / HOST_FIREWALL_TOOL.name, temp)
    os.chmod(temp, 0o644)
    os.replace(temp, HOST_FIREWALL_TOOL)
    write_file(HOST_FIREWALL_FILE, text, 0o600)
    for unit, unit_text in units.items():
        write_file(UNIT_DIR / unit, unit_text)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", HOST_FIREWALL_UNIT, HOST_FIREWALL_LAN_TIMER)
    # A reload swaps the table in one transaction; a restart would leave the box open in between.
    run("systemctl", "reload" if unit_active(HOST_FIREWALL_UNIT) else "start", HOST_FIREWALL_UNIT)
    run("systemctl", "start", HOST_FIREWALL_LAN_TIMER)
    log("FIREWALL_OK %s (%s)" % (firewall_summary(conf, lan), firewall_marker(text)))


def verify_firewall(conf, check):
    listing = run("nft", "list", "table", *HOST_TABLE.split(), check=False)
    live = listing.stdout if listing.returncode == 0 else ""
    if conf["MATRIX_FIREWALL"] == "off":
        check("no Matrix firewall table (MATRIX_FIREWALL=off)", not live)
        return
    for unit in (HOST_FIREWALL_UNIT, HOST_FIREWALL_LAN_TIMER):
        check("%s active and enabled" % unit, unit_active(unit) and unit_enabled(unit))
    check("firewall drops what it does not let in", "policy drop;" in live)
    expected = firewall_marker(firewall_ruleset(conf))
    check("firewall rules match matrix.conf", firewall_marker(live) == expected,
          "" if firewall_marker(live) == expected else "run --only firewall")
    if any(uses_lan for _, _, uses_lan in firewall_sources(conf).values()):
        lan = lan_networks()
        check("firewall lan set = %s" % (",".join(map(str, lan)) or "-"), live_lan_set() == sorted(lan))


# ---------------------------------------------------------------- ViveFlow (SuperAgent)

def superagent_search_key(path=None):
    """The customer's Brave key. The message never holds the value."""
    path = Path(path or SUPERAGENT_KEY_FILE)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise InstallError("%s is not a regular file" % path)
            if os.name == "posix" and (info.st_uid != 0 or info.st_mode & 0o077):
                raise InstallError("%s must belong to root and be readable by root only (chmod 600)" % path)
            value = os.read(fd, 4096).decode("ascii").strip()
        finally:
            os.close(fd)
    except FileNotFoundError:
        raise InstallError("MATRIX_SUPERAGENT_WEB_SEARCH=on needs the customer's own Brave Search key in %s" % path)
    except (OSError, UnicodeError) as exc:
        raise InstallError("cannot read the Brave Search key in %s" % path) from exc
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value):
        raise InstallError("%s does not hold a Brave Search key (one line of letters, digits, - and _)" % path)
    return value


def superagent_problems(conf, images):
    problems = []
    if images and SUPERAGENT_IMAGE not in images:
        problems.append("MATRIX_SUPERAGENT=on but this release kit has no %s image" % SUPERAGENT_IMAGE)
    elif not images and run("docker", "image", "inspect", SUPERAGENT_IMAGE + ":latest", check=False).returncode:
        problems.append("MATRIX_SUPERAGENT=on needs the image %s:latest (docker load, docker tag)" % SUPERAGENT_IMAGE)
    for name in ("license.json", "brand/brand.json"):
        if not (SUPERAGENT_DIR / name).is_file():
            problems.append("MATRIX_SUPERAGENT=on needs %s" % (SUPERAGENT_DIR / name).as_posix())
    if conf["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on":
        try:
            superagent_search_key()
        except InstallError as exc:
            problems.append(str(exc))
    return problems


def superagent_config(conf, current, search_key):
    """The program's config.json: what its administrators set stays, what the box decides is written again
    at every installation. The container has no network, so none of this is a security boundary."""
    model, url = conf["MATRIX_GEN_MODEL"], "http://127.0.0.1:8094/v1"
    window = conf["MATRIX_LLM_MAX_LEN"]
    answer = min(16384, window // 4)
    # The delivered settings: without them the program falls back to defaults of its own that differ.
    result = json.loads((HERE / "viveflow-defaults.json").read_text(encoding="utf-8"))
    result.update(current)
    result.update({
        "model_provider": "vllm", "model_id": model, "vllm_base_url": url,
        "vllm_context_window": window, "vllm_max_tokens": answer,
        "fast_model_provider": "vllm", "fast_model_id": model, "fast_vllm_base_url": url,
        "fast_vllm_context_window": window, "fast_vllm_max_tokens": answer,
        "min_output_reserve_tokens": answer, "min_output_floor_tokens": answer // 2,
        "vllm_reasoning_style": "effort", "vllm_reasoning_value": "high",
        "fast_vllm_reasoning_style": "effort", "fast_vllm_reasoning_value": "low",
        "embedding_url": url, "embedding_model": "bge-m3",
        # No detector and no classifier run on the box, and its vLLM does not watermark text.
        "ai_text_watermark": "none", "ai_watermark_detect_url": "", "injection_classifier_url": "", "injection_classifier_mode": "off",
        "online_mode": bool(search_key), "brave_search_api_key": search_key or ""})
    return result


def superagent_args(conf):
    """No network at all: the relay unit opens the few ways in and out. It also starts the container
    (restart=no), so a rollback to a release without ViveFlow leaves nothing running."""
    data = ROOT / "superagent"
    args = ["--init", "--network", "none", "--restart", "no", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--memory", "8g", "--memory-swap", "8g", "--cpus", "6", "--pids-limit", "512",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=1g"]
    for folder, size in (("/run", "16m"), ("/var/lib/nginx", "64m"), ("/home/ubuntu", "256m")):
        args += ["--tmpfs", "%s:rw,nosuid,nodev,uid=%d,gid=%d,size=%s" % ((folder,) + SUPERAGENT_OWNER + (size,))]
    if conf["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on":
        # The one name the program can resolve; the relay answers there and forwards only to Brave.
        args += ["--add-host", SUPERAGENT_SEARCH_HOST + ":127.0.0.1"]
    args += ["--env-file", (ROOT / "secrets" / "superagent.env").as_posix()]
    for source, target in (("data", SUPERAGENT_APP + "/data"), ("workspace", SUPERAGENT_APP + "/workspace"),
                           ("logs", SUPERAGENT_APP + "/logs"), ("mnt", "/mnt")):
        args += ["--mount", "type=bind,src=%s,dst=%s" % ((data / source).as_posix(), target)]
    for source, target in (("brand", SUPERAGENT_APP + "/app/brands/" + SUPERAGENT_BRAND), ("license", "/license")):
        args += ["--mount", "type=bind,src=%s,dst=%s,readonly" % ((data / source).as_posix(), target)]
    return args


def superagent_unit(conf):
    search = conf["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on"
    return """[Unit]
Description=Matrix AI: ViveFlow and its relay (the container has no network of its own)
Requires=docker.service
After=docker.service {gate}
PartOf=docker.service

[Service]
ExecStart=/usr/bin/python3 -I -B {relay} --container {container} --port {port} --gate {gate_port} --kit {kit}{search}
Restart=on-failure
RestartSec=5
KillMode=control-group
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
# Namespace entry, then the change to an unprivileged user{bind_note}.
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_SYS_PTRACE CAP_SETUID CAP_SETGID CAP_KILL{bind}

[Install]
WantedBy=multi-user.target docker.service
""".format(gate=GATE_UNIT, relay=SUPERAGENT_RELAY.as_posix(), container=SUPERAGENT_CONTAINER,
           port=conf["MATRIX_SUPERAGENT_PORT"], gate_port=conf["MATRIX_GPU_GATE_PORT"], kit=KIT.resolve().as_posix(),
           search=" --web-search" if search else "", bind=" CAP_NET_BIND_SERVICE" if search else "",
           bind_note="; port 443 inside the container" if search else "")


def superagent_read(path):
    """A file from the folder the container writes: never followed when it is a link."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise InstallError("cannot read %s" % path) from exc
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise InstallError("%s is not a regular file" % path)
        return handle.read(4 << 20).decode("utf-8")


def prepare_superagent_files():
    """Folders, brand, licence and secrets; config.json is written once the old container stopped."""
    base = ROOT / "superagent"
    base.mkdir(mode=0o700, exist_ok=True)
    for name in ("data", "workspace", "logs", "mnt"):
        folder = base / name
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chown(folder, *SUPERAGENT_OWNER, follow_symlinks=False)
    # The licence names the brand: a brand the program cannot read makes the licence invalid.
    for source, name in ((SUPERAGENT_DIR / "brand", "brand"), (SUPERAGENT_DIR, "license")):
        target = base / name
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        files = [source / "license.json"] if name == "license" else [item for item in source.iterdir() if item.is_file()]
        for item in files:
            shutil.copyfile(item, target / item.name)
            os.chmod(target / item.name, 0o644)
        os.chmod(target, 0o755)
    for name in ("superagent-integration.key", "superagent-admin.key"):
        ensure_key(ROOT / "secrets" / name)
    integration, admin = ((ROOT / "secrets" / name).read_text().strip()
                          for name in ("superagent-integration.key", "superagent-admin.key"))
    write_file(ROOT / "secrets" / "superagent.env", "".join("%s=%s\n" % item for item in (
        ("SUPERAGENT_LICENSE_FILE", "/license/license.json"), ("SUPERAGENT_BRAND", SUPERAGENT_BRAND),
        ("ADMIN_USERNAME", SUPERAGENT_ADMIN), ("ADMIN_PASSWORD", admin),
        ("SUPERAGENT_INTEGRATION_KEY", integration), ("SUPERAGENT_INTEGRATION_SESSION_HOURS", "12"))), 0o600)


def superagent_url(conf):
    return "http://127.0.0.1:%d" % conf["MATRIX_SUPERAGENT_PORT"]


def remove_superagent():
    unit = UNIT_DIR / SUPERAGENT_UNIT
    if unit.exists():
        run("systemctl", "disable", "--now", SUPERAGENT_UNIT, check=False)
        unit.unlink(missing_ok=True)
        run("systemctl", "daemon-reload", check=False)
    dropin = UNIT_DIR / (SUPERAGENT_UNIT + ".d") / VAULT_DROPIN
    dropin.unlink(missing_ok=True)
    try:
        dropin.parent.rmdir()
    except OSError:
        pass
    SUPERAGENT_RELAY.unlink(missing_ok=True)
    if inspect_container(SUPERAGENT_CONTAINER):
        run("docker", "stop", "-t", "30", SUPERAGENT_CONTAINER, check=False)
        run("docker", "rm", "-f", SUPERAGENT_CONTAINER)


def phase_superagent(conf):
    base = ROOT / "superagent"
    config, about = base / "data" / "config.json", base / "data" / "about.toml"
    if conf["MATRIX_SUPERAGENT"] == "off":
        remove_superagent()
        if config.is_file() and not config.is_symlink():
            # The key leaves the box's data with the program it was given to.
            current = json.loads(superagent_read(config))
            if current.get("brave_search_api_key"):
                write_file(config, json.dumps(dict(current, brave_search_api_key="", online_mode=False),
                                              ensure_ascii=False, indent=2) + "\n", 0o600, SUPERAGENT_OWNER)
        log("SUPERAGENT_SKIPPED (MATRIX_SUPERAGENT=off%s)" % ("; data kept in %s" % base if base.is_dir() else ""))
        return
    problems = superagent_problems(conf, kit_images(kit_info()))
    if problems:
        raise InstallError("; ".join(problems))
    search_key = superagent_search_key() if conf["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on" else None
    prepare_superagent_files()
    unit, dropin = UNIT_DIR / SUPERAGENT_UNIT, UNIT_DIR / (SUPERAGENT_UNIT + ".d") / VAULT_DROPIN
    old, parked, created = inspect_container(SUPERAGENT_CONTAINER), None, False
    saved = {path: (path.read_text(encoding="utf-8"), stat.S_IMODE(path.stat().st_mode)) if path.is_file() else None
             for path in (unit, SUPERAGENT_RELAY)}
    before = superagent_read(config)
    try:
        if unit.exists():
            run("systemctl", "stop", SUPERAGENT_UNIT)
        if old:
            name = SUPERAGENT_CONTAINER + "-prev-" + time.strftime("%Y%m%d-%H%M%S")
            run("docker", "rename", SUPERAGENT_CONTAINER, name)
            parked = name
            run("docker", "stop", "-t", "30", parked)
        before = superagent_read(config)
        try:
            current = json.loads(before) if before else {}
            if not isinstance(current, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            raise InstallError("%s is not valid JSON; repair or remove it" % config) from exc
        write_file(config, json.dumps(superagent_config(conf, current, search_key), ensure_ascii=False, indent=2) + "\n",
                   0o600, SUPERAGENT_OWNER)
        # The delivered page claims a CE marking; that needs a conformity assessment of the installation.
        text = superagent_read(about) or SUPERAGENT_ABOUT
        write_file(about, re.sub(r"(?m)^(\s*ce_marking\s*=\s*)true\b", r"\1false", text), 0o600, SUPERAGENT_OWNER)
        write_file(SUPERAGENT_RELAY, (HERE / "viveflow_relay.py").read_text(encoding="utf-8"), 0o755)
        write_file(unit, superagent_unit(conf))
        if conf["MATRIX_VAULT"] == "on":
            write_file(dropin, vault_dropin_text())
        else:
            dropin.unlink(missing_ok=True)
        created = True
        run("docker", "create", "--name", SUPERAGENT_CONTAINER, *superagent_args(conf), SUPERAGENT_IMAGE + ":latest")
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", SUPERAGENT_UNIT)
        run("systemctl", "restart", SUPERAGENT_UNIT)
        wait_for(lambda: http_status(superagent_url(conf) + "/api/about")[0] == 200, 180, SUPERAGENT_CONTAINER)
    except BaseException:
        run("systemctl", "stop", SUPERAGENT_UNIT, check=False)
        if created:
            run("docker", "rm", "-f", SUPERAGENT_CONTAINER, check=False)
        if parked:
            run("docker", "rename", parked, SUPERAGENT_CONTAINER, check=False)
        if before is not None:
            write_file(config, before, 0o600, SUPERAGENT_OWNER)
        elif search_key:
            config.unlink(missing_ok=True)
        for path, content in saved.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                write_file(path, *content)
        if not saved[unit]:
            run("systemctl", "disable", SUPERAGENT_UNIT, check=False)
        run("systemctl", "daemon-reload", check=False)
        if saved[unit]:
            run("systemctl", "restart", SUPERAGENT_UNIT, check=False)
        raise
    if parked:
        run("docker", "rm", parked)
    log("SUPERAGENT_OK 127.0.0.1:%d web search %s" % (
        conf["MATRIX_SUPERAGENT_PORT"], "on (%s only)" % SUPERAGENT_SEARCH_HOST if search_key else "off (no internet)"))


SUPERAGENT_PROBE = r"""
import json, os, socket, sys, urllib.error, urllib.request
def reach(host, port):
    try:
        socket.create_connection((host, port), timeout=4).close()
        return True
    except OSError:
        return False
out = {"interfaces": sorted(os.listdir("/sys/class/net")), "internet": reach("1.1.1.1", 443),
       "other": [port for port in json.loads(sys.argv[1]) if reach("127.0.0.1", port)],
       "search": reach("api.search.brave.com", 443), "answer": None}
key = sys.stdin.read().strip()
if key:
    request = urllib.request.Request("https://api.search.brave.com/res/v1/web/search?q=test&count=1",
                                     headers={"X-Subscription-Token": key, "Accept": "application/json"})
    try:
        out["answer"] = urllib.request.urlopen(request, timeout=20).status
    except urllib.error.HTTPError as exc:
        out["answer"] = exc.code
    except OSError as exc:
        out["answer"] = type(exc).__name__
print(json.dumps(out))
"""


def verify_superagent(conf, check):
    info = inspect_container(SUPERAGENT_CONTAINER)
    if conf["MATRIX_SUPERAGENT"] == "off":
        check("ViveFlow absent when off", not info and not (UNIT_DIR / SUPERAGENT_UNIT).exists())
        return
    search = conf["MATRIX_SUPERAGENT_WEB_SEARCH"] == "on"
    unit = UNIT_DIR / SUPERAGENT_UNIT
    check("ViveFlow relay active, enabled and as in the kit",
          unit_active(SUPERAGENT_UNIT) and unit_enabled(SUPERAGENT_UNIT) and unit.is_file()
          and unit.read_text(encoding="utf-8") == superagent_unit(conf)
          and SUPERAGENT_RELAY.is_file() and SUPERAGENT_RELAY.read_bytes() == (HERE / "viveflow_relay.py").read_bytes())
    check("ViveFlow answers on loopback", http_status(superagent_url(conf) + "/api/about")[0] == 200)
    listeners = run("ss", "-Hltn", "sport = :%d" % conf["MATRIX_SUPERAGENT_PORT"], check=False)
    addresses = [line.split()[3] for line in listeners.stdout.splitlines() if len(line.split()) >= 4]
    check("ViveFlow loopback only", addresses == ["127.0.0.1:%d" % conf["MATRIX_SUPERAGENT_PORT"]], ", ".join(addresses))
    host = (info or {}).get("HostConfig", {})
    hosts = [SUPERAGENT_SEARCH_HOST + ":127.0.0.1"] if search else []
    check("ViveFlow container isolated", host.get("NetworkMode") == "none" and host.get("ReadonlyRootfs") is True
          and host.get("CapDrop") == ["ALL"] and not host.get("CapAdd") and not host.get("Privileged")
          and (host.get("ExtraHosts") or []) == hosts)
    settings_text = superagent_read(ROOT / "superagent" / "data" / "config.json")
    try:
        current = json.loads(settings_text or "{}")
        settings_ok = current.get("online_mode") is search and bool(current.get("brave_search_api_key")) is search
    except (ValueError, AttributeError):
        settings_ok = False
    check("ViveFlow web search setting = %s" % conf["MATRIX_SUPERAGENT_WEB_SEARCH"], settings_ok, "--only superagent")
    closed = sorted({conf[key] for key in PORT_KEYS + ("MATRIX_EMBED_PORT", "MATRIX_LLM_PORT")
                     if key != "MATRIX_GPU_GATE_PORT"} - {8000, 8094})
    probe = run("docker", "exec", "-i", SUPERAGENT_CONTAINER, SUPERAGENT_APP + "/venv/bin/python", "-c",
                SUPERAGENT_PROBE, json.dumps(closed), input_text=superagent_search_key() if search else "", check=False)
    try:
        seen = json.loads(probe.stdout)
    except ValueError:
        seen = {}
    check("ViveFlow reaches no network and no other service", seen.get("interfaces") == ["lo"]
          and seen.get("internet") is False and seen.get("other") == [], str(seen.get("other")))
    check("ViveFlow web search exit %s" % ("open" if search else "closed"), seen.get("search") is search)
    if search and seen.get("answer") != 200:
        # The customer's line or key, not the installation: no reason to roll a release back.
        log("WARNING ViveFlow web search does not work yet: Brave answered %s (the internet connection, or the key in %s)"
            % (seen.get("answer"), SUPERAGENT_KEY_FILE.as_posix()))


# ---------------------------------------------------------------- web front

def web_video_locations(conf, served):
    if conf["MATRIX_VIDEO"] == "off":
        return ""
    proxy = """            proxy_pass http://$matrix_ui;
            proxy_http_version 1.1;
            proxy_buffering off;
            proxy_request_buffering off;
            proxy_read_timeout 7200s;
            proxy_send_timeout 7200s;
            proxy_set_header Host "$host:{port}";
            proxy_set_header X-Forwarded-Host "$host:{port}";
            proxy_set_header X-Forwarded-Proto https;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header Forwarded "";
            proxy_set_header Connection "";
            proxy_set_header VVS-User "";
            proxy_set_header VVS-Drive "";
            proxy_set_header VVS-Other-Drives "";
            proxy_set_header VVS-Session "";
            proxy_set_header VVS-Identity "";
            proxy_set_header X-Matrix-Web-Apps "{served}";
            proxy_hide_header X-Powered-By;
""".format(port=conf["MATRIX_WEB_PORT"], served=served)
    body_limit = video_limits(conf)[0] + 1024 * 1024
    upload = ("        location = /api/v1/ui/store/upload {\n"
              "            client_max_body_size %d;\n"
              "            client_body_timeout 7200s;\n%s        }\n" % (body_limit, proxy))
    playback = ('        location ~ "^/api/v1/ui/video/[0-9a-f]{32}/stream$" {\n%s        }\n' % proxy)
    return upload + playback


def web_conf_installed():
    path = WEB_DIR / "nginx.conf"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def web_superagent(conf, names):
    """ViveFlow on a TLS port of its own (its pages use absolute /api addresses): the same certificate and
    names as the web front. Only its own cookie passes, because the browser sends the cookies of every port
    of the host. The program takes a WebSocket from any page, so a foreign Origin is refused here."""
    port = conf.get("MATRIX_SUPERAGENT_TLS_PORT")
    if not port:
        return ""
    return """    map $http_upgrade $viveflow_connection {{
        default "";
        ~*^websocket$ upgrade;
    }}
    map $cookie_superagent_token $viveflow_cookie {{
        "" "";
        default "superagent_token=$cookie_superagent_token";
    }}
    map "$request_method$http_upgrade" $viveflow_acts {{
        GET 0;
        HEAD 0;
        default 1;
    }}
    map "$http_origin|https://$host:{port}" $viveflow_foreign {{
        "~^\\|" 0;
        "~^([^|]+)\\|\\1$" 0;
        default 1;
    }}
    map $viveflow_acts$viveflow_foreign $viveflow_refused {{
        11 1;
        default 0;
    }}
    server {{
        listen {port} ssl default_server;
        server_name _;
        return 444;
    }}
    server {{
        listen {port} ssl;
        server_name {names};
        absolute_redirect off;
        client_max_body_size 256m;
        add_header X-Content-Type-Options nosniff always;
        add_header X-Frame-Options SAMEORIGIN always;
        add_header Content-Security-Policy "frame-ancestors 'self'" always;
        add_header Referrer-Policy no-referrer always;
        if ($viveflow_refused) {{
            return 403;
        }}
        location ~* "{closed}" {{
            return 404;
        }}
        # Without a session the program shows its password page; the box's own sign-in stands there instead.
        location = /login {{
            return 302 https://$host:{web};
        }}
        location / {{
            proxy_pass http://127.0.0.1:{program};
            proxy_http_version 1.1;
            proxy_buffering off;
            proxy_request_buffering off;
            proxy_read_timeout 3600s;
            proxy_send_timeout 3600s;
            proxy_set_header Host "$host:{port}";
            proxy_set_header X-Forwarded-Host "$host:{port}";
            proxy_set_header X-Forwarded-Proto https;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header Forwarded "";
            proxy_set_header Authorization "";
            proxy_set_header Cookie $viveflow_cookie;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $viveflow_connection;
            proxy_hide_header X-Powered-By;
        }}
    }}
""".format(port=port, names=names, web=conf["MATRIX_WEB_PORT"], program=conf["MATRIX_SUPERAGENT_PORT"],
           closed=SUPERAGENT_CLOSED)


def web_conf(conf):
    """nginx of the box's own web UI: one TLS port for every instance, the app chosen by a cookie
    that /_app/<id> sets. It strips the integration headers: the web channel signs in with a token."""
    port = conf["MATRIX_WEB_PORT"]
    names = " ".join(conf["MATRIX_WEB_DNS"] + conf["MATRIX_WEB_IPS"])
    if conf.get("WEB_IPS_AUTO"):
        # MATRIX_WEB_IPS unset: any address, also one the box gets later (DHCP). A DNS rebinding
        # always comes with a name, so an address in Host carries no such risk; the firewall decides who.
        names += r" ~^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$"
    instances = all_instances(conf)
    upstreams = "\n".join("        %s 127.0.0.1:%d;" % (instance["id"], instance["MATRIX_UI_PORT"])
                          for instance in instances if instance["id"] != MAIN)
    headers = """add_header X-Content-Type-Options nosniff always;
            add_header X-Frame-Options DENY always;
            add_header Content-Security-Policy "frame-ancestors 'none'" always;
            add_header Referrer-Policy no-referrer always;
            add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;"""
    apps = "\n".join("""        location = /_app/{id} {{
            {headers}
            add_header Set-Cookie "matrix_app={id}; Path=/; Max-Age=31536000; Secure; SameSite=Lax" always;
            return 302 /;
        }}""".format(id=instance["id"], headers=headers) for instance in instances)
    served = ",".join([instance["id"] for instance in instances]
                      + (["viveflow"] if conf.get("MATRIX_SUPERAGENT_TLS_PORT") else []))
    video_locations = web_video_locations(conf, served)
    ca = ""
    if conf["MATRIX_WEB_PKI"] == "own":
        ca = """        location = /{name} {{
            {headers}
            default_type application/pkix-cert;
            alias {public}/{name};
        }}
""".format(name=WEB_CA_NAME, headers=headers, public=WEB_PUBLIC)
    return """# Matrix AI web front: written by spark_install.py.
user www-data;
worker_processes 2;
pid /run/vivesec-matrix-web/nginx.pid;
error_log /var/log/vivesec-matrix-web/error.log warn;
events {{ worker_connections 512; }}
http {{
    log_format matrix '$remote_addr [$time_local] "$request_method $uri" $status $body_bytes_sent';
    access_log /var/log/vivesec-matrix-web/access.log matrix;
    client_body_temp_path /run/vivesec-matrix-web/body;
    proxy_temp_path /run/vivesec-matrix-web/proxy;
    fastcgi_temp_path /run/vivesec-matrix-web/fastcgi;
    uwsgi_temp_path /run/vivesec-matrix-web/uwsgi;
    scgi_temp_path /run/vivesec-matrix-web/scgi;
    server_tokens off;
    ssl_certificate {pki}/server.crt;
    ssl_certificate_key {pki}/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    map $cookie_matrix_app $matrix_ui {{
        default 127.0.0.1:{main};
{upstreams}
    }}
    # Only the box's own names: anything else is dropped (DNS rebinding, stray scanners).
    server {{
        listen {port} ssl default_server;
        server_name _;
        return 444;
    }}
    server {{
        listen {port} ssl;
        server_name {names};
        absolute_redirect off;
        client_max_body_size 64m;
        {headers}
{apps}
{ca}{video_locations}        location / {{
            proxy_pass http://$matrix_ui;
            proxy_http_version 1.1;
            proxy_buffering off;
            proxy_request_buffering off;
            proxy_read_timeout 900s;
            proxy_send_timeout 900s;
            # The sign-in gate compares origins with the port; the integration headers never pass.
            proxy_set_header Host "$host:{port}";
            proxy_set_header X-Forwarded-Host "$host:{port}";
            proxy_set_header X-Forwarded-Proto https;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header Forwarded "";
            proxy_set_header Connection "";
            proxy_set_header VVS-User "";
            proxy_set_header VVS-Drive "";
            proxy_set_header VVS-Other-Drives "";
            proxy_set_header VVS-Session "";
            proxy_set_header VVS-Identity "";
            # The apps of the switcher; the cookie that picks one is readable, so the UI keeps its
            # local storage per app (it is no secret: /_app/<id> sets it for anybody).
            proxy_set_header X-Matrix-Web-Apps "{served}";
            proxy_hide_header X-Powered-By;
        }}
    }}
{superagent}}}
""".format(pki=WEB_PKI, superagent=web_superagent(conf, names), main=main_instance(conf)["MATRIX_UI_PORT"], upstreams=upstreams, port=port, names=names,
           headers=headers, apps=apps, ca=ca, served=served, video_locations=video_locations)


WEB_UNIT_TEXT = """[Unit]
Description=Matrix AI web front (the box's own sign-in UI over TLS)
After=network-online.target
ConditionPathExists={pki}/server.crt

[Service]
Type=forking
PIDFile=/run/vivesec-matrix-web/nginx.pid
RuntimeDirectory=vivesec-matrix-web
LogsDirectory=vivesec-matrix-web
ExecStartPre=/usr/sbin/nginx -t -q -p /run/vivesec-matrix-web -c {conf}
ExecStart=/usr/sbin/nginx -p /run/vivesec-matrix-web -c {conf}
ExecReload=/usr/sbin/nginx -p /run/vivesec-matrix-web -c {conf} -s reload
ExecStop=/usr/sbin/nginx -p /run/vivesec-matrix-web -c {conf} -s quit

[Install]
WantedBy=multi-user.target
""".format(pki=WEB_PKI, conf=WEB_DIR / "nginx.conf")


def web_tls_tool(conf, command):
    env = dict(os.environ, AIBOX_TLS_DIR=str(WEB_TLS), AIBOX_TLS_DNS=",".join(conf["MATRIX_WEB_DNS"]),
               AIBOX_TLS_IPS=",".join(conf["MATRIX_WEB_IPS"]))
    return run("bash", str(TLS_TOOL), command, env=env, check=False)


def web_certificate(conf):
    """server.crt/server.key into WEB_PKI: from the box's own CA, or the customer's files checked first."""
    WEB_PKI.mkdir(parents=True, exist_ok=True)
    os.chmod(WEB_PKI, 0o700)
    if conf["MATRIX_WEB_PKI"] == "files":
        source = WEB_FILES_PKI
        crt, key = source / "server.crt", source / "server.key"
        a = run("openssl", "x509", "-in", str(crt), "-noout", "-pubkey").stdout
        b = run("openssl", "pkey", "-in", str(key), "-pubout").stdout
        if a.strip() != b.strip():
            raise InstallError("%s: server.crt and server.key do not belong together" % source)
        (WEB_PUBLIC / WEB_CA_NAME).unlink(missing_ok=True)
    else:
        source = WEB_TLS / "server"
        if not (WEB_TLS / "ca").is_dir():
            result = web_tls_tool(conf, "init")
        else:
            result = web_tls_tool(conf, "check")
            if result.returncode:
                # A name or IP changed, or the certificate nears its end: a new one from the same CA.
                result = web_tls_tool(conf, "renew")
            if result.returncode and conf.get("WEB_IPS_AUTO") and conf["MATRIX_WEB_IPS"]:
                # The CA was made for other addresses (its constraints permit their /24) or none:
                # the names only, the addresses show a certificate warning until a new CA.
                log("WARNING the web front's CA cannot certify %s: the certificate holds the names only "
                    "(a new CA every client installs again: AIBOX_TLS_DIR=%s bash %s init --new-ca)"
                    % (" ".join(conf["MATRIX_WEB_IPS"]), WEB_TLS, TLS_TOOL))
                result = web_tls_tool(dict(conf, MATRIX_WEB_IPS=[]), "renew")
        if result.returncode:
            raise InstallError("tls-pki.sh failed: %s" % (result.stderr or result.stdout).strip()[-400:])
        WEB_PUBLIC.mkdir(parents=True, exist_ok=True)
        os.chmod(WEB_PUBLIC, 0o755)
        temp = WEB_PUBLIC / ("." + WEB_CA_NAME + ".new")
        shutil.copyfile(WEB_TLS / "public" / "aibox-ca.cer", temp)
        os.chmod(temp, 0o644)
        os.replace(temp, WEB_PUBLIC / WEB_CA_NAME)
    for name in ("server.crt", "server.key"):
        temp = WEB_PKI / ("." + name + ".new")
        shutil.copyfile(source / name, temp)
        os.chmod(temp, 0o600)
        os.replace(temp, WEB_PKI / name)


def web_refresh_units():
    """{unit: text}: MATRIX_WEB_IPS unset with the box's own CA, the certificate follows the addresses."""
    tool = "/usr/bin/python3 -S -B %s" % (INSTALLED_KIT / "src" / "scripts" / "spark" / "spark_install.py").as_posix()
    return {WEB_REFRESH_UNIT: """[Unit]
Description=Matrix AI web front: a new certificate when the box's addresses changed
After={web}

[Service]
Type=oneshot
ExecStart={tool} web-refresh
""".format(web=WEB_UNIT, tool=tool), WEB_REFRESH_TIMER: """[Unit]
Description=Matrix AI web front: follow the box's addresses

[Timer]
OnBootSec=30s
OnUnitActiveSec=60s
AccuracySec=10s

[Install]
WantedBy=timers.target
"""}


def web_follows_addresses(conf):
    return bool(conf.get("MATRIX_WEB_PORT") and conf.get("WEB_IPS_AUTO") and conf["MATRIX_WEB_PKI"] == "own")


def web_refresh(conf):
    """vivesec-matrix-web-refresh.timer: nothing while the addresses stay or the CA is not there (the
    vault is closed); otherwise a new certificate from the same CA and nginx reloaded."""
    if not web_follows_addresses(conf) or not (WEB_TLS / "ca").is_dir():
        return
    current = " ".join(conf["MATRIX_WEB_IPS"])
    if WEB_ADDRESSES.is_file() and WEB_ADDRESSES.read_text().strip() == current:
        return
    web_certificate(conf)
    write_file(WEB_ADDRESSES, current + "\n", 0o600)
    run("systemctl", "reload", WEB_UNIT, check=False)
    log("WEB_ADDRESSES %s (certificate sha256 %s)" % (current or "-", pem_fingerprint(WEB_PKI / "server.crt")))


def drop_web_refresh():
    run("systemctl", "disable", "--now", WEB_REFRESH_TIMER, check=False)
    for unit in web_refresh_units():
        (UNIT_DIR / unit).unlink(missing_ok=True)


def phase_web(conf):
    if not conf.get("MATRIX_WEB_PORT"):
        run("systemctl", "disable", "--now", WEB_UNIT, check=False)
        (UNIT_DIR / WEB_UNIT).unlink(missing_ok=True)
        drop_web_refresh()
        (WEB_DIR / "nginx.conf").unlink(missing_ok=True)
        (WEB_PUBLIC / WEB_CA_NAME).unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        firewall(conf)
        log("WEB_OFF (MATRIX_WEB_PORT unset: the UI is reached through the tunnel only)")
        return
    web_certificate(conf)
    write_file(WEB_ADDRESSES, " ".join(conf["MATRIX_WEB_IPS"]) + "\n", 0o600)
    write_file(WEB_DIR / "nginx.conf", web_conf(conf), 0o644)
    write_file(UNIT_DIR / WEB_UNIT, WEB_UNIT_TEXT)
    if web_follows_addresses(conf):
        for unit, text in web_refresh_units().items():
            write_file(UNIT_DIR / unit, text)
    else:
        drop_web_refresh()
    if conf["MATRIX_VAULT"] == "on":
        # Its certificate is on the volume: a web front added after the vault phase would
        # otherwise start before the volume opens and skip itself at every boot.
        write_file(UNIT_DIR / (WEB_UNIT + ".d") / VAULT_DROPIN, vault_dropin_text())
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", WEB_UNIT)
    run("systemctl", "restart", WEB_UNIT)
    if web_follows_addresses(conf):
        run("systemctl", "enable", "--now", WEB_REFRESH_TIMER)
    firewall(conf)
    log("WEB_OK https :%d (pki=%s, names=%s%s, certificate sha256 %s)"
        % (conf["MATRIX_WEB_PORT"], conf["MATRIX_WEB_PKI"], " ".join(conf["MATRIX_WEB_DNS"] + conf["MATRIX_WEB_IPS"]),
           " and any address (MATRIX_WEB_IPS unset)" if conf["WEB_IPS_AUTO"] else "",
           pem_fingerprint(WEB_PKI / "server.crt")))
    if conf["MATRIX_SUPERAGENT_TLS_PORT"]:
        log("WEB_VIVEFLOW https :%d" % conf["MATRIX_SUPERAGENT_TLS_PORT"])
    if conf["MATRIX_WEB_PKI"] == "own":
        log("WEB_CA users trust the box's CA once: https://<box>:%d/%s (sha256 %s)"
            % (conf["MATRIX_WEB_PORT"], WEB_CA_NAME, pem_fingerprint(WEB_TLS / "ca" / "ca.crt")
               if (WEB_TLS / "ca" / "ca.crt").is_file() else "?"))


# ---------------------------------------------------------------- verify

def front_certificate(port):
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        with context.wrap_socket(raw) as tls:
            return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def pem_fingerprint(path):
    der = ssl.PEM_cert_to_DER_cert(Path(path).read_text())
    return hashlib.sha256(der).hexdigest()


def tls_status(port, path, headers=None):
    """HTTP status of a loopback TLS call made without a client certificate; 0 when the handshake fails."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    request = urllib.request.Request("https://127.0.0.1:%d%s" % (port, path), headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5, context=context) as response:
            return response.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0


def web_request(port, path, host, headers=None):
    """(status, headers, body) of a loopback HTTPS call to the web front with this Host; (0, {}, b"") when
    it is dropped."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    connection = http.client.HTTPSConnection("127.0.0.1", port, timeout=10, context=context)
    try:
        connection.request("GET", path, headers=dict(headers or {}, Host="%s:%d" % (host, port)))
        response = connection.getresponse()
        body = response.read()
        return response.status, {name.lower(): value for name, value in response.getheaders()}, body
    except (OSError, http.client.HTTPException):
        return 0, {}, b""
    finally:
        connection.close()


def verify_web(conf, check):
    port = conf["MATRIX_WEB_PORT"]
    active = unit_active(WEB_UNIT)
    check("web front active on :%d" % port, active)
    if not active:
        return
    presented = front_certificate(port)
    check("web front presents its certificate", presented == pem_fingerprint(WEB_PKI / "server.crt"), presented[:16])
    host = (conf["MATRIX_WEB_DNS"] + conf["MATRIX_WEB_IPS"])[0]
    for instance in all_instances(conf):
        status, headers, _ = web_request(port, "/_app/%s" % instance["id"], host)
        check("web front /_app/%s chooses the app" % instance["id"],
              status == 302 and ("matrix_app=%s;" % instance["id"]) in headers.get("set-cookie", ""), status)
    status = web_request(port, "/login", host)[0]
    check("web front serves /login", status == 200, status)
    if conf["WEB_IPS_AUTO"] and conf["MATRIX_WEB_IPS"]:
        status = web_request(port, "/login", conf["MATRIX_WEB_IPS"][0])[0]
        check("web front answers at %s" % conf["MATRIX_WEB_IPS"][0], status == 200, status)
    if conf["MATRIX_WEB_PKI"] == "own":
        status, _, body = web_request(port, "/" + WEB_CA_NAME, host)
        expected = pem_fingerprint(WEB_TLS / "ca" / "ca.crt")
        check("web front publishes the box's CA (/%s)" % WEB_CA_NAME,
              status == 200 and hashlib.sha256(body).hexdigest() == expected, status)
    status = web_request(port, "/login", "unknown.invalid")[0]
    check("web front drops an unknown host name", status == 0, status)
    if conf["MATRIX_SUPERAGENT_TLS_PORT"]:
        verify_web_superagent(conf, host, check)


def verify_web_superagent(conf, host, check):
    port = conf["MATRIX_SUPERAGENT_TLS_PORT"]
    try:
        presented = front_certificate(port)
    except OSError as exc:
        check("ViveFlow TLS port :%d answers" % port, False, "%s, --only web" % type(exc).__name__)
        return
    check("ViveFlow TLS port presents the web front's certificate",
          presented == pem_fingerprint(WEB_PKI / "server.crt"), presented[:16])
    status = web_request(port, "/api/about", host)[0]
    check("ViveFlow answers on :%d" % port, status == 200, status)
    status, headers, _ = web_request(port, "/login", host)
    check("ViveFlow sends a visitor to the box's own sign-in", status == 302
          and headers.get("location", "").rstrip("/") == "https://%s:%d" % (host, conf["MATRIX_WEB_PORT"]), status)
    seen = [web_request(port, path, host)[0] for path in ("/api/integration/users", "/api//integration/users",
                                                          "/api/auth/login", "/v1/models", "/openapi.json")]
    check("ViveFlow keeps its integration API, password sign-in and program access off the network",
          set(seen) == {404}, seen)
    # The program itself answers 403 to a WebSocket without a session, 404 when the upgrade got lost.
    upgrade = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
               "Sec-WebSocket-Key": "dml2ZXNlYy1wcm9iZS0wMQ==", "Origin": "https://%s:%d" % (host, port)}
    status, headers, _ = web_request(port, "/api/notifications/ws", host, upgrade)
    check("ViveFlow WebSocket reaches the program and needs a session",
          status == 403 and "text/plain" in headers.get("content-type", ""), status)
    status, headers, _ = web_request(port, "/api/notifications/ws", host, dict(upgrade, Origin="https://other.invalid"))
    check("ViveFlow WebSocket from another site is refused",
          status == 403 and "text/html" in headers.get("content-type", ""), status)
    status = web_request(port, "/api/about", "unknown.invalid")[0]
    check("ViveFlow drops an unknown host name", status == 0, status)


UPDATER_DIR = OPT / "updater"
UPDATER_LIB = UPDATER_DIR / "lib"
UPDATER_UNITS = ("vivesec-matrix-updater-check.timer", "vivesec-matrix-updater-request.path")


def updater_shares(conf):
    """Every instance's update folder: its adapter's /data/updates, in that instance's data folder."""
    return [instance_root(instance) / "adapter" / "updates" for instance in all_instances(conf)]


def updater_units(conf):
    """systemd units of the updater: a check timer and the approval path unit.
    The updater runs from the installed kit, so an update brings its new code."""
    # -S: not even the host's dist-packages (boto3, an older pyOpenSSL) are
    # seen; they break the kit's cryptography, which securesystemslib imports.
    command = "/usr/bin/python3 -S -B %s/src/matrix_updater/updater.py" % INSTALLED_KIT.as_posix()
    environment = "Environment=PYTHONPATH=%s\nEnvironment=PYTHONDONTWRITEBYTECODE=1\n" % UPDATER_LIB.as_posix()
    return {
        "vivesec-matrix-updater-check.service": """[Unit]
Description=Matrix AI update check (signed release channel, MATRIX_UPDATE_URL)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
%sExecStart=%s check
TimeoutStartSec=3h
Nice=10
IOSchedulingClass=idle
""" % (environment, command),
        "vivesec-matrix-updater-check.timer": """[Unit]
Description=Matrix AI update check every 6 hours

[Timer]
OnBootSec=15min
OnUnitActiveSec=6h
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
""",
        "vivesec-matrix-updater-request.service": """[Unit]
Description=Matrix AI update request of an administrator (install / roll back / check now)
After=docker.service

[Service]
Type=oneshot
%sExecStart=%s request
# Longer than every step's own limit added up (data copy, image loads, two installer runs).
TimeoutStartSec=24h
""" % (environment, command),
        "vivesec-matrix-updater-request.path": """[Unit]
Description=Matrix AI update requests from the administration pages

[Path]
%sMakeDirectory=yes
DirectoryMode=0755

[Install]
WantedBy=multi-user.target
""" % "".join("PathExists=%s/request.json\n" % share.as_posix() for share in updater_shares(conf)),
    }


def prepare_update_share(share):
    # The adapter container (root) may have put anything here; a link is replaced, never followed.
    if share.is_symlink() or (share.exists() and not share.is_dir()):
        share.unlink()
    share.mkdir(parents=True, exist_ok=True)
    fd = os.open(share, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o755)
    finally:
        os.close(fd)


def watch_instance_updates(conf):
    """After `--instance`: the path units watch the new instance's update folder too (else its
    page's request would wait for the next full installation). Nothing for a unit not set up."""
    texts = {}
    if conf["MATRIX_UPDATE"] != "off" and (UNIT_DIR / "vivesec-matrix-updater-request.path").is_file():
        texts["vivesec-matrix-updater-request.path"] = updater_units(conf)["vivesec-matrix-updater-request.path"]
    if (UNIT_DIR / CLAMAV_DEFS_PATH).is_file():
        texts[CLAMAV_DEFS_PATH] = clamav_defs_units(conf)[CLAMAV_DEFS_PATH]
    if (UNIT_DIR / TIMEZONE_PATH).is_file():
        texts[TIMEZONE_PATH] = timezone_units(conf)[TIMEZONE_PATH]
    if not texts:
        return
    for share in updater_shares(conf):
        prepare_update_share(share)
    for name, text in texts.items():
        write_file(UNIT_DIR / name, text)
    run("systemctl", "daemon-reload")
    for name in texts:
        run("systemctl", "restart", name)
    if TIMEZONE_PATH in texts:
        publish_timezone()
    log("UPDATER_WATCH %s" % " ".join(share.as_posix() for share in updater_shares(conf)))


CLAMAV_DEFS_PATH = "vivesec-matrix-clamav-defs.path"


def clamav_defs_units(conf):
    """Y1: virus definitions on an administrator's request (download or uploaded .cvd files),
    matrix_updater/clamav_defs.py as root. Set up whether or not MATRIX_UPDATE is on."""
    command = "/usr/bin/python3 -S -B %s/src/matrix_updater/clamav_defs.py" % INSTALLED_KIT.as_posix()
    return {
        "vivesec-matrix-clamav-defs.service": """[Unit]
Description=Matrix AI virus definitions on an administrator's request
After=docker.service

[Service]
Type=oneshot
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=%s request
TimeoutStartSec=1h
Nice=10
""" % command,
        CLAMAV_DEFS_PATH: """[Unit]
Description=Matrix AI virus definition requests from the administration pages

[Path]
%sMakeDirectory=yes
DirectoryMode=0755

[Install]
WantedBy=multi-user.target
""" % "".join("PathExists=%s/clamav-request.json\n" % share.as_posix() for share in updater_shares(conf)),
    }


def install_clamav_defs(conf):
    for name, text in clamav_defs_units(conf).items():
        write_file(UNIT_DIR / name, text)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", CLAMAV_DEFS_PATH)
    # restart: a new instance's folder is watched at once.
    run("systemctl", "restart", CLAMAV_DEFS_PATH)
    # Every page learns at once whether it may offer a download (MATRIX_CLAMAV_ONLINE).
    run(sys.executable, "-S", "-B", str(SRC / "matrix_updater" / "clamav_defs.py"), "publish", check=False)
    log("CLAMAV_DEFS_OK online=%s" % conf["MATRIX_CLAMAV_ONLINE"])


TIMEZONE_PATH = "vivesec-matrix-timezone.path"
TIMEZONE_TOOL = "matrix_updater/box_timezone.py"


def timezone_units(conf):
    """AI26: the box's time zone on an administrator's request (any instance's page),
    matrix_updater/box_timezone.py as root: matrix.conf MATRIX_TIMEZONE, then this kit's core phase.
    Set up whether or not MATRIX_UPDATE is on."""
    command = "/usr/bin/python3 -S -B %s/src/%s" % (INSTALLED_KIT.as_posix(), TIMEZONE_TOOL)
    return {
        "vivesec-matrix-timezone.service": """[Unit]
Description=Matrix AI time zone of the box on an administrator's request
After=docker.service

[Service]
Type=oneshot
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=%s request
# The core phase twice (the new zone, and back when it failed).
TimeoutStartSec=2h
""" % command,
        TIMEZONE_PATH: """[Unit]
Description=Matrix AI time zone requests from the administration pages

[Path]
%sMakeDirectory=yes
DirectoryMode=0755

[Install]
WantedBy=multi-user.target
""" % "".join("PathExists=%s/timezone-request.json\n" % share.as_posix() for share in updater_shares(conf)),
    }


def publish_timezone():
    """Every page learns the box's zone and whether an administrator confirmed it."""
    run(sys.executable, "-S", "-B", str(SRC / TIMEZONE_TOOL), "publish", check=False)


def install_timezone(conf):
    for name, text in timezone_units(conf).items():
        write_file(UNIT_DIR / name, text)
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", TIMEZONE_PATH)
    run("systemctl", "restart", TIMEZONE_PATH)
    publish_timezone()
    log("TIMEZONE_REQUESTS_OK (the administration pages may set the box's zone)")


def phase_updater(conf):
    for share in updater_shares(conf):
        prepare_update_share(share)
    install_clamav_defs(conf)
    install_timezone(conf)
    if conf["MATRIX_UPDATE"] == "off":
        for unit in UPDATER_UNITS:
            run("systemctl", "disable", "--now", unit, check=False)
        log("UPDATER_OFF (MATRIX_UPDATE=off; the admin page shows updates as off)")
        return
    wheels = sorted((KIT / "wheels").glob("*.whl"))
    trusted = SRC / "matrix_updater" / "trusted_root.json"
    if not wheels or not trusted.is_file():
        raise InstallError("MATRIX_UPDATE=on but this kit has no wheels/ or matrix_updater/trusted_root.json")
    # Wheels unpacked into a private folder: nothing is installed into the host's Python.
    staged = UPDATER_DIR / "lib.new"
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.namelist():
                target = (staged / member).resolve()
                if not str(target).startswith(str(staged.resolve()) + os.sep):
                    raise InstallError("%s holds a path outside its folder: %s" % (wheel.name, member))
            archive.extractall(staged)
    probe = run("/usr/bin/python3", "-S", "-c", "import tuf.ngclient, cryptography; print(tuf.__version__)",
                check=False, env=dict(os.environ, PYTHONPATH=str(staged)))
    if probe.returncode:
        raise InstallError("the updater libraries do not load:\n%s" % (probe.stderr or probe.stdout)[-1500:])
    shutil.rmtree(UPDATER_DIR / "lib.prev", ignore_errors=True)
    if UPDATER_LIB.exists():
        os.replace(UPDATER_LIB, UPDATER_DIR / "lib.prev")
    os.replace(staged, UPDATER_LIB)
    for name, text in updater_units(conf).items():
        write_file(UNIT_DIR / name, text)
    run("systemctl", "daemon-reload")
    for unit in UPDATER_UNITS:
        run("systemctl", "enable", "--now", unit)
    log("UPDATER_OK tuf %s channel=%s %s" % (probe.stdout.strip(), conf["MATRIX_UPDATE_CHANNEL"],
                                             conf["MATRIX_UPDATE_URL"]))


POWER_STATUS_TIMER = "vivesec-matrix-power-status.timer"
POWER_REQUEST_PATH = "vivesec-matrix-power-request.path"
POWER_BOOT_UNIT = "vivesec-matrix-power-boot.service"
POWER_WATCH_UNIT = "vivesec-matrix-power-watch.service"
POWER_BUTTON_UNIT = "vivesec-matrix-power-button.service"
POWER_UNITS = (POWER_STATUS_TIMER, POWER_BOOT_UNIT, POWER_REQUEST_PATH, POWER_WATCH_UNIT, POWER_BUTTON_UNIT)


def power_shares(conf):
    """Every instance's power folder: its adapter's /data/power (ADAPTER_POWER_DIR)."""
    return [instance_root(instance) / "adapter" / "power" for instance in all_instances(conf)]


def power_units(conf):
    """The host side of shutting the box down from an administration page (matrix_updater/power.py).
    Needs no library of the updater: it runs with MATRIX_UPDATE=off too."""
    command = "/usr/bin/python3 -S -B %s/src/matrix_updater/power.py" % INSTALLED_KIT.as_posix()
    return {
        "vivesec-matrix-power-status.service": """[Unit]
Description=Matrix AI box status for the administration pages

[Service]
Type=oneshot
ExecStart=%s status
TimeoutStartSec=2min
Nice=10
""" % command,
        POWER_STATUS_TIMER: """[Unit]
Description=Matrix AI box status every minute

[Timer]
OnBootSec=20s
OnUnitActiveSec=60s
AccuracySec=5s

[Install]
WantedBy=timers.target
""",
        POWER_BOOT_UNIT: """[Unit]
Description=Matrix AI power state after a start (how long the last shutdown took)
After=docker.service

[Service]
Type=oneshot
ExecStart=%s boot
TimeoutStartSec=5min

[Install]
WantedBy=multi-user.target
""" % command,
        "vivesec-matrix-power-request.service": """[Unit]
Description=Matrix AI shutdown or restart of an administrator (waits for the jobs, then systemctl)

[Service]
Type=oneshot
ExecStart=%s request
# The longest wait for the jobs (MATRIX_POWER_DRAIN_MINUTES, at most 24 hours) and some.
TimeoutStartSec=25h
""" % command,
        POWER_REQUEST_PATH: """[Unit]
Description=Matrix AI shutdown requests from the administration pages

[Path]
%sMakeDirectory=yes
DirectoryMode=0755

[Install]
WantedBy=multi-user.target
""" % "".join("PathExists=%s/request.json\n" % share.as_posix() for share in power_shares(conf)),
        # Started after docker, so stopped before it: the adapters still answer the pages.
        POWER_WATCH_UNIT: """[Unit]
Description=Matrix AI: the administration pages see any shutdown of the machine
After=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/true
ExecStop=%s stopping
TimeoutStopSec=30s

[Install]
WantedBy=multi-user.target
""" % command,
        # Not bound to the encrypted volume: with it closed, a press still powers the box off (power.py press).
        POWER_BUTTON_UNIT: """[Unit]
Description=Matrix AI power button: waits for the jobs of every instance, like the administration pages
After=systemd-logind.service

[Service]
# The lock keeps logind from powering off at once; it goes with this process, and logind takes the button back.
ExecStart=/usr/bin/systemd-inhibit --what=handle-power-key --mode=block --who=vivesec-matrix-power "--why=The power button waits for the running jobs" %s button
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
""" % command,
    }


def watch_instance_power(conf):
    """After `--instance`: the new instance's page gets the status and may shut the box down too."""
    path_unit = UNIT_DIR / POWER_REQUEST_PATH
    if not (UNIT_DIR / POWER_STATUS_TIMER).is_file():
        return
    for share in power_shares(conf):
        prepare_update_share(share)
    write_file(path_unit, power_units(conf)[POWER_REQUEST_PATH])
    run("systemctl", "daemon-reload")
    if conf["MATRIX_POWER_CONTROL"] == "on":
        run("systemctl", "restart", POWER_REQUEST_PATH)
    run("systemctl", "start", "vivesec-matrix-power-status.service", check=False)
    log("POWER_WATCH %s" % " ".join(share.as_posix() for share in power_shares(conf)))


def phase_power(conf):
    for share in power_shares(conf):
        prepare_update_share(share)
    for name, text in power_units(conf).items():
        write_file(UNIT_DIR / name, text)
    run("systemctl", "daemon-reload")
    # The status always: with MATRIX_POWER_CONTROL=off the page shows it and says shutting down is off.
    for unit in (POWER_STATUS_TIMER, POWER_BOOT_UNIT):
        run("systemctl", "enable", unit)
    run("systemctl", "start", POWER_STATUS_TIMER)
    run("systemctl", "enable", "--now", POWER_WATCH_UNIT)
    if conf["MATRIX_POWER_BUTTON"] == "off":
        run("systemctl", "disable", "--now", POWER_BUTTON_UNIT, check=False)
    else:
        run("systemctl", "enable", POWER_BUTTON_UNIT)
        # A new power.py is read by the running watcher only after a restart.
        run("systemctl", "restart", POWER_BUTTON_UNIT)
    if conf["MATRIX_POWER_CONTROL"] == "off":
        run("systemctl", "disable", "--now", POWER_REQUEST_PATH, check=False)
    else:
        run("systemctl", "enable", "--now", POWER_REQUEST_PATH)
    run("systemctl", "start", "vivesec-matrix-power-status.service", check=False)
    log("POWER_OK control=%s drain=%dmin button=%s" % (conf["MATRIX_POWER_CONTROL"], conf["MATRIX_POWER_DRAIN_MINUTES"],
                                                        conf["MATRIX_POWER_BUTTON"]))


def video_inspect(field):
    # Never inspect Config.Env: it contains the video key.
    templates = {"host": "{{json .HostConfig}}", "networks": "{{json .NetworkSettings.Networks}}",
                 "mounts": "{{json .Mounts}}", "pid": "{{.State.Pid}}", "user": "{{.Config.User}}"}
    result = run("docker", "inspect", "-f", templates[field], VIDEO_CONTAINER, check=False)
    if result.returncode:
        raise ValueError("video container inspect failed")
    return result.stdout.strip()


def video_uses_host_netns(pid):
    actual = os.stat("/proc/%d/ns/net" % pid)
    host = os.stat("/proc/1/ns/net")
    return (actual.st_dev, actual.st_ino) == (host.st_dev, host.st_ino)


def video_isolation_problems(conf):
    """Check the live namespace and the persistent Docker recipe; do not infer isolation from a bridge."""
    problems = []
    try:
        host = json.loads(video_inspect("host"))
        networks = json.loads(video_inspect("networks")) or {}
        mounts = json.loads(video_inspect("mounts")) or []
        pid = int(video_inspect("pid"))
        user = video_inspect("user")
        if host.get("NetworkMode") != "none" or set(networks) != {"none"}:
            problems.append("network mode is not exclusively none")
        if any((network.get("IPAddress") or network.get("GlobalIPv6Address"))
               for network in networks.values()):
            problems.append("container has an external IP address")
        if host.get("PortBindings") or host.get("Privileged") or host.get("PidMode") == "host":
            problems.append("unexpected host access or Docker published port")
        if (host.get("CapAdd") or []) or "ALL" not in (host.get("CapDrop") or []):
            problems.append("capabilities are not all dropped")
        if not any(item.startswith("no-new-privileges") for item in host.get("SecurityOpt") or []):
            problems.append("no-new-privileges is missing")
        if not host.get("ReadonlyRootfs") or user not in ("65534:65534",):
            problems.append("container root is writable or its user is wrong")
        tmp = (host.get("Tmpfs") or {}).get("/tmp", "")
        if not all(flag in tmp.split(",") for flag in ("rw", "nosuid", "nodev")):
            problems.append("private tmpfs is missing or unsafe")
        if (host.get("Memory") != VIDEO_MEMORY or host.get("PidsLimit") != 512 or
                host.get("NanoCpus") != conf["MATRIX_VIDEO_THREADS"] * 1000000000):
            problems.append("container resource limits differ")
        if (host.get("RestartPolicy") or {}).get("Name") != "unless-stopped":
            problems.append("container restart policy differs")
        if len(mounts) != 1 or mounts[0].get("Destination") != "/data" or \
                os.path.realpath(mounts[0].get("Source") or "/") != \
                os.path.realpath(video_data(video_instance(conf))) or not mounts[0].get("RW"):
            problems.append("container mounts differ")
        if pid <= 1:
            problems.append("container is not running")
        elif video_uses_host_netns(pid):
            problems.append("container shares the host network namespace")
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError):
        problems.append("could not inspect the video isolation")
    # The interface check covers IPv4 and IPv6, including routes that a selection of failed
    # connection probes alone could miss. Probes additionally exercise live host/LAN/internet access.
    ports = {conf["MATRIX_GPU_GATE_PORT"], conf["MATRIX_AUTH_PORT"], conf["MATRIX_RAG_PORT"],
             conf["MATRIX_ADAPTER_PORT"]}
    for instance in all_instances(conf):
        ports.update((instance["MATRIX_RAG_PORT"], instance["MATRIX_ADAPTER_PORT"]))
        if instance["integration"] == PAIRED:
            ports.add(instance["MATRIX_TLS_PORT"])
    if conf.get("MODEL_SERVER") == "vllm":
        ports.update((conf["MATRIX_EMBED_PORT"], conf["MATRIX_LLM_PORT"]))
    if conf.get("MATRIX_OLLAMA_PORT"):
        ports.add(conf["MATRIX_OLLAMA_PORT"])
    else:
        match = re.search(r":(\d+)$", conf["MATRIX_OLLAMA_URL"])
        if match:
            ports.add(int(match.group(1)))
    targets = [("127.0.0.1", port) for port in sorted(ports)]
    targets += [("::1", port) for port in sorted(ports)]
    targets += [(address, port) for address in lan_addresses() for port in sorted(ports)]
    targets += [("1.1.1.1", 443), ("192.0.2.1", 443), ("2606:4700:4700::1111", 443)]
    script = """import json, os, socket, sys
if sorted(os.listdir('/sys/class/net')) != ['lo']: sys.exit(1)
for host, port in json.loads(sys.argv[1]):
    try:
        s = socket.socket(socket.AF_INET6 if ':' in host else socket.AF_INET)
    except OSError:
        continue
    try:
        s.settimeout(0.25)
        try:
            if s.connect_ex((host, port)) == 0: sys.exit(2)
        except OSError:
            pass
    finally: s.close()
"""
    probe = run("docker", "exec", VIDEO_CONTAINER, "python", "-c", script, json.dumps(targets), check=False)
    if probe.returncode:
        problems.append("live interface and outbound connection probe failed")
    return problems


def verify_video(conf, check):
    instance = video_instance(conf)
    if instance is None:
        check("video container absent when off",
              run("docker", "container", "inspect", VIDEO_CONTAINER, check=False).returncode != 0)
        for item in all_instances(conf):
            value = container_env(container_name(item, "adapter"), "ADAPTER_VIDEO")
            check("%s adapter has video off" % item["id"], value in (None, "", "off"))
        return
    status = http_status("http://127.0.0.1:%d/health" % conf["MATRIX_VIDEO_PORT"], timeout=10)[0]
    check("video loopback /health", status == 200, status)
    listeners = run("ss", "-Hltn", "sport = :%d" % conf["MATRIX_VIDEO_PORT"], check=False)
    addresses = [line.split()[3] for line in listeners.stdout.splitlines() if len(line.split()) >= 4]
    check("video ingress listens only on host loopback",
          listeners.returncode == 0 and addresses == ["127.0.0.1:%d" % conf["MATRIX_VIDEO_PORT"]],
          ", ".join(addresses))
    check("video image", runs_image(VIDEO_CONTAINER, VIDEO_IMAGE + ":latest"))
    problems = video_isolation_problems(conf)
    check("video network-none isolation and live outbound probes", not problems, "; ".join(problems))
    unit_path = UNIT_DIR / VIDEO_UNIT
    unit_ok = (unit_path.is_file() and not unit_path.is_symlink() and
               unit_path.read_text(encoding="utf-8") == video_proxy_unit(conf) and
               unit_enabled(VIDEO_UNIT) and unit_active(VIDEO_UNIT))
    check("video loopback ingress enabled for boot and Docker restart", unit_ok)
    proxy_source = SRC / "scripts" / "spark" / "video_proxy.py"
    try:
        proxy_stat = os.lstat(VIDEO_PROXY)
        proxy_ok = (stat.S_ISREG(proxy_stat.st_mode) and proxy_stat.st_uid == 0 and
                    stat.S_IMODE(proxy_stat.st_mode) == 0o755 and
                    VIDEO_PROXY.read_bytes() == proxy_source.read_bytes())
    except OSError:
        proxy_ok = False
    check("video ingress program matches the kit", proxy_ok)
    secret = None
    try:
        data = os.lstat(video_data(instance))
        key = os.lstat(video_key(instance))
        env = os.lstat(video_env_file(instance))
        private = (stat.S_ISDIR(data.st_mode) and data.st_uid == 65534 and
                   stat.S_IMODE(data.st_mode) == 0o700 and
                   all(stat.S_ISREG(item.st_mode) and item.st_uid == 0 and
                       stat.S_IMODE(item.st_mode) == 0o600 for item in (key, env)))
        if private:
            secret = video_key(instance).read_text(encoding="ascii").strip()
            private = (bool(re.fullmatch(r"[0-9a-f]{64}", secret)) and
                       video_env_file(instance).read_text(encoding="ascii") == "VIDEO_KEY=" + secret + "\n")
    except (OSError, UnicodeError):
        private = False
    check("video data and key permissions", private)
    if private:
        script = """import hmac, os, sys
names = ('VIDEO_HOST', 'VIDEO_PORT', 'VIDEO_THREADS', 'VIDEO_MAX_BYTES', 'VIDEO_MAX_SECONDS')
valid = all(os.environ.get(name) == value for name, value in zip(names, sys.argv[1:]))
valid = valid and hmac.compare_digest(os.environ.get('VIDEO_KEY', ''), sys.stdin.read().strip())
sys.exit(0 if valid else 1)
"""
        live = run("docker", "exec", "-i", VIDEO_CONTAINER, "python", "-c", script,
                   "127.0.0.1", "8087", str(conf["MATRIX_VIDEO_THREADS"]),
                   str(video_limits(conf)[0]), str(video_limits(conf)[1]), input_text=secret, check=False)
        settings_ok = live.returncode == 0
    else:
        settings_ok = False
    check("video runtime settings and private key match", settings_ok)
    adapter = container_name(instance, "adapter")
    expected = {"ADAPTER_VIDEO": "on",
                "ADAPTER_VIDEO_URL": "http://127.0.0.1:%d" % conf["MATRIX_VIDEO_PORT"],
                "ADAPTER_VIDEO_KEY_FILE": "/run/aibox-video/video.key", "ADAPTER_VIDEO_DIR": "/data/videos",
                "ADAPTER_VIDEO_MAX_BYTES": str(video_limits(conf)[0]),
                "ADAPTER_VIDEO_MAX_SECONDS": str(video_limits(conf)[1])}
    check("selected adapter has video wiring and matching limits",
          all(container_env(adapter, name) == value for name, value in expected.items()))
    for other in all_instances(conf):
        if other["id"] != instance["id"]:
            value = container_env(container_name(other, "adapter"), "ADAPTER_VIDEO")
            check("%s adapter has video off" % other["id"], value in (None, "", "off"))
    mounts = run("docker", "container", "inspect", "-f", "{{json .Mounts}}", adapter, check=False)
    try:
        entries = json.loads(mounts.stdout) if mounts.returncode == 0 else []
        key_mount = any(item.get("Destination") == "/run/aibox-video/video.key" and not item.get("RW", True) and
                        os.path.realpath(item.get("Source") or "/") == os.path.realpath(video_key(instance))
                        for item in entries)
    except (TypeError, ValueError):
        key_mount = False
    check("selected adapter has the read-only video key mount", key_mount)
    problem = video_clamav_problem(conf)
    check("configured ClamAV limit covers video", not problem, problem or "")
    def clam_bytes(raw):
        match = re.fullmatch(r"([0-9]+)([KMG]?)", str(raw or "").upper())
        return int(match.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[match.group(2)] \
            if match else 0
    actual_limits = [clam_bytes(container_env("vivesec-clamav", key))
                     for key in ("CLAMD_CONF_StreamMaxLength", "CLAMD_CONF_MaxFileSize", "CLAMD_CONF_MaxScanSize")]
    check("running ClamAV limits cover video", min(actual_limits) >= video_limits(conf)[0],
          ", ".join(str(item) for item in actual_limits))


def verify_vllm(conf, check):
    check("vLLM supervisor active and enabled", unit_active(VLLM_UNIT) and unit_enabled(VLLM_UNIT))
    path = UNIT_DIR / VLLM_UNIT
    check("vLLM supervisor matches the kit", path.is_file() and path.read_text(encoding="utf-8") == vllm_start_unit(conf))
    program = OPT / "vllm" / "start.py"
    check("vLLM supervisor program matches the kit", program.is_file() and program.read_bytes() == (HERE / "vllm_start.py").read_bytes())
    check("Ollama stopped", not container_running(OLLAMA_CONTAINER))
    ollama = inspect_container(OLLAMA_CONTAINER)
    check("Ollama cannot restart at boot", not ollama or ollama.get("HostConfig", {}).get("RestartPolicy", {}).get("Name") == "no")
    info = kit_info()
    image_id = kit_images(info).get("vivesec-vllm")
    image = release_image("vivesec-vllm", image_id) if image_id else None
    pins = kit_models(info)
    for name, port in zip(VLLM_CONTAINERS, (conf["MATRIX_EMBED_PORT"], conf["MATRIX_LLM_PORT"])):
        running = inspect_container(name)
        check(name + " running, restart=no", bool(running and running.get("State", {}).get("Running") is True
              and running.get("HostConfig", {}).get("RestartPolicy", {}).get("Name") == "no"))
        served = "bge-m3" if name == VLLM_CONTAINERS[0] else "qwen4:35b-a3b"
        pin = next((pin for pin in pins if pin["name"] == vllm_models.pin_name(vllm_models.MODELS[served])), None)
        matches = False
        if image and pin:
            _, args, command = vllm_container_spec(conf, served, pin)
            matches = vllm_matches(running, image, args, command, vllm_signature(image, args, command, pin))
        check(name + " release image, arguments and model pin", matches)
        listeners = run("ss", "-Hltn", "sport = :%d" % port, check=False)
        addresses = [line.split()[3] for line in listeners.stdout.splitlines() if len(line.split()) >= 4]
        check(name + " loopback only", listeners.returncode == 0 and addresses == ["127.0.0.1:%d" % port], ", ".join(addresses))
    for label, kwargs in (("vLLM model names, chat, JSON schema, tool call and 1024-d embedding", {}),
                          ("GPU gate model names, JSON schema, tool call and embedding routes",
                           {"llm_url": gate_url(conf), "embedding_url": gate_url(conf)})):
        try:
            vllm_probes(conf, **kwargs)
            check(label, True)
        except InstallError as exc:
            check(label, False, str(exc))
    check("GPU gate active and enabled", unit_active(GATE_UNIT) and unit_enabled(GATE_UNIT))
    check("GPU gate slots", gate_slots_running(conf) == conf["MATRIX_GPU_GATE_SLOTS"])
    result = run("systemctl", "show", GATE_UNIT, "--property=Environment", "--value", check=False)
    environment = shlex.split(result.stdout)
    check("GPU gate upstreams", result.returncode == 0 and
          "MATRIX_GPU_GATE_UPSTREAM=http://127.0.0.1:%d" % conf["MATRIX_LLM_PORT"] in environment and
          "MATRIX_GPU_GATE_EMBED_UPSTREAM=http://127.0.0.1:%d" % conf["MATRIX_EMBED_PORT"] in environment)
    for instance in selected_instances(conf):
        adapter = container_name(instance, "adapter")
        rag = container_name(instance, "rag")
        check(instance["id"] + " OpenAI adapter through gate", container_env(adapter, "ADAPTER_LLM_API") == "openai"
              and container_env(adapter, "OLLAMA_URL") == gate_url(conf))
        check(instance["id"] + " OpenAI embedding wiring", container_env(rag, "VIVESEC_EMBED_API") == "openai"
              and container_env(rag, "OLLAMA_URL") == "http://127.0.0.1:%d" % conf["MATRIX_EMBED_PORT"]
              and container_env(rag, "VIVESEC_BACKEND") == "ollama")
        status, body = http_status("http://127.0.0.1:%d/health" % instance["MATRIX_RAG_PORT"])
        try:
            reembedding = json.loads(body).get("reembedding") if status == 200 else None
        except (ValueError, AttributeError):
            reembedding = None
        log("INFO %s RAG re-embedding: %s" % (instance["id"], json.dumps(reembedding)))
    if conf["MATRIX_GRAPH"] == "on":
        check("graph OpenAI through adapter broker", container_env("vivesec-graph", "GRAPH_LLM_API") == "openai"
              and container_env("vivesec-graph", "GRAPH_LLM_URL") == "http://127.0.0.1:%d" % conf["MATRIX_BROKER_PORT"])


def phase_verify(conf):
    license_warning(conf)
    checks = []

    def check(name, ok, detail=""):
        checks.append(ok)
        log("%s %s%s" % ("PASS" if ok else "FAIL", name, (" (%s)" % detail) if detail else ""))

    selected = selected_instances(conf)
    for warning in timezone_warnings(
            conf, selected, host_timezone(),
            lambda instance: container_env(container_name(instance, "adapter"), "TZ")):
        log("WARNING time zone: " + warning)
    if conf["MATRIX_PARTNER"] == "absent":
        left = partner_units_left()
        check("no Dokumentum AI unit runs or starts at boot (MATRIX_PARTNER=absent)", not left, ", ".join(left))
    for instance in selected:
        prefix = "" if instance["id"] == MAIN else "%s: " % instance["id"]
        first = len(checks)
        stale = stale_services(instance)
        check(prefix + "rag, adapter and ui run this kit's images", not stale,
              "%s on another image" % ", ".join(stale) if stale else "")
        rag = http_status("http://127.0.0.1:%d/health" % instance["MATRIX_RAG_PORT"])[0]
        check(prefix + "rag /health", rag == 200, rag)
        adapter = "http://127.0.0.1:%d/api/v1" % instance["MATRIX_ADAPTER_PORT"]
        status = http_status(adapter + "/version")[0]
        check(prefix + "adapter /api/v1/version", status == 200, status)
        probe = {"VVS-User": "probe", "VVS-Drive": "L3N0b3JhZ2UvZHJpdmVzL3Byb2JlLw=="}
        if instance["integration"] == PAIRED:
            # Off the mutual TLS listener a header names nobody: the web channel signs in with a token.
            status = http_status(adapter + "/ui/scope", headers=dict(probe, **{"X-Forwarded-For": "192.0.2.1"}))[0]
            check(prefix + "adapter ignores VVS headers on the web channel (token required)", status == 401, status)
            status = http_status(adapter + "/index/get/children", method="POST", headers=probe, body=b"{}")[0]
            check(prefix + "adapter serves the ViVeSecBox index over mutual TLS only", status == 403, status)
            status, body = http_status(adapter + "/ui-version")
            shown = body.decode("utf-8", "replace").strip()
            check(prefix + "adapter names the tile's UI version %s" % instance["ui_version"],
                  status == 200 and shown == instance["ui_version"], "%s %s" % (status, shown))
            status = http_status(adapter + "/ui/app/manifest")[0]
            check(prefix + "adapter serves the Office AI bundle over mutual TLS only", status == 404, status)
            if (OPT / OFFICE_APP / "manifest.json").is_file():
                problem = office_app_problem(OPT / OFFICE_APP)
                check(prefix + "the Office AI bundle matches its manifest", not problem, problem)
            if (paired_pki(instance) / "initialized").is_file():
                status = tls_status(instance["MATRIX_TLS_PORT"], "/api/v1/version")
                check(prefix + "adapter mutual TLS :%d refuses a client without a certificate"
                      % instance["MATRIX_TLS_PORT"], status == 0, status)
            else:
                log("%snot paired yet: the mutual TLS port :%d opens when the ViVeSecBox pairs (init/commit)"
                    % (prefix, instance["MATRIX_TLS_PORT"]))
        else:
            status = http_status(adapter + "/ui/scope", headers=probe)[0]
            check(prefix + "adapter refuses a call without a token", status == 401, status)
        if instance["id"] == MAIN:
            status = http_status("http://127.0.0.1:%d/auth/health" % conf["MATRIX_AUTH_PORT"])[0]
            check("auth /auth/health", status == 200, status)
        status = http_status("http://127.0.0.1:%d/login" % instance["MATRIX_UI_PORT"])[0]
        check(prefix + "ui /login (loopback)", status == 200, status)
        own = checks[first:]
        log("INSTANCE_CHECKS %s %d/%d" % (instance["id"], own.count(True), len(own)))
    if not conf.get("ONLY_INSTANCE") or conf["MATRIX_VIDEO"] == conf.get("ONLY_INSTANCE"):
        verify_video(conf, check)
    if not any(instance["id"] == MAIN for instance in selected):
        # The rest is the machine's, installed with the first instance; its sign-in serves this one too.
        status = http_status("http://127.0.0.1:%d/auth/health" % conf["MATRIX_AUTH_PORT"])[0]
        check("auth /auth/health", status == 200, status)
        if not all(checks):
            raise InstallError("verify: %d check(s) failed" % checks.count(False))
        log("INSTANCE_READY %s %d checks" % (" ".join(instance["id"] for instance in selected), len(checks)))
        return
    gateway = "http://127.0.0.1:%d/api/v1/matrix/init" % conf["MATRIX_GATEWAY_PORT"]
    status = http_status(gateway, headers={"VVS-User": "probe"})[0]
    check("gateway refuses a caller without the forward key", status == 403, status)
    forward_key = (ROOT / "secrets" / "tunnel-forward.key").read_text().strip()
    # A VVS-User the auth service refuses by its form: a valid one would get a
    # user of its own with AUTH_TUNNEL_AUTOCREATE.
    status = http_status(gateway, headers={"X-Matrix-Forward-Key": forward_key, "X-Matrix-Client-Verify": "SUCCESS",
                                           "VVS-User": INSTALL_PROBE})[0]
    check("gateway asks the auth service (malformed probe -> 400)", status == 400, status)
    app = "http://127.0.0.1:%d/api/v1/matrix/app/manifest" % conf["MATRIX_GATEWAY_PORT"]
    status = http_status(app, headers={"X-Matrix-Forward-Key": forward_key, "X-Matrix-Client-Verify": "SUCCESS"})[0]
    check("gateway serves the bootloader app manifest", status == 200, status)
    if conf["MATRIX_GRAPH"] == "on":
        status = http_status("http://127.0.0.1:%d/health" % conf["MATRIX_GRAPH_PORT"], timeout=10)[0]
        check("graph /health", status == 200, status)
        status = http_status("http://127.0.0.1:%d/health" % conf["MATRIX_BROKER_PORT"], timeout=10)[0]
        check("adapter GPU broker /health", status == 200, status)
    if conf["MATRIX_DECK_RENDER"] == "on":
        status = http_status(deck_render_url(conf) + "/health", timeout=10)[0]
        check("deck renderer /health", status == 200, status)
    verify_superagent(conf, check)
    if conf.get("MODEL_SERVER") == "vllm":
        verify_vllm(conf, check)
    else:
        models = ollama_models(conf["MATRIX_OLLAMA_URL"])
        if conf["MATRIX_OLLAMA"] == "own":
            check("own Ollama %s running" % OLLAMA_CONTAINER, container_running(OLLAMA_CONTAINER))
            parallel = container_env(OLLAMA_CONTAINER, "OLLAMA_NUM_PARALLEL")
            check("own Ollama serves %d requests at once (--only ollama)" % conf["MATRIX_GPU_GATE_SLOTS"],
                  parallel == str(conf["MATRIX_GPU_GATE_SLOTS"]), parallel)
        check("GPU gate %s active and enabled" % GATE_UNIT, unit_active(GATE_UNIT) and unit_enabled(GATE_UNIT))
        status = http_status(gate_url(conf) + "/health")[0]
        check("GPU gate /health", status == 200, status)
        slots = gate_slots_running(conf)
        check("GPU gate runs %d slots (--only gate)" % conf["MATRIX_GPU_GATE_SLOTS"],
              slots == conf["MATRIX_GPU_GATE_SLOTS"], slots)
        check("GPU gate passes the model list", bool(ollama_models(gate_url(conf))))
        status = http_status(gate_url(conf) + "/api/pull", method="POST", body=b'{"model": "x"}')[0]
        check("GPU gate refuses model management (/api/pull)", status == 404, status)
        check("%s Ollama lists %s and %s" % (conf["MATRIX_OLLAMA"], conf["MATRIX_GEN_MODEL"], conf["MATRIX_EMBED_MODEL"]),
              all(model_digest(models, conf[key])[0] for key in ("MATRIX_GEN_MODEL", "MATRIX_EMBED_MODEL")))
        levels = think_levels(conf)
        if levels:
            # An unknown level name gets the model's default level (qwen4: high), not an error.
            offered = model_think_values(conf["MATRIX_OLLAMA_URL"], conf["MATRIX_GEN_MODEL"]) or []
            for level in sorted(levels):
                check("%s offers the thinking level %s" % (conf["MATRIX_GEN_MODEL"], level), level in offered,
                      offered)
    if conf["MATRIX_TUNNEL_PKI"] == "partner-dev" and not unit_active(PARTNER_ADAPTER_UNIT):
        # The front follows the Dokumentum AI pairing and stays closed without it (pki-sync):
        # the Matrix itself is installed, only the ViVeSecBox cannot reach it now.
        log("WARNING tunnel front closed: %s is not running, so there is no pairing key to reuse "
            "(MATRIX_TUNNEL_PKI=partner-dev); the ViVeSecBox reaches the Matrix once it runs again"
            % PARTNER_ADAPTER_UNIT)
    elif conf["MATRIX_TUNNEL_PKI"] == "paired" and not (paired_pki(paired_instance(conf)) / "initialized").is_file():
        log("WARNING tunnel front closed: instance %s is not paired yet (MATRIX_TUNNEL_PKI=paired); the ViVeSecBox "
            "reaches the Matrix once it paired with it" % paired_instance(conf)["id"])
    elif conf["MATRIX_TUNNEL_PKI"] != "off":
        front_ok = unit_active("vivesec-matrix-front.service")
        check("tunnel front active on :%d" % conf["MATRIX_TUNNEL_PORT"], front_ok)
        if front_ok:
            presented = front_certificate(conf["MATRIX_TUNNEL_PORT"])
            check("front presents the tunnel certificate", presented == pem_fingerprint(FRONT_PKI / "server.crt"),
                  presented[:16])
            status = tls_status(conf["MATRIX_TUNNEL_PORT"], "/api/v1/matrix/init", {"VVS-User": "probe"})
            check("front refuses a client without a certificate", status in (0, 400), status)
    if conf.get("MATRIX_WEB_PORT"):
        verify_web(conf, check)
    verify_firewall(conf, check)
    if (UNIT_DIR / CLAMAV_DEFS_PATH).is_file():
        check("%s active" % CLAMAV_DEFS_PATH, unit_active(CLAMAV_DEFS_PATH))
    if (UNIT_DIR / TIMEZONE_PATH).is_file():
        check("%s active" % TIMEZONE_PATH, unit_active(TIMEZONE_PATH))
    if conf["MATRIX_UPDATE"] == "on":
        for unit in UPDATER_UNITS:
            check("%s active" % unit, unit_active(unit))
    check("%s active" % POWER_STATUS_TIMER, unit_active(POWER_STATUS_TIMER))
    check("%s enabled" % POWER_BOOT_UNIT, unit_enabled(POWER_BOOT_UNIT))
    check("%s active" % POWER_WATCH_UNIT, unit_active(POWER_WATCH_UNIT))
    if conf["MATRIX_POWER_BUTTON"] == "on":
        check("%s active" % POWER_BUTTON_UNIT, unit_active(POWER_BUTTON_UNIT))
    if conf["MATRIX_POWER_CONTROL"] == "on":
        check("%s active" % POWER_REQUEST_PATH, unit_active(POWER_REQUEST_PATH))
    if conf["MATRIX_VAULT"] == "on":
        check("%s is on the encrypted volume" % ROOT,
              ROOT.is_symlink() and os.path.ismount(VAULT_MOUNT)
              and ROOT.resolve().is_relative_to(VAULT_MOUNT))
        check("%s enabled" % VAULT_UNIT,
              run("systemctl", "is-enabled", "--quiet", VAULT_UNIT, check=False).returncode == 0)
        check("no vault drop-in on a timer or path unit (ordering cycle)",
              not any((UNIT_DIR / (unit + ".d") / VAULT_DROPIN).exists() for unit in VAULT_TRIGGERS))
        unbound = [unit for unit in VAULT_DEPENDENTS if (UNIT_DIR / unit).exists()
                   and not (UNIT_DIR / (unit + ".d") / VAULT_DROPIN).is_file()]
        check("every installed service waits for the encrypted volume", not unbound, " ".join(unbound))
    if not all(checks):
        raise InstallError("verify: %d check(s) failed" % checks.count(False))
    log("MATRIX_READY %d checks" % len(checks))


# ---------------------------------------------------------------- driver

PHASE_FUNCTIONS = {"preflight": phase_preflight, "firewall": phase_firewall, "vault": phase_vault,
                   "ollama": phase_ollama, "gate": phase_gate,
                   "dirs": phase_dirs,
                   "images": phase_images,
                   "clamav": phase_clamav, "render": phase_render, "video": phase_video,
                   "auth": phase_auth, "graph": phase_graph,
                   "core": phase_core, "superagent": phase_superagent,
                   "tunnel": phase_tunnel, "web": phase_web, "updater": phase_updater, "power": phase_power,
                   "verify": phase_verify}


def done_phases():
    return set(STATE_FILE.read_text().split()) if STATE_FILE.is_file() else set()


def mark_done(phase):
    done = done_phases() | {phase}
    write_file(STATE_FILE, "\n".join(sorted(done)) + "\n", 0o600)


def status(conf):
    names = [container_name(instance, service) for instance in conf["INSTANCES"] for service in INSTANCE_SERVICES]
    for name in ("vivesec-rag", "vivesec-adapter", "vivesec-ui", "vivesec-auth", "vivesec-clamav",
                 "vivesec-neo4j", "vivesec-graph", DECK_RENDER_CONTAINER, VIDEO_CONTAINER, SUPERAGENT_CONTAINER, OLLAMA_CONTAINER, *VLLM_CONTAINERS,
                 *names):
        result = run("docker", "container", "inspect", "-f", "{{.State.Status}} {{.Config.Image}}", name, check=False)
        print("%-24s %s" % (name, result.stdout.strip() if result.returncode == 0 else "absent"))
    for unit in (GATE_UNIT, VLLM_UNIT, VIDEO_UNIT, SUPERAGENT_UNIT, "vivesec-matrix-tunnel.service", "vivesec-matrix-front.service",
                 "vivesec-matrix-pki-sync.timer", WEB_UNIT, WEB_REFRESH_TIMER, HOST_FIREWALL_UNIT, HOST_FIREWALL_LAN_TIMER,
                 *UPDATER_UNITS, *POWER_UNITS):
        print("%-34s %s" % (unit, run("systemctl", "is-active", unit, check=False).stdout.strip()))
    print("phases done: %s" % " ".join(phase for phase in PHASES if phase in done_phases()))
    print("tunnel: pki=%s firewall=%s port=%d" % (conf["MATRIX_TUNNEL_PKI"], conf["MATRIX_TUNNEL_FIREWALL"],
                                                 conf["MATRIX_TUNNEL_PORT"]))
    print("firewall: %s%s" % (conf["MATRIX_FIREWALL"], " " + firewall_summary(conf, lan_networks())
                              if conf["MATRIX_FIREWALL"] == "on" else ""))
    if conf.get("MATRIX_WEB_PORT"):
        print("web: https port=%d pki=%s names=%s" % (conf["MATRIX_WEB_PORT"], conf["MATRIX_WEB_PKI"],
                                                     " ".join(conf["MATRIX_WEB_DNS"] + conf["MATRIX_WEB_IPS"])))
    else:
        print("web: off (MATRIX_WEB_PORT unset)")
    print("model server: %s" % conf.get("MODEL_SERVER", "ollama"))
    print("ollama: %s %s" % (conf["MATRIX_OLLAMA"], conf["MATRIX_OLLAMA_URL"]))
    print("video: %s port=%d threads=%d" % (conf["MATRIX_VIDEO"], conf["MATRIX_VIDEO_PORT"],
                                            conf["MATRIX_VIDEO_THREADS"]))
    print("viveflow: %s port=%d tls=%s web search %s" % (
        conf["MATRIX_SUPERAGENT"], conf["MATRIX_SUPERAGENT_PORT"], conf["MATRIX_SUPERAGENT_TLS_PORT"] or "off",
        conf["MATRIX_SUPERAGENT_WEB_SEARCH"]))
    print("gpu gate: %s slots=%d max_task=%d max_background=%d grace=%ss max_wait=%ss heavy_workers=%d" % (
        gate_url(conf), conf["MATRIX_GPU_GATE_SLOTS"], conf["MATRIX_GPU_GATE_MAX_TASK"],
        conf["MATRIX_GPU_GATE_MAX_BACKGROUND"], conf["MATRIX_GPU_GATE_GRACE"], conf["MATRIX_GPU_GATE_MAX_WAIT"],
        conf["MATRIX_HEAVY_WORKERS"]))
    print("dokumentum ai: %s" % conf["MATRIX_PARTNER"])
    print("time zone: %s (MATRIX_TIMEZONE=%s, host %s)" % (
        box_timezone(conf) or "UTC", conf.get("MATRIX_TIMEZONE") or "-", host_timezone() or "?"))
    for instance in all_instances(conf):
        paired = ""
        if instance["integration"] == PAIRED:
            paired = " tls=%d discovery=%s ui-version=%s office-app=%s %s" % (
                instance["MATRIX_TLS_PORT"], instance["discovery"], instance["ui_version"],
                "yes" if (OPT / OFFICE_APP / "manifest.json").is_file() else "no",
                "paired" if (paired_pki(instance) / "initialized").is_file() else "not paired")
        print("instance %s: %s rag=%d adapter=%d ui=%d%s %s" % (
            instance["id"], instance["integration"], instance["MATRIX_RAG_PORT"], instance["MATRIX_ADAPTER_PORT"],
            instance["MATRIX_UI_PORT"], paired, instance_root(instance)))


def run_phases(args):
    """The phases of this run. --instance runs only what acts on that instance (after the preflight and
    the firewall, which follows the ports of every instance) and leaves the other machine services alone."""
    if not args.instance:
        return [args.only] if args.only else list(PHASES)
    if args.only and args.only not in ("preflight", "firewall") + INSTANCE_PHASES:
        raise InstallError("--instance runs only preflight, firewall, %s; %s is the machine's"
                           % (", ".join(INSTANCE_PHASES), args.only))
    return [args.only] if args.only else ["preflight", "firewall"] + list(INSTANCE_PHASES)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Matrix AI on a DGX Spark (E07 M1)")
    parser.add_argument("command", nargs="?", default="install", choices=("install", "status", "models", "web-refresh"),
                        help="models: only download the release's pinned models the box lacks; web-refresh: "
                             "a new web certificate when the box's addresses changed (its timer)")
    parser.add_argument("--kit", metavar="KIT_TGZ", help="models: the pins of this release kit (the updater's "
                                                         "downloaded one) instead of the installed kit's")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--check", action="store_true", help="preflight only")
    parser.add_argument("--status", action="store_true", help="show status")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", choices=PHASES)
    parser.add_argument("--instance", metavar="NAME",
                        help="only this instance (%s = the first one): its dirs, core and verify" % MAIN)
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(PHASES))
        return 0
    try:
        conf = load_settings()
        if args.command == "status" or args.status:
            status(conf)
            return 0
        if args.command == "web-refresh":
            web_refresh(conf)
            return 0
        if args.instance:
            if args.instance not in [instance["id"] for instance in all_instances(conf)]:
                raise InstallError("--instance %s: not in MATRIX_INSTANCES (%s)" % (
                    args.instance, " ".join(instance["id"] for instance in all_instances(conf))))
            if args.resume:
                raise InstallError("--instance and --resume do not go together: an instance's phases are cheap "
                                   "to repeat and are not recorded")
            conf["ONLY_INSTANCE"] = args.instance
        if os.geteuid() != 0:
            raise InstallError("run as root (sudo)")
        if args.command == "models":
            fetch_release_models(conf, args.kit)
            return 0
        if args.check:
            phase_preflight(conf)
            return 0
        phases = run_phases(args)
        skip = done_phases() if args.resume else set()
        for phase in phases:
            if phase in skip and phase not in ("preflight", "firewall", "verify"):
                log("SKIP %s (done)" % phase)
                continue
            log("PHASE %s" % phase)
            PHASE_FUNCTIONS[phase](conf)
            if not args.instance:
                mark_done(phase)
    except InstallError as e:
        log("ERROR %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
