"""Variants of a use case (office agent development plan, 5.1): does the agent
still get the numbers once a case departs from the set-up it was tuned on?

    renamed    files, sheets and columns renamed (synonyms or English), the
               columns and the data rows reordered, a column nobody needs added
    reworded   the test prompt said in other words (one case per wording)
    missing    a column the task needs removed: the agent must say so and give
               no figure for it (K1: what does not need it may be computed, the
               result partial)

The figures never change, so the etalon stays: only the names of renamed files
are rewritten in its text cells and in the prompt (a sheet name is often a word
of them too: "PO", "2026-09"). What to rename and how to reword is written by
hand into a spec file, one entry per case:

    {"v2-UC07": {"files":   {"<source file name>": "<new name>", ...},
                 "sheets":  {"<sheet>": "<new sheet>", ...},
                 "columns": {"<header>": "<new header>", ...},
                 "extra_column": "<header of the added column>",
                 "prompts": ["<the prompt reworded>", ...],
                 "missing": {"file": "<source file name>", "column": "<header>"}}}

The spec names the test set's files and columns, so it is as confidential as
the set: keep it next to the set (docs/), never in a tracked file. Workbooks
are rewritten cell by cell with their number formats (no formulas, no merged
cells in the set); other documents are only copied under their new name.
"""
from __future__ import annotations

import csv
import dataclasses
import json
import os
import random
import re
import shutil

import usecase_score
import usecase_set

PROBES = ("renamed", "reworded", "missing")
DEFAULT_EXTRA_COLUMN = "Megjegyzés"
EXTRA_VALUES = ("", "ok", "", "ellenőrizve")
HEADER_SEARCH_ROWS = 10
RENAMED_FOLDER = "feladat"
_TOTAL_RE = re.compile(r"^(össz|total|summe|sum\b|i alt|grand)", re.IGNORECASE)


class VariantError(ValueError):
    pass


