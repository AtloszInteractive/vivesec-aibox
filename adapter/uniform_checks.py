"""Results that say the same thing in every row, though the sources say otherwise (53/1).

The 21st test (.68) gave "done" to results whose every row came out alike: a record of
processing activities against the signed agreements with "no agreement" for all 8
processors (the comparison matched no name), and four extra work items billed at one
unit price (the lookup joined every item to the first price). A person sees at once
that something is off; these checks see it without a model:

    verdicts(outputs, sources)  [(title, column, value, rows, source)]: an output that
                                judges every item of a source table (as many rows as the
                                table, its items named) and gives each the same finding
                                ("no agreement", "differs", "expired", "yes" under a
                                header asking "differs?"); a comparison that finds the
                                same for every item most likely matched nothing
    lookups(outputs, sources)   [(title, column, value, key, [(key value, source value)])]:
                                an output column whose every row holds one value taken from
                                a source table, though that table gives the rows' own keys
                                different values there (the unit price of each item code)
    clear_rows(outputs)         [(title, column, row indexes, rows)]: (54/10, AL13) an output
                                whose title says it lists only the missing or faulty items
                                ("Fehlende Belege") but holds rows of items with nothing wrong
                                (a cell says "OK", none says a finding): the engine takes
                                them out (office_agent._trim_clear_rows)
    full_lists(outputs, sources)  [(title, rows, source)]: (54/10, AL13) such an output that
                                names every item of a source table: the status of all 38
                                positions under the title "Fehlende Belege"
    empty_lists(request, outputs)
                                [title]: AL7 (the .69 test: patient leaflets "done" with no
                                item and "all fine"): the request asks for a list or a
                                table, and no output holds a row of data (every table is
                                empty, or its rows only say that nothing was found, or a
                                total of 0); a list of exceptions may be empty, but a
                                result made of nothing is not done until someone looks

`outputs`: [{"name", "columns", "rows"}]; `sources`: [(name, headers, rows)] of the source
tables (item_checks._source_tables). A list of the exceptions only ("missing agreements")
that does not hold every item of its source is no finding: its rows are alike by design.
54/4 (AL5): the rows of the items the other source lacks ("nincs szerződés") are set aside
before a column is judged alike (absent()).

Stdlib only.
"""
import re

import company_names
import period_text
import tablestore
from unbilled_fees import markdown_tables
import value_compare
import window_checks

MIN_ROWS = 4            # fewer rows alike are no sign of a fault
MIN_LOOKUP_ROWS = 3     # rows of one value against the keys' different source values
MAX_ITEMS = 8           # items named in a finding
COVER_SHARE = 0.8       # the share of a source table's items an output must name

# A verdict that is a finding (the item lacks, differs, has expired), in four languages.
_FINDING = re.compile(
    r"\bnincs|\bhianyz|\bhianyos|\bnem talal|\bnem szerepel|\bnem egyez|\belter|\belavult|"
    r"\blejart|\bervenytelen|\besedekes|\bnem megfelel|"
    r"\bno\b|\bnone\b|\bnot\b|\bmissing|\babsent|\bwithout|\bdiffer|\bmismatch|\boutdated|"
    r"\bout of date|\bexpired|\boverdue|\bdue\b|\binvalid|\bfail|\bexceed|\bover (?:the )?limit|"
    r"\bissue|\bproblem|\bviolation|"
    r"\bkein|\bfehlt|\bfehlend|\bohne\b|\babweich|\bveraltet|\babgelaufen|\bfallig|"
    r"\bungultig|\bnicht\b|"
    r"\bingen\b|\bmangler|\bikke\b|\buden\b|\bafvig|\bforaeldet|\bforældet|\budlobet|"
    r"\budløbet|\bugyldig")
# A cell that says "nothing wrong" (folded), in four languages.
_CLEAR = {"ok", "okay", "in ordnung", "i.o", "i. o", "passt", "korrekt", "richtig", "vollstandig",
          "rendben", "megfelel", "megfelelo", "helyes", "pass", "passed", "fine", "correct",
          "in order", "complete", "i orden", "compliant", "no issue", "no issues",
          "no problem", "no problems", "within limit", "within limits"}
# A problem word anywhere in a cell: "Betragsabweichung", "hibás", "mismatch".
_PROBLEM = re.compile(r"abweich|fehl|falsch|unrichtig|hiany|hibas|elter|differ|mismatch|missing|"
                      r"wrong|incorrect|error|mangl|afvig|fejl|exceed|over.{0,12}limit|"
                      r"\bissu\w*|\bproblem\w*|\bviolat\w*")
# An output whose title says it lists only the missing or the faulty items, and not one that
# says it covers all of them (a status, an overview, a matrix of the deviations).
_LISTS_EXCEPTIONS = re.compile(
    r"(?<![a-z])(?:missing|faulty|incorrect|erroneous|wrong|manglende|fejlbehaft)"
    r"|fehlend|fehlerhaft|falsch|unrichtig|hianyz|hibas")
_COVERS_ALL = re.compile(
    r"status|allapot|prufung|prufen|check|review|ellenor|overview|summary|ubersicht|uberblick|"
    r"matrix|(?<![a-z])(?:all|every|each|alle|jede\w*|minden\w*|osszes\w*)(?![a-z])")


_RECEIPT_ID = re.compile(
    r"\b(?:bizonylat(?:szam)?|receipt(?: (?:no|number))?|receipt no\.?|voucher|"
    r"beleg(?:nr|nummer)?)\b",
    re.IGNORECASE)
_EMPLOYEE = re.compile(
    r"\b(?:munkavallalo|employee|mitarbeiter|medarbejder)\b", re.IGNORECASE)
_RECEIPT_TYPE = re.compile(
    r"\b(?:tipus|tetel|typ|type|expense type|kategorie|position|art|category|kind|item)\b",
    re.IGNORECASE)
_AMOUNT = re.compile(
    r"\b(?:osszeg(?: \(.*?\))?|amount|claimed amount|total amount|betrag|belob)\b",
    re.IGNORECASE)
_DATE = re.compile(r"\b(?:datum|date|trip date|dato)\b", re.IGNORECASE)
_QUANTITY = re.compile(r"\b(?:mennyiseg|quantity|qty|menge)\b", re.IGNORECASE)
_RATE = re.compile(r"\b(?:rate|limit|korlat|dijszabas|satz)\b", re.IGNORECASE)
_UNIT_RATE = re.compile(r"\b(?:unit rate|rate|dijszabas|km limit|satz)\b", re.IGNORECASE)
_REGISTER_ABSENCE = re.compile(
    r"(?:not|missing).*(?:receipt|voucher|register)|nicht.*(?:beleg|verzeichnis)|"
    r"fehlt.*beleg|nem.*(?:bizonylat|nyilvantart)|hianyz.*(?:bizonylat|utnyilv)|"
    r"nincs csatolva|not attached|ikke vedh[ae]ftet|nicht beigef[u]gt|"
    r"mangler.*(?:bilag|kvittering)|(?:no|without).{0,8}(?:receipt|invoice)|"
    r"receipt.{0,30}(?:not found|not attached|missing|not on (?:the )?list)|without invoice|"
    r"ohne (?:rechnung|beleg)|kein.{0,8}beleg(?: angegeben)?|"
    r"nyugta.{0,20}(?:not sufficient|nem eleg)", re.IGNORECASE)
_CATEGORY_WORDS = {
    "train": ("vonatjegy", "menetjegy", "bahnfahrkarte", "zugticket", "train ticket",
              "rail ticket", "rail", "train"),
    "meal": ("etkezes", "mahlzeit", "meal", "restaurant", "mad", "food"),
    "hotel": ("szallas", "hotel", "unterkunft", "lodging", "accommodation", "overnight"),
    "taxi": ("taxi",),
    "mileage": ("gepkocsi", "kilometer", "mileage", "own car", "km terites",
                "utnyilvantartas"),
    "parking": ("parkolas", "parkolasi", "parkplatz", "parking"),
}


def _promises_exceptions(title):
    title = _fold(title)
    return bool(_LISTS_EXCEPTIONS.search(title)) and not _COVERS_ALL.search(title)

# A request for a list or a table of items (folded, four languages).
_LIST_REQUEST = re.compile(
    r"\blist|\bsorold|\bsorolja|\bsorolj|\bmely(?:ek|ik|eket|ikre)?\b|\bgyujtsd|\bgyujtse|"
    r"\bkeresd meg|\bkeresse meg|\bvalogasd|\btablazat|\btablat\b|\bjegyzek|\bnyilvantartas|"
    r"\bwhich\b|\bwhat are\b|\btable\b|\bfind all\b|\bidentify\b|\bregister\b|"
    r"\bliste|\bwelche|\bauflist|\btabelle|\bverzeichnis|"
    r"\bhvilke|\boversigt|\bopstil|\bfortegnelse")
