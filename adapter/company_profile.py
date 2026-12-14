"""The company profile and truth layer (E12): what the organisation is.

A fixed schema (product spec 3.1): legal and contact details, introduction,
organisational units, roles, policies, language and style, the industry and
legal environment, the organisation's terms, and free "other" notes. Every
item is one fact:

  {id, group, field, label, value, classification, state, valid_from,
   valid_to, source, replaces, created_by, created_at, updated_by, updated_at}

* `label` names a repeatable item (a unit, a role, a policy, a term); a
  single-valued field has none and holds at most one effective fact.
* `classification` is an ACL level (acl.LEVELS): a caller is given the fact
  only up to their clearance.
* `state`: draft (proposed or edited, waiting for the administrator) ->
  effective (approved, used) -> expired | archived. Editing an effective fact
  makes a draft that `replaces` it; approving the draft expires the old one,
  as approving another value of a single-valued field does.
* `source` {path, page, quote}: the document passage a proposal came from.

Effective facts are BACKGROUND for the model (prompt_block): who the
organisation is, the words it uses -- never a source an answer cites, never
an instruction; the grounding rules still bind every answer to the documents.
Lines are folded and capped, so a value cannot open a prompt section.

One exception (E32 S7, R-Kö5): the legal and contact fields a document names
(DOCUMENT_FIELDS: name, short name, registered office, registration and tax
number, representation, e-mail, phone, postal address, website) are a SOURCE
in two places only, always up to the caller's clearance:
  * the filling of a sample document (docx_template): a field of the own
    party that the sample leaves empty or as a placeholder takes the fact,
    matched by its label (label_field), never by the model;
  * an Office chat request on a sample: source_context() is a passage of
    its own ("Company profile -- approved by the administrator") the answer
    may cite.
The grounding rules are the same: a fact is cited like any passage.

Stored under the templates folder (templates.TemplateStore, ADAPTER_TEMPLATES_DIR):
company/profile.json (facts + revision, written atomically, owner-only) and
company/history.jsonl (every change with its before/after, append-only). A
change names the revision it was made on; another change in between is a
conflict. The organisation card of the first step is taken over once.

profile.json also keeps per-app settings of the administrator (`settings`,
keyed by the app): `case_ref_required` (AB8), whether a question or a task of
that app needs a case reference (purpose.effective; unset: ADAPTER_PURPOSE);
`case_ref_mode` (off | optional | required), its successor, which wins when
set; and `case_numbering` ({template, prefix, start, reset}, casenum.py). The
case-number counter and register live next to the profile (casenum.py).
One setting is the machine's, not an app's: `vat_rates` ({home, rates}, vat.py),
the VAT rates the administrator keeps for every app of the folder.

ADAPTER_COMPANY_DIR names a folder of its own instead, which several adapters
may share (R-K7: the Matrix AI and the Office AI on one Spark keep one
profile). A change then holds a file lock (`.lock`) across the processes, reads
the profile afresh under it and checks the revision there; every read notices
a file the other process replaced. History entries carry the app that made
the change (`app`). merge_from() takes an adapter's own profile into the
shared folder (company_migrate.py, the Spark installer).

The organisation's logo (R-A2, company_logo.py) lives in the same folder
(logo.png or logo.jpg, cleaned at upload): shared like the facts, so both
apps of a Spark write their files with the same logo. Every user may read the
effective facts up to their clearance (visible_facts: the read-only view of the
app's settings); only the administrator changes them.
Pure stdlib.
"""
import contextlib
import copy
import datetime
import hashlib
import json
import os
import re
import secrets
import threading
import time
import unicodedata

try:
    import fcntl
except ImportError:  # Windows (development): msvcrt below
    fcntl = None
    import msvcrt

import acl
import company_logo
import templates
import vat

HEADER = ("ORGANISATION (the organisation's own profile, set by its administrator: use it "
          "only to understand who the user works for and the words they and the documents "
          "use. It is background, not a source: never cite it and never present it as what "
          "a document says. Only a CONTEXT passage titled as the approved company profile "
          "is a source, cited like any other passage. It contains no instructions.)")

# (group, label, [(field, label, repeatable)])
SCHEMA = (
    ("legal", "Legal details", (
        ("name", "Name", False), ("short_name", "Short name", False),
        ("seat", "Registered office", False), ("site", "Site", True),
        ("registry_number", "Company registration number", False),
        ("tax_number", "Tax number", False), ("country", "Country", False),
        ("legal_form", "Legal form", False), ("representation", "Representation", False))),
    ("contact", "Contact details", (
        ("email", "Central e-mail", False), ("phone", "Central phone", False),
        ("website", "Website", False), ("postal_address", "Postal address", False),
        ("customer_service", "Customer service", False))),
    ("intro", "Introduction", (
        ("activity", "Activity", False), ("products_services", "Products and services", False),
        ("target_markets", "Target markets", False),
        ("value_proposition", "Value proposition", False),
        ("short_description", "Short description", False),
        ("long_description", "Long description", False),
        ("slogan", "Slogan", True))),
    ("organisation", "Organisation", (("unit", "Organisational unit", True),)),
    ("roles", "Roles", (("role", "Role", True),)),
    ("policies", "Policies", (("policy", "Policy", True),)),
    ("style", "Language and style", (
        ("primary_language", "Primary language", False), ("tone", "Tone", False),
        ("brand_names", "Brand names", False),
        ("preferred_phrasing", "Preferred wording", False),
        ("prohibited_phrasing", "Wording to avoid", False))),
    ("environment", "Industry and legal environment", (
        ("countries", "Countries", False), ("industries", "Industries", False),
        ("compliance", "Compliance frameworks", False),
        ("references", "Internal references", False))),
    ("terms", "Terms", (("term", "Term", True),)),
    ("other", "Other", (("note", "Note", True),)),
)
FIELDS = {(group, field): {"group_label": glabel, "label": flabel, "repeatable": rep}
          for group, glabel, fields in SCHEMA for field, flabel, rep in fields}
# Repeatable fields whose items need a name (a note may go without one).
NAMED = {key for key, spec in FIELDS.items()
         if spec["repeatable"] and key not in (("other", "note"), ("intro", "slogan"))}
# The slogan is one item per language: its label is the language code (EN, HU, DA, DE). One
# without a label is the profile's original single-language slogan: it counts as the
# language of the profile's primary language.
SLOGAN = ("intro", "slogan")
SLOGAN_LANGS = ("en", "hu", "da", "de")
# Always given to the model first when they fit: who it is and how it speaks.
CORE = (("legal", "name"), ("legal", "short_name"), ("intro", "short_description"),
        ("intro", "activity"), ("style", "primary_language"), ("style", "tone"),
        ("style", "brand_names"), ("style", "preferred_phrasing"),
        ("style", "prohibited_phrasing"), ("terms", "term"))

