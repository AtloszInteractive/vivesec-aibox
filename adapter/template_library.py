"""The template library (E32, S2): Word, Excel and PowerPoint templates an
administrator uploads for the tasks to fill (.docx/.dotx, .xlsx/.xltx,
.pptx/.potx), kept per adapter instance under ADAPTER_TEMPLATES_DIR/library
(not shared with the company profile). Empty ADAPTER_TEMPLATES_DIR turns it
off, like the organisation templates.

    library/index.json      the entries (metadata), written atomically
    library/<id>.<ext>      the stored copy of one template

Every upload goes through ooxml_guard.stored_copy(): a package the closed
check refuses is refused as a whole (its code goes to the audit and the page);
what passes is kept cleaned of Word's external attached template, and the
entry's `notices` tell the administrator (and later the user) about it.
Every read checks the stored copy again (its hash and ooxml_guard.check());
one that no longer passes is not used (LibraryError with the guard's code, or
`broken`), and the task falls back to its own report.

Who sees a template. In the Matrix AI an entry is assigned to every room
(`all_rooms`) or to chosen rooms (drive roots, as the request scope names
them): it is visible to a caller whose allowed rooms include one of them, or
any room for `all_rooms`; a caller without a room sees none. In the Office
AI (decision 12) there is no assignment: every entry is visible to every
signed-in user of the instance -- the caller passes rooms=None. A template
never grants access to data.

Default slide master (E32 S5). The administrator may mark one presentation
(.pptx/.potx) as the instance's default master (`default_master` on its entry,
at most one; set_default). When there is one, the PPTX of a saved chat answer
and of a task's own report are written on its master (pptx_master); it applies
to a caller who sees that template, and a master that is gone or no longer
passes the closed check leaves the built-in look. Pure stdlib.
"""
import hashlib
import json
import os
import posixpath
import re
import sys
import threading
import time

import corpus
import ooxml_guard
import templates

DEFAULT_MAX_TEMPLATES = 50
MAX_TEMPLATES_CAP = 500
MAX_NAME = 120
MAX_ROOMS = 200
# The upload limit of one file is the guard's (20 MiB packed, zip bomb limits).
MAX_BYTES = ooxml_guard.LIMITS.max_bytes
EXTENSIONS = ("docx", "dotx", "xlsx", "xltx", "pptx", "potx")
# Stable codes of the library itself; a refused package carries
# ooxml_guard.CODES instead.
CODES = ("library_not_configured", "library_unreadable", "library_full", "not_found",
         "not_visible", "broken", "invalid_name", "name_exists", "invalid_rooms",
         "not_presentation")
