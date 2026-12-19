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
_OWNER = re.compile(r"\b(?:nev|name|holder|munkavallalo|mitarbeiter|employee|navn)\b",
                    re.IGNORECASE)
_DOCUMENT = re.compile(r"\b(?:okmany|document|dokument|certificat|licen[cs]e|kort)\b",
                       re.IGNORECASE)
_UNTIL = re.compile(r"\b(?:ervenyes(?:seg)?|uj ervenyesseg|valid|expiry|expires|gultig|gyldig)\b",
                    re.IGNORECASE)
_STATUS = re.compile(r"\b(?:allapot|status|stand|tilstand)\b", re.IGNORECASE)
_RENEWED = re.compile(r"\b(?:megujitva|megujitas|renewed|renewal|erneuert|verlangert|"
                      r"fornyet)\b", re.IGNORECASE)
_OWNER_LABEL = re.compile(
    r"(?i)(?:^|[\n|])\s*\**(?:n[eé]v|name|holder|munkav[áa]llal[oó]|employee|driver)\**"
    r"\s*(?::|\|)\s*([^|\n]+)")


def fold(text):
    flat = unicodedata.normalize("NFKD", str(text or ""))
    return " ".join("".join(ch for ch in flat if not unicodedata.combining(ch))
                    .casefold().split())


def _file(path):
    return str(path or "").replace("\\", "/").rsplit("/", 1)[-1]


def _clean_cell(value):
    return re.sub(r"^\*\*|\*\*$", "", str(value or "").strip()).strip()


def _table_cells(line):
    if not line.strip().startswith("|"):
        return []
    return [_clean_cell(cell) for cell in line.strip().strip("|").split("|")]


def _blocks(lines):
    out, current = [], []
    for line in lines:
        if line.strip():
            current.append(line.strip())
        elif current:
            out.append(" ".join(current))
            current = []
    if current:
        out.append(" ".join(current))
    return out


def _record(path, text, cells, day, label, values=None):
    lines = [str(line).strip() for line in text.splitlines() if str(line).strip()]
    out = {"cells": [fold(cell) for cell in cells if str(cell).strip()],
           "context": fold(" ".join(lines)), "lines": {fold(line) for line in lines
                                                      if len(fold(line)) >= 6},
           "label": label or "-", "day": day, "path": path}
    out["values"] = dict(values or {})
    return out


def _markdown_records(path, text):
    """Dated records of a DOCX/PPTX-style Markdown table, including the owner table."""
    out, owner = [], None
    lines = text.splitlines()
    for index, line in enumerate(lines):
        cells = _table_cells(line)
        if len(cells) == 2 and _OWNER.search(fold(cells[0])):
            owner = cells[1]
            continue
        dated = [i for i, cell in enumerate(cells) if item_checks._VALID.search(fold(cell))]
        if not dated or index + 1 >= len(lines):
            continue
        for next_line in lines[index + 1:]:
            row = _table_cells(next_line)
            if not row:
                if next_line.strip():
                    break
                continue
            if row and all(cell and set(cell) <= {"-", ":"} for cell in row):
                continue
            if len(row) < len(cells) or all(not cell or set(cell) <= {"-"} for cell in row):
                continue
            for column in dated:
                day = window_checks._day(row[column]) if column < len(row) else None
                if day is None:
                    continue
                values = [cell for cell in row if cell]
                label = next((cell for cell in values if not re.search(r"\d", cell)), "-")
                context = values + ([owner] if owner else [])
                record = _record(path, text, values, day, label)
                record["context"] = fold(" ".join(lines[:index] + context))
                record["values"] = {
                    "document": row[0] if row else "",
                    "number": row[1] if len(row) > 1 else "",
                    "issued": row[2] if len(row) > 2 else "",
                    "expiry": row[3] if len(row) > 3 else "",
                    "holder": owner or "",
                    "employee_id": _employee_id(lines),
                }
                out.append(record)
    return out


def _column_records(path, text):
    """Records from a PDF table extracted by columns (all names, then kinds, then dates)."""
    lines = text.splitlines()
    heads = []
    for index, line in enumerate(lines):
        folded = fold(line)
        role = None
        if _OWNER.search(folded):
            role = "owner"
        elif _DOCUMENT.search(folded):
            role = "document"
        elif _UNTIL.search(folded):
            role = "until"
        elif _STATUS.search(folded):
            role = "status"
        if role:
            heads.append((index, role))
    owners = documents = dates = statuses = []
    for index, role in heads:
        next_index = next((at for at, _ in heads if at > index), len(lines))
        values = _blocks(lines[index + 1:next_index])
        if role == "owner":
            owners = values
        elif role == "document":
            documents = values
        elif role == "until":
            dates = values
        elif role == "status":
            statuses = values
    out = []
    for index, (owner, document, date) in enumerate(zip(owners, documents, dates)):
        day = window_checks._day(date)
        status = fold(statuses[index]) if index < len(statuses) else ""
        if day is None or (statuses and not _RENEWED.search(status)):
            continue
        values = [owner, document, date]
        out.append(_record(path, text, values, day, document, {
            "holder": owner, "document": document, "expiry": date,
        }))
    return out


def _holder(context_lines):
    lines = [_clean_cell(line) for line in context_lines]
    match = _OWNER_LABEL.search("\n".join(lines))
    if match:
        return match.group(1).strip()
    for index, line in enumerate(lines[:-1]):
        if _OWNER.fullmatch(fold(line)):
            value = lines[index + 1].strip()
            if value and not re.search(r"\d", value):
                return value
    return ""


def _employee_id(context_lines):
    pattern = re.compile(
        r"(?i)(?:t[oö]rzssz[aá]m|employee\s*id|staff\s*id|personnel)\s*[:|]\s*([^|\n]+)")
    match = pattern.search("\n".join(str(line) for line in context_lines))
    return match.group(1).strip() if match else ""


