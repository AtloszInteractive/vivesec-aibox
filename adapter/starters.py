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
"""

LANGS = ("en", "hu", "da", "de")
_NAMES = {"english": "en", "hungarian": "hu", "magyar": "hu", "danish": "da", "dansk": "da",
          "german": "de", "deutsch": "de"}
MAX_STARTERS = 12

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


def _render(items, code):
    out = []
    for s in items:
        label, template = _text(s.get("label"), code), _text(s.get("template"), code)
        if s.get("id") and label and template:
            out.append({"id": s["id"], "label": label, "template": template})
    return out[:MAX_STARTERS]


def build(profile, code, present) -> dict:
    ui = (profile or {}).get("ui") or {}
    label = _text(ui.get("graph_label"), code) or None
    if profile:
        rel_ids = {r.get("id") for r in profile.get("relation_types") or []}
        have = set(present or ()) & rel_ids
        items = [s for s in ui.get("starters") or []
                 if isinstance(s, dict) and set(s.get("needs") or []) <= have]
        shown = _render(items, code)
        if shown:
            return {"graph_label": label, "starters": shown, "source": "profile"}
    return {"graph_label": label, "starters": _render(DOCUMENT_STARTERS, code),
            "source": "documents"}
