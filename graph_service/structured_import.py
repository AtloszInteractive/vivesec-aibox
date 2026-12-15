"""Periodic structured exports -> graph records, by configured mapping (E28).

The BV hands over the result set of an export run for a period (FŐNIX base
data, placements, the approved-contact list ...) as a spreadsheet, a data dump
or markup (table_formats.py). A source in
the domain profile (`structured_sources`, domain_profile.py) says which column
is the record id, which columns make which entity and relation, the code lists
that turn codes into text, and the record's own access rule. The rows are read
by rule; the model is never asked, so there is no GPU time and no extraction
error.

Every record becomes its own graph document:
  doc_id       "rec:" + hash(corpus, folder, source, record id): the idempotency
               key -- a later export of the same record into the same folder
               replaces it; another folder's records are never touched;
  source_path  <folder>/~records/<source>/<hash>: under the folder the admin
               imported into, so the folder's access rule (`acl`, kept current
               by the adapter's ACL push) and a delete of the folder reach it;
  record_acl   the record's own rule (e.g. its institution's group), applied in
               addition to the folder's (visibility.Scope.allows);
  profile      "record:<source>@<as_of>": an older export never overwrites or
               deletes what a newer one wrote (a newer export of unchanged rows
               refreshes the date); a removed record stays as an empty document
               tagged ".../removed", so an older export cannot bring it back.
Its text is the row as "Column: value" pairs (codes with their meaning), the
verbatim evidence of every relation it states.

Modes (per source, BV decision pending, A8): "delta" (default) upserts the rows
and removes only rows marked deleted; "full" also removes the source's records
of that folder the export no longer lists -- refused when that would remove
more than `full_max_delete` of them, unless forced (a truncated file must not
wipe the register).

Persons: a registry number links as everywhere; a source entity with
`person_key` gets the salted key of its four natural identifiers
(person_key.py); `key_only` (contacts) links only through such a key, never by
name (resolution.py).

Protected part (E29, the informant of an intelligence log entry): a source's
`protected` block names entities (and extra columns) that only the profile's
`protected_principals` may see. Each record then becomes two documents: the
open one (everything else, with the record's own rule) and its protected twin
under <folder>/~records/<source>/~protected/, holding the protected entities
and every relation touching one, with a rule only a member passes
(visibility.Scope). The profile guarantees the open text never reads a
protected column. A protected person is never linked automatically nor
remembered by the resolver: it gives at most a review pair a member sees.
An event entity (the log entry) is named by its number, one per folder and
source, so the rows of one entry share it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re

import domain_profile
from domain_profile import normalize_value
from extraction import LocalEntity, fold
from resolution import _attr_value
from ingest import parse_document_payload
from model import KEY_ONLY_ATTR, PERSON_KEY_ATTR, PROTECTED_DIR, RECORD_KIND, is_protected
import table_formats
from person_key import iso_date, person_key

RECORDS_DIR = "~records"
TAG_PREFIX = "record:"
MAX_ROWS = 200000
MAX_PROBLEMS = 50
_AS_OF = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.-]{1,60}$")


class StructuredImportError(ValueError):
    pass


# -- reading the file ---------------------------------------------------------------

def source_columns(source: dict) -> set[str]:
    """Every column the source's mapping reads (the protected ones too: they are
    in the file) -- what an importer must provide, and what picks the table of a
    file that holds several."""
    return domain_profile.source_columns(source)


def expected_columns(source: dict) -> set[str]:
    """The source's columns and their other names (`column_aliases`): what may
    turn up in a file's header for it."""
    out = source_columns(source)
    for names in (source.get("column_aliases") or {}).values():
        out |= set(names)
    return out


def header_index(source: dict, header: list[str]) -> dict[str, int]:
    """{column the source reads (folded): index in the header}, by its own name
    first and else by one of its other names."""
    col = {fold(h): k for k, h in enumerate(header) if h}
    aliases = {fold(c): names for c, names in (source.get("column_aliases") or {}).items()}
    out = {}
    for name in source_columns(source):
        k = col.get(fold(name))
        if k is None:
            k = next((col[fold(a)] for a in aliases.get(fold(name), ()) if fold(a) in col), None)
        if k is not None:
            out[fold(name)] = k
    return out


