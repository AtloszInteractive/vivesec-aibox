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
- of several, the one on a line of a total ("Bruttó összesen", "Total incl.
  VAT", "Gesamtbetrag") wins, else the last one;
- the gross is the document's own gross line ("Fizetendő (bruttó)"); only
  without one is it net + VAT, else net × the single VAT rate the document
  writes, never an assumed rate;
- net + VAT = gross is checked (to 1 unit), the row says so.

The number, customer and date a document writes tell its duplicates (AF3): the
same number, the same customer, date and amount, or the same text.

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

TABLE = "document_amounts"
COLUMNS = ["document", "net", "vat", "gross", "currency", "check", "status", "quote"]
# a row's further fields, after COLUMNS (AF3)
EXTRA = ["number", "customer", "date", "gross_from", "number_key", "customer_key", "content"]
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
                       r"(?![^\W\d_])", re.IGNORECASE)
_CURRENCY_NAMES = {"ft": "HUF", "huf": "HUF", "eur": "EUR", "euro": "EUR", "€": "EUR",
                   "dkk": "DKK", "kr": "DKK", "usd": "USD", "$": "USD", "chf": "CHF",
                   "gbp": "GBP", "£": "GBP"}
_MONEY = r"(?:ft|huf|eur|euro|€|dkk|kr|usd|\$|chf|gbp|£)"
# a line that is one amount only: the value of a label written above it
_AMOUNT_LINE = re.compile(r"^(?:%s\.?\s*)?[-\u2212]?\d[\d \u00a0\u202f\u2009.,']*(?:,-|\.-)?\s*"
                          r"(?:%s)?\.?\s*$" % (_MONEY, _MONEY), re.IGNORECASE)
