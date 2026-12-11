"""A client's unbilled surplus, worked out by the box (43/2, AE2, UC39).

"Mennyi a Kőröshegyi Asztalosüzem Kft. októberi nem számlázott, felülvizsgálandó
többlete forintban, …?" The surplus is what the approved fee items make billable on top
of the flat fee and is not billed yet: the unbilled hours of an hourly fee item (T-200
6,5 × 14 000 = 91 000, T-220 9,0 × 15 000 = 135 000) and the fees over the quotas of the
contract (T-100: 1140 items against 600, 6 started hundreds × 9 000 = 54 000; T-110: 17
persons against 12, 5 × 4 500 = 22 500), 302 500 Ft. After 43/1 the model gave the
hourly items only (226 000) in every run: the quota overruns stand in three sources.

Here, for a question on the unbilled (surplus) amount, the box reads the fee items (a
table of codes with a price per hour or per unit) from the whole text files, prices the
time sheet's unbilled rows of an hourly item, and for an item priced per unit over a
quota ("kereten felül") takes the client's quota (the contract table's only column in
that unit) off its count (the table's only numeric column named by that unit). What
one invoice table bills under a quota item's code is taken off its overrun. It gives this to the
model as a note to cite; it never writes the answer itself. Nothing is worked out when
anything is unsure: no or several time sheets or billing columns, a table or text read
only in part, a fee item priced per unit with no quota wording, no single quota or
count column for it, a block price ("per 100") not said to count started blocks, no or
several invoice tables, a count table or invoice of another month. Stdlib only.

    precompute(question, tables, documents)
        tables     [(path, chunks in reading order, document record)] the table files
        documents  [(path, chunks in reading order, document record)] the text files
        returns None or {"contexts": [note], "info": {...}}
"""
import math
import re
from decimal import Decimal

import billed_offset
import cost_margin
import register_tally

ORIGIN = "unbilled-fees"
MAX_ITEMS = 40

_HOUR_UNITS = {"ora", "orara", "h", "hour", "hours", "hr", "hrs", "stunde", "std", "time",
               "timer"}
_OVER_QUOTA = re.compile(r"keret|kvot|quota|allowance|above|over\s+the|beyond|exceed"
                         r"|uber|ueber|kontingent|ud\s+over|ramme")
_STARTED = re.compile(r"megkezdett|started|commenced|part\s+thereof|begonnen|angefangen"
                      r"|angebrochen|pabegyndt")
_CODE = re.compile(r"^[A-Z\u00c0-\u017d]{1,5}-?\d{1,4}[A-Z]?$")
_PRICE = re.compile(r"^(?P<amount>\d{1,3}(?:[ \u00a0\u202f.]\d{3})+|\d+)\s*"
                    r"(?P<currency>ft|huf|forint|eur|euro|\u20ac|dkk|kr)\.?\s*(?:/|per|pro|\u00e0)\s*"
                    r"(?P<started>(?:minden\s+)?(?:megkezdett|started|begonnene\w*|angefangene\w*"
                    r"|angebrochene\w*|pabegyndt\w*)\s+)?(?P<block>\d+\s+)?"
                    r"(?P<unit>[^\W\d_][\w.]*)$")
_QUOTA = re.compile(r"^(?P<amount>\d{1,3}(?:[ \u00a0\u202f.]\d{3})+|\d+)\s*"
                    r"(?P<unit>[^\W\d_][\w.]*)(?:\s*/\s*[^\W\d_][\w.]*)?$")
_STATUS_TOKENS = {"szamlazas", "szamlazva", "szamlazott", "szamlazhato", "billing", "billed",
                  "billable", "invoiced", "invoice", "abrechnung", "abgerechnet",
                  "fakturering", "faktureret", "fakturerbar"}
_UNBILLED_VALUES = {"nem", "no", "nein", "nej", "ikke", "false", "hamis", "0", "n",
                    "unbilled", "szamlazatlan", "nem szamlazott", "not billed",
                    "not invoiced", "nicht abgerechnet", "ikke faktureret"}
_MONTH = re.compile(r"(?<!\d)(20\d\d)[-_.](0[1-9]|1[0-2])(?!\d)")


def asks(question):
    """True for a question on the unbilled (surplus) amount."""
    return bool(billed_offset._UNBILLED.search(question or ""))


def stitch(chunks):
    """The text of a document from its word-window chunks in reading order: a chunk
    repeats the last words of the one before it (the RAG's overlap), read once."""
    words = []
    for chunk in chunks or ():
        part = str(chunk.get("text") if isinstance(chunk, dict) else chunk or "").split()
        skip = 0
        for n in range(min(len(words), len(part)), 0, -1):
            if words[-n:] == part[:n]:
                skip = n
                break
        words.extend(part[skip:])
    return " ".join(words)