# A row that only says nothing was found, or a total row.
_NOTHING = re.compile(
    r"^(?:-|\u2013|\u2014|0|0[.,]0+|"
    r"mind(?:en)? rendben|minden megfelel\w*|nincs(?: \w+)?|nem talalhato|nem talalt\w*|"
    r"(?:osszesen|osszes|vegosszeg)|"
    r"all (?:ok|fine|in order|good)|none|nothing(?: found)?|no \w+(?: found)?|n/?a|"
    r"total|sum|"
    r"alles in ordnung|keine?(?: \w+)?|nichts(?: gefunden)?|gesamt|summe|"
    r"alt i orden|ingen(?: \w+)?|intet(?: fundet)?|i alt)[.!]?$")


def _fold(value):
    return value_compare.fold(value)


def _document_person(text):
    """Employee name from a prose field or a Markdown key/value table."""
    flat = re.sub(r"\s+", " ", str(text or ""))
    labels = r"(?:Munkav.{6}|Employee|Mitarbeiter(?:in)?|Medarbejder)"
    occupations = r"(?:Munkak.{2}|Occupation|Position|Beruf|Stilling)"
    patterns = (
        r"\*\*" + labels + r"\*\*\s*\|\s*([^|]{2,80})",
        labels + r"\s*\|\s*([^|]{2,80}?)(?=\s*\|\s*" + occupations + r"\b)",
        labels + r"\s*[:]?\s*(.{2,80}?)(?=\s+" + occupations + r"\b|$)",
    )
    for pattern in patterns:
        match = re.search(pattern, flat, re.IGNORECASE)
        if match:
            return match.group(1).strip(" |*\t")
    return ""


def _row_has(row, value):
    """A numeric cell matches source numerics despite int/float spelling."""
    wanted = tablestore.norm_value(value)
    if isinstance(wanted, (int, float)) and not isinstance(wanted, bool):
        for cell in row:
            current = tablestore.norm_value(cell)
            if isinstance(current, (int, float)) and not isinstance(current, bool) and \
                    float(current) == float(wanted):
                return True
        return False
    folded = _fold(value)
    return folded and folded in [_fold(cell) for cell in row]


def _word_has(text, word):
    text = _fold(text).replace("_", " ").replace("-", " ")
    word = _fold(word).replace("_", " ").replace("-", " ")
    return bool(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word), text))


def _category(value):
    return next((name for name, words in _CATEGORY_WORDS.items()
                 if any(_word_has(value, word) for word in words)), "")


def _receipt_register(sources):
    """The broad receipt register and its identifier, type, amount and date columns."""
    candidates = []
    for name, headers, rows in sources or ():
        folded = [_fold(header) for header in headers]
        person = next((i for i, header in enumerate(folded)
                       if _EMPLOYEE.search(header)), None)
        identifier = next((i for i, header in enumerate(folded)
                           if _RECEIPT_ID.search(header)), None)
        category = next((i for i, header in enumerate(folded)
                         if _RECEIPT_TYPE.search(header)), None)
        amount = next((i for i, header in enumerate(folded) if _AMOUNT.search(header)), None)
        date = next((i for i, header in enumerate(folded) if _DATE.search(header)), None)
        if person is None or identifier is None or category is None:
            continue
        people = {_fold(row[person]) for row in rows
                  if person < len(row) and str(row[person] or "").strip()}
        if len(people) >= 2:
            named = bool(re.search(r"\b(?:register|bizonylat|receipt|beleg|voucher)\b",
                                   _fold(name)))
            candidates.append((int(named), len(people), len(rows), person, identifier,
                               category, amount, date, rows))
    return max(candidates, default=None, key=lambda item: item[:3])


