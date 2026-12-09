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
import unicodedata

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


def _numbers(text):
    """Digit-groups normalized to bare digit strings ('4,2' -> '42')."""
    out = set()
    for m in _NUM_RE.finditer(text or ""):
        for piece in _NUM_SPLIT_RE.split(m.group(0)):
            fields = [piece] if "," not in piece or _ONE_FIGURE_RE.fullmatch(piece.strip()) \
                else piece.split(",")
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
_WRITTEN_DAY = re.compile(r"(?<![^\W\d_])(?:(?P<m1>%s)\.?\s*(?P<d1>\d{1,2})(?!\d)"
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
    bad = sorted(n for n in need
                 if not any(n == h or n in h for h in have))
    if bad:
        written = _written_days(sources)
        bad = [n for n in bad if not _iso_written(n, written, have)]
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
    for value, start, _ in date_check.unsupported(cleaned, evidence):
        digits = str(value)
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


# X48 (test 9, UC13): an answer withheld for its figures used to leave only the standard
# refusal, with no source, though the passages held the data. The box gives the lines of
# the sources that write the answer's checked figures instead, verbatim, with no result.
_WITHHELD_HEAD = {
    "hu": "A válasz egyes számait (számolását) a box nem tudta a forrásokból ellenőrizni, "
          "ezért a választ nem közli. A kérdéshez talált adatok a forrásokból, számolás "
          "nélkül:",
    "en": "The box could not check some figures (the calculation) of the answer against the "
          "sources, so it does not give the answer. The data found for the question in the "
          "sources, without calculation:",
    "da": "Boksen kunne ikke kontrollere nogle af svarets tal (beregningen) mod kilderne og "
          "giver derfor ikke svaret. De fundne data til spørgsmålet i kilderne, uden "
          "beregning:",
    "de": "Die Box konnte einige Zahlen (die Rechnung) der Antwort nicht anhand der Quellen "
          "prüfen und gibt die Antwort daher nicht aus. Die zur Frage gefundenen Daten aus "
          "den Quellen, ohne Rechnung:",
}
_MAX_WITHHELD_LINES = 8
_WITHHELD_LINE_CHARS = 240
_NOT_DOCUMENTS = ("graph-note", "search-note")
_CLAUSE_RE = re.compile(r"(?<=[.;!?])\s+")
_YEAR_DIGITS_RE = re.compile(r"(?:19|20)\d{2}")


def withheld(lang, answer, contexts, ungrounded=(), button=None):
    """The reply for an answer withheld for its figures: a short head, then up to
    _MAX_WITHHELD_LINES lines (or clauses of a long line) of the source passages, verbatim
    with their [#n], that write the answer's figures the sources hold. None when no line
    does (the caller keeps the standard refusal)."""
    cleaned = _CIT_RE.sub(" ", answer or "")
    wanted = {n for n in _numbers(cleaned) - set(ungrounded or ())
              if len(n) >= 2 and not _YEAR_DIGITS_RE.fullmatch(n)}
    if not wanted:
        return None
    picked, covered = [], set()
    for position, context in enumerate(contexts or [], 1):
        if context.get("origin") in _NOT_DOCUMENTS:
            continue
        text = unicodedata.normalize("NFC", context.get("display") or context.get("text") or "")
        for line in text.split("\n"):
            line = line.strip().strip("|").strip()
            pieces = [line] if len(line) <= _WITHHELD_LINE_CHARS else _CLAUSE_RE.split(line)
            for piece in pieces:
                piece = piece.strip()
                found = _numbers(piece) & wanted
                if not found or found <= covered or not piece:
                    continue
                if len(piece) > _WITHHELD_LINE_CHARS:
                    piece = piece[:_WITHHELD_LINE_CHARS].rstrip() + "…"
                picked.append("- %s [#%d]" % (piece, position))
                covered |= found
                if len(picked) >= _MAX_WITHHELD_LINES:
                    break
            if len(picked) >= _MAX_WITHHELD_LINES:
                break
        if len(picked) >= _MAX_WITHHELD_LINES:
            break
    if not picked:
        return None
    key = _lang_key(lang)
    text = _WITHHELD_HEAD[key] + "\n\n" + "\n".join(picked)
    if button:
        text += "\n\n" + (_CALCULATION_TASK[key] % button).strip()
    return text


def audit_id(user, drive, query, answer, now=None):
    """Deterministic local audit hash for the footer (no I/O, replayable
    within the same minute; `now` injectable for tests)."""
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
