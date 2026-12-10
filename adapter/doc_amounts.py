"""The labelled amounts of documents, read by the code (test 15, AE9).

A batched task over hundreds of quotes or invoices (PDF, Word, text) asked for
their count and gross total. Each batch left the amounts to the model: its
extractor reads about 36 000 characters of a batch's 100 documents, and when its
calls failed or ran out of time the task ended without any figure. The amounts
written on the documents are read here by the code instead:

- a net, VAT and gross amount is the first number after its label (EN, HU, DA,
  DE) on the same line, before the next label; a percentage ("ÁFA (27%)",
  "a nettó ár 2%-a") is never an amount;
- of several, the one on a line of a total ("Bruttó összesen", "Total incl.
  VAT", "Gesamtbetrag") wins, else the last one;
- net + VAT = gross is checked (to 1 unit), the row says so.

Every document of the selection gets a row, the ones without a labelled amount
and those without text too, so the count, the sums and the list of files that
could not be read are computed by the code (tables()), batch after batch,
whatever the model does. Spreadsheets are left to the work pack's tables.

Stdlib only.
"""
import re
import unicodedata

TABLE = "document_amounts"
COLUMNS = ["document", "net", "vat", "gross", "currency", "check", "status", "quote"]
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


def read(text):
    """{net, vat, gross, currency, check, quote} of a document's text, None without a
    labelled amount. `quote` is the line of the gross (else the net) amount, verbatim."""
    picked = {}
    currency = None
    for line in str(text or "").splitlines():
        folded = _fold(line)
        labels = []
        for match in _LABEL.finditer(folded):
            if labels and not re.search(r"\d", folded[labels[-1][2]:match.start()]):
                # "Total incl. VAT: 1 543", "Gesamtbetrag brutto": one label, the first's kind
                labels[-1][2] = match.end()
                continue
            labels.append([match.lastgroup, match.start(), match.end()])
        if not labels:
            continue
        total_line = bool(_TOTAL.search(folded))
        for index, (kind, _, label_end) in enumerate(labels):
            end = labels[index + 1][1] if index + 1 < len(labels) else len(line)
            segment = line[label_end:end]
            values = _amounts(segment)
            if not values:
                continue
            money = _CURRENCY.search(segment)
            if money and currency is None:
                currency = _CURRENCY_NAMES.get(money.group(0).lower())
            rank = 1 if total_line else 0
            # a total line wins; of equals, the last one
            if kind not in picked or rank >= picked[kind][0]:
                picked[kind] = (rank, values[0], line.strip())
    if not picked:
        return None
    row = {kind: picked[kind][1] if kind in picked else None for kind in _KINDS}
    net, vat, gross = row["net"], row["vat"], row["gross"]
    check = None
    if None not in (net, vat, gross):
        check = CHECK_OK if abs(net + vat - gross) <= TOLERANCE else CHECK_OFF
    quote = (picked.get("gross") or picked.get("net") or picked.get("vat"))[2]
    row.update(currency=currency, check=check, quote=quote[:QUOTE_CHARS])
    return row


def _is_table_file(path):
    return str(path or "").lower().endswith(TABLE_FORMATS)


def collect(files):
    """The rows of `files` [(path, text, reason)]: `reason` is why a file has no text
    (None when it has some). Spreadsheets are left out. {"rows", "documents", "amounts"}:
    rows in COLUMNS order."""
    rows, documents, amounts = [], 0, 0
    for path, text, reason in files:
        if _is_table_file(path):
            continue
        documents += 1
        if not str(text or "").strip():
            rows.append([path, None, None, None, None, None, UNREADABLE,
                         str(reason or "")[:QUOTE_CHARS] or None])
            continue
        found = read(text)
        if found is None or (found["gross"] is None and found["net"] is None):
            rows.append([path, None, None, None, None, None, NO_AMOUNT, None])
            continue
        amounts += 1
        rows.append([path, found["net"], found["vat"], found["gross"], found["currency"],
                     found["check"], READ, found["quote"]])
    return {"rows": rows, "documents": documents, "amounts": amounts}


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
    "unreadable": ("Files that could not be processed", "Nem feldolgozható fájlok",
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
    their count and totals, every document's amounts, the files that could not be
    processed. Computed by the code; a currency of its own is summed apart."""
    def worded(value):
        return label(value, lang) if value in LABELS else value
    summary_keys = ["currency", "documents", "with_amount", "without_amount",
                    "not_processed", "net_total", "vat_total", "gross_total", "checks_off"]
    by_currency = {}
    for row in rows:
        if row[6] == READ:
            by_currency.setdefault(row[4], []).append(row)
    counts = {status: sum(1 for row in rows if row[6] == status)
              for status in (READ, NO_AMOUNT, UNREADABLE)}
    summary = []
    for currency in sorted(by_currency, key=lambda c: (c is None, str(c))):
        group = by_currency[currency]

        def total(index):
            values = [row[index] for row in group if row[index] is not None]
            if not values:
                return None
            value = round(sum(values), 2)
            return int(value) if float(value).is_integer() else value
        summary.append([currency, len(rows), len(group), counts[NO_AMOUNT],
                        counts[UNREADABLE], total(1), total(2), total(3),
                        sum(1 for row in group if row[5] == CHECK_OFF)])
    if not summary:
        summary.append([None, len(rows), 0, counts[NO_AMOUNT], counts[UNREADABLE],
                        None, None, None, 0])
    summary_labels = [label("currency", lang), label("files", lang),
                      label("with_amount", lang), label("without_amount", lang),
                      label("not_processed", lang), label("net_total", lang),
                      label("vat_total", lang), label("gross_total", lang),
                      label("checks_off", lang)]
    out = [_table(label("summary", lang), summary_keys, summary_labels, summary,
                  "document_amount_totals")]
    detail = [[row[0], row[1], row[2], row[3], row[4], worded(row[5]) if row[5] else None,
               worded(row[6]), row[7]] for row in rows]
    out.append(_table(label("documents", lang), list(COLUMNS),
                      [label(key, lang) for key in COLUMNS], detail, TABLE))
    missing = [[row[0], worded(row[6])] for row in rows if row[6] != READ]
    if missing:
        out.append(_table(label("unreadable", lang), ["document", "reason"],
                          [label("document", lang), label("reason", lang)], missing,
                          "document_amount_missing"))
    return out
