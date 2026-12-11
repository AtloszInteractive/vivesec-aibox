"""The cost and margin of a client's hours, worked out by the box (43/1, AE2, UC39).

"Mennyi a Kőröshegyi Asztalosüzem Kft. októberi nem számlázott, felülvizsgálandó
többlete forintban, és mennyi az ügyfél fedezete?" The sources hold a time sheet (one row
per work item: client code, hours, billed or not), an invoice list and a contract extract
that gives the internal cost rate ("Átlagos munkatársi önköltség: 8 400 Ft/óra"). After
42/2 the model still gave the margin in a run out of seven: it took the flat fee for the
margin, or the unbilled surplus, or the hours of the unbilled rows only. The margin is
the billed revenue minus the cost of every hour the client took: (3,0 + 2,5 + 6,5 + 9,0
+ 4,0 + 3,5 + 2,0) × 8 400 = 256 200 Ft, 140 000 − 256 200 = −116 200 Ft.

Here, for a question on cost, margin or profitability, the box sums the hours per client
over every row of the time sheet (billed and unbilled alike), multiplies them by the cost
rate and, when one invoice table bills the client, takes the cost off its billed amount.
It gives this to the model as a note to cite (the time sheet's path); it never writes the
answer itself. Nothing is worked out when anything is unsure: no or several hour tables,
a table indexed only in part, no or two client columns that do not map one to one, no or
two hour columns, no or several cost rates. The billed revenue and the margin are left
out (the cost stays) when no single invoice table with one amount column bills the
client, or its dates fall outside the time sheet's months. Stdlib only.

    precompute(question, tables, texts, more_texts=None, surplus=False)
        tables      [(path, chunks in reading order, document record)] the table files
        texts       [(path, text)] the passages the cost rate is looked for in
        more_texts  () -> [(path, text)], read only when `texts` give no cost rate
        returns None or {"contexts": [note], "info": {...}}
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

import register_tally

ORIGIN = "cost-margin"
MAX_CLIENTS = 12
MAX_TERMS = 20
MAX_TABLE_FILES = 6
MAX_TEXT_FILES = 4
# A column is one of hours (an amount) when this share of its filled cells reads so.
VALUE_SHARE = 0.8
MAX_HOURS = 744

_ASKS = re.compile(
    r"fedezet\w*|onkoltseg\w*|jovedelmez\w*|nyereseg\w*|profit\w*|margin\w*"
    r"|\bcosts?\b|\bcost[\s-]+(?:rate|price)|deckungsbeitrag\w*|deckung\w*|\bmarge\b"
    r"|rentab\w*|selbstkost\w*|gewinn\w*|daekningsbidrag\w*|d\u00e6kningsbidrag\w*"
    r"|d\u00e6kning\w*|indtjening\w*|kostpris\w*|avance\w*|l\u00f8nsomhed\w*|lonsomhed\w*")

_HOURS_TOKENS = {"ora", "orak", "oraszam", "munkaora", "munkaorak", "oraszama", "hours",
                 "hour", "hrs", "hr", "h", "stunden", "stunde", "std", "arbeitsstunden",
                 "timer", "timetal", "arbejdstimer"}
# A column of hours that is a fee or a price ("ora_dij", "hourly rate") is no hours column.
_PRICE_TOKENS = {"dij", "dija", "ar", "ara", "rate", "fee", "price", "satz", "preis", "pris",
                 "sats", "koltseg", "cost", "kosten", "ft", "huf", "eur", "dkk", "osszeg"}
_CLIENT_TOKENS = {"ugyfel", "ugyfelkod", "ugyfelnev", "ugyfelazonosito", "megrendelo",
                  "vevo", "vevokod", "partner", "partnerkod", "client", "clients", "customer",
                  "kunde", "kunden", "kundennr", "mandant", "klient", "kundenavn", "kundenr"}
_AMOUNT_TOKENS = {"netto", "osszeg", "osszege", "amount", "betrag", "nettobetrag", "belob",
                  "nettobelob", "dij", "ertek", "revenue", "arbevetel", "bevetel", "fee",
                  "total", "beloeb"}
_GROSS_TOKENS = {"brutto", "gross", "inkl", "afa", "vat", "mwst", "moms", "ado", "tax"}
_BILLING = re.compile(r"szamla|szamlaz|invoice|billing|billed|faktur|rechnung|abrechnung")

_COST_WORD = (r"onkoltseg|belso\s+(?:ora)?(?:dij|koltseg)|cost\s+rate|internal\s+(?:hourly\s+)?"
              r"(?:cost|rate)|hourly\s+cost|cost\s+per\s+hour|labou?r\s+cost|selbstkosten\w*"
              r"|interne[rn]?\s+(?:stunden)?(?:kosten)?satz|\w*kostensatz|kostpris\w*"
              r"|kostsats|intern\s+timepris")
_RATE_NUMBER = r"(\d{1,3}(?:[ \u00a0\u202f.]\d{3})+(?:,\d+)?|\d+(?:[,.]\d+)?)"
_CURRENCY = r"(ft|huf|forint|eur|euro|dkk|kr\.?|usd|chf|\u20ac|\$)?"
_PER_HOUR = r"\s*(?:/|per|pro|\u00e0)\s*(?:ora|h|hour|hr|stunde|std|time|timen)\b"
_RATE = re.compile(r"(?:%s)[^\n\d]{0,80}?%s\s*%s%s" % (_COST_WORD, _RATE_NUMBER, _CURRENCY,
                                                     _PER_HOUR))

_WORD = re.compile(r"[^\W\d_][\w\-]*")


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _tokens(header):
    return [t for t in re.split(r"[^0-9a-z\u00e6\u00f8\u00e5]+", fold(header)) if t]


def asks(question):
    """True for a question on cost, margin or profitability."""
    return bool(_ASKS.search(fold(question)))


def _decimal(value):
    number = register_tally.parse_amount(value)
    if number is None:
        return None
    try:
        return Decimal(repr(number)).quantize(Decimal("0.0001")).normalize()
    except InvalidOperation:
        return None


def _numeric(sheet, header, top=None):
    """True when the filled cells of the column read as numbers (≤ `top`)."""
    filled = [row.get(header) for row in sheet.rows if (row.get(header) or "").strip()]
    if not filled:
        return False
    good = [v for v in (_decimal(f) for f in filled)
            if v is not None and v >= 0 and (top is None or v <= top)]
    return len(good) >= VALUE_SHARE * len(filled)


def _hours_column(sheet):
    found = [h for h in sheet.headers
             if set(_tokens(h)) & _HOURS_TOKENS and not set(_tokens(h)) & _PRICE_TOKENS
             and _numeric(sheet, h, MAX_HOURS)]
    return found[0] if len(found) == 1 else None


def _client_columns(sheet):
    return [h for h in sheet.headers if set(_tokens(h)) & _CLIENT_TOKENS]


def _client_key(sheet):
    """(key column, name column or None), or None when the client column is unsure: none,
    or two that do not map one to one (a code beside its name does)."""
    columns = _client_columns(sheet)
    if len(columns) == 1:
        return columns[0], None
    if len(columns) != 2:
        return None
    a, b = columns
    pairs = {(row.get(a, "").strip(), row.get(b, "").strip()) for row in sheet.rows
             if row.get(a, "").strip() and row.get(b, "").strip()}
    if len({p[0] for p in pairs}) != len(pairs) or len({p[1] for p in pairs}) != len(pairs):
        return None
    # the code-like column is the key ("EF-02" beside "Kőröshegyi Asztalosüzem Kft.")
    coded = lambda col: sum(bool(re.search(r"\d", p[col])) for p in pairs)  # noqa: E731
    return (a, b) if coded(0) >= coded(1) else (b, a)


def _amount_column(sheet, skip):
    found = [h for h in sheet.headers if h not in skip
             and set(_tokens(h)) & _AMOUNT_TOKENS and _numeric(sheet, h)]
    net = [h for h in found if not set(_tokens(h)) & _GROSS_TOKENS]
    found = net if net else found
    return found[0] if len(found) == 1 else None


def _months(sheet):
    """The (year, month)s of the sheet's date cells, or None without a date column."""
    columns = [h for h in sheet.headers if register_tally._DATE_HEADER.search(h)]
    months = set()
    for column in columns:
        for row in sheet.rows:
            day = register_tally.parse_date(row.get(column))
            if day is not None:
                months.add((day.year, day.month))
    return months or None


