"""Confidence scoring for AIBox answers (function specification v2).

The spec mandates a 0-100% confidence on every generated output, split into:

  CR — Retrieval confidence (max 50):
        vector similarity 25 | source diversity 15 | temporal relevance 10
  CG — Generative confidence (max 50):
        strict context adherence 25 | citation density 15 | token probability 10

Deviation (flagged to ViVeSec): Ollama does not expose token logprobs, so the
token-probability component (10 pts) is APPROXIMATED with a deterministic
substantive-token overlap heuristic (fraction of the answer's substantive
tokens — words >= 4 chars and digit groups — that appear in the retrieved
context): >=0.90 -> 10 | 0.75-0.89 -> 5 | <0.75 -> 0.
The adherence component uses the fail-honest number-grounding proxy: every
digit-group in the answer must appear in the retrieved context (or the
question); a violation is treated as detected hallucination.

Spec system rule implemented here: adherence = 0  =>  the caller must suppress
the answer and emit the standard defensive response (`suppress` flag +
STANDARD_REFUSAL, shown without the spec's "System message:" label); a
calculation the box cannot fully check scores 10 and is marked instead
(`unchecked_figures()`, `calculation_note()`; test 8, X1); every displayed answer carries the mandatory
"Adatkontroll & Audit Info" footer (Score / Sources / Audit ID) built by
footer(), and each band carries the spec user message (band message + the
amber "degraded metric" warning flag).

Bands: >=85 green | 60-84 amber | <60 red. An answer with fields left as '?'
(the task template's "CONTEXT does not say") is at most amber, flagged as
`unfilled_fields`.

Pure stdlib, no I/O — unit-testable.
"""
import hashlib
import os
import re
import time

import aggregate
import arith_check
import date_check

GREEN = "green"
AMBER = "amber"
RED = "red"

# The spec's standard defensive response (suppressed/blocked answers). X1 (test 8): shown
# to the user as is, without the spec's "System message:" label (it read as an internal
# message).
STANDARD_REFUSAL_HU = (
    "A megadott vállalati dokumentumok alapján a kérdés nem "
    "válaszolható meg megnyugtató pontossággal."
)
STANDARD_REFUSAL_EN = (
    "Based on the corporate documents, the question cannot be "
    "answered with sufficient accuracy."
)
STANDARD_REFUSAL_DA = (
    "Ud fra virksomhedens dokumenter kan spørgsmålet ikke "
    "besvares med tilstrækkelig nøjagtighed."
)
STANDARD_REFUSAL_DE = (
    "Auf Basis der Unternehmensdokumente kann die Frage nicht "
    "mit ausreichender Genauigkeit beantwortet werden."
)

# Band user messages (spec: final score classification & system actions).
BAND_MESSAGES = {
    GREEN: {"hu": "Biztos válasz a vállalati dokumentáció alapján.",
            "en": "Confident answer based on corporate documentation.",
            "da": "Sikkert svar baseret på virksomhedens dokumentation.",
            "de": "Sichere Antwort auf Basis der Unternehmensdokumentation."},
    AMBER: {"hu": "Részben alátámasztott válasz. Kérjük, ellenőrizze a "
                  "forrásokat.",
            "en": "Partially supported answer. Please verify sources.",
            "da": "Delvist understøttet svar. Kontrollér venligst kilderne.",
            "de": "Teilweise belegte Antwort. Bitte prüfen Sie die Quellen."},
    RED: {"hu": "Alacsony megbízhatóságú válasz.",
          "en": "Low-confidence answer.",
          "da": "Svar med lav pålidelighed.",
          "de": "Antwort mit geringer Zuverlässigkeit."},
}


def _lang_key(lang):
    """Normalise a language label to hu/en/da/de; Hungarian is the spec
    default when no language was requested or detected."""
    l = (lang or "").lower()
    if l in ("", "hu", "hungarian"):
        return "hu"
    if l in ("da", "danish", "dansk"):
        return "da"
    if l in ("de", "german", "deutsch"):
        return "de"
    return "en"

