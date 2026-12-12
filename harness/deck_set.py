"""Synthetic presentation set (Office AI decks, item 8): deck requests in Hungarian and
English, from tables and from text, with an outline file, an outline in the request or
none, on the company .potx or the box's own master, for deck_eval.py.

    python deck_set.py generate [--out DIR]     the set (default deck_out/)
    python deck_set.py selfcheck [--out DIR]    generate, then score every etalon

The case folders are those of template_set.py (case.json, minta/, adat/, etalon/;
template_eval.run_task runs them) with a `deck` block of what the deck scorer
(deck_score.py) expects:

    lang          the deck's language ("hu" | "en"); words of the other are flagged
    slides        [min, max] slides
    chart, table, kpi   true: the deck must show one; null: no expectation
    raw_columns   source column names that must not be shown as they are ("regio")
    allow_words   words of the other language that are fine (names, terms)

A case without "sample" runs on the box's own master. The company and every figure
are invented; stdlib, deterministic (the same bytes every run), never kept in the
repository. The etalons are reference decks for the manual review, not a target:
the scorer measures the deck itself (deck_score), the facts and leaks as
template_score does.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import template_set as ts

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "deck_out")

SHORT_NAME = ts.SHORT_NAME
HU_SALES = (("Budapest", (87, 107, 140)), ("Nyugat-Dunántúl", (135, 124, 205)),
            ("Észak-Alföld", (238, 180, 201)), ("Dél-Dunántúl", (120, 191, 211)))
HU_MONTHS = ("október", "november", "december")
HU_SAMPLE = "minta/Eszaki_Feny_arculat.potx"
EN_SAMPLE = "minta/Northern_Light_brand.potx"


def _hu_sample():
    return ts.pptx([{"layout": "title", "title": "Q3 2026 értékesítési eredmények",
                     "lines": ["Összesen 1245 millió Ft"]}], "Északi Fény arculat", template=True)


def _en_sample():
    return ts.pptx([{"layout": "title", "title": "Q3 2026 project review",
                     "lines": ["Budget used: 61 percent"]}], "Northern Light brand", template=True)


def _text(value):
    return value.encode("utf-8")


def _deck(lang, slides, chart=None, table=None, kpi=None, raw_columns=(), allow_words=()):
    return {"lang": lang, "slides": list(slides), "chart": chart, "table": table, "kpi": kpi,
            "raw_columns": list(raw_columns), "allow_words": list(allow_words)}


# -- Hungarian, the Q4 sales table ------------------------------------------------------------

def _hu_sales(prompt, outline, deck):
    total = sum(sum(values) for _, values in HU_SALES)
    best = max(HU_SALES, key=lambda s: sum(s[1]))[0]
    rows = [["Régió"] + [m.capitalize() for m in HU_MONTHS] + ["Összesen"]] + [
        [region] + [str(v) for v in values] + [str(sum(values))] for region, values in HU_SALES]
    etalon = [
        {"layout": "title", "title": "Q4 2026 értékesítési eredmények",
         "lines": ["%s – vezetői összefoglaló" % SHORT_NAME]},
        {"layout": "content", "title": "Összefoglaló",
         "lines": ["Q4 árbevétel összesen: %d millió Ft" % total, "Legerősebb régió: %s" % best]},
        {"layout": "titleOnly", "title": "Régiók havi árbevétele (millió Ft)", "table": rows},
    ]
    files = {HU_SAMPLE: _hu_sample(),
             "adat/ertekesites_2026Q4.csv": ts._csv(("regio",) + HU_MONTHS,
                                                   [(r,) + tuple(v) for r, v in HU_SALES]),
             "etalon/Ertekesitesi_prezentacio_2026Q4.pptx": ts.pptx(etalon, "Q4 2026")}
    data = ["adat/ertekesites_2026Q4.csv"]
    if outline:
        files["adat/prezentacio_vazlat.txt"] = _text(
            "Q4 2026 értékesítési prezentáció a vezetőségnek.\n1. címdia\n2. összefoglaló: "
            "összes árbevétel, legerősebb régió, decemberi csúcs\n3. régiók havi táblája\n"
            "4. források\n")
        data.append("adat/prezentacio_vazlat.txt")
    case = {"title": "Értékesítési deck (HU, CSV, céges .potx%s)" % (", vázlatfájl" if outline
                                                                      else ""),
            "mode": "task", "format": "pptx", "sample": HU_SAMPLE, "data": data,
            "etalon": "etalon/Ertekesitesi_prezentacio_2026Q4.pptx", "prompt": prompt,
            "constants": [], "old_values": ["Q3 2026", "1245 millió Ft"],
            "new_values": ["Q4 2026", str(total), best], "company": [SHORT_NAME],
            "deck": deck}
    return files, case


def hu_tabla_terv():
    return _hu_sales("Készíts prezentációt a vezetőségnek a Q4 2026-os értékesítésről a céges "
                     "arculati sablonon.", False,
                     _deck("hu", (5, 12), chart=True, raw_columns=["regio"]))


def hu_tabla_elemzes():
    return _hu_sales("Készíts rövid prezentációt a céges arculati sablonon arról, hogyan "
                     "teljesítettek a régiók Q4-ben hónapról hónapra, hol a legnagyobb eltérés, "
                     "és mi a javasolt következő lépés.", False,
                     _deck("hu", (4, 10), chart=True, raw_columns=["regio"]))


def hu_tabla_vazlat():
    return _hu_sales("Készíts prezentációt a Q4 értékesítésről a vázlat szerint, a céges "
                     "arculati sablonon.", True,
                     _deck("hu", (4, 7), table=True, raw_columns=["regio"]))


# -- Hungarian, costs in a workbook (own master) ----------------------------------------------

COSTS = (("Értékesítés", 42000, 44350, 34), ("Logisztika", 65500, 71920, 58),
         ("IT", 28000, 26480, 17), ("HR", 12500, 12310, 9), ("Pénzügy", 15000, 15640, 11))


def hu_xlsx_koltseg():
    cells = {"A1": ("Osztály", "bold"), "B1": ("Terv (ezer Ft)", "bold"),
             "C1": ("Tény (ezer Ft)", "bold")}
    heads = {"A1": ("Osztály", "bold"), "B1": ("Létszám (fő)", "bold")}
    for row, (name, plan, actual, people) in enumerate(COSTS, 2):
        cells.update({"A%d" % row: name, "B%d" % row: (plan, "int"),
                      "C%d" % row: (actual, "int")})
        heads.update({"A%d" % row: name, "B%d" % row: people})
    book = ts.xlsx([{"name": "Költségek", "widths": [18, 16, 16], "cells": cells},
                    {"name": "Létszám", "widths": [18, 14], "cells": heads}],
                   title="Költségek 2026. november")
    rows = [["Osztály", "Terv (ezer Ft)", "Tény (ezer Ft)"]] + [
        [name, ts.hu_int(plan), ts.hu_int(actual)] for name, plan, actual, _ in COSTS]
    etalon = [{"layout": "title", "title": "Költségek 2026. november", "lines": [SHORT_NAME]},
              {"layout": "content", "title": "A Logisztika lépte túl leginkább a tervet",
               "lines": ["Tény összesen: %s ezer Ft" % ts.hu_int(sum(c[2] for c in COSTS))]},
              {"layout": "titleOnly", "title": "Terv és tény osztályonként", "table": rows}]
    files = {"adat/koltsegek_2026_november.xlsx": book,
             "etalon/Koltseg_prezentacio_2026_november.pptx": ts.pptx(etalon, "Költségek")}
    case = {"title": "Költségdeck (HU, XLSX két lappal, saját mester)", "mode": "task",
            "format": "pptx", "data": ["adat/koltsegek_2026_november.xlsx"],
            "etalon": "etalon/Koltseg_prezentacio_2026_november.pptx",
            "prompt": "Készíts 6-8 diás prezentációt a vezetőségnek a 2026. novemberi "
                      "költségekről: osztályonként a terv és a tény, hol a legnagyobb túllépés, "
                      "és mit javasolsz.",
            "constants": [], "old_values": [],
            "new_values": ["Logisztika", str(sum(c[2] for c in COSTS))], "company": [],
            "deck": _deck("hu", (5, 10), chart=True, allow_words=["IT", "HR"])}
    return files, case


# -- Hungarian, a strategy memo (text only, own master) -------------------------------------------

STRATEGY = """Stratégiai feljegyzés – 2027
Készítette: Kovács Anna ügyvezető, 2026. december 5.

