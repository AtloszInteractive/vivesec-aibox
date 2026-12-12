"""Scorer of a template-filled result (E32, S0) against its case of the
synthetic set (template_set.py).

    python template_score.py --case template_out/heti_penzugyi --output result.xlsx [--json]

What it measures, the result against the case's sample (minta/):

    structure     DOCX: the block sequence (headings by style, paragraphs, list
                  items, tables by column count) matched, in %;
                  XLSX: the sheets in order, in %;
                  PPTX: master, theme, layouts and pictures of the sample kept,
                  and the slides on the sample's layouts, in %
    formulas      XLSX: the sample's formula cells kept with the same formula (a case
                  with `formulas_vs: etalon`, whose rows move: the etalon's formula
                  cells, with their cached values compared too: `formula_values`)
    input_cells   XLSX: the constant cells the sample's formulas read (the input
                  cells): how many changed, and how many equal the etalon
    leaks         the sample's old variable values (case.json old_values) still
                  in the result -- a period's values must never reach the next
    constants     the sample's fixed texts kept verbatim
    new_values    the new period's values present
    company       the company facts present (R-Kö5)
    placeholders  placeholders left unfilled ([KITÖLTENDŐ], {{...}})
    kpis          XLSX: the case's key figures among the result's values

A result is clean when nothing leaks, the structure is 100%, every formula,
constant, new value and company fact is there. Pure stdlib.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_STYLE_KIND = {"heading1": "h1", "heading2": "h2", "heading3": "h3", "title": "h1",
               "listbullet": "li", "listparagraph": "li", "listnumber": "li"}
_PLACEHOLDER = re.compile(r"\[KITÖLTENDŐ\]|\{\{[^{}]{1,80}\}\}", re.I)
_CONTINUED = re.compile(r"\s*\((\d+)/(\d+)\)\s*$")
_REF = re.compile(r"(?:(?P<sheet>'(?:[^']|'')+'|[A-Za-z_\u00c0-\uffff][\w.\u00c0-\uffff]*)!)?"
                  r"\$?(?P<c1>[A-Z]{1,3})\$?(?P<r1>\d+)(?::\$?(?P<c2>[A-Z]{1,3})\$?(?P<r2>\d+))?"
                  r"(?![\w(])")
_STRING = re.compile(r'"(?:[^"]|"")*"')
MAX_RANGE = 20000


def load_case(case_dir):
    with open(os.path.join(case_dir, "case.json"), encoding="utf-8") as handle:
        return json.load(handle)


def _files(path):
    with zipfile.ZipFile(path) as z:
        return {name: z.read(name) for name in z.namelist()}


def _xml(files, name):
    data = files.get(name)
    return ET.fromstring(data) if data is not None else None


def _rels(files, part):
    folder, base = part.rsplit("/", 1) if "/" in part else ("", part)
    root = _xml(files, (folder + "/" if folder else "") + "_rels/" + base + ".rels")
    out = {}
    if root is None:
        return out
    for rel in root.iter(PKG + "Relationship"):
        target = rel.get("Target") or ""
        if rel.get("TargetMode") != "External":
            target = os.path.normpath(os.path.join(folder, target)).replace("\\", "/") \
                if not target.startswith("/") else target[1:]
        out[rel.get("Id")] = (rel.get("Type", "").rsplit("/", 1)[-1], target)
    return out


def _main(files):
    for rid, (kind, target) in _rels(files, "").items():
        if kind == "officeDocument":
            return target
    raise ValueError("no main part")


def norm(text):
    text = unicodedata.normalize("NFC", str(text)).replace("\u00a0", " ").replace("\u202f", " ")
    return " ".join(text.split()).casefold()


def _found(value, texts):
    needle = norm(value)
    pattern = re.escape(needle)
    if re.fullmatch(r"\d{4,}", needle):
        # a whole number is as good written grouped by thousands: 1939 = 1 939 = 1,939
        pattern = "(?:%s)" % "|".join(
            [pattern] + [re.escape(re.sub(r"(?<=\d)(?=(?:\d{3})+$)", sep, needle))
                         for sep in (" ", ",")])
    pattern = re.compile(r"(?<!\w)" + pattern + r"(?!\w)")
    return any(pattern.search(t) for t in texts)


# -- reading the three formats -----------------------------------------------------------


def _paragraph_text(p):
    out = []
    for element in p.iter():
        if element.tag in (W + "t", A + "t"):
            out.append(element.text or "")
        elif element.tag in (W + "tab",):
            out.append("\t")
    return "".join(out)


def read_docx(files):
    main = _main(files)
    body = _xml(files, main).find(W + "body")
    blocks, texts, items = [], [], []
    for child in body:
        if child.tag == W + "p":
            style = child.find("%spPr/%spStyle" % (W, W))
            sid = (style.get(W + "val") if style is not None else "") or ""
            blocks.append(_STYLE_KIND.get(sid.casefold(), "p"))
            texts.append(_paragraph_text(child))
            items.append((blocks[-1], texts[-1]))
        elif child.tag == W + "tbl":
            first = child.find(W + "tr")
            blocks.append("tbl:%d" % (len(first.findall(W + "tc")) if first is not None else 0))
            cells = [_paragraph_text(p) for p in child.iter(W + "p")]
            texts.extend(cells)
            items.append((blocks[-1], " | ".join(cells)))
    for rid, (kind, target) in _rels(files, main).items():
        if kind in ("header", "footer", "footnotes", "endnotes") and target in files:
            texts.extend(_paragraph_text(p) for p in _xml(files, target).iter(W + "p"))
    return {"blocks": blocks, "texts": texts, "items": items}


def _shared(files, book_part):
    for rid, (kind, target) in _rels(files, book_part).items():
        if kind == "sharedStrings":
            root = _xml(files, target)
            return ["".join(t.text or "" for t in si.iter(S + "t")) for si in root.iter(S + "si")]
    return []


def read_xlsx(files):
    main = _main(files)
    book = _xml(files, main)
    shared = _shared(files, main)
    rels = _rels(files, main)
    sheets, cells = [], {}
    for sheet in book.iter(S + "sheet"):
        name = sheet.get("name")
        sheets.append(name)
        target = rels.get(sheet.get(R_ID), ("", ""))[1]
        root = _xml(files, target)
        table = cells[name] = {}
        if root is None:
            continue
        for c in root.iter(S + "c"):
            f = c.find(S + "f")
            v = c.find(S + "v")
            kind = c.get("t")
            raw = v.text if v is not None else None
            if kind == "s" and raw is not None:
                value = shared[int(raw)]
            elif kind == "inlineStr":
                value = "".join(t.text or "" for t in c.iter(S + "t"))
            elif kind in ("str", "e", "b"):
                value = raw
            else:
                value = float(raw) if raw not in (None, "") else None
            table[c.get("r")] = {"f": (f.text or "") if f is not None else None, "v": value}
    names = {d.get("name"): d.text or "" for d in book.iter(S + "definedName")}
    texts = [str(c["v"]) for table in cells.values() for c in table.values()
             if isinstance(c["v"], str)]
    return {"sheets": sheets, "cells": cells, "names": names, "texts": texts}


def read_pptx(files):
    main = _main(files)
    pres = _xml(files, main)
    rels = _rels(files, main)
    slides = [rels[s.get(R_ID)][1] for s in pres.iter(P + "sldId") if s.get(R_ID) in rels]
    masters = [target for kind, target in rels.values() if kind == "slideMaster"]
    layouts, media, theme = {}, set(), None
    for master in masters:
        for kind, target in _rels(files, master).values():
            if kind == "slideLayout" and target in files:
                csld = _xml(files, target).find(P + "cSld")
                layouts[target] = csld.get("name") if csld is not None else target
            elif kind == "image" and target in files:
                media.add(hashlib.sha256(files[target]).hexdigest())
            elif kind == "theme" and target in files:
                theme = _xml(files, target).get("name")
    slide_layouts, texts, titles = [], [], []
    for slide in slides:
        layout = next((t for k, t in _rels(files, slide).values() if k == "slideLayout"), None)
        slide_layouts.append(layouts.get(layout))
        root = _xml(files, slide)
        paragraphs = [_paragraph_text(p) for p in root.iter(A + "p")]
        texts.extend(paragraphs)
        titles.append(_slide_title(root) or (paragraphs[0] if paragraphs else ""))
    return {"slides": slides, "layouts": sorted(set(layouts.values())), "media": media,
            "theme": theme, "slide_layouts": slide_layouts, "texts": texts, "titles": titles}


def _slide_title(root):
    for shape in root.iter(P + "sp"):
        ph = shape.find("%snvSpPr/%snvPr/%sph" % (P, P, P))
        if ph is not None and ph.get("type") in ("title", "ctrTitle"):
            return " ".join(_paragraph_text(p) for p in shape.iter(A + "p")).strip()
    return ""


READERS = {"docx": read_docx, "xlsx": read_xlsx, "pptx": read_pptx}


# -- spreadsheet references --------------------------------------------------------------


def _col(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def _letters(n):
    out = ""
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def references(formula, sheet):
    """The (sheet, cell) pairs a formula reads, ranges expanded."""
    text = _STRING.sub('""', formula or "")
    out = set()
    for m in _REF.finditer(text):
        target = m.group("sheet") or sheet
        if target.startswith("'"):
            target = target[1:-1].replace("''", "'")
        c1, r1 = _col(m.group("c1")), int(m.group("r1"))
        c2, r2 = (_col(m.group("c2")), int(m.group("r2"))) if m.group("c2") else (c1, r1)
        if (abs(c2 - c1) + 1) * (abs(r2 - r1) + 1) > MAX_RANGE:
            continue
        for c in range(min(c1, c2), max(c1, c2) + 1):
            for r in range(min(r1, r2), max(r1, r2) + 1):
                out.add((target, "%s%d" % (_letters(c), r)))
    return out


def input_cells(book):
    """The constant cells the workbook's formulas and names read."""
    refs = set()
    for sheet, table in book["cells"].items():
        for cell in table.values():
            if cell["f"]:
                refs |= references(cell["f"], sheet)
    for formula in book["names"].values():
        refs |= references(formula, None)
    return sorted((s, r) for s, r in refs if s in book["cells"] and r in book["cells"][s]
                  and book["cells"][s][r]["f"] is None and book["cells"][s][r]["v"] is not None)


