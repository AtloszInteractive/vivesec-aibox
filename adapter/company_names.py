"""Company names compared across their spellings (AJ9).

A record of processing activities wrote "Példa Bérszámfejtő Korlátolt Felelősségű
Társaság", the data processing agreement "Példa Bérszámfejtő Kft.": the task compared
the names as text, and the same processor came back twice, once without an agreement
and once as a partner missing from the register. Here the box reads a company name
the way a person does:

    parts(name)     (core words, legal form): the legal form at the end of the name
                    unified ("Korlátolt Felelősségű Társaság", "Kft." and "kft" are
                    "kft"; "Limited" is "ltd"; "Gesellschaft mit beschränkter
                    Haftung" is "gmbh"; "A/S", "ApS"...), accents, case and
                    punctuation dropped ("Hírlevél-Szolgáltató" is "hirlevel
                    szolgaltato")
    key(name)       the core words written together: the comparable form of a name,
                    without its legal form ("Cloud-Vault GmbH" and "CloudVault" are
                    "cloudvault"); a name of nothing but a legal form keeps it. The
                    table engine offers it as company_key() to the model's SQL.
    relation(a, b)  "same" when the keys agree; "maybe" when one is a short name
                    without a legal form whose words begin the other's ("Adatpark" /
                    "Adatpark Informatikai Kft."): may be the same company, the box
                    does not decide; None otherwise. Two names that both write a
                    legal form are never "maybe": "Példa Kft." and "Példa Plusz Kft."
                    are two companies.

This agrees with the graph service, which links organisations by their folded label
(graph_service/resolution.py) and leaves an uncertain pair to a person; it is a module
of its own here, since the adapter imports nothing from there. Stdlib only.
"""
import re
import unicodedata

# The legal forms, as folded words, and the form each stands for. A longer spelling is
# tried before a shorter one ending the same way.
_FORMS = {
    "kft": ("korlatolt felelossegu tarsasag", "kft"),
    "zrt": ("zartkoruen mukodo reszvenytarsasag", "zartkoruen mukodo rt", "zrt"),
    "nyrt": ("nyilvanosan mukodo reszvenytarsasag", "nyilvanosan mukodo rt", "nyrt"),
    "rt": ("reszvenytarsasag", "rt"),
    "bt": ("beteti tarsasag", "bt"),
    "kkt": ("kozkereseti tarsasag", "kkt"),
    "kht": ("kozhasznu tarsasag", "kht"),
    "ev": ("egyeni vallalkozo", "egyeni vallalkozas", "ev"),
    "plc": ("public limited company", "plc"),
    "llc": ("limited liability company", "llc"),
    "llp": ("limited liability partnership", "llp"),
    "ltd": ("limited", "ltd"),
    "inc": ("incorporated", "inc"),
    "corp": ("corporation", "corp"),
    "gmbh": ("gesellschaft mit beschrankter haftung", "gmbh"),
    "ug": ("unternehmergesellschaft haftungsbeschrankt", "ug haftungsbeschrankt", "ug"),
    "ag": ("aktiengesellschaft", "ag"),
    "kg": ("kommanditgesellschaft", "kg"),
    "ohg": ("offene handelsgesellschaft", "ohg"),
    "aps": ("anpartsselskab", "aps"),
    "as": ("aktieselskab", "as"),
    "is": ("interessentskab", "is"),
    "ivs": ("iværksætterselskab", "ivaerksaetterselskab", "ivs"),
}
_SPELLINGS = sorted(((tuple(spelling.split()), form) for form, spellings in _FORMS.items()
                     for spelling in spellings), key=lambda item: -len(item[0]))
# "A/S", "I/S", "e.v.", "& Co.": written with signs the words lose
_SIGNED = ((re.compile(r"\b([ai])\s*/\s*s\b"), r"\1s"), (re.compile(r"\be\.\s*v\b\.?"), "ev"),
           (re.compile(r"&\s*co\b\.?"), " co "), (re.compile(r"&"), " "))