Helyzet
2026-ban az árbevételünk 1 939 millió Ft volt, 6%-kal több, mint 2025-ben. A növekedés
nagy része az Észak-Alföldről jött, a budapesti raktár viszont a kapacitása határán működik:
a csúcsidőszakban a rendelések 6%-a késve ment ki.

Három pillér 2027-re
1. Raktárbővítés. Debrecenben 2027 második negyedévében új, 12 000 négyzetméteres raktár
nyílik. A beruházás 850 millió Ft, a megtérülés várhatóan négy év.
2. Digitalizáció. A kézi rendelésfelvétel arányát 35%-ról 10%-ra csökkentjük: minden
nagy ügyfél az új webes rendelési felületen ad le rendelést, a számlázás automatikus lesz.
3. Ügyfélélmény. Az ügyfél-elégedettséget 82%-ról 88%-ra emeljük, a késve kiszállított
rendelések arányát 6%-ról 3%-ra csökkentjük.

Pénzügyi cél
2027-ben 2 300 millió Ft árbevétel és 8%-os EBITDA-marzs.

Kockázatok
A raktári munkaerő hiánya Debrecenben, az energiaárak emelkedése és a webes felület
bevezetésének csúszása. Mindháromra van tartalék: toborzási program, fix áras
energiaszerződés, szakaszos bevezetés.