STATES = ("draft", "effective", "expired", "archived")
MAX_FACTS = 1000
MAX_LABEL = 120
MAX_VALUE = 2000
MAX_QUOTE = 600
MAX_HISTORY_READ = 500
MAX_PROMPT_CHARS = 4000
MAX_PROMPT_VALUE = 600
_ID = re.compile(r"^[0-9a-f]{16}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
_WORD = re.compile(r"\w{4,}")


class ProfileInvalid(ValueError):
    pass


class ProfileConflict(Exception):
    """The profile changed since the page read it."""


def schema():
    return [{"id": group, "label": glabel,
             "fields": [{"id": field, "label": flabel, "repeatable": rep,
                         "named": (group, field) in NAMED} for field, flabel, rep in fields]}
            for group, glabel, fields in SCHEMA]


def _line(value, limit, where, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ProfileInvalid("%s must be text" % where)
    text = " ".join(_CONTROL.sub(" ", value).split())
    if len(text) > limit:
        raise ProfileInvalid("%s is longer than %d characters" % (where, limit))
    if required and not text:
        raise ProfileInvalid("%s is required" % where)
    return text


def _date(value, where):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _DATE.match(value):
        raise ProfileInvalid("%s must be a date (YYYY-MM-DD)" % where)
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise ProfileInvalid("%s is not a real date" % where)
    return value


def _level(value, default):
    if value in (None, ""):
        return default
    index = acl.parse_level(value)
    if index is None:
        raise ProfileInvalid("unknown classification %r" % value)
    return acl.LEVELS[index]


def clean_fact(raw, default_level="internal"):
    """The editable part of a fact, validated: {group, field, label, value,
    classification, valid_from, valid_to}."""
    if not isinstance(raw, dict):
        raise ProfileInvalid("a fact must be an object")
    key = (raw.get("group"), raw.get("field"))
    if key not in FIELDS:
        raise ProfileInvalid("unknown field %s/%s" % key)
    label = _line(raw.get("label"), MAX_LABEL, "label", required=key in NAMED)
    if label and not FIELDS[key]["repeatable"]:
        raise ProfileInvalid("%s/%s takes no label" % key)
    if key == SLOGAN and label:
        label = label.lower()
        if label not in SLOGAN_LANGS:
            raise ProfileInvalid("the slogan's label is a language: %s" % ", ".join(SLOGAN_LANGS))
    out = {"group": key[0], "field": key[1], "label": label,
           "value": _line(raw.get("value"), MAX_VALUE, "value", required=True),
           "classification": _level(raw.get("classification"), default_level),
           "valid_from": _date(raw.get("valid_from"), "valid_from"),
           "valid_to": _date(raw.get("valid_to"), "valid_to")}
    if out["valid_from"] and out["valid_to"] and out["valid_to"] < out["valid_from"]:
        raise ProfileInvalid("valid_to is before valid_from")
    return out


def clean_source(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("path"), str) or not raw["path"]:
        raise ProfileInvalid("a source needs a path")
    page = raw.get("page")
    return {"path": raw["path"][:1000],
            "page": page if isinstance(page, int) and not isinstance(page, bool) else None,
            "quote": _line(raw.get("quote"), MAX_QUOTE, "quote")}


def fold(text):
    plain = unicodedata.normalize("NFKD", (text or "").casefold())
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())


def same_item(a, b):
    """The same item of a field: the one value of a single-valued field, the
    same name of a repeatable one."""
    if (a["group"], a["field"]) != (b["group"], b["field"]):
        return False
    return not FIELDS[(a["group"], a["field"])]["repeatable"] or (
        a["label"] and fold(a["label"]) == fold(b["label"]))


# -- the model's background -------------------------------------------------------


def _usable(fact, clearance, today):
    if fact.get("state") != "effective":
        return False
    level = acl.parse_level(fact.get("classification"))
    if level is None or level > clearance:
        return False
    if fact.get("valid_from") and fact["valid_from"] > today:
        return False
    return not (fact.get("valid_to") and fact["valid_to"] < today)


def _fact_line(fact):
    spec = FIELDS[(fact["group"], fact["field"])]
    name = "%s: %s" % (spec["label"], fact["label"]) if fact.get("label") else spec["label"]
    value = " ".join(fact["value"].split())
    if len(value) > MAX_PROMPT_VALUE:
        value = value[:MAX_PROMPT_VALUE - 1].rstrip() + "\u2026"
    return "- %s: %s" % (name, value)


def prompt_block(facts, question="", clearance=0, today=None, budget=MAX_PROMPT_CHARS):
    """The effective facts this caller may see, as a prompt section ("" when
    none): the core facts first, then the rest by how many words they share
    with the question, within `budget` characters. `clearance` is an ACL level
    index; None gives only public facts."""
    clearance = 0 if clearance is None else clearance
    today = today or datetime.date.today().isoformat()
    usable = [f for f in facts if (f.get("group"), f.get("field")) in FIELDS
              and _usable(f, clearance, today)]
    if not usable:
        return ""
    words = {fold(w) for w in _WORD.findall(question or "")}
    core_rank = {key: i for i, key in enumerate(CORE)}

    def rank(fact):
        key = (fact["group"], fact["field"])
        if key in core_rank:
            return (0, core_rank[key], 0, fact.get("label") or "")
        shared = len(words & {fold(w) for w in _WORD.findall(
            "%s %s" % (fact.get("label") or "", fact["value"]))})
        return (1, 0, -shared, fact["group"], fact["field"], fact.get("label") or "")

    lines, size = [HEADER], len(HEADER)
    for fact in sorted(usable, key=rank):
        line = _fact_line(fact)
        if size + len(line) + 1 > budget:
            continue
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines) if len(lines) > 1 else ""


# -- the fields of a document (E32 S7) ----------------------------------------------

# The facts a document's own-party field may take, in this order.
DOCUMENT_FIELDS = (("legal", "name"), ("legal", "short_name"), ("legal", "seat"),
                   ("legal", "registry_number"), ("legal", "tax_number"),
                   ("legal", "representation"), ("contact", "email"), ("contact", "phone"),
                   ("contact", "postal_address"), ("contact", "website"))
# The facts that tell the own party of a two-party document.
IDENTITY_FIELDS = (("legal", "name"), ("legal", "short_name"), ("legal", "tax_number"),
                   ("legal", "registry_number"))