_ID = re.compile(r"^[0-9a-f]{24}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class LibraryError(ValueError):
    """A library call that cannot be done; `code` is one of CODES or of
    ooxml_guard.CODES."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail) if detail else code)
        self.code = code
        self.detail = detail


def max_from_env(raw):
    """ADAPTER_TEMPLATE_LIBRARY_MAX: a positive count up to MAX_TEMPLATES_CAP;
    anything else is the default."""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_MAX_TEMPLATES
    return value if 1 <= value <= MAX_TEMPLATES_CAP else DEFAULT_MAX_TEMPLATES


def clean_name(raw):
    """A display name: the last path segment, control characters out, at most
    MAX_NAME characters; LibraryError(invalid_name) when nothing is left."""
    if not isinstance(raw, str):
        raise LibraryError("invalid_name")
    name = _CONTROL.sub(" ", re.split(r"[\\/]", raw)[-1]).strip()
    if not name or len(name) > MAX_NAME:
        raise LibraryError("invalid_name")
    return name


def clean_rooms(raw):
    """The chosen rooms of an assignment: drive roots (the scope's
    `/storage/drives/<name>` or a local room root), deduplicated; anything
    else LibraryError(invalid_rooms)."""
    if not isinstance(raw, list) or len(raw) > MAX_ROOMS:
        raise LibraryError("invalid_rooms")
    out = []
    for item in raw:
        if not isinstance(item, str):
            raise LibraryError("invalid_rooms")
        root = corpus.norm(item.strip())
        if not root or ".." in root.split("/") or corpus.drive_root_of_path(root) != root:
            raise LibraryError("invalid_rooms", item[:80])
        if root not in out:
            out.append(root)
    return out


def visible(entry, rooms):
    """True when `entry` may be shown to a caller allowed `rooms` (an
    iterable of drive roots), or to anybody signed in for rooms=None (the
    Office AI)."""
    if rooms is None:
        return True
    rooms = {corpus.norm(r) for r in rooms if r}
    if not rooms:
        return False
    if entry.get("all_rooms"):
        return True
    return any(room in rooms for room in entry.get("rooms") or ())


def public(entry):
    """What a user's list shows of an entry."""
    out = {key: entry.get(key) for key in ("id", "name", "format", "template", "size",
                                           "uploaded_at", "notices", "summary")}
    out["default_master"] = bool(entry.get("default_master"))
    return out


class TemplateLibrary:
    def __init__(self, root, max_templates=DEFAULT_MAX_TEMPLATES):
        self.root = os.path.join(root, "library") if root else None
        self.max_templates = max_templates
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        raw = env.get("ADAPTER_TEMPLATES_DIR")
        root = templates.DEFAULT_DIR if raw is None else raw.strip()
        return cls(root, max_from_env(env.get("ADAPTER_TEMPLATE_LIBRARY_MAX")))

    @property
    def configured(self):
        return bool(self.root)

    def _index_path(self):
        return os.path.join(self.root, "index.json")

    def _file_path(self, entry):
        return os.path.join(self.root, "%s.%s" % (entry["id"], entry["ext"]))

    def _read(self):
        """The entries, or LibraryError(library_unreadable)."""
        if not self.root:
            raise LibraryError("library_not_configured")
        try:
            with open(self._index_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as e:
            sys.stderr.write("[adapter] template library: index unreadable (%s)\n" % e)
            raise LibraryError("library_unreadable")
        entries = data.get("templates") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise LibraryError("library_unreadable")
        return [e for e in entries if isinstance(e, dict) and _ID.match(str(e.get("id")))
                and e.get("ext") in EXTENSIONS and e.get("format") in ooxml_guard.FORMATS]

    def _write(self, entries):
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        data = json.dumps({"templates": entries}, indent=2, ensure_ascii=False, sort_keys=True)
        templates._atomic_write(self._index_path(), (data + "\n").encode("utf-8"))

    def entries(self):
        """Every entry, newest first (the administrator's list)."""
        return self._read()

    def listing(self, rooms):
        """The entries `rooms` may see (see visible()), newest first."""
        return [entry for entry in self._read() if visible(entry, rooms)]

    def _find(self, entries, template_id):
        for entry in entries:
            if entry["id"] == template_id:
                return entry
        raise LibraryError("not_found")

    def _check_name(self, entries, name, own=None):
        if any(e["name"].casefold() == name.casefold() and e["id"] != own for e in entries):
            raise LibraryError("name_exists")

    def add(self, raw, name, user, all_rooms=False, rooms=(), now=None):
        """Store an uploaded template; its entry, or LibraryError (a refused
        package: ooxml_guard's code). `name` is the file name: its extension
        names the format."""
        if not self.root:
            raise LibraryError("library_not_configured")
        name = clean_name(name)
        rooms = clean_rooms(list(rooms or []))
        try:
            stored, pkg, notices = ooxml_guard.stored_copy(raw, name=name)
        except ooxml_guard.OoxmlInvalid as e:
            raise LibraryError(e.code, e.detail)
        ext = posixpath.splitext(name)[1][1:].casefold()
        entry = {"id": os.urandom(12).hex(), "name": name, "ext": ext, "format": pkg.format,
                 "template": pkg.template, "size": len(stored), "uploaded_size": len(raw),
                 "sha256": hashlib.sha256(stored).hexdigest(),
                 "uploaded_sha256": hashlib.sha256(raw).hexdigest(),
                 "uploaded_by": user, "uploaded_at": int(now if now is not None else time.time()),
                 "all_rooms": bool(all_rooms), "rooms": [] if all_rooms else rooms,
                 "notices": notices, "summary": pkg.summary()}
        with self._lock:
            entries = self._read()
            if len(entries) >= self.max_templates:
                raise LibraryError("library_full")
            self._check_name(entries, name)
            os.makedirs(self.root, mode=0o700, exist_ok=True)
            path = self._file_path(entry)
            templates._atomic_write(path, stored)
            try:
                self._write([entry] + entries)
            except BaseException:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                raise
        return entry

    def _change(self, template_id, work):
        if not self.root:
            raise LibraryError("library_not_configured")
        with self._lock:
            entries = self._read()
            entry = self._find(entries, template_id)
            work(entries, entry)
            self._write(entries)
        return entry

    def rename(self, template_id, name, user, now=None):
        name = clean_name(name)

        def work(entries, entry):
            self._check_name(entries, name, own=entry["id"])
            entry.update(name=name, updated_by=user,
                         updated_at=int(now if now is not None else time.time()))
        return self._change(template_id, work)

    def assign(self, template_id, all_rooms, rooms, user, now=None):
        """Every room (`all_rooms`) or the chosen rooms (Matrix AI only)."""
        rooms = [] if all_rooms else clean_rooms(rooms)

        def work(_entries, entry):
            entry.update(all_rooms=bool(all_rooms), rooms=rooms, updated_by=user,
                         updated_at=int(now if now is not None else time.time()))
        return self._change(template_id, work)

    def set_default(self, template_id, user, now=None):
        """Mark a presentation (.pptx/.potx) as the default slide master of the
        instance (`template_id`), or none (None): the Office chat's PPTX save and the
        task's own report then use its master (E32 S5). At most one; a template
        that is not a presentation is refused (not_presentation). The entry
        (None when the mark is cleared)."""
        if not self.root:
            raise LibraryError("library_not_configured")
        stamp = int(now if now is not None else time.time())
        with self._lock:
            entries = self._read()
            chosen = None
            if template_id is not None:
                chosen = self._find(entries, template_id)
                if chosen["format"] != "pptx":
                    raise LibraryError("not_presentation")
            for entry in entries:
                if entry.get("default_master") and entry is not chosen:
                    entry.pop("default_master")
                    entry.update(updated_by=user, updated_at=stamp)
            if chosen is not None:
                chosen.update(default_master=True, updated_by=user, updated_at=stamp)
            self._write(entries)
        return chosen

    def default_master(self, rooms):
        """The default slide master a caller of `rooms` sees (see visible()):
        (bytes, ooxml_guard.OoxmlPackage, entry), or None when there is none, it
        is not visible to the caller or it no longer passes the closed check (the
        built-in look then; never an error for the save)."""
        if not self.root:
            return None
        try:
            entry = next((e for e in self._read() if e.get("default_master")
                          and visible(e, rooms)), None)
            return self.fetch(entry["id"], rooms) if entry else None
        except LibraryError as e:
            sys.stderr.write("[adapter] template library: default master not used: %s\n" % e.code)
            return None

    def delete(self, template_id):
        """Remove an entry and its file; the removed entry."""
        if not self.root:
            raise LibraryError("library_not_configured")
        with self._lock:
            entries = self._read()
            entry = self._find(entries, template_id)
            self._write([e for e in entries if e["id"] != template_id])
            try:
                os.unlink(self._file_path(entry))
            except OSError:
                pass
        return entry

    def find(self, template_id, rooms):
        """The entry of a template the caller of `rooms` may use (see visible()),
        without reading its file: LibraryError `not_found` or `not_visible`."""
        if not isinstance(template_id, str) or not _ID.match(template_id):
            raise LibraryError("not_found")
        entry = self._find(self._read(), template_id)
        if not visible(entry, rooms):
            raise LibraryError("not_visible")
        return entry

    def fetch(self, template_id, rooms):
        """A library template for a task: (bytes, ooxml_guard.OoxmlPackage,
        entry), checked again now. `rooms` as for visible() -- the caller's
        allowed rooms, None in the Office AI. LibraryError: `not_found`,
        `not_visible`, `broken` (missing, changed on disk), a guard code."""
        entry = self.find(template_id, rooms)
        try:
            with open(self._file_path(entry), "rb") as handle:
                raw = handle.read(MAX_BYTES + 1)
        except OSError as e:
            sys.stderr.write("[adapter] template library: %s unreadable (%s)\n"
                             % (template_id, e))
            raise LibraryError("broken", "file unreadable")
        if hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
            sys.stderr.write("[adapter] template library: %s changed on disk\n" % template_id)
            raise LibraryError("broken", "changed on disk")
        try:
            pkg = ooxml_guard.check(raw, entry["format"], name="t." + entry["ext"])
        except ooxml_guard.OoxmlInvalid as e:
            sys.stderr.write("[adapter] template library: %s no longer passes (%s)\n"
                             % (template_id, e.code))
            raise LibraryError(e.code, e.detail)
        if pkg.notices:
            raise LibraryError("broken", "stored copy holds %s" % pkg.notices[0]["code"])
        return raw, pkg, entry
