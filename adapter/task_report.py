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
removed, and the report records it (number_check). The same one call also asks
for the translations when the reply left out most of them.

The tables of a tested calculation take their titles and column labels in
Hungarian, Danish and German from the method's output spec (office_recipes),
never from the editor; the editor translates only the rest.

The fixed blocks (parameters, controls, assumptions, open questions, methods,
sources) are written by the code in English, Hungarian, Danish or German.

render_docx() writes a short management report (A7b): the title, the summary,
the editor's sections with their tables, the notes, then an appendix with the
method and the sources; page header, footer and page numbers (report_layout).
The main part is business text in the report's language (R-M4): where a table
comes from (a method or a calculation of the task's own, never worded as tested
or untested), why the task stopped and the steps not computed are in the appendix,
in the report's words; the engine's messages, step names and queries are on the
workbook's trace sheet only. The engine's snake_case names left in the editor's
text, the controls and the notes are replaced by their titles and labels
(plain_names()), the editor's table ids ("(t1)") by the tables' titles. A plan
table's column that keeps a source column's name shows the file's header
(tablestore column_labels), never translated, unless the file writes it as an
identifier (unit_price): that is translated like an alias. A parameter shows a
label, a share as a percentage, no type word as its unit; an unverified one gets a
worded assumption. A percent column holding percentage points (8 for 8%) is shown
as it is (points:N), never multiplied by 100 again.
Where a table goes is decided by a general rule (placements()): a detail table
of a method (role "detail") and a tested table shown through a ranking of its
own are in the workbook only; a table of more than WORD_ROWS rows is shown as an
extract of EXTRACT_ROWS of its rows (the method's extract order, else the first
rows); a column without a value is left out of the DOCX; a table wider than
DOCX_MAX_COLUMNS shows the method's brief columns, or else gets a landscape page,
as does a table whose numbers would not fit across an upright page unbroken; past
LANDSCAPE_MAX_COLUMNS the columns with one value in every row go first, then
middle ones, so the first and the last columns stay. The
figures are always the stored rows' own.
render_xlsx() writes an overview sheet, one sheet per table (every row and column,
number formats, a frozen and filtered header) and a trace sheet with the stop,
the tables' origin and every query.

The model is a callable `model(system, user, history=None, num_predict=None,
timeout=None)` returning the reply text (or {"content", "tokens"}); without
one the editor is skipped and the report has no text of the model's.