def _complete(sheet, document):
    return not sheet.not_indexed and not (document or {}).get("truncated")


def _quote(line, folded, match):
    """The clause of the source line that gives the rate (a markdown table or a passage
    flattened to one line would be quoted whole)."""
    if len(folded) != len(line):
        return line.strip()[:160]
    start = max(line.rfind(sep, 0, match.start()) for sep in ("|", "#", ". ", "; ", "\n"))
    ends = [i for i in (line.find(sep, match.end()) for sep in ("|", "#", ". ", "; "))
            if i >= 0]
    clause = line[start + 1:min(ends) if ends else len(line)].strip(" .;#|")
    return clause if len(clause) <= 160 else line[match.start():match.end()]


def cost_rates(texts):
    """{rate: (path, the source clause)} of the internal cost rates per hour the texts give."""
    out = {}
    for path, text in texts or ():
        for line in str(text or "").replace("**", "").split("\n"):
            folded = fold(line)
            for match in _RATE.finditer(folded):
                value = _decimal(match.group(1))
                if value is None or value <= 0:
                    continue
                currency = (match.group(2) or "").strip()
                key = (value, "Ft" if currency in ("ft", "huf", "forint", "") else currency.upper())
                out.setdefault(key, (path, _quote(line, folded, match)))
    return out