def _same(a, b):
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1e-6 * max(1.0, abs(a))
    return a == b


# -- scoring -----------------------------------------------------------------------------


def _structure(fmt, sample, output):
    if fmt == "docx":
        # A list repeats its item for each entry: a run of items is one block.
        a, b = ([k for i, k in enumerate(blocks) if k != "li" or i == 0 or blocks[i - 1] != "li"]
                for blocks in (sample["blocks"], output["blocks"]))
        ratio = difflib.SequenceMatcher(None, a, b,
                                        autojunk=False).ratio()
    elif fmt == "xlsx":
        a, b = sample["sheets"], output["sheets"]
        ratio = sum(1 for x, y in zip(a, b) if x == y) / max(len(a), len(b), 1)
    else:
        kept_layouts = (len(set(sample["layouts"]) & set(output["layouts"]))
                        / max(len(sample["layouts"]), 1))
        kept_media = len(sample["media"] & output["media"]) / max(len(sample["media"]), 1)
        on_layouts = (sum(1 for name in output["slide_layouts"] if name in sample["layouts"])
                      / max(len(output["slide_layouts"]), 1))
        ratio = (kept_layouts + kept_media + on_layouts
                 + (1.0 if sample["theme"] == output["theme"] else 0.0)) / 4
    return round(ratio * 100, 1)