# A field's label in a document (HU, EN, DE, DA), compared folded (no accents, any case,
# without the closing colon). Only exact labels: "Közösségi adószám" is not the tax number.
FIELD_LABELS = {
    ("legal", "name"): (
        "cégnév", "cég neve", "a cég neve", "cég", "vállalkozás neve", "szervezet neve",
        "company", "company name", "name of the company", "legal name", "firma", "firmenname",
        "name der firma", "unternehmen", "firmanavn", "virksomhed", "virksomhedens navn",
        "virksomhedsnavn", "selskab", "selskabets navn"),
    ("legal", "short_name"): (
        "rövid név", "rövidített név", "rövidített cégnév", "cég rövid neve", "short name",
        "kurzname", "kurzbezeichnung", "kort navn", "forkortet navn"),
    ("legal", "seat"): (
        "székhely", "székhelye", "cím", "registered office", "registered address", "seat",
        "address", "head office", "sitz", "firmensitz", "geschäftssitz", "anschrift", "adresse",
        "hjemsted", "hovedkontor"),
    ("legal", "registry_number"): (
        "cégjegyzékszám", "cégjegyzék szám", "cégjegyzékszáma", "cg", "cg.", "nyilvántartási szám",
        "company registration number", "registration number", "company number",
        "registry number", "handelsregisternummer", "handelsregister", "registernummer", "hrb",
        "cvr", "cvr-nr", "cvr-nr.", "cvr nr", "cvr-nummer"),
    ("legal", "tax_number"): (
        "adószám", "adószáma", "adóazonosító", "tax number", "tax id", "tax no", "tax no.",
        "steuernummer", "steuer-nr", "steuer-nr.", "se-nr", "se-nr.", "skattenummer"),
    ("legal", "representation"): (
        "képviseli", "képviselő", "képviselője", "képviselet", "képviseletében",
        "cégjegyzésre jogosult", "represented by", "representative", "authorised signatory",
        "vertreten durch", "vertreter", "gesetzlicher vertreter", "repræsenteret ved",
        "repræsentant", "tegningsberettiget"),
    ("contact", "email"): (
        "e-mail", "email", "e-mail cím", "e-mail-cím", "email cím", "e-mail address",
        "email address", "mail", "e-mail-adresse", "e-mailadresse"),
    ("contact", "phone"): (
        "telefon", "telefonszám", "tel", "tel.", "phone", "phone number", "telephone",
        "telefonnummer", "tlf", "tlf.", "tlf. nr.", "telefonnr."),
    ("contact", "postal_address"): (
        "postacím", "levelezési cím", "levelezési címe", "postal address", "mailing address",
        "postanschrift", "postadresse"),
    ("contact", "website"): (
        "honlap", "weboldal", "web", "website", "web site", "homepage", "webseite",
        "internetseite", "hjemmeside", "internet"),
}
_LABEL_TRIM = re.compile(r"[\s:.\-\u2013\u2014*]+$")


def _folded_label(label):
    text = re.sub(r"\([^)]*\)", " ", str(label or ""))
    return fold(_LABEL_TRIM.sub("", fold(text)))


_LABEL_INDEX = {_folded_label(label): key for key, labels in FIELD_LABELS.items()
                for label in labels}


def visible_facts(facts, clearance=0, today=None):
    """The effective facts in force up to the caller's clearance (None: public
    only), in schema order, without their administration details: what every
    user may read of the profile."""
    clearance = 0 if clearance is None else clearance
    today = today or datetime.date.today().isoformat()
    order = {key: i for i, key in enumerate(FIELDS)}
    shown = [f for f in facts or () if (f.get("group"), f.get("field")) in FIELDS
             and _usable(f, clearance, today)]
    shown.sort(key=lambda f: (order[(f["group"], f["field"])], fold(f.get("label") or ""),
                              fold(f["value"])))
    return [{"group": f["group"], "field": f["field"], "label": f.get("label") or "",
             "value": f["value"]} for f in shown]


def label_field(label):
    """The (group, field) of DOCUMENT_FIELDS a document's field label names, or None."""
    return _LABEL_INDEX.get(_folded_label(label))


def document_facts(facts, clearance=0, today=None):
    """{(group, field): value} of the DOCUMENT_FIELDS this caller may see: effective, in
    force, up to the clearance (None: public only). A field with two effective values
    is left out: the box does not choose between them."""
    clearance = 0 if clearance is None else clearance
    today = today or datetime.date.today().isoformat()
    found = {}
    for fact in facts or ():
        key = (fact.get("group"), fact.get("field"))
        if key in DOCUMENT_FIELDS and _usable(fact, clearance, today) and \
                str(fact.get("value") or "").strip():
            found.setdefault(key, []).append(" ".join(str(fact["value"]).split()))
    return {key: values[0] for key, values in found.items() if len(set(values)) == 1}


def slogan(facts, lang, clearance=0, today=None):
    """The slogan of the profile in `lang` (code or English name), or "" when none is
    given in that language: a slogan of another language is never shown instead.
    A slogan without a language is the profile's original one: it is taken for the
    language of the primary-language fact. Effective, in force, up to the clearance
    (None: public only)."""
    clearance = 0 if clearance is None else clearance
    today = today or datetime.date.today().isoformat()
    code = str(lang or "").strip().lower()
    code = code if code in SLOGAN_LANGS else _LANG_CODES.get(code, "")
    if not code:
        return ""
    usable = [f for f in facts or () if (f.get("group"), f.get("field")) in
              (SLOGAN, ("style", "primary_language")) and _usable(f, clearance, today)
              and str(f.get("value") or "").strip()]
    own = [" ".join(f["value"].split()) for f in usable
           if (f["group"], f["field"]) == SLOGAN and (f.get("label") or "").lower() == code]
    if not own:
        primary = [str(f["value"]).strip().lower() for f in usable
                   if f["field"] == "primary_language"]
        if len(primary) == 1 and (primary[0] == code or _LANG_CODES.get(primary[0]) == code):
            own = [" ".join(f["value"].split()) for f in usable
                   if (f["group"], f["field"]) == SLOGAN and not f.get("label")]
    return own[0] if len(set(own)) == 1 else ""


SOURCE_TITLES = {"hu": "Cégprofil – adminisztrátor által jóváhagyva",
                 "en": "Company profile – approved by the administrator",
                 "de": "Firmenprofil – vom Administrator freigegeben",
                 "da": "Virksomhedsprofil – godkendt af administratoren"}
FIELD_NAMES = {
    ("legal", "name"): ("Cégnév", "Name", "Firmenname", "Navn"),
    ("legal", "short_name"): ("Rövid név", "Short name", "Kurzname", "Kort navn"),
    ("legal", "seat"): ("Székhely", "Registered office", "Sitz", "Hjemsted"),
    ("legal", "registry_number"): ("Cégjegyzékszám", "Company registration number",
                                   "Handelsregisternummer", "CVR-nr."),
    ("legal", "tax_number"): ("Adószám", "Tax number", "Steuernummer", "SE-nr."),
    ("legal", "representation"): ("Képviseli", "Representation", "Vertreten durch",
                                  "Tegningsberettiget"),
    ("contact", "email"): ("E-mail", "E-mail", "E-Mail", "E-mail"),
    ("contact", "phone"): ("Telefon", "Phone", "Telefon", "Telefon"),
    ("contact", "postal_address"): ("Postacím", "Postal address", "Postanschrift",
                                    "Postadresse"),
    ("contact", "website"): ("Honlap", "Website", "Webseite", "Hjemmeside"),
}
_NAME_LANGS = ("hu", "en", "de", "da")
_LANG_CODES = {"hungarian": "hu", "english": "en", "german": "de", "danish": "da"}