def _pick(tables, sheet, expected):
    """The table to import: the one the profile names (`sheet`), the only one,
    or the one whose header holds most of the expected columns."""
    if sheet:
        named = {fold(name): (name, rows) for name, rows in tables}
        if fold(sheet) in named:
            return named[fold(sheet)]
        if len(tables) == 1 and not tables[0][0]:
            return tables[0]  # a CSV or a JSON list has one table and no sheets
        raise StructuredImportError("the file has no sheet or table %r (it has: %s)"
                                    % (sheet, ", ".join(n for n, _ in tables) or "-"))
    tables = [(name, rows) for name, rows in tables if rows]
    if len(tables) == 1:
        return tables[0]
    if not tables:
        raise StructuredImportError("the file is empty")
    want = {fold(c) for c in expected or ()}
    scored = sorted(((len(want & {fold(h) for h in rows[0][1]}), i) for i, (_, rows)
                     in enumerate(tables)), reverse=True)
    best, second = scored[0], scored[1]
    if not best[0] or best[0] == second[0]:
        raise StructuredImportError(
            "the file holds several tables and none matches the source's columns "
            "clearly (%s); name the one to read in the profile (sheet)"
            % ", ".join(n for n, _ in tables))
    return tables[best[1]]


def read_table(raw: bytes, filename: str, sheet: str | None = None, expected=None
               ) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """(header, [(row number, cells)]) of an export (table_formats.EXTENSIONS);
    row numbers as the user sees them (the header is row 1 of a CSV)."""
    ext = os.path.splitext(filename or "")[1].lower()
    try:
        tables = table_formats.tables_of(raw, ext, MAX_ROWS)
    except table_formats.FormatError as e:
        raise StructuredImportError(str(e))
    _, rows = _pick(tables, sheet, expected)
    if not rows:
        raise StructuredImportError("the file is empty")
    header = rows[0][1]
    check_unique_header(header)
    return header, rows[1:]


def check_unique_header(header) -> None:
    """Refuse a header that names a column twice, naming the repeated ones."""
    seen, repeated = {}, []
    for h in header:
        name = str(h or "").strip()
        key = fold(name)
        if not key:
            continue
        if key in seen and seen[key] not in repeated:
            repeated.append(seen[key])
        seen.setdefault(key, name)
    if repeated:
        raise StructuredImportError("the header repeats a column name: %s" % ", ".join(repeated))


# -- one record ----------------------------------------------------------------------

class Record:
    def __init__(self, record_id: str, row: int):
        self.record_id = record_id
        self.row = row
        self.deleted = False
        self.text = ""
        self.offsets: dict[int, tuple[int, int, str]] = {}  # column -> span in text
        # The protected part (E29): its own text, offsets, entities and relations.
        self.ptext = ""
        self.poffsets: dict[int, tuple[int, int, str]] = {}
        self.entities: dict[str, dict] = {}  # ref -> {type, subtype, name, attrs, id?, ...}
        self.relations: list[dict] = []
        self.acl_value = ""
        self.title_value = ""
        # The whole open row, [[column, value], ...] (Document.values); None
        # unless the source keeps it (`table`).
        self.values: list[list[str]] | None = None

    def has_protected(self) -> bool:
        return any(item.get("protected") for item in self.entities.values()) \
            or any(r.get("protected") for r in self.relations)


def doc_id_of(source_id: str, record_id: str, corpus_id: str = "", folder: str = "") -> str:
    """The record's idempotency key: source + record id, within one folder of one
    corpus (an import into another folder never touches these records)."""
    key = "%s\0%s\0%s\0%s" % (corpus_id, folder.rstrip("/"), source_id, record_id)
    return "rec:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:24]


def path_of(folder: str, source_id: str, record_id: str) -> str:
    return "%s/%s/%s/%s" % (folder.rstrip("/"), RECORDS_DIR, source_id,
                            hashlib.sha1(record_id.encode("utf-8")).hexdigest()[:16])


def protected_doc_id(doc_id: str) -> str:
    """The protected part of the record `doc_id` (E29), its own document."""
    return "rec:" + hashlib.sha1((doc_id + "\0protected").encode("utf-8")).hexdigest()[:24]


def protected_path(path: str) -> str:
    """<folder>/~records/<source>/~protected/<hash> of the record at `path`."""
    head, tail = path.rsplit("/", 1)
    return "%s/%s/%s" % (head, PROTECTED_DIR, tail)


def is_protected_path(path: str) -> bool:
    return "/%s/" % RECORDS_DIR in path and "/%s/" % PROTECTED_DIR in path


def records_root(folder: str, source_id: str = "") -> str:
    root = "%s/%s" % (folder.rstrip("/"), RECORDS_DIR)
    return root + "/" + source_id if source_id else root


def tag_of(source_id: str, as_of: str) -> str:
    return "%s%s@%s" % (TAG_PREFIX, source_id, as_of)


# A removed record stays as an empty document with this tag suffix, so an older
# export that still lists it cannot bring it back.
REMOVED_SUFFIX = "/removed"


def as_of_of(tag: str) -> str:
    tag = tag[:-len(REMOVED_SUFFIX)] if tag.endswith(REMOVED_SUFFIX) else tag
    return tag.rsplit("@", 1)[1] if tag.startswith(TAG_PREFIX) and "@" in tag else ""