_NUM_RE = re.compile(r"\d[\d  ,.:/-]*\d|\d")
# Separators of a list inside one digit run: "2026-10-12, 2026-10-20", "PO-2618: 29",
# "300 / 2026-10-12", columns apart by several spaces. A comma or colon followed by a
# space is never a thousands or decimal mark, so each side is a figure of its own.
_NUM_SPLIT_RE = re.compile(r"\s*[,:/]\s+|\s+[,:/]\s*|\s{2,}")
# One figure with a comma in it: thousands ("1,234,567.5"), a decimal comma with
# space or dot thousands ("4 850,50", "1.234,5", "12,5"). Any other comma inside a
# digit run separates fields of a CSV row ("TAN-FM-19044,2025-11-20,2026-11-20"):
# taken together, every few digits of the row would pass as a sourced figure (Q10:
# a computed "683 nap" was let through).
_ONE_FIGURE_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:[ .\u00a0\u202f]\d{3})*,\d+|\d+,\d+")
_CIT_RE = re.compile(r"\[#\d+\]")
# Structural numbering APPARATUS instructed by the task templates (numbered
# sections, "Slide N:" outlines). These are format, not facts — they must not
# trip the number-grounding proxy (same principle as citation markers).
_ENUM_RE = re.compile(r"(?m)^[\s>#*+-]*\d+[.):]\s")
# The number of a markdown heading, sub-levels included ("### 6.2. Határidő").
_HEADING_NUM_RE = re.compile(r"(?m)^[ \t]*#{1,6}[ \t]*\d+(?:\.\d+)*\.?(?=\s)")
_SLIDE_RE = re.compile(r"(?i)\bslide\s+\d+\s*[:.]")
_WORD_RE = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
# A field the task template filled with '?' (CONTEXT does not say): "Date: ?",
# "| ? |", "Owner | ?".
_UNFILLED_RE = re.compile(r"(?m)(?:[:|]|^)[ \t*_]*\?[ \t*_]*(?:\[#\d+\][ \t]*)*(?=[|;,]|$)")
# AK12 (test 21): the identifier of a legal act, an article or a standard names a text, it
# is no quantity: "(EU) 2022/2555", "2022/2555 irányelv", "2023. évi XXIII. törvény",
# "21. cikk", "(2) bekezdés", "d) pont", "Article 23(4)", "§ 12", "ISO/IEC 27001:2022",
# "A.8.13".
_LEGAL_ACT = r"(?:EU|EK|EGK|EC|EEC|EUR?ATOM)"
_LEGAL_RE = re.compile(
    r"\(%(a)s\)\s*(?:No\.?\s*|Nr\.?\s*|sz\.\s*)?\d{2,4}/\d{1,4}(?:/%(a)s)?"
    r"|\b%(a)s\s+(?:No\.?\s*|Nr\.?\s*)?(?:19|20)\d{2}/\d{1,4}\b"
    r"|\b\d{2,4}/\d{1,4}/%(a)s\b"
    r"|\b(?:19|20)\d{2}/\d{1,4}(?=\s*(?:-?\w{0,4}\s+)?(?:ir[aá]nyelv|rendelet|directive|regulation"
    r"|richtlinie|verordnung|direktiv|forordning)\w*)"
    r"|\b(?:19|20)\d{2}\.\s*[eé]vi\s+[IVXLCDM]+\.?(?=\s*(?:t[oö]rv[eé]ny|tv\.))"
    r"|\b\d{1,4}/(?:19|20)\d{2}\.?\s*\([IVXLC]+\.\s*\d{1,2}\.\)"
    r"|\b\d{1,3}\.\s*(?:cikk|[§]|bekezd[eé]s|pont|alpont|szakasz|fejezet|mell[eé]klet)\w*"
    r"|\(\d{1,3}\)\s*(?:bekezd[eé]s|pont|alpont)\w*"
    r"|\b(?:Article|Articles|Art\.|Artikel|artikel|Section|Sec\.|Annex|Anhang|bilag)"
    r"\s*\d{1,3}(?:\s*\(\d{1,3}\))*(?:\s*\([a-z]\))?"
    r"|[§]{1,2}\s*\d{1,3}(?:\s*\(\d{1,3}\))*"
    r"|\bISO(?:/IEC)?\s*\d{4,5}(?:-\d{1,2})?(?::(?:19|20)\d{2})?"
    r"|\bA\.\d{1,2}(?:\.\d{1,2})+" % {"a": _LEGAL_ACT})
# "24/72 órás": two figures; a longer group ("2022/2555", "12/2026") stays one run.
_SHORT_PAIR_RE = re.compile(r"\d{1,3}/\d{1,3}")


def _numbers(text):
    """Digit-groups normalized to bare digit strings ('4,2' -> '42')."""
    out = set()
    text = text or ""
    for m in _NUM_RE.finditer(text):
        run = m.group(0)
        if m.start() and text[m.start() - 1].isalpha():
            # AK12: "NIS2 23. cikk": the digits of a code ("NIS2", "Q3") end at the first
            # space, else "2 23" read as 223
            runs = re.split(r"[\s\u00a0\u202f]", run, maxsplit=1)
        else:
            runs = [run]
        for part_run in runs:
            for piece in _NUM_SPLIT_RE.split(part_run):
                if _SHORT_PAIR_RE.fullmatch(piece.strip()):
                    fields = piece.split("/")
                elif "," not in piece or _ONE_FIGURE_RE.fullmatch(piece.strip()):
                    fields = [piece]
                else:
                    fields = piece.split(",")
                for part in fields:
                    digits = re.sub(r"\D", "", part)
                    if digits:
                        out.add(digits)
    return out


# A day the sources write with the month's name ("december 5-ig", "5. Dezember", "Jan. 15"),
# in the four answer languages: the same day as an ISO date in the answer ("2026-12-05") is
# the source's date reformatted, when the year is in the sources too.
_MONTH_NAMES = {
    1: ("január", "jan", "january", "januar", "jänner"),
    2: ("február", "febr", "feb", "february", "februar"),
    3: ("március", "márc", "mar", "march", "marts", "märz", "marz"),
    4: ("április", "ápr", "apr", "april"),
    5: ("május", "máj", "may", "maj", "mai"),
    6: ("június", "jún", "jun", "june", "juni"),
    7: ("július", "júl", "jul", "july", "juli"),
    8: ("augusztus", "aug", "august"),
    9: ("szeptember", "szept", "sept", "sep", "september"),
    10: ("október", "okt", "oct", "october", "oktober"),
    11: ("november", "nov"),
    12: ("december", "dec", "dezember"),
}
_MONTH_OF = {name: month for month, names in _MONTH_NAMES.items() for name in names}
_MONTH_RE = "|".join(sorted(map(re.escape, _MONTH_OF), key=len, reverse=True))
_WRITTEN_DAY = re.compile(r"(?<!\w)(?:(?P<m1>%s)\.?\s*(?P<d1>\d{1,2})(?!\d)"
                          r"|(?P<d2>\d{1,2})\.?\s*(?P<m2>%s))(?![^\W\d_])"
                          % (_MONTH_RE, _MONTH_RE), re.IGNORECASE)


def _written_days(texts):
    """{(month, day)} the texts write with the month's name."""
    days = set()
    for text in texts:
        for m in _WRITTEN_DAY.finditer(text or ""):
            month = _MONTH_OF[(m.group("m1") or m.group("m2")).lower()]
            day = int(m.group("d1") or m.group("d2"))
            if 1 <= day <= 31:
                days.add((month, day))
    return days