def markdown_tables(text):
    """[(headers, rows)] of the markdown tables of a text, also of one the index gave
    flattened to one line: a row is the header's number of cells between bars."""
    out = []
    for sep in re.finditer(r"\|(?:\s*:?-{3,}:?\s*\|)+", text or ""):
        n = sep.group(0).count("|") - 1
        parts = text[:sep.start()].rstrip().split("|")
        if len(parts) < n + 2 or parts[-1].strip():
            continue
        headers = [h.strip() for h in parts[-(n + 1):-1]]
        row_re = re.compile(r"\s*\|" + r"([^|]*)\|" * n)
        rows, at = [], sep.end()
        while True:
            match = row_re.match(text, at)
            if not match:
                break
            rows.append([c.strip() for c in match.groups()])
            at = match.end()
        if rows:
            out.append((headers, rows))
    return out


def _unit(text):
    return cost_margin.fold(text).rstrip(".")


def _fee_items(tables):
    """{code: item} of the tables' fee items, or None when two disagree on one."""
    items = {}
    for path, headers, rows in tables:
        for row in rows:
            codes = [c for c in row if _CODE.match(c)]
            prices = [(i, _PRICE.match(cost_margin.fold(c))) for i, c in enumerate(row)]
            prices = [(i, m) for i, m in prices if m]
            if len(codes) != 1 or len(prices) != 1:
                continue
            index, match = prices[0]
            amount = cost_margin._decimal(match.group("amount"))
            if not amount:
                continue
            unit = _unit(match.group("unit"))
            words = " ".join(c for i, c in enumerate(row) if i != index and c != codes[0])
            block = int(match.group("block") or 1)
            item = {"code": codes[0], "text": words, "price": amount, "price_text": row[index],
                    "currency": match.group("currency"), "unit": unit,
                    "unit_text": row[index].rsplit(None, 1)[-1], "block": block,
                    "started": bool(match.group("started")) or bool(_STARTED.search(
                        cost_margin.fold(words))),
                    "hourly": unit in _HOUR_UNITS, "source": path}
            old = items.get(codes[0])
            if old is not None and (old["price"], old["unit"], old["block"]) != \
                    (amount, unit, block):
                return None
            items.setdefault(codes[0], item)
    return items


def _quota_column(tables, unit, clients):
    """(path, header, {client: quota}) of the only text-table column giving a quota in
    `unit` per client, or None."""
    found = []
    for path, headers, rows in tables:
        keys = [i for i in range(len(headers)) if any(r[i] in clients for r in rows)]
        if len(keys) != 1:
            continue
        for i, header in enumerate(headers):
            values = {}
            for row in rows:
                match = _QUOTA.match(cost_margin.fold(row[i]))
                if match and _unit(match.group("unit")) == unit:
                    values[row[keys[0]]] = (cost_margin._decimal(match.group("amount")), row[i])
            if values:
                found.append((path, header, values))
    return found[0] if len(found) == 1 else None


def _count_column(parsed, unit, skip):
    """(path, sheet, key column, header) of the only numeric table column named by
    `unit` beside a client column, or None."""
    found = []
    for path, sheet, document in parsed:
        if sheet is skip:
            continue
        key = cost_margin._client_key(sheet)
        if key is None:
            continue
        for header in sheet.headers:
            if header not in key and unit in cost_margin._tokens(header) \
                    and cost_margin._numeric(sheet, header):
                found.append((path, sheet, document, key[0], header))
    return found[0] if len(found) == 1 else None


def _path_month(path):
    """The (year, month) the file name gives ("szamlazas_2026-10.csv"), or None."""
    found = _MONTH.findall((path or "").replace("\\", "/").rsplit("/", 1)[-1])
    return (int(found[-1][0]), int(found[-1][1])) if len(set(found)) == 1 else None


def _of_months(path, sheet, months):
    """False when a table's dates or the month in its path fall outside `months`."""
    if not months:
        return True
    own = cost_margin._months(sheet)
    if own and not own <= months:
        return False
    month = _path_month(path)
    return month is None or month in months


def _status_column(sheet):
    found = [h for h in sheet.headers if set(cost_margin._tokens(h)) & _STATUS_TOKENS]
    return found[0] if len(found) == 1 else None


def _code_column(sheet, codes, skip):
    found = [h for h in sheet.headers if h not in skip
             and any((row.get(h) or "").strip() in codes for row in sheet.rows)]
    return found[0] if len(found) == 1 else None


def _amount(value, currency):
    return "%s %s" % (cost_margin._money(value), currency)


