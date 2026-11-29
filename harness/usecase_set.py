"""The agent use case test set as the evaluation reads it (docs/usecase, local only).

Two sets share one layout:

    <base>/00_TESZTKESZLET_INDEX.xlsx                  v1: UC01-UC47
    <base>/ViVeSec_tesztkeszlet_47_use_case/UCnn_*/forras/ + elvart_eredmeny/
    <base>/00_TESZTKESZLET_v2_INDEX.xlsx               v2: UC01-UC10, larger and dirtier
    <base>/ViVeSec_tesztkeszlet_v2_UC01-10/UCnn_*/...

The index workbook's first sheet lists the use cases (the id in the first
column, the name in the second, the test prompt in the last), its second sheet
the key checks (id, number, expected finding). Only the v2 set has the expected
tables (`UCnn_elvart_eredmeny_tablak.xlsx`); a v1 case is scored on its key
checks alone.

The set is confidential and never part of the repository: nothing read here
may be copied into a tracked file.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from usecase_score import EtalonSheet

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BASE = os.path.normpath(os.path.join(HERE, "..", "docs", "usecase"))
SETS = {
    "v1": ("00_TESZTKESZLET_INDEX.xlsx", "ViVeSec_tesztkeszlet_47_use_case"),
    "v2": ("00_TESZTKESZLET_v2_INDEX.xlsx", "ViVeSec_tesztkeszlet_v2_UC01-10"),
}
_UC_RE = re.compile(r"UC\d{2}")


@dataclass
class UseCase:
    set_id: str
    uc: str
    name: str
    prompt: str
    sources: list = field(default_factory=list)
    tables_path: str | None = None
    checks: list = field(default_factory=list)
    folder: str | None = None
    # A variant of the case (usecase_variant.py): its name, and the renames the
    # etalon's text cells follow (a source file the etalon names).
    variant: str | None = None
    renames: dict = field(default_factory=dict)

    @property
    def case_id(self) -> str:
        base = "%s-%s" % (self.set_id, self.uc)
        return "%s-%s" % (base, self.variant) if self.variant else base


HOLDOUT_FILE = os.path.join(HERE, "usecase_holdout.json")


def holdout(path: str = HOLDOUT_FILE) -> set:
    """The held-out cases ("v1-UC13", ...): measured on their own, never tuned on."""
    import json
    with open(path, encoding="utf-8") as handle:
        return set(json.load(handle)["cases"])


def _workbook(path: str):
    import openpyxl  # a dev tool: the box never runs this
    return openpyxl.load_workbook(path, read_only=True, data_only=True)


def _rows(sheet) -> list:
    return [list(row) for row in sheet.iter_rows(values_only=True)
            if any(cell is not None for cell in row)]


def _folders(root: str) -> dict:
    found = {}
    for name in sorted(os.listdir(root)):
        match = _UC_RE.match(name)
        if match and os.path.isdir(os.path.join(root, name)):
            found.setdefault(match.group(), os.path.join(root, name))
    return found


def load_set(set_id: str, base: str = DEFAULT_BASE) -> list[UseCase]:
    if set_id not in SETS:
        raise ValueError("unknown set %r (known: %s)" % (set_id, ", ".join(sorted(SETS))))
    index_name, root_name = SETS[set_id]
    root = os.path.join(base, root_name)
    book = _workbook(os.path.join(base, index_name))
    try:
        listing, findings = (_rows(sheet) for sheet in book.worksheets[:2])
    finally:
        book.close()
    checks = {}
    for row in findings[1:]:
        if row[0] and len(row) > 2 and row[2]:
            checks.setdefault(str(row[0]).strip(), []).append(str(row[2]).strip())
    folders = _folders(root)
    cases = []
    for row in listing[1:]:
        uc = str(row[0] or "").strip()
        if not _UC_RE.fullmatch(uc):
            continue
        case = UseCase(set_id, uc, str(row[1] or "").strip(), str(row[-1] or "").strip(),
                       checks=checks.get(uc, []))
        folder = folders.get(uc)
        if folder:
            case.folder = folder
            source = os.path.join(folder, "forras")
            if os.path.isdir(source):
                case.sources = [os.path.join(source, name) for name in sorted(os.listdir(source))
                                if os.path.isfile(os.path.join(source, name))]
            tables = os.path.join(folder, "elvart_eredmeny", "%s_elvart_eredmeny_tablak.xlsx" % uc)
            case.tables_path = tables if os.path.isfile(tables) else None
        cases.append(case)
    return cases


def replace_names(text: str, renames: dict) -> str:
    """`text` with every old name replaced by its new one in one pass, the
    longest first (a new name is never renamed again)."""
    if not renames or not isinstance(text, str):
        return text
    pattern = re.compile("|".join(re.escape(old) for old in sorted(renames, key=len,
                                                                   reverse=True) if old))
    return pattern.sub(lambda match: renames[match.group()], text)


def _renamed(value, renames: dict):
    return replace_names(value, renames)


def etalon_sheets(path: str | None, renames: dict | None = None) -> list[EtalonSheet]:
    """The expected tables; `renames` rewrites the names of renamed source files
    in their text cells (the figures never change)."""
    if not path:
        return []
    book = _workbook(path)
    try:
        sheets = []
        for sheet in book.worksheets:
            rows = [[_renamed(cell, renames) for cell in row] for row in _rows(sheet)]
            if len(rows) > 1:
                width = len(rows[0])
                sheets.append(EtalonSheet(sheet.title, rows[0], [row[:width] for row in rows[1:]]))
        return sheets
    finally:
        book.close()
