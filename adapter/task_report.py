"""The report of an office agent task (A7): the result description, DOCX and XLSX.

describe() turns the result of office_agent.run into the report description
(JSON): a title, a summary, sections, the named tables, the controls, the
assumptions, the open questions, the methods, the sources and the trace.

The tables are the result's tables, taken by the code: every row and every
column, the values as the engine computed them. The editor (one model call)
writes only the text around them: the title, the summary and the sections, and
names in each section the tables it discusses; the code inserts the tables and
adds every table the editor did not place. For a report not in English the
editor also translates the short English labels (table titles, column labels,
code values, control rules, assumptions); a translation that changes a number
or is empty keeps the English label.

Number check: every number of the editor's text must be found in the result
(a table cell, a row count, a parameter, a control), in the request or in the
sources (the pack's tables and documents), allowing for display rounding, a
share written as a percentage and the number formats of the four languages.
Identifiers and dates are not checked. When a number is not found, the editor
gets one more call with the numbers listed; a sentence that still holds one is
removed, and the report records it (number_check).

The fixed blocks (parameters, controls, assumptions, open questions, methods,
sources) are written by the code in English, Hungarian, Danish or German.
render_docx() writes the report as a Word document with real tables (wide
tables split by columns, the key columns repeated); render_xlsx() writes one
sheet per table with number formats, and a trace sheet with every query.

The model is a callable `model(system, user, history=None, num_predict=None,
timeout=None)` returning the reply text (or {"content", "tokens"}); without
one the editor is skipped and the report has no text of the model's.

Stdlib only.
"""
import bisect
import json
import re
from decimal import ROUND_HALF_UP, Decimal

from xml.sax.saxutils import escape

import docgen
import xlsx

VERSION = 1
LANGS = ("en", "hu", "da", "de")
LANG_NAMES = {"en": "English", "hu": "Hungarian", "da": "Danish", "de": "German"}
EDITOR_ATTEMPTS = 2         # the first reply and one correction
EDITOR_NUM_PREDICT = 4096
EDITOR_TIMEOUT = 600.0
PROMPT_ROWS = 25            # rows of a table the editor sees
MAX_TITLE = 160
MAX_SUMMARY = 2000
MAX_SECTIONS = 8
MAX_HEADING = 160
MAX_SECTION = 4000
MAX_TRANSLATIONS = 400
MAX_TRANSLATION = 400
MAX_CODE_VALUES = 80
DOCX_MAX_COLUMNS = 9        # wider tables are split by columns, the key columns repeated
DOCX_KEY_COLUMNS = 3
DOCX_MAX_ROWS = 500         # more rows are in the XLSX only, and the DOCX says so
SOURCE_CELLS = 200000       # the pack's cells read for the number check

DONE, PARTIAL, FAILED, QUESTION = "done", "partial", "failed", "question"


class ReportError(Exception):
    pass


# -- the fixed texts ---------------------------------------------------------------

