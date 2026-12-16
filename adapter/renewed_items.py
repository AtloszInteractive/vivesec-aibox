"""A renewed item in a result taken from its earlier record (AL8, AK14: test 21/22, O1).

"Kinek jár le valamelyik okmánya a következő 90 napban?" listed Gulyás Ferenc's licence
as expiring on 2027-01-08, from his driver sheet, though a renewal document of the same
licence, with a new number, is valid until 2036. latest_records (AJ8) ties the records of
one item by its id; a renewed document has a new id, so the records are tied here by what
the result row itself says of the item:

- the row's source record: a source table row dated (in a validity column) on the row's
  date that holds one of the row's words in its cells (the document's kind, "Vezetői
  engedély (C+E)");
- the row's words that record holds in its cells (the kind) or its document's text around
  the table (the holder's name, "Név: Gulyás Ferenc"); the model's own words (a status, a
  comment) the record does not hold do not count; at least two words, one in the cells;
- a later record of the same item: another source row, dated later, whose cells hold the
  same words the source record's cells hold, and whose cells or text hold the rest.

    later(store, texts, outputs, skip)   [(title, column, [(label, date, later date, file,
                                         row index)])]

The office agent sends a finding to the reviewer (control_item_renewed): the row is
judged by the latest record. Nothing is claimed of a row whose source record is not
found, or that names the item by one word only. Stdlib only.
"""
import re
import unicodedata

import item_checks
import window_checks

ROW_COLUMN = "_row"
MAX_KEY = 60
MIN_KEY = 3
MIN_KEYS = 2
MAX_ITEMS = 8


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return " ".join("".join(ch for ch in flat if not unicodedata.combining(ch))
                    .casefold().split())


def _file(path):
    return str(path or "").rsplit("/", 1)[-1]


def _records(store, texts, skip):
    """[{cells, context, day, path}] of the dated rows of the source tables: each row's
    folded text cells, its document's text around the table, and the date of its
    validity column."""
    by_path = {path: text for path, text in texts or ()}
    out = []
    for entry in store.catalog():
        if entry.get("kind") != "source" or entry["name"] in skip:
            continue
        source = entry.get("source") or {}
        path = source.get("path") or source.get("file") or entry["name"]
        table = store.table(entry["name"])
        originals = [(column.get("original") or "").strip() or column["name"]
                     for column in entry.get("columns") or []]
        names = table["columns"]
        headers = [originals[i] if i < len(originals) else names[i] for i in range(len(names))]
        dated = [i for i, header in enumerate(headers)
                 if names[i] != ROW_COLUMN and item_checks._VALID.search(item_checks.fold(header))]
        if not dated:
            continue
        context_lines = [str(source.get("title") or "")] + \
            [str(line) for line in source.get("context_before") or []] + \
            [str(line) for line in source.get("context_after") or []] + \
            str(by_path.get(path) or "").splitlines()
        context = fold(" ".join(context_lines))
        lines = {fold(line) for line in context_lines if len(fold(line)) >= 6}
        for row in table["rows"]:
            cells = [fold(value) for i, value in enumerate(row)
                     if names[i] != ROW_COLUMN and isinstance(value, str) and value.strip()]
            label = next((str(value).strip() for i, value in enumerate(row)
                          if names[i] != ROW_COLUMN and isinstance(value, str)
                          and value.strip() and not re.search(r"\d", value)), "-")
            for i in dated:
                day = window_checks._day(row[i]) if i < len(row) else None
                if day is not None:
                    out.append({"cells": cells, "context": context, "lines": lines,
                                "label": label, "day": day, "path": path})
    return out


def _in_cells(key, cells):
    return any(key in cell or (len(cell) >= MIN_KEY and cell in key) for cell in cells)


def _keys(row, index):
    keys, ids = [], []
    for i, value in enumerate(row):
        if i == index or not isinstance(value, str):
            continue
        key = fold(value)
        if MIN_KEY <= len(key) <= MAX_KEY and not re.search(r"\d", key) and key not in keys:
            keys.append(key)
        ids += [token for token in re.findall(r"[a-z0-9][a-z0-9\-]{3,}", key)
                if re.search(r"\d", token) and re.search(r"[a-z]", token)]
    return keys, ids


def _later(row, index, records):
    """(later date, file) of a later record of the item the row names, or None. The row's
    source record is dated on its date and holds one of its words or ids in its cells; the
    item is that record's kind (its cells without a digit: "Vezetői engedély (C+E)", in
    whatever language the row writes it) and the row's words the record's cells or text
    hold (the holder). A later record holds the same kind in its cells and the holder in its
    cells or text."""
    day = window_checks._day(row[index]) if index < len(row) else None
    if day is None:
        return None
    keys, ids = _keys(row, index)
    same_day = {}
    for record in records:
        if record["day"] == day:
            same_day[record["path"]] = same_day.get(record["path"], 0) + 1
    for original in records:
        if original["day"] != day:
            continue
        # tied by a word or an id in its cells, or (a translated kind) by the holder its
        # document names, when the document has no other record of that date
        if not (any(_in_cells(key, original["cells"]) for key in keys)
                or any(token in cell.split() or token == cell
                       for token in ids for cell in original["cells"])
                or (same_day[original["path"]] == 1
                    and any(key in original["context"] for key in keys))):
            continue
        kind = [cell for cell in original["cells"]
                if not re.search(r"\d", cell) and MIN_KEY <= len(cell) <= MAX_KEY]
        holder = [key for key in keys if not _in_cells(key, kind)
                  and (_in_cells(key, original["cells"]) or key in original["context"])]
        if not kind or (not holder and len(kind) < MIN_KEYS):
            continue
        found = [record for record in records
                 if record["day"] > day and record is not original
                 and all(cell in record["cells"] for cell in kind)
                 and all(_in_cells(key, record["cells"]) or key in record["context"]
                         for key in holder)]
        if found:
            latest = max(found, key=lambda record: record["day"])
            return latest["day"], _file(latest["path"])
    return None


