"""A task without a named folder (E30 A8b): is a chat message a task, which
files would it run on, and the proposal kept until the user starts it.

Recognition goes from cheap to expensive (development plan 8.1):

1. an attached work pack is a task without recognition (the A8 path, not here);
2. files the message names (named_files, mirror matches only) together with a
   cue: a task, no model call;
3. a cue in the text: a count, a total or a full list (aggregate.asks_for_count)
   or a result to produce (a report, a table, a matching, a breakdown, a
   comparison); a previous task in the same conversation counts as a cue too;
4. only with a cue, one classifier model call decides: question, task or
   uncertain. A reply that cannot be read, a model that is off or fails, is
   uncertain: the chat answers as before and offers to run it as a task.

No cue, no model call: most questions cost nothing extra. A task is never
started here: the answer is a proposal the user confirms (or changes) first.

The files the request names (or the user picked) are the proposal as they
are, and so are the previous round's files (the conversation's latest task or
pending proposal) when the request points back at them ("only these files",
"ugyanezekkel a fájlokkal") without naming any: a keyword never widens them
(test report R-M6, R-M10). A folder the request names keeps the search inside
it; with nothing found there, the folder is proposed whole.

Otherwise the proposal is search only, inside the caller's scope and ACL (plan 8.2):
the previous task's work pack in the conversation, the files whose names share
the request's keywords (a task's verbs are no keywords), the column headers and
sheet names of the scope's tables (the RAG's index, R-M6), the source files of a
content search. A keyword weighs less the more folders of the scope it names
something in. The request's period (a week, a month, a quarter, a half; not a
reference date) against the one a file's name writes moves its weight up or
down, the folders whose name the request writes win over their siblings, and a
computing request prefers tables. Most of the strong weight in one folder, or a
folder far ahead of every other one, makes the proposal that folder (narrowed
to one code group of it, "PRJ7__…", when the folder mixes several and one holds
most of its weight); otherwise the files with real weight are proposed by unit
(a folder, or one code group of it): only the units near the best one, each with
its other files, within the task's file limit, and the card says what
was left out. The files with weight being exactly the files of one folder also
makes the proposal that folder. A folder taken whole stays whole past the file
limit of one run, up to what the batches can read (`max_total`, R-K3): the
proposal's `coverage` (office_batch) and the card say how many files one run
reads, and the user chooses batches, the first files or a narrower selection
before the start. A file type the task cannot read gets no weight from a keyword or
a passage. No document content is read for it.

The proposals live in memory (a restart forgets them), per user and drive, for
a limited time; a new proposal in the same conversation replaces the earlier
one, a started or dismissed one is gone.
"""
import datetime
import json
import math
import re
import threading
import time
import unicodedata
import uuid

import aggregate
import workpack

QUESTION, TASK, UNCERTAIN = "question", "task", "uncertain"
KINDS = (QUESTION, TASK, UNCERTAIN)
# How the decision was made (logged and measured).
BY_NAMED, BY_MODEL, NO_CUE = "named_files", "model", "no_cue"
MODEL_OFF, MODEL_FAILED, FORCED = "model_off", "model_failed", "forced"
# Where the proposal's files come from: the request names them, the request
# points back at the previous round's files, a named folder, or the search.
FROM_NAMED, FROM_PREVIOUS, FROM_FOLDER, FROM_SEARCH = "named", "previous", "folder", "search"

DEFAULT_MAX_PER_USER = 20
DEFAULT_TTL = 7 * 86400.0
CONTENT_TOP_K = 20
CONTENT_TOKENS = 16000
SCAN_LIMIT = 50000
MAX_KEYWORDS = 24
MIN_KEYWORD = 4
MIN_PREFIX = 5
# Weights of the evidence: a keyword in a file's own name, in its folder's
# name, one passage of a content hit, a file of an anchor (the previous task's
# pack, a file the request names). The k-th passage of one file weighs 1/k of a
# passage, so the many chunks of one long file do not outweigh the names.
NAME_WEIGHT, FOLDER_WEIGHT, PASSAGE_WEIGHT, ANCHOR_WEIGHT = 2.0, 1.0, 1.0, 5.0
# A file must reach this share of the best file's weight to be proposed alone.
KEEP_SHARE = 0.25
# A folder holding more than this share of all the weight, or this many times
# the weight of the best folder outside it, is proposed whole.
FOLDER_SHARE = 0.5
FOLDER_LEAD = 2.0
NUM_PREDICT = 64
# File names a card lists per folder; the proposal itself keeps every file.
CARD_FILES = 30

# A result to produce, in general office vocabulary (EN, HU, DA, DE): a
# document or table to make, and the verbs that ask for one. Never words of a
# test set (harness: usecase_eval.py leaks).
_DELIVERABLE = re.compile(
    r"\b(?:"
    # English
    r"report\w*|tables?|spreadsheet\w*|breakdown\w*|reconcil\w*|match(?:es|ing)?\b"
    r"|compar\w*|list\s+(?:all|every)\w*"
    r"|(?:prepare|create|compile|calculate|compute|tabulate|aggregate|draw\s+up)\b"
    # Hungarian
    r"|jelent[eé]s\w*|riport\w*|kimutat[aá]s\w*|t[aá]bl[aá]zat\w*|t[aá]bl[aá]\w*"
    r"|[oö]sszes[ií]t\w*|[oö]sszevet\w*|[oö]sszehasonl[ií]t\w*|egyeztet\w*|egyeztes\w*"
    r"|p[aá]ros[ií]t\w*|bont[aá]s\w*|bontsd\w*|lebont\w*|kigy[uű]jt\w*|gy[uű]jtsd\w*"
    r"|list[aá]zd\w*|k[eé]sz[ií]ts\w*|k[eé]sz[ií]tsen\w*|csin[aá]lj\w*|[aá]ll[ií]tsd?\s+[oö]ssze"
    r"|sz[aá]mold\w*|sz[aá]m[ií]tsd\w*|sz[aá]molj\w*|vesd\s+[oö]ssze|hasonl[ií]tsd\s+[oö]ssze"
    # Danish
    r"|rapport\w*|tabel\w*|opg[oø]relse\w*|sammenlign\w*|afstem\w*|opdel\w*"
    r"|udarbejd\w*|beregn\w*|opg[oø]r\b|lav\s+(?:en|et)\b"
    # German
    r"|bericht\w*|tabelle\w*|aufstellung\w*|auswertung\w*|vergleich\w*"
    r"|abgleich\w*|aufschl[uü]ssel\w*|erstelle\w*|berechne\w*|gleiche?\s+\w+\s+ab\b"
    r"|liste\s+alle\w*"
    r")", re.IGNORECASE)