TEXT = {
    "task_result": ("Task result", "A feladat eredménye", "Opgavens resultat",
                    "Ergebnis der Aufgabe"),
    "status_done": ("Every step of the task was computed.",
                    "A feladat minden lépése elkészült.",
                    "Alle opgavens trin er beregnet.",
                    "Alle Schritte der Aufgabe wurden berechnet."),
    "status_partial": ("The result is partial: some figures were not computed or a control "
                       "failed (see below).",
                       "Az eredmény részleges: egyes számok nem készültek el, vagy egy kontroll "
                       "nem teljesült (lásd lent).",
                       "Resultatet er delvist: nogle tal blev ikke beregnet, eller en kontrol "
                       "fejlede (se nedenfor).",
                       "Das Ergebnis ist unvollständig: einige Zahlen wurden nicht berechnet "
                       "oder eine Kontrolle ist fehlgeschlagen (siehe unten)."),
    "status_failed": ("The task produced no result.", "A feladat nem hozott eredményt.",
                      "Opgaven gav intet resultat.", "Die Aufgabe hat kein Ergebnis geliefert."),
    "status_question": ("The task is waiting for answers; nothing has been computed yet.",
                        "A feladat válaszokra vár; még semmi sem készült el.",
                        "Opgaven venter på svar; intet er beregnet endnu.",
                        "Die Aufgabe wartet auf Antworten; noch wurde nichts berechnet."),
    "stopped": ("Stopped: {message}", "Leállt: {message}", "Stoppet: {message}",
                "Angehalten: {message}"),
    "tables": ("Result tables", "Eredménytáblák", "Resultattabeller", "Ergebnistabellen"),
    "parameters": ("Parameters", "Paraméterek", "Parametre", "Parameter"),
    "controls": ("Controls", "Kontrollok", "Kontroller", "Kontrollen"),
    "assumptions": ("Assumptions", "Feltételezések", "Antagelser", "Annahmen"),
    "open_questions": ("Open questions", "Nyitott kérdések", "Åbne spørgsmål", "Offene Fragen"),
    "not_covered": ("Not covered", "Amit az eredmény nem fed le", "Ikke dækket",
                    "Nicht abgedeckt"),
    "not_computed": ("Not computed", "Nem készült el", "Ikke beregnet", "Nicht berechnet"),
    "methods": ("Methods", "Módszerek", "Metoder", "Methoden"),
    "sources": ("Sources", "Források", "Kilder", "Quellen"),
    "method_tested": ("{title} (v{version}): tested calculation, its figures are the "
                      "method's own",
                      "{title} (v{version}): tesztelt számítás, a számai a módszer sajátjai",
                      "{title} (v{version}): testet beregning, tallene er metodens egne",
                      "{title} (v{version}): getestete Berechnung, die Zahlen stammen aus der "
                      "Methode selbst"),
    "method_guide": ("{title} (v{version}): followed as a guide by queries written for this "
                     "task",
                     "{title} (v{version}): útmutatóként követve, a feladathoz írt "
                     "lekérdezésekkel",
                     "{title} (v{version}): fulgt som vejledning af forespørgsler skrevet til "
                     "denne opgave",
                     "{title} (v{version}): als Leitfaden befolgt, mit für diese Aufgabe "
                     "geschriebenen Abfragen"),
    "origin_recipe": ("Computed by the tested calculation {method} v{version}; {rows}.",
                      "A(z) {method} v{version} tesztelt számítás eredménye; {rows}.",
                      "Beregnet med den testede beregning {method} v{version}; {rows}.",
                      "Berechnet mit der getesteten Berechnung {method} v{version}; {rows}."),
    "origin_plan": ("Computed by a query written for this task, not a tested calculation; "
                    "{rows}.",
                    "A feladathoz írt lekérdezés eredménye, nem tesztelt számítás; {rows}.",
                    "Beregnet med en forespørgsel skrevet til denne opgave, ikke en testet "
                    "beregning; {rows}.",
                    "Mit einer für diese Aufgabe geschriebenen Abfrage berechnet, keine "
                    "getestete Berechnung; {rows}."),
    "origin_view": ("The figures of the tested calculation {method} v{version}, in the order "
                    "chosen for this task; {rows}.",
                    "A(z) {method} v{version} tesztelt számítás számai, a feladathoz választott "
                    "sorrendben; {rows}.",
                    "Tallene fra den testede beregning {method} v{version}, i den rækkefølge, "
                    "der er valgt til denne opgave; {rows}.",
                    "Die Zahlen der getesteten Berechnung {method} v{version}, in der für diese "
                    "Aufgabe gewählten Reihenfolge; {rows}."),
    "rows": ("{n} rows", "{n} sor", "{n} rækker", "{n} Zeilen"),
    "row_count": ("Rows", "Sorok", "Rækker", "Zeilen"),
    "rows_cut": ("The document shows the first {shown} of {n} rows; every row is in the XLSX "
                 "workbook.",
                 "A dokumentum az első {shown} sort mutatja a(z) {n} sorból; minden sor az "
                 "XLSX munkafüzetben van.",
                 "Dokumentet viser de første {shown} af {n} rækker; alle rækker er i "
                 "XLSX-projektmappen.",
                 "Das Dokument zeigt die ersten {shown} von {n} Zeilen; alle Zeilen stehen in "
                 "der XLSX-Arbeitsmappe."),
    "continued": ("{title} (continued)", "{title} (folytatás)", "{title} (fortsat)",
                  "{title} (Fortsetzung)"),
    "trace_note": ("Every step, its query and the engine's trace are in the XLSX workbook.",
                   "Minden lépés, a lekérdezése és a motor nyomvonala az XLSX munkafüzetben "
                   "van.",
                   "Alle trin, deres forespørgsler og motorens sporing er i "
                   "XLSX-projektmappen.",
                   "Alle Schritte, ihre Abfragen und das Protokoll der Engine stehen in der "
                   "XLSX-Arbeitsmappe."),
    "yes": ("yes", "igen", "ja", "ja"),
    "no": ("no", "nem", "nej", "nein"),
    "name": ("Name", "Név", "Navn", "Name"),
    "value": ("Value", "Érték", "Værdi", "Wert"),
    "unit": ("Unit", "Egység", "Enhed", "Einheit"),
    "source": ("Source", "Forrás", "Kilde", "Quelle"),
    "control": ("Control", "Kontroll", "Kontrol", "Kontrolle"),
    "kind": ("Kind", "Fajta", "Type", "Art"),
    "result": ("Result", "Eredmény", "Resultat", "Ergebnis"),
    "description": ("Description", "Leírás", "Beskrivelse", "Beschreibung"),
    "status": ("Status", "Állapot", "Status", "Status"),
    "query": ("Query", "Lekérdezés", "Forespørgsel", "Abfrage"),
    "method_check": ("method check", "módszer-ellenőrzés", "metodekontrol", "Methodenprüfung"),
    "task_control": ("task control", "feladatkontroll", "opgavekontrol", "Aufgabenkontrolle"),
    "method_step": ("method step", "módszerlépés", "metodetrin", "Methodenschritt"),
    "task_step": ("task step", "feladatlépés", "opgavetrin", "Aufgabenschritt"),
    "passed": ("passed", "teljesült", "bestået", "bestanden"),
    "failed": ("failed: {n} rows break it", "nem teljesült: {n} sor sérti",
               "fejlede: {n} rækker bryder den", "fehlgeschlagen: {n} Zeilen verletzen sie"),
    "not_checked": ("not checked", "nem ellenőrzött", "ikke kontrolleret", "nicht geprüft"),
    "skipped": ("skipped: the method's own checks cover it",
                "kihagyva: a módszer saját ellenőrzései lefedik",
                "sprunget over: metodens egne kontroller dækker den",
                "übersprungen: die Prüfungen der Methode decken sie ab"),
    "assumed": ("{question} Assumed answer: {answer}", "{question} Feltételezett válasz: "
                "{answer}", "{question} Antaget svar: {answer}",
                "{question} Angenommene Antwort: {answer}"),
    "trace": ("Trace", "Nyomvonal", "Sporing", "Protokoll"),
    "table": ("table {table}", "{table} tábla", "tabel {table}", "Tabelle {table}"),
    "document": ("document", "dokumentum", "dokument", "Dokument"),
}

PARAM_SOURCES = {
    "request": ("request", "kérés", "anmodning", "Anfrage"),
    "document": ("document", "dokumentum", "dokument", "Dokument"),
    "method": ("method", "módszer", "metode", "Methode"),
    "answer": ("answer", "válasz", "svar", "Antwort"),
    "user": ("user", "felhasználó", "bruger", "Benutzer"),
    "default": ("default", "alapértelmezés", "standard", "Standard"),
    "assumption": ("assumption", "feltételezés", "antagelse", "Annahme"),
    "unverified": ("not verified", "nem igazolt", "ikke bekræftet", "nicht bestätigt"),
}


def report_lang(value):
    """'hu', 'en', 'da' or 'de' of a language code or name; English otherwise."""
    text = str(value or "").strip().lower()
    if text in LANGS:
        return text
    for code, name in LANG_NAMES.items():
        if text == name.lower():
            return code
    return "en"


def phrase(key, lang, **values):
    entry = TEXT[key]
    return entry[LANGS.index(lang)].format(**values)


# -- display -------------------------------------------------------------------------

_SEPARATORS = {"en": (",", "."), "hu": ("\u00a0", ","), "da": (".", ","), "de": (".", ",")}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value \
        and abs(value) != float("inf")