def later(store, texts, outputs, skip=()):
    """[(title, date column, [(row label, date, later date, file, row index)])]: result rows
    dated from an earlier record of an item that has a later one."""
    records = _records(store, texts, set(skip or ()))
    if not records:
        return []
    out = []
    for output in outputs:
        rows = output.get("rows") or []
        headers = [str(h) for h in output.get("columns") or []]
        index = window_checks.date_column(headers, rows, output.get("keys"))
        if index is None:
            continue
        found = []
        for number, row in enumerate(rows):
            hit = _later(row, index, records)
            if hit:
                found.append((window_checks._label(row, index),
                              window_checks._day(row[index]), hit[0], hit[1], number))
        if found:
            out.append((output["name"], headers[index], found[:MAX_ITEMS]))
    return out


def shown(found):
    return "; ".join("%s: %s -> %s (%s)" % (label, day.isoformat(), new.isoformat(), name)
                     for label, day, new, name, _ in found)


# -- the items of the window a result leaves out ------------------------------------------

RARE_DOCUMENTS = 2      # a text line this few documents write names their holder
MIN_TIED = 0.5          # the share of a result's dates that must be the sources' records


def _superseded(records):
    """The records a later record of the same item replaces: its cells hold the same kind
    (the cells without a digit) and both documents write a line few documents write (the
    holder: "Név: Gulyás Ferenc")."""
    contexts = {}
    for record in records:
        contexts.setdefault(record["path"], set()).update(record["lines"])
    count = {}
    for lines in contexts.values():
        for line in lines:
            count[line] = count.get(line, 0) + 1
    out = set()
    for index, record in enumerate(records):
        kind = {cell for cell in record["cells"] if not re.search(r"\d", cell)}
        ids = {cell for cell in record["cells"] if re.search(r"\d", cell)
               and re.search(r"[a-z]", cell) and window_checks._day(cell) is None}
        rare = {line for line in contexts[record["path"]] if count[line] <= RARE_DOCUMENTS}
        if any(other["day"] > record["day"] and other is not record
               and ((kind and kind <= set(other["cells"]) and other["path"] != record["path"]
                     and rare & contexts[other["path"]])
                    or (ids and ids & set(other["cells"])))
               for other in records):
            out.add(index)
    return out


def missed(store, texts, outputs, window, skip=()):
    """[(title, [(file, kind, date)])]: the sources' validity dates within the window (from
    its start to its end) that no row of a result listing them carries, the records a later
    one replaces left aside. A result lists them when its date column holds MIN_TIED of
    its dates from the sources' records; nothing is claimed of another one."""
    if not window:
        return []
    start, end = window[0], window[1]
    records = _records(store, texts, set(skip or ()))
    if not records:
        return []
    replaced = _superseded(records)
    wanted = [record for index, record in enumerate(records)
              if start <= record["day"] <= end and index not in replaced]
    known = {record["day"] for record in records}
    out = []
    tied = False
    for output in outputs:
        rows = output.get("rows") or []
        headers = [str(h) for h in output.get("columns") or []]
        index = window_checks.date_column(headers, rows, output.get("keys"))
        if index is None:
            continue
        days = [window_checks._day(row[index]) for row in rows if index < len(row)]
        days = [day for day in days if day is not None]
        if not days or sum(1 for day in days if day in known) < MIN_TIED * len(days):
            continue
        tied = True
        left = {}
        for record in wanted:
            left.setdefault(record["day"], []).append(record)
        for day in days:
            if left.get(day):
                left[day].pop()
        gone = [(_file(record["path"]), record["label"], record["day"])
                for records_ in left.values() for record in records_]
        if gone:
            out.append((output["name"], sorted(gone, key=lambda item: (item[2], item[0]))
                        [:MAX_ITEMS]))
    # an empty output, when no output lists the sources' dates: the list came back empty
    empty = [output for output in outputs if not output.get("rows")]
    if not tied and wanted and empty:
        gone = sorted(((_file(record["path"]), record["label"], record["day"])
                       for record in wanted), key=lambda item: (item[2], item[0]))
        out.append((empty[0]["name"], gone[:MAX_ITEMS]))
    return out


def missed_shown(gone):
    return "; ".join("%s, %s: %s" % (name, kind, day.isoformat()) for name, kind, day in gone)