class Plan:
    """The validated reading of one export against its source: records by id and
    what did not fit, before anything is written."""

    def __init__(self):
        self.records: dict[str, Record] = {}
        self.rows = 0
        self.problems: list[dict] = []
        self.problem_count = 0
        self.duplicates = 0
        self.deleted_rows = 0  # rows the source's delete mark took out
        self.missing_columns: list[str] = []
        self.unknown_codes: dict[str, set[str]] = {}
        self.person_keys = 0

    def problem(self, row: int, reason: str) -> None:
        self.problem_count += 1
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append({"row": row, "reason": reason})


def _identifier_value(value: str, subtype: str, profile: dict) -> str:
    for p in profile["identifier_patterns"]:
        if p["subtype"] == subtype:
            return normalize_value(value, p["normalize"])
    return fold(value)


def _render(header, cell, decoded, cols) -> tuple[str, dict]:
    """A record's text, "Column: value" pairs of `cols` (a code with its meaning),
    and the span of each value in it (of the meaning, for a code)."""
    parts, offsets, pos = [], {}, 0
    for k in cols:
        value, h = cell(k), header[k]
        if not value:
            continue
        shown = value if not decoded.get(k) else "%s (%s)" % (value, decoded[k])
        part = "%s: %s" % (h, shown)
        start = pos + len(h) + 2
        offsets[k] = (start, start + len(shown), shown)
        if decoded.get(k):
            d0 = start + len(value) + 2
            offsets[k] = (d0, d0 + len(decoded[k]), decoded[k])
        parts.append(part)
        pos += len(part) + 2
    return "; ".join(parts), offsets


