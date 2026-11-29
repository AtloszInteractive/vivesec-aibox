"""Leak check of the method library and the prompts (office agent development
plan, 5.1): no file name, sheet name, column name, identifier or value of the
use case test sets may appear in them.

    python usecase_eval.py leaks [--sets v1 v2]

The terms are read from every case of the sets: the names of the source files
and their sheets, the header cells, the short text cells (labels), the codes
and dates, the distinctive figures, and the same from the etalon tables and the
key checks. They are looked up, accents and case aside and on word bounds, in

    adapter/methods/*.json                every text of every method
    adapter/office_agent.py, office_extract.py, office_methods.py, office_recipes.py,
    task_report.py                        their string constants (the prompts); the
                                          report's fixed texts in four languages,
                                          which no model sees, are left out

A generic word that also names a column ("Dátum") is a hit too; such a word
is let through only by usecase_leaks_allow.json, each with its reason. The
report names the confidential terms: print it, never write it to a tracked
file.
"""
from __future__ import annotations

import ast
import glob
import json
import os
import re
import unicodedata

import usecase_score
import usecase_set

ROOT = os.path.dirname(usecase_set.HERE)
ADAPTER = os.path.join(ROOT, "adapter")
PROMPT_MODULES = ("office_agent.py", "office_extract.py", "office_methods.py", "office_recipes.py",
                  "task_report.py", "office_suggest.py")
# Constants written by the code into the output, never shown to a model.
OUTPUT_TEXTS = {"task_report.py": ("TEXT", "PARAM_SOURCES")}
ALLOW_FILE = os.path.join(usecase_set.HERE, "usecase_leaks_allow.json")
MIN_TERM = 4
MIN_FIGURE = 1000
YEARS = (1900, 2100)
EXTRACT_ROWS = 2000


def fold(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _figure(number) -> float | None:
    """A figure distinctive enough to count: 1000 or more and not a year, or one
    with three or more significant digits behind a decimal mark."""
    value = abs(number.values[0])
    if number.decimals:
        digits = ("%.*f" % (number.decimals, value)).replace(".", "").lstrip("0")
        return number.values[0] if len(digits) >= 3 else None
    if value >= MIN_FIGURE and not (YEARS[0] <= value <= YEARS[1]):
        return number.values[0]
    return None


class Terms:
    def __init__(self):
        self.words = {}       # folded term -> {kind, cases}
        self.figures = {}     # value -> {cases}

    def word(self, kind: str, text, case: str) -> None:
        term = fold(text)
        if len(term) < MIN_TERM or not any(ch.isalpha() for ch in term):
            return
        entry = self.words.setdefault(term, {"kinds": set(), "cases": set()})
        entry["kinds"].add(kind)
        entry["cases"].add(case)

    def text(self, text, case: str) -> None:
        for name in usecase_score.identifiers(text):
            self.word("id", name, case)
        for number in usecase_score.numbers(text):
            value = _figure(number)
            if value is not None:
                self.figures.setdefault(round(value, 6), set()).add(case)

    def cell(self, value, case: str) -> None:
        if value is None:
            return
        if usecase_score.cell_kind(value) == "label" and not isinstance(value, bool):
            self.word("value", value, case)
        self.text(value, case)


def collect(cases, extract) -> Terms:
    """The terms of the cases; `extract(path, content, max_rows)` reads a source
    the way the work pack does."""
    terms = Terms()
    for case in cases:
        cid = case.case_id
        for path in case.sources:
            name = os.path.basename(path)
            terms.word("file", name, cid)
            terms.word("file", os.path.splitext(name)[0], cid)
            with open(path, "rb") as handle:
                content = handle.read()
            try:
                document = extract(path, content, EXTRACT_ROWS)
            except Exception:       # an unreadable source names nothing more
                continue
            terms.text(document.get("text") or "", cid)
            for table in document.get("tables") or []:
                terms.word("sheet", table.get("name"), cid)
                for header in table.get("header") or []:
                    terms.word("column", header, cid)
                for row in table.get("rows") or []:
                    for value in row:
                        terms.cell(value, cid)
        for sheet in usecase_set.etalon_sheets(case.tables_path):
            terms.word("sheet", sheet.name, cid)
            for header in sheet.header:
                terms.word("column", header, cid)
            for row in sheet.rows:
                for value in row:
                    terms.cell(value, cid)
        for check in case.checks:
            terms.text(check, cid)
    return terms


def _strings_of_json(value, where):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings_of_json(item, "%s.%s" % (where, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings_of_json(item, "%s[%d]" % (where, index))


def scanned_texts(adapter: str = ADAPTER) -> list:
    """[(where, text)] of the method files and the prompt modules."""
    texts = []
    for path in sorted(glob.glob(os.path.join(adapter, "methods", "*.json"))):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        texts += list(_strings_of_json(data, "methods/" + os.path.basename(path)))
    for name in PROMPT_MODULES:
        with open(os.path.join(adapter, name), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        skipped = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id in OUTPUT_TEXTS.get(name, ())
                    for target in node.targets):
                skipped.update(id(inner) for inner in ast.walk(node.value))
        texts += [("%s:%d" % (name, node.lineno), node.value) for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and isinstance(node.value, str)
                  and id(node) not in skipped]
    return texts


def load_allow(path: str = ALLOW_FILE) -> dict:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        return {fold(item["term"]): item.get("why", "") for item in json.load(handle)}


def find(terms: Terms, texts, allow=None) -> list:
    """[{where, term, kinds, cases}] every term found in a text, the allowed aside."""
    allow = allow or {}
    hits = []
    patterns = [(term, re.compile(r"(?<![0-9a-z])%s(?![0-9a-z])" % re.escape(term)))
                for term in terms.words if term not in allow]
    for where, text in texts:
        folded = fold(text)
        for term, pattern in patterns:
            if pattern.search(folded):
                entry = terms.words[term]
                hits.append({"where": where, "term": term, "kinds": sorted(entry["kinds"]),
                             "cases": sorted(entry["cases"])})
        for number in usecase_score.numbers(text):
            value = _figure(number)
            if value is not None and round(value, 6) in terms.figures:
                hits.append({"where": where, "term": "%g" % value, "kinds": ["figure"],
                             "cases": sorted(terms.figures[round(value, 6)])})
    return hits


def report(hits: list) -> str:
    if not hits:
        return "No leaks: no term of the test sets in the method library or the prompts.\n"
    lines = ["%d leak(s):" % len(hits)]
    for hit in hits:
        cases = hit["cases"]
        lines.append("  %s: %r (%s; %s%s)" % (hit["where"], hit["term"], ", ".join(hit["kinds"]),
                                              ", ".join(cases[:4]),
                                              " +%d" % (len(cases) - 4) if len(cases) > 4 else ""))
    return "\n".join(lines) + "\n"
