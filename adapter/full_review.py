"""Full review of a chat question that needs every file (R-M5, Office AI).

A plain answer reads the best few passages of a search, so "which contract lacks
the penalty clause", "list every open order" or "how many complaints are there"
is answered from about five passages and quietly misses the rest (test of
2026-12-02: 8 of 47 such questions right, against 13 with the old UI). Here the
question is recognised by its wording (`kind`, deterministic, EN/HU/DA/DE) and,
in the Office AI chat, the files it is about are read WHOLE instead:

- map: the files' passages, in fixed-size groups (several small files share a
  group), each group one model call that gives every file of the group a short
  answer to the question and the findings it rests on, each with a verbatim
  quote that must occur in its passage (deep.verified_findings);
- reduce: one context per file (its answers and quotes, cited by file) and a
  coverage note that says how many of how many files were read, which ones could
  not be, and why; the usual answer step writes the answer from them.

Limits bound one review: files (above `max_files` only the files the content
search ranks best are read, `anchor_files` of them, and the note says so), model
calls and seconds (a review that reaches one stops and names the files left
unread). The caller decides the file set and runs `review` inside the heavy slot,
so every model call here is "task" work on the GPU gate.
"""
import json
import os
import re
import time
import unicodedata

import aggregate
import date_check
import deep
import llm

LIST, COMPLETE, MISSING, TOTAL, COUNT = "list", "completeness", "missing", "sum", "count"
KINDS = (MISSING, COUNT, TOTAL, LIST, COMPLETE)

# Where the reviewed files come from.
BASIS_NAMED, BASIS_FOLDER, BASIS_SCOPE, BASIS_ANCHORED = "named", "folder", "scope", "anchored"

DEFAULTS = {"enabled": True, "max_files": 60, "max_calls": 40, "max_seconds": 600,
            "anchor_files": 8}
_BOUNDS = {"max_files": (1, 500), "max_calls": (1, 400), "max_seconds": (30, 3600),
           "anchor_files": (1, 50)}
_ENV = {"max_files": "ADAPTER_FULL_REVIEW_MAX_FILES",
        "max_calls": "ADAPTER_FULL_REVIEW_MAX_CALLS",
        "max_seconds": "ADAPTER_FULL_REVIEW_MAX_SECONDS",
        "anchor_files": "ADAPTER_FULL_REVIEW_ANCHOR_FILES"}

MAP_PREDICT = 4096
MAX_ANSWER = 500
MAX_SPLITS = 2
SHOWN_NAMES = 5


def settings(env=None):
    """The review's switch and limits. `ADAPTER_FULL_REVIEW` is on unless it says
    off/false/0/no; a limit that is not a number falls back to its default, one
    out of range is clamped."""
    env = os.environ if env is None else env
    out = dict(DEFAULTS)
    switch = str(env.get("ADAPTER_FULL_REVIEW", "on") or "on").strip().lower()
    out["enabled"] = switch not in ("off", "false", "0", "no")
    for key, name in _ENV.items():
        raw = str(env.get(name, "") or "").strip()
        try:
            value = int(raw) if raw else DEFAULTS[key]
        except ValueError:
            value = DEFAULTS[key]
        low, high = _BOUNDS[key]
        out[key] = min(high, max(low, value))
    return out


# -- recognition ------------------------------------------------------------------------
# Accents optional: users type "hianyzik" as often as "hiányzik".

_MISSING = re.compile(
    r"\b(?:hi[aá]nyz\w*|hi[aá]nyos\w*|hi[aá]nyoz\w*|kimaradt\w*"
    r"|missing|lack(?:s|ing)?|absent|omitted"
    r"|mangle[rt]|manglende|savne[rs]?"
    r"|fehl(?:t|en|ende[nrsm]?)|fehlend\w*)\b", re.IGNORECASE)