def number_text(value, decimals, lang):
    """1234.5 -> '1,234.50' (en), '1 234,50' (hu), '1.234,50' (da, de)."""
    thousands, point = _SEPARATORS[lang]
    rounded = Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-decimals),
                                                   rounding=ROUND_HALF_UP)
    body = "{:,.{d}f}".format(abs(rounded), d=decimals)
    body = body.replace(",", "\0").replace(".", point).replace("\0", thousands)
    return ("-" if rounded < 0 else "") + body


def _auto_text(value, lang):
    if isinstance(value, int):
        return number_text(value, 0, lang)
    decimals = 0
    for decimals in range(5):
        if abs(round(value, decimals) - value) < 1e-9:
            break
    return number_text(value, decimals, lang)


def resolve_formats(formats, rows):
    """The display formats of a table's columns: number:N, percent:N, auto, flag, code,
    text or date. An amount shows two decimals unless every value is whole; a column
    without a spec shows numbers as they are (auto)."""
    width = max([len(formats or [])] + [len(row) for row in rows]) if rows or formats else 0
    resolved = []
    for index in range(width):
        spec = (formats[index] if formats and index < len(formats) else None) or "auto"
        values = [row[index] for row in rows if index < len(row) and _is_number(row[index])]
        if spec == "integer":
            spec = "number:0"
        elif spec == "amount":
            spec = "number:0" if all(float(v).is_integer() for v in values) else "number:2"
        elif not re.match(r"^(number:\d|percent:\d|flag|code|text|date|auto)$", spec):
            spec = "auto"
        resolved.append(spec)
    return resolved


_TRUE = frozenset(("1", "true", "yes", "y", "x"))
_FALSE = frozenset(("0", "false", "no", "n", ""))


def display(value, fmt, lang, codes=None):
    """A cell as the report shows it."""
    if value is None:
        return ""
    if fmt == "flag" or isinstance(value, bool):
        key = str(value).strip().lower()
        if key in _TRUE:
            return phrase("yes", lang)
        if key in _FALSE:
            return phrase("no", lang)
        return str(value)
    if fmt == "code":
        return (codes or {}).get(str(value), str(value))
    if _is_number(value):
        if fmt.startswith("number:"):
            return number_text(value, int(fmt[7:]), lang)
        if fmt.startswith("percent:"):
            body = number_text(value * 100, int(fmt[8:]), lang)
            return body + ("%" if lang in ("en", "hu") else "\u00a0%")
        if fmt == "auto":
            return _auto_text(value, lang)
    return str(value)


def excel_format(fmt):
    """The Excel number format code of a display format (None: general)."""
    if fmt.startswith("number:"):
        decimals = int(fmt[7:])
        return "#,##0" + ("." + "0" * decimals if decimals else "")
    if fmt.startswith("percent:"):
        decimals = int(fmt[8:])
        return "0" + ("." + "0" * decimals if decimals else "") + "%"
    return None


# -- the number check ------------------------------------------------------------------

_DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
_NUMBER = re.compile(r"(?<![\w.,])([-+\u2212]?)(\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?"
                     r"|\d+(?:[.,]\d+)*)(?![\w])(\s?%)?")
_SCALES = ((re.compile(r"^\s*(?:billion|milli[aá]rd\w*|mrd\.?)(?!\w)", re.I), 1e9),
           (re.compile(r"^\s*(?:million\w*|milli[oó]\w*|mio\.?|mn)(?!\w)", re.I), 1e6),
           (re.compile(r"^\s*(?:thousand\w*|ezer\w*|tusind\w*|tausend\w*)(?!\w)", re.I), 1e3))
# Identifiers and dates are not figures: M1, W10, INV-2025-001, 2025-03-01, 08:30.
_MASKS = (re.compile(r"\b\d{4}[-./]\d{1,2}[-./]\d{1,2}\.?"),
          re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{4}\b"),
          re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
          re.compile(r"\b[^\W\d_]+[-_/]?\d[\w/]*(?:-\w+)*"),
          re.compile(r"\b\d+[^\W\d_][\w/]*"),
          re.compile(r"\b\d+(?:[-_/]\d+)*[-_/][^\W\d_][\w/]*"))
# A suffix joined to a number by a hyphen (2025-ben, 61,5%-os) is not part of it.
_SUFFIX = re.compile(r"(\d%?)-(?=[^\W\d_])")


def _readings(body):
    """(value, decimals) of every way to read a written number."""
    plain = re.sub(r"[ \u00a0\u202f]", "", body)
    spaced = plain != body
    dots, commas = plain.count("."), plain.count(",")
    if not dots and not commas:
        return [(float(plain), 0)]
    if dots and commas:
        point = "." if plain.rfind(".") > plain.rfind(",") else ","
        other = "," if point == "." else "."
        whole, _, fraction = plain.replace(other, "").partition(point)
        return [(float(whole + "." + fraction), len(fraction))]
    mark = "." if dots else ","
    parts = plain.split(mark)
    if spaced:
        # the spaces group the thousands, so the mark is the decimal point
        return [(float(parts[0] + "." + parts[1]), len(parts[1]))] if len(parts) == 2 else []
    grouped = all(len(part) == 3 for part in parts[1:])
    found = []
    if grouped:
        found.append((float("".join(parts)), 0))
    if len(parts) == 2:
        found.append((float(parts[0] + "." + parts[1]), len(parts[1])))
    return found


class Grounding:
    """The numbers a report's text may hold: the result's and the sources'."""

    def __init__(self):
        self._values = set()
        self._sorted = None

    def add(self, value):
        if _is_number(value):
            self._values.add(abs(float(value)))
            self._sorted = None
        elif isinstance(value, str):
            self.add_text(value)

    def add_text(self, value):
        for match in _DIGITS.finditer(str(value or "")):
            for number, _ in _readings(match.group(0)):
                self._values.add(number)
        self._sorted = None

    def add_all(self, value, skip=("sql",)):
        """Every number and text of a JSON-like value, the keys in `skip` left out."""
        if isinstance(value, dict):
            for key, item in value.items():
                if key not in skip:
                    self.add_all(item, skip)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.add_all(item, skip)
        else:
            self.add(value)

    def _near(self, value, tolerance):
        if self._sorted is None:
            self._sorted = sorted(self._values)
        at = bisect.bisect_left(self._sorted, value - tolerance)
        return at < len(self._sorted) and self._sorted[at] <= value + tolerance

    def has(self, body, scale=1.0):
        """Whether a written number is one of the values, as written (display rounding)
        or as a percentage of a share."""
        for value, decimals in _readings(body):
            tolerance = (0.5 * 10 ** -decimals) * (1 + 1e-9)
            value, tolerance = value * scale, tolerance * scale
            if self._near(value, tolerance + 1e-9 * value) or \
                    self._near(value / 100, tolerance / 100 + 1e-11 * value):
                return True
        return False


