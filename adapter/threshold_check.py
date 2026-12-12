"""A verdict on a committed percentage against the answer's own result (X51, UC24).

"Mennyi volt a rendelkezésre állás ..., és teljesült-e a 99,8%-os vállalás?": the model
opened with "Igen, a 99,8%-os vállalás teljesült", then computed 44 447 / 44 640 =
99,57% and said "nem teljesült" (or "99,57% elérné a 99,8%-ot"). Whether a result keeps
its threshold is no question for a model: the box reads the committed percentage (in
the question or the answer), the percentage the answer computes in a calculation that
holds (arith_check), compares them, and finds a sentence that says the opposite.
Stdlib only.
"""
import re
import unicodedata
from decimal import Decimal

import answer_guard
import arith_check

_PERCENT = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d+)?)[ \u00a0\u202f]?%")
_COMMIT = (r"v[aá]llal\w*|sla|garant[aá]l\w*|legal[aá]bb|minimum|minim[aá]lis|"
           r"k[uü]sz[oö]b\w*|c[eé]l[eé]rt[eé]k\w*|legfeljebb|maximum|commit\w*|target|"
           r"at least|at most|zugesagt\w*|mindestens|h[oö]chstens|aftalt\w*|mindst|h[oø]jst")
_NUM = r"(\d{1,3}(?:[.,]\d+)?)[ \u00a0\u202f]?%"
# "vállalt 99,8%", "legalább 99,8%"; "99,8%-os vállalás", "99,8% SLA"
_COMMIT_BEFORE = re.compile(r"(?<![^\W\d_])(?:%s)(?![^\W\d_])[^\d\n.;]{0,25}?%s"
                            % (_COMMIT, _NUM), re.IGNORECASE)
_COMMIT_AFTER = re.compile(r"%s(?:-?[oöe]s)?[ \u00a0\u202f]+(?:[^\W\d_]+[ \u00a0\u202f]+)?"
                           r"(?:%s)(?![^\W\d_])" % (_NUM, _COMMIT), re.IGNORECASE)
_AT_MOST = re.compile(r"legfeljebb|maximum|maxim[aá]lis|at most|h[oö]chstens|h[oø]jst|"
                      r"nem haladhatja meg|nem l[eé]pheti t[uú]l", re.IGNORECASE)
_MET = re.compile(r"teljes[uü]l|teljes[ií]t(?:i|ett|ette|en[eé]|ve)?(?![^\W\d_])|"
                  r"el[eé]r(?:i|te|n[eé]|t|)(?![^\W\d_])|megfelel(?:t|ne|nek)?(?![^\W\d_])|"
                  r"fulfil|(?<![^\W\d_])met(?![^\W\d_])|meets?(?![^\W\d_])|achiev|"
                  r"compl(?:y|ies|iant)|erf[uü]ll|opfyld", re.IGNORECASE)
# no "alatt"/"felett", "under"/"over": "augusztus alatt", "under the contract"
_BELOW = re.compile(r"alacsonyabb|kisebb|elmarad|below|lower|less than|niedriger|"
                    r"unterschreit|lavere", re.IGNORECASE)
_ABOVE = re.compile(r"magasabb|nagyobb|meghalad|above|higher|exceed|more than|h[oö]her|"
                    r"[uü]bersteig|overstig|h[oø]jere", re.IGNORECASE)
_NEGATION = re.compile(r"(?<![^\W\d_])(?:nem|sem|nincs|not|never|nicht|kein\w*|ikke)"
                       r"(?![^\W\d_])|n't", re.IGNORECASE)

RULE = ("THRESHOLD CHECK: the box compared the result your answer computes (%s) with the "
        "committed value (%s): on that result the commitment is %s. An earlier draft said "
        "otherwise (\"%s\"). Write the answer again: state that verdict in every sentence "
        "about the commitment, the first one included, and keep a figure of another "
        "document (a report's own claim) apart from it.")
_NOTES = {
    "Hungarian": ("A rendszer ellenőrzése: a válasz saját számítása (%s) és a vállalt érték "
                  "(%s) alapján a vállalás %s.", "teljesül", "nem teljesül"),
    "German": ("Prüfung der Box: Nach der eigenen Berechnung der Antwort (%s) und dem "
               "zugesagten Wert (%s) ist die Zusage %s.", "erfüllt", "nicht erfüllt"),
    "Danish": ("Boksens kontrol: Ifølge svarets egen beregning (%s) og den aftalte værdi "
               "(%s) er forpligtelsen %s.", "opfyldt", "ikke opfyldt"),
    "English": ("Box check: by the answer's own calculation (%s) and the committed value "
                "(%s), the commitment is %s.", "met", "not met"),
}