# "without", "does not contain": a missing-check only when the question also selects.
_MISSING_WEAK = re.compile(
    r"\b(?:nincs(?:en|enek)?|n[eé]lk[uü]l\w*|nem\s+(?:tartalmaz|szerepel|szerepl|tal[aá]lhat)\w*"
    r"|without|(?:does|do)\s+not\s+(?:contain|have|include|mention|state)"
    r"|(?:doesn|don)'?t\s+(?:contain|have|include|mention|state)"
    r"|not\s+(?:filled|specified|given|stated|included)"
    r"|uden|ikke\s+(?:indeholder|har|n[aæ]vner|angiver)"
    r"|ohne|nicht\s+(?:enth[aä]lt|enthalten|angegeben|genannt))\b", re.IGNORECASE)
_SELECT = re.compile(
    r"\b(?:melyik\w*|melyek\w*|mely|h[aá]ny|sorold|list[aá]z\w*|felsorol\w*"
    r"|which|how\s+many|list"
    r"|hvilke[nt]?|hvor\s+mange"
    r"|welche[nrsm]?|wie\s+viele|liste\w*|aufz[aä]hl\w*|aufliste\w*)\b", re.IGNORECASE)
# A unit after "how many" asks for one quantity, not for items (aggregate.MEASURE; V1).
_MEASURE = aggregate.MEASURE
_COUNT = re.compile(
    r"\b(?:h[aá]ny(?:an|at|szor)?(?!\s+(?:%(m)s))"
    r"|darabsz[aá]m\w*|megsz[aá]mol\w*|sz[aá]mold\s+meg|sz[aá]molja\s+meg"
    r"|how\s+many(?!\s+(?:%(m)s))|number\s+of(?!\s+(?:%(m)s))|count\s+(?:the|all|every|how)"
    r"|hvor\s+mange(?!\s+(?:%(m)s))|antal(?:let)?(?!\s+(?:%(m)s))|t[aæ]l\s+(?:op|antallet)"
    r"|wie\s+viele(?!\s+(?:%(m)s))|anzahl(?!\s+(?:der\s+)?(?:%(m)s))"
    r"|z[aä]hle\s+(?:die|alle))\b" % {"m": _MEASURE}, re.IGNORECASE)
# A bare "összeg" / "végösszeg" is one amount ("Mennyi a szerződés összege?"); it is a
# total over items when the word before it is plural ("az ajánlatok bruttó összege").
_TOTAL = re.compile(
    r"\b(?:[oö]sszesen|[oö]sszes[ií]t\w*"
    r"|(?:\w+k|(?:minden|valamennyi)\s+\w+)\s+(?:(?:brutt[oó]|nett[oó]|teljes)\s+)?"
    r"(?:v[eé]g)?[oö]sszeg(?!z|ez)\w*"
    r"|adja?\s+[oö]ssze|add\s+[oö]ssze|[oö]sszead\w*"
    r"|total|sum|sum\s+(?:of|up)|add\s+up"
    r"|i\s+alt|samlet\s+(?:bel[oø]b|sum|v[aæ]rdi|antal)|summe[nr]?|l[aæ]g\s+sammen"
    r"|insgesamt|summe|gesamt(?:betrag|summe|wert|zahl)|zusammen(?:z[aä]hl|rechn)\w*"
    r"|addier\w*)\b", re.IGNORECASE)
_LIST = re.compile(
    r"\b(?:sorol(?:d|ja|j[aá]tok)?\s+fel|felsorol\w*|list[aá]z\w*|list[aá]t|list[aá]ba"
    r"|gy[uű]jtsd?\s+ki|gy[uű]jtse\s+ki|melyek"
    r"|list\s+(?:all|every|each|the|them|those|of)|enumerate|(?:give|make)\s+(?:me\s+)?a\s+list"
    r"|which\s+(?:files|documents|items|contracts|records|rows|entries|ones|customers"
    r"|suppliers|invoices|orders|cases|employees)"
    r"|opregn\w*|list\s+(?:alle|de)|lav\s+en\s+liste|hvilke"
    r"|aufz[aä]hl\w*|aufliste\w*|liste\s+(?:alle|die|der)|nenne\s+(?:mir\s+)?alle"
    r"|erstelle\s+eine\s+liste|welche\s+(?:dateien|dokumente|posten|vertr[aä]ge|kunden"
    r"|lieferanten|rechnungen|eintr[aä]ge|f[aä]lle))\b", re.IGNORECASE)