def _masked(text):
    text = _SUFFIX.sub(lambda m: m.group(1) + " ", text)
    for pattern in _MASKS:
        text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    return text


def numbers_in(text):
    """(start, end, written, body, scale) of every figure in a text."""
    masked = _masked(text or "")
    found = []
    for match in _NUMBER.finditer(masked):
        scale = 1.0
        rest = masked[match.end():match.end() + 20]
        for pattern, factor in _SCALES:
            if pattern.match(rest):
                scale = factor
                break
        found.append((match.start(), match.end(), (text or "")[match.start():match.end()],
                      match.group(2), scale))
    return found


def ungrounded(text, grounding):
    return [(start, end, written) for start, end, written, body, scale in numbers_in(text)
            if not grounding.has(body, scale)]


_SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+|\n")


def remove_sentences(text, spans):
    """The text without the sentences (or lines) holding the spans; the removed ones."""
    if not spans:
        return text, []
    pieces, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        pieces.append((start, match.end()))
        start = match.end()
    pieces.append((start, len(text)))
    kept, removed = [], []
    for begin, end in pieces:
        piece = text[begin:end]
        if any(begin <= s < end for s, _, _ in spans):
            if piece.strip():
                removed.append(piece.strip())
            if piece.endswith("\n"):
                kept.append("\n")
        else:
            kept.append(piece)
    cleaned = re.sub(r"\n{3,}", "\n\n", "".join(kept))
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned).strip()
    return cleaned, removed


def grounding_of(result, store=None, texts=()):
    """The numbers of the result, the request and the sources."""
    found = Grounding()
    found.add_text(result.get("request"))
    found.add_all(result.get("params") or {})
    for row in result.get("parameters") or []:
        found.add_all({key: row.get(key) for key in ("value", "value_text", "quote")})
    for table in result.get("tables") or []:
        rows = table.get("rows") or []
        found.add(len(rows))
        found.add_text(table.get("name"))
        for label in table.get("columns") or []:
            found.add_text(label)
        for row in rows:
            for value in row:
                found.add(value)
        for index in range(len(table.get("columns") or [])):
            counts = {}
            for row in rows:
                if index < len(row) and isinstance(row[index], str):
                    counts[row[index]] = counts.get(row[index], 0) + 1
            found.add(len(counts))
            if len(counts) <= MAX_CODE_VALUES:
                for count in counts.values():
                    found.add(count)
    for control in result.get("controls") or []:
        found.add_all({key: control.get(key) for key in ("rule", "rows", "sample")})
    for record in result.get("recipes") or []:
        found.add_all({key: record.get(key) for key in ("binding", "checks", "outputs")})
        for step in record.get("steps") or []:
            found.add(step.get("rows"))
    for step in result.get("steps") or []:
        found.add(step.get("rows"))
    sources = result.get("sources") or {}
    cells = 0
    for entry in sources.get("tables") or []:
        found.add(entry.get("rows"))
        if store is None or cells >= SOURCE_CELLS:
            continue
        try:
            table = store.table(entry["table"])
        except Exception:  # noqa: BLE001 -- a dropped table only narrows the check
            continue
        for row in table["rows"]:
            for value in row[1:]:
                found.add(value)
            cells += len(row)
            if cells >= SOURCE_CELLS:
                break
    for item in texts or ():
        found.add_text(item[1] if isinstance(item, (list, tuple)) else item)
    return found


# -- the description -------------------------------------------------------------------

def _tables(result):
    tables = []
    for index, table in enumerate(result.get("tables") or [], 1):
        rows = [list(row) for row in table.get("rows") or []]
        columns = [str(label) for label in table.get("columns") or []]
        formats = resolve_formats(table.get("formats"), rows)[:len(columns)] or \
            ["auto"] * len(columns)
        formats += ["auto"] * (len(columns) - len(formats))
        tables.append({"id": "t%d" % index, "name": str(table.get("name") or ""),
                       "name_source": str(table.get("name") or ""),
                       "origin": table.get("origin") or "plan",
                       "method": table.get("method"), "version": table.get("version"),
                       "step": table.get("step"), "table": table.get("table"),
                       "view_of": table.get("view_of"),
                       "keys": list(table.get("keys") or columns), "columns": list(columns),
                       "columns_source": list(columns), "formats": formats, "rows": rows})
    return tables


class _Items:
    """The short English texts the editor translates, by id."""

    def __init__(self):
        self.items = {}
        self.ids = {}

    def add(self, value):
        value = str(value or "").strip()
        if not value or not re.search(r"[^\W\d_]", value) or len(value) > MAX_TRANSLATION:
            return None
        if value not in self.ids and len(self.items) < MAX_TRANSLATIONS:
            key = "x%d" % (len(self.items) + 1)
            self.ids[value] = key
            self.items[key] = value
        return self.ids.get(value)


def _code_values(tables):
    values = []
    for table in tables:
        for index, fmt in enumerate(table["formats"]):
            if fmt != "code":
                continue
            for row in table["rows"]:
                if index < len(row) and row[index] is not None and \
                        str(row[index]) not in values and len(values) < MAX_CODE_VALUES:
                    values.append(str(row[index]))
    return values


def _controls(result):
    controls = []
    for record in result.get("recipes") or []:
        if record.get("status") != "done":
            continue
        for check in record.get("checks") or []:
            controls.append({"kind": "method", "rule": str(check.get("rule") or ""),
                             "status": check.get("status"), "rows": check.get("rows")})
    for control in result.get("controls") or []:
        controls.append({"kind": "task", "rule": str(control.get("rule") or ""),
                         "status": control.get("status"), "rows": control.get("rows")})
    for control in result.get("controls_skipped") or []:
        rule = control.get("rule") if isinstance(control, dict) else control
        controls.append({"kind": "task", "rule": str(rule or ""), "status": "skipped",
                         "rows": None})
    return controls


