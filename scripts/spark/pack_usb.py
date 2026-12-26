#!/usr/bin/env python3
"""Put an AI Box release's installer together: one zip to download, or the stick itself (E07).

Online (the Spark fetches the images from the update channel; a few MB):

    python3 pack_usb.py --kit /var/tmp/matrix-26.12.1.1/matrix-kit.tgz --conf my-box.conf \\
        --out aibox-usb-26.12.1.1.zip

Offline (everything on the stick, no internet on the Spark): the release comes from a copy of the
update repository (the folder matrix_repo.py publishes, any copy of its static files):

    python3 pack_usb.py --offline --repo REPO [--release 26.12.1.1] --conf my-box.conf \\
        --models /var/lib/vivesec-matrix-ollama [--debs DEBS] --out /media/<user>/<stick>

An --out ending in .zip writes a zip (unpack it onto an exFAT or ext4 stick, or hand it to
deploy.py); anything else is a folder, e.g. the mounted stick. It holds:

    aibox-usb.sh                the installer: sudo bash aibox-usb.sh install
    usb_report.py               writes RESULT.txt / result.json at the end of an installation, the MAC
                                folder's name and passwords.txt / ai_passwords.txt at the stick's root
    usb_models.py               the kit's models onto the stick (what it lacks, downloaded; also on a PC)
    vivesec-hardening.sh        the OS hardening, run after a successful installation
    vivesec-adatlap.py, adatlap-sablon.docx, adatlap.conf
                                the installation data sheet (English .docx) in the box's folder
    autorun.sh                  the Spark's desktop offers to start the installation from it
    aibox.conf                  the box's matrix.conf (--conf), checked here as the installer would
    instances/<name>.conf       --instance: the further instances matrix.conf names (e.g. the paired one)
    aibox-kit-<version>.tgz     the release kit (pack_release.py)
    models/                     with --models (an Ollama models folder: the build Spark's own, or a
                                stick's models/): the models the kit pins, each file checked
    offline/                    --offline: targets.json (the signed metadata that lists the release),
                                release.json, images/ and, with --debs, debs/ (nginx-core, nftables and
                                what they need, for a Spark that lacks them: apt-get download on arm64)
    README.txt                  the steps (Hungarian, English)

Without --models the first Spark downloads the models onto the stick (models/, from
MATRIX_MODEL_SOURCE, the model's registry by default, or a mirror on the LAN) and every box copies
them from there, each file checked against the kit's pins; `python usb_models.py` on the stick fills
it beforehand on any PC. The generation model is one file of over 30 GB: FAT32 cannot hold it.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import spark_install as si  # noqa: E402

USB = HERE / "usb"
STICK_SCRIPTS = ("aibox-usb.sh", "usb_report.py", "usb_models.py", "autorun.sh", "vivesec-hardening.sh",
                 "vivesec-adatlap.py", "adatlap-sablon.docx", "adatlap.conf")
FAT_LIMIT = (4 << 30) - 1

README = """\
ViVeSec AI Box {label} - telepito keszlet / installer kit ({mode})
==========================================================================

MAGYAR

Mi kell hozza: DGX Spark (DGX OS){need_hu}, egy exFAT pendrive, legalabb 64 GB
(FAT32 nem jo: a {largest_gb} GB-os nyelvi modell 4 GB-nal nagyobb fajlt is tartalmaz;
ext4-en a fajlok csak rootkent olvashatok).

A) Sok box a halozaton, laptoprol: deploy.py (scripts/spark/README.md).

B) Pendrive-rol:
1. Az aibox-usb-{label} mappa TARTALMAT masold a pendrive gyokerebe (nem a mappat):
   az autorun.sh es az aibox-usb.sh kozvetlenul a pendrive-on legyen.
2. Modellek ({models}, osszesen {models_gb} GB):
   {models_hu}
