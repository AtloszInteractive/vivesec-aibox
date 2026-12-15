"""The labelled amounts of documents, read by the code (test 15, AE9).

A batched task over hundreds of quotes or invoices (PDF, Word, text) asked for
their count and gross total. Each batch left the amounts to the model: its
extractor reads about 36 000 characters of a batch's 100 documents, and when its
calls failed or ran out of time the task ended without any figure. The amounts
written on the documents are read here by the code instead:

- a net, VAT and gross amount is the first number after its label (EN, HU, DA,
  DE) on the same line, before the next label; a percentage ("ÁFA (27%)",
  "a nettó ár 2%-a") is never an amount;
- a value written below its label is paired with it (AF3): pdfminer puts a
  right-aligned value column after a block of labels, sometimes after a column
  header and a table column too, so a block's amounts are its first lines when
  no amount follows them, else its last ones;
- AG1 (other layouts, x451): a label broken over two lines is one, a label without
  a colon ("ÁFA tartalom") pairs only where the values prove it, a block's window
  whose net + VAT = gross wins over a table column or a column of currencies, and a
  soft hyphen ("1 270,- Ft") or an identifier ("10530417-2-19") is no amount;
- of several, the one on a line of a total ("Bruttó összesen", "Total incl.
  VAT", "Gesamtbetrag") wins, else the last one;
- the gross is the document's own gross line ("Fizetendő (bruttó)"); where no label
  could be paired with it, the amount the document writes that is its net + VAT or
  its net × a VAT rate (AG1: whatever the layout, an amount of the document); only
  without one is it net + VAT, else net × the single VAT rate the document writes,
  at last net × the rate every other document agrees on, never an assumed rate;
- net + VAT = gross is checked (to 1 unit), the row says so;
- AI1 (the real 292 PDFs): a VAT the document does not write is its gross − net when
  both are the document's own and the difference is the net × a VAT rate (the one it
  writes, else a usual one; between the rates it writes when it writes several), its
  source says so (vat_from); else the VAT stays empty and the row is marked as not
  agreeing, so the VAT total is the documents' VAT or empty, never a part of them;
- AI1: an amount written as a minimum ("635 000 Ft -tól", "from 500 EUR", "ab 500 €")
  opens the document's total: its net, VAT and gross are added at their minimum
  (a second block of an offer: the product, then the installation "from"), and the row
  says so (minimum: the gross, else the net, added at its minimum);
- the administrator's VAT rates (vat.py, one table per machine; none: all of this is
  left out): the rates of a document's country (its VAT number, else the home country)
  join the usual ones, its VAT rate (the one it writes, else its VAT of its net) is
  checked against the table on its date (rate_check: listed, not listed, unchecked;
  a flag, the amounts stay), and a document with only a net or only a gross gets the
  other from the single standard rate of its country on its date, the last resort after
  the other documents' common rate (gross_from / net_from / vat_from: admin_rate).

The number, customer and date a document writes tell its duplicates (AF3): the
same number, the same customer, date and amount, or the same text; AG1: the same net
and gross too, unless the customers differ. AI20 (the real 292 PDFs): a document
repeats another only when it says the same: the same amounts, and one only adds to
what the other says (a retailer's block, a "copy" stamp), compared on their words and
identifiers, the amount labels, currencies, month names and plain numbers aside
("BRUTTÓ LISTAÁR" or "NETTÓ LISTAÁR" is the same price list). Another colour or finish
with the same amounts, the same content under a number of its own (a calculation issued
again as a new one) and the same number with other amounts are documents of their own:
counted, and listed as similar (similar()).

Every document of the selection gets a row, the ones without a labelled amount
and those without text too, so the count, the sums (also without the duplicates)
and the list of files that could not be read are computed by the code (tables()),
batch after batch, whatever the model does. Spreadsheets are left to the work
pack's tables.

Stdlib only.
"""
import hashlib
import re
import unicodedata

import vat as vat_table

TABLE = "document_amounts"
COLUMNS = ["document", "net", "vat", "gross", "currency", "check", "status", "quote"]
# a row's further fields, after COLUMNS (AF3); the last four only with the
# administrator's VAT rates (vat.py)
EXTRA = ["number", "customer", "date", "gross_from", "number_key", "customer_key", "content",
         "vat_from", "minimum", "words", "vat_rate", "rate_check", "fill_rate", "net_from"]
READ, NO_AMOUNT, UNREADABLE = "read", "no_amount", "unreadable"
CHECK_OK, CHECK_OFF = "ok", "mismatch"
MIN_DOCUMENTS = 2           # a table only when this many documents write an amount
MIN_SHARE = 0.5             # ... and at least this share of the documents with text
QUOTE_CHARS = 200
TOLERANCE = 1.0
TABLE_FORMATS = (".xlsx", ".xlsm", ".xls", ".ods", ".csv", ".tsv")

_KINDS = ("gross", "net", "vat")
# Folded (no accents, lower case) labels; the longer alternatives first.
_LABEL = re.compile(
    r"(?P<gross>\bbrutto\w*|\bgross\b|\btotal\s+(?:incl\w*|including)\b"
    r"|\bincl\w*\.?\s+(?:vat|mwst|moms)\b"
    r"|\binkl\w*\.?\s+(?:mwst|moms|ust)\b|\bfizetendo\b|\bvegosszeg\w*|\bendbetrag\b"
    r"|\bgesamtbetrag\b|\bat\s+betale\b|\bamount\s+due\b)"
    r"|(?P<net>\bnetto\w*|\bnet\b|\bsubtotal\b|\bzwischensumme\b)"
    r"|(?P<vat>\bafa\b|\bafat\w*|\bvat\b|\bmwst\b|\bmehrwertsteuer\b|\bumsatzsteuer\b"
    r"|\bust\b|\bmoms\b)")
_TOTAL = re.compile(r"\b(?:osszesen|osszeg|total|gesamt\w*|summe|i\s+alt|samlet|vegosszeg\w*"
                    r"|fizetendo|endbetrag|due)\b")
_SEP = "[ \u00a0\u202f\u2009.,']"
_NUMBER = re.compile(r"(?<![\w.,])[-\u2212]?\d{1,3}(?:%s\d{3})+(?:[.,]\d{1,2})?(?![\d])"
                     r"|(?<![\w.,])[-\u2212]?\d+(?:[.,]\d{1,2})?(?![\d])" % _SEP)
_CURRENCY = re.compile(r"(?<![^\W\d_])(?:ft|huf|eur|euro|€|dkk|kr|usd|\$|chf|gbp|£)"
                       r"(?![^\W\d_])|(?<![^\W\d_])forint", re.IGNORECASE)
_CURRENCY_NAMES = {"ft": "HUF", "huf": "HUF", "eur": "EUR", "euro": "EUR", "€": "EUR",
                   "dkk": "DKK", "kr": "DKK", "usd": "USD", "$": "USD", "chf": "CHF",
                   "gbp": "GBP", "£": "GBP", "forint": "HUF"}
_MONEY = r"(?:ft|huf|eur|euro|€|dkk|kr|usd|\$|chf|gbp|£)"
# a line that is one amount only: the value of a label written above it
_AMOUNT_LINE = re.compile(r"^(?:%s\.?\s*)?[-\u2212]?\d[\d \u00a0\u202f\u2009.,']*(?:,-|\.-)?\s*"
                          r"(?:%s)?\.?\s*$" % (_MONEY, _MONEY), re.IGNORECASE)
# Folded field labels followed by a colon: what tells a document apart (AF3).
_FIELD = re.compile(
    r"(?:^|(?<=[\s\-\u2013|,;(]))(?:"
    r"(?P<number>(?:kalkulacio|ajanlat|arajanlat|bizonylat|szamla|megrendeles|rendeles"
    r"|szerzodes)\s*(?:szama|sorszama|azonositoja|azonosito|sz\.)"
    r"|(?:ajanlat|kalkulacio|szamla|bizonylat|megrendeles)szam|sorszam"
    r"|(?:quote|offer|invoice|calculation|order)\s*(?:no\.?|number|nr\.?|#)"
    r"|(?:angebots|rechnungs|kalkulations|auftrags|tilbuds|faktura|beregnings|ordre)"
    r"(?:nummer|nr\.?))"
    r"|(?P<customer>(?:vevo|ugyfel|megrendelo|ajanlatkero|megbizo|cimzett)(?:\s+neve)?"
    r"|customer|client|buyer|bill\s+to|kunde|auftraggeber|kaufer|k[oø]ber|bestiller)"
    r"|(?P<date>(?:kalkulacio|ajanlat|kiallitas|szamla)\s+datuma|datum|kelte?|keltezes"
    r"|date|dato))\s*:")