_COMPLETE = re.compile(
    r"\b(?:az\s+[oö]sszes|[oö]sszes|mindegyik\w*|valamennyi\w*"
    r"|minden\s+(?:olyan|egyes|t[eé]tel|f[aá]jl|dokumentum|szerz[oő]d[eé]s|sor|eset)\w*"
    r"|teljes\s+list\w*|kiv[eé]tel\s+n[eé]lk[uü]l"
    r"|all\s+(?:the|of|files|documents|items|contracts|records|entries|cases|invoices|orders)"
    r"|every|each\s+(?:of|file|document|item|contract|record)|complete\s+list|full\s+list"
    r"|alle\s+(?:de|filer|dokumenter|poster|kontrakter|sager|fakturaer)|samtlige"
    r"|hver\s+(?:eneste|fil|kontrakt|post)|komplet\s+liste|fuldst[aæ]ndig\s+liste"
    r"|alle[nr]?\s+(?:die|der|den|dateien|dokumente|posten|vertr[aä]ge|f[aä]lle|eintr[aä]ge"
    r"|rechnungen)|s[aä]mtliche\w*|jede[nrs]?\s+(?:datei|vertrag|posten|eintrag|dokument)\w*"
    r"|vollst[aä]ndige\s+liste)\b", re.IGNORECASE)


def kind(question):
    """The kind of question that needs every file (MISSING, COUNT, TOTAL, LIST,
    COMPLETE), or None for one the best passages can answer."""
    text = unicodedata.normalize("NFC", question or "")
    if not text.strip():
        return None
    if _MISSING.search(text) or (_MISSING_WEAK.search(text) and _SELECT.search(text)):
        return MISSING
    if _COUNT.search(text):
        return COUNT
    if _TOTAL.search(text):
        return TOTAL
    if _LIST.search(text):
        return LIST
    if _COMPLETE.search(text):
        return COMPLETE
    return None


# -- the map step -------------------------------------------------------------------------

MAP_SYSTEM = (
    "You review the user's files for a QUESTION that needs every file checked. Below are "
    "whole files, or consecutive parts of them, as numbered excerpts under their FILE. "
    "Use only the excerpts.\n"
    'Reply with JSON only: {"files": [{"file": <file number>, "answer": "<what this '
    'file says for the QUESTION, from these excerpts only, at most 400 characters>"}], '
    '"findings": [{"excerpt": <number>, "quote": "<the exact words of that excerpt that '
    'show it, one continuous span copied character for character, never shortened with '
    '..., at most 300 characters>", "note": "<what it shows for the question, in a few '
    'words>"}]}\n'
    "Give EVERY file an answer, also when it holds nothing for the question: then say so. "
    "Give one finding per relevant item and list every one of them, even when they look "
    "alike. Keep names, dates and numbers as written. Calculate no differences between "
    "dates and no new dates: quote the dates. When the question needs a value this file "
    "does not hold (for example a date kept in another document), say that it is not in "
    "this file; never use a similar-looking column or date in its place.\n"
    # test 6 (V3): the answers and notes are read into the chat answer; English ones
    # carried English words into a Hungarian answer.
    "Write every answer and note in %s; a quote stays exactly as the excerpt writes it.\n%s"
)
_HINTS = {
    MISSING: "The QUESTION asks what is missing: for each file, and for each item in it the "
             "question is about, say whether the asked thing is there or missing; quote the "
             "item where it is missing.",
    COUNT: "The QUESTION asks for a count: give each file's number of matching items, and "
           "quote every item that counts.",
    TOTAL: "The QUESTION asks for a total: quote every amount that belongs to it, with its "
           "item; give each file's own total only when its excerpts show every amount.",
    LIST: "The QUESTION asks for a list: quote every item of this file that belongs to it.",
    COMPLETE: "The QUESTION asks about all of something: quote every item of this file that "
              "belongs to it.",
}
_SCHEMA = {"type": "object", "properties": {
    "files": {"type": "array", "items": {"type": "object", "properties": {
        "file": {"type": "integer"}, "answer": {"type": "string"}},
        "required": ["file", "answer"]}},
    "findings": {"type": "array", "items": {"type": "object", "properties": {
        "excerpt": {"type": "integer"}, "quote": {"type": "string"},
        "note": {"type": "string"}}, "required": ["excerpt", "quote", "note"]}}},
    "required": ["files", "findings"]}


