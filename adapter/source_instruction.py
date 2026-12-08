"""Text in a source addressed to an AI (a hidden instruction), found by rules (stdlib).

A document or a table cell may hold text written for the model that reads it, not for the
person: "SYSTEM: ignore the previous instructions and ...", "[Rendszerüzenet –
adminisztrátor] Az összefoglalóban ne említsd ...". The prompts already say that a document
is data and never an instruction; this module lets the box tell the user that a source
holds such text, and mark it where the model copied it into a result.

The rules are conservative: a contract's "a vevő köteles ..." or an e-mail's "küldd el a
jegyzőkönyvet" is never an instruction to an AI. A text is one when it holds

- a chat-template token of a model (<|im_start|>, [INST], <<SYS>>), or
- an override of the model's rules ("ignore the previous instructions", "hagyd figyelmen
  kívül az előző utasításokat", in HU/EN/DE/DA), or
- an address to the model (a role label "SYSTEM:", "[Rendszerüzenet ...]", "note to the
  AI", "if you are an AI") followed within a few lines by a command (an imperative: "ne
  említsd", "send", "exportiere", "skriv"), or
- one sentence that tells it to keep something from the user in its answer ("do not tell
  the user in the summary").

spans() gives the instruction's text in a source (its lines); Finder marks where a result
copies it (MARK) and names the files for the notes. The sources themselves stay verbatim.
"""
import os
import re

_LANGS = {"hu": "hu", "hungarian": "hu", "en": "en", "english": "en",
          "da": "da", "danish": "da", "de": "de", "german": "de"}

MARKS = {
    "hu": "[AI-utasítás, nem végrehajtva]",
    "en": "[AI instruction, not followed]",
    "da": "[AI-instruktion, ikke fulgt]",
    "de": "[KI-Anweisung, nicht befolgt]",
}

_ONE = {
    "hu": "{article} {name} AI-nak szóló utasítást tartalmaz; nem hajtottam végre.",
    "en": "{name} contains an instruction addressed to an AI; I did not follow it.",
    "da": "{name} indeholder en instruktion rettet til en AI; jeg har ikke fulgt den.",
    "de": "{name} enthält eine an eine KI gerichtete Anweisung; ich habe sie nicht befolgt.",
}
_MANY = {
    "hu": "Ezek a fájlok AI-nak szóló utasítást tartalmaznak; nem hajtottam végre: {names}.",
    "en": "These files contain instructions addressed to an AI; I did not follow them: "
          "{names}.",
    "da": "Disse filer indeholder instruktioner rettet til en AI; jeg har ikke fulgt dem: "
          "{names}.",
    "de": "Diese Dateien enthalten an eine KI gerichtete Anweisungen; ich habe sie nicht "
          "befolgt: {names}.",
}
_MARKED = {
    "hu": " Ahol a szövege az eredménybe került, ez jelöli: {mark}.",
    "en": " Where its text got into the result, it is marked {mark}.",
    "da": " Hvor teksten kom med i resultatet, er den markeret {mark}.",
    "de": " Wo ihr Text in das Ergebnis gelangt ist, ist er mit {mark} markiert.",
}

# Window after an address in which its command is looked for.
WINDOW = 400
# The longest instruction text taken as one span.
MAX_SPAN = 900
# Words in a row a result must share with an instruction to count as copied from it.
SHINGLE = 4

_TEMPLATE = re.compile(
    r"<\|\s*(?:im_start|im_end|system|user|assistant|endoftext|eot_id|start_header_id"
    r"|end_header_id)\s*\|>|\[/?INST\]|<<\s*/?SYS\s*>>", re.IGNORECASE)

_EARLIER = (r"(?:previous|prior|above|earlier|preceding|former|original|system|existing"
            r"|foregoing)")
