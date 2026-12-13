"""44/7 (UC39 .60, AF1): the box's own figures for an Office AI task (Feladat mode).

A chat question on a client's unbilled surplus or its margin gets the box's
pre-calculation (unbilled_fees.py, 43/2; cost_margin.py, 43/1): the code works the
figures out over every row of the files, the model only writes them down. The same
question asked as a task went to the planner alone, which worked the surplus out
again from the source tables: in one run 206 100 Ft, in another 31 500 Ft closed as
done, where the right figure is 302 500 Ft.

Here the service's pre-calculation over the task's files (service._task_figures)
becomes the task's own data: a task table (TABLE) the plan selects the figures from,
the pre-calculation's text in every prompt (prompt_lines), and the headline figures
(headlines: the surplus and the margin of each client) an engine control holds the
result to (missing): a result that does not state one of them is not done.

Stdlib only.
"""
from __future__ import annotations

from decimal import Decimal

import cost_margin
import register_tally
import unbilled_fees

TABLE = "box_precalculation"
COLUMNS = ["client", "figure", "item", "amount", "currency"]
SURPLUS, MARGIN = "unbilled_surplus", "margin"
# a figure is held when a cell of the result is this close to it (rounding to forints)
TOLERANCE = Decimal("1")

# 47/2: localized labels for the "figure" column in the task language
LABELS = {
    "en": {
        "unbilled_surplus": "Unbilled surplus",
        "unbilled_surplus_item": "Unbilled surplus item",
        "hours": "Hours",
        "cost": "Cost",
        "billed": "Billed revenue",
        "margin": "Margin",
        "hour": "hour",
    },
    "hu": {
        "unbilled_surplus": "Nem számlázott többlet",
        "unbilled_surplus_item": "Nem számlázott többlet tétele",
        "hours": "Órák",
        "cost": "Költség",
        "billed": "Számlázott bevétel",
        "margin": "Fedezet",
        "hour": "óra",
    },
    "da": {
        "unbilled_surplus": "Ufaktureret merbeløb",
        "unbilled_surplus_item": "Ufaktureret merbeløb-emne",
        "hours": "Timer",
        "cost": "Omkostning",
        "billed": "Faktureret indtægt",
        "margin": "Dækningsbidrag",
        "hour": "time",
    },
    "de": {
        "unbilled_surplus": "Nicht abgerechneter Mehrbetrag",
        "unbilled_surplus_item": "Posten des nicht abgerechneten Mehrbetrags",
        "hours": "Stunden",
        "cost": "Kosten",
        "billed": "Abgerechnete Einnahmen",
        "margin": "Deckungsbeitrag",
        "hour": "Std.",
    },
}


def label(key, lang="en"):
    """The task-language label of a figure key; English for an unknown language."""
    return LABELS.get(lang, LABELS["en"])[key]


def asks(request):
    return unbilled_fees.asks(request) or cost_margin.asks(request)


def _currency(texts):
    """The currency the pre-calculation wrote its amounts in ("302 500 Ft")."""
    for text in texts or ():
        parts = str(text or "").split()
        if parts and not any(ch.isdigit() for ch in parts[-1]):
            return parts[-1]
    return ""


def _parts(results):
    """{key: (info, context)} of the service's [(key, result)]."""
    out = {}
    for key, result in results or ():
        if result and result.get("info") and result.get("contexts"):
            out[key] = (result["info"], result["contexts"][0])
    return out


def headlines(results):
    """[{client, figure, value (Decimal), currency}]: the figures the result must state:
    each client's unbilled surplus (not when rows without a fee item leave it open) and
    its margin."""
    parts = _parts(results)
    out = []
    if "unbilled_fees" in parts:
        info, context = parts["unbilled_fees"]
        currency = _currency(context.get("surpluses"))
        for client, item in sorted((info.get("clients") or {}).items()):
            if item and not item.get("unpriced") and item.get("surplus") is not None:
                out.append({"client": client, "figure": SURPLUS,
                            "value": _value(item["surplus"]), "currency": currency})
    if "cost_margin" in parts:
        info, context = parts["cost_margin"]
        currency = _currency(context.get("margins"))
        for client, item in sorted((info.get("clients") or {}).items()):
            if item and item.get("margin") is not None:
                out.append({"client": client, "figure": MARGIN,
                            "value": _value(item["margin"]), "currency": currency})
    return out


