"""The latest dated record of an item decides (AJ8), without a model.

The 20th test (.64) asked which devices are due for calibration, over ten calibration
certificates and a device list. A device calibrated again had two certificates, and the
result took its dates from the earlier one: the device was listed as due, though its latest
certificate runs for another half year. The result was "done".

A record is one document or one row of a source table that names an item (its id: MM-103,
TAN-0630, a key value of a source table) and dated lines ("Kalibrálás dátuma: 2025. 01. 15.",
a column "Next due"). A document naming more items of one kind (a list of devices, or
every certificate in one file) is no record of any of them as a whole; its sections are:
a line naming one of them begins the section of that item (a certificate's "Device ID:
ME-04", a log line "ME-04 2026-11-28 2027-11-28"), and its dated lines are that item's
record, up to a line naming another. When an item has more records, the one later than
all the others is its current record: later on every dated label the two share ("Date of
calibration", "Next calibration due"), or, with no label in common, wholly after the other.

AL4 (the .69 test): the renewed certificate of ME-04 was a document, while the register
the steps read still held its expired date, and the result listed it as due ("done"):
- an id is the key value of a source table however a document writes it ("ME 04", "ME04",
  "ME-004" for the register's "ME-04"), and when a text names key values of the source
  tables, only those are its subjects (the reference standard "ET-0417" or another
  certificate's number named beside a device is no item of the record);
- rows(found) are the engine's task table of the items' records, which the steps join to
  judge each item by its latest record;
- superseded(found, outputs, horizon) holds a row that calls an item expired or due
  ("lejárt", "esedékes", "overdue", "fällig") while its latest record runs past the
  request's date: with or without the earlier dates in the row.

    histories(store, texts, skip)   {id: {"current": record, "earlier": [record]}}: the
                                    items with a current record and earlier ones
    stale(found, outputs)           [(title, [(id, stale date, its source, current date,
                                    its source)])]: the outputs with one row per item whose
                                    row of an item gives a date of an earlier record, not the
                                    current record's date of the same label
    superseded(found, outputs, horizon)
                                    [(title, [(id, verdict, current source, its last
                                    date)])]: the rows calling an item expired or due whose
                                    current record runs past `horizon`
    rows(found)                     [item_id, record_file, date_label, date_value, latest]
                                    of every dated label of the items' records (TABLE,
                                    COLUMNS)

An output that lists an item in more rows (a history, every certificate) is not checked.

Stdlib only.
"""
import calendar
import functools
import re
import unicodedata

import date_check
import item_checks
import window_checks

MAX_ITEMS = 40          # items named in a finding
KEY_CHARS = 24          # a longer cell is no key value of a source table
VERDICT_CHARS = 40      # a longer cell is an explanation, not a row's verdict
LABEL_CHARS = 60        # the label of a dated line kept for the task table

TABLE = "item_records"
COLUMNS = ["item_id", "record_file", "date_label", "date_value", "latest"]

# An id written as letters and a number ("ME-04", "Mérleg 7"): the form a document may
# write with another separator or none ("ME 04", "ME04") or with more leading zeros.
_SHAPE = re.compile(r"^([^\W\d_]{1,8})[- _/.]?0*(\d{1,6})$")

# A row's verdict that an item has expired or is due (folded, four languages); not one
# negated ("nem esedékes", "not yet due") and not an expiry still to come ("lejár").
_DUE = re.compile(
    r"(?<!nem )(?<!not )(?<!yet )(?<!no )(?<!nicht )(?<!noch )(?<!ikke )(?<!endnu )"
    r"(?:\blejart|\blejaro\w*|\besedekes|\bkalibralando|\btullepett|"
    r"\bexpired|\boverdue|\bdue\b|\bout of date|\blapsed|"
    r"\babgelaufen|\bfallig|\buberfallig|\bueberfaellig|\bfaellig|"
    r"\budlobet|\budløbet|\bforfalden|\bforfaldent|\boverskredet)")