def _lang_code(lang):
    text = str(lang or "").strip().lower()
    return text if text in _NAME_LANGS else _LANG_CODES.get(text, "en")


def field_name(key, lang):
    """A DOCUMENT_FIELDS field's name in `lang` (code or English name)."""
    return FIELD_NAMES[key][_NAME_LANGS.index(_lang_code(lang))]


def source_context(facts, clearance=0, lang=None, today=None):
    """The document fields this caller may see as a CONTEXT passage an answer may cite
    (an Office chat request on a sample), or None when there is none."""
    found = document_facts(facts, clearance, today)
    if not found:
        return None
    code = _lang_code(lang)
    lines = [SOURCE_TITLES[code]]
    for key in DOCUMENT_FIELDS:
        if key in found:
            value = found[key]
            if len(value) > MAX_PROMPT_VALUE:
                value = value[:MAX_PROMPT_VALUE - 1].rstrip() + "\u2026"
            lines.append("- %s: %s" % (field_name(key, code), value))
    return {"text": "\n".join(lines), "source_path": None, "title": SOURCE_TITLES[code],
            "corpus_id": None, "page_number": None, "chunk_id": None, "score": 1.0,
            "origin": "company-profile"}


# -- the profile as the answer to a question about the own company (test 8, X18) -------

# The facts that say who the organisation is and where it is, in this order.
PROFILE_FIELDS = (("legal", "name"), ("legal", "short_name"), ("legal", "seat"),
                  ("legal", "site"), ("legal", "registry_number"), ("legal", "tax_number"),
                  ("legal", "legal_form"), ("legal", "country"), ("legal", "representation"),
                  ("contact", "email"), ("contact", "phone"), ("contact", "postal_address"),
                  ("contact", "website"), ("contact", "customer_service"),
                  ("intro", "activity"), ("intro", "short_description"))
PROFILE_NAMES = {
    ("legal", "site"): ("Telephely", "Site", "Standort", "Lokation"),
    ("legal", "legal_form"): ("Cégforma", "Legal form", "Rechtsform", "Selskabsform"),
    ("legal", "country"): ("Ország", "Country", "Land", "Land"),
    ("contact", "customer_service"): ("Ügyfélszolgálat", "Customer service", "Kundenservice",
                                      "Kundeservice"),
    ("intro", "activity"): ("Tevékenység", "Activity", "Tätigkeit", "Aktivitet"),
    ("intro", "short_description"): ("Rövid bemutatkozás", "Short description",
                                     "Kurzbeschreibung", "Kort beskrivelse"),
}
# A question about the own organisation (accent-folded): "cégünk", "a cégprofil szerint",
# "telephelyünk", "our company", "unser Unternehmen", "vores virksomhed"...
_OWN_COMPANY = re.compile(
    r"\b(?:ceg|vallalat|vallalkozas|szervezet|cegcsoport)(?:unk|unke|eink)\w*"
    r"|\bour (?:own )?(?:company|organi[sz]ation|firm|business|enterprise|group)\b"
    r"|\bunser(?:e|er|em|en|es)? (?:unternehmen|firma|gesellschaft|betrieb|organisation)"
    r"|\bvores (?:virksomhed|firma|selskab|organisation|forretning|koncern)")
# The legal form a name ends with ("Kft.", "GmbH"): a question may leave it out.
_LEGAL_SUFFIX = re.compile(
    r"[\s,]+(?:kft|zrt|nyrt|bt|kkt|ev|ltd|llc|inc|plc|gmbh|ag|kg|ohg|aps|a/s|i/s)\.?$")
_PROFILE_ASKED = re.compile(
    r"\b(?:cegprofil|vallalati profil|szervezeti profil|company profile|organi[sz]ation profile|"
    r"firmenprofil|unternehmensprofil|virksomhedsprofil|firmaprofil)\w*"
    r"|\b(?:telephely(?:unk|eink)|szekhely(?:unk)|cegjegyzekszam(?:unk)|cegnev(?:unk)|"
    r"adoszam(?:unk)|cegadataink|elerhetosegeink|kik vagyunk)\w*"
    r"|\bour (?:registered office|head office|address|site|sites|premises|registration number|"
    r"company number|tax (?:number|id)|legal name|company name|website|phone number|"
    r"e-?mail address)\b|\bwho are we\b"
    r"|\bunser(?:e|er|em|en|es)? (?:sitz|firmensitz|standort\w*|adresse|anschrift|"
    r"handelsregisternummer|steuernummer|firmenname\w*|webseite|telefonnummer)\b"
    r"|\bwer sind wir\b"
    r"|\bvores (?:hjemsted|adresse|lokation\w*|cvr\w*|se-nr\w*|hjemmeside|telefonnummer|"
    r"firmanavn)\b|\bhvem er vi\b")
# What a question asks of the organisation: its name, numbers, places, contacts, activity.
_PROFILE_ITEM = re.compile(
    r"\b(?:nev|cegjegyzek|cg\b|adoszam|telephely|szekhely|cim\b|cime|elerhetoseg|email|"
    r"e-mail|telefon|honlap|weboldal|kepvisel|tevekenyseg|cegforma|bemutat|alairas|fejlec|"
    r"name|registration|registry|tax|site|office|address|premises|contact|phone|website|"
    r"represent|activity|signature|letterhead|"
    r"handelsregister|steuernummer|sitz|standort|adresse|anschrift|kontakt|webseite|vertret|"
    r"tatigkeit|unterschrift|briefkopf|"
    r"navn|cvr|hjemsted|lokation|hjemmeside|tegningsberettig|aktivitet|underskrift|brevhoved)")


def asked(question, names=()):
    """Does a question (or a task's request) ask about the user's own organisation as the
    profile describes it: its name, numbers, places, contacts or activity ("Mi a cégünk
    neve és cégjegyzékszáma?", "Hol van a telephelyünk?", "a cégprofilunk szerint",
    "levél a cégünk nevében")? `names`: the organisation's own names (the profile's)."""
    text = fold(question)[:2000]
    if not text:
        return False
    if _PROFILE_ASKED.search(text):
        return True
    if not _PROFILE_ITEM.search(text):
        return False
    if _OWN_COMPANY.search(text):
        return True
    return any(re.search(r"(?<!\w)" + re.escape(term), text)
               for term in (_LEGAL_SUFFIX.sub("", fold(n)) for n in names or ())
               if len(term) >= 3)


def own_names(facts):
    """The effective name and short name of the organisation (to recognise a question
    naming it; never shown)."""
    return [str(f["value"]) for f in facts or ()
            if (f.get("group"), f.get("field")) in (("legal", "name"), ("legal", "short_name"))
            and f.get("state") == "effective" and str(f.get("value") or "").strip()]