_RATE = re.compile(
    r"\b(?:afa|vat|mwst|moms|ust|mehrwertsteuer|umsatzsteuer)\b[^\d\n]{0,12}"
    r"(?P<a>\d{1,2}(?:[.,]\d{1,2})?)\s*%"
    r"|(?<![\d.,])(?P<b>\d{1,2}(?:[.,]\d{1,2})?)\s*%[\s\-]*(?:-?os\s+)?"
    r"(?:afa|vat|mwst|moms|ust)\b")
LABEL_CHARS = 60
LOOSE_WORDS = 4
_PERCENT = re.compile(r"\d{1,2}(?:[.,]\d{1,2})?\s*%")
# The VAT rates an amount is matched against when the document writes none (AG1): HU 27,
# 18, 5; DK 25; DE 19, 7; with the administrator's rates of the document's country
# (vat.py). A VAT computed item by item is off its rate by a rounding.
STANDARD_RATES = vat_table.USUAL_RATES
VAT_SLACK = 0.005
MIN_SAME_AMOUNT = 1000
GROSS_DOCUMENT, GROSS_NET_VAT, GROSS_RATE = "document_gross", "net_vat", "vat_rate"
# AG1: an amount the document writes that is its net + VAT (or net × a VAT rate), where
# no label could be paired with it; net × the VAT rate every other document agrees on
GROSS_MATCHED, GROSS_COMMON = "document_amount", "common_rate"
# the single standard rate the administrator set for the document's country and date
# (vat.py): the gross of a net, the net of a gross, and their VAT
FROM_ADMIN = "admin_rate"
# AI1: the VAT the document writes, or its gross − net
VAT_DOCUMENT, VAT_DERIVED = "document_vat", "gross_minus_net"
SAME_NUMBER, SAME_CUSTOMER, SAME_CONTENT = ("same_number", "same_customer_date_amount",
                                            "same_content")
SAME_AMOUNTS = "same_amounts"
FIRST, COPY = "first", "copy"
# AI20: documents alike but not repeating one another (counted, listed as similar)
SIMILAR = "similar"
OTHER_CONTENT, OTHER_NUMBER, OTHER_AMOUNTS = ("other_content", "other_number",
                                              "other_amounts")


