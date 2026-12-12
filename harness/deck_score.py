"""Scorer of a presentation's look (Office AI decks, item 8): one .pptx of a case of
deck_set.py, and optionally its PDF (LibreOffice) for what only a drawing shows.

    python deck_score.py --case deck_out/hu_tabla_terv --output output.pptx [--pdf output.pdf]

What it measures, by slide and for the deck (deck_score.score):

    slides        the count, against the case's [min, max]
    bullets       the points of a slide outside its title: a body paragraph, or a free
                  shape of up to CARD_LINES lines (a KPI card) as one; points of fewer
                  than 3 words left out: max and mean
    long_bullets  lines over LONG_BULLET characters
    charts, tables, pictures   native charts, tables and pictures by slide
    kpi           the deck shows key figures: a slide the plan made kind "kpi" (the
                  record's deck_plan), else none known
    notes         slides with presenter notes
    empty         content slides (not the first, not a section header) with no line,
                  table, chart or picture
    crowded       slides over MAX_BULLETS points or MAX_CHARS characters of text, or
                  with text drawn outside the slide (the PDF: `overflow`)
    duplicates    repeated titles (a continuation "(2/3)" aside) and repeated tables
    foreign       words of the other language (the case's deck.lang): English words on a
                  Hungarian deck, Hungarian ones on an English deck; the words of the
                  source files, the company and the case's allow_words aside
    raw_columns   source column names shown as they are ("regio")
    placeholders  [KITÖLTENDŐ] / [TO BE FILLED] / {{...}} left
    cut_tables    slides whose table the box could not show whole ("7 oszlopból 5 látható")
    chart_trend   line charts with periods as series and no period on the axis (a trend
                  drawn across regions)
    chart_repeat  charts with a category twice
    paths         paths of the box or a computer shown ("/storage/drives/...")
    raw_numbers   table figures as the machine holds them ("0.9351", "63.0000")

`grade` turns them into an indicative 1-5 for the look; the final one is the manual
review's. Stdlib, but the PDF needs PyMuPDF (pymupdf), imported only then.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import unicodedata
import zipfile

import template_score as tsc

A = tsc.A
P = tsc.P
C_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
C = "{%s}" % C_CHART
TABLE_URI = "http://schemas.openxmlformats.org/drawingml/2006/table"

MAX_BULLETS = 6
CARD_LINES = 3
MAX_CHARS = 650
LONG_BULLET = 120
MIN_WORDS = 3
EMPTY_CHARS = 15
OVERFLOW_TOLERANCE = 2.0     # points a text line may reach over the slide's edge
TITLE_TYPES = ("title", "ctrTitle")
SKIP_TYPES = ("dt", "ftr", "sldNum", "hdr")
SECTION_LAYOUT = re.compile(r"section|szakasz|fejl[eé]c|abschnitt|afsnit", re.I)
PLACEHOLDER = re.compile(r"\[(?:KITÖLTENDŐ|TO BE FILLED|AUSZUFÜLLEN|UDFYLDES)\]|\{\{[^{}]{1,80}\}\}",
                         re.I)
_CONTINUED = re.compile(r"\s*\(\d+/\d+\)\s*$")
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
# a period as a chart label: a month (HU, EN, DE, DA, full or short), a quarter, a year,
# a week or a date
_PERIOD = re.compile(
    r"^(?:(?:jan|feb|m[aä]r|apr|[aá]pr|m[aá]j|may|mai|j[uú]n|j[uú]l|aug|sep|szept|okt|oct|"
    r"nov|dec|dez)[\wáéíóöőúüű]*\.?(?:\s+\d{2,4})?|q[1-4](?:\s*\d{2,4})?|\d{4}(?:\s*q[1-4])?|"
    r"[1-4]\.?\s*(?:negyedév|quarter|n\.?\s*év)\w*|(?:hét|week|uge|woche|kw)\s*\d+|\d+\.?\s*hét|"
    r"\d{4}[-./]\d{1,2}(?:[-./]\d{1,2})?\.?|\d{1,2}[-./]\d{1,2}[-./]\d{2,4})$", re.I)
# the box's note under a table it could not show whole (task_report "columns_cut")
_CUT = re.compile(r"\d+ oszlopból \d+ látható|\d+ of \d+ columns are shown|"
                  r"\d+ af \d+ kolonner vises|\d+ von \d+ Spalten werden gezeigt", re.I)
# a path of the box or of a computer (the drive's storage, a Windows folder)
_PATH = re.compile(r"(?:^|[\s(:])(/(?:storage|data|var|srv|home|mnt|tmp|app)/\S+|"
                   r"[A-Za-z]:\\\S+)")
# a figure written as the machine holds it: four or more decimals ("0.9351", "63.0000")
_RAW_NUMBER = re.compile(r"^-?[\d ,.]*\d[.,]\d{4,}$")

# English words that have no place on a Hungarian slide (function words and the
# usual words of a business deck), and Hungarian ones on an English slide; any word
# with ő or ű, or with two of Hungarian's accented vowels, counts as Hungarian too.
# Words both languages write (is, be, most, trend, mint...) are left out.
ENGLISH = frozenset("""
the and of to in for with by from are was were been this that these those will would our
we you they their its it not but or as at an all more than which who what when where how
why also only very into over under about after before between within without across each
other such can could should must may might have does did sales revenue growth region
regions total month months monthly quarter quarterly year summary overview next steps step
key results result increase increased decrease decreased highest lowest best worst
strongest weakest actual cost costs budget risk risks action actions recommendation
recommendations conclusion conclusions performance compared share target targets thank
thanks questions source sources team customer customers order orders delivery deliveries
strong weak stable constantly consistently significantly slightly mainly overall average
peak
""".split())
HUNGARIAN = frozenset("""
és az hogy egy nem vagy de már még csak ami amely aki ahol mert ezért illetve valamint
szerint között alatt után előtt felett összesen millió ezer havi negyedév év régió régiók
árbevétel értékesítés bevétel költség terv tény javaslat következő lépés lépések
összefoglaló forrás források kockázat kockázatok eredmény eredmények
""".split())
_HU_ONLY = re.compile(r"[őűŐŰ]")
_HU_VOWELS = re.compile(r"[áéíóöúüÁÉÍÓÖÚÜ]")


def _norm(text):
    return unicodedata.normalize("NFC", str(text)).replace("\u00a0", " ").strip()


def _para(p):
    return _norm(tsc._paragraph_text(p))


def _files(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {name: z.read(name) for name in z.namelist()}


# -- reading the deck ------------------------------------------------------------------------

def _ph(shape):
    ph = shape.find("%snvSpPr/%snvPr/%sph" % (P, P, P))
    return None if ph is None else (ph.get("type") or "body")


def _layout_names(files, master_rels):
    names = {}
    for master in master_rels:
        for kind, target in tsc._rels(files, master).values():
            if kind == "slideLayout" and target in files:
                root = tsc._xml(files, target)
                csld = root.find(P + "cSld")
                names[target] = "%s %s" % (root.get("type") or "",
                                           (csld.get("name") if csld is not None else "") or "")
    return names


def _chart(files, part):
    """A chart part: {"type": "line"/"bar"/..., "series": [name], "categories": [label]}."""
    root = tsc._xml(files, part)
    kind, series, categories = None, [], []
    for plot in root.iter(C + "plotArea"):
        for child in plot:
            name = child.tag.rsplit("}", 1)[-1]
            if not name.endswith("Chart"):
                continue
            kind = kind or name[:-len("Chart")]
            for ser in child.iter(C + "ser"):
                tx = ser.find(C + "tx")
                series.append(" ".join(v.text or "" for v in tx.iter(C + "v")).strip()
                              if tx is not None else "")
                if not categories:
                    cat = ser.find(C + "cat")
                    if cat is not None:
                        categories = [_norm(v.text or "") for pt in cat.iter(C + "pt")
                                      for v in pt.iter(C + "v")]
    return {"type": kind, "series": series, "categories": categories}


def read_deck(data):
    """The slides of a .pptx: [{"title", "layout", "lines", "chars", "tables", "charts",
    "pictures", "notes"}], in order."""
    files = _files(data)
    main = tsc._main(files)
    pres = tsc._xml(files, main)
    rels = tsc._rels(files, main)
    layouts = _layout_names(files, [t for k, t in rels.values() if k == "slideMaster"])
    slides = []
    for sld in pres.iter(P + "sldId"):
        kind, part = rels.get(sld.get(tsc.R_ID), (None, None))
        if part not in files:
            continue
        root = tsc._xml(files, part)
        part_rels = tsc._rels(files, part).values()
        layout = next((t for k, t in part_rels if k == "slideLayout"), None)
        title, lines, items = "", [], []
        for shape in root.iter(P + "sp"):
            ph = _ph(shape)
            if ph in SKIP_TYPES:
                continue
            texts = [_para(p) for p in shape.iter(A + "p")]
            texts = [t for t in texts if t]
            if ph in TITLE_TYPES and not title:
                title = " ".join(texts)
            else:
                lines.extend(texts)
                # a free shape of a few lines (a KPI card: value and label) is one point
                if ph is None and 0 < len(texts) <= CARD_LINES:
                    items.append(" ".join(texts))
                else:
                    items.extend(texts)
        tables = []
        for frame in root.iter(P + "graphicFrame"):
            for tbl in frame.iter(A + "tbl"):
                tables.append([[" ".join(_para(p) for p in tc.iter(A + "p")).strip()
                                for tc in tr.iter(A + "tc")] for tr in tbl.iter(A + "tr")])
        charts = sum(1 for g in root.iter(A + "graphicData") if g.get("uri") == C_CHART)
        chart_parts = [_chart(files, t) for k, t in part_rels if k == "chart" and t in files]
        slides.append({"title": title, "layout": layouts.get(layout, ""), "lines": lines,
                       "items": items, "chart_parts": chart_parts,
                       "chars": sum(len(t) for t in lines), "tables": tables, "charts": charts,
                       "pictures": sum(1 for _ in root.iter(P + "pic")),
                       "notes": any(k == "notesSlide" for k, _ in part_rels)})
    return slides


def pdf_pages(pdf):
    """By page of a PDF of the deck: {"overflow": lines drawn outside the page}; needs
    PyMuPDF. Text outside the slide is kept (no mediabox clip) to be seen."""
    try:
        import pymupdf as fitz
    except ImportError:  # older PyMuPDF
        import fitz
    pages = []
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_MEDIABOX_CLIP
        for page in doc:
            rect, out = page.rect, []
            for block in page.get_text("dict", flags=flags,
                                       clip=fitz.INFINITE_RECT())["blocks"]:
                for line in block.get("lines") or []:
                    x0, y0, x1, y1 = line["bbox"]
                    text = "".join(span["text"] for span in line["spans"]).strip()
                    if text and (x0 < rect.x0 - OVERFLOW_TOLERANCE or y0 < rect.y0 -
                                 OVERFLOW_TOLERANCE or x1 > rect.x1 + OVERFLOW_TOLERANCE or
                                 y1 > rect.y1 + OVERFLOW_TOLERANCE):
                        out.append(text[:60])
            pages.append({"overflow": out})
    return pages


# -- the source words ---------------------------------------------------------------------------

def source_words(case_dir, case):
    """The words of the case's data files and of the company: they are not foreign."""
    texts = []
    for rel in case.get("data") or []:
        path = os.path.join(case_dir, *rel.split("/"))
        ext = rel.rsplit(".", 1)[-1].lower()
        if ext in ("docx", "xlsx", "pptx"):
            read = tsc.READERS[ext](tsc._files(path))
            texts += [t for _, t in read["items"]] if ext == "docx" else read["texts"]
            if ext == "xlsx":
                texts += read["sheets"]
        else:
            with open(path, encoding="utf-8", errors="replace") as handle:
                texts.append(handle.read())
    company = os.path.join(os.path.dirname(case_dir), "company.json")
    if os.path.exists(company):
        with open(company, encoding="utf-8") as handle:
            texts += [str(v) for group in json.load(handle).values() for v in group.values()]
    texts += case.get("company") or []
    return {w.casefold() for t in texts for w in _WORD.findall(_norm(t))}