# A short name this short is no name ("IT" / "IT Services Ltd.").
MIN_SHORT = 4
# "Co." between two legal forms ("GmbH & Co. KG") belongs to them.
_JOINER = "co"
# The legal forms a name may be cut at when words follow them: the ones no common word
# spells ("as", "is", "ag", "rt", "ev", "kg", "ug" are words, or parts of a name)
_CUT_FORMS = {"kft", "zrt", "nyrt", "bt", "kkt", "plc", "llc", "llp", "ltd", "inc", "corp",
              "gmbh", "aps"}
_ARTICLE = re.compile(r"^\s*(?:a\s*\(\s*z\s*\)|az|a|the)\s+(?=\w\w)")


def fold(text):
    """Lower case without accents; "ß" as "ss"."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _words(text):
    text = fold(text)
    for pattern, replacement in _SIGNED:
        text = pattern.sub(replacement, text)
    return re.findall(r"[^\W_]+", text)


def parts(name):
    """(core words, legal form): see the module text. The form of "GmbH & Co. KG" is
    "gmbh co kg"; "" when the name writes none."""
    words = _words(name)
    forms = []
    while words:
        for spelling, form in _SPELLINGS:
            if len(words) > len(spelling) and tuple(words[-len(spelling):]) == spelling:
                forms.insert(0, form)
                del words[-len(spelling):]
                break
        else:
            if forms and len(words) > 1 and words[-1] == _JOINER:
                forms.insert(0, _JOINER)
                words.pop()
                continue
            break
    if forms and forms[0] == _JOINER:
        words.append(forms.pop(0))
    if not forms:
        # 53/1 (AK2): a name written with more words after its legal form ("Példa Kft.
        # (adatfeldolgozó)", "Felhőtár Zrt. - processor") ends at that form
        for start in range(1, len(words) - 1):
            match = next((form for spelling, form in _SPELLINGS
                          if form in _CUT_FORMS and
                          tuple(words[start:start + len(spelling)]) == spelling), None)
            if match:
                words, forms = words[:start], [match]
                break
    if forms:
        # "a(z) Felhőtár Zrt.", "the SysAdmin Ltd.": the article is no word of the name
        article = _ARTICLE.match(fold(name))
        if article:
            size = len(re.findall(r"[^\W_]+", article.group(0)))
            if len(words) > size:
                words = words[size:]
    return tuple(words), " ".join(forms)


def key(name):
    """The comparable form of a company name (see the module text); None stays None."""
    if name is None:
        return None
    if isinstance(name, float) and name.is_integer():
        name = int(name)
    core, form = parts(name)
    if not core:
        return "".join(_words(name))
    return "".join(core)


def has_form(name):
    return bool(parts(name)[1])


def relation(a, b):
    """"same", "maybe" or None: see the module text."""
    (core_a, form_a), (core_b, form_b) = parts(a), parts(b)
    if not core_a or not core_b:
        return None
    if "".join(core_a) == "".join(core_b):
        return "same"
    if len(core_a) > len(core_b):
        core_a, form_a, core_b, form_b = core_b, form_b, core_a, form_a
    if form_a or len("".join(core_a)) < MIN_SHORT or len(core_a) >= len(core_b):
        return None
    # the short name's words begin the full one, a word at a time ("Data Park" and
    # "DataPark IT" too: the joined words up to a word's end)
    short, joined = "".join(core_a), ""
    for word in core_b[:-1]:
        joined += word
        if joined == short:
            return "maybe"
        if not short.startswith(joined):
            return None
    return None


# -- a task's result: one company under two names (office_agent.py) ----------------

MAX_NAME_CHARS = 80
MAX_NAME_WORDS = 10
MAX_VALUES = 400
MAX_PAIRS = 10


def _is_name(value):
    if not isinstance(value, str):
        return False
    value = value.strip()
    return 3 <= len(value) <= MAX_NAME_CHARS and len(value.split()) <= MAX_NAME_WORDS \
        and any(ch.isalpha() for ch in value)


def _name_columns(rows):
    """The columns that hold company names: a short text cell of them ends in a legal
    form ("Iratőr Kft."); every short text cell of such a column counts ("Adatpark")."""
    width = max((len(row) for row in rows), default=0)
    return [i for i in range(width)
            if any(i < len(row) and _is_name(row[i]) and has_form(row[i]) for row in rows)]


def _names(rows):
    """[(row index, name)] of the name columns' cells."""
    columns = _name_columns(rows)
    return [(r, row[i].strip()) for r, row in enumerate(rows) for i in columns
            if i < len(row) and _is_name(row[i])]


