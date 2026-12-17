"""Checks of a result table that sets two values side by side and judges them (AJ8),
without a model.

The 20th test (.64) compared the consulting hours of patient leaflets with a register: the
result marked every row as different, since "8–12", "8:00-12:00" and "08.00–12.00 óra"
differ as text, and the English result held header text in its cells. Both were "done".

A comparison table has a verdict column (its values say "differs" or "matches": "eltér",
"egyezik", "yes"/"no" under a header asking "differs?") and two columns whose values the
code can read in one form: time ranges ("8–12" = "8:00-12:00" = "08.00–12.00 óra"; a day
without hours, "-", "zárva", "closed"), dates, numbers.

    verdicts(outputs)          [(title, column, [(row label, left, right, said)])]: the
                               rows whose verdict the normalized values contradict
    all_differ(outputs)        [(title, column, rows)]: a comparison table of at least
                               MIN_ROWS rows, every one "differs", whose values the code
                               cannot compare: a result that suspicious is not done
    transcribed(outputs, texts)  [(title, column, [(row label, cell, written, path)])]:
                               the compared column that holds the documents' values, rows
                               of which hold another value than the document's line of
                               the row writes
    header_cells(outputs, texts)  [(title, [(column, value)])]: cells holding a column
                               header of their own table or a heading of the documents
                               ("Consulting hours:") instead of a value

Stdlib only.
"""
import os
import re
import unicodedata

import date_check
import item_checks

MIN_ROWS = 3            # a smaller table differing in every row is no sign of a fault
PAIR_SHARE = 0.6        # the rows both columns of a compared pair must be readable in
MAX_ITEMS = 12          # rows named in a finding
HEADING_CHARS = 40      # a longer line is no heading


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    flat = "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()
    flat = re.sub(r"[\u2010-\u2015\u2212]", "-", flat).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", flat).strip()


# -- the verdict --

_DIFFER = re.compile(r"\belter|\bkulonb|\bnem egyez|\bnem azonos|\bmismatch|\bdiffer|"
                     r"\bdeviat|\bdiscrepan|\bnot the same|\bdoes not match|\bno match|"
                     r"\bnot match|\babweich|\bunterschied|\bstimmt nicht|\bnicht gleich|"
                     r"\bafvig|\bforskel|\bstemmer ikke|\bikke ens")
_EQUAL = re.compile(r"\begyez|\bmegegyez|\bazonos|\bmatch|\bsame\b|\bidentic|\bconsistent|"
                    r"\buberein|\bgleich|\bidentisch|\bstemmer|\bens\b")
# "nincs eltérés", "not different": a negated difference is a match
_NO_DIFFER = re.compile(r"\b(?:nem|nincs|no|not|keine?|kein|ingen|ikke)\s+(?:\w+\s+)?"
                        r"(?:elter|kulonb|differ|deviat|abweich|unterschied|afvig|forskel)")
_YES = {"igen", "yes", "y", "ja", "true", "1", "x", "\u2713", "\u2714", "+"}
_NO = {"nem", "no", "n", "nein", "nej", "false", "0", "\u2717", "\u2718"}


def _said(value):
    """"differs", "matches", "yes", "no" or None of a verdict cell."""
    text = fold(value).rstrip(".!")
    if not text:
        return None
    if text in _YES:
        return "yes"
    if text in _NO:
        return "no"
    if _NO_DIFFER.search(text):
        return "matches"
    if _DIFFER.search(text):
        return "differs"
    if _EQUAL.search(text):
        return "matches"
    return None


def _polarity(header):
    """What "yes" says under the header: "differs", "matches" or None."""
    text = fold(header)
    if _NO_DIFFER.search(text):
        return None
    if _DIFFER.search(text):
        return "differs"
    if _EQUAL.search(text):
        return "matches"
    return None


def _verdict_column(headers, rows):
    """(index, polarity) of the last column every value of which is a verdict; the
    polarity is None when its header does not say what "yes" means."""
    for index in range(len(headers) - 1, -1, -1):
        said = [_said(row[index]) for row in rows if index < len(row)]
        if not said or None in said:
            continue
        if any(value in ("yes", "no") for value in said):
            return index, _polarity(headers[index])
        return index, None
    return None, None