# A row's verdict that the item is valid or not due.
_VALID = re.compile(
    r"\bervenyes|\brendben|\bmegfelel|\bnem esedekes|\bnem jart le|\bvalid\b|\bcurrent\b|"
    r"\bnot due|\bnot yet due|\bnot expired|\bok\b|\bin order|\bgultig|\bnicht fallig|"
    r"\bgyldig|\bikke forfalden|\bi orden")
_YES = re.compile(r"^(?:igen|yes|ja|x|\u2713|\u2714|true|1)$")


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in flat if not unicodedata.combining(ch)).casefold()


def _plain(text):
    """Text with its dashes and spaces made alike, for finding an id in it."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"[\u2010-\u2015\u2212\u00ad]", "-", text).replace("\u00a0", " ")


def _dates(text):
    return [day for _, _, day in date_check._date_spans(_plain(text)) if day]


def _label(text):
    """The words of a line before its first date (the dated line's label)."""
    words = re.findall(r"[^\W\d_]+", fold(text))
    return " ".join(words[:8])


def _label_key(label):
    """The first word of a dated line's label: the label two records share when they are
    about the same thing, whatever the words before it ("Utolsó kalibrálás" and the
    certificate's own wording, 55/1 O6)."""
    label = label[0] if isinstance(label, tuple) else label
    words = str(label or "").split()
    return words[0] if words else ""


def _dates_of(record, key):
    """[dates] of the labels of `record` whose first word is `key`."""
    return [day for label, day in record["labels"].items() if _label_key(label) == key]


def _event_dates(record):
    """Dates of the record's own event, not a future due or expiry date."""
    future = ("kovetkezo", "esedekes", "lejar", "ervenyes", "next", "due", "expir",
              "valid until", "falder", "udlo", "naechst", "nachst", "ablauf", "gueltig",
              "gultig")
    return [day for label, day in record["labels"].items()
            if not any(word in fold(_label_key(label)) for word in future)]


def _shown_label(text):
    """The label of a dated line as written, for the task table."""
    text = re.sub(r"\s+", " ", str(text or "")).strip(" \t:;,.-|")
    return text[:LABEL_CHARS]


def _family(token):
    return re.sub(r"[\d\W_]+", "", token).upper()


def _canon(token):
    """(letters, number) of an id of the letters-and-number shape, else None."""
    m = _SHAPE.match(_plain(token).strip())
    return (fold(m.group(1)), m.group(2)) if m else None


@functools.lru_cache(maxsize=64)
def _patterns(keys):
    """[(key, pattern)] finding each key value in a text, in its other forms too."""
    out = []
    for key in sorted(keys):
        exact = re.escape(_plain(key))
        m = _SHAPE.match(_plain(key).strip())
        if m:
            exact = "%s|%s[- _/.]?0*%s" % (exact, re.escape(m.group(1)), m.group(2))
        out.append((key, re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % exact)))
    return tuple(out)


@functools.lru_cache(maxsize=64)
def _canons(keys):
    found = {}
    for key in keys:
        canon = _canon(key)
        if canon:
            found.setdefault(canon, key)
    return found


def _identifier(value):
    """Whether a cell reads as an id: it begins with a letter and holds no space, or it
    is letters and a number ("Mérleg 7"); not a figure with its unit ("±2 V") or a
    description ("Mikrométer 25–50 mm")."""
    return bool(re.match(r"[^\W\d_]", value)) and \
        (not re.search(r"\s", value) or bool(_SHAPE.match(_plain(value))))