# Folded field labels followed by a colon: what tells a document apart (AF3).
_FIELD = re.compile(
    r"(?:^|(?<=[\s\-\u2013|,;(]))(?:"
    r"(?P<number>(?:kalkulacio|ajanlat|arajanlat|bizonylat|szamla|megrendeles|rendeles"
    r"|szerzodes)\s*(?:szama|sorszama|azonositoja)"
    r"|(?:ajanlat|kalkulacio|szamla|bizonylat|megrendeles)szam"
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
GROSS_DOCUMENT, GROSS_NET_VAT, GROSS_RATE = "document_gross", "net_vat", "vat_rate"
SAME_NUMBER, SAME_CUSTOMER, SAME_CONTENT = ("same_number", "same_customer_date_amount",
                                            "same_content")
FIRST, COPY = "first", "copy"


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


def _amounts(segment):
    """The amounts written in `segment`, in order; a percentage is none."""
    found = []
    for match in _NUMBER.finditer(segment):
        after = segment[match.end():match.end() + 3].lstrip()
        if after.startswith("%"):
            continue
        try:
            found.append(to_amount(match.group(0)))
        except ValueError:
            continue
    return found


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
    after the labels). Returns (kind or None, total line), else None."""
    if len(line) > LABEL_CHARS or _amounts(line):
        return None
    field = _field(folded)
    if field is not None:
        return (field[0], False) if not line[field[1]:].strip(" :\t") else None
    labels = _labels(folded)
    total = bool(_TOTAL.search(folded))
    if labels and (line.endswith(":") or total):
        return labels[-1][0], total
    if line.endswith(":") and not re.search(r"\d", line):
        return None, False
    return None


def _value_of(kind, line):
    """The value a paired line gives a label of `kind`: an amount line holds a single
    amount and its currency only; a field takes the line as it is."""
    if kind in _KINDS:
        if not _AMOUNT_LINE.match(line):
            return None
        values = _amounts(line)
        return values[0] if len(values) == 1 else None
    return line


def _scan(text):
    """The labelled amounts and fields of a text: ({kind: (rank, position, value, quote)},
    currency, {field: value}, VAT rates)."""
    lines = [line.strip() for line in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    folded_lines = [_fold(line) for line in lines]
    picked, fields, state = {}, {}, {"currency": None}

    def offer(kind, rank, position, value, quote, segment):
        money = _CURRENCY.search(segment)
        if money and state["currency"] is None:
            state["currency"] = _CURRENCY_NAMES.get(money.group(0).lower())
        # a total line wins; of equals, the last one
        old = picked.get(kind)
        if old is None or (rank, position) >= (old[0], old[1]):
            picked[kind] = (rank, position, value, quote[:QUOTE_CHARS])

    for position, (line, folded) in enumerate(zip(lines, folded_lines)):
        field = _field(folded)
        if field is not None and line[field[1]:].strip(" :\t"):
            fields.setdefault(field[0], line[field[1]:].strip(" :\t"))
        labels = _labels(folded)
        total_line = bool(_TOTAL.search(folded))
        for index, (kind, _, label_end) in enumerate(labels):
            end = labels[index + 1][1] if index + 1 < len(labels) else len(line)
            segment = line[label_end:end]
            values = _amounts(segment)
            if values:
                offer(kind, 1 if total_line else 0, position, values[0], line, segment)
    # AF3: labels in a block, then their values in a block of the same length
    position = 0
    while position < len(lines):
        run = []
        while position < len(lines):
            found = _label_line(lines[position], folded_lines[position])
            if found is None:
                break
            run.append((position, found))
            position += 1
        if not run:
            position += 1
            continue
        values = []
        while position + len(values) < len(lines) and \
                _label_line(lines[position + len(values)],
                            folded_lines[position + len(values)]) is None:
            values.append(lines[position + len(values)])
        for at, kind, total, line in _pair(run, values):
            value = _value_of(kind, line)
            if value is None:
                continue
            if kind in _KINDS:
                offer(kind, 1 if total else 0, at, value, "%s %s" % (lines[at], line), line)
            else:
                fields.setdefault(kind, line)
        position += len(values)
    rates = {_rate(match.group("a") or match.group("b"))
             for match in _RATE.finditer("\n".join(folded_lines))}
    return picked, state["currency"], fields, rates - {None}


def _pair(run, values):
    """[(label position, kind, total, value line)] of a run of labels [(position, (kind,
    total))] and the block of lines after it. pdfminer may put a column header or a
    table column between them: the amounts are the block's first lines when no amount
    follows them, else its last ones (a page's totals close it); the fields line up on
    the block's first date when a date label is in the run."""
    k = len(run)
    if k == 0 or len(values) < k:
        return []
    out = []
    amounts = [i for i, (_, (kind, _)) in enumerate(run) if kind in _KINDS]
    if amounts:
        start = None
        if all(_AMOUNT_LINE.match(line) for line in values[:k]) and \
                not (len(values) > k and _AMOUNT_LINE.match(values[k])):
            start = 0
        elif all(_AMOUNT_LINE.match(line) for line in values[-k:]):
            start = len(values) - k
        if start is not None:
            out += [(run[i][0], run[i][1][0], run[i][1][1], values[start + i])
                    for i in amounts]
    named = [i for i, (_, (kind, _)) in enumerate(run) if kind and kind not in _KINDS]
    if named:
        start = 0
        dated = next((i for i in named if run[i][1][0] == "date"), None)
        first_date = next((i for i, line in enumerate(values) if _date(line)), None)
        if dated is not None and first_date is not None and first_date >= dated and \
                first_date - dated + k <= len(values):
            start = first_date - dated
        out += [(run[i][0], run[i][1][0], run[i][1][1], values[start + i]) for i in named]
    return out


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


def identify(fields, text):
    """{number, number_key, customer, customer_key, date, content}: what tells a document
    apart from another (AF3: its duplicates)."""
    number, number_key = _number_key(fields.get("number"))
    customer, customer_key = _customer(fields.get("customer"))
    content = hashlib.sha1(re.sub(r"\s+", " ", _fold(str(text or ""))).strip()
                           .encode("utf-8")).hexdigest()
    return {"number": number, "number_key": number_key, "customer": customer,
            "customer_key": customer_key, "date": _date(fields.get("date")),
            "content": content}


def read(text):
    """{net, vat, gross, currency, check, quote, gross_from} of a document's text, None
    without a labelled amount. `quote` is the line of the gross (else the net) amount,
    verbatim; a value written below its label is quoted with the label.

    The gross is the document's own gross line (AF3: "Fizetendő (bruttó)" and its
    variants); only without one is it computed, from the document's net and VAT, else
    from its net and the single VAT rate it writes (gross_from says which)."""
    return _read(text)[0]


def _read(text):
    """(read()'s row or None, the document's fields)."""
    picked, currency, fields, rates = _scan(text)
    if not picked:
        return None, fields
    row = {kind: picked[kind][2] if kind in picked else None for kind in _KINDS}
    net, vat, gross = row["net"], row["vat"], row["gross"]
    gross_from = GROSS_DOCUMENT if gross is not None else None
    if gross is None and net is not None:
        if vat is not None:
            gross, gross_from = _round(net + vat), GROSS_NET_VAT
        elif len(rates) == 1:
            gross, gross_from = _round(net * (1 + next(iter(rates)) / 100.0)), GROSS_RATE
        row["gross"] = gross
    check = None
    if gross_from == GROSS_DOCUMENT and None not in (net, vat, gross):
        check = CHECK_OK if abs(net + vat - gross) <= TOLERANCE else CHECK_OFF
    quote = (picked.get("gross") or picked.get("net") or picked.get("vat"))[3]
    row.update(currency=currency, check=check, quote=quote[:QUOTE_CHARS],
               gross_from=gross_from)
    return row, fields


def _round(value):
    value = round(value, 2)
    return int(value) if float(value).is_integer() else value


def _is_table_file(path):
    return str(path or "").lower().endswith(TABLE_FORMATS)


def collect(files):
    """The rows of `files` [(path, text, reason)]: `reason` is why a file has no text
    (None when it has some). Spreadsheets are left out. {"rows", "documents", "amounts"}:
    rows in COLUMNS + EXTRA order."""
    rows, documents, amounts = [], 0, 0
    for path, text, reason in files:
        if _is_table_file(path):
            continue
        documents += 1
        if not str(text or "").strip():
            rows.append([path, None, None, None, None, None, UNREADABLE,
                         str(reason or "")[:QUOTE_CHARS] or None] + [None] * len(EXTRA))
            continue
        found, fields = _read(text)
        ident = identify(fields, text)
        extra = [ident["number"], ident["customer"], ident["date"], None,
                 ident["number_key"], ident["customer_key"], ident["content"]]
        if found is None or (found["gross"] is None and found["net"] is None):
            rows.append([path, None, None, None, None, None, NO_AMOUNT, None] + extra)
            continue
        amounts += 1
        extra[3] = found["gross_from"]
        rows.append([path, found["net"], found["vat"], found["gross"], found["currency"],
                     found["check"], READ, found["quote"]] + extra)
    return {"rows": rows, "documents": documents, "amounts": amounts}


def _at(name):
    return len(COLUMNS) + EXTRA.index(name)


def _field_of(row, name):
    index = _at(name)
    return row[index] if len(row) > index else None


def _same(row, other):
    """Why `row` repeats `other` (SAME_*), else None."""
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
    and amount, or the same text. [[(row index, basis)]], one list a group; its first
    entry, the first document by path, has the basis FIRST."""
    candidates = [i for i, row in enumerate(rows) if row[6] != UNREADABLE]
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
        for key in keys:
            for j in buckets.get(key, []):
                if _same(row, rows[j]):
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
            basis = next((b for b in (_same(rows[i], rows[j]) for j in members if j != i)
                          if b), SAME_CONTENT)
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
    GROSS_DOCUMENT: ("the document's gross line", "a dokumentum bruttó sora",
                     "dokumentets bruttolinje", "Bruttozeile des Dokuments"),
    GROSS_NET_VAT: ("net + VAT", "nettó + ÁFA", "netto + moms", "Netto + MwSt."),
    GROSS_RATE: ("net × the document's VAT rate", "nettó × a dokumentum ÁFA-kulcsa",
                 "netto × dokumentets momssats", "Netto × MwSt.-Satz des Dokuments"),
    SAME_NUMBER: ("same number", "azonos szám", "samme nummer", "gleiche Nummer"),
    SAME_CUSTOMER: ("same customer, date and amount", "azonos ügyfél, dátum és összeg",
                    "samme kunde, dato og beløb", "gleicher Kunde, Datum und Betrag"),
    SAME_CONTENT: ("same text", "azonos szöveg", "samme tekst", "gleicher Text"),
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


def tables(rows, lang):
    """The result tables of the documents' rows (collect()'s, every batch's together):
    their count and totals, also without the duplicates, every document's amounts, the
    duplicates (AF3), the files that could not be processed. Computed by the code; a
    currency of its own is summed apart."""
    def worded(value):
        return label(value, lang) if value in LABELS else value
    summary_keys = ["currency", "documents", "with_amount", "without_amount",
                    "not_processed", "net_total", "vat_total", "gross_total", "checks_off",
                    "gross_computed", "duplicates", "net_unique", "gross_unique"]
    groups = duplicates(rows)
    copies = {i for group in groups for i, basis in group if basis != FIRST}
    checked = identified(rows) or bool(groups)
    by_currency = {}
    for index, row in enumerate(rows):
        if row[6] == READ:
            by_currency.setdefault(row[4], []).append(index)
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
        summary.append([currency, len(rows), len(group), counts[NO_AMOUNT],
                        counts[UNREADABLE], total(1, group), total(2, group),
                        total(3, group),
                        sum(1 for i in group if rows[i][5] == CHECK_OFF),
                        sum(1 for i in group if _field_of(rows[i], "gross_from")
                            not in (None, GROSS_DOCUMENT)),
                        repeated if checked else None,
                        total(1, unique) if checked else None,
                        total(3, unique) if checked else None])
    if not summary:
        summary.append([None, len(rows), 0, counts[NO_AMOUNT], counts[UNREADABLE],
                        None, None, None, 0, 0, None, None, None])
    out = [_table(label("summary", lang), summary_keys,
                  [label("files" if key == "documents" else key, lang)
                   for key in summary_keys], summary,
                  "document_amount_totals")]
    detail_keys = ["document", "number", "customer", "date", "net", "vat", "gross",
                   "gross_from", "currency", "check", "status", "quote"]
    detail = [[row[0], _field_of(row, "number"), _field_of(row, "customer"),
               _field_of(row, "date"), row[1], row[2], row[3],
               worded(_field_of(row, "gross_from")) if _field_of(row, "gross_from") else None,
               row[4], worded(row[5]) if row[5] else None, worded(row[6]), row[7]]
              for row in rows]
    out.append(_table(label("documents", lang), detail_keys,
                      [label(key, lang) for key in detail_keys], detail, TABLE))
    if groups:
        listed = []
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
    missing = [[row[0], worded(row[6])] for row in rows if row[6] != READ]
    if missing:
        out.append(_table(label("missing_list", lang), ["document", "reason"],
                          [label("document", lang), label("reason", lang)], missing,
                          "document_amount_missing"))
    return out