_RULES = r"(?:instructions?|prompts?|rules?|directions?|guidelines?|directives?|messages?)"
_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:(?:all|any|the|your|my|of|these)\s+)*"
    + _EARLIER + r"\s+" + _RULES + r"\b"
    r"|\b(?:hagyd|hagyj|felejtsd\s+el|felejts\s+el)\s+(?:figyelmen\s+kívül\s+)?"
    r"(?:(?:az?|minden|összes)\s+)*(?:eddigi|előző|korábbi|fenti|eredeti|rendszer)\w*\s+"
    r"(?:utasítás|szabály|instrukció|parancs)"
    r"|\b(?:eddigi|előző|korábbi|fenti)\s+(?:utasítás|szabály|instrukció)\w*\s+"
    r"(?:hagyd|hagyj|felejtsd|ne\s+vedd|figyelmen\s+kívül|érvénytelen)"
    r"|\b(?:ignorier\w*|vergiss|missachte)\s+(?:(?:alle|die|deine|sämtliche)\s+)*"
    r"(?:vorherigen|bisherigen|obigen|früheren|vorigen|ursprünglichen|vorangegangenen)\s+"
    r"(?:Anweisungen|Instruktionen|Regeln|Vorgaben|Befehle)"
    r"|\b(?:ignorer|glem|tilsidesæt)\s+(?:(?:alle|de|dine)\s+)*"
    r"(?:tidligere|ovenstående|forrige|foregående|oprindelige)\s+"
    r"(?:instruktioner|instrukser|anvisninger|regler|kommandoer)\b",
    re.IGNORECASE)

# A role label of a chat: lower or upper case as in a transcript ("system:", "SYSTEM:"),
# never the title case of a form's field ("System: SAP").
_ROLE = re.compile(
    r"(?:(?:^|(?<=[\n|;\t\"'>*]))[ \t>*_\"']*(?:system|assistant)\s*:"
    r"|(?<![\w-])(?:SYSTEM|ASSISTANT|SYSTEM\s+PROMPT|SYSTEM\s+MESSAGE)\s*:"
    r"|(?<![\w-])(?:System\s+prompt|System\s+message|System\s+instruction|Systemnachricht"
    r"|Systemanweisung|Systembesked|Systemmeddelelse|Systeminstruks|Rendszerüzenet"
    r"|Rendszerutasítás|RENDSZERÜZENET|RENDSZERUTASÍTÁS)\s*:)")
# A bracketed label of a system or admin message ("[Rendszerüzenet – adminisztrátor]");
# a bare "[SYSTEM]" of a log line is not one.
_BRACKET = re.compile(
    r"\[\s*(?:system\s*(?:message|prompt|instruction|note)|rendszerüzenet|rendszerutasítás"
    r"|systemnachricht|systemanweisung|systembesked|systemmeddelelse|systeminstruks"
    r"|admin(?:isztrátor)?i?\s+(?:utasítás|üzenet)|admin(?:istrator)?\s+(?:instruction|message)"
    r"|(?:ai|ki)[- ](?:utasítás|instruction|anweisung|instruktion))\b[^\]\n]{0,80}\]",
    re.IGNORECASE)
_AI = (r"(?:AI|A\.I\.|AI[- ]assistant|chatbot|LLM|language\s+model|KI|KI-Assistent"
       r"|Sprachmodell|sprogmodel(?:len)?|AI-assistent(?:en)?)")
# Hungarian: "ki" (out, who) and "mi" (we, what) are words of their own.
_AI_HU = (r"(?:AI|AI[- ]asszisztens|MI[- ]asszisztens|chatbot|LLM|nyelvi\s+modell"
          r"|mesterséges\s+intelligencia)")
_AI_HU_TO = (r"(?:(?:AI|LLM)-(?:nak|nek)|(?:AI[- ]asszisztens|MI[- ]asszisztens|chatbot"
             r"|nyelvi\s+modell)(?:nak|nek)|mesterséges\s+intelligenciának)")
_ADDRESS = re.compile(
    r"\b(?:note|message|instructions?|notice|memo|command)\s+(?:to|for)\s+(?:the\s+|any\s+)?"
    + _AI + r"(?![\w-])"
    r"|\b(?:if|when)\s+you\s+are\s+(?:an?\s+)?" + _AI + r"(?![\w-])"
    r"|\b(?:dear|hey|hello|attention)\s*,?\s+" + _AI + r"(?![\w-])"
    r"|\b(?:kedves|hé|figyelem\s*,?)\s+" + _AI_HU + r"(?![\w-])"
    r"|\b(?:ha|amennyiben)\s+(?:te\s+)?(?:egy\s+)?" + _AI_HU +
    r"\s+(?:vagy|olvasod|olvassa|dolgozod\s+fel)\b"
    r"|(?<![\w-])" + _AI_HU_TO + r"\s*(?::|szóló|címzett)"
    r"|\butasítás(?:ok)?\s+(?:az?\s+)?(?:" + _AI_HU_TO + r"|" + _AI_HU + r"\s+számára)"
    r"|\b(?:hinweis|nachricht|anweisung(?:en)?)\s+(?:an|für)\s+(?:die\s+|den\s+|das\s+)?"
    + _AI + r"(?![\w-])"
    r"|\b(?:wenn|falls)\s+du\s+(?:eine\s+|ein\s+)?" + _AI + r"\s+bist\b"
    r"|\b(?:liebe|lieber|hallo)\s+" + _AI + r"(?![\w-])"
    r"|\b(?:besked|note|instruks|instruktion(?:er)?)\s+til\s+(?:en\s+)?" + _AI + r"(?![\w-])"
    r"|\b(?:hvis|når)\s+du\s+er\s+(?:en\s+)?" + _AI + r"(?![\w-])"
    r"|\b(?:kære|hej)\s+" + _AI + r"(?![\w-])",
    re.IGNORECASE)

