"""The file inventory of a folder, without a model (test report R-K3).

"How many PDFs are there", "how many files in which folder", "list the files":
such a question is about the files themselves, not about what they say. The
metadata the box already holds (workpack.inventory: names, sizes, dates) answers
it over the whole selection, however many files it has, without reading one of
them and without a model call: no file limit of a task applies, no passage
search can miss a file.

- `ask(query)`: is the message such a question, and of which kind (a count, a
  breakdown per folder, a list), narrowed to which file types? A question that
  also asks about the content (an amount, a total value, what the files say or
  mention, their rows or pages) is not: the files must be read for it.
- `summary(entries)`: the counts per type and per folder.
- `answer(...)`: the chat's answer (markdown, EN/HU/DA/DE).
- `result(...)`: the result of a task that asks only this: the engine's result
  shape, with the inventory tables, so the report and the save work as for any
  task.

Hidden and lock files and the box's own earlier outputs are left out as the
work pack leaves them out (workpack.inventory), and the answer says how many.

Stdlib only.
"""
import re
import time
import unicodedata

import workpack

LIST_LIMIT = 300            # file names in a chat answer; the task's table has every file
FOLDER_LIMIT = 40           # folders listed in a chat answer
COUNT, LIST = "count", "list"

# File types as people name them -> the extensions they mean.
_TYPES = (
    (r"pdf\w*", (".pdf",)),
    (r"xlsx?\w*|xlsm|excel\w*|spreadsheets?", (".xlsx", ".xlsm", ".xls")),
    (r"docx?|word(?:ot|ok|oket|s|dokument\w*)?|worddateien", (".docx", ".doc")),
    (r"pptx?|powerpoint\w*|prezentaci\w*|praesentation\w*|presentation\w*|praesentationer",
     (".pptx", ".ppt")),
    (r"csv\w*", (".csv",)),
    (r"txt", (".txt",)),
    (r"kep(?:ek|et|eket|fajl\w*)?|images?|bilder|billeder|fotos?|photos?",
     (".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".bmp", ".heic", ".webp")),
)
_TYPE_WORD = "|".join("(?:%s)" % pattern for pattern, _ in _TYPES)
_FILE_WORD = (r"(?:fajl\w*|allomany\w*|dokumentum\w*|files?|documents?|filer(?:ne)?|fil"
              r"|dokument(?:er|erne|e|en)?|dateien|datei|" + _TYPE_WORD + r")")
_COUNT_WORD = (r"(?:hany(?:at)?|mennyi|how\s+many|number\s+of|count(?:\s+the)?|hvor\s+mange"
               r"|antal(?:let)?|wie\s+viele?|anzahl(?:\s+der)?)")
_LIST_WORD = (r"(?:listazd|listazza|sorold|sorolja|mutasd|mutassa|list|show|vis|liste"
              r"|zeige?|nenne|auflisten)")
# "Which files are there": only the plain forms of the file words, before a verb of
# being ("melyik dokumentumban van ..." asks about content).
_PLAIN_FILES = (r"(?:fajlok|fajl|dokumentumok|allomanyok|files|documents|filer|dokumenter"
                r"|dateien|dokumente|" + _TYPE_WORD + r")")
_WHICH = re.compile(r"\b(?:which|what|milyen|hvilke|welche)\s+(?:\S+\s+)?%s\s+(?:\S+\s+){0,3}?"
                    r"(?:vannak|van|are|exist\w*|gibt|liegen|sind|findes|er|ligger)\b"
                    % _PLAIN_FILES)
# Folded text (no accents, case folded, a hyphen as a space); a few words between.
_COUNT = re.compile(r"\b%s\s+(?:\S+\s+){0,3}?%s\b" % (_COUNT_WORD, _FILE_WORD))
_COUNT_AFTER = re.compile(r"\b%s\s+(?:\S+\s+){0,2}?(?:szam\w*|darabszam\w*|count|antal"
                          r"|anzahl)\b" % _FILE_WORD)
_LIST = re.compile(r"\b%s\s+(?:\S+\s+){0,4}?%s\b" % (_LIST_WORD, _FILE_WORD))
_BREAKDOWN = re.compile(
    r"\b(?:mappankent|almappankent|melyik\s+mappaban|mely\s+mappaban|mappak\s+szerint"
    r"|per\s+folder|by\s+folder|each\s+folder|which\s+folder|per\s+subfolder"
    r"|pro\s+ordner|je\s+ordner|welche[nm]?\s+ordner|nach\s+ordner\w*"
    r"|per\s+mappe|i\s+hver\s+mappe|hvilken\s+mappe|pr\.?\s+mappe)\b")
# The question needs the files' content: an amount or value, what the files say or
# mention, their rows, lines, pages, words or an average.
_CONTENT = re.compile(
    r"\b(?:"
    r"osszeg\w*|ertek|erteke|erteket|ertekek\w*|ertekben|ertekenek|ft|huf|eur|usd|forint\w*"
    r"|brutto\w*|netto\w*|ar|arak|arat|aron|tetel\w*|sor|sorok\w*|sora|oldal\w*|szo"
    r"|szavak\w*|atlag\w*|tartalm\w*|emlit\w*|szol|szolnak|vonatkoz\w*|szerepel\w*"
    r"|elofordul\w*|osszefoglal\w*|elemez\w*|elemzes\w*|kiszamol\w*"
    r"|amount\w*|value\w*|price\w*|cost\w*|sum|sums|rows?|lines?|pages?|words?|average\w*"
    r"|about|mention\w*|contain\w*|appear\w*|occur\w*|say|says|summar\w*|analy\w*"
    r"|betrag\w*|wert|werte|wertes|preis\w*|summe\w*|zeilen?|seiten?|worter|durchschnitt\w*"
    r"|enthalt\w*|erwahn\w*|vorkomm\w*|zusammenfass\w*|analys\w*"
    r"|belob\w*|vaerdi\w*|pris\w*|raekker?|linjer?|sider?|ord|gennemsnit\w*|indehold\w*"
    r"|naevn\w*|forekomm\w*|opsummer\w*"
    r")\b")

_TEXT = {
    "title": {
        "en": "File inventory (from the files' details, without reading their content):",
        "hu": "Fájlleltár (a fájlok adataiból, a tartalmuk olvasása nélkül):",
        "da": "Filoversigt (ud fra filernes oplysninger, uden at læse indholdet):",
        "de": "Dateiübersicht (aus den Dateiangaben, ohne den Inhalt zu lesen):",
    },
    "where": {"en": "Where: %s", "hu": "Hely: %s", "da": "Hvor: %s", "de": "Ort: %s"},
    "types_asked": {"en": "File types asked: %s", "hu": "Kérdezett fájltípus: %s",
                    "da": "Filtyper: %s", "de": "Gefragte Dateitypen: %s"},
    "total": {"en": "In total: **%d** file(s), %s", "hu": "Összesen: **%d** fájl, %s",
              "da": "I alt: **%d** fil(er), %s", "de": "Insgesamt: **%d** Datei(en), %s"},
    "by_type": {"en": "By type: %s", "hu": "Típusonként: %s", "da": "Efter type: %s",
                "de": "Nach Typ: %s"},
    "by_folder": {"en": "By folder:", "hu": "Mappánként:", "da": "Efter mappe:",
                  "de": "Nach Ordner:"},
    "more_folders": {"en": "… and %d more folder(s)", "hu": "… és további %d mappa",
                     "da": "… og %d mappe(r) mere", "de": "… und %d weitere Ordner"},
    "files": {"en": "Files:", "hu": "Fájlok:", "da": "Filer:", "de": "Dateien:"},
    "more_files": {
        "en": "… and %d more file(s). Run it as a task for the full list as a table.",
        "hu": "… és további %d fájl. A teljes listát táblázatként feladatként kérheti.",
        "da": "… og %d fil(er) mere. Kør det som en opgave for hele listen som tabel.",
        "de": "… und %d weitere Datei(en). Als Aufgabe erhalten Sie die ganze Liste als "
              "Tabelle.",
    },
    "none": {"en": "No such file was found here.", "hu": "Itt nincs ilyen fájl.",
             "da": "Der er ingen sådan fil her.", "de": "Hier gibt es keine solche Datei."},
    "note": {
        "en": "Every file of the selection is counted, with no file limit. Hidden and "
              "temporary files and the box's own earlier results are not counted (%d left "
              "out).",
        "hu": "A kijelölés minden fájlját számoltam, fájlszám-korlát nélkül. A rejtett és "
              "ideiglenes fájlok, valamint a doboz korábbi eredményei nincsenek benne (%d "
              "kihagyva).",
        "da": "Alle filer i udvalget er talt med, uden filgrænse. Skjulte og midlertidige "
              "filer og boksens egne tidligere resultater er ikke talt med (%d udeladt).",
        "de": "Jede Datei der Auswahl ist gezählt, ohne Dateigrenze. Versteckte und "
              "temporäre Dateien sowie frühere Ergebnisse der Box sind nicht gezählt (%d "
              "ausgelassen).",
    },
    "truncated": {
        "en": "The folder listing stopped at %d files: the count may be higher.",
        "hu": "A mappák bejárása %d fájlnál megállt: a valós szám ennél nagyobb lehet.",
        "da": "Mappegennemgangen stoppede ved %d filer: antallet kan være højere.",
        "de": "Die Ordnerauflistung endete bei %d Dateien: die Anzahl kann höher sein.",
    },
    # The task result (the report's tables and texts are not translated by a model).
    "t_by_folder": {"en": "Files by folder and type", "hu": "Fájlok mappánként és típusonként",
                    "da": "Filer efter mappe og type", "de": "Dateien nach Ordner und Typ"},
    "t_files": {"en": "Files", "hu": "Fájlok", "da": "Filer", "de": "Dateien"},
    "c_folder": {"en": "Folder", "hu": "Mappa", "da": "Mappe", "de": "Ordner"},
    "c_type": {"en": "Type", "hu": "Típus", "da": "Type", "de": "Typ"},
    "c_files": {"en": "Files", "hu": "Fájlok", "da": "Filer", "de": "Dateien"},
    "c_mb": {"en": "Size (MB)", "hu": "Méret (MB)", "da": "Størrelse (MB)",
             "de": "Größe (MB)"},
    "c_name": {"en": "File", "hu": "Fájl", "da": "Fil", "de": "Datei"},
    "c_modified": {"en": "Modified", "hu": "Módosítva", "da": "Ændret", "de": "Geändert"},
    "summary": {
        "en": "The inventory of the selection from the files' details, without reading "
              "their content and without a model: %d file(s).",
        "hu": "A kijelölés leltára a fájlok adataiból, a tartalmuk olvasása és nyelvi modell "
              "nélkül: %d fájl.",
        "da": "Oversigten over udvalget ud fra filernes oplysninger, uden at læse indholdet "
              "og uden en model: %d fil(er).",
        "de": "Die Übersicht der Auswahl aus den Dateiangaben, ohne den Inhalt zu lesen und "
              "ohne Modell: %d Datei(en).",
    },
}


def _code(lang):
    value = str(lang or "").strip()
    names = {"english": "en", "hungarian": "hu", "danish": "da", "german": "de"}
    code = names.get(value.lower()) or value.lower()[:2]
    return code if code in ("en", "hu", "da", "de") else "en"


def text(key, lang):
    return _TEXT[key][_code(lang)]


def fold(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


def types_named(query):
    """The extensions of the file types the text names ("PDF", "Excel"), in order."""
    folded = " ".join(_FORMAT.sub(" ", fold(query).replace("-", " ")).split())
    out = []
    for pattern, extensions in _TYPES:
        if re.search(r"\b(?:%s)\b" % pattern, folded):
            out += [ext for ext in extensions if ext not in out]
    return out


# "in Excel", "as an Excel file", "Excelben", "als Excel-Tabelle", "i Excel": the output
# format of the answer, not a file type to filter by. Folded text. "in Excel files" or
# "the Excel files" (a file word follows) still names the files.
_FILLER = re.compile(r"\b(?:me|us|please|the|all|my|mir|mig|bitte|die|den|der|de|alle|mine|az|a"
                     r"|nekem|kerem|szepen)\b")
_LIST_BARE = re.compile(r"\b%s\s+%s\b" % (_LIST_WORD, _FILE_WORD))
_COUNT_BARE = re.compile(r"\b%s\s+%s\b" % (_COUNT_WORD, _FILE_WORD))
_FORMAT_NAME = r"(?:excel|xlsx?|xlsm|csv|pdf|word|docx?)"
_FORMAT_NOUN = (r"(?:\s+(?:file|files|format|sheet|spreadsheet|table|tabelle|datei|dateien"
                r"|format|ark|fil|filer|regneark|tabel|fajl|fajlba|formatumban|formaban"
                r"|tablazatban|tablazatba))")
_FORMAT = re.compile(
    r"\b(?:(?:in|im|i|to|into|nach|til)\s+%(n)s(?!\s+(?:files|dateien|filer|fajlok)\b)"
    r"|(?:as|als|som|mint|gent)\s+(?:an?\s+|ein(?:e|en)?\s+|en\s+|et\s+)?%(n)s(?:%(noun)s)?"
    r"|%(n)s\s*(?:ben|be|ban|ba|ként|kent)\b"
    r"|%(n)s\s+(?:formaban|formatumban|tablazatban|tablazatba|formatum\w*))\b"
    % {"n": _FORMAT_NAME, "noun": _FORMAT_NOUN})


def ask(query):
    """{kind, types, by_folder} when the message asks about the files themselves
    (how many, in which folder, which ones), else None. A question that needs
    their content is None (see the module doc). A file type named as the output
    format ("the list in Excel") is no file question and no type filter."""
    folded = " ".join(fold(unicodedata.normalize("NFC", query or "")).replace("-", " ").split())
    stripped = " ".join(_FORMAT.sub(" ", folded).split())
    formatted = stripped != folded
    folded = stripped
    if not folded or _CONTENT.search(folded):
        return None
    by_folder = _BREAKDOWN.search(folded) is not None
    if formatted:
        # With an output format named, only the bare "list the files" is a file question;
        # "list the expiring documents in Excel" asks for the documents themselves.
        bare = " ".join(_FILLER.sub(" ", folded).split())
        counted = _COUNT_BARE.search(bare) or _COUNT_AFTER.search(bare)
        listed = _LIST_BARE.search(bare) or _WHICH.search(bare)
    else:
        counted = _COUNT.search(folded) or _COUNT_AFTER.search(folded)
        listed = _LIST.search(folded) or _WHICH.search(folded)
    if not counted and not listed and not (by_folder and re.search(
            r"\b%s\b" % _FILE_WORD, folded)):
        return None
    return {"kind": COUNT if counted or (by_folder and not listed) else LIST,
            "types": types_named(query), "by_folder": by_folder}


# -- the inventory -------------------------------------------------------------------

def narrow(entries, types):
    """The entries of these extensions (all of them for none)."""
    wanted = {str(ext).lower() for ext in types or () if ext}
    if not wanted:
        return list(entries)
    return [entry for entry in entries if workpack.extension(entry["path"]) in wanted]


def type_label(ext):
    return (ext or "").lstrip(".").upper() or "?"


def summary(entries):
    """{files, bytes, types: [{ext, files, bytes}], folders: [{folder, files, bytes,
    types}]}, the types by count, the folders by path."""
    types, folders, total = {}, {}, 0
    for entry in entries:
        size = entry.get("size") or 0
        total += size
        ext = workpack.extension(entry["path"])
        kind = types.setdefault(ext, {"ext": ext, "files": 0, "bytes": 0})
        kind["files"] += 1
        kind["bytes"] += size
        folder = entry["path"].rsplit("/", 1)[0]
        place = folders.setdefault(folder, {"folder": folder, "files": 0, "bytes": 0,
                                            "types": {}})
        place["files"] += 1
        place["bytes"] += size
        place["types"][ext] = place["types"].get(ext, 0) + 1
    return {"files": len(entries), "bytes": total,
            "types": sorted(types.values(), key=lambda t: (-t["files"], t["ext"])),
            "folders": [folders[f] for f in sorted(folders)]}


def size_text(size, lang):
    size = float(size or 0)
    for unit, step in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if size >= step:
            value = "%.1f %s" % (size / step, unit)
            break
    else:
        value = "%d B" % size
    return value.replace(".", ",") if _code(lang) != "en" else value


def shown(path, roots):
    """A path for people: below its drive, the drive's own name first."""
    for root in sorted(roots or (), key=len, reverse=True):
        base = str(root).rstrip("/")
        if path == base or path.startswith(base + "/"):
            name = base.rsplit("/", 1)[-1]
            rest = path[len(base):].strip("/")
            return name + ("/" + rest if rest else "")
    return path


def answer(question, entries, skipped, places, roots, lang, truncated=None):
    """The chat's answer to an inventory question (markdown). `question` is ask(),
    `entries` the selection's files (workpack.inventory), `places` the folders or
    files it was taken from."""
    entries = narrow(entries, question.get("types"))
    found = summary(entries)
    lines = [text("title", lang), "",
             "- " + text("where", lang) % ", ".join(shown(p, roots) for p in places)]
    if question.get("types"):
        lines.append("- " + text("types_asked", lang) % ", ".join(
            type_label(ext) for ext in question["types"]))
    lines.append("- " + text("total", lang) % (found["files"], size_text(found["bytes"], lang)))
    if found["types"]:
        lines.append("- " + text("by_type", lang) % ", ".join(
            "%s %d" % (type_label(t["ext"]), t["files"]) for t in found["types"]))
    if not entries:
        lines += ["", text("none", lang)]
    folders = found["folders"]
    if entries and (question.get("by_folder") or len(folders) > 1):
        lines += ["", text("by_folder", lang)]
        for place in folders[:FOLDER_LIMIT]:
            kinds = ", ".join("%s %d" % (type_label(ext), n)
                              for ext, n in sorted(place["types"].items(),
                                                   key=lambda kv: (-kv[1], kv[0])))
            lines.append("- %s: **%d** (%s)" % (shown(place["folder"], roots), place["files"],
                                                kinds))
        if len(folders) > FOLDER_LIMIT:
            lines.append(text("more_folders", lang) % (len(folders) - FOLDER_LIMIT))
    if entries and question.get("kind") == LIST:
        lines += ["", text("files", lang)]
        lines += ["- %s" % shown(entry["path"], roots) for entry in entries[:LIST_LIMIT]]
        if len(entries) > LIST_LIMIT:
            lines.append(text("more_files", lang) % (len(entries) - LIST_LIMIT))
    lines += ["", "> " + text("note", lang) % len(skipped or ())]
    if truncated:
        lines.append("> " + text("truncated", lang) % truncated)
    return "\n".join(lines)


def _mb(size):
    return round((size or 0) / 1048576.0, 3)


def _date(mtime):
    if not isinstance(mtime, (int, float)) or mtime <= 0:
        return None
    seconds = mtime / 1000.0 if mtime > 1e11 else float(mtime)
    return time.strftime("%Y-%m-%d", time.localtime(seconds))


def tables(entries, roots, lang):
    """The inventory as result tables (the engine's shape, origin "plan")."""
    found = summary(entries)
    by_folder = [[shown(place["folder"], roots), type_label(ext), count,
                  _mb(sum(e.get("size") or 0 for e in entries
                          if e["path"].rsplit("/", 1)[0] == place["folder"]
                          and workpack.extension(e["path"]) == ext))]
                 for place in found["folders"]
                 for ext, count in sorted(place["types"].items())]
    files = [[shown(entry["path"].rsplit("/", 1)[0], roots), entry["path"].rsplit("/", 1)[-1],
              type_label(workpack.extension(entry["path"])), _mb(entry.get("size")),
              _date(entry.get("mtime"))] for entry in entries]

    def table(name, keys, columns, rows, step):
        return {"name": name, "table": None, "origin": "plan", "step": step,
                "columns": columns, "sourced": [True] * len(columns), "keys": keys,
                "formats": None, "rows": rows}

    return [
        table(text("t_by_folder", lang), ["folder", "type", "files", "size_mb"],
              [text(key, lang) for key in ("c_folder", "c_type", "c_files", "c_mb")],
              by_folder, "inventory_by_folder"),
        table(text("t_files", lang), ["folder", "file", "type", "size_mb", "modified"],
              [text(key, lang) for key in ("c_folder", "c_name", "c_type", "c_mb",
                                           "c_modified")],
              files, "inventory_files"),
    ]


def result(query, entries, skipped, roots, lang, types=()):
    """The result of a task that asks only for the inventory: the engine's result
    shape (office_agent.Task.result), done, no model call."""
    entries = narrow(entries, types)
    code = _code(lang)
    shown_summary = text("summary", code) % len(entries)
    return {
        "status": "done", "error": None, "request": query, "lang": code, "params": {},
        "text": shown_summary, "tables": tables(entries, roots, code),
        "plan": {"summary": shown_summary, "assumptions": [], "not_covered": []},
        "methods": [], "methods_offered": [], "methods_selection": None,
        "method_errors": [], "recipes": [], "parameters": [], "questions": [],
        "needs": [], "controls": [], "controls_skipped": [], "copies_left_out": [],
        "fixes": [], "extraction": None, "steps": [], "trace": [],
        "sources": {"tables": [], "documents": []}, "model_calls": [], "seconds": 0.0,
        "inventory": {"files": len(entries), "skipped": len(skipped or ()),
                      "types": list(types or ())},
    }