def _key_values(store, skip):
    """The key values of the source tables: a column whose every value is distinct, short,
    holds a digit and a letter and reads as an id (a device id of a device list).

    55/1 (O6): a register with a footer row ("Utolsó frissítés: 2026. 11. 30. - ...")
    holds no such column -- the footer breaks the distinctness -- though its id column is
    plainly a device id. A column whose values are all ids of one shape (letters and a
    number, "ME-04") is a key column too, footer or not."""
    found = set()
    for _, _, rows in item_checks._source_tables(store, skip):
        for index in range(max((len(row) for row in rows), default=0)):
            values = [str(row[index]).strip() for row in rows
                      if index < len(row) and row[index] not in (None, "")]
            if len(values) < 2 or len(values) != len(rows) or len(set(values)) != len(values):
                continue
            if all(len(value) <= KEY_CHARS and re.search(r"\d", value) and
                   _identifier(value) and not _dates(value) for value in values):
                found.update(values)
    for _, _, rows in item_checks._source_tables(store, skip):
        for index in range(max((len(row) for row in rows), default=0)):
            values = [str(row[index]).strip() for row in rows
                      if index < len(row) and row[index] not in (None, "")]
            if len(values) < 2 or len(set(values)) != len(values):
                continue
            canons = {_canon(value) for value in values}
            if len(canons) == len(values) and sum(
                    bool(value) and len(value) <= KEY_CHARS and
                    bool(_SHAPE.match(_plain(value)))
                    for value in values) >= 2:
                found.update(value for value in values
                             if value and len(value) <= KEY_CHARS and
                             _SHAPE.match(_plain(value)))
    return found


def _named(text, keys):
    """The ids `text` names: item ids (MM-103, ISO 9001 left out: a standard is no item
    of its own) and the key values of the source tables, in any of their forms. 54/4: an
    id going on after a slash ("DPA-2026/03", an agreement's number) is one id, not the
    item "DPA-2026"."""
    text = _plain(text)
    keys = frozenset(keys)
    canons = _canons(keys)
    found = set()
    for match in item_checks._ITEM.finditer(text):
        token = match.group(0)
        if re.match(r"(ISO|IEC|EN|MSZ|DIN)\b", token):
            continue
        tail = re.match(r"/\d+(?![\w-])", text[match.end():])
        token = item_checks._norm(token + (tail.group(0) if tail else ""))
        found.add(canons.get(_canon(token), token))
    for key, pattern in _patterns(keys):
        if pattern.search(text):
            found.add(key)
    return found


def _subjects(named, keys=()):
    """The ids a record is about: the key values of the source tables it names (when it
    names any), the ones no other id of their kind stands beside."""
    keyed = {token for token in named if token in keys}
    families = {}
    for token in keyed or named:
        families.setdefault(_family(token), []).append(token)
    return {tokens[0] for tokens in families.values() if len(tokens) == 1}


def _record(source, dated):
    """{source, labels: {(label, n): date}, names: {(label, n): label as written}, dates}
    of the dated lines [(label, [dates], label as written)]."""
    labels, names = {}, {}
    for label, days, shown in dated:
        for n, day in enumerate(days):
            if (label, n) not in labels:
                labels[(label, n)] = day
                names[(label, n)] = shown
    return {"source": source, "labels": labels, "names": names,
            "dates": set(labels.values())}


def _dated(line):
    """(label, [dates], label as written) of a line with dates, else None."""
    plain = _plain(line)
    spans = [(start, day) for start, _, day in date_check._date_spans(plain) if day]
    if not spans:
        return None
    head = plain[:spans[0][0]]
    return (_label(head), [day for _, day in spans], _shown_label(head))


