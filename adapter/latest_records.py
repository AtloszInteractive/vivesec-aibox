"""The latest dated record of an item decides (AJ8), without a model.

The 20th test (.64) asked which devices are due for calibration, over ten calibration
certificates and a device list. A device calibrated again had two certificates, and the
result took its dates from the earlier one: the device was listed as due, though its latest
certificate runs for another half year. The result was "done".

A record is one document or one row of a source table that names an item (its id: MM-103,
TAN-0630, a key value of a source table) and dated lines ("Kalibrálás dátuma: 2025. 01. 15.",
a column "Next due"). A document naming more items of one kind (a list of devices) is
no record of any of them. When an item has more records, the one later than all the others
is its current record: later on every dated label the two share ("Date of calibration",
"Next calibration due"), or, with no label in common, wholly after the other.

    histories(store, texts, skip)   {id: {"current": record, "earlier": [record]}}: the
                                    items with a current record and earlier ones
    stale(found, outputs)           [(title, [(id, stale date, its source, current date,
                                    its source)])]: the outputs with one row per item whose
                                    row of an item gives a date of an earlier record, not the
                                    current record's date of the same label

An output that lists an item in more rows (a history, every certificate) is not checked.

Stdlib only.
"""
import re
import unicodedata

import date_check
import item_checks

MAX_ITEMS = 40          # items named in a finding
KEY_CHARS = 24          # a longer cell is no key value of a source table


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


def _family(token):
    return re.sub(r"[\d\W_]+", "", token).upper()


def _key_values(store, skip):
    """The key values of the source tables: a column whose every value is distinct, short,
    holds a digit and a letter (a device id of a device list)."""
    found = set()
    for _, _, rows in item_checks._source_tables(store, skip):
        for index in range(max((len(row) for row in rows), default=0)):
            values = [str(row[index]).strip() for row in rows
                      if index < len(row) and row[index] not in (None, "")]
            if len(values) < 2 or len(values) != len(rows) or len(set(values)) != len(values):
                continue
            if all(len(value) <= KEY_CHARS and re.search(r"\d", value) and
                   re.search(r"[^\W\d_]", value) and not _dates(value) for value in values):
                found.update(values)
    return found


def _named(text, keys):
    """The ids `text` names: item ids (MM-103, ISO 9001 left out: a standard is no item
    of its own) and the key values of the source tables. 54/4: an id going on after a
    slash ("DPA-2026/03", an agreement's number) is one id, not the item "DPA-2026"."""
    text = _plain(text)
    found = set()
    for match in item_checks._ITEM.finditer(text):
        token = match.group(0)
        if re.match(r"(ISO|IEC|EN|MSZ|DIN)\b", token):
            continue
        tail = re.match(r"/\d+(?![\w-])", text[match.end():])
        found.add(item_checks._norm(token + (tail.group(0) if tail else "")))
    for key in keys:
        if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(_plain(key)), text):
            found.add(key)
    return found


def _subjects(named):
    """The ids a record is about: the ones no other id of their kind stands beside."""
    families = {}
    for token in named:
        families.setdefault(_family(token), []).append(token)
    return {tokens[0] for tokens in families.values() if len(tokens) == 1}


def _record(source, dated):
    """{source, labels: {(label, n): date}, dates} of the dated lines [(label, [dates])]."""
    labels = {}
    for label, days in dated:
        for n, day in enumerate(days):
            labels.setdefault((label, n), day)
    return {"source": source, "labels": labels, "dates": set(labels.values())}


def _records(store, texts, skip):
    keys = _key_values(store, skip)
    records = {}
    for path, text in texts or ():
        subjects = _subjects(_named(text, keys))
        if not subjects:
            continue
        dated = []
        for line in str(text or "").splitlines():
            spans = [(start, day) for start, _, day in date_check._date_spans(_plain(line))
                     if day]
            if spans:
                dated.append((_label(_plain(line)[:spans[0][0]]), [day for _, day in spans]))
        if dated:
            record = _record(path, dated)
            for token in subjects:
                records.setdefault(token, []).append(record)
    for name, headers, rows in item_checks._source_tables(store, skip):
        for number, row in enumerate(rows, 1):
            cells = ["" if value is None else str(value) for value in row]
            subjects = _subjects(_named(" | ".join(cells), keys))
            dated = [(_label(header), _dates(cell)) for header, cell in zip(headers, cells)]
            dated = [(label, days) for label, days in dated if days]
            if subjects and dated:
                record = _record("%s, row %d" % (name, number), dated)
                for token in subjects:
                    records.setdefault(token, []).append(record)
    return records


def _later(new, old):
    """Whether `new` is a later record of the item than `old`."""
    shared = set(new["labels"]) & set(old["labels"])
    if shared:
        pairs = [(new["labels"][label], old["labels"][label]) for label in shared]
        return all(a >= b for a, b in pairs) and any(a > b for a, b in pairs)
    return min(new["dates"]) > max(old["dates"])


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
                   if all(record is other or _later(record, other) for other in unique)]
        if len(current) != 1:
            continue
        found[token] = {"current": current[0],
                        "earlier": [record for record in unique if record is not current[0]]}
    return found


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