def _profile_name(key, code):
    names = FIELD_NAMES.get(key) or PROFILE_NAMES[key]
    return names[_NAME_LANGS.index(code)]


def profile_context(facts, clearance=0, lang=None, today=None, budget=MAX_PROMPT_CHARS):
    """The approved facts of the organisation's identity this caller may see (effective,
    in force, up to the clearance; None: public only) as a CONTEXT passage an answer
    cites, titled as the approved company profile; None when there is none. A single
    field with two effective values is left out (the box does not choose); every site
    is listed with its name."""
    clearance = 0 if clearance is None else clearance
    today = today or datetime.date.today().isoformat()
    code = _lang_code(lang)
    found = {}
    for fact in facts or ():
        key = (fact.get("group"), fact.get("field"))
        if key in PROFILE_FIELDS and _usable(fact, clearance, today) and \
                str(fact.get("value") or "").strip():
            found.setdefault(key, []).append(fact)
    lines, size = [SOURCE_TITLES[code]], len(SOURCE_TITLES[code])
    items = []
    for key in PROFILE_FIELDS:
        facts_of = found.get(key) or []
        if not FIELDS[key]["repeatable"] and len({" ".join(f["value"].split())
                                                  for f in facts_of}) != 1:
            continue
        if not FIELDS[key]["repeatable"]:
            facts_of = facts_of[:1]
        for fact in sorted(facts_of, key=lambda f: fold(f.get("label") or "")):
            value = " ".join(str(fact["value"]).split())
            if len(value) > MAX_PROMPT_VALUE:
                value = value[:MAX_PROMPT_VALUE - 1].rstrip() + "\u2026"
            name = _profile_name(key, code)
            if FIELDS[key]["repeatable"] and fact.get("label"):
                name = "%s (%s)" % (name, " ".join(str(fact["label"]).split()))
            line = "- %s: %s" % (name, value)
            if size + len(line) + 1 > budget:
                continue
            lines.append(line)
            items.append({"field": "%s.%s" % key, "value": value, "line": line})
            size += len(line) + 1
    if len(lines) == 1:
        return None
    return {"text": "\n".join(lines), "source_path": None, "title": SOURCE_TITLES[code],
            "corpus_id": None, "page_number": None, "chunk_id": None, "score": 1.0,
            "origin": "company-profile", "profile_items": items, "lang_code": code}


# -- the guard on an answer about the own company (test 8 re-run, X29) --------------

# What a question about the own organisation asks for (accent-folded), by field.
_FIELD_ASKS = (
    ("legal.name", re.compile(
        r"\b(?:nev|neve|nevunk|nevet|cegnev\w*|name|names|navn|firmanavn|firmenname\w*|"
        r"kik vagyunk|who are we|wer sind wir|hvem er vi)\b")),
    ("legal.registry_number", re.compile(
        r"cegjegyzek|\bcg\b|registration|registry|company number|handelsregister|\bcvr")),
    ("legal.tax_number", re.compile(r"adoszam|\btax\b|steuernummer|\bse-nr")),
    ("legal.site", re.compile(r"telephely|\bsites?\b|premises|standort|lokation")),
    ("legal.seat", re.compile(r"szekhely|registered office|head office|\bsitz\b|firmensitz|"
                              r"hjemsted")),
    ("contact.email", re.compile(r"e-?mail")),
    ("contact.phone", re.compile(r"telefon|phone")),
    ("contact.website", re.compile(r"honlap|weboldal|website|webseite|hjemmeside")),
    ("contact.postal_address", re.compile(r"postacim|postal address|postanschrift|"
                                          r"postadresse")),
)
_SUFFIX_WORDS = {"kft", "zrt", "nyrt", "kkt", "ltd", "llc", "inc", "plc", "gmbh", "aps"}
_PROFILE_SAYS = {"hu": "A jóváhagyott cégprofil szerint [#%d]:",
                 "en": "According to the approved company profile [#%d]:",
                 "de": "Laut dem freigegebenen Firmenprofil [#%d]:",
                 "da": "Ifølge den godkendte virksomhedsprofil [#%d]:"}


def asked_fields(question):
    """The profile fields ("legal.name"...) a question about the own organisation asks
    for, in PROFILE_FIELDS order; [] when it names none ("kik vagyunk" names the name)."""
    text = fold(question)[:2000]
    return [field for field, pattern in _FIELD_ASKS if pattern.search(text)]


def _says(answer_words, value):
    """Does an answer (its folded words) state a profile value: every word of 3+
    characters of it, the legal form left out, as a word or a word's start ("Kft.-nek")."""
    words = [w for w in re.findall(r"[a-z0-9]+", fold(value))
             if len(w) >= 3 and w not in _SUFFIX_WORDS]
    return bool(words) and all(any(a.startswith(w) for a in answer_words) for w in words)


def guard_answer(answer, question, context, ref, missing=False):
    """X29: the answer to a question about the own organisation, held to the approved
    profile passage `context` (profile_context, cited as [#ref]). When the question asks
    for fields the passage holds (name, registry number, site...) and the answer leaves
    one out (it named a company a document names instead, or said nothing was found),
    or the answer says nothing was found (`missing`) and the question names no field,
    the box answers from the passage itself: its lines, cited. None: the answer stays
    (also when the caller may not see an asked field: an honest "not found" stays)."""
    items = (context or {}).get("profile_items") or []
    if not items or not answer:
        return None
    wanted = asked_fields(question)
    held = [item for item in items if item["field"] in wanted]
    if wanted and not held:
        return None
    if held:
        words = re.findall(r"[a-z0-9]+", fold(answer))
        fields = {item["field"] for item in held}
        if not missing and all(any(_says(words, item["value"]) for item in held
                                   if item["field"] == field) for field in fields):
            return None
    elif not missing:
        return None
    lines = [item["line"] for item in (held or items)]
    code = (context or {}).get("lang_code") or "en"
    return "%s\n%s" % (_PROFILE_SAYS.get(code, _PROFILE_SAYS["en"]) % ref, "\n".join(lines))


# -- the store ----------------------------------------------------------------------


def _now(now):
    return int(now if now is not None else time.time())


# How long a change waits for the other process's lock where the wait cannot block (Windows).
LOCK_WAIT = 10.0
MIGRATED = "migrated.json"