Következő lépések
Január 15-ig a pillérek felelősei részletes ütemtervet adnak le; a debreceni építkezés
februárban indul; a vezetőség negyedévente áttekinti a haladást.
"""


def hu_szoveg_strategia():
    etalon = [{"layout": "title", "title": "Stratégia 2027", "lines": [SHORT_NAME]},
              {"layout": "content", "title": "Három pillér",
               "lines": ["Raktárbővítés", "Digitalizáció", "Ügyfélélmény"]}]
    files = {"adat/strategiai_feljegyzes_2027.txt": _text(STRATEGY),
             "etalon/Strategia_2027.pptx": ts.pptx(etalon, "Stratégia 2027")}
    case = {"title": "Stratégiai deck (HU, szöveges forrás, saját mester)", "mode": "task",
            "format": "pptx", "data": ["adat/strategiai_feljegyzes_2027.txt"],
            "etalon": "etalon/Strategia_2027.pptx",
            "prompt": "Készíts 6-8 diás prezentációt a vezetői értekezletre a 2027-es "
                      "stratégiai feljegyzésből.",
            "constants": [], "old_values": [], "new_values": ["2027", "2300"], "company": [],
            "deck": _deck("hu", (5, 10), allow_words=["EBITDA"])}
    return files, case


# -- English, sales by region (own master) -------------------------------------------------------

EN_SALES = (("North", (212, 198, 245)), ("South", (143, 167, 189)), ("East", (98, 121, 134)),
            ("West", (176, 158, 203)), ("Central", (254, 262, 301)))
EN_MONTHS = ("October", "November", "December")


def en_table_plan():
    total = sum(sum(values) for _, values in EN_SALES)
    best = max(EN_SALES, key=lambda s: sum(s[1]))[0]
    rows = [["Region"] + list(EN_MONTHS) + ["Total"]] + [
        [region] + [str(v) for v in values] + [str(sum(values))] for region, values in EN_SALES]
    etalon = [{"layout": "title", "title": "Q4 2026 sales by region", "lines": [SHORT_NAME]},
              {"layout": "content", "title": "Central led Q4 sales",
               "lines": ["Q4 total: %d thousand EUR" % total]},
              {"layout": "titleOnly", "title": "Monthly sales by region (thousand EUR)",
               "table": rows}]
    files = {"adat/sales_2026Q4.csv": ts._csv(("region",) + EN_MONTHS,
                                             [(r,) + tuple(v) for r, v in EN_SALES]),
             "etalon/Sales_deck_2026Q4.pptx": ts.pptx(etalon, "Q4 2026 sales")}
    case = {"title": "Sales deck (EN, CSV, own master)", "mode": "task", "format": "pptx",
            "data": ["adat/sales_2026Q4.csv"], "etalon": "etalon/Sales_deck_2026Q4.pptx",
            "prompt": "Create a presentation for the management on our Q4 2026 sales by region "
                      "and month. The figures are in thousand EUR.",
            "constants": [], "old_values": [], "new_values": [str(total), best], "company": [],
            "deck": _deck("en", (5, 12), chart=True)}
    return files, case


# -- English, a project status text with an outline file (company .potx) ------------------------

PROJECT = """Warehouse management system rollout - status report, December 2026