def _document_records(path, text, keys):
    """[(subjects, record)] of one document: the whole of it when it is about one item of
    each kind, else its sections (see the module docstring)."""
    lines = str(text or "").splitlines()
    subjects = _subjects(_named(text, keys), keys)
    if subjects:
        dated = [found for found in map(_dated, lines) if found]
        return [(subjects, _record(path, dated))] if dated else []
    named = [_named(line, keys) for line in lines]
    every = set().union(*named) if named else set()
    keyed = {token for token in every if token in keys}
    families = {}
    for token in keyed or every:
        families.setdefault(_family(token), set()).add(token)
    many = {family for family, tokens in families.items() if len(tokens) > 1}
    out, current, dated = [], None, []

    def close():
        if current and dated:
            out.append(({current}, _record("%s, section %d" % (path, len(out) + 1), dated)))

    for line, tokens in zip(lines, named):
        heads = {token for token in (tokens & keyed if keyed else tokens)
                 if _family(token) in many}
        if heads:
            close()
            current, dated = (next(iter(heads)) if len(heads) == 1 else None), []
        found = _dated(line)
        if found and current:
            dated.append(found)
    close()
    return out


def _records(store, texts, skip):
    keys = frozenset(_key_values(store, skip))
    records = {}
    for path, text in texts or ():
        for subjects, record in _document_records(path, text, keys):
            for token in subjects:
                records.setdefault(token, []).append(record)
    for name, headers, rows in item_checks._source_tables(store, skip):
        for number, row in enumerate(rows, 1):
            cells = ["" if value is None else str(value) for value in row]
            subjects = _subjects(_named(" | ".join(cells), keys), keys)
            dated = [(_label(header), _dates(cell), _shown_label(header))
                     for header, cell in zip(headers, cells)]
            dated = [found for found in dated if found[1]]
            if subjects and dated:
                record = _record("%s, row %d" % (name, number), dated)
                for token in subjects:
                    records.setdefault(token, []).append(record)
    return records


def _month_later(day, months):
    """The same day `months` later, clamped to that month's last day."""
    number = day.month - 1 + months
    year, month = day.year + number // 12, number % 12 + 1
    return day.replace(year=year, month=month,
                       day=min(day.day, calendar.monthrange(year, month)[1]))


def _derived_due(history):
    """The current record's next due date from an earlier record's calibration interval.

    O6's renewed certificate states the new calibration date but deliberately no next due
    date; the register states that the instrument is calibrated every 12 months.  Reusing
    that proven interval makes the certificate's 2026-12-02 event run until 2027-12-02,
    rather than treating the certificate's event date as its expiry.
    """
    current = history["current"]
    events = _event_dates(current)
    if not events:
        return None
    event = max(events)
    if any(day > event for day in current["dates"]):
        return None
    intervals = []
    for record in history["earlier"]:
        old_events = _event_dates(record)
        future = [day for day in record["dates"] if any(day > old for old in old_events)]
        if not old_events or not future:
            continue
        old_event, old_due = max(old_events), min(future)
        months = (old_due.year - old_event.year) * 12 + old_due.month - old_event.month
        if months >= 1 and _month_later(old_event, months) == old_due:
            intervals.append((months, old_event))
    if not intervals:
        return None
    return _month_later(event, min(intervals)[0])


def _effective_last(history):
    """The latest explicit or interval-derived date proving that a record is still live."""
    derived = _derived_due(history)
    if derived:
        return "Next due (derived from the calibration interval)", derived
    return _last(history["current"])


def _superseded_by(new, old):
    """Whether `new`'s own event date proves it later than `old`.

    A certificate does not supersede a register row merely because the row has a future
    due date. With different label wording, compare the last actual event dates and keep
    the old record when that comparison is inconclusive or points backwards."""
    shared = {_label_key(label) for label in new["labels"]} & \
             {_label_key(label) for label in old["labels"]}
    if shared:
        pairs = []
        for key in shared:
            for day in _dates_of(new, key):
                for old_day in _dates_of(old, key):
                    pairs.append((day, old_day))
        if pairs:
            return all(a >= b for a, b in pairs) and any(a > b for a, b in pairs)
    new_dates, old_dates = _event_dates(new), _event_dates(old)
    return bool(new_dates and old_dates and max(new_dates) > max(old_dates))