# The request points back at the files of the previous round: a demonstrative or
# "same / previous" before a file word, at most two words between them ("ezzel a 4
# fájllal", "the same two files"). Matched on folded text (no accents).
_BACK = re.compile(
    r"\b(?:"
    # English
    r"(?:these|those|the\s+same|same|the\s+previous|the\s+earlier|the\s+above)"
    r"\s+(?:\S+\s+){0,2}?(?:files?|documents?|spreadsheets?|sheets?)\b"
    # Hungarian
    r"|(?:ezzel|ezekkel|ebbol|ezekbol|ezen|ezeken|ugyanezzel|ugyanezekkel|ugyanazzal"
    r"|ugyanazokkal|ugyanebbol|ugyanezekbol|ugyanazokbol)"
    r"\s+(?:\S+\s+){0,2}?(?:fajl|dokumentum|allomany|tablazat)\w*"
    r"|(?:elozo|korabbi|fenti)\s+(?:\S+\s+){0,1}?(?:fajl|dokumentum|allomany)\w*"
    # Danish
    r"|(?:disse|de\s+samme|samme|de\s+forrige|ovenstaende)"
    r"\s+(?:\S+\s+){0,2}?(?:filer|fil|dokument\w*|regneark\w*)\b"
    # German
    r"|(?:diese[nmrs]?|dieselben|denselben|gleichen|vorigen|vorherigen|obigen)"
    r"\s+(?:\S+\s+){0,2}?(?:dateien|datei|dokument\w*|tabellen)\b"
    r")")

# The request works on the previous round's RESULT ("egészítsd ki az előző
# eredményt", "tedd táblázatba", "make it a file"): a follow-up, whose files are
# the ones the result was computed from (R-M7). Folded text, as _BACK.
_RESULT_BACK = re.compile(
    r"\b(?:"
    # English
    r"(?:the|that|this|your)\s+(?:previous|earlier|last|above)\s+"
    r"(?:result|answer|table|calculation|list|report|output)s?\b"
    r"|(?:complete|extend|supplement|refine)\s+(?:the|that|this|it)\b"
    r"|(?:it|this|that)\s+(?:(?:as|into|in|to)\s+)?(?:an?\s+)?"
    r"(?:file|table|spreadsheet|docx|xlsx|pptx)\b"
    # Hungarian
    r"|(?:elozo|korabbi|fenti|utolso|kapott)\s+(?:\S+\s+){0,1}?"
    r"(?:eredmeny|valasz|tablazat|szamitas|lista|kimutatas|riport|jelentes)\w*"
    r"|egeszitsd\s+ki|egeszitse\s+ki|tedd\s+(?:at\s+)?tablazatba|rendezd\s+tablazatba"
    r"|fajlkent|fajlba"
    # Danish
    r"|(?:forrige|tidligere|ovenstaende|sidste)\s+(?:resultat|svar|tabel|beregning|liste)\w*"
    r"|som\s+(?:en\s+)?fil\b|i\s+en\s+tabel\b"
    # German
    r"|(?:vorige|vorherige|obige|letzte)[nmrs]?\s+(?:ergebnis|antwort|tabelle|berechnung"
    r"|liste)\w*"
    r"|als\s+datei\b|in\s+eine\s+tabelle\b|erganze\w*"
    r")")

CLASSIFIER_SYSTEM = (
    "You sort one message sent to a document assistant. The assistant answers a question "
    "from a few passages it finds in the user's documents. It can also run a TASK: it "
    "reads whole spreadsheets and documents and produces a result computed over all of "
    "their rows, such as a table, a report, a matching of records, a breakdown, totals "
    "or a full list.\n"
    "Reply with JSON only: {\"kind\": \"question\"} or {\"kind\": \"task\"} or "
    "{\"kind\": \"uncertain\"}.\n"
    "- question: the user wants information, an explanation or a fact that a few "
    "passages can give.\n"
    "- task: the user wants a result made from whole files: every record counted, "
    "summed, matched or compared, a table or a report produced.\n"
    "- uncertain: it could be either.")

_STOP = frozenset("""
about after again also among because before being between both could does done each
from have here into just like make many more most much must only other over same should
some such than that their them then there these they this those through very want what
when where which while with within without would your please
alapjan alatt amely amelyek amelyik amikor amit annak arra azok azon azonban csak egyes
egyik ehhez eleg ennek erre ezek ezen hogy illetve kerem kerlek kozott lesz legyen meg
mely mellett mert miatt mikor minden mindegyik mint mivel most nalunk nekem nelkul
oldal szerint vagy valamint vannak volt
alle allt andre bare blev efter eller ellers fordi have hvad hvem hvilke hvilken hvis
hvor ikke mellem meget mere noget nogle over samt skal unde uden blandt
aber alle auch bitte dabei damit dann dass denn diese dieser dieses eine einem einen
einer eines fuer gibt haben hier jede jeder jedes kann keine mehr nach nicht noch oder
ohne sein sich sind ueber und unter viele vom von welche welcher wenn werden wird zwischen
""".split())

# The verbs of a task request: they say what to do, never which file (R-M6). Folded.
_TASK_VERBS = frozenset("""
jelezd jelold keszits keszitsd rendeld rendezd vesd ossze szamold szamitsd ellenorizd
csoportositsd tedd gyujtsd listazd hasonlitsd allitsd mutasd adjad kerlek
mark list show compare check group calculate prepare create make give find
markiere pruefe prufe vergleiche berechne erstelle zeige gruppiere liste
marker kontroller sammenlign beregn udarbejd grupper
""".split())