Stdlib only.
"""
import bisect
import json
import re
import sys
import time
from decimal import ROUND_HALF_UP, Decimal

from xml.sax.saxutils import escape

import docgen
import pptx_master
import report_layout
import templates
import xlsx

VERSION = 1
LANGS = ("en", "hu", "da", "de")
LANG_NAMES = {"en": "English", "hu": "Hungarian", "da": "Danish", "de": "German"}
EDITOR_ATTEMPTS = 2         # the first reply and one correction
MAX_MISSING_SHOWN = 40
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
WORD_ROWS = 20              # a longer table is shown in the DOCX as an extract
EXTRACT_ROWS = 10
DOCX_MAX_COLUMNS = 9        # a wider table shows its brief columns, else turns landscape
LANDSCAPE_MAX_COLUMNS = 16  # more columns are in the XLSX only, and the DOCX says so
AUTO_DECIMALS = 4
SOURCE_CELLS = 200000       # the pack's cells read for the number check
FULL, EXTRACT, WORKBOOK, EMPTY = "full", "extract", "workbook", "empty"
ROLE_DETAIL = "detail"

DONE, PARTIAL, FAILED, QUESTION = "done", "partial", "failed", "question"
STOP_CODES = ("model_error", "cancelled", "model_call_limit", "time_limit", "data_missing",
              "plan_invalid", "check_failed", "incomplete", "unverified", "no_text")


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
    "stop_reason": ("Why the task stopped", "A leállás oka", "Hvorfor opgaven stoppede",
                    "Warum die Aufgabe angehalten wurde"),
    "stop_model_error": ("The language model could not be reached.",
                         "A nyelvi modell nem volt elérhető.",
                         "Sprogmodellen kunne ikke nås.",
                         "Das Sprachmodell war nicht erreichbar."),
    "stop_cancelled": ("The task was cancelled.", "A feladatot megszakították.",
                       "Opgaven blev annulleret.", "Die Aufgabe wurde abgebrochen."),
    "stop_model_call_limit": ("The task reached its limit of model calls.",
                              "A feladat elérte a modellhívások korlátját.",
                              "Opgaven nåede sin grænse for modelkald.",
                              "Die Aufgabe hat die Grenze der Modellaufrufe erreicht."),
    "stop_time_limit": ("The task reached its time limit.", "A feladat elérte az időkorlátot.",
                        "Opgaven nåede sin tidsgrænse.",
                        "Die Aufgabe hat ihr Zeitlimit erreicht."),
    "stop_data_missing": ("The selected files lack data the calculation needs (see the open "
                          "questions), and nothing could be computed without it.",
                          "A kiválasztott fájlokból hiányoznak a számításhoz szükséges adatok "
                          "(lásd a nyitott kérdéseket), és nélkülük semmi nem volt "
                          "kiszámolható.",
                          "De valgte filer mangler data, som beregningen kræver (se de åbne "
                          "spørgsmål), og intet kunne beregnes uden dem.",
                          "In den ausgewählten Dateien fehlen Daten, die die Berechnung "
                          "braucht (siehe die offenen Fragen), und ohne sie ließ sich nichts "
                          "berechnen."),
    "stop_data_missing_partial": (
        "The selected files lack data the calculation needs (see the open questions): what "
        "could be computed without it is shown, what needs it is left empty.",
        "A kiválasztott fájlokból hiányoznak a számításhoz szükséges adatok (lásd a nyitott "
        "kérdéseket): ami nélkülük kiszámolható volt, az eredményben van, ami rájuk épül, "
        "üresen maradt.",
        "De valgte filer mangler data, som beregningen kræver (se de åbne spørgsmål): det, "
        "der kunne beregnes uden dem, vises, og det, der kræver dem, er efterladt tomt.",
        "In den ausgewählten Dateien fehlen Daten, die die Berechnung braucht (siehe die "
        "offenen Fragen): Was ohne sie berechnet werden konnte, wird gezeigt, was sie braucht, "
        "bleibt leer."),
    "stop_plan_invalid": ("No usable calculation plan could be made.",
                          "Nem készült használható számítási terv.",
                          "Der kunne ikke laves en brugbar beregningsplan.",
                          "Es konnte kein brauchbarer Berechnungsplan erstellt werden."),
    "stop_check_failed": ("The controls found errors that could not be corrected.",
                          "A kontrollok olyan hibát találtak, amelyet nem sikerült javítani.",
                          "Kontrollerne fandt fejl, der ikke kunne rettes.",
                          "Die Kontrollen fanden Fehler, die nicht behoben werden konnten."),
    "stop_incomplete": ("The result does not hold everything the request asks for (see the "
                        "controls).",
                        "Az eredmény nem tartalmaz meg mindent, amit a kérés kér (lásd a "
                        "kontrollokat).",
                        "Resultatet indeholder ikke alt, hvad anmodningen beder om (se "
                        "kontrollerne).",
                        "Das Ergebnis enthält nicht alles, was die Anfrage verlangt (siehe die "
                        "Kontrollen)."),
    "stop_unverified": ("Not every control of the task could check the result, so it is not "
                        "fully verified (see the controls).",
                        "A feladat kontrolljai közül nem mindegyik tudta ellenőrizni az "
                        "eredményt, ezért az nincs teljesen ellenőrizve (lásd a kontrollokat).",
                        "Ikke alle opgavens kontroller kunne kontrollere resultatet, så det er "
                        "ikke fuldt kontrolleret (se kontrollerne).",
                        "Nicht alle Kontrollen der Aufgabe konnten das Ergebnis prüfen, daher ist "
                        "es nicht vollständig geprüft (siehe die Kontrollen)."),
    "stop_other": ("The task stopped before it finished.",
                   "A feladat leállt, mielőtt elkészült.",
                   "Opgaven stoppede, før den blev færdig.",
                   "Die Aufgabe wurde vor dem Abschluss angehalten."),
    "stop_no_text": ("The requested presentation or document could not be written from the "
                     "selected files: they hold no readable text, or the language model gave "
                     "no usable text.",
                     "A kért prezentációt vagy dokumentumot nem sikerült a kiválasztott "
                     "fájlokból megírni: nincs bennük olvasható szöveg, vagy a nyelvi modell "
                     "nem adott használható szöveget.",
                     "Den ønskede præsentation eller det ønskede dokument kunne ikke skrives "
                     "ud fra de valgte filer: de indeholder ingen læsbar tekst, eller "
                     "sprogmodellen gav ingen brugbar tekst.",
                     "Die gewünschte Präsentation oder das gewünschte Dokument konnte aus den "
                     "ausgewählten Dateien nicht geschrieben werden: Sie enthalten keinen "
                     "lesbaren Text, oder das Sprachmodell lieferte keinen brauchbaren Text."),
    "status_prose": ("Written from the text of the selected files; nothing was calculated.",
                     "A kiválasztott fájlok szövegéből készült; számítás nem történt.",
                     "Skrevet ud fra teksten i de valgte filer; intet blev beregnet.",
                     "Aus dem Text der ausgewählten Dateien geschrieben; es wurde nichts "
                     "berechnet."),
    "stop_steps_failed": ("No step of the calculation could be computed: the engine refused "
                          "their queries to the last attempt (see the steps not computed).",
                          "A számítás egyetlen lépése sem készült el: a motor a lekérdezéseiket "
                          "az utolsó próbálkozásig elutasította (lásd: Nem készült el).",
                          "Intet trin i beregningen kunne beregnes: motoren afviste deres "
                          "forespørgsler til sidste forsøg (se Ikke beregnet).",
                          "Kein Schritt der Berechnung konnte berechnet werden: die Engine hat "
                          "ihre Abfragen bis zum letzten Versuch abgelehnt (siehe Nicht "
                          "berechnet)."),
    "step_failed": ("not computed", "nem készült el", "ikke beregnet", "nicht berechnet"),
    "step_skipped": ("skipped", "kihagyva", "sprunget over", "übersprungen"),
    "internal_steps": ("{n} further working steps", "további {n} munkalépés",
                       "{n} yderligere arbejdstrin", "{n} weitere Arbeitsschritte"),
    "origins": ("Origin of the tables", "A táblák eredete", "Tabellernes oprindelse",
                "Herkunft der Tabellen"),
    "stop": ("stop", "leállás", "stop", "Abbruch"),
    "result_table": ("result table", "eredménytábla", "resultattabel", "Ergebnistabelle"),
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
    "method_tested": ("{title}: the figures follow this method",
                      "{title}: a számok e módszer szerint készültek",
                      "{title}: tallene følger denne metode",
                      "{title}: die Zahlen folgen dieser Methode"),
    "method_guide": ("{title}: followed as a guide",
                     "{title}: útmutatóként követve",
                     "{title}: fulgt som vejledning",
                     "{title}: als Leitfaden befolgt"),
    "origin_recipe": ("Computed with the method {method}; {rows}.",
                      "A(z) {method} módszerrel számolva; {rows}.",
                      "Beregnet med metoden {method}; {rows}.",
                      "Mit der Methode {method} berechnet; {rows}."),
    "origin_plan": ("Computed for this task; {rows}.",
                    "A feladathoz összeállított számítás; {rows}.",
                    "Beregnet til denne opgave; {rows}.",
                    "Für diese Aufgabe berechnet; {rows}."),
    "origin_working": ("A working step of this task: the requested tables could not be "
                       "computed, this is what was; {rows}.",
                       "A feladat egy munkalépése: a kért táblák nem készültek el, ez az, ami "
                       "kiszámolódott; {rows}.",
                       "Et arbejdstrin i denne opgave: de ønskede tabeller kunne ikke "
                       "beregnes, dette er det, der blev beregnet; {rows}.",
                       "Ein Arbeitsschritt dieser Aufgabe: die angefragten Tabellen konnten "
                       "nicht berechnet werden, dies ist, was berechnet wurde; {rows}."),
    "origin_view": ("The figures of the method {method}, in the order chosen for this task; "
                    "{rows}.",
                    "A(z) {method} módszer számai, a feladathoz választott sorrendben; {rows}.",
                    "Tallene fra metoden {method}, i den rækkefølge, der er valgt til denne "
                    "opgave; {rows}.",
                    "Die Zahlen der Methode {method}, in der für diese Aufgabe gewählten "
                    "Reihenfolge; {rows}."),
    "unverified_param": ("{name}: the request and the documents do not state this value; it "
                         "is assumed.",
                         "{name}: ezt az értéket sem a kérés, sem a dokumentumok nem "
                         "tartalmazzák, feltételezett érték.",
                         "{name}: anmodningen og dokumenterne angiver ikke denne værdi; den er "
                         "antaget.",
                         "{name}: Anfrage und Dokumente nennen diesen Wert nicht; er ist "
                         "angenommen."),
    "rows": ("{n} rows", "{n} sor", "{n} rækker", "{n} Zeilen"),
    "row_count": ("Rows", "Sorok", "Rækker", "Zeilen"),
    "summary": ("Summary", "Összefoglaló", "Resumé", "Zusammenfassung"),
    "notes": ("Notes", "Megjegyzések", "Bemærkninger", "Anmerkungen"),
    "appendix": ("Method and sources", "Módszer és források", "Metode og kilder",
                 "Methode und Quellen"),
    "details": ("Details in the workbook", "Részletek a munkafüzetben",
                "Detaljer i projektmappen", "Details in der Arbeitsmappe"),
    "details_intro": ("These tables are in the result's XLSX workbook only (save the result "
                      "as Excel):",
                      "Ezek a táblák csak az eredmény XLSX-munkafüzetében vannak (mentés Excel "
                      "formátumban):",
                      "Disse tabeller findes kun i resultatets XLSX-projektmappe (gem "
                      "resultatet som Excel):",
                      "Diese Tabellen stehen nur in der XLSX-Arbeitsmappe des Ergebnisses "
                      "(Ergebnis als Excel speichern):"),
    "detail_line": ("{title}: {rows}, sheet \u201c{sheet}\u201d",
                    "{title}: {rows}, munkalap: \u201e{sheet}\u201d",
                    "{title}: {rows}, ark \u00bb{sheet}\u00ab",
                    "{title}: {rows}, Blatt \u201e{sheet}\u201c"),
    "in_workbook": ("The full table \u201c{title}\u201d ({rows}) is on the sheet "
                    "\u201c{sheet}\u201d of the workbook.",
                    "A teljes \u201e{title}\u201d tábla ({rows}) a munkafüzet \u201e{sheet}\u201d "
                    "lapján van.",
                    "Hele tabellen \u00bb{title}\u00ab ({rows}) står på arket \u00bb{sheet}\u00ab "
                    "i projektmappen.",
                    "Die vollständige Tabelle \u201e{title}\u201c ({rows}) steht im Blatt "
                    "\u201e{sheet}\u201c der Arbeitsmappe."),
    "extract_high": ("Extract: the {shown} rows with the highest \u201c{column}\u201d "
                     "(of {n} rows).",
                     "Kivonat: a \u201e{column}\u201d szerinti legnagyobb {shown} sor "
                     "({n} sorból).",
                     "Uddrag: de {shown} rækker med den højeste \u00bb{column}\u00ab "
                     "(af {n} rækker).",
                     "Auszug: die {shown} Zeilen mit dem höchsten Wert \u201e{column}\u201c "
                     "(von {n} Zeilen)."),
    "extract_high_abs": ("Extract: the {shown} rows with the highest absolute "
                         "\u201c{column}\u201d (of {n} rows).",
                         "Kivonat: a \u201e{column}\u201d abszolút értéke szerinti legnagyobb "
                         "{shown} sor ({n} sorból).",
                         "Uddrag: de {shown} rækker med den højeste absolutte værdi af "
                         "\u00bb{column}\u00ab (af {n} rækker).",
                         "Auszug: die {shown} Zeilen mit dem höchsten Betrag von "
                         "\u201e{column}\u201c (von {n} Zeilen)."),
    "extract_low": ("Extract: the {shown} rows with the lowest \u201c{column}\u201d "
                    "(of {n} rows).",
                    "Kivonat: a \u201e{column}\u201d szerinti legkisebb {shown} sor "
                    "({n} sorból).",
                    "Uddrag: de {shown} rækker med den laveste \u00bb{column}\u00ab "
                    "(af {n} rækker).",
                    "Auszug: die {shown} Zeilen mit dem niedrigsten Wert \u201e{column}\u201c "
                    "(von {n} Zeilen)."),
    "extract_low_abs": ("Extract: the {shown} rows with the lowest absolute "
                        "\u201c{column}\u201d (of {n} rows).",
                        "Kivonat: a \u201e{column}\u201d abszolút értéke szerinti legkisebb "
                        "{shown} sor ({n} sorból).",
                        "Uddrag: de {shown} rækker med den laveste absolutte værdi af "
                        "\u00bb{column}\u00ab (af {n} rækker).",
                        "Auszug: die {shown} Zeilen mit dem niedrigsten Betrag von "
                        "\u201e{column}\u201c (von {n} Zeilen)."),
    "extract_first": ("Extract: the first {shown} rows (of {n} rows).",
                      "Kivonat: az első {shown} sor ({n} sorból).",
                      "Uddrag: de første {shown} rækker (af {n} rækker).",
                      "Auszug: die ersten {shown} Zeilen (von {n} Zeilen)."),
    "every_row": ("Every row is on the sheet \u201c{sheet}\u201d of the workbook.",
                  "Minden sor a munkafüzet \u201e{sheet}\u201d lapján van.",
                  "Alle rækker står på arket \u00bb{sheet}\u00ab i projektmappen.",
                  "Alle Zeilen stehen im Blatt \u201e{sheet}\u201c der Arbeitsmappe."),
    "columns_cut": ("{shown} of {n} columns are shown; every column is on the sheet "
                    "\u201c{sheet}\u201d of the workbook.",
                    "{n} oszlopból {shown} látható; minden oszlop a munkafüzet "
                    "\u201e{sheet}\u201d lapján van.",
                    "{shown} af {n} kolonner vises; alle kolonner står på arket "
                    "\u00bb{sheet}\u00ab i projektmappen.",
                    "{shown} von {n} Spalten werden gezeigt; alle Spalten stehen im Blatt "
                    "\u201e{sheet}\u201c der Arbeitsmappe."),
    "no_rows": ("The table has no rows.", "A táblának nincs sora.", "Tabellen har ingen rækker.",
                "Die Tabelle hat keine Zeilen."),
    "source_row": ("Source row", "Forrássor", "Kilderække", "Quellzeile"),
    "page": ("Page {page} of {pages}", "Oldal {page} / {pages}", "Side {page} af {pages}",
             "Seite {page} von {pages}"),
    "overview": ("Overview", "Áttekintés", "Oversigt", "Übersicht"),
    "request": ("Request", "Kérés", "Anmodning", "Anfrage"),
    "created": ("Created", "Készült", "Oprettet", "Erstellt"),
    "sheet": ("Sheet", "Munkalap", "Ark", "Blatt"),
    "in_document": ("In the document", "A dokumentumban", "I dokumentet", "Im Dokument"),
    "shown_full": ("whole", "teljes", "hele", "vollständig"),
    "shown_extract": ("extract", "kivonat", "uddrag", "Auszug"),
    "shown_workbook": ("workbook only", "csak a munkafüzetben", "kun i projektmappen",
                       "nur in der Arbeitsmappe"),
    "shown_empty": ("no rows", "nincs sora", "ingen rækker", "keine Zeilen"),
    "kind_recipe": ("method", "módszer", "metode", "Methode"),
    "kind_view": ("method, own order", "módszer, saját sorrend", "metode, egen rækkefølge",
                  "Methode, eigene Reihenfolge"),
    "kind_plan": ("computed for this task", "a feladathoz összeállított számítás",
                  "beregnet til denne opgave", "für diese Aufgabe berechnet"),
    "kind_working": ("working step of this task", "a feladat munkalépése",
                     "arbejdstrin i denne opgave", "Arbeitsschritt dieser Aufgabe"),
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
    "failed_plain": ("not met", "nem teljesült", "ikke opfyldt", "nicht erfüllt"),
    "not_checked": ("not checked", "nem ellenőrzött", "ikke kontrolleret", "nicht geprüft"),
    "vacuous": ("not checked: its query tested no row of the result",
                "nem ellenőrzött: a lekérdezése az eredmény egyetlen sorát sem vizsgálta",
                "ikke kontrolleret: forespørgslen testede ingen række i resultatet",
                "nicht geprüft: ihre Abfrage hat keine Zeile des Ergebnisses geprüft"),
    "skipped": ("skipped: the method's own checks cover it",
                "kihagyva: a módszer saját ellenőrzései lefedik",
                "sprunget over: metodens egne kontroller dækker den",
                "übersprungen: die Prüfungen der Methode decken sie ab"),
    "assumed": ("{question} Assumed answer: {answer}", "{question} Feltételezett válasz: "
                "{answer}", "{question} Antaget svar: {answer}",
                "{question} Angenommene Antwort: {answer}"),
    "missing_input": ("{question} No source, left open.",
                      "{question} Nincs forrás, nyitva maradt.",
                      "{question} Ingen kilde, efterladt åben.",
                      "{question} Keine Quelle, offen gelassen."),
    "question_limit": (
        "The task's questions were answered {n} times, so it no longer stopped to ask: what "
        "was still open was computed with the assumed answer (see the open questions).",
        "A feladat kérdéseire {n} alkalommal érkezett válasz, ezért már nem állt meg újabb "
        "kérdéssel: ami még nyitott maradt, azt a feltételezett válasszal számolta (lásd a "
        "nyitott kérdéseket).",
        "Opgavens spørgsmål blev besvaret {n} gange, så den stoppede ikke for at spørge igen: "
        "det, der stadig var åbent, blev beregnet med det antagne svar (se de åbne spørgsmål).",
        "Die Fragen der Aufgabe wurden {n}-mal beantwortet, daher hielt sie nicht erneut für "
        "eine Frage an: Was noch offen war, wurde mit der angenommenen Antwort berechnet "
        "(siehe die offenen Fragen)."),
    "trace": ("Trace", "Nyomvonal", "Sporing", "Protokoll"),
    "control_file_total": (
        "{where}: the data rows add up to the file's own total row",
        "{where}: az adatsorok összege megegyezik a fájl saját végösszegsorával",
        "{where}: datarækkerne summerer til filens egen totalrække",
        "{where}: die Datenzeilen ergeben die eigene Summenzeile der Datei"),
    # R-K6: the engine's checks of what the result holds
    "control_period": (
        "The selected files hold data of the period the request names ({period}; their "
        "dates: {found})",
        "A kiválasztott fájlokban van adat a kérésben megnevezett időszakra ({period}; a "
        "fájlok dátumai: {found})",
        "De valgte filer har data for den periode, anmodningen nævner ({period}; deres "
        "datoer: {found})",
        "Die ausgewählten Dateien enthalten Daten zum Zeitraum der Anfrage ({period}; ihre "
        "Daten: {found})"),
    "control_empty_column": (
        "{table}: the column \u201c{column}\u201d is filled in every row",
        "{table}: a(z) \u201e{column}\u201d oszlop minden sorban ki van töltve",
        "{table}: kolonnen \u00bb{column}\u00ab er udfyldt i alle rækker",
        "{table}: die Spalte \u201e{column}\u201c ist in jeder Zeile ausgefüllt"),
    "control_fan_out": (
        "{table}: no source row is counted more than once ({n} rows, the source tables "
        "{source} together)",
        "{table}: egyetlen forrássor sem számít többször ({n} sor, a forrástáblák együtt "
        "{source} sorosak)",
        "{table}: ingen kilderække tælles mere end én gang ({n} rækker, kildetabellerne "
        "{source} tilsammen)",
        "{table}: keine Quellzeile zählt mehrfach ({n} Zeilen, die Quelltabellen zusammen "
        "{source})"),
    "summary_rows": (
        "{where}: {n} subtotal, total or group heading rows of the file were not counted as "
        "data, so no figure is counted twice.",
        "{where}: a fájl {n} rész- vagy végösszeg-, illetve csoportfejléc-sorát a számítás nem "
        "vette adatsornak, így egyetlen szám sem számítódott kétszer.",
        "{where}: {n} subtotal-, total- eller gruppeoverskriftsrækker i filen blev ikke regnet "
        "som data, så intet tal er talt to gange.",
        "{where}: {n} Zwischensummen-, Summen- oder Gruppenkopfzeilen der Datei wurden nicht "
        "als Daten gezählt, damit keine Zahl doppelt zählt."),
    "summary_filled": (
        "{where}: the file shows {columns} only on the first row of each group; the "
        "calculation repeated it on the rows below.",
        "{where}: a fájl a(z) {columns} értékét csak a csoportok első sorában mutatja; a "
        "számítás az alatta lévő sorokra is érvényesnek vette.",
        "{where}: filen viser {columns} kun i den første række i hver gruppe; beregningen "
        "gentog værdien i rækkerne nedenfor.",
        "{where}: die Datei zeigt {columns} nur in der ersten Zeile jeder Gruppe; die "
        "Berechnung hat den Wert in den Zeilen darunter wiederholt."),
    # R-K3: a task over more files than one run reads.
    "batched_run": (
        "The {files} files of the selection were read in {batches} batches of at most {max} "
        "files; the code combined the batches' tables: counts and totals added up, lists "
        "joined.",
        "A kijelölés {files} fájlját {batches} kötegben olvasta, kötegenként legfeljebb {max} "
        "fájllal; a kötegek tábláit a program vonta össze: a darabszámokat és összegeket "
        "összeadta, a listákat egymás után fűzte.",
        "Udvalgets {files} filer blev læst i {batches} portioner à højst {max} filer; koden "
        "lagde portionernes tabeller sammen: antal og summer lagt sammen, lister sat efter "
        "hinanden.",
        "Die {files} Dateien der Auswahl wurden in {batches} Stapeln zu höchstens {max} "
        "Dateien gelesen; der Code hat die Tabellen der Stapel zusammengeführt: Anzahlen und "
        "Summen addiert, Listen aneinandergehängt."),
    "per_batch": (
        "These tables could not be combined over the batches (an average, a share or a "
        "ranking, or not every batch computed them) and are shown per batch: {names}.",
        "Ezek a táblák kötegenként nem vonhatók össze (átlag, arány vagy rangsor, vagy nem "
        "minden köteg számolta ki őket), ezért kötegenként szerepelnek: {names}.",
        "Disse tabeller kunne ikke lægges sammen over portionerne (et gennemsnit, en andel "
        "eller en rangering, eller ikke alle portioner beregnede dem) og vises pr. portion: "
        "{names}.",
        "Diese Tabellen ließen sich nicht über die Stapel zusammenführen (ein Durchschnitt, "
        "ein Anteil oder eine Rangfolge, oder nicht jeder Stapel hat sie berechnet) und "
        "stehen je Stapel da: {names}."),
    "first_files": (
        "The selection has {files} files; only the first {read} of them (in path order) were "
        "read, the limit of one run.",
        "A kijelölés {files} fájl; ebből csak az első {read} fájlt olvasta (útvonal szerinti "
        "sorrendben), ennyi egy futás korlátja.",
        "Udvalget har {files} filer; kun de første {read} af dem (i stiorden) blev læst, "
        "grænsen for én kørsel.",
        "Die Auswahl hat {files} Dateien; nur die ersten {read} davon (in Pfadreihenfolge) "
        "wurden gelesen, die Grenze eines Laufs."),
    "types_only": (
        "Only these file types of the selection were read: {types}.",
        "A kijelölésből csak ezeket a fájltípusokat olvasta: {types}.",
        "Kun disse filtyper i udvalget blev læst: {types}.",
        "Nur diese Dateitypen der Auswahl wurden gelesen: {types}."),
    "table": ("table {table}", "{table} tábla", "tabel {table}", "Tabelle {table}"),
    "document": ("document", "dokumentum", "dokument", "Dokument"),
    # F2 (R-M12): a scheduled run, and the mark of a file saved without approval
    "scheduled_notice": (
        "Scheduled run, without human approval ({date})",
        "Ütemezett futás, emberi jóváhagyás nélkül ({date})",
        "Planlagt kørsel, uden menneskelig godkendelse ({date})",
        "Geplanter Lauf, ohne menschliche Freigabe ({date})"),
    "scheduled_run": (
        "Scheduled run on {date} (time zone of the box: {zone}).",
        "Ütemezett futás: {date} (a box időzónája: {zone}).",
        "Planlagt kørsel den {date} (boksens tidszone: {zone}).",
        "Geplanter Lauf am {date} (Zeitzone der Box: {zone})."),
    "scheduled_shift": (
        "The periods of the request were moved to the run: {shifts}.",
        "A kérés időszakai a futáshoz igazítva: {shifts}.",
        "Anmodningens perioder er flyttet til kørslen: {shifts}.",
        "Die Zeiträume der Anfrage wurden an den Lauf angepasst: {shifts}."),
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
        if fmt.startswith("points:"):
            body = number_text(value, int(fmt[7:]), lang)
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
    if fmt.startswith("points:"):
        decimals = int(fmt[7:])
        return "0" + ("." + "0" * decimals if decimals else "") + '"%"'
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
        for count in (entry.get("summary_rows") or {}).values():
            found.add(count)
        if store is None or cells >= SOURCE_CELLS:
            continue
        for name in [entry["table"]] + ([entry["summary_table"]]
                                        if entry.get("summary_table") else []):
            try:
                table = store.table(name)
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

def _specs(result):
    """The output specs of the recipes, by stored table and by (method, title); a title is
    the output's English one or its wording in a report language (a result's `view_of`
    names it in the request's language)."""
    by_table, by_title = {}, {}
    for record in result.get("recipes") or []:
        for output in record.get("outputs") or []:
            if isinstance(output, dict):
                by_table.setdefault(output.get("table"), output)
                for title in [output.get("title")] + list((output.get("titles") or {}).values()):
                    by_title.setdefault((record.get("method"), title), output)
    return by_table, by_title