def _foreign(word, lang):
    low = word.casefold()
    if lang == "hu":
        if low in ENGLISH:
            return True
        # an English adverb (constantly); Hungarian words in -ly have an accent or a vowel
        return word.isascii() and len(low) >= 6 and low.endswith("ly") and low[-3] not in "aeiouy"
    if low in HUNGARIAN or _HU_ONLY.search(word):
        return True
    return len(_HU_VOWELS.findall(word)) >= 2


# -- scoring -------------------------------------------------------------------------------------

def _content(slide, number):
    """A slide that must show something: not the cover, not a section header."""
    return number > 0 and not SECTION_LAYOUT.search(slide["layout"] or "")


def score(case, data, pdf=None, known=(), plan=None):
    """The look of one deck (dict). `case` the case.json, `data` the .pptx bytes, `pdf` its
    PDF, `known` the source words (source_words), `plan` the record's deck_plan."""
    want = case.get("deck") or {}
    lang = want.get("lang") or "hu"
    slides = read_deck(data)
    pages = pdf_pages(pdf) if pdf else None
    allow = {w.casefold() for w in want.get("allow_words") or []} | set(known)
    raw = [c for c in want.get("raw_columns") or []]
    per, titles, tables, foreign = [], {}, {}, []
    for number, slide in enumerate(slides):
        lines = [t for t in slide["items"] if len(_WORD.findall(t)) >= MIN_WORDS]
        overflow = (pages[number]["overflow"] if pages and number < len(pages) else [])
        row = {"slide": number + 1, "title": slide["title"], "bullets": len(lines),
               "long": sum(1 for t in lines if len(t) > LONG_BULLET),
               "chars": slide["chars"], "tables": len(slide["tables"]),
               "charts": slide["charts"], "pictures": slide["pictures"],
               "notes": slide["notes"], "overflow": overflow}
        row["empty"] = _content(slide, number) and slide["chars"] < EMPTY_CHARS and \
            not slide["tables"] and not slide["charts"] and not slide["pictures"]
        row["crowded"] = len(lines) > MAX_BULLETS or slide["chars"] > MAX_CHARS or bool(overflow)
        row["cut"] = any(_CUT.search(t) for t in slide["lines"])
        row["chart_trend"] = any(
            c["type"] == "line" and sum(1 for s in c["series"] if _PERIOD.match(s.strip())) >= 2
            and not any(_PERIOD.match(x.strip()) for x in c["categories"])
            for c in slide["chart_parts"])
        row["chart_repeat"] = any(
            len({x.casefold() for x in c["categories"]}) < len(c["categories"])
            for c in slide["chart_parts"])
        key = _CONTINUED.sub("", slide["title"]).casefold()
        if key:
            titles.setdefault(key, []).append(number + 1)
        for table in slide["tables"]:
            tables.setdefault(json.dumps(table, ensure_ascii=False), []).append(number + 1)
        words = [w for t in [slide["title"]] + slide["lines"] + [c for tb in slide["tables"]
                                                                for r in tb for c in r]
                 for w in _WORD.findall(PLACEHOLDER.sub(" ", t))]
        for word in words:
            if not word.isupper() and word.casefold() not in allow and _foreign(word, lang):
                foreign.append(word)
        per.append(row)
    texts = [t for s in slides for t in [s["title"]] + s["lines"] +
             [c for tb in s["tables"] for r in tb for c in r]]
    shown_raw = sorted({c for c in raw for t in texts
                        if re.search(r"(?<!\w)%s(?!\w)" % re.escape(c), t)})
    kinds = [s.get("kind") for s in (plan or {}).get("slides") or []]
    result = {
        "slides": len(slides), "range": want.get("slides"),
        "in_range": not want.get("slides") or want["slides"][0] <= len(slides) <=
        want["slides"][1],
        "bullets_max": max((r["bullets"] for r in per), default=0),
        "bullets_mean": round(sum(r["bullets"] for r in per) / float(len(per)), 1) if per else 0,
        "long_bullets": sum(r["long"] for r in per),
        "charts": sum(r["charts"] for r in per), "tables": sum(r["tables"] for r in per),
        "kpi": ("kpi" in kinds or any((s.get("kpis") or 0) for s in plan["slides"]))
        if plan else None,
        "notes": sum(1 for r in per if r["notes"]),
        "empty": [r["slide"] for r in per if r["empty"]],
        "crowded": [r["slide"] for r in per if r["crowded"]],
        "overflow": [r["slide"] for r in per if r["overflow"]],
        "duplicate_titles": [v for v in titles.values() if len(v) > 1],
        "duplicate_tables": [v for v in tables.values() if len(v) > 1],
        "foreign": sorted(set(foreign)), "raw_columns": shown_raw,
        "placeholders": sum(len(PLACEHOLDER.findall(t)) for t in texts),
        "cut_tables": [r["slide"] for r in per if r["cut"]],
        "chart_trend": [r["slide"] for r in per if r["chart_trend"]],
        "chart_repeat": [r["slide"] for r in per if r["chart_repeat"]],
        "paths": sorted({m.group(1) for t in texts for m in _PATH.finditer(t)}),
        "raw_numbers": sorted({c for s in slides for tb in s["tables"] for r in tb for c in r
                               if _RAW_NUMBER.match(c.strip())}),
        "rendered": pages is not None, "per_slide": per, "kinds": kinds or None}
    missing = []
    for key, have in (("chart", result["charts"]), ("table", result["tables"]),
                      ("kpi", result["kpi"])):
        if want.get(key) and not have:
            missing.append(key)
    result["missing"] = missing
    return result