3. Dugd a pendrive-ot a Sparkba.
   - Monitorral: az asztal felajanlja az inditast (autorun.sh): "Futtatas",
     majd a terminalban a felhasznalo jelszava.
   - Ha nem ajanlja fel, vagy nincs monitor, terminalban (megkeresi a pendrive-ot):
       sudo bash "$(ls /media/$USER/*/aibox-usb.sh /media/$USER/*/*/aibox-usb.sh 2>/dev/null | head -1)" install
   Mindent elvegez: hianyzo csomagok, modellek, telepites, Office AI es Matrix AI
   rendszergazda, OS hardening, adatlap. Ha minden rendben, a bejelentkezett
   felhasznalo uj jelszot kap, majd a gep 30 mp mulva KIKAPCSOL (Ctrl+C: bekapcsolva
   marad); utana a pendrive kihuzhato. Ha valami nem sikerult, a jelszo nem valtozik
   es a gep bekapcsolva marad: a kepernyon es a RESULT.txt-ben latszik, mi tortent.
   Megszakadt letoltes utan futtasd ujra: ott folytatja.
4. Az eredmeny a pendrive-on, igy tobb pendrive tartalma osszefesulheto:
   <MAC>/                 a box MAC-cimenek utolso 4 karaktere (pl. 5BD3): RESULT.txt,
                          result.json, install.log, installer.log, hardening*,
                          Installation_data_sheet_<gepnev>_<datum>.docx
   passwords.txt          box-onkent egy sor (tabulatorral): MAC, gepnev, sorozatszam,
                          felhasznalo, UJ Linux-jelszo, ido
   ai_passwords.txt       MAC, gepnev, sorozatszam, admin, ideiglenes jelszo (az elso
                          belepeskor ujat ker), "Office AI + Matrix AI", temporary, ido
   A jelszavakat tarold biztonsagosan, a pendrive-rol torold.
   Ha a jelszo nem valtozott (a pendrive nem volt irhato), kesobb irhato
   pendrive-rol, ugyanigy megkeresve:
       sudo bash "$(ls /media/$USER/*/aibox-usb.sh /media/$USER/*/*/aibox-usb.sh 2>/dev/null | head -1)" os-password

ENGLISH

Needs: a DGX Spark (DGX OS){need_en}, an exFAT stick of 64 GB or more (not FAT32:
the {largest_gb} GB generation model holds a file over 4 GB; on ext4 only root can read the files).

A) Many boxes on the network, from a laptop: deploy.py (scripts/spark/README.md).

B) From the stick:
1. Copy the CONTENTS of the aibox-usb-{label} folder to the root of the stick (not the
   folder): autorun.sh and aibox-usb.sh must be right on the stick.
2. Models ({models}, {models_gb} GB in all):
   {models_en}
3. Plug the stick into the Spark.
   - With a screen: the desktop offers to start it (autorun.sh): "Run", then
     the user's password in the terminal.
   - If it does not, or without a screen, in a terminal (it finds the stick):
       sudo bash "$(ls /media/$USER/*/aibox-usb.sh /media/$USER/*/*/aibox-usb.sh 2>/dev/null | head -1)" install
   It does everything: missing packages, the models, the installation, the Office AI
   and Matrix AI administrator, the OS hardening, the data sheet. When all is well the
   user who ran it gets a new password and the box POWERS OFF after 30 s (Ctrl+C keeps
   it on); then pull the stick. If anything failed, the password stays and the box stays
   on: the screen and RESULT.txt show what happened. After a broken download run it
   again: it continues.
4. The result on the stick, so the sticks of several installers can be merged:
   <MAC>/                 the last 4 characters of the box's MAC address (e.g. 5BD3): RESULT.txt,
                          result.json, install.log, installer.log, hardening*,
                          Installation_data_sheet_<host>_<date>.docx
   passwords.txt          one tab-separated line per box: MAC, host, serial number, user,
                          NEW Linux password, time
   ai_passwords.txt       MAC, host, serial number, admin, temporary password (a new one is
                          asked at the first sign-in), "Office AI + Matrix AI", temporary, time
   Keep the passwords safe and delete them from the stick.
   If the password stayed (the stick was not writable), later from a writable stick:
       sudo bash "$(ls /media/$USER/*/aibox-usb.sh /media/$USER/*/*/aibox-usb.sh 2>/dev/null | head -1)" os-password