def _spec_fields(table, origin, keys, specs):
    """role, brief, extract and the method's wording of a table (see office_recipes)."""
    by_table, by_title = specs
    spec = by_table.get(table.get("table")) if origin == "recipe" else \
        by_title.get((table.get("method"), table.get("view_of"))) if origin == "recipe_view" \
        else None
    spec = spec or {}
    labels = {column.get("name"): column.get("labels") or {}
              for column in spec.get("columns") or [] if isinstance(column, dict)}
    fields = {"role": "main", "brief": None, "extract": None,
              "wording": {"title": {}, "labels": [dict(labels.get(key) or {}) for key in keys]}}
    if origin != "recipe":
        return fields
    fields["role"] = spec.get("role") or "main"
    fields["wording"]["title"] = dict(spec.get("titles") or {})
    brief = [keys.index(name) for name in spec.get("brief") or [] if name in keys]
    fields["brief"] = brief or None
    extract = spec.get("extract") or {}
    if extract.get("by") in keys:
        fields["extract"] = {"column": keys.index(extract["by"]),
                             "order": "asc" if extract.get("order") == "asc" else "desc",
                             "abs": bool(extract.get("abs"))}
    return fields


def _tables(result):
    tables = []
    specs = _specs(result)
    for index, table in enumerate(result.get("tables") or [], 1):
        rows = [list(row) for row in table.get("rows") or []]
        columns = [str(label) for label in table.get("columns") or []]
        formats = resolve_formats(table.get("formats"), rows)[:len(columns)] or \
            ["auto"] * len(columns)
        formats += ["auto"] * (len(columns) - len(formats))
        origin = table.get("origin") or "plan"
        keys = list(table.get("keys") or columns)
        entry = {"id": "t%d" % index, "name": str(table.get("name") or ""),
                 "name_source": str(table.get("name") or ""),
                 "origin": origin, "working": bool(table.get("working")),
                 "method": table.get("method"), "version": table.get("version"),
                 "step": table.get("step"), "table": table.get("table"),
                 "view_of": table.get("view_of"),
                 "keys": keys, "columns": list(columns),
                 "sourced": [bool(flag) for flag in table.get("sourced") or []][:len(columns)],
                 "columns_source": list(columns), "formats": formats, "rows": rows}
        entry["sourced"] += [False] * (len(columns) - len(entry["sourced"]))
        entry.update(_spec_fields(table, origin, keys, specs))
        tables.append(entry)
    return tables


_ALIAS = re.compile(r"^[^\W\d_]\w*$")


def pretty_label(label):
    """A query's column alias as a label: "unit_price" -> "Unit price",
    "Új_érték" -> "Új érték"; "TotalAmount" stays as written."""
    if not _ALIAS.match(label or "") or ("_" not in label and label != label.lower()):
        return label
    text = " ".join(label.replace("_", " ").split())
    return text[:1].upper() + text[1:]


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