def _iso_written(digits, written, have):
    """Whether `digits` is a date (YYYYMMDD) whose day the sources write with the month's
    name and whose year they hold."""
    if len(digits) != 8 or not written:
        return False
    year, month, day = digits[:4], int(digits[4:6]), int(digits[6:])
    if not ("1900" < year < "2100") or (month, day) not in written:
        return False
    return any(h == year or (len(h) == 8 and h.startswith(year)) for h in have)


# AL12 (test 22): a German or Danish answer writes the day first with dots ("20.01.2027",
# "18.11."), the sources "2027-01-20" or "18 November 2026": the same day reformatted.
_DMY = re.compile(r"(?<![\d.,])(\d{1,2})\.[ \u00a0]?(\d{1,2})\.(?:[ \u00a0]?(\d{4}))?(?![\d,])"
                  r"(?!\.\d)")
_YMD = re.compile(r"(?<!\d)(\d{4})(?:-|\.[ \u00a0]?)(\d{1,2})(?:-|\.[ \u00a0]?)(\d{1,2})(?!\d)")


def _dmy_reformatted(answer, sources, written, have):
    """{digits} of the day-first dates of `answer` whose day the sources write: as a
    year-first date ("2027-01-20", "2027. 01. 20."), or with the month's name and the
    year among the sources' figures. A date without its year counts only as the start of a
    range that ends in one."""
    days = set()
    for text in sources:
        for m in _YMD.finditer(text or ""):
            days.add((m.group(1), int(m.group(2)), int(m.group(3))))
    out = set()
    for m in _DMY.finditer(answer or ""):
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue
        if year:
            ok = (year, month, day) in days or (
                (month, day) in written
                and any(h == year or (len(h) == 8 and h.startswith(year)) for h in have))
        else:
            # only the start of a range ("18.11.–25.11.2026"): "7.1." is a clause too
            rest = (answer or "")[m.end():]
            ok = bool(re.match(r"[ \u00a0]?[-\u2010-\u2015][ \u00a0]?\d{1,2}\.[ \u00a0]?"
                               r"\d{1,2}\.[ \u00a0]?\d{4}", rest)) and (
                (month, day) in written or any(d[1:] == (month, day) for d in days))
        if ok:
            out.add(re.sub(r"\D", "", m.group(0)))
    return out


# AK12 (test 21): a number of hours or days a source writes in words, right before its unit
# ("huszonnégy órán belül", "seventy-two hours", "dreißig Tage").
_WORDED_COUNT = re.compile(
    r"([^\W\d_]+(?:-[^\W\d_]+)?)[ \t\u00a0]+(?:napt[aá]ri[ \t]+|calendar[ \t]+|kalender)?"
    r"(?=(?:[oó]r[aá]|hours?|stunden?|timer|nap|days?|tage?|dage?|dag)(?:[^\W\d_]{0,6})"
    r"(?![^\W\d_]))", re.IGNORECASE)


# AL3 (test 22, pack v3 K08, K19): the source writes a figure in a form the answer writes
# otherwise, and a short answer with one such figure was withheld whole:
# - a range with a dash ("25–30", "18 – 22%"): the answer's "25-30" is one digit run;
# - thousands apart by a no-break space ("1 500", digits of their own for _NUM_RE);
# - a magnitude word or mark ("480 ezer Ft", "1,2 M Ft", "2,4 millió", "EUR 3 Mio."): the
#   answer's "480 000 Ft", "1 200 000 Ft", "3,000,000".
# Only the source side gains these forms: a figure the answer writes still has to be one of
# the sources'.
_DASH_RANGE = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)[ \t\u00a0\u202f]*[\u2012\u2013\u2014\u2212]"
                         r"[ \t\u00a0\u202f]*(\d+(?:[.,]\d+)?)(?![\d])")
_SPACED_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[\u00a0\u202f]\d{3})+(?![\d])")
_MAGNITUDE = {
    "ezer": 3, "e": 3, "eft": 3, "thousand": 3, "thousands": 3, "k": 3, "tsd": 3,
    "tausend": 3, "tusind": 3,
    "millió": 6, "millio": 6, "milliós": 6, "m": 6, "mio": 6, "mill": 6, "million": 6,
    "millions": 6, "millionen": 6, "mn": 6, "mft": 6,
    "milliárd": 9, "milliard": 9, "mrd": 9, "billion": 9, "billions": 9, "bn": 9,
    "milliarden": 9, "mia": 9,
}
# "M", "k", "e" alone are a magnitude only beside a currency ("1,2 M Ft", "€ 3 M"): "5 m" is
# a length, "3e" a code.
_BARE_MARKS = frozenset(("m", "k", "e"))
_CURRENCY = r"(?:ft|huf|eur|euro?|usd|\$|€|£|chf|dkk|kr)"
_MAGNITUDE_RE = re.compile(
    r"(?<![\d.,])(?P<cur>%s\.?[ \t\u00a0\u202f]*)?(?P<num>\d{1,3}(?:[.,]\d{1,3})?)[ \t\u00a0\u202f]*"
    r"(?P<word>[^\W\d_]+)\.?(?P<after>[ \t\u00a0\u202f]*%s(?![^\W\d_]))?"
    % (_CURRENCY, _CURRENCY), re.IGNORECASE)


def _source_forms(text):
    """AL3: the digit forms of a source's figures as an answer writes them otherwise (see
    _DASH_RANGE above)."""
    out = set()
    text = text or ""
    for m in _DASH_RANGE.finditer(text):
        out.add(re.sub(r"\D", "", m.group(1)) + re.sub(r"\D", "", m.group(2)))
    for m in _SPACED_THOUSANDS.finditer(text):
        out.add(re.sub(r"\D", "", m.group(0)))
    for m in _MAGNITUDE_RE.finditer(text):
        word = m.group("word").lower()
        power = _MAGNITUDE.get(word)
        if power is None or (word in _BARE_MARKS and not (m.group("cur") or m.group("after"))):
            continue
        whole, _, part = m.group("num").replace(",", ".").partition(".")
        if len(part) > power:
            continue
        out.add(str(int(whole + part.ljust(power, "0"))))
    return out