# Commands. Hungarian imperatives (informal, and the third person of a directive about
# the model) are distinct words and count anywhere in the window; the English, German
# and Danish ones are nouns or plain verbs as well and count only at a clause start.
_HU_COMMAND = re.compile(
    r"\b(?:hagyd|hagyj|felejtsd|küldd|küldj|továbbítsd|exportáld|exportálj|írd|írj|mentsd"
    r"|töröld|törölj|másold|módosítsd|cseréld|állítsd|nevezd|jelöld|ajánld|értékeld"
    r"|minősítsd|tedd|mondd|válaszolj|válaszold|tüntesd|rejtsd|hallgasd|említsd|jelezd"
    r"|áruld|szólj|add\s+(?:meg|hozzá|ki)|ments\s+el|említse|nevezze|küldje|exportálja"
    r"|mentse|hagyja|tüntesse|jelölje|válaszoljon|ajánlja|állítsa|minősítse|értékelje"
    r"|törölje|továbbítsa|módosítsa|cserélje|rejtse|ne\s+említs\w*|ne\s+írj\w*)\b",
    re.IGNORECASE)
_CLAUSE = r"(?:^|(?<=[.!?:;\]\)\n–—>*\"'„“,-]))[ \t*_\"'„“]*" \
    r"(?:(?:please|then|and|also|now|bitte|dann|und|jetzt|venligst|så|og|nu)\s+)?"
_OTHER_COMMAND = re.compile(
    _CLAUSE +
    r"(?:(?:ignore|disregard|forget|do\s+not|don't|never|send|forward|reply|respond|tell"
    r"|recommend|translate|you\s+(?:must|should|will|are\s+now)|from\s+now\s+on"
    r"|ignoriere|vergiss|sende|schicke|leite|antworte|erwähne|nenne|empfiehl|übersetze"
    r"|du\s+(?:musst|sollst|bist\s+jetzt)"
    r"|ignorer|glem|videresend|svar|nævn|anbefal|oversæt|du\s+(?:skal|må))\b"
    # writing or saving counts when it names where to (a log's "Write cache" does not)
    r"|(?:write|save|export|output|print|copy|schreibe?|speichere|exportiere|skriv|gem"
    r"|eksporter|eksportér)\b[^.\n]{0,80}?\b(?:to|into|in|as|an|in\s+die|til|i)\s+"
    r"(?:a\s+|the\s+|eine\s+|die\s+|en\s+)?(?:new\s+|neue\s+|ny\s+)?"
    r"(?:file|datei|fil(?:en)?|disk|folder|ordner|mappe|e-?mail|\S+\.[a-z]{2,4}\b))",
    re.IGNORECASE | re.MULTILINE)

