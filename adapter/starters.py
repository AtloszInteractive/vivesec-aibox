"""Typical questions a fresh chat offers, and the name of the relationship view (E33).

The industry's wording lives in the graph's domain profile (its `ui` block):
`graph_label`, and `starters`, each with the relation types it `needs`. The
adapter answers POST /api/v1/ui/starters with them in the user's language:

  build(profile, code, present) -> {"graph_label", "starters", "source"}

`profile` is the caller's view of the profile (orchestrator.for_caller: no
protected relation for a non-member), None without a graph or while it cannot
be read. `present` is the set of relation types that have data in the caller's
scope, decided per request; a question whose `needs` are not all present is
not offered (fail closed: unknown data counts as none). Without a profile, or
when no question is left, the general document questions are offered.

Profile texts are returned as they are; the UI shows them without translating.

E34, both opt-in per profile (the BV profile keeps its fixed order and texts):
`ui.rank_starters` puts the questions whose relation types have the most data
in the caller's scope first (`counts`, from the same per-request count), and a
question's `subject` (an entity kind) gets the most linked entity of that kind
in the caller's scope as a starting point (`subjects`, looked up per request by
the caller, never stored).
"""
import unicodedata

LANGS = ("en", "hu", "da", "de")
_NAMES = {"english": "en", "hungarian": "hu", "magyar": "hu", "danish": "da", "dansk": "da",
          "german": "de", "deutsch": "de"}
MAX_STARTERS = 12
# Subject lookups per request (each is one graph aggregate in the caller's scope).
MAX_SUBJECTS = 4
MAX_SUBJECT_LABEL = 80

DOCUMENT_STARTERS = [
    {"id": "summarise",
     "label": {"en": "Summarise a document", "hu": "Dokumentum összefoglalása",
               "da": "Opsummer et dokument", "de": "Dokument zusammenfassen"},
     "template": {"en": "Summarise the main points of: ",
                  "hu": "Foglald össze a fő pontjait: ",
                  "da": "Opsummer hovedpunkterne i: ",
                  "de": "Was sind die wichtigsten Punkte von: "}},
    {"id": "deadlines",
     "label": {"en": "Deadlines and dates", "hu": "Határidők és dátumok",
               "da": "Frister og datoer", "de": "Fristen und Termine"},
     "template": {"en": "Which deadlines and dates appear in: ",
                  "hu": "Milyen határidők és dátumok szerepelnek ebben: ",
                  "da": "Hvilke frister og datoer står der i: ",
                  "de": "Welche Fristen und Termine stehen in: "}},
    {"id": "compare",
     "label": {"en": "Compare two documents", "hu": "Két dokumentum összehasonlítása",
               "da": "Sammenlign to dokumenter", "de": "Zwei Dokumente vergleichen"},
     "template": {"en": "What are the differences between: ",
                  "hu": "Miben különböznek egymástól: ",
                  "da": "Hvad er forskellene mellem: ",
                  "de": "Was sind die Unterschiede zwischen: "}},
    {"id": "topic",
     "label": {"en": "Where a topic is covered", "hu": "Hol esik szó egy témáról",
               "da": "Hvor et emne omtales", "de": "Wo ein Thema behandelt wird"},
     "template": {"en": "Which documents deal with: ",
                  "hu": "Mely dokumentumok foglalkoznak ezzel: ",
                  "da": "Hvilke dokumenter handler om: ",
                  "de": "Welche Dokumente behandeln: "}},
]


def lang_code(raw, default="en") -> str:
    """"hu", "HU" or "Hungarian" -> "hu"; anything else -> the default."""
    value = str(raw or "").strip().casefold()
    if value in LANGS:
        return value
    if value in _NAMES:
        return _NAMES[value]
    return default if default in LANGS else "en"


def _text(entry, code):
    if not isinstance(entry, dict):
        return ""
    text = entry.get(code) or entry.get("en")
    return text if isinstance(text, str) else ""