def precompute(question, tables, documents):
    """See the module text."""
    if not asks(question):
        return None
    parsed = [(path, sheet, document) for path, chunks, document in tables or ()
              for sheet in register_tally.read_rows(chunks)]
    timesheets = [(path, sheet, document) for path, sheet, document in parsed
                  if cost_margin._hours_column(sheet) and cost_margin._client_key(sheet)]
    if len(timesheets) != 1:
        return None
    path, sheet, document = timesheets[0]
    status = _status_column(sheet)
    if not cost_margin._complete(sheet, document) or status is None:
        return None
    hours_column = cost_margin._hours_column(sheet)
    key_column, name_column = cost_margin._client_key(sheet)
    months = cost_margin._months(sheet)

    rows_by_client, names = {}, {}
    for row in sheet.rows:
        client = (row.get(key_column) or "").strip()
        if client:
            rows_by_client.setdefault(client, []).append(row)
            if name_column and row.get(name_column):
                names[client] = row[name_column].strip()
    clients = sorted(rows_by_client)
    if not clients:
        return None
    keys = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(c) for c in clients))

    # Only a text that names a client of the time sheet (its contract) gives fee items: the
    # search brings other files' price lists too.
    texts = []
    for text_path, chunks, text_document in documents or ():
        text = stitch(chunks)
        if not keys.search(text):
            continue
        if (text_document or {}).get("truncated"):
            return None
        texts.append((text_path, text))
    md_tables = [(p, headers, rows) for p, text in texts for headers, rows in markdown_tables(text)]
    items = _fee_items(md_tables)
    if not items or len(items) > MAX_ITEMS:
        return None
    currencies = {item["currency"] for item in items.values()}
    if len(currencies) != 1:
        return None
    currency = "Ft" if currencies <= {"ft", "huf", "forint"} else next(iter(currencies)).upper()

    quota_items = [item for item in items.values() if not item["hourly"]]
    quotas = {}
    for item in quota_items:
        if not _OVER_QUOTA.search(cost_margin.fold(item["text"])) or (
                item["block"] > 1 and not item["started"]):
            return None
        quota = _quota_column(md_tables, item["unit"], set(clients))
        count = _count_column(parsed, item["unit"], sheet)
        if quota is None or count is None:
            return None
        count_path, count_sheet, count_document = count[:3]
        if not cost_margin._complete(count_sheet, count_document) or \
                not _of_months(count_path, count_sheet, months):
            return None
        quotas[item["code"]] = (quota, count)

    billing = []
    for other_path, other, other_document in parsed:
        if other is sheet:
            continue
        key = cost_margin._client_key(other)
        if key is None or not cost_margin._BILLING.search(cost_margin.fold(
                " ".join([other_path, other.name] + other.headers))):
            continue
        amount = cost_margin._amount_column(other, set(key))
        if amount and {(r.get(key[0]) or "").strip() for r in other.rows} & set(clients):
            billing.append((other_path, other, other_document, key[0], amount))
    if len(billing) != 1:
        return None
    bill_path, bill, bill_document, bill_key, bill_amount = billing[0]
    if not cost_margin._complete(bill, bill_document) or \
            not _of_months(bill_path, bill, months):
        return None
    billed = {}
    # What an invoice bills under a quota item's code is taken off its overrun; an hourly
    # item's billed hours are the time sheet's billed rows, already left out.
    quota_codes = [c for c in items if not items[c]["hourly"]]
    for row in bill.rows:
        client = (row.get(bill_key) or "").strip()
        value = cost_margin._decimal(row.get(bill_amount))
        text = " ".join(v for h, v in row.items() if h not in (bill_key, bill_amount))
        codes = [c for c in quota_codes
                 if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(c), text)]
        if client and value is not None and len(codes) == 1:
            billed[(client, codes[0])] = billed.get((client, codes[0]), Decimal(0)) + value
    for _, other, _ in parsed:
        key = cost_margin._client_key(other) if other is not sheet else None
        if key and key[1]:
            for row in other.rows:
                client = (row.get(key[0]) or "").strip()
                if client in rows_by_client and row.get(key[1]):
                    names.setdefault(client, row[key[1]].strip())

    hourly = {code for code, item in items.items() if item["hourly"]}
    code_column = _code_column(sheet, set(items), {key_column, hours_column, status})
    lines = [cost_margin._row_text(row, s.headers) for _, s, _ in parsed for row in s.rows]
    for _, text in texts:
        lines.extend(text.split("\n"))
    chosen = cost_margin._named(question, clients, lines) or clients
    if len(chosen) > cost_margin.MAX_CLIENTS:
        return None

    info = {"table": path, "fees": sorted(items), "clients": {}}
    surpluses, out = [], []
    for client in chosen:
        unbilled = [row for row in rows_by_client[client]
                    if cost_margin.fold(row.get(status) or "").strip() in _UNBILLED_VALUES]
        terms, parts, unpriced = [], [], []
        for code in sorted(hourly):
            raws = [row.get(hours_column).strip() for row in unbilled
                    if code_column and (row.get(code_column) or "").strip() == code
                    and cost_margin._decimal(row.get(hours_column)) is not None]
            if not raws:
                continue
            hours = sum((cost_margin._decimal(r) for r in raws), Decimal(0))
            style = cost_margin._decimals(raws)
            due = hours * items[code]["price"]
            parts.append((code, due, "%s unbilled hours%s × %s = %s" % (
                cost_margin._hours_text(hours, style),
                " (%s)" % " + ".join(raws) if len(raws) > 1 else "",
                cost_margin._money(items[code]["price"]), _amount(due, currency))))
        for row in unbilled:
            code = (row.get(code_column) or "").strip() if code_column else ""
            if code not in hourly:
                unpriced.append("%s %s hours" % (code or "?", (row.get(hours_column) or "")
                                                 .strip()))
        sure = True
        for code in sorted(quotas):
            (quota_path, quota_header, quota_values), count = quotas[code]
            count_path, count_sheet, _, count_key, count_header = count
            quota = quota_values.get(client)
            counted = [cost_margin._decimal(r.get(count_header)) for r in count_sheet.rows
                       if (r.get(count_key) or "").strip() == client]
            if quota is None or len(counted) != 1 or counted[0] is None or quota[0] is None:
                if quota is not None or counted:
                    sure = False
                continue
            item = items[code]
            over = counted[0] - quota[0]
            if over <= 0:
                continue
            blocks = Decimal(math.ceil(over / item["block"])) if item["block"] > 1 else over
            due = blocks * item["price"]
            reach = "%s started block%s of %d" % (
                cost_margin._money(blocks), "" if blocks == 1 else "s", item["block"]) \
                if item["block"] > 1 else "%s %s" % (cost_margin._money(over), item["unit_text"])
            parts.append((code, due, "%s %s (%s) − %s quota (%s) = %s over; %s × %s = %s" % (
                cost_margin._money(counted[0]), item["unit_text"], count_header,
                quota[1], quota_header, cost_margin._money(over), reach,
                cost_margin._money(item["price"]), _amount(due, currency))))
        if not sure:
            out.append("- %s: not worked out (a quota or a count of it is missing)." % client)
            info["clients"][client] = None
            continue
        label = "%s (%s)" % (client, names[client]) if client in names else client
        lines_ = []
        total = Decimal(0)
        dues = []
        for code, due, text in parts:
            item = items[code]
            done = billed.get((client, code), Decimal(0))
            left = max(Decimal(0), due - done)
            if done:
                text += "; %s already billed in %s, unbilled %s" % (
                    _amount(done, currency), bill_path.replace("\\", "/").rsplit("/", 1)[-1],
                    _amount(left, currency))
            lines_.append("  - %s (%s, %s): %s." % (code, item["text"], item["price_text"], text))
            if left:
                dues.append(left)
            total += left
        if unpriced:
            lines_.append("  - Unbilled rows with no fee item, not priced (left to the "
                          "sources' rule): %s." % ", ".join(unpriced))
        sum_text = " + ".join(cost_margin._money(d) for d in dues) if len(dues) > 1 else ""
        lines_.append("  - Unbilled surplus%s = %s%s." % (
            " of the priced items (the rows not priced are not in it)" if unpriced else "",
            sum_text + " = " if sum_text else "", _amount(total, currency)))
        out.append("- %s:" % label)
        out.extend(lines_)
        # Unpriced rows leave the total open: the answer is not held to it.
        if not unpriced:
            surpluses.append(_amount(total, currency))
        info["clients"][client] = {"surplus": float(total), "unpriced": len(unpriced),
                                   "items": {code: float(due) for code, due, _ in parts}}
    if not info["clients"] or all(v is None for v in info["clients"].values()):
        return None
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    sources = sorted({p.replace("\\", "/").rsplit("/", 1)[-1] for p in
                      [items[c]["source"] for c in items]
                      + [q[0][0] for q in quotas.values()] + [q[1][0] for q in quotas.values()]
                      + [bill_path]})
    head = ["UNBILLED SURPLUS PRE-CALCULATION by the box over every row of %s (%d rows) and "
            "%s, not from a sample of passages: what the approved fee items make billable on "
            "top of the flat fee and is not billed yet: the unbilled hours of an hourly fee "
            "item, and the fee over each quota of the contract (count − quota)." % (
                name, len(sheet.rows), ", ".join(sources))]
    tail = ["Give this as the unbilled (surplus) amount the question asks for, with every "
            "item and its calculation, and cite this passage; nothing already billed (the "
            "flat fee) is taken off it, and it is no margin."]
    text = "\n".join(head + out + tail)
    context = {"text": text, "display": "\n".join(out), "source_path": path, "title": name,
               "corpus_id": None, "page_number": None, "chunk_id": None, "score": 1.0,
               "origin": ORIGIN, "surpluses": surpluses}
    return {"contexts": [context], "info": info}