def _methods(result):
    tested = {record.get("method"): record for record in result.get("recipes") or []
              if record.get("status") == "done"}
    methods, seen = [], set()
    for method in result.get("methods") or []:
        seen.add(method.get("id"))
        methods.append({"id": method.get("id"), "version": method.get("version"),
                        "title": str(method.get("title") or method.get("id") or ""),
                        "tested": method.get("id") in tested})
    for method_id, record in tested.items():
        if method_id not in seen:
            methods.append({"id": method_id, "version": record.get("version"),
                            "title": str(method_id), "tested": True})
    return methods


def _open_questions(result):
    found = []
    for question in result.get("questions") or []:
        if question.get("status") in ("open", "assumed"):
            found.append({"question": str(question.get("question") or ""),
                          "status": question.get("status"),
                          "answer": question.get("default")})
    return found


def _not_computed(result):
    return [{"title": str(step.get("title") or step.get("name") or ""),
             "status": step.get("status"), "error": step.get("error")}
            for step in result.get("steps") or [] if step.get("status") != "done"]


def _base(result, lang):
    plan = result.get("plan") or {}
    stop = result.get("error") or None
    tables = _tables(result)
    return {
        "version": VERSION, "lang": lang, "status": result.get("status"),
        "request": result.get("request"), "title": "", "summary": "", "sections": [],
        "tables": tables, "codes": {},
        "status_line": phrase("status_" + (result.get("status") if result.get("status") in
                                         (DONE, PARTIAL, FAILED, QUESTION) else FAILED), lang),
        "stopped": (stop or {}).get("message") if isinstance(stop, dict) else None,
        "parameters": [dict(row) for row in result.get("parameters") or []],
        "controls": _controls(result),
        "assumptions": [str(item) for item in plan.get("assumptions") or []],
        "not_covered": [str(item) for item in plan.get("not_covered") or []],
        "open_questions": _open_questions(result),
        "not_computed": _not_computed(result),
        "methods": _methods(result),
        "sources": result.get("sources") or {"tables": [], "documents": []},
        "trace": {"recipes": [{"method": record.get("method"), "version": record.get("version"),
                               "status": record.get("status"),
                               "steps": [dict(step) for step in record.get("steps") or []],
                               "checks": [dict(check) for check in record.get("checks") or []]}
                              for record in result.get("recipes") or []],
                  "steps": [dict(step) for step in result.get("steps") or []],
                  "controls": [dict(control) for control in result.get("controls") or []]},
        "editor": {"status": "none", "attempts": 0, "error": None},
        "number_check": {"numbers": 0, "grounded": 0, "first": None, "removed": []},
    }


def _translatables(report):
    items = _Items()
    refs = {"tables": [], "codes": {}, "controls": [], "assumptions": [], "not_covered": [],
            "questions": [], "methods": []}
    for table in report["tables"]:
        refs["tables"].append((items.add(table["name"]), [items.add(label)
                                                          for label in table["columns"]]))
    for value in _code_values(report["tables"]):
        key = items.add(value.replace("_", " "))
        if key:
            refs["codes"][value] = key
    refs["controls"] = [items.add(control["rule"]) for control in report["controls"]]
    refs["assumptions"] = [items.add(item) for item in report["assumptions"]]
    refs["not_covered"] = [items.add(item) for item in report["not_covered"]]
    refs["questions"] = [items.add(item["question"]) for item in report["open_questions"]]
    refs["methods"] = [items.add(method["title"]) for method in report["methods"]]
    return items, refs


def _digits(value):
    return sorted(re.findall(r"\d+", value))


def translation_ok(source, translated):
    """A translation is kept when it is a short single line with the source's numbers."""
    if not isinstance(translated, str):
        return False
    translated = translated.strip()
    return bool(translated) and "\n" not in translated and \
        len(translated) <= max(MAX_TRANSLATION, 2 * len(source)) and \
        _digits(source) == _digits(translated)


def _apply_translations(report, items, refs, translations):
    def pick(key, fallback):
        value = translations.get(key) if key else None
        if key and translation_ok(items.items[key], value):
            return value.strip()
        return fallback

    for table, (title, labels) in zip(report["tables"], refs["tables"]):
        table["name"] = pick(title, table["name"])
        table["columns"] = [pick(key, label) for key, label in zip(labels, table["columns"])]
    report["codes"] = {value: pick(key, value.replace("_", " "))
                       for value, key in refs["codes"].items()}
    for control, key in zip(report["controls"], refs["controls"]):
        control["rule"] = pick(key, control["rule"])
    report["assumptions"] = [pick(key, item) for key, item in
                             zip(refs["assumptions"], report["assumptions"])]
    report["not_covered"] = [pick(key, item) for key, item in
                             zip(refs["not_covered"], report["not_covered"])]
    for question, key in zip(report["open_questions"], refs["questions"]):
        question["question"] = pick(key, question["question"])
    for method, key in zip(report["methods"], refs["methods"]):
        method["title"] = pick(key, method["title"])


# -- the editor ------------------------------------------------------------------------

EDITOR_SYSTEM = """You are the editor of the report of a finished calculation. The calculation \
is done: the tables of the result are final, and the code inserts them into the report as \
they are. You write only the text around them, in LANGUAGE.

Rules:
- Never write a table and never copy rows. Never compute a figure of your own: no sums, \
differences, shares, averages or rankings that are not in the tables.
- Every number in your text must appear in the tables, the controls, the parameters or the \
request shown to you, written as shown there. When a figure you want is not shown, refer to \
the table by its title instead of writing a number.
- Say what the tables show, what the controls found, and what is assumed or still open. Do \
not invent causes, facts or recommendations the input does not support.
- In a section's "tables", list the ids of the tables the section discusses, each table at \
most once in the whole report. A table you do not place is added at the end.
- Plain text only: no markdown tables, no headings inside a text, paragraphs separated by a \
blank line, bullet lines starting with "- ".
TRANSLATE_RULE
Reply with one JSON object only:
{"title": "...", "summary": "two to four sentences", "sections": [{"heading": "...", \
"text": "...", "tables": ["t1"]}]TRANSLATE_SCHEMA}"""