def _fold(text):
    """Lower case without accents, one character for one (positions stay)."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in base if not unicodedata.combining(c)) or ch
        out.append(base[0].lower() if len(base[0].lower()) == 1 else ch)
    return "".join(out)


def to_amount(token):
    """The value of a written amount: "1 234 567", "1.234.567,50", "1,234,567.50",
    "6 931 848"; a single separator before exactly three digits groups thousands."""
    token = token.replace("\u2212", "-").strip()
    sign = -1 if token.startswith("-") else 1
    token = token.lstrip("-")
    token = re.sub(r"[ \u00a0\u202f\u2009']", "", token)
    marks = [ch for ch in token if ch in ".,"]
    if not marks:
        value = float(token)
    elif len(set(marks)) == 2:
        decimal = token[max(token.rfind("."), token.rfind(","))]
        whole, _, fraction = token.rpartition(decimal)
        value = float(re.sub(r"[.,]", "", whole) + "." + fraction)
    else:
        parts = token.split(marks[0])
        if len(parts) > 2 or len(parts[-1]) == 3:
            value = float("".join(parts))
        else:
            value = float(parts[0] + "." + parts[1])
    value *= sign
    return int(value) if value.is_integer() else round(value, 2)


def _amount_spans(segment):
    """[(amount, start, end)] written in `segment`, in order; a percentage is none, nor a
    part of a date or an identifier ("2021.06.04.", "10530417-2-19"). pdfminer writes a
    hyphen as a soft hyphen ("−25 400", "1 270,- Ft")."""
    segment = _dashes(segment)
    found = []
    for match in _NUMBER.finditer(segment):
        after = segment[match.end():match.end() + 3].lstrip()
        if after.startswith("%") or _JOINED_AFTER.match(segment, match.end()) or \
                _JOINED_BEFORE.search(segment[max(0, match.start() - 2):match.start()]):
            continue
        try:
            found.append((to_amount(match.group(0)), match.start(), match.end()))
        except ValueError:
            continue
    return found


def _amounts(segment):
    """The amounts written in `segment`, in order (_amount_spans)."""
    return [value for value, _, _ in _amount_spans(segment)]


# AI1: an amount written as a minimum, on folded text: "635 000 Ft -tól", "500 Ft-tól",
# "from 500 EUR", "ab 500 €", "fra 500 kr", "500 kr og derover"
_MIN_WORDS_AFTER = r"(?:-\s*)?(?:tol|and\s+up|or\s+more|upwards|und\s+mehr|og\s+(?:opefter|derover))"
_MIN_WORDS_BEFORE = (r"(?:from|starting\s+(?:at|from)|at\s+least|ab|fra|mindestens|mindst"
                     r"|minimum|min\.|legalabb)")
_MIN_AFTER = re.compile(r"\s*(?:%s\.?)?\s*(?:,-|\.-)?\s*%s\b" % (_MONEY, _MIN_WORDS_AFTER))
_MIN_BEFORE = re.compile(r"\b%s\s*(?:%s\.?\s*)?$" % (_MIN_WORDS_BEFORE, _MONEY))
_MIN_LINE = re.compile(r"^(?:%s\s+(?P<a>.+?)|(?P<b>.+?)\s*%s)\.?$"
                       % (_MIN_WORDS_BEFORE, _MIN_WORDS_AFTER))


class _Minimum(str):
    """A value line that is an amount written as a minimum, without its marker."""


def _minimum(segment, start, end):
    """Is the amount at [start, end) of `segment` written as a minimum?"""
    folded = _fold(_dashes(segment))
    return bool(_MIN_AFTER.match(folded, end) or
                _MIN_BEFORE.search(folded[max(0, start - 30):start]))


def _minimum_line(line):
    """The amount of a line that is one amount written as a minimum ("250 000 Ft -tól"),
    as a _Minimum, else None."""
    match = _MIN_LINE.match(_fold(_dashes(line)))
    if not match:
        return None
    group = "a" if match.group("a") is not None else "b"
    text = line[match.start(group):match.end(group)].strip()
    return _Minimum(text) if _amount_line(text) else None



_JOINED_AFTER = re.compile(r"[.\-/]\d")
_JOINED_BEFORE = re.compile(r"\d[.\-/]$")


def _labels(folded):
    """The amount labels of a folded line: [[kind, start, end]], adjacent ones joined."""
    labels = []
    for match in _LABEL.finditer(folded):
        if labels and not re.search(r"\d", folded[labels[-1][2]:match.start()]):
            # "Total incl. VAT: 1 543", "Gesamtbetrag brutto": one label, the first's kind
            labels[-1][2] = match.end()
            continue
        labels.append([match.lastgroup, match.start(), match.end()])
    return labels


def _field(folded):
    """(kind, value start) of a line written "<field label>: <value>" (number, customer,
    date), else None. The value may be empty: the label then stands alone."""
    match = _FIELD.search(folded)
    if not match:
        return None
    return match.lastgroup, match.end()


def _label_line(line, folded):
    """Is `line` a label standing without its value ("Fizetendő (bruttó):", "Vevő:")? The
    value then follows in a block of its own (pdfminer puts a right-aligned column
    after the labels). Returns (kind or None, total line, strict), else None. A strict
    label ends with a colon or names a total; a loose one is a short line of an amount
    label alone ("ÁFA tartalom", "ÁFA (27%)"), as a column header ("Nettó érték") is
    too: it is paired only where the values prove it (AG1, _pair_amounts)."""
    if len(line) > LABEL_CHARS or _amounts(line):
        return None
    field = _field(folded)
    if field is not None:
        return (field[0], False, True) if not line[field[1]:].strip(" :\t") else None
    labels = _labels(folded)
    total = bool(_TOTAL.search(folded))
    if labels and (line.endswith(":") or total):
        return labels[-1][0], total, True
    if line.endswith(":") and not re.search(r"\d", line):
        return None, False, True
    if labels and not re.search(r"\d", _PERCENT.sub("", line)) and \
            len(line.split()) <= LOOSE_WORDS:
        return labels[-1][0], False, False
    return None


def _amount_line(line):
    return bool(_AMOUNT_LINE.match(_dashes(line)))


def _value_of(kind, line):
    """The value a paired line gives a label of `kind`: an amount line holds a single
    amount and its currency only; a field takes the line as it is."""
    if kind in _KINDS:
        if not _amount_line(line):
            return None
        values = _amounts(line)
        return values[0] if len(values) == 1 else None
    return line


def _scan(text, usual=STANDARD_RATES):
    """The labelled amounts and fields of a text: {"picked": {kind: (rank, position,
    value, quote)}, "minimum": the same of the amounts written as a minimum (AI1),
    "currency", "fields": {field: value}, "rates": VAT rates written,
    "amounts": [(every amount written, its line)], "lines", "labelled": does the text
    name a net, VAT or gross amount at all}. `usual`: the rates to match against."""
    lines = [line.strip() for line in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    folded_lines = [_fold(line) for line in lines]
    picked, fields, state = {}, {}, {"currency": None}
    minimum = {}
    rates = {_rate(match.group("a") or match.group("b"))
             for match in _RATE.finditer("\n".join(folded_lines))} - {None}
    known = rates | set(usual)

    def offer(kind, rank, position, value, quote, segment, at_least=False):
        money = _CURRENCY.search(segment)
        if money and state["currency"] is None:
            state["currency"] = _CURRENCY_NAMES.get(money.group(0).lower())
        # a total line wins; of equals, the last one; an amount written as a minimum
        # stands apart (AI1)
        into = minimum if at_least else picked
        old = into.get(kind)
        if old is None or (rank, position) >= (old[0], old[1]):
            into[kind] = (rank, position, value, quote[:QUOTE_CHARS])

    for position, (line, folded) in enumerate(zip(lines, folded_lines)):
        field = _field(folded)
        if field is not None and line[field[1]:].strip(" :\t"):
            fields.setdefault(field[0], line[field[1]:].strip(" :\t"))
        labels = _labels(folded)
        total_line = bool(_TOTAL.search(folded))
        for index, (kind, _, label_end) in enumerate(labels):
            end = labels[index + 1][1] if index + 1 < len(labels) else len(line)
            segment = line[label_end:end]
            values = _amount_spans(segment)
            if values:
                value, start, stop = values[0]
                offer(kind, 1 if total_line else 0, position, value, line, segment,
                      _minimum(segment, start, stop))
    # AF3: labels in a block, then their values in a block of the same length
    position = 0
    while position < len(lines):
        run = []
        while position < len(lines):
            found = _label_line(lines[position], folded_lines[position])
            if found is None:
                break
            following = lines[position + 1] if position + 1 < len(lines) else ""
            if following and not lines[position].endswith(":") and \
                    (following[0] == "(" or following[0].islower()) and \
                    _label_line(following, folded_lines[position + 1]) is not None:
                # AG1: a label broken over two lines ("Fizetendő" / "(bruttó):")
                joined = "%s %s" % (lines[position], following)
                both = _label_line(joined, _fold(joined))
                if both is not None:
                    run.append((position, both, joined))
                    position += 2
                    continue
            run.append((position, found, lines[position]))
            position += 1
        if not run:
            position += 1
            continue
        values = []
        while position + len(values) < len(lines) and \
                _label_line(lines[position + len(values)],
                            folded_lines[position + len(values)]) is None:
            values.append(lines[position + len(values)])
        count = len(values)
        values = [_minimum_line(line) or line for line in values]
        for at, label, kind, total, line in _pair(run, values, known):
            value = _value_of(kind, line)
            if value is None:
                continue
            if kind in _KINDS:
                offer(kind, 1 if total else 0, at, value, "%s %s" % (label, line), line,
                      isinstance(line, _Minimum))
            else:
                fields.setdefault(kind, line)
        position += count
    currency = state["currency"]
    if currency is None:
        money = _CURRENCY.search(str(text or ""))
        currency = _CURRENCY_NAMES.get(money.group(0).lower()) if money else None
    return {"picked": picked, "currency": currency, "fields": fields, "rates": rates,
            "minimum": minimum,
            "amounts": _Written((value, position) for position, line in enumerate(lines)
                                for value in _amounts(line) if value > 0),
            "lines": lines, "labelled": any(_LABEL.search(folded) for folded in folded_lines)}


def _paired(item, line):
    position, (kind, total, _), label = item
    return position, label, kind, total, line


def _pair(run, values, rates):
    """[(label position, label, kind, total, value line)] of a run of labels [(position,
    (kind, total, strict), label)] and the block of lines after it: the amounts as
    _pair_amounts finds them; the fields line up on the block's first date when a date
    label is in the run."""
    k = len(run)
    if k == 0:
        return []
    out = _pair_amounts(run, values, rates)
    named = [i for i, (_, (kind, _, _), _) in enumerate(run) if kind and kind not in _KINDS]
    if named and len(values) >= k:
        start = 0
        dated = next((i for i in named if run[i][1][0] == "date"), None)
        first_date = next((i for i, line in enumerate(values) if _date(line)), None)
        if dated is not None and first_date is not None and first_date >= dated and \
                first_date - dated + k <= len(values):
            start = first_date - dated
        out += [_paired(run[i], values[start + i]) for i in named]
    return out


def _pair_amounts(run, values, rates):
    """The amount labels of a run and their value lines. pdfminer may put a column header,
    a table column or a column of currencies among the values (AF3, AG1): of the block's
    amount lines, the last window whose net + VAT = gross (or whose VAT is the net × a
    rate) is theirs; without one, the amounts are the block's first lines when no amount
    follows them, else its last ones (a page's totals close it). Loose labels alone (a
    column header) pair only with a block of exactly their values."""
    entries = [item for item in run if item[1][0] in _KINDS]
    if not entries:
        return []
    amount_at = [j for j, line in enumerate(values) if _amount_line(line)]
    strict = [n for n, item in enumerate(entries) if item[1][2]]
    if not strict:
        if len(amount_at) != len(entries) or not all(
                _amount_line(line) or _CURRENCY_LINE.match(line) for line in values):
            return []
        return [_paired(item, values[j]) for item, j in zip(entries, amount_at)]
    core = entries[strict[0]:strict[-1] + 1]
    for labels in ([core, entries] if len(core) < len(entries) else [core]):
        window = _window(labels, values, amount_at, rates)
        if window is not None:
            return window
    block = list(values)
    while block and _CURRENCY_LINE.match(block[-1]):
        block.pop()
    k = len(core)
    if len(block) < k:
        return []
    if all(_amount_line(line) for line in block[:k]) and \
            not (len(block) > k and _amount_line(block[k])):
        return [_paired(item, block[n]) for n, item in enumerate(core)]
    if all(_amount_line(line) for line in block[-k:]):
        return [_paired(item, block[len(block) - k + n]) for n, item in enumerate(core)]
    return []


def _window(labels, values, amount_at, rates):
    """The labels paired with the last window of the block's amount lines whose amounts
    agree as a net, VAT and gross (_fits), else None."""
    k = len(labels)
    if len({item[1][0] for item in labels}) < 2 or len(amount_at) < k:
        return None
    for start in range(len(amount_at) - k, -1, -1):
        lines = [values[amount_at[start + n]] for n in range(k)]
        best = {}
        for n, (item, line) in enumerate(zip(labels, lines)):
            kind, total = item[1][0], item[1][1]
            key = (1 if total else 0, n)
            if kind not in best or key >= best[kind][0]:
                best[kind] = (key, _value_of(kind, line))
        found = {kind: value for kind, (_, value) in best.items()}
        if _fits(found.get("net"), found.get("vat"), found.get("gross"), rates):
            return [_paired(item, line) for item, line in zip(labels, lines)]
    return None


def _vat_like(net, vat, rates):
    """Is `vat` the `net` × one of `rates` (a VAT computed item by item is off by a
    rounding)?"""
    if net is None or vat is None or net <= 0 or vat <= 0:
        return False
    return any(abs(vat - net * rate / 100.0) <= max(TOLERANCE, vat * VAT_SLACK)
               for rate in rates)


def _fits(net, vat, gross, rates):
    """Do the amounts agree as a document's net, VAT and gross: net + VAT = gross; of two,
    the VAT (gross − net) is the net × one of `rates`."""
    if None not in (net, vat, gross):
        return abs(net + vat - gross) <= TOLERANCE and vat > 0
    if net is not None and gross is not None:
        return gross > net and _vat_like(net, gross - net, rates)
    if vat is not None and gross is not None:
        return gross > vat and _vat_like(gross - vat, vat, rates)
    if net is not None and vat is not None:
        return _vat_like(net, vat, rates)
    return False


class _Written(list):
    """The amounts a document writes [(value, line)], found by value in constant time."""

    def __init__(self, items):
        super().__init__(items)
        self.by_unit = {}
        for value, position in self:
            self.by_unit.setdefault(int(round(value)), []).append((value, position))


def _near(amounts, target):
    """The last (value, line) of `amounts` within TOLERANCE of `target`, else None."""
    found = None
    unit = int(round(target))
    for key in (unit - 1, unit, unit + 1):
        for value, position in amounts.by_unit.get(key, ()):
            if abs(value - target) <= TOLERANCE and (found is None or position >= found[1]):
                found = (value, position)
    return found


def _gross_for(net, vat, amounts, rates):
    """(gross, its line, VAT) of an amount the document writes that is the gross of `net`:
    net + `vat`, else net + a VAT it writes or net × a rate (the one with a written VAT,
    then the largest), else None."""
    if vat is not None:
        hit = _near(amounts, net + vat)
        return (hit[0], hit[1], vat) if hit and hit[0] > net else None
    best = None
    for value, position in amounts:
        if value <= net or not _vat_like(net, value - net, rates):
            continue
        written = _near(amounts, value - net)
        rank = (written is not None, value)
        if best is None or rank > best[0]:
            best = (rank, (value, position, written[0] if written else None))
    return best[1] if best else None


def _net_for(gross, amounts, rates):
    """(net, VAT) of an amount the document writes whose gross is `gross` (the one with a
    written VAT, then the largest), else None."""
    best = None
    for value, _ in amounts:
        if value >= gross or not _vat_like(value, gross - value, rates):
            continue
        written = _near(amounts, gross - value)
        rank = (written is not None, value)
        if best is None or rank > best[0]:
            best = (rank, (value, written[0] if written else None))
    return best[1] if best else None


def _triple(amounts, rates):
    """(net, VAT, gross, gross line) when the document's largest amount is the sum of two
    others it writes, one the other × a VAT rate (AG1: a net / VAT / gross table whose
    labels are column headers), else None."""
    if not amounts:
        return None
    top = max(value for value, _ in amounts)
    position = _near(amounts, top)[1]
    for net in sorted({value for value, _ in amounts if value < top}, reverse=True):
        vat = top - net
        if vat > net:
            break
        written = _near(amounts, vat)
        if written and _vat_like(net, written[0], rates):
            return net, written[0], top, position
    return None


_CURRENCY_LINE = re.compile(r"^%s\.?$" % _MONEY, re.IGNORECASE)


def _rate(token):
    try:
        value = float(token.replace(",", "."))
    except ValueError:
        return None
    return value if 0 < value < 100 else None


def _number_key(value):
    token = next((part for part in _dashes(value).split() if re.search(r"\d", part)), None)
    if token is None:
        return None, None
    token = token.strip(".,;:()[]")
    key = re.sub(r"[^0-9a-z]", "", _fold(token))
    return (token, key) if len(key) >= 3 else (None, None)


def _dashes(value):
    return re.sub("[\u00ad\u2010-\u2015\u2212]", "-", str(value or ""))


_MONTHS = ("januar", "februar", "marcius", "aprilis", "majus", "junius", "julius",
           "augusztus", "szeptember", "oktober", "november", "december")


def _date(value):
    """An ISO date of a written one ("2021.04.24.", "24.04.2021", "2021. április 24."),
    else None."""
    folded = _fold(_dashes(value))
    match = re.search(r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)", folded)
    if match:
        year, month, day = match.groups()
    else:
        match = re.search(r"(?<!\d)(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{4})", folded)
        if match:
            day, month, year = match.groups()
        else:
            match = re.search(r"(\d{4})\.?\s*(%s)\w*\.?\s*(\d{1,2})(?!\d)" % "|".join(_MONTHS),
                              folded)
            if not match:
                return None
            year, month, day = match.group(1), _MONTHS.index(match.group(2)) + 1, match.group(3)
    year, month, day = int(year), int(month), int(day)
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return "%04d-%02d-%02d" % (year, month, day)


def _customer(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()[:QUOTE_CHARS]
    key = re.sub(r"[^0-9a-z]+", " ", _fold(text)).strip()
    return (text, key) if key else (None, None)


_MONTH_WORDS = frozenset(_MONTHS + (
    "jan", "febr", "marc", "apr", "maj", "jun", "jul", "aug", "szept", "okt", "nov", "dec",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "december", "marz", "mai", "juni", "juli", "oktober", "dezember", "marts"))
_TOKEN = re.compile(r"[a-z0-9]+(?:[/_\-][a-z0-9]+)*")
_DATE_TOKEN = re.compile(r"\d{4}[/\-]\d{1,2}[/\-]\d{1,2}|\d{1,2}[/\-]\d{1,2}[/\-]\d{4}")
MIN_ID_DIGITS = 3


def _words(text):
    """AI20: what a document says, apart from how it writes its amounts and dates: its
    words (folded, two letters at least) without the amount labels ("BRUTTÓ LISTAÁR" or
    "NETTÓ LISTAÁR" is the same price list), the currencies and the month names, and its
    identifiers ("2021/16667/6", "BR-2021-0001", "NA150": letters or a separator with at
    least MIN_ID_DIGITS digits, a date aside). Plain numbers (amounts, quantities, days,
    phone numbers) are left out. A frozenset."""
    out = set()
    for token in _TOKEN.findall(_fold(_dashes(text))):
        if token.isdigit():
            continue
        if any(c.isdigit() for c in token):
            if sum(c.isdigit() for c in token) >= MIN_ID_DIGITS and \
                    not _DATE_TOKEN.fullmatch(token):
                out.add(token)
            continue
        if len(token) < 2 or token in _MONTH_WORDS or token in _CURRENCY_NAMES or \
                _LABEL.fullmatch(token):
            continue
        out.add(token)
    return frozenset(out)


def _is_id(token):
    return any(c.isdigit() for c in token)


def identify(fields, text):
    """{number, number_key, customer, customer_key, date, content, words}: what tells a
    document apart from another (AF3: its duplicates; AI20: words, what it says)."""
    number, number_key = _number_key(fields.get("number"))
    customer, customer_key = _customer(fields.get("customer"))
    content = hashlib.sha1(re.sub(r"\s+", " ", _fold(str(text or ""))).strip()
                           .encode("utf-8")).hexdigest()
    return {"number": number, "number_key": number_key, "customer": customer,
            "customer_key": customer_key, "date": _date(fields.get("date")),
            "content": content, "words": _words(text)}


def read(text):
    """{net, vat, gross, currency, check, quote, gross_from} of a document's text, None
    without an amount. `quote` is the line of the gross (else the net) amount, verbatim;
    a value written below its label is quoted with the label.

    The gross is the document's own gross line (AF3: "Fizetendő (bruttó)" and its
    variants). Where no label could be paired with it (AG1: a layout pdfminer takes
    apart), it is the amount the document writes that is its net + VAT, or its net × a
    VAT rate (gross_from: document_amount); without a net label, the document's largest
    amount when it is the sum of a net and a VAT it writes. Only without any of these
    is it computed, from the document's net and VAT, else from its net and the single
    VAT rate it writes (gross_from says which).

    AI1: a VAT it does not write is its gross − net where that is a VAT (vat_from says
    so), else the row does not agree (check); amounts written as a minimum ("-tól",
    "from") are added at their minimum (minimum: the gross, else the net, so added)."""
    return _read(text)[0]


def _read(text, usual=STANDARD_RATES):
    """(read()'s row or None, the document's fields); `usual`: the rates an amount is
    matched against when the document writes none."""
    scan = _scan(text, usual)
    picked, fields, rates, amounts = scan["picked"], scan["fields"], scan["rates"], \
        scan["amounts"]
    if not picked and not scan["labelled"]:
        return None, fields
    # an unlabelled amount matches the rate the document writes, else a usual one
    rated = sorted(rates) or list(usual)
    net, vat, gross = (picked[kind][2] if kind in picked else None
                       for kind in ("net", "vat", "gross"))
    gross_from = GROSS_DOCUMENT if gross is not None else None
    matched_at = None
    if None not in (net, vat, gross) and abs(net + vat - gross) > TOLERANCE:
        # AG1: a value paired with the wrong label; written amounts that agree with the
        # gross line (else with the net) win, else the mismatch stays marked
        found = _net_for(gross, amounts, rated)
        if found and found[1] is not None:
            net, vat = found
        else:
            hit = _gross_for(net, vat, amounts, rated)
            if hit:
                gross, matched_at, gross_from = hit[0], hit[1], GROSS_MATCHED
    elif None not in (net, gross) and vat is None and gross <= net:
        found = _net_for(gross, amounts, rated)
        hit = None if found else _gross_for(net, None, amounts, rated)
        if found:
            net, vat = found
        elif hit:
            gross, matched_at, gross_from, vat = hit[0], hit[1], GROSS_MATCHED, hit[2]
    if gross is None and net is not None:
        hit = _gross_for(net, vat, amounts, rated)
        if hit:
            gross, matched_at, gross_from = hit[0], hit[1], GROSS_MATCHED
            vat = vat if vat is not None else hit[2]
        elif vat is not None:
            gross, gross_from = _round(net + vat), GROSS_NET_VAT
        elif len(rates) == 1:
            gross, gross_from = _round(net * (1 + next(iter(rates)) / 100.0)), GROSS_RATE
    elif net is None and gross is not None:
        found = _net_for(gross, amounts, rated)
        if found:
            net, vat = found[0], vat if vat is not None else found[1]
    elif net is None and gross is None:
        found = _triple(amounts, rated)
        if found and (vat is None or abs(found[1] - vat) <= TOLERANCE):
            net, vat, gross, matched_at = found
            gross_from = GROSS_MATCHED
    at_least = _completed({kind: value[2] for kind, value in scan["minimum"].items()}, rates,
                          usual)
    if net is None and gross is None and not at_least:
        return None, fields
    vat_from = VAT_DOCUMENT if vat is not None else None
    if vat is None and gross_from is not None and None not in (net, gross) and \
            _vat_fits(net, gross - net, rates, usual):
        vat, vat_from = _round(gross - net), VAT_DERIVED
    check, added = None, None
    if gross_from in (GROSS_DOCUMENT, GROSS_MATCHED) and None not in (net, gross):
        # AI1: a VAT that is no gross − net of a rate is no VAT: the amounts disagree
        check = CHECK_OK if vat is not None and abs(net + vat - gross) <= TOLERANCE \
            else CHECK_OFF
    if at_least is False:
        # amounts written as a minimum that disagree: the document's total is not known
        check = CHECK_OFF
    elif at_least is not None:
        if net is None and gross is None:
            net, vat, gross = at_least
            gross_from = GROSS_DOCUMENT if gross is not None else None
            vat_from = VAT_DOCUMENT if vat is not None else None
            added = gross if gross is not None else net
        elif all((mine is None) == (more is None) for mine, more in
                 zip((net, vat, gross), at_least)):
            net, vat, gross = (None if mine is None else _round(mine + more)
                               for mine, more in zip((net, vat, gross), at_least))
            added = at_least[2] if at_least[2] is not None else at_least[0]
        else:
            # a minimum that cannot be added to the amounts the document gives: its total
            # is not known
            check = CHECK_OFF
    if matched_at is not None:
        quote = scan["lines"][matched_at]
    else:
        quote = (picked.get("gross") or picked.get("net") or picked.get("vat") or
                 scan["minimum"].get("gross") or scan["minimum"].get("net") or
                 scan["minimum"].get("vat"))[3]
    row = {"net": net, "vat": vat, "gross": gross, "currency": scan["currency"],
           "check": check, "quote": quote[:QUOTE_CHARS], "gross_from": gross_from,
           "vat_from": vat_from, "minimum": added, "rates": sorted(rates)}
    return row, fields


def _vat_fits(net, vat, written, usual=STANDARD_RATES):
    """AI1: is `vat` (a gross − net) the VAT of `net`: the net × a rate the document
    writes, else × a usual one; between the rates it writes when it writes several; 0
    when it writes no rate (a document exempt of VAT); a credit note's too."""
    if net < 0 and vat <= 0:
        net, vat = -net, -vat
    if net <= 0 or vat < 0:
        return False
    if vat == 0:
        return not written
    if _vat_like(net, vat, sorted(written) or usual):
        return True
    if len(written) > 1:
        share = vat * 100.0 / net
        return min(written) * (1 - VAT_SLACK) <= share <= max(written) * (1 + VAT_SLACK)
    return False