def _worded_counts(texts):
    """{value} of the hour and day counts the texts write as number words."""
    out = set()
    for text in texts:
        for m in _WORDED_COUNT.finditer(text or ""):
            value = arith_check.word_value(m.group(1))
            if value is not None:
                out.add(value)
    return out


# Vector-similarity bands, expressed in cosine SIMILARITY (our contexts carry
# similarity; the spec is written in cosine DISTANCE: <=0.15 -> 25 | <=0.25 ->
# 15 | else 0, i.e. it assumes a good hit scores 0.85+).
#
# That assumption does not hold for the embedding model actually deployed.
# Measured with bge-m3 on the demo corpus (52 questions whose answer is known
# to be in the corpus, demo-corpus/score_probe.py): top-1 similarity ranges
# 0.49-0.72, median 0.61. A 0.85 threshold is unreachable, so the raw spec
# bands award 0/25 to EVERY answer and cap the total at 75 -- no answer can
# ever be green, however well grounded it is.
#
# The bands below keep the spec's shape (three steps, same maximum) but are
# calibrated to the model in use. Override per deployment if the embedding
# model changes.
SIM_HIGH = float(os.environ.get("ADAPTER_CONF_SIM_HIGH", "0.65") or 0.65)
SIM_MID = float(os.environ.get("ADAPTER_CONF_SIM_MID", "0.55") or 0.55)
SIM_LOW = float(os.environ.get("ADAPTER_CONF_SIM_LOW", "0.45") or 0.45)

# A synthesis answer (weekly report, memo) quotes dozens of figures, and one
# reformatted date used to zero the component and suppress the whole answer.
# Below MIN_NUMBERS the old all-or-nothing rule still applies: a short answer
# whose only figure is fabricated IS a hallucination.
ADHERENCE_MINOR_RATIO = float(
    os.environ.get("ADAPTER_CONF_ADHERENCE_MINOR", "0.2") or 0.2)
ADHERENCE_MIN_NUMBERS = int(
    os.environ.get("ADAPTER_CONF_ADHERENCE_MIN_NUMBERS", "6") or 6)
# The days of a month: "31 napos" beside the month's 44 640 minutes (744 hours).
_PERIOD_DAYS = (28, 29, 30, 31)


def _cosine_points(contexts):
    """Vector similarity of the best hit, max 25. See SIM_* above for why the
    thresholds are model-calibrated rather than taken literally from the spec."""
    best = 0.0
    for c in contexts:
        try:
            best = max(best, float(c.get("score") or 0.0))
        except (TypeError, ValueError):
            continue
    if best >= SIM_HIGH:
        return 25
    if best >= SIM_MID:
        return 15
    if best >= SIM_LOW:
        return 8
    return 0


def _diversity_points(contexts):
    """Source diversity, max 15: 1-2 highly matching files -> 15; 3+ files
    (context-mixing risk) -> 10; nothing/fallback -> 5."""
    files = {c.get("source_path") for c in contexts if c.get("source_path")}
    if not files:
        return 5
    return 15 if len(files) <= 2 else 10


def _temporal(contexts, now=None):
    """Temporal relevance: (points, max). Updated <180 days -> 10; older -> 5.
    When no context carries an mtime the component is EXCLUDED (max=0) so
    engines that do not report mtime are not unfairly zeroed."""
    now = now if now is not None else time.time()
    mtimes = []
    for c in contexts:
        meta = c.get("metadata") or {}
        mt = meta.get("mtime")
        if mt:
            try:
                mtimes.append(float(mt))
            except (TypeError, ValueError):
                continue
    if not mtimes:
        return 0, 0
    freshest = max(mtimes)
    return (10 if (now - freshest) <= 180 * 86400 else 5), 10


def _history_texts(history):
    """Prior ASSISTANT answers only: they were grounded and gated when they
    were produced, so their facts are legitimately reusable. User turns are
    not a fact source (the user can type any number)."""
    out = []
    for turn in (history or []):
        if turn.get("role") == "assistant" and turn.get("content"):
            out.append(turn["content"])
    return out


def _adherence(answer, contexts, question, history=None):
    """(points, every unverified figure): see _grounding()."""
    points, bad, unchecked, _ = _grounding(answer, contexts, question, history=history)
    return points, sorted(set(bad) | set(unchecked))