TRANSLATE_RULE = ("- Translate every item under TRANSLATE into LANGUAGE under \"translations\", "
                  "keyed by its id: short and literal, a single line each, keeping every "
                  "number, unit, currency, code and name exactly as it is.")


def editor_system(lang):
    translate = lang != "en"
    return EDITOR_SYSTEM.replace("TRANSLATE_RULE\n", TRANSLATE_RULE + "\n" if translate else "") \
        .replace("TRANSLATE_SCHEMA", ', "translations": {"x1": "..."}' if translate else "") \
        .replace("LANGUAGE", LANG_NAMES[lang])


def editor_prompt(report, result, items):
    lang = report["lang"]
    lines = ["REQUEST:", str(report["request"] or ""), "",
             "STATUS: %s" % report["status"]]
    if report["stopped"]:
        lines.append("STOPPED: %s" % report["stopped"])
    if report["parameters"]:
        lines += ["", "PARAMETERS:"]
        for row in report["parameters"]:
            value = row.get("value") if row.get("value") is not None else row.get("value_text")
            shown = display(value, "auto", lang) if _is_number(value) else str(value)
            lines.append("- %s = %s%s (%s)" % (row.get("name"), shown,
                                              " " + row["unit"] if row.get("unit") else "",
                                              row.get("source")))
    if report["controls"]:
        lines += ["", "CONTROLS:"]
        for control in report["controls"]:
            lines.append("- %s (%s): %s" % (
                control["rule"], "method check" if control["kind"] == "method" else
                "task control", _control_state(control, "en")))
    for key, title in (("assumptions", "ASSUMPTIONS"), ("not_covered", "NOT COVERED")):
        if report[key]:
            lines += ["", title + ":"] + ["- %s" % item for item in report[key]]
    if report["open_questions"]:
        lines += ["", "OPEN QUESTIONS:"] + [
            "- %s%s" % (item["question"], " (assumed: %s)" % item["answer"]
                        if item["status"] == "assumed" else " (unanswered)")
            for item in report["open_questions"]]
    if report["not_computed"]:
        lines += ["", "NOT COMPUTED:"] + ["- %s: %s" % (item["title"], item["error"] or
                                                         item["status"])
                                          for item in report["not_computed"]]
    lines += ["", "TABLES (final; the code inserts them):"]
    for table in report["tables"]:
        if table["origin"] == "recipe":
            origin = "tested method %s v%s" % (table["method"], table["version"])
        elif table["origin"] == "recipe_view":
            origin = ("figures of tested method %s v%s, in an order chosen for this task"
                      % (table["method"], table["version"]))
        else:
            origin = "query written for this task"
        lines.append('%s "%s" (%s; %d rows)' % (table["id"], table["name"], origin,
                                                 len(table["rows"])))
        lines.append("  columns: " + " | ".join(table["columns"]))
        for row in table["rows"][:PROMPT_ROWS]:
            lines.append("  " + " | ".join(display(value, fmt, lang)
                                           for value, fmt in zip(row, table["formats"])))
        if len(table["rows"]) > PROMPT_ROWS:
            lines.append("  (%d more rows, not shown; all of them are in the report)"
                         % (len(table["rows"]) - PROMPT_ROWS))
    if not report["tables"]:
        lines.append("(none)")
    if lang != "en" and items.items:
        lines += ["", "TRANSLATE (into %s):" % LANG_NAMES[lang]]
        lines += ["%s: %s" % (key, value) for key, value in items.items.items()]
    return "\n".join(lines)


def _json_object(reply):
    if isinstance(reply, dict):
        reply = reply.get("content")
    reply = str(reply or "").strip()
    if reply.startswith("```"):
        reply = reply.strip("`").split("\n", 1)[-1]
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        raise ReportError("the reply is not a JSON object")
    try:
        data = json.loads(reply[start:end + 1])
    except ValueError as e:
        raise ReportError("the reply is not valid JSON (%s)" % e)
    if not isinstance(data, dict):
        raise ReportError("the reply is not a JSON object")
    return data


def _plain(value, limit):
    if not isinstance(value, str):
        return ""
    lines = [line.rstrip() for line in value.replace("\r\n", "\n").split("\n")
             if not line.lstrip().startswith("|")]
    lines = [re.sub(r"^#+\s*", "", line) for line in lines]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:limit]


def parse_editor(reply, table_ids):
    """The editor's title, summary, sections and translations, checked."""
    data = _json_object(reply)
    sections, placed = [], set()
    for item in data.get("sections") if isinstance(data.get("sections"), list) else []:
        if not isinstance(item, dict) or len(sections) >= MAX_SECTIONS:
            continue
        tables = []
        for key in item.get("tables") if isinstance(item.get("tables"), list) else []:
            if isinstance(key, str) and key in table_ids and key not in placed:
                placed.add(key)
                tables.append(key)
        section = {"heading": _plain(item.get("heading"), MAX_HEADING).replace("\n", " "),
                   "text": _plain(item.get("text"), MAX_SECTION), "tables": tables}
        if section["heading"] or section["text"] or tables:
            sections.append(section)
    found = {"title": _plain(data.get("title"), MAX_TITLE).replace("\n", " "),
             "summary": _plain(data.get("summary"), MAX_SUMMARY), "sections": sections,
             "translations": data.get("translations")
             if isinstance(data.get("translations"), dict) else {}}
    if not (found["summary"] or any(section["text"] for section in sections)):
        raise ReportError("the reply has no summary and no section text")
    return found


def _texts(found):
    """(where, text) of every text of the editor's the number check reads."""
    out = [("title", found["title"]), ("summary", found["summary"])]
    for index, section in enumerate(found["sections"]):
        out += [("heading:%d" % index, section["heading"]), ("text:%d" % index, section["text"])]
    return out


def _check(found, grounding):
    total, bad = 0, {}
    for where, value in _texts(found):
        total += len(numbers_in(value))
        spans = ungrounded(value, grounding)
        if spans:
            bad[where] = spans
    return total, bad