def _row_texts(row):
    return {cell.strip() for cell in row if isinstance(cell, str) and cell.strip()}


def variants(outputs, origins):
    """AJ9: the companies a task's result writes under two names, as it compared two
    tables that spell them differently. `outputs`: [{"name", "rows", "reads"}], reads
    the tables an output was computed from (None: unknown); `origins`: [(name, rows)],
    the source tables and the records read from the documents. A pair counts when each
    name comes from a table the other is not in, an output computed from both tables
    holds it, and no output row holds both (a row matching them is right). Returns
    [{"relation": "same" or "maybe", "names": (a, b), "tables": [output names],
    "origins": ([origin names of a], [origin names of b])}]: "same" is one company
    split in two (the comparison missed it), "maybe" a short name beside a full one
    that the result keeps apart (the box does not decide)."""
    found_in = {}
    for name, rows in origins or ():
        for _, value in _names(rows or ()):
            found_in.setdefault(value, set()).add(name)
    if not found_in:
        return []
    shown, together = {}, []
    for output in outputs or ():
        rows = output.get("rows") or ()
        for _, value in _names(rows):
            shown.setdefault(value, set()).add(output["name"])
        together += [_row_texts(row) for row in rows]
    reads = {output["name"]: output.get("reads") for output in outputs or ()}
    values = sorted(set(shown) | set(found_in))[:MAX_VALUES]
    out = []
    for i, a in enumerate(values):
        for b in values[i + 1:]:
            if a not in shown and b not in shown:
                continue
            kind = relation(a, b)
            if kind is None:
                continue
            from_a, from_b = found_in.get(a, set()), found_in.get(b, set())
            only_a, only_b = from_a - from_b, from_b - from_a
            if not only_a or not only_b or any(a in row and b in row for row in together):
                continue
            if kind == "same" and not (a in shown and b in shown):
                # one name alone in the result may be a right match shown by one table's
                # spelling: only both names in it are a company split in two
                continue

            def compared(table):
                read = reads.get(table)
                return read is None or (read & only_a and read & only_b)
            tables = sorted(t for t in shown.get(a, set()) | shown.get(b, set()) if compared(t))
            if not tables:
                continue
            out.append({"relation": kind, "names": (a, b), "tables": tables,
                        "origins": (sorted(only_a), sorted(only_b))})
            if len(out) >= MAX_PAIRS:
                return out
    return out


# The note on a short name the result keeps apart from a full one ("maybe").
_MAYBE_NOTES = {
    "Hungarian": ("A(z) %s és a(z) %s lehet ugyanaz a cég (rövid és teljes név), de a "
                  "forrásokból ez nem dönthető el, ezért az eredmény külön kezeli őket; "
                  "kérjük, ellenőrizze."),
    "German": ("%s und %s könnten dasselbe Unternehmen sein (Kurz- und vollständiger Name); "
               "aus den Quellen lässt sich das nicht entscheiden, daher führt das Ergebnis "
               "sie getrennt. Bitte prüfen Sie dies."),
    "Danish": ("%s og %s kan være den samme virksomhed (kort og fuldt navn); det kan ikke "
               "afgøres ud fra kilderne, så resultatet holder dem adskilt. Kontrollér venligst."),
    "English": ("%s and %s may be the same company (a short and a full name); the sources "
                "do not settle it, so the result keeps them apart. Please check."),
}
_QUOTES = {"Hungarian": ("\u201e", "\u201d"), "German": ("\u201e", "\u201c"),
           "Danish": ("\u00bb", "\u00ab"), "English": ("\u201c", "\u201d")}


def maybe_notes(lang, pairs):
    """The notes under a result on its "maybe" pairs (variants), in `lang`."""
    template = _MAYBE_NOTES.get(lang) or _MAYBE_NOTES["English"]
    opening, closing = _QUOTES.get(lang, _QUOTES["English"])
    return [template % (opening + a + closing, opening + b + closing)
            for a, b in (item["names"] for item in pairs or () if item["relation"] == "maybe")]