def histories(store, texts, skip=()):
    """{id: {"current", "earlier"}} of the items with more records, one later than all."""
    found = {}
    for token, records in _records(store, texts, set(skip or ())).items():
        unique = []
        for record in records:
            if not any(record["source"] == other["source"] for other in unique):
                unique.append(record)
        if len(unique) < 2:
            continue
        current = [record for record in unique
                   if all(record is other or _superseded_by(record, other)
                          for other in unique)]
        if len(current) != 1:
            continue
        found[token] = {"current": current[0],
                        "earlier": [record for record in unique if record is not current[0]]}
    return found


def due_source_rows(store, found, span, skip=()):
    """{item: (due date, headers, cells)} of source rows due in `span`.

    A row whose item has a newer record is judged from that record; its stale source due
    date is not included."""
    if not span:
        return {}
    start, end, _ = span
    keys = frozenset(key for key in _key_values(store, skip) if _canon(key))
    if not keys:
        return {}
    expected = {}
    for name, headers, rows in item_checks._source_tables(store, skip):
        columns = [index for index, header in enumerate(headers)
                   if window_checks._DUE_HEADER.search(fold(header))]
        if not columns:
            continue
        for number, row in enumerate(rows, 1):
            cells = ["" if value is None else str(value) for value in row]
            subjects = _subjects(_named(" | ".join(cells), keys), keys)
            if len(subjects) != 1:
                continue
            token = next(iter(subjects))
            history = found.get(token)
            if history and history["current"]["source"] != "%s, row %d" % (name, number):
                continue
            days = [day for index in columns if index < len(cells)
                    for day in _dates(cells[index]) if start <= day <= end]
            if days:
                day = max(days)
                old = expected.get(token)
                if old is None or day > old[0]:
                    expected[token] = (day, list(headers), cells)
    return expected


def due_requested(request):
    """Whether the request asks which items are due or expire in a period."""
    return bool(re.search(
        r"\b(?:lejar\w*|jar\s+le|esedek\w*|kalibralando|expir\w*|due\b|overdue|fallig\w*|"
        r"uberfallig\w*|udlob\w*|forfald\w*)", fold(request)))


def missing_due(store, found, outputs, span, skip=()):
    """[(title, [(item, due date)])] of due source rows an output left out.

    The output is a due-date table when its rows carry one of the source's shaped ids
    and it has a due-date column. A later record may remove a stale source row; every
    other source row due in the window must carry its source date."""
    expected = due_source_rows(store, found, span, skip)
    if not expected:
        return []
    keys = frozenset(expected)
    due_outputs = []
    keyed_view = []
    for output in outputs or ():
        headers = [str(header) for header in output.get("columns") or ()]
        columns = [index for index, header in enumerate(headers)
                   if window_checks._DUE_HEADER.search(fold(header))]
        rows = output.get("rows") or ()
        identifies = any(_named(" | ".join(str(value) for value in row), keys)
                         for row in rows)
        if columns:
            keyed_view.append((output, identifies, rows))
        if columns and (not rows or identifies):
            due_outputs.append((output, columns))
    if not due_outputs:
        if any(rows and not identifies for _, identifies, rows in keyed_view):
            return []
        title = next((output.get("name") for output in reversed(list(outputs or ()))
                      if output.get("name")), None)
        return [(title, [(token, value[0]) for token, value in sorted(expected.items())])] \
            if title else []
    out = []
    for output, columns in due_outputs:
        shown = {}
        for row in output.get("rows") or ():
            subjects = _named(" | ".join(str(value) for value in row), keys)
            days = [day for index in columns if index < len(row)
                    for day in _dates(row[index])]
            for token in subjects:
                shown.setdefault(token, set()).update(days)
        missing = sorted((token, value[0]) for token, value in expected.items()
                         if value[0] not in shown.get(token, ()))
        if missing:
            out.append((output["name"], missing))
    return out