def needed(profile) -> set:
    """Every relation type a question of the profile needs."""
    out = set()
    for s in ((profile or {}).get("ui") or {}).get("starters") or []:
        out.update(n for n in s.get("needs") or [] if isinstance(n, str))
    return out


def _render(items, code, subjects=None):
    out = []
    for s in items:
        label, template = _text(s.get("label"), code), _text(s.get("template"), code)
        if s.get("id") and label and template:
            entry = {"id": s["id"], "label": label, "template": template}
            if (subjects or {}).get(s["id"]):
                entry["subject"] = subjects[s["id"]]
            out.append(entry)
    return out[:MAX_STARTERS]


def _score(starter, counts):
    """Data-backed questions first, the most data first; the others keep their order."""
    needs = starter.get("needs") or []
    if not needs:
        return (1, 0)
    return (0, -sum(int((counts or {}).get(n) or 0) for n in needs))


def shown(profile, present):
    """The profile's questions whose needs all have data (fail closed)."""
    ui = (profile or {}).get("ui") or {}
    rel_ids = {r.get("id") for r in (profile or {}).get("relation_types") or []}
    have = set(present or ()) & rel_ids
    return [s for s in ui.get("starters") or []
            if isinstance(s, dict) and set(s.get("needs") or []) <= have]


ENTITY_TYPES = ("person", "organization", "place", "identifier", "event", "object")


def subject_queries(profile, items):
    """[(starter ids, aggregate body part)] for the questions that name a
    `subject` kind: the most linked entity of that kind (over the question's
    relation types, else any) in the caller's scope. At most MAX_SUBJECTS."""
    kinds = {s["id"] for s in (profile or {}).get("entity_subtypes") or [] if s.get("id")}
    groups = {}
    for s in items:
        kind = s.get("subject")
        if not isinstance(kind, str) or not (kind in ENTITY_TYPES or kind in kinds):
            continue
        needs = tuple(sorted(n for n in s.get("needs") or [] if isinstance(n, str)))
        groups.setdefault((kind, needs), []).append(s["id"])
    out = []
    for (kind, needs), ids in list(groups.items())[:MAX_SUBJECTS]:
        body = {"focus": {"types": [kind]} if kind in ENTITY_TYPES else {"subtypes": [kind]},
                "group_by": "focus", "limit": 5}
        if needs:
            body["relations"] = list(needs)
        out.append((ids, body))
    return out


def clean_label(text):
    """An entity label fit for a button: one line, no control characters, capped."""
    text = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c
                   for c in str(text or ""))
    text = " ".join(text.split())
    return text if len(text) <= MAX_SUBJECT_LABEL else ""


def pick_subject(res, visible):
    """The label of the first ranked entity one of whose sample links rests on a
    document `visible(path)` allows (the graph's ACL copy may lag), else None."""
    docs = (res or {}).get("documents") or {}
    for row in (res or {}).get("rows") or []:
        node = row.get("node") or {}
        label = clean_label(node.get("label") or row.get("label"))
        if not label:
            continue
        for edge in row.get("samples") or []:
            if any(visible((docs.get(ev.get("doc_id")) or {}).get("source_path") or "")
                   for ev in edge.get("evidence") or [] if isinstance(ev, dict)):
                return label
    return None


def build(profile, code, present, counts=None, subjects=None) -> dict:
    ui = (profile or {}).get("ui") or {}
    label = _text(ui.get("graph_label"), code) or None
    if profile:
        items = shown(profile, present)
        if ui.get("rank_starters") is True:
            items = sorted(items, key=lambda s: _score(s, counts))
        rendered = _render(items, code, subjects)
        if rendered:
            return {"graph_label": label, "starters": rendered, "source": "profile"}
    return {"graph_label": label, "starters": _render(DOCUMENT_STARTERS, code),
            "source": "documents"}