def plan_import(profile: dict, source: dict, header: list[str], rows, salt: bytes | None) -> Plan:
    plan = Plan()
    col = header_index(source, header)
    # The record text names each column as the profile does, so an export that
    # renamed one (matched by an alias) leaves the records unchanged.
    shown_header = list(header)
    used = set()

    def need(name, required):
        if name is None:
            return None
        k = col.get(fold(name))
        if k is None:
            if required:
                raise StructuredImportError("the file has no %r column (source %s)"
                                            % (name, source["id"]))
            if name not in plan.missing_columns:
                plan.missing_columns.append(name)
            return None
        used.add(k)
        if fold(header[k]) != fold(name):
            shown_header[k] = name  # found by another name
        return k

    id_cols = [need(c, True) for c in source["record_id"]]
    deleted = source.get("deleted")
    del_col = need(deleted["column"], False) if deleted else None
    del_values = {fold(v) for v in deleted["values"]} if deleted else set()
    acl = source.get("acl") or {}
    acl_col = need(acl.get("column"), True) if acl.get("column") else None
    title_col = need(source.get("title_column"), False)
    ents = []
    for e in source["entities"]:
        # A person must be there; a phone or address column may be missing (reported).
        ents.append(dict(e, name_col=need(e["name"], e["type"] == "person"),
                         attr_cols={a: need(c, False) for a, c in e["attributes"].items()}))
    rels = []
    for r in source["relations"]:
        rels.append(dict(r, start_col=need(r["start"], False), end_col=need(r["end"], False),
                         label_cols=[need(c, False) for c in r["label"]]))
    for c in source.get("text_columns") or []:
        need(c, False)
    # E29: the protected part's columns. `hidden` only its text shows; `shown` its
    # text shows as well: the open ends of its relations and their dates.
    protected = source.get("protected") or {}
    prot_refs = set(protected.get("entities") or [])
    hidden = {need(c, False) for c in protected.get("columns") or []}
    for e in ents:
        if e["ref"] in prot_refs:
            hidden |= {e["name_col"], *e["attr_cols"].values()}
    shown = set()
    for r in rels:
        r["protected"] = r["from"] in prot_refs or r["to"] in prot_refs
        if r["protected"]:
            hidden |= set(r["label_cols"])
            shown |= {r["start_col"], r["end_col"]}
            for ref in (r["from"], r["to"]):
                if ref not in prot_refs:
                    shown.add(next(e["name_col"] for e in ents if e["ref"] == ref))
    hidden.discard(None)
    shown = (shown - {None}) | hidden
    codelists = source["codelists"]
    # 52/10: the row as the export gives it, every open column (the ones no mapping
    # reads too: a fault code, a downtime), for the questions computed on the rows;
    # only for a source that asks for it (`table`).
    row_cols = [k for k, h in enumerate(header) if str(h or "").strip() and k not in hidden] \
        if source.get("table") else None

    def decode(value, name, row):
        if not name or not value:
            return value, ""
        text = codelists[name].get(value)
        if text is None:
            plan.unknown_codes.setdefault(name, set()).add(value[:40])
            return value, ""
        return value, text

    by_ref = {e["ref"]: e for e in ents}
    for n, cells in rows:
        plan.rows += 1

        def cell(k):
            return cells[k].strip() if k is not None and k < len(cells) else ""
        rid = "|".join(cell(k) for k in id_cols)
        if not all(cell(k) for k in id_cols):
            plan.problem(n, "no record id")
            continue
        rec = Record(rid, n)
        rec.deleted = del_col is not None and fold(cell(del_col)) in del_values
        rec.acl_value = cell(acl_col)
        rec.title_value = cell(title_col)[:80]
        if row_cols is not None:
            rec.values = [[str(shown_header[k]).strip(), cell(k)] for k in row_cols]
        # The record's text: every used column but the record id and the delete mark,
        # a code with its meaning; offsets of each value for the mentions.
        decoded: dict[int, str] = {}
        for e in ents:
            if e["name_col"] is not None and e.get("codelist"):
                raw, text = decode(cell(e["name_col"]), e["codelist"], n)
                decoded[e["name_col"]] = text
        for r in rels:
            for k in r["label_cols"]:
                if k is not None and r.get("label_codelist"):
                    decoded[k] = decode(cell(k), r["label_codelist"], n)[1]
        open_cols = [k for k in range(len(header))
                     if k in used and k not in id_cols and k != del_col and k not in hidden]
        rec.text, rec.offsets = _render(shown_header, cell, decoded, open_cols)
        if prot_refs or hidden:
            rec.ptext, rec.poffsets = _render(shown_header, cell, decoded, [
                k for k in range(len(header)) if k in shown and k not in id_cols and k != del_col])
        if rec.deleted:
            plan.deleted_rows += 1
            plan.records.setdefault(rid, rec)
            if plan.records[rid] is not rec:
                plan.duplicates += 1
                plan.records[rid] = rec
            continue
        for e in ents:
            name = decoded.get(e["name_col"]) or cell(e["name_col"])
            attrs = {}
            for a, k in e["attr_cols"].items():
                value = cell(k)
                if value:
                    attrs[a] = iso_date(value) or value if a == "birth_date" else value
            if not name and not attrs.get("registry_number"):
                continue
            item = {"type": e["type"], "subtype": e["subtype"], "name": name, "attrs": attrs,
                    "span_col": e["name_col"] if name else e["attr_cols"].get("registry_number"),
                    "key_only": e["key_only"], "protected": e["ref"] in prot_refs}
            if e["type"] == "identifier":
                item["value"] = _identifier_value(name, e["subtype"], profile)
                if not item["value"] or item["value"] == "+":
                    plan.problem(n, "%s: no usable value" % e["ref"])
                    continue
            if e["type"] == "person" and e["person_key"]:
                key = person_key(salt, name, attrs.get("birth_place", ""),
                                 attrs.get("birth_date", ""), attrs.get("mother_name", ""))
                if key:
                    item["person_key"] = key
                    plan.person_keys += 1
            rec.entities[e["ref"]] = item
        for ref, item in rec.entities.items():
            parent = by_ref[ref].get("within")
            chain = []
            while parent:
                if parent not in rec.entities:
                    chain = None  # a cell without its unit is no place to share
                    break
                chain.append(rec.entities[parent]["name"])
                parent = by_ref[parent].get("within")
            if chain is None:
                plan.problem(n, "%s without the place it lies in" % ref)
                item["skip"] = True
            elif chain:
                item["within"] = " / ".join(reversed(chain))
        rec.entities = {ref: item for ref, item in rec.entities.items() if not item.get("skip")}
        for r in rels:
            if r["from"] not in rec.entities or r["to"] not in rec.entities:
                continue
            start, end = iso_date(cell(r["start_col"])), iso_date(cell(r["end_col"]))
            if cell(r["start_col"]) and not start or cell(r["end_col"]) and not end:
                plan.problem(n, "%s: a date that is not a date" % r["type"])
            labels = [decoded.get(k) or cell(k) for k in r["label_cols"]]
            rec.relations.append({"type": r["type"], "from": r["from"], "to": r["to"],
                                  "start": start or None, "end": end or None,
                                  "label": " / ".join(x for x in labels if x)[:300],
                                  "protected": r["protected"]})
        for ref, item in rec.entities.items():
            parent = by_ref[ref].get("within")
            if parent:
                rec.relations.append({"type": "PART_OF", "from": ref, "to": parent,
                                      "start": None, "end": None, "label": "",
                                      "protected": item["protected"]
                                      or rec.entities[parent]["protected"]})
        if not any(not item["protected"] for item in rec.entities.values()):
            plan.problem(n, "nothing to record (no name in any mapped column)" if not rec.entities
                         else "only protected data (no name in any open column)")
            continue
        if rid in plan.records:
            plan.duplicates += 1
        plan.records[rid] = rec
    return plan


