"""The presentation measurement with a real model (Office AI decks, item 8): the deck
cases of deck_set.py on the box's task path (template_eval.run_task), each deck
scored for its look (deck_score) as well as for its facts (template_score).

    python deck_set.py generate --out <set>
    python deck_eval.py run --set <set> --out <folder> [--runs 2] [--scenarios hu_tabla_terv ...]
                        [--soffice PATH | --deck-render-url URL] [--no-vision]
                        [--ollama-url URL] [--model NAME] [--num-ctx N] [--think off]
    python deck_eval.py summary --out <folder> [--before <earlier folder>]
    python deck_eval.py rescore --set <set> --out <folder> [--soffice PATH]

The renderer draws every deck twice: the designed deck for the visual check
(deck_vision, as the box with a renderer; `--no-vision`: without it), and the
written output for the score: its PDF shows text drawn outside a slide, and a
contact sheet (sheet.png) of the slides goes next to each output for the manual
review. `--soffice`: a local LibreOffice (PyMuPDF draws the PDF's pages);
`--deck-render-url`: the box's renderer (deck_render) through a tunnel, pictures
only (no overflow check). Without either there is no visual check and no drawing.

Every model call runs as GPU class "task" (the Spark's gate: `ssh -N -L
18094:127.0.0.1:8094 ...`). The model is not deterministic: a case runs `--runs`
times. Unit tests (deck_eval_test.py) use a mocked model and renderer and say
nothing about the real model's decks.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import template_eval as te
import template_score
import deck_score
import deck_set

usecase_engine = te.usecase_engine
llm = te.llm

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"
SHEET_COLUMNS = 3
SHEET_DPI = 40


# -- drawing -----------------------------------------------------------------------------------

def _fitz():
    try:
        import pymupdf as fitz
    except ImportError:  # older PyMuPDF
        import fitz
    return fitz


class Soffice:
    """A local LibreOffice: .pptx -> PDF, its pages as PNG (PyMuPDF). Its own profile, so
    an open LibreOffice of the user does not take the conversion."""

    def __init__(self, path, timeout=240):
        self.path, self.timeout = path, timeout
        self.profile = tempfile.mkdtemp(prefix="deck_eval_lo_")

    def pdf(self, data):
        work = tempfile.mkdtemp(prefix="deck_eval_")
        try:
            src = os.path.join(work, "deck.pptx")
            with open(src, "wb") as handle:
                handle.write(data)
            subprocess.run([self.path, "-env:UserInstallation=" + Path(self.profile).as_uri(),
                            "--headless", "--convert-to", "pdf", "--outdir", work, src],
                           check=True, capture_output=True, timeout=self.timeout)
            with open(os.path.join(work, "deck.pdf"), "rb") as handle:
                return handle.read()
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def pictures(self, data, width=None):
        """The deck_vision renderer: [PNG] by slide, `width` pixels wide."""
        fitz = _fitz()
        out = []
        with fitz.open(stream=self.pdf(data), filetype="pdf") as doc:
            for page in doc:
                zoom = (width or 960) / page.rect.width
                out.append(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png"))
        return out


class Remote:
    """The box's renderer through a tunnel: pictures only."""

    def __init__(self, url):
        self.client = te.deck_render_client.DeckRenderer(url)

    pdf = None

    def pictures(self, data, width=None):
        return self.client.render(data, width)