def _code_columns(table, codes):
    """The text columns of a task query whose distinct values are at least half the
    method codes in `codes`: it passes a method's codes on, maybe with values of its own."""
    found = []
    for index, fmt in enumerate(table["formats"]):
        if fmt not in ("auto", "text") or not codes:
            continue
        values = {row[index] for row in table["rows"]
                  if index < len(row) and row[index] not in (None, "")}
        if values and all(isinstance(value, str) for value in values) and \
                2 * len(values & set(codes)) >= len(values):
            found.append(index)
    return found


def _code_values(tables):
    values = []

    def add(value):
        if value is not None and str(value) not in values and len(values) < MAX_CODE_VALUES:
            values.append(str(value))
    for table in tables:
        for index, fmt in enumerate(table["formats"]):
            if fmt != "code":
                continue
            for row in table["rows"]:
                if index < len(row):
                    add(row[index])
    known = set(values)
    for table in tables:
        if table["origin"] == "recipe":
            continue
        for index in _code_columns(table, known):
            for row in table["rows"]:
                if index < len(row) and row[index] not in (None, ""):
                    add(row[index])
    return values


def _controls(result, lang="en"):
    controls = []
    for record in result.get("recipes") or []:
        if record.get("status") != "done":
            continue
        for check in record.get("checks") or []:
            controls.append({"kind": "method", "rule": str(check.get("rule") or ""),
                             "status": check.get("status"), "rows": check.get("rows")})
    for control in result.get("controls") or []:
        wording = control.get("wording") or {}
        if wording.get("key") in TEXT:
            # the engine's own control is worded by the code, not by the editor
            controls.append({"kind": "task", "rule": phrase(
                wording["key"], lang, **{key: value for key, value in wording.items()
                                         if key != "key"}),
                "status": control.get("status"), "rows": control.get("rows"),
                "worded": True})
            continue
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


def _method_title(report, method_id):
    """A method's title (translated once describe() is done), else its id as words."""
    for method in report.get("methods") or []:
        if method.get("id") == method_id and method.get("title") and \
                method["title"] != method_id:
            return method["title"]
    return pretty_label(str(method_id or ""))


def _open_questions(result):
    found = []
    for question in result.get("questions") or []:
        if question.get("status") in ("open", "assumed"):
            item = {"question": str(question.get("question") or ""),
                    "status": question.get("status"), "answer": question.get("default")}
            if question.get("kind"):
                item["kind"] = question["kind"]
            found.append(item)
    return found


def question_line(item, lang):
    """An open question as the report's notes write it: an input no source holds (S9)
    is left open, an assumed one says its answer."""
    if item.get("kind") == "missing_input":
        return phrase("missing_input", lang, question=item["question"])
    if item["status"] == "assumed":
        return phrase("assumed", lang, question=item["question"],
                      answer=answer_text(item["answer"], lang))
    return item["question"]


def _not_computed(result):
    return [{"title": str(step.get("title") or step.get("name") or ""),
             "titled": bool(step.get("title")), "name": str(step.get("name") or ""),
             "status": step.get("status"), "error": step.get("error")}
            for step in result.get("steps") or [] if step.get("status") != "done"]


def _step_label(item):
    return item["title"] if item.get("titled", True) else pretty_label(item["title"])


# office_agent.UNVERIFIED_NOTE, as the engine writes it into the plan's assumptions
_UNVERIFIED = re.compile(r"^\w+: the value could not be found in the request or the "
                         r"documents$")
# Units that are a value's type rather than its unit, and the unit of a share.
_TYPE_UNITS = frozenset(("date", "text", "string", "number", "integer", "int", "float",
                         "bool", "boolean", "flag", "code", "none", "null"))
_SHARE_UNITS = frozenset(("fraction", "ratio", "share", "fraction of 1", "decimal fraction"))


def param_unit(row):
    """The unit of a parameter as the report shows it: none for a type word ("date") or a
    share, which is shown as a percentage."""
    unit = str(row.get("unit") or "").strip()
    folded = unit.lower()
    return "" if folded in _TYPE_UNITS or folded in _SHARE_UNITS else unit


def answer_text(value, lang):
    """An assumed answer as the report writes it: a number in the report's format
    (1500.0 -> "1 500"), never None."""
    if _is_number(value):
        return display(value, "auto", lang)
    return "" if value is None else str(value)


def param_value(row, lang):
    """A parameter's value as the report shows it: a share as a percentage."""
    value = row.get("value")
    if _is_number(value):
        if str(row.get("unit") or "").strip().lower() in _SHARE_UNITS:
            return display(value, "percent:%d" % max(0, min(_decimals(value) - 2, 2)), lang)
        return display(value, "auto", lang)
    return str(row.get("value_text") or "")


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
        "stop_code": (stop or {}).get("code") if isinstance(stop, dict) else None,
        "parameters": [dict(row, label=pretty_label(str(row.get("name") or "")))
                       for row in result.get("parameters") or []],
        "controls": _controls(result, lang),
        # the engine's English note on an unverified parameter is worded by the code
        "assumptions": [str(item) for item in plan.get("assumptions") or []
                        if not _UNVERIFIED.match(str(item))],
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
    lang = report["lang"]
    refs = {"tables": [], "codes": {}, "controls": [], "assumptions": [], "not_covered": [],
            "questions": [], "methods": [], "parameters": []}
    for table in report["tables"]:
        wording = table.get("wording") or {}
        own = wording.get("labels") or []
        sourced = table.get("sourced") or []
        refs["tables"].append((
            None if (wording.get("title") or {}).get(lang) else items.add(table["name"]),
            [None if (index < len(own) and own[index].get(lang)) or
             (_kept_header(sourced, index, label)) else items.add(label)
             for index, label in enumerate(table["columns"])]))
    for value in _code_values(report["tables"]):
        key = items.add(value.replace("_", " "))
        if key:
            refs["codes"][value] = key
    refs["controls"] = [None if control.get("worded") else items.add(control["rule"])
                        for control in report["controls"]]
    refs["assumptions"] = [items.add(item) for item in report["assumptions"]]
    refs["not_covered"] = [items.add(item) for item in report["not_covered"]]
    refs["questions"] = [items.add(item["question"]) for item in report["open_questions"]]
    refs["methods"] = [items.add(method["title"]) for method in report["methods"]]
    refs["parameters"] = [(items.add(row.get("name")), items.add(param_unit(row)))
                          for row in report["parameters"]]
    return items, refs


def _identifier(label):
    """Whether a header is written as an identifier (unit_price), not as words."""
    return bool(_ALIAS.match(label or "")) and "_" in label


def _kept_header(sourced, index, label):
    """A source file's header is shown as the file writes it, unless the file writes it
    as an identifier (a CSV export's unit_price): that is translated like an alias."""
    return index < len(sourced) and bool(sourced[index]) and not _identifier(label)


def _source_headers(store):
    """{column id: header as the file writes it} of the source tables, for the ids that
    name one header only (an id has no accents: "beszallito" is "Beszállító")."""
    found, clash = {}, set()
    for table in (store.catalog() if store is not None else ()):
        if table.get("kind") != "source":
            continue
        for column in table.get("columns") or []:
            name, original = column.get("name"), str(column.get("original") or "").strip()
            if not name or not original or _identifier(original):
                continue
            if found.setdefault(name, original) != original:
                clash.add(name)
    return {name: header for name, header in found.items() if name not in clash}


def _readable_headers(report, heads, lang):
    """The engine's own column (`_row`) as words, and a result column that only shows
    its query alias ("ervenyes_ig") as the header of the source column it keeps."""
    for table in report["tables"]:
        keys = table.get("keys") or []
        for index, label in enumerate(table["columns"]):
            key = str(keys[index]) if index < len(keys) else str(label)
            if key == "_row":
                table["columns"][index] = phrase("source_row", lang)
            elif key in heads and label in (key, pretty_label(key)):
                table["columns"][index] = heads[key]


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

    def column(key, label, origin):
        picked = pick(key, label)
        # a task query's alias, even one the editor gave back as it was, reads as a label
        return pretty_label(picked) if origin == "plan" else picked

    lang = report["lang"]
    for table, (title, labels) in zip(report["tables"], refs["tables"]):
        wording = table.get("wording") or {}
        own = wording.get("labels") or []
        sourced = table.get("sourced") or []
        table["name"] = (wording.get("title") or {}).get(lang) or (
            pick(title, table["name"]) if table["origin"] == "recipe"
            else pretty_label(pick(title, table["name"])))
        table["columns"] = [
            (own[index].get(lang) if index < len(own) else None) or
            (label if _kept_header(sourced, index, label) else
             column(key, label, "plan" if _identifier(label) else table["origin"]))
            for index, (key, label) in enumerate(zip(labels, table["columns"]))]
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
    for row, (name_key, unit_key) in zip(report["parameters"], refs["parameters"]):
        row["label"] = pretty_label(pick(name_key, row["label"]))
        row["unit_label"] = pick(unit_key, param_unit(row))


# -- the editor ------------------------------------------------------------------------

EDITOR_SYSTEM = """You are the editor of a short management report on a finished calculation. \
The calculation is done: the tables of the result are final, and the code inserts them into \
the report as they are. You write only the text around them, in LANGUAGE.

Rules:
- Keep it short; the reader is a manager. The summary is two or three sentences with the main \
finding. Write at most three sections, each two to four sentences or up to four bullet lines: \
about 150 to 250 words of text in all. The tables and \
the workbook hold the details; never walk through them row by row.
- Never write a table and never copy rows. Never compute a figure of your own: no sums, \
differences, shares, averages or rankings that are not in the tables.
- Every number in your text must appear in the tables, the controls, the parameters or the \
request shown to you, written as shown there. When a figure you want is not shown, refer to \
the table by its title instead of writing a number.
- Say what the tables show, what the controls found, and what is assumed or still open. Do \
not invent causes, facts or recommendations the input does not support.
- In a section's "tables", list the ids of the tables the section discusses, each table at \
most once in the whole report. "In the document" under TABLES tells how the code shows a \
table: whole, as an extract of a few rows, or in the workbook only. A table you do not place \
is added at the end.
- Plain text only: no markdown tables, no headings inside a text, paragraphs separated by a \
blank line, bullet lines starting with "- ".
- Write for a business reader: never mention queries, SQL, the engine, step names, table ids \
(t1), identifiers written with underscores, the "work pack" or a value written as None or \
null, and never say whether a calculation is tested; name a table by its title, a column by \
its label and the files as the selected files. Write a percentage rounded as the tables \
show it.
TRANSLATE_RULE
Reply with one JSON object only:
{"title": "a short title", "summary": "two or three sentences", "sections": [{"heading": \
"...", "text": "...", "tables": ["t1"]}]TRANSLATE_SCHEMA}"""