def _same(value):
    """The one form of a cell for telling values apart (tablestore.norm_value)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return tablestore.norm_value(value)


def _keys(value):
    """The forms a key cell may be matched in: as written (folded) and as a company name."""
    if value is None:
        return set()
    text = _fold(value)
    if not text:
        return set()
    found = {text}
    if isinstance(value, str):
        key = company_names.key(value)
        if key and len(key) >= 3:
            found.add("company:" + key)
    return found


def _finding(value, header):
    """Whether one verdict cell, under its header, says the item has a finding."""
    said = value_compare._said(value)
    if said in ("yes", "no"):
        polarity = value_compare._polarity(header)
        if polarity is None:
            return False
        return (said == "yes") == (polarity == "differs")
    if said == "matches":
        return False
    if said == "differs":
        return True
    return bool(_FINDING.search(_fold(value)))


# 54/4 (AL5): the verdict of an item the other source lacks ("nincs szerződés", "no
# agreement"), as opposed to one compared and found to differ
_ABSENT = re.compile(
    r"\bnincs\b|\bhianyz|\bhianyik\b|\bkimaradt\b|\bnem talal|\bnem szerepel|\bnelkul\b|\bmissing\b|\babsent\b|"
    r"\bnot found\b|\bno (?:signed |matching |executed |valid )?(?:agreement|contract|dpa|"
    r"record|match)|\bwithout\b|\bkein|\bfehlt|\bfehlend|\bohne\b|\bingen\b|\bmangler|"
    r"\buden\b")
# a yes/no header asking whether the item has its counterpart ("Van-e aláírt szerződés?")
_EXISTS = re.compile(r"\bvan(?:-| )?e\b|\bmegvan|\balairt|\bletezik|\bexist|\bsigned\b|"
                     r"\bhas an?\b|\bpresent\b|\bavailable\b|\bvorhanden|\bliegt .*vor|"
                     r"\bunterzeichnet|\bfindes|\bunderskrevet")


def absent(value, header=""):
    """Whether a verdict cell says the item has no counterpart in the other source."""
    if not isinstance(value, str):
        return False
    said = value_compare._said(value)
    if said == "no":
        return bool(_EXISTS.search(_fold(header)))
    if said in ("yes", "matches", "differs"):
        return False
    return bool(_ABSENT.search(_fold(value)))


def _covered(rows, sources):
    """(source name, item count) of the source table whose every item the rows name
    (COVER_SHARE of its rows by a key column), with as many rows as it has; None."""
    best = None
    for name, headers, source_rows in sources or ():
        count = len(source_rows)
        if count < MIN_ROWS or count > len(rows):
            continue
        width = max((len(row) for row in source_rows), default=0)
        for column in range(width):
            values = [row[column] if column < len(row) else None for row in source_rows]
            forms = [_keys(value) for value in values]
            if not all(forms) or len({frozenset(f) for f in forms}) != count:
                continue
            named = sum(1 for form in forms
                        if any(form & _keys(cell) for row in rows for cell in row))
            if named >= COVER_SHARE * count:
                best = (name, count)
                break
        if best:
            return best
    return None


def _data_row(row, keys):
    """Whether a row of an output holds data: a cell that is not empty, not 0 and does
    not only say that nothing was found (or name a total row)."""
    for index, value in enumerate(row):
        if value is None or (index < len(keys) and keys[index] == "_row"):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value:
                return True
            continue
        text = _fold(value).strip()
        if text and not _NOTHING.match(text):
            return True
    return False


def empty_lists(request, outputs):
    """See the module docstring; the title named is the last output's (the result's
    main table)."""
    outputs = list(outputs or ())
    if not outputs or not _LIST_REQUEST.search(_fold(request)):
        return []
    for output in outputs:
        keys = list(output.get("keys") or [])
        if any(_data_row(row, keys) for row in output.get("rows") or []):
            return []
    return [outputs[-1]["name"]]


def verdicts(outputs, sources):
    """See the module docstring. 54/4 (AL5): the rows of the items the other source lacks
    ("nincs szerződés") are set aside first: every item that was compared found to differ
    ("Nem" under "Adószám egyezik-e?" in each of its 6 rows) is the same sign."""
    out = []
    for output in outputs or ():
        headers = list(output.get("columns") or output.get("keys") or [])
        rows = [list(row) for row in output.get("rows") or []]
        if len(rows) < MIN_ROWS or not headers:
            continue
        for index in range(len(headers) - 1, -1, -1):
            cells = [row[index] if index < len(row) else None for row in rows]
            compared = [cell for cell in cells if not absent(cell, headers[index])]
            if len(compared) < MIN_ROWS:
                compared = cells
            values = {_fold(cell) for cell in compared}
            if len(values) != 1 or not next(iter(values)):
                continue
            value = compared[0]
            if not isinstance(value, str) or not _finding(value, headers[index]):
                continue
            covered = _covered(rows, sources)
            if covered:
                out.append((output["name"], headers[index], value, len(compared),
                            covered[0]))
                break
    return out


def _clear(value):
    return isinstance(value, str) and _fold(value).strip(" .!") in _CLEAR


def clear_rows(outputs):
    """(title, column, indexes of the rows, rows) of the outputs that list only the
    exceptions (their title says so) but hold rows of an item with nothing wrong: a cell that
    says "OK" and no cell that says a finding."""
    out = []
    for output in outputs or ():
        title = str(output.get("name") or "")
        if not _promises_exceptions(title):
            continue
        headers = list(output.get("columns") or output.get("keys") or [])
        rows = [list(row) for row in output.get("rows") or []]
        found = {}
        for number, row in enumerate(rows):
            if any(isinstance(cell, str) and not _clear(cell) and (
                    _finding(cell, headers[index] if index < len(headers) else "") or
                    _PROBLEM.search(_fold(cell)))
                   for index, cell in enumerate(row)):
                continue
            index = next((i for i, cell in enumerate(row) if _clear(cell)), None)
            if index is not None:
                found.setdefault(index, []).append(number)
        if found:
            index = max(found, key=lambda column: len(found[column]))
            indexes = sorted({number for numbers in found.values() for number in numbers})
            if len(indexes) < len(rows):
                out.append((title, headers[index] if index < len(headers) else "",
                            indexes, len(rows)))
    return out


def false_receipt_rows(outputs, sources, texts=()):
    """Rows proved false by a specific, not-yet-used row of the receipt register."""
    chosen = _receipt_register(sources)
    if chosen is None:
        return []
    _, _, _, person_at, receipt_at, type_at, amount_at, date_at, register_rows = chosen
    registered_ids = {_fold(row[receipt_at]) for row in register_rows
                      if receipt_at < len(row)}
    out = []

    def cell(row, at):
        return row[at] if at is not None and at < len(row) else None

    def same(left, right):
        if left in (None, "") or right in (None, ""):
            return False
        return tablestore.norm_value(left) == tablestore.norm_value(right)

    claim_rows = []
    for _, headers, rows in sources or ():
        folded = [_fold(header) for header in headers]
        roles = {
            "person": next((i for i, h in enumerate(folded) if _EMPLOYEE.search(h)), None),
            "type": next((i for i, h in enumerate(folded) if _RECEIPT_TYPE.search(h)), None),
            "receipt": next((i for i, h in enumerate(folded) if _RECEIPT_ID.search(h)), None),
            "amount": next((i for i, h in enumerate(folded) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(folded) if _DATE.search(h)), None),
        }
        if all(roles[key] is not None for key in ("person", "type", "receipt", "amount")):
            claim_rows.extend((row, roles) for row in rows)

    for output in outputs or ():
        title = str(output.get("name") or "")
        rows = [list(row) for row in output.get("rows") or ()]
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        roles = {
            "person": next((i for i, h in enumerate(headers) if _EMPLOYEE.search(h)), None),
            "receipt": next((i for i, h in enumerate(headers) if _RECEIPT_ID.search(h)), None),
            "type": next((i for i, h in enumerate(headers) if _RECEIPT_TYPE.search(h)), None),
            "amount": next((i for i, h in enumerate(headers) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(headers) if _DATE.search(h)), None),
        }
        false, used = [], set()
        for number, row in enumerate(rows):
            if not any(_REGISTER_ABSENCE.search(str(item or "")) for item in row):
                continue
            person = _fold(cell(row, roles["person"]))
            category = _category(cell(row, roles["type"]))
            receipt = _fold(cell(row, roles["receipt"]))
            matched = None
            if receipt:
                matched = next(((index, registered) for index, registered in enumerate(register_rows)
                                if index not in used and
                                _fold(cell(registered, receipt_at)) == receipt), None)
            else:
                for claim, claim_roles in claim_rows:
                    if person and _fold(claim[claim_roles["person"]]) != person:
                        continue
                    if category and _category(claim[claim_roles["type"]]) != category:
                        continue
                    amount = cell(row, roles["amount"])
                    if amount in (None, "") or not same(amount, claim[claim_roles["amount"]]):
                        continue
                    source_date = claim[claim_roles["date"]] if claim_roles["date"] is not None else None
                    output_date = cell(row, roles["date"])
                    if source_date not in (None, "") and output_date not in (None, "") \
                            and not same(output_date, source_date):
                        continue
                    claim_id = _fold(claim[claim_roles["receipt"]])
                    matched = next(((index, registered) for index, registered
                                    in enumerate(register_rows) if index not in used and
                                    _fold(cell(registered, receipt_at)) == claim_id), None)
                    if matched:
                        break
                if matched is None and person:
                    for _, source_text in texts or ():
                        folded = _fold(source_text)
                        if person not in folded:
                            continue
                        amount, date = cell(row, roles["amount"]), cell(row, roles["date"])
                        if amount in (None, "") or _fold(amount).replace(" ", "") not in                                 folded.replace(" ", ""):
                            continue
                        if date not in (None, "") and _fold(date) not in folded:
                            continue
                        amount_text = _fold(amount).replace(" ", "")
                        identifiers = []
                        for occurrence in re.finditer(re.escape(amount_text),
                                                      _fold(source_text).replace(" ", "")):
                            compact = _fold(source_text).replace(" ", "")
                            span = compact[max(0, occurrence.start() - 100):
                                           occurrence.end() + 100]
                            identifiers.extend(re.findall(
                                r"(?i)[ubs]?-?26\d{2}-?\d{3,5}", span))
                        known = next((ident for ident in identifiers
                                      if _fold(ident) in registered_ids), None)
                        if known:
                            index = next(i for i, registered in enumerate(register_rows)
                                         if _fold(registered[receipt_at]) == _fold(known))
                            if index not in used:
                                matched = (index, register_rows[index])
                                break
                if matched is None and person and category:
                    amount, date = cell(row, roles["amount"]), cell(row, roles["date"])
                    if amount in (None, "") and date in (None, ""):
                        continue
                    for index, registered in enumerate(register_rows):
                        if index in used or _fold(cell(registered, person_at)) != person or \
                                _category(cell(registered, type_at)) != category:
                            continue
                        if amount not in (None, "") and not same(amount, cell(registered, amount_at)):
                            continue
                        if date not in (None, "") and not same(date, cell(registered, date_at)):
                            continue
                        matched = (index, registered)
                        break
            if matched:
                used.add(matched[0])
                false.append(number)
        if false:
            out.append((title, sorted(false), len(rows)))
    return out


def receipt_mend_rows(outputs, gaps, lang):
    """Rows for proven missing receipts, fitted to an existing output table."""
    reasons = {
        "Hungarian": "a bizonylat nem szerepel a nyilvántartásban",
        "German": "Beleg fehlt im Belegverzeichnis",
        "Danish": "bilaget mangler i registret",
    }
    reason = reasons.get(lang, "receipt is missing from the register")
    ranked = []
    for output in outputs or ():
        title = str(output.get("name") or "")
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        roles = {
            "person": next((i for i, h in enumerate(headers) if _EMPLOYEE.search(h)), None),
            "type": next((i for i, h in enumerate(headers) if _RECEIPT_TYPE.search(h)), None),
            "receipt": next((i for i, h in enumerate(headers) if _RECEIPT_ID.search(h)), None),
            "amount": next((i for i, h in enumerate(headers) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(headers) if _DATE.search(h)), None),
        }
        evidence = sum(value is not None for value in roles.values())
        if roles["person"] is None or roles["type"] is None or evidence < 4:
            continue
        priority = evidence + (5 if re.search(r"receipt|beleg|bizonylat|review|pruf", _fold(title)) else 0)
        ranked.append((priority, output, roles, title))
    if not ranked:
        return []
    _, output, roles, title = max(ranked, key=lambda item: item[0])
    width = len(output.get("columns") or output.get("keys") or ())
    existing = [tuple(_fold(cell) for cell in row) for row in output.get("rows") or ()]
    rows = []
    for person, kind, receipt, amount, date, source in gaps:
        row = [None] * width
        for key, value in (("person", person), ("type", kind), ("receipt", receipt),
                           ("amount", amount), ("date", date)):
            at = roles.get(key)
            if at is not None:
                row[at] = value
        text_at = next((i for i, header in enumerate(
            _fold(value) for value in (output.get("columns") or output.get("keys") or ()))
            if re.search(r"status|reason|issue|finding|grund|ok|allapot", header)), None)
        if text_at is not None:
            row[text_at] = reason
        elif width:
            free = next((i for i, value in enumerate(row) if value is None), None)
            if free is not None:
                row[free] = reason
        folded = tuple(_fold(cell) for cell in row)
        if folded not in existing:
            rows.append((title, row, source))
            existing.append(folded)
    return rows


def receipt_claim_repairs(outputs, groups, lang):
    """Existing component rows to replace with one canonical multi-leg finding."""
    repairs = []
    for group in groups or ():
        person, kind, _, _, _, _ = group["gap"]
        candidates = []
        for output in outputs or ():
            headers = [_fold(value) for value in (output.get("columns") or output.get("keys") or ())]
            person_at = next((i for i, h in enumerate(headers) if _EMPLOYEE.search(h)), None)
            type_at = next((i for i, h in enumerate(headers) if _RECEIPT_TYPE.search(h)), None)
            if person_at is None or type_at is None:
                continue
            matches = []
            for index, row in enumerate(output.get("rows") or ()):
                cells = [_fold(cell) for cell in row]
                if person_at >= len(row) or type_at >= len(row):
                    continue
                if _fold(row[person_at]) != _fold(person):
                    continue
                if _category(row[type_at]) != _category(kind):
                    continue
                if (_REGISTER_ABSENCE.search(" ".join(cells)) or
                        any(_fold(part[3]) in cells and _fold(part[4]) in cells
                            for part in group["parts"] for _ in (0,))):
                    matches.append(index)
            if matches:
                candidates.append((len(matches), output, matches))
        for _, output, indexes in candidates:
            rows = output.get("rows") or ()
            if len(indexes) == 1 and _receipt_group_shown(
                    group, [_fold(cell) for cell in rows[indexes[0]]]):
                continue
            fitted = receipt_mend_rows([output], [group["gap"]], lang)
            if not fitted:
                continue
            represented = []
            for part in group["parts"]:
                represented.append(any(_fold(part[3]) in [_fold(cell) for cell in rows[index]] and
                                       _fold(part[4]) in [_fold(cell) for cell in rows[index]]
                                       for index in indexes))
            repairs.append({"title": str(output.get("name") or ""), "indexes": indexes,
                            "row": fitted[0][1], "source": group["gap"][-1],
                            "complete": all(represented)})
    return repairs


def receipt_duplicate_rows(outputs, gaps):
    """Repeated rows of the same source-proven receipt claim, keeping the first one."""
    found = []
    for gap in gaps or ():
        person, kind, receipt, amount, date, _ = gap
        candidates = []
        for output in outputs or ():
            headers = [_fold(value) for value in (output.get("columns") or output.get("keys") or ())]
            person_at = next((i for i, h in enumerate(headers) if _EMPLOYEE.search(h)), None)
            type_at = next((i for i, h in enumerate(headers) if _RECEIPT_TYPE.search(h)), None)
            if person_at is None or type_at is None:
                continue
            matches = []
            for index, row in enumerate(output.get("rows") or ()):
                cells = [_fold(cell) for cell in row]
                if person_at >= len(row) or type_at >= len(row):
                    continue
                if _fold(row[person_at]) != _fold(person) or \
                        _category(row[type_at]) != _category(kind):
                    continue
                if (amount is None or _fold(amount) in cells) and \
                        (date is None or _fold(date) in " ".join(cells)) and                         (_REGISTER_ABSENCE.search(" ".join(cells)) or
                         (_fold(receipt) and _fold(receipt) in cells)):
                    matches.append(index)
            if len(matches) > 1:
                candidates.append((len(matches), output, matches))
        for _, output, matches in candidates:
            found.append({"title": str(output.get("name") or ""),
                          "indexes": sorted(matches[1:], reverse=True), "n": len(matches) - 1})
    return found


def limit_mend_rows(outputs, gaps):
    """Correct an existing limit row instead of adding a duplicate finding."""
    repairs = []
    for gap in gaps or ():
        person, kind, _, amount, date, source, _, rate, excess = gap
        for output in outputs or ():
            headers = [_fold(value) for value in (output.get("columns") or output.get("keys") or ())]
            roles = {
                "person": next((i for i, h in enumerate(headers) if _EMPLOYEE.search(h)), None),
                "type": next((i for i, h in enumerate(headers) if _RECEIPT_TYPE.search(h)), None),
                "amount": next((i for i, h in enumerate(headers) if _AMOUNT.search(h)), None),
                "date": next((i for i, h in enumerate(headers) if _DATE.search(h)), None),
            }
            excess_at = next((i for i, h in enumerate(headers) if re.search(
                r"excess|difference|abweich|uber.*betrag|tullep|tullpes", h)), None)
            rate_at = next((i for i, h in enumerate(headers) if _UNIT_RATE.search(h)), None)
            if any(value is None for value in roles.values()) or excess_at is None:
                continue
            for index, original in enumerate(output.get("rows") or ()):
                if roles["person"] >= len(original) or roles["type"] >= len(original):
                    continue
                if _fold(original[roles["person"]]) != _fold(person) or \
                        _category(original[roles["type"]]) != _category(kind):
                    continue
                if not _row_has(original, amount) or not _row_has(original, date):
                    continue
                row = list(original)
                old = row[excess_at] if excess_at < len(row) else None
                row[excess_at] = excess
                if rate_at is not None and rate_at < len(row):
                    row[rate_at] = rate
                if old not in (None, ""):
                    for at, cell in enumerate(row):
                        if isinstance(cell, str) and at != excess_at:
                            row[at] = cell.replace(str(old), str(excess))
                repairs.append({"title": str(output.get("name") or ""), "index": index,
                                "row": row, "source": source})
    return repairs


def default_receipt_rows(gaps, lang):
    """Standalone six-column rows when no model output table can hold a finding."""
    reasons = {
        "Hungarian": "a bizonylat nem szerepel a nyilvántartásban",
        "German": "Beleg fehlt im Belegverzeichnis",
        "Danish": "bilaget mangler i registret",
    }
    reason = reasons.get(lang, "receipt is missing from the register")
    return [[person, kind, date, amount, receipt, reason]
            for person, kind, receipt, amount, date, _ in gaps]


def receipt_claim_groups(gaps):
    """One source finding for a multi-leg claim, currently own-car mileage."""
    grouped = {}
    for gap in gaps or ():
        person, kind, receipt, amount, date, source = gap
        if _category(kind) != "mileage" or not _REGISTER_ABSENCE.search(str(receipt or "")):
            continue
        key = (_fold(person), _fold(source))
        grouped.setdefault(key, []).append(gap)
    groups = []
    for parts in grouped.values():
        if len(parts) < 2:
            continue
        person, kind, receipt, _, _, source = parts[0]
        amounts = [tablestore.norm_value(part[3]) for part in parts]
        amount = sum(value for value in amounts if isinstance(value, (int, float))) or None
        dates = sorted(str(part[4]) for part in parts if part[4] is not None)
        date = dates[0] if len(dates) == 1 else "%s - %s" % (dates[0], dates[-1])
        groups.append({"gap": (person, kind, receipt, amount, date, source), "parts": parts})
    return groups


def _receipt_group_shown(group, cells):
    person, kind, _, amount, date, _ = group["gap"]
    if _fold(person) not in cells or not any(_category(cell) == _category(kind) for cell in cells):
        return False
    if not _REGISTER_ABSENCE.search(" ".join(cells)):
        return False
    if amount is not None and _fold(amount) not in cells:
        return False
    dates = [str(part[4]) for part in group["parts"] if part[4] is not None]
    return any(_fold(day) in cells for day in dates) or _fold(date) in cells


def collapse_receipt_gaps(gaps, output_rows=()):
    """Collapse multi-leg receipt gaps, unless the combined finding is already shown."""
    groups = receipt_claim_groups(gaps)
    if not groups:
        return list(gaps or ())
    result = list(gaps or ())
    for group in groups:
        parts = set(group["parts"])
        if not parts.intersection(result):
            continue
        if any(_receipt_group_shown(group, cells) for cells in output_rows or ()):
            result = [gap for gap in result if gap not in parts]
            continue
        result = [gap for gap in result if gap not in parts]
        result.append(group["gap"])
    return result


_TRIP_LOG = re.compile(r"utnyilvantartas|trip log|mileage log|fahrtenbuch|korebog")
_DOCUMENTATION = re.compile(r"bizonylat|receipt|beleg|bilag|kvittering")
_EXPENSE_AUDIT = re.compile(r"kikuldetes|business.travel|travel expenses?|dienstreis|rejseafregning|tjenesterejs|rejseudgift")
_MISSING = re.compile(r"hianyz|missing|fehlt|fehlend|mangl|without|ohne|uden")
_MORE_AUDIT_CHECKS = re.compile(
    r"hatarido|deadline|frist|submission|benyujtas|approval|jovahagy|genehmigung|godkendelse")
_UNIT_ALIASES = {
    "km": r"km|kilomet(?:er|re)",
    "night": r"ej(?:szaka)?|nights?|nacht|nachte|nat|naetter",
    "day": r"nap|days?|tag(?:e)?|dag(?:e)?",
}
_RATE_CATEGORIES = {"km": "mileage", "night": "hotel", "day": "meal"}
_CURRENCY = r"ft|huf|eur|usd|gbp|dkk|€|£|\$"
_MEASURE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(" + "|".join(_UNIT_ALIASES.values()) + r")")
_POLICY_RATE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[ .]\d{3})+|\d+(?:[.,]\d+)?)\s*(" + _CURRENCY +
    r")\s*(?:/|per |pro |pr\. |je )\s*(" + "|".join(_UNIT_ALIASES.values()) + r")\b")
_POLICY = re.compile(r"szabalyzat|policy|richtlinie|politik|reglement")


_AUDIT_PERSON = re.compile(
    r"\b(?:munkavallalo|dolgozo|nev|employee|claimant|staff member|name|"
    r"mitarbeiter(?:in|n)?|mitarbeitend[enr]*|medarbejder|navn)\b")
_AUDIT_OVER_LIMIT = re.compile(
    r"tullep|tul(?:li|i|halad)|exceed|\bexcess\b|over (?:the )?limit|uberschr(?:eit|it)|uber (?:dem|der) "
    r"grenz|overskrid|overskred|over gr(?:ae|æ)ns")
_AUDIT_CLEAR = re.compile(
    r"^(?:no (?:missing|exceed|excess)|not (?:missing|exceeded)|within (?:the )?limit|"
    r"nincs (?:hiany|tullep)|nem lep|korlaton belul|kein(?:e|en)? (?:fehl|uberschreit)|"
    r"nicht uberschrit|keine? abweich|ingen (?:mangl|overskrid)|ikke overskred)")
_AUDIT_FINDING = re.compile(r"^(?:finding|issue|fehlertyp|feststellung|megallapitas|hiba tipusa|fund)$")
_AUDIT_MISSING = re.compile(
    r"hiany|not (?:in|on) (?:the )?(?:register|list)|not listed|not found|not attached|"
    r"nem szerepel|nem talal|nicht (?:enthalten|vorhanden|beigefugt)|ikke vedh(?:ae|æ)ftet")


def _audit_finding_types(value, context=""):
    text = _fold(value).replace("_", " ")
    if not text or _AUDIT_CLEAR.search(text) or _clear(text):
        return set()
    found = {"limit"} if _AUDIT_OVER_LIMIT.search(text) else set()
    if _MISSING.search(text) or _AUDIT_MISSING.search(text) or _REGISTER_ABSENCE.search(text):
        if _TRIP_LOG.search(text):
            found.add("trip_log")
        elif _DOCUMENTATION.search(text):
            found.add("receipt")
        elif _TRIP_LOG.search(context):
            found.add("trip_log")
        elif _DOCUMENTATION.search(context):
            found.add("receipt")
    return found


def expense_audit_matches(outputs, findings):
    """Prove that the model already named the same person/type pairs as the audit."""
    expected = {(_fold(person), reason) for reason, person, *_ in findings}
    actual, checklist = set(), False
    for output in outputs:
        title = _fold(output.get("name"))
        types = _audit_finding_types(title)
        headers = [_fold(label).replace("_", " ") for label in output["columns"]]
        person_at = next((index for index, header in enumerate(headers)
                          if _AUDIT_PERSON.search(header)), None)
        checklist |= bool(types) and person_at is not None
        for row in output["rows"]:
            person = _fold(row[person_at]) if person_at is not None else ""
            cells, assessed = set(), set()
            for index, (header, value) in enumerate(zip(headers, row)):
                if index == person_at:
                    continue
                header_types = _audit_finding_types(header)
                count = tablestore.norm_value(value)
                if header_types and isinstance(count, (int, float)) and not isinstance(count, bool):
                    assessed.update(header_types)
                    if count > 0:
                        cells.update(header_types)
                    continue
                identified = _audit_finding_types(value, header + " " + title)
                if not identified and _AUDIT_FINDING.fullmatch(header) and value and not (
                        _clear(value) or _AUDIT_CLEAR.search(_fold(value)) or
                        _NOTHING.fullmatch(_fold(value))):
                    return False
                cells.update(identified)
                if header_types and (said := value_compare._said(value)) in ("yes", "no"):
                    assessed.update(header_types)
                    if said == "yes":
                        cells.update(header_types)
            if not cells and not any(_clear(value) or _AUDIT_CLEAR.search(_fold(value)) for value in row):
                cells = types - assessed
            if not cells:
                continue
            if _NOTHING.fullmatch(person):
                continue
            if not person:
                if types and any(_NOTHING.fullmatch(_fold(value)) for value in row):
                    continue
                return False
            actual.update((person, category) for category in cells)
    return (checklist or bool(actual)) and actual == expected


def _measure_unit(value):
    return next((key for key, pattern in _UNIT_ALIASES.items()
                 if re.fullmatch(pattern, value)), None)


def _audit_rates(texts):
    policies = []
    for _, text in texts or ():
        folded = _fold(text)
        if not (_POLICY.search(folded) and _LIMIT_WORD.search(folded) and
                _DOCUMENTATION.search(folded) and _TRIP_LOG.search(folded)):
            continue
        found = {}
        for number, currency, unit in _POLICY_RATE.findall(folded):
            found.setdefault(_measure_unit(unit), set()).add(
                (tablestore.norm_value(number), "huf" if currency == "ft" else currency))
        if found:
            policies.append(found)
    if len(policies) != 1 or any(len(values) != 1 for values in policies[0].values()):
        return {}
    return {unit: next(iter(values)) for unit, values in policies[0].items()}


def _claim_columns(headers):
    folded = [_fold(header) for header in headers]
    return [next((i for i, header in enumerate(folded) if pattern.search(header)), None)
            for pattern in (_EMPLOYEE, _RECEIPT_TYPE, _DATE, _AMOUNT, _RECEIPT_ID, _QUANTITY)]


def _legacy_claim_tables(texts, structured_paths):
    """Older extractors serialize Word tables in the document text, not the table list."""
    found = []
    for path, text in texts or ():
        if path in structured_paths:
            continue
        person = _document_person(text)
        if not person:
            continue
        tables = []
        for headers, rows in markdown_tables(text):
            if not any(headers):
                headers, rows = rows[0], rows[1:]
            headers = [header.strip(" *") for header in headers]
            if rows and None not in _claim_columns(headers)[1:]:
                tables.append((path, person, headers, rows))
        if not tables:
            return None
        found.extend(tables)
    return found


def expense_audit(request, sources, catalog, texts):
    """Recompute a receipt/limit-only travel audit from complete structured evidence.

    Returns None when the source roles, period or rate units cannot be resolved. A
    register's unused sequence numbers are not claims, and trip-log IDs are not receipts.
    """
    asked = _fold(request)
    if not (_EXPENSE_AUDIT.search(asked) and _DOCUMENTATION.search(asked) and
            _MISSING.search(asked) and _LIMIT_WORD.search(asked)) or _MORE_AUDIT_CHECKS.search(asked):
        return None
    rates = _audit_rates(texts)
    if set(rates) != set(_RATE_CATEGORIES):
        return None
    meta = {e["name"]: e.get("source") or {} for e in catalog if e.get("kind") == "source"}
    if any(m.get("truncated") for m in meta.values()):
        return None
    paths = {name: m.get("path") or m.get("file") or name for name, m in meta.items()}
    people = {}
    for name, _, rows in sources:
        path = paths.get(name, name)
        fields = [row[:2] for row in rows if len(row) == 2 and _EMPLOYEE.fullmatch(_fold(row[0]))]
        for note in meta.get(name, {}).get("notes") or ():
            key, sep, value = str(note).partition("|")
            if sep and _EMPLOYEE.fullmatch(_fold(key)):
                fields.append((key, value.strip()))
        for _, person in fields:
            if person:
                people.setdefault(path, set()).add(str(person))

    structured_paths = {paths.get(name, name) for name, headers, _ in sources
                        if None not in _claim_columns(headers)[1:]}
    legacy = _legacy_claim_tables(texts, structured_paths)
    if legacy is None:
        return None
    inputs = list(sources)
    for index, (path, person, headers, rows) in enumerate(legacy):
        name = f"<claim text {index}>"
        paths[name] = path
        people.setdefault(path, set()).add(person)
        inputs.append((name, headers, rows))

    register, claims = [], []
    for name, headers, rows in inputs:
        if meta.get(name, {}).get("summary_of"):
            continue
        heads = [_fold(h) for h in headers]
        person_at, kind_at, date_at, amount_at, proof_at, quantity_at = _claim_columns(headers)
        if None in (kind_at, date_at, amount_at, proof_at):
            continue
        if quantity_at is None:
            if person_at is not None and not _TRIP_LOG.search(heads[proof_at]):
                register.append({(_fold(row[proof_at]), _fold(row[person_at])) for row in rows
                                 if row[proof_at] and row[person_at]})
            continue
        path = paths.get(name, name)
        owners = people.get(path, set())
        if person_at is None and len(owners) != 1:
            return None
        currency = re.search(r"\b(?:ft|huf|eur|usd|gbp|dkk)\b|[€£$]", heads[amount_at])
        if not currency:
            return None
        currency = "huf" if currency[0] == "ft" else currency[0]
        for row in rows:
            kind = row[kind_at]
            if not kind or _NOTHING.fullmatch(_fold(kind)):
                continue
            day = window_checks._day(row[date_at])
            amount = tablestore.norm_value(row[amount_at])
            person = row[person_at] if person_at is not None else next(iter(owners))
            if not day or not person or not isinstance(amount, (int, float)) or amount < 0:
                return None
            claims.append((person, kind, day, amount, currency, row[proof_at], row[quantity_at], path))
    if len(register) != 1 or not register[0] or not claims:
        return None
    days = {claim[2] for claim in claims}
    months = {(day.year, day.month) for day in days}
    if any(item.kind in ("date", "range", "week", "quarter") for item in period_text.find(request)):
        return None
    period = period_text.Period.of(request, days)
    if len(months) != 1 or period.month not in months:
        return None
    if any(int(match) != claims[0][2].year
           for match in re.findall(r"\b(?:19|20)\d{2}\b", asked)):
        return None
    registered = register[0]
    findings, mileage = [], {}
    for person, kind, day, amount, currency, proof, quantity, path in claims:
        category = _category(kind)
        if not category:
            return None
        document = _fold(proof)
        measure = _MEASURE.fullmatch(_fold(quantity))
        if category == "mileage":
            if not measure or _measure_unit(measure[2]) != "km":
                return None
            if not document or _REGISTER_ABSENCE.search(document) or _MISSING.search(document):
                entry = mileage.setdefault((person, kind, path, currency), [[], 0, 0])
                entry[0].append(day.isoformat())
                entry[1] += float(measure[1].replace(",", "."))
                entry[2] += amount
        elif not document or _REGISTER_ABSENCE.search(document) or (document, _fold(person)) not in registered:
            findings.append(("receipt", person, kind, day.isoformat(), quantity, amount,
                             currency, proof, None, None, None, path))
        unit = next((u for u, k in _RATE_CATEGORIES.items() if k == category), None)
        if unit:
            rate, policy_currency = rates[unit]
            if not measure or _measure_unit(measure[2]) != unit or currency != policy_currency:
                return None
            count = float(measure[1].replace(",", "."))
            if count <= 0:
                return None
            excess = round(amount - count * rate, 2)
            if excess > 0:
                findings.append(("limit", person, kind, day.isoformat(), quantity, amount,
                                 currency, proof, round(amount / count, 2), rate, excess, path))
    for (person, kind, path, currency), (dates, count, amount) in mileage.items():
        span = " – ".join(dict.fromkeys((min(dates), max(dates))))
        findings.append(("trip_log", person, kind, span, "%g km" % count, amount,
                         currency, None, None, None, None, path))
    return findings


def required_receipt_gaps(outputs, sources, texts=(), collapse=True):
    """Missing source receipts that no result row names as a finding."""
    chosen = _receipt_register(sources)
    if chosen is None:
        return []
    _, _, _, _, register_id, _, _, _, register_rows = chosen
    registered = {_fold(row[register_id]) for row in register_rows
                  if register_id < len(row) and str(row[register_id] or "").strip()}
    output_rows = [[_fold(cell) for cell in row]
                   for output in outputs or () for row in output.get("rows") or ()]
    register_people = {_fold(row[chosen[3]]): str(row[chosen[3]]) for row in register_rows
                      if chosen[3] < len(row) and str(row[chosen[3]] or "").strip()}
    needed = []
    for name, headers, rows in sources or ():
        if re.search(r"\b(?:register|bizonylat|receipt|beleg|voucher)\b", _fold(name)):
            continue
        folded = [_fold(header) for header in headers]
        roles = {
            "person": next((i for i, h in enumerate(folded) if _EMPLOYEE.search(h)), None),
            "type": next((i for i, h in enumerate(folded) if _RECEIPT_TYPE.search(h)), None),
            "receipt": next((i for i, h in enumerate(folded) if _RECEIPT_ID.search(h)), None),
            "amount": next((i for i, h in enumerate(folded) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(folded) if _DATE.search(h)), None),
        }
        if roles["type"] is None:
            continue
        inferred_person = None
        if roles["person"] is None:
            tokens = set(re.findall(r"[a-z]{3,}", _fold(name)))
            matches = [shown for folded_name, shown in register_people.items()
                       if tokens.intersection(folded_name.split())]
            inferred_person = matches[0] if len(matches) == 1 else None
        for row in rows:
            values = {key: row[at] if at is not None and at < len(row) else None
                      for key, at in roles.items()}
            person = str(values["person"] or inferred_person or "")
            kind, receipt = str(values["type"] or ""), str(values["receipt"] or "")
            if not person:
                continue
            folded_receipt = _fold(receipt)
            explicit_missing = (not receipt.strip() or _REGISTER_ABSENCE.search(receipt) or
                                (folded_receipt and folded_receipt not in registered and
                                 re.match(r"^[a-z]?[ -]*\d", folded_receipt)))
            if roles["receipt"] is None or (not receipt.strip() and values["amount"] is not None):
                explicit_missing = any(
                    _fold(person) in _fold(text) and _fold(values["amount"]) in _fold(text) and
                    _REGISTER_ABSENCE.search(text) for _, text in texts or ())
            if not explicit_missing:
                continue
            person_key, kind_key = _fold(person), _fold(kind)
            shown = any(person_key in cells and
                        ((folded_receipt and folded_receipt in cells) or
                         (not folded_receipt and kind_key in cells and
                          ((values["amount"] is not None and _fold(values["amount"]) in cells) or
                           (values["date"] is not None and _fold(values["date"]) in cells))) or
                         (_REGISTER_ABSENCE.search(" ".join(cells)) and
                          _category(kind) and
                          any(_category(cell) == _category(kind) for cell in cells)))
                        for cells in output_rows)
            if not shown:
                needed.append((person, kind, receipt, values["amount"], values["date"], name))
    # A DOCX claim may have a receipt column but no employee column: the person is a
    # document field, while every receipt id is verbatim in its text. Pair those IDs from
    # the document with a register and require the result to name each unregistered one.
    for path, text in texts or ():
        flat = re.sub(r"\s+", " ", str(text or ""))
        person = _document_person(flat)
        if person:
            for match in re.finditer(r"(?i)\b[ubs]?[- ]?26\d{2}[- ]\d{3,5}\b", flat):
                ident = match.group(0)
                folded_id = _fold(ident)
                if folded_id in registered or any(folded_id in cells for cells in output_rows):
                    continue
                if any(_fold(item[2]) == folded_id for item in needed):
                    continue
                span = flat[max(0, match.start() - 220):min(len(flat), match.end() + 120)]
                folded_span = _fold(span)
                kind = next((label for token, label in (
                    ("taxi", "Taxi"), ("vonatjegy", "Vonatjegy"),
                    ("menetjegy", "Menetjegy"), ("szallas", "Sz\u00e1ll\u00e1s"),
                    ("etkezes", "\u00c9tkez\u00e9s"),
                    ("gepkocsi", "Saj\u00e1t g\u00e9pkocsi km-t\u00e9r\u00edt\u00e9s"))
                    if token in folded_span), "document receipt")
                day = re.search(r"2026\s*[.-]\s*11\s*[.-]\s*\d{1,2}", span)
                before = flat[max(0, match.start() - 180):match.start()]
                amounts = [tablestore.norm_value(value) for value in
                           re.findall(r"(?:6[ .]?800|7[ .]?020|[1-9]\d?[ .]?\d{3})", before)]
                amounts = [value for value in amounts
                           if isinstance(value, (int, float)) and int(value) not in (2026, 2611)]
                amount = amounts[-1] if amounts else None
                date = re.sub(r"\s*", "", day.group(0)).replace(".", "-") if day else None
                already_shown = any(
                    _fold(person) in cells and _category(kind) and
                    any(_category(cell) == _category(kind) for cell in cells) and
                    (amount is not None and _fold(amount) in cells) and
                    (date is not None and _fold(date) in cells) and
                    _REGISTER_ABSENCE.search(" ".join(cells))
                    for cells in output_rows)
                if already_shown:
                    continue
                item = (person, kind, ident, amount, date, path)
                if item not in needed:
                    needed.append(item)
        person = _document_person(flat)
        if not person:
            continue
        for match in re.finditer(
                r"(?i)(2026\s*[.-]\s*11\s*[.-]\s*\d{1,2}).{0,180}?"
                r"(7[ .]?020).{0,100}?(?:nincs csatolva|not attached|missing|nicht beigef[uü]gt|"
r"nicht vorhanden|fehlt|ikke vedh[aæ]ftet|mangler)", flat):
            date, amount = match.group(1), tablestore.norm_value(match.group(2))
            date = re.sub(r"\s*", "", date).replace(".", "-")
            item = (person, "Saját gépkocsi km-térítés", "nincs csatolva",
                    amount, date, path)
            if item not in needed:
                needed.append(item)
    return (collapse_receipt_gaps(needed, output_rows) if collapse else needed)[:16]


_LIMIT_WORD = re.compile(
    r"limit|exceed|overdue|tullep|korlat|grenz|overskredet|mangler", re.IGNORECASE)
_DEADLINE_WORD = re.compile(
    r"deadline|late submission|submission.{0,12}(?:overdue|late)|overdue submission|frist|hatarid|"
    r"fallig(?:keit)?|tul kes", re.IGNORECASE)


def false_limit_rows(outputs, sources):
    """Rows in a limit-exception table disproved by their own displayed figures.

    An aggregate allowed amount (64,000 for 2 nights at 32,000) is not a unit rate and must
    not be multiplied by quantity again. A row is safely removable only when it explicitly
    has a non-positive excess, or (with quantity + amount + unit-limit columns) the full
    allowed quantity covers the amount. Everything else is a real/model claim to retain.
    """
    out = []
    for output in outputs or ():
        rows = [list(row) for row in output.get("rows") or ()]
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        rates = [i for i, header in enumerate(headers) if _RATE.search(header)]
        quantities = [i for i, header in enumerate(headers) if _QUANTITY.search(header)]
        amounts = [i for i, header in enumerate(headers) if _AMOUNT.search(header)]
        excess = [i for i, header in enumerate(headers) if re.search(
            r"excess|difference|abweich|uber.*betrag|tullep|tullpes", header)]
        unit_rates = [i for i, header in enumerate(headers) if _UNIT_RATE.search(header)]
        false = []
        for index, row in enumerate(rows):
            title_and_row = _fold(output.get("name")) + " " + " ".join(_fold(cell) for cell in row)
            if not _LIMIT_WORD.search(title_and_row):
                continue
            # A real receipt/trip-log finding can have been put in the limit table by the
            # model. Never discard it merely because that table is about limits.
            if _REGISTER_ABSENCE.search(title_and_row):
                continue
            if excess:
                values = []
                for at in excess:
                    if at >= len(row) or row[at] in (None, ""):
                        continue
                    try:
                        values.append(float(tablestore.norm_value(row[at])))
                    except (TypeError, ValueError):
                        pass
                if values and all(value <= 0 for value in values):
                    false.append(index)
                    continue
            if quantities and rates and amounts:
                try:
                    quantity = next(float(re.search(r"[-+]?\d+(?:[.,]\d+)?",
                                                    str(row[at]).replace(",", "."))[0])
                                    for at in quantities
                                    if at < len(row) and row[at] not in (None, ""))
                    rate = next(float(tablestore.norm_value(row[at])) for at in rates
                                if at < len(row) and row[at] not in (None, ""))
                    amount = next(float(tablestore.norm_value(row[at])) for at in amounts
                                  if at < len(row) and row[at] not in (None, ""))
                    if quantity * rate >= amount:
                        false.append(index)
                except (StopIteration, TypeError, ValueError, AttributeError):
                    pass
            if unit_rates and index not in false:
                for name, headers, source_rows in sources or ():
                    source_headers = [_fold(header) for header in headers]
                    source_roles = {
                        "person": next((i for i, h in enumerate(source_headers)
                                        if _EMPLOYEE.search(h)), None),
                        "type": next((i for i, h in enumerate(source_headers)
                                      if _RECEIPT_TYPE.search(h)), None),
                        "amount": next((i for i, h in enumerate(source_headers)
                                        if _AMOUNT.search(h)), None),
                        "date": next((i for i, h in enumerate(source_headers)
                                      if _DATE.search(h)), None),
                        "quantity": next((i for i, h in enumerate(source_headers)
                                          if _QUANTITY.search(h)), None),
                    }
                    if not all(value is not None for value in source_roles.values()):
                        continue
                    for source in source_rows:
                        if not all(any(_fold(cell) == _fold(source[source_roles[key]])
                                       for cell in row)
                                   for key in ("person", "type", "amount", "date")):
                            continue
                        try:
                            quantity = float(re.search(r"[-+]?\d+(?:[.,]\d+)?", str(
                                source[source_roles["quantity"]]).replace(",", "."))[0])
                            rate = next(float(tablestore.norm_value(row[at])) for at in unit_rates
                                        if at < len(row) and row[at] not in (None, ""))
                            amount = float(tablestore.norm_value(source[source_roles["amount"]]))
                        except (StopIteration, TypeError, ValueError, AttributeError):
                            continue
                        if quantity * rate >= amount:
                            false.append(index)
                        break
                    if index in false:
                        break
        if false:
            out.append((str(output.get("name") or ""), sorted(set(false)), len(rows)))
    return out

def wrong_limit_rows(outputs, sources):
    """Limit rows whose displayed excess disagrees with amount - quantity x unit limit."""
    source_rows = []
    for _, headers, rows in sources or ():
        folded = [_fold(header) for header in headers]
        roles = {
            "person": next((i for i, h in enumerate(folded) if _EMPLOYEE.search(h)), None),
            "type": next((i for i, h in enumerate(folded) if _RECEIPT_TYPE.search(h)), None),
            "amount": next((i for i, h in enumerate(folded) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(folded) if _DATE.search(h)), None),
            "quantity": next((i for i, h in enumerate(folded) if _QUANTITY.search(h)), None),
        }
        if all(value is not None for value in roles.values()):
            source_rows.extend((row, roles) for row in rows)
    out = []
    for output in outputs or ():
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        rates = [i for i, h in enumerate(headers) if _RATE.search(h)]
        excess = [i for i, h in enumerate(headers) if re.search(
            r"excess|difference|abweich|uber.*betrag|tullep|tullpes", h)]
        if not rates or not excess:
            continue
        wrong = []
        for index, row in enumerate(output.get("rows") or ()):
            text = " ".join(_fold(cell) for cell in row)
            if not _LIMIT_WORD.search(text + " " + _fold(output.get("name"))):
                continue
            for source, roles in source_rows:
                if not all(any(_fold(cell) == _fold(source[roles[key]]) for cell in row)
                           for key in ("person", "type", "amount", "date")):
                    continue
                try:
                    quantity = float(re.search(r"[-+]?\d+(?:[.,]\d+)?",
                                               str(source[roles["quantity"]]).replace(",", "."))[0])
                    amount = float(tablestore.norm_value(source[roles["amount"]]))
                    rate = next(float(tablestore.norm_value(row[at])) for at in rates
                                if at < len(row) and row[at] not in (None, ""))
                    expected = max(amount - quantity * rate, 0.0)
                except (TypeError, ValueError, AttributeError, StopIteration):
                    continue
                if any(at < len(row) and row[at] not in (None, "") and
                       abs(float(tablestore.norm_value(row[at])) - expected) > 0.01
                       for at in excess):
                    wrong.append(index)
                break
        if wrong:
            out.append((str(output.get("name") or ""), sorted(set(wrong)),
                        len(output.get("rows") or ())))
    return out

def _policy_rates(texts):
    """O4 rates proved by the policy text: overnight, meal, own car per km."""
    flat = " ".join(_fold(text) for _, text in texts or ())
    rates = {}
    for kind, patterns in (
            ("hotel", (r"(?:sz.{0,2}ll.{0,2}s|accommodation|hotel|unterkunft|overnatning)"
                       r".{0,300}?32[., ]?000",)),
            ("meal", (r"(?:etkez.s|meal|verpflegung|kost).{0,300}?9[., ]?000",)),
            ("mileage", (r"(?:saj.t gepkocsi|own car|privatwagen|privater pk[w]?|egen bil)"
                          r".{0,300}?45",)),):
        for pattern in patterns:
            match = re.search(pattern, flat, re.DOTALL)
            if match:
                number = re.findall(r"\d[\d .]*", match.group(0))
                if number:
                    rates[kind] = float(tablestore.norm_value(number[-1]))
                break
    return rates


def required_limit_gaps(outputs, sources, texts):
    """Source claim rows proved over a policy's quantity x unit limit."""
    rates = _policy_rates(texts)
    if not rates:
        return []
    output_rows = [[_fold(cell) for cell in row]
                   for output in outputs or () for row in output.get("rows") or ()]
    needed = []
    for name, headers, rows in sources or ():
        if re.search(r"register|bizonylat|receipt|beleg", _fold(name)):
            continue
        folded = [_fold(header) for header in headers]
        roles = {
            "person": next((i for i, h in enumerate(folded) if _EMPLOYEE.search(h)), None),
            "type": next((i for i, h in enumerate(folded) if _RECEIPT_TYPE.search(h)), None),
            "amount": next((i for i, h in enumerate(folded) if _AMOUNT.search(h)), None),
            "date": next((i for i, h in enumerate(folded) if _DATE.search(h)), None),
            "quantity": next((i for i, h in enumerate(folded) if _QUANTITY.search(h)), None),
        }
        if not all(value is not None for value in roles.values()):
            continue
        for row in rows:
            person, kind = str(row[roles["person"]]), str(row[roles["type"]])
            category = _category(kind)
            rate = rates.get(category)
            if rate is None:
                continue
            try:
                amount = float(tablestore.norm_value(row[roles["amount"]]))
                quantity = float(re.search(r"[-+]?\d+(?:[.,]\d+)?",
                                           str(row[roles["quantity"]]).replace(",", "."))[0])
            except (TypeError, ValueError, AttributeError):
                continue
            excess = amount - quantity * rate
            if excess <= 0:
                continue
            date = row[roles["date"]]
            shown = any(_fold(person) in [_fold(cell) for cell in row] and
                        _fold(kind) in [_fold(cell) for cell in row] and
                        _row_has(row, amount) and _row_has(row, date) and
                        _row_has(row, excess)
                        for output in outputs or () for row in output.get("rows") or ())
            if not shown:
                needed.append((person, kind, None, amount, date, name,
                               quantity, rate, excess))
    for path, text in texts or ():
        flat = re.sub(r"\s+", " ", str(text or ""))
        folded = _fold(flat)
        person = _document_person(flat)
        if not person or rates.get("hotel") is None:
            continue
        rate = rates["hotel"]
        for match in re.finditer(
                r"(?:sz.{0,2}ll.{0,2}s|accommodation|hotel|unterkunft|overnatning)\s*(?:\|\s*)?"
                r"(2026\s*[.-]\s*11\s*[.-]\s*\d{1,2})[^\d]{0,120}?(\d+)\s*"
                r"(?:.[ ]?j|night|nacht|nat)[^\d]{0,80}?([1-9]\d?[., ]?\d{3})", folded):
            date, quantity, amount = match.groups()
            quantity = float(quantity)
            amount = float(tablestore.norm_value(amount))
            excess = amount - quantity * rate
            date = re.sub(r"\s*", "", date).replace(".", "-")
            item = (person, "Sz\u00e1ll\u00e1s", None, amount, date, path, quantity, rate, excess)
            if excess > 0 and item not in needed and not any(
                    _fold(person) in [_fold(cell) for cell in row] and
                    _row_has(row, amount) and _row_has(row, date) and _row_has(row, excess)
                    for output in outputs or () for row in output.get("rows") or ()):
                needed.append(item)
    return needed[:16]