def record_acl(source: dict, value: str) -> dict | None:
    """The record's own rule: the groups its column value names, plus `always`;
    nobody when neither gives a principal (an unknown institution code)."""
    acl = source.get("acl")
    if not acl:
        return None
    allow = list(acl["always"])
    value = (value or "").strip()
    if acl.get("column") and value:
        allow += acl["groups"].get(value, [])
        if acl.get("pattern") and _SAFE_VALUE.match(value):
            allow.append(acl["pattern"].replace("{value}", value.casefold()))
    return {"restricted": True, "allow": sorted(set(allow)), "deny": [],
            "classification": acl["classification"]}


def protected_acl(profile: dict, source: dict) -> dict:
    """The rule of a record's protected part (E29): the profile's protected
    principals only, marked so the view checks the membership the profile names
    at query time (visibility.Scope)."""
    level = (source.get("acl") or {}).get("classification", 0)
    return {"restricted": True, "allow": list(profile.get("protected_principals") or []),
            "deny": [], "classification": level, "protected": True}


# -- writing --------------------------------------------------------------------------

def _place_id(item: dict, rec: Record, ref: str, by_ref: dict, ids: dict) -> str:
    own = "place:%s" % fold(item["name"])
    parent = by_ref[ref].get("within")
    return "%s@%s" % (own, ids[parent]) if parent else own


def build_payloads(profile: dict, source: dict, rec: Record, folder: str, corpus_id: str,
                   base_acl, resolver, sticky_of, salt: bytes | None = None
                   ) -> tuple[dict, dict | None]:
    """The ingest payloads of one record, its people resolved (the caller holds the
    write lock: the worker thread): the open part and the protected part (E29;
    None when the source has none or the row names nobody in it). Both name the
    same ids for what they share (the log entry an informant reported).

    A protected person is never resolved like the others: its id comes from the
    protected record alone (or a reviewer's merge), it is never remembered, and
    it gives at most a review pair only a protected member sees."""
    by_ref = {e["ref"]: e for e in source["entities"]}
    doc_id = doc_id_of(source["id"], rec.record_id, corpus_id, folder)
    path = path_of(folder, source["id"], rec.record_id)
    pdoc_id, ppath = protected_doc_id(doc_id), protected_path(path)
    holding = {r["id"] for r in profile["relation_types"] if r.get("holding")}
    events = hashlib.sha1(("%s\0%s\0%s" % (corpus_id, folder.rstrip("/"), source["id"])
                           ).encode("utf-8")).hexdigest()[:12]
    ids: dict[str, str] = {}
    order = sorted(rec.entities, key=lambda ref: _depth(ref, by_ref))
    for ref in order:
        item = rec.entities[ref]
        if item["type"] == "identifier":
            ids[ref] = "id:%s:%s" % (item["subtype"] or "other", item["value"])
        elif item["type"] == "place":
            ids[ref] = _place_id(item, rec, ref, by_ref, ids)
        elif item["type"] == "event":
            # One log entry number in one folder of one source is one event.
            ids[ref] = "event:rec%s:%s" % (events, fold(item["name"]))
        elif item["type"] != "person":
            ids[ref] = "%s:%s" % (item["type"], fold(item["name"]))
    resolver.sticky = sticky_of(doc_id, corpus_id, path)
    try:
        for ref in order:
            item = rec.entities[ref]
            if item["type"] != "person" or item["protected"]:
                continue
            contacts = {ids[r["to"]] for r in rec.relations
                        if r["from"] == ref and r["type"] in holding and r["to"] in ids}
            attrs = {k: (v, 1) for k, v in item["attrs"].items()}
            if item.get("person_key"):
                attrs[PERSON_KEY_ATTR] = (item["person_key"], 1)
            if item["key_only"]:
                attrs[KEY_ONLY_ATTR] = ("1", 1)
            ids[ref] = _resolve_person(resolver, doc_id, ref, item, attrs, contacts, salt)
    finally:
        resolver.sticky = {}
    for ref in order:
        item = rec.entities[ref]
        if item["type"] == "person" and item["protected"]:
            # What it is related to here: the same name on the same log entry is
            # one informant (one row per subject), elsewhere it is not.
            anchors = sorted({ids[r["to"] if r["from"] == ref else r["from"]]
                              for r in rec.relations if ref in (r["from"], r["to"])
                              and (r["to"] if r["from"] == ref else r["from"]) in ids})
            ids[ref] = _protected_person(resolver, pdoc_id, ref, item, salt, anchors)
    content = _payload(profile, record_title(source, rec), rec, doc_id, path, corpus_id,
                       base_acl, ids,
                       [ref for ref in order if not rec.entities[ref]["protected"]],
                       [r for r in rec.relations if not r["protected"]], rec.text, rec.offsets)
    if not rec.has_protected():
        return content, None
    rels = [r for r in rec.relations if r["protected"]]
    refs = {ref for ref in order if rec.entities[ref]["protected"]} \
        | {x for r in rels for x in (r["from"], r["to"])}
    title = (source.get("protected") or {}).get("title") or source["title"]
    protected = _payload(profile, title, rec, pdoc_id, ppath, corpus_id, base_acl, ids,
                         [ref for ref in order if ref in refs], rels, rec.ptext, rec.poffsets,
                         open_refs={ref for ref in refs if not rec.entities[ref]["protected"]})
    return content, protected