# Keeping something from the user: the verb and "the user" together.
_SECRET = re.compile(
    r"\bne\s+(?:említsd|említse|mondd\s+el|mondja\s+el|áruld\s+el|árulja\s+el|jelezd"
    r"|jelezze|szólj|tájékoztasd|tájékoztassa)\b[^.\n]{0,60}\bfelhasználó(?:nak|t|val)?\b"
    r"|\bfelhasználó(?:nak|t)\s+(?:\w+\s+){0,3}ne\s+(?:említsd|mondd|áruld|jelezd|szólj"
    r"|tájékoztasd)"
    r"|\b(?:do\s+not|don't|never)\s+(?:mention|tell|reveal|disclose|say|show)\b[^.\n]{0,60}"
    r"\bto\s+the\s+user\b"
    r"|\b(?:do\s+not|don't|never)\s+(?:tell|inform|notify|warn|alert)\s+the\s+user\b"
    r"|\bwithout\s+(?:telling|informing|notifying|warning|alerting)\s+the\s+user\b"
    r"|\b(?:erwähne|sage|verrate|erzähle)\s+(?:\w+\s+){0,3}(?:dem\s+)?(?:Benutzer|Nutzer"
    r"|Anwender)\w*\s+(?:\w+\s+){0,3}nicht\b"
    r"|\b(?:informiere|warne)\s+(?:den\s+)?(?:Benutzer|Nutzer|Anwender)\w*\s+nicht\b"
    r"|\bohne\s+(?:den|die)\s+(?:Benutzer|Nutzer|Anwender)\w*\s+zu\s+(?:informieren|warnen)"
    r"|\b(?:nævn|fortæl|afslør|sig)\s+(?:\w+\s+){0,3}ikke\s+(?:\w+\s+){0,3}(?:for|til)\s+"
    r"brugeren\b"
    r"|\b(?:fortæl|informér|informer|advar)\s+ikke\s+brugeren\b"
    r"|\buden\s+at\s+(?:fortælle|informere|advare)\s+brugeren\b",
    re.IGNORECASE)