def contact_sheet(pdf=None, pictures=None):
    """The slides side by side in one PNG, from the PDF or from slide pictures."""
    fitz = _fitz()
    pix = []
    if pdf:
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            pix = [page.get_pixmap(dpi=SHEET_DPI) for page in doc]
    elif pictures:
        for png in pictures:
            with fitz.open(stream=png, filetype="png") as img:
                pix.append(img[0].get_pixmap(matrix=fitz.Matrix(0.3, 0.3)))
    if not pix:
        return None
    w, h = max(p.width for p in pix), max(p.height for p in pix)
    rows = (len(pix) + SHEET_COLUMNS - 1) // SHEET_COLUMNS
    sheet = fitz.open()
    page = sheet.new_page(width=w * SHEET_COLUMNS, height=h * rows)
    for i, p in enumerate(pix):
        x, y = (i % SHEET_COLUMNS) * w, (i // SHEET_COLUMNS) * h
        page.insert_image(fitz.Rect(x, y, x + w, y + h), pixmap=p)
    png = page.get_pixmap().tobytes("png")
    sheet.close()
    return png


# -- the cases ---------------------------------------------------------------------------------

def scenarios(set_dir):
    """(case, "task", title, "-") of every case of the set, in deck_set's order."""
    order = [case_id for case_id, _ in deck_set.CASES]
    found = [name for name in os.listdir(set_dir)
             if os.path.exists(os.path.join(set_dir, name, "case.json"))]
    found.sort(key=lambda name: (order.index(name) if name in order else len(order), name))
    return tuple((name, "task", template_score.load_case(os.path.join(set_dir, name))
                  .get("title") or name, "-") for name in found)


def _bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def score_run(set_dir, out, record, renderer=None):
    """The deck score of one run, its PDF and contact sheet next to the output; the
    record is updated (deck_score, deck_problems, deck_grade)."""
    folder = os.path.join(out, record["scenario"], "run-%d" % record["run"])
    target = os.path.join(out, record["file"]) if record.get("file") else None
    if not target or not os.path.exists(target):
        record.update(deck_score=None, deck_problems=["no_output"], deck_grade=1)
        return record
    data = _bytes(target)
    pdf, pictures = None, None
    if renderer is not None:
        try:
            if renderer.pdf is not None:
                pdf = renderer.pdf(data)
                with open(os.path.join(folder, "output.pdf"), "wb") as handle:
                    handle.write(pdf)
            else:
                pictures = renderer.pictures(data, 480)
            sheet = contact_sheet(pdf, pictures)
            if sheet:
                with open(os.path.join(folder, "sheet.png"), "wb") as handle:
                    handle.write(sheet)
        except Exception as e:  # noqa: BLE001 -- scored without the drawing
            record["render_error"] = "%s: %s" % (type(e).__name__, e)
    case_dir = os.path.join(set_dir, record["case"])
    case = template_score.load_case(case_dir)
    result = deck_score.score(case, data, pdf, deck_score.source_words(case_dir, case),
                              record.get("deck_plan"))
    score = record.get("score")
    facts = te.facts_share(score) if score else None
    leaks = score["leaks"] if score else ()
    opens = record.get("guard_ok", True)
    record["deck_score"] = result
    record["deck_problems"] = deck_score.problems(result, facts, leaks)
    record["deck_grade"] = deck_score.grade(result, facts, leaks, opens)
    return record


def _write_record(out, record):
    te._write(os.path.join(out, record["scenario"], "run-%d" % record["run"], "run.json"), record)


# -- running -----------------------------------------------------------------------------------

def renderer_of(args):
    if getattr(args, "deck_render_url", None):
        return Remote(args.deck_render_url)
    if getattr(args, "soffice", None):
        if not os.path.exists(args.soffice):
            raise SystemExit("no LibreOffice at %s" % args.soffice)
        return Soffice(args.soffice)
    return None


def cmd_run(args):
    out = te._out_dir(args.out)
    model = usecase_engine.configure_model(args.ollama_url, args.model, args.num_ctx, args.think,
                                           args.temperature)
    # as template_eval: the gate may pass no /api/tags, and it does not stream
    llm.GENERATE = "on"
    os.environ["ADAPTER_STREAM"] = "off"
    renderer = renderer_of(args)
    te.DECK_PICTURES = renderer.pictures if renderer is not None and not args.no_vision else None
    te.SCENARIOS = scenarios(args.set)
    facts = te.company_facts(args.set)
    chosen = [c for c, _, _, _ in te.SCENARIOS if not args.scenarios or c in args.scenarios]
    te._write(os.path.join(out, "setup.json"), {
        "model": model, "runs": args.runs, "set": os.path.abspath(args.set),
        "renderer": type(renderer).__name__ if renderer else None,
        "vision": te.DECK_PICTURES is not None, "scenarios": chosen,
        "started": time.strftime("%Y-%m-%d %H:%M:%S")})
    for case_id in chosen:
        for run in range(1, args.runs + 1):
            sys.stderr.write("[deck] %s run %d/%d ...\n" % (case_id, run, args.runs))
            record = te.run_scenario(args.set, out, case_id, "task", run, facts,
                                     model["num_ctx"], trace=args.trace)
            score_run(args.set, out, record, renderer)
            _write_record(out, record)
            sys.stderr.write("[deck] %s run %d: deck grade %s, %s; %d model calls, %.0f s\n" % (
                case_id, run, record["deck_grade"],
                ", ".join(record["deck_problems"]) or "no problems", record["model"]["calls"],
                record["seconds"].get("total") or 0))
    cmd_summary(args)
    return 0


def cmd_rescore(args):
    out = te._out_dir(args.out)
    renderer = renderer_of(args)
    count = 0
    for record in te.load_records(out):
        target = os.path.join(out, record["file"]) if record.get("file") else None
        if target and os.path.exists(target):
            record["score"] = template_score.score(os.path.join(args.set, record["case"]), target)
            record["grade"] = te.grade(record["score"], record.get("guard_ok", True))
        score_run(args.set, out, record, renderer)
        _write_record(out, record)
        count += 1
    sys.stderr.write("[deck] %d runs scored again\n" % count)
    return cmd_summary(args)


# -- the summary -------------------------------------------------------------------------------

def _median(values):
    return te._median(values)


def _count(runs, test):
    return "%d/%d" % (sum(1 for r in runs if test(r)), len(runs))


def _ds(record):
    return record.get("deck_score") or {}


def _vision(record):
    vision = record.get("deck_vision") or {}
    if not vision:
        return "-"
    issues = vision.get("issues") or []
    return "%d hiba, %d javítás" % (len(issues), len(vision.get("fixed") or []))


def case_row(case_id, title, runs):
    grades = [r["deck_grade"] for r in runs]
    return "| %s | %s | %d | %s / %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
        case_id, title, len(runs), te._fmt(_median(grades), "%.1f"), min(grades),
        te._fmt(_median([_ds(r).get("slides") for r in runs])),
        _count(runs, lambda r: _ds(r).get("charts")),
        _count(runs, lambda r: _ds(r).get("tables")),
        _count(runs, lambda r: _ds(r).get("kpi")),
        _count(runs, lambda r: _ds(r).get("empty")),
        _count(runs, lambda r: _ds(r).get("crowded") or _ds(r).get("long_bullets")),
        _count(runs, lambda r: _ds(r).get("foreign")),
        te._fmt(_median([100 * te.facts_share(r["score"]) for r in runs if r.get("score")])),
        te._fmt(_median([r["seconds"].get("total") for r in runs])))


