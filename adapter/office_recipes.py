"""Tested SQL recipes of the method library (office agent, step 4 of 5.2).

A method (office_methods.py) may carry a recipe: its calculation written as
SQL over named inputs instead of a work pack's tables, tested on at least two
different data sets. The model does not write that SQL again for every task;
it only binds the inputs:

1. the binder (one model call) reads the request, the pack's description and
   the documents, and says which table and column holds each role of each
   input, the method's parameters and, for a method with breakdowns, the
   groupings the request asks for. A role may also be a value the pack states
   for every row of a table (the period of a monthly export, the supplier of a
   price list); a role the pack lacks is null;
2. the engine checks the binding: the tables and columns exist, a number role
   is bound to a number column, a value is written in the request, the pack
   or the documents (never worked out), a parameter is one of its choices.
   A binding it cannot use is shown back once with what is wrong;
3. the engine renders each input as one table (the bound columns under the
   role names, several sources joined with UNION ALL), runs the recipe's
   steps over them, then the recipe's checks. A check that stops (an input
   the calculation cannot do without, e.g. a foreign currency without a rate)
   is shown back to the binder once as well.

A required role or input the pack lacks stops the task (data_missing): the
recipe never stands in another column. A request the recipe does not fit, or
a binding still wrong after the correction, leaves the task to the free plan.
A decisive role is optional but decides the figures (e.g. the price raise a
contract allows): left null in a source after the binder's last look, the
recipe does not run; the task asks the user (ask="stop") or stops
(data_missing), never computing with the role as absent.

The steps with an output spec are tables of the result as they are (A7): the
code takes every row of them, with the spec's columns in its order, and the
model never copies, filters or rounds them. The planner gets the recipe's
tables as computed figures, and plans only the outputs they do not hold (a
ranking, a top list, the items breaking a threshold) on them.

Recipe fields (in the method's JSON, under "recipe"):

    prefix      a short name the recipe's tables start with
    inputs      [{name, meaning, many, required, roles, at_least}]; a role is
                {name, meaning, type (text, number or date), required,
                decisive};
                at_least [{roles, count}] asks for that many of the roles bound
    parameters  [{name, meaning, type, required, choices?, choice_labels?, default?,
                derive?}];
                choice_labels {choice: {hu, da, de}} words a choice that a title
                or label shows (a unit) in the other report languages;
                derive {from: "input.role", except?: "input.role", pick:
                earlier | later | only} reads a text parameter the binder left
                out from what it bound: the earlier or later of exactly two
                values of one shape (two monthly exports' periods), or the only
                value left once the except role's values are taken out (the
                lines' currency that is not a rate's); anything less plain stays
                missing
    groupings   {meaning, max, dimensions: {name: {columns, role, labels?}}}: the
                binder chooses the breakdowns; a step with per_grouping runs
                once for each, {keys} standing for the grouping's columns;
                labels {hu, da, de} name the dimension in {grouping}
    steps       [{name, meaning, sql, per_grouping?, output?}]; {input} or {step}
                stands for that table, {p:name} for a parameter's value;
                output {title, titles?, role?, brief?, extract?, columns:
                [{name, label, labels?, format}]} makes the step's table an
                output: the title ({grouping} stands for a per_grouping step's
                dimensions) and the labels in English, titles and labels
                {hu, da, de} the method's own wording in the other report
                languages (the report translates what has none), the columns
                in the order shown (a column the table lacks, e.g. another
                grouping's key, is left out; a column not listed is a helper
                and is hidden).
                role: main (the default; the document shows it) or detail
                (the item level behind the main tables: the workbook holds
                it, the document lists it). brief: the columns a document
                shows of a wide table (the workbook has all of them).
                extract {by, order: asc|desc, abs}: the rows a document shows
                first of a long table (e.g. the largest changes); without
                it, the table's own order.
                Formats (FORMATS): text, code (a value the report
                translates), date, integer, amount (2 decimals unless every
                value is whole), flag (1 or 0), number:N, percent:N (N
                decimals; a percent is stored as a fraction)
    checks      [{name, rule, sql, stop}]: a query returning the rows that
                break the rule; with stop, a broken rule stops the recipe

Stdlib only.
"""
import difflib
import json
import re
import unicodedata

from tablestore import ROW_COLUMN, TableError, clean_name

NUM_PREDICT = 3072
MAX_GROUPINGS = 8
CHECK_SAMPLE_ROWS = 5
COLUMN_CUTOFF = 0.85
TYPES = ("text", "number", "date")
SOURCE_COLUMN, ROW_OF_SOURCE = "src", "src_row"

DONE = "done"
NOT_FITTING = "not_fitting"
INVALID = "invalid"
MISSING = "missing"
FAILED = "failed"
UNDECIDED = "undecided"
MAX_QUESTION = 600
DERIVE_PICKS = ("earlier", "later", "only")
MAX_DERIVE_VALUES = 20

FORMATS = ("text", "code", "date", "integer", "amount", "flag", "number:N", "percent:N")
_FORMAT = re.compile(r"^(?:text|code|date|integer|amount|flag|number:[0-6]|percent:[0-4])$")
MAX_LABEL = 80
LABEL_LANGS = ("hu", "da", "de")    # the report's languages besides English
ROLE_MAIN, ROLE_DETAIL = "main", "detail"
ROLES = (ROLE_MAIN, ROLE_DETAIL)

_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_PLACEHOLDER = re.compile(r"\{(p:)?([a-z][a-z0-9_]*)\}")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$")

BINDER = (
    "You bind the inputs of a tested calculation method to the tables of a work pack. The "
    "method's SQL is written and tested; the engine runs it on the columns you name. You "
    "compute nothing and write no SQL.\n"
    "How to bind:\n"
    "- First decide whether the request asks for the calculation this method does. If it "
    "does not, reply with fits false and nothing else.\n"
    "- For each input give the tables that hold its rows. An input that allows several "
    "tables (e.g. one export per period, one price list per supplier) takes each of them as "
    "a source of its own.\n"
    "- For each role of a source give the column that holds it, as the table lists it. When "
    "the table holds a role for all its rows in its title, sheet, file name or in a "
    "document (the period of a monthly export, the supplier of a supplier's price list, "
    "the currency of a rate column), give it as {\"value\": \"<as written there>\"}. A "
    "number given as a value must be written in the request, the pack or a document.\n"
    "- A wide table holds a role in several columns, one per period, currency or other "
    "key (e.g. one amount column per month). Bind it once per such column: the same table "
    "as a source of its own each time, that column for the figure and its key as a "
    "{\"value\"} (read from the column name or its header).\n"
    "- For each source, read the part of the documents about it (its title, sheet, or the "
    "name it holds as a value): a rate, date or other figure stated there for the whole "
    "source is that source's {\"value\"}; sources may differ.\n"
    "- A role no column or text holds is null. A required role or input the pack lacks: "
    "list it under missing. Never stand in another column, a value you worked out, or an "
    "assumption for a missing input: the engine stops and reports it.\n"
    "- Give each parameter as the request or the documents write it; a parameter with "
    "choices takes one of them.\n"
    "Reply with one JSON object only:\n"
    '{"fits": true, "why": "<one sentence>", '
    '"inputs": {"<input>": [{"table": "<table>", "columns": {"<role>": "<column>", '
    '"<role>": {"value": "<value>"}, "<role>": null}}]}, '
    '"parameters": {"<name>": "<value>"}, {groupings_json}'
    '"missing": ["<input.role the pack lacks>"]}'
)
BINDER_GROUPINGS_JSON = '"groupings": [["<dimension>", "<dimension>"]], '