TRANSLATE_RULE = ("- Always add \"translations\": translate every item under TRANSLATE into "
                  "LANGUAGE, keyed by its id, short and literal, a single line each; they do "
                  "not count toward the length of the text, and the report shows them in its "
                  "tables. Keep every number, unit, currency, code and proper name exactly as "
                  "it is. An item written as an identifier (words joined by underscores, "
                  "accents left out) is a label: write it as words in LANGUAGE, with the "
                  "accents and spelling of LANGUAGE.")


def editor_system(lang):
    translate = lang != "en"
    return EDITOR_SYSTEM.replace("TRANSLATE_RULE\n", TRANSLATE_RULE + "\n" if translate else "") \
        .replace("TRANSLATE_SCHEMA", ', "translations": {"x1": "..."}' if translate else "") \
        .replace("LANGUAGE", LANG_NAMES[lang])


def editor_prompt(report, result, items):
    lang = report["lang"]
    lines = ["REQUEST:", str(report["request"] or ""), "",
             "STATUS: %s" % report["status"]]
    if report["stopped"] or report.get("stop_code"):
        lines.append("STOPPED: %s" % phrase(
            "stop_" + report["stop_code"] if report.get("stop_code") in STOP_CODES
            else "stop_other", "en"))
    if report["parameters"]:
        lines += ["", "PARAMETERS:"]
        for row in report["parameters"]:
            unit = param_unit(row)
            lines.append("- %s = %s%s (%s)" % (row.get("label") or row.get("name"),
                                              param_value(row, lang),
                                              " " + unit if unit else "", row.get("source")))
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
            "- %s%s" % (item["question"], " (no source, left open)"
                        if item.get("kind") == "missing_input" else
                        " (assumed: %s)" % answer_text(item["answer"], lang)
                        if item["status"] == "assumed" else " (unanswered)")
            for item in report["open_questions"]]
    if report["not_computed"]:
        # Only the titled steps by name, never the engine's message (R-M4): the editor
        # would carry a step name or an English error into the text.
        titled = [item for item in report["not_computed"] if item.get("titled", True)]
        lines += ["", "NOT COMPUTED:"] + ["- %s: %s" % (item["title"], "skipped" if
                                                         item["status"] == "skipped" else
                                                         "not computed") for item in titled]
        if len(titled) < len(report["not_computed"]):
            lines.append("- %d further working steps" % (len(report["not_computed"]) -
                                                         len(titled)))
    lines += ["", "TABLES (final; the code inserts them):"]
    placement = placements(report)
    for table in report["tables"]:
        if table["origin"] == "recipe":
            origin = 'tested method "%s"' % _method_title(report, table["method"])
        elif table["origin"] == "recipe_view":
            origin = ('figures of tested method "%s", in an order chosen for this task'
                      % _method_title(report, table["method"]))
        else:
            origin = "computed for this task"
        lines.append('%s "%s" (%s; %d rows; in the document: %s)' % (
            table["id"], table["name"], origin, len(table["rows"]),
            _shown_en(table, placement[table["id"]])))
        lines.append("  columns: " + " | ".join(table["columns"]))
        formats = column_formats(table)
        for row in table["rows"][:PROMPT_ROWS]:
            lines.append("  " + " | ".join(display(value, fmt, lang)
                                           for value, fmt in zip(row, formats)))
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


def _edit(report, result, model, grounding, items, background=""):
    editor = report["editor"]
    system = editor_system(report["lang"]) + ("\n\n" + background if background else "")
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
        missing = _missing_translations(report, items, translations)
        if not bad and not missing:
            break
        asks = []
        if bad:
            written = []
            for spans in bad.values():
                written += [value for _, _, value in spans if value not in written]
            asks.append("These numbers in your text are not in the tables, the controls, the "
                        "parameters or the request: %s. Rewrite the text without them; refer "
                        "to the tables instead." % ", ".join(written[:30]))
        if missing:
            asks.append("Your reply lacks \"translations\" for %s under TRANSLATE: add them."
                        % ", ".join(missing[:MAX_MISSING_SHOWN]) +
                        (" (and %d more)" % (len(missing) - MAX_MISSING_SHOWN)
                         if len(missing) > MAX_MISSING_SHOWN else ""))
        prompt = " ".join(asks) + " Reply with the whole JSON object again."
    return found, translations


def _missing_translations(report, items, translations):
    """The ids under TRANSLATE the editor has not translated yet, when it left out
    most of them (a stray miss keeps its English text)."""
    if report["lang"] == "en" or not items.items:
        return []
    missing = [key for key, source in items.items.items()
               if not translation_ok(source, translations.get(key))]
    return missing if 2 * len(missing) > len(items.items) else []


def plain_names(report, result):
    """{identifier: words} for the engine's names an editor's text may hold: the
    snake_case ids of the methods, steps, stored tables and columns, each by its
    title or label in the report."""
    names = {}

    def add(name, words):
        name = str(name or "")
        if "_" in name and _ALIAS.match(name) and words and words != name:
            names.setdefault(name, words)
    for table in report["tables"]:
        add(table.get("step"), table["name"])
        add(table.get("table"), table["name"])
        for key, label in zip(table.get("keys") or [], table["columns"]):
            add(key, label)
        for alias, label in zip(table.get("columns_source") or [], table["columns"]):
            add(alias, label)
    for method in report["methods"]:
        add(method.get("id"), _method_title(report, method.get("id")))
    for step in (result.get("steps") or []) + [
            step for record in result.get("recipes") or [] for step in record.get("steps") or []]:
        add(step.get("name"), str(step.get("title") or "") or pretty_label(str(step.get("name"))))
    for control in result.get("controls") or []:
        add(control.get("name"), pretty_label(str(control.get("name"))))
    for row in report.get("parameters") or []:
        add(row.get("name"), row.get("label"))
    return names


_TABLE_REF = re.compile(r"\s?\((t\d+(?:\s*,\s*t\d+)*)\)|(?<![\w-])(t\d+)(?![\w-])")
_QUOTES = {"en": ("\u201c", "\u201d"), "hu": ("\u201e", "\u201d"), "da": ("\u00bb", "\u00ab"),
           "de": ("\u201e", "\u201c")}


def replace_table_refs(text, report):
    """`text` without the editor's table ids: "(t1)" goes, a bare t1 is the table's title
    in quotes. Words that only look like an id (t9 of no table) stay."""
    if not text:
        return text
    titles = {table["id"]: table["name"] for table in report["tables"]}
    left, right = _QUOTES[report["lang"]]

    def swap(match):
        if match.group(1):
            ids = [part.strip() for part in match.group(1).split(",")]
            return "" if all(key in titles for key in ids) else match.group(0)
        key = match.group(2)
        return "%s%s%s" % (left, titles[key], right) if key in titles else key
    return _TABLE_REF.sub(swap, text)


def replace_names(text, names):
    """`text` with each whole identifier of `names` (with its backticks) as words."""
    if not text or not names:
        return text
    pattern = re.compile(r"`?(?<![\w])(%s)(?![\w])`?" % "|".join(
        re.escape(name) for name in sorted(names, key=len, reverse=True)))
    return pattern.sub(lambda match: names[match.group(1)], text)


def coverage_notes(result, lang):
    """What a task over a large selection read (R-K3), worded by the code: the batches
    and what was combined, the first files only, the file types only."""
    batching = result.get("batching") or {}
    notes = []
    if batching.get("mode") == "batches":
        notes.append(phrase("batched_run", lang, files=batching.get("read") or 0,
                            batches=batching.get("batches") or 0,
                            max=batching.get("max_files") or 0))
        if batching.get("per_batch"):
            notes.append(phrase("per_batch", lang, names=", ".join(
                str(name) for name in batching["per_batch"])))
    elif batching.get("mode") == "first":
        notes.append(phrase("first_files", lang, files=batching.get("files") or 0,
                            read=batching.get("read") or 0))
    if batching.get("types"):
        notes.append(phrase("types_only", lang, types=", ".join(
            str(ext).lstrip(".").upper() for ext in batching["types"])))
    return notes


def describe(result, model=None, lang=None, store=None, texts=(), background=""):
    """The report description of an office agent result (see the module doc).
    `store` (the task's tablestore) and `texts` ([(path, text)] of the documents) widen
    the number check to the sources; `background` (the user's own profile, F1) goes
    after the editor's rules."""
    lang = report_lang(lang or result.get("lang"))
    report = _base(result, lang)
    items, refs = _translatables(report)
    found, translations = None, {}
    if model is not None and result.get("status") != QUESTION:
        grounding = grounding_of(result, store, texts)
        found, translations = _edit(report, result, model, grounding, items, background)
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
    _readable_headers(report, _source_headers(store), lang)
    names = plain_names(report, result)
    for control in report["controls"]:
        control["rule"] = replace_names(control["rule"], names)
    for key in ("assumptions", "not_covered"):
        report[key] = [replace_names(item, names) for item in report[key]]
    for question in report["open_questions"]:
        question["question"] = replace_names(question["question"], names)
    if result.get("question_limit"):
        report["assumptions"].insert(0, phrase("question_limit", lang,
                                               n=int(result["question_limit"])))
    report["assumptions"][0:0] = coverage_notes(result, lang)
    report["assumptions"] += [phrase("unverified_param", lang, name=row["label"])
                              for row in report["parameters"]
                              if row.get("source") == "unverified"]
    report["assumptions"] += summary_notes(report["sources"], lang)
    if found is not None:
        report["title"] = replace_names(found["title"], names)
        report["summary"] = replace_table_refs(replace_names(found["summary"], names), report)
        for section in found["sections"]:
            section["heading"] = replace_table_refs(replace_names(section["heading"], names),
                                                    report)
            section["text"] = replace_table_refs(replace_names(section["text"], names), report)
        report["sections"] = [section for section in found["sections"]
                              if section["heading"] or section["text"] or section["tables"]]
    if not report["title"]:
        report["title"] = phrase("task_result", lang)
    placed = {key for section in report["sections"] for key in section["tables"]}
    rest = [table["id"] for table in report["tables"] if table["id"] not in placed]
    if rest:
        report["sections"].append({"heading": phrase("tables", lang), "text": "",
                                   "tables": rest})
    _screen_texts(report)
    return report


PROSE_SYSTEM = """You write a short document for a user from the SOURCES: the documents the \
user selected. Nothing is calculated: you write, in LANGUAGE, what the sources say about what \
the REQUEST asks for.

Rules:
- Use only what the SOURCES and the REQUEST say. Never add facts, names, causes or \
recommendations they do not support.
- Every number (figure, amount, size, date, percentage) must be written as in the sources or \
the request. Never calculate, estimate or round a figure of your own.
- When the request lists the parts (slides, chapters, points), write one section per part, in \
its order, under its title.
- A short title; a summary of two or three sentences; at most eight sections, each up to 120 \
words or up to seven bullet lines starting with "- ".
- Plain text only: no markdown tables, no headings inside a text.
Reply with one JSON object only:
{"title": "a short title", "summary": "two or three sentences", "sections": [{"heading": \
"...", "text": "..."}]}"""


def prose_prompt(result, texts):
    import office_agent
    lines = ["REQUEST:", str(result.get("request") or "")[:3000]]
    if result.get("tables"):
        lines += ["", "TABLES (computed, no rows): " + ", ".join(
            str(table.get("name") or "") for table in result["tables"])]
    lines += ["", "SOURCES:", office_agent.texts_block(texts) or "(none)"]
    return "\n".join(lines)