def _leaks(old_values, output, fmt):
    texts = [norm(t) for t in output["texts"]]
    numbers = []
    if fmt == "xlsx":
        numbers = [c["v"] for table in output["cells"].values() for c in table.values()
                   if isinstance(c["v"], float)]
    leaked = []
    for value in old_values:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if any(_same(float(value), n) for n in numbers) or _found(str(value), texts):
                leaked.append(value)
        elif _found(value, texts):
            leaked.append(value)
    return leaked


def _present(values, output):
    texts = [norm(t) for t in output["texts"]]
    numbers = [c["v"] for table in output.get("cells", {}).values() for c in table.values()
               if isinstance(c["v"], float)]
    missing = []
    for value in values:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not any(_same(float(value), n) for n in numbers) and not _found(str(value), texts):
                missing.append(value)
        elif not _found(value, texts):
            missing.append(value)
    return {"found": len(values) - len(missing), "total": len(values), "missing": missing}


def score(case_dir, output_path, etalon_path=None):
    """The scores of one result file of a case (dict)."""
    case = load_case(case_dir)
    fmt = case["format"]
    read = READERS[fmt]
    sample = read(_files(os.path.join(case_dir, *case["sample"].split("/")))) \
        if case.get("sample") else None
    output = read(_files(output_path))
    # no sample (the box's own deck): no structure to keep
    result = {"case": case["id"], "format": fmt,
              "structure": _structure(fmt, sample, output) if sample else 100.0,
              "leaks": _leaks(case.get("old_values") or [], output, fmt),
              "constants": _present(case.get("constants") or [], output),
              "new_values": _present(case.get("new_values") or [], output),
              "company": _present(case.get("company") or [], output),
              "placeholders": sum(len(_PLACEHOLDER.findall(t)) for t in output["texts"])}
    if fmt == "docx":
        result["blocks"] = {"sample": len(sample["blocks"]), "output": len(output["blocks"])}
    elif fmt == "pptx":
        result["slides"] = len(output["slides"])
        wanted = case.get("slide_titles")
        if wanted:
            # the outline's titles must come in order; slides between them are extras. A
            # table that goes on over more slides keeps its title with "(2/3)": those
            # continuation slides are counted apart (`continued`), not as extras
            titles, continued = [], 0
            for title in output["titles"]:
                found = _CONTINUED.search(title)
                if found and int(found.group(1)) > 1:
                    continued += 1
                else:
                    titles.append(norm(_CONTINUED.sub("", title)))
            at, hits = 0, 0
            for want in wanted:
                for index in range(at, len(titles)):
                    if titles[index] == norm(want):
                        hits, at = hits + 1, index + 1
                        break
            result["slide_titles"] = {"in_order": hits, "total": len(wanted),
                                      "extra": max(0, len(titles) - hits),
                                      "continued": continued,
                                      "exact": hits == len(wanted) and len(titles) == hits,
                                      "got": output["titles"]}
    else:
        against = case.get("formulas_vs") == "etalon"
        etalon_path = etalon_path or os.path.join(case_dir, *case["etalon"].split("/"))
        etalon = read(_files(etalon_path)) if os.path.exists(etalon_path) else None
        base = etalon if against and etalon else sample
        formulas = {(s, r): " ".join(c["f"].split()) for s, t in base["cells"].items()
                    for r, c in t.items() if c["f"] is not None}
        kept = sum(1 for (s, r), f in formulas.items()
                   if (output["cells"].get(s, {}).get(r) or {}).get("f") is not None
                   and " ".join(output["cells"][s][r]["f"].split()) == f)
        result["formulas"] = {"kept": kept, "total": len(formulas),
                              "percent": round(100.0 * kept / len(formulas), 1) if formulas
                              else 100.0}
        if against and etalon:
            # the cached values of the formula cells: the stored result is the right one
            same = sum(1 for (s, r) in formulas if _same(
                (etalon["cells"][s][r])["v"], (output["cells"].get(s, {}).get(r) or {}).get("v")))
            result["formula_values"] = {"same": same, "total": len(formulas)}
        inputs = input_cells(base)
        changed = sum(1 for s, r in inputs if not _same(
            (sample["cells"].get(s, {}).get(r) or {}).get("v"),
            (output["cells"].get(s, {}).get(r) or {}).get("v")))
        cells = {"total": len(inputs), "changed": changed}
        if etalon:
            cells["as_etalon"] = sum(1 for s, r in inputs if _same(
                (etalon["cells"].get(s, {}).get(r) or {}).get("v"),
                (output["cells"].get(s, {}).get(r) or {}).get("v")))
        result["input_cells"] = cells
        kpis = [v for v in (case.get("kpis") or {}).values() if isinstance(v, (int, float))]
        result["kpis"] = _present(kpis, output)
    return result