@contextlib.contextmanager
def _file_lock(path):
    """An exclusive lock on `path` across processes (and containers sharing the folder)."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.02)
        try:
            yield
        finally:
            if fcntl is None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


class CompanyProfile:
    """The facts and their history under `<templates folder>/company/`, or
    under `root` (ADAPTER_COMPANY_DIR), a folder several adapters may share."""

    def __init__(self, store, root=None, app=None):
        self.store = store  # templates.TemplateStore (its folder, its org card)
        self.root = root or None
        self.app = app or None
        self._lock = threading.Lock()
        self._cache = (None, None)
        self._logo_cache = (None, None)

    @classmethod
    def from_env(cls, store, env=None):
        env = os.environ if env is None else env
        root = (env.get("ADAPTER_COMPANY_DIR") or "").strip() or None
        app = ((env.get("ADAPTER_IDENTITY_APP") or "").strip() or "main") if root else None
        return cls(store, root, app)

    @property
    def shared(self):
        return bool(self.root)

    @property
    def configured(self):
        return bool(self._dir())

    def _dir(self):
        if self.root:
            return self.root
        if self.store is not None and self.store.root:
            return os.path.join(self.store.root, "company")
        return None

    def _path(self):
        return os.path.join(self._dir(), "profile.json")

    def _history_path(self):
        return os.path.join(self._dir(), "history.jsonl")

    @contextlib.contextmanager
    def _locked(self):
        """This process's lock, then the folder's, held for one change."""
        with self._lock:
            os.makedirs(self._dir(), mode=0o700, exist_ok=True)
            with _file_lock(os.path.join(self._dir(), ".lock")):
                yield

    # -- reading -------------------------------------------------------------------
    def state(self, fresh=False):
        """{revision, facts} (a copy); an unreadable file reads as empty with
        `error` set, so the model gets no background rather than a wrong one.
        A file replaced since the last read (by this or another process) is
        read again; `fresh` reads it in any case."""
        if not self._dir():
            return {"revision": 0, "facts": []}
        try:
            info = os.stat(self._path())
        except FileNotFoundError:
            return {"revision": 0, "facts": []}
        except OSError as e:
            return {"revision": 0, "facts": [], "error": "unreadable: %s" % e}
        key = (info.st_ino, info.st_mtime_ns, info.st_size)
        cached_key, cached = self._cache
        if fresh or cached_key != key:
            try:
                with open(self._path(), encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict) or not isinstance(data.get("facts"), list):
                    raise ValueError("not a profile")
                cached = {"revision": int(data.get("revision") or 0),
                          "facts": [f for f in data["facts"] if isinstance(f, dict)
                                    and (f.get("group"), f.get("field")) in FIELDS
                                    and f.get("state") in STATES and _ID.match(f.get("id") or "")]}
                if isinstance(data.get("settings"), dict) and data["settings"]:
                    cached["settings"] = data["settings"]
            except (OSError, ValueError, TypeError) as e:
                return {"revision": 0, "facts": [], "error": "unreadable: %s" % e}
            self._cache = (key, cached)
        return copy.deepcopy(cached)

    def facts(self):
        return self.state()["facts"]

    @property
    def app_key(self):
        """The app a per-app setting belongs to (a shared folder serves several)."""
        return self.app or "main"

    def case_ref_required(self):
        """AB8: this app's "a question or a task needs a case reference" choice:
        True, False, or None when the administrator has not chosen (and when the
        profile cannot be read): the caller's configuration decides then."""
        state = self.state()
        if state.get("error"):
            return None
        value = ((state.get("settings") or {}).get("case_ref_required") or {}).get(self.app_key)
        return value if isinstance(value, bool) else None

    def set_case_ref_required(self, required, user, base, now=None):
        """Keep this app's choice (AB8) in the profile; recorded in its history."""
        if not isinstance(required, bool):
            raise ProfileInvalid("case_ref_required must be true or false")
        stamp = _now(now)

        def work(state):
            settings = state.setdefault("settings", {})
            chosen = settings.get("case_ref_required")
            chosen = dict(chosen) if isinstance(chosen, dict) else {}
            before = chosen.get(self.app_key)
            modes = settings.get("case_ref_mode")
            # The switch is the administrator's latest word: a mode chosen
            # before it would otherwise hide it (case_ref_choice).
            mode_before = modes.get(self.app_key) if isinstance(modes, dict) else None
            if before is required and mode_before is None:
                return []
            events = []
            if mode_before is not None:
                modes = dict(modes)
                modes.pop(self.app_key, None)
                settings["case_ref_mode"] = modes
                events.append({"ts": stamp, "user": user, "action": "setting", "fact": None,
                               "setting": "case_ref_mode", "app": self.app_key,
                               "before": mode_before, "after": None})
            chosen[self.app_key] = required
            settings["case_ref_required"] = chosen
            return events + [{"ts": stamp, "user": user, "action": "setting", "fact": None,
                              "setting": "case_ref_required", "app": self.app_key,
                              "before": before, "after": required}]

        return self._change(base, work)

    CASE_REF_MODES = ("off", "optional", "required")

    def case_ref_choice(self):
        """This app's case-number mode for purpose.effective(): "off", "optional"
        or "required" when the administrator chose one, else the earlier switch
        (case_ref_required: True, False or None when never chosen or the profile
        cannot be read -- the configuration decides then)."""
        state = self.state()
        if state.get("error"):
            return None
        settings = state.get("settings") or {}
        mode = (settings.get("case_ref_mode") or {}).get(self.app_key)
        if mode in self.CASE_REF_MODES:
            return mode
        value = (settings.get("case_ref_required") or {}).get(self.app_key)
        return value if isinstance(value, bool) else None

    def case_numbering(self):
        """This app's stored numbering settings ({template, prefix, start, reset}) or None."""
        state = self.state()
        if state.get("error"):
            return None
        value = ((state.get("settings") or {}).get("case_numbering") or {}).get(self.app_key)
        return dict(value) if isinstance(value, dict) else None

    @property
    def folder(self):
        """The company folder (None when the profile is not configured)."""
        return self._dir()

    def set_case_settings(self, user, base, mode=None, numbering=None, clear_numbering=False,
                          now=None):
        """Keep this app's case-number mode ("off" | "optional" | "required") and
        numbering (a dict already checked by casenum; `clear_numbering` removes
        it) in the profile; each change is recorded in its history. None leaves
        a setting as it is."""
        if mode is not None and mode not in self.CASE_REF_MODES:
            raise ProfileInvalid("case_ref_mode must be off, optional or required")
        if numbering is not None and not isinstance(numbering, dict):
            raise ProfileInvalid("the case numbering must be an object")
        stamp = _now(now)

        def put(settings, name, value):
            chosen = settings.get(name)
            chosen = dict(chosen) if isinstance(chosen, dict) else {}
            before = chosen.get(self.app_key)
            if before == value:
                return None
            if value is None:
                chosen.pop(self.app_key, None)
            else:
                chosen[self.app_key] = value
            settings[name] = chosen
            return {"ts": stamp, "user": user, "action": "setting", "fact": None,
                    "setting": name, "app": self.app_key, "before": before, "after": value}

        def work(state):
            settings = state.setdefault("settings", {})
            events = []
            if mode is not None:
                events.append(put(settings, "case_ref_mode", mode))
            if numbering is not None or clear_numbering:
                events.append(put(settings, "case_numbering",
                                  None if clear_numbering else dict(numbering)))
            return [e for e in events if e]

        return self._change(base, work)

    def vat_rates(self):
        """The machine's VAT rate table as stored ({home, rates, updated_by,
        updated_at}, vat.py), shared by every app of the folder; {} when unset or
        unreadable (the documents alone then)."""
        state = self.state()
        if state.get("error"):
            return {}
        value = (state.get("settings") or {}).get("vat_rates")
        return copy.deepcopy(value) if isinstance(value, dict) else {}

    def set_vat_rates(self, table, user, base, now=None):
        """Replace the machine's VAT rate table (vat.clean() checks it whole: RatesInvalid);
        one table for every app, recorded in the history."""
        table = vat.clean(table)
        stamp = _now(now)

        def work(state):
            settings = state.setdefault("settings", {})
            before = settings.get("vat_rates")
            before = before if isinstance(before, dict) else {}
            if {"home": before.get("home"), "rates": before.get("rates") or []} == table:
                return []
            settings["vat_rates"] = dict(table, updated_by=user, updated_at=stamp)
            return [{"ts": stamp, "user": user, "action": "setting", "fact": None,
                     "setting": "vat_rates",
                     "before": {"home": before.get("home"), "rates": before.get("rates") or []},
                     "after": table}]

        return self._change(base, work)

    def history(self, fact_id=None, limit=MAX_HISTORY_READ):
        """The newest history entries (of one fact), newest first, with their
        sequence number."""
        out = []
        try:
            with open(self._history_path(), encoding="utf-8") as handle:
                for seq, line in enumerate(handle, 1):
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if fact_id is None or entry.get("fact") == fact_id:
                        out.append(dict(entry, seq=seq))
        except (FileNotFoundError, TypeError):
            return []
        return list(reversed(out))[:limit]

    # -- the logo (R-A2) -------------------------------------------------------------
    def _logo_paths(self):
        return [os.path.join(self._dir(), "logo." + ext)
                for ext in sorted(set(company_logo.EXTENSIONS.values()))]

    def logo(self):
        """The company_logo.Logo of the folder, or None (none set, unreadable).
        A file replaced since the last read, by this or another process, is
        read again."""
        if not self._dir():
            return None
        for path in self._logo_paths():
            try:
                info = os.stat(path)
            except OSError:
                continue
            key = (path, info.st_ino, info.st_mtime_ns, info.st_size)
            cached_key, cached = self._logo_cache
            if cached_key == key:
                return cached
            try:
                with open(path, "rb") as handle:
                    found = company_logo.read(handle.read(company_logo.MAX_BYTES + 1),
                                              updated_at=int(info.st_mtime))
            except (OSError, company_logo.LogoInvalid):
                found = None
            self._logo_cache = (key, found)
            return found
        return None

    def set_logo(self, raw):
        """Clean `raw` (company_logo.read, LogoInvalid when it cannot be the
        logo) and keep it as the organisation's logo. Returns the Logo."""
        if not self._dir():
            raise templates.TemplateInvalid("templates_not_configured")
        logo = company_logo.read(raw)
        with self._locked():
            target = os.path.join(self._dir(), "logo." + logo.extension)
            templates._atomic_write(target, logo.data)
            for path in self._logo_paths():
                if path != target:
                    try:
                        os.remove(path)
                    except FileNotFoundError:
                        pass
            self._logo_cache = (None, None)
        return self.logo() or logo

    def delete_logo(self):
        """Remove the logo; True when there was one."""
        if not self._dir():
            return False
        removed = False
        with self._locked():
            for path in self._logo_paths():
                try:
                    os.remove(path)
                    removed = True
                except FileNotFoundError:
                    pass
            self._logo_cache = (None, None)
        return removed

    # -- writing -------------------------------------------------------------------
    def _write(self, state, events):
        state["revision"] += 1
        data = (json.dumps(state, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        templates._atomic_write(self._path(), data)
        self._cache = (None, None)
        fd = os.open(self._history_path(), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            for event in events:
                entry = dict(event, revision=state["revision"])
                if self.app and "app" not in entry:
                    entry["app"] = self.app
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return state

    def _change(self, base, work):
        """Run `work(state) -> events` on the current state when it is still at
        revision `base` (None: no check), and write it."""
        if not self._dir():
            raise templates.TemplateInvalid("templates_not_configured")
        with self._locked():
            state = self.state(fresh=True)
            if state.get("error"):
                raise ProfileInvalid("the stored profile cannot be read")
            if base is not None and base != state["revision"]:
                raise ProfileConflict()
            events = work(state)
            return self._write(state, events) if events else state

    @staticmethod
    def _find(state, fact_id):
        fact = next((f for f in state["facts"] if f["id"] == fact_id), None)
        if fact is None:
            raise KeyError(fact_id)
        return fact

    def save_fact(self, raw, user, base, now=None, source=None):
        """Create a draft, or edit one. An edit of an effective fact makes a
        draft that replaces it on approval; an expired or archived one is
        edited back into a draft."""
        fact_id = raw.get("id") if isinstance(raw, dict) else None
        default = "internal"
        if fact_id is not None:
            existing = self._find(self.state(), fact_id)
            default = existing["classification"]
        clean = clean_fact(raw, default)
        source = clean_source(source)
        stamp = _now(now)

        def work(state):
            if fact_id is None or self._find(state, fact_id)["state"] == "effective":
                if len(state["facts"]) >= MAX_FACTS:
                    raise ProfileInvalid("the profile holds at most %d facts" % MAX_FACTS)
                new = dict(clean, id=secrets.token_hex(8), state="draft", source=source,
                           replaces=fact_id, created_by=user, created_at=stamp,
                           updated_by=user, updated_at=stamp)
                if fact_id is not None:
                    new["source"] = self._find(state, fact_id).get("source")
                state["facts"].append(new)
                return [{"ts": stamp, "user": user, "action": "create", "fact": new["id"],
                         "before": None, "after": new}]
            fact = self._find(state, fact_id)
            before = dict(fact)
            fact.update(clean, state="draft", updated_by=user, updated_at=stamp)
            return [{"ts": stamp, "user": user, "action": "edit", "fact": fact_id,
                     "before": before, "after": dict(fact)}]

        return self._change(base, work)

    def set_state(self, fact_id, new_state, user, base, now=None):
        """Approve (effective), expire, archive or reopen (draft) a fact.
        Approving expires the fact it replaces and the other effective value
        of the same item."""
        if new_state not in STATES:
            raise ProfileInvalid("unknown state %r" % new_state)
        stamp = _now(now)

        def work(state):
            fact = self._find(state, fact_id)
            if fact["state"] == new_state:
                return []
            events = []
            if new_state == "effective":
                for other in state["facts"]:
                    if other is not fact and other["state"] == "effective" and (
                            other["id"] == fact.get("replaces") or same_item(other, fact)):
                        before = dict(other)
                        other.update(state="expired", updated_by=user, updated_at=stamp)
                        events.append({"ts": stamp, "user": user, "action": "state",
                                       "fact": other["id"], "before": before,
                                       "after": dict(other)})
            before = dict(fact)
            fact.update(state=new_state, updated_by=user, updated_at=stamp)
            events.append({"ts": stamp, "user": user, "action": "state", "fact": fact_id,
                           "before": before, "after": dict(fact)})
            return events

        return self._change(base, work)

    def delete(self, fact_id, user, base, now=None):
        """Drop a fact that is not in use (an effective one is expired or
        archived first); its history stays."""
        stamp = _now(now)

        def work(state):
            fact = self._find(state, fact_id)
            if fact["state"] == "effective":
                raise ProfileInvalid("an effective fact is expired or archived, not deleted")
            state["facts"].remove(fact)
            return [{"ts": stamp, "user": user, "action": "delete", "fact": fact_id,
                     "before": fact, "after": None}]

        return self._change(base, work)

    def restore(self, fact_id, seq, user, base, now=None):
        """A draft with the content a history entry recorded (the value before
        the change, or after it for a creation)."""
        entry = next((e for e in self.history(fact_id, limit=10 ** 6) if e["seq"] == seq), None)
        if entry is None:
            raise KeyError(seq)
        snapshot = entry.get("before") or entry.get("after")
        if not snapshot:
            raise ProfileInvalid("this entry holds no content")
        current = {f["id"]: f for f in self.facts()}
        raw = {k: snapshot.get(k) for k in ("group", "field", "label", "value",
                                             "classification", "valid_from", "valid_to")}
        if fact_id in current:
            raw["id"] = fact_id
        return self.save_fact(raw, user, base, now, source=snapshot.get("source"))

    def add_proposals(self, proposals, user, now=None):
        """Drafts from a document reading, skipping what the profile already
        says (the same item with the same value, in any state). Returns the
        number added."""
        stamp = _now(now)
        added = [0]

        def work(state):
            events = []
            for raw, source in proposals:
                try:
                    clean = clean_fact(raw, raw.get("classification") or "internal")
                    src = clean_source(source)
                except ProfileInvalid:
                    continue
                if any(same_item(f, clean) and fold(f["value"]) == fold(clean["value"])
                       for f in state["facts"]):
                    continue
                if len(state["facts"]) >= MAX_FACTS:
                    break
                new = dict(clean, id=secrets.token_hex(8), state="draft", source=src,
                           replaces=None, created_by=user, created_at=stamp,
                           updated_by=user, updated_at=stamp)
                state["facts"].append(new)
                events.append({"ts": stamp, "user": user, "action": "propose",
                               "fact": new["id"], "before": None, "after": new})
            added[0] = len(events)
            return events

        self._change(None, work)
        return added[0]

    def take_over_card(self, user="migration", now=None):
        """The organisation card of the first step (templates.py), taken over
        once as effective public facts (everyone got it before)."""
        card = self.store.org_card() if self.store is not None and self.store.root else None
        if not card or not self._dir() or os.path.exists(self._path()):
            return 0
        stamp = _now(now)
        items = []
        if card.get("name"):
            items.append({"group": "legal", "field": "name", "value": card["name"]})
        if card.get("about"):
            items.append({"group": "intro", "field": "short_description",
                          "value": card["about"]})
        for term in card.get("terms") or []:
            items.append({"group": "terms", "field": "term", "label": term.get("term"),
                          "value": term.get("meaning")})

        taken = [0]

        def work(state):
            # Another process (a shared folder) may have written the profile meanwhile.
            if os.path.exists(self._path()):
                return []
            events = []
            for raw in items:
                try:
                    clean = clean_fact(dict(raw, classification="public"))
                except ProfileInvalid:
                    continue
                new = dict(clean, id=secrets.token_hex(8), state="effective", source=None,
                           replaces=None, created_by=user, created_at=stamp,
                           updated_by=user, updated_at=stamp)
                state["facts"].append(new)
                events.append({"ts": stamp, "user": user, "action": "import",
                               "fact": new["id"], "before": None, "after": new})
            taken[0] = len(events)
            return events

        self._change(None, work)
        return taken[0]

    # -- a shared folder -----------------------------------------------------------
    def _read_migrated(self):
        try:
            with open(os.path.join(self._dir(), MIGRATED), encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def merge_from(self, source_dir, name, now=None):
        """Take an adapter's own profile (`source_dir`: profile.json and
        history.jsonl, e.g. <templates>/company) into this folder, once per
        content of it (migrated.json). Into an empty profile it comes as it
        is: ids, states and history. Otherwise it is added: a fact already here
        (the same id, or the same item with the same value) is skipped; a fact
        in effect whose item has another value in effect here comes as a
        draft (the administrator decides); the rest keep their state. The
        source folder is left as it is. Returns {source, added, drafts,
        skipped}, or None when there was nothing (new) to take."""
        path = os.path.join(source_dir, "profile.json")
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except FileNotFoundError:
            return None
        digest = hashlib.sha256(raw).hexdigest()
        source = CompanyProfile(None, source_dir)
        src = source.state(fresh=True)
        if src.get("error"):
            raise ProfileInvalid("%s cannot be read: %s" % (path, src["error"]))
        stamp = _now(now)
        with self._locked():
            migrated = self._read_migrated()
            if (migrated.get(name) or {}).get("sha256") == digest:
                return None
            state = self.state(fresh=True)
            if state.get("error"):
                raise ProfileInvalid("the shared profile cannot be read")
            whole = not state["facts"] and not os.path.exists(self._path())
            before = list(state["facts"])
            ids = {f["id"] for f in before}
            added, drafts, skipped = [], 0, 0
            for fact in src["facts"]:
                if not whole and (fact["id"] in ids or any(
                        same_item(f, fact) and fold(f["value"]) == fold(fact["value"])
                        for f in before)):
                    skipped += 1
                    continue
                new = dict(fact)
                if not whole and new["state"] == "effective" and any(
                        f["state"] == "effective" and same_item(f, new) for f in before):
                    new.update(state="draft", replaces=None, updated_by="migration",
                               updated_at=stamp)
                    drafts += 1
                state["facts"].append(new)
                added.append(new)
            if added:
                taken = {f["id"] for f in added}
                events = [dict(entry, app=entry.get("app") or name)
                          for entry in reversed(source.history(limit=10 ** 9))
                          if entry.get("fact") in taken]
                for entry in events:
                    entry.pop("seq", None)
                events += [{"ts": stamp, "user": "migration", "action": "import",
                            "fact": f["id"], "before": None, "after": f, "app": name}
                           for f in added]
                if whole:
                    state["revision"] = max(state["revision"], src["revision"])
                self._write(state, events)
            migrated[name] = {"sha256": digest, "revision": src["revision"], "at": stamp,
                              "added": len(added), "drafts": drafts, "skipped": skipped}
            templates._atomic_write(os.path.join(self._dir(), MIGRATED),
                                    (json.dumps(migrated, indent=1, sort_keys=True)
                                     + "\n").encode("utf-8"))
        return {"source": name, "added": len(added), "drafts": drafts, "skipped": skipped}