_TEXT = {
    "proposal": {
        "en": "I would run this as a task on these files:",
        "hu": "Ezt feladatként futtatnám, ezekkel a fájlokkal:",
        "da": "Jeg ville køre dette som en opgave på disse filer:",
        "de": "Ich würde dies als Aufgabe mit diesen Dateien ausführen:",
    },
    "whole_folder": {
        "en": "the whole folder, %d file(s)",
        "hu": "a teljes mappa, %d fájl",
        "da": "hele mappen, %d fil(er)",
        "de": "der ganze Ordner, %d Datei(en)",
    },
    "left_out": {
        "en": "%d more matching file(s) were left out: the limit of a task is %d files.",
        "hu": "További %d találat kimaradt: egy feladat legfeljebb %d fájllal dolgozik.",
        "da": "%d filer mere blev udeladt: en opgave arbejder med højst %d filer.",
        "de": "%d weitere Treffer wurden ausgelassen: eine Aufgabe arbeitet mit höchstens "
              "%d Dateien.",
    },
    "confirm": {
        "en": "Nothing runs until you start it. You can remove or add files first. The "
              "proposal is kept for %d day(s).",
        "hu": "Indításig semmi nem fut. Előtte kivehet vagy hozzáadhat fájlt. A javaslatot "
              "%d napig őrzöm.",
        "da": "Intet kører, før du starter det. Du kan først fjerne eller tilføje filer. "
              "Forslaget gemmes i %d dag(e).",
        "de": "Nichts läuft, bevor Sie es starten. Sie können vorher Dateien entfernen oder "
              "hinzufügen. Der Vorschlag wird %d Tag(e) aufbewahrt.",
    },
    "empty": {
        "en": "I would run this as a task, but I found no file for it. I searched the "
              "file names for: %s, and the contents of your documents for the request. "
              "Please choose the files with the file picker.",
        "hu": "Ezt feladatként futtatnám, de nem találtam hozzá fájlt. A fájlnevekben "
              "ezeket kerestem: %s, a dokumentumok tartalmában pedig a kérést. Kérem, "
              "válassza ki a fájlokat a fájlválasztóval.",
        "da": "Jeg ville køre dette som en opgave, men jeg fandt ingen fil til det. Jeg "
              "søgte i filnavnene efter: %s og i dokumenternes indhold efter anmodningen. "
              "Vælg venligst filerne med filvælgeren.",
        "de": "Ich würde dies als Aufgabe ausführen, habe aber keine Datei dafür gefunden. "
              "Ich habe in den Dateinamen nach %s gesucht und im Inhalt Ihrer Dokumente "
              "nach der Anfrage. Bitte wählen Sie die Dateien mit der Dateiauswahl.",
    },
    "no_keywords": {"en": "(no keyword)", "hu": "(nincs kulcsszó)", "da": "(intet nøgleord)",
                    "de": "(kein Stichwort)"},
    "params": {
        "en": "From the request: %s",
        "hu": "A kérésből: %s",
        "da": "Fra anmodningen: %s",
        "de": "Aus der Anfrage: %s",
    },
    "offer": {
        "en": "Shall I run this as a task over whole files?",
        "hu": "Futtassam feladatként, a teljes fájlokon?",
        "da": "Skal jeg køre dette som en opgave på hele filer?",
        "de": "Soll ich dies als Aufgabe über ganze Dateien ausführen?",
    },
    "more_files": {
        "en": "- … and %d more file(s)",
        "hu": "- … és további %d fájl",
        "da": "- … og %d fil(er) mere",
        "de": "- … und %d weitere Datei(en)",
    },
    # R-K3: a selection over the file limit of one run.
    "over_limit": {
        "en": "**This selection has %d files; one run of a task reads at most %d.**",
        "hu": "**Ez a kijelölés %d fájl; egy feladatfutás legfeljebb %d fájlt olvas.**",
        "da": "**Udvalget har %d filer; en kørsel af en opgave læser højst %d.**",
        "de": "**Diese Auswahl hat %d Dateien; ein Aufgabenlauf liest höchstens %d.**",
    },
    "can_batch": {
        "en": "It can run in %d batches: the counts, totals and lists of the batches are "
              "combined.",
        "hu": "Futhat %d kötegben: a kötegek darabszámait, összegeit és listáit a doboz "
              "összevonja.",
        "da": "Den kan køre i %d portioner: portionernes antal, summer og lister lægges "
              "sammen.",
        "de": "Sie kann in %d Stapeln laufen: Anzahlen, Summen und Listen der Stapel werden "
              "zusammengeführt.",
    },
    "too_many_batches": {
        "en": "Even in batches it is too large (at most %d batches of %d files).",
        "hu": "Kötegekben is túl nagy (legfeljebb %d köteg, egyenként %d fájl).",
        "da": "Selv i portioner er den for stor (højst %d portioner à %d filer).",
        "de": "Auch in Stapeln ist sie zu groß (höchstens %d Stapel zu je %d Dateien).",
    },
    "first_only": {
        "en": "This request is a free-text analysis, whose results cannot be combined over "
              "batches: only the first %d files would be read.",
        "hu": "Ez a kérés szabad szöveges elemzés, amelynek eredményei kötegenként nem "
              "vonhatók össze: csak az első %d fájlt olvasná.",
        "da": "Anmodningen er en fritekstanalyse, hvis resultater ikke kan lægges sammen "
              "over portioner: kun de første %d filer ville blive læst.",
        "de": "Diese Anfrage ist eine Freitextanalyse, deren Ergebnisse sich nicht über "
              "Stapel zusammenführen lassen: nur die ersten %d Dateien würden gelesen.",
    },
    "narrow": {
        "en": "Before the start you can narrow it to a subfolder or a file type.",
        "hu": "Indítás előtt szűkítheti egy almappára vagy egy fájltípusra.",
        "da": "Før start kan du afgrænse den til en undermappe eller en filtype.",
        "de": "Vor dem Start können Sie sie auf einen Unterordner oder einen Dateityp "
              "eingrenzen.",
    },
}
_LANG_CODES = dict(aggregate.LANG_CODES)


def lang_code(lang):
    """en/hu/da/de of a language name or code; English otherwise."""
    value = str(lang or "").strip()
    code = _LANG_CODES.get(value) or value.lower()[:2]
    return code if code in ("en", "hu", "da", "de") else "en"


def text(key, lang):
    return _TEXT[key][lang_code(lang)]


def fold(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).casefold()


# -- recognition ---------------------------------------------------------------------

def cues(query):
    """The cheap signals of a task in the text: 'count' (a count, a total or a
    full list) and 'deliverable' (a result to produce)."""
    query = unicodedata.normalize("NFC", query or "")
    found = []
    if aggregate.asks_for_count(query):
        found.append("count")
    if _DELIVERABLE.search(query):
        found.append("deliverable")
    return found


def refers_back(query):
    """Does the request point back at the previous round's files ("only these
    files", "ugyanezekkel a fájlokkal")?"""
    return _BACK.search(fold(query)) is not None


def refers_to_result(query):
    """Does the request work on the previous round's result ("egészítsd ki az
    előző eredményt", "tedd táblázatba", "make it a file")?"""
    return _RESULT_BACK.search(fold(query)) is not None