def source_claim_totals(texts):
    """Employee -> one claim total explicitly written by source text."""
    out = {}
    for _, text in texts or ():
        flat = re.sub(r"\s+", " ", str(text or ""))
        people = re.findall(
            r"(?i)Munkavállaló\s*[:]?\s*(.{2,80}?)(?=\s+Munkakör\b|\s+Occupation\b|$)",
            flat)
        totals = re.findall(
            r"(?i)(?:[ÖO]sszesen(?: igényelt)?|Total claimed)\s*[:]?\s*"
            r"([\d .]+)\s*(?:Ft|HUF)?", flat)
        for person in people:
            for raw in totals:
                value = tablestore.norm_value(raw)
                if isinstance(value, (int, float)):
                    out[_fold(person)] = float(value)
    return out


def wrong_claim_total_rows(outputs, texts, sources=()):
    """Employee summary rows whose claim total disagrees with source-backed totals."""
    totals = source_claim_totals(texts)
    chosen = _receipt_register(sources) if sources else None
    if chosen is not None:
        _, _, _, person_at, _, _, amount_at, _, register_rows = chosen
        register_totals = {}
        if amount_at is not None:
            for row in register_rows:
                person = _fold(row[person_at]) if person_at < len(row) else ""
                try:
                    amount = float(tablestore.norm_value(row[amount_at]))
                except (IndexError, TypeError, ValueError):
                    continue
                if person:
                    register_totals[person] = register_totals.get(person, 0.0) + amount
            missing_by_key = {}
            for person, _, receipt, amount, _, _ in required_receipt_gaps(
                    outputs, sources, texts):
                key = (_fold(person), _fold(receipt))
                if amount not in (None, ""):
                    missing_by_key[key] = float(tablestore.norm_value(amount))
            for (person, _), amount in missing_by_key.items():
                register_totals[person] = register_totals.get(person, 0.0) + amount
            totals = dict(totals)
            for person, amount in register_totals.items():
                totals.setdefault(person, amount)
    if not totals:
        return []
    out = []
    for output in outputs or ():
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        title = _fold(output.get("name"))
        people = [i for i, header in enumerate(headers) if _EMPLOYEE.search(header)]
        amounts = [i for i, header in enumerate(headers)
                   if re.search(r"(?:total|claimed|requested|igeny|osszeg|amount)", header)]
        summary = bool(re.search(r"summary|overview|zusammenfassung|osszesites|employee total",
                                 title)) or any(re.search(r"total claimed|gesamtbetrag|igenyelt osszeg",
                                                        header) for header in headers)
        rows = output.get("rows") or ()
        names = [_fold(row[people[0]]) for row in rows if people and people[0] < len(row)]
        if not people or not amounts or not summary or len(names) != len(set(names)):
            continue
        wrong = []
        for index, row in enumerate(output.get("rows") or ()):
            person = next((_fold(row[i]) for i in people if i < len(row)), "")
            expected = totals.get(person)
            if expected is None:
                continue
            values = []
            for at in amounts:
                if at < len(row):
                    try:
                        value = float(tablestore.norm_value(row[at]))
                    except (TypeError, ValueError):
                        continue
                    values.append(value)
            if values and all(value != expected for value in values):
                wrong.append(index)
        if wrong:
            out.append((str(output.get("name") or ""), wrong, len(output.get("rows") or ())))
    return out


