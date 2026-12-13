"""Counts and totals from a few retrieved passages (BV test 2026-11-20).

A plain answer reads the best few passages of a search, so "how many calls were
there in July" or "the total of the open PX-200 orders" counts only what those
passages hold, and the model states it as the whole. Where the question asks
for a count, a total or every item and the answer did not come from a full
reading or a graph count, a note under the answer says what it is based on.
The note is added as is: the model may drop such a sentence from its text.
"""
import re
import unicodedata

# "How many" followed by a unit asks for one quantity (days between two dates, hours,
# percent, an amount), not for a count of items (V1: "Hány nappal az audit napja előtt…"
# went to a full review, full_review.kind, and got the counting note here).
MEASURE = (
    r"[eé]ve\w*|[eé]v\b|[eé]vvel|[eé]vig|[oó]r[aá]\w*|kor\b"
    r"|(?:munka)?nap(?:ot|pal|ig|ja|j[aá]val|ra|on|os\w*|t[aá]ri\w*|nyi)?\b"
    r"|h[eé]t(?:ig|en|re|et|tel|nyi|ek\w*)?\b|hetente\b"
    r"|h[oó]nap\w*|perc\w*|m[aá]sodperc\w*|sz[aá]zal[eé]k\w*|forint\w*"
    r"|ft\b|eur[oó]\w*|doll[aá]r\w*|kil[oó]\w*|kg\b|gramm\w*|tonn[aá]\w*|m[eé]ter\w*|km\b"
    r"|liter\w*|fok(?:os\w*|ot|kal|ra)?\b"
    r"|(?:calendar\s+|working\s+|business\s+)?days?\b|weeks?\b|months?\b|years?\b|hours?\b"
    r"|minutes?\b|seconds?\b|percent\b|per\s*cent\b|euros?\b|dollars?\b|forints?\b"
    r"|kilo\w*|meters?\b|metres?\b|liters?\b|litres?\b|degrees?\b"
    r"|(?:kalender|arbejds|hver)?dage?\b|uger?\b|m[aå]neder\b|[aå]r\b|timer?\b"
    r"|minutter?\b|sekunder\b|procent\b|kroner\b"
    r"|(?:kalender|arbeits|werk)?tage?n?\b|wochen?\b|monate?n?\b|jahre?n?\b|stunden?\b"
    r"|minuten\b|sekunden\b|prozent\b|grad\b")
_CUES = re.compile(
    r"\b(?:"
    # Hungarian
    r"h[aá]ny(?:an|szor|at)?(?!\s+(?:%(m)s))|mennyi|[oö]sszes\w*|[oö]sszeg\w*"
    r"|darabsz[aá]m\w*|[aá]tlag\w*"
    # English
    r"|how\s+many(?!\s+(?:%(m)s))|how\s+much|total\w*|sum|count|number\s+of|average"
    # Danish
    r"|hvor\s+mange(?!\s+(?:%(m)s))|hvor\s+meget|i\s+alt|samlet|antal\w*|gennemsnit\w*"
    # German
    r"|wie\s+viele?(?!\s+(?:%(m)s))|insgesamt|summe|gesamt\w*|anzahl|durchschnitt\w*"
    r")\b" % {"m": MEASURE}, re.IGNORECASE)