def load_spec(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        spec = json.load(handle)
    if not isinstance(spec, dict):
        raise VariantError("%s: not a JSON object" % path)
    return spec


def _entry(spec: dict, case, probe: str) -> dict:
    entry = spec.get(case.case_id)
    if not isinstance(entry, dict):
        raise VariantError("the spec has no entry for %s" % case.case_id)
    names = {os.path.basename(path) for path in case.sources}
    if probe == "renamed":
        unknown = set(entry.get("files") or {}) - names
        if unknown:
            raise VariantError("%s: not a source file: %s" % (case.case_id,
                                                               ", ".join(sorted(unknown))))
    elif probe == "reworded":
        if not [p for p in entry.get("prompts") or [] if isinstance(p, str) and p.strip()]:
            raise VariantError("%s: the spec has no reworded prompts" % case.case_id)
    elif probe == "missing":
        missing = entry.get("missing") or {}
        if missing.get("file") not in names or not missing.get("column"):
            raise VariantError("%s: missing needs a source file and a column" % case.case_id)
    else:
        raise VariantError("unknown probe %r (known: %s)" % (probe, ", ".join(PROBES)))
    return entry


# -- a sheet as rows of (value, number format) ---------------------------------

def _text(cell) -> str:
    return usecase_score.norm(cell[0]) if cell and isinstance(cell[0], str) else ""


def header_row(rows: list):
    """The header: of the first rows, the one with most text cells (at least two)."""
    best, best_count = None, 1
    for index, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        count = sum(1 for cell in row if _text(cell))
        if count > best_count:
            best, best_count = index, count
    return best


def _width(rows: list) -> int:
    return max((len(row) for row in rows), default=0)


def _pad(rows: list, width: int) -> list:
    return [list(row) + [(None, None)] * (width - len(row)) for row in rows]


def rename_cells(rows: list, names: dict) -> int:
    """Every text cell that equals a name (case and spacing aside) gets the new name."""
    wanted = {usecase_score.norm(old): new for old, new in names.items()}
    count = 0
    for row in rows:
        for index, cell in enumerate(row):
            new = wanted.get(_text(cell))
            if new is not None:
                row[index] = (new, cell[1])
                count += 1
    return count


def drop_column(rows: list, name: str) -> bool:
    head = header_row(rows)
    if head is None:
        return False
    wanted = usecase_score.norm(name)
    columns = [i for i, cell in enumerate(rows[head]) if _text(cell) == wanted]
    for row in rows:
        for index in reversed(columns):
            if index < len(row):
                del row[index]
    return bool(columns)


def _block(rows: list, head: int) -> range:
    """The data rows right under the header, up to the first empty row."""
    end = head + 1
    while end < len(rows) and any(cell[0] not in (None, "") for cell in rows[end]):
        end += 1
    return range(head + 1, end)


def reshape(rows: list, rng: random.Random, extra: str | None) -> list:
    """Adds the unneeded column, then reorders the columns and the data rows
    (a total row keeps its place)."""
    head = header_row(rows)
    if head is None:
        return rows
    rows = _pad(rows, _width(rows))
    data = _block(rows, head)
    if extra and _width(rows) >= 2 and len(data) >= 2:
        for index, row in enumerate(rows):
            if index == head:
                row.append((extra, None))
            elif index in data:
                row.append((EXTRA_VALUES[(index - head - 1) % len(EXTRA_VALUES)] or None, None))
            else:
                row.append((None, None))
    width = _width(rows)
    order = list(range(width))
    for _ in range(10):
        rng.shuffle(order)
        if width < 2 or order != sorted(order):
            break
    rows = [[row[i] for i in order] for row in rows]
    movable = [i for i in data if not any(_TOTAL_RE.match(_text(cell)) for cell in rows[i])]
    shuffled = [rows[i] for i in movable]
    rng.shuffle(shuffled)
    for index, row in zip(movable, shuffled):
        rows[index] = row
    return rows


# -- files -----------------------------------------------------------------------

def _read_xlsx(path: str) -> list:
    import openpyxl  # a dev tool: the box never runs this
    book = openpyxl.load_workbook(path)
    try:
        return [(sheet.title, [[(cell.value, cell.number_format) for cell in row]
                               for row in sheet.iter_rows()])
                for sheet in book.worksheets]
    finally:
        book.close()


def _write_xlsx(path: str, sheets: list) -> None:
    import openpyxl
    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, rows in sheets:
        sheet = book.create_sheet(title)
        for r, row in enumerate(rows, 1):
            for c, (value, number_format) in enumerate(row, 1):
                if value is None:
                    continue
                cell = sheet.cell(row=r, column=c, value=value)
                if number_format:
                    cell.number_format = number_format
    book.save(path)


def _read_csv(path: str) -> list:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        text = handle.read()
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [[(value if value != "" else None, None) for value in row]
            for row in csv.reader(text.splitlines(), dialect)]
    return [(dialect.delimiter, rows)]


def _write_csv(path: str, sheets: list) -> None:
    delimiter, rows = sheets[0]
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        for row in rows:
            writer.writerow(["" if value is None else value for value, _ in row])


_TABULAR = {".xlsx": (_read_xlsx, _write_xlsx), ".csv": (_read_csv, _write_csv)}


def rewrite(source: str, target: str, sheets_map=None, columns=None, extra=None, rng=None,
            drop=None) -> dict:
    """Copies one source file, renaming and reshaping a table file; returns what it
    did: {renamed_cells, dropped}."""
    kind = _TABULAR.get(os.path.splitext(source)[1].lower())
    done = {"renamed_cells": 0, "dropped": False}
    if kind is None:
        if drop:
            raise VariantError("%s: a column can be removed from a table file only"
                               % os.path.basename(source))
        shutil.copyfile(source, target)
        return done
    read, write = kind
    sheets = []
    for title, rows in read(source):
        if columns:
            done["renamed_cells"] += rename_cells(rows, columns)
        if drop:
            done["dropped"] = drop_column(rows, drop) or done["dropped"]
        if rng is not None:
            rows = reshape(rows, rng, extra)
        if read is _read_xlsx and sheets_map:
            title = sheets_map.get(title, title)
        sheets.append((title, rows))
    write(target, sheets)
    return done


def _stem(name: str) -> str:
    return os.path.splitext(name)[0]


def _file_renames(files: dict, name: str, renames: dict) -> str:
    new = files.get(name, name)
    if new != name:
        renames[name] = new
        renames[_stem(name)] = _stem(new)
    return new


def source_renames(case, spec: dict) -> dict:
    """The renames of the case's renamed variant: old file name (and stem) -> new."""
    files = _entry(spec, case, "renamed").get("files") or {}
    renames = {}
    for path in case.sources:
        _file_renames(files, os.path.basename(path), renames)
    return renames


def variants(case, spec: dict, probe: str, out: str, seed: int = 0) -> list:
    """The cases of one probe: a renamed or a missing-column copy of the case's
    sources under `out`, or one case per reworded prompt."""
    entry = _entry(spec, case, probe)
    if probe == "reworded":
        return [dataclasses.replace(case, prompt=prompt.strip(), variant="p%d" % number)
                for number, prompt in enumerate(
                    (p for p in entry["prompts"] if isinstance(p, str) and p.strip()), 1)]
    folder_name = RENAMED_FOLDER if probe == "renamed" else os.path.basename(case.folder)
    folder = os.path.join(out, "variants", "%s-%s" % (case.case_id, probe), folder_name)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(os.path.join(folder, "forras"))
    rng = random.Random("%s/%s/%d" % (case.case_id, probe, seed))
    renaming = probe == "renamed"
    files = (entry.get("files") or {}) if renaming else {}
    sheets_map = (entry.get("sheets") or {}) if renaming else {}
    missing = (entry.get("missing") or {}) if probe == "missing" else {}
    renames, sources, renamed_cells, dropped = {}, [], 0, False
    for path in case.sources:
        name = os.path.basename(path)
        new = _file_renames(files, name, renames)
        target = os.path.join(folder, "forras", new)
        if renaming:
            done = rewrite(path, target, sheets_map, entry.get("columns") or {},
                           entry.get("extra_column", DEFAULT_EXTRA_COLUMN), rng)
        else:
            done = rewrite(path, target, drop=missing.get("column") if name == missing.get(
                "file") else None)
        renamed_cells += done["renamed_cells"]
        dropped = dropped or done["dropped"]
        sources.append(target)
    if probe == "missing" and not dropped:
        raise VariantError("%s: no column %r in %s" % (case.case_id, missing["column"],
                                                       missing["file"]))
    if probe == "renamed" and entry.get("columns") and not renamed_cells:
        raise VariantError("%s: none of the columns to rename was found" % case.case_id)
    # sheet names stay out: a sheet named "PO" or "2026-09" is a word of the prompt too
    return [dataclasses.replace(case, folder=folder, sources=sorted(sources),
                                prompt=usecase_set.replace_names(case.prompt, renames),
                                variant=probe, renames=renames)]