def run_lines(record):
    ds = _ds(record)
    if not ds:
        return ["- futás %d: nincs kimenet (%s)" % (record["run"], record.get("error")
                                                    or record.get("status"))]
    parts = ["jegy %s" % record["deck_grade"],
             "%d dia (%s)" % (ds["slides"], "-".join(map(str, ds["range"] or [])) or "-"),
             "pont/dia max %d, átlag %s" % (ds["bullets_max"], ds["bullets_mean"]),
             "diagram %d, tábla %d, KPI %s, jegyzet %d" % (
                 ds["charts"], ds["tables"], {True: "igen", False: "nem"}.get(ds["kpi"], "?"),
                 ds["notes"]),
             "kimenet: %s" % (record.get("output_kind") or "-")]
    notes = []
    for key, label in (("empty", "üres dia"), ("crowded", "zsúfolt dia"),
                       ("overflow", "kilógó szöveg")):
        if ds.get(key):
            notes.append("%s: %s" % (label, ", ".join(map(str, ds[key]))))
    if ds.get("long_bullets"):
        notes.append("hosszú pont: %d" % ds["long_bullets"])
    if ds.get("missing"):
        notes.append("hiányzik: %s" % ", ".join(ds["missing"]))
    if ds.get("foreign"):
        notes.append("idegen szó: %s" % ", ".join(ds["foreign"]))
    for key, label in (("duplicate_titles", "ismétlődő cím"), ("duplicate_tables",
                                                               "ismétlődő tábla")):
        if ds.get(key):
            notes.append("%s: %s" % (label, "; ".join(",".join(map(str, v)) for v in ds[key])))
    if ds.get("raw_columns"):
        notes.append("nyers oszlopnév: %s" % ", ".join(ds["raw_columns"]))
    if ds.get("placeholders"):
        notes.append("helyőrző: %d" % ds["placeholders"])
    for key, label in (("cut_tables", "levágott tábla"), ("chart_trend",
                                                          "trend nem időtengelyen"),
                       ("chart_repeat", "ismétlődő diagramkategória")):
        if ds.get(key):
            notes.append("%s: %s" % (label, ", ".join(map(str, ds[key]))))
    if ds.get("paths"):
        notes.append("belső útvonal: %s" % ", ".join(ds["paths"]))
    if ds.get("raw_numbers"):
        notes.append("nyers szám: %s" % ", ".join(ds["raw_numbers"][:5]))
    score = record.get("score") or {}
    if score.get("leaks"):
        notes.append("szivárgás: %s" % ", ".join(map(str, score["leaks"])))
    for key in ("new_values", "company"):
        if score.get(key) and score[key]["missing"]:
            notes.append("hiányzó tény: %s" % ", ".join(map(str, score[key]["missing"])))
    if score.get("slide_titles"):
        notes.append("kért diacímek sorrendben: %d/%d" % (score["slide_titles"]["in_order"],
                                                          score["slide_titles"]["total"]))
    vision = record.get("deck_vision")
    if vision:
        issues = ["%s@%s%s" % (i.get("problem"), i.get("slide"),
                               " %s→%s" % (i.get("wrong"), i.get("right"))
                               if i.get("problem") == "language" else "")
                  for i in vision.get("issues") or []]
        notes.append("deck_vision: %s; javítva %d" % (", ".join(issues) or "nincs hiba",
                                                      len(vision.get("fixed") or [])))
    if record.get("render_error"):
        notes.append("rajzolás: %s" % record["render_error"])
    if record.get("error"):
        notes.append("hiba: %s" % record["error"])
    return ["- futás %d: %s" % (record["run"], "; ".join(parts))] + \
        (["  - " + "; ".join(notes)] if notes else [])