"""

MODELS_HU = {
    True: "a pendrive models/ mappajaban vannak.",
    False: "ha a pendrive models/ mappajaban nincsenek meg, az elso Spark letolti\n"
           "   oda oket, a tobbi box mar a pendrive-rol masolja. Elore, barmely gepen\n"
           "   (Python 3, internet), a pendrive gyokereben: python usb_models.py",
}
MODELS_EN = {
    True: "they are in models/ on the stick.",
    False: "when models/ on the stick lacks them, the first Spark downloads\n"
           "   them there and every further box copies them from the stick. Beforehand, on any PC\n"
           "   (Python 3, internet), at the root of the stick: python usb_models.py",
}


def release_kit(path):
    """KIT.json of a release kit (one that brings images): aibox-usb.sh installs nothing else."""
    try:
        with tarfile.open(path, "r:gz") as archive:
            info = json.load(archive.extractfile("KIT.json"))
    except (OSError, KeyError, ValueError, tarfile.TarError, AttributeError) as e:
        raise SystemExit("%s is not a kit: %s" % (path, e))
    try:
        images, pins = si.kit_images(info), si.kit_models(info)
    except si.InstallError as e:
        raise SystemExit("%s: %s" % (path, e))
    if not images:
        raise SystemExit("%s is a build kit; a stick installs a release kit (pack_release.py)" % path)
    if not re.match(r"^[0-9][0-9A-Za-z.+-]{0,63}$", str(info.get("label"))):
        raise SystemExit("%s has no usable version label" % path)
    return info, pins


def repo_release(repo, version=None, channel="stable"):
    """What an offline stick takes from an update repository folder (matrix_repo.py): the targets metadata
    that lists the release, its release.json, kit and images, each its file in the repository, checked
    against the metadata (the Spark checks the signatures)."""
    repo = Path(repo)

    def signed(name):
        return json.loads((repo / "metadata" / name).read_text(encoding="utf-8"))["signed"]
    try:
        snapshot = signed("timestamp.json")["meta"]["snapshot.json"]["version"]
        targets_version = signed("%d.snapshot.json" % snapshot)["meta"]["targets.json"]["version"]
        targets_file = repo / "metadata" / ("%d.targets.json" % targets_version)
        targets = signed(targets_file.name)["targets"]
    except (OSError, KeyError, TypeError, ValueError) as e:
        raise SystemExit("%s is not a Matrix update repository (matrix_repo.py): %s" % (repo, e))

    def stored(path):
        info = targets.get(path)
        if info is None:
            raise SystemExit("the repository %s does not list %s" % (repo, path))
        directory, _, name = path.rpartition("/")
        file = repo / "targets" / directory / ("%s.%s" % (info["hashes"]["sha256"], name))
        if not file.is_file() or file.stat().st_size != info["length"] \
                or si.file_sha256(file) != info["hashes"]["sha256"]:
            raise SystemExit("%s is missing or damaged in %s" % (path, repo))
        return file
    if not version:
        version = json.loads(stored("channels/%s.json" % channel).read_text(encoding="utf-8"))["version"]
    release_file = stored("releases/%s/release.json" % version)
    release = json.loads(release_file.read_text(encoding="utf-8"))
    return {"version": version, "targets": targets_file, "release": release_file,
            "kit": stored(release["kit"]["target"]),
            "images": [(stored(image["target"]), Path(image["target"]).name) for image in release["images"]]}


def check_conf(text, pins, with_models, offline=False, instances=None):
    """matrix.conf (and the instances/<name>.conf it names) as the installer reads them, and what the
    stick needs for them."""
    instances = instances or {}
    try:
        conf, warnings = si.settings(text, env={}, read_instance=instances.get)
    except si.InstallError as e:
        raise SystemExit("matrix.conf: %s" % e)
    unused = sorted(set(instances) - {instance["id"] for instance in conf["INSTANCES"]})
    if unused:
        raise SystemExit("--instance %s: not in MATRIX_INSTANCES of matrix.conf" % ", ".join(unused))
    for warning in warnings:
        print("WARNING matrix.conf: %s" % warning)
    if "CHANNEL-URL" in conf["MATRIX_UPDATE_URL"]:
        raise SystemExit("matrix.conf: MATRIX_UPDATE_URL is still the template's placeholder")
    if not offline and conf["MATRIX_UPDATE"] != "on":
        raise SystemExit("matrix.conf needs MATRIX_UPDATE=on and the release's channel in MATRIX_UPDATE_URL "
                         "(the images come from there; --offline brings them on the stick)")
    if any(si.is_huggingface(pin) for pin in pins) and (conf["MATRIX_OLLAMA"] != "own"
                                                           or conf["MATRIX_PARTNER"] != "absent"):
        raise SystemExit("vLLM models require MATRIX_OLLAMA=own and MATRIX_PARTNER=absent")
    if conf["MATRIX_OLLAMA"] == "own" and pins and not with_models:
        source = conf["MATRIX_MODEL_SOURCE"]
        if source == "off":
            raise SystemExit("MATRIX_MODEL_SOURCE=off: the stick must bring the models (--models)")
        if offline and source == si.MODEL_SOURCE_REGISTRY:
            raise SystemExit("an offline stick brings the models (--models), unless MATRIX_MODEL_SOURCE names "
                             "a mirror the Spark reaches on its network")
    return conf


def checked_models(pins, source):
    """[(path, name in the stick's folder)] of every pinned file in `source`, each checked by its sha256."""
    files = []
    for pin in pins:
        manifest = Path(source) / "manifests" / pin["manifest"]
        if manifest.is_symlink() or not manifest.is_file() or si.file_sha256(manifest) != pin["sha256"]:
            raise SystemExit("%s in %s is not the release's" % (pin["name"], source))
        files.append((manifest, "models/manifests/" + pin["manifest"]))
        for blob, size in si.manifest_blobs(manifest.read_bytes()):
            path = Path(source) / "blobs" / blob
            if path.is_symlink() or not path.is_file() or path.stat().st_size != size \
                    or si.file_sha256(path) != blob.split("-", 1)[1]:
                raise SystemExit("%s: blob %s in %s is missing or damaged" % (pin["name"], blob, source))
            files.append((path, "models/blobs/" + blob))
    return files


def filesystem(path):
    if not shutil.which("findmnt"):
        return ""
    result = subprocess.run(("findmnt", "-no", "FSTYPE", "--target", str(path)), capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def stick_files(label, conf_text, pins, with_models, offline, instances=None):
    """{name: bytes} of the small files."""
    readme = README.format(
        label=label, mode="offline" if offline else "online",
        need_hu=" (internet nelkul is)" if offline else ", internet",
        need_en=" (no internet needed)" if offline else ", internet",
        models=", ".join(pin["name"] for pin in pins) or "-",
        models_gb=round(sum(pin["bytes"] for pin in pins) / 1e9, 1),
        largest_gb=round(max([pin["bytes"] for pin in pins] or [0]) / 1e9, 1),
        models_hu=MODELS_HU[bool(with_models)], models_en=MODELS_EN[bool(with_models)])
    # A Windows checkout may hold CRLF; bash on the Spark reads "own\r" from such a file.
    files = {name: (USB / name).read_bytes() if name.endswith(".docx")
             else (USB / name).read_bytes().replace(b"\r\n", b"\n") for name in STICK_SCRIPTS}
    files.update({"aibox.conf": conf_text.encode("utf-8"),
                  "README.txt": readme.replace("\n", "\r\n").encode("utf-8")})
    files.update({"instances/%s.conf" % name: text.encode("utf-8") for name, text in (instances or {}).items()})
    return files


def offline_copies(release, debs):
    """[(path, name on the stick)] of offline/."""
    copies = [(release["targets"], "offline/targets.json"), (release["release"], "offline/release.json")]
    copies += [(path, "offline/images/" + name) for path, name in release["images"]]
    if debs:
        found = sorted(Path(debs).glob("*.deb"))
        if not found:
            raise SystemExit("%s holds no .deb" % debs)
        bad = [deb.name for deb in found if not deb.name.endswith(("_arm64.deb", "_all.deb"))]
        if bad:
            raise SystemExit("not for the Spark (arm64): %s" % ", ".join(bad))
        copies += [(deb, "offline/debs/" + deb.name) for deb in found]
    return copies


def write_zip(out, label, files, copies):
    folder = "aibox-usb-%s/" % label
    part = out.with_name(out.name + ".part")
    # Images and models are compressed already; ZIP64 holds the 22 GB file.
    with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED, allowZip64=True) as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(folder + name)
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
        for path, name in copies:
            archive.write(path, folder + name)
    part.replace(out)


def write_folder(out, label, files, copies, pins, models):
    out.mkdir(parents=True, exist_ok=True)
    others = [p.name for p in out.glob("aibox-kit-*.tgz") if p.name != "aibox-kit-%s.tgz" % label]
    if others:
        raise SystemExit("%s holds another kit (%s): aibox-usb.sh takes exactly one" % (out, ", ".join(others)))
    conf = out / "aibox.conf"
    if conf.is_file() and conf.read_bytes().replace(b"\r\n", b"\n") != files["aibox.conf"].replace(b"\r\n", b"\n"):
        raise SystemExit("%s differs from --conf: remove it first if the new one is meant" % conf)
    sizes = [path.stat().st_size for path, _ in copies] + ([pin["bytes"] for pin in pins] if models else [])
    if filesystem(out) in ("vfat", "msdos", "fat") and max(sizes or [0]) > FAT_LIMIT:
        raise SystemExit("%s is FAT32, which holds no file over 4 GB: format the stick exFAT or ext4" % out)
    if models:
        for pin in pins:
            try:
                si.place_model(pin, models, out / "models")
            except si.InstallError as e:
                raise SystemExit(str(e))
    for path, name in copies:
        target = out / name
        if target.is_file() and target.stat().st_size == path.stat().st_size:
            continue  # a second run onto the same stick (the images are named by their content)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target.with_name(target.name + ".part"))
        target.with_name(target.name + ".part").replace(target)
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kit", help="online: the release kit (matrix-kit.tgz of pack_release.py)")
    parser.add_argument("--offline", action="store_true", help="everything on the stick: the release from --repo")
    parser.add_argument("--repo", help="--offline: a copy of the update repository (matrix_repo.py)")
    parser.add_argument("--release", help="--offline: the version (else the newest on the conf's channel)")
    parser.add_argument("--debs", help="--offline: a folder of arm64 .deb packages (nginx-core, nftables, deps)")
    parser.add_argument("--conf", required=True, help="the box's matrix.conf (e.g. usb/matrix.conf.bv-pilot, filled in)")
    parser.add_argument("--instance", action="append", default=[], metavar="FILE",
                        help="<name>.conf of an instance matrix.conf names in MATRIX_INSTANCES (repeatable)")
    parser.add_argument("--models", help="a model store holding the kit's models (else: downloaded on the box)")
    parser.add_argument("--out", required=True, help="a .zip to write, or a folder (the stick)")
    args = parser.parse_args(argv)
    conf_text = Path(args.conf).read_text(encoding="utf-8")
    instances = {}
    for path in args.instance:
        name = Path(path).name[:-len(".conf")] if path.endswith(".conf") else ""
        if not si.INSTANCE_ID.match(name) or name in si.RESERVED_INSTANCE_IDS or name in instances:
            raise SystemExit("--instance %s: the file is <name>.conf, <name> an instance name used once" % path)
        instances[name] = Path(path).read_text(encoding="utf-8")
    copies = []
    if args.offline:
        if not args.repo or args.kit:
            raise SystemExit("--offline takes the release from --repo (not --kit)")
        channel = si.parse_conf(conf_text).get("MATRIX_UPDATE_CHANNEL", "stable").strip().lower() or "stable"
        release = repo_release(args.repo, args.release, channel)
        kit = release["kit"]
        copies += offline_copies(release, args.debs)
    else:
        if not args.kit or args.repo or args.release or args.debs:
            raise SystemExit("online takes --kit (--repo, --release and --debs belong to --offline)")
        kit = Path(args.kit)
    info, pins = release_kit(kit)
    label = info["label"]
    if args.offline and label != release["version"]:
        raise SystemExit("the repository's kit of %s is labelled %s" % (release["version"], label))
    check_conf(conf_text, pins, bool(args.models), args.offline, instances)
    files = stick_files(label, conf_text, pins, bool(args.models), args.offline, instances)
    copies.insert(0, (Path(kit), "aibox-kit-%s.tgz" % label))
    out = Path(args.out)
    if out.suffix.lower() == ".zip":
        out.parent.mkdir(parents=True, exist_ok=True)
        write_zip(out, label, files, copies + (checked_models(pins, args.models) if args.models else []))
    else:
        write_folder(out, label, files, copies, pins, args.models)
    size = out.stat().st_size if out.is_file() else sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print("USB_PACKED %s: %s %s, %d MB, models %s" % (
        out, label, "offline" if args.offline else "online", size >> 20,
        ("on the stick" if args.models else "downloaded onto the stick by the first box") if pins else "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