def _decimals(values):
    comma = any("," in v for v in values)
    places = max([len(re.split(r"[.,]", v.strip())[1]) if re.search(r"[.,]\d+$", v.strip())
                  else 0 for v in values] or [0])
    return comma, places


def _hours_text(value, style):
    comma, places = style
    text = ("{:.%df}" % places).format(value)
    return text.replace(".", ",") if comma else text


def _money(value):
    text = register_tally.format_amount(float(abs(value)))
    return ("\u2212" if value < 0 else "") + text


def _words(text):
    return {fold(w).rstrip("-") for w in _WORD.findall(text or "") if len(w) >= 4}


def _same_word(a, b):
    if a == b:
        return True
    return min(len(a), len(b)) >= 5 and (a.startswith(b) or b.startswith(a))


def _named(question, clients, lines):
    """The clients the question names: by the key itself, or by the proper words of the
    question found after the key on the lines that write it (its name in a contract or a
    list), up to the next client's key: an index can give a whole table as one line."""
    folded = fold(question)
    direct = [c for c in clients
              if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(fold(c)), folded)]
    if direct:
        return direct
    proper = set()
    for sentence in re.split(r"[.?!]\s+", question or ""):
        for word in _WORD.findall(sentence)[1:]:
            if len(word) >= 4 and word[0].isupper():
                proper.add(fold(word))
    if not proper:
        return []
    keys = re.compile(r"(?<![\w-])(%s)(?![\w-])" % "|".join(
        re.escape(fold(c)) for c in sorted(clients, key=len, reverse=True)))
    near = {client: set() for client in clients}
    by_fold = {fold(c): c for c in clients}
    for line in lines:
        text = fold(line)
        found = list(keys.finditer(text))
        for i, match in enumerate(found):
            stop = found[i + 1].start() if i + 1 < len(found) else len(text)
            near[by_fold[match.group(1)]] |= _words(text[match.end():min(stop,
                                                                       match.end() + 160)])
    scores = {client: sum(any(_same_word(p, w) for w in near[client]) for p in proper)
              for client in clients}
    best = max(scores.values() or [0])
    return [c for c in clients if best and scores[c] == best]


def _row_text(row, headers):
    return "; ".join("%s: %s" % (h, row[h]) for h in headers if row.get(h))