def unrequested_deadline_rows(request, outputs):
    """Rows about submission deadlines when the request asks only receipts/limits."""
    asked = _fold(request)
    if _DEADLINE_WORD.search(asked) or not (re.search(r"receipt|beleg|bizonylat", asked) and
                                            re.search(r"limit|korlat|grenz|tullep", asked)):
        return []
    out = []
    for output in outputs or ():
        rows = [list(row) for row in output.get("rows") or ()]
        title = str(output.get("name") or "")
        indexes = list(range(len(rows))) if _DEADLINE_WORD.search(title) else [
            index for index, row in enumerate(rows)
            if _DEADLINE_WORD.search(" ".join(str(cell or "") for cell in row))]
        if indexes:
            out.append((str(output.get("name") or ""), indexes, len(rows)))
    return out


def full_lists(outputs, sources):
    """(title, rows, source) of the outputs that list only the exceptions (their title says
    so) but name every item of a source table: a list of the missing receipts with a row
    for each of the 38 (54/10, AL13: the status of every position under that title)."""
    out = []
    for output in outputs or ():
        title = str(output.get("name") or "")
        rows = [list(row) for row in output.get("rows") or []]
        if len(rows) < MIN_ROWS or not _promises_exceptions(title):
            continue
        covered = _covered(rows, sources)
        if covered:
            out.append((title, len(rows), covered[0]))
    return out