# -- the values, in one form --

CLOSED = ("closed",)
_CLOSED = re.compile(r"^(?:-+|nincs(?: rendeles)?|zarva|szunnap|nem rendel|closed|none|"
                     r"no (?:hours|consultation)|geschlossen|keine sprechstunde|lukket|"
                     r"ingen)$")
_TIME = r"(\d{1,2})(?:\s?[:.]\s?(\d{2}))?"
_RANGE = re.compile(_TIME + r"\s*(?:h|ora|uhr|-tol|tol)?\s*(?:-|to|bis|til)\s*" + _TIME +
                    r"(?:\s*(?:h|ora|uhr|-ig|ig)\b)?")
_FILLER = re.compile(r"\b(?:h|ora|uhr|kl|between|es|and|und|og|ig|tol)\b|[,;/&+\s]")
_NUMBER = re.compile(r"^-?\d{1,3}(?:[ \u202f]\d{3})+(?:,\d+)?$|^-?\d+(?:[.,]\d+)?$")
# 53/1 (AK3, AK4): a figure is written with its currency or unit before or after it
# ("USD 19", "$19", "18.000,- Ft", "+0,04 mm", "±0,05 mm", "+23 V"); the code reads the
# figure, so a comparison or a tolerance in SQL meets a number, not a text
_CURRENCY = r"ft|huf|forint|eur|euro|€|usd|us\$|\$|dkk|kr|gbp|£|chf|sek|nok|pln|czk"
_UNIT = (r"mm|cm|dm|km|m|m2|m3|fm|lin\.? ?m|kg|g|mg|t|l|ml|v|kv|mv|a|ma|w|kw|kwh|nm|n|"
         r"bar|mbar|pa|kpa|mpa|°c|°f|c|k|%|% ?rh|rh|h|min|s|db|pcs|pc|stk|stuck|ora|nap|"
         r"days?|1/min|rpm|lux|db\(a\)")
_LEADING = re.compile(r"^(?:%s)\.?\s*" % _CURRENCY)
_TRAILING = re.compile(r"\s*(?:[.,]-+)?\s*(?:(?:%s)\.?(?:\s*/\s*(?:%s))?|/?\s*(?:%s))\.?$" % (
    _CURRENCY, _UNIT, _UNIT))
_THOUSANDS_DOT = re.compile(r"^-?\d{1,3}(?:\.\d{3})+(?:,\d+)?$")
_THOUSANDS_COMMA = re.compile(r"^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")


def _ranges(text):
    """The time ranges of a cell as ((start, end) minutes, ...), CLOSED, or None."""
    if _CLOSED.match(text):
        return CLOSED
    found, rest = [], text
    for m in _RANGE.finditer(text):
        h1, m1, h2, m2 = (int(m.group(1)), int(m.group(2) or 0), int(m.group(3)),
                          int(m.group(4) or 0))
        if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
            return None
        found.append((h1 * 60 + m1, h2 * 60 + m2))
        rest = rest.replace(m.group(0), " ", 1)
    if not found or _FILLER.sub("", rest):
        return None
    return tuple(sorted(found))


def _number(text):
    money = False
    lead = _LEADING.match(text)
    if lead and lead.end() < len(text):
        money, text = True, text[lead.end():]
    tail = _TRAILING.search(text)
    if tail and tail.start() > 0:
        money = money or bool(re.search(_CURRENCY, tail.group(0)))
        text = text[:tail.start()]
        if not money:
            tail = _TRAILING.search(text)
            if tail and tail.start() > 0 and re.search(_CURRENCY, tail.group(0)):
                money, text = True, text[:tail.start()]
    text = text.strip()
    plus_minus = text[:1] in ("+", "\u00b1")
    if plus_minus:
        text = text[1:].strip()
    if re.match(r"^-?\d{1,3}[.,]\d{3}$", text) and money:
        # "18.000 Ft", "USD 2,119": a sum of money writes no thousandths
        text = re.sub(r"[.,]", "", text)
    elif re.match(r"^-?\d+\.\d{3}$", text):
        return None
    elif _THOUSANDS_DOT.match(text) and text.count(".") > 1 or \
            _THOUSANDS_DOT.match(text) and "," in text:
        text = text.replace(".", "")
    elif _THOUSANDS_COMMA.match(text) and (text.count(",") > 1 or "." in text):
        text = text.replace(",", "")
    if not _NUMBER.match(text):
        return None
    return float(text.replace(" ", "").replace("\u202f", "").replace(",", "."))