def _completed(found, rates, usual=STANDARD_RATES):
    """(net, VAT, gross) of the amounts a document writes as a minimum {kind: value}, the
    one it does not write computed from the two it does; None without a net or a gross;
    False when they disagree (net + VAT is not the gross, or the VAT is none of the net)."""
    net, vat, gross = (found.get(kind) for kind in ("net", "vat", "gross"))
    if None not in (net, vat, gross):
        if abs(net + vat - gross) > TOLERANCE:
            return False
    elif None not in (net, vat):
        if not _vat_fits(net, vat, rates, usual):
            return False
        gross = _round(net + vat)
    elif None not in (vat, gross):
        if not _vat_fits(gross - vat, vat, rates, usual):
            return False
        net = _round(gross - vat)
    elif None not in (net, gross):
        if not _vat_fits(net, gross - net, rates, usual):
            return False
        vat = _round(gross - net)
    if net is None and gross is None:
        return None
    return net, vat, gross


def _round(value):
    value = round(value, 2)
    return int(value) if float(value).is_integer() else value


def _is_table_file(path):
    return str(path or "").lower().endswith(TABLE_FORMATS)


def collect(files, rates=None):
    """The rows of `files` [(path, text, reason)]: `reason` is why a file has no text
    (None when it has some). Spreadsheets are left out. {"rows", "documents", "amounts"}:
    rows in COLUMNS + EXTRA order.

    `rates`: the administrator's VAT rates (a vat.RateTable). With a table, the rates of a
    document's country join the usual ones, its VAT rate is checked against the table on
    its date (rate_check) and the single standard rate it could be filled from is kept
    (fill_rate, used by tables()); without one, the documents alone."""
    table = rates if rates is not None and rates.configured else None
    rows, documents, amounts = [], 0, 0
    for path, text, reason in files:
        if _is_table_file(path):
            continue
        documents += 1
        if not str(text or "").strip():
            rows.append([path, None, None, None, None, None, UNREADABLE,
                         str(reason or "")[:QUOTE_CHARS] or None] + [None] * len(EXTRA))
            continue
        countries = table.countries(text) if table else []
        usual = STANDARD_RATES
        if countries:
            usual = tuple(sorted(set(STANDARD_RATES) | table.rates_of(countries),
                                 reverse=True))
        found, fields = _read(text, usual)
        ident = identify(fields, text)
        extra = [ident["number"], ident["customer"], ident["date"], None,
                 ident["number_key"], ident["customer_key"], ident["content"], None, None,
                 ident["words"], None, None, None, None]
        if found is None or (found["gross"] is None and found["net"] is None):
            rows.append([path, None, None, None, None, None, NO_AMOUNT, None] + extra)
            continue
        amounts += 1
        extra[3] = found["gross_from"]
        extra[EXTRA.index("vat_from")] = found["vat_from"]
        extra[EXTRA.index("minimum")] = found["minimum"]
        if table:
            _rated(extra, found, table, countries, ident["date"])
        rows.append([path, found["net"], found["vat"], found["gross"], found["currency"],
                     found["check"], READ, found["quote"]] + extra)
    return {"rows": rows, "documents": documents, "amounts": amounts}