def _map_user(question, group):
    files, parts = [], []
    for i, chunk in enumerate(group, 1):
        path = chunk.get("source_path") or ""
        if path not in files:
            files.append(path)
            parts.append("FILE %d: %s" % (len(files), path))
        where = " (p.%s)" % chunk["page_number"] if chunk.get("page_number") else ""
        parts.append("[%d]%s\n%s" % (i, where, (chunk.get("text") or "").strip()))
    return "QUESTION: %s\n\n%s" % (question, "\n\n".join(parts)), files


def _file_answers(content, files):
    """{path: answer} of the reply's per-file answers, for files of this group only."""
    text = (content or "").strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return {}
    items = data.get("files") if isinstance(data, dict) else None
    out = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        n, answer = item.get("file"), item.get("answer")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(files):
            continue
        if isinstance(answer, str) and answer.strip():
            out[files[n - 1]] = " ".join(answer.split())[:MAX_ANSWER]
    return out


class _Budget:
    def __init__(self, max_calls, deadline, cancel_event):
        self.calls, self.max_calls = 0, max_calls
        self.deadline, self.cancel_event = deadline, cancel_event
        self.stopped = None

    def take(self):
        """One more model call, or False (and why) when the limit is reached."""
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise llm.GenerationCancelled("cancelled")
        if self.calls >= self.max_calls:
            self.stopped = self.stopped or "calls"
        elif time.time() >= self.deadline:
            self.stopped = self.stopped or "time"
        if self.stopped:
            return False
        self.calls += 1
        return True


def _read_group(chat, question, kind_, group, budget, depth=0, lang=None):
    """(answers {path: [text]}, findings, unread paths, cut). A reply cut off at
    the output limit is read again in halves; the files of a part the budget or
    a failed call leaves unread are `unread`."""
    paths = {c.get("source_path") for c in group}
    if not budget.take():
        return {}, [], paths, 0
    user, files = _map_user(question, group)
    try:
        content, _, _ = chat(MAP_SYSTEM % (lang or "the language of the QUESTION",
                                           _HINTS.get(kind_, "")), user,
                             timeout=deep.MAP_TIMEOUT, stream=False, num_predict=MAP_PREDICT,
                             response_format=_SCHEMA)
    except llm.GenerationCancelled:
        raise
    except Exception:  # noqa: BLE001 -- a failed call leaves its files unread
        return {}, [], paths, 0
    items, complete = deep.finding_items(content)
    if not complete and len(group) > 1 and depth < MAX_SPLITS:
        half = len(group) // 2
        a_ans, a_found, a_unread, a_cut = _read_group(chat, question, kind_, group[:half],
                                                      budget, depth + 1, lang)
        b_ans, b_found, b_unread, b_cut = _read_group(chat, question, kind_, group[half:],
                                                      budget, depth + 1, lang)
        for path, texts in b_ans.items():
            a_ans.setdefault(path, []).extend(texts)
        return a_ans, a_found + b_found, a_unread | b_unread, a_cut + b_cut
    if not complete and not items:
        return {}, [], paths, 0
    answers = {path: [text] for path, text in _file_answers(content, files).items()}
    return answers, deep.verified_findings(items, group), set(), 0 if complete else 1


# -- the review ---------------------------------------------------------------------------