def _text_records(texts):
    out = []
    for path, text in texts or ():
        if not isinstance(text, str) or not text.strip():
            continue
        out.extend(_markdown_records(path, text))
        out.extend(_column_records(path, text))
    return out


def _source_holders(store):
    """{source path: {holder, employee_id}} from a file's personal-details tables."""
    out = {}
    for entry in store.catalog():
        if entry.get("kind") != "source":
            continue
        source = entry.get("source") or {}
        path = source.get("path") or source.get("file") or entry["name"]
        facts = out.setdefault(path, {})
        for row in store.table(entry["name"])["rows"]:
            values = [str(value).strip() for value in row if value not in (None, "")]
            for index, value in enumerate(values[:-1]):
                if _OWNER.search(fold(value)) and not re.search(
                        r"id|code|szam|number|nummer", fold(value)):
                    candidate = values[index + 1].strip()
                    if candidate and not re.search(r"\d", candidate):
                        facts["holder"] = candidate
                if re.search(r"torzsszam|employee\s*id|staff\s*id|personnel", fold(value)):
                    candidate = values[index + 1].strip()
                    if candidate:
                        facts["employee_id"] = candidate
            if len(facts) >= 2:
                break
    return out


def _records(store, texts, skip):
    """[{cells, context, day, path}] of the dated rows of the source tables: each row's
    folded text cells, its document's text around the table, and the date of its
    validity column."""
    by_path = {path: text for path, text in texts or ()}
    holders = _source_holders(store)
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
                    source_facts = holders.get(path) or {}
                    values = {"holder": source_facts.get("holder") or _holder(context_lines),
                              "document": label}
                    employee_id = source_facts.get("employee_id") or _employee_id(context_lines)
                    if employee_id:
                        values["employee_id"] = employee_id
                    nonempty = [value for value in row if value not in (None, "")]
                    if len(nonempty) >= 4:
                        values.update(document=nonempty[0], number=nonempty[1],
                                      issued=nonempty[2], expiry=nonempty[-1])
                    for column, header in enumerate(headers):
                        if column >= len(row):
                            continue
                        folded = fold(header)
                        if item_checks._VALID.search(folded):
                            values["expiry"] = row[column]
                        elif re.search(r"kiallit|issued", folded):
                            values["issued"] = row[column]
                        elif re.search(r"szam|number|group|csoport|id|code", folded):
                            values["number"] = row[column]
                    out.append({"cells": cells, "context": context, "lines": lines,
                                "label": label, "day": day, "path": path,
                                "values": values})
    for record in _text_records(texts):
        if record["path"] in skip:
            continue
        old = next((old for old in out if record["path"] == old["path"]
                    and record["day"] == old["day"]
                    and record["cells"] == old["cells"]), None)
        if old is None:
            out.append(record)
        elif record.get("values"):
            old["values"] = dict(record["values"])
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
               and re.search(r"[a-z]", cell) and re.fullmatch(r"[a-z0-9_-]+", cell)
               and window_checks._day(cell) is None}
        rare = {line for line in contexts[record["path"]] if count[line] <= RARE_DOCUMENTS}
        holder = fold((record.get("values") or {}).get("holder"))
        if any(other["day"] > record["day"] and other is not record
               and ((kind and kind <= set(other["cells"]) and other["path"] != record["path"]
                     and ((holder and fold((other.get("values") or {}).get("holder"))
                           and holder == fold((other.get("values") or {}).get("holder")))
                          or (not holder and not
                              fold((other.get("values") or {}).get("holder"))
                              and rare & contexts[other["path"]])))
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


def window_records(store, texts, window, skip=()):
    """Current source records whose validity ends within the requested window."""
    if not window:
        return []
    records = _records(store, texts, set(skip or ()))
    replaced = _superseded(records)
    return sorted(
        (record for index, record in enumerate(records)
         if window[0] <= record["day"] <= window[1] and index not in replaced),
        key=lambda record: (record["day"], record.get("path") or ""))


def missing_records(store, texts, outputs, window, skip=()):
    """[(title, [source record])]: the in-window records the result leaves out.

    Unlike `missed`, this keeps the parsed holder/document/date fields so the engine can
    repair an empty or incomplete list without asking the model to rediscover them.
    """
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
        left = {day: [record for record in wanted if record["day"] == day]
                for day in {record["day"] for record in wanted}}
        for day in days:
            if left.get(day):
                left[day].pop()
        gone = [record for records_ in left.values() for record in records_]
        if gone:
            out.append((output["name"], sorted(
                gone, key=lambda record: (record["day"], record["path"]))))
    empty = [output for output in outputs if not output.get("rows")]
    if not tied and wanted and empty:
        out.append((empty[0]["name"], sorted(
            wanted, key=lambda record: (record["day"], record["path"]))))
    return out


def records_shown(records):
    """Complete holder/document/number/date records for a model correction hint."""
    out = []
    for record in records[:MAX_ITEMS]:
        values = record.get("values") or {}
        parts = [
            ("holder", values.get("holder")),
            ("employee_id", values.get("employee_id")),
            ("document", values.get("document") or record.get("label")),
            ("number", values.get("number")),
            ("issued", values.get("issued")),
            ("expiry", record["day"].isoformat()),
            ("file", _file(record.get("path"))),
        ]
        out.append("{%s}" % ", ".join("%s=%s" % (key, value)
                                     for key, value in parts if value not in (None, "")))
    return "; ".join(out) or "-"


def missed_shown(gone):
    return "; ".join("%s, %s: %s" % (name, kind, day.isoformat()) for name, kind, day in gone)