def stale_due(store, found, outputs, span, skip=()):
    """[(title, [item])] whose renewed record is still listed as due in an output."""
    expected = set(due_source_rows(store, found, span, skip))
    out = []
    for output in outputs or ():
        headers = [str(header) for header in output.get("columns") or ()]
        due_headers = [index for index, header in enumerate(headers)
                       if window_checks._DUE_HEADER.search(fold(header))]
        title_due = bool(_DUE.search(fold(output.get("name") or "")))
        due_list = title_due or bool(due_headers)
        wrong = []
        for row in output.get("rows") or ():
            tokens = _named(" | ".join("" if value is None else str(value) for value in row),
                            set(found)) & set(found)
            stale = tokens - expected
            if not stale:
                continue
            marked = any(_YES.match(fold(value).strip()) and
                         index < len(headers) and
                         window_checks._DUE_HEADER.search(fold(headers[index]))
                         for index, value in enumerate(row) if value is not None)
            row_days = {day for value in row for day in _dates(value)}
            old_days = {day for token in stale for record in found[token]["earlier"]
                        for day in record["dates"]}
            if marked or (title_due and stale) or (due_list and row_days & old_days):
                wrong.extend(sorted(stale))
        if wrong:
            out.append((output["name"], sorted(set(wrong))))
    return out


def _stale_dates(history):
    """[(date, earlier source, current date or None, current source)] of an item: the
    dates of its earlier records its current record does not hold, with the current
    record's date of the same label."""
    current = history["current"]
    out = []
    for record in history["earlier"]:
        for label, day in sorted(record["labels"].items(), key=lambda item: item[1]):
            if day in current["dates"]:
                continue
            out.append((day, record["source"], current["labels"].get(label),
                        current["source"]))
    return out


def stale(found, outputs):
    """[(title, [(id, date, source, current date, current source)])] of the outputs whose
    row of an item gives a date of its earlier record (see the module docstring)."""
    if not found:
        return []
    keys = set(found)
    out = []
    for output in outputs:
        rows = output.get("rows") or []
        named = [_named(" | ".join("" if value is None else str(value) for value in row),
                        keys) & keys for row in rows]
        counts = {}
        for tokens in named:
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
        wrong = []
        for row, tokens in zip(rows, named):
            days = {day for value in row if value is not None for day in _dates(value)}
            for token in sorted(tokens):
                if counts[token] != 1 or not days:
                    continue
                current = found[token]["current"]
                for day, source, now, now_source in _stale_dates(found[token]):
                    if day not in days:
                        continue
                    if (now in days) if now else bool(days & current["dates"]):
                        continue
                    wrong.append((token, day, source, now or min(current["dates"]),
                                  now_source))
                    break
        if wrong:
            out.append((output["name"], wrong[:MAX_ITEMS]))
    return out


def _last(record):
    """(label as written, date) of a record's latest dated label."""
    key = max(record["labels"], key=lambda label: (record["labels"][label], label))
    label = str(key).strip()
    return record["names"].get(key) or label, record["labels"][key]


def _verdict(row, headers, title_due):
    """The cell of a row that calls its item expired or due, else None; a row that calls
    it valid as well says nothing. `title_due`: the output's title lists due items and no
    row of it holds a verdict of its own."""
    due, valid = None, False
    for index, value in enumerate(row):
        if value is None:
            continue
        text = fold(value).strip()
        if not text or len(text) > VERDICT_CHARS or _dates(value):
            continue
        header = fold(headers[index]) if index < len(headers) else ""
        if _YES.match(text) and _DUE.search(header) and not _VALID.search(header):
            due = due or str(value)
        elif _DUE.search(text):
            due = due or str(value)
        elif _VALID.search(text):
            valid = True
    if valid:
        return None
    return due or (title_due if title_due else None)


