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
A figure the text works out of those numbers (an equation that holds, a percentage
of two of them, a sum, the days of a date range, a time constant named with its
unit: arith_check, as the chat's check) is found too; one the arithmetic finds
wrong is not.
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
A word of a foreign writing system (Chinese in a Hungarian report) the editor or
the planner wrote, which neither the request, the documents nor the result's
data hold, is marked "[…]" in every text of the report, with one note among the
assumptions that counts the engine's marks too (answer_guard).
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
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

from xml.sax.saxutils import escape

import answer_guard
import arith_check
import count_claims
import returns_checks
import docgen
import gpu_gate
import letter_findings
import period_checks
import pptx_master
import rank_claims
import recurrence
import report_layout
import source_instruction
import spelling
import task_figures
import total_check
import templates
import xlsx
import xlsx_look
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
ARITH_SOURCE_CHARS = 60000  # the source texts a report's worked-out figures are checked on
WORD_ROWS = 20              # a longer table is shown in the DOCX as an extract
EXTRACT_ROWS = 10
DOCX_MAX_COLUMNS = 9        # a wider table shows its brief columns, else turns landscape
LANDSCAPE_MAX_COLUMNS = 16  # more columns are in the XLSX only, and the DOCX says so
AUTO_DECIMALS = 4
SOURCE_CELLS = 200000       # the pack's cells read for the number check
FULL, EXTRACT, WORKBOOK, EMPTY = "full", "extract", "workbook", "empty"
ROLE_DETAIL = "detail"

DONE, PARTIAL, FAILED, QUESTION = "done", "partial", "failed", "question"
STOP_CODES = ("report_summary", "prose_total", "model_error", "model_timeout", "model_context", "cancelled", "model_call_limit",
              "time_limit",
              "data_missing", "plan_invalid", "check_failed", "incomplete", "unverified",
              "refine_unverified", "refine_dropped", "no_text", "assumed", "letter_template")


# The stop code of a task whose phase after the calculation (report, deck, template) ran out
# of its time; the phases are in report["phase_limits"].
PHASE_LIMIT = "phase_time_limit"
PHASES = ("report", "deck", "deck_check", "template")


class ReportError(Exception):
    pass


# -- the fixed texts ---------------------------------------------------------------

TEXT = {
    "summary_from_tables": ("The calculated figures show: {figures}.",
                            "A számítás eredménye: {figures}.",
                            "De beregnede tal viser: {figures}.",
                            "Die Berechnung ergibt: {figures}."),
    "stop_report_summary": ("The requested management summary was not written by the editor.",
                            "A szerkesztő nem írta meg a kért vezetői összefoglalót.",
                            "Redaktøren skrev ikke det ønskede ledelsesresumé.",
                            "Die gewünschte Zusammenfassung für die Leitung wurde nicht verfasst."),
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
    "stop_model_timeout": ("The language model did not answer in time (it was busy, or the "
                           "answer grew too long).",
                           "A nyelvi modell nem válaszolt időben (foglalt volt, vagy a válasz "
                           "túl hosszú lett).",
                           "Sprogmodellen svarede ikke i tide (den var optaget, eller svaret "
                           "blev for langt).",
                           "Das Sprachmodell hat nicht rechtzeitig geantwortet (es war "
                           "ausgelastet, oder die Antwort wurde zu lang)."),
    "stop_model_context": ("The material given to the language model at once was more than it "
                           "can read in one go; select fewer files.",
                           "A nyelvi modellnek egyszerre átadott anyag több volt, mint amennyit "
                           "egyben el tud olvasni; válasszon kevesebb fájlt.",
                           "Materialet, der blev givet til sprogmodellen på én gang, var mere, "
                           "end den kan læse i ét stykke; vælg færre filer.",
                           "Das dem Sprachmodell auf einmal übergebene Material war mehr, als "
                           "es in einem Durchgang lesen kann; wählen Sie weniger Dateien aus."),
    "stop_cancelled": ("The task was cancelled.", "A feladatot megszakították.",
                       "Opgaven blev annulleret.", "Die Aufgabe wurde abgebrochen."),
    "stop_model_call_limit": ("The task reached its limit of model calls.",
                              "A feladat elérte a modellhívások korlátját.",
                              "Opgaven nåede sin grænse for modelkald.",
                              "Die Aufgabe hat die Grenze der Modellaufrufe erreicht."),
    "stop_time_limit": ("The task reached its time limit.", "A feladat elérte az időkorlátot.",
                        "Opgaven nåede sin tidsgrænse.",
                        "Die Aufgabe hat ihr Zeitlimit erreicht."),
    # AK16 follow-up (53/6): a phase after the calculation ran out of its own time
    "stop_phase_report": ("The editor's wording of the report did not finish within its time "
                          "limit: the computed tables and figures are given with the code's "
                          "own wording.",
                          "A jelentés szerkesztői szövege nem készült el az időkorláton belül: "
                          "a kiszámolt táblák és számok a kód saját megfogalmazásával "
                          "szerepelnek.",
                          "Redaktørens formulering af rapporten blev ikke færdig inden for "
                          "tidsgrænsen: de beregnede tabeller og tal er givet med kodens egen "
                          "formulering.",
                          "Die redaktionelle Formulierung des Berichts wurde nicht innerhalb "
                          "des Zeitlimits fertig: die berechneten Tabellen und Zahlen stehen "
                          "mit der eigenen Formulierung des Codes da."),
    "stop_phase_deck": ("The presentation was not finished within its time limit, so it is "
                        "missing from the result.",
                        "A prezentáció nem készült el az időkorláton belül, ezért hiányzik az "
                        "eredményből.",
                        "Præsentationen blev ikke færdig inden for tidsgrænsen og mangler "
                        "derfor i resultatet.",
                        "Die Präsentation wurde nicht innerhalb des Zeitlimits fertig und "
                        "fehlt daher im Ergebnis."),
    "stop_phase_deck_check": ("The visual check of the presentation did not finish within its "
                              "time limit: the deck is given as planned, without the check.",
                              "A prezentáció vizuális ellenőrzése nem készült el az "
                              "időkorláton belül: a prezentáció az ellenőrzés nélkül, a "
                              "tervezett formában szerepel.",
                              "Den visuelle kontrol af præsentationen blev ikke færdig inden "
                              "for tidsgrænsen: præsentationen er givet som planlagt, uden "
                              "kontrol.",
                              "Die visuelle Prüfung der Präsentation wurde nicht innerhalb "
                              "des Zeitlimits fertig: die Präsentation steht wie geplant da, "
                              "ohne Prüfung."),
    "stop_phase_template": ("Filling the sample did not finish within its time limit, so the "
                            "filled file is missing; the task's own report is given.",
                            "A minta kitöltése nem készült el az időkorláton belül, ezért a "
                            "kitöltött fájl hiányzik; a feladat saját jelentése szerepel.",
                            "Udfyldningen af skabelonen blev ikke færdig inden for "
                            "tidsgrænsen, så den udfyldte fil mangler; opgavens egen rapport "
                            "er givet.",
                            "Das Ausfüllen der Vorlage wurde nicht innerhalb des Zeitlimits "
                            "fertig, daher fehlt die ausgefüllte Datei; der eigene Bericht der "
                            "Aufgabe steht da."),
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
    "stop_assumed": ("The result was computed with an answer you did not give: the task "
                     "assumed it (see the open questions). Check it before using the result.",
                     "Az eredmény olyan válasszal készült, amelyet Ön nem adott meg: a feladat "
                     "feltételezte (lásd a nyitott kérdéseket). Használat előtt ellenőrizze.",
                     "Resultatet er beregnet med et svar, som du ikke har givet: opgaven antog "
                     "det (se de åbne spørgsmål). Kontrollér det, før du bruger resultatet.",
                     "Das Ergebnis wurde mit einer Antwort berechnet, die Sie nicht gegeben "
                     "haben: die Aufgabe hat sie angenommen (siehe die offenen Fragen). Prüfen "
                     "Sie sie, bevor Sie das Ergebnis verwenden."),
    "stop_unverified": ("Not every control of the task could check the result, so it is not "
                        "fully verified (see the controls).",
                        "A feladat kontrolljai közül nem mindegyik tudta ellenőrizni az "
                        "eredményt, ezért az nincs teljesen ellenőrizve (lásd a kontrollokat).",
                        "Ikke alle opgavens kontroller kunne kontrollere resultatet, så det er "
                        "ikke fuldt kontrolleret (se kontrollerne).",
                        "Nicht alle Kontrollen der Aufgabe konnten das Ergebnis prüfen, daher ist "
                        "es nicht vollständig geprüft (siehe die Kontrollen)."),
    "stop_refine_unverified": (
        "The requested correction could not be verified: the values it concerns are the same "
        "as in the previous result (see the controls), whatever the summary says.",
        "A kért javítást nem sikerült igazolni: az érintett értékek ugyanazok, mint az előző "
        "eredményben (lásd a kontrollokat), akármit mond az összefoglaló.",
        "Den ønskede rettelse kunne ikke bekræftes: de berørte værdier er de samme som i det "
        "forrige resultat (se kontrollerne), uanset hvad resuméet siger.",
        "Die gewünschte Korrektur konnte nicht bestätigt werden: Die betroffenen Werte sind "
        "dieselben wie im vorherigen Ergebnis (siehe die Kontrollen), was auch immer die "
        "Zusammenfassung sagt."),
    "stop_refine_dropped": (
        "The refined result lacks a part of the previous result that the refinement did not "
        "ask to change or to leave out (see the controls).",
        "A finomított eredményből hiányzik az előző eredmény egy része, amelynek módosítását "
        "vagy elhagyását a finomítás nem kérte (lásd a kontrollokat).",
        "Det forfinede resultat mangler en del af det forrige resultat, som forfiningen ikke "
        "bad om at ændre eller udelade (se kontrollerne).",
        "Dem verfeinerten Ergebnis fehlt ein Teil des vorherigen Ergebnisses, dessen Änderung "
        "oder Weglassen die Verfeinerung nicht verlangt hat (siehe die Kontrollen)."),
    "stop_prose_total": (
        "The calculation finished, but a sentence of the report disagreed with a result table's total and was left out. The tables show the final values.",
        "A számítás elkészült, de a jelentés egy mondata nem egyezett az eredménytábla végösszegével, ezért kihagytuk. A táblák a végleges értékeket mutatják.",
        "Beregningen er færdig, men en sætning i rapporten stemte ikke overens med resultattabellens total og blev udeladt. Tabellerne viser de endelige værdier.",
        "Die Berechnung ist abgeschlossen; ein Satz des Berichts stimmte jedoch nicht mit der Summe der Ergebnistabelle überein und wurde ausgelassen. Die Tabellen zeigen die endgültigen Werte."),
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
    "stop_letter_template": (
        "The language model gave no usable letter text, not even on a simpler second "
        "attempt: below is a template draft to complete.",
        "A nyelvi modell egyszerűsített újrapróbálásra sem adott használható levélszöveget: "
        "alább egy sablonos vázlat, ezt egészítse ki.",
        "Sprogmodellen gav ingen brugbar brevtekst, heller ikke ved et enklere nyt forsøg: "
        "nedenfor er et skabelonudkast, som skal udfyldes.",
        "Das Sprachmodell lieferte keinen brauchbaren Brieftext, auch nicht bei einem "
        "einfacheren zweiten Versuch: unten steht ein Vorlagenentwurf zum Ergänzen."),
    "status_letter_template": (
        "Template only, not the requested letter: complete and check it before sending.",
        "Ez csak sablon, nem a kért levél: kiegészítés és ellenőrzés után küldhető el.",
        "Kun en skabelon, ikke det ønskede brev: udfyld og kontrollér den, før den sendes.",
        "Nur eine Vorlage, nicht der gewünschte Brief: vor dem Versand ergänzen und prüfen."),
    "letter_template_title": ("Letter (template – to be completed)",
                              "Levél (sablon – kiegészítendő)",
                              "Brev (skabelon – skal udfyldes)",
                              "Brief (Vorlage – zu ergänzen)"),
    "letter_template_salutation": ("Dear Sir or Madam,", "Tisztelt Címzett!", "Kære modtager",
                                   "Sehr geehrte Damen und Herren,"),
    "letter_template_items": ("Enclosed we send you: {items}.", "Mellékelten megküldjük: {items}.",
                              "Vedlagt sender vi: {items}.", "Anbei senden wir Ihnen: {items}."),
    "letter_template_plain": ("Enclosed we send you the requested material.",
                              "Mellékelten megküldjük a kért anyagot.",
                              "Vedlagt sender vi det ønskede materiale.",
                              "Anbei senden wir Ihnen die gewünschten Unterlagen."),
    "letter_template_contact": ("Should you have any questions, please contact us.",
                                "Kérdés esetén keressenek bennünket bizalommal.",
                                "Har De spørgsmål, er De velkommen til at kontakte os.",
                                "Bei Fragen stehen wir Ihnen gerne zur Verfügung."),
    "letter_template_closing": ("Kind regards,", "Üdvözlettel:", "Med venlig hilsen",
                                "Mit freundlichen Grüßen"),
    "letter_template_signer": ("[signer]", "[aláíró]", "[underskriver]", "[Unterzeichner]"),
    "letter_template_company": ("[company]", "[cég]", "[virksomhed]", "[Firma]"),
    "letter_findings_rule": (
        "The letter states every finding of the task ({n} checked by their identifiers)",
        "A levél a feladat minden megállapítását tartalmazza ({n} ellenőrizve az "
        "azonosítóik alapján)",
        "Brevet nævner alle opgavens konstateringer ({n} kontrolleret ud fra deres "
        "identifikatorer)",
        "Der Brief nennt alle Feststellungen der Aufgabe ({n} anhand ihrer Kennungen "
        "geprüft)"),
    "letter_findings_added": (
        "The letter writer left out findings of the task even when asked again; the code "
        "added them from the findings list (check the wording): {items}",
        "A levélíró újrakérésre is kihagyta a feladat egyes megállapításait; ezeket a kód "
        "a megállapításlistából pótolta (a megfogalmazást ellenőrizze): {items}",
        "Brevskriveren udelod nogle af opgavens konstateringer, også efter en ny "
        "anmodning; koden tilføjede dem fra listen over konstateringer (kontrollér "
        "formuleringen): {items}",
        "Der Briefschreiber hat Feststellungen der Aufgabe auch auf erneute Anfrage "
        "ausgelassen; der Code hat sie aus der Liste der Feststellungen ergänzt (bitte "
        "die Formulierung prüfen): {items}"),
    "letter_findings_missing": (
        "To check: the letter does not state these findings of the task: {items}. "
        "Complete it before sending.",
        "Ellenőrizendő: a levél nem tartalmazza a feladat ezen megállapításait: {items}. "
        "Küldés előtt egészítse ki.",
        "Skal kontrolleres: brevet nævner ikke disse konstateringer fra opgaven: {items}. "
        "Udfyld det, før det sendes.",
        "Zu prüfen: der Brief nennt diese Feststellungen der Aufgabe nicht: {items}. "
        "Ergänzen Sie ihn vor dem Versand."),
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
    "origin_restored": ("Taken over unchanged from the previous result: the refinement did "
                        "not ask to change it; {rows}.",
                        "Változatlanul átvéve az előző eredményből: a finomítás nem kérte a "
                        "módosítását; {rows}.",
                        "Overtaget uændret fra det forrige resultat: forfiningen bad ikke om "
                        "at ændre den; {rows}.",
                        "Unverändert aus dem vorherigen Ergebnis übernommen: die Verfeinerung "
                        "hat keine Änderung daran verlangt; {rows}."),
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
    "findings": ("Findings", "Megállapítások", "Konklusioner", "Feststellungen"),
    "finding": ("Finding", "Megállapítás", "Konklusion", "Feststellung"),
    "section": ("Section", "Szakasz", "Afsnit", "Abschnitt"),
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
    "kind_restored": ("taken over from the previous result", "az előző eredményből átvéve",
                      "overtaget fra det forrige resultat",
                      "aus dem vorherigen Ergebnis übernommen"),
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
    # AH2: the report's own deck
    "deck_items": ("{title}: {n} items", "{title}: {n} tétel", "{title}: {n} punkter",
                   "{title}: {n} Punkte"),
    "deck_point": ("Item", "Pont", "Punkt", "Punkt"),
    "deck_details": ("Details", "Részletek", "Detaljer", "Details"),
    "deck_context": ("Background", "Háttér", "Baggrund", "Hintergrund"),
    "chart_highest": ("Highest: {label} ({value})", "Legnagyobb: {label} ({value})",
                      "Højest: {label} ({value})", "Höchster Wert: {label} ({value})"),
    "chart_lowest": ("Lowest: {label} ({value})", "Legkisebb: {label} ({value})",
                     "Lavest: {label} ({value})", "Niedrigster Wert: {label} ({value})"),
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
    "assumed_basis": (
        "{question} Assumed answer: {answer} (as the request or the documents state it: "
        "“{basis}”)",
        "{question} Feltételezett válasz: {answer} (a kérés vagy a dokumentumok szerint: "
        "„{basis}”)",
        "{question} Antaget svar: {answer} (som anmodningen eller dokumenterne angiver det: "
        "\"{basis}\")",
        "{question} Angenommene Antwort: {answer} (so wie es die Anfrage oder die Dokumente "
        "angeben: „{basis}“)"),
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
    # 41/1 (UC14 .58: the 380 000 Ft of the price list): a failed total names its figures
    "control_file_total_off": (
        "{where}: the data rows add up to the file's own total row (the rows give {rows}, "
        "the total row {total}, difference {difference})",
        "{where}: az adatsorok összege megegyezik a fájl saját végösszegsorával (a sorok "
        "összege {rows}, a végösszegsor {total}, eltérés {difference})",
        "{where}: datarækkerne summerer til filens egen totalrække (rækkerne giver {rows}, "
        "totalrækken {total}, forskel {difference})",
        "{where}: die Datenzeilen ergeben die eigene Summenzeile der Datei (die Zeilen "
        "ergeben {rows}, die Summenzeile {total}, Differenz {difference})"),
    # R-K6: the engine's checks of what the result holds
    # 42/5 (AE10): rows with a summary word that the figures did not confirm
    "control_summary_suspect": (
        "{where}: no row that looks like a subtotal or total (source rows {rows}) is "
        "counted as a record",
        "{where}: egyetlen rész- vagy végösszegnek látszó sor (forrássorok: {rows}) sem "
        "számít adatsornak",
        "{where}: ingen række, der ligner en subtotal eller total (kilderækker {rows}), "
        "tælles som en post",
        "{where}: keine Zeile, die wie eine Zwischen- oder Gesamtsumme aussieht "
        "(Quellzeilen {rows}), wird als Datensatz gezählt"),
    "control_prose_period": (
        "The prose percentage for {name} agrees with the result table ({said}; table: {values})",
        "A(z) {name} sz\u00f6veges sz\u00e1zal\u00e9ka megegyezik az eredm\u00e9nyt\u00e1bl\u00e1val "
        "({said}; t\u00e1bl\u00e1zat: {values})",
        "Procenten i teksten for {name} stemmer med resultattabellen "
        "({said}; tabel: {values})",
        "Der Prozentwert im Text f\u00fcr {name} stimmt mit der Ergebnistabelle \u00fcberein "
        "({said}; Tabelle: {values})"),
    "control_period_mended": (
        "Sheet-period figures were replaced from the file's own total row ({items})",
        "A lapid\u0151szak sz\u00e1mai a f\u00e1jl saj\u00e1t v\u00e9g\u00f6sszegsora alapj\u00e1n jav\u00edtva lettek ({items})",
        "Arkperiodens tal blev rettet ud fra filens egen totalr\u00e6kke ({items})",
        "Die Blattperioden-Zahlen wurden anhand der eigenen Gesamtzeile der Datei korrigiert "
        "({items})"),
    # 44/3 (AF4): a sheet's row of the result against the sheet's own total row
    "control_period_total": (
        "{table}: the rows that stand for a sheet give the figures of the sheet's own "
        "total row (differing: {items})",
        "{table}: a lapokat képviselő sorok a lap saját végösszegsorának (Összeredmény) "
        "számait adják (eltér: {items})",
        "{table}: rækkerne, der står for et ark, giver tallene fra arkets egen totalrække "
        "(afviger: {items})",
        "{table}: die Zeilen, die für ein Blatt stehen, geben die Zahlen der eigenen "
        "Summenzeile des Blatts wieder (abweichend: {items})"),
    "control_period_base": (
        "{table}: a change of the current part year is computed against the same period "
        "of the earlier year, not its full year (against the full year: {items})",
        "{table}: a tárgyév változását az előző év azonos időszakához méri, nem a teljes "
        "évhez (a teljes évhez mérve: {items})",
        "{table}: ændringen i det løbende delår beregnes mod samme periode året før, ikke "
        "hele året (mod hele året: {items})",
        "{table}: die Veränderung des laufenden Teiljahres wird am gleichen Zeitraum des "
        "Vorjahres gemessen, nicht am ganzen Jahr (am ganzen Jahr: {items})"),
    # 45/2 (AG2): figure columns sharing one header, no year or period named
    "control_period_unsure": (
        "{table}: the year and period of each figure column of the sheets the rows stand "
        "for can be read from the file (columns without a year: {items})",
        "{table}: a lapok számoszlopainak éve és időszaka kiolvasható a fájlból (év nélküli "
        "oszlopok: {items})",
        "{table}: året og perioden for hver talkolonne i arkene kan læses i filen "
        "(kolonner uden år: {items})",
        "{table}: Jahr und Zeitraum jeder Zahlenspalte der Blätter sind aus der Datei "
        "ablesbar (Spalten ohne Jahr: {items})"),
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
    "control_quantity_price": (
        "{table}: quantity and unit price are bound to their own columns in all rows "
        "({rows} suspicious rows in {quantity} / {price})",
        "{table}: a mennyiség és az egységár minden sorban a saját oszlopához kötődik "
        "({rows} gyanús sor: {quantity} / {price})",
        "{table}: antal og enhedspris er knyttet til deres egne kolonner i alle rækker "
        "({rows} mistænkelige rækker i {quantity} / {price})",
        "{table}: Menge und Einzelpreis sind in jeder Zeile ihren Spalten zugeordnet "
        "({rows} verdächtige Zeilen in {quantity} / {price})"),
    # AG1 (asked_amounts.py): a net or gross amount the request names
    "control_asked_gross": (
        "The result gives the gross amount the request asks for",
        "Az eredmény megadja a kérésben kért bruttó összeget",
        "Resultatet angiver det bruttobeløb, som anmodningen beder om",
        "Das Ergebnis nennt den in der Anfrage verlangten Bruttobetrag"),
    "control_asked_net": (
        "The result gives the net amount the request asks for",
        "Az eredmény megadja a kérésben kért nettó összeget",
        "Resultatet angiver det nettobeløb, som anmodningen beder om",
        "Das Ergebnis nennt den in der Anfrage verlangten Nettobetrag"),
    "control_asked_gross_part": (
        "The result gives the gross amount the request asks for of every document ({n} of "
        "{of} documents without it)",
        "Az eredmény minden dokumentumra megadja a kérésben kért bruttó összeget ({of} "
        "dokumentumból {n} nélküle)",
        "Resultatet angiver det bruttobeløb, som anmodningen beder om, for hvert dokument "
        "({n} af {of} dokumenter uden det)",
        "Das Ergebnis nennt den in der Anfrage verlangten Bruttobetrag für jedes Dokument "
        "({n} von {of} Dokumenten ohne ihn)"),
    "control_asked_net_part": (
        "The result gives the net amount the request asks for of every document ({n} of "
        "{of} documents without it)",
        "Az eredmény minden dokumentumra megadja a kérésben kért nettó összeget ({of} "
        "dokumentumból {n} nélküle)",
        "Resultatet angiver det nettobeløb, som anmodningen beder om, for hvert dokument "
        "({n} af {of} dokumenter uden det)",
        "Das Ergebnis nennt den in der Anfrage verlangten Nettobetrag für jedes Dokument "
        "({n} von {of} Dokumenten ohne ihn)"),
    # AI1 (asked_amounts.py): the code's amounts agree, and the ones added at their minimum
    "control_amounts_agree": (
        "Every document's net + VAT = gross ({n} of {of} documents differ)",
        "Minden dokumentumnál nettó + ÁFA = bruttó ({of} dokumentumból {n} eltér)",
        "For hvert dokument er netto + moms = brutto ({n} af {of} dokumenter afviger)",
        "Bei jedem Dokument ist Netto + MwSt. = Brutto ({n} von {of} Dokumenten weichen "
        "ab)"),
    # the administrator's VAT rates (vat.py, asked_amounts.py)
    "control_vat_rates_listed": (
        "Every document's VAT rate is in the administrator's VAT rate table ({n} of {of} "
        "documents not)",
        "Minden dokumentum ÁFA-kulcsa szerepel az admin kulcstáblájában ({of} dokumentumból "
        "{n} nem)",
        "Hvert dokuments momssats findes i administratorens momstabel ({n} af {of} "
        "dokumenter ikke)",
        "Der MwSt.-Satz jedes Dokuments steht in der Tabelle des Administrators ({n} von "
        "{of} Dokumenten nicht)"),
    "control_amounts_minimum": (
        "{n} document(s) write an amount as a minimum (\u201cfrom\u201d): the totals add it "
        "at its minimum, so they are at least these (column \u201cOf it, at least\u201d)",
        "{n} dokumentum minimumként (\u201e-tól\u201d) ír összeget: az összesítés a "
        "minimummal számol, a végösszeg tehát legalább ennyi (\u201eEbből legalább\u201d "
        "oszlop)",
        "{n} dokument(er) angiver et beløb som minimum (\u00bbfra\u00ab): summerne medregner "
        "det med minimum, de er altså mindst disse (kolonnen \u00bbHeraf mindst\u00ab)",
        "{n} Dokument(e) nennen einen Betrag als Mindestbetrag (\u201eab\u201c): die Summen "
        "zählen ihn mit dem Mindestbetrag, sie sind also mindestens so hoch (Spalte "
        "\u201eDavon mindestens\u201c)"),
    # W2: a ranking, breakdown or summary left without a row
    "control_empty_result": (
        "{table}: the table has rows (the source tables have data, yet every row was "
        "filtered out)",
        "{table}: a táblának vannak sorai (a forrástáblákban van adat, mégis minden sor "
        "kiszűrődött)",
        "{table}: tabellen har rækker (kildetabellerne har data, men alle rækker blev "
        "filtreret fra)",
        "{table}: die Tabelle hat Zeilen (die Quelltabellen enthalten Daten, dennoch wurde "
        "jede Zeile herausgefiltert)"),
    # AL7 (.69): a list asked for, and no table of the result holds a row of data
    "control_empty_list": (
        "{table}: the request asks for a list, and the result holds items (every table of "
        "it is empty or only says that nothing was found: check whether none really applies)",
        "{table}: a kérés listát kér, és az eredményben vannak tételek (minden táblája üres, "
        "vagy csak azt mondja, hogy nincs találat: ellenőrizendő, valóban egy sem felel-e "
        "meg)",
        "{table}: anmodningen beder om en liste, og resultatet indeholder elementer (alle "
        "dets tabeller er tomme eller siger kun, at intet blev fundet: kontrollér, om "
        "ingen virkelig er relevante)",
        "{table}: die Anfrage verlangt eine Liste, und das Ergebnis enthält Elemente (jede "
        "seiner Tabellen ist leer oder sagt nur, dass nichts gefunden wurde: prüfen, ob "
        "wirklich keines zutrifft)"),
    "control_source_unread": (
        "{source}: the requested source gave no readable row",
        "{source}: a kért forrásból egyetlen sor sem volt beolvasható",
        "{source}: den anmodede kilde gav ingen læsbare rækker",
        "{source}: aus der angeforderten Quelle war keine Zeile lesbar"),
    "control_source_unread_note": (
        "{source}: no row was readable, but no step used the source",
        "{source}: egyetlen sor sem volt olvasható, de a terv nem használta ezt a forrást",
        "{source}: ingen rækker kunne læses, men ingen trin brugte kilden",
        "{source}: keine Zeile war lesbar, aber kein Schritt verwendete diese Quelle"),
    "control_rank_total": (
        "{table}: the total row gets no rank in the column \u201c{column}\u201d",
        "{table}: az összesítő sor nem kap rangot a(z) \u201e{column}\u201d oszlopban",
        "{table}: totalrækken får ingen rang i kolonnen \u00bb{column}\u00ab",
        "{table}: die Summenzeile erhält in der Spalte \u201e{column}\u201c keinen Rang"),
    "control_rank_order": (
        "{table}: the ranks in the column \u201c{column}\u201d follow the values (higher "
        "first, a tie shares its rank)",
        "{table}: a(z) \u201e{column}\u201d oszlop rangjai követik az értékeket (a nagyobb "
        "az első, holtversenynél azonos rang)",
        "{table}: rangene i kolonnen \u00bb{column}\u00ab følger værdierne (højest først, "
        "ved lighed samme rang)",
        "{table}: die Ränge in der Spalte \u201e{column}\u201c folgen den Werten (höchster "
        "zuerst, bei Gleichstand derselbe Rang)"),
    "control_fan_out": (
        "{table}: no source row is counted more than once ({n} rows, the source tables "
        "{source} together)",
        "{table}: egyetlen forrássor sem számít többször ({n} sor, a forrástáblák együtt "
        "{source} sorosak)",
        "{table}: ingen kilderække tælles mere end én gang ({n} rækker, kildetabellerne "
        "{source} tilsammen)",
        "{table}: keine Quellzeile zählt mehrfach ({n} Zeilen, die Quelltabellen zusammen "
        "{source})"),
    # AJ2 (repeated_rows.py): the rows a query repeated, taken out by the box; the same
    # item held by two files
    "control_repeats_removed": (
        "{table}: every item is one row (the box took out {n} rows the calculation had "
        "repeated: {items})",
        "{table}: minden tétel egy sorban szerepel (a doboz kivett {n} sort, amelyet a "
        "számítás megismételt: {items})",
        "{table}: hver post står i én række (boksen fjernede {n} rækker, som beregningen "
        "havde gentaget: {items})",
        "{table}: jeder Posten steht in einer Zeile (die Box hat {n} Zeilen entfernt, die "
        "die Berechnung wiederholt hatte: {items})"),
    "control_repeats_files": (
        "{table}: no item is listed twice ({n} rows are the same item in two files, one may "
        "restate the other: {items})",
        "{table}: egyik tétel sem szerepel kétszer ({n} sor ugyanaz a tétel két fájlban, az "
        "egyik megismételheti a másikat: {items})",
        "{table}: ingen post står to gange ({n} rækker er den samme post i to filer, den ene "
        "kan gentage den anden: {items})",
        "{table}: kein Posten steht doppelt ({n} Zeilen sind derselbe Posten in zwei "
        "Dateien, die eine kann die andere wiederholen: {items})"),
    "control_record_reference": (
        "{table}: could not verify the source entry number for {n} row(s).",
        "{table}: {n} sor forrásbeli bejegyzésszáma nem igazolható.",
        "{table}: kildens postnummer kunne ikke bekræftes for {n} række(r).",
        "{table}: Bei {n} Zeile(n) ließ sich die Eintragsnummer der Quelle nicht bestätigen."),
    "control_measure_unit": (
        "{table}: {n} row(s) show a currency instead of the source's unit of measure.",
        "{table}: {n} sorban a forrás mértékegysége helyett pénznem szerepel.",
        "{table}: {n} række(r) viser en valuta i stedet for kildens måleenhed.",
        "{table}: In {n} Zeile(n) steht eine Währung statt der Maßeinheit aus der Quelle."),
    "control_description_key": (
        "{table}: {n} row(s) show an internal key instead of a description.",
        "{table}: {n} sorban leírás helyett belső kulcs szerepel.",
        "{table}: {n} række(r) viser en intern nøgle i stedet for en beskrivelse.",
        "{table}: In {n} Zeile(n) steht ein interner Schlüssel statt einer Beschreibung."),
    "control_answer_language": (
        "Some of the result appears to be written in a language other than the requested one.",
        "Az eredmény egy része a kérttől eltérő nyelvűnek tűnik.",
        "En del af resultatet ser ud til at være skrevet på et andet sprog end det ønskede.",
        "Ein Teil des Ergebnisses scheint nicht in der gewünschten Sprache verfasst zu sein."),
    "control_observation_coverage": (
        "The summary may omit concrete observations from the latest notes for {n} subject(s).",
        "Az összefoglalóból {n} érintettnél hiányozhatnak a legfrissebb jegyzet konkrét megállapításai.",
        "Resuméet kan mangle konkrete observationer fra de seneste notater for {n} person(er).",
        "In der Zusammenfassung könnten bei {n} Person(en) konkrete Beobachtungen aus den neuesten Notizen fehlen."),
    "control_source_gaps": (
        "{table}: every row of the column \u201c{column}\u201d names its source ({n} of {of} "
        "rows are empty)",
        "{table}: a(z) \u201e{column}\u201d oszlop minden sorában van forrás ({of} sorból {n} "
        "üres)",
        "{table}: hver række i kolonnen \u00bb{column}\u00ab angiver sin kilde ({n} af {of} "
        "rækker er tomme)",
        "{table}: jede Zeile der Spalte \u201e{column}\u201c nennt ihre Quelle ({n} von {of} "
        "Zeilen sind leer)"),
    # X43, X44: the output rows' items (item_checks.py)
    "control_item_expiry": (
        "{table}: every row that names an item expired before the reference date or "
        "expiring within the period states its expiry (stated without it: {items})",
        "{table}: minden sor, amely a referencia-dátum előtt lejárt vagy az időszak alatt "
        "lejáró tételt nevez meg, jelzi a lejáratot (lejárat nélkül szerepel: {items})",
        "{table}: hver række, der nævner et element, som er udløbet før referencedatoen "
        "eller udløber i perioden, angiver udløbet (nævnt uden det: {items})",
        "{table}: jede Zeile, die ein vor dem Stichtag abgelaufenes oder im Zeitraum "
        "ablaufendes Element nennt, gibt den Ablauf an (ohne ihn genannt: {items})"),
    "control_threshold": (
        "{table}: every verdict of the column \u201c{column}\u201d agrees with its figures "
        "({items})",
        "{table}: a(z) \u201e{column}\u201d oszlop minden ítélete egyezik a saját számaival "
        "({items})",
        "{table}: hver vurdering i kolonnen \u00bb{column}\u00ab stemmer med sine tal "
        "({items})",
        "{table}: jede Bewertung der Spalte \u201e{column}\u201c stimmt mit ihren Zahlen "
        "überein ({items})"),
    "control_item_unnamed": (
        "{table}: every item expired before the reference date or expiring within the "
        "period is named in the result where its holder is (not named: {items})",
        "{table}: minden, a referencia-dátum előtt lejárt vagy az időszak alatt lejáró "
        "tétel szerepel az eredményben ott, ahol a birtokosa (nem szerepel: {items})",
        "{table}: hvert element, der er udløbet før referencedatoen eller udløber i "
        "perioden, er nævnt i resultatet, hvor dets indehaver er (ikke nævnt: {items})",
        "{table}: jedes vor dem Stichtag abgelaufene oder im Zeitraum ablaufende Element "
        "wird im Ergebnis dort genannt, wo sein Inhaber steht (nicht genannt: {items})"),
    "control_item_conflict": (
        "{table}: the rows of one item agree in the column \u201c{column}\u201d "
        "(contradicting rows: {items})",
        "{table}: ugyanannak a tételnek a sorai egyeznek a(z) \u201e{column}\u201d oszlopban "
        "(egymásnak ellentmondó sorok: {items})",
        "{table}: rækkerne for samme element stemmer overens i kolonnen \u00bb{column}\u00ab "
        "(modstridende rækker: {items})",
        "{table}: die Zeilen desselben Elements stimmen in der Spalte \u201e{column}\u201c "
        "überein (widersprüchliche Zeilen: {items})"),
    "control_item_repeat": (
        "{table}: no row repeats another in every column (repeated rows: {n}, naming {items})",
        "{table}: egyik sor sem ismétel meg teljesen egy másikat (ismétlődő sorok: {n}, "
        "ezekkel: {items})",
        "{table}: ingen række gentager en anden i alle kolonner (gentagne rækker: {n}, "
        "med {items})",
        "{table}: keine Zeile wiederholt eine andere in allen Spalten (wiederholte Zeilen: "
        "{n}, mit {items})"),
    # 52/3 (AJ3): the rows with no key are no group of their own (group_checks.py)
    "control_empty_group": (
        "{table}: the rows with no \u201c{column}\u201d form no group of their own ({n} rows of "
        "the file have none; the engine marked their row as not given)",
        "{table}: a(z) \u201e{column}\u201d nélküli sorok nem alkotnak külön csoportot (a fájl "
        "{n} sorában nincs megadva; a rendszer a sorukat \u201enincs megadva\u201d jelöléssel "
        "látta el)",
        "{table}: rækkerne uden \u00bb{column}\u00ab danner ikke en egen gruppe ({n} rækker i "
        "filen mangler den; systemet har markeret deres række som ikke angivet)",
        "{table}: die Zeilen ohne \u201e{column}\u201c bilden keine eigene Gruppe ({n} Zeilen "
        "der Datei haben keinen Wert; das System hat ihre Zeile als nicht angegeben "
        "markiert)"),
    "control_group_inherited": (
        "{table}: the group of the rows with no \u201c{group}\u201d takes no value of another "
        "group in the column \u201c{column}\u201d (taken: {items}; the engine emptied it)",
        "{table}: a(z) \u201e{group}\u201d nélküli sorok csoportja nem kapja meg egy másik "
        "csoport értékét a(z) \u201e{column}\u201d oszlopban (átvett érték: {items}; a "
        "rendszer törölte)",
        "{table}: gruppen af rækker uden \u00bb{group}\u00ab får ingen værdi fra en anden gruppe "
        "i kolonnen \u00bb{column}\u00ab (overtaget: {items}; systemet har fjernet den)",
        "{table}: die Gruppe der Zeilen ohne \u201e{group}\u201c übernimmt keinen Wert einer "
        "anderen Gruppe in der Spalte \u201e{column}\u201c (übernommen: {items}; das System hat "
        "ihn entfernt)"),
    # AJ9: one company under two spellings of the tables compared (company_names.py)
    "control_name_variant": (
        "{table}: a company the compared tables spell differently is one company in the "
        "result (shown as two: {items})",
        "{table}: az összevetett táblákban eltérően írt cég az eredményben egy cégként "
        "szerepel (két cégként szerepel: {items})",
        "{table}: en virksomhed, som de sammenholdte tabeller staver forskelligt, er én "
        "virksomhed i resultatet (vist som to: {items})",
        "{table}: ein Unternehmen, das die verglichenen Tabellen unterschiedlich schreiben, "
        "ist im Ergebnis ein Unternehmen (als zwei geführt: {items})"),
    "control_item_mislabel": (
        "{table}: an item that expires within the period is not called expired ({items})",
        "{table}: a projekt alatt lejáró tétel nem szerepel lejártként ({items})",
        "{table}: et element, der udløber i perioden, kaldes ikke udløbet ({items})",
        "{table}: ein im Zeitraum ablaufendes Element wird nicht als abgelaufen bezeichnet "
        "({items})"),
    "control_item_latest": (
        "{table}: an item with more dated records is judged by its latest record "
        "(taken from an earlier one: {items})",
        "{table}: a több dátumozott irattal rendelkező tételt a legutolsó irata alapján "
        "ítéli meg (korábbi iratból vett dátum: {items})",
        "{table}: et element med flere daterede dokumenter vurderes efter det seneste "
        "(taget fra et tidligere: {items})",
        "{table}: ein Element mit mehreren datierten Unterlagen wird nach der neuesten "
        "beurteilt (aus einer früheren übernommen: {items})"),
    # AL4 (.69): a renewed item still called expired or due
    "control_item_superseded": (
        "{table}: an item whose latest record is still valid is not called expired or due "
        "({items})",
        "{table}: a legutolsó irata szerint még érvényes tétel nem szerepel lejártként vagy "
        "esedékesként ({items})",
        "{table}: et element, hvis seneste dokument stadig er gyldigt, kaldes ikke udløbet "
        "eller forfaldent ({items})",
        "{table}: ein Element, dessen neueste Unterlage noch gültig ist, wird nicht als "
        "abgelaufen oder fällig bezeichnet ({items})"),
    "control_due_missing": (
        "{table}: every source item due in the requested period is listed (left out: {items})",
        "{table}: a kért időszakban esedékes minden forrástétel szerepel "
        "(kimaradt: {items})",
        "{table}: alle kildeelementer, der forfalder i den anmodede periode, er med "
        "(udeladt: {items})",
        "{table}: jedes im angeforderten Zeitraum fällige Quellelement ist enthalten "
        "(ausgelassen: {items})"),
    "control_due_mended": (
        "{table}: wrong due dates were replaced from the source ({items})",
        "{table}: a hibás esedékességeket a forrás alapján javítottuk ({items})",
        "{table}: forkerte forfaldsdatoer blev rettet ud fra kilden ({items})",
        "{table}: falsche Fälligkeitstermine wurden anhand der Quelle korrigiert ({items})"),
    "control_prose_count": (
        "the prose count {claim} disagrees with a result table",
        "a sz\u00f6veges {claim} darabsz\u00e1m elt\u00e9r az eredm\u00e9nyt\u00e1bl\u00e1t\u00f3l",
        "det tekstlige antal {claim} afviger fra en resultattabel",
        "die Textangabe {claim} weicht von einer Ergebnistabelle ab"),
    "control_return_categories_unmapped": (
        "{table}: custom return-reason categories were not overwritten; the built-in vocabulary does not cover {items}",
        "{table}: az egyedi visszaküldési kategóriákat nem írtuk felül; a beépített szótár nem fedi le ezeket: {items}",
        "{table}: tilpassede returarsager blev ikke overskrevet; det indbyggede ordforråd dækker ikke {items}",
        "{table}: benutzerdefinierte Rücksendegründe wurden nicht überschrieben; der Wortschatz deckt {items} nicht ab"),
    "control_return_categories_mended": (
        "{table}: return-reason categories were recomputed from the source rows",
        "{table}: a visszak\u00fcld\u00e9si okok kateg\u00f3ri\u00e1t a forr\u00e1ssorokb\u00f3l \u00fajrasz\u00e1moltuk",
        "{table}: returarsagskategorier blev genberegnet ud fra kilder\u00e6kkerne",
        "{table}: die Kategorien der R\u00fccksendegr\u00fcnde wurden aus den Quelldaten neu berechnet"),
    "control_due_stale": (
        "{table}: an item superseded by a newer record is not marked due ({items})",
        "{table}: az újabb irat által felülírt tétel nem szerepel esedékesként ({items})",
        "{table}: et element, der er erstattet af en nyere post, er ikke markeret forfaldent "
        "({items})",
        "{table}: ein durch einen neueren Datensatz ersetztes Element ist nicht fällig "
        "markiert ({items})"),
    "control_tolerance_missing": (
        "{table}: every item whose document writes a deviation beyond its tolerance is named "
        "(left out: {items})",
        "{table}: minden tétel szerepel, amelynek dokumentuma tűrésen kívüli eltérést ír "
        "(kimaradt: {items})",
        "{table}: alle elementer, hvis dokument angiver en afvigelse uden for tolerancen, er "
        "nævnt (udeladt: {items})",
        "{table}: jedes Element, dessen Unterlage eine Abweichung außerhalb der Toleranz "
        "angibt, ist genannt (ausgelassen: {items})"),
    "control_tolerance_detail": (
        "{table}: out-of-tolerance rows state the signed deviation and tolerance ({items})",
        "{table}: a tűrésen kívüli sor feltünteti az előjeles eltérést és a tűrést ({items})",
        "{table}: rækker uden for tolerancen angiver afvigelsen og tolerancen ({items})",
        "{table}: Zeilen außerhalb der Toleranz nennen Abweichung und Toleranz ({items})"),
    "control_tolerance_pass": (
        "{table}: the verdict and exception flag must agree with the measured deviation ({items})",
        "{table}: a minősítésnek és a tűrésen kívüli jelölésnek egyeznie kell a mért eltéréssel ({items})",
        "{table}: vurderingen og markeringen skal stemme overens med den målte afvigelse ({items})",
        "{table}: Bewertung und Kennzeichnung müssen zur gemessenen Abweichung passen ({items})"),
    "control_tolerance_mended": (
        "{table}: exception rows or verdicts were corrected from the measured deviation ({items})",
        "{table}: a tűrésen kívüli sorokat vagy minősítéseket a mért eltérés alapján javítottuk ({items})",
        "{table}: afvigelsesrækker eller vurderinger blev rettet ud fra den målte afvigelse ({items})",
        "{table}: Zeilen mit Abweichungen oder Bewertungen wurden anhand der Messung korrigiert ({items})"),
    "control_prose_item": (
        "{table}: report prose names identifiers not present in its table ({items})",
        "{table}: a jelent\u00e9s sz\u00f6vege olyan azonos\u00edt\u00f3kat nevez meg, amelyek a t\u00e1bl\u00e1ban "
        "nincsenek ({items})",
        "{table}: rapportteksten n\u00e6vner id'er, som ikke findes i tabellen ({items})",
        "{table}: der Berichtstext nennt Kennungen, die in der Tabelle fehlen ({items})"),
    "control_item_renewed": (
        "{table}: an item renewed later is judged by its latest record (taken from an "
        "earlier one: {items})",
        "{table}: a később megújított tételt a legutolsó irata alapján ítéli meg (korábbi "
        "iratból vett dátum: {items})",
        "{table}: et senere fornyet element vurderes efter det seneste dokument (taget fra "
        "et tidligere: {items})",
        "{table}: ein später erneuertes Element wird nach der neuesten Unterlage beurteilt "
        "(aus einer früheren übernommen: {items})"),
    "control_item_renewed_dropped": (
        "{table}: no row is an item renewed beyond the request's period (the box left out: "
        "{items})",
        "{table}: egyik sor sem a kérés időszakán túl megújított tétel (a box kivette: "
        "{items})",
        "{table}: ingen række er et element fornyet ud over anmodningens periode (boksen "
        "udelod: {items})",
        "{table}: keine Zeile ist ein über den Zeitraum der Anfrage hinaus erneuertes "
        "Element (die Box hat entfernt: {items})"),
    "control_window_missing": (
        "{table}: every item of the sources whose validity ends within the request's period "
        "is listed ({window}, until {end}; left out: {items})",
        "{table}: a forrásokban szereplő minden, a kérés időszakán belül lejáró tétel "
        "szerepel ({window}, {end}-ig; kimaradt: {items})",
        "{table}: alle elementer i kilderne, hvis gyldighed udløber i anmodningens periode, "
        "er med ({window}, til {end}; udeladt: {items})",
        "{table}: alle Elemente der Quellen, deren Gültigkeit im Zeitraum der Anfrage endet, "
        "sind aufgeführt ({window}, bis {end}; ausgelassen: {items})"),
    "control_window_mended": (
        "{table}: the source records missing from the period were appended to the result "
        "({items})",
        "{table}: a forrás alapján kiegészítettük az időszakból kimaradt sorokat ({items})",
        "{table}: kildeposterne, der manglede i perioden, blev tilføjet til resultatet ({items})",
        "{table}: die im Zeitraum fehlenden Quelldatensätze wurden dem Ergebnis hinzugefügt ({items})"),
    "control_window_beyond_mended": (
        "{table}: rows after the requested period were removed from the result ({items})",
        "{table}: a kért időszak utáni sorokat kivettük az eredményből ({items})",
        "{table}: rækker efter den anmodede periode blev fjernet fra resultatet ({items})",
        "{table}: Zeilen nach dem angeforderten Zeitraum wurden aus dem Ergebnis entfernt ({items})"),
    "control_window_beyond": (
        "{table}: every row falls within the request's period ({window}, until {end}; rows "
        "after it: {items})",
        "{table}: minden sor a kérés időszakán belül van ({window}, {end}-ig; utána "
        "következő sorok: {items})",
        "{table}: alle rækker ligger inden for anmodningens periode ({window}, til {end}; "
        "rækker efter den: {items})",
        "{table}: alle Zeilen liegen im Zeitraum der Anfrage ({window}, bis {end}; Zeilen "
        "danach: {items})"),
    "control_window_order": (
        "{table}: the rows are in the order of the column \u201c{column}\u201d",
        "{table}: a sorok a(z) \u201e{column}\u201d oszlop szerint rendezettek",
        "{table}: rækkerne er sorteret efter kolonnen \u00bb{column}\u00ab",
        "{table}: die Zeilen sind nach der Spalte \u201e{column}\u201c sortiert"),
    "control_window_sorted": (
        "{table}: the box put the rows in the order of the column \u201c{column}\u201d",
        "{table}: a box a sorokat a(z) \u201e{column}\u201d oszlop szerint rendezte",
        "{table}: boksen sorterede rækkerne efter kolonnen \u00bb{column}\u00ab",
        "{table}: die Box hat die Zeilen nach der Spalte \u201e{column}\u201c sortiert"),
    "control_compare_verdict": (
        "{table}: the column \u201c{column}\u201d agrees with the compared values written "
        "in one form (contradicting rows: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlop egyezik az egységes formára hozott "
        "összevetett értékekkel (ellentmondó sorok: {items})",
        "{table}: kolonnen \u00bb{column}\u00ab stemmer med de sammenlignede værdier skrevet "
        "ens (modstridende rækker: {items})",
        "{table}: die Spalte \u201e{column}\u201c stimmt mit den einheitlich geschriebenen "
        "verglichenen Werten überein (widersprüchliche Zeilen: {items})"),
    "control_compare_source": (
        "{table}: the column \u201c{column}\u201d holds what the documents write on the "
        "line of each row (other value: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlopban az áll, amit a dokumentum a sor "
        "sorában ír (eltérő érték: {items})",
        "{table}: kolonnen \u00bb{column}\u00ab indeholder det, dokumenterne skriver på "
        "rækkens linje (anden værdi: {items})",
        "{table}: die Spalte \u201e{column}\u201c enthält, was die Dokumente in der Zeile "
        "jeder Reihe schreiben (anderer Wert: {items})"),
    "control_reference_price": (
        "{table}: the new-price column \u201c{column}\u201d holds the dated price-list value "
        "(other value: {items})",
        "{table}: az \u201e{column}\u201d oszlopban a dátumozott árlista új ára szerepel "
        "(eltérő érték: {items})",
        "{table}: kolonnen \u00bb{column}\u00ab indeholder den nye pris fra den daterede prisliste "
        "(anden værdi: {items})",
        "{table}: die Spalte \u201e{column}\u201c enthält den neuen Preis der datierten "
        "Preisliste (anderer Wert: {items})"),
    "control_compare_all_differ": (
        "{table}: a difference marked in every row of the column \u201c{column}\u201d "
        "({n} rows) is backed by comparable values",
        "{table}: a(z) \u201e{column}\u201d oszlop minden sorában ({n} sor) jelölt eltérést "
        "összevethető értékek támasztják alá",
        "{table}: en forskel markeret i alle rækker i kolonnen \u00bb{column}\u00ab "
        "({n} rækker) understøttes af sammenlignelige værdier",
        "{table}: eine in jeder Zeile der Spalte \u201e{column}\u201c ({n} Zeilen) markierte "
        "Abweichung ist durch vergleichbare Werte belegt"),
    "control_identifier_cut": (
        "{table}: identifiers are written whole, letters included (cut: {items})",
        "{table}: az azonosítók betűkkel együtt, egészben szerepelnek (megcsonkítva: {items})",
        "{table}: identifikatorer er skrevet hele, med bogstaver (afkortet: {items})",
        "{table}: Kennungen sind vollständig geschrieben, samt Buchstaben (abgeschnitten: "
        "{items})"),
    "control_identifier_forms": (
        "{table}: the sources write their identifiers in the same form, or the difference is "
        "said and makes no gap ({items})",
        "{table}: a források azonos formában írják az azonosítókat, vagy a különbség ki van "
        "mondva, és nem csinál hiányt ({items})",
        "{table}: kilderne skriver deres identifikatorer i samme form, eller forskellen er "
        "nævnt og skaber ingen mangler ({items})",
        "{table}: die Quellen schreiben ihre Kennungen in derselben Form, oder der "
        "Unterschied ist genannt und macht keine Lücke ({items})"),
    # 53/1 (AK2, AK5): every item judged alike, one looked-up value in every row
    "control_uniform_verdict": (
        "{table}: not every item is judged \u201c{value}\u201d in the column "
        "\u201c{column}\u201d ({n} rows alike: the comparison matched none of them)",
        "{table}: nem minden tétel ítélete \u201e{value}\u201d a(z) \u201e{column}\u201d "
        "oszlopban ({n} azonos sor: az összevetés egyik tételt sem párosította)",
        "{table}: ikke alle elementer vurderes \u00bb{value}\u00ab i kolonnen "
        "\u00bb{column}\u00ab ({n} ens rækker: sammenligningen matchede ingen af dem)",
        "{table}: nicht jedes Element wird in der Spalte \u201e{column}\u201c mit "
        "\u201e{value}\u201c beurteilt ({n} gleiche Zeilen: der Abgleich hat keines "
        "zugeordnet)"),
    "control_uniform_lookup": (
        "{table}: each row holds its own value in the column \u201c{column}\u201d, not "
        "\u201c{value}\u201d in every row (the source gives: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlopban minden sor a saját értékét kapja, nem "
        "mindegyik ezt: \u201e{value}\u201d (a forrás szerint: {items})",
        "{table}: hver række har sin egen værdi i kolonnen \u00bb{column}\u00ab, ikke "
        "\u00bb{value}\u00ab i alle (kilden angiver: {items})",
        "{table}: jede Zeile hat in der Spalte \u201e{column}\u201c ihren eigenen Wert, nicht "
        "\u201e{value}\u201c in allen (laut Quelle: {items})"),
    "control_clear_trimmed": (
        "{table}: the {n} rows of items with nothing wrong were left out of the list",
        "{table}: a probléma nélküli tételek {n} sora kimaradt a listából",
        "{table}: de {n} rækker for elementer uden problem er udeladt fra listen",
        "{table}: die {n} Zeilen von Elementen ohne Problem wurden aus der Liste "
        "herausgenommen"),
    "control_limit_mended": (
        "{table}: {n} source-proven policy-limit row(s) were added ({source})",
        "{table}: {n} forrásból bizonyított korlát-túllépési sort pótoltunk ({source})",
        "{table}: {n} kildebeviste grænseoverskridelser blev tilføjet ({source})",
        "{table}: {n} quellengestützte Grenzwertzeile(n) wurden ergänzt ({source})"),
    "control_limit_amount": (
        "{table}: every limit row states the full excess over all units",
        "{table}: minden korlát-túllépési sor a teljes mennyiség túllépését tünteti fel",
        "{table}: hver grænseoverskridelse angiver hele overskridelsen for alle enheder",
        "{table}: jede Grenzwertzeile nennt die Gesamtüberschreitung aller Einheiten"),
    "control_claim_total": (
        "{table}: employee totals agree with each settlement's own total",
        "{table}: a munkavállalói összegek megegyeznek az elszámolások saját összesítőjével",
        "{table}: medarbejdernes totaler stemmer med hver opgørelses egen total",
        "{table}: die Mitarbeitersummen stimmen mit der Summe der jeweiligen Abrechnung überein"),
    "publication_corrections_title": (
        "Verified publication corrections", "Forrásból igazolt javítások",
        "Verificerede rettelser i publikationer", "Belegte Korrekturen in Publikationen"),
    "publication_corrections_headers": (
        "Correction|Service|Published value|Reference value|Document to correct|Reference document",
        "Javítás|Szolgáltatás|Közzétett érték|Irányadó érték|Javítandó dokumentum|Irányadó dokumentum",
        "Rettelse|Ydelse|Offentliggjort værdi|Referenceværdi|Dokument til rettelse|Referencedokument",
        "Korrektur|Leistung|Veröffentlichter Wert|Referenzwert|Zu korrigierendes Dokument|Referenzdokument"),
    "publication_correction_price": ("Price", "Ár", "Pris", "Preis"),
    "publication_correction_hours": ("Opening hours", "Rendelési idő", "Åbningstider", "Öffnungszeiten"),
    "control_publication_corrections": (
        "The engine rebuilt the correction list from verified source values; other changes are not ruled out.",
        "A rendszer forrásból igazolt értékekből állította helyre a javítási listát; további eltérések nem zárhatók ki.",
        "Systemet gendannede rettelseslisten fra verificerede kildeværdier; andre ændringer kan ikke udelukkes.",
        "Die Korrekturliste wurde aus belegten Quellenwerten erstellt; weitere Änderungen sind nicht ausgeschlossen."),
    "expense_audit_title": (
        "Expense audit findings", "Költségelszámolási ellenőrzés megállapításai",
        "Resultater af udgiftskontrollen", "Feststellungen der Reisekostenprüfung"),
    "expense_audit_headers": (
        "Finding|Employee|Expense|Date|Quantity|Claimed amount|Evidence|Source",
        "Megállapítás|Munkavállaló|Tétel|Dátum|Mennyiség|Igényelt összeg|Bizonyíték|Forrás",
        "Fund|Medarbejder|Udgift|Dato|Mængde|Krævet beløb|Dokumentation|Kilde",
        "Feststellung|Mitarbeiter|Ausgabe|Datum|Menge|Beantragter Betrag|Beleg|Quelle"),
    "expense_audit_limit_detail": (
        "{actual} per unit; limit {limit}; excess {excess}",
        "{actual} egységenként; limit: {limit}; túllépés: {excess}",
        "{actual} pr. enhed; grænse {limit}; overskridelse {excess}",
        "{actual} je Einheit; Grenze {limit}; Überschreitung {excess}"),
    "expense_audit_receipt": ("Missing receipt", "Hiányzó bizonylat", "Manglende bilag", "Fehlender Beleg"),
    "expense_audit_trip_log": ("Missing trip log", "Hiányzó útnyilvántartás", "Manglende kørebog", "Fehlendes Fahrtenbuch"),
    "expense_audit_limit": ("Limit exceeded", "Limittúllépés", "Overskredet grænse", "Grenzwert überschritten"),
    "control_expense_audit_reformatted": (
        "The findings matched the sources; only the checklist format was changed.",
        "A megállapítások egyeztek a forrásokkal; csak a jegyzék formátuma változott.",
        "Fundene stemte med kilderne; kun tjeklistens format blev ændret.",
        "Die Feststellungen stimmten mit den Quellen überein; nur das Format der Checkliste wurde geändert."),
    "control_expense_audit_reconciled": (
        "The model's checklist was replaced with findings verified against the source records.",
        "A modell ellenőrzési jegyzékét a forrásadatok alapján igazolt megállapítások váltották fel.",
        "Modellens tjekliste blev erstattet med fund, der er verificeret mod kilderne.",
        "Die Checkliste des Modells wurde durch anhand der Quellen belegte Feststellungen ersetzt."),
    "control_receipt_mended": (
        "{table}: {n} source-proven missing receipt row(s) were added ({source})",
        "{table}: {n} forrásból bizonyított hiányzó bizonylatsort pótoltunk ({source})",
        "{table}: {n} manglende bilagsrækker, dokumenteret af kilden, blev tilføjet ({source})",
        "{table}: {n} durch die Quelle belegte fehlende Belegzeile(n) wurden ergänzt ({source})"),
    "control_receipt_missing": (
        "{table}: the result includes every receipt missing from the register ({items})",
        "{table}: az eredmény minden nyilvántartásból hiányzó bizonylatot tartalmaz ({items})",
        "{table}: resultatet indeholder hvert bilag, der mangler i registret ({items})",
        "{table}: das Ergebnis enthält jeden im Belegverzeichnis fehlenden Beleg ({items})"),
    "control_full_list": (
        "{table}: lists only the items with a problem, not all {n} items of {source}",
        "{table}: csak a problémás tételeket listázza, nem a(z) {source} mind a {n} tételét",
        "{table}: viser kun elementer med et problem, ikke alle {n} elementer i {source}",
        "{table}: listet nur die Elemente mit einem Problem, nicht alle {n} Elemente aus "
        "{source}"),
    # 54/7 (AL10): an item both left out and counted
    "control_left_out_counted": (
        "{table}: no item listed here is counted in \u201c{other}\u201d as well ({items})",
        "{table}: az itt felsorolt tételek egyike sem szerepel elszámolva a(z) "
        "\u201e{other}\u201d táblában is ({items})",
        "{table}: intet element, der er anført her, medregnes også i \u00bb{other}\u00ab "
        "({items})",
        "{table}: kein hier aufgeführtes Element wird zugleich in \u201e{other}\u201c "
        "berücksichtigt ({items})"),
    # 54/4 (AL5): a field filled with a sentence; an item "missing" its document writes
    "control_field_slipped": (
        "{table}: the column \u201c{column}\u201d holds the value of its field, not a "
        "sentence of the documents ({n} rows, e.g. \u201c{value}\u201d; emptied)",
        "{table}: a(z) \u201e{column}\u201d oszlopban a mező értéke áll, nem a dokumentumok "
        "egy mondata ({n} sor, pl. \u201e{value}\u201d; kiürítve)",
        "{table}: kolonnen \u00bb{column}\u00ab indeholder feltets værdi, ikke en sætning fra "
        "dokumenterne ({n} rækker, fx \u00bb{value}\u00ab; tømt)",
        "{table}: die Spalte \u201e{column}\u201c enthält den Wert ihres Feldes, keinen Satz "
        "der Dokumente ({n} Zeilen, z. B. \u201e{value}\u201c; geleert)"),
    "control_absent_written": (
        "{table}: an item is marked as having no counterpart only if no document writes its "
        "identifier or name (written: {items})",
        "{table}: egy tétel csak akkor nincs párosítva, ha egyik dokumentum sem írja az "
        "azonosítóját vagy a nevét (szerepel: {items})",
        "{table}: et element markeres kun som uden modstykke, hvis intet dokument skriver "
        "dets identifikator eller navn (skrevet: {items})",
        "{table}: ein Element gilt nur dann als ohne Gegenstück, wenn kein Dokument seine "
        "Kennung oder seinen Namen schreibt (geschrieben: {items})"),
    "control_record_discrepancy": (
        "{table}: every discrepancy proved by the processor register and its documents is "
        "in the result ({items}: {detail})",
        "{table}: a nyilvántartás és a dokumentumok által bizonyított minden eltérés szerepel "
        "az eredményben ({items}: {detail})",
        "{table}: alle forskelle, der er dokumenteret af behandlingsfortegnelsen og dens "
        "dokumenter, er i resultatet ({items}: {detail})",
        "{table}: Jede durch das Verarbeitungsverzeichnis und seine Dokumente belegte "
        "Abweichung steht im Ergebnis ({items}: {detail})"),
    "control_record_false_discrepancy": (
        "{table}: an item paired to an agreeing document is not listed as a discrepancy "
        "({items})",
        "{table}: az egyező dokumentumhoz párosított tétel nem szerepel eltérésként ({items})",
        "{table}: et element, der er parret med et ensartet dokument, vises ikke som en "
        "afvigelse ({items})",
        "{table}: Ein mit einem übereinstimmenden Dokument gepaartes Element wird nicht als "
        "Abweichung aufgeführt ({items})"),
    "control_record_mended": (
        "{table}: false missing-counterpart rows were removed or replaced by the proved "
        "field discrepancy ({removed} removed, {changed} changed, {added} added: {items})",
        "{table}: a bizonyíthatóan téves hiány-sorokat az eltávolítás/javítás szabályával "
        "megfeleltettük a bizonyított mezőeltérésnek ({removed} törölve, {changed} javítva: "
        "{items})",
        "{table}: beviseligt falske manglende-modstykker er fjernet eller erstattet med den "
        "beviste feltforskel ({removed} fjernet, {changed} ændret, {added} tilføjet: {items})",
        "{table}: nachweislich falsche Zeilen ohne Gegenstück wurden entfernt oder durch die "
        "belegte Feldabweichung ersetzt ({removed} entfernt, {changed} geändert, {added} ergänzt: {items})"),
    "control_header_cells": (
        "{table}: the cells hold values, not a header or a heading ({items})",
        "{table}: a cellákban érték áll, nem fejléc vagy címsor ({items})",
        "{table}: cellerne indeholder værdier, ikke en overskrift ({items})",
        "{table}: die Zellen enthalten Werte, keine Überschrift ({items})"),
    "control_item_missing": (
        "{table}: every item of the sources' numbered list has its row (missing: {items})",
        "{table}: a források számozott listájának minden tételéhez van sor (hiányzik: "
        "{items})",
        "{table}: hvert element i kildernes nummererede liste har sin række (mangler: "
        "{items})",
        "{table}: jedes Element der nummerierten Liste der Quellen hat seine Zeile (fehlt: "
        "{items})"),
    "control_item_codes": (
        "{table}: every item the request lists has exactly one row (missing: {missing}; "
        "more than once: {repeated})",
        "{table}: a kérésben felsorolt minden tételhez pontosan egy sor tartozik (hiányzik: "
        "{missing}; többször szerepel: {repeated})",
        "{table}: hvert element, som anmodningen nævner, har præcis én række (mangler: "
        "{missing}; mere end én gang: {repeated})",
        "{table}: jedes Element, das die Anfrage nennt, hat genau eine Zeile (fehlt: "
        "{missing}; mehrfach: {repeated})"),
    "control_item_listed": (
        "{table}: the list holds every item of its kind that the matrix \u201c{main}\u201d "
        "does not hold met (missing: {items})",
        "{table}: a lista tartalmazza a(z) \u201e{main}\u201d mátrix minden, nem teljesülő "
        "és a listához illő tételét (hiányzik: {items})",
        "{table}: listen indeholder alle elementer af sin art, som matricen "
        "\u00bb{main}\u00ab ikke anser for opfyldt (mangler: {items})",
        "{table}: die Liste enthält jedes Element ihrer Art, das die Matrix \u201e{main}\u201c "
        "nicht als erfüllt führt (fehlt: {items})"),
    "control_item_against": (
        "{table}: holds no item open that the matrix \u201c{main}\u201d holds met "
        "(contradicted: {items})",
        "{table}: nem tart nyitottnak olyan tételt, amely a(z) \u201e{main}\u201d mátrix "
        "szerint teljesül (ellentmond: {items})",
        "{table}: angiver intet element som åbent, som matricen \u00bb{main}\u00ab anser for "
        "opfyldt (modstrid: {items})",
        "{table}: führt kein Element als offen, das die Matrix \u201e{main}\u201c als erfüllt "
        "führt (Widerspruch: {items})"),
    "control_item_shortfall": (
        "{table}: every figure beyond the threshold the sources set for its item is marked "
        "as not met (unmarked: {items})",
        "{table}: minden, a forrásban rögzített küszöböt nem teljesítő érték nem "
        "teljesülőként van jelölve (jelöletlen: {items})",
        "{table}: hver værdi, der ikke overholder kildernes tærskel for sit element, er "
        "markeret som ikke opfyldt (umarkeret: {items})",
        "{table}: jeder Wert, der den in den Quellen festgelegten Schwellenwert seines "
        "Elements nicht einhält, ist als nicht erfüllt markiert (nicht markiert: {items})"),
    # 40/4 (UC16 .57): facts the engine computed from the source tables
    "control_item_unregistered": (
        "{table}: every record the evidence refers to that its register does not hold is "
        "marked as missing (unmarked: {items})",
        "{table}: minden olyan igazolás, amelyre a bizonyíték hivatkozik, de a "
        "nyilvántartásban nem szerepel, hiányzóként van jelölve (jelöletlen: {items})",
        "{table}: hver post, som dokumentationen henviser til, men som ikke findes i "
        "registret, er markeret som manglende (umarkeret: {items})",
        "{table}: jeder Nachweis, auf den sich der Beleg bezieht, der aber im Register "
        "fehlt, ist als fehlend markiert (nicht markiert: {items})"),
    "control_item_availability": (
        "{table}: every month whose availability, computed from the capacity plan, is "
        "below the item's threshold is marked as not met (unmarked: {items})",
        "{table}: minden hónap, amelyben a kapacitástervből számolt rendelkezésre állás a "
        "tétel küszöbe alatt van, nem teljesülőként van jelölve (jelöletlen: {items})",
        "{table}: hver måned, hvor rådigheden beregnet ud fra kapacitetsplanen ligger under "
        "elementets tærskel, er markeret som ikke opfyldt (umarkeret: {items})",
        "{table}: jeder Monat, in dem die aus dem Kapazitätsplan berechnete Verfügbarkeit "
        "unter dem Schwellenwert des Elements liegt, ist als nicht erfüllt markiert (nicht "
        "markiert: {items})"),
    "control_item_state": (
        "{table}: the status of every row agrees with its own finding (contradicted: "
        "{items})",
        "{table}: minden sor állapota összhangban van a saját megállapításával "
        "(ellentmond: {items})",
        "{table}: hver rækkes status stemmer med dens egen konstatering (modstrid: "
        "{items})",
        "{table}: der Status jeder Zeile stimmt mit ihrem eigenen Befund überein "
        "(Widerspruch: {items})"),
    # X26: a compliance matrix's "met" without a commitment of its own requirement
    "control_compliance": (
        "{table}: every \u201cmet\u201d status of the column \u201c{column}\u201d rests on a "
        "commitment of its own requirement (corrected in {n} rows, not backed: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlop minden \u201eteljesül\u201d állapota a saját "
        "követelményéhez tartozó vállalásra épül ({n} sor javítva, nem alátámasztott: "
        "{items})",
        "{table}: hver \u00bbopfyldt\u00ab-status i kolonnen \u00bb{column}\u00ab bygger på et "
        "tilsagn til netop dette krav ({n} rækker rettet, ikke underbygget: {items})",
        "{table}: jeder Status \u201eerfüllt\u201c der Spalte \u201e{column}\u201c beruht auf "
        "einer Zusage zur eigenen Anforderung ({n} Zeilen korrigiert, nicht belegt: "
        "{items})"),
    # 36/2: a status whose reasoning states a figure the requirement's row does not, opens
    # with the opposite verdict, quotes another requirement, or counts too few records
    "control_reasoning": (
        "{table}: every status of the column \u201c{column}\u201d follows from the "
        "requirement's own row and the commitment (corrected in {n} rows: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlop minden állapota a követelmény saját "
        "sorából és a vállalásból következik ({n} sor javítva: {items})",
        "{table}: hver status i kolonnen \u00bb{column}\u00ab følger af kravets egen række og "
        "tilsagnet ({n} rækker rettet: {items})",
        "{table}: jeder Status der Spalte \u201e{column}\u201c folgt aus der eigenen Zeile der "
        "Anforderung und der Zusage ({n} Zeilen korrigiert: {items})"),
    "control_item_aligned": (
        "{table}: each row holds its own item's content, by its code, as in the matrix "
        "\u201c{main}\u201d (other or no content: {items})",
        "{table}: minden sora a saját tételének tartalmát tartalmazza, kód szerint, a(z) "
        "\u201e{main}\u201d mátrix szerint (más vagy hiányzó tartalom: {items})",
        "{table}: hver række indeholder sit eget elements indhold efter kode, som i matricen "
        "\u00bb{main}\u00ab (andet eller intet indhold: {items})",
        "{table}: jede Zeile enthält den Inhalt ihres eigenen Elements, nach Code, wie in der "
        "Matrix \u201e{main}\u201c (anderer oder kein Inhalt: {items})"),
    "control_cell_table": (
        "{table}: every cell of the column \u201c{column}\u201d holds one value, not a "
        "table row (table rows: {items})",
        "{table}: a(z) \u201e{column}\u201d oszlop minden cellája egy értéket tartalmaz, nem "
        "táblázatsort (táblázatsor: {items})",
        "{table}: hver celle i kolonnen \u00bb{column}\u00ab indeholder én værdi, ikke en "
        "tabelrække (tabelrækker: {items})",
        "{table}: jede Zelle der Spalte \u201e{column}\u201c enthält einen Wert, keine "
        "Tabellenzeile (Tabellenzeilen: {items})"),
    # 35/3: the tables of one result agree with its matrix
    "control_sync": (
        "{table}: its statuses agree with the matrix \u201c{main}\u201d (set to the matrix's "
        "status in {n} rows: {items})",
        "{table}: az állapotai egyeznek a(z) \u201e{main}\u201d mátrixéval ({n} sorban a "
        "mátrix ítélete került be: {items})",
        "{table}: dens statusser stemmer overens med matricen \u00bb{main}\u00ab (sat til "
        "matricens status i {n} rækker: {items})",
        "{table}: ihre Status stimmen mit der Matrix \u201e{main}\u201c überein (in {n} "
        "Zeilen auf den Status der Matrix gesetzt: {items})"),
    # 38/2: a list of exceptions completed from its matrix
    "control_completed": (
        "{table}: it lists every item the matrix \u201c{main}\u201d does not hold met "
        "({n} missing rows added from the matrix: {items})",
        "{table}: felsorol minden tételt, amelyet a(z) \u201e{main}\u201d mátrix nem tekint "
        "teljesültnek ({n} hiányzó sor került be a mátrixból: {items})",
        "{table}: den oplister alle elementer, som matricen \u00bb{main}\u00ab ikke anser for "
        "opfyldt ({n} manglende rækker tilføjet fra matricen: {items})",
        "{table}: sie führt jedes Element auf, das die Matrix \u201e{main}\u201c nicht als "
        "erfüllt ansieht ({n} fehlende Zeilen aus der Matrix ergänzt: {items})"),
    # 41/1: a list completed by rule from the table listing all the items
    "control_completed_items": (
        "{table}: it holds every item of \u201c{main}\u201d it should by the rules of the "
        "documents ({n} missing rows added: {items})",
        "{table}: tartalmazza a(z) \u201e{main}\u201d minden tételét, amelyet a dokumentumok "
        "szabályai szerint tartalmaznia kell ({n} hiányzó sor került be: {items})",
        "{table}: den indeholder alle elementer i \u00bb{main}\u00ab, som den ifølge "
        "dokumenternes regler skal indeholde ({n} manglende rækker tilføjet: {items})",
        "{table}: sie enthält jedes Element von \u201e{main}\u201c, das sie nach den Regeln "
        "der Dokumente enthalten muss ({n} fehlende Zeilen ergänzt: {items})"),
    # 46/3 (AG5): a checklist the request asks for, built by rule after its step failed
    "control_checklist_built": (
        "{table}: the checklist the request asks for was not made by the model; it was "
        "built by the rules of the documents from \u201c{main}\u201d ({n} items: {items})",
        "{table}: a kért ellenőrzőlistát nem a modell készítette; a dokumentumok szabályai "
        "szerint a(z) \u201e{main}\u201d tételeiből épült ({n} tétel: {items})",
        "{table}: den ønskede tjekliste blev ikke lavet af modellen; den er bygget efter "
        "dokumenternes regler ud fra \u00bb{main}\u00ab ({n} punkter: {items})",
        "{table}: die verlangte Checkliste stammt nicht vom Modell; sie wurde nach den "
        "Regeln der Dokumente aus \u201e{main}\u201c aufgebaut ({n} Positionen: {items})"),
    # 42/3: a list of exceptions without the items the engine computes kept
    "control_cleared": (
        "{table}: it lists no item whose commitment keeps the requirement by the system's "
        "computation ({n} rows taken off: {items})",
        "{table}: nem szerepel benne olyan tétel, amelynek a vállalása a rendszer számítása "
        "szerint teljesíti a követelményt ({n} sor került ki: {items})",
        "{table}: den indeholder ingen elementer, hvis tilsagn opfylder kravet ifølge "
        "systemets beregning ({n} rækker fjernet: {items})",
        "{table}: sie enthält kein Element, dessen Zusage die Anforderung nach der "
        "Berechnung des Systems erfüllt ({n} Zeilen entfernt: {items})"),
    # 44/7: the figures the box computes itself over every row of the files
    "control_box_surplus": (
        "The result states the unbilled surplus of {client} the system computed over every "
        "row of the files: {value}",
        "Az eredmény tartalmazza a(z) {client} nem számlázott többletét, ahogy a rendszer a "
        "fájlok minden sorából kiszámította: {value}",
        "Resultatet angiver det ufakturerede merbeløb for {client}, som systemet har "
        "beregnet ud fra alle filernes rækker: {value}",
        "Das Ergebnis nennt den nicht abgerechneten Mehrbetrag von {client}, wie ihn das "
        "System aus allen Zeilen der Dateien berechnet hat: {value}"),
    "control_box_margin": (
        "The result states the margin of {client} the system computed over every row of "
        "the files: {value}",
        "Az eredmény tartalmazza a(z) {client} fedezetét, ahogy a rendszer a fájlok minden "
        "sorából kiszámította: {value}",
        "Resultatet angiver dækningsbidraget for {client}, som systemet har beregnet ud fra "
        "alle filernes rækker: {value}",
        "Das Ergebnis nennt den Deckungsbeitrag von {client}, wie ihn das System aus allen "
        "Zeilen der Dateien berechnet hat: {value}"),
    # R-M9: a refinement's correction, compared with the result it refines
    "control_refine_column": (
        "{table}: the requested correction changed the column \u201c{column}\u201d (its values "
        "are the same as in the previous result)",
        "{table}: a kért javítás megváltoztatta a(z) \u201e{column}\u201d oszlopot (az értékei "
        "ugyanazok, mint az előző eredményben)",
        "{table}: den ønskede rettelse ændrede kolonnen \u00bb{column}\u00ab (dens værdier er "
        "de samme som i det forrige resultat)",
        "{table}: die gewünschte Korrektur hat die Spalte \u201e{column}\u201c geändert (ihre "
        "Werte sind dieselben wie im vorherigen Ergebnis)"),
    "control_refine_any": (
        "The requested correction changed a value of the result (every value is the same as "
        "in the previous result)",
        "A kért javítás megváltoztatta az eredmény egy értékét (minden érték ugyanaz, mint az "
        "előző eredményben)",
        "Den ønskede rettelse ændrede en værdi i resultatet (alle værdier er de samme som i "
        "det forrige resultat)",
        "Die gewünschte Korrektur hat einen Wert des Ergebnisses geändert (alle Werte sind "
        "dieselben wie im vorherigen Ergebnis)"),
    # W5: what a refinement keeps of the result it refines
    "control_refine_kept_table": (
        "The table \u201c{table}\u201d of the previous result is kept in the refined result",
        "Az előző eredmény \u201e{table}\u201d táblája megmaradt a finomított eredményben",
        "Tabellen \u00bb{table}\u00ab fra det forrige resultat er bevaret i det forfinede "
        "resultat",
        "Die Tabelle \u201e{table}\u201c des vorherigen Ergebnisses ist im verfeinerten "
        "Ergebnis erhalten"),
    "control_refine_kept_column": (
        "{table}: the column \u201c{column}\u201d of the previous result is kept",
        "{table}: az előző eredmény \u201e{column}\u201d oszlopa megmaradt",
        "{table}: kolonnen \u00bb{column}\u00ab fra det forrige resultat er bevaret",
        "{table}: die Spalte \u201e{column}\u201c des vorherigen Ergebnisses ist erhalten"),
    "control_refine_kept_rows": (
        "{table}: the rows of the previous result are kept (missing: {rows})",
        "{table}: az előző eredmény sorai megmaradtak (hiányzik: {rows})",
        "{table}: rækkerne fra det forrige resultat er bevaret (mangler: {rows})",
        "{table}: die Zeilen des vorherigen Ergebnisses sind erhalten (fehlt: {rows})"),
    "refine_restored": (
        "\u201c{table}\u201d is taken over unchanged from the previous result: the refinement "
        "did not ask to change it, and this run did not compute it again.",
        "A(z) \u201e{table}\u201d változatlanul az előző eredményből került át: a finomítás "
        "nem kérte a módosítását, és ez a futás nem számolta újra.",
        "\u00bb{table}\u00ab er overtaget uændret fra det forrige resultat: forfiningen bad "
        "ikke om at ændre den, og denne kørsel beregnede den ikke igen.",
        "\u201e{table}\u201c wurde unverändert aus dem vorherigen Ergebnis übernommen: die "
        "Verfeinerung hat keine Änderung daran verlangt, und dieser Lauf hat sie nicht neu "
        "berechnet."),
    "refine_restored_section": (
        "The part \u201c{heading}\u201d is taken over unchanged from the previous result: the "
        "refinement did not ask to change it.",
        "A(z) \u201e{heading}\u201d rész változatlanul az előző eredményből került át: a "
        "finomítás nem kérte a módosítását.",
        "Afsnittet \u00bb{heading}\u00ab er overtaget uændret fra det forrige resultat: "
        "forfiningen bad ikke om at ændre det.",
        "Der Teil \u201e{heading}\u201c wurde unverändert aus dem vorherigen Ergebnis "
        "übernommen: die Verfeinerung hat keine Änderung daran verlangt."),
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
    "batch_amounts": (
        "The count and the totals of the documents were computed by the code from the "
        "amounts their texts write (first tables), not by the language model.",
        "A dokumentumok darabszámát és összegeit a rendszer számolta ki a szövegükben "
        "szereplő összegekből (első táblák), nem a nyelvi modell.",
        "Dokumenternes antal og summer blev beregnet af systemet ud fra de beløb, deres "
        "tekster angiver (første tabeller), ikke af sprogmodellen.",
        "Anzahl und Summen der Dokumente hat das System aus den Beträgen in ihren Texten "
        "berechnet (erste Tabellen), nicht das Sprachmodell."),
    "batch_left_out": (
        "Left out, as they cover only their batch's files (or their batch did not finish) "
        "and the tables above count every document: {names}.",
        "Kimaradtak, mert csak a kötegük fájljaira vonatkoznak (vagy a kötegük nem "
        "fejeződött be), a fenti táblák pedig minden dokumentumot számba vesznek: {names}.",
        "Udeladt, da de kun dækker deres portions filer (eller deres portion ikke blev "
        "færdig), og tabellerne ovenfor tæller alle dokumenter: {names}.",
        "Weggelassen, da sie nur die Dateien ihres Stapels erfassen (oder ihr Stapel nicht "
        "fertig wurde) und die Tabellen oben jedes Dokument zählen: {names}."),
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
    # 42/7 (AE6): office_agent's JUDGED_NOTE and BEYOND_NOTE, worded by the code
    "judged_deviation": (
        "A commitment that differs from its requirement is shown as a deviation, not asked "
        "as a question; whether to accept it is among the questions to clarify.",
        "A követelménytől eltérő vállalás eltérésként szerepel, nem kérdésként; az "
        "elfogadásáról a tisztázandó kérdések között lehet dönteni.",
        "Et tilsagn, der afviger fra sit krav, vises som en afvigelse, ikke som et "
        "spørgsmål; om det kan accepteres, hører til de spørgsmål, der skal afklares.",
        "Eine Zusage, die von ihrer Anforderung abweicht, steht als Abweichung da, nicht als "
        "Frage; ob sie akzeptiert wird, gehört zu den zu klärenden Fragen."),
    "beyond_list": (
        "The source list has no item {codes}; the list is taken as the selected files hold "
        "it.",
        "A forráslistában nincs {codes} tétel; a lista úgy szerepel, ahogy a kijelölt "
        "fájlok tartalmazzák.",
        "Kildelisten har ingen post {codes}; listen er taget, som de valgte filer indeholder "
        "den.",
        "Die Quellliste hat keinen Eintrag {codes}; die Liste gilt so, wie die ausgewählten "
        "Dateien sie enthalten."),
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
    "box": ("the box's date", "a box dátuma", "boksens dato", "Datum der Box"),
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


def _is_null(value):
    """32/4 (X47): an empty cell, also the word "null" a step wrote into a text column
    (a category without rows): never shown or given to the writer as a word."""
    return value is None or (isinstance(value, str) and value.strip().lower() == "null")


def _prompt_cell(value):
    return "" if _is_null(value) else str(value)


def display(value, fmt, lang, codes=None):
    """A cell as the report shows it."""
    if _is_null(value):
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
        if fmt == "year":
            return str(int(value))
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
_GROUPED = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+)([.,]\d+)?(?![\d])")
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
    try:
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
            return [(float(parts[0] + "." + parts[1]), len(parts[1]))] \
                if len(parts) == 2 else []
        grouped = all(len(part) == 3 for part in parts[1:])
        found = []
        if grouped:
            found.append((float("".join(parts)), 0))
        if len(parts) == 2:
            found.append((float(parts[0] + "." + parts[1]), len(parts[1])))
        return found
    except (ValueError, OverflowError):
        # Comma-separated identifiers such as "6.1,6.2,6.3" are not figures.
        return []


class Grounding:
    """The numbers a report's text may hold: the result's and the sources'. X13/UC24: the
    texts they come from too (`sources`, grounding_of), for the figures a text works out
    of them (arith_check: "(44 640 − 193) / 44 640 = 99,57%")."""

    def __init__(self):
        self._values = set()
        self._sorted = None
        self.sources = []
        self._source_chars = 0

    def add_source(self, text):
        """A text the figures of the report may be worked out of (bounded)."""
        text = str(text or "").strip()
        if text and self._source_chars < ARITH_SOURCE_CHARS:
            text = text[:ARITH_SOURCE_CHARS - self._source_chars]
            self.sources.append(text)
            self._source_chars += len(text)

    def derived(self, text, spans):
        """The `spans` (ungrounded figures of `text`) less those the arithmetic of the text
        proves from the sources' figures: an equation that holds, a percentage, a sum, a
        date range's days or a time constant named with its unit (arith_check). A figure
        the check finds wrong stays."""
        if not spans or not self.sources:
            return spans
        try:
            checked = arith_check.check(text, self.sources)
            proven = set(checked.proven) - set(checked.bad)
            left = {arith_check._digits(written) for _, _, written in spans} - proven
            proven |= {digits for digits, _ in arith_check.implicit(
                text, self.sources, left, results=checked.values)} - set(checked.bad)
        except Exception:  # noqa: BLE001 -- the check only ever keeps more of the text
            return spans
        return [span for span in spans if arith_check._digits(span[2]) not in proven]

    def add(self, value):
        if _is_number(value):
            self._values.add(abs(float(value)))
            self._sorted = None
        elif isinstance(value, str):
            self.add_text(value)

    def add_text(self, value):
        text = str(value or "")
        for match in _DIGITS.finditer(text):
            for number, _ in _readings(match.group(0)):
                self._values.add(number)
        # W9: "4 850 Ft/db" of a product sheet is 4850, as numbers_in reads the text written
        # from it; every run of whole groups counts ("1 250 400": 1250, 250400, 1250400)
        for match in _GROUPED.finditer(text):
            groups = re.split(r"[ \u00a0\u202f]", match.group(1))
            fraction = match.group(2) or ""
            for first in range(len(groups) - 1):
                for last in range(first + 1, len(groups)):
                    body = "".join(groups[first:last + 1])
                    if last == len(groups) - 1:
                        body += fraction
                    for number, _ in _readings(body):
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
    spans = [(start, end, written) for start, end, written, body, scale in numbers_in(text)
             if not grounding.has(body, scale)]
    return grounding.derived(text or "", spans) if spans else spans


_SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+|\n")
# 40/5 (UC14 .57): "az árrészlet konzisztens" in the summary of a run whose control of the
# price list failed. Beside a failed control, the editor's words that the result is
# consistent, flawless or passed every control are left out.
_CLEAN_CLAIM = re.compile(
    r"(?<![\w-])(?:konzisztens\w*|ellentmondásmentes\w*|hibátlan\w*|consistent|"
    r"konsistent\w*|konsistens|flawless|fehlerfrei\w*|fejlfri\w*|"
    r"minden (?:ellenőrzés|kontroll)\w* (?:teljesült|rendben|sikeres)\w*|"
    r"all (?:the )?(?:controls|checks) (?:passed|were met)|"
    r"alle (?:Kontrollen|Prüfungen) (?:bestanden|erfüllt)|"
    r"alle kontroller (?:bestået|opfyldt|er opfyldt))", re.IGNORECASE)
_NEGATED = re.compile(r"(?<![\w-])(?:nem|not|nicht|ikke|kein\w*|never|soha)\s+$", re.IGNORECASE)


def clean_claims(text):
    """The spans of `text` that call the result consistent or every control passed (40/5),
    not negated ("nem konzisztens")."""
    return [(match.start(), match.end(), match.group(0))
            for match in _CLEAN_CLAIM.finditer(text or "")
            if not _NEGATED.search(text[max(0, match.start() - 12):match.start()])]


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


def _settled_amounts(result):
    amounts = {step["table"]: step["settled_amount_at"] for step in result.get("steps") or []
               if step.get("settled_amount_at") is not None}
    for table in result.get("tables") or []:
        at = amounts.get(table.get("table"))
        if at is None or at >= len(table.get("columns", [])):
            continue
        rows = table.get("rows") or []
        if rows and all(at < len(row) and _is_number(row[at]) for row in rows):
            yield table["name"], table["columns"][at], sum(row[at] for row in rows)


def _settled_category_scope(result):
    categories, ambiguous, scopes = {}, set(), set()
    for step in result.get("steps") or []:
        facts = step.get("settled_categories") or {}
        if facts:
            scopes.add(frozenset((key, count) for key, (_, count) in facts.items()))
        for key, fact in facts.items():
            if key in categories and categories[key] != fact:
                ambiguous.add(key)
            categories[key] = fact
    total = sum(count for _, count in next(iter(scopes))) if len(scopes) == 1 and not ambiguous else None
    return {key: fact for key, fact in categories.items() if key not in ambiguous}, total


def settled_category_lines(report):
    categories = report.get("settled_categories") or {}
    if not categories:
        return []
    total = report.get("settled_category_total")
    return ["CATEGORY COUNTS VERIFIED FROM THE SOURCE:",
            "State counts and percentages exactly, never as verbal fractions or approximations. "
            "Do not merge categories or infer category counts from other tables.",
            *["  %s: %d%s" % (label, count, " (%s of %d)" % (
                returns_checks.share_percent(count, total, report["lang"]), total) if total else "")
              for label, count in categories.values()], ""]


def settled_amount_lines(report):
    return ["  Verified total for %s, %s: %s" % (name, column, display(value, "amount", report["lang"]))
            for name, column, value in report.get("settled_amounts", ())]


def grounding_of(result, store=None, texts=()):
    """The numbers of the result, the request and the sources."""
    found = Grounding()
    for _, _, amount in _settled_amounts(result):
        found.add(amount)
    categories, total = _settled_category_scope(result)
    if total:
        found.add(total)
        for _, count in categories.values():
            found.add(count / total)
    found.add_text(result.get("request"))
    found.add_source(result.get("request"))
    for item in texts or ():
        found.add_source(item[1] if isinstance(item, (list, tuple)) else item)
    found.add_all(result.get("params") or {})
    for row in result.get("parameters") or []:
        found.add_all({key: row.get(key) for key in ("value", "value_text", "quote")})
        found.add_source(row.get("quote"))
    for table in result.get("tables") or []:
        rows = table.get("rows") or []
        found.add(len(rows))
        found.add_text(table.get("name"))
        for label in table.get("columns") or []:
            found.add_text(label)
        for row in rows:
            for value in row:
                found.add(value)
            found.add_source(_row_source(table.get("columns") or [], row))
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
                found.add_source(_row_source(table["columns"][1:], row[1:]))
                cells += len(row)
                if cells >= SOURCE_CELLS:
                    break
    for item in texts or ():
        found.add_text(item[1] if isinstance(item, (list, tuple)) else item)
    return found


def _row_source(columns, row):
    """A table row as a source text for arith_check: "label: value; …" (its column sums)."""
    return "; ".join("%s: %s" % (label, value) for label, value in zip(columns, row)
                     if value is not None and value != "")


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


def _tables(result, lang="en"):
    tables = []
    specs = _specs(result)
    labels = task_figures.LABELS.get(lang) or task_figures.LABELS["en"]
    for index, table in enumerate(result.get("tables") or [], 1):
        rows = [list(row) for row in table.get("rows") or []]
        columns = [str(label) for label in table.get("columns") or []]
        table = _without_sort_helpers(table, columns, rows, result.get("request"))
        columns = [str(label) for label in table.get("columns") or []]
        rows = [list(row) for row in table.get("rows") or []]
        # 47/2 (AG7, UC39): the box's figure codes in the task language, also in a plan's
        # table taken from it (a "figure" column of nothing but those codes)
        if "figure" in columns:
            at = columns.index("figure")
            values = {row[at] for row in rows if at < len(row) and row[at] not in (None, "")}
            if values and all(isinstance(v, str) and v in labels for v in values):
                for row in rows:
                    if at < len(row) and row[at] in labels:
                        row[at] = labels[row[at]]
        formats = resolve_formats(table.get("formats"), rows)[:len(columns)] or \
            ["auto"] * len(columns)
        formats += ["auto"] * (len(columns) - len(formats))
        origin = table.get("origin") or "plan"
        keys = list(table.get("keys") or columns)
        entry = {"id": "t%d" % index, "name": str(table.get("name") or ""),
                 "name_source": str(table.get("name") or ""),
                 "origin": origin, "working": bool(table.get("working")),
                 "restored": bool(table.get("restored")),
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
# 54/7 (AL10): a column the query added only to order the rows by ("Sortierung" 0,0,0,0,1,
# 2,3 in a customer table); a rank (rank, Rang, Sorrend, rangsor) is a figure, never one
_SORT_HELPER = re.compile(
    r"^_?(?:sort|sorting|sort ?order|sort ?key|sort ?index|sort ?no|order ?key|ordering|"
    r"sortierung|sortier ?schlussel|sortierschluessel|sortier ?reihenfolge|sortier ?index|"
    r"sortierfeld|rendezes|rendezesi ?(?:kulcs|sorrend|szempont)|rendezo|"
    r"sortering|sorterings ?(?:nogle|noegle|raekkefolge|rækkefølge)|sorteringsnøgle)$")


def _folded_label(label):
    flat = unicodedata.normalize("NFKD", str(label or ""))
    flat = "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()
    return " ".join(flat.replace("_", " ").split())


def _sort_helper(label, key, values, request):
    """Whether a result column only orders the rows: a sorting word as its header or
    alias, whole numbers only, in the rows' order (up or down), and the request does not
    name it."""
    names = {_folded_label(label), _folded_label(key)}
    if not any(_SORT_HELPER.match(name) for name in names if name):
        return False
    numbers = [value for value in values if value is not None and value != ""]
    if not numbers or not all(isinstance(value, (int, float)) and not isinstance(value, bool)
                              and float(value).is_integer() for value in numbers):
        return False
    if numbers != sorted(numbers) and numbers != sorted(numbers, reverse=True):
        return False
    asked = _folded_label(request)
    return not any(name and re.search(r"\b%s\b" % re.escape(name), asked) for name in names)


def _without_sort_helpers(table, columns, rows, request):
    """The table without the columns a plan query added only to order its rows (see
    _sort_helper); a method's table, and a table left with no column, stays whole."""
    if (table.get("origin") or "plan") == "recipe" or not columns:
        return table
    keys = list(table.get("keys") or columns)
    drop = [index for index, label in enumerate(columns)
            if _sort_helper(label, keys[index] if index < len(keys) else label,
                            [row[index] if index < len(row) else None for row in rows],
                            request)]
    if not drop or len(drop) == len(columns):
        return table
    keep = [index for index in range(len(columns)) if index not in drop]

    def pick(values):
        if values is None:
            return None
        values = list(values)
        return [values[index] for index in keep if index < len(values)]
    table = dict(table)
    for field in ("columns", "keys", "formats", "sourced"):
        if table.get(field) is not None:
            table[field] = pick(table[field])
    table["rows"] = [pick(row) for row in rows]
    return table
# 52/5 (AJ5): words of a query joined by slashes ("subject/name/value/unit")
_SLASHED = re.compile(r"^[a-z][a-z0-9]*(?:[_/][a-z0-9]+)*/[a-z0-9]+(?:[_/][a-z0-9]+)*$")


def technical_label(label):
    """Whether a column label is the engine's technical name (unit_price,
    subject/name/value/unit), not words."""
    label = label or ""
    return bool(_SLASHED.match(label)) or (bool(_ALIAS.match(label)) and "_" in label)


def pretty_label(label):
    """A query's column alias as a label: "unit_price" -> "Unit price",
    "Új_érték" -> "Új érték"; "TotalAmount" stays as written."""
    if _SLASHED.match(label or ""):
        label = label.replace("/", "_")
    if not _ALIAS.match(label or "") or ("_" not in label and label != label.lower()):
        return label
    text = " ".join(label.replace("_", " ").split())
    return text[:1].upper() + text[1:]


def _words_of(label):
    return " ".join(re.findall(r"[^\W_]+", str(label or "").casefold()))


def untranslated(source, translated):
    """A technical source label the editor gave back as it was (or as its words)."""
    return technical_label(source) and (
        not isinstance(translated, str) or technical_label(translated) or
        _words_of(translated) == _words_of(source))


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


def _total_figures(sample, lang):
    """{rows, total, difference} of a failed file total control's rows (41/1), each
    measure's figures joined; None without them."""
    sample = sample or {}
    columns = sample.get("columns") or []
    wanted = ("engine_total", "file_total", "difference")
    if not all(name in columns for name in wanted):
        return None
    found = {name: [] for name in wanted}
    for row in sample.get("rows") or []:
        values = [row[columns.index(name)] if columns.index(name) < len(row) else None
                  for name in wanted]
        if not all(_is_number(value) for value in values):
            continue
        for name, value in zip(wanted, values):
            decimals = 0 if float(value) == int(value) else 2
            found[name].append(number_text(value, decimals, lang))
    if not found["difference"]:
        return None
    return {"rows": "; ".join(found["engine_total"]), "total": "; ".join(found["file_total"]),
            "difference": "; ".join(found["difference"])}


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
            key, values = wording["key"], {key: value for key, value in wording.items()
                                           if key != "key"}
            if key == "control_file_total" and control.get("status") == "failed":
                figures = _total_figures(control.get("sample"), lang)
                if figures:
                    key = "control_file_total_off"
                    values.update(figures)
            controls.append({"kind": "task", "rule": phrase(key, lang, **values),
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
            if question.get("basis_found") and question.get("basis"):
                item["basis"] = str(question["basis"])
            found.append(item)
    return found


def question_line(item, lang):
    """An open question as the report's notes write it: an input no source holds (S9)
    is left open, an assumed one says its answer."""
    if item.get("kind") == "missing_input":
        return phrase("missing_input", lang, question=item["question"])
    if item["status"] == "assumed" and item.get("basis"):
        return phrase("assumed_basis", lang, question=item["question"],
                      answer=answer_text(item["answer"], lang), basis=item["basis"])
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
# office_agent.JUDGED_NOTE and BEYOND_NOTE: an internal question name and English words
# (42/7, AE6, UC14 "kov_13_kovetelmeny: the source list ends before KOV-13"), worded by
# the code instead (engine_notes)
_JUDGED = re.compile(r"^\w+: a commitment that differs from its requirement is a finding\b")
_BEYOND = re.compile(r"^\w+: the source list ends before (.+?); the list is taken as the "
                     r"selected files hold it$")
# 42/7 (AE6, UC14 "no commitment"): the English placeholders office_agent's prompt has the
# model write into a matrix cell, as a report in another language shows them
_PLACEHOLDERS = {"no commitment": ("nincs vállalás", "intet tilsagn", "keine Zusage"),
                 "missing": ("hiányzik", "mangler", "fehlt")}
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
    tables = _tables(result, lang)
    categories, category_total = _settled_category_scope(result)
    amounts = list(_settled_amounts(result))
    return {
        **({"settled_categories": categories} if categories else {}),
        **({"settled_category_total": category_total} if category_total else {}),
        **({"settled_amounts": amounts} if amounts else {}),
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
        # the engine's English note on an unverified parameter is worded by the code, and
        # so are the notes on a foreign script (_mark_scripts()) and on an instruction to
        # an AI in a source (_mark_instructions())
        "assumptions": [str(item) for item in plan.get("assumptions") or []
                        if not _UNVERIFIED.match(str(item)) and
                        not _JUDGED.match(str(item)) and not _BEYOND.match(str(item)) and
                        not answer_guard.is_foreign_note(str(item)) and
                        not source_instruction.is_note(str(item))],
        "not_covered": [str(item) for item in plan.get("not_covered") or []],
        "open_questions": _open_questions(result),
        "not_computed": [] if result.get("expense_audit_rebuilt") else _not_computed(result),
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


def _translatables(report, values=()):
    """The texts the editor translates; `values`: the result cells written as identifiers
    (_technical_values), translated as the codes are."""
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
    for value in _code_values(report["tables"]) + sorted(set(values or ()) - set(
            _code_values(report["tables"]))):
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
    return bool(_ALIAS.match(label or "")) and "_" in label or technical_label(label)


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


def _engine_table(entry):
    """Whether a "source" table of the store is the engine's own (the rules extracted from
    the documents, the task's parameters): its names are the engine's, not a file's."""
    origin = entry.get("source") or {}
    return (origin.get("file"), origin.get("sheet")) in (("documents", "extracted rules"),
                                                         ("task", "parameters"))


def _source_values(store, limit=200000):
    """The text cells of the task's source tables, as the files write them (at most
    `limit` cells read). 54/7 (AL10): not the engine's own tables (_engine_table): the
    extracted rules' snake_case names ("defect_repair_at_contractor_cost") are no file's
    words."""
    found = set()
    for entry in (store.catalog() if store is not None else ()):
        if entry.get("kind") != "source" or _engine_table(entry) or len(found) >= limit:
            continue
        try:
            rows = store.table(entry["name"])["rows"]
        except Exception:  # noqa: BLE001 -- a table that cannot be read gives none
            continue
        for row in rows:
            found.update(cell.strip() for cell in row if isinstance(cell, str))
    return found


def _technical_values(report, store, texts=(), tables=None):
    """AK15, 54/7 (AL10): the text cells of the result tables written as an identifier
    ("minőségi_hiba", "email_request_not_written_order": a category or reason the query
    made up) that neither a source table nor a document writes."""
    tables = report["tables"] if tables is None else tables
    candidates = {cell.strip() for table in tables if table.get("origin") != "recipe"
                  for row in table.get("rows") or () for cell in row
                  if isinstance(cell, str) and technical_label(cell.strip())}
    if not candidates:
        return set()
    known = _source_values(store)
    documents = [str(text or "") for _, text in texts or ()]
    return {value for value in candidates
            if value not in known and not any(value in d for d in documents)}


def _readable_values(report, store, texts=(), tables=None):
    """AK15 (test 21): a text cell of a result table written as an identifier
    (_technical_values) is shown as words: the editor's translation into the report's
    language when it gave one (54/7, AL10: a Hungarian table never shows
    "acoustic_partition_suggestion_only"), else the identifier's words ("Minőségi hiba");
    a value the sources write stays as written. `tables`: the tables to see to, the
    report's result tables by default. The number of cells so shown goes to
    report["editor"]["labelled_values"]."""
    tables = report["tables"] if tables is None else tables
    values = _technical_values(report, store, texts, tables)
    if not values:
        return
    codes = report.get("codes") or {}
    shown = {}
    for value in values:
        said = codes.get(value)
        shown[value] = said if isinstance(said, str) and said.strip() and \
            said.strip() != value.replace("_", " ") and not technical_label(said.strip()) \
            else pretty_label(value)
    count = 0
    for table in tables:
        if table.get("origin") == "recipe":
            continue
        formats = table.get("formats") or []
        for row in table.get("rows") or ():
            for index, cell in enumerate(row):
                fmt = formats[index] if index < len(formats) else "auto"
                if isinstance(cell, str) and cell.strip() in shown and fmt in ("auto", "text"):
                    row[index] = shown[cell.strip()]
                    count += 1
    if count:
        report.setdefault("editor", {})["labelled_values"] = count


def _readable_headers(report, heads, lang, tables=None):
    """The engine's own column (`_row`) as words, and a result column that only shows
    its query alias ("ervenyes_ig") as the header of the source column it keeps.
    `tables`: the tables to see to, the report's result tables by default."""
    for table in report["tables"] if tables is None else tables:
        keys = table.get("keys") or []
        for index, label in enumerate(table["columns"]):
            key = str(keys[index]) if index < len(keys) else str(label)
            if key == "_row":
                table["columns"][index] = phrase("source_row", lang)
            elif key in heads and label in (key, pretty_label(key)):
                table["columns"][index] = heads[key]


_WORD = re.compile(r"[^\W\d_]+")
MAX_ACCENT_TEXT = 2 * 1024 * 1024    # characters of the documents read for spellings


def _unaccented(word):
    folded = unicodedata.normalize("NFKD", word.lower())
    return "".join(ch for ch in folded if not unicodedata.combining(ch))


def _accent_forms(store, texts, query):
    """{word without accents: its one accented spelling} as the source headers, the
    documents and the request write it; a word written more ways ("kor", "kör") is left
    out, so is a word the sources also write without accents."""
    found = {}

    def add(text):
        for word in _WORD.findall(text or ""):
            spelt = word.lower()
            found.setdefault(_unaccented(spelt), set()).add(spelt)

    for table in (store.catalog() if store is not None else ()):
        if table.get("kind") == "source":
            for column in table.get("columns") or []:
                add(str(column.get("original") or ""))
    left = MAX_ACCENT_TEXT
    for item in texts or ():
        text = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else item
        text = str(text or "")[:left]
        add(text)
        left -= len(text)
        if left <= 0:
            break
    add(str(query or ""))
    forms = {}
    for plain, spellings in found.items():
        if len(spellings) == 1:
            spelt = next(iter(spellings))
            if spelt != plain:
                forms[plain] = spelt
    return forms


def _accented_headers(report, store, texts, query, lang, tables=None):
    """Q8 (R-M4, 4th part): a column label written without accents ("Tanusitvany
    azonosito", "ervenyes ig": a query alias or an extracted field that names no source
    column exactly) gets the accents its words have in the sources ("Tanúsítvány
    azonosító"). Only a word the sources spell one way only is changed; a label that
    has an accent already, and an English report, stay as they are. A parameter's label
    gets them too: its name is an ASCII snake_case one ("elteresi_szintek"), shown as it
    is when no editor translated it (a failed task's report has none; UC04: "Elteresi
    szintek"). `tables`: the tables to see to, the report's result tables by default
    (50/3: the workbook's tables behind a letter)."""
    if lang == "en":
        return
    tables = report["tables"] if tables is None else tables

    def plain(label):
        return isinstance(label, str) and label.isascii() and _WORD.search(label)

    labels = [label for table in tables for label in table["columns"]
              if plain(label)] + \
        [row.get("label") for row in report.get("parameters") or [] if plain(row.get("label"))]
    if not labels:
        return
    forms = _accent_forms(store, texts, query)
    if not forms:
        return

    def swap(match):
        word = match.group(0)
        spelt = forms.get(word.lower())
        if not spelt:
            return word
        if len(word) > 1 and word.isupper():
            return spelt.upper()
        return spelt[:1].upper() + spelt[1:] if word[:1].isupper() else spelt

    for table in tables:
        table["columns"] = [_WORD.sub(swap, label)
                            if isinstance(label, str) and label.isascii() else label
                            for label in table["columns"]]
    for row in report.get("parameters") or []:
        if plain(row.get("label")):
            row["label"] = _WORD.sub(swap, row["label"])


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
    """Puts the editor's translations in place; [(holder, key, index)] of the labels it
    took from the editor (41/5: spelling-checked by _spell, never a source's header)."""
    edited = []

    def pick(key, fallback, where=None):
        value = translations.get(key) if key else None
        if key and translation_ok(items.items[key], value):
            if where is not None:
                edited.append(where)
            return value.strip()
        return fallback

    def column(key, label, origin, where):
        picked = pick(key, label, where)
        # a task query's alias, even one the editor gave back as it was, reads as a label
        return pretty_label(picked) if origin == "plan" else picked

    lang = report["lang"]
    for table, (title, labels) in zip(report["tables"], refs["tables"]):
        wording = table.get("wording") or {}
        own = wording.get("labels") or []
        sourced = table.get("sourced") or []
        table["name"] = (wording.get("title") or {}).get(lang) or (
            pick(title, table["name"], (table, "name", None)) if table["origin"] == "recipe"
            else pretty_label(pick(title, table["name"], (table, "name", None))))
        table["columns"] = [
            (own[index].get(lang) if index < len(own) else None) or
            (label if _kept_header(sourced, index, label) else
             column(key, label, "plan" if _identifier(label) else table["origin"],
                    (table, "columns", index)))
            for index, (key, label) in enumerate(zip(labels, table["columns"]))]
    report["codes"] = {value: pick(key, value.replace("_", " "), (report, "codes", value))
                       for value, key in refs["codes"].items()}
    for control, key in zip(report["controls"], refs["controls"]):
        control["rule"] = pick(key, control["rule"], (control, "rule", None))
    report["assumptions"] = [pick(key, item) for key, item in
                             zip(refs["assumptions"], report["assumptions"])]
    report["not_covered"] = [pick(key, item) for key, item in
                             zip(refs["not_covered"], report["not_covered"])]
    for question, key in zip(report["open_questions"], refs["questions"]):
        question["question"] = pick(key, question["question"])
    for method, key in zip(report["methods"], refs["methods"]):
        method["title"] = pick(key, method["title"], (method, "title", None))
    for row, (name_key, unit_key) in zip(report["parameters"], refs["parameters"]):
        row["label"] = pretty_label(pick(name_key, row["label"], (row, "label", None)))
        row["unit_label"] = pick(unit_key, param_unit(row), (row, "unit_label", None))
    return edited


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
differences, shares, averages or rankings that are not in the tables, and never count rows \
(how many are red, open, late): write only the counts the tables list under "counts", \
number words included (five, three).
- Every number in your text must appear in the tables, the controls, the parameters or the \
request shown to you, written as shown there. When a figure you want is not shown, refer to \
the table by its title instead of writing a number.
- Say what the tables show, what the controls found, and what is assumed or still open. Do \
not invent causes, facts or recommendations the input does not support.
- When a document is compared with a list of points, the table tells which listed points the \
document mentions, not everything it mentions: never write that it mentions "only" some \
points or nothing else.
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


def value_counts(table, max_values=6, max_columns=6):
    """[(column label, [(value, rows)])] of the text columns of a result table that hold a few
    values over more rows (a level, a status): the counts the editor may write, so it never
    counts rows itself (a count of 4 red and 4 yellow written as five and three)."""
    out = []
    for index, label in enumerate(table["columns"]):
        counts = {}
        for row in table["rows"]:
            value = row[index] if index < len(row) else None
            if isinstance(value, str) and value.strip():
                counts[value.strip()] = counts.get(value.strip(), 0) + 1
        if 2 <= len(counts) <= max_values and sum(counts.values()) > len(counts):
            out.append((label, sorted(counts.items(), key=lambda item: (-item[1], item[0]))))
    return out[:max_columns]


def distinct_counts(table, max_columns=6):
    """[(column label, different values)] of the text columns of a result table whose values
    repeat over its rows (an employee with a row per item): AJ2, the number of things the
    editor may write ("seven employees") though it sees only the first rows."""
    out = []
    rows = table["rows"]
    for index, label in enumerate(table["columns"]):
        if not count_claims._text_column(rows, index):
            continue
        found = count_claims._distinct(rows, index)
        if 2 <= len(found) < len(rows):
            out.append((label, len(found)))
    return out[:max_columns]


_MANAGEMENT_SUMMARY = re.compile(
    r"\b(?:(?:executive|management)[ -]+summary|vezetői\s+összefoglaló\w*|"
    r"ledelsesresum[ée]\w*|(?:management|executive)[ -]?zusammenfassung\w*|"
    r"zusammenfassung\s+für\s+die\s+(?:geschäfts)?leitung)\b", re.I)


def wants_management_summary(request):
    return bool(_MANAGEMENT_SUMMARY.search(str(request or "")))


def editor_prompt(report, result, items):
    lang = report["lang"]
    lines = ["REQUEST:", str(report["request"] or ""), ""]
    if result.get("refines_request"):
        # W5: the result answers the original request with the REQUEST's change
        lines += ["ORIGINAL REQUEST (the REQUEST refines its result; the text covers the "
                  "whole result, not only the change):", str(result["refines_request"]), ""]
    if wants_management_summary(report["request"]):
        lines += ["Deliver the requested management summary in the JSON summary field, even "
                  "for a partial result. State the key computed figures as shown in the "
                  "final tables, without rounding away currency decimals, and what they "
                  "mean. Do not invent causes or claim that "
                  "failed controls passed.", ""]
    lines.append("STATUS: %s" % report["status"])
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
    lines += [""] + settled_category_lines(report)
    lines += ["TABLES (final; the code inserts them):"] + settled_amount_lines(report)
    placement = placements(report)
    for table in report["tables"]:
        if table["origin"] == "recipe":
            origin = 'tested method "%s"' % _method_title(report, table["method"])
        elif table["origin"] == "recipe_view":
            origin = ('figures of tested method "%s", in an order chosen for this task'
                      % _method_title(report, table["method"]))
        elif table.get("restored"):
            origin = "taken over unchanged from the previous result"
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
        counts = value_counts(table)
        if counts:
            lines.append("  counts of all rows by value (the only counts to write): " + "; ".join(
                "%s: %s" % (label, ", ".join("%s %d" % item for item in found))
                for label, found in counts))
        distinct = distinct_counts(table)
        if distinct:
            # AJ2: the count of each thing over all rows, not over the rows shown
            lines.append("  different values in all rows (how many of each there are): " +
                         "; ".join("%s: %d" % item for item in distinct))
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


def _written_figures(text):
    """(value, tolerance) of every number a text writes, each way it reads."""
    out = []
    for _, _, _, body, scale in numbers_in(text):
        for value, decimals in _readings(body):
            out.append((value * scale, 0.5 * 10 ** -decimals * scale * (1 + 1e-9)))
    return out


def _written_groups(text):
    """[(value, tolerance), ...] of each number a text writes, every way it reads."""
    out = []
    for _, _, _, body, scale in numbers_in(text):
        out.append([(value * scale, 0.5 * 10 ** -decimals * scale * (1 + 1e-9))
                    for value, decimals in _readings(body)])
    return out


def _periods(found, refs):
    """45/2 (AG2): {where: [finding]} of the sentences that measure the part year against
    the earlier full year, or give a sheet an amount its total row does not hold
    (period_checks.claims)."""
    out = {}
    if not refs:
        return out
    for where, value in _texts(found):
        wrong = period_checks.claims(value, refs, _written_groups)
        if wrong:
            out[where] = wrong
    return out


def _period_asks(periods):
    asks = []
    for wrong in [item for items in periods.values() for item in items][:4]:
        name = wrong["name"] or "all sheets together"
        if wrong["kind"] == "base":
            asks.append("Your text gives %s for %s: that is the change against the full year "
                        "%s, but the current year runs only to the end of its period. Compare "
                        "the same periods: against the same period of %s it is %s." % (
                            wrong["said"], name, wrong["year"], wrong["year"], wrong["want"]))
        elif wrong["kind"] == "rows":
            asks.append("Your text gives %s for %s: that is computed from the sums of the "
                        "sheet's rows, which do not add up to its own total row. Compute it "
                        "from the total row's figures: against the same period of %s it is "
                        "%s." % (wrong["said"], name, wrong["year"], wrong["want"]))
        elif wrong["kind"] == "year":
            # 50/2 (AI2): the two years of a sheet swapped
            asks.append("Your text gives %s for %s in %s, but that is the sheet's figure of "
                        "%s: its %s figure is %s (%s). Give each year its own column's "
                        "figure." % (wrong["said"], name, wrong["year"], wrong["other"],
                                     wrong["year"], wrong["want"], wrong["column"]))
        else:
            asks.append("Your text gives %s for %s, but the sheet's own total row gives %s "
                        "(%s): write the total row's figure." % (
                            wrong["said"], name, wrong["want"], wrong["column"]))
    return asks


def _ranks(found, report):
    """44/3 (AF4): {where: [finding]} of the sentences that rank a table's rows otherwise
    than the table does (rank_claims.misranked)."""
    out = {}
    for where, value in _texts(found):
        wrong = rank_claims.misranked(value, report["tables"], _written_figures)
        if wrong:
            out[where] = wrong
    return out


def _counts(found, report):
    """AJ2: {where: [finding]} of the counts the text gives of a thing the tables count
    otherwise ("hat munkavállaló" over seven, count_claims.wrong)."""
    out = {}
    for where, value in _texts(found):
        facts = report.get("settled_categories")
        lang, total = report.get("lang"), report.get("settled_category_total")
        wrong = returns_checks.prose_claims(value, facts, lang, total)
        settled = [(item["start"], item["stop"]) for item in wrong]
        settled += returns_checks.verified_share_spans(value, facts, lang, total)
        wrong += [item for item in count_claims.wrong(value, report["tables"],
                                                     report.get("request"))
                  if not any(item["start"] < stop and item["stop"] > start
                             for start, stop in settled)]
        if wrong:
            out[where] = wrong
    return out


def _identifier_claims(found, report):
    """{where: [finding]} for prose ids absent from the table(s) it discusses."""
    out = {}
    all_tables = report.get("tables") or []
    by_id = {table.get("id"): table for table in all_tables}
    for where, value in _texts(found):
        tables = all_tables
        kind, _, index = where.partition(":")
        if kind in ("heading", "text"):
            ids = found["sections"][int(index)].get("tables") or []
            tables = [by_id[item] for item in ids if item in by_id]
        wrong = count_claims.identifier_claims(value, tables)
        if wrong:
            out[where] = wrong
    return out


def _total_claims(found, report):
    """{where: [finding]} of monetary totals/currencies the output tables disprove."""
    out = {}
    tables = report.get("tables") or report.get("data_tables") or []
    for where, value in _texts(found):
        wrong = total_check.table_claims(value, tables)
        if wrong:
            out[where] = wrong
    return out


def _total_claim_ask(found):
    parts = []
    for item in found:
        if item["kind"] == "currency":
            expected = sorted({unit for _, _, _, unit in item["tables"]})
            parts.append("\"%s\" uses currency %s; the result tables write %s" % (
                item["written"], item["unit"], ", ".join(expected)))
        else:
            expected = ", ".join(str(value) for value in item["values"])
            parts.append("\"%s %s\" does not equal the result table total %s %s" % (
                item["written"], item["unit"], expected, item["unit"]))
    return ("Your prose gives monetary totals or currencies the result tables do not: %s. "
            "Read the table's total row and write its amount and currency exactly, or leave "
            "the amount out." % "; ".join(parts[:4]))


def _settle_total_claims(report, result, found):
    wrong = _total_claims(found, report)
    if not wrong:
        return {}
    items = [item for values in wrong.values() for item in values]
    editor = report["editor"]
    editor["total_claims"] = [
        {"kind": item["kind"], "written": item["written"], "unit": item["unit"]}
        for item in items
    ]
    for index, item in enumerate(items):
        editor["total_claims"][index]["where"] = next(
            where for where, values in wrong.items() if item in values)
        report["controls"].append({
            "name": "prose_total_%d" % (index + 1),
            "rule": _total_claim_ask([item]),
            "uses": [], "engine": True, "wording": {
                "key": "control_prose_total",
                "written": item["written"], "currency": item["unit"],
            },
            "sql": None, "table": None, "rows": 1, "sample": None,
            "status": "failed", "error": None, "unchecked": None,
        })
    report.update(status=PARTIAL, stop_code="prose_total",
                  status_line=phrase("status_partial", report["lang"]))
    result["status"] = PARTIAL
    result["error"] = {
        "code": "prose_total",
        "message": "the report prose still disagrees with a result table's total or currency",
    }
    return wrong


def _settle_table_period_claims(report, result, found, store):
    """Fail partial when report prose and a sheet's result percentage disagree."""
    if store is None:
        return []
    tables = report.get("tables") or report.get("data_tables") or []
    wrong = {}
    for where, value in _texts(found):
        claims = period_checks.prose_table_percent_claims(value, store, tables)
        if claims:
            wrong[where] = claims
    for index, item in enumerate([item for values in wrong.values() for item in values]):
        values = ", ".join("%g" % value for value in item["values"])
        report["controls"].append({
            "name": "prose_period_%d" % (index + 1),
            "rule": "the prose percentage %s for %s disagrees with its result table (%s)" % (
                item["said"], item["name"], values),
            "uses": [], "engine": True,
            "wording": {"key": "control_prose_period", "name": item["name"],
                        "said": item["said"], "values": values},
            "sql": None, "table": None, "rows": 1, "sample": None,
            "status": "failed", "error": None, "unchecked": None,
        })
    if wrong:
        report["editor"]["table_period_claims"] = [
            dict(item, where=where) for where, values in wrong.items() for item in values]
        report.update(status=PARTIAL, stop_code="prose_table_period",
                      status_line=phrase("status_partial", report["lang"]))
        result["status"] = PARTIAL
        result["error"] = {
            "code": "prose_table_period",
            "message": "the report prose percentage disagrees with its result table",
        }
    return wrong
def _settle_count_claims(report, result, claims=None):
    """A count contradiction makes the result partial even when code repairs/removes it."""
    editor = report["editor"]
    if claims is None:
        claims = editor.get("count_claims_found") or []
    if not claims and not editor.get("counts_fixed") and not editor.get("count_claims"):
        return
    seen = {control["wording"].get("claim") for control in report["controls"]
            if (control.get("wording") or {}).get("key") == "control_prose_count"}
    offset = sum((control.get("name") or "").startswith("prose_count_")
                 for control in report["controls"])
    for index, claim in enumerate((claim for claim in dict.fromkeys(claims or ["count mismatch"])
                                   if claim not in seen), offset + 1):
        report["controls"].append({
            "name": "prose_count_%d" % index,
            "rule": "the prose count %s disagreed with a named result row" % claim,
            "uses": [], "engine": True,
            "wording": {"key": "control_prose_count", "claim": claim},
            "sql": None, "table": None, "rows": 1, "sample": None,
            "status": "failed", "error": None, "unchecked": None,
        })
    report.update(status=PARTIAL, status_line=phrase("status_partial", report["lang"]))
    if not report.get("stop_code"):
        report["stop_code"] = "prose_count"
        report["stopped"] = "the report prose disagreed with a result table's counts"
    result["status"] = PARTIAL
    if not isinstance(result.get("error"), dict) or report.get("stop_code") == "prose_count":
        result["error"] = {
            "code": "prose_count",
            "message": "the report prose disagreed with a result table's counts",
        }


def _rewrite(found, where, change):
    kind, _, index = where.partition(":")
    if kind in ("title", "summary"):
        found[kind] = change(found[kind])
    else:
        section = found["sections"][int(index)]
        field = "heading" if kind == "heading" else "text"
        section[field] = change(section[field])


def _fix_counts(found, report, counted, editor, grounding=None):
    """54/10 (AL14): a wrong count that has one count the tables give ("fünf Ziffern ... Rot"
    over four, the four listed) is written by the code, not asked for again (the model
    leaves the number out: "mehrere"); returns the counts still wrong."""
    if not counted:
        return counted
    fixed = 0
    for where, wrong in counted.items():
        def change(text, wrong=wrong):
            nonlocal fixed
            text, count = count_claims.repair(text, wrong)
            fixed += count
            if count and grounding is not None:
                for item in wrong:
                    for value in item.get("verified_share", ()):
                        grounding.add(value)
            return text
        _rewrite(found, where, change)
    if not fixed:
        return counted
    editor["counts_fixed"] = editor.get("counts_fixed", 0) + fixed
    return _counts(found, report)


def _remove_from(found, where, spans):
    kind, _, index = where.partition(":")
    if kind in ("title", "summary"):
        found[kind], removed = remove_sentences(found[kind], spans)
    else:
        section = found["sections"][int(index)]
        field = "heading" if kind == "heading" else "text"
        section[field], removed = remove_sentences(section[field], spans)
    return removed


def _call(model, system, user, history=None):
    reply = model(system, user, history=history, num_predict=EDITOR_NUM_PREDICT,
                  timeout=EDITOR_TIMEOUT)
    return reply.get("content") if isinstance(reply, dict) else reply


def _edit(report, result, model, grounding, items, background="", periods=()):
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
        first_counts = _counts(found, report)
        for wrong_items in first_counts.values():
            for item in wrong_items:
                claim = "%s %s" % (item["said"], item["noun"])
                editor.setdefault("count_claims_found", [])
                if claim not in editor["count_claims_found"]:
                    editor["count_claims_found"].append(claim)
        _fix_counts(found, report, first_counts, editor, grounding)
        total, bad = _check(found, grounding)
        if report["number_check"]["first"] is None:
            report["number_check"]["first"] = {
                "numbers": total, "grounded": total - sum(len(v) for v in bad.values())}
        missing = _missing_translations(report, items, translations)
        english = _english_words(report, found, user)
        ranks = _ranks(found, report)
        wrong_periods = _periods(found, periods)
        counted = _counts(found, report)
        amount_claims = _total_claims(found, report)
        item_claims = _identifier_claims(found, report)
        if not bad and not missing and not english and not ranks and not wrong_periods \
                and not counted and not amount_claims and not item_claims:
            break
        asks = _period_asks(wrong_periods)
        if counted:
            asks.append(count_claims.ask([item for items in counted.values()
                                          for item in items][:4]))
        if amount_claims:
            asks.append(_total_claim_ask(
                [item for items in amount_claims.values() for item in items][:4]))
        if item_claims:
            wrong = [item for values in item_claims.values() for item in values]
            asks.append("Your prose names identifiers that are not rows of the table(s) it "
                        "discusses: %s. Name only the identifiers in those tables."
                        % ", ".join(item["missing"][0] for item in wrong[:4]))
        for wrong in [item for found_ranks in ranks.values() for item in found_ranks][:4]:
            asks.append("Your text names %s as the %s rows of the table \"%s\" by \"%s\", but "
                        "the table's own order gives %s: name the rows in the table's order "
                        "(read them off the table, never pick them)." % (
                            ", ".join(wrong["named"]),
                            "largest" if wrong["largest_first"] else "smallest (most negative)",
                            wrong["table"], wrong["column"], ", ".join(wrong["expected"])))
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
        if english:
            editor["english"] = list(english)
            if report["lang"] == "hu":
                asks.append("Your Hungarian text carries English words (%s): write them "
                            "in Hungarian." % ", ".join(english[:8]))
            else:
                asks.append("Your %s text carries words of another language or an orphaned "
                            "fragment (%s): rewrite those sentences and table cells in %s."
                            % (LANG_NAMES[report["lang"]], ", ".join(english[:8]),
                               LANG_NAMES[report["lang"]]))
        prompt = " ".join(asks) + " Reply with the whole JSON object again."
    return found, translations


def _english_words(report, found, prompt):
    """Words of another supported language in an editor's prose or table cells."""
    lang = {"hu": "Hungarian", "en": "English", "da": "Danish", "de": "German"}.get(
        report.get("lang"))
    if lang not in answer_guard.LATIN_LANGS:
        return []
    texts = [value for _, value in _texts(found)] + [
        str(value) for value in (found.get("translations") or {}).values()]
    text = "\n".join(value for value in texts if value)
    base = answer_guard.english_words(text, prompt) if lang == "Hungarian" else []
    return base + [word for word in answer_guard.mixed_words(text, lang, prompt)
                   if word not in base]


def _missing_translations(report, items, translations):
    """The ids under TRANSLATE the editor has not translated yet, when it left out
    most of them (a stray miss keeps its English text)."""
    if report["lang"] == "en" or not items.items:
        return []
    missing = [key for key, source in items.items.items()
               if not translation_ok(source, translations.get(key))]
    # 52/5 (AJ5): a technical column name given back as it was is asked for again
    technical = [key for key, source in items.items.items()
                 if key not in missing and untranslated(source, translations.get(key))]
    return (missing if 2 * len(missing) > len(items.items) else []) + technical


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


def engine_notes(result, lang):
    """42/7 (AE6): office_agent's notes on the questions it dropped (JUDGED_NOTE,
    BEYOND_NOTE: an internal question name and English words), worded by the code in the
    report's language, each once."""
    notes = []
    for item in (result.get("plan") or {}).get("assumptions") or []:
        beyond = _BEYOND.match(str(item))
        note = phrase("judged_deviation", lang) if _JUDGED.match(str(item)) else \
            phrase("beyond_list", lang, codes=beyond.group(1)) if beyond else None
        if note and note not in notes:
            notes.append(note)
    return notes


def _placeholder_cells(report):
    """42/7 (AE6, UC14 "no commitment"): a text cell that is only one of the English
    placeholders the engine's prompt asks for, in the report's language; the result keeps
    the English one (compliance_guard and offer_lookup read it)."""
    if report["lang"] == "en":
        return
    index = LANGS.index(report["lang"]) - 1
    for table in report["tables"]:
        formats = table.get("formats") or []
        texts = [column for column, fmt in enumerate(formats) if fmt in ("auto", "text")]
        for row in table["rows"]:
            for column in texts:
                cell = row[column] if column < len(row) else None
                words = _PLACEHOLDERS.get(cell.strip().lower()) \
                    if isinstance(cell, str) else None
                if words:
                    word = words[index]
                    row[column] = word[:1].upper() + word[1:] if cell.strip()[:1].isupper() \
                        else word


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
        if batching.get("amounts"):
            notes.append(phrase("batch_amounts", lang))
        if batching.get("left_out"):
            notes.append(phrase("batch_left_out", lang, names=", ".join(
                str(name) for name in batching["left_out"])))
    elif batching.get("mode") == "first":
        notes.append(phrase("first_files", lang, files=batching.get("files") or 0,
                            read=batching.get("read") or 0))
    if batching.get("types"):
        notes.append(phrase("types_only", lang, types=", ".join(
            str(ext).lstrip(".").upper() for ext in batching["types"])))
    return notes


RELABEL_SYSTEM = """You write column headers of a table in LANGUAGE. Each item is the technical \\
name of a column (words joined by underscores or slashes, in English). Reply with one JSON object \\
only: {"labels": {"c1": "..."}}, one short header in LANGUAGE for every id: plain words, correct \\
spelling with every accent, no underscores or slashes, no English words, a single line. Keep \\
numbers, units and codes as they are."""
RELABEL_NUM_PREDICT = 1024


def _label_ok(source, label, lang):
    """A fallback header: a short single line of words in the report's language."""
    if not translation_ok(source, label) or technical_label(label.strip()) or \
            "_" in label or "/" in label or len(label.strip()) > 80:
        return False
    if _words_of(label) == _words_of(source):
        return False
    return lang != "hu" or not answer_guard.english_words(label)


def _relabel(report, originals, model):
    """52/5 (AJ5): the columns whose label is still the engine's technical name after the
    editor (it left it, gave it back as it was, or failed) get a header in the report's
    language from one short model call, checked by code (_label_ok); without an answer the
    name is shown as words. [(holder, key, index)] of the labels the model wrote, for the
    spelling check."""
    lang = report["lang"]
    if lang == "en":
        return []
    wanted = {}
    for table, columns in zip(report["tables"], originals):
        own = (table.get("wording") or {}).get("labels") or []
        for index, source in enumerate(columns):
            if index < len(own) and own[index].get(lang):
                continue
            if untranslated(source, table["columns"][index]):
                wanted.setdefault(source, []).append((table, index))
    if not wanted:
        return []
    ids = {"c%d" % (number + 1): source for number, source in enumerate(wanted)}
    written = {}
    if model is not None:
        try:
            reply = _call(model, RELABEL_SYSTEM.replace("LANGUAGE", LANG_NAMES[lang]),
                          json.dumps({"labels": ids}, ensure_ascii=False))
            data = json.loads(_json_text(reply)) if isinstance(reply, str) else {}
            labels = data.get("labels") if isinstance(data, dict) else None
            for key, source in ids.items():
                label = labels.get(key) if isinstance(labels, dict) else None
                if isinstance(label, str) and _label_ok(source, label, lang):
                    written[source] = " ".join(label.split())
        except Exception as e:  # noqa: BLE001 -- the names are shown as words instead
            if getattr(e, "code", None) == "cancelled":
                raise
    edited = []
    for source, places in wanted.items():
        for table, index in places:
            if source in written:
                table["columns"][index] = written[source]
                edited.append((table, "columns", index))
            else:
                table["columns"][index] = pretty_label(source)
    return edited


def _json_text(reply):
    text = reply.strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if 0 <= start < end else text


def _settle_identifier_claims(report, result, found):
    """A report that names different item ids than its tables can never be done."""
    wrong = _identifier_claims(found, report)
    items = [item for values in wrong.values() for item in values]
    if not items:
        return {}
    report["editor"]["item_claims"] = [
        {"where": where, "missing": item["missing"], "available": item["available"]}
        for where, values in wrong.items() for item in values]
    for index, item in enumerate(items, 1):
        report["controls"].append({
            "name": "prose_item_%d" % index,
            "rule": "report prose identifiers disagree with the result tables: %s" %
                    ", ".join(item["missing"]),
            "uses": [], "engine": True,
            "wording": {"key": "control_prose_item", "table": "Report prose",
                        "items": ", ".join(item["missing"])},
            "sql": None, "table": None, "rows": 1, "sample": None,
            "status": "failed", "error": None, "unchecked": None,
        })
    report.update(status=PARTIAL, stop_code="prose_item",
                  status_line=phrase("status_partial", report["lang"]))
    result["status"] = PARTIAL
    result["error"] = {"code": "prose_item",
                       "message": "report prose item identifiers disagree with the tables"}
    return wrong


def _management_summary(report, result):
    if report["status"] not in (DONE, PARTIAL) or not wants_management_summary(report["request"]):
        return
    lang = report["lang"]
    if not report["summary"]:
        # A compact result can be summarized verbatim. Never sample a detail list or
        # infer trends, totals or units from an intermediate table.
        for table in report["tables"]:
            if table["working"] or not 1 <= len(table["rows"]) <= 3 or len(table["columns"]) > 12:
                continue
            formats = column_formats(table)
            if not any(fmt.startswith(("percent:", "points:")) for fmt in formats):
                continue
            figures = []
            for row in table["rows"]:
                parts = [f"{label}: {display(value, fmt, lang)}"
                         for label, value, fmt in zip(table["columns"], row, formats)
                         if _is_number(value) and label]
                if parts:
                    label = row[0] if isinstance(row[0], str) else ""
                    figures.append((label + " – " if label else "") + ", ".join(parts))
            joined = "; ".join(figures)
            if joined and len(joined) <= 600:
                report["summary"] = phrase("summary_from_tables", lang, figures=joined)
                report["editor"]["summary_from_tables"] = True
                break
        result["status"] = PARTIAL
        report.update(status=PARTIAL, status_line=phrase("status_partial", lang))
        if not result.get("error"):
            message = phrase("stop_report_summary", lang)
            result["error"] = {"code": "report_summary", "message": message}
            report.update(stop_code="report_summary", stopped=message)
    if report["summary"]:
        report["not_covered"] = [note for note in report["not_covered"]
                                 if not (wants_management_summary(note) and
                                         re.search(r"\b(?:sql|pro[sz][ae]|steps?|lépés\w*)\b",
                                                   note, re.I))]


def describe(result, model=None, lang=None, store=None, texts=(), background=""):
    """The report description of an office agent result (see the module doc).
    `store` (the task's tablestore) and `texts` ([(path, text)] of the documents) widen
    the number check to the sources; `background` (the user's own profile, F1) goes
    after the editor's rules."""
    lang = report_lang(lang or result.get("lang"))
    if result.get("expense_audit_rebuilt"):
        model = None
    report = _base(result, lang)
    items, refs = _translatables(report, _technical_values(report, store, texts))
    found, translations = None, {}
    originals = [list(table["columns"]) for table in report["tables"]]
    if model is not None and result.get("status") != QUESTION:
        grounding = grounding_of(result, store, texts)
        periods = period_checks.text_refs(store) if store is not None else []
        found, translations = _edit(report, result, model, grounding, items, background,
                                    periods)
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
            # 44/3 (AF4): a ranking the editor did not set right goes, as a figure would
            for where, wrong in _ranks(found, report).items():
                text = dict(_texts(found))[where]
                spans = [(at, at + 1, "") for item in wrong
                         for at in [item["start"]] + [i + 1 for i in range(item["start"],
                                                                           item["end"] - 1)
                                                      if text[i] == "\n"]]
                removed = _remove_from(found, where, spans)
                report["editor"].setdefault("misranked", []).extend(removed)
            # 45/2 (AG2): a sentence still measuring against the full year, or still giving
            # a sheet a figure its total row does not hold, goes
            for where, wrong in _periods(found, periods).items():
                spans = [(item["start"], item["start"] + 1, "") for item in wrong]
                removed = _remove_from(found, where, spans)
                report["editor"].setdefault("period_claims", []).extend(removed)
            # AJ2: a count the tables do not give, still there after the second call, goes
            for where, wrong in _counts(found, report).items():
                spans = [(item["start"], item["start"] + 1, "") for item in wrong]
                removed = _remove_from(found, where, spans)
                report["editor"].setdefault("count_claims", []).extend(removed)
            if any(control.get("status") == "failed" for control in report["controls"]):
                # 40/5: no "consistent" beside a failed control
                for where, value in _texts(found):
                    spans = clean_claims(value)
                    if not spans:
                        continue
                    kind, _, index = where.partition(":")
                    if kind in ("title", "summary"):
                        found[kind], removed = remove_sentences(found[kind], spans)
                    else:
                        section = found["sections"][int(index)]
                        field = "heading" if kind == "heading" else "text"
                        section[field], removed = remove_sentences(section[field], spans)
                    report["editor"].setdefault("contradicted", []).extend(removed)
    report["editor"]["status"] = "written" if found is not None else \
        ("failed" if model is not None and result.get("status") != QUESTION else "none")
    edited = _apply_translations(report, items, refs, translations)
    _readable_headers(report, _source_headers(store), lang)
    _readable_values(report, store, texts)
    _accented_headers(report, store, texts, result.get("request"), lang)
    edited += _relabel(report, originals, model)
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
    report["assumptions"] += engine_notes(result, lang)
    _placeholder_cells(report)
    report["assumptions"] += [phrase("refine_restored", lang, table=table["name"])
                              for table in report["tables"] if table.get("restored")]
    if found is not None:
        _settle_total_claims(report, result, found)
        _settle_table_period_claims(report, result, found, store)
        _settle_identifier_claims(report, result, found)
        _settle_count_claims(report, result)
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
    _collapse(report)
    _fix_english(report, result, store, texts, model)
    planned = _plan_labels(report, edited, store)
    _near_source_labels(report, result, store, texts, planned)
    _spell(report, result, model, store, texts, labels=list(edited) + planned)
    _mark_scripts(report, result, store, texts, engine=True)
    _mark_instructions(report, result, store, texts)
    _management_summary(report, result)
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

# X47: a letter is one running text, never a table or a list of its points.
PROSE_LETTER = """

THE TEXT IS A LETTER: the REQUEST asks for a letter. Write it as one running letter in \
LANGUAGE, from the sender the request names (else the company of the background, when it \
gives one). The sections are the letter's parts in their order, each with an empty \
heading: the addressee (when the sources name one), the salutation, two to five \
paragraphs of running sentences, the closing with the sender's name. No bullet lines, no \
numbered points, no table, no headings. A date only as the sources or the request write \
it. The title is the letter's subject; the summary is one plain sentence naming the matter \
the letter deals with and its main result, not the letter itself (it must not begin with "The \
letter" and must not say on whose side it is written; it is not printed in the letter)."""
PROSE_LETTER_SELF = {
    "en": r"(?:the|this|our)\s+(?:cover\s+)?(?:letter|e-?mail|message)",
    "hu": r"(?:a|az|ez a|ezen)\s+(?:kísérő|kisero)?\s*(?:levél|level|e-?mail|üzenet)",
    "da": r"(?:det|dette|vores)\s+(?:følge)?brev",
    "de": r"(?:der|dieser|unser)\s+(?:begleit)?(?:brief|schreiben|e-?mail)",
}


def letter_summary(summary, title, lang):
    """48/7 (AH5): a letter's one-sentence summary that talks about the letter itself
    ("A levél a ... oldaláról ... hogy") reads as a muddle whoever wrote it: the title,
    the letter's subject, stands in for it. Not model-dependent: the check is on the
    first words only, so a summary about the matter is kept."""
    text = " ".join(str(summary or "").split())
    pattern = PROSE_LETTER_SELF.get(lang) or PROSE_LETTER_SELF["en"]
    if text and re.match(pattern + r"\b", text, re.IGNORECASE):
        return " ".join(str(title or "").split())
    return text
PROSE_TABLE_ROWS = 40   # the rows of a table given to the writer of a letter
_LIST_MARK = re.compile(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+")


def prose_prompt(result, texts, context=None, findings=()):
    import office_agent
    lines = ["REQUEST:", str(result.get("request") or "")[:3000]]
    if context:
        # W5: a refinement rewrites the result it refines (task_context.build)
        lines += ["", str(context)]
    if findings:
        # 36/3 (Z4): the letter is written from the task's findings
        lines += ["", letter_findings.prompt_block(findings)]
    filled = [table for table in result.get("tables") or [] if table.get("rows")]
    if filled:
        # X47: a letter's points the steps put in a table are material for its text
        lines += ["", "TABLES (computed from the sources; material, not the text's form):"]
        for table in filled:
            lines.append("%s: %s" % (table.get("name") or "", " | ".join(
                str(column) for column in table.get("columns") or [])))
            lines += [" | ".join(_prompt_cell(value) for value in row)[:600]
                      for row in table["rows"][:PROSE_TABLE_ROWS]]
    elif result.get("tables"):
        lines += ["", "TABLES (computed, no rows): " + ", ".join(
            str(table.get("name") or "") for table in result["tables"])]
    lines += ["", "SOURCES:", office_agent.texts_block(texts) or "(none)"]
    return "\n".join(lines)


def describe_prose(result, model, lang=None, store=None, texts=(), background="",
                   context=None, letter=False, stands_for=(), findings=None,
                   findings_error=None):
    """R-M16: the report of a task that calculates nothing: its text written from the
    documents (`texts`, [(path, text)]) by one model call and one correction, every
    number checked against the sources and the request (a sentence holding one they do
    not is removed). None when the model gave no usable text. The tables of `result`
    (none or without rows) stay as they are. `context`: the conversation block of a
    follow-up or a refinement (task_context.build), read with the REQUEST. `letter`
    (X47): the text is a running letter (PROSE_LETTER), its parts without headings and
    the .docx without the summary. `stands_for` (34/3): the names of the steps the text
    itself stands for (a letter the planner planned as a step): they are not listed as
    not computed. `findings` (36/3, Z4): a letter's findings (letter_findings_of): the
    writer gets them, a finding its letter leaves out is asked for in the correction,
    then added by the code or flagged (_settle_findings); `findings_error`: why the list
    could not be made. AK22: the text's counts are held to the computed tables
    (count_claims, asked in the correction, a sentence still wrong taken out), as a
    calculated report's are."""
    checking = bool(letter) and findings is not None
    findings = list(findings or []) if checking else []
    lang = report_lang(lang or result.get("lang"))
    report = _base(result, lang)
    report["not_computed"] = [item for item in report["not_computed"]
                              if item["name"] not in stands_for]
    report["prose"] = True
    if letter:
        report["letter"] = True
    report["tables"] = []
    # AH3: the workbook has no letter: it takes the tables the task calculated
    report["data_tables"] = [dict(table, name=pretty_label(table["name"]),
                                  columns=[pretty_label(c) for c in table["columns"]])
                             for table in _tables(result, lang) if table["rows"]]
    # 50/3 (AI3): their headers read as the result tables' do (source headers, accents)
    _readable_headers(report, _source_headers(store), lang, tables=report["data_tables"])
    _readable_values(report, store, texts, tables=report["data_tables"])
    _accented_headers(report, store, texts, result.get("request"), lang,
                      tables=report["data_tables"])
    report["status_line"] = phrase("status_prose", lang)
    # the planner's words are about a calculation that did not take place
    report["assumptions"], report["not_covered"] = [], []
    if model is None or not texts:
        return None
    grounding = grounding_of(result, store, texts)
    system = PROSE_SYSTEM.replace("LANGUAGE", LANG_NAMES[lang]) + \
        (PROSE_LETTER.replace("LANGUAGE", LANG_NAMES[lang]) if letter else "") + \
        ("\n\n" + background if background else "")
    user = prose_prompt(result, texts, context, findings)
    editor = report["editor"]
    counting = {"tables": report["data_tables"], "request": result.get("request")}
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
        _fix_counts(found, counting, _counts(found, counting), editor)
        total, bad = _check(found, grounding)
        if report["number_check"]["first"] is None:
            report["number_check"]["first"] = {
                "numbers": total, "grounded": total - sum(len(v) for v in bad.values())}
        english = _english_words(report, found, user)
        left = letter_findings.missing(findings, found["sections"])
        # AK22: a count the computed tables do not give ("8 geänderte Ziffern" over nine)
        counted = _counts(found, counting)
        amount_claims = _total_claims(found, {"tables": report["data_tables"]})
        if not bad and not english and not left and not counted and not amount_claims:
            break
        asks = []
        if counted:
            asked = [item for items in counted.values() for item in items][:4]
            editor.setdefault("counts_asked", []).extend(
                "%s %s" % (item["said"], item["noun"]) for item in asked)
            asks.append(count_claims.ask(asked))
        if amount_claims:
            asks.append(_total_claim_ask(
                [item for items in amount_claims.values() for item in items][:4]))
        if bad:
            written = []
            for spans in bad.values():
                written += [value for _, _, value in spans if value not in written]
            asks.append("These numbers in your text are not in the sources or the request: "
                        "%s. Rewrite the text without them." % ", ".join(written[:30]))
        if english:
            # test 9 (X40): as the editor of a calculated report is asked (_edit)
            editor["english"] = list(english)
            asks.append("Your %s text carries English words (%s): write them in %s."
                        % (LANG_NAMES[lang], ", ".join(english[:8]), LANG_NAMES[lang]))
        if left:
            # 36/3 (Z4): a finding of the task the letter left out
            editor["findings_asked"] = len(left)
            asks.append(letter_findings.ask_again(left))
        prompt = " ".join(asks) + " Reply with the whole JSON object again."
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
    # AK22: as a calculated report's (AJ2), a count still wrong after the correction goes
    for where, wrong in _counts(found, counting).items():
        spans = [(item["start"], item["start"] + 1, "") for item in wrong]
        editor.setdefault("count_claims", []).extend(_remove_from(found, where, spans))
    report["editor"]["status"] = "written"
    report["title"] = found["title"] or phrase("task_result", lang)
    report["summary"] = found["summary"]
    if letter:
        report["summary"] = letter_summary(report["summary"], report["title"], lang)
    report["sections"] = [dict(section, tables=[]) for section in found["sections"]
                          if section["heading"] or section["text"]]
    if letter:
        # X47: a letter's parts are its paragraphs: no heading, no bullet or number marks
        report["sections"] = [dict(section, heading="", text="\n".join(
            _LIST_MARK.sub("", line) for line in section["text"].splitlines()))
            for section in report["sections"] if section["text"].strip()]
    if not (report["summary"] or any(section["text"] for section in report["sections"])):
        return None
    _settle_total_claims(report, result, found)
    report["assumptions"] = coverage_notes(result, lang)
    if letter and findings:
        _add_findings(report, findings, grounding)
    _collapse(report)
    _fix_english(report, result, store, texts, model)
    if checking:
        # 39/4 (AB7): before the spelling check, so the notes naming the findings (the
        # model's own words) are checked too
        _settle_findings(report, findings, findings_error)
    _spell(report, result, model, store, texts)
    _mark_scripts(report, result, store, texts, engine=False)
    _mark_instructions(report, result, store, texts)
    _screen_texts(report)
    return report


def letter_findings_of(result, model, texts, context=None, store=None):
    """36/3 (Z4): (findings, error) of a letter (letter_findings.collect: the model's
    list from the writer's own prompt, then the tables' problem rows, then (39/4) the
    problems the code finds in the sources' tables, `store`'s and the texts'), or
    (None, None) when ADAPTER_LETTER_FINDINGS is off."""
    if letter_findings.mode() == "off":
        return None, None
    lang = report_lang(result.get("lang"))
    return letter_findings.collect(result, texts, model, LANG_NAMES[lang],
                                   prose_prompt(result, texts, context), store=store,
                                   code=lang)


def _grounded_statements(findings, grounding):
    """The model's findings whose statement, its sentences with a number the sources do
    not write removed, still writes every identifier: [(finding, text)]. A table row's
    finding is no sentence for a letter and is never added by the code."""
    out = []
    for finding in findings:
        if finding.get("origin") != "model":
            continue
        text = remove_sentences(finding["statement"],
                                ungrounded(finding["statement"], grounding))[0].strip()
        if text and letter_findings.covered(finding, text):
            out.append((finding, text))
    return out


def _add_findings(report, findings, grounding):
    """36/3 (Z4): the findings the letter still leaves out after its correction, added
    by the code as one paragraph before the closing (ADAPTER_LETTER_FINDINGS=on)."""
    if letter_findings.mode() != "on":
        return
    left = letter_findings.missing(findings, report["sections"])
    added = _grounded_statements(left, grounding)
    if not added:
        return
    sections = report["sections"]
    sections.insert(len(sections) - 1 if len(sections) >= 2 else len(sections), {
        "heading": "", "tables": [], "findings_added": True,
        "text": letter_findings.paragraph([text for _, text in added], report["lang"])})
    report["editor"]["findings_added"] = [text for _, text in added]


def _settle_findings(report, findings, error=None):
    """36/3 (Z4): the control that the letter states every finding of the task: passed,
    or failed with the findings it leaves out (the result is then partial,
    prose_task.finish); skipped when the list could not be made. The findings the code
    added and those left out are named among the notes."""
    lang = report["lang"]
    left = letter_findings.missing(findings, report["sections"])
    added = report["editor"].get("findings_added") or []
    report["findings"] = {"items": [dict(finding) for finding in findings], "added": added,
                          "missing": [finding["statement"] for finding in left],
                          "error": error}
    if findings:
        report["controls"].append({
            "kind": "task", "rule": phrase("letter_findings_rule", lang, n=len(findings)),
            "status": "failed" if left else "passed", "rows": len(left) or None,
            "worded": True})
    elif error:
        report["controls"].append({"kind": "task", "rule": phrase(
            "letter_findings_rule", lang, n=0), "status": "skipped", "rows": None,
            "worded": True})
    if added:
        report["assumptions"].append(phrase("letter_findings_added", lang,
                                            items="; ".join(added)))
    if left:
        report["assumptions"].append(phrase("letter_findings_missing", lang, items="; ".join(
            finding["statement"] for finding in left)))


def letter_template(result, lang=None, stands_for=(), sender=None, findings=None,
                    texts=()):
    """34/3: the letter worded by the code when the model wrote none (describe_prose gave
    None twice): salutation, what goes with it (the names of the computed tables with
    rows), the closing signed by `sender` ({"name", "role", "company"}: the requester's
    own profile and the company profile; a part not known stays a placeholder). The
    tables stay with it as its material; the result is partial with the stop
    letter_template, which says why, and its status line says it is a template to
    complete. 36/3 (Z4): the model's `findings` whose statements the sources (`texts`)
    ground follow the body as one paragraph; the control says whether every finding is
    in it."""
    lang = report_lang(lang or result.get("lang"))
    report = _base(result, lang)
    report["not_computed"] = [item for item in report["not_computed"]
                              if item["name"] not in stands_for]
    report.update(prose=True, letter=True, status=PARTIAL, stop_code="letter_template",
                  stopped="the language model gave no usable letter text",
                  status_line=phrase("status_letter_template", lang),
                  title=phrase("letter_template_title", lang), summary="",
                  assumptions=[], not_covered=[])
    report["editor"]["status"] = "template"
    left, right = _COLUMN_QUOTES[lang]
    names = [left + table["name"] + right for table in report["tables"]
             if table.get("rows") and table.get("name")]
    body = phrase("letter_template_items", lang, items=", ".join(names)) if names else \
        phrase("letter_template_plain", lang)
    sender = {key: " ".join(str(value or "").split())
              for key, value in (sender or {}).items()}
    signature = [phrase("letter_template_closing", lang),
                 sender.get("name") or phrase("letter_template_signer", lang)]
    if sender.get("name") and sender.get("role"):
        signature.append(sender["role"])
    signature.append(sender.get("company") or phrase("letter_template_company", lang))
    report["sections"] = [{"heading": "", "text": text, "tables": []} for text in (
        phrase("letter_template_salutation", lang), body,
        phrase("letter_template_contact", lang), "\n".join(signature))]
    if findings is not None:
        added = _grounded_statements(findings, grounding_of(result, None, texts)) \
            if letter_findings.mode() == "on" else []
        if added:
            report["sections"].insert(2, {
                "heading": "", "tables": [], "findings_added": True,
                "text": letter_findings.paragraph([text for _, text in added], lang)})
        _settle_findings(report, findings)
    if report["tables"]:
        report["sections"].append({"heading": phrase("tables", lang), "text": "",
                                   "tables": [table["id"] for table in report["tables"]]})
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


def _script_sources(result, store, texts):
    """The text a foreign run of the report may come from: the request, the documents,
    the source tables and what the result shows, whose texts the engine has already
    marked (office_agent), never its queries."""
    parts = [result.get("request")]
    parts += [part for path, text in texts or () for part in (path, text)]
    for table in result.get("tables") or []:
        parts += [table.get("name")] + list(table.get("columns") or [])
        parts += [cell for row in table.get("rows") or [] for cell in row
                  if isinstance(cell, str)]
    plan = result.get("plan") or {}
    parts += [plan.get("summary")] + list(plan.get("assumptions") or []) + \
        list(plan.get("not_covered") or [])
    parts += [question.get("question") for question in result.get("questions") or []]
    parts += [control.get("rule") for control in result.get("controls") or []]
    parts += [step.get(key) for step in result.get("steps") or [] for key in ("title", "task")]
    sources = result.get("sources") or {}
    parts += list(sources.get("documents") or [])
    parts += [item.get(key) for item in sources.get("tables") or [] for key in ("path", "sheet")]
    for table in (store.catalog() if store is not None else ()):
        if table.get("kind") != "source":
            continue
        parts += [column.get("original") for column in table.get("columns") or []]
        parts += [cell for row in store.table(table["name"])["rows"] for cell in row
                  if isinstance(cell, str) and answer_guard.has_foreign(cell)]
    return "\n".join(str(part) for part in parts if part)


_IDENTIFIER = re.compile(r"[a-z0-9_]+")


def _spelling_sources(result, store, texts):
    """_script_sources without the words the planner wrote itself: a plan table's name and
    the labels of its columns no source holds (42/7, AE8 UC04 .59 "Összoglaló" 5/5: the
    plan's table name counted as a source's word, so the spelling check passed it in the
    name and in every heading that repeats it). A column's identifier ("difference",
    "tervezett_uzemido_min") stays: the report's text names the column by it."""
    tables = []
    for table in result.get("tables") or []:
        if (table.get("origin") or "plan") == "plan":
            sourced = table.get("sourced") or []
            table = dict(table, name="", columns=[
                column for index, column in enumerate(table.get("columns") or [])
                if (index < len(sourced) and sourced[index]) or
                _IDENTIFIER.fullmatch(str(column))])
        tables.append(table)
    return _script_sources(dict(result, tables=tables), store, texts)


def _model_ask(model, num_predict, timeout, sampling):
    def ask(system, user):
        reply = model(system, user, num_predict=num_predict, timeout=timeout,
                      sampling=dict(sampling))
        return reply.get("content") if isinstance(reply, dict) else reply
    return ask


def _plan_labels(report, edited, store=None):
    """42/7 (AE8, UC04 .59 "Összoglaló" 5/5): [(holder, key, index)] of the table names and
    column labels the planner wrote in the report's language itself, so the editor had
    nothing to translate (_apply_translations gave them back as they were): the model's
    words too, checked by _spell like the translated ones. Never a source's header, the
    box's own wording or a recipe's name."""
    if report["lang"] == "en":
        return []
    lang = report["lang"]
    have = {(id(holder), key, index) for holder, key, index in edited or ()}
    headers = set(_source_headers(store).values())
    found = []
    for table in report["tables"]:
        wording = table.get("wording") or {}
        own = wording.get("labels") or []
        sourced = table.get("sourced") or []
        heads = table.get("columns_source") or table["columns"]
        if table.get("origin") != "recipe" and not (wording.get("title") or {}).get(lang) \
                and (id(table), "name", None) not in have and table.get("name"):
            found.append((table, "name", None))
        for index, label in enumerate(table["columns"]):
            head = heads[index] if index < len(heads) else label
            if (id(table), "columns", index) in have or not isinstance(label, str) or \
                    (index < len(own) and own[index].get(lang)) or \
                    _kept_header(sourced, index, head) or table.get("origin") == "recipe" or \
                    label in headers:
                continue
            found.append((table, "columns", index))
    return found


NEAR_LABEL_LETTERS = 6


def _term_words(result, store, texts):
    """The words (lower case) of the request, the documents and the source headers."""
    words = set()
    left = MAX_ACCENT_TEXT
    for item in [result.get("request")] + list(texts or ()):
        text = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else item
        text = str(text or "")[:left]
        words.update(word.lower() for word in _WORD.findall(text))
        left -= len(text)
        if left <= 0:
            break
    for table in (store.catalog() if store is not None else ()):
        if table.get("kind") == "source":
            for column in table.get("columns") or []:
                words.update(word.lower() for word in
                             _WORD.findall(str(column.get("original") or "")))
    return words


def _near_source_labels(report, result, store, texts, labels):
    """42/7 (AE8, UC20 .59 "Elérés" for "Eltérés"): a word of a label the model wrote
    (`labels`, _plan_labels) that is no word of the request, the documents or the source
    headers, but one of their words of NEAR_LABEL_LETTERS letters or more without one
    inner letter (not its first, not one of its last three: an ending stays, "teljesítések"
    is no slip of "teljesítésnek"), and only one such word, takes that word. Both are real
    words, so the dictionary cannot tell them apart."""
    if report["lang"] == "en" or not labels:
        return
    terms = _term_words(result, store, texts)
    if not terms:
        return
    shorter = {}
    for term in terms:
        if len(term) <= NEAR_LABEL_LETTERS:
            continue
        for position in range(1, len(term) - 3):
            shorter.setdefault(term[:position] + term[position + 1:], set()).add(term)

    def swap(match):
        word = match.group(0)
        lower = word.lower()
        if len(lower) < NEAR_LABEL_LETTERS or lower in terms:
            return word
        found = shorter.get(lower) or ()
        if len(found) != 1:
            return word
        term = next(iter(found))
        if word.isupper():
            return term.upper()
        return term[:1].upper() + term[1:] if word[:1].isupper() else term

    for holder, key, index in labels:
        value = holder.get(key) if index is None else holder[key][index]
        if not isinstance(value, str):
            continue
        value = _WORD.sub(swap, value)
        if index is None:
            holder[key] = value
        else:
            holder[key][index] = value


_JOINED_SUM = re.compile(r"(?<![\w+])(\d+)\+([^\W\d_]+)\+(\d+)[+ ]?\2\b")


def joined_sums(text):
    """50/13 (AI14): a sum of two durations a writer ran together with plus signs
    ("24+hó+12 hó") written out again ("24 hó + 12 hó")."""
    return _JOINED_SUM.sub(r"\1 \2 + \3 \2", text) if isinstance(text, str) and "+" in text \
        else text


def _collapse(report):
    """42/7 (AE18): the degenerate runs of the editor's own text (answer_guard.
    collapse_degenerate): its title, summary, sections, notes and questions. 50/13 (AI14):
    and the sums of durations the writer's text cells and sentences ran together."""
    def one(text):
        return joined_sums(answer_guard.collapse_degenerate(text)[0]) \
            if isinstance(text, str) else text
    for table in (report.get("tables") or []) + (report.get("data_tables") or []):
        formats = table.get("formats") or []
        for row in table.get("rows") or []:
            for column, cell in enumerate(row):
                if isinstance(cell, str) and (column >= len(formats)
                                              or formats[column] in ("auto", "text")):
                    row[column] = joined_sums(cell)
    report["title"] = one(report["title"])
    report["summary"] = one(report["summary"])
    for section in report["sections"]:
        section["heading"] = one(section.get("heading"))
        section["text"] = one(section.get("text"))
    for key in ("assumptions", "not_covered"):
        report[key] = [one(item) for item in report[key]]
    for question in report["open_questions"]:
        question["question"] = one(question.get("question"))


def _fix_english(report, result, store=None, texts=(), model=None):
    """Test 9 (X40, UC14): the English connectives ("however") left in a Hungarian report's
    own text after its editor (title, summary, sections, notes), replaced word by word
    (answer_guard.replace_english); test 10 (33/6, CP-5 "Egy further megállapítás"): with
    `model` and ADAPTER_SPELLCHECK=fix the other English words too, by the model's
    corrections (answer_guard.fix_english). The words of the request and the sources stay."""
    if report["lang"] != "hu" or \
            answer_guard.names_language(str(result.get("request") or "")):
        return
    lang = LANG_NAMES[report["lang"]]
    allowed = []
    ask = _model_ask(model, spelling.NUM_PREDICT, spelling.MODEL_TIMEOUT, spelling.SAMPLING) \
        if model is not None and spelling.mode() == "fix" else None

    def fix(text):
        if not text or not isinstance(text, str) or not answer_guard.english_words(text):
            return text
        if not allowed:
            allowed.append(_script_sources(result, store, texts))
        text = answer_guard.replace_english(text, lang, allowed[0])[0]
        if ask is not None and answer_guard.english_words(text, allowed[0]):
            text = answer_guard.fix_english(text, lang, allowed[0], ask=ask)[0]
        return text
    report["title"] = fix(report["title"])
    report["summary"] = fix(report["summary"])
    for section in report["sections"]:
        section["heading"] = fix(section.get("heading"))
        section["text"] = fix(section.get("text"))
    for key in ("assumptions", "not_covered"):
        report[key] = [fix(item) for item in report[key]]
    for question in report["open_questions"]:
        question["question"] = fix(question.get("question"))


def _spell(report, result, model, store=None, texts=(), labels=()):
    """Tests 6-7 (V4): the misspelt words of the editor's own text (title, summary, section
    headings and texts; test 10, Z8: the notes and open questions too; 41/5, AD9 UC04
    "Elterési szint": the table names, column labels, codes, control rules and parameter
    labels it translated, `labels` [(holder, key, index)] of _apply_translations; never a
    source's header, the box's own wording, a cell or a source's words) corrected by one short
    model call (spelling.py, ADAPTER_SPELLCHECK); `editor.spelling` says what it did. Test
    10 (33/6): then the broken sentences of a Hungarian report smoothed by one more short
    call (answer_guard.smooth_texts, ADAPTER_SMOOTH); `editor.smoothed` counts them."""
    if model is None or report["editor"].get("status") != "written" or \
            spelling.mode() == "off":
        return
    fields = [("title", None), ("summary", None)] + [
        (key, index) for index in range(len(report["sections"])) for key in ("heading", "text")]
    # Test 10 (Z8): the notes and the questions the user reads are the model's words too
    notes = [(report[key], index) for key in ("assumptions", "not_covered")
             for index, item in enumerate(report.get(key) or []) if isinstance(item, str)] + [
        (question, "question") for question in report.get("open_questions") or []
        if isinstance(question.get("question"), str)]

    def label_of(holder, key, index):
        try:
            value = holder.get(key) if index is None else holder[key][index]
        except (KeyError, IndexError, TypeError):
            return ""
        return value if isinstance(value, str) else ""

    labels = [where for where in labels or () if label_of(*where)]

    def get(key, index):
        return report[key] if index is None else report["sections"][index].get(key) or ""

    # a translated label is the editor's word, not the sources'
    translated = {(id(holder), key, index) for holder, key, index in labels}
    allowed = "\n".join([_spelling_sources(result, store, texts)] + [
        part for table in report["tables"]
        for part in ([table.get("name") or ""] if (id(table), "name", None) not in translated
                     else []) + [
            column for index, column in enumerate(table.get("columns") or [])
            if (id(table), "columns", index) not in translated]])

    ask = _model_ask(model, spelling.NUM_PREDICT, spelling.MODEL_TIMEOUT, spelling.SAMPLING)
    out, stats = spelling.check_texts([get(key, index) for key, index in fields] +
                                      [holder[key] for holder, key in notes] +
                                      [label_of(*where) for where in labels],
                                      report["lang"], allowed, ask=ask)
    for (holder, key, index), value in zip(labels, out[len(fields) + len(notes):]):
        if value == label_of(holder, key, index):
            continue
        if index is None:
            holder[key] = value
        else:
            holder[key][index] = value
    for (holder, key), value in zip(notes, out[len(fields):len(fields) + len(notes)]):
        holder[key] = value
    out = out[:len(fields)]
    smoothed = 0
    if spelling.mode() == "fix" and answer_guard.smooth_on() and report["lang"] == "hu":
        # Test 10 (33/6, CP-5 "Jelen leveled … kísérlem meg"): the broken sentences
        out, smoothed = answer_guard.smooth_texts(
            out, LANG_NAMES[report["lang"]], allowed,
            ask=gpu_gate.bounded(
                _model_ask(model, answer_guard.SMOOTH_PREDICT, answer_guard.SMOOTH_TIMEOUT,
                           {"temperature": 0}),
                answer_guard.smooth_budget(), "report smoothing"),
            unknown=lambda words: spelling.unknown_words(words, report["lang"]),
            doubtful=(stats or {}).get("kept") or ())
    if not stats and not smoothed:
        return
    for (key, index), value in zip(fields, out):
        if index is None:
            report[key] = value
        else:
            report["sections"][index][key] = value
    if smoothed:
        report["editor"]["smoothed"] = smoothed
    if not stats:
        return
    report["editor"]["spelling"] = {key: stats[key] for key in ("unknown", "fixed", "seconds")
                                    if stats.get(key)}


def _mark_scripts(report, result, store=None, texts=(), engine=True):
    """A run of a foreign writing system the editor wrote (its title, summary,
    sections and translations) that no source holds, marked "[…]" (answer_guard); the
    note among the assumptions counts these and, with `engine`, the engine's marks in
    the result (its note was left out of the assumptions in _base())."""
    lang = LANG_NAMES[report["lang"]]
    if not answer_guard.checked(lang, str(result.get("request") or "")):
        return
    mark = answer_guard.Marker(lambda: _script_sources(result, store, texts))
    report["title"] = mark(report["title"])
    report["summary"] = mark(report["summary"])
    for section in report["sections"]:
        section["heading"] = mark(section.get("heading"))
        section["text"] = mark(section.get("text"))
    for table in report["tables"]:
        table["name"] = mark(table.get("name"))
        table["columns"] = [mark(column) for column in table.get("columns") or []]
    report["codes"] = {value: mark(words) for value, words in report["codes"].items()}
    for control in report["controls"]:
        control["rule"] = mark(control.get("rule"))
    for key in ("assumptions", "not_covered"):
        report[key] = [mark(item) for item in report[key]]
    for question in report["open_questions"]:
        question["question"] = mark(question.get("question"))
    for method in report["methods"]:
        method["title"] = mark(method.get("title"))
    for row in report["parameters"]:
        row["label"] = mark(row.get("label"))
        if "unit_label" in row:
            row["unit_label"] = mark(row["unit_label"])
    for item in report["not_computed"]:
        item["title"] = mark(item.get("title"))
    count = mark.count
    if engine:
        plan = result.get("plan") or {}
        count += int(result.get("foreign_marked") or 0) or sum(
            int(re.search(r"\d+", item).group(0)) for item in plan.get("assumptions") or []
            if answer_guard.is_foreign_note(item))
    if count:
        report["assumptions"].append(answer_guard.foreign_note(lang, count))


def _instruction_sources(store, texts):
    for item in texts or ():
        if isinstance(item, (list, tuple)) and len(item) == 2:
            yield str(item[0]), str(item[1] or "")
    for table in (store.catalog() if store is not None else ()):
        if table.get("kind") != "source":
            continue
        origin = table.get("source") or {}
        name = origin.get("path") or origin.get("file") or table["name"]
        for row in store.table(table["name"])["rows"]:
            for cell in row:
                if isinstance(cell, str) and len(cell) >= 8:
                    yield name, cell


def _mark_instructions(report, result, store=None, texts=()):
    """22/4: the sources the engine found text addressed to an AI in
    (result["source_instructions"], office_agent) are named in a note among the
    assumptions, in the report's language; what the editor copied of that text (its title,
    summary and sections) is marked as the engine marked the tables, and so is the text
    in the model's SQL of the exported trace (the result's own steps keep it)."""
    files = [str(name) for name in result.get("source_instructions") or []]
    if not files:
        return
    lang = report["lang"]
    count = int(result.get("instructions_marked") or 0)
    if texts or store is not None:
        finder = source_instruction.Finder(_instruction_sources(store, texts))
        if finder:
            report["title"] = finder.mark(report["title"], lang)[0]
            report["summary"] = finder.mark(report["summary"], lang)[0]
            for section in report["sections"]:
                section["heading"] = finder.mark(section.get("heading"), lang)[0]
                section["text"] = finder.mark(section.get("text"), lang)[0]
            count += finder.marked
            # the exported trace too: the model's SQL may hold the text as a literal
            for item in report["trace"]["steps"]:
                item["sql"] = finder.mark(item.get("sql"), lang, counted=False)[0]
    report["assumptions"].append(source_instruction.task_note(lang, files, count))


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


def phase_limited(report, result, phase):
    """AK16 follow-up: a phase after the calculation (`phase` in PHASES) ran out of its own
    time. What was finished stays: a done result is partial, naming the missing output in
    the report's language (an earlier stop keeps its own reason; the phase is then a note
    among the assumptions)."""
    if phase not in PHASES:
        raise ValueError("unknown phase %r" % (phase,))
    lang = report["lang"]
    if phase not in report.setdefault("phase_limits", []):
        report["phase_limits"].append(phase)
    note = phrase("stop_phase_" + phase, lang)
    if report.get("status") == DONE:
        report["status"] = PARTIAL
        report["status_line"] = phrase("status_partial", lang)
    if result.get("status") == DONE:
        result["status"] = PARTIAL
    if not report.get("stop_code") and not report.get("stopped"):
        report["stop_code"] = PHASE_LIMIT
        report["stopped"] = note
        if not isinstance(result.get("error"), dict):
            result["error"] = {"code": PHASE_LIMIT, "message": note}
    elif report.get("stop_code") != PHASE_LIMIT:
        report["assumptions"].append(note)
    _screen_texts(report)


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
    if table.get("restored"):
        return phrase("origin_restored", lang, rows=rows)
    return phrase("origin_plan", lang, rows=rows)


def _stop_reason(report):
    code = report.get("stop_code")
    if code == PHASE_LIMIT and report.get("phase_limits"):
        return " ".join(phrase("stop_phase_" + name, report["lang"])
                        for name in report["phase_limits"])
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


FRACTION_LIMIT = 1.5     # a share above it is not a fraction (0.08 = 8%)
POINTS_LIMIT = 1000.0    # nor is a value above it a percentage point (8 = 8%)


def percent_scale(values):
    """How a percent column's numbers read: "fraction" (0.08 for 8%, shown times 100),
    "points" (8 for 8%, shown as it is) or None when the column mixes both or holds
    figures no percentage reaches (a value column of 0.005, 0.1 and 30): such a column
    is not shown as a percentage at all (Q7: 0.005 must not read 0.0%)."""
    numbers = [abs(value) for value in values if _is_number(value) and value]
    if not numbers or max(numbers) <= FRACTION_LIMIT:
        return "fraction"
    if min(numbers) > FRACTION_LIMIT and max(numbers) <= POINTS_LIMIT:
        return "points"
    return None


def percent_points(values):
    """Whether a percent column's numbers are percentage points already (8 for 8%), not
    fractions (0.08). Such a column is shown as it is, never multiplied by 100 again
    (8% must not read 800%)."""
    return percent_scale(values) == "points"


def percent_format(fmt, values):
    """The display format of a column given as percent:N: percent:N for fractions,
    points:N for percentage points, else the plain number (auto), without a % sign."""
    scale = percent_scale(values)
    if scale == "points":
        return "points:" + fmt.split(":", 1)[1]
    return fmt if scale == "fraction" else "auto"


# 40/5 (AC6, UC20): a reference's year read "2 020": a column named a year whose values
# are whole years is shown without thousands grouping
_YEAR_HEADER = re.compile(r"(?:^|[\W_])(?:év|éve|ev|evszam|évszám|year|jahr|år|årstal)"
                          r"(?:$|[\W_])", re.I)


def _year_column(column, values):
    name = column.get("name") if isinstance(column, dict) else column
    return bool(values) and bool(_YEAR_HEADER.search(str(name or ""))) and all(
        float(value).is_integer() and 1000 <= value <= 2999 for value in values)


def column_formats(table, codes=None):
    """The display formats of a table, an "auto" number column given one number of
    decimals: as many as its values need, at most AUTO_DECIMALS, so a value never
    shows fewer digits than on its own. A task query's column passing a method's
    codes on (see _code_columns) shows them as codes. A percent column holding
    percentage points shows them with a % sign (points:N); one that mixes both shows the
    numbers as they are (percent_scale)."""
    coded = set(_code_columns(table, codes)) if codes and table.get("origin") != "recipe" \
        else set()
    found = []
    columns = table.get("columns") or []
    for index, fmt in enumerate(table["formats"]):
        values = [row[index] for row in table["rows"]
                  if index < len(row) and _is_number(row[index])]
        if fmt.startswith("percent:"):
            fmt = percent_format(fmt, values)
        if fmt in ("auto", "number:0") and index < len(columns) \
                and _year_column(columns[index], values):
            fmt = "year"
        elif fmt == "auto" and values:
            fmt = "number:%d" % max(_decimals(value) for value in values)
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


def _source_lines(report, short=False):
    """The sources as lines ("path, sheet: N rows"); `short`: the file names only (a slide;
    the full paths go to its notes)."""
    lang = report["lang"]
    lines = []

    def name(path):
        return str(path).replace("\\", "/").rsplit("/", 1)[-1] if short and path else path

    for entry in (report["sources"] or {}).get("tables") or []:
        where = ", ".join(str(part) for part in (name(entry.get("path")), entry.get("sheet"))
                          if part)
        lines.append("%s: %s" % (where or phrase("table", lang, table=entry.get("table")),
                                 phrase("rows", lang, n=entry.get("rows") or 0)))
    for path in (report["sources"] or {}).get("documents") or []:
        lines.append("%s (%s)" % (name(path), phrase("document", lang)))
    return lines


def _sources_slide(report):
    """The deck's last slide: the source files by name, their full paths in its notes."""
    lines = _source_lines(report, short=True)
    if not lines:
        return None
    slide = {"title": phrase("sources", report["lang"]), "bullets": lines, "final": True}
    full = _source_lines(report)
    if full != lines:
        slide["notes"] = "\n".join(full)
    return slide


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


def zone_label(offset=None):
    """The zone of `local_time`'s stamp: the box's IANA zone ("Europe/Budapest"; "UTC" when
    the container has none), or "UTC+02:00" for the caller's offset in minutes."""
    if offset is None:
        return recurrence.box_zone()[1]
    sign = "-" if offset < 0 else "+"
    return "UTC%s%02d:%02d" % (sign, abs(offset) // 60, abs(offset) % 60)


def render_docx(report, frame=None, now=None, offset=None, logo=None, slogan=""):
    """The report as a short .docx (bytes): see the module doc. `frame` is an
    organisation's templates.DocxFrame or None for the built-in look, whose page
    header carries the organisation's `logo` (company_logo.Logo) and `slogan` (in
    the report's language) when given;
    `now` dates the footer, at the caller's UTC `offset` (minutes) when given."""
    lang = report["lang"]
    frame = report_layout.dress(
        frame if frame is not None else report_layout.builtin_frame(lang), report["title"],
        time.strftime("%Y-%m-%d", local_time(now, offset)),
        phrase("page", lang, page="{page}", pages="{pages}"),
        logo=logo if frame is None else None, slogan=slogan if frame is None else "")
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
    if report["summary"] and not report.get("letter"):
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


# -- PDF ---------------------------------------------------------------------------------

def _md_cell(value):
    return " ".join(str(value).replace("|", "/").split())


def _md_table(header, rows, align=None):
    """A markdown pipe table (cells without a pipe or a line break)."""
    align = align or [None] * len(header)
    lines = ["| " + " | ".join(_md_cell(cell) for cell in header) + " |",
             "|" + "|".join(" ---: " if a == "right" else " --- " for a in align) + "|"]
    lines += ["| " + " | ".join(_md_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _md_bullets(items):
    return "\n".join("- " + _md_cell(item) for item in items if item)


def _md_report_table(table, report, place, sheet):
    """A result table of the PDF: as in the DOCX, but what a workbook would hold goes in
    as far as the DOCX's own extract goes (a PDF has no workbook)."""
    lang = report["lang"]
    out = ["### " + _md_cell(table["name"]), ""]
    if place == EMPTY:
        return out + [phrase("no_rows", lang), ""]
    formats = column_formats(table, report["codes"])
    columns, _ = word_columns(table)
    long = len(table["rows"]) > WORD_ROWS
    indexes, spec = extract_rows(table) if long else (range(len(table["rows"])), None)
    shown = [[display(row[c] if c < len(row) else None, formats[c], lang, report["codes"])
              for c in columns] for row in (table["rows"][index] for index in indexes)]
    align = ["right" if formats[c].startswith(("number:", "percent:", "points:")) else None
             for c in columns]
    out += [_md_table([table["columns"][c] for c in columns], shown, align), ""]
    notes = []
    if long:
        notes.append(_extract_note(table, spec, len(shown), lang))
    if len(columns) < len(filled_columns(table)):
        notes.append(phrase("columns_cut", lang, shown=len(columns),
                            n=len(table["columns"]), sheet=sheet))
    return out + ["> *%s*" % " ".join(notes), ""] if notes else out


def render_pdf(report, frame=None, now=None, offset=None, logo=None, slogan=""):
    """The report as a .pdf (bytes) in the organisation's Word `frame` (AH1; the built-in
    look without one, with the `logo` and the `slogan`): the DOCX's content as text, tables
    and lists. A table the DOCX leaves to the workbook is shown here as its extract."""
    lang = report["lang"]
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    lines = ["# " + _md_cell(report["title"]), ""]
    if report.get("notice"):
        lines += ["> *%s*" % _md_cell(report["notice"]), ""]
    if report["status"] != DONE:
        lines += [_md_cell(report["status_line"]), ""]
    if report["summary"] and not report.get("letter"):
        lines += ["## " + phrase("summary", lang), "", report["summary"], ""]
    shown_ids = set()
    for section in report["sections"]:
        keys = [key for key in section["tables"] if key in tables]
        if not (section["text"] or keys):
            continue
        if section["heading"]:
            lines += ["## " + _md_cell(section["heading"]), ""]
        if section["text"]:
            lines += [section["text"], ""]
        for key in keys:
            shown_ids.add(key)
            lines += _md_report_table(tables[key], report, place[key], sheets[key])
    rest = [table for table in report["tables"] if table["id"] not in shown_ids
            and place[table["id"]] != EMPTY and table.get("role") == ROLE_DETAIL]
    if rest:
        lines += ["## " + phrase("details", lang), ""]
        for table in rest:
            lines += _md_report_table(table, report, place[table["id"]], sheets[table["id"]])
    for key, items in (("assumptions", report["assumptions"]),
                       ("open_questions", [question_line(item, lang)
                                           for item in report["open_questions"]]),
                       ("not_covered", report["not_covered"])):
        if items:
            lines += ["## " + phrase(key, lang), "", _md_bullets(items), ""]
    lines += ["## " + phrase("appendix", lang), "", _md_cell(report["status_line"]), ""]
    if report["stopped"] or report.get("stop_code"):
        lines += ["### " + phrase("stop_reason", lang), "", _md_cell(_stop_reason(report)), ""]
    if report["not_computed"]:
        lines += ["### " + phrase("not_computed", lang), "",
                  _md_bullets(_not_computed_lines(report)), ""]
    if report["tables"]:
        lines += ["### " + phrase("origins", lang), "", _md_bullets(
            ["%s: %s" % (table["name"], _origin_note(
                table, lang, phrase("rows", lang, n=len(table["rows"])), report))
             for table in report["tables"]]), ""]
    if report["parameters"]:
        lines += ["### " + phrase("parameters", lang), "", _md_table(
            [phrase(key, lang) for key in ("name", "value", "unit", "source")],
            [[row.get("label") or row.get("name"), param_value(row, lang),
              row.get("unit_label", param_unit(row)) or "",
              PARAM_SOURCES.get(row.get("source"), (row.get("source") or "",) * 4)[
                  LANGS.index(lang)]] for row in report["parameters"]],
            [None, "right", None, None]), ""]
    if report["controls"]:
        lines += ["### " + phrase("controls", lang), "", _md_table(
            [phrase(key, lang) for key in ("control", "kind", "result")],
            [[control["rule"], phrase("method_check" if control["kind"] == "method"
                                      else "task_control", lang), _control_state(control, lang)]
             for control in report["controls"]]), ""]
    for key, items in (("methods", [phrase("method_tested" if method["tested"] else
                                           "method_guide", lang,
                                           title=_method_title(report, method["id"]),
                                           version=method["version"])
                                    for method in report["methods"]]),
                       ("sources", _source_lines(report))):
        if items:
            lines += ["### " + phrase(key, lang), "", _md_bullets(items), ""]
    lines += ["> *%s*" % phrase("trace_note", lang)]
    stamp = time.strftime("%Y-%m-%d", local_time(now, offset))
    return docgen.render_pdf("\n".join(lines), title=report["title"],
                             footer="%s, %s" % (report["title"], stamp), lang=lang,
                             logo=logo, frame=frame, slogan=slogan)


# -- XLSX --------------------------------------------------------------------------------

def _xlsx_cell(value, fmt, report):
    if fmt in ("flag", "code") or isinstance(value, bool):
        return display(value, fmt, report["lang"], report["codes"])
    return None if _is_null(value) else value


_OVERVIEW_WIDTHS = [36, 22, 12, 22, 30]


def _text_height(text, chars):
    """Points for `text` wrapped at about `chars` characters a line (merged cells are
    not sized by Excel)."""
    lines = sum(max(1, -(-len(line) // chars)) for line in str(text or "").split("\n"))
    return min(409, xlsx.ROW_HEIGHT * max(1, lines) + 3)


def _origin_kind(table, lang, report=None):
    kind = phrase({"recipe": "kind_recipe", "recipe_view": "kind_view"}.get(
        table["origin"], "kind_working" if table.get("working") else
        "kind_restored" if table.get("restored") else "kind_plan"), lang)
    if table["origin"] in ("recipe", "recipe_view") and report is not None:
        return "%s: %s" % (kind, _method_title(report, table["method"]))
    return kind


def _overview(report, sheets, now, offset=None, listed=True):
    """The overview sheet: the title, status, request, summary, the tables (where they
    are; `listed` false: the tables are not in the document, only the sheets), the
    parameters and the controls."""
    lang = report["lang"]
    place = placements(report) if listed else {}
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
    labelled(phrase("created", lang), "%s (%s)" % (
        time.strftime("%Y-%m-%d %H:%M", local_time(now, offset)), zone_label(offset)))
    if report["tables"]:
        line([])
        line([phrase("tables", lang)], "label")
        keys = ("name", "sheet", "row_count") + (("in_document",) if listed else ())
        line([phrase(key, lang) for key in keys], "head")
        for table in report["tables"]:
            line([table["name"], sheets[table["id"]], len(table["rows"])] +
                 ([phrase("shown_" + place[table["id"]], lang)] if listed else []))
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


def _text_tables(report):
    """The items of a report's text as one table (AH3: a result with no table of its own,
    a letter, still gives the workbook a first sheet): a row per paragraph or list item of
    each section (or of the summary), with the section's heading when any has one."""
    lang = report["lang"]
    parts = [(section.get("heading") or "", section.get("text") or "")
             for section in report.get("sections") or []] or [("", report.get("summary") or "")]
    rows = [[heading, _LIST_MARK.sub("", line).strip()]
            for heading, text in parts for line in str(text).splitlines() if line.strip()]
    if not rows:
        return []
    headed = any(row[0] for row in rows)
    columns = [phrase("section", lang), phrase("finding", lang)] if headed \
        else [phrase("finding", lang)]
    return [{"id": "t1", "name": phrase("findings", lang), "origin": "plan", "working": False,
             "restored": False, "columns": columns, "formats": ["text"] * len(columns),
             "rows": rows if headed else [[row[1]] for row in rows]}]


def xlsx_tables(report):
    """(tables, listed) a workbook shows: the report's result tables (`listed`: they are
    in the document too), else the tables the task calculated behind a prose report,
    else the items of its text."""
    if report["tables"]:
        return report["tables"], True
    return report.get("data_tables") or _text_tables(report), False


def render_xlsx(report, now=None, offset=None, frame=None, logo=None, slogan=""):
    """The report as an .xlsx (bytes): the result tables first (the first on a sheet with
    the title, the organisation's `logo` and `slogan` and the colours and font of its Word `frame`; every
    row, number formats, a frozen and filtered header), the overview, then the trace with
    every query last."""
    lang = report["lang"]
    tables, listed = xlsx_tables(report)
    report = dict(report, tables=tables)
    names = sheet_names(report)
    place = placements(report) if listed else {}
    sheets = []
    for table in tables:
        formats = column_formats(table, report["codes"])
        sheet = {"name": names[table["id"]], "look": True,
                 "formats": [excel_format(fmt) for fmt in formats],
                 "print": {"landscape": len(table["columns"]) > 8, "fit_width": True},
                 "rows": [list(table["columns"])] + [
                     [_xlsx_cell(value, fmt, report)
                      for value, fmt in zip(row, formats)]
                     for row in table["rows"]]}
        sheets.append(xlsx.with_band(sheet, report["title"] or table["name"], logo, slogan)
                      if not sheets else sheet)
    sheets.append(_overview(report, names, now, offset, listed))
    trace = [[phrase(key, lang) for key in ("kind", "name", "description", "row_count", "status",
                                          "query")]]
    if report["stopped"] or report.get("stop_code"):
        trace.append([phrase("stop", lang), report.get("stop_code"), _stop_reason(report), None,
                      report["stopped"], None])
    for table in tables:
        trace.append([phrase("result_table", lang), table["name"],
                      _origin_kind(table, lang, report), len(table["rows"]),
                      phrase("shown_" + place[table["id"]], lang) if listed else None, None])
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
    sheets.append({"name": names["trace"], "rows": trace, "look": True, "tab": "A6A6A6",
                   "widths": [16, 28, 50, 8, 16, 100],
                   "print": {"landscape": True, "fit_width": True}})
    return xlsx.workbook(sheets, title=report["title"], now=now, logo=logo,
                         brand=xlsx_look.from_frame(frame))


# -- PPTX --------------------------------------------------------------------------------

DECK_COLUMNS = pptx_master.TABLE_COLUMNS
DECK_OUTLINE_ROWS = 60      # a table the outline names goes on over slides up to this many rows


_LEAD_BOLD = re.compile(r"^\*\*([^*\n]{1,60}?)\*\*\s*(?:[:\u2013\u2014-]\s*)?(\S.*)$")


def _deck_lines(value):
    """The lines of an editor's text as slide lines: the markers, the list dashes and
    the heading hashes off; a line's bold opening ("**Risk** late delivery") stays its
    key words ("Risk: late delivery"), which the slide shows bold."""
    lines = []
    for raw in docgen.break_lines(str(value or "")).replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        lead = _LEAD_BOLD.match(line)
        if lead:
            line = "%s: %s" % (lead.group(1).strip().rstrip(":"), lead.group(2))
        line = docgen.strip_markers(line)
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        if line:
            lines.append(line)
    return lines


DECK_BULLETS = 5            # bullets a slide of a designed or the report's own deck shows
DECK_BULLET_CHARS = 120     # a longer bullet shows its first sentence when that is shorter
_DECK_NUMBER = re.compile(r"(?<![^\W\d_])\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?")
_BULLET_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")


def _deck_numbers(text):
    """The figures of a text, written alike ("1 042" and "1042", "84,6" and "84.6"):
    the ones with a decimal or of three digits or more (a count such as "2 machines"
    is not a figure a table repeats)."""
    found = set()
    for number in _DECK_NUMBER.findall(str(text or "")):
        number = re.sub(r"[ \u00a0\u202f]", "", number).replace(",", ".")
        if "." in number or len(number) >= 3:
            found.add(number)
    return found


_ABBREVIATIONS = frozenset((
    "kft", "zrt", "nyrt", "bt", "rt", "dr", "stb", "pl", "ill", "ld", "kb", "vö", "u", "sz",
    "inc", "ltd", "co", "corp", "mr", "mrs", "ms", "no", "nr", "vs", "etc", "e.g", "i.e",
    "gmbh", "ag", "bzw", "usw", "evtl", "ca", "z.b", "ggf", "mio", "mrd", "aps", "a/s"))


def _sentences(line):
    """The sentences of a line ("A. B." -> ["A.", "B."]): a break after . ! ? or ; before
    a capital, not after a known abbreviation ("Kft.", "dr.") or a single letter."""
    parts, start = [], 0
    for match in _BULLET_SENTENCE_END.finditer(line):
        before = line[start:match.start()]
        word = before.split()[-1] if before.split() else ""
        if not line[match.end():][:1].isupper():
            continue
        stem = word.rstrip(".!?;").lower()
        if word.endswith(".") and (stem in _ABBREVIATIONS or len(stem) <= 1):
            continue
        parts.append(before.strip())
        start = match.end()
    parts.append(line[start:].strip())
    return [part for part in parts if part]


def _first_sentence(line):
    """The first sentence of a long bullet when it is short enough, else None."""
    sentences = _sentences(line)
    if len(sentences) < 2:
        return None
    head = sentences[0].rstrip(";").rstrip()
    return head if len(head) <= DECK_BULLET_CHARS else None


def _add_notes(slide, lines):
    lines = [str(line) for line in lines if line]
    if lines:
        slide["notes"] = "\n".join(filter(None, [slide.get("notes") or ""] + lines))


def _fit_slide(slide):
    """A slide that reads as a presentation slide: a bullet whose figures are all in the
    slide's table goes, a long one (a paragraph of the report) shows its sentences as
    bullets of their own when each is short enough, else its first sentence; at most
    DECK_BULLETS show; what is not shown goes to the presenter's notes, word for word."""
    bullets = list(slide.get("bullets") or [])
    if not bullets or slide.get("cover") or slide.get("final") or slide.get("spread"):
        return slide
    slide, notes, shown = dict(slide), [], []
    table = slide.get("table")
    cells = set()
    if table:
        for row in [table["header"]] + list(table["rows"]):
            for cell in row:
                cells |= _deck_numbers(cell)
    for line in bullets:
        numbers = _deck_numbers(line)
        if numbers and cells and numbers <= cells:
            notes.append(line)
            continue
        if len(line) > DECK_BULLET_CHARS:
            sentences = [part.rstrip(";").rstrip() for part in _sentences(line)]
            if len(sentences) > 1 and all(len(part) <= DECK_BULLET_CHARS
                                          for part in sentences):
                room = max(DECK_BULLETS - len(shown), 1)
                if len(sentences) > room:
                    notes.append(line)
                shown += [(part, len(sentences) <= room) for part in sentences[:room]]
                continue
            head = _first_sentence(line)
            if head:
                notes.append(line)
                line = head
        shown.append((line, True))
    notes += [line for line, whole in shown[DECK_BULLETS:] if whole]
    slide["bullets"] = [line for line, _ in shown[:DECK_BULLETS]]
    _add_notes(slide, notes)
    return slide


DECK_WIDE_COLUMNS = 8       # AL11: a table of short cells may show this many on a slide
DECK_NARROW_CHARS = 14      # ... when no cell but the first column's is longer


def _deck_columns(table, shown):
    """The columns of a table's slide (AL11): every filled column (word_columns) up to
    DECK_COLUMNS. A wider table first leaves out the columns that hold one and the same
    value in every row (an all-zero count, a currency), from the middle; a table whose
    cells are short (a count per reason) then shows up to DECK_WIDE_COLUMNS, so no column
    that carries a row's value goes; only then the middle columns go (the first and the
    last stay: a query lists its keys first and its result last). `shown`: the displayed
    rows (every column)."""
    columns = list(word_columns(table)[0])
    if len(columns) <= DECK_COLUMNS:
        return columns
    for index in constant_columns(table, columns[1:-1]):
        if len(columns) <= DECK_COLUMNS:
            break
        columns.remove(index)
    if len(columns) <= DECK_COLUMNS:
        return columns
    if len(columns) <= DECK_WIDE_COLUMNS and all(
            len(str(row[c])) <= DECK_NARROW_CHARS for row in shown for c in columns[1:]):
        return columns
    head = (DECK_COLUMNS + 1) // 2
    return columns[:head] + columns[len(columns) - (DECK_COLUMNS - head):]


def _deck_table(table, report, place, sheet, whole=False):
    """(table, note) of a table's slide: the columns of _deck_columns and the rows the DOCX
    shows (`place`): every row of a FULL table, the
    EXTRACT_ROWS rows of an EXTRACT (the extract order of the method, else the first
    rows); the values as the DOCX shows them; the note says what is left out. `whole`
    (a table the deck outline names): every row up to DECK_OUTLINE_ROWS. pptx_master
    puts the rows on as many slides as they need."""
    lang = report["lang"]
    formats = column_formats(table, report["codes"])
    rows = table["rows"]
    spec = None
    indexes = list(range(len(rows)))
    if whole and len(rows) > DECK_OUTLINE_ROWS:
        indexes = indexes[:DECK_OUTLINE_ROWS]
    elif not whole and place == EXTRACT:
        indexes, spec = extract_rows(table)
    columns = _deck_columns(table, [[display(rows[index][c] if c < len(rows[index]) else None,
                                             formats[c], lang, report["codes"])
                                     for c in range(len(table["columns"]))]
                                    for index in indexes])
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
    grid = {"header": [pretty_label(table["columns"][c]) for c in columns], "rows": shown,
            "align": ["r" if formats[c].startswith(("number:", "percent:", "points:")) else None
                      for c in columns]}
    weights = _column_weights(grid)
    if weights:
        grid["weights"] = weights
    return grid, " ".join(notes)


def _column_weights(grid):
    """The columns' relative widths by the length of their text (a short column narrow, a
    long text wide), or None when they are alike enough to share the width equally."""
    cells = [grid["header"]] + list(grid["rows"])
    weights = [max(len(str(grid["header"][c])) + 3,
                   min(60, sum(len(str(row[c])) if c < len(row) else 0 for row in cells)
                       // len(cells)), 10) for c in range(len(grid["header"]))]
    return weights if max(weights) >= 2 * min(weights) else None


def _bullet_notes(report):
    lang = report["lang"]
    return list(report["assumptions"]) + [
        question_line(item, lang) for item in report["open_questions"]] + \
        list(report["not_covered"])


def _deck_chart(table, spec, report):
    """The chart of a designed slide from the stored rows (the model only names the
    columns): {"type", "unit", "categories", "series": [{"name", "values", "display"}],
    "points"} ("points": the first series, as a chat answer's chart has it), or None when fewer than
    two rows carry every value."""
    lang, codes = report["lang"], report["codes"]
    columns = list(table["columns"])
    if spec.get("label") not in columns or not spec.get("values") or not all(
            name in columns for name in spec["values"]):
        return None
    formats = column_formats(table, codes)
    label = columns.index(spec["label"])
    indexes = [columns.index(name) for name in spec["values"]]
    rows = [row for row in table["rows"] if all(
        index < len(row) and isinstance(row[index], (int, float))
        and not isinstance(row[index], bool) for index in indexes)]
    if len(rows) < 2:
        return None
    categories = [display(row[label] if label < len(row) else None, formats[label], lang, codes)
                  for row in rows]
    series = [{"name": pretty_label(columns[index]),
               "values": [float(row[index]) for row in rows],
               "display": [display(row[index], formats[index], lang, codes) for row in rows]}
              for index in indexes]
    first = series[0]
    return {"type": spec.get("type") or "bar",
            "unit": first["name"] if len(series) == 1 else "",
            "categories": categories, "series": series,
            "points": [{"label": category, "value": value, "display": shown}
                       for category, value, shown in zip(categories, first["values"],
                                                         first["display"])]}


def _designed_lines(item, kind, deck):
    """The text lines of a designed slide: its bullets, an empty agenda the titles of the
    parts (else of the content slides). Key figures and the columns stay on the slide
    ("kpis", "columns"); pptx_master draws them, or makes lines of them."""
    lines = [str(line) for line in item.get("bullets") or []]
    if kind == "agenda" and not lines:
        slides = deck.get("slides") or []
        sections = [s["title"] for s in slides if s.get("kind") == "section" and s.get("title")]
        lines = sections or [s["title"] for s in slides if s.get("title") and s.get("kind")
                             not in ("cover", "agenda", "closing")][:6]
    return lines


def _outline_slides(report):
    """The slides of the report's `deck` record: a slide that names a table is one slide
    with its text above the table (pptx_master puts the rows on over more slides, the
    same title "(2/3)" and the header on each, when they do not fit); a figure's words
    are the model's, the rows the stored ones. A designed deck (version 2, deck_outline)
    carries each slide's "kind" and "notes", and a chart drawn from the rows of the table
    it names; its sources go on a last slide."""
    lang = report["lang"]
    deck = report["deck"]
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    slides = []
    for item in deck.get("slides") or []:
        title = str(item.get("title") or "")
        if item.get("cover"):
            # AL11: the cover shows the title and a subtitle, never the status (its notes do)
            body = [line for line in (deck.get("subtitle"), deck.get("company")) if line]
            cover = {"cover": True, "title": title or report["title"], "body": body}
            if report["status"] != DONE:
                cover["notes"] = report["status_line"]
            slides.append(cover)
            continue
        kind = item.get("kind")
        extra = {"kind": kind} if kind else {}
        if item.get("notes"):
            extra["notes"] = str(item["notes"])
        if kind == "kpi" and item.get("kpis"):
            extra["kpis"] = [dict(kpi) for kpi in item["kpis"]]
        if kind in ("comparison", "columns") and item.get("columns"):
            extra["columns"] = [dict(column) for column in item["columns"]]
        if kind == "section":
            slides.append(dict(extra, title=title))
            continue
        lines = _designed_lines(item, kind, deck)
        spec = item.get("chart")
        if isinstance(spec, dict) and spec.get("table") in tables:
            chart = _deck_chart(tables[spec["table"]], spec, report)
            if chart:
                slides.append(dict(extra, title=title, bullets=lines, chart=chart))
                continue
        key = item.get("table") if item.get("table") in tables else None
        if key and place[key] == WORKBOOK:
            lines.append(phrase("in_workbook", lang, title=tables[key]["name"],
                                sheet=sheets[key],
                                rows=phrase("rows", lang, n=len(tables[key]["rows"]))))
            key = None
        if key and place[key] == EMPTY:
            key = None
        if key:
            grid, note = _deck_table(tables[key], report, place[key], sheets[key], whole=True)
            slides.append(dict(extra, title=title, bullets=lines, table=grid, note=note))
        else:
            slides.append(dict(extra, title=title, bullets=lines))
    if deck.get("source") == "design" and slides:
        sources = _sources_slide(report)
        if sources and deck.get("count"):
            # AL11: a deck of the asked number of slides: the sources are the presenter's
            _add_notes(slides[-1], [sources["title"] + ":"] + list(sources["bullets"]))
        elif sources:
            slides.append(sources)
    if deck.get("count"):
        for slide in slides:
            slide["fixed"] = True
    return slides


def deck_limit(report):
    """AL11: the slides the request asks for (deck_outline.asked_count), the cover included,
    or None: the deck the writer caps to (pptx_master.cap). A deck the request or an
    outline file lists has the outline's slides; no count then."""
    deck = report.get("deck")
    deck = deck if isinstance(deck, dict) else {}
    if deck and deck.get("source") != "design":
        return None
    return deck.get("count") or report.get("deck_count") or None


DECK_CHARTS = 1             # AH2: charts the report's own deck adds (on a master with a chart layout)
LEAD_CHARS = 64             # AH2: a paragraph's opening sentence this short is its slide's title
LEAD_WORDS = 6
FURNITURE_CHARS = 300
_FURNITURE = re.compile(
    r"(?i)(?:\br\u00e9sz\u00e9re\b|\bt\u00e1rgy\s*:|\btisztelt\b|\bkedves\b|"
    r"\b\u00fcdv\u00f6zlettel\b|\btisztelettel\b|\bdear\b|\bsincerely\b|\bregards\b|"
    r"\bsubject\s*:|\bsehr geehrte|\bmit freundlichen\b|\bbetreff\s*:|\bk\u00e6re\b|"
    r"\bmed venlig\b|\bvenlig hilsen\b|\bemne\s*:)")
_FOLLOWING = re.compile(r"\s*(?:a k\u00f6vetkez\u0151k?|az al\u00e1bbiak?|the following|"
                        r"as follows|f\u00f8lgende|folgende|wie folgt)\s*$", re.I)
_REFERENCE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:\.\d{1,3})+)\.?(?=\s+(?:pont|point|section|clause|article|cikk|"
    r"punkt|abschnitt|ziffer|afsnit|paragraf|bekezd))|"
    r"(?:\b(?:section|clause|article|punkt|abschnitt|ziffer|afsnit|paragraf|pont)\s+|\u00a7\s*)"
    r"(\d{1,3}(?:\.\d{1,3})*)", re.I)


def _reference(text):
    """The point a sentence is about ("Az 1.4 pontban", "Section 6.2", "§ 7"), or ""."""
    match = _REFERENCE.search(str(text or ""))
    return (match.group(1) or match.group(2)) if match else ""


def _lead(sentence):
    """A paragraph's opening sentence as its title ("Piros szintű eltérések."), or None:
    a few words without a colon, a dash or a comma inside."""
    lead = sentence.strip().rstrip(".:").strip()
    if sentence.strip().endswith((".", ":")) and 0 < len(sentence) <= LEAD_CHARS and \
            len(lead.split()) <= LEAD_WORDS and lead and not re.search(r"[:;,\u2013\u2014]", lead):
        return lead
    return None


def _capital(text):
    text = str(text or "").strip()
    return text[:1].upper() + text[1:]


_STOP = re.compile(r"(?<=[.!?])\s+")
LONG_POINT = 400       # a point longer than this shows its opening clauses (else it stays whole)
POINT_CHARS = 300
_RELATIVE = re.compile(
    r"(?i)^(?:amely\w*|ami\w*|akik\w*|which|that|who|where|welche\w*|die|der|das|som|hvilke\w*)\b")
LEAD_CLAUSE_CHARS = 110


def _plain_sentences(text):
    """The sentences of a paragraph: a break after . ! ? before a capital, outside
    brackets, not after a known abbreviation or a single letter (a ";" is no break)."""
    parts, start = [], 0
    for match in _STOP.finditer(text):
        before = text[start:match.start()]
        word = before.split()[-1] if before.split() else ""
        stem = word.rstrip(".!?").lower()
        if not text[match.end():][:1].isupper() or before.count("(") > before.count(")") or (
                word.endswith(".") and (stem in _ABBREVIATIONS or len(stem) <= 1)):
            continue
        parts.append(before.strip())
        start = match.end()
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def _lead_clause(sentence):
    """The noun phrase a sentence opens with, when its comma continues with a relative
    clause ("Red deviations, which only the partner may allow."): the paragraph's title; the
    sentence itself stays its first bullet. None when the sentence is not such a one."""
    text = sentence.strip()
    if not text.endswith((".", ":")) or len(text) > LEAD_CLAUSE_CHARS:
        return None
    head, comma, rest = text.rstrip(".:").partition(", ")
    if comma and _RELATIVE.match(rest.strip()) and 0 < len(head.split()) <= LEAD_WORDS and \
            not re.search(r"[:;,()\u2013\u2014]", head):
        return head.strip()
    return None


def _short_point(text):
    """A point of at most LONG_POINT stays whole; a longer one shows its opening clauses up
    to a comma, else words ("…")."""
    if len(text) <= LONG_POINT:
        return text
    cut = text[:POINT_CHARS]
    at = max(cut.rfind(", "), cut.rfind("; "))
    cut = cut[:at] if at >= POINT_CHARS // 2 else cut.rsplit(" ", 1)[0]
    return cut.rstrip(",;:\u2013- ") + "\u2026"


def _paragraph_slides(text, lang, letter=False):
    """AH2 (H4): (slides, notes) of a section without a heading or a table (a letter's
    paragraph): a slide that says one thing. Its title is the paragraph's own: a short
    opening sentence ("Red deviations."), the key words before a colon ("In summary: ..")
    or the intro of a list ("The levels are the following: red ..; yellow ..") whose
    parts are the bullets; the points it goes through one by one ("In point 1.4 ..")
    are a table of the point and its sentence, word for word, and the title says how many
    ("Red deviations: 4 items"). A letter's address, salutation or closing is no slide
    (`notes`: the presenter's). Without such a title the paragraph's lines are the
    bullets of a "Result" slide, as before."""
    lines = _deck_lines(text)
    if not lines:
        return [], []
    result = phrase("result", lang)
    paragraph = " ".join(lines)
    sentences = _plain_sentences(paragraph)
    if letter and len(paragraph) <= FURNITURE_CHARS and len(sentences) <= 3 and (
            _FURNITURE.search(paragraph) or paragraph.endswith(("!", ","))):
        return [], [paragraph]
    title, items, notes, listed = None, [], [], False
    if len(lines) > 1:
        title = _lead(lines[0])
        items = lines[1:]
    else:
        for index, sentence in enumerate(sentences):
            intro, colon, rest = sentence.partition(": ")
            parts = [part.strip().rstrip(".").strip() for part in rest.split(";")]
            intro = _FOLLOWING.sub("", intro).strip()
            if colon and len(parts) >= 2 and all(parts) and 0 < len(intro) <= 100 and \
                    intro.count("(") == intro.count(")"):
                title, listed = _capital(intro), True
                items = [_capital(part) for part in parts]
                notes = sentences[:index] + sentences[index + 1:]
                break
        if not title:
            head = pptx_master.split_head(paragraph)
            if head and len(head[0]) <= LEAD_CHARS and ". " not in head[0]:
                title, items = _capital(head[0]), _plain_sentences(_capital(head[2]))
        if not title and len(sentences) > 1:
            title = _lead(sentences[0])
            items = sentences[1:]
            clause = None if title else _lead_clause(sentences[0])
            if clause:
                title, items = _capital(clause), sentences
    if not title:
        # no title of its own: the deck gives it one (deck_slides), its sentences are the points
        return [{"title": result, "spread": True, "untitled": True,
                 "bullets": [_short_point(part) for line in lines
                             for part in _plain_sentences(line)]}], []
    keyed = [(_reference(item), item) for item in items]
    rows = [[key, item] for key, item in keyed if key]
    if len(rows) >= 2 and any(len(item) > DECK_BULLET_CHARS for _, item in rows):
        others = [item for key, item in keyed if not key]
        slide = {"title": phrase("deck_items", lang, title=title, n=len(rows)),
                 "bullets": [item for item in others if len(item) <= DECK_BULLET_CHARS],
                 "table": {"header": [phrase("deck_point", lang), phrase("deck_details", lang)],
                           "rows": rows, "align": [None, None], "weights": [1, 7]},
                 "note": ""}
        notes += [item for item in others if len(item) > DECK_BULLET_CHARS]
    else:
        slide = {"title": title, "bullets": [_short_point(item) for item in items],
                 "spread": True}
        notes += [item for item in items if _short_point(item) != item]
        if listed:
            slide["list"] = True
    if notes:
        _add_notes(slide, notes)
    return [slide], []


def _auto_chart_slide(table, report):
    """AH2 (H3): a chart of a table's figures after its slide, with the highest and the
    lowest value beside it (deck_outline._auto_chart picks the columns); only on a master
    with a chart layout ("needs"), None when the table has no such figures."""
    import deck_outline
    spec = deck_outline._auto_chart(table, report["codes"])
    chart = _deck_chart(table, spec, report) if spec else None
    if not chart:
        return None
    lang = report["lang"]
    series = chart["series"][0]
    values = series["values"]
    high, low = values.index(max(values)), values.index(min(values))
    bullets = [phrase("chart_highest", lang, label=chart["categories"][high],
                      value=series["display"][high])]
    if low != high:
        bullets.append(phrase("chart_lowest", lang, label=chart["categories"][low],
                              value=series["display"][low]))
    return {"title": pretty_label(table.get("name") or series["name"]), "chart": chart,
            "bullets": bullets, "needs": "chart_layout"}


def _salutation_at(report):
    """The index of a letter's salutation among its sections (the address block above it
    is no slide either), -1 when the first sections hold none."""
    for index, section in enumerate(report["sections"][:3]):
        text = " ".join(_deck_lines(section["text"]))
        if len(text) <= FURNITURE_CHARS and _FURNITURE.search(text) and \
                text.endswith(("!", ",")):
            return index
    return -1


DECK_DATA_TABLES = 6        # tables the task calculated that a deck of a text result shows


def _data_table_slides(report, charts=0):
    """The slides of the tables the task calculated behind a letter or another text result
    (report["data_tables"]): a native table under its name each, after the text's slides
    (pptx_master carries the rows over to continuation slides); a table that repeats another
    is shown once; the first with figures to draw gets a chart slide when the deck has none."""
    tables = [table for table in report.get("data_tables") or [] if table["rows"]]
    sheets = sheet_names(dict(report, tables=tables))
    slides, seen = [], set()
    for table in tables:
        signature = (tuple(table["columns"]),
                     tuple(tuple(str(cell) for cell in row) for row in table["rows"]))
        if signature in seen or len(seen) >= DECK_DATA_TABLES:
            continue
        seen.add(signature)
        grid, note = _deck_table(table, report, FULL, sheets[table["id"]], whole=True)
        slides.append({"title": table["name"], "table": grid, "note": note})
        if charts < DECK_CHARTS:
            chart = _auto_chart_slide(table, report)
            if chart:
                slides.append(chart)
                charts += 1
    return slides


def deck_slides(report):
    """The report as slides (pptx_master's dicts): the cover, the summary, a slide per
    section (its text with its first table below it, its other tables on a slide each
    under their names; a table at most DECK_COLUMNS columns, once in the deck, and the rows
    the DOCX shows, an extract saying "every row is on the sheet of the workbook";
    pptx_master carries rows that do not fit over to continuation slides) and the sources,
    which stay last. A slide shows at most DECK_BULLETS short bullets (_fit_slide); the
    rest, and the notes (assumptions, open questions), are the presenter's notes. AH2: a
    section without a heading or a table (a letter's paragraph) is a slide of its own
    title (_paragraph_slides), a letter's address and salutation the notes; the first
    table with figures to draw gets a chart slide after it, for a master with a chart
    layout. The
    words are the report's (the editor's, the checked
    ones), the figures the stored rows' own; the cover has no date (the writer adds it).
    A report with a `deck` (deck_outline: the slides the request or its outline file asked
    for, or the deck the model designed) gets those slides instead, in their order and
    under their titles; a designed deck's bullets are fitted the same way."""
    if report.get("deck"):
        slides = _outline_slides(report)
        if slides:
            if report["deck"].get("source") == "design":
                slides = [_fit_slide(slide) for slide in slides]
            return slides
    lang = report["lang"]
    tables = {table["id"]: table for table in report["tables"]}
    place = placements(report)
    sheets = sheet_names(report)
    slides = [{"cover": True, "title": report["title"],
               "body": [report["notice"]] if report.get("notice") else []}]
    if report["summary"]:
        summary = _deck_lines(report["summary"])
        slides.append({"title": phrase("summary", lang), "spread": True,
                       "bullets": [part for line in summary for part in _plain_sentences(line)]
                       if report.get("letter") else summary})
    seen = set()
    furniture, charts = [], 0
    salutation = _salutation_at(report) if report.get("letter") else -1
    for index, section in enumerate(report["sections"]):
        if index <= salutation:
            # a letter's address block and its salutation are no slide
            furniture += _deck_lines(section["text"])
            continue
        keys = [key for key in section["tables"] if key in tables and key not in seen]
        seen.update(keys)
        shown = [key for key in keys if place[key] not in (WORKBOOK, EMPTY)]
        lines = _deck_lines(section["text"]) + [phrase(
            "in_workbook", lang, title=tables[key]["name"], sheet=sheets[key],
            rows=phrase("rows", lang, n=len(tables[key]["rows"])))
            for key in keys if place[key] == WORKBOOK]
        if not (lines or shown):
            continue
        heading = section["heading"] or ""
        if not heading and not keys:
            made, aside = _paragraph_slides(section["text"], lang, report.get("letter"))
            slides.extend(made)
            furniture += aside
            continue
        if not shown:
            slides.append({"title": heading or phrase("result", lang), "bullets": lines})
        for number, key in enumerate(shown):
            grid, note = _deck_table(tables[key], report, place[key], sheets[key])
            if number:
                slides.append({"title": tables[key]["name"], "table": grid, "note": note})
            else:
                title = heading or (phrase("result", lang) if lines else tables[key]["name"])
                slides.append({"title": title, "bullets": lines, "table": grid, "note": note})
            if charts < DECK_CHARTS:
                chart = _auto_chart_slide(tables[key], report)
                if chart:
                    slides.append(chart)
                    charts += 1
    context = False
    for slide in slides:
        if slide.pop("untitled", False):
            slide["title"] = phrase("deck_details" if context else "deck_context", lang)
            context = True
    if not report["tables"]:
        # a letter or a text result: the tables the task calculated are the deck's too
        slides.extend(_data_table_slides(report, charts))
    slides = [_fit_slide(slide) for slide in slides]
    # the assumptions and open questions are the presenter's, on the summary (else the
    # first slide after the cover); so are a letter's address, salutation and closing
    _add_notes(slides[1 if len(slides) > 1 else 0], furniture + _bullet_notes(report))
    if report["status"] != DONE:
        _add_notes(slides[0], [report["status_line"]])
    sources = _sources_slide(report)
    count = deck_limit(report)
    if count:
        # AL11: the asked number of slides, the cover included; the sources are the notes
        slides = [slide for slide in slides if not slide.get("needs")][:count]
        for slide in slides:
            slide["fixed"] = True
        if sources:
            _add_notes(slides[-1], [sources["title"] + ":"] + list(sources["bullets"]))
    elif sources:
        slides.append(sources)
    return slides


def render_pptx(report, master=None, now=None, offset=None, logo=None):
    """The report as a presentation (bytes): deck_slides() on the slide master of
    `master` (an ooxml_guard.OoxmlPackage of a .pptx/.potx), or, without one or when
    it cannot carry the slides, on the built-in look (docgen.render_pptx) with the
    organisation's `logo`. The cover carries the date, at the caller's UTC `offset`
    (minutes) when given."""
    slides = deck_slides(report)
    slides[0]["body"] = slides[0]["body"] + [time.strftime("%Y-%m-%d", local_time(now, offset))]
    limit = deck_limit(report)
    if master is not None:
        try:
            return pptx_master.build(master, slides, report["title"], lang=report["lang"],
                                     max_slides=limit)
        except pptx_master.FillError as e:
            sys.stderr.write("[adapter] slide master not used: %s\n" % e)
    # the built-in look has no chart layout: the slides that need one stay out
    slides = [slide for slide in slides if not slide.get("needs")]
    return docgen.render_pptx("", report["title"], slides=pptx_master.cap(
        pptx_master.split_slides(slides), max_slides=limit, lang=report["lang"])[0], logo=logo,
        lang=report["lang"])