def normalized(value):
    """(kind, value) of a cell in one form: "time" (time ranges or CLOSED), "date",
    "number"; None for anything else."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return ("number", float(value))
    text = fold(value)
    if not text:
        return None
    spans = date_check._date_spans(text)
    days = [day for _, _, day in spans if day]
    if days and not re.sub(r"[\W_]+", "", _strip(text, spans)):
        return ("date", tuple(days))
    ranges = _ranges(text)
    if ranges:
        return ("time", ranges)
    number = _number(text)
    return ("number", number) if number is not None else None


def _strip(text, spans):
    for start, end, _ in sorted(spans, reverse=True):
        text = text[:start] + text[end:]
    return text


def _comparable(a, b):
    return bool(a and b and a[0] == b[0])


def _pair(headers, rows, skip):
    """(left, right) of the two columns the table compares: the pair of columns both of
    whose values read in one form in most rows; None when no pair or more than one."""
    width = len(headers)
    readable = [[normalized(row[i]) if i < len(row) else None for i in range(width)]
                for row in rows]
    best, count = [], 0
    for left in range(width):
        for right in range(left + 1, width):
            if left in skip or right in skip:
                continue
            both = sum(1 for values in readable if _comparable(values[left], values[right]))
            if both < max(2, PAIR_SHARE * len(rows)):
                continue
            if both > count:
                best, count = [(left, right)], both
            elif both == count:
                best.append((left, right))
    return best[0] if len(best) == 1 else None


def _label(row, skip):
    """The words naming a row: its text cells outside the compared ones."""
    return " / ".join(str(value) for index, value in enumerate(row)
                      if index not in skip and isinstance(value, str) and value.strip()
                      and normalized(value) is None)[:80]


def _tables(outputs):
    for output in outputs:
        headers = list(output.get("columns") or output.get("keys") or [])
        rows = [list(row) for row in output.get("rows") or []]
        if headers and rows:
            yield output["name"], headers, rows


def _differs(said, polarity):
    if said in ("differs", "matches"):
        return said == "differs"
    return (said == "yes") == (polarity == "differs")


def _learned(rows, verdict, pair):
    """The polarity of a yes/no column without a telling header, read from the rows: the
    ones whose compared values are written the same say one word, the ones whose values
    differ in one form say mostly the other. None when the column does not follow them
    (it is no verdict of the comparison)."""
    left, right = pair
    same, other = set(), []
    for row in rows:
        a, b = normalized(row[left]), normalized(row[right])
        if fold(row[left]) and fold(row[left]) == fold(row[right]):
            same.add(_said(row[verdict]))
        elif _comparable(a, b) and a != b:
            other.append(_said(row[verdict]))
    if len(same) != 1 or not other:
        return None
    word = same.pop()
    flip = {"yes": "no", "no": "yes"}.get(word)
    if flip is None or other.count(flip) * 2 <= len(other):
        return None
    return "matches" if word == "yes" else "differs"


def verdicts(outputs):
    """See the module docstring."""
    out = []
    for title, headers, rows in _tables(outputs):
        verdict, polarity = _verdict_column(headers, rows)
        if verdict is None:
            continue
        pair = _pair(headers, rows, {verdict})
        if pair is None:
            continue
        said = [_said(row[verdict]) for row in rows]
        if polarity is None and any(value in ("yes", "no") for value in said):
            polarity = _learned(rows, verdict, pair)
            if polarity is None:
                continue
        left, right = pair
        wrong = []
        for row, value in zip(rows, said):
            a, b = normalized(row[left]), normalized(row[right])
            if not _comparable(a, b):
                continue
            if (a != b) != _differs(value, polarity):
                wrong.append((_label(row, {left, right, verdict}), row[left], row[right],
                              row[verdict]))
        if wrong:
            out.append((title, headers[verdict], wrong[:MAX_ITEMS]))
    return out


def all_differ(outputs):
    """See the module docstring. A list of the exceptions only (its title names
    deviations, gaps or differences) differs in every row by design: it is left out."""
    out = []
    for title, headers, rows in _tables(outputs):
        if len(rows) < MIN_ROWS or item_checks._EXCEPTIONS.search(item_checks.fold(title)):
            continue
        verdict, polarity = _verdict_column(headers, rows)
        if verdict is None:
            continue
        said = [_said(row[verdict]) for row in rows]
        if any(value in ("yes", "no") for value in said) and polarity is None:
            continue
        if not all(_differs(value, polarity) for value in said):
            continue
        if _pair(headers, rows, {verdict}) is not None:
            continue    # verdicts() checks each row on its values
        out.append((title, headers[verdict], len(rows)))
    return out


def _named_in(label, line):
    return re.search(r"(?<!\w)%s(?!\w)" % re.escape(label), line)


def _written(row, skip, documents):
    """(path, text) of what the documents [(path, folded lines, lines)] write for a row:
    the one document that names a text cell of the row ("Fül-orr-gégészet"), its one line
    that names another ("Csütörtök: 13:00 - 17:00"), read after that cell; None."""
    labels = []
    for index, value in enumerate(row):
        if index not in skip and isinstance(value, str) and normalized(value) is None:
            text = fold(value)
            if len(text) > 1 and text not in labels:
                labels.append(text)
    for first in labels:
        holders = [(path, lines, originals) for path, lines, originals in documents
                   if any(_named_in(first, line) for line in lines)]
        if len(holders) != 1:
            continue
        path, lines, originals = holders[0]
        for other in labels:
            if other == first:
                continue
            found = [(number, line) for number, line in enumerate(lines)
                     if _named_in(other, line)]
            if len(found) == 1:
                number, line = found[0]
                rest = line[_named_in(other, line).end():].lstrip(" :\t")
                if normalized(rest):
                    # the document's own words, when they read the same
                    original = originals[number].split(":", 1)[-1].strip()
                    return path, original if normalized(original) == normalized(rest) \
                        else rest
    return None


def transcribed(outputs, texts=()):
    """[(title, column, [(row label, cell, written, path)])]: a compared column of a
    comparison table that holds what the documents write (the column agreeing with them
    in the most rows) and rows of which hold another value than the document's line of
    the row (.64-like run: the leaflet's "13:00 - 17:00" copied as the register's
    "13:00-16:00", so a difference was lost)."""
    documents = []
    for path, text in texts or ():
        originals = str(text or "").splitlines()
        documents.append((path, [fold(line) for line in originals], originals))
    out = []
    if not documents:
        return out
    for title, headers, rows in _tables(outputs):
        verdict, _ = _verdict_column(headers, rows)
        if verdict is None:
            continue
        pair = _pair(headers, rows, {verdict})
        if pair is None:
            continue
        skip = {verdict} | set(pair)
        written = [_written(row, skip, documents) for row in rows]
        results = {}
        for column in pair:
            agree, wrong = 0, []
            for row, found in zip(rows, written):
                if not found:
                    continue
                cell, said = normalized(row[column]), normalized(found[1])
                if not _comparable(cell, said):
                    continue
                if cell == said:
                    agree += 1
                else:
                    wrong.append((_label(row, skip), row[column], found[1], found[0]))
            results[column] = (agree, wrong)
        (best, (agree, wrong)), (second, (other, wrong_too)) = sorted(
            results.items(), key=lambda item: -item[1][0])
        if agree < max(2, PAIR_SHARE * len(rows)) or not wrong:
            continue
        column = headers[best]
        if agree == other:
            # both sides agree with the documents as often: the rows both hold another
            # value than the document (the document's side typed as the other's)
            both = {item[0] for item in wrong_too}
            wrong = [item for item in wrong if item[0] in both]
            column = "%s / %s" % (headers[min(best, second)], headers[max(best, second)])
            if not wrong:
                continue
        out.append((title, column, wrong[:MAX_ITEMS]))
    return out


_OLD_COLUMN = re.compile(
    r"\b(?:regi|korabbi|old|existing|previous|alt|vorherig|frueher|tidligere|gammel)\w*"
)
_NEW_COLUMN = re.compile(r"\b(?:uj|new|neu|ny|aktualis|current|aktuell)\w*")
_PRICE_COLUMN = re.compile(r"\b(?:ar|dij|price|fee|preis|gebuehr)\w*")
_CORRECTION_VERDICT = re.compile(
    r"\b(?:javitando|elavult|elter|needs? correction|must fix|correction required|"
    r"differs?|abweich\w*|zu korrigieren|afvig\w*|rettelse)\b"
)


def truncated_old_values(outputs, texts=()):
    """Old/reference values cut in the middle of their own document line.

    A partial phrase such as ``hétfőtől csütörtökig 7`` is a prefix of
    ``... 7:30-19:00`` and must not enter a comparison as the complete old
    value. The row identifies its source document by path or basename.
    """
    documents = {}
    for path, text in texts or ():
        documents[fold(path)] = (path, str(text or "").splitlines())
        documents[fold(os.path.basename(path))] = documents[fold(path)]
    out = []
    for title, headers, rows in _tables(outputs):
        old_columns = [index for index, header in enumerate(headers)
                       if _OLD_COLUMN.search(fold(header))]
        if not old_columns:
            continue
        wrong = {}
        for row in rows:
            source = None
            for cell in row:
                if isinstance(cell, str):
                    value = fold(cell)
                    source = documents.get(value) or documents.get(
                        fold(os.path.basename(cell)))
                if source:
                    break
            if source is None:
                continue
            path, lines = source
            for index in old_columns:
                if index >= len(row) or not isinstance(row[index], str):
                    continue
                cell = fold(row[index])
                if len(cell) < 5 or normalized(cell) is not None:
                    continue
                for original in lines:
                    line = fold(original)
                    at = line.find(cell)
                    if at < 0:
                        continue
                    tail = line[at + len(cell):]
                    if tail and re.match(r"^\s*[:\-]?\s*\d", tail):
                        wrong.setdefault(index, []).append(
                            (_label(row, set(old_columns)), row[index], original, path))
                    break
        for index, items in wrong.items():
            out.append((title, headers[index], items[:MAX_ITEMS]))
    return out


def _written_in_document(document, value):
    found = normalized(value)
    if found and found[0] == "number":
        tokens = re.findall(r"\d[\d .,\u202f]*\d|\d", document)
        return any(normalized(token) == found for token in tokens)
    return fold(value) in document


def _reference_price_rows(references):
    found = []
    for table in references or ():
        headers = [fold(header) for header in table.get("headers") or ()]
        prices = [index for index, header in enumerate(headers)
                  if _PRICE_COLUMN.search(header)]
        if len(headers) < 2 or not prices:
            continue
        price = prices[-1]
        for row in table.get("rows") or ():
            if price >= len(row):
                continue
            keys = [fold(row[index]) for index in range(len(row))
                    if index != price and index < len(row)
                    and isinstance(row[index], str) and fold(row[index])]
            if keys:
                found.append((table.get("document"), keys, row[price]))
    return found


def reference_price_values(outputs, references, texts=()):
    """New-price cells that do not hold the dated price-list value of the row's item."""
    reference_rows = _reference_price_rows(references)
    documents = {}
    for path, text in texts or ():
        documents[fold(path)] = (path, str(text or ""))
        documents[fold(os.path.basename(path))] = documents[fold(path)]
    wrong = []
    for title, headers, rows in _tables(outputs):
        new_prices = [index for index, header in enumerate(headers)
                      if _NEW_COLUMN.search(fold(header))
                      and _PRICE_COLUMN.search(fold(header))]
        if not new_prices:
            continue
        table_wrong = []
        for row in rows:
            source = None
            for cell in row:
                if isinstance(cell, str):
                    folded = fold(cell)
                    source = documents.get(folded) or documents.get(fold(os.path.basename(cell)))
                if source:
                    break
            if source is None:
                continue
            path, document = source
            row_keys = {fold(cell) for cell in row
                        if isinstance(cell, str) and fold(cell)}
            document_keys = {fold(line) for line in document.splitlines() if fold(line)}
            candidates = []
            for origin, keys, value in reference_rows:
                if any(key in row_keys or key in document_keys for key in keys):
                    candidates.append((origin, normalized(value)))
            if len(candidates) != 1:
                continue
            reference, expected = candidates[0]
            if expected is None or expected[0] != "number":
                continue
            for index in new_prices:
                actual = normalized(row[index]) if index < len(row) else None
                if actual != expected:
                    table_wrong.append((_label(row, set(new_prices)), row[index]
                                        if index < len(row) else None, expected[1], reference,
                                        path))
        if table_wrong:
            wrong.append((title, headers[new_prices[0]], table_wrong[:MAX_ITEMS]))
    return wrong