def superseded(found, outputs, horizon):
    """[(title, [(id, verdict, current source, label, date)])]: the rows of the outputs
    that call an item expired or due (a short verdict cell, "yes" under a header asking
    it, or the title of a list of due items whose rows hold no verdict) while the item's
    latest record runs past `horizon` (the request's last date, else today): its last
    date is later than every date of its earlier records and than `horizon`. An output
    naming the item in more rows (a history) is not judged."""
    if not found or horizon is None:
        return []
    live = {token: _effective_last(history) for token, history in found.items()}
    live = {token: last for token, last in live.items()
            if last[1] > horizon and all(last[1] > day for record in found[token]["earlier"]
                                         for day in record["dates"])}
    if not live:
        return []
    keys = set(live)
    out = []
    for output in outputs:
        rows = output.get("rows") or []
        headers = [str(header) for header in output.get("columns") or output.get("keys") or []]
        named = [_named(" | ".join("" if value is None else str(value) for value in row),
                        keys) & keys for row in rows]
        counts = {}
        for tokens in named:
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
        title = str(output.get("name") or "")
        title_due = None
        if _DUE.search(fold(title)) and not any(_verdict(row, headers, None) for row in rows):
            title_due = title
        wrong = []
        for row, tokens in zip(rows, named):
            mine = [token for token in sorted(tokens) if counts[token] == 1]
            if not mine:
                continue
            said = _verdict(row, headers, title_due)
            if not said:
                continue
            # one finding a row: the id of its leftmost cell (the item's own column; a
            # certificate's number beside it has the same records)
            cells = [_named("" if value is None else str(value), keys) for value in row]
            token = min(mine, key=lambda token: next(
                (index for index, found in enumerate(cells) if token in found), len(cells)))
            label, day = live[token]
            wrong.append((token, said, found[token]["current"]["source"], label, day))
        if wrong:
            out.append((title, wrong[:MAX_ITEMS]))
    return out


def rows(found):
    """The task table's rows (COLUMNS) of the items' records, the latest record's first;
    `latest` is 1 on the rows of an item's current record."""
    out = []
    for token in sorted(found)[:MAX_ITEMS]:
        history = found[token]
        for latest, record in [(1, history["current"])] + [(0, record) for record in
                                                           history["earlier"]]:
            for key, day in sorted(record["labels"].items(), key=lambda item: item[1]):
                out.append([token, record["source"].rsplit("/", 1)[-1],
                            record["names"].get(key) or key[0], day.isoformat(), latest])
            if latest and _derived_due(history) is not None:
                day = _derived_due(history)
                out.append([token, record["source"].rsplit("/", 1)[-1],
                            "Next due (derived from the calibration interval)",
                            day.isoformat(), 1])
    return out


def prompt_lines(found, table):
    """The facts for the prompts: each item's latest record and the earlier ones it
    supersedes, and the task table holding their dates (empty without any)."""
    if not found or not table:
        return []
    lines = ["", "ITEM RECORDS (computed by the engine from the documents and the source "
                 "tables; the task table %s holds every dated line of them): these items "
                 "have more dated records (a device calibrated again, a renewed "
                 "certificate, a register row not updated). Judge each by its latest "
                 "record only (latest = 1): never call it expired or due by an earlier "
                 "one. A source table holding an earlier date of the item is superseded "
                 "for it. %s has a row per dated line (the labels name the dates as each "
                 "record writes them), so never join it row to row; take the latest "
                 "record's validity or next due date (its last date) with a scalar "
                 "subquery over the source table's: COALESCE((SELECT MAX(r.date_value) "
                 "FROM %s r WHERE r.item_id = t.<item id> AND r.latest = 1), t.<date>)." % (
                     table, table, table)]
    for token in sorted(found)[:MAX_ITEMS]:
        history = found[token]
        label, day = _last(history["current"])
        earlier = ", ".join(record["source"].rsplit("/", 1)[-1]
                            for record in history["earlier"])
        lines.append("- %s: latest %s (%s %s); earlier: %s" % (
            token, history["current"]["source"].rsplit("/", 1)[-1], label, day.isoformat(),
            earlier))
    return lines