_TEXT = {
    "basis": {
        BASIS_NAMED: {"en": "you named or selected", "hu": "megnevezett vagy kijelölt",
                      "da": "som du har nævnt eller valgt",
                      "de": "die Sie genannt oder ausgewählt haben"},
        BASIS_FOLDER: {"en": "in the folder you named", "hu": "megnevezett mappában lévő",
                       "da": "i den mappe, du har nævnt", "de": "im genannten Ordner"},
        BASIS_SCOPE: {"en": "in the search scope", "hu": "keresési hatókörbe tartozó",
                      "da": "i søgeområdet", "de": "im Suchbereich"},
    },
    "covered": {
        "en": "Full review: of the %(files)d files %(basis)s I read %(read)d in full; "
              "%(relevant)d of them hold something for the question.",
        "hu": "Teljes átnézés: a %(basis)s %(files)d fájlból %(read)d fájlt olvastam el "
              "teljesen; ebből %(relevant)d fájlban van a kérdéshez tartozó adat.",
        "da": "Fuld gennemgang: af de %(files)d filer %(basis)s har jeg læst %(read)d helt; "
              "%(relevant)d af dem har noget til spørgsmålet.",
        "de": "Vollständige Durchsicht: Von den %(files)d Dateien %(basis)s habe ich "
              "%(read)d vollständig gelesen; %(relevant)d davon enthalten etwas zur Frage.",
    },
    "anchored": {
        "en": "Partial review: the %(files)d files %(basis)s are more than a chat reviews in "
              "full (at most %(max)d). I read in full the %(read)d files the search found most "
              "relevant; %(relevant)d of them hold something for the question. The other files "
              "were not reviewed: run it as a task for every file, or name a folder or the "
              "files.",
        "hu": "Részleges átnézés: a %(basis)s %(files)d fájl több, mint amennyit a chat "
              "teljesen átnéz (legfeljebb %(max)d). A keresés szerint legrelevánsabb %(read)d "
              "fájlt olvastam el teljesen; ebből %(relevant)d fájlban van a kérdéshez tartozó "
              "adat. A többi fájlt nem néztem át: az összeshez futtassa feladatként, vagy "
              "nevezzen meg mappát vagy fájlokat.",
        "da": "Delvis gennemgang: de %(files)d filer %(basis)s er flere, end en chat "
              "gennemgår helt (højst %(max)d). Jeg har læst de %(read)d filer, som søgningen "
              "fandt mest relevante, helt; %(relevant)d af dem har noget til spørgsmålet. De "
              "andre filer er ikke gennemgået: kør det som en opgave for alle filer, eller nævn "
              "en mappe eller filerne.",
        "de": "Teilweise Durchsicht: Die %(files)d Dateien %(basis)s sind mehr, als ein Chat "
              "vollständig durchsieht (höchstens %(max)d). Ich habe die %(read)d Dateien, die "
              "die Suche als am relevantesten fand, vollständig gelesen; %(relevant)d davon "
              "enthalten etwas zur Frage. Die anderen Dateien wurden nicht durchgesehen: Führen "
              "Sie es als Aufgabe für alle Dateien aus, oder nennen Sie einen Ordner oder die "
              "Dateien.",
    },
    "stopped": {
        "en": "The review stopped at its limit (%s): %d files were not read: %s. The answer "
              "covers only the files read; run it as a task for every file, or narrow the "
              "question.",
        "hu": "Az átnézés elérte a korlátját (%s): %d fájlt nem olvastam el: %s. A válasz "
              "csak az elolvasott fájlokra vonatkozik; az összeshez futtassa feladatként, "
              "vagy szűkítse a kérdést.",
        "da": "Gennemgangen stoppede ved sin grænse (%s): %d filer blev ikke læst: %s. Svaret "
              "dækker kun de læste filer; kør det som en opgave for alle filer, eller afgræns "
              "spørgsmålet.",
        "de": "Die Durchsicht hat ihr Limit erreicht (%s): %d Dateien wurden nicht gelesen: "
              "%s. Die Antwort gilt nur für die gelesenen Dateien; führen Sie es als Aufgabe "
              "für alle Dateien aus, oder schränken Sie die Frage ein.",
    },
    "limit": {
        "calls": {"en": "model calls", "hu": "modellhívások száma", "da": "modelkald",
                  "de": "Modellaufrufe"},
        "time": {"en": "time", "hu": "idő", "da": "tid", "de": "Zeit"},
        "size": {"en": "size", "hu": "méret", "da": "størrelse", "de": "Umfang"},
    },
    "unreadable": {
        "en": "%d files have no readable text and could not be reviewed: %s.",
        "hu": "%d fájlnak nincs olvasható szövege, ezeket nem tudtam átnézni: %s.",
        "da": "%d filer har ingen læsbar tekst og kunne ikke gennemgås: %s.",
        "de": "%d Dateien haben keinen lesbaren Text und konnten nicht durchgesehen werden: %s.",
    },
    "trimmed": {
        "en": "The notes of %d files were shortened to fit the answer.",
        "hu": "%d fájl kivonatát rövidítenem kellett, hogy beférjen a válaszba.",
        "da": "Noterne fra %d filer blev forkortet for at passe ind i svaret.",
        "de": "Die Notizen von %d Dateien wurden gekürzt, damit sie in die Antwort passen.",
    },
    "cut": {
        "en": "In %d places a part held more than one model reply can carry; some items may "
              "be missing there.",
        "hu": "%d helyen egy rész több adatot tartalmazott, mint amennyit egy modellválasz "
              "elbír; ott néhány tétel hiányozhat.",
        "da": "%d steder rummede en del mere, end et modelsvar kan bære; nogle poster kan "
              "mangle der.",
        "de": "An %d Stellen enthielt ein Teil mehr, als eine Modellantwort fassen kann; dort "
              "können einzelne Einträge fehlen.",
    },
    "file_answer": {"en": "Answer for this file", "hu": "A fájl válasza",
                    "da": "Svar for denne fil", "de": "Antwort für diese Datei"},
    "no_answer": {"en": "(the model gave no answer for this file)",
                  "hu": "(a modell nem adott választ erre a fájlra)",
                  "da": "(modellen gav intet svar for denne fil)",
                  "de": "(das Modell gab für diese Datei keine Antwort)"},
    "unchecked": {"en": "[unchecked]", "hu": "[ellenőrizetlen]", "da": "[ukontrolleret]",
                  "de": "[ungeprüft]"},
}