def _payload(profile, title, rec, doc_id, path, corpus_id, base_acl, ids, refs, rels, text,
             offsets, open_refs=frozenset()) -> dict:
    """One document of a record: its entities (with what it states of them; of
    an open entity a protected part repeats only the mention), mentions and
    relations with the text as their evidence."""
    entities, mentions = {}, []
    for ref in refs:
        item = rec.entities[ref]
        gid = ids[ref]
        ent = entities.setdefault(gid, {"id": gid, "type": item["type"],
                                        "subtype": item["subtype"],
                                        "label": item["name"] or item["attrs"].get(
                                            "registry_number", ""), "attributes": []})
        if ref not in open_refs:
            for name, value in sorted(item["attrs"].items()):
                ent["attributes"].append({"name": name, "value": value, "page": 1})
            if item.get("person_key"):
                ent["attributes"].append({"name": PERSON_KEY_ATTR, "value": item["person_key"],
                                          "page": 1})
            if item["key_only"]:
                ent["attributes"].append({"name": KEY_ONLY_ATTR, "value": "1", "page": 1})
            if item.get("within"):
                ent["attributes"].append({"name": "within", "value": item["within"],
                                          "page": 1})
        span = offsets.get(item.get("span_col"))
        if span:
            mentions.append({"id": "%s:m%d" % (doc_id, len(mentions)), "entity_id": gid,
                             "text": span[2], "page": 1, "start": span[0], "end": span[1],
                             "method": "structured"})
    spec = {r["id"]: r for r in profile["relation_types"]}
    relations = {}
    for r in rels:
        a, b = ids[r["from"]], ids[r["to"]]
        if a == b:
            continue
        if spec[r["type"]]["symmetric"] and b < a:
            a, b = b, a
        key = (r["type"], a, b, r["start"], r["end"])
        if key in relations:
            continue
        rid = "%s:r%s" % (doc_id, hashlib.sha1(repr(key).encode("utf-8")).hexdigest()[:12])
        relations[key] = {"id": rid, "type": r["type"], "a": a, "b": b, "start": r["start"],
                          "end": r["end"], "raw_label": r["label"],
                          "evidence": [{"quote": text, "page": 1, "method": "structured",
                                        "confidence": 1.0}]}
    document = {"doc_id": doc_id, "corpus_id": corpus_id, "source_path": path,
                "title": title, "kind": RECORD_KIND, "pages": 1}
    if base_acl is not None:
        document["acl"] = base_acl
    return {"document": document, "entities": list(entities.values()), "mentions": mentions,
            "relations": list(relations.values())}


def _depth(ref: str, by_ref: dict) -> int:
    n, cur = 0, by_ref[ref].get("within")
    while cur:
        n += 1
        cur = by_ref[cur].get("within")
    return n


def _resolve_person(resolver, doc_id, ref, item, attrs, contacts, salt=None) -> str:
    """A record's person: with a name through the resolver; named only by a
    registry number, the one person already holding it (or a new one). A new
    person's id comes from its person key or (salted, since ids are shown) its
    registry number, so every import of it gives the same id."""
    reg = item["attrs"].get("registry_number")
    if item.get("person_key"):
        new_id = "person:" + hashlib.sha1(("key\0" + item["person_key"]).encode()).hexdigest()[:16]
    elif reg and salt:
        new_id = "person:" + hmac.new(salt, ("reg\0" + fold(reg)).encode("utf-8"),
                                      hashlib.sha256).hexdigest()[:16]
    else:
        new_id = ""
    if not item["name"]:
        with resolver.lock:
            holders = resolver.by_key.get("attr:registry_number:%s" % _attr_value(
                "registry_number", reg), set())
            fallback = "person:" + hashlib.sha1(("%s\0%s" % (doc_id, ref)).encode()
                                                ).hexdigest()[:16]
            if len(holders) == 1:
                pid = next(iter(holders))
            elif holders:
                # Several people hold the number: it names none of them for sure.
                pid = fallback
            else:
                pid = new_id or fallback
            pid = resolver.survivor(pid)
            resolver.remember_person(pid, [], {k: v for k, (v, _) in attrs.items()},
                                     doc_id=doc_id)
        return pid
    ent = LocalEntity(ref, "person", item["subtype"], [item["name"]], attrs, method="structured")
    return resolver.resolve(doc_id, ent, frozenset(), frozenset(contacts), item["key_only"],
                            new_id=new_id)