def _rated(extra, found, table, countries, day):
    """The administrator's VAT rates on a document's row (`extra`, in place): the rate it
    writes (else its VAT of its net) and whether the table lists it for its country on its
    date (else today); the single standard rate a missing net or gross may be filled from."""
    day = day or vat_table.today()
    written = found["rates"]
    net, vat = found["net"], found["vat"]
    if found["vat_from"] not in (VAT_DOCUMENT, VAT_DERIVED):
        vat = None
    if written:
        shown = ", ".join("%g" % rate for rate in written)
    elif None not in (net, vat) and net:
        shown = "%g" % round(vat * 100.0 / net, 1)
    else:
        shown = None
    extra[EXTRA.index("vat_rate")] = shown
    extra[EXTRA.index("rate_check")] = table.check(countries, day, written=written, net=net,
                                                   vat=vat)
    if (found["net"] is None) != (found["gross"] is None) and not written:
        extra[EXTRA.index("fill_rate")] = table.fill_rate(countries, day)


def _at(name):
    return len(COLUMNS) + EXTRA.index(name)


def _field_of(row, name):
    index = _at(name)
    return row[index] if len(row) > index else None


def _same(row, other):
    """Why `row` repeats `other` (SAME_*), else None. See _match()."""
    found = _match(row, other)
    return found[1] if found and found[0] == COPY else None


def _alike(row, other):
    """Why `row` is like `other` without repeating it (OTHER_*), else None (AI20)."""
    found = _match(row, other)
    return found[1] if found and found[0] == SIMILAR else None


def _match(row, other):
    """(COPY, SAME_*) when `row` repeats `other`, (SIMILAR, OTHER_*) when it only looks
    like it, else None.

    A candidate (AF3, AG1) has the same number, the same customer, date and amount, the
    same text, or the same net and gross (to the unit, of MIN_SAME_AMOUNT at least,
    unless the two name different customers). AI20: it repeats the other only when it
    says the same: the same amounts, and one of them only adds to what the other says (a
    retailer's block, a "copy" stamp; _words()). Else it is a document of its own, listed
    as similar: the same number with other amounts, the same content under another
    identifier of its own (a calculation issued again as a new one), or other content
    with the same amounts (another colour or finish of the same offer)."""
    basis = _candidate(row, other)
    if basis is None:
        return None
    if basis == SAME_CONTENT:
        return COPY, basis
    if not _amounts_agree(row, other):
        return SIMILAR, OTHER_AMOUNTS
    relation = _relation(_field_of(row, "words"), _field_of(other, "words"))
    if relation is None:
        return COPY, basis
    return (COPY, basis) if relation == "same" else (SIMILAR, relation)


def _amounts_agree(row, other):
    if row[6] != READ and other[6] != READ:
        return True
    if row[6] != READ or other[6] != READ or row[4] != other[4]:
        return False
    for i in (1, 3):
        if (row[i] is None) != (other[i] is None) or \
                (row[i] is not None and abs(row[i] - other[i]) > TOLERANCE):
            return False
    return True