def problems(result, facts=None, leaks=()):
    """The look's problems, one name each, in the order of PROBLEM_NAMES."""
    found = []
    if not result["in_range"]:
        found.append("slide_count")
    if result["empty"]:
        found.append("empty")
    if result["crowded"] or result["long_bullets"] or result["cut_tables"]:
        found.append("crowded")
    if result["missing"]:
        found.append("missing")
    if result["chart_trend"] or result["chart_repeat"]:
        found.append("chart")
    if result["foreign"]:
        found.append("foreign")
    if result["duplicate_titles"] or result["duplicate_tables"]:
        found.append("duplicate")
    if result["placeholders"] or result["raw_columns"] or result["paths"] or \
            result["raw_numbers"]:
        found.append("unfinished")
    if leaks or (facts is not None and facts < 0.67):
        found.append("facts")
    return found


PROBLEM_NAMES = {"slide_count": "diaszám a sávon kívül", "empty": "üres dia",
                 "crowded": "zsúfolt/túlcsorduló dia, hosszú pont vagy levágott tábla",
                 "missing": "hiányzó diagram/tábla/KPI",
                 "chart": "félrevezető diagram (trend nem időtengelyen, ismétlődő kategória)",
                 "foreign": "idegen nyelvű szó",
                 "duplicate": "ismétlődő cím vagy tábla",
                 "unfinished": "helyőrző, nyers oszlopnév vagy szám, belső útvonal",
                 "facts": "hiányzó tény vagy szivárgás"}


def grade(result, facts=None, leaks=(), opens=True):
    """An indicative 1-5 for the look: 5, one less for each kind of problem; 1 for a
    deck that does not open."""
    if result is None or not opens:
        return 1
    return max(1, 5 - len(problems(result, facts, leaks)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--case", required=True, help="a case folder of deck_set.py")
    parser.add_argument("--output", required=True, help="the .pptx")
    parser.add_argument("--pdf", help="its PDF (LibreOffice), for the overflow")
    args = parser.parse_args(argv)
    case = tsc.load_case(args.case)
    with open(args.output, "rb") as handle:
        data = handle.read()
    pdf = None
    if args.pdf:
        with open(args.pdf, "rb") as handle:
            pdf = handle.read()
    result = score(case, data, pdf, source_words(args.case, case))
    result["grade"] = grade(result)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