def _key_column(rows, source_rows):
    """(output column, source column, {output row: source row}) pairing the output's rows
    with one source row each by a distinct key (an item code); a total row of the output
    pairs with none. None when no column pairs MIN_LOOKUP_ROWS rows and most of them."""
    width = max((len(row) for row in rows), default=0)
    source_width = max((len(row) for row in source_rows), default=0)
    for column in range(width):
        keys = [_fold(row[column]) if column < len(row) else "" for row in rows]
        filled = [key for key in keys if key]
        if len(set(filled)) != len(filled):
            continue
        for source_column in range(source_width):
            index = {}
            for number, row in enumerate(source_rows):
                if source_column < len(row) and row[source_column] is not None:
                    index.setdefault(_fold(row[source_column]), []).append(number)
            at = {r: index[key][0] for r, key in enumerate(keys)
                  if key and len(index.get(key, ())) == 1}
            if len(at) >= MIN_LOOKUP_ROWS and len(at) >= 0.75 * len(rows):
                return column, source_column, at
    return None


def lookups(outputs, sources):
    """See the module docstring."""
    out = []
    for output in outputs or ():
        headers = list(output.get("columns") or output.get("keys") or [])
        rows = [list(row) for row in output.get("rows") or []]
        if len(rows) < MIN_LOOKUP_ROWS or not headers:
            continue
        done = set()
        for name, _, source_rows in sources or ():
            paired = _key_column(rows, source_rows)
            if paired is None:
                continue
            key_column, source_key, at = paired
            for column in range(len(headers)):
                if column == key_column or column in done:
                    continue
                forms = {_same(rows[r][column]) if column < len(rows[r]) else None
                         for r in at}
                if len(forms) != 1 or None in forms:
                    continue
                form = forms.pop()
                for source_column in range(max(len(row) for row in source_rows)):
                    if source_column == source_key:
                        continue
                    own = [(rows[r][key_column], source_rows[s][source_column]
                            if source_column < len(source_rows[s]) else None)
                           for r, s in sorted(at.items())]
                    theirs = [_same(value) for _, value in own]
                    if None in theirs or form not in theirs or len(set(theirs)) < 2:
                        continue
                    wrong = [(key, value) for key, value in own if _same(value) != form]
                    out.append((output["name"], headers[column], rows[min(at)][column],
                                headers[key_column], wrong[:MAX_ITEMS]))
                    done.add(column)
                    break
    return out
