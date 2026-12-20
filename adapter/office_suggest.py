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
most of its weight); a folder mixing several code groups is never proposed whole by
the search (W1: every matter's files in one folder). Otherwise the files with real
weight are proposed by unit (a folder, or one code group of it, weighed by its
files' weight over the root of its size): only the units near the best one, each
with its other files, within the task's file limit, and the card says what was left
out; the units just below them are listed unselected (`doubtful`), for the user to
add (X22: beside the best unit only one nearly as heavy, or as broad, standing on
as many distinct keywords and passages; a unit that only a content passage brings
is listed unselected when another fits by name). A keyword several files of one
unit write counts whole once there (a folder of "ft_teszt.*" files does not win on
repetition), a short word does not match a long compound ("teszt" is not
"tesztjegyzőkönyv"), and a record identifier the request writes ("TVK-2026-118")
always proposes the files that write it, in their path or text (identified(),
record_pin), unless more than a few units write it. The files with weight being exactly the files of one folder also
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
import record_pin
import typo_match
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
# How many letters the longer of two forms of one word may run on past their common
# start ("selejt" -> "selejtaranyt"); more is a compound of another word, unless the
# shorter one is a word of MIN_STEM letters at least ("kerdoiv" -> "kerdoivkerdeshez").
MAX_TAIL = 6
MIN_STEM = 7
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
    r"|list\w*.{0,24}\bexcel\w*\b|excel\w*\b.{0,24}\blist\w*"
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
when where which while with within without would your please were been will shall
alapjan alatt amely amelyek amelyik amikor amit annak arra azok azon azonban csak egyes
egyik ehhez eleg ennek erre ezek ezen hogy illetve kerem kerlek kozott lesz legyen meg
mely mellett mert miatt mikor minden mindegyik mint mivel most nalunk nekem nelkul
oldal szerint vagy valamint vannak volt
alle allt andre bare blev efter eller ellers fordi have hvad hvem hvilke hvilken hvis
hvor ikke mellem meget mere noget nogle over samt skal unde uden blandt
aber alle auch bitte dabei damit dann dass denn diese dieser dieses eine einem einen
einer eines fuer gibt haben hier jede jeder jedes kann keine mehr nach nicht noch oder
ohne sein sich sind ueber und unter viele vom von welche welcher wenn werden wird zwischen
wurde wurden worden unser unsere unserer unseren unserem gegen
""".split())

# The verbs of a task request: they say what to do, never which file (R-M6). Folded.
_TASK_VERBS = frozenset("""
jelezd jelold keszits keszitsd csinalj rendeld rendezd vesd ossze szamold szamitsd ellenorizd
csoportositsd tedd gyujtsd listazd hasonlitsd allitsd mutasd adjad kerlek
mark list show compare check group calculate prepare create make give find
markiere pruefe prufe vergleiche berechne erstelle zeige gruppiere liste
marker kontroller sammenlign beregn udarbejd grupper
""".split())

# AL9 (test 22): the words of a request's frame, not of its subject: the form of the
# result ("a listát Excelben"), its order ("lejárat szerint rendezve"), a period counted
# from now ("a következő 90 napban") and the question word ("Kinek", "valamelyik"). Their
# match in a file's name weighs FRAME_SHARE of a word: "Kinek jár le valamelyik okmánya
# a következő 90 napban? Kérem a listát Excelben, lejárat szerint rendezve." went to a
# folder of an item list ("tetelazonosito_lista.csv") and of a "rendezve" note over the
# drivers' folder, whose files write "okmány" in their text only. Folded word starts.
_FRAME = ("lista", "listat", "listab", "listak", "excel", "tablazat", "rendez", "sorrend",
          "sorba", "kovetkezo", "elkovetkezo", "valamelyik", "prezentaci", "bemutato",
          "diasor", "dias", "dia",
          "list", "lists", "spreadsheet", "sorted", "sorting", "order", "ordered", "next",
          "coming", "following", "presentation", "slides", "meeting",
          "liste", "listen", "tabelle", "sortiert", "sortier", "reihenfolge", "nachsten",
          "kommenden", "folgenden", "praesentation", "prasentation", "besprechung",
          "sorteret", "sorter", "raekkefolge", "naeste", "kommende", "regneark",
          "ertekezlet", "mote",
          "hetfo", "monday", "montag", "mandag", "sunday", "saturday", "friday",
          # the unit of a period counted from now ("a következő 90 napban", "next 3 months")
          "napban", "napon", "napig", "napra", "nappal", "napos", "hetben", "heten", "hetre",
          "honap", "days", "weeks", "months", "years", "evben", "tagen", "wochen", "monate",
          "jahren", "dage", "dagen", "uger", "ugen", "maned")
# Question words: the word itself only ("mennyi" is not "mennyiségeket").
_FRAME_EXACT = frozenset((
    "kinek", "kiknek", "valaki", "miert", "hogyan", "milyen", "milyenek", "melyik", "melyek",
    "mennyi", "mennyit", "mennyiben", "belole", "whose", "someone", "anyone", "wessen",
    "jemand",
    "warum", "wieso", "wann", "hvorfor", "hvordan", "hvornar", "nogen"))
_NOT_FRAME = ("rendezveny", "listaar")
FRAME_SHARE = 0.25


def frame_word(word):
    """Whether a folded keyword belongs to the request's frame (_FRAME, _FRAME_EXACT)."""
    if word in _FRAME_EXACT:
        return True
    if word.startswith(_NOT_FRAME):
        return False
    return any(word == stem or (len(stem) >= 5 and word.startswith(stem)) for stem in _FRAME)


def subject_query(query):
    """AL9: the request's subject words as written (no frame, task or function word), for
    a content search of their own, or None when they are the request itself or there is
    none: "Kinek jár le valamelyik okmánya a következő 90 napban?" -> "okmánya napban".
    The full request's passages missed the drivers' sheets, which write "okmányok" in
    their text, on a drive of 360 files; the words alone find them."""
    keep = set(w for w in keywords(query) if w not in _TASK_VERBS and not frame_word(w))
    words, seen = [], set()
    for word in re.split(r"[\W_]+", unicodedata.normalize("NFC", query or "")):
        key = fold(word)
        if key in keep and key not in seen:
            seen.add(key)
            words.append(word)
    text = " ".join(words)
    if not words or fold(text) == " ".join(keywords(query)):
        return None
    return text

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
    # W1: units just below the kept ones, shown unselected.
    "doubtful": {
        "en": "Maybe related, not selected (add them if the task needs them):",
        "hu": "Talán ide tartozik, nincs kijelölve (adja hozzá, ha a feladathoz kell):",
        "da": "Måske relevant, ikke valgt (tilføj dem, hvis opgaven skal bruge dem):",
        "de": "Vielleicht zugehörig, nicht ausgewählt (fügen Sie sie hinzu, wenn die "
              "Aufgabe sie braucht):",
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
    """Two forms of one word: a long common start ("szamlakat", "szamlaexport").
    The longer one may run on past it by a suffix or one short word only: a short
    word at the start of a compound is not the compound ("teszt" is not
    "tesztjegyzokonyveket", X22), a long one is ("kerdoiv", "kerdoivkerdeshez").
    AK13: the long word is the common start itself: "rendezve" and "rendelesszam"
    share five letters only, two words.
    42/6 (AE12): or the request's word is a one-letter typo of the name's
    ("vilas", "vilasnak" for "villas"; typo_match)."""
    shorter = min(len(keyword), len(token))
    if shorter < MIN_PREFIX:
        return keyword == token
    common = 0
    for a, b in zip(keyword, token):
        if a != b:
            break
        common += 1
    return ((common >= max(MIN_PREFIX, shorter - 3)
             and (max(len(keyword), len(token)) - common <= MAX_TAIL
                  or common >= MIN_STEM))
            or typo_match.reads(keyword, token))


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
    return {"items": [], "folders": [], "files": [], "groups": [], "doubtful": [], "left_out": 0,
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


# -- the kinds of document a request sets side by side (X42) --------------------------
# "Does the invoice match the fee table?": a short request naming two kinds of
# document wants one of each. The words weigh a file by its name only, and "fee"
# is too short to be a keyword, so the proposal held the invoice alone. Folded;
# a term with a space is a phrase of consecutive words of the name.
DOC_KINDS = (
    ("invoice", ("invoice", "invoices", "szamla", "rechnung", "faktura", "fakturaen")),
    ("price_list", ("fee table", "fee schedule", "fee list", "fee sheet", "fees",
                    "price list", "price table", "price sheet", "pricelist", "pricing",
                    "prices", "rate card", "rate table", "rate sheet", "tariff",
                    "dijtablazat", "dijjegyzek", "dijszabas", "dijlista", "dijtetel",
                    "arlista", "arjegyzek", "artablazat", "preisliste", "preistabelle",
                    "gebuehrentabelle", "gebuhrentabelle", "gebuehrenordnung",
                    "gebuhrenordnung", "prisliste", "gebyrtabel", "gebyroversigt")),
    ("contract", ("contract", "agreement", "szerzodes", "vertrag", "kontrakt", "aftale")),
    ("order", ("purchase order", "megrendeles", "bestellung", "indkobsordre",
               "bestilling")),
    ("delivery", ("delivery note", "szallitolevel", "lieferschein", "folgeseddel")),
    ("quote", ("quotation", "arajanlat", "angebot", "tilbud")),
)
# A missing kind's files are proposed from at most this many folder steps away
# from the proposal (its own folder 0, a sibling folder 2); farther ones are shown
# unselected. At most KIND_FILES files of one kind are added.
KIND_REACH = 2
KIND_FILES = 3


def _term_fits(term, token):
    """One word of a kind's term and one word of a text: the same word, or a form
    of it (a plural, a suffix, a compound it ends or starts)."""
    if len(term) < 5:
        return token == term or token == term + "s"
    if token.startswith(term):
        return len(token) - len(term) <= MAX_TAIL or len(term) >= MIN_STEM
    return len(term) >= 8 and term in token


def doc_kinds(text):
    """The kinds of document (DOC_KINDS) a text names, in DOC_KINDS order."""
    tokens = [t for t in re.split(r"[\W_]+", fold(text)) if t]
    found = []
    for kind, terms in DOC_KINDS:
        for term in terms:
            words = term.split()
            if len(words) == 1:
                hit = any(_term_fits(term, t) for t in tokens)
            else:
                joined = "".join(words)
                hit = any(t.startswith(joined) for t in tokens) or any(
                    all(_term_fits(w, tokens[i + j]) for j, w in enumerate(words))
                    for i in range(len(tokens) - len(words) + 1))
            if hit:
                found.append(kind)
                break
    return found


def file_kinds(path, roots=()):
    """The kinds of document a file's name or its folders (below the drive) name."""
    name = path.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    folder = _relative(parent(path), roots) if roots else ""
    return set(doc_kinds(stem)) | set(doc_kinds(folder.replace("/", " / ")))


def _folder_codes(path, roots):
    """The codes of a file's folders below the drive ("UC20_tender" -> uc20)."""
    out = set()
    for segment in _relative(parent(path), roots).split("/"):
        match = _CODE.match(fold(segment))
        if match and not _NOT_CODE.match(match.group(1)):
            out.add(match.group(1))
    return out


_PATH_LANGUAGE = {
    "en": "English", "eng": "English", "english": "English", "angol": "English",
    "hu": "Hungarian", "hun": "Hungarian", "hungarian": "Hungarian",
    "magyar": "Hungarian", "de": "German", "deu": "German", "ger": "German",
    "german": "German", "deutsch": "German", "nemet": "German",
    "da": "Danish", "dan": "Danish", "danish": "Danish", "dansk": "Danish",
}
_PATH_VERSION = re.compile(r"(?<![a-z0-9])(v\d+|(?:19|20)\d{2})(?![0-9])")


def _path_language(path):
    found = {_PATH_LANGUAGE[token] for token in re.split(r"[\W_]+", fold(path))
             if token in _PATH_LANGUAGE}
    return next(iter(found)) if len(found) == 1 else None


def _translation_name(path):
    stem = fold(path.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    return "-".join(token for token in re.split(r"[\W_]+", stem)
                    if token and token not in _PATH_LANGUAGE)


def _path_versions(path):
    return set(_PATH_VERSION.findall(fold(path)))


def _path_ordinal(path):
    stem = fold(path.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    found = re.findall(r"\d+", stem)
    return found[-1] if found else ""


def _copy_of(path, candidate, roots):
    versions, other_versions = _path_versions(path), _path_versions(candidate)
    if versions and other_versions and versions != other_versions:
        return False
    names = _translation_name(path)
    if names and names == _translation_name(candidate):
        return True
    # A case code groups unlike contracts, policies and letters. Only an equal
    # record ordinal in matching case folders pairs translated records (O1's
    # driver_record_01 and sofor_adatlap_01); the files' own UC04 code alone
    # would turn every document of that case into every other's translation.
    ordinal = _path_ordinal(path)
    if not ordinal or ordinal != _path_ordinal(candidate):
        return False
    folders = _folder_codes(path, roots)
    return bool(folders & _folder_codes(candidate, roots))


def _variant_selection(paths, files, roots, language):
    """One copy of each paired document, preferring `language` or the dominant one."""
    if not language or len(paths) < 2:
        return list(paths)
    chosen = list(paths)
    known_languages = [_path_language(path) for path in files]
    counts = {}
    for value in known_languages:
        if value:
            counts[value] = counts.get(value, 0) + 1
    dominant = max(counts, key=lambda value: (counts[value], value == "Hungarian")) \
        if counts else None
    gone = set()
    for index, path in enumerate(chosen):
        if path in gone:
            continue
        pair = [index] + [j for j in range(index + 1, len(chosen))
                          if _copy_of(path, chosen[j], roots)]
        if len(pair) < 2:
            continue
        preferred = next((chosen[j] for j in pair if _path_language(chosen[j]) == language), None)
        if preferred is None and dominant:
            preferred = next((chosen[j] for j in pair
                              if _path_language(chosen[j]) == dominant), None)
        if preferred is None:
            preferred = chosen[pair[0]]
        gone.update(chosen[j] for j in pair if chosen[j] != preferred)
    return [path for path in chosen if path not in gone]


def _only_variants(out, files, roots, language):
    """Apply _variant_selection to an automatic proposal and rebuild its card groups."""
    selected = _variant_selection(out.get("files") or [], files, roots, language)
    if len(selected) == len(out.get("files") or []):
        return out
    selected = sorted(selected)
    groups = {}
    for path in selected:
        groups.setdefault(parent(path), []).append(path)
    removed = len(out.get("files") or []) - len(selected)
    out.update(items=selected, files=selected, folders=[],
               total=max(0, out.get("total", len(selected)) - removed),
               groups=[{"folder": folder, "whole": False, "files": groups[folder]}
                       for folder in sorted(groups)])
    chosen = set(selected)
    out["doubtful"] = _variant_selection(out.get("doubtful") or [], files, roots, language)
    out["doubtful"] = [path for path in out["doubtful"] if path not in chosen]
    return out


def _include_native_copies(paths, scores, foreign, texts, roots, files, language):
    """Add a visible, same-case copy in `language` when retrieval missed it.

    A score alone may let a translated top-k passage choose the wrong folder. A
    language-marked file of the same name or case/ordinal is a
    counterpart; it receives the source passage's score while the foreign copy
    keeps the language penalty. No file content is read or moved between scopes.
    """
    if not language or not scores or not foreign or \
            len(paths) != len(scores) or len(paths) != len(foreign):
        return paths, scores, foreign, texts
    paths, scores, foreign = list(paths), list(scores), list(foreign)
    texts = list(texts) if texts is not None else None
    known = set(paths)
    wanted = _path_language
    additions = []
    for index, (source, score, is_foreign) in enumerate(
            list(zip(paths, scores, foreign))):
        if not is_foreign:
            continue
        for candidate in files:
            if candidate in known or wanted(candidate) != language or candidate == source:
                continue
            if _copy_of(source, candidate, roots):
                additions.append((candidate, score, texts[index] if texts is not None else None))
                known.add(candidate)
    if additions:
        paths.extend(path for path, _, _ in additions)
        scores.extend(score for _, score, _ in additions)
        foreign.extend([False] * len(additions))
        if texts is not None:
            texts.extend(text for _, _, text in additions)
    return paths, scores, foreign, texts


def _steps(a, b):
    """Folder steps between two folders through their common one."""
    sa = [s for s in a.split("/") if s]
    sb = [s for s in b.split("/") if s]
    common = 0
    for x, y in zip(sa, sb):
        if x != y:
            break
        common += 1
    return len(sa) - common + len(sb) - common


def _complete_kinds(out, query, roots, files, content_paths, max_files):
    """The proposal with one file at least of each kind of document the request
    sets side by side (two kinds or more, X42): the nearest files of a missing kind
    to the proposed ones, never from another matter's code ("UC09" beside "UC20");
    selected when KIND_REACH folder steps near, else shown unselected. A kind the
    scope holds no file of stays missing."""
    asked = doc_kinds(query)
    if len(asked) < 2 or not out.get("files"):
        return out
    proposed = list(out["files"])
    have = set()
    for path in proposed:
        have |= file_kinds(path, roots)
    missing = [kind for kind in asked if kind not in have]
    if not missing:
        return out
    anchor = _common_folder(proposed) or ""
    codes = {group_code(p) for p in proposed} - {None}
    folder_codes = set()
    for path in proposed:
        folder_codes |= _folder_codes(path, roots)
    passages = {}
    for path in content_paths or ():
        passages[path] = passages.get(path, 0) + 1
    taken = set(proposed) | set(out.get("doubtful") or [])
    add, doubt = [], []
    for kind in missing:
        candidates = []
        for path in files:
            if path in taken or not _readable(path) or kind not in file_kinds(path, roots):
                continue
            code = group_code(path)
            if codes and code and code not in codes:
                continue
            theirs = _folder_codes(path, roots)
            if folder_codes and theirs and not theirs & folder_codes:
                continue
            candidates.append(path)
        if not candidates:
            continue
        # A file whose own name names the kind before one only its folder names.
        candidates = [p for p in candidates if kind in file_kinds(p)] or candidates
        near = min(_steps(anchor, parent(p)) for p in candidates)
        nearest = sorted((p for p in candidates if _steps(anchor, parent(p)) == near),
                         key=lambda p: (-passages.get(p, 0), p))[:KIND_FILES]
        if near <= KIND_REACH:
            add += nearest
        else:
            doubt += nearest
        taken.update(nearest)
    if add:
        out = _force(out, add, max(max_files, len(proposed) + len(add)))
    if doubt:
        out["doubtful"] = sorted(set(out.get("doubtful") or []) | set(doubt))
    return out


# A computing request (a count, a total, a rate, a ranking): its tables weigh more.
_COMPUTING = re.compile(
    r"\b(?:sz[aá]mol\w*|sz[aá]m[ií]t\w*|kisz[aá]m\w*|[aá]tlag\w*|ar[aá]ny\w*|[oö]sszeg\w*"
    r"|rangsor\w*|darabsz[aá]m\w*|kalkul\w*|calculat\w*|comput\w*|average\w*|ratio\w*"
    r"|legt[oö]bb\w*|most\b|majority\b|largest\w*|meist\w*|flest\w*"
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
# best unit's weight, and a kept unit comes whole up to this many files. The units
# from UNIT_DOUBT up to it are shown unselected, at most DOUBT_MAX files (W1).
UNIT_KEEP = 0.7
UNIT_DOUBT = 0.55
DOUBT_MAX = 30
SIBLINGS_MAX = 30
# A folder proposed whole is narrowed to one code group of it holding this share
# of the folder's weight, when the folder mixes several groups of two or more files.
GROUP_SHARE = 0.6
# A keyword (or another form of it) several files of one unit write in their name
# or headers counts whole once there, this share on the others: a folder of many
# files of one word ("ft_teszt.csv", "ft_teszt.pdf", ...) does not outweigh a
# matter whose files fit the request in several words (X22).
REPEAT_SHARE = 0.25
# A record identifier the request writes ("TVK-2026-118"): a file that writes it,
# in its path or its text, weighs this much and is always proposed, unless more
# than ID_UNITS units write it (then it names nothing in particular).
ID_WEIGHT = 5.0
ID_UNITS = 3
# A unit beside the best one is proposed only when it stands on nearly as many
# distinct pieces of evidence as the best one (one fewer, MIN_BROAD at least:
# keywords, one per word; content passages; an identifier; an anchor; the period),
# or weighs UNIT_CLOSE of
# the best one: one or two words brushing a folder of another matter are not a
# reason to read it (X22). A narrow unit is shown unselected instead.
MIN_BROAD = 3
UNIT_CLOSE = 0.9
# The best unit is the heaviest one, unless one weighing BEST_FLOOR of it stands on
# BEST_MARGIN more distinct pieces of evidence (X27).
BEST_FLOOR = 0.4
BEST_MARGIN = 2
# AJ11: of the units the request's words fit equally (a mentor's notes named
# "visszatero_vasarlok", a return log whose columns write "Termék" and "Visszaküldés
# oka"), the content search decides: a unit holding CONTENT_LEAD of its passages and
# CONTENT_TIMES those of any other unit near it is the best one, and a unit of no more
# words that far behind it in the passages is only shown beside it, unselected.
CONTENT_LEAD = 0.5
CONTENT_TIMES = 2
# AK13 (test 21): the content search fuses the vector ranking with a keyword search, and
# a general word of the request ("szerint", "következő") matched many rows of a large
# return log or a set of calibration certificates: their passages outnumbered the one
# passage of the drivers' folder, the nearest to the request by meaning (0.58 against at
# most 0.52), and the task and the chat went to the wrong folder; a request in Hungarian
# counted the English copy's passages beside the Hungarian ones. When the caller gives
# the passages' vector scores (`content_scores`), a passage NEAR_SCORE or closer to the
# best one is near the request; one further below weighs FAR_SHARE of a passage, and the
# content search decides among the units by their near passages (the unit holding the
# best one always among them). A passage the caller marks as written in another language
# than the request (`content_foreign`) stands FOREIGN_PENALTY lower: a copy of the matter
# in the request's language comes first when it is about as near, a matter only another
# language holds still wins when it is clearly nearer (AJ16). When the near passages chose
# the best unit, a unit of DOUBT_PASSAGES (far) passages or more is still offered
# unselected: bge-m3's nearest passage can be wrong (harness select, v1-UC35).
NEAR_SCORE = 0.05
FAR_SHARE = 0.25
FOREIGN_PENALTY = 0.10
DOUBT_PASSAGES = 2
# The evidence that only resembles the request: a passage of the content search, a
# date of the period.
_LOOSE = frozenset(("content", "period"))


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


def _families(words):
    """{word: the first of `words` it is another form of} ("felteteleit",
    "felteteles": one word)."""
    family = {}
    for word in words:
        family[word] = next((first for first in family.values()
                             if _same_word(first, word)), word)
    return family


def identified(query, match):
    """{identifier: [paths]} of the record identifiers the request writes
    (record_pin.identifiers) and the files whose text writes each one: `match(term)`
    returns the visible chunks holding the term (/rag/match_chunks, the caller's
    scope and ACL applied). A failed lookup finds nothing."""
    out = {}
    for ident in record_pin.identifiers(query)[:record_pin.MAX_IDS]:
        try:
            chunks = match(ident) or []
        except Exception:  # noqa: BLE001 -- the names still count
            chunks = []
        out[ident] = sorted({chunk.get("source_path") for chunk in chunks
                             if chunk.get("source_path")
                             and record_pin._writes(chunk.get("text") or "", ident)})
    return out


def _id_files(query, roots, files, found):
    """The files the request's identifiers point to: their path writes one, or
    `found` ({identifier: [paths]}, identified()) says their text does. An
    identifier more than ID_UNITS units write points nowhere."""
    known = {path for path in files if _readable(path)}
    out = set()
    for ident in record_pin.identifiers(query)[:record_pin.MAX_IDS]:
        writers = {path for path in known
                   if record_pin._writes(_relative(path, roots), ident)}
        writers |= set((found or {}).get(ident) or ()) & known
        if writers and len({unit(path) for path in writers}) <= ID_UNITS:
            out |= writers
    return out


def nearness(content_paths, scores=None, foreign=None, known=None):
    """[True/False per passage of `content_paths`]: is it near the request (NEAR_SCORE
    of the best passage's score, FOREIGN_PENALTY off a passage `foreign` marks), or
    None when the scores are not given (or not one per passage). `known`: the files
    that count."""
    if not scores or len(scores) != len(content_paths):
        return None
    foreign = foreign if foreign and len(foreign) == len(content_paths) else ()
    adjusted = []
    for index, path in enumerate(content_paths):
        try:
            value = float(scores[index])
        except (TypeError, ValueError):
            return None
        if foreign and foreign[index]:
            value -= FOREIGN_PENALTY
        counted = _readable(path) and (known is None or path in known)
        adjusted.append(value if counted else None)
    values = [v for v in adjusted if v is not None]
    if not values:
        return None
    best = max(values)
    return [v is not None and v >= best - NEAR_SCORE for v in adjusted]


TEXT_WORD_WEIGHT = 1.0
SUBJECT_TABLE_WEIGHT = 4.0
SUBJECT_PASSAGE_WEIGHT = 2.0
SUBJECT_PASSAGE_MIN_WORDS = 2
# Task selection lets a company reference stand in when it is the only source, but
# its passages do not outrank the drive's task tables and records merely by volume.
REFERENCE_SHARE = 0.15
_REFERENCE_FOLDERS = ("tudascsomag", "knowledgepack", "knowledge-pack", "knowledge pack",
                     "knowledge_pack", "wissenspaket")
TEXT_CHARS = 4000
# Words of a frequency are no subject in a passage's text: "havi gyökérok-vizsgálati
# csomag" is not about a contract's "havi díj" (harness select, v1-UC43). Folded.
_TEXT_SKIP = frozenset((
    "havi", "heti", "napi", "eves", "negyedeves", "monthly", "weekly", "daily", "yearly",
    "annual", "quarterly", "monatlich", "monatliche", "wochentlich", "taglich", "jahrlich",
    "maanedlig", "manedlig", "ugentlig", "daglig", "arlig",
    # words any text writes ("által", "hozzá", "belső"): no subject either (v1-UC33)
    "altal", "hozza", "szerinti", "kozott", "belso", "kulso", "internal", "external",
    "interne", "externe", "intern", "ekstern"))


def _text_words(words, family, content_paths, content_texts, near, known, add,
                subject_passages=None, held=None, subject_tables=()):
    """AL9 (test 22): a subject word of the request (no frame word) that a near passage
    writes in its text is a word of its unit, weighed by how few units of the content
    search write it: the drivers' sheets write "okmány" in their text, never in their
    names ("Kinek jár le valamelyik okmánya…?"), and the units the passages of a general
    word ("lejárat", a contract list's column) brought write it too. The passages of the
    search for the subject words alone (`subject_passages`, [(path, text)],
    subject_query) count as near ones, for a word placed nowhere else only (no name,
    folder, header or near passage of the request's own search writes it). Only a unit
    whose names, folder and headers write
    none of the request's words (`held`, {unit: words}) is given words by its text: the
    names speak first, and a look-alike file named after some of the request's words
    gains the rest from its text no more (X22: "INJ1_targyalasi_jegyzokonyv.md" writing
    "ajánlat" and "szállító"). Without the texts (an older caller) nothing changes."""
    paths, texts, close, extra = [], [], [], []
    main_paths = set(content_paths)
    if content_texts and len(content_texts) == len(content_paths):
        paths, texts = list(content_paths), list(content_texts)
        close = [near is None or near[i] for i in range(len(paths))]
        extra = [False] * len(paths)
    for item in subject_passages or ():
        path, text = item[:2]
        paths.append(path)
        texts.append(text)
        close.append(True)
        extra.append(True)
    subject = [w for w in words if not frame_word(w) and w not in _TEXT_SKIP]
    if not subject or not paths:
        return
    # the words the names or the near passages of the request's own search place
    # somewhere: the subject search adds only a word placed nowhere ("okmány")
    placed = set()
    for words_ in (held or {}).values():
        placed |= set(words_)
    named = set(placed)
    found_at = []
    for index, path in enumerate(paths):
        found = set()
        if path in known and _readable(path):
            found = _matched(subject, set(_tokens(str(texts[index] or "")[:TEXT_CHARS])))
        found_at.append(found)
        if close[index] and not extra[index]:
            placed |= {family[word] for word in found}
    hits, said, subject_said = {}, {}, {}
    for index, path in enumerate(paths):
        found = found_at[index]
        if not found:
            continue
        if extra[index] and path not in main_paths:
            for word in found:
                subject_said.setdefault((unit(path), family[word]), (path, word))
        if extra[index] and path not in (subject_tables or ()):
            found = {word for word in found if family[word] not in placed}
        hits.setdefault(unit(path), set()).update(found)
        if close[index] and not (held or {}).get(unit(path)):
            for word in found:
                said.setdefault((unit(path), family[word]), (path, word))
    rare = _rarity(hits, set(hits))
    for (_, key), (path, word) in sorted(said.items(), key=lambda item: (
            item[0][0][0], item[0][0][1] or "", item[0][1])):
        if rare.get(word, 0) > 0:
            add(path, TEXT_WORD_WEIGHT * rare[word], "word:" + key)
    subject_units = {}
    for (unit_name, key), (path, word) in subject_said.items():
        subject_units.setdefault(unit_name, []).append((key, path, word))
    for _, matches in subject_units.items():
        if len(matches) < SUBJECT_PASSAGE_MIN_WORDS:
            continue
        for key, path, _ in matches:
            add(path, SUBJECT_PASSAGE_WEIGHT, "word:" + key)
        add(matches[0][1], 0.01, "subject-search")


def _weights(query, words, roots, files, content_paths, anchors, headers, ided=(),
             evidence=None, near=None, content_texts=None, subject_passages=None,
             subject_tables=()):
    """{path: weight} of the evidence for each file of `files`; `evidence`
    ({path: set}), when given, gets what each file's weight stands on. `near`
    (nearness()) says which content passages are near the request; `content_texts`
    are their texts (_text_words)."""
    known = set(files)
    weight = {}
    proof = evidence if evidence is not None else {}

    def add(path, value, why=None):
        if path in known and value > 0:
            weight[path] = weight.get(path, 0.0) + value
            if why:
                proof.setdefault(path, set()).add(why)

    passages = {}
    reference_task = bool(cues(query))
    for index, path in enumerate(content_paths):
        if not _readable(path):
            continue
        passages[path] = passages.get(path, 0) + 1
        share = 1.0 if near is None or near[index] else FAR_SHARE
        folded_path = fold(parent(path))
        if reference_task and any(mark in folded_path for mark in _REFERENCE_FOLDERS):
            share *= REFERENCE_SHARE
        add(path, PASSAGE_WEIGHT * share / passages[path], "content")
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
    # A word of a file's name or headers weighs by how many units (a folder, or one
    # code group of it) it names something in: in a folder of many matters side by
    # side, a word all of them write does not single one out (W1).
    in_unit = {}
    for path, found in names.items():
        in_unit.setdefault(unit(path), set()).update(found | heads[path])
    rare_name = _rarity(in_unit, set(in_unit))
    family = _families(words)
    counted = set()
    for path in sorted(names):
        if not _readable(path):
            continue
        value = 0.0
        for word, factor in ([(w, NAME_WEIGHT) for w in sorted(names[path])]
                             + [(w, HEADER_WEIGHT) for w in sorted(heads[path])]):
            key = (unit(path), family[word])
            value += factor * rare_name[word] * (REPEAT_SHARE if key in counted else 1.0) * \
                (FRAME_SHARE if frame_word(word) else 1.0)
            counted.add(key)
        value += FOLDER_WEIGHT * sum(rare[w] * (FRAME_SHARE if frame_word(w) else 1.0)
                                     for w in under[parent(path)])
        add(path, value)
        if path in weight:
            proof.setdefault(path, set()).update(
                ["word:" + family[w] for w in names[path] | heads[path]
                 if rare_name[w] > 0 and not frame_word(w)]
                + ["word:" + family[w] for w in under[parent(path)]
                   if rare[w] > 0 and not frame_word(w)])
    held = {}
    for path, why in proof.items():
        held.setdefault(unit(path), set()).update(
            item[5:] for item in why if item.startswith("word:"))
    _text_words(words, family, content_paths, content_texts, near, known, add,
                subject_passages, held, subject_tables)
    if computing(query):
        for path in subject_tables or ():
            add(path, SUBJECT_TABLE_WEIGHT, "subject-table")
    for item in anchors:
        base = item.rstrip("/")
        for path in files:
            if path == base or path.startswith(base + "/"):
                add(path, ANCHOR_WEIGHT, "anchor")
    for path in ided:
        add(path, ID_WEIGHT, "id")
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
                add(path, PERIOD_WEIGHT, "period")
    if computing(query):
        for path in weight:
            if workpack.extension(path) in TABLE_EXTENSIONS:
                weight[path] *= TABLE_FACTOR
    return weight


def _whole(out, folder, inside):
    out.update(items=[folder], folders=[folder], files=inside, total=len(inside),
               groups=[{"folder": folder, "whole": True, "files": inside}])
    return out


def _code_groups(folder, inside):
    """{code: files} of a folder's own files, when it mixes several code groups of
    two or more files ("UC05__…", "UC10__…"): the folder holds several matters.
    None otherwise."""
    groups = {}
    for path in inside:
        if parent(path) == folder:
            groups.setdefault(group_code(path), []).append(path)
    if sum(1 for code, paths in groups.items() if code and len(paths) >= 2) < 2:
        return None
    return groups


def _group_of(folder, inside, weight):
    """One code group of a folder taken whole that carries most of its weight, when
    the folder mixes several groups: its files, else None."""
    groups = _code_groups(folder, inside)
    if groups is None:
        return None
    held = {code: sum(weight.get(p, 0.0) for p in paths)
            / math.sqrt(max(1, sum(1 for p in paths if _readable(p))))
            for code, paths in groups.items()}
    total = sum(held.values())
    code = max(held, key=lambda c: (held[c], c or ""))
    if code and total and held[code] >= GROUP_SHARE * total and len(groups[code]) >= 2:
        return sorted(p for p in groups[code] if _readable(p))
    return None


def propose(query, roots, files, content_paths=(), anchors=(), max_files=100, within=(),
            max_total=None, headers=None, identified=None, content_scores=None,
            content_foreign=None, content_texts=None, subject_passages=None,
            subject_tables=(),
            asked_language=None):
    """The proposal from the search results, all of them already inside the
    caller's scope and visible to them: `files` every file of the scope,
    `content_paths` the content search's passages (one source path each, best
    first), `anchors` the folders and files the proposal starts from: the
    previous task's work pack. `within` are the folders the request names: the
    search stays inside them, and with nothing found there they go whole.
    `headers` ({path: text}) are the column headers and sheet names of the
    scope's tables, when known. `identified` ({identifier: [paths]},
    identified()) are the files whose text writes a record identifier of the
    request. `content_scores` (the vector score of each passage of `content_paths`)
    and `content_foreign` (True for a passage that stands FOREIGN_PENALTY lower for its
    language, chat_focus.foreign) weigh the passages by how near they are to the
    request (AK13); `content_texts` (each passage's text) let a near passage that
    writes a subject word of the request count it for its unit (AL9, _text_words), as
    do the passages of a search for the request's subject words alone
    (`subject_passages`, [(path, text)], subject_query).
    A folder the weight points to is proposed whole up to `max_total` files (what
    the batches can read, R-K3); the files picked one by one stay within
    `max_files`.

    The weight of a file: the request's keywords in its name, folder, headers;
    the content search's passages; the previous task's pack; the request's
    identifiers in its path or text; the request's period against the one its
    name writes; a table for a computing request.
    Files are then kept by unit (a folder, or one code group of it), only the
    units near the best one that stand on two pieces of evidence at least, each
    with its other files (R-M6, X22). A file that writes an identifier of the
    request is always proposed.

    {items, folders, files, groups, left_out, total, keywords, searched, basis}:
    `items` go into the task request as they are. A whole folder is taken with its
    subfolders, as the work pack takes it."""
    max_total = max(max_files, max_total or max_files)
    bases = [str(item).rstrip("/") for item in within or []]
    if bases:
        inside_named = lambda path: any(path.startswith(b + "/") for b in bases)  # noqa: E731
        files = [path for path in files if inside_named(path)]
        count = len(content_paths)
        kept = [i for i, path in enumerate(content_paths) if inside_named(path)]
        content_paths = [content_paths[i] for i in kept]
        content_scores = [content_scores[i] for i in kept] \
            if content_scores and len(content_scores) == count else None
        content_foreign = [content_foreign[i] for i in kept] \
            if content_foreign and len(content_foreign) == count else None
        content_texts = [content_texts[i] for i in kept] \
            if content_texts and len(content_texts) == count else None
        subject_passages = [item for item in subject_passages or () if inside_named(item[0])]
        subject_tables = [path for path in subject_tables if inside_named(path)]
    content_paths, content_scores, content_foreign, content_texts = \
        _include_native_copies(content_paths, content_scores, content_foreign, content_texts,
                               roots, files, asked_language)
    near = nearness(content_paths, content_scores, content_foreign, set(files))
    ided = _id_files(query, roots, files, identified)
    out = _choose(query, roots, files, content_paths, anchors, max_files, bases,
                  max_total, headers, ided, near, content_texts, subject_passages,
                  subject_tables)
    out = _complete_kinds(_force(out, ided, max_files), query, roots, files, content_paths,
                          max_files)
    return _only_variants(out, files, roots, asked_language)


def _force(out, paths, max_files):
    """The proposal with `paths` in it (the files an identifier of the request
    points to), within `max_files` when picked one by one."""
    missing = sorted(set(paths) - set(out["files"]))
    if not missing:
        return out
    if not out["files"]:
        return _files(out, missing, max_files)
    if out.get("folders"):
        groups = [dict(g) for g in out["groups"]]
        by_folder = {}
        for path in missing:
            by_folder.setdefault(parent(path), []).append(path)
        groups += [{"folder": f, "whole": False, "files": by_folder[f]}
                   for f in sorted(by_folder)]
        out.update(items=list(out["items"]) + missing,
                   files=sorted(set(out["files"]) | set(missing)),
                   total=out.get("total", 0) + len(missing), groups=groups)
    else:
        left = out.get("left_out") or 0
        out = _files(out, missing + [p for p in out["files"] if p not in missing],
                     max(max_files, len(missing)))
        out.update(left_out=out["left_out"] + left, total=out["total"] + left)
    out["doubtful"] = [p for p in out.get("doubtful") or [] if p not in set(missing)]
    return out


def _within(path, folder):
    return path == folder or path.startswith(folder + "/")


def _units(weight, evidence, files, ided, passages=None, scored=False):
    """(by_unit, found, named, top, order, led, by_content) of the units the weight
    falls on: a unit weighs its files' weight over the root of its size, so a matter
    of many files brushing the request does not outweigh a few that fit it (W1);
    `found` is what each stands on, `order` puts the best unit first; `passages`
    ({unit: count}) are the content search's passages by unit (with `scored`, its
    passages near the request only, AK13), and `by_content` says that they chose the
    best unit (AJ11)."""
    by_unit, size = {}, {}
    for path, value in weight.items():
        by_unit[unit(path)] = by_unit.get(unit(path), 0.0) + value
    for path in files:
        if _readable(path) and unit(path) in by_unit:
            size[unit(path)] = size.get(unit(path), 0) + 1
    by_unit = {u: v / math.sqrt(max(1, size.get(u, 1))) for u, v in by_unit.items()}
    found = {}
    for path, why in evidence.items():
        found.setdefault(unit(path), set()).update(why)
    top = max(by_unit.values())
    # A unit that fits the request by name, headers, an identifier or an anchor
    # outranks one that only resembles it in a passage: the latter is offered
    # unselected (X22).
    named = {u for u in by_unit if found.get(u, set()) - _LOOSE}
    if named:
        top = max(by_unit[u] for u in named)
    order = sorted(by_unit, key=lambda u: (u not in named and bool(named), -by_unit[u],
                                           u[0], u[1] or ""))
    # The best unit: one in a folder an identifier of the request points to (the
    # identified file may be a code group of its own, the matter is the folder);
    # else, of the units weighing BEST_FLOOR of the heaviest, the heaviest one,
    # unless another stands on BEST_MARGIN more distinct pieces of evidence: a
    # folder whose name writes one word of the request does not push aside the
    # matter the request fits in several (X27).
    pointed = {u for u in by_unit if any(parent(path) == u[0] for path in ided)}
    pool = pointed or {u for u in order if (u in named or not named)
                       and by_unit[u] >= BEST_FLOOR * top}
    if scored and not pointed:
        # AK13: a unit near the request by meaning is weighed with the others, however
        # few its passages beside a large table's many far ones.
        pool = pool | {u for u in (passages or {}) if u in by_unit
                       and (u in named or not named)}
    heaviest = min(pool, key=order.index)
    broad = [u for u in pool
             if len(found.get(u, ())) >= len(found.get(heaviest, ())) + BEST_MARGIN]
    best = max(broad, key=lambda u: (len(found.get(u, ())), by_unit[u], -order.index(u))) \
        if broad else heaviest
    covering = None if pointed else _word_lead(pool, found)
    if covering is not None:
        best = covering
    lead = None if pointed or covering is not None else _content_lead(
        best, pool, found, by_unit, passages or {}, scored)
    if lead is not None:
        best = lead
    order.remove(best)
    return (by_unit, found, named, top, [best] + order,
            bool(pointed or broad or lead or covering is not None), lead is not None)


def _word_lead(pool, found):
    """AL9 (test 22): the unit of `pool` whose request words (in its names, folder,
    headers or near passages' text) hold every other unit's words and more: it fits the
    request in all the words the others do, and in one they do not ("okmány" beside
    "lejárat"), so a smaller unit of fewer of the words does not outweigh it. None when
    no unit does."""
    words = {u: {e for e in found.get(u, ()) if e.startswith("word:")} for u in pool}
    covering = [u for u in pool if words[u]
                and all(v == u or words[v] < words[u] for v in pool)]
    return covering[0] if len(covering) == 1 else None


def _named_by(found):
    """What a unit stands on besides the content search's passages: the request's
    words in its names, folder or headers, its period, an identifier, an anchor."""
    return set(found or ()) - {"content"}


def _content_lead(best, pool, found, by_unit, passages, scored=False):
    """The unit of `pool` the content search points to, or None: no unit of `pool`
    stands on more evidence besides the passages (_named_by), and it holds
    CONTENT_LEAD of the passages and CONTENT_TIMES those of any other unit of `pool`
    (AJ11). More words or the period decide over the passages; equal ones, the
    passages do. `scored`: `passages` are those near the request (AK13), and one
    of them is enough when no other unit has one."""
    total = sum(passages.values())
    if not total or not pool:
        return None
    lead = max(pool, key=lambda u: (passages.get(u, 0), u == best, by_unit[u], u[0],
                                    u[1] or ""))
    held = passages.get(lead, 0)
    others = [u for u in pool if u != lead]
    floor = 0 if scored else 1
    if (held >= CONTENT_LEAD * total
            and held >= CONTENT_TIMES * max([floor] + [passages.get(u, 0) for u in others])
            and all(len(_named_by(found.get(lead))) >= len(_named_by(found.get(u)))
                    for u in others)):
        return lead
    return None


def _choose(query, roots, files, content_paths, anchors, max_files, bases, max_total,
            headers, ided, near=None, content_texts=None, subject_passages=None,
            subject_tables=()):
    words = [w for w in keywords(query) if w not in _TASK_VERBS]
    evidence = {}
    weight = _weights(query, words, roots, files, content_paths, anchors, headers, ided,
                      evidence, near, content_texts, subject_passages, subject_tables)
    out = _empty(words, max_files, anchors, FROM_FOLDER if bases else FROM_SEARCH)
    if not weight:
        if bases:
            return explicit(query, bases, files, max_files, FROM_FOLDER, max_total)
        return out
    best = max(weight.values())
    known = set(files)
    passages = {}
    for index, path in enumerate(content_paths):
        if path in known and _readable(path) and (near is None or near[index]):
            passages[unit(path)] = passages.get(unit(path), 0) + 1
    by_unit, found, named, top, order, led, by_content = _units(weight, evidence, files, ided,
                                                                passages, near is not None)

    def leads(folder):
        # A best unit an identifier, its breadth or the passages (AJ11) chose leads: a
        # folder goes whole only with it and without a heavier unit of another matter
        # (X27).
        return not led or (_within(order[0][0], folder) and not any(
            _within(u[0], folder) and not _within(u[0], order[0][0])
            and by_unit[u] > by_unit[order[0]] for u in by_unit))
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
            and leads(folder) and len(inside) <= max_total):
        group = _group_of(folder, inside, weight)
        if group:
            return _files(out, group, max_files)
        # A folder of several matters is never taken whole by a search: its code
        # groups are weighed one by one below (W1).
        if _code_groups(folder, inside) is None:
            return _whole(out, folder, inside)
    ranked = sorted(strong, key=lambda p: (-weight[p], p))
    # Every file of one folder and nothing else (the request names the folder, or a
    # keyword of its name): that folder, whole (R-K3).
    common = _common_folder(ranked)
    whole = sorted(p for p in files if p.startswith(common + "/")) if common else []
    if (whole and set(whole) == set(ranked) and len(whole) <= max_total
            and _code_groups(common, whole) is None and leads(common)):
        return _whole(out, common, whole)
    # Beside the best unit, only one nearly as broad as it or nearly as heavy: not
    # one word of a request that the best unit fits in several (X22).
    need = max(MIN_BROAD, len(found.get(order[0], ())) - 1)
    # A heavier unit than the best one is narrower than it (_units): offered
    # unselected, not proposed beside it (X27).
    heavy = by_unit[order[0]] >= top

    def behind(u):
        # A best unit the passages chose (AJ11): a unit of no more words far behind
        # it in the passages is offered unselected.
        return (by_content
                and len(_named_by(found.get(u))) <= len(_named_by(found.get(order[0])))
                and CONTENT_TIMES * passages.get(u, 0) < passages.get(order[0], 0))
    kept = {u for u in order if (u in named or not named)
            and (u == order[0] or (not behind(u) and (
                (heavy and by_unit[u] >= UNIT_CLOSE * top)
                or (by_unit[u] >= UNIT_KEEP * top and len(found.get(u, ())) >= need))))}
    ranked = [p for p in ranked if unit(p) in kept]
    for each in (u for u in order if u in kept):
        siblings = sorted(p for p in files if unit(p) == each and _readable(p))
        if len(siblings) <= SIBLINGS_MAX:
            ranked += [p for p in siblings if p not in ranked]
    out = _files(out, ranked, max_files)
    # The units just below, and the narrow ones: shown on the card unselected, the
    # user adds them (W1, X22).
    doubtful = []
    shown = [u for u in order if UNIT_DOUBT * top <= by_unit[u] and u not in kept]
    if near is not None and by_content:
        # AK13: the nearest passage chose the best unit; a unit the content search
        # brought DOUBT_PASSAGES passages of or more (far ones) is still offered.
        raw = {}
        for path in content_paths:
            if path in known and _readable(path):
                raw[unit(path)] = raw.get(unit(path), 0) + 1
        shown += [u for u in sorted(raw, key=lambda u: (-raw[u], u[0], u[1] or ""))
                  if raw[u] >= DOUBT_PASSAGES and u not in kept and u not in shown]
    for each in shown:
        siblings = sorted(p for p in files if unit(p) == each and _readable(p))
        if len(doubtful) + len(siblings) > DOUBT_MAX:
            break
        doubtful += [p for p in siblings if p not in out["files"]]
    out["doubtful"] = sorted(doubtful)
    return out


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
    doubtful = proposal.get("doubtful") or []
    if doubtful:
        lines.append(text("doubtful", lang))
        lines += ["- %s" % path.rsplit("/", 1)[-1] for path in doubtful[:CARD_FILES]]
        if len(doubtful) > CARD_FILES:
            lines.append(text("more_files", lang) % (len(doubtful) - CARD_FILES))
        lines.append("")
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
            "doubtful", "left_out", "max_files", "total", "coverage", "keywords", "searched",
            "basis", "params", "recognition", "created", "expires")
    return dict({key: record.get(key) for key in keys}, ok=True)