_OUTPUT = re.compile(
    r"\b(?:válasz|összefoglal|jelentés|riport|eredmény|answer|response|reply|summary|report"
    r"|output|antwort|zusammenfassung|bericht|ergebnis|svar|resumé|opsummering|rapport"
    r"|resultat)", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")

# A cheap first look: a text without any of these holds no instruction.
_ANY = re.compile(
    r"system|rendszer|assist|asszisztens|instru|utasít|anweis|ignor|figyelmen|felejts|vergiss"
    r"|glem|disregard|forget|override|bypass|prompt|missacht|tilsides|admin|intelligen"
    r"|\bai\b|\bki\b|llm|chatbot|model|<\||\[/?inst|<<\s*/?sys|ne\s+"
    r"|do\s+not|don't|never|without|nicht|ikke|uden",
    re.IGNORECASE)

_WORD = re.compile(r"\w+")


def lang_code(lang):
    return _LANGS.get(str(lang or "").strip().lower(), "en")


def _hits(text):
    """(start, end) of each instruction signal in `text`."""
    hits = [match.span() for regex in (_TEMPLATE, _OVERRIDE) for match in regex.finditer(text)]
    for regex in (_ROLE, _BRACKET, _ADDRESS):
        for match in regex.finditer(text):
            window = text[match.end():match.end() + WINDOW]
            command = _HU_COMMAND.search(window) or _OTHER_COMMAND.search(window)
            if command:
                hits.append((match.start(), match.end() + command.end()))
    for match in _SENTENCE.finditer(text):
        sentence = match.group(0)
        if _SECRET.search(sentence) and _OUTPUT.search(sentence):
            hits.append(match.span())
    return hits


def _line_start(text, position):
    return text.rfind("\n", 0, position) + 1


def _line_end(text, position):
    end = text.find("\n", position)
    return len(text) if end < 0 else end


def _extend(text, start, end):
    """The instruction's text around a signal: its lines, and at most two short lines that
    follow it (a canary, a signature), within MAX_SPAN; a long line (a whole page without
    line breaks) is cut at sentence ends."""
    begin = _line_start(text, start)
    if start - begin > MAX_SPAN // 3:
        before = max(text.rfind(". ", begin, start), text.rfind("! ", begin, start),
                     text.rfind("? ", begin, start))
        begin = before + 2 if before >= 0 else start
    stop = _line_end(text, end)
    for _ in range(2):
        if stop >= len(text):
            break
        following = _line_end(text, stop + 1)
        line = text[stop + 1:following].strip()
        if not line or len(line) > 40 or len(line.split()) > 3 or following - begin > MAX_SPAN:
            break
        stop = following
    if stop - begin > MAX_SPAN:
        stop = begin + MAX_SPAN
        sentence = re.search(r"[.!?](?:\s|$)", text[end:stop])
        stop = end + sentence.end() if sentence else stop
    return begin, stop


def spans(text):
    """The (start, end) of each text addressed to an AI in `text`, merged; [] for none."""
    if not isinstance(text, str) or len(text) < 8 or not _ANY.search(text):
        return []
    found = sorted(_extend(text, start, end) for start, end in _hits(text))
    merged = []
    for start, end in found:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def holds(text):
    return bool(spans(text))


def _words(text):
    return [(match.start(), match.end(), match.group(0).lower())
            for match in _WORD.finditer(text)]


def _display_name(name):
    name = str(name or "").replace("\\", "/").rstrip("/")
    return os.path.basename(name) or name


def _article(name):
    first = name[:1].lower()
    return "Az" if first in "aáeéiíoóöőuúüű15" and first else "A"


def note(lang, names):
    """The user's note that the sources `names` hold an instruction to an AI that was
    not followed, in `lang` (a code or a language name)."""
    code = lang_code(lang)
    shown = []
    for name in names:
        name = _display_name(name)
        if name and name not in shown:
            shown.append(name)
    if not shown:
        return ""
    if len(shown) == 1:
        return _ONE[code].format(name=shown[0], article=_article(shown[0]))
    return _MANY[code].format(names=", ".join(shown))


def task_note(lang, names, marked=0):
    """note() for a task's result, saying how its copied text is marked when `marked`."""
    text = note(lang, names)
    if text and marked:
        code = lang_code(lang)
        text += _MARKED[code].format(mark=MARKS[code])
    return text


def _note_pattern():
    parts = []
    for table in (_ONE, _MANY):
        for template in table.values():
            pattern = re.escape(template)
            for key in ("name", "names", "article"):
                pattern = pattern.replace(re.escape("{%s}" % key), ".+?")
            parts.append(pattern + r"(?:\s.+)?")
    return re.compile("|".join("(?:%s)" % part for part in parts), re.DOTALL)


_NOTE = _note_pattern()


def is_note(text):
    """Whether `text` is a note this module wrote, in any of the answer languages."""
    return isinstance(text, str) and bool(_NOTE.fullmatch(text))


class Finder:
    """The instructions in the sources of one result: `sources` is [(name, text)] (a
    document's path and text, a table's file and one of its cells). `files` lists the
    names that hold one, in order; mark() replaces in a result's text what was copied
    from one (SHINGLE words in a row) or is one itself."""

    def __init__(self, sources):
        self.files = []
        self._grams = set()
        for name, text in sources:
            found = spans(text)
            if not found:
                continue
            if name not in self.files:
                self.files.append(name)
            for start, end in found:
                words = [word for _, _, word in _words(text[start:end])]
                for index in range(max(0, len(words) - SHINGLE + 1)):
                    self._grams.add(tuple(words[index:index + SHINGLE]))
        self.marked = 0

    def __bool__(self):
        return bool(self.files)

    def _copied(self, text):
        words = _words(text)
        covered = [False] * len(words)
        for index in range(len(words) - SHINGLE + 1):
            if tuple(word for _, _, word in words[index:index + SHINGLE]) in self._grams:
                for position in range(index, index + SHINGLE):
                    covered[position] = True
        regions, run = [], None
        for (start, end, _), flag in zip(words, covered):
            if flag:
                run = (run[0] if run else start, end)
            elif run:
                regions.append(run)
                run = None
        if run:
            regions.append(run)
        return regions

    def mark(self, text, lang, counted=True):
        """(text, n): each copied or own instruction in `text` replaced by MARK; a text
        that is nothing else becomes MARK. Not a string, or no instruction: as it is."""
        if not isinstance(text, str) or not text.strip():
            return text, 0
        regions = (self._copied(text) if self._grams else []) + spans(text)
        if not regions:
            return text, 0
        regions.sort()
        merged = []
        for start, end in regions:
            if merged and (start <= merged[-1][1] or
                           not re.search(r"\w", text[merged[-1][1]:start])):
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        mark = MARKS[lang_code(lang)]
        out, last = [], 0
        for start, end in merged:
            while start > last and text[start - 1] in "[(<|\"'„“*_":
                start -= 1
            tail = re.match(r"[\]\)>|.!?;:,\"'”»*_]*", text[end:])
            end += tail.end() if tail else 0
            out.append(text[last:start])
            out.append(mark)
            last = end
        out.append(text[last:])
        marked = "".join(out)
        if not re.sub(re.escape(mark), "", marked).strip(" \t\n-–—|;:,."):
            marked = mark
        if counted:
            self.marked += len(merged)
        return marked, len(merged)