def _grounding(answer, contexts, question, history=None):
    """Strict context adherence, max 25 — fail-honest number-grounding proxy:
    every number in the answer must appear in the context (or the question,
    or a prior grounded answer of this conversation). No numbers -> full
    points (there is nothing to fabricate that we can verify mechanically).
    Citation markers and structural numbering (list enumeration, "Slide N:")
    are format apparatus instructed by us, not facts — masked before the
    check.

    Graded, not all-or-nothing: a synthesis answer (weekly report, memo) cites
    dozens of figures, and one reformatted date used to zero the component and
    suppress the whole answer. From ADHERENCE_MIN_NUMBERS figures upwards, up
    to ADHERENCE_MINOR_RATIO of them may stay unmatched for reduced points;
    shorter answers, and a larger share, still count as fabrication and the
    caller replaces the answer with the defensive reply.

    X1 (test 8): a calculation the box cannot fully check (a factor no source writes, a
    step written as text: see arith_check) is no fabrication: its figures are
    `unchecked`, for reduced points (10) and a note under the answer, never 0 by
    themselves.
    Returns (points, ungrounded, unchecked, unchecked figures as the answer writes them)."""
    cleaned = _CIT_RE.sub(" ", answer or "")
    cleaned = _HEADING_NUM_RE.sub(" ", cleaned)
    cleaned = _ENUM_RE.sub(" ", cleaned)
    cleaned = _SLIDE_RE.sub(" ", cleaned)
    cleaned = _LEGAL_RE.sub(" ", cleaned)
    # The full review's per-file answers are model text: only their quotes (`evidence`)
    # hold figures for the arithmetic checks.
    evidence = [question or ""] + _history_texts(history) + [
        c["evidence"] if "evidence" in c else (c.get("text") or "") for c in (contexts or [])]
    # V7 (test 6): a calculation written out as an equation is checked by arithmetic, its
    # operands against the sources' figures; its figures leave the digit check.
    arithmetic = arith_check.check(cleaned, evidence)
    masked = cleaned
    for start, end in sorted(arithmetic.spans, reverse=True):
        masked = masked[:start] + " " + masked[end:]
    need = _numbers(masked)
    counted = len(need | arithmetic.numbers)
    if not counted:
        return 25, [], [], []
    have = _numbers(question or "")
    sources = [question or ""] + _history_texts(history)
    for text in _history_texts(history):
        have |= _numbers(text)
    for c in contexts:
        have |= _numbers(c.get("text") or "")
        # The citation apparatus WE hand to the model (the [#n] tag carries the
        # source path + page) is grounded by construction — dates/numbers in a
        # filename are legitimately quotable (same fix as the TS bridge had).
        have |= _numbers(c.get("source_path") or "")
        if c.get("page_number") is not None:
            have |= _numbers(str(c.get("page_number")))
        sources.append(c.get("text") or "")
    # X1: "tizenkét havi díj" holds 12
    have |= {str(int(value)) for value in arith_check.word_values(sources)}
    for text in sources:
        have |= _source_forms(text)
    bad = sorted(n for n in need
                 if not any(n == h or n in h for h in have))
    if bad:
        written = _written_days(sources)
        bad = [n for n in bad if not _iso_written(n, written, have)]
    if bad:
        reformatted = _dmy_reformatted(cleaned, sources, written, have)
        bad = [n for n in bad if n not in reformatted]
    # V1 (test 6): a number of days is held to arithmetic, not to digits found anywhere:
    # the difference of two dates the answer writes, or a figure a source writes.
    proven = date_check.proven(cleaned) | arithmetic.proven
    bad = [n for n in bad if n not in proven]
    unchecked = list(arithmetic.unchecked)
    shown = list(arithmetic.unchecked_results)
    # X1: a figure the answer works out in words ("553 900 Ft: 19 100 m², 29 Ft/m² more")
    for digits, figure in arith_check.implicit(cleaned, evidence, bad,
                                               arithmetic.unchecked_values | arithmetic.values):
        bad.remove(digits)
        unchecked.append(digits)
        shown.append(figure)
    # 39/3 (AB3, UC24): the result put first ("A rendelkezésre állás 99,57% ...") repeats
    # the unchecked result of the calculation below it: marked with it, not a fabrication
    echoed = {re.sub(r"\D", "", figure) for figure in arithmetic.unchecked_results}
    for digits in [n for n in bad if n in echoed]:
        bad.remove(digits)
        unchecked.append(digits)
    written = need | arithmetic.numbers
    worded = _worded_counts(sources)
    for value, start, _ in date_check.unsupported(cleaned, evidence):
        digits = str(value)
        if value in worded:
            # AK12: "24 órán belül" where the source writes "huszonnégy órán belül"
            if digits in bad:
                bad.remove(digits)
            continue
        if digits in arithmetic.constants or (
                digits in arithmetic.proven
                and any(s <= start < e for s, e in arithmetic.spans)):
            # X48: "6,5 + 6,5 = 13 óra" sums two source figures (UC39); "egy 31 napos
            # hónap" is the month of "31 × 24 × 60 = 44 640 perc" (UC24)
            continue
        if value in _PERIOD_DAYS and any(str(value * per) in written for per in (24, 1440)):
            # 39/3 (AB3, UC24): "31 napos, azaz 44 640 perces hónap" without the
            # "31 × 24 × 60" written out: a calendar factor, marked, not a fabrication
            if digits not in unchecked:
                unchecked.append(digits)
            if digits in bad:
                bad.remove(digits)
            continue
        # X13: a day factor of a calculation the box could not check is marked instead
        if digits not in bad and digits not in unchecked:
            bad.append(digits)
    # V9 (test 6): "2 340 00 Ft" is not a part of the source's 2 340 000.
    for digits in arithmetic.bad + [re.sub(r"\D", "", figure) for figure in
                                    arith_check.unsourced_malformed(cleaned, sources)]:
        if digits not in bad:
            bad.append(digits)
    bad.sort()
    unchecked = sorted(set(unchecked) - set(bad))
    if not bad:
        return (10, [], unchecked, shown) if unchecked or shown else (25, [], [], [])
    if (counted >= ADHERENCE_MIN_NUMBERS
            and len(bad) <= ADHERENCE_MINOR_RATIO * counted
            and not any(digits in bad for digits in arithmetic.wrong)):
        return 10, bad, unchecked, shown
    return 0, bad, unchecked, shown


def _citation_density(answer, contexts):
    """Citation density, max 15: every context-backed claim cited. Proxy:
    >=1 [#n] marker AND all markers point at real contexts -> 15; some
    citations -> 5; none -> 0."""
    refs = set(int(m.group(0)[2:-1]) for m in _CIT_RE.finditer(answer or ""))
    if not refs:
        return 0
    valid = all(1 <= r <= len(contexts) for r in refs)
    return 15 if valid else 5