def _relation(words, other):
    """"same" when one of two documents' words (_words()) only adds to the other's,
    OTHER_NUMBER when they say the same but each writes an identifier of its own,
    OTHER_CONTENT otherwise; None when a document's words are not known."""
    if words is None or other is None:
        return None
    mine, theirs = words - other, other - words
    if not mine or not theirs:
        return "same"
    ids = [{token for token in side if _is_id(token)} for side in (mine, theirs)]
    said = [side - own for side, own in zip((mine, theirs), ids)]
    if not all(said) and all(ids):
        return OTHER_NUMBER
    return OTHER_CONTENT


def _candidate(row, other):
    """Why `row` may repeat `other` (SAME_*), else None: see _match()."""
    number = _field_of(row, "number_key")
    if number and number == _field_of(other, "number_key"):
        return SAME_NUMBER
    customer, date = _field_of(row, "customer_key"), _field_of(row, "date")
    if customer and date and row[6] == READ and other[6] == READ and \
            customer == _field_of(other, "customer_key") and \
            date == _field_of(other, "date") and row[4] == other[4]:
        amount = (3, 1) if row[3] is not None and other[3] is not None else (1,)
        if all(row[i] is not None and abs(row[i] - other[i]) <= TOLERANCE for i in amount):
            return SAME_CUSTOMER
    content = _field_of(row, "content")
    if content and content == _field_of(other, "content"):
        return SAME_CONTENT
    if row[6] == READ and other[6] == READ and row[4] == other[4] and \
            row[1] is not None and other[1] is not None and row[1] >= MIN_SAME_AMOUNT and \
            abs(row[1] - other[1]) <= TOLERANCE and \
            (row[3] is None) == (other[3] is None) and \
            (row[3] is None or abs(row[3] - other[3]) <= TOLERANCE) and \
            not (customer and _field_of(other, "customer_key") and
                 customer != _field_of(other, "customer_key")):
        return SAME_AMOUNTS
    return None


_COPY_NAME = re.compile(r"\s*(?:\(\d+\)|[-_ ]+(?:masolat|copy|kopie|kopi)(?:\s*\(\d+\))?)"
                        r"(?=\.[^./\\]*$|$)")


def _first_order(path):
    """A group's order: a file named as a copy ("x (1).pdf", "x - Másolat.pdf") after
    its original, else by path."""
    text = str(path or "")
    plain = _COPY_NAME.sub("", _fold(text))
    return (plain, plain != _fold(text), text)


def duplicates(rows):
    """The documents that repeat another (AF3): the same number, the same customer, date
    and amount, the same text, or (AG1) the same net and gross, and (AI20) saying the
    same (_match()). [[(row index, basis)]], one list a group; its first entry, the first
    document by path, has the basis FIRST."""
    return _groups(rows, [i for i, row in enumerate(rows) if row[6] != UNREADABLE], _same,
                   SAME_CONTENT)


def similar(rows, groups=None):
    """AI20: the documents that only look like another (_match(): another colour or
    finish with the same amounts, a calculation issued again under a number of its own,
    the same number with other amounts), each a document of its own; a duplicate
    (`groups`, duplicates()'s) is left to its first. [[(row index, basis)]] as
    duplicates()'s."""
    groups = duplicates(rows) if groups is None else groups
    copies = {i for group in groups for i, basis in group if basis != FIRST}
    return _groups(rows, [i for i, row in enumerate(rows)
                          if row[6] != UNREADABLE and i not in copies], _alike, OTHER_CONTENT)


def _groups(rows, candidates, test, fallback):
    parent = {i: i for i in candidates}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    buckets = {}
    for i in candidates:
        row = rows[i]
        keys = []
        if _field_of(row, "number_key"):
            keys.append(("n", _field_of(row, "number_key")))
        if _field_of(row, "customer_key") and _field_of(row, "date") and row[6] == READ:
            keys.append(("c", _field_of(row, "customer_key"), _field_of(row, "date")))
        if _field_of(row, "content"):
            keys.append(("t", _field_of(row, "content")))
        if row[6] == READ and row[1] is not None and row[1] >= MIN_SAME_AMOUNT:
            keys.append(("a", row[4], int(round(row[1]))))
        for key in keys:
            for j in buckets.get(key, []):
                if test(row, rows[j]):
                    parent[root(i)] = root(j)
            buckets.setdefault(key, []).append(i)
    groups = {}
    for i in candidates:
        groups.setdefault(root(i), []).append(i)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda i: _first_order(rows[i][0]) + (i,))
        group = [(members[0], FIRST)]
        for i in members[1:]:
            basis = next((b for b in (test(rows[i], rows[j]) for j in members if j != i)
                          if b), fallback)
            group.append((i, basis))
        out.append(group)
    out.sort(key=lambda group: str(rows[group[0][0]][0]))
    return out


def identified(rows):
    """Can the documents be told apart: does at least MIN_SHARE of those with an amount
    write a number, or a customer and a date?"""
    read_rows = [row for row in rows if row[6] == READ]
    if not read_rows:
        return False
    known = sum(1 for row in read_rows if _field_of(row, "number_key") or
                (_field_of(row, "customer_key") and _field_of(row, "date")))
    return known >= MIN_SHARE * len(read_rows)


def of_pack(pack):
    """collect()'s input of a work pack (workpack.WorkPack): its files, with the reason
    of one that has no text, and the files it left out of the batch."""
    files = [(f.path, f.text if f.status == "ready" else "", f.reason) for f in pack.files]
    files += [(item.get("path"), "", item.get("reason")) for item in pack.skipped or []
              if isinstance(item, dict) and item.get("path")]
    return files


def add(found, more):
    """Two collect() results as one (the batches of a run)."""
    if not found:
        return more
    return {"rows": found["rows"] + more["rows"],
            "documents": found["documents"] + more["documents"],
            "amounts": found["amounts"] + more["amounts"]}


def worth(found):
    """Do the documents write amounts the task can count on: enough of them, and at least
    MIN_SHARE of those with text?"""
    with_text = sum(1 for row in found["rows"] if row[6] != UNREADABLE)
    return found["amounts"] >= MIN_DOCUMENTS and found["amounts"] >= MIN_SHARE * with_text


# -- the result tables ----------------------------------------------------------------