_NOTE = {
    "en": "Counting note: this answer rests on %d passages retrieved from %d documents, not on "
          "every record of the documents you may see. A count or total stated here may be "
          "incomplete; narrow the question (one file, one period) or ask for a full reading.",
    "hu": "Sz\u00e1mol\u00e1si megjegyz\u00e9s: ez a v\u00e1lasz %d visszakeresett "
          "r\u00e9szleten alapul (%d dokumentumb\u00f3l), nem az \u00d6n sz\u00e1m\u00e1ra "
          "l\u00e1that\u00f3 dokumentumok minden rekordj\u00e1n. Az itt szerepl\u0151 "
          "darabsz\u00e1m vagy \u00f6sszeg hi\u00e1nyos lehet; sz\u0171k\u00edtse a "
          "k\u00e9rd\u00e9st (egy f\u00e1jl, egy id\u0151szak), vagy k\u00e9rjen teljes "
          "\u00e1tn\u00e9z\u00e9st.",
    "da": "Bem\u00e6rkning om opt\u00e6lling: svaret bygger p\u00e5 %d fundne passager fra %d "
          "dokumenter, ikke p\u00e5 alle poster i de dokumenter, du har adgang til. Et antal "
          "eller en sum her kan v\u00e6re ufuldst\u00e6ndig; afgr\u00e6ns sp\u00f8rgsm\u00e5let "
          "(en fil, en periode) eller bed om en fuld gennemgang.",
    "de": "Hinweis zur Z\u00e4hlung: Diese Antwort beruht auf %d gefundenen Passagen aus %d "
          "Dokumenten, nicht auf allen Datens\u00e4tzen der Dokumente, die Sie sehen d\u00fcrfen. "
          "Eine hier genannte Anzahl oder Summe kann unvollst\u00e4ndig sein; schr\u00e4nken Sie "
          "die Frage ein (eine Datei, ein Zeitraum) oder fordern Sie eine vollst\u00e4ndige "
          "Durchsicht an.",
}
LANG_CODES = {"Hungarian": "hu", "English": "en", "Danish": "da", "German": "de"}
_NOTE_LINE = re.compile(
    r"^\s*>\s?(?:%s)" % "|".join(re.escape(n.split(":", 1)[0] + ":") for n in _NOTE.values()))


def drop_note(text):
    """The text without the counting note (a saved chat answer leaves it out, like
    the audit footer: the note belongs to the screen)."""
    lines = (text or "").split("\n")
    kept = [line for line in lines if not _NOTE_LINE.match(line)]
    return "\n".join(kept).rstrip() if len(kept) != len(lines) else text
# Graph tools whose figures are counted over every visible document.
COUNTING_TOOLS = ("count", "most_connected", "records")


def asks_for_count(question):
    """Does the question ask for a count, a total, an average or all of something?"""
    return bool(_CUES.search(unicodedata.normalize("NFC", question or "")))


# X48 (test 9): "mennyi a díj / the discounted price" asks for one amount; a note about
# counting rows was noise under "420 × 38 900 = 16 338 000". Items counted, or an answer
# that adds up rows, is what a few passages can leave short.
_ITEM_CUES = re.compile(
    r"\b(?:h[aá]ny(?:an|at)?(?!\s+(?:%(m)s))|darabsz[aá]m\w*"
    r"|how\s+many(?!\s+(?:%(m)s))|count|number\s+of"
    r"|hvor\s+mange(?!\s+(?:%(m)s))|antal\w*"
    r"|wie\s+viele?(?!\s+(?:%(m)s))|anzahl)\b" % {"m": MEASURE}, re.IGNORECASE)
_SUM_CHAIN = re.compile(r"\d\s*\+\s*\d[\d\s.,]*(?:\[#\d+\]\s*)*\+\s*\d")
_TOTAL_WORDS = re.compile(
    r"\b(?:[oö]sszesen|[oö]sszes\w*|[aá]tlag\w*|total\w*|in\s+all|average\w*|i\s+alt"
    r"|samlet|gennemsnit\w*|insgesamt|gesamt\w*|summe|durchschnitt\w*)\b", re.IGNORECASE)


def aggregates(question, answer):
    """Whether a count or total over records is at stake: the question counts items, or
    the answer adds up three or more figures or states a total or an average."""
    question = unicodedata.normalize("NFC", question or "")
    answer = unicodedata.normalize("NFC", answer or "")
    return bool(_ITEM_CUES.search(question) or _SUM_CHAIN.search(answer)
                or _TOTAL_WORDS.search(answer))


def counted_by_graph(info):
    """Did the analyst plan count it in the graph (complete over the visible documents)?"""
    return any(c.get("tool") in COUNTING_TOOLS and c.get("facts")
               for c in (info or {}).get("calls") or [])


def partial_note(contexts, lang=None):
    """The note for an answer built from these retrieved passages, or None when
    there is no retrieved passage (nothing was counted from documents)."""
    passages = [c for c in contexts or [] if c.get("chunk_id") and c.get("source_path")]
    if not passages:
        return None
    documents = len({c["source_path"] for c in passages})
    return _NOTE[LANG_CODES.get(lang or "", "en")] % (len(passages), documents)