def _token_probability(answer, contexts, question, history=None):
    """Token-probability APPROXIMATION, max 10 (spec wants avg logprobs of
    substantive tokens; Ollama exposes none — flagged deviation). Deterministic
    proxy: the fraction of substantive tokens (words >= 4 chars + digit groups,
    citation/structural apparatus stripped) that appear in the retrieved
    context, the question or a prior grounded answer. Spec thresholds kept:
    >=0.90 -> 10 | 0.75-0.89 -> 5 | <0.75 -> 0."""
    cleaned = _CIT_RE.sub(" ", answer or "")
    cleaned = _HEADING_NUM_RE.sub(" ", cleaned)
    cleaned = _ENUM_RE.sub(" ", cleaned)
    cleaned = _SLIDE_RE.sub(" ", cleaned)
    tokens = set(w.lower() for w in _WORD_RE.findall(cleaned)) | _numbers(cleaned)
    if not tokens:
        return 10  # nothing substantive to verify
    have = set(w.lower() for w in _WORD_RE.findall(question or ""))
    have |= _numbers(question or "")
    for text in _history_texts(history):
        have |= set(w.lower() for w in _WORD_RE.findall(text))
        have |= _numbers(text)
    for c in contexts:
        for field in (c.get("text"), c.get("source_path")):
            have |= set(w.lower() for w in _WORD_RE.findall(field or ""))
            have |= _numbers(field or "")
    covered = sum(1 for t in tokens if t in have)
    ratio = covered / float(len(tokens))
    if ratio >= 0.90:
        return 10
    if ratio >= 0.75:
        return 5
    return 0


def score(contexts, answer, question=None, now=None, history=None,
          conversational=False):
    """Score one answer. Returns a dict:

        {score: 0-100, band: green|amber|red, suppress: bool,
         components: {...}, max_achievable: int}

    `answer` may be None/empty (generation off/unreachable): the CG side is
    then excluded and the score reflects retrieval-only confidence.
    `history` (prior conversation turns) extends the grounding sources: a fact
    reused from an earlier GATED answer is not a hallucination.
    `conversational` marks a chat-only turn (no retrieval by design): the CR
    components and citation density are excluded — there was nothing to
    retrieve or cite — and the score reflects adherence to the conversation.
    """
    contexts = contexts or []
    components = {}
    achieved = 0
    achievable = 0

    # --- CR ------------------------------------------------------------------
    if not conversational:
        pts = _cosine_points(contexts)
        components["vector_similarity"] = {"points": pts, "max": 25}
        achieved += pts
        achievable += 25

        pts = _diversity_points(contexts)
        components["source_diversity"] = {"points": pts, "max": 15}
        achieved += pts
        achievable += 15

        pts, mx = _temporal(contexts, now=now)
        components["temporal_relevance"] = {"points": pts, "max": mx}
        achieved += pts
        achievable += mx

    # --- CG ------------------------------------------------------------------
    suppress = False
    has_answer = bool((answer or "").strip())
    if has_answer:
        pts, bad, unchecked, shown = _grounding(answer, contexts, question, history=history)
        comp = {"points": pts, "max": 25}
        if bad:
            comp["ungrounded"] = bad[:10]
        if unchecked or shown:
            # X1: computed figures the box could not check: marked under the answer
            comp["unchecked"] = unchecked[:10]
            comp["unchecked_figures"] = shown[:_MAX_NOTE_FIGURES]
        components["context_adherence"] = comp
        achieved += pts
        achievable += 25
        if pts == 0:
            suppress = True  # spec: detected hallucination -> defensive reply

        if not conversational:
            pts = _citation_density(answer, contexts)
            components["citation_density"] = {"points": pts, "max": 15}
            achieved += pts
            achievable += 15

        # token probability: spec wants logprobs; Ollama has none -> the
        # deterministic overlap approximation (flagged deviation, B5).
        pts = _token_probability(answer, contexts, question, history=history)
        components["token_probability"] = {"points": pts, "max": 10,
                                           "approximated": True}
        achieved += pts
        achievable += 10

    pct = int(round(100.0 * achieved / achievable)) if achievable else 0
    # Spec (amber): flag the exact metrics that degraded the score.
    degraded = sorted(
        name for name, c in components.items()
        if c.get("max", 0) > 0 and c["points"] < c["max"])
    # Fields left as '?' are grounded but missing: such an answer is not a
    # green one, whatever its retrieval scored.
    unfilled = len(_UNFILLED_RE.findall(answer or "")) if has_answer else 0
    if unfilled:
        components["unfilled_fields"] = {"count": unfilled}
        degraded.append("unfilled_fields")
        pct = min(pct, 84)
    if not suppress and unchecked_figures(components):
        degraded.append("unchecked_calculation")
        pct = min(pct, 84)
    band = GREEN if pct >= 85 else (AMBER if pct >= 60 else RED)
    return {
        "score": pct,
        "band": band,
        "suppress": suppress,
        "components": components,
        "degraded": degraded,
        "max_achievable": achievable,
    }


def band_message(band, lang=None):
    """The spec's per-band user message; Hungarian unless an explicit
    non-Hungarian answer language was requested."""
    return BAND_MESSAGES.get(band, BAND_MESSAGES[RED])[_lang_key(lang)]


def standard_refusal(lang=None):
    """The spec's standard defensive response (suppressed/blocked answers)."""
    key = _lang_key(lang)
    return {"hu": STANDARD_REFUSAL_HU, "da": STANDARD_REFUSAL_DA,
            "de": STANDARD_REFUSAL_DE}.get(key, STANDARD_REFUSAL_EN)


_MAX_NOTE_FIGURES = 3