LABELS = {
    "documents": ("Amounts of the documents", "A dokumentumok összegei",
                  "Dokumenternes beløb", "Beträge der Dokumente"),
    "summary": ("Count and totals of the documents", "A dokumentumok darabszáma és összegei",
                "Dokumenternes antal og summer", "Anzahl und Summen der Dokumente"),
    "missing_list": ("Files that could not be processed", "Nem feldolgozható fájlok",
                     "Filer, der ikke kunne behandles", "Nicht verarbeitbare Dateien"),
    "document": ("Document", "Dokumentum", "Dokument", "Dokument"),
    "net": ("Net", "Nettó", "Netto", "Netto"),
    "vat": ("VAT", "ÁFA", "Moms", "MwSt."),
    "gross": ("Gross", "Bruttó", "Brutto", "Brutto"),
    "currency": ("Currency", "Pénznem", "Valuta", "Währung"),
    "check": ("Net + VAT = gross", "Nettó + ÁFA = bruttó", "Netto + moms = brutto",
              "Netto + MwSt. = Brutto"),
    "status": ("Status", "Állapot", "Status", "Status"),
    "quote": ("Quote", "Idézet", "Citat", "Zitat"),
    "reason": ("Reason", "Ok", "Årsag", "Grund"),
    "files": ("Documents", "Dokumentumok", "Dokumenter", "Dokumente"),
    "with_amount": ("With an amount", "Összeggel", "Med beløb", "Mit Betrag"),
    "without_amount": ("Without an amount", "Összeg nélkül", "Uden beløb", "Ohne Betrag"),
    "not_processed": ("Not processable", "Nem feldolgozható", "Kan ikke behandles",
                      "Nicht verarbeitbar"),
    "net_total": ("Net total", "Nettó összesen", "Netto i alt", "Netto gesamt"),
    "vat_total": ("VAT total", "ÁFA összesen", "Moms i alt", "MwSt. gesamt"),
    "gross_total": ("Gross total", "Bruttó összesen", "Brutto i alt", "Brutto gesamt"),
    "checks_off": ("Net + VAT ≠ gross", "Nettó + ÁFA ≠ bruttó", "Netto + moms ≠ brutto",
                   "Netto + MwSt. ≠ Brutto"),
    "gross_computed": ("Gross computed", "Számolt bruttó", "Beregnet brutto",
                       "Berechnetes Brutto"),
    "duplicates": ("Duplicates", "Ismétlődések", "Dubletter", "Duplikate"),
    "net_unique": ("Net total without duplicates", "Nettó összesen ismétlődések nélkül",
                   "Netto i alt uden dubletter", "Netto gesamt ohne Duplikate"),
    "gross_unique": ("Gross total without duplicates", "Bruttó összesen ismétlődések nélkül",
                     "Brutto i alt uden dubletter", "Brutto gesamt ohne Duplikate"),
    "duplicate_list": ("Duplicate documents", "Ismétlődő dokumentumok", "Dublerede dokumenter",
                       "Doppelte Dokumente"),
    "group": ("Group", "Csoport", "Gruppe", "Gruppe"),
    "basis": ("Matched on", "Egyezés alapja", "Match på", "Übereinstimmung"),
    "occurrence": ("Occurrence", "Előfordulás", "Forekomst", "Vorkommen"),
    "number": ("Number", "Szám", "Nummer", "Nummer"),
    "customer": ("Customer", "Ügyfél", "Kunde", "Kunde"),
    "date": ("Date", "Dátum", "Dato", "Datum"),
    "gross_from": ("Gross from", "Bruttó forrása", "Brutto fra", "Brutto aus"),
    "vat_from": ("VAT from", "ÁFA forrása", "Moms fra", "MwSt. aus"),
    "minimum": ("Of it, at least (\u201cfrom\u201d amounts)",
                "Ebből legalább (\u201e-tól\u201d összegek)",
                "Heraf mindst (\u00bbfra\u00ab-beløb)",
                "Davon mindestens (\u201eab\u201c-Beträge)"),
    "open_totals": ("With \u201cfrom\u201d amounts", "\u201e-tól\u201d összeggel",
                    "Med \u00bbfra\u00ab-beløb", "Mit \u201eab\u201c-Beträgen"),
    VAT_DOCUMENT: ("the document's VAT line", "a dokumentum ÁFA-sora", "dokumentets momslinje",
                   "MwSt.-Zeile des Dokuments"),
    VAT_DERIVED: ("gross − net", "bruttó − nettó", "brutto − netto", "Brutto − Netto"),
    GROSS_DOCUMENT: ("the document's gross line", "a dokumentum bruttó sora",
                     "dokumentets bruttolinje", "Bruttozeile des Dokuments"),
    GROSS_NET_VAT: ("net + VAT", "nettó + ÁFA", "netto + moms", "Netto + MwSt."),
    GROSS_RATE: ("net × the document's VAT rate", "nettó × a dokumentum ÁFA-kulcsa",
                 "netto × dokumentets momssats", "Netto × MwSt.-Satz des Dokuments"),
    GROSS_MATCHED: ("an amount of the document (net + VAT)",
                    "a dokumentum összege (nettó + ÁFA szerint azonosítva)",
                    "et beløb i dokumentet (netto + moms)",
                    "ein Betrag des Dokuments (Netto + MwSt.)"),
    GROSS_COMMON: ("net × the VAT rate of the other documents",
                   "nettó × a többi dokumentum közös ÁFA-kulcsa",
                   "netto × de øvrige dokumenters momssats",
                   "Netto × gemeinsamer MwSt.-Satz der übrigen Dokumente"),
    FROM_ADMIN: ("the administrator's VAT rate for the country and date",
                 "az admin által beállított ÁFA-kulcs (ország és dátum szerint)",
                 "administratorens momssats for land og dato",
                 "vom Administrator festgelegter MwSt.-Satz für Land und Datum"),
    "net_from": ("Net from", "Nettó forrása", "Netto fra", "Netto aus"),
    "net_computed": ("Net computed", "Számolt nettó", "Beregnet netto", "Berechnetes Netto"),
    "vat_rate": ("VAT rate (%)", "ÁFA-kulcs (%)", "Momssats (%)", "MwSt.-Satz (%)"),
    "rate_check": ("VAT rate in the administrator's table",
                   "ÁFA-kulcs az admin kulcstáblájában",
                   "Momssats i administratorens tabel",
                   "MwSt.-Satz in der Tabelle des Administrators"),
    "rates_off": ("VAT rate not in the table", "Táblában nem szereplő ÁFA-kulcs",
                  "Momssats ikke i tabellen", "MwSt.-Satz nicht in der Tabelle"),
    "rate_" + vat_table.RATE_OK: ("listed", "szerepel", "findes", "enthalten"),
    "rate_" + vat_table.RATE_OFF: ("not listed", "nem szerepel", "findes ikke",
                                   "nicht enthalten"),
    "rate_" + vat_table.RATE_UNCHECKED: ("not checked (country or rate unknown)",
                                         "nem ellenőrzött (ismeretlen ország vagy kulcs)",
                                         "ikke kontrolleret (ukendt land eller sats)",
                                         "nicht geprüft (Land oder Satz unbekannt)"),
    SAME_NUMBER: ("same number", "azonos szám", "samme nummer", "gleiche Nummer"),
    SAME_CUSTOMER: ("same customer, date and amount", "azonos ügyfél, dátum és összeg",
                    "samme kunde, dato og beløb", "gleicher Kunde, Datum und Betrag"),
    SAME_CONTENT: ("same text", "azonos szöveg", "samme tekst", "gleicher Text"),
    # Reached only when the words of the two documents agree too (_match()).
    SAME_AMOUNTS: ("same net and gross, same wording", "azonos nettó és bruttó összeg, azonos tartalom",
                   "samme netto- og bruttobeløb, samme indhold",
                   "gleicher Netto- und Bruttobetrag, gleicher Inhalt"),
    "similar_list": ("Similar documents (not duplicates, counted)",
                     "Hasonló dokumentumok (nem ismétlődések, beszámítva)",
                     "Lignende dokumenter (ikke dubletter, medregnet)",
                     "Ähnliche Dokumente (keine Duplikate, mitgezählt)"),
    OTHER_CONTENT: ("same amounts, other content", "azonos összeg, eltérő tartalom",
                    "samme beløb, andet indhold", "gleiche Beträge, anderer Inhalt"),
    OTHER_NUMBER: ("same content, a number of its own", "azonos tartalom, saját számmal",
                   "samme indhold, eget nummer", "gleicher Inhalt, eigene Nummer"),
    OTHER_AMOUNTS: ("same number, other amounts", "azonos szám, eltérő összeg",
                    "samme nummer, andre beløb", "gleiche Nummer, andere Beträge"),
    "no_duplicates": ("No document repeats another (compared on number, customer + date + "
                      "amount, net and gross, text)",
                      "Nincs ismétlődő dokumentum (összevetve: szám, ügyfél + dátum + összeg, "
                      "nettó és bruttó összeg, szöveg)",
                      "Intet dokument gentager et andet (sammenlignet på nummer, kunde + dato "
                      "+ beløb, netto og brutto, tekst)",
                      "Kein Dokument wiederholt ein anderes (verglichen nach Nummer, Kunde + "
                      "Datum + Betrag, Netto und Brutto, Text)"),
    FIRST: ("first", "első", "første", "erstes"),
    COPY: ("duplicate", "ismétlődés", "dublet", "Duplikat"),
    READ: ("read", "kiolvasva", "læst", "gelesen"),
    NO_AMOUNT: ("no labelled amount", "nincs címkézett összeg", "intet mærket beløb",
                "kein beschrifteter Betrag"),
    UNREADABLE: ("no text (scanned?)", "nincs szöveg (szkennelt?)", "ingen tekst (scannet?)",
                 "kein Text (gescannt?)"),
    CHECK_OK: ("ok", "rendben", "ok", "ok"),
    CHECK_OFF: ("differs", "eltér", "afviger", "weicht ab"),
}
_LANGS = ("en", "hu", "da", "de")
_LANG_NAMES = {"english": "en", "hungarian": "hu", "magyar": "hu", "danish": "da",
               "dansk": "da", "german": "de", "deutsch": "de"}


def _lang(value):
    text = str(value or "").strip().lower()
    return text if text in _LANGS else _LANG_NAMES.get(text, "en")


def label(key, lang):
    return LABELS[key][_LANGS.index(_lang(lang))]


def _table(name, keys, labels, rows, step):
    return {"name": name, "table": None, "origin": "plan", "step": step, "columns": labels,
            "sourced": [False] * len(keys), "keys": keys, "formats": None, "rows": rows,
            "merged": "code"}


def common_rate(rows):
    """AG1: the VAT rate (percent, to 0.1) every document with a net and a gross of its
    own agrees on, when at least MIN_DOCUMENTS do; else None (none, or two rates)."""
    found = set()
    count = 0
    for row in rows:
        if row[6] == READ and row[1] and row[3] and row[1] > 0 and \
                _field_of(row, "gross_from") in (GROSS_DOCUMENT, GROSS_MATCHED):
            found.add(round((row[3] / float(row[1]) - 1) * 100, 1))
            count += 1
    if count < MIN_DOCUMENTS or len(found) != 1:
        return None
    rate = next(iter(found))
    return rate if 0 < rate < 100 else None