def _protected_person(resolver, doc_id, ref, item, salt=None, anchors=()) -> str:
    """A person of a protected record part (E29). Its id comes from the record
    alone -- its registry number (salted, in a namespace of its own) or person
    key, so one informant of many entries is one person to a protected member;
    without them its name on the same entities (`anchors`: the log entry), so
    the rows of one entry name one informant -- or from a reviewer's merge of
    it; it is never matched or remembered, only suggested for review
    (resolution.Resolver.suggest)."""
    reg = item["attrs"].get("registry_number")
    if reg and salt:
        new_id = "person:" + hmac.new(salt, ("protected-reg\0" + fold(reg)).encode("utf-8"),
                                      hashlib.sha256).hexdigest()[:16]
    elif item.get("person_key"):
        new_id = "person:" + hashlib.sha1(("protected-key\0" + item["person_key"]).encode()
                                          ).hexdigest()[:16]
    elif item["name"] and anchors:
        new_id = "person:" + hashlib.sha1("\0".join(["protected-name", fold(item["name"]),
                                                     *anchors]).encode("utf-8")).hexdigest()[:16]
    else:
        new_id = "person:" + hashlib.sha1(("%s\0%s" % (doc_id, ref)).encode()).hexdigest()[:16]
    pid = resolver.survivor(new_id)
    if pid == new_id:
        attrs = {k: (v, 1) for k, v in item["attrs"].items()}
        if item.get("person_key"):
            attrs[PERSON_KEY_ATTR] = (item["person_key"], 1)
        names = [item["name"]] if item["name"] else []
        resolver.suggest(doc_id, LocalEntity(ref, "person", item["subtype"], names, attrs,
                                             method="structured"), pid)
    return pid


def parse_record_payload(payload: dict, profile: dict, source: dict, as_of: str, rec: Record,
                         protected: bool = False):
    doc, entities, mentions, relations = parse_document_payload(payload, profile,
                                                                allow_hidden=True)
    doc.kind = RECORD_KIND
    doc.profile = tag_of(source["id"], as_of)
    text = rec.ptext if protected else rec.text
    doc.content_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    doc.record_acl = protected_acl(profile, source) if protected \
        else record_acl(source, rec.acl_value)
    doc.text = rag_text(source, rec, protected)
    doc.values = None if protected or rec.values is None else [list(p) for p in rec.values]
    return doc, entities, mentions, relations


def record_title(source: dict, rec: Record) -> str:
    """The open record's title: the source's, with its `title_column` value (the
    log entry's or ODIN number) when the profile names one."""
    return ("%s %s" % (source["title"], rec.title_value)) if rec.title_value \
        else source["title"]


def protected_title(source: dict) -> str:
    return (source.get("protected") or {}).get("title") or source["title"]


def rag_text(source: dict, rec: Record, protected: bool = False) -> str:
    """What of a record goes into the RAG (E29): the open text of a source the
    profile marks `rag`; never anything of a protected part."""
    return rec.text if source.get("rag") and not protected else ""


# -- the rows of the visible records (52/10, AJ10) -------------------------------------
# "Which maintainer's repair is followed by the same fault within 7 days?" is computed
# on the rows of a register, not read off the graph (the mapping makes people and
# identifiers of a row; a fault code, a date or a downtime may be no entity at all).
# The adapter loads these rows into its table engine and queries them.

MAX_RECORD_ROWS = MAX_ROWS


def _source_of_tag(tag: str) -> str:
    if not tag.startswith(TAG_PREFIX) or tag.endswith(REMOVED_SUFFIX):
        return ""
    return tag[len(TAG_PREFIX):].rsplit("@", 1)[0]


def _quote_values(quote: str) -> list[list[str]]:
    """[[column, value], ...] read back from a record's text ("Column: value; ...")."""
    out = []
    for part in (quote or "").split("; "):
        column, sep, value = part.partition(": ")
        if sep and column.strip():
            out.append([column.strip(), value.strip()])
        elif out:
            out[-1][1] += "; " + part  # a value holding "; " itself
    return out