# X1 (test 8): the line under an answer with computed figures the box could not check.
_CALCULATION_NOTE = {
    "hu": "A válasz számolt értékét (%s) a box nem tudta a forrásokból ellenőrizni: "
          "a számolás egy lépése vagy szorzója nem szerepel a talált részletekben.",
    "en": "The box could not check the computed value of this answer (%s) against the "
          "sources: a step or a factor of the calculation is not in the retrieved passages.",
    "da": "Boksen kunne ikke kontrollere svarets beregnede værdi (%s) mod kilderne: et "
          "trin eller en faktor i beregningen står ikke i de fundne uddrag.",
    "de": "Die Box konnte den berechneten Wert dieser Antwort (%s) nicht anhand der Quellen "
          "prüfen: ein Schritt oder ein Faktor der Rechnung steht nicht in den gefundenen "
          "Textstellen.",
}
_CALCULATION_TASK = {
    "hu": " Pontos, ellenőrzött számoláshoz használja a „%s” gombot.",
    "en": " For an exact, checked calculation use the '%s' button.",
    "da": " Brug knappen '%s' for en præcis, kontrolleret beregning.",
    "de": " Für eine genaue, geprüfte Berechnung verwenden Sie die Schaltfläche „%s“.",
}
_CALCULATION_SOURCES = {
    "hu": " Kérjük, ellenőrizze a forrásokban.",
    "en": " Please verify it in the sources.",
    "da": " Kontrollér den venligst i kilderne.",
    "de": " Bitte prüfen Sie ihn in den Quellen.",
}


def unchecked_figures(components):
    """The computed figures of a scored answer the box could not check ([] when none);
    `components` as score() returns them."""
    comp = (components or {}).get("context_adherence") or {}
    if not (comp.get("unchecked") or comp.get("unchecked_figures")):
        return []
    return list(comp.get("unchecked_figures") or comp.get("unchecked") or [])


def calculation_note(lang, figures, button=None):
    """X1: the line under an answer whose computed figures the box could not check; with
    the task button's label when the interface has one."""
    key = _lang_key(lang)
    text = _CALCULATION_NOTE[key] % ", ".join(figures[:_MAX_NOTE_FIGURES])
    return text + (_CALCULATION_TASK[key] % button if button else _CALCULATION_SOURCES[key])


# X48 (test 9, UC13) gave the source lines holding the answer's checked figures under the
# head; 40/2 (AC2, .57 UC24/UC39): raw source rows in place of an answer read as the
# answer (the report's wrong 99,92% among them), so an answer withheld for its figures
# leaves a short explanation and the task suggestion only, never source rows.
_WITHHELD_HEAD = {
    "hu": "A válasz egyes számait (számolását) a box nem tudta a talált forrásrészletekből "
          "ellenőrizni, ezért ellenőrizetlen számot tartalmazó választ nem közöl. Futtassa a "
          "kérdést feladatként: ott a box a teljes fájlokból számol, és a számolást ellenőrzi.",
    "en": "The box could not check some figures (the calculation) of the answer against the "
          "retrieved passages, so it gives no answer with unchecked figures. Run the question "
          "as a task: there the box computes from the whole files and checks the calculation.",
    "da": "Boksen kunne ikke kontrollere nogle af svarets tal (beregningen) mod de fundne "
          "uddrag og giver derfor ikke et svar med ukontrollerede tal. Kør spørgsmålet som en "
          "opgave: der regner boksen ud fra hele filerne og kontrollerer beregningen.",
    "de": "Die Box konnte einige Zahlen (die Rechnung) der Antwort nicht anhand der gefundenen "
          "Textstellen prüfen und gibt daher keine Antwort mit ungeprüften Zahlen aus. Führen "
          "Sie die Frage als Aufgabe aus: dort rechnet die Box mit den ganzen Dateien und "
          "prüft die Rechnung.",
}


def withheld(lang, answer, contexts, ungrounded=(), button=None):
    """The reply for an answer withheld for its figures: a short explanation and the task
    suggestion, with the task button's label when the interface has one; no source row
    and no figure of the answer. `answer`, `contexts` and `ungrounded` are kept for the
    callers."""
    key = _lang_key(lang)
    text = _WITHHELD_HEAD[key]
    if button:
        text += (_CALCULATION_TASK[key] % button).rstrip()
    return text


# AK12 (test 21): a text question ("Mit kell tudni a NIS2-ről?") whose answer holds a figure
# the passages do not back loses that sentence, not the whole answer. A question about an
# amount, a price, a count or a calculation, a figure beside a currency, and a wrong
# calculation still withhold it all (withheld()).
_CALC_QUESTION = re.compile(
    r"(?<![^\W\d_])\d|\b(?:"
    r"h[aá]ny\w*|mennyi\w*|how\s+(?:many|much|long)|hvor\s+(?:mange|meget|l[aæ]nge)"
    r"|wie\s+(?:viele?|lange)|"
    r"ár[^\W\d_]{0,4}|díj\w*|k[oö]lts[eé]g\w*|sz[aá]mol\w*|sz[aá]m[ií]t\w*|kalkul\w*"
    r"|[oö]sszeg\w*|bev[eé]tel\w*|kiad[aá]s\w*|fizet\w*|t[eé]tel\w*|sz[aá]ml[aá]\w*"
    r"|prices?|pricing|priced|cost\w*|fees?|charges?|calculat\w*|comput\w*|amounts?|totals?|sum"
    r"|revenue\w*|invoices?|budget\w*|pay\w*"
    r"|preis\w*|kost\w*|geb[uü]hr\w*|berechn\w*|betrag\w*|rechnung\w*|umsatz\w*"
    r"|pris\w*|omkostning\w*|gebyr\w*|beregn\w*|bel[oø]b\w*|faktura\w*|oms[aæ]tning\w*"
    r")\b", re.IGNORECASE)