def _schedule(value):
    return tuple(sorted((int(match.group(1)) * 60 + int(match.group(2) or 0),
                         int(match.group(3)) * 60 + int(match.group(4) or 0))
                        for match in _RANGE.finditer(fold(value))))


def source_old_and_schedule_values(outputs, texts=()):
    """Old values absent from the row's document, and false schedule verdicts."""
    documents = {}
    for path, text in texts or ():
        documents[fold(path)] = (path, fold(text))
        documents[fold(os.path.basename(path))] = documents[fold(path)]
    role_wrong, schedule_wrong = [], []
    for title, headers, rows in _tables(outputs):
        old = [index for index, header in enumerate(headers)
               if _OLD_COLUMN.search(fold(header))]
        new = [index for index, header in enumerate(headers)
               if _NEW_COLUMN.search(fold(header))]
        schedules_old = [index for index in old
                         if re.search(r"rendeles|opening|hours|sprech|abning", fold(headers[index]))]
        schedules_new = [index for index in new
                         if re.search(r"rendeles|opening|hours|sprech|abning", fold(headers[index]))]
        verdicts = [index for index, header in enumerate(headers)
                    if _CORRECTION_VERDICT.search(fold(header))]
        for row in rows:
            source = None
            for cell in row:
                if isinstance(cell, str):
                    folded = fold(cell)
                    source = documents.get(folded) or documents.get(fold(os.path.basename(cell)))
                if source:
                    break
            if source is None:
                continue
            path, document = source
            old_missing = set()
            for index in old:
                if index >= len(row) or not row[index]:
                    continue
                if not _written_in_document(document, row[index]):
                    old_missing.add(index)
                    role_wrong.append((title, headers[index], _label(row, set(old)),
                                       row[index], path))
            for left in schedules_old:
                if left in old_missing:
                    continue
                for right in schedules_new:
                    before, after = (_schedule(row[left]) if left < len(row) else (),
                                     _schedule(row[right]) if right < len(row) else ())
                    if not before or before != after:
                        continue
                    for verdict in verdicts:
                        header = fold(headers[verdict])
                        if not re.search(r"rendeles|opening|hours|sprech|abning", header):
                            continue
                        said = _said(row[verdict]) if verdict < len(row) else None
                        if said in ("yes", "differs"):
                            schedule_wrong.append((title, headers[verdict],
                                                   _label(row, {left, right, verdict}),
                                                   row[verdict]))
    return role_wrong, schedule_wrong


def _headings(texts):
    """The heading lines of the documents ("Consulting hours:", "Rendelési idő:"): a short
    line that ends with a colon and holds no value."""
    found = set()
    for _, text in texts or ():
        for line in str(text or "").splitlines():
            line = line.strip()
            if line.endswith(":") and 3 < len(line) <= HEADING_CHARS:
                found.add(fold(line.rstrip(":")))
    return found


def header_cells(outputs, texts=()):
    """See the module docstring. A cell is compared with its own column's header only (a
    total row's label may be another column's header)."""
    headings = _headings(texts)
    out = []
    for title, headers, rows in _tables(outputs):
        wrong = []
        for row in rows:
            for header, value in zip(headers, row):
                if not isinstance(value, str):
                    continue
                text = fold(value).rstrip(":").strip()
                if len(text) > 2 and re.search(r"[^\W\d_]", text) and \
                        (text == fold(header) or text in headings) and \
                        (header, value) not in wrong:
                    wrong.append((header, value))
        if wrong:
            out.append((title, wrong[:MAX_ITEMS]))
    return out