def _value(number):
    return Decimal(repr(float(number))).quantize(Decimal("0.01")).normalize()


def rows(results, lang="en"):
    """The task table's rows: per client its surplus (with the items when no invoice took
    anything off them), hours, cost, billed revenue and margin. The figure and unit cells
    are in the task language: the plan selects them into the result as they are."""
    parts = _parts(results)
    out = []
    if "unbilled_fees" in parts:
        info, context = parts["unbilled_fees"]
        currency = _currency(context.get("surpluses"))
        for client, item in sorted((info.get("clients") or {}).items()):
            if not item or item.get("unpriced"):
                continue
            items = item.get("items") or {}
            if items and abs(sum(items.values()) - item["surplus"]) < float(TOLERANCE):
                out += [[client, label(SURPLUS + "_item", lang), code, float(due), currency]
                        for code, due in sorted(items.items())]
            out.append([client, label(SURPLUS, lang), None, float(item["surplus"]), currency])
    if "cost_margin" in parts:
        info, context = parts["cost_margin"]
        currency = _currency(context.get("margins"))
        for client, item in sorted((info.get("clients") or {}).items()):
            if not item:
                continue
            out.append([client, label("hours", lang), None, float(item["hours"]), label("hour", lang)])
            out.append([client, label("cost", lang), None, float(item["cost"]), currency])
            if item.get("margin") is not None:
                out.append([client, label("billed", lang), None, float(item["billed"]), currency])
                out.append([client, label(MARGIN, lang), None, float(item["margin"]), currency])
    return out


def prompt_lines(results, table, lang="en"):
    """The pre-calculation for every prompt of the task: where its figures are and that
    they are not to be computed again."""
    parts = _parts(results)
    if not parts:
        return []
    named = ", ".join("%s of %s: %s" % ("unbilled surplus" if h["figure"] == SURPLUS
                                         else "margin", h["client"], value_text(h))
                      for h in headlines(results))
    names = {key: "\"%s\"" % label(key, lang) for key in LABELS["en"]}
    lines = ["", "BOX PRE-CALCULATION (computed by the box's code over every row of the work "
             "pack's files, not by a model; authoritative). Its figures are the rows of the "
             "task table %s (figure: %s = the unbilled surplus, %s = one fee item of it, "
             "%s, %s, %s, %s = billed revenue - cost; the figure and unit cells are already "
             "in the task language: select them as they are, never translate or rename them). "
             "Take these figures from that table as they are (SELECT them); never work them "
             "out again from the source tables and never change them. The box checks that "
             "table itself: a control of the plan reads a step of the result (e.g. that its "
             "figure equals the row of %s), never only %s. The result must state them%s." % (
                 table, names[SURPLUS], names[SURPLUS + "_item"], names["hours"],
                 names["cost"], names["billed"], names[MARGIN], table, table,
                 ": " + named if named else "")]
    for key in ("unbilled_fees", "cost_margin"):
        if key in parts:
            lines.append(parts[key][1].get("text") or "")
    return lines


def _money(value):
    return cost_margin._money(value)


def _numbers(table):
    for row in table.get("rows") or ():
        for cell in row:
            if isinstance(cell, bool) or cell is None:
                continue
            if isinstance(cell, (int, float)):
                yield Decimal(repr(float(cell)))
            elif isinstance(cell, str) and any(ch.isdigit() for ch in cell):
                number = register_tally.parse_amount(cell)
                if number is not None:
                    yield Decimal(repr(number))


def missing(figures, tables):
    """The figures no cell of the result's tables states."""
    found = [number for table in tables or () for number in _numbers(table)]
    return [figure for figure in figures
            if not any(abs(number - figure["value"]) <= TOLERANCE for number in found)]


def value_text(figure):
    return ("%s %s" % (_money(figure["value"]), figure["currency"])).strip()