def parse_kind(reply):
    """The classifier's decision from its reply; anything unreadable is uncertain."""
    raw = (reply or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`").split("\n", 1)[-1]
    start, end = raw.find("{"), raw.rfind("}")
    try:
        value = json.loads(raw[start:end + 1]) if start >= 0 < end else None
    except ValueError:
        value = None
    kind = str((value or {}).get("kind") or "").strip().lower() if isinstance(value, dict) \
        else ""
    return kind if kind in KINDS else UNCERTAIN


def classifier_prompt(query, previous=None):
    message = "MESSAGE: %s" % (query or "").strip()
    if previous:
        message = ("The previous request of this conversation ran as a task: %s\n\n%s"
                   % (" ".join(str(previous).split())[:500], message))
    return message


class ModelOff(Exception):
    """No model to ask: the decision stays uncertain."""


def recognize(query, named=(), previous=None, classify=None):
    """{kind, by, cues}: how a chat message should be taken. `named` are the
    mirror files it names, `previous` the request of the conversation's last
    task, `classify(system, user) -> reply` the one model call (None: no model)."""
    found = cues(query)
    if named and found:
        return {"kind": TASK, "by": BY_NAMED, "cues": found}
    if not found and not previous:
        return {"kind": QUESTION, "by": NO_CUE, "cues": found}
    if classify is None:
        return {"kind": UNCERTAIN, "by": MODEL_OFF, "cues": found}
    try:
        reply = classify(CLASSIFIER_SYSTEM, classifier_prompt(query, previous))
    except ModelOff:
        return {"kind": UNCERTAIN, "by": MODEL_OFF, "cues": found}
    except Exception:  # noqa: BLE001 -- a failed call leaves the chat as it is
        return {"kind": UNCERTAIN, "by": MODEL_FAILED, "cues": found}
    return {"kind": parse_kind(reply), "by": BY_MODEL, "cues": found}


# -- the proposal ----------------------------------------------------------------------

def keywords(query):
    """The request's words that can name a file: folded, four letters or more,
    not a common function word."""
    out = []
    for word in re.split(r"[\W_]+", fold(query)):
        if (len(word) >= MIN_KEYWORD and any(ch.isalpha() for ch in word)
                and not word.isdigit() and word not in _STOP and word not in out):
            out.append(word)
    return out[:MAX_KEYWORDS]


def _tokens(name):
    return [t for t in re.split(r"[\W_]+", fold(name)) if len(t) >= MIN_KEYWORD]


# -- the parameters the request writes ------------------------------------------------
# The task's constant inputs the engine knows (office_agent: a reference date, an
# exchange rate, an hourly rate), only where the request names one next to its value.
# The value is the request's own text (a date in ISO form): nothing is worked out, and
# a name with two different values is left to the engine.

REFERENCE_DATE, EXCHANGE_RATE, HOURLY_RATE = "reference_date", "exchange_rate", "hourly_rate"
_MONTH_NAMES = (
    ("january", "jan", "január", "januar"), ("february", "feb", "február", "februar"),
    ("march", "mar", "március", "marts", "märz", "maerz"), ("april", "apr", "április"),
    ("may", "május", "maj", "mai"), ("june", "jun", "június", "juni"),
    ("july", "jul", "július", "juli"), ("august", "aug", "augusztus"),
    ("september", "sep", "sept", "szeptember"), ("october", "oct", "október", "oktober", "okt"),
    ("november", "nov"), ("december", "dec", "dezember"))
_MONTHS = {name: number for number, names in enumerate(_MONTH_NAMES, 1) for name in names}
_MONTH = "(%s)" % "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))
# (pattern, the group order of year, month, day); a month group is a name.
_DATES = (
    (r"(?<![\d.])(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", (1, 2, 3)),
    (r"(?<![\d.])(\d{4})\.\s?(\d{1,2})\.\s?(\d{1,2})\.?(?!\d)", (1, 2, 3)),
    (r"(?<![\d.])(\d{1,2})[.-]\s?(\d{1,2})[.-]\s?(\d{4})(?![\d.]\d)", (3, 2, 1)),
    (r"(?<![\d.])(\d{4})\.?\s+%s\.?\s+(\d{1,2})\.?(?!\d)" % _MONTH, (1, 2, 3)),
    (r"(?<![\d.])(\d{1,2})\.?\s+%s\.?\s+(\d{4})(?!\d)" % _MONTH, (3, 2, 1)),
    (r"\b%s\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)" % _MONTH, (3, 1, 2)),
)
_CUES = {
    REFERENCE_DATE: r"reference\s+date|as\s+(?:of|at)\b|cut-?off\s+date|cut-?off\b"
                    r"|fordul[oó]nap\w*|referencia-?\s?(?:d[aá]tum|nap)\w*|[aá]llapot\w*"
                    r"|napj[aá]n\b|stichtag\w*|referenzdatum\w*|stand\b|per\b|pr\."
                    r"|sk[æe]ringsdato\w*|opg[oø]relsesdato\w*|referencedato\w*",
    EXCHANGE_RATE: r"exchange\s+rate\w*|fx\s+rate\w*|[aá]rfolyam\w*|wechselkurs\w*"
                   r"|devisenkurs\w*|valutakurs\w*|vekselkurs\w*",
    HOURLY_RATE: r"hourly\s+rate\w*|rate\s+per\s+hour|[oó]rad[ií]j\w*|[oó]rab[eé]r\w*"
                 r"|stundensatz\w*|stundenlohn\w*|timepris\w*|timesats\w*|timel[oø]n\w*",
}
_NUMBER = r"[-+]?\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d+)?|[-+]?\d+(?:[.,]\d+)?"
# How far a value may stand from the word that names it.
_AFTER, _BEFORE = 24, 16


def _dates(text):
    """[(start, end, iso)] of the full dates the text writes."""
    found = []
    for pattern, order in _DATES:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            if any(start < match.end() and match.start() < end for start, end, _ in found):
                continue
            year, month, day = (match.group(i) for i in order)
            month = _MONTHS.get(month.casefold(), month) if not month.isdigit() else int(month)
            try:
                iso = datetime.date(int(year), int(month), int(day)).isoformat()
            except (TypeError, ValueError):
                continue
            found.append((match.start(), match.end(), iso))
    return sorted(found)


def _quote(text, start, end):
    return " ".join(text[max(0, start):end].split())[:120]


def parameters(query):
    """[{name, value, quote}] of the constants the request writes next to their name:
    `value` as the request writes it (a date as YYYY-MM-DD), `quote` the words found."""
    text = unicodedata.normalize("NFC", query or "")
    dates = _dates(text)
    values = {}
    for name, cue in _CUES.items():
        for match in re.finditer(r"(?<!\w)(?:%s)" % cue, text, re.IGNORECASE):
            if name == REFERENCE_DATE:
                for start, end, iso in dates:
                    if (0 <= start - match.end() <= _AFTER
                            or 0 <= match.start() - end <= _BEFORE):
                        values.setdefault(name, {}).setdefault(
                            iso, _quote(text, min(start, match.start()), max(end, match.end())))
                continue
            # The nearer of the value after the word and the value before it, never
            # across a clause (another rate's value).
            after = re.match(r"[^\d\n,;]{0,%d}?(%s)" % (_AFTER, _NUMBER), text[match.end():])
            offset = max(0, match.start() - 40)
            before = re.search(r"(%s)[^\d\n,;]{0,%d}$" % (_NUMBER, _BEFORE),
                               text[offset:match.start()])
            spans = []
            if after:
                spans.append((after.start(1), match.end() + after.start(1),
                              match.end() + after.end(1)))
            if before:
                spans.append((match.start() - offset - before.end(1),
                              offset + before.start(1), offset + before.end(1)))
            for _, start, end in sorted(spans)[:1]:
                if any(s < end and start < e for s, e, _ in dates):
                    continue
                values.setdefault(name, {}).setdefault(
                    text[start:end].strip(),
                    _quote(text, min(start, match.start()), max(end, match.end())))
    return [{"name": name, "value": value, "quote": quote}
            for name in _CUES for value, quote in (values.get(name) or {}).items()
            if len(values[name]) == 1]


def _same_word(keyword, token):
    """Two forms of one word: a long common start ("szamlakat", "szamlaexport")."""
    shorter = min(len(keyword), len(token))
    if shorter < MIN_PREFIX:
        return keyword == token
    common = 0
    for a, b in zip(keyword, token):
        if a != b:
            break
        common += 1
    return common >= max(MIN_PREFIX, shorter - 3)


def _matched(words, tokens):
    return {word for word in words if any(_same_word(word, token) for token in tokens)}


def _rarity(hits, folders):
    """A keyword's weight from how many folders it names something in: 1 in one
    folder, near 0 in all of them (an idf over the scope's folders), so a word
    common to the scope does not spread the proposal."""
    count = len(folders)
    seen = {}
    for folder in folders:
        for word in hits.get(folder, ()):
            seen[word] = seen.get(word, 0) + 1
    return {word: math.log((count + 1.0) / n) / math.log(count + 1.0)
            for word, n in seen.items()}


def parent(path):
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _relative(path, roots):
    for root in sorted(roots, key=len, reverse=True):
        base = root.rstrip("/")
        if path.startswith(base + "/"):
            return path[len(base) + 1:]
    return path


def _empty(words, max_files, anchors, basis):
    return {"items": [], "folders": [], "files": [], "groups": [], "left_out": 0,
            "max_files": max_files, "keywords": words, "basis": basis, "total": 0,
            "searched": {"names": bool(words), "content": True, "anchors": len(anchors)}}


def explicit(query, items, files, max_files=100, basis=FROM_NAMED, max_total=None):
    """The proposal of the files and folders the user chose (named in the
    request, picked, or the previous round's): exactly those of `files` (the
    scope's visible files), nothing added by a keyword. A folder is taken whole
    with its subfolders, also over `max_files` (R-K3: the card says how many a
    run reads, the user chooses batches or a narrower selection); past
    `max_total` (what the batches can read at most) everything goes file by
    file, the first `max_files` are proposed and the rest is left out."""
    max_total = max(max_files, max_total or max_files)
    known = set(files)
    singles, folders, taken = [], [], set()
    for item in items or []:
        base = str(item).rstrip("/")
        if base in known:
            if base not in taken:
                singles.append(base)
                taken.add(base)
            continue
        inside = sorted(p for p in files if p.startswith(base + "/"))
        if inside and base not in (f for f, _ in folders):
            folders.append((base, inside))
    # A folder inside another chosen one, or a file inside a chosen folder, is
    # already part of it.
    folders = [(f, inside) for f, inside in folders
               if not any(f.startswith(g + "/") for g, _ in folders)]
    held = {p for _, inside in folders for p in inside}
    singles = [p for p in singles if p not in held]
    out = _empty(keywords(query), max_files, list(items or []), basis)
    total = len(held) + len(singles)
    out["total"] = total
    if not total:
        return out
    if total <= max_total:
        chosen = sorted(singles)
        groups = {}
        for path in chosen:
            groups.setdefault(parent(path), []).append(path)
        out.update(items=sorted(f for f, _ in folders) + chosen,
                   folders=sorted(f for f, _ in folders),
                   files=sorted(held | set(chosen)),
                   groups=[{"folder": f, "whole": True, "files": inside}
                           for f, inside in sorted(folders)]
                   + [{"folder": f, "whole": False, "files": groups[f]}
                      for f in sorted(groups)])
        return out
    every = singles + [p for _, inside in folders for p in inside if p not in taken]
    chosen = sorted(every[:max_files])
    groups = {}
    for path in chosen:
        groups.setdefault(parent(path), []).append(path)
    out.update(items=chosen, files=chosen, left_out=len(every) - len(chosen),
               groups=[{"folder": f, "whole": False, "files": groups[f]}
                       for f in sorted(groups)])
    return out


def _readable(path):
    return workpack.extension(path) in workpack.READABLE_EXTENSIONS


# -- the evidence beyond the words (R-M6 / P3) -----------------------------------------
# The request's period (a year, a week, a month, a quarter, a half) against the
# period a file's name or folder writes; a file's group code ("PRJ7__plan.csv",
# "K-1042_complaint.pdf"); a folder the request names among its siblings; the
# tables a computing request needs. Folded text throughout.

TABLE_EXTENSIONS = frozenset((".xlsx", ".xlsm", ".xls", ".csv", ".tsv"))
_YEAR = r"(?<!\d)((?:19|20)\d{2})(?!\d)"
# An identifier with a year inside ("ECO-2031-05", "REF-2030-77"): no period.
_IDENTIFIER = r"(?<![a-z0-9])[a-z]{2,}-(?:19|20)\d{2}-\d+"
_FULL_DATE = r"(?<!\d)((?:19|20)\d{2})[-_.](\d{1,2})[-_.](\d{1,2})(?!\d)"
_YEAR_MONTH = r"(?<!\d)((?:19|20)\d{2})[-_.](\d{1,2})(?![\d.]*\d)"
_WEEK_RANGE = r"(?<![a-z0-9])(?:w|kw)(\d{1,2})\s*[-\u2013]\s*(?:w|kw)?(\d{1,2})(?!\d)"
_WEEK_CODE = r"(?<![a-z])(?:w|kw)(\d{1,2})(?!\d)"
_WEEK_WORDS = (r"(?<!\d)(\d{1,2})(?:\.|\s*-\s*[a-z]{1,4})\s*het\w*",
               r"\b(?:week|wk|woche|kalenderwoche|uge)\s*(\d{1,2})(?!\d)",
               r"(?<!\d)(\d{1,2})\.\s*(?:kw|woche|kalenderwoche|uge)\b")
_QUARTER = (r"(?<![a-z0-9])q([1-4])(?!\d)", r"(?<!\d)([1-4])\.\s*(?:negyedev|quartal|kvartal)\w*",
            r"\b(?:quarter|quartal|kvartal)\s*([1-4])(?!\d)")
_HALF = (r"(?<![a-z0-9])h([12])(?!\d)", r"(?<!\d)([12])\.\s*(?:felev|halbjahr|halvar)\w*",
         r"\b(elso|first|erste[ns]?|forste)\s+(?:felev|half|halbjahr|halvar)\w*",
         r"\b(masodik|second|zweite[ns]?|andet)\s+(?:felev|half|halbjahr|halvar)\w*")
# Full month names only: the short ones are everyday words ("már", "mai", "mar").
_MONTH_WORDS = {fold(name): number for name, number in _MONTHS.items() if len(name) >= 5}
_MONTH_ABBR = {fold(name): number for name, number in _MONTHS.items() if len(name) == 3}
_ORDINAL_FIRST = ("elso", "first", "erste", "ersten", "erstes", "forste")


def periods(value, name=False):
    """{kind: set} of the periods a text writes: year, week, month (1-12), quarter,
    half. In a file or folder name (`name`) a full date gives its year, ISO week,
    month, quarter and half, and a month may be an abbreviation next to a year
    ("Oct2026"); in a request a full date is a reference date ("as of
    2026-11-25"), not the period asked for, and is left out. A month gives its
    quarter and half."""
    raw = unicodedata.normalize("NFC", str(value or ""))
    if not name:
        for start, end, _ in reversed(_dates(raw)):
            raw = raw[:start] + " " + raw[end:]
    text = re.sub(_IDENTIFIER, " ", fold(raw))
    found = {"year": set(), "week": set(), "month": set(), "quarter": set(), "half": set()}
    for match in re.finditer(_FULL_DATE, text) if name else ():
        try:
            day = datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            continue
        found["year"].add(day.year)
        found["week"].add(day.isocalendar()[1])
        found["month"].add(day.month)
    text = re.sub(_FULL_DATE, " ", text)
    for match in re.finditer(_YEAR_MONTH, text):
        if 1 <= int(match.group(2)) <= 12:
            found["month"].add(int(match.group(2)))
    for match in re.finditer(_WEEK_RANGE, text):
        low, high = sorted((int(match.group(1)), int(match.group(2))))
        if 1 <= low and high <= 53 and high - low <= 26:
            found["week"].update(range(low, high + 1))
    for pattern in (_WEEK_CODE,) + (() if name else _WEEK_WORDS):
        for match in re.finditer(pattern, text):
            if 1 <= int(match.group(1)) <= 53:
                found["week"].add(int(match.group(1)))
    for pattern in _QUARTER:
        found["quarter"].update(int(m.group(1)) for m in re.finditer(pattern, text))
    for pattern in _HALF:
        for match in re.finditer(pattern, text):
            word = match.group(1)
            found["half"].add(int(word) if word.isdigit() else
                              1 if word in _ORDINAL_FIRST else 2)
    for token in re.findall(r"[a-z]+", text):
        if token in _MONTH_WORDS:
            found["month"].add(_MONTH_WORDS[token])
        elif not name:
            for word, number in _MONTH_WORDS.items():
                # "szeptemberi", "októberben": a month name with an ending.
                if len(word) >= 5 and token.startswith(word) and len(token) - len(word) <= 4:
                    found["month"].add(number)
    if name:
        for match in re.finditer(r"([a-z]{3})[-_ ]?((?:19|20)\d{2})|((?:19|20)\d{2})[-_ ]?([a-z]{3})"
                                 r"(?![a-z])", text):
            abbr = match.group(1) or match.group(4)
            if abbr in _MONTH_ABBR:
                found["month"].add(_MONTH_ABBR[abbr])
    found["year"].update(int(y) for y in re.findall(_YEAR, text))
    for month in found["month"]:
        found["quarter"].add((month - 1) // 3 + 1)
    for quarter in found["quarter"]:
        found["half"].add(1 if quarter <= 2 else 2)
    return {kind: values for kind, values in found.items() if values}


def period_fit(asked, written):
    """How a file's periods fit the request's: -1 another period of a kind both
    write, 1 the same week, month, quarter or half, 0 nothing to compare (a
    shared year alone is no evidence: most files of a year share it)."""
    shared = [kind for kind in asked if kind in written]
    if not shared:
        return 0
    if any(not asked[kind] & written[kind] for kind in shared):
        return -1
    return 1 if any(kind != "year" for kind in shared) else 0


_CODE_SPLIT = re.compile(r"__")
_CODE = re.compile(r"^([a-z]{1,6}-?\d{1,6}[a-z0-9]*)(?:[_\s.-]|$)")
_NOT_CODE = re.compile(r"^(?:q[1-4]|h[12]|kw?\d{1,2}|w\d{1,2}|v\d+|(?:19|20)\d{2})$")


def group_code(path):
    """The code a file name starts with, shared by the files of one matter in a
    folder ("PRJ7__plan.csv", "K-1042_complaint.pdf"): the part before a double
    underscore, or a leading letters-and-digits token. None without one."""
    name = path.rsplit("/", 1)[-1]
    stem = fold(name.rsplit(".", 1)[0] if "." in name else name)
    if "__" in stem:
        head = _CODE_SPLIT.split(stem, 1)[0].strip()
        return head if 2 <= len(head) <= 24 and not _NOT_CODE.match(head) else None
    match = _CODE.match(stem)
    if match and not _NOT_CODE.match(match.group(1)):
        return match.group(1)
    return None


def unit(path):
    """The files that belong together: a folder, or one code's files in it."""
    return (parent(path), group_code(path))


# A computing request (a count, a total, a rate, a ranking): its tables weigh more.
_COMPUTING = re.compile(
    r"\b(?:sz[aá]mol\w*|sz[aá]m[ií]t\w*|kisz[aá]m\w*|[aá]tlag\w*|ar[aá]ny\w*|[oö]sszeg\w*"
    r"|rangsor\w*|darabsz[aá]m\w*|kalkul\w*|calculat\w*|comput\w*|average\w*|ratio\w*"
    r"|rate\b|rates\b|totals?\b|sum\b|rank\w*|berechn\w*|durchschnitt\w*|summe\w*|anteil\w*"
    r"|quote\b|beregn\w*|gennemsnit\w*|andel\w*|rangordn\w*)", re.IGNORECASE)


def computing(query):
    query = unicodedata.normalize("NFC", query or "")
    return bool(aggregate.asks_for_count(query) or _COMPUTING.search(query))


# How the evidence above moves a file's weight.
PERIOD_WEIGHT = 2.0      # the request's week, month, quarter or half in the name
PERIOD_MISS = 0.25       # another period of a kind the request names
HEADER_WEIGHT = 1.0      # a keyword in a table's column header or sheet name
TABLE_FACTOR = 1.5       # a table, for a computing request
FOREIGN_FOLDER = 0.5     # outside the folders whose name the request writes
# A unit (a folder, or one code group of it) is kept only with this share of the
# best unit's weight, and a kept unit comes whole up to this many files.
UNIT_KEEP = 0.55
SIBLINGS_MAX = 30
# A folder proposed whole is narrowed to one code group of it holding this share
# of the folder's weight, when the folder mixes several groups of two or more files.
GROUP_SHARE = 0.6


def _common_folder(paths):
    """The deepest folder holding all of `paths` (None for none)."""
    folders = [parent(path) for path in paths]
    if not folders:
        return None
    common = folders[0]
    for folder in folders[1:]:
        while common and folder != common and not folder.startswith(common + "/"):
            common = parent(common)
    return common or None


def _weights(query, words, roots, files, content_paths, anchors, headers):
    """{path: weight} of the evidence for each file of `files`."""
    known = set(files)
    weight = {}

    def add(path, value):
        if path in known and value > 0:
            weight[path] = weight.get(path, 0.0) + value

    passages = {}
    for path in content_paths:
        if not _readable(path):
            continue
        passages[path] = passages.get(path, 0) + 1
        add(path, PASSAGE_WEIGHT / passages[path])
    names, under, heads = {}, {}, {}
    for path in files:
        name = path.rsplit("/", 1)[-1]
        stem = name.rsplit(".", 1)[0] if "." in name else name
        names[path] = _matched(words, _tokens(stem))
        heads[path] = (_matched(words, _tokens((headers or {}).get(path) or "")) - names[path]
                       if headers else set())
        folder = parent(path)
        if folder not in under:
            tokens = [t for f in _relative(folder, roots).split("/") for t in _tokens(f)]
            under[folder] = _matched(words, tokens)
    hits = {}
    for path, found in names.items():
        hits.setdefault(parent(path), set()).update(found | heads[path] | under[parent(path)])
    rare = _rarity(hits, set(under))
    for path, found in names.items():
        if not _readable(path):
            continue
        add(path, NAME_WEIGHT * sum(rare[w] for w in found)
            + HEADER_WEIGHT * sum(rare[w] for w in heads[path])
            + FOLDER_WEIGHT * sum(rare[w] for w in under[parent(path)]))
    for item in anchors:
        base = item.rstrip("/")
        for path in files:
            if path == base or path.startswith(base + "/"):
                add(path, ANCHOR_WEIGHT)
    if not weight:
        return weight
    # The folders whose own name the request writes ("the German market", "2025"):
    # the files of their siblings weigh less.
    named = {folder for folder, found in under.items()
             if found and max(rare[w] for w in found) >= 0.5}
    if named and len(named) < len(under):
        for path in weight:
            if parent(path) not in named:
                weight[path] *= FOREIGN_FOLDER
    asked = periods(query)
    if asked:
        held = {}
        for path in weight:
            held[unit(path)] = held.get(unit(path), 0.0) + weight[path]
        for path in files:
            if not _readable(path):
                continue
            fit = period_fit(asked, periods(_relative(path, roots), name=True))
            if fit < 0 and path in weight:
                weight[path] *= PERIOD_MISS
            elif fit > 0 and (path in weight or unit(path) in held):
                add(path, PERIOD_WEIGHT)
    if computing(query):
        for path in weight:
            if workpack.extension(path) in TABLE_EXTENSIONS:
                weight[path] *= TABLE_FACTOR
    return weight


def _whole(out, folder, inside):
    out.update(items=[folder], folders=[folder], files=inside, total=len(inside),
               groups=[{"folder": folder, "whole": True, "files": inside}])
    return out


def _group_of(folder, inside, weight):
    """One code group of a folder taken whole that carries most of its weight, when
    the folder mixes several groups: its files, else None."""
    groups = {}
    for path in inside:
        if parent(path) == folder:
            groups.setdefault(group_code(path), []).append(path)
    if sum(1 for code, paths in groups.items() if code and len(paths) >= 2) < 2:
        return None
    held = {code: sum(weight.get(p, 0.0) for p in paths) for code, paths in groups.items()}
    total = sum(held.values())
    code = max(held, key=lambda c: (held[c], c or ""))
    if code and total and held[code] >= GROUP_SHARE * total and len(groups[code]) >= 2:
        return sorted(p for p in groups[code] if _readable(p))
    return None


def propose(query, roots, files, content_paths=(), anchors=(), max_files=100, within=(),
            max_total=None, headers=None):
    """The proposal from the search results, all of them already inside the
    caller's scope and visible to them: `files` every file of the scope,
    `content_paths` the content search's passages (one source path each, best
    first), `anchors` the folders and files the proposal starts from: the
    previous task's work pack. `within` are the folders the request names: the
    search stays inside them, and with nothing found there they go whole.
    `headers` ({path: text}) are the column headers and sheet names of the
    scope's tables, when known.
    A folder the weight points to is proposed whole up to `max_total` files (what
    the batches can read, R-K3); the files picked one by one stay within
    `max_files`.

    The weight of a file: the request's keywords in its name, folder, headers;
    the content search's passages; the previous task's pack; the request's
    period against the one its name writes; a table for a computing request.
    Files are then kept by unit (a folder, or one code group of it), only the
    units near the best one, each with its other files (R-M6).

    {items, folders, files, groups, left_out, total, keywords, searched, basis}:
    `items` go into the task request as they are. A whole folder is taken with its
    subfolders, as the work pack takes it."""
    max_total = max(max_files, max_total or max_files)
    words = [w for w in keywords(query) if w not in _TASK_VERBS]
    bases = [str(item).rstrip("/") for item in within or []]
    if bases:
        inside_named = lambda path: any(path.startswith(b + "/") for b in bases)  # noqa: E731
        files = [path for path in files if inside_named(path)]
        content_paths = [path for path in content_paths if inside_named(path)]
    weight = _weights(query, words, roots, files, content_paths, anchors, headers)
    out = _empty(words, max_files, anchors, FROM_FOLDER if bases else FROM_SEARCH)
    if not weight:
        if bases:
            return explicit(query, bases, files, max_files, FROM_FOLDER, max_total)
        return out
    best = max(weight.values())
    # The folder the weight points to, counted on the files with real weight: many
    # files of one folder brushing a common word do not outweigh a few strong ones.
    strong = {p: v for p, v in weight.items() if v >= KEEP_SHARE * best}
    total = sum(strong.values())
    by_folder = {}
    for path, value in strong.items():
        by_folder[parent(path)] = by_folder.get(parent(path), 0.0) + value
    folder, share = max(by_folder.items(), key=lambda kv: (kv[1], -len(kv[0]), kv[0]))
    inside = sorted(p for p in files if p.startswith(folder + "/"))
    held = sum(v for p, v in strong.items() if p.startswith(folder + "/"))
    outside = max([v for f, v in by_folder.items()
                   if f != folder and not f.startswith(folder + "/")] or [0.0])
    if ((share > FOLDER_SHARE * total or held >= FOLDER_LEAD * outside)
            and len(inside) <= max_total):
        group = _group_of(folder, inside, weight)
        if group:
            return _files(out, group, max_files)
        return _whole(out, folder, inside)
    ranked = sorted(strong, key=lambda p: (-weight[p], p))
    # Every file of one folder and nothing else (the request names the folder, or a
    # keyword of its name): that folder, whole (R-K3).
    common = _common_folder(ranked)
    whole = sorted(p for p in files if p.startswith(common + "/")) if common else []
    if whole and set(whole) == set(ranked) and len(whole) <= max_total:
        return _whole(out, common, whole)
    # The units near the best one, and the best unit's other files (R-M6).
    by_unit = {}
    for path, value in weight.items():
        by_unit[unit(path)] = by_unit.get(unit(path), 0.0) + value
    top = max(by_unit.values())
    kept = {u for u, v in by_unit.items() if v >= UNIT_KEEP * top}
    ranked = [p for p in ranked if unit(p) in kept]
    for each in sorted(kept, key=lambda u: (-by_unit[u], u[0], u[1] or "")):
        siblings = sorted(p for p in files if unit(p) == each and _readable(p))
        if len(siblings) <= SIBLINGS_MAX:
            ranked += [p for p in siblings if p not in ranked]
    return _files(out, ranked, max_files)


def _files(out, ranked, max_files):
    """The proposal of single files, best first, within `max_files`."""
    chosen = sorted(ranked[:max_files])
    groups = {}
    for path in chosen:
        groups.setdefault(parent(path), []).append(path)
    out.update(items=chosen, files=chosen, left_out=max(0, len(ranked) - max_files),
               total=len(ranked),
               groups=[{"folder": f, "whole": False, "files": groups[f]}
                       for f in sorted(groups)])
    return out


def _coverage_lines(proposal, lang):
    """What a run would read of a selection over the file limit (R-K3)."""
    found = proposal.get("coverage") or {}
    if not found.get("over"):
        return []
    lines = [text("over_limit", lang) % (found["files"], found["max_files"])]
    if found.get("batchable") and found.get("fits"):
        lines.append(text("can_batch", lang) % found["batches"])
    elif found.get("batchable"):
        lines.append(text("too_many_batches", lang) % (found["max_batches"],
                                                      found["max_files"]))
    else:
        lines.append(text("first_only", lang) % found["max_files"])
    return lines + [text("narrow", lang), ""]


def card(proposal, lang, ttl_days):
    """The proposal as the chat shows it (markdown)."""
    if not proposal.get("files"):
        words = ", ".join(proposal.get("keywords") or []) or text("no_keywords", lang)
        return text("empty", lang) % words
    lines = [text("proposal", lang), ""]
    for group in proposal.get("groups") or []:
        if group.get("whole"):
            lines.append("**%s/** (%s)" % (group["folder"], text("whole_folder", lang)
                                           % len(group["files"])))
        else:
            lines.append("**%s/**" % group["folder"])
        lines += ["- %s" % path.rsplit("/", 1)[-1] for path in group["files"][:CARD_FILES]]
        if len(group["files"]) > CARD_FILES:
            lines.append(text("more_files", lang) % (len(group["files"]) - CARD_FILES))
        lines.append("")
    lines += _coverage_lines(proposal, lang)
    if proposal.get("left_out"):
        lines += [text("left_out", lang) % (proposal["left_out"], proposal.get("max_files", 0)),
                  ""]
    if proposal.get("params"):
        lines += [text("params", lang) % ", ".join(
            "%s = %s" % (item["name"], item["value"]) for item in proposal["params"]), ""]
    lines.append(text("confirm", lang) % max(1, int(round(ttl_days))))
    return "\n".join(lines)


# -- pending proposals -----------------------------------------------------------------

class ProposalStore:
    """Pending proposals in memory, per (user, drive). Another user's or another
    drive's proposal does not exist for the caller."""

    def __init__(self, ttl_seconds=DEFAULT_TTL, max_per_user=DEFAULT_MAX_PER_USER,
                 clock=time.time):
        self.ttl = float(ttl_seconds) if ttl_seconds and ttl_seconds > 0 else DEFAULT_TTL
        self.max_per_user = max(1, int(max_per_user))
        self.clock = clock
        self._lock = threading.Lock()
        self._items = {}    # id -> proposal

    def _sweep(self, now):
        for pid in [pid for pid, p in self._items.items() if p["expires"] <= now]:
            del self._items[pid]

    def put(self, user, drive, proposal, conversation_id=None):
        """Store a proposal; the earlier one of the same conversation goes.
        Returns the stored copy with its id and expiry."""
        now = self.clock()
        record = dict(proposal, proposal_id=uuid.uuid4().hex, user=user, drive=drive,
                      conversation_id=conversation_id or None, created=now,
                      expires=now + self.ttl)
        with self._lock:
            self._sweep(now)
            for pid in [pid for pid, p in self._items.items()
                        if (p["user"], p["drive"], p["conversation_id"])
                        == (user, drive, record["conversation_id"])]:
                del self._items[pid]
            own = sorted((p["created"], pid) for pid, p in self._items.items()
                         if p["user"] == user)
            for _, pid in own[:max(0, len(own) - self.max_per_user + 1)]:
                del self._items[pid]
            self._items[record["proposal_id"]] = record
        return dict(record)

    def get(self, user, drive, proposal_id):
        with self._lock:
            self._sweep(self.clock())
            record = self._items.get(str(proposal_id or ""))
            if record is None or (record["user"], record["drive"]) != (user, drive):
                return None
            return dict(record)

    def latest(self, user, drive, conversation_id):
        """The caller's pending proposal of this conversation (None: there is none)."""
        if not conversation_id:
            return None
        with self._lock:
            self._sweep(self.clock())
            for record in self._items.values():
                if (record["user"], record["drive"], record["conversation_id"]) \
                        == (user, drive, conversation_id):
                    return dict(record)
        return None

    def take(self, user, drive, proposal_id):
        """Remove and return the caller's proposal (started or dismissed)."""
        with self._lock:
            self._sweep(self.clock())
            record = self._items.get(str(proposal_id or ""))
            if record is None or (record["user"], record["drive"]) != (user, drive):
                return None
            return self._items.pop(record["proposal_id"])

    def drop_users(self, users):
        """Forget every proposal of these users (a lifecycle lock or deletion)."""
        keys = {u for u in users if u}
        with self._lock:
            gone = [pid for pid, p in self._items.items() if p["user"] in keys]
            for pid in gone:
                del self._items[pid]
        return len(gone)

    def __len__(self):
        with self._lock:
            return len(self._items)


def view(record):
    """What the caller sees of a stored proposal."""
    keys = ("proposal_id", "conversation_id", "query", "items", "folders", "files", "groups",
            "left_out", "max_files", "total", "coverage", "keywords", "searched", "basis",
            "params", "recognition", "created", "expires")
    return dict({key: record.get(key) for key in keys}, ok=True)