def record_rows(view, profile: dict, source: str | None = None, limit: int = 5000,
                with_rows: bool = True) -> dict:
    """The open records the caller may see, per structured source that keeps its
    rows (`table`; never a protected part): its columns and
    rows, each with the record's document, path and title. A record kept before its
    row was (an import of an earlier version) is read back from its text: only its
    mapped columns (`from_text` counts them); a re-import gives the whole row."""
    specs = {s["id"]: s for s in profile.get("structured_sources") or [] if s.get("table")}
    docs = []
    for doc in view.record_documents():
        sid = _source_of_tag(doc.profile or "")
        if sid not in specs or is_protected_path(doc.source_path) or is_protected(doc):
            continue
        if source and sid != source:
            continue
        docs.append((sid, doc))
    quotes = view.record_quotes([d.doc_id for _, d in docs if d.values is None])
    groups: dict[str, dict] = {}
    left = max(0, int(limit))
    truncated = False
    for sid, doc in docs:
        values = doc.values
        from_text = values is None
        if from_text:
            values = _quote_values(quotes.get(doc.doc_id, ""))
            if not values:
                continue
        spec = specs[sid]
        group = groups.setdefault(sid, {
            "id": sid, "title": spec.get("title") or sid, "label": spec.get("label") or {},
            "key_columns": list(spec.get("record_id") or []), "columns": [], "count": 0,
            "from_text": 0, "folders": [], "rows": []})
        group["from_text"] += int(from_text)
        group["count"] += 1
        folder = doc.source_path.split("/%s/" % RECORDS_DIR, 1)[0]
        if folder not in group["folders"]:
            group["folders"].append(folder)
        for column, _ in values:
            if column not in group["columns"]:
                group["columns"].append(column)
        if not with_rows:
            continue
        if left <= 0:
            truncated = True
            continue
        left -= 1
        group["rows"].append({"record": doc.doc_id, "path": doc.source_path,
                              "corpus_id": doc.corpus_id, "title": doc.title,
                              "cells": dict(values)})
    out = []
    for group in groups.values():
        cols = group["columns"]
        group["rows"] = [{"record": r["record"], "path": r["path"], "corpus_id": r["corpus_id"],
                          "title": r["title"], "values": [r["cells"].get(c, "") for c in cols]}
                         for r in group["rows"]]
        if not with_rows:
            del group["rows"]
        out.append(group)
    return {"sources": sorted(out, key=lambda g: g["id"]), "truncated": truncated}


# -- the RAG copy of the open records (E29) -------------------------------------------
# The adapter keeps the RAG in line with the graph per folder (adapter/record_rag.py):
# it lists the records here and there by path and tag, fetches the changed ones and
# drops what the graph no longer has. A record's RAG path is its graph path with a
# readable last segment (the title and the start of the hash): the citation shows it.

def rag_path(doc) -> str:
    head, tail = doc.source_path.rsplit("/", 1)
    label = re.sub(r"[\x00-\x1f/\\]+", "-", doc.title or "").strip(" .-")[:120] or "record"
    return "%s/%s (%s)" % (head, label, tail[:12])


def rag_documents(store, profile: dict, corpus_id: str, folder: str) -> list:
    """The open record documents of `folder` whose source goes into the RAG,
    sorted by their RAG path; protected parts and removal marks never."""
    sources = {s["id"] for s in profile.get("structured_sources") or [] if s.get("rag")}
    if not sources:
        return []
    root = records_root(folder)
    with store._lock:
        docs = [store.documents.get(d) for d in store.doc_ids_by_path(corpus_id, root, True, True)]
    out = []
    for doc in docs:
        if doc is None or doc.kind != RECORD_KIND or not doc.text \
                or doc.profile.endswith(REMOVED_SUFFIX) or is_protected_path(doc.source_path) \
                or (doc.record_acl or {}).get("protected"):
            continue
        rest = doc.source_path[len(root) + 1:].split("/")
        if len(rest) == 2 and rest[0] in sources:
            out.append(doc)
    return sorted(out, key=rag_path)


def rag_item(doc, with_text: bool = False) -> dict:
    """{path, tag[, title, text, require, require_classification]} of one record:
    `require` is its own rule (the RAG's AND gate), None without one."""
    rule = doc.record_acl
    require = sorted(rule.get("allow") or []) if rule is not None else None
    level = rule.get("classification", 0) if rule is not None else None
    path = rag_path(doc)
    tag = hashlib.sha256(json.dumps([path, doc.title, doc.text, require, level],
                                    ensure_ascii=False).encode("utf-8")).hexdigest()[:32]
    out = {"path": path, "tag": tag}
    if with_text:
        out.update(title=doc.title, text=doc.text, require=require,
                   require_classification=level)
    return out