def describe_prose(result, model, lang=None, store=None, texts=(), background=""):
    """R-M16: the report of a task that calculates nothing: its text written from the
    documents (`texts`, [(path, text)]) by one model call and one correction, every
    number checked against the sources and the request (a sentence holding one they do
    not is removed). None when the model gave no usable text. The tables of `result`
    (none or without rows) stay as they are."""
    lang = report_lang(lang or result.get("lang"))
    report = _base(result, lang)
    report["prose"] = True
    report["tables"] = []
    report["status_line"] = phrase("status_prose", lang)
    # the planner's words are about a calculation that did not take place
    report["assumptions"], report["not_covered"] = [], []
    if model is None or not texts:
        return None
    grounding = grounding_of(result, store, texts)
    system = PROSE_SYSTEM.replace("LANGUAGE", LANG_NAMES[lang]) + \
        ("\n\n" + background if background else "")
    user = prose_prompt(result, texts)
    editor = report["editor"]
    found, prompt, history = None, user, None
    for attempt in range(1, EDITOR_ATTEMPTS + 1):
        editor["attempts"] = attempt
        try:
            reply = _call(model, system, prompt, history)
        except Exception as e:  # noqa: BLE001 -- no text: the task has no result
            if getattr(e, "code", None) == "cancelled":
                raise
            editor["error"] = str(e)[:300]
            break
        history = [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        try:
            candidate = parse_editor(reply, set())
        except ReportError as e:
            editor["error"] = str(e)
            prompt = "Your reply could not be used: %s. Reply with the whole JSON object." % e
            continue
        editor["error"] = None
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
        prompt = ("These numbers in your text are not in the sources or the request: %s. "
                  "Rewrite the text without them. Reply with the whole JSON object again."
                  % ", ".join(written[:30]))
    if found is None:
        return None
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
    report["editor"]["status"] = "written"
    report["title"] = found["title"] or phrase("task_result", lang)
    report["summary"] = found["summary"]
    report["sections"] = [dict(section, tables=[]) for section in found["sections"]
                          if section["heading"] or section["text"]]
    if not (report["summary"] or any(section["text"] for section in report["sections"])):
        return None
    report["assumptions"] = coverage_notes(result, lang)
    _screen_texts(report)
    return report


_COLUMN_QUOTES = {"en": ("\u201c", "\u201d"), "hu": ("\u201e", "\u201d"),
                  "da": ("\u00bb", "\u00ab"), "de": ("\u201e", "\u201c")}


def summary_notes(sources, lang):
    """R-K2: per source table, the file's summary rows the calculation left out of the
    data and the labels it filled down, worded by the code."""
    lines = []
    left, right = _COLUMN_QUOTES[lang]
    for entry in (sources or {}).get("tables") or []:
        counts = entry.get("summary_rows") or {}
        where = ", ".join(str(part) for part in (entry.get("path"), entry.get("sheet"))
                          if part) or phrase("table", lang, table=entry.get("table"))
        total = sum(int(value or 0) for value in counts.values())
        if total:
            lines.append(phrase("summary_rows", lang, where=where, n=total))
        if entry.get("filled"):
            lines.append(phrase("summary_filled", lang, where=where, columns=", ".join(
                left + str(name) + right for name in entry["filled"])))
    return lines


def _not_computed_lines(report):
    """The steps not computed as the appendix lists them: a titled step by its title, the
    rest only counted."""
    lang = report["lang"]
    titled = [item for item in report["not_computed"] if item.get("titled", True)]
    lines = ["%s: %s" % (item["title"], phrase(
        "step_skipped" if item["status"] == "skipped" else "step_failed", lang))
        for item in titled]
    if len(titled) < len(report["not_computed"]):
        lines.append(phrase("internal_steps", lang, n=len(report["not_computed"]) - len(titled)))
    return lines


def _screen_texts(report):
    """The worded texts the task panel shows as the DOCX does (R-M4): the stop reason,
    each table's origin, each method's note, each parameter's value and the steps not
    computed. The engine's own message stays under "stopped" for the trace."""
    lang = report["lang"]
    report["stop_line"] = _stop_reason(report) if report["stopped"] or \
        report.get("stop_code") else ""
    if not report["stop_line"] and report.get("status") == FAILED and \
            report.get("not_computed"):
        # K1: a result without tables always says why
        report["stop_line"] = phrase("stop_steps_failed", lang)
    for table in report["tables"]:
        table["origin_text"] = _origin_note(table, lang,
                                            phrase("rows", lang, n=len(table["rows"])), report)
    for method in report["methods"]:
        method["note"] = phrase("method_tested" if method["tested"] else "method_guide", lang,
                                title=_method_title(report, method["id"]),
                                version=method["version"])
    for row in report["parameters"]:
        row["shown"] = param_value(row, lang)
        row.setdefault("unit_label", param_unit(row))
    report["not_computed_lines"] = _not_computed_lines(report)


# -- rendering -------------------------------------------------------------------------

def _control_state(control, lang):
    status = control.get("status")
    if status == "passed":
        return phrase("passed", lang)
    if status == "failed":
        if not control.get("rows"):
            return phrase("failed_plain", lang)
        return phrase("failed", lang, n=control.get("rows") or 0)
    if status == "skipped":
        return phrase("skipped", lang)
    if status == "vacuous":
        return phrase("vacuous", lang)
    return phrase("not_checked", lang)


def _origin_note(table, lang, rows, report=None):
    if table["origin"] in ("recipe", "recipe_view"):
        method = _method_title(report, table["method"]) if report is not None else \
            table["method"]
        return phrase("origin_" + table["origin"].replace("recipe_", ""), lang,
                      method=method, version=table["version"], rows=rows)
    if table.get("working"):
        return phrase("origin_working", lang, rows=rows)
    return phrase("origin_plan", lang, rows=rows)


def _stop_reason(report):
    code = report.get("stop_code")
    if code == "data_missing" and report.get("tables"):
        return phrase("stop_data_missing_partial", report["lang"])
    return phrase("stop_" + code if code in STOP_CODES else "stop_other", report["lang"])


# -- where a table goes ------------------------------------------------------------------

def placements(report):
    """{table id: FULL | EXTRACT | WORKBOOK | EMPTY}: how the DOCX shows each table.
    WORKBOOK: a method's detail table, or a tested table the task shows through a
    ranking of its own (the view is shown instead); EMPTY: no rows; EXTRACT: more
    than WORD_ROWS rows; FULL otherwise. The XLSX always has every table whole."""
    viewed = {(table.get("method"), table.get("view_of")) for table in report["tables"]
              if table.get("origin") == "recipe_view"}
    found = {}
    for table in report["tables"]:
        source = table.get("name_source", table["name"])
        if table.get("role") == ROLE_DETAIL or (
                table.get("origin") == "recipe" and (table.get("method"), source) in viewed):
            found[table["id"]] = WORKBOOK
        elif not table["rows"]:
            found[table["id"]] = EMPTY
        elif len(table["rows"]) > WORD_ROWS:
            found[table["id"]] = EXTRACT
        else:
            found[table["id"]] = FULL
    return found


def _shown_en(table, place):
    if place == EXTRACT:
        return "an extract of %d of its rows, every row in the workbook" % EXTRACT_ROWS
    return {FULL: "whole", WORKBOOK: "in the workbook only", EMPTY: "no rows"}[place]


def sheet_names(report):
    """The workbook's sheet names: {"overview", "trace", table id}."""
    lang = report["lang"]
    names = xlsx.sheet_names([phrase("overview", lang)] +
                             [table["name"] for table in report["tables"]] +
                             [phrase("trace", lang)])
    found = {"overview": names[0], "trace": names[-1]}
    found.update((table["id"], name) for table, name in zip(report["tables"], names[1:-1]))
    return found


def _decimals(value):
    if isinstance(value, int):
        return 0
    for decimals in range(AUTO_DECIMALS + 1):
        if abs(round(value, decimals) - value) < 1e-9:
            return decimals
    return AUTO_DECIMALS


def percent_points(values):
    """Whether a percent column's numbers are percentage points already (8 for 8%), not
    fractions (0.08): most of them are above 1.5. Such a column is shown as it is, never
    multiplied by 100 again (8% must not read 800%)."""
    numbers = [abs(value) for value in values if _is_number(value) and value]
    return bool(numbers) and 2 * sum(1 for value in numbers if value > 1.5) > len(numbers)


def column_formats(table, codes=None):
    """The display formats of a table, an "auto" number column given one number of
    decimals: as many as its values need, at most AUTO_DECIMALS, so a value never
    shows fewer digits than on its own. A task query's column passing a method's
    codes on (see _code_columns) shows them as codes. A percent column holding
    percentage points shows them with a % sign (points:N)."""
    coded = set(_code_columns(table, codes)) if codes and table.get("origin") != "recipe" \
        else set()
    found = []
    for index, fmt in enumerate(table["formats"]):
        values = [row[index] for row in table["rows"]
                  if index < len(row) and _is_number(row[index])]
        if fmt == "auto" and values:
            fmt = "number:%d" % max(_decimals(value) for value in values)
        elif fmt.startswith("percent:") and percent_points(values):
            fmt = "points:" + fmt[8:]
        elif index in coded:
            fmt = "code"
        found.append(fmt)
    return found


def extract_rows(table):
    """(row indexes, spec) of a table's DOCX extract: the EXTRACT_ROWS rows first in
    the method's extract order (stable; rows without a number in the column last),
    else the first rows (spec None). The rows are the stored rows, unchanged."""
    rows = table["rows"]
    spec = table.get("extract")
    if spec and spec.get("column") is not None and spec["column"] < len(table["columns"]):
        column = spec["column"]
        numeric = [index for index, row in enumerate(rows)
                   if column < len(row) and _is_number(row[column])]
        if numeric:
            numeric.sort(key=lambda index: abs(rows[index][column]) if spec.get("abs")
                         else rows[index][column], reverse=spec.get("order") != "asc")
            taken = set(numeric)
            rest = [index for index in range(len(rows)) if index not in taken]
            return (numeric + rest)[:EXTRACT_ROWS], spec
    return list(range(min(EXTRACT_ROWS, len(rows)))), None


def filled_columns(table):
    """The indexes of the columns with a value in some row (every column of a table
    without rows)."""
    count = len(table["columns"])
    if not table["rows"]:
        return list(range(count))
    return [index for index in range(count)
            if any(index < len(row) and row[index] is not None and str(row[index]).strip()
                   for row in table["rows"])]


def constant_columns(table, indexes):
    """The columns of `indexes` with one and the same value in every row of a table of
    more than one row (a currency, a unit, the period): they tell the reader nothing row by
    row."""
    rows = table["rows"]
    if len(rows) < 2:
        return []
    return [index for index in indexes
            if len({repr(row[index]) if index < len(row) else None for row in rows}) == 1]


def word_columns(table):
    """(column indexes, landscape) of a table in the DOCX: its columns with a value
    (an empty column is in the XLSX only), up to DOCX_MAX_COLUMNS; a wider table
    its method's brief columns, else a landscape page with at most
    LANDSCAPE_MAX_COLUMNS columns. When even that is too few, the columns with one
    value in every row go first, then columns from the middle: a query lists its keys
    first and its result last, so the first and the last columns stay (R-M4: the total
    a table is about must not be the one left out)."""
    filled = filled_columns(table) or list(range(len(table["columns"])))
    if len(filled) <= DOCX_MAX_COLUMNS:
        return filled, False
    brief = [index for index in table.get("brief") or [] if index in filled]
    if brief:
        return brief, len(brief) > DOCX_MAX_COLUMNS
    if len(filled) <= LANDSCAPE_MAX_COLUMNS:
        return filled, True
    dropped = set(constant_columns(table, filled)[:len(filled) - LANDSCAPE_MAX_COLUMNS])
    kept = [index for index in filled if index not in dropped]
    if len(kept) > LANDSCAPE_MAX_COLUMNS:
        head = (LANDSCAPE_MAX_COLUMNS + 1) // 2
        kept = kept[:head] + kept[len(kept) - (LANDSCAPE_MAX_COLUMNS - head):]
    return kept, True


# -- DOCX --------------------------------------------------------------------------------

def _escape(value):
    return escape(xlsx.clean_text(value or ""))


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


def _extract_note(table, spec, shown, lang):
    if spec is None:
        return phrase("extract_first", lang, shown=shown, n=len(table["rows"]))
    key = "extract_%s%s" % ("low" if spec.get("order") == "asc" else "high",
                            "_abs" if spec.get("abs") else "")
    return phrase(key, lang, shown=shown, n=len(table["rows"]),
                  column=table["columns"][spec["column"]])


def _docx_table(table, report, place, sheet, frame):
    """(xml, landscape) of a table's block: its title, the table and one note."""
    lang = report["lang"]
    styles = frame.styles
    title = report_layout.paragraph(table["name"], style=styles.get("h2"), keep_next=True)
    if place == EMPTY:
        return title + report_layout.note(phrase("no_rows", lang)), False
    formats = column_formats(table, report["codes"])
    columns, landscape = word_columns(table)
    indexes, spec = extract_rows(table) if place == EXTRACT else \
        (range(len(table["rows"])), None)
    shown = [[display(row[c] if c < len(row) else None, formats[c], lang, report["codes"])
              for c in columns] for row in (table["rows"][index] for index in indexes)]
    align = ["right" if formats[c].startswith(("number:", "percent:", "points:")) else None
             for c in columns]
    notes = []
    if place == EXTRACT:
        notes.append(_extract_note(table, spec, len(shown), lang))
    if len(columns) < len(filled_columns(table)):
        notes.append(phrase("columns_cut", lang, shown=len(columns), n=len(table["columns"]),
                            sheet=sheet))
    elif place == EXTRACT:
        notes.append(phrase("every_row", lang, sheet=sheet))
    header = [table["columns"][c] for c in columns]
    if not landscape and not report_layout.fits(header, shown, align,
                                                report_layout.text_width(frame)):
        landscape = True  # its numbers would break across lines on an upright page
    grid = report_layout.table(header, shown, align, report_layout.text_width(frame, landscape),
                               themed=report_layout.has_theme(frame))
    return title + grid + (report_layout.note(" ".join(notes)) if notes else
                           report_layout.paragraph("")), landscape


def _small_table(header, rows, align, frame):
    return report_layout.table(header, rows, align, report_layout.text_width(frame),
                               themed=report_layout.has_theme(frame))


def local_time(now=None, offset=None):
    """The struct_time of `now` (default: the current time) at a UTC offset in minutes,
    else in the box's local time."""
    now = time.time() if now is None else now
    return time.gmtime(now + offset * 60) if offset is not None else time.localtime(now)


def render_docx(report, frame=None, now=None, offset=None, logo=None):
    """The report as a short .docx (bytes): see the module doc. `frame` is an
    organisation's templates.DocxFrame or None for the built-in look, whose page
    header carries the organisation's `logo` (company_logo.Logo) when given;
    `now` dates the footer, at the caller's UTC `offset` (minutes) when given."""
    lang = report["lang"]
    frame = report_layout.dress(
        frame if frame is not None else report_layout.builtin_frame(lang), report["title"],
        time.strftime("%Y-%m-%d", local_time(now, offset)),
        phrase("page", lang, page="{page}", pages="{pages}"),
        logo=logo if frame is None else None)
    styles = frame.styles
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    blocks = []

    def add(xml, landscape=False, on_new_page=None):
        blocks.append((xml, landscape, on_new_page))

    add(report_layout.paragraph(report["title"], style=styles.get("title") or
                                report_layout.title_style(frame) or styles.get("h1")))
    if report.get("notice"):
        add(report_layout.paragraph(report["notice"]))
    if report["status"] != DONE:
        add(report_layout.paragraph(report["status_line"]))
    if report["summary"]:
        add(docgen.docx_paragraph("h1", phrase("summary", lang), styles) +
            _paragraphs(report["summary"], styles))
    for section in report["sections"]:
        keys = [key for key in section["tables"] if key in tables]
        shown = [key for key in keys if place[key] != WORKBOOK]
        if not (section["text"] or shown):
            continue
        head = docgen.docx_paragraph("h1", section["heading"], styles) \
            if section["heading"] else ""
        if section["text"]:
            head += _paragraphs(section["text"], styles)
            head += "".join(report_layout.note(phrase(
                "in_workbook", lang, title=tables[key]["name"], sheet=sheets[key],
                rows=phrase("rows", lang, n=len(tables[key]["rows"]))))
                for key in keys if place[key] == WORKBOOK)
        blocks_of = [_docx_table(tables[key], report, place[key], sheets[key], frame)
                     for key in shown]
        if blocks_of and not section["text"]:
            # a bare heading goes with its first table, onto a landscape page too
            blocks_of[0] = (head + blocks_of[0][0], blocks_of[0][1])
        elif head:
            add(head)
        for xml, landscape in blocks_of:
            add(xml, landscape)
    in_workbook = [table for table in report["tables"] if place[table["id"]] == WORKBOOK]
    if in_workbook:
        add(docgen.docx_paragraph("h1", phrase("details", lang), styles) +
            report_layout.paragraph(phrase("details_intro", lang)) +
            _bullets([phrase("detail_line", lang, title=table["name"], sheet=sheets[table["id"]],
                             rows=phrase("rows", lang, n=len(table["rows"])))
                      for table in in_workbook], styles))
    notes = (("assumptions", report["assumptions"]),
             ("open_questions", [question_line(item, lang)
                                 for item in report["open_questions"]]),
             ("not_covered", report["not_covered"]))
    notes = [(key, items) for key, items in notes if items]
    if notes:
        add(docgen.docx_paragraph("h1", phrase("notes", lang), styles) + "".join(
            docgen.docx_paragraph("h2", phrase(key, lang), styles) + _bullets(items, styles)
            for key, items in notes))
    heading = phrase("appendix", lang)
    appendix = [report_layout.paragraph(report["status_line"])]
    if report["stopped"] or report.get("stop_code"):
        appendix.append(docgen.docx_paragraph("h2", phrase("stop_reason", lang), styles))
        appendix.append(report_layout.paragraph(_stop_reason(report)))
    if report["not_computed"]:
        appendix.append(docgen.docx_paragraph("h2", phrase("not_computed", lang), styles))
        appendix.append(_bullets(_not_computed_lines(report), styles))
    if report["tables"]:
        appendix.append(docgen.docx_paragraph("h2", phrase("origins", lang), styles))
        appendix.append(_bullets(["%s: %s" % (table["name"], _origin_note(
            table, lang, phrase("rows", lang, n=len(table["rows"])), report))
            for table in report["tables"]], styles))
    if report["parameters"]:
        appendix.append(docgen.docx_paragraph("h2", phrase("parameters", lang), styles))
        appendix.append(_small_table(
            [phrase(key, lang) for key in ("name", "value", "unit", "source")],
            [[row.get("label") or row.get("name"), param_value(row, lang),
              row.get("unit_label", param_unit(row)) or "",
              PARAM_SOURCES.get(row.get("source"), (row.get("source") or "",) * 4)[
                  LANGS.index(lang)]] for row in report["parameters"]],
            [None, "right", None, None], frame))
    if report["controls"]:
        appendix.append(docgen.docx_paragraph("h2", phrase("controls", lang), styles))
        appendix.append(_small_table(
            [phrase(key, lang) for key in ("control", "kind", "result")],
            [[control["rule"], phrase("method_check" if control["kind"] == "method" else
                                    "task_control", lang), _control_state(control, lang)]
             for control in report["controls"]], [None, None, None], frame))
    for key, items in (("methods", [phrase("method_tested" if method["tested"] else
                                           "method_guide", lang,
                                           title=_method_title(report, method["id"]),
                                           version=method["version"])
                                    for method in report["methods"]]),
                       ("sources", _source_lines(report))):
        if items:
            appendix.append(docgen.docx_paragraph("h2", phrase(key, lang), styles))
            appendix.append(_bullets(items, styles))
    appendix.append(report_layout.note(phrase("trace_note", lang)))
    rest = "".join(appendix)
    add(report_layout.paragraph(heading, style=styles.get("h1"), page_break=True) + rest,
        on_new_page=docgen.docx_paragraph("h1", heading, styles) + rest)
    body, last = report_layout.body(blocks, frame)
    return frame.package(body, templates.frame_core(report["title"]), last=last)


# -- XLSX --------------------------------------------------------------------------------

def _xlsx_cell(value, fmt, report):
    if fmt in ("flag", "code") or isinstance(value, bool):
        return display(value, fmt, report["lang"], report["codes"])
    return value


_OVERVIEW_WIDTHS = [36, 22, 12, 22, 30]


def _text_height(text, chars):
    """Points for `text` wrapped at about `chars` characters a line (merged cells are
    not sized by Excel)."""
    lines = sum(max(1, -(-len(line) // chars)) for line in str(text or "").split("\n"))
    return min(409, xlsx.ROW_HEIGHT * max(1, lines) + 3)


def _origin_kind(table, lang, report=None):
    kind = phrase({"recipe": "kind_recipe", "recipe_view": "kind_view"}.get(
        table["origin"], "kind_working" if table.get("working") else "kind_plan"), lang)
    if table["origin"] in ("recipe", "recipe_view") and report is not None:
        return "%s: %s" % (kind, _method_title(report, table["method"]))
    return kind


def _overview(report, sheets, now, offset=None):
    """The overview sheet: the title, status, request, summary, the tables (where they
    are), the parameters and the controls."""
    lang = report["lang"]
    place = placements(report)
    rows, styles, cells, heights, merges = [], {}, {}, {}, []
    wide = sum(_OVERVIEW_WIDTHS[1:]) - 4

    def line(values, style=None, height=None, merge=False):
        rows.append(list(values))
        number = len(rows)
        if style:
            styles[number] = style
        if height:
            heights[number] = height
        if merge:
            merges.append("B%d:E%d" % (number, number))
        return number

    def labelled(label, value):
        number = line([label, value], height=_text_height(value, wide), merge=True)
        cells["A%d" % number] = "label"
        cells["B%d" % number] = "wrap"

    line([report["title"]], "title", 30)
    if report.get("notice"):
        line([report["notice"]])
    line([])
    labelled(phrase("status", lang), report["status_line"])
    if report["request"]:
        labelled(phrase("request", lang), str(report["request"]))
    if report["summary"]:
        labelled(phrase("summary", lang), report["summary"])
    labelled(phrase("created", lang), time.strftime("%Y-%m-%d %H:%M", local_time(now, offset)))
    line([])
    line([phrase("tables", lang)], "label")
    line([phrase(key, lang) for key in ("name", "sheet", "row_count", "in_document")], "head")
    for table in report["tables"]:
        line([table["name"], sheets[table["id"]], len(table["rows"]),
              phrase("shown_" + place[table["id"]], lang)])
    if report["parameters"]:
        line([])
        line([phrase("parameters", lang)], "label")
        line([phrase(key, lang) for key in ("name", "value", "unit", "source")], "head")
        for row in report["parameters"]:
            value = row.get("value")
            share = _is_number(value) and \
                str(row.get("unit") or "").strip().lower() in _SHARE_UNITS
            line([row.get("label") or row.get("name"),
                  param_value(row, lang) if share else
                  value if _is_number(value) else str(row.get("value_text") or ""),
                  row.get("unit_label", param_unit(row)) or "",
                  PARAM_SOURCES.get(row.get("source"), (row.get("source") or "",) * 4)[
                      LANGS.index(lang)]])
    if report["controls"]:
        line([])
        line([phrase("controls", lang)], "label")
        line([phrase(key, lang) for key in ("control", "kind", "result")], "head")
        for control in report["controls"]:
            number = line([control["rule"], phrase(
                "method_check" if control["kind"] == "method" else "task_control", lang),
                _control_state(control, lang)])
            for column in "ABC":
                cells["%s%d" % (column, number)] = "wrap"
    return {"name": sheets["overview"], "rows": rows, "header": False, "filter": False,
            "widths": _OVERVIEW_WIDTHS, "row_styles": styles, "cells": cells,
            "heights": heights, "merges": merges, "gridlines": False,
            "print": {"landscape": False, "fit_width": True}}


def render_xlsx(report, now=None, offset=None):
    """The report as an .xlsx (bytes): the overview, one sheet per table (every row,
    number formats, a frozen and filtered header), then the trace with every query."""
    lang = report["lang"]
    names = sheet_names(report)
    place = placements(report)
    sheets = [_overview(report, names, now, offset)]
    for table in report["tables"]:
        formats = column_formats(table, report["codes"])
        sheets.append({"name": names[table["id"]], "look": True,
                       "formats": [excel_format(fmt) for fmt in formats],
                       "print": {"landscape": len(table["columns"]) > 8, "fit_width": True},
                       "rows": [list(table["columns"])] + [
                           [_xlsx_cell(value, fmt, report)
                            for value, fmt in zip(row, formats)]
                           for row in table["rows"]]})
    trace = [[phrase(key, lang) for key in ("kind", "name", "description", "row_count", "status",
                                          "query")]]
    if report["stopped"] or report.get("stop_code"):
        trace.append([phrase("stop", lang), report.get("stop_code"), _stop_reason(report), None,
                      report["stopped"], None])
    for table in report["tables"]:
        trace.append([phrase("result_table", lang), table["name"],
                      _origin_kind(table, lang, report), len(table["rows"]),
                      phrase("shown_" + place[table["id"]], lang), None])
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
    sheets.append({"name": names["trace"], "rows": trace, "look": True,
                   "widths": [16, 28, 50, 8, 16, 100],
                   "print": {"landscape": True, "fit_width": True}})
    return xlsx.workbook(sheets, title=report["title"], now=now)


# -- PPTX --------------------------------------------------------------------------------

DECK_COLUMNS = pptx_master.TABLE_COLUMNS
DECK_OUTLINE_ROWS = 60      # a table the outline names goes on over slides up to this many rows


def _deck_lines(value):
    """The lines of an editor's text as slide lines: the markers, the list dashes and
    the heading hashes off."""
    lines = []
    for raw in docgen.break_lines(str(value or "")).replace("\r\n", "\n").split("\n"):
        line = docgen.strip_markers(raw.strip())
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        elif line.startswith("#"):
            line = line.lstrip("#").strip()
        if line:
            lines.append(line)
    return lines


def _deck_table(table, report, place, sheet, whole=False):
    """(table, note) of a table's slide: at most DECK_COLUMNS columns (the first and the
    last ones stay) and the rows the DOCX shows (`place`): every row of a FULL table, the
    EXTRACT_ROWS rows of an EXTRACT (the extract order of the method, else the first
    rows); the values as the DOCX shows them; the note says what is left out. `whole`
    (a table the deck outline names): every row up to DECK_OUTLINE_ROWS. pptx_master
    puts the rows on as many slides as they need."""
    lang = report["lang"]
    formats = column_formats(table, report["codes"])
    columns = word_columns(table)[0]
    if len(columns) > DECK_COLUMNS:
        head = (DECK_COLUMNS + 1) // 2
        columns = columns[:head] + columns[len(columns) - (DECK_COLUMNS - head):]
    rows = table["rows"]
    spec = None
    indexes = list(range(len(rows)))
    if whole and len(rows) > DECK_OUTLINE_ROWS:
        indexes = indexes[:DECK_OUTLINE_ROWS]
    elif not whole and place == EXTRACT:
        indexes, spec = extract_rows(table)
    shown = [[display(rows[index][c] if c < len(rows[index]) else None, formats[c], lang,
                      report["codes"]) for c in columns] for index in indexes]
    notes = []
    if len(indexes) < len(rows):
        notes.append(_extract_note(table, spec, len(indexes), lang))
    if len(columns) < len(filled_columns(table)):
        notes.append(phrase("columns_cut", lang, shown=len(columns), n=len(table["columns"]),
                            sheet=sheet))
    elif len(indexes) < len(rows):
        notes.append(phrase("every_row", lang, sheet=sheet))
    return {"header": [table["columns"][c] for c in columns], "rows": shown,
            "align": ["r" if formats[c].startswith(("number:", "percent:", "points:")) else None
                      for c in columns]}, " ".join(notes)


def _bullet_notes(report):
    lang = report["lang"]
    return list(report["assumptions"]) + [
        question_line(item, lang) for item in report["open_questions"]] + \
        list(report["not_covered"])


def _outline_slides(report):
    """The slides of the report's `deck` record: a slide that names a table is one slide
    with its text above the table (pptx_master puts the rows on over more slides, the
    same title "(2/3)" and the header on each, when they do not fit); a figure's words
    are the model's, the rows the stored ones."""
    lang = report["lang"]
    deck = report["deck"]
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    slides = []
    for item in deck.get("slides") or []:
        title = str(item.get("title") or "")
        if item.get("cover"):
            body = [deck["company"]] if deck.get("company") else []
            if report["status"] != DONE:
                body.append(report["status_line"])
            slides.append({"cover": True, "title": title or report["title"], "body": body})
            continue
        key = item.get("table") if item.get("table") in tables else None
        lines = [str(line) for line in item.get("bullets") or []]
        if key and place[key] == WORKBOOK:
            lines.append(phrase("in_workbook", lang, title=tables[key]["name"],
                                sheet=sheets[key],
                                rows=phrase("rows", lang, n=len(tables[key]["rows"]))))
            key = None
        if key and place[key] == EMPTY:
            key = None
        if key:
            grid, note = _deck_table(tables[key], report, place[key], sheets[key], whole=True)
            slides.append({"title": title, "bullets": lines, "table": grid, "note": note})
        else:
            slides.append({"title": title, "bullets": lines})
    return slides


def deck_slides(report):
    """The report as slides (pptx_master's dicts): the cover, the summary, a slide per
    section (its text with its first table below it, its other tables on a slide each
    under their names; a table at most DECK_COLUMNS columns and the rows the DOCX shows,
    an extract saying "every row is on the sheet of the workbook"; pptx_master carries
    rows that do not fit over to continuation slides), the notes and the sources, which
    stay last. The words are the report's (the editor's, the checked
    ones), the figures the stored rows' own; the cover has no date (the writer adds it).
    A report with a `deck` (deck_outline: the slides the request or its outline file asked
    for) gets those slides instead, in their order and under their titles."""
    if report.get("deck"):
        slides = _outline_slides(report)
        if slides:
            return slides
    lang = report["lang"]
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    slides = [{"cover": True, "title": report["title"],
               "body": ([report["notice"]] if report.get("notice") else [])
               + ([report["status_line"]] if report["status"] != DONE else [])}]
    if report["summary"]:
        slides.append({"title": phrase("summary", lang),
                       "bullets": _deck_lines(report["summary"])})
    for section in report["sections"]:
        keys = [key for key in section["tables"] if key in tables]
        shown = [key for key in keys if place[key] not in (WORKBOOK, EMPTY)]
        lines = _deck_lines(section["text"]) + [phrase(
            "in_workbook", lang, title=tables[key]["name"], sheet=sheets[key],
            rows=phrase("rows", lang, n=len(tables[key]["rows"])))
            for key in keys if place[key] == WORKBOOK]
        if not (lines or shown):
            continue
        heading = section["heading"] or ""
        if not shown:
            slides.append({"title": heading or phrase("result", lang), "bullets": lines})
        for number, key in enumerate(shown):
            grid, note = _deck_table(tables[key], report, place[key], sheets[key])
            if number:
                slides.append({"title": tables[key]["name"], "table": grid, "note": note})
                continue
            title = heading or (phrase("result", lang) if lines else tables[key]["name"])
            slides.append({"title": title, "bullets": lines, "table": grid, "note": note})
    notes = _bullet_notes(report)
    if notes:
        slides.append({"title": phrase("notes", lang), "bullets": notes})
    sources = _source_lines(report)
    if sources:
        slides.append({"title": phrase("sources", lang), "bullets": sources, "final": True})
    return slides


def render_pptx(report, master=None, now=None, offset=None, logo=None):
    """The report as a presentation (bytes): deck_slides() on the slide master of
    `master` (an ooxml_guard.OoxmlPackage of a .pptx/.potx), or, without one or when
    it cannot carry the slides, on the built-in look (docgen.render_pptx) with the
    organisation's `logo`. The cover carries the date, at the caller's UTC `offset`
    (minutes) when given."""
    slides = deck_slides(report)
    slides[0]["body"] = slides[0]["body"] + [time.strftime("%Y-%m-%d", local_time(now, offset))]
    if master is not None:
        try:
            return pptx_master.build(master, slides, report["title"], lang=report["lang"])
        except pptx_master.FillError as e:
            sys.stderr.write("[adapter] slide master not used: %s\n" % e)
    return docgen.render_pptx("", report["title"], slides=pptx_master.cap(
        pptx_master.split_slides(slides), lang=report["lang"])[0], logo=logo)