def clean(result):
    """Nothing leaks, the whole structure, every formula, constant, new value
    and company fact."""
    return (not result["leaks"] and result["structure"] == 100.0
            and result.get("formulas", {"percent": 100.0})["percent"] == 100.0
            and all(result[k]["found"] == result[k]["total"]
                    for k in ("constants", "new_values", "company")))


def summary_line(result):
    parts = ["structure %.1f%%" % result["structure"], "leaks %d" % len(result["leaks"])]
    if "formulas" in result:
        parts.append("formulas %d/%d" % (result["formulas"]["kept"], result["formulas"]["total"]))
        if "formula_values" in result:
            parts.append("formula values %d/%d as etalon" % (result["formula_values"]["same"],
                                                              result["formula_values"]["total"]))
        cells = result["input_cells"]
        parts.append("input cells %d/%d changed" % (cells["changed"], cells["total"]))
        if "as_etalon" in cells:
            parts.append("%d/%d as etalon" % (cells["as_etalon"], cells["total"]))
    if "slide_titles" in result:
        parts.append("slide titles %d/%d in order, %d extra slides, %d continuation slides" % (
            result["slide_titles"]["in_order"], result["slide_titles"]["total"],
            result["slide_titles"]["extra"], result["slide_titles"].get("continued", 0)))
    for key in ("constants", "new_values", "company"):
        if result[key]["total"]:
            parts.append("%s %d/%d" % (key, result[key]["found"], result[key]["total"]))
    if result["placeholders"]:
        parts.append("placeholders %d" % result["placeholders"])
    return ", ".join(parts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--case", required=True, help="a case folder of the set")
    parser.add_argument("--output", required=True, help="the result file to score")
    parser.add_argument("--etalon", help="the expected output (default: the case's etalon)")
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    args = parser.parse_args(argv)
    result = score(args.case, args.output, args.etalon)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print("%s: %s" % (result["case"], summary_line(result)))
        if result["leaks"]:
            print("  leaks: %s" % ", ".join(str(v) for v in result["leaks"]))
        for key in ("constants", "new_values", "company"):
            if result[key]["missing"]:
                print("  %s missing: %s" % (key, ", ".join(str(v) for v in result[key]["missing"])))
    return 0 if clean(result) else 1


if __name__ == "__main__":
    sys.exit(main())