def _number(text):
    return Decimal(text.replace(",", "."))


def _plain(text):
    return unicodedata.normalize("NFC", (text or "").replace("**", "").replace("__", ""))


def thresholds(text):
    """[(value, at_most, written)] of the committed percentages `text` writes."""
    out = []
    for pattern in (_COMMIT_BEFORE, _COMMIT_AFTER):
        for match in pattern.finditer(_plain(text)):
            value = _number(match.group(1))
            at_most = bool(_AT_MOST.search(match.group(0)))
            if (value, at_most) not in [(v, a) for v, a, _ in out]:
                out.append((value, at_most, match.group(1) + "%"))
    return out


def computed(text):
    """[(value, written)] of the percentages the calculations of `text` give that hold
    ("(44 640 − 193) / 44 640 = 99,57%")."""
    text = arith_check._plain(text)
    out = []
    for equation in arith_check._equations(text):
        last = equation.sides[-1]
        if len(last) != 1 or not last[0][2] or arith_check._solve(equation) is None:
            continue
        written = last[0][1]
        match = _PERCENT.search(written + ("%" if "%" not in written else ""))
        if match and _number(match.group(1)) not in [v for v, _ in out]:
            out.append((_number(match.group(1)), match.group(0).strip()))
    return out


def _says(sentence, result, threshold, at_most):
    """What `sentence` says of the commitment: True met, False not met, None nothing."""
    values = [(m.start(), _number(m.group(1))) for m in _PERCENT.finditer(sentence)]
    below, above = _BELOW.search(sentence), _ABOVE.search(sentence)
    if below or above:
        if below and above:
            return None
        word = below or above
        # "nem alacsonyabb": a negation right before the comparison, not "... nem teljesült"
        lower = bool(below) != bool(_NEGATION.search(sentence[max(0, word.start() - 12):
                                                               word.start()]))
        places = {v: start for start, v in reversed(values) if v in (result, threshold)}
        if result in places:
            result_first = places[result] < places.get(threshold, len(sentence))
        else:
            # "Ez alacsonyabb, mint a vállalt 99,8%": the commitment after the comparison
            # is what the result is compared with
            result_first = places.get(threshold, len(sentence)) > word.start()
        # "99,57% alacsonyabb, mint a 99,8%": the result is below the commitment
        result_lower = lower if result_first else not lower
        return result_lower if at_most else not result_lower
    if _MET.search(sentence):
        return not _NEGATION.search(sentence)
    return None


def clash(text, question=""):
    """{sentence, result, threshold, met}: a sentence of the answer's running text whose
    verdict on the committed percentage is against the answer's own result; None when
    there is no single commitment, no result, results on both sides of it the sentence
    does not name, or no such sentence."""
    found = thresholds(question) or thresholds(text)
    results = computed(text)
    if len({v for v, _, _ in found}) != 1 or not results:
        return None
    threshold, at_most, threshold_written = found[0]
    known = {threshold} | {v for v, _ in results}
    for line in answer_guard.prose(_plain(text)).split("\n"):
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if sentence.rstrip(" *_#").endswith("?"):
                continue  # "Teljesült-e a 99,8%-os vállalás?" asks, says nothing
            values = {_number(m.group(1)) for m in _PERCENT.finditer(sentence)}
            if values - known:
                continue  # another document's figure ("a riport 99,92%-ot jelent")
            named = [(v, w) for v, w in results if v in values]
            if not named and threshold not in values:
                continue
            if not named and len(results) != 1 and len({
                    v <= threshold if at_most else v >= threshold for v, _ in results}) != 1:
                continue  # 40/2 (UC24): results on both sides leave the verdict open
            result, written = (named or results)[0]
            if result == threshold:
                continue
            met = result <= threshold if at_most else result >= threshold
            says = _says(sentence, result, threshold, at_most)
            if says is not None and says != met:
                return {"sentence": sentence.strip(" *_#"), "result": written,
                        "threshold": threshold_written,
                        "met": met}
    return None


def rule(found):
    return RULE % (found["result"], found["threshold"], "met" if found["met"] else "NOT met",
                   found["sentence"][:200])


def note(found, lang):
    text, met, unmet = _NOTES.get(lang) or _NOTES["English"]
    return text % (found["result"], found["threshold"], met if found["met"] else unmet)