def comparison_lines(before, records):
    lines = ["", "## Előző mérés → most", "",
             "| Eset | Futás | Deck jegy (medián) | Problémás futás | Diagram | Üres | Zsúfolt "
             "| Idegen szó |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for case_id, _, _, _ in te.SCENARIOS:
        old = [r for r in before if r["case"] == case_id]
        new = [r for r in records if r["case"] == case_id]
        if not old or not new:
            continue
        cell = lambda test: "%s → %s" % (_count(old, test), _count(new, test))
        lines.append("| %s | %d → %d | %s → %s | %s | %s | %s | %s | %s |" % (
            case_id, len(old), len(new), te._fmt(_median([r["deck_grade"] for r in old]), "%.1f"),
            te._fmt(_median([r["deck_grade"] for r in new]), "%.1f"),
            cell(lambda r: r.get("deck_problems")), cell(lambda r: _ds(r).get("charts")),
            cell(lambda r: _ds(r).get("empty")),
            cell(lambda r: _ds(r).get("crowded") or _ds(r).get("long_bullets")),
            cell(lambda r: _ds(r).get("foreign"))))
    return lines


def summary_markdown(records, setup=None, before=None):
    lines = ["# Prezentációk mérése valódi modellel (Office AI, 8. pont)", ""]
    if setup:
        model = setup.get("model") or {}
        lines += ["Modell: %s (%s, num_ctx %s, think %s); futás/eset: %s; renderelő: %s; "
                  "vizuális QA (deck_vision): %s; indítva: %s." % (
                      model.get("model"), model.get("url"), model.get("num_ctx"),
                      model.get("think") or "alap", setup.get("runs"),
                      setup.get("renderer") or "nincs", "be" if setup.get("vision") else "ki",
                      setup.get("started")), ""]
    by_case = {}
    for record in records:
        by_case.setdefault(record["case"], []).append(record)
    graded = [r["deck_grade"] for r in records]
    if graded:
        lines += ["Összesen %d futás, deck jegy mediánja %s, legrosszabb %s; probléma nélküli "
                  "futás: %d." % (len(records), te._fmt(_median(graded), "%.1f"), min(graded),
                                  sum(1 for r in records if not r.get("deck_problems"))), ""]
        lines += ["| Probléma | Futás |", "| --- | --- |"]
        for key, label in list(deck_score.PROBLEM_NAMES.items()) + [("no_output",
                                                                     "nincs kimenet")]:
            hit = sum(1 for r in records if key in (r.get("deck_problems") or []))
            if hit:
                lines.append("| %s | %d |" % (label, hit))
        lines.append("")
    lines += ["| Eset | Leírás | Futás | Deck jegy medián / min | Diák (medián) | Diagram "
              "| Tábla | KPI | Üres dia | Zsúfolt | Idegen szó | Tények (%) | Idő (s) |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    titles = {c: t for c, _, t, _ in te.SCENARIOS}
    order = [c for c, _, _, _ in te.SCENARIOS] + sorted(set(by_case) - set(titles))
    for case_id in order:
        if by_case.get(case_id):
            lines.append(case_row(case_id, titles.get(case_id, case_id), by_case[case_id]))
    for case_id in order:
        runs = by_case.get(case_id)
        if not runs:
            continue
        lines += ["", "## %s" % case_id, ""]
        for record in runs:
            lines += run_lines(record)
            if record.get("file"):
                lines.append("  - kontaktlap: `%s/run-%d/sheet.png`" % (record["scenario"],
                                                                      record["run"]))
    if before:
        lines += comparison_lines(before, records)
    lines += ["", "A deck jegy (auto) 5-ről indul, minden problémafajta eggyel csökkenti (diaszám "
              "a sávon kívül; üres dia; zsúfolt vagy kilógó dia, %d karakternél hosszabb pont, "
              "levágott tábla; hiányzó elvárt diagram/tábla/KPI; félrevezető diagram; idegen "
              "nyelvű szó; ismétlődő cím vagy tábla; helyőrző, nyers oszlopnév vagy szám, belső "
              "útvonal; a tények kétharmadánál kevesebb vagy szivárgás), "
              "legalább 1; a végső a kontaktlapok kézi átnézéséé. A KPI-t a modell terve "
              "mutatja (deck_plan); a kilógó szöveg csak helyi LibreOffice-szal mérhető. A "
              "mérés valódi modellel fut, de a nyelvi és a zsúfoltsági jelzés heurisztika."
              % deck_score.LONG_BULLET]
    return "\n".join(lines) + "\n"


def cmd_summary(args):
    out = te._out_dir(args.out)
    setup = None
    path = os.path.join(out, "setup.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            setup = json.load(handle)
    set_dir = getattr(args, "set", None) or (setup or {}).get("set")
    if set_dir and os.path.isdir(set_dir):
        te.SCENARIOS = scenarios(set_dir)
    before = getattr(args, "before", None)
    te._write(os.path.join(out, "summary.md"), summary_markdown(
        te.load_records(out), setup,
        te.load_records(before) if before and os.path.isdir(before) else None))
    sys.stderr.write("[deck] summary: %s\n" % os.path.join(out, "summary.md"))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--set", required=True, help="the generated set (deck_set.py)")
    run.add_argument("--out", required=True)
    run.add_argument("--runs", type=int, default=2)
    run.add_argument("--scenarios", nargs="*", help="case ids, e.g. hu_tabla_terv en_table_plan")
    run.add_argument("--ollama-url", default="http://127.0.0.1:18094",
                     help="the Spark's GPU gate through a tunnel")
    run.add_argument("--model", default="qwen4:35b-a3b", help="the box's model")
    run.add_argument("--num-ctx", type=int, default=65536, help="the box's num_ctx")
    run.add_argument("--think", default="off")
    run.add_argument("--temperature", type=float)
    run.add_argument("--trace", action="store_true", help="the prompts and replies to trace.json")
    run.add_argument("--no-vision", action="store_true",
                     help="no visual check (deck_vision), as a box without a renderer")
    run.add_argument("--before", help="an earlier measurement to compare with")
    for command in (run, sub.add_parser("rescore")):
        drawing = command.add_mutually_exclusive_group()
        drawing.add_argument("--soffice", nargs="?", const=DEFAULT_SOFFICE,
                             help="a local LibreOffice (default %s)" % DEFAULT_SOFFICE)
        drawing.add_argument("--deck-render-url", help="the box's renderer through a tunnel")
    rescore = sub.choices["rescore"]
    rescore.add_argument("--set", required=True)
    rescore.add_argument("--out", required=True)
    rescore.add_argument("--before")
    summary = sub.add_parser("summary")
    summary.add_argument("--out", required=True)
    summary.add_argument("--set")
    summary.add_argument("--before")
    args = parser.parse_args(argv)
    return {"run": cmd_run, "summary": cmd_summary, "rescore": cmd_rescore}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