def precompute(question, tables, texts, more_texts=None, surplus=False):
    """See the module text. `surplus`: the box worked the unbilled surplus out too
    (unbilled_fees, 43/2), the closing line points to it."""
    if not asks(question):
        return None
    parsed = []
    for path, chunks, document in tables or ():
        for sheet in register_tally.read_rows(chunks):
            parsed.append((path, sheet, document))
    timesheets = []
    for path, sheet, document in parsed:
        hours = _hours_column(sheet)
        key = _client_key(sheet) if hours else None
        if hours and key:
            timesheets.append((path, sheet, document, hours, key))
    if len(timesheets) != 1:
        return None
    path, sheet, document, hours_column, (key_column, name_column) = timesheets[0]
    if not _complete(sheet, document):
        return None
    rates = cost_rates(texts)
    if not rates and more_texts is not None:
        rates = cost_rates(more_texts())
    if len(rates) != 1:
        return None
    (rate, currency), (rate_path, rate_line) = next(iter(rates.items()))
    rows_by_client, names = {}, {}
    for row in sheet.rows:
        client = (row.get(key_column) or "").strip()
        value = _decimal(row.get(hours_column))
        if not client or value is None:
            continue
        rows_by_client.setdefault(client, []).append((value, row.get(hours_column).strip()))
        if name_column and row.get(name_column):
            names[client] = row[name_column].strip()
    if not rows_by_client:
        return None
    for _, other, _ in parsed:
        key = _client_key(other) if other is not sheet else None
        if key and key[1]:
            for row in other.rows:
                client = (row.get(key[0]) or "").strip()
                if client in rows_by_client and row.get(key[1]):
                    names.setdefault(client, row[key[1]].strip())
    clients = sorted(rows_by_client)
    lines = [_row_text(row, s.headers) for _, s, _ in parsed for row in s.rows]
    for _, text in texts or ():
        lines.extend(str(text or "").split("\n"))
    chosen = _named(question, clients, lines) or clients
    if len(chosen) > MAX_CLIENTS:
        return None

    billing = []
    for other_path, other, other_document in parsed:
        if other is sheet:
            continue
        key = _client_key(other)
        if key is None or not _BILLING.search(fold(" ".join([other_path, other.name]
                                                               + other.headers))):
            continue
        amount = _amount_column(other, set(key))
        values = {(row.get(key[0]) or "").strip() for row in other.rows}
        if amount and values & set(clients):
            billing.append((other_path, other, other_document, key[0], amount))
    billed = None
    if len(billing) == 1:
        bill_path, bill, bill_document, bill_key, amount = billing[0]
        sheet_months, bill_months = _months(sheet), _months(bill)
        if _complete(bill, bill_document) and not (
                sheet_months and bill_months and not bill_months <= sheet_months):
            billed = {}
            for row in bill.rows:
                client = (row.get(bill_key) or "").strip()
                value = _decimal(row.get(amount))
                if client and value is not None:
                    billed[client] = billed.get(client, Decimal(0)) + value

    style = _decimals([raw for client in chosen for _, raw in rows_by_client[client]])
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    out = ["COST AND MARGIN PRE-CALCULATION by the box over every row of %s (%d rows), not "
           "from a sample of passages. For the cost, the hours are summed per client over "
           "ALL its rows, billed and unbilled; cost = hours × the internal cost rate." % (
               name, len(sheet.rows)),
           "Internal cost rate: %s %s/hour (%s: \"%s\")." % (
               _money(rate), currency, rate_path.replace("\\", "/").rsplit("/", 1)[-1],
               rate_line)]
    if billed is not None:
        out.append("Billed revenue: the sum of the \"%s\" column of %s per client. Margin "
                   "(Hungarian 'fedezet', German 'Deckungsbeitrag', Danish "
                   "'dækningsbidrag') = billed revenue − cost of all its hours." % (
                       amount, bill_path.replace("\\", "/").rsplit("/", 1)[-1]))
    info = {"table": path, "rate": float(rate), "rate_source": rate_path, "clients": {}}
    margins = []
    for client in chosen:
        values = rows_by_client[client]
        total = sum((v for v, _ in values), Decimal(0))
        cost = total * rate
        label = "%s (%s)" % (client, names[client]) if client in names else client
        terms = " + ".join(raw for _, raw in values) if len(values) <= MAX_TERMS \
            else "%d rows" % len(values)
        line = "- %s: %s hours (%s = %s); cost = %s × %s = %s %s" % (
            label, _hours_text(total, style), terms, _hours_text(total, style),
            _hours_text(total, style), _money(rate), _money(cost), currency)
        item = {"hours": float(total), "cost": float(cost)}
        if billed is not None and client in billed:
            margin = billed[client] - cost
            line += "; billed = %s %s; margin = %s − %s = %s %s" % (
                _money(billed[client]), currency, _money(billed[client]), _money(cost),
                _money(margin), currency)
            item.update(billed=float(billed[client]), margin=float(margin))
            margins.append("%s %s" % (_money(margin), currency))
        elif billed is not None:
            line += "; no invoice row for this client, margin not worked out"
        out.append(line + ".")
        info["clients"][client] = item
    out.append("These figures answer only the cost, margin or profitability the question "
               "asks for: give them with the calculation written out (hours × rate, billed − "
               "cost) and cite this passage. They change no other figure: %s" % (
                   "the unbilled (surplus) amount is the one of the box's UNBILLED SURPLUS "
                   "PRE-CALCULATION passage." if surplus else
                   "work out any other amount asked for (e.g. what is billable but not yet "
                   "billed) from the sources and their rules, as without this passage."))
    context = {"text": "\n".join(out), "display": "\n".join(out[2:5]),
               "source_path": path, "title": name, "corpus_id": None, "page_number": None,
               "chunk_id": None, "score": 1.0, "origin": ORIGIN, "margins": margins}
    return {"contexts": [context], "info": info}
