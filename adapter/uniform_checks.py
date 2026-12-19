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
import tablestore
import value_compare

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
    r"\b(?:bizonylat(?:szam)?|receipt(?: number)?|voucher|beleg(?:nr|nummer)?)\b",
    re.IGNORECASE)
_EMPLOYEE = re.compile(
    r"\b(?:munkavallalo|employee|mitarbeiter|medarbejder)\b", re.IGNORECASE)
_RECEIPT_TYPE = re.compile(
    r"\b(?:tipus|typ|type|kategorie|art|category)\b", re.IGNORECASE)
_AMOUNT = re.compile(
    r"\b(?:osszeg(?: \(.*?\))?|amount|betrag|belob)\b", re.IGNORECASE)
_DATE = re.compile(r"\b(?:datum|date|dato)\b", re.IGNORECASE)
_REGISTER_ABSENCE = re.compile(
    r"(?:not|missing).*(?:receipt|voucher|register)|nicht.*(?:beleg|verzeichnis)|"
    r"fehlt.*beleg|nem.*(?:bizonylat|nyilvantart)|hianyz.*bizonylat|"
    r"mangler.*(?:bilag|kvittering)", re.IGNORECASE)
_CATEGORY_WORDS = {
    "train": ("vonatjegy", "menetjegy", "bahnfahrkarte", "zugticket", "train ticket", "rail"),
    "meal": ("etkezes", "mahlzeit", "meal", "restaurant", "mad"),
    "hotel": ("szallas", "hotel", "unterkunft", "lodging", "accommodation"),
    "taxi": ("taxi",),
    "mileage": ("gepkocsi", "kilometer", "mileage", "own car", "km terites"),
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


def _word_has(text, word):
    return bool(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(_fold(word)),
                          _fold(text)))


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
    r"\bnincs\b|\bhianyz|\bnem talal|\bnem szerepel|\bnelkul\b|\bmissing\b|\babsent\b|"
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


def false_receipt_rows(outputs, sources):
    """Rows proved false by a specific, not-yet-used row of the receipt register.

    A blank receipt number is not enough to pair through a person's type: one employee can
    have several train tickets, only one of which is in the register. It must also match the
    row's amount and/or date. A register row can prove at most one output row false.
    """
    chosen = _receipt_register(sources)
    if chosen is None:
        return []
    _, _, _, person_at, receipt_at, type_at, amount_at, date_at, register_rows = chosen
    out = []

    def cell(row, at):
        return row[at] if at is not None and at < len(row) else None

    def same(left, right):
        if left in (None, "") or right in (None, ""):
            return False
        return tablestore.norm_value(left) == tablestore.norm_value(right)

    for output in outputs or ():
        title = str(output.get("name") or "")
        if not _promises_exceptions(title):
            continue
        rows = [list(row) for row in output.get("rows") or ()]
        headers = [_fold(header) for header in (output.get("columns") or output.get("keys") or ())]
        roles = {
            "person": next((i for i, header in enumerate(headers)
                            if _EMPLOYEE.search(header)), None),
            "receipt": next((i for i, header in enumerate(headers)
                             if _RECEIPT_ID.search(header)), None),
            "type": next((i for i, header in enumerate(headers)
                          if _RECEIPT_TYPE.search(header)), None),
            "amount": next((i for i, header in enumerate(headers)
                            if _AMOUNT.search(header)), None),
            "date": next((i for i, header in enumerate(headers)
                          if _DATE.search(header)), None),
        }
        false = []
        used = set()
        for number, row in enumerate(rows):
            if not any(_REGISTER_ABSENCE.search(str(item or "")) for item in row):
                continue
            person = _fold(cell(row, roles["person"]))
            category = _category(cell(row, roles["type"]))
            receipt = _fold(cell(row, roles["receipt"]))
            candidates = []
            for index, registered in enumerate(register_rows):
                if index in used:
                    continue
                if person and _fold(cell(registered, person_at)) != person:
                    continue
                if category and _category(cell(registered, type_at)) != category:
                    continue
                candidates.append((index, registered))
            if receipt:
                matched = next(((index, registered) for index, registered in candidates
                                if _fold(cell(registered, receipt_at)) == receipt), None)
            else:
                if not person or not category:
                    continue
                amount = cell(row, roles["amount"])
                date = cell(row, roles["date"])
                if amount in (None, "") and date in (None, ""):
                    continue
                matched = None
                for index, registered in candidates:
                    amount_matches = same(amount, cell(registered, amount_at)) \
                        if amount not in (None, "") else True
                    date_matches = same(date, cell(registered, date_at)) \
                        if date not in (None, "") else True
                    if amount_matches and date_matches:
                        matched = (index, registered)
                        break
            if matched:
                used.add(matched[0])
                false.append(number)
        if false:
            out.append((title, sorted(false), len(rows)))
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