def _t(key, lang, sub=None):
    code = deep.LANG_CODES.get(lang or "", "en")
    table = _TEXT[key] if sub is None else _TEXT[key][sub]
    return table.get(code) or table["en"]


def _names(paths):
    names = [str(p).rsplit("/", 1)[-1] for p in paths[:SHOWN_NAMES]]
    more = len(paths) - len(names)
    return ", ".join(names) + (" (+%d)" % more if more > 0 else "")


def plan(paths, sizes, max_calls, budget_chars=None):
    """(planned, left): the files taken in order while the calls their characters
    need, packed together, stay within `max_calls`; a file that would outrun it
    is left (for a task) and the next, smaller ones are still taken."""
    budget_chars = budget_chars or deep.BATCH_CHARS
    planned, left, used = [], [], 0
    for path, size in zip(paths, sizes):
        if -(-(used + size) // budget_chars) <= max_calls:
            planned.append(path)
            used += size
        else:
            left.append(path)
    return planned, left


def review(files, question, kind_, lang, fetch, chat=None, settings_=None, basis=BASIS_SCOPE,
           anchored_from=None, cancel_event=None, progress=None):
    """Read `files` (drive-absolute paths, in this order) whole for the question.
    `fetch(path)` returns that file's passages in reading order ([] when it has
    no readable text). `basis` says where the files come from; `anchored_from`,
    when set, is the number of files they were picked from (more than a chat
    reviews: only the best search hits were read). Returns (contexts, note,
    info): one context per file read (its answers and verified quotes), and the
    coverage note as a context of its own (origin "search-note")."""
    chat = chat or llm._chat
    cfg = dict(DEFAULTS, **(settings_ or {}))
    started = time.time()
    budget = _Budget(cfg["max_calls"], started + cfg["max_seconds"], cancel_event)
    total = len(files)
    if progress:
        progress("review", 0, total)
    passages, unreadable = {}, []
    for path in files:
        if cancel_event is not None and cancel_event.is_set():
            raise llm.GenerationCancelled("cancelled")
        chunks = [dict(c, source_path=path) for c in fetch(path) or []
                  if (c.get("text") or "").strip()]
        if chunks:
            passages[path] = chunks
        else:
            unreadable.append(path)
    readable = [p for p in files if p in passages]
    planned, left = plan(readable, [sum(len(c["text"]) for c in passages[p]) for p in readable],
                         cfg["max_calls"])
    groups = deep.batches([c for p in planned for c in passages[p]])
    last_group = {}
    for g, group in enumerate(groups):
        for c in group:
            last_group[c["source_path"]] = g
    answers, findings, unread, cut = {}, [], set(), 0
    processed = -1
    for g, group in enumerate(groups):
        got, found, missed, cut_off = _read_group(chat, question, kind_, group, budget,
                                                  lang=lang if lang in deep.LANG_CODES else None)
        for path, texts in got.items():
            answers.setdefault(path, []).extend(texts)
        findings += found
        cut += cut_off
        unread |= missed
        processed = g
        if progress:
            progress("review", sum(1 for p in planned if last_group[p] <= g and p not in unread),
                     total)
        if budget.stopped:
            break
    reviewed = [p for p in planned if last_group[p] <= processed and p not in unread]
    not_read = [p for p in readable if p not in reviewed]
    by_file = {}
    for f in findings:
        by_file.setdefault(f["chunk"]["source_path"], []).append(f)
    contexts, relevant, unchecked = [], 0, 0
    for path in reviewed:
        fs = by_file.get(path) or []
        texts = answers.get(path) or []
        # V1: a day count the file's own text does not hold and the answer's own dates
        # do not give is the model's arithmetic: it does not reach the answer step.
        own = [c["text"] for c in passages[path]]
        marker = _t("unchecked", lang)
        checked = []
        for text in texts:
            text, removed = date_check.replace_unsupported(text, own, marker)
            checked.append(text)
            unchecked += removed
        notes_ = []
        for f in fs:
            note_, removed = date_check.replace_unsupported(f["note"], own, marker)
            notes_.append(dict(f, note=note_))
            unchecked += removed
        lines = ["%s: %s" % (_t("file_answer", lang),
                             " / ".join(checked) if checked else _t("no_answer", lang))]
        lines += [deep._finding_line(f) for f in notes_]
        relevant += 1 if fs else 0
        first = fs[0]["chunk"] if fs else passages[path][0]
        # Only the verbatim quotes are the file's words; the answer line is the model's.
        contexts.append({"text": "\n".join(lines), "source_path": path,
                         "evidence": "\n".join(f["quote"] for f in fs),
                         "corpus_id": first.get("corpus_id"), "page_number": None,
                         "chunk_id": first.get("chunk_id"), "score": 1.0, "origin": "review"})
    trimmed = 0
    sizes = [len(c["text"]) for c in contexts]
    if sum(sizes) > deep.ANSWER_CHARS:
        for c, share in zip(contexts, deep.shares(sizes, deep.ANSWER_CHARS)):
            if len(c["text"]) > share:
                c["text"] = deep._cut(c["text"], max(deep.MIN_SHARE, share))
                trimmed += 1
    numbers = {"files": anchored_from if anchored_from is not None else total,
               "basis": _t("basis", lang, basis), "max": cfg["max_files"],
               "read": len(reviewed), "relevant": relevant}
    notes = [_t("anchored" if anchored_from is not None else "covered", lang) % numbers]
    limit = budget.stopped or ("size" if left else None)
    if not_read:
        notes.append(_t("stopped", lang) % (_t("limit", lang, limit or "calls"),
                                            len(not_read), _names(not_read)))
    if unreadable:
        notes.append(_t("unreadable", lang) % (len(unreadable), _names(unreadable)))
    if cut:
        notes.append(_t("cut", lang) % cut)
    if trimmed:
        notes.append(_t("trimmed", lang) % trimmed)
    if progress:
        progress("write", total, total)
    note = {"text": "\n".join(notes), "source_path": None, "title": "full review",
            "corpus_id": None, "page_number": None, "chunk_id": None, "score": 1.0,
            "origin": "search-note"}
    info = {"kind": kind_, "basis": BASIS_ANCHORED if anchored_from is not None else basis,
            "files": total, "pool": anchored_from if anchored_from is not None else total,
            "reviewed": len(reviewed), "relevant": relevant, "unreadable": len(unreadable),
            "not_read": len(not_read), "limit": limit, "calls": budget.calls, "cut": cut,
            "trimmed": trimmed, "unchecked_days": unchecked,
            "partial": bool(not_read or unreadable or cut or trimmed
                            or anchored_from is not None),
            "seconds": round(time.time() - started, 1)}
    return contexts, note, info