def _call(model, system, user, history=None):
    reply = model(system, user, history=history, num_predict=EDITOR_NUM_PREDICT,
                  timeout=EDITOR_TIMEOUT)
    return reply.get("content") if isinstance(reply, dict) else reply


def _edit(report, result, model, grounding, items):
    editor = report["editor"]
    system = editor_system(report["lang"])
    user = editor_prompt(report, result, items)
    ids = {table["id"] for table in report["tables"]}
    found, prompt, history, translations = None, user, None, {}
    for attempt in range(1, EDITOR_ATTEMPTS + 1):
        editor["attempts"] = attempt
        try:
            reply = _call(model, system, prompt, history)
        except Exception as e:  # noqa: BLE001 -- a report is written without its editor
            editor["error"] = str(e)[:300]
            break
        history = [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        try:
            candidate = parse_editor(reply, ids)
        except ReportError as e:
            editor["error"] = str(e)
            prompt = "Your reply could not be used: %s. Reply with the whole JSON object." % e
            continue
        editor["error"] = None
        translations.update(candidate["translations"])
        found = candidate
        total, bad = _check(found, grounding)
        if report["number_check"]["first"] is None:
            report["number_check"]["first"] = {
                "numbers": total, "grounded": total - sum(len(v) for v in bad.values())}
        if not bad:
            break
        written = []
        for spans in bad.values():
            written += [value for _, _, value in spans if value not in written]
        prompt = ("These numbers in your text are not in the tables, the controls, the "
                  "parameters or the request: %s. Rewrite the text without them; refer to the "
                  "tables instead. Reply with the whole JSON object again."
                  % ", ".join(written[:30]))
    return found, translations


def describe(result, model=None, lang=None, store=None, texts=()):
    """The report description of an office agent result (see the module doc).
    `store` (the task's tablestore) and `texts` ([(path, text)] of the documents) widen
    the number check to the sources."""
    lang = report_lang(lang or result.get("lang"))
    report = _base(result, lang)
    items, refs = _translatables(report)
    found, translations = None, {}
    if model is not None and result.get("status") != QUESTION:
        grounding = grounding_of(result, store, texts)
        found, translations = _edit(report, result, model, grounding, items)
        if found is not None:
            total, bad = _check(found, grounding)
            check = report["number_check"]
            check.update(numbers=total, grounded=total - sum(len(v) for v in bad.values()))
            for where, spans in bad.items():
                kind, _, index = where.partition(":")
                if kind in ("title", "summary"):
                    found[kind], removed = remove_sentences(found[kind], spans)
                else:
                    section = found["sections"][int(index)]
                    field = "heading" if kind == "heading" else "text"
                    section[field], removed = remove_sentences(section[field], spans)
                check["removed"] += removed
    report["editor"]["status"] = "written" if found is not None else \
        ("failed" if model is not None and result.get("status") != QUESTION else "none")
    _apply_translations(report, items, refs, translations)
    if found is not None:
        report["title"] = found["title"]
        report["summary"] = found["summary"]
        report["sections"] = [section for section in found["sections"]
                              if section["heading"] or section["text"] or section["tables"]]
    if not report["title"]:
        report["title"] = phrase("task_result", lang)
    placed = {key for section in report["sections"] for key in section["tables"]}
    rest = [table["id"] for table in report["tables"] if table["id"] not in placed]
    if rest:
        report["sections"].append({"heading": phrase("tables", lang), "text": "",
                                   "tables": rest})
    return report


# -- rendering -------------------------------------------------------------------------

def _control_state(control, lang):
    status = control.get("status")
    if status == "passed":
        return phrase("passed", lang)
    if status == "failed":
        return phrase("failed", lang, n=control.get("rows") or 0)
    if status == "skipped":
        return phrase("skipped", lang)
    return phrase("not_checked", lang)


def _param_value(row, lang):
    value = row.get("value")
    if _is_number(value):
        return display(value, "auto", lang)
    return str(row.get("value_text") or "")


def _origin_note(table, lang, rows):
    if table["origin"] in ("recipe", "recipe_view"):
        return phrase("origin_" + table["origin"].replace("recipe_", ""), lang,
                      method=table["method"], version=table["version"], rows=rows)
    return phrase("origin_plan", lang, rows=rows)


def _column_chunks(table):
    """Column index lists of the DOCX parts of a table: all of it when narrow enough,
    else parts of DOCX_MAX_COLUMNS with the leading key columns repeated."""
    count = len(table["columns"])
    if count <= DOCX_MAX_COLUMNS:
        return [list(range(count))]
    keys = []
    for index, fmt in enumerate(table["formats"][:DOCX_KEY_COLUMNS]):
        if fmt in ("text", "code", "date") or (fmt == "auto" and not any(
                _is_number(row[index]) for row in table["rows"] if index < len(row))):
            keys.append(index)
        else:
            break
    rest = [index for index in range(len(keys), count)]
    size = max(1, DOCX_MAX_COLUMNS - len(keys))
    return [keys + rest[at:at + size] for at in range(0, len(rest), size)]


def _bold(value, keep_next=True):
    return ('<w:p><w:pPr>%s<w:spacing w:before="160" w:after="60"/></w:pPr><w:r><w:rPr><w:b/>'
            '</w:rPr><w:t xml:space="preserve">%s</w:t></w:r></w:p>') % (
        "<w:keepNext/>" if keep_next else "", _escape(value))


def _note(value):
    return ('<w:p><w:pPr><w:spacing w:before="60" w:after="160"/></w:pPr><w:r><w:rPr><w:i/>'
            '<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr><w:t xml:space="preserve">%s</w:t>'
            '</w:r></w:p>') % _escape(value)


def _escape(value):
    return escape(xlsx.clean_text(value or ""))


def _docx_table(table, report):
    lang = report["lang"]
    rows = table["rows"][:DOCX_MAX_ROWS]
    shown = [[display(value, fmt, lang, report["codes"])
              for value, fmt in zip(row, table["formats"])] for row in rows]
    align = ["right" if fmt.startswith(("number:", "percent:")) or
             (fmt == "auto" and any(_is_number(row[i]) for row in rows if i < len(row)))
             else None for i, fmt in enumerate(table["formats"])]
    parts = []
    for part, columns in enumerate(_column_chunks(table)):
        title = table["name"] if not part else phrase("continued", lang, title=table["name"])
        parts.append(_bold(title))
        parts.append(docgen.docx_table([table["columns"][i] for i in columns],
                                       [[row[i] if i < len(row) else "" for i in columns]
                                        for row in shown],
                                       [align[i] for i in columns],
                                       docgen.table_font_size(len(columns))))
    note = _origin_note(table, lang, phrase("rows", lang, n=len(table["rows"])))
    if len(table["rows"]) > DOCX_MAX_ROWS:
        note += " " + phrase("rows_cut", lang, shown=DOCX_MAX_ROWS, n=len(table["rows"]))
    parts.append(_note(note))
    return "".join(parts)


def _paragraphs(value, styles):
    return "".join(docgen.docx_paragraph(kind, line, styles)
                   for kind, line in docgen.parse_blocks(value))


def _bullets(items, styles):
    return "".join(docgen.docx_paragraph("", "- " + item, styles) for item in items if item)


def _source_lines(report):
    lang = report["lang"]
    lines = []
    for entry in (report["sources"] or {}).get("tables") or []:
        where = ", ".join(str(part) for part in (entry.get("path"), entry.get("sheet")) if part)
        lines.append("%s: %s" % (where or phrase("table", lang, table=entry.get("table")),
                                 phrase("rows", lang, n=entry.get("rows") or 0)))
    for path in (report["sources"] or {}).get("documents") or []:
        lines.append("%s (%s)" % (path, phrase("document", lang)))
    return lines


def render_docx(report, frame=None):
    """The report as a .docx (bytes); `frame` a templates.DocxFrame or None."""
    lang = report["lang"]
    styles = frame.styles if frame is not None else None
    tables = {table["id"]: table for table in report["tables"]}
    body = [docgen.docx_paragraph("h1", report["title"], styles),
            docgen.docx_paragraph("", report["status_line"], styles)]
    if report["stopped"]:
        body.append(docgen.docx_paragraph("", phrase("stopped", lang, message=report["stopped"]),
                                          styles))
    if report["summary"]:
        body.append(_paragraphs(report["summary"], styles))
    for section in report["sections"]:
        if section["heading"]:
            body.append(docgen.docx_paragraph("h2", section["heading"], styles))
        if section["text"]:
            body.append(_paragraphs(section["text"], styles))
        for key in section["tables"]:
            if key in tables:
                body.append(_docx_table(tables[key], report))
    if report["parameters"]:
        body.append(docgen.docx_paragraph("h2", phrase("parameters", lang), styles))
        body.append(docgen.docx_table(
            [phrase(key, lang) for key in ("name", "value", "unit", "source")],
            [[row.get("name"), _param_value(row, lang), row.get("unit") or "",
              PARAM_SOURCES.get(row.get("source"), (row.get("source") or "",) * 4)[
                  LANGS.index(lang)]] for row in report["parameters"]],
            [None, "right", None, None]) + "<w:p/>")
    if report["controls"]:
        body.append(docgen.docx_paragraph("h2", phrase("controls", lang), styles))
        body.append(docgen.docx_table(
            [phrase(key, lang) for key in ("control", "kind", "result")],
            [[control["rule"], phrase("method_check" if control["kind"] == "method" else
                                    "task_control", lang), _control_state(control, lang)]
             for control in report["controls"]], [None, None, None]) + "<w:p/>")
    blocks = (("assumptions", report["assumptions"]),
              ("open_questions", [phrase("assumed", lang, question=item["question"],
                                       answer=item["answer"]) if item["status"] == "assumed"
                                  else item["question"] for item in report["open_questions"]]),
              ("not_covered", report["not_covered"]),
              ("not_computed", ["%s: %s" % (item["title"], item["error"] or item["status"])
                                for item in report["not_computed"]]),
              ("methods", [phrase("method_tested" if method["tested"] else "method_guide", lang,
                                title=method["title"], version=method["version"])
                           for method in report["methods"]]),
              ("sources", _source_lines(report)))
    for key, items in blocks:
        if items:
            body.append(docgen.docx_paragraph("h2", phrase(key, lang), styles))
            body.append(_bullets(items, styles))
    body.append(_note(phrase("trace_note", lang)))
    return docgen.docx_package("".join(body), report["title"], frame)


def _xlsx_cell(value, fmt, report):
    if fmt in ("flag", "code") or isinstance(value, bool):
        return display(value, fmt, report["lang"], report["codes"])
    return value


def render_xlsx(report, now=None):
    """The report as an .xlsx (bytes): one sheet per table, then the trace."""
    lang = report["lang"]
    sheets = []
    for table in report["tables"]:
        sheets.append({"name": table["name"],
                       "formats": [excel_format(fmt) for fmt in table["formats"]],
                       "rows": [list(table["columns"])] + [
                           [_xlsx_cell(value, fmt, report)
                            for value, fmt in zip(row, table["formats"])]
                           for row in table["rows"]]})
    trace = [[phrase(key, lang) for key in ("kind", "name", "description", "row_count", "status",
                                          "query")]]
    for record in report["trace"]["recipes"]:
        for step in record["steps"]:
            trace.append([phrase("method_step", lang), step.get("name"),
                          step.get("meaning") or "", step.get("rows"),
                          step.get("error") or record.get("status"), step.get("sql")])
        for check in record["checks"]:
            trace.append([phrase("method_check", lang), check.get("name"), check.get("rule"),
                          check.get("rows"), check.get("status"), None])
    for step in report["trace"]["steps"]:
        trace.append([phrase("task_step", lang), step.get("name"),
                      step.get("title") or step.get("task") or "", step.get("rows"),
                      step.get("error") or step.get("status"), step.get("sql")])
    for control in report["trace"]["controls"]:
        trace.append([phrase("task_control", lang), control.get("name"), control.get("rule"),
                      control.get("rows"), control.get("error") or control.get("status"),
                      control.get("sql")])
    sheets.append({"name": phrase("trace", lang), "rows": trace,
                   "widths": [16, 28, 50, 8, 16, 100]})
    return xlsx.workbook(sheets, title=report["title"], now=now)
