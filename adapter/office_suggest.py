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

The proposal is search only, inside the caller's scope and ACL (plan 8.2):
the previous task's work pack in the conversation, the files whose names share
the request's keywords, the source files of a content search. A keyword weighs
less the more folders of the scope it names something in. Most of the weight
in one folder, or a folder far ahead of every other one, makes the proposal
that folder; otherwise the files with
real weight are proposed, within the task's file limit, and the card says what
was left out. No document content is read for it.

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

QUESTION, TASK, UNCERTAIN = "question", "task", "uncertain"
KINDS = (QUESTION, TASK, UNCERTAIN)
# How the decision was made (logged and measured).
BY_NAMED, BY_MODEL, NO_CUE = "named_files", "model", "no_cue"
MODEL_OFF, MODEL_FAILED, FORCED = "model_off", "model_failed", "forced"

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


def propose(query, roots, files, content_paths=(), anchors=(), max_files=100):
    """The proposal from the search results, all of them already inside the
    caller's scope and visible to them: `files` every file of the scope,
    `content_paths` the content search's passages (one source path each, best
    first), `anchors` the folders and files the proposal starts from: the
    previous task's work pack and the files the request names.

    {items, folders, files, groups, left_out, keywords, searched}: `items` go
    into the task request as they are. A whole folder is taken with its
    subfolders, as the work pack takes it."""
    words = keywords(query)
    known = set(files)
    weight = {}

    def add(path, value):
        if path in known and value > 0:
            weight[path] = weight.get(path, 0.0) + value

    passages = {}
    for path in content_paths:
        passages[path] = passages.get(path, 0) + 1
        add(path, PASSAGE_WEIGHT / passages[path])
    names, under = {}, {}
    for path in files:
        name = path.rsplit("/", 1)[-1]
        stem = name.rsplit(".", 1)[0] if "." in name else name
        names[path] = _matched(words, _tokens(stem))
        folder = parent(path)
        if folder not in under:
            tokens = [t for f in _relative(folder, roots).split("/") for t in _tokens(f)]
            under[folder] = _matched(words, tokens)
    hits = {}
    for path, found in names.items():
        hits.setdefault(parent(path), set()).update(found | under[parent(path)])
    rare = _rarity(hits, set(under))
    for path, found in names.items():
        add(path, NAME_WEIGHT * sum(rare[w] for w in found)
            + FOLDER_WEIGHT * sum(rare[w] for w in under[parent(path)]))
    for item in anchors:
        base = item.rstrip("/")
        for path in files:
            if path == base or path.startswith(base + "/"):
                add(path, ANCHOR_WEIGHT)
    out = {"items": [], "folders": [], "files": [], "groups": [], "left_out": 0,
           "max_files": max_files, "keywords": words,
           "searched": {"names": bool(words), "content": True, "anchors": len(anchors)}}
    if not weight:
        return out
    total = sum(weight.values())
    by_folder = {}
    for path, value in weight.items():
        by_folder[parent(path)] = by_folder.get(parent(path), 0.0) + value
    folder, share = max(by_folder.items(), key=lambda kv: (kv[1], -len(kv[0]), kv[0]))
    inside = sorted(p for p in files if p.startswith(folder + "/"))
    held = sum(v for p, v in weight.items() if p.startswith(folder + "/"))
    outside = max([v for f, v in by_folder.items()
                   if f != folder and not f.startswith(folder + "/")] or [0.0])
    if ((share > FOLDER_SHARE * total or held >= FOLDER_LEAD * outside)
            and len(inside) <= max_files):
        out.update(items=[folder], folders=[folder], files=inside,
                   groups=[{"folder": folder, "whole": True, "files": inside}])
        return out
    best = max(weight.values())
    ranked = sorted((p for p, v in weight.items() if v >= KEEP_SHARE * best),
                    key=lambda p: (-weight[p], p))
    chosen = sorted(ranked[:max_files])
    groups = {}
    for path in chosen:
        groups.setdefault(parent(path), []).append(path)
    out.update(items=chosen, files=chosen, left_out=max(0, len(ranked) - max_files),
               groups=[{"folder": f, "whole": False, "files": groups[f]}
                       for f in sorted(groups)])
    return out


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
        lines += ["- %s" % path.rsplit("/", 1)[-1] for path in group["files"]]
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
            "left_out", "max_files", "keywords", "searched", "params", "recognition", "created",
            "expires")
    return dict({key: record.get(key) for key in keys}, ok=True)