def _with_common_rate(rows):
    """The rows, a document with a net and no gross given the net × the common rate (the
    last resort, its source says so); the rows themselves are not changed."""
    rate = common_rate(rows)
    if rate is None:
        return rows
    out = []
    for row in rows:
        if row[6] == READ and row[1] is not None and row[3] is None:
            row = list(row)
            row[3] = _round(row[1] * (1 + rate / 100.0))
            row[_at("gross_from")] = GROSS_COMMON
            if row[2] is None:
                row[2] = _round(row[3] - row[1])
                row[_at("vat_from")] = VAT_DERIVED
        out.append(row)
    return out


def _with_admin_rate(rows):
    """The rows, a document with only a net (or only a gross) given the other from the
    single standard rate the administrator set for its country and date (fill_rate, the
    last resort after the documents' common rate; its source says so); the rows
    themselves are not changed."""
    out = []
    for row in rows:
        rate = _field_of(row, "fill_rate")
        if row[6] == READ and rate and (row[1] is None) != (row[3] is None):
            row = list(row) + [None] * (len(COLUMNS) + len(EXTRA) - len(row))
            if row[3] is None:
                row[3] = _round(row[1] * (1 + rate / 100.0))
                row[_at("gross_from")] = FROM_ADMIN
            else:
                row[1] = _round(row[3] / (1 + rate / 100.0))
                row[_at("net_from")] = FROM_ADMIN
            if row[2] is None:
                row[2] = _round(row[3] - row[1])
                row[_at("vat_from")] = FROM_ADMIN
        out.append(row)
    return out


def compared(rows):
    """Could the documents be compared for their duplicates: told apart by a number or a
    customer and a date (identified), or by their amounts (AG1)?"""
    return identified(rows) or any(row[6] == READ and row[1] is not None for row in rows)


_ASKS_DUPLICATES = re.compile(
    r"(?:ismetl|duplik|duplicat|dublet|doppel|ketszer|tobbszor|tobb\s+peldany|twice"
    r"|more\s+than\s+once|repeat|to\s+gange|flere\s+gange|zweimal|mehrfach)")


def asks_duplicates(request):
    """Does the request ask about repeated documents (EN, HU, DA, DE)?"""
    return bool(_ASKS_DUPLICATES.search(_fold(str(request or ""))))


def tables(rows, lang, duplicates_asked=False):
    """The result tables of the documents' rows (collect()'s, every batch's together):
    their count and totals, also without the duplicates, every document's amounts, the
    duplicates (AF3), the files that could not be processed. Computed by the code; a
    currency of its own is summed apart, a document without one counts in the single
    currency the others write (AG1). The duplicates' table is there whenever the request
    asks about them (duplicates_asked), saying so when there is none (AG1)."""
    def worded(value):
        return label(value, lang) if value in LABELS else value
    summary_keys = ["currency", "documents", "with_amount", "without_amount",
                    "not_processed", "net_total", "vat_total", "gross_total", "checks_off",
                    "gross_computed", "open_totals", "duplicates", "net_unique",
                    "gross_unique"]
    rows = _with_admin_rate(_with_common_rate(rows))
    # the administrator's VAT rates (vat.py): their columns only where a rate was checked
    rated = any(_field_of(row, "rate_check") for row in rows)
    net_filled = any(_field_of(row, "net_from") for row in rows)
    groups = duplicates(rows)
    copies = {i for group in groups for i, basis in group if basis != FIRST}
    checked = compared(rows) or bool(groups)
    written = {row[4] for row in rows if row[6] == READ and row[4] is not None}
    by_currency = {}
    for index, row in enumerate(rows):
        if row[6] == READ:
            currency = row[4] if row[4] is not None or len(written) != 1 \
                else next(iter(written))
            by_currency.setdefault(currency, []).append(index)
    counts = {status: sum(1 for row in rows if row[6] == status)
              for status in (READ, NO_AMOUNT, UNREADABLE)}
    summary = []
    for currency in sorted(by_currency, key=lambda c: (c is None, str(c))):
        group = by_currency[currency]

        def total(column, members):
            values = [rows[i][column] for i in members if rows[i][column] is not None]
            if not values:
                return None
            value = round(sum(values), 2)
            return int(value) if float(value).is_integer() else value
        unique = [i for i in group if i not in copies]
        repeated = sum(1 for i in group if i in copies)
        # AI1: the VAT total is the documents' VAT, never a part of it
        vat_known = all(rows[i][2] is not None for i in group
                        if rows[i][1] is not None and rows[i][3] is not None)
        summary.append([currency, len(rows), len(group), counts[NO_AMOUNT],
                        counts[UNREADABLE], total(1, group),
                        total(2, group) if vat_known else None,
                        total(3, group),
                        sum(1 for i in group if rows[i][5] == CHECK_OFF),
                        sum(1 for i in group if _field_of(rows[i], "gross_from")
                            not in (None, GROSS_DOCUMENT, GROSS_MATCHED)),
                        sum(1 for i in group if _field_of(rows[i], "minimum") is not None),
                        repeated if checked else None,
                        total(1, unique) if checked else None,
                        total(3, unique) if checked else None])
        if net_filled:
            summary[-1].append(sum(1 for i in group if _field_of(rows[i], "net_from")))
        if rated:
            summary[-1].append(sum(1 for i in group if _field_of(rows[i], "rate_check")
                                   == vat_table.RATE_OFF))
    if net_filled:
        summary_keys.append("net_computed")
    if rated:
        summary_keys.append("rates_off")
    if not summary:
        summary.append([None, len(rows), 0, counts[NO_AMOUNT], counts[UNREADABLE],
                        None, None, None, 0, 0, 0, None, None, None] +
                       [0] * (len(summary_keys) - 14))
    out = [_table(label("summary", lang), summary_keys,
                  [label("files" if key == "documents" else key, lang)
                   for key in summary_keys], summary,
                  "document_amount_totals")]
    detail_keys = ["document", "number", "customer", "date", "net", "vat", "gross",
                   "gross_from", "vat_from", "currency", "check", "minimum", "status",
                   "quote"]
    detail = [[row[0], _field_of(row, "number"), _field_of(row, "customer"),
               _field_of(row, "date"), row[1], row[2], row[3],
               worded(_field_of(row, "gross_from")) if _field_of(row, "gross_from") else None,
               worded(_field_of(row, "vat_from")) if _field_of(row, "vat_from") else None,
               row[4], worded(row[5]) if row[5] else None, _field_of(row, "minimum"),
               worded(row[6]), row[7]]
              for row in rows]
    if net_filled:
        detail_keys.insert(7, "net_from")
        for line, row in zip(detail, rows):
            line.insert(7, worded(_field_of(row, "net_from")) if _field_of(row, "net_from")
                        else None)
    if rated:
        at = detail_keys.index("check") + 1
        detail_keys[at:at] = ["vat_rate", "rate_check"]
        for line, row in zip(detail, rows):
            line[at:at] = [_field_of(row, "vat_rate"),
                           worded("rate_" + _field_of(row, "rate_check"))
                           if _field_of(row, "rate_check") else None]
    out.append(_table(label("documents", lang), detail_keys,
                      [label(key, lang) for key in detail_keys], detail, TABLE))
    if groups or duplicates_asked:
        listed = [] if groups else [[None, label("no_duplicates", lang)] + [None] * 7]
        for number, group in enumerate(groups, 1):
            for i, basis in group:
                row = rows[i]
                listed.append([number, row[0], worded(basis) if basis != FIRST else None,
                               _field_of(row, "number"), _field_of(row, "customer"),
                               _field_of(row, "date"), row[1], row[3],
                               worded(FIRST if basis == FIRST else COPY)])
        keys = ["group", "document", "basis", "number", "customer", "date", "net", "gross",
                "occurrence"]
        out.append(_table(label("duplicate_list", lang), keys,
                          [label(key, lang) for key in keys], listed,
                          "document_duplicates"))
    alike = similar(rows, groups)
    if alike:
        listed = []
        for number, group in enumerate(alike, 1):
            for i, basis in group:
                row = rows[i]
                listed.append([number, row[0], worded(basis) if basis != FIRST else None,
                               _field_of(row, "number"), _field_of(row, "customer"),
                               _field_of(row, "date"), row[1], row[3]])
        keys = ["group", "document", "basis", "number", "customer", "date", "net", "gross"]
        out.append(_table(label("similar_list", lang), keys,
                          [label(key, lang) for key in keys], listed, "document_similar"))
    missing = [[row[0], worded(row[6])] for row in rows if row[6] != READ]
    if missing:
        out.append(_table(label("missing_list", lang), ["document", "reason"],
                          [label("document", lang), label("reason", lang)], missing,
                          "document_amount_missing"))
    return out