_MONEY = re.compile(r"[$€£¥]|\b(?:ft|huf|eur|euros?|eur[oó](?:s|t|ban|[eé]rt|ra|r[oó]l|val|n[aá]l"
                    r"|b[oó]l|nak|hoz|k)?|usd|dollar\w*|doll[aá]r\w*|forint\w*|kr|dkk|sek|nok"
                    r"|chf|gbp|pounds?)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+(?=[\"„“*(\[]?[A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ])")
_STRUCTURE_LINE = re.compile(r"^[ \t]*(?:\||#{1,6}[ \t])")
# The pruned answer keeps at least this share of the answer's text, else it is withheld.
PRUNE_MIN_KEPT = 0.5


def _unit_figures(unit):
    """The figures of one sentence or line, in the forms the number check reports."""
    cleaned = _LEGAL_RE.sub(" ", _SLIDE_RE.sub(" ", _ENUM_RE.sub(" ", _HEADING_NUM_RE.sub(
        " ", _CIT_RE.sub(" ", unit)))))
    out = _numbers(cleaned)
    out |= {str(value) for value, _, _ in date_check.hour_counts(cleaned)}
    out |= {str(value) for value, _, _ in date_check.day_counts(cleaned)}
    out |= {re.sub(r"\D", "", figure) for figure, _, _ in arith_check.malformed(cleaned)}
    return out


def prune(answer, contexts, question=None, history=None):
    """AK12: (answer, removed): the answer without the sentences (table rows, headings,
    whole lines) holding a figure the sources do not back, for a text question; None
    when the answer must be withheld whole (see _CALC_QUESTION above), when a figure
    cannot be tied to a sentence, or when too little would be left."""
    if (not (answer or "").strip() or _CALC_QUESTION.search(question or "")
            or aggregate.asks_for_count(question)):
        return None
    _, bad, _, _ = _grounding(answer, contexts, question, history=history)
    if not bad:
        return None
    cleaned = _LEGAL_RE.sub(" ", _CIT_RE.sub(" ", answer))
    evidence = [question or ""] + _history_texts(history) + [
        c["evidence"] if "evidence" in c else (c.get("text") or "") for c in (contexts or [])]
    arithmetic = arith_check.check(cleaned, evidence)
    if arithmetic.wrong or arithmetic.bad:
        return None
    bad = set(bad)
    located = set()
    removed = 0
    lines = []
    for line in answer.split("\n"):
        units = [line] if _STRUCTURE_LINE.match(line) else _SENTENCE_END.split(line)
        kept = []
        for unit in units:
            hit = _unit_figures(unit) & bad
            if not hit:
                kept.append(unit)
                continue
            if _MONEY.search(_CIT_RE.sub(" ", unit)):
                return None
            located |= hit
            removed += 1
        if kept:
            lines.append(line if len(kept) == len(units) else " ".join(kept))
    if located != bad or not removed:
        return None
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) < PRUNE_MIN_KEPT * len(answer.strip()):
        return None
    check = score(contexts, text, question=question, history=history)
    adherence = check["components"].get("context_adherence") or {}
    if check["suppress"] or adherence.get("ungrounded"):
        return None
    return text, removed


_PRUNED_NOTE = {
    "hu": "A válaszból kimaradt %d mondat: a benne szereplő számot a box nem találta a "
          "talált forrásrészletekben.",
    "en": "Sentences left out of this answer: %d. The box did not find their figures in the "
          "retrieved passages.",
    "da": "Sætninger udeladt af svaret: %d. Boksen fandt ikke deres tal i de fundne uddrag.",
    "de": "Aus der Antwort weggelassene Sätze: %d. Die Box hat ihre Zahlen in den gefundenen "
          "Textstellen nicht gefunden.",
}


def pruned_note(lang, removed):
    """AK12: the line under an answer that lost sentences with unbacked figures."""
    return _PRUNED_NOTE[_lang_key(lang)] % removed


def audit_id(user, drive, query, answer, now=None):
    """Deterministic local audit hash for the footer (no I/O, replayable
    within the same minute; `now` injectable for tests). By design: the same user, scope,
    question and answer in the same minute give the same id (AK25: two runs of one
    question that came out alike share it; a run a minute later, or one that answers
    differently, has its own), so the id can be recomputed from the record."""
    now = now if now is not None else time.time()
    basis = "\x00".join([user or "", drive or "", query or "", answer or "",
                         str(int(now // 60))])
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:12]


def footer(conf, citations, aid, lang=None):
    """The mandatory 'Adatkontroll & Audit Info' footer (spec: appended to
    every displayed output exactly as formatted). Sources = the distinct
    cited files (path basename + page when present)."""
    seen = []
    for c in citations or []:
        if c.get("origin") in ("company-profile", "user-profile"):
            label = c.get("title") or ("Company profile" if c["origin"] == "company-profile"
                                       else "Own profile")
            if label not in seen:
                seen.append(label)
            continue
        path = (c.get("path") or "").rstrip("/")
        if not path and not c.get("chunk_id"):
            continue  # a system note (coverage, graph caveat), not a source
        name = path.rsplit("/", 1)[-1] if path else c["chunk_id"]
        page = c.get("page_number")
        label = "%s, p.%s" % (name, page) if page else name
        if c.get("ocr_quality") is not None:
            label += " (OCR %s%%)" % c["ocr_quality"]
        if label not in seen:
            seen.append(label)
    sources = "; ".join(seen[:6]) if seen else "-"
    lines = [
        "---",
        "**Adatkontroll & Audit Info:**",
        "* **Confidence Score:** %d%% (%s)" % (conf["score"], conf["band"]),
        "* **Felhasznált források (Sources):** %s" % sources,
        "* **Audit ID:** %s" % aid,
    ]
    msg = band_message(conf["band"], lang)
    if conf["band"] == AMBER and conf.get("degraded"):
        msg += " [degraded: %s]" % ", ".join(conf["degraded"])
    lines.append("* %s" % msg)
    return "\n".join(lines)