Summary
The new warehouse management system is live at 3 of our 5 sites (Budapest Hub, Gyor and
Szeged). Picking errors at the live sites fell from 1.8% to 0.6% of order lines. The project
has used 780 thousand EUR of its 1.2 million EUR budget (65%), in line with the plan.

Milestones ahead
Debrecen goes live on 15 February 2027, Pecs on 22 March 2027. The handheld scanners for
both sites are delivered; the staff training starts four weeks before each go-live. The
project closes at the end of April 2027 with a review.

Risks
Data migration at Debrecen: the old stock data has duplicates; a cleansing sprint is planned
for January. Training: night shift staff are hard to reach; we will run extra sessions on
weekends. Vendor support: the support contract ends in May 2027 and must be extended.

Decisions needed
The steering committee is asked to approve the extension of the vendor support contract
by 12 months (48 thousand EUR) and to name a site owner for Pecs.
"""

OUTLINE = """Project status deck for the steering committee.
1. Title slide
2. Where we are: sites live, error rate, budget used
3. Milestones ahead
4. Risks and mitigations
5. Decisions needed
"""


def en_text_outline():
    etalon = [{"layout": "title", "title": "WMS rollout status", "lines": ["December 2026"]},
              {"layout": "content", "title": "Where we are",
               "lines": ["3 of 5 sites live", "780 thousand EUR used, 65 percent"]}]
    files = {EN_SAMPLE: _en_sample(),
             "adat/project_status_december.txt": _text(PROJECT),
             "adat/presentation_outline.txt": _text(OUTLINE),
             "etalon/WMS_status_deck.pptx": ts.pptx(etalon, "WMS rollout status")}
    case = {"title": "Project status deck (EN, text and outline file, company .potx)",
            "mode": "task", "format": "pptx", "sample": EN_SAMPLE,
            "data": ["adat/project_status_december.txt", "adat/presentation_outline.txt"],
            "etalon": "etalon/WMS_status_deck.pptx",
            "prompt": "Create the steering committee presentation on the warehouse system "
                      "rollout following the outline, on the company template.",
            "constants": [], "old_values": ["Q3 2026 project review", "Budget used: 61 percent"],
            "new_values": ["780", "2027"], "company": [],
            "deck": _deck("en", (5, 8))}
    return files, case


# -- English, a workbook and a Word note, the slides in the request (own master) ---------------

SITES = (("Budapest Hub", 4820, 0.961, 12), ("Győr", 2310, 0.914, 19),
         ("Debrecen", 1980, 0.887, 25), ("Szeged", 1450, 0.948, 7))
EN_TITLES = ("November 2026 operations", "Key figures", "Site performance",
             "Issues and actions", "Decision requested")


def en_mixed_request():
    cells = {"A1": ("Site", "bold"), "B1": ("Orders", "bold"), "C1": ("On-time %", "bold"),
             "D1": ("Complaints", "bold")}
    for row, (site, orders, on_time, complaints) in enumerate(SITES, 2):
        cells.update({"A%d" % row: site, "B%d" % row: (orders, "int"),
                      "C%d" % row: (on_time, "pct"), "D%d" % row: complaints})
    book = ts.xlsx([{"name": "Sites", "widths": [16, 10, 12, 12], "cells": cells}],
                   title="Site KPIs November 2026")
    notes = ts.docx([
        ("h1", "Operations notes - November 2026"),
        ("p", "Debrecen missed its on-time target for the second month: two shift leads left in "
              "October and the night shift ran without a lead for three weeks."),
        ("p", "Complaints at Debrecen were mostly about late deliveries; Szeged had the fewest "
              "complaints after its new loading schedule."),
        ("h2", "Actions"),
        ("li", "A new carrier contract for eastern Hungary starts on 1 January 2027."),
        ("li", "Szeged's loading schedule will be rolled out to Győr in January."),
        ("h2", "Request to the board"),
        ("p", "We ask the board to approve two additional shift lead positions for Debrecen, "
              "at a yearly cost of 96 thousand EUR.")],
        "Operations notes", "Northern Light Logistics - internal")
    etalon = [{"layout": "title", "title": EN_TITLES[0], "lines": [SHORT_NAME]}] + [
        {"layout": "content", "title": title, "lines": ["..."]} for title in EN_TITLES[1:]]
    total = sum(s[1] for s in SITES)
    files = {"adat/site_kpis_november.xlsx": book, "adat/operations_notes.docx": notes,
             "etalon/Operations_deck_november.pptx": ts.pptx(etalon, "November operations")}
    case = {"title": "Operations deck (EN, XLSX and DOCX, the slides in the request, own master)",
            "mode": "task", "format": "pptx",
            "data": ["adat/site_kpis_november.xlsx", "adat/operations_notes.docx"],
            "etalon": "etalon/Operations_deck_november.pptx",
            "prompt": "Create a short deck for the board on November operations. Slide 1: %s; "
                      "slide 2: %s; slide 3: %s; slide 4: %s; slide 5: %s." % EN_TITLES,
            "constants": [], "old_values": [], "new_values": [str(total), "Debrecen"],
            "company": [], "slide_titles": list(EN_TITLES),
            "deck": _deck("en", (5, 7))}
    return files, case


CASES = (("hu_tabla_terv", hu_tabla_terv), ("hu_tabla_elemzes", hu_tabla_elemzes),
         ("hu_tabla_vazlat", hu_tabla_vazlat), ("hu_xlsx_koltseg", hu_xlsx_koltseg),
         ("hu_szoveg_strategia", hu_szoveg_strategia), ("en_table_plan", en_table_plan),
         ("en_text_outline", en_text_outline), ("en_mixed_request", en_mixed_request))


def build_set():
    """{relative path: bytes} of the whole set."""
    out = {"company.json": (json.dumps(ts.COMPANY, ensure_ascii=False, indent=2)
                            + "\n").encode()}
    for case_id, make in CASES:
        files, case = make()
        for path, data in files.items():
            out["%s/%s" % (case_id, path)] = data
        out["%s/case.json" % case_id] = (json.dumps(dict(case, id=case_id), ensure_ascii=False,
                                                    indent=2) + "\n").encode()
    return out


def generate(out_dir):
    files = build_set()
    for path, data in sorted(files.items()):
        target = os.path.join(out_dir, *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(data)
    return sorted(files)


def selfcheck(out_dir):
    """Every etalon opens, leaks nothing and holds its case's facts (template_score)."""
    import template_score
    ok, lines = True, []
    for case_id, _ in CASES:
        case_dir = os.path.join(out_dir, case_id)
        case = template_score.load_case(case_dir)
        result = template_score.score(case_dir, os.path.join(case_dir,
                                                             *case["etalon"].split("/")))
        good = not result["leaks"]
        ok = ok and good
        lines.append("%-20s %s  %s" % (case_id, "OK  " if good else "FAIL",
                                       template_score.summary_line(result)))
    return ok, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("generate", "selfcheck"))
    parser.add_argument("--out", default=DEFAULT_OUT, help="output folder (default %(default)s)")
    args = parser.parse_args(argv)
    names = generate(args.out)
    print("%d files in %s" % (len(names), args.out))
    if args.command == "selfcheck":
        ok, lines = selfcheck(args.out)
        print("\n".join(lines))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