class RecipeError(ValueError):
    """The recipe in a method file is malformed."""


class BindingError(ValueError):
    """The binder's reply cannot be read at all; the message is shown to the model."""


class RunError(Exception):
    """A step of the recipe failed on the bound data."""


def fold(text):
    text = unicodedata.normalize("NFKD", str(text if text is not None else ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.casefold()).strip()


# -- the recipe -------------------------------------------------------------------

def _name(value, what, origin):
    name = str(value or "").strip()
    if not _ID.match(name):
        raise RecipeError("%s: %s must be a short snake_case name" % (origin, what))
    return name


def _text(value, what, origin):
    text = str(value or "").strip()
    if not text:
        raise RecipeError("%s: %s needs a meaning" % (origin, what))
    return text[:600]


def _sql(value):
    """A query written as one text or as a list of lines."""
    if isinstance(value, list) and all(isinstance(line, str) for line in value):
        value = "\n".join(value)
    return str(value or "").strip() if isinstance(value, str) else ""


class Recipe:
    def __init__(self, data, origin="recipe"):
        if not isinstance(data, dict):
            raise RecipeError("%s: the recipe is not an object" % origin)
        self.prefix = _name(data.get("prefix"), "prefix", origin)
        self.inputs = [self._input(item, origin) for item in data.get("inputs") or []]
        if not self.inputs:
            raise RecipeError("%s: the recipe has no inputs" % origin)
        names = [item["name"] for item in self.inputs]
        self.parameters = [self._parameter(item, origin) for item in data.get("parameters") or []]
        for parameter in self.parameters:
            if "derive" in parameter:
                parameter["derive"] = self._derive(parameter, origin)
        self.groupings = self._groupings(data.get("groupings"), origin)
        self.steps = []
        for item in data.get("steps") or []:
            if not isinstance(item, dict):
                raise RecipeError("%s: a step is not an object" % origin)
            step = {"name": _name(item.get("name"), "a step's name", origin),
                    "meaning": _text(item.get("meaning"), "step %s" % item.get("name"), origin),
                    "sql": _sql(item.get("sql")),
                    "per_grouping": item.get("per_grouping") is True,
                    "output": self._output(item.get("output"), item.get("name"), origin)}
            if not step["sql"]:
                raise RecipeError("%s: step %s has no sql" % (origin, step["name"]))
            if step["per_grouping"] and not self.groupings:
                raise RecipeError("%s: step %s runs per grouping, but the recipe has no "
                                  "groupings" % (origin, step["name"]))
            self._placeholders(step["sql"], names, step["per_grouping"], origin, step["name"])
            names.append(step["name"])
            self.steps.append(step)
        if not self.steps:
            raise RecipeError("%s: the recipe has no steps" % origin)
        self.checks = []
        for item in data.get("checks") or []:
            if not isinstance(item, dict):
                raise RecipeError("%s: a check is not an object" % origin)
            check = {"name": _name(item.get("name"), "a check's name", origin),
                     "rule": _text(item.get("rule"), "check %s" % item.get("name"), origin),
                     "sql": _sql(item.get("sql")), "stop": item.get("stop") is True}
            if not check["sql"]:
                raise RecipeError("%s: check %s has no sql" % (origin, check["name"]))
            self._placeholders(check["sql"], names, False, origin, check["name"])
            self.checks.append(check)
        if len(set(names)) != len(names):
            raise RecipeError("%s: an input or step name is used twice" % origin)

    def _input(self, item, origin):
        if not isinstance(item, dict):
            raise RecipeError("%s: an input is not an object" % origin)
        name = _name(item.get("name"), "an input's name", origin)
        roles = []
        for role in item.get("roles") or []:
            if not isinstance(role, dict):
                raise RecipeError("%s: a role of %s is not an object" % (origin, name))
            kind = str(role.get("type") or "text")
            if kind not in TYPES:
                raise RecipeError("%s: role type must be one of %s" % (origin, ", ".join(TYPES)))
            role_name = _name(role.get("name"), "a role's name", origin)
            if role_name in (SOURCE_COLUMN, ROW_OF_SOURCE):
                raise RecipeError("%s: %s is the engine's own column" % (origin, role_name))
            roles.append({"name": role_name, "type": kind,
                          "meaning": _text(role.get("meaning"), "role %s" % role_name, origin),
                          "required": role.get("required") is True,
                          "decisive": role.get("decisive") is True})
        if not roles or len({role["name"] for role in roles}) != len(roles):
            raise RecipeError("%s: input %s needs roles with distinct names" % (origin, name))
        at_least = []
        for group in item.get("at_least") or []:
            members = list(group.get("roles") or []) if isinstance(group, dict) else []
            count = group.get("count", 1) if isinstance(group, dict) else 0
            if not members or any(member not in {role["name"] for role in roles}
                                  for member in members) or \
                    not isinstance(count, int) or not 1 <= count <= len(members):
                raise RecipeError("%s: at_least of %s names unknown roles" % (origin, name))
            at_least.append({"roles": members, "count": count})
        return {"name": name, "meaning": _text(item.get("meaning"), "input %s" % name, origin),
                "many": item.get("many") is True, "required": item.get("required") is True,
                "roles": roles, "at_least": at_least}

    def _output(self, item, step, origin):
        if item is None:
            return None
        where = "%s: the output of step %s" % (origin, step)
        if not isinstance(item, dict):
            raise RecipeError("%s is not an object" % where)
        parameters = {parameter["name"] for parameter in self.parameters}

        def text(value, what):
            value = str(value or "").strip()
            if not value or len(value) > MAX_LABEL:
                raise RecipeError("%s needs a short %s" % (where, what))
            for is_parameter, name in _PLACEHOLDER.findall(value):
                if name != "grouping" and not (is_parameter and name in parameters):
                    raise RecipeError("%s: %s names {%s%s}, which is not a parameter" %
                                      (where, what, is_parameter, name))
            return value
        def translations(value, what):
            if value is None:
                return {}
            if not isinstance(value, dict) or any(lang not in LABEL_LANGS for lang in value):
                raise RecipeError("%s: %s must be keyed by %s" %
                                  (where, what, ", ".join(LABEL_LANGS)))
            return {lang: text(value[lang], "%s (%s)" % (what, lang)) for lang in value}
        title = text(item.get("title"), "title")
        columns = []
        for column in item.get("columns") or []:
            if not isinstance(column, dict):
                raise RecipeError("%s: a column is not an object" % where)
            name = _name(column.get("name"), "an output column's name", origin)
            label = text(column.get("label"), "label of column %s" % name)
            kind = str(column.get("format") or "text")
            if not _FORMAT.match(kind):
                raise RecipeError("%s: the format of %s must be one of %s" %
                                  (where, name, ", ".join(FORMATS)))
            columns.append({"name": name, "label": label, "format": kind,
                            "labels": translations(column.get("labels"),
                                                   "labels of column %s" % name)})
        names = [column["name"] for column in columns]
        if not columns or len(set(names)) != len(columns):
            raise RecipeError("%s needs columns with distinct names" % where)
        role = item.get("role", ROLE_MAIN)
        if role not in ROLES:
            raise RecipeError("%s: role must be one of %s" % (where, ", ".join(ROLES)))
        brief = item.get("brief")
        if brief is not None and (not isinstance(brief, list) or not brief or
                                  any(name not in names for name in brief)):
            raise RecipeError("%s: brief must list some of its columns" % where)
        extract = item.get("extract")
        if extract is not None:
            numeric = {column["name"] for column in columns
                       if column["format"] not in ("text", "code", "date")}
            if not isinstance(extract, dict) or extract.get("by") not in numeric or \
                    extract.get("order", "desc") not in ("asc", "desc") or \
                    not isinstance(extract.get("abs", False), bool):
                raise RecipeError("%s: extract needs a number column by, order asc or desc "
                                  "and abs true or false" % where)
            extract = {"by": extract["by"], "order": extract.get("order", "desc"),
                       "abs": extract.get("abs", False)}
        return {"title": title, "titles": translations(item.get("titles"), "titles"),
                "columns": columns, "role": role, "brief": list(brief) if brief else None,
                "extract": extract}

    @staticmethod
    def _parameter(item, origin):
        if not isinstance(item, dict):
            raise RecipeError("%s: a parameter is not an object" % origin)
        name = _name(item.get("name"), "a parameter's name", origin)
        kind = str(item.get("type") or "text")
        if kind not in TYPES:
            raise RecipeError("%s: parameter type must be one of %s" % (origin, ", ".join(TYPES)))
        choices = item.get("choices")
        if choices is not None and (not isinstance(choices, list) or not choices or
                                    not all(isinstance(c, str) and c for c in choices)):
            raise RecipeError("%s: choices of %s must be texts" % (origin, name))
        wording = item.get("choice_labels") or {}
        if not isinstance(wording, dict) or (wording and not choices) or any(
                choice not in choices or not isinstance(labels, dict) or any(
                    lang not in LABEL_LANGS or not isinstance(value, str) or
                    not value.strip() or len(value) > MAX_LABEL
                    for lang, value in labels.items())
                for choice, labels in wording.items()):
            raise RecipeError("%s: choice_labels of %s must name its choices, each with short "
                              "texts keyed by %s" % (origin, name, ", ".join(LABEL_LANGS)))
        parameter = {"name": name, "type": kind,
                     "meaning": _text(item.get("meaning"), "parameter %s" % name, origin),
                     "required": item.get("required") is True, "choices": choices,
                     "choice_labels": {choice: {lang: value.strip()
                                                for lang, value in labels.items()}
                                       for choice, labels in wording.items()}}
        if "default" in item:
            parameter["default"] = item["default"]
        if "derive" in item:
            parameter["derive"] = item["derive"]
        return parameter

    def _derive(self, parameter, origin):
        """{from: (input, role), except: (input, role) | None, pick} of a parameter's derive."""
        spec = parameter["derive"]
        where = "%s: derive of parameter %s" % (origin, parameter["name"])

        def role(value):
            input_name, _, role_name = str(value or "").partition(".")
            item = self.input(input_name)
            if not item or role_name not in {r["name"] for r in item["roles"]}:
                raise RecipeError("%s must name an input.role" % where)
            return input_name, role_name
        if not isinstance(spec, dict) or spec.get("pick") not in DERIVE_PICKS:
            raise RecipeError("%s needs pick: %s" % (where, ", ".join(DERIVE_PICKS)))
        if parameter["type"] != "text" or parameter["choices"]:
            raise RecipeError("%s: only a text parameter without choices is derived" % where)
        return {"from": role(spec.get("from")), "pick": spec["pick"],
                "except": role(spec["except"]) if spec.get("except") else None}

    def _groupings(self, data, origin):
        if data is None:
            return None
        dimensions = data.get("dimensions") if isinstance(data, dict) else None
        if not isinstance(dimensions, dict) or not dimensions:
            raise RecipeError("%s: groupings need dimensions" % origin)
        found = {}
        for name, spec in dimensions.items():
            _name(name, "a dimension", origin)
            columns = str((spec or {}).get("columns") or "").strip()
            role = str((spec or {}).get("role") or "")
            input_name, _, role_name = role.partition(".")
            known = [item for item in self.inputs if item["name"] == input_name]
            if not re.match(r"^[a-z_][a-z0-9_]*(\s*,\s*[a-z_][a-z0-9_]*)*$", columns) or \
                    not known or role_name not in {r["name"] for r in known[0]["roles"]}:
                raise RecipeError("%s: dimension %s needs columns and an input.role" %
                                  (origin, name))
            labels = (spec or {}).get("labels") or {}
            if not isinstance(labels, dict) or any(
                    lang not in LABEL_LANGS or not isinstance(value, str) or not value.strip()
                    or len(value) > MAX_LABEL for lang, value in labels.items()):
                raise RecipeError("%s: the labels of dimension %s must be short texts keyed "
                                  "by %s" % (origin, name, ", ".join(LABEL_LANGS)))
            found[name] = {"columns": columns, "input": input_name, "role": role_name,
                           "labels": {lang: value.strip() for lang, value in labels.items()}}
        top = data.get("max", MAX_GROUPINGS)
        return {"meaning": _text(data.get("meaning"), "groupings", origin),
                "max": max(1, min(MAX_GROUPINGS, int(top) if isinstance(top, int) else 1)),
                "dimensions": found}

    def _placeholders(self, sql, names, per_grouping, origin, where):
        parameters = {item["name"] for item in self.parameters}
        for is_parameter, name in _PLACEHOLDER.findall(sql):
            if is_parameter:
                ok = name in parameters
            elif name == "keys":
                ok = per_grouping
            else:
                ok = name in names
            if not ok:
                raise RecipeError("%s: %s names {%s%s}, which is not defined before it" %
                                  (origin, where, is_parameter, name))

    def input(self, name):
        return next((item for item in self.inputs if item["name"] == name), None)

    def text(self):
        """The inputs, parameters and groupings, for the binder."""
        lines = ["INPUTS TO BIND:"]
        for item in self.inputs:
            lines.append("- %s (%s; %s): %s" % (
                item["name"], "required" if item["required"] else "optional",
                "several tables allowed" if item["many"] else "one table", item["meaning"]))
            for role in item["roles"]:
                lines.append("  - %s (%s, %s): %s" % (
                    role["name"], role["type"], "required" if role["required"] else
                    "optional, but it decides the figures: give it for every source"
                    if role["decisive"] else "optional", role["meaning"]))
            for group in item["at_least"]:
                lines.append("  at least %d of: %s" % (group["count"], ", ".join(group["roles"])))
        if self.parameters:
            lines.append("PARAMETERS:")
            for item in self.parameters:
                extra = []
                if item["choices"]:
                    extra.append("one of: %s" % ", ".join(item["choices"]))
                if "default" in item:
                    extra.append("default: %s" % item["default"])
                lines.append("- %s (%s, %s%s): %s" % (
                    item["name"], item["type"], "required" if item["required"] else "optional",
                    "; " + "; ".join(extra) if extra else "", item["meaning"]))
        if self.groupings:
            lines += ["GROUPINGS: %s Each grouping is a list of these dimensions: %s; at most %d "
                      "groupings." % (self.groupings["meaning"],
                                      ", ".join(self.groupings["dimensions"]),
                                      self.groupings["max"])]
        return "\n".join(lines)


def parse(data, origin="recipe"):
    return Recipe(data, origin)


def binder_system(recipe):
    return BINDER.replace("{groupings_json}", BINDER_GROUPINGS_JSON if recipe.groupings else "")


def binder_prompt(context, method):
    return "%s\n\nMETHOD TO BIND:\n%s\n\n%s\n\nBIND THE INPUTS OF METHOD %s." % (
        context, method.text(), method.recipe.text(), method.id)


# -- the binding ------------------------------------------------------------------

def _json_object(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise BindingError("the reply is not a JSON object")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as e:
        raise BindingError("the reply is not valid JSON (%s)" % e)
    if not isinstance(data, dict):
        raise BindingError("the reply is not a JSON object")
    return data


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if value == value and abs(value) != float("inf") else None
    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    text = text[:-1] if text.endswith("%") else text
    if re.match(r"^[-+]?\d+,\d+$", text):
        text = text.replace(",", ".")
    try:
        return float(text) if re.match(r"^[-+]?(\d+\.?\d*|\.\d+)$", text) else None
    except ValueError:
        return None


def _number_forms(value):
    forms = set()
    for number in (value, value * 100):
        if float(number).is_integer():
            forms.add(str(int(number)))
            continue
        text = ("%.10f" % number).rstrip("0").rstrip(".")
        forms.update((text, text.replace(".", ",")))
    return forms


class Corpus:
    """The texts a value must be written in: the request, the parameters, the pack's
    description, the documents and the tables' headers and titles."""

    def __init__(self, texts):
        self.folded = fold(" \n ".join(str(text or "") for text in texts))

    def has_text(self, value):
        folded = fold(value)
        if not folded:
            return False
        if folded in self.folded:
            return True
        date = _ISO_DATE.match(folded)
        # a date may be written out in words ("2026. január 1-jétől"): its year must be there
        return bool(date) and date.group(1) in self.folded

    def has_number(self, value):
        if value in (0, 1):
            return True
        return any(re.search(r"(?<![\d.,])%s(?![\d])" % re.escape(form), self.folded)
                   for form in _number_forms(value))


class Binding:
    def __init__(self):
        self.fits = True
        self.why = ""
        self.inputs = {}
        self.parameters = {}
        self.groupings = []
        self.missing = []
        self.errors = []
        self.role_errors = []
        self.lacking = []       # required roles and inputs left unbound
        self.broken = []        # required roles and inputs bound wrongly
        self.dropped = []       # sources that bound none of their input's required roles
        self.questions = {}     # input.role: the binder's question to the user
        self.moved = []         # what the reply put one level off, moved where it belongs
        self.absent = []        # the reply's top-level keys it lacks (inputs, parameters...)
        self.derived = {}       # parameters the binder left out, read from the bound inputs

    def problems(self):
        return bool(self.errors or self.role_errors or self.lacking)

    def record(self):
        def shown(spec):
            if spec is None:
                return None
            return spec[1] if spec[0] == "column" else {"value": spec[1]}
        return {"fits": self.fits, "why": self.why,
                "inputs": {name: [{"table": source["table"],
                                   "columns": {role: shown(spec)
                                               for role, spec in source["columns"].items()}}
                                  for source in sources]
                           for name, sources in self.inputs.items()},
                "parameters": dict(self.parameters), "groupings": [list(g) for g in self.groupings],
                "missing": list(self.missing), "lacking": list(self.lacking + self.broken),
                "dropped": list(self.dropped), "questions": dict(self.questions),
                "moved": list(self.moved), "absent": list(self.absent),
                "derived": dict(self.derived),
                "errors": list(self.errors + self.role_errors)}


def _tables(store, exclude=()):
    # a table's summary rows (R-K2) are not records a recipe computes from
    return {entry["name"]: entry for entry in store.catalog()
            if entry["kind"] == "source" and entry["name"] not in exclude
            and not entry.get("summary_of")}


def _resolve_table(name, tables):
    name = str(name or "").strip()
    if name in tables:
        return name
    cleaned = clean_name(name, "")
    if cleaned in tables:
        return cleaned
    near = difflib.get_close_matches(cleaned, list(tables), n=2, cutoff=COLUMN_CUTOFF)
    return near[0] if len(near) == 1 else None


def _resolve_column(name, entry):
    name = str(name or "").strip()
    columns = {ROW_COLUMN: "number"}
    originals = {}
    for column in entry["columns"]:
        columns[column["name"]] = column["type"]
        if column.get("original"):
            originals[fold(column["original"])] = column["name"]
    if name in columns:
        return name, columns[name]
    if fold(name) in originals:
        found = originals[fold(name)]
        return found, columns[found]
    cleaned = clean_name(name.rpartition(".")[2], "")
    if cleaned in columns:
        return cleaned, columns[cleaned]
    near = difflib.get_close_matches(cleaned, list(columns), n=2, cutoff=COLUMN_CUTOFF)
    if len(near) == 1:
        return near[0], columns[near[0]]
    return None, None


def _column_list(entry):
    return ", ".join("%s (%s)" % (column["name"], column["type"]) for column in entry["columns"])


def _role_spec(raw, role, entry, corpus, where, binding):
    """("column", name) or ("value", value) of a role, or None; a problem goes to the
    binding's errors."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, dict):
        if "value" not in raw:
            raw = raw.get("column")
            if raw is None:
                return None
        else:
            value = raw["value"]
            if value is None or (isinstance(value, str) and not value.strip()):
                return None
            if role["type"] == "number":
                number = _number(value)
                if number is None:
                    binding.role_errors.append("%s: the value %r is not a number" % (where, value))
                    return None
                if not corpus.has_number(number):
                    binding.role_errors.append(
                        "%s: the value %s is not written in the request, the pack or a document; "
                        "bind a column or give the value as it is written" % (where, value))
                    return None
                return ("value", int(number) if float(number).is_integer() else number)
            text = str(value).strip()[:200]
            if role["type"] == "date" and not _ISO_DATE.match(text):
                binding.role_errors.append("%s: give the date %r as YYYY-MM-DD" % (where, text))
                return None
            if not corpus.has_text(text):
                binding.role_errors.append(
                    "%s: the value %r is not written in the request, the pack or a document"
                    % (where, text))
                return None
            return ("value", text)
    if not isinstance(raw, str):
        binding.role_errors.append("%s: give a column name, {\"value\": ...} or null" % where)
        return None
    column, kind = _resolve_column(raw, entry)
    if column is None:
        binding.role_errors.append("%s: table %s has no column %s; its columns: %s"
                                   % (where, entry["name"], raw, _column_list(entry)))
        return None
    if role["type"] == "number" and kind not in ("number",):
        binding.role_errors.append("%s: column %s holds %s, not numbers" % (where, column, kind))
        return None
    return ("column", column)


def _placed(data, recipe):
    """The reply with what it put one level off moved where it belongs: an input of the
    recipe beside "inputs" instead of in it, a parameter beside "parameters" or in
    "inputs", the parameters, groupings or missing list inside "inputs". Returns (data,
    the moved names, the keys the reply still lacks)."""
    data = dict(data)
    inputs = dict(data["inputs"]) if isinstance(data.get("inputs"), dict) else {}
    moved = []
    for key in ("parameters", "groupings", "missing"):
        if key not in data and key in inputs and \
                key not in {item["name"] for item in recipe.inputs}:
            data[key] = inputs.pop(key)
            moved.append(key)
    for item in recipe.inputs:
        if item["name"] not in inputs and item["name"] in data:
            inputs[item["name"]] = data.pop(item["name"])
            moved.append(item["name"])
    data["inputs"] = inputs
    if recipe.parameters:
        parameters = dict(data["parameters"]) if isinstance(data.get("parameters"), dict) \
            else {}
        for item in recipe.parameters:
            name = item["name"]
            for place in (data, inputs):
                if name not in parameters and name in place and \
                        name not in {item["name"] for item in recipe.inputs}:
                    parameters[name] = place.pop(name)
                    moved.append(name)
        if parameters or "parameters" in data:
            data["parameters"] = parameters
    absent = [key for key, lacks in (("inputs", not inputs),
                                     ("parameters", recipe.parameters and
                                      "parameters" not in data),
                                     ("groupings", recipe.groupings and
                                      "groupings" not in data)) if lacks]
    return data, moved, absent


def _role_values(binding, store, where):
    """The distinct values (as written, first form kept) an input.role holds over the
    binding's sources: a {"value"} as given, a column's non-empty values; a source that
    leaves the role null adds none. None when they are too many to pick from."""
    input_name, role_name = where
    found = {}
    for source in binding.inputs.get(input_name) or []:
        spec = source["columns"].get(role_name)
        if spec is None:
            continue
        if spec[0] == "value":
            values = [spec[1]]
        else:
            try:
                table = store.table(source["table"])
            except TableError:
                return None
            index = table["columns"].index(spec[1]) if spec[1] in table["columns"] else None
            if index is None:
                return None
            values = [row[index] for row in table["rows"]]
        for value in values:
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            text = str(value).strip() if value is not None else ""
            if text:
                found.setdefault(fold(text), text)
            if len(found) > MAX_DERIVE_VALUES:
                return None
    return found


def _derived(derive, binding, store):
    """W10: a parameter the binder left out, read from what it bound (the recipe's derive):
    "earlier"/"later" of exactly two values of one shape (2026-09, 2026-10), "only" of
    exactly one value (the values of `except` left out). None when it is not that
    plain: the parameter is then missing, as before."""
    values = _role_values(binding, store, derive["from"])
    if values is None:
        return None
    if derive["except"]:
        others = _role_values(binding, store, derive["except"])
        if others is None:
            return None
        values = {key: text for key, text in values.items() if key not in others}
    if derive["pick"] == "only":
        return next(iter(values.values())) if len(values) == 1 else None
    if len(values) != 2:
        return None
    first, second = values
    if re.sub(r"\d", "9", first) != re.sub(r"\d", "9", second) or not re.search(r"\d", first):
        return None
    ordered = [values[key] for key in sorted(values)]
    return ordered[0] if derive["pick"] == "earlier" else ordered[1]


def parse_binding(text, recipe, store, corpus, exclude=()):
    """The binder's reply checked against the store's tables (but the `exclude`d task
    tables): a Binding whose errors, role_errors and missing say what cannot be used.
    Raises BindingError when the reply is not a JSON object."""
    data = _json_object(text)
    binding = Binding()
    binding.why = str(data.get("why") or "").strip()[:600]
    if data.get("fits") is False:
        binding.fits = False
        return binding
    data, binding.moved, binding.absent = _placed(data, recipe)
    binding.missing = [str(item).strip()[:200] for item in data.get("missing") or []
                       if isinstance(item, (str, int, float)) and str(item).strip()][:20] \
        if isinstance(data.get("missing"), list) else []
    raw_questions = data.get("questions") if isinstance(data.get("questions"), dict) else {}
    binding.questions = {str(where).strip()[:200]: str(text).strip()[:MAX_QUESTION]
                         for where, text in list(raw_questions.items())[:20]
                         if isinstance(text, str) and text.strip() and str(where).strip()}
    tables = _tables(store, exclude)
    raw_inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    lacking = []
    for item in recipe.inputs:
        raw = raw_inputs.get(item["name"])
        if isinstance(raw, dict):
            raw = [raw]
        raw = [source for source in raw or [] if isinstance(source, dict) and source.get("table")]
        if len(raw) > 1 and not item["many"]:
            binding.role_errors.append("%s: give one table only" % item["name"])
            raw = raw[:1]
        sources, empty = [], []
        key_roles = {role["name"] for role in item["roles"] if role["required"]} | \
            {name for group in item["at_least"] for name in group["roles"]}
        for index, source in enumerate(raw, 1):
            table = _resolve_table(source.get("table"), tables)
            if table is None:
                made = clean_name(str(source.get("table") or ""), "") in \
                    {clean_name(str(name), "") for name in exclude}
                binding.role_errors.append(
                    ("%s: %s is a table this task made, not a source; bind a source table or, "
                     "when none holds the input, leave it out; the tables: %s" if made else
                     "%s: there is no table %s; the tables: %s") % (
                        item["name"], source.get("table"), ", ".join(tables)))
                continue
            entry = tables[table]
            columns = source.get("columns") if isinstance(source.get("columns"), dict) else {}
            specs, source_lacking, errors_before = {}, [], len(binding.role_errors)
            for role in item["roles"]:
                where = "%s.%s (%s)" % (item["name"], role["name"], table)
                specs[role["name"]] = _role_spec(columns.get(role["name"]), role, entry, corpus,
                                                 where, binding)
                if role["required"] and specs[role["name"]] is None:
                    (binding.broken if any(error.startswith(where)
                                           for error in binding.role_errors)
                     else source_lacking).append(where)
            for group in item["at_least"]:
                bound = [name for name in group["roles"] if specs.get(name) is not None]
                if len(bound) < group["count"]:
                    source_lacking.append("%s: at least %d of %s (%s)" % (
                        item["name"], group["count"], ", ".join(group["roles"]), table))
            if key_roles and len(binding.role_errors) == errors_before and \
                    all(specs.get(name) is None for name in key_roles):
                empty.append((table, specs, source_lacking))
                continue
            lacking += source_lacking
            sources.append({"table": table, "columns": specs})
        for table, specs, source_lacking in empty:
            if sources:
                # a table holding none of the input's rows, added for an optional role
                binding.dropped.append("%s (%s)" % (item["name"], table))
            else:
                lacking += source_lacking
                sources.append({"table": table, "columns": specs})
        if item["required"] and not sources:
            (binding.broken if any(error.startswith(item["name"])
                                   for error in binding.role_errors)
             else lacking).append("%s (no table holds it)" % item["name"])
        binding.inputs[item["name"]] = sources
    raw_params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
    for item in recipe.parameters:
        value = raw_params.get(item["name"])
        if (value is None or (isinstance(value, str) and not value.strip())) and \
                item.get("derive"):
            value = _derived(item["derive"], binding, store)
            if value is not None:
                binding.derived[item["name"]] = value
                binding.parameters[item["name"]] = value
                continue
        if value is None or (isinstance(value, str) and not value.strip()):
            value = item.get("default")
        if value is None:
            if item["required"]:
                binding.errors.append("parameter %s: required, but no value was given; it is "
                                      "%s" % (item["name"], item.get("meaning") or "in the request"))
            binding.parameters[item["name"]] = None
            continue
        if item["choices"]:
            chosen = next((choice for choice in item["choices"] if fold(choice) == fold(value)),
                          None)
            if chosen is None:
                binding.errors.append("parameter %s: %r is not one of %s" % (
                    item["name"], value, ", ".join(item["choices"])))
            binding.parameters[item["name"]] = chosen
            continue
        if item["type"] == "number":
            number = _number(value)
            if number is None or not corpus.has_number(number):
                binding.errors.append("parameter %s: %r is not a number written in the request, "
                                      "the pack or a document" % (item["name"], value))
                number = None
            binding.parameters[item["name"]] = number
            continue
        text = str(value).strip()[:200]
        if value != item.get("default") and not corpus.has_text(text):
            binding.errors.append("parameter %s: %r is not written in the request, the pack or "
                                  "a document" % (item["name"], text))
            text = None
        binding.parameters[item["name"]] = text
    if recipe.groupings:
        dimensions = recipe.groupings["dimensions"]
        raw_groupings = data.get("groupings") if isinstance(data.get("groupings"), list) else []
        for raw in raw_groupings:
            names = [fold(name).replace(" ", "_") for name in
                     (raw if isinstance(raw, list) else [raw]) if isinstance(name, str)]
            unknown = [name for name in names if name not in dimensions]
            if unknown or not names:
                binding.errors.append("grouping %s: the dimensions are %s" % (
                    json.dumps(raw, ensure_ascii=False), ", ".join(dimensions)))
                continue
            names = list(dict.fromkeys(names))
            unbound = [name for name in names if not any(
                source["columns"].get(dimensions[name]["role"]) is not None
                for source in binding.inputs.get(dimensions[name]["input"]) or [])]
            if unbound:
                binding.errors.append("grouping %s: %s is not bound" % (
                    ", ".join(names), ", ".join("%s.%s" % (dimensions[name]["input"],
                                                           dimensions[name]["role"])
                                                for name in unbound)))
                continue
            if names not in binding.groupings:
                binding.groupings.append(names)
        if not binding.groupings and not binding.errors:
            binding.errors.append("groupings: choose the breakdowns the request asks for")
        binding.groupings = binding.groupings[:recipe.groupings["max"]]
    binding.lacking = lacking
    return binding


# -- running ----------------------------------------------------------------------

def _literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(int(value)) if float(value).is_integer() else repr(float(value))
    return "'%s'" % str(value).replace("'", "''")


def input_sql(item, sources):
    """One SELECT that brings the input's sources to its roles: src (the source's
    number), src_row (its _row), then a column per role."""
    roles = item["roles"]
    if not sources:
        return "SELECT %s WHERE 0" % ", ".join(
            ["NULL AS %s" % SOURCE_COLUMN, "NULL AS %s" % ROW_OF_SOURCE] +
            ["NULL AS %s" % role["name"] for role in roles])
    parts = []
    for index, source in enumerate(sources, 1):
        columns = ["%d AS %s" % (index, SOURCE_COLUMN), "%s AS %s" % (ROW_COLUMN, ROW_OF_SOURCE)]
        for role in roles:
            spec = source["columns"].get(role["name"])
            if spec is None:
                expression = "NULL"
            elif spec[0] == "column":
                expression = spec[1]
            else:
                expression = _literal(spec[1])
            if role["type"] == "text" and spec is not None:
                # identifiers compare as text even when a column holds numbers
                expression = "CAST(%s AS TEXT)" % expression
            columns.append("%s AS %s" % (expression, role["name"]))
        parts.append("SELECT %s FROM %s" % (", ".join(columns), source["table"]))
    return "\nUNION ALL\n".join(parts)


def _label(text, parameters, grouping=""):
    """An output's title or label with its {p:name} and {grouping}; a placeholder with no
    value leaves no empty brackets behind."""
    def replace(match):
        is_parameter, name = match.groups()
        if not is_parameter:
            return grouping
        value = parameters.get(name)
        return "" if value is None else str(value)
    text = _PLACEHOLDER.sub(replace, text)
    return re.sub(r"\s{2,}", " ", re.sub(r"\(\s*\)", "", text)).strip()


def _render(sql, tables, parameters, keys=None):
    def replace(match):
        is_parameter, name = match.groups()
        if is_parameter:
            return _literal(parameters.get(name))
        if name == "keys":
            return keys
        return tables[name]
    return _PLACEHOLDER.sub(replace, sql)


class Run:
    """The recipe's tables computed on a binding; `steps` and `checks` describe them."""

    def __init__(self, recipe, binding, store):
        self.recipe = recipe
        self.binding = binding
        self.store = store
        self.tables = {}        # input or step name -> stored table
        self.created = []
        self.steps = []
        self.checks = []

    def _query(self, name, sql, meaning, grouping=None, is_input=False, step=None):
        record = {"name": name, "meaning": meaning, "sql": sql, "table": None, "rows": None,
                  "error": None, "input": is_input}
        if step:
            record["step"] = step
        if grouping:
            record["grouping"] = list(grouping)
        self.steps.append(record)
        try:
            result = self.store.query(sql, name=name)
        except TableError as e:
            record["error"] = str(e)
            raise RunError("%s: %s" % (name, e))
        self.created.append(result["name"])
        record.update(table=result["name"], rows=result["row_count"])
        return result["name"]

    def execute(self):
        """Computes the inputs, the steps and the checks; raises RunError when a query
        fails (the tables made so far are dropped)."""
        prefix = self.recipe.prefix
        params = self.binding.parameters
        try:
            for item in self.recipe.inputs:
                sql = input_sql(item, self.binding.inputs.get(item["name"]) or [])
                self.tables[item["name"]] = self._query("%s_%s" % (prefix, item["name"]), sql,
                                                        item["meaning"], is_input=True)
            for step in self.recipe.steps:
                if not step["per_grouping"]:
                    sql = _render(step["sql"], self.tables, params)
                    self.tables[step["name"]] = self._query(
                        "%s_%s" % (prefix, step["name"]), sql, step["meaning"],
                        step=step["name"])
                    continue
                dimensions = self.recipe.groupings["dimensions"]
                for grouping in self.binding.groupings:
                    keys = ", ".join(dimensions[name]["columns"] for name in grouping)
                    sql = _render(step["sql"], self.tables, params, keys)
                    self._query("%s_%s_%s" % (prefix, step["name"], "_".join(grouping)), sql,
                                "%s (by %s)" % (step["meaning"], ", ".join(grouping)), grouping,
                                step=step["name"])
            for check in self.recipe.checks:
                record = {"name": check["name"], "rule": check["rule"], "stop": check["stop"],
                          "status": None, "table": None, "rows": None, "sample": None,
                          "error": None}
                self.checks.append(record)
                try:
                    result = self.store.query(_render(check["sql"], self.tables, params),
                                              name="%s_check_%s" % (prefix, check["name"]))
                except TableError as e:
                    record.update(status="error", error=str(e))
                    raise RunError("check %s: %s" % (check["name"], e))
                self.created.append(result["name"])
                record.update(table=result["name"],
                              status="failed" if result["row_count"] else "passed",
                              rows=result["row_count"],
                              sample={"columns": result["columns"],
                                      "rows": result["rows"][:CHECK_SAMPLE_ROWS]})
        except RunError:
            self.drop()
            raise
        return self

    def stopping(self):
        return [check for check in self.checks if check["stop"] and check["status"] == "failed"]

    def drop(self):
        for name in reversed(self.created):
            try:
                self.store.drop(name)
            except TableError:
                pass
        self.created = []

    def result_tables(self):
        """The step tables, in order, for the planner (the inputs and the check tables are
        left out)."""
        return [step["table"] for step in self.steps if step["table"] and not step["input"]]

    def outputs(self):
        """The step tables that are outputs of the result, in order: {step, table, title,
        titles, grouping, role, brief, extract, columns: [{name, label, labels, format}]},
        the columns the table has, in the order of the step's output spec. `titles` and
        `labels` hold the method's own Hungarian, Danish and German wording, the
        parameters and the grouping filled in; `brief` the columns of a short view."""
        specs = {step["name"]: step["output"] for step in self.recipe.steps}
        catalog = {entry["name"]: entry for entry in self.store.catalog()}
        dimensions = (self.recipe.groupings or {}).get("dimensions") or {}
        parameters = self.binding.parameters
        worded = {parameter["name"]: parameter.get("choice_labels") or {}
                  for parameter in self.recipe.parameters}

        def values(lang):
            """The parameters as a title or label in `lang` shows them."""
            return {name: (worded.get(name, {}).get(value) or {}).get(lang, value)
                    if isinstance(value, str) else value
                    for name, value in parameters.items()}
        found = []
        for record in self.steps:
            spec = specs.get(record.get("step"))
            if not spec or not record["table"] or record["input"]:
                continue
            present = {column["name"] for column in
                       (catalog.get(record["table"]) or {}).get("columns") or []}
            grouping = record.get("grouping")

            def grouping_text(lang=None):
                return " × ".join(
                    ((dimensions.get(name) or {}).get("labels") or {}).get(lang) or
                    name.replace("_", " ") for name in grouping or [])
            title = _label(spec["title"], parameters, grouping_text())
            titles = {lang: _label(text, values(lang), grouping_text(lang))
                      for lang, text in (spec.get("titles") or {}).items()}
            columns = [dict(column, label=_label(column["label"], parameters),
                            labels={lang: _label(text, values(lang))
                                    for lang, text in (column.get("labels") or {}).items()})
                       for column in spec["columns"] if column["name"] in present]
            names = {column["name"] for column in columns}
            found.append({"step": record["step"], "table": record["table"], "title": title,
                          "titles": titles, "grouping": list(grouping) if grouping else None,
                          "role": spec.get("role") or ROLE_MAIN,
                          "brief": [name for name in spec.get("brief") or [] if name in names]
                          or None,
                          "extract": spec.get("extract") if (spec.get("extract") or {}).get(
                              "by") in names else None,
                          "columns": columns})
        return found


_LANG_NAMES = {"hungarian": "hu", "danish": "da", "german": "de"}


def label_lang(value):
    """'hu', 'da' or 'de' of a language code or name (the Runner's "Hungarian"); '' for
    English or a language the recipes have no wording in."""
    text = str(value or "").strip().lower()
    return text if text in LABEL_LANGS else _LANG_NAMES.get(text, "")


def localized(output, lang):
    """(title, [column labels]) of an output of Run.outputs() in the language `lang` (a
    code or a name): the method's own wording, English where it has none."""
    lang = label_lang(lang)
    title = (output.get("titles") or {}).get(lang) or output["title"]
    return title, [(column.get("labels") or {}).get(lang) or column["label"]
                   for column in output["columns"]]


def checks_feedback(run):
    lines = ["The method's checks of the inputs failed with this binding:"]
    for check in run.stopping():
        lines.append("- %s: %d rows break it, e.g.:" % (check["rule"], check["rows"]))
        sample = check["sample"]
        lines.append("  %s" % " | ".join(sample["columns"]))
        lines += ["  %s" % " | ".join("NULL" if value is None else str(value) for value in row)
                  for row in sample["rows"]]
    lines.append("When the binding is wrong (a wrong table, column or value), reply with the "
                 "corrected binding. When the pack really lacks the data, keep the binding and "
                 "list what is missing under missing. Reply with the whole binding as one JSON "
                 "object.")
    return "\n".join(lines)


def binding_feedback(binding):
    layout = ["your reply has no \"%s\" object at the top level" % key
              for key in binding.absent]
    if binding.moved:
        layout.append("these belong inside \"inputs\" or \"parameters\", not beside them: %s" %
                      ", ".join(binding.moved))
    problems = layout + binding.role_errors + binding.errors + \
        ["%s: required, but not bound" % where for where in binding.lacking]
    return ("Your binding could not be used:\n%s\nCorrect it. A role a table holds in several "
            "columns (one per period, currency or other key) is bound once per column, the same "
            "table as a source of its own each time, with the key as a {\"value\"}. A table "
            "that does not hold an input's rows is not its source: leave it out. A role the "
            "pack really lacks is null and listed under missing. Reply with the whole binding as "
            "one JSON object." % "\n".join("- %s" % problem for problem in problems))


def binding_gaps(binding, recipe=None):
    """What a usable binding leaves out: the inputs with no table, the roles it lists as
    missing and the roles of the `recipe` it leaves null in every source; the binder looks
    at them once more before the engine runs."""
    gaps = ["input %s: no table" % name for name, sources in binding.inputs.items()
            if not sources] + ["%s: listed as missing" % item for item in binding.missing]
    listed = set(binding.missing)
    for item in recipe.inputs if recipe else []:
        sources = binding.inputs.get(item["name"]) or []
        for role in item["roles"] if sources else []:
            where = "%s.%s" % (item["name"], role["name"])
            if where not in listed and \
                    all(source["columns"].get(role["name"]) is None for source in sources):
                gaps.append("%s: left null" % where)
    return gaps


def undecided(binding, recipe):
    """The decisive roles of the `recipe` the binding leaves null, per source:
    [(input, role, table)]. The recipe does not run on them (see the docstring)."""
    found = []
    for item in recipe.inputs:
        for source in binding.inputs.get(item["name"]) or []:
            found += [(item["name"], role["name"], source["table"]) for role in item["roles"]
                      if role["decisive"] and source["columns"].get(role["name"]) is None]
    return found


def undecided_roles(items):
    """The input.role names of undecided() items, in order, once each."""
    return list(dict.fromkeys("%s.%s" % (name, role) for name, role, _ in items))


def undecided_prompt(items, recipe, lang):
    lines = []
    for where in undecided_roles(items):
        input_name, _, role_name = where.partition(".")
        role = next(role for role in recipe.input(input_name)["roles"]
                    if role["name"] == role_name)
        tables = [table for name, role_, table in items if "%s.%s" % (name, role_) == where]
        lines.append("- %s (%s): null in %s" % (where, role["meaning"], ", ".join(tables)))
    return ("These roles decide the method's figures, and your binding leaves them null:\n%s\n"
            "The engine does not compute with them left out. Read the documents and the request "
            "about each of these sources once more (its title, sheet, or the name it holds as a "
            "value) and give what is stated there as a {\"value\"} or a column; when they state "
            "that it has none, give the value the role's meaning names for that case. When they "
            "really do not say it, keep it null and add, for each such role, one short question "
            "to the user in %s that names the sources: \"questions\": {\"<input.role>\": "
            "\"<question>\"}. Reply with the whole binding as one JSON object."
            % ("\n".join(lines), lang))


def _gap_line(gap, recipe, binding):
    """A gap with what the binder needs to look for it: the meaning of the input or role
    and the tables bound for that input."""
    name = gap.split(":", 1)[0].replace("input ", "", 1).strip()
    input_name, _, role_name = name.partition(".")
    item = recipe.input(input_name) if recipe else None
    if not item:
        return "- %s" % gap
    role = next((role for role in item["roles"] if role["name"] == role_name), None)
    meaning = role["meaning"] if role else item["meaning"]
    tables = [source["table"] for source in binding.inputs.get(input_name) or []]
    return "- %s (%s)%s" % (gap, meaning,
                            "; its sources: %s" % ", ".join(tables) if role and tables else "")


def review_prompt(gaps, recipe=None, binding=None):
    lines = [_gap_line(gap, recipe, binding or Binding()) for gap in gaps]
    return ("Before the engine runs, check what your binding leaves out:\n%s\nAn input left "
            "out switches off the method's checks on it: bind every table of the pack that "
            "holds an input's rows, one source per table. A table that holds another input's "
            "rows is not a source of this one: a role no source of the input holds stays "
            "null. For a role of a source, read the "
            "part of the documents and the request about that source (its title, sheet, or the "
            "name it holds as a value): a rate, date or other figure stated there for the "
            "whole source is a {\"value\"} as written there, not missing; when they state that "
            "it has none, give the value the role's meaning names for that case. Sources may "
            "differ: give each its own. Keep what the pack really lacks as it is; never stand "
            "in another column or an assumed value. Reply with the whole binding as one JSON "
            "object." % "\n".join(lines))


def context_lines(method, run, schema_text):
    """The recipe's tables for the planner, the analyst, the controller and the reviewer;
    the outputs are marked IN THE RESULT."""
    lines = ["", "COMPUTED BY METHOD %s v%d (tested SQL; these figures are final. The tables "
             "marked IN THE RESULT are tables of the result already, every row and column as "
             "they are: never copy, filter, rename or round them in a step. Build only the "
             "outputs they do not hold on these tables, and take each figure as it is, sign "
             "included (never abs(), negate or compute it again from the source tables):"
             % (method.id, method.version)]
    binding = run.binding.record()
    for name, sources in binding["inputs"].items():
        for source in sources:
            roles = ", ".join("%s=%s" % (role, json.dumps(spec, ensure_ascii=False)
                                          if isinstance(spec, dict) else spec)
                              for role, spec in source["columns"].items() if spec is not None)
            lines.append("- input %s from %s: %s" % (name, source["table"], roles))
    if binding["parameters"]:
        lines.append("- parameters: %s" % ", ".join(
            "%s=%s" % (name, value) for name, value in binding["parameters"].items()
            if value is not None))
    outputs = {output["table"]: output["title"] for output in run.outputs()}
    for step in run.steps:
        if step["table"] and not step["input"]:
            lines.append("- %s: %s%s" % (step["table"], step["meaning"],
                                         " [IN THE RESULT as the table '%s']" %
                                         outputs[step["table"]]
                                         if step["table"] in outputs else ""))
    for check in run.checks:
        if not check["stop"] and check["status"] == "failed":
            lines.append("- note: %s (%d rows, in table %s)" % (
                check["rule"], check["rows"], check["table"]))
    lines.append(schema_text)
    return lines
