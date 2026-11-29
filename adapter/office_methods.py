"""Method library of the office agent (A5).

A method is a short, versioned description of a tested way to compute a kind
of task (a price-volume bridge, OEE, a three-way invoice match, ...), kept as a
data file in methods/<id>.json:

    id, version          the name the plan and the report use, and its version
    title, when          what it is and when it applies (the planner's catalog)
    triggers             words of a request that suggest it ("a+b" needs both): a
                         hint to the selector, which chooses from the catalog
    parameters           [{name, meaning, default?}] inputs the task must state
    rules                the calculation, in order (planner and analyst)
    outputs              the usual output tables and their columns
    sql                  hints for the table analyst
    recipe               optional: the calculation as tested SQL over named inputs,
                         which the model only binds to the pack's tables
                         (office_recipes.py)
    status               "active" (default) or "trial": a method joins the library
                         only once it has been tried on at least two different
                         data sets; until then it is loaded on request only

The office agent's selector chooses the methods that fit a task from the
catalog of every method, whatever words the request uses (office_agent.py).
The planner sees the catalog and the full text of the chosen methods and names
the methods it follows; the analyst gets their full text. A file that cannot
be read is left out and reported, so a broken method never stops a task.

Stdlib only.
"""
import functools
import json
import os
import re
import unicodedata

import office_recipes

DIRECTORY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "methods")
MAX_TEXT = 600
ACTIVE = "active"
TRIAL = "trial"
_ID = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


class MethodError(ValueError):
    pass


def fold(text):
    """Lower case without accents and with single spaces, for matching words."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _texts(data, key, origin, required=False):
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip()
                                               for item in value):
        raise MethodError("%s: %s must be a list of texts" % (origin, key))
    if required and not value:
        raise MethodError("%s: %s is empty" % (origin, key))
    return [item.strip() for item in value]


class Method:
    def __init__(self, data, origin="method"):
        if not isinstance(data, dict):
            raise MethodError("%s: not a JSON object" % origin)
        self.id = str(data.get("id") or "")
        if not _ID.match(self.id):
            raise MethodError("%s: id must be a short snake_case name" % origin)
        version = data.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise MethodError("%s: version must be a positive integer" % origin)
        self.version = version
        self.status = str(data.get("status") or ACTIVE)
        if self.status not in (ACTIVE, TRIAL):
            raise MethodError("%s: status must be %s or %s" % (origin, ACTIVE, TRIAL))
        self.title = str(data.get("title") or "").strip()[:MAX_TEXT]
        self.when = str(data.get("when") or "").strip()[:MAX_TEXT]
        if not self.title or not self.when:
            raise MethodError("%s: title and when are required" % origin)
        self.triggers = [[fold(part) for part in trigger.split("+") if fold(part)]
                         for trigger in _texts(data, "triggers", origin)]
        self.rules = _texts(data, "rules", origin, required=True)
        self.outputs = _texts(data, "outputs", origin)
        self.sql = _texts(data, "sql", origin)
        self.parameters = []
        for item in data.get("parameters") or []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip() or \
                    not str(item.get("meaning") or "").strip():
                raise MethodError("%s: a parameter needs a name and a meaning" % origin)
            self.parameters.append({key: item[key] for key in ("name", "meaning", "default")
                                    if key in item})
        self.recipe = None
        if data.get("recipe") is not None:
            try:
                self.recipe = office_recipes.parse(data["recipe"], origin)
            except office_recipes.RecipeError as e:
                raise MethodError(str(e))

    def ref(self):
        return {"id": self.id, "version": self.version, "title": self.title}

    def matches(self, folded):
        """Whether the words of `folded` (see fold) suggest this method: every part of
        a trigger starts a word of the text."""
        return any(trigger and all(re.search(r"(?<![0-9a-z])" + re.escape(part), folded)
                                   for part in trigger)
                   for trigger in self.triggers)

    def catalog_line(self):
        return "- %s (v%d): %s. Use when: %s" % (self.id, self.version, self.title, self.when)

    def text(self, analyst=False, computed=False):
        """The method in full, for the planner (rules, parameters, outputs) or for the
        table analyst (rules and SQL hints). A computed method (its recipe has run) gives
        no rules or hints, only its outputs: its figures are final."""
        lines = ["METHOD %s v%d: %s" % (self.id, self.version, self.title)]
        if computed:
            lines.append("Computed: its tested recipe has run and the tables COMPUTED BY "
                         "METHOD %s hold its figures; those marked IN THE RESULT are tables "
                         "of the result already. Build only the usual outputs they do not "
                         "hold, on those tables; compute nothing of it again." % self.id)
            if self.outputs:
                lines.append("Usual outputs:")
                lines += ["- %s" % item for item in self.outputs]
            return "\n".join(lines)
        if not analyst:
            lines.append("Use when: %s" % self.when)
            if self.parameters:
                lines.append("Parameters:")
                lines += ["- %s: %s%s" % (item["name"], item["meaning"],
                                          " (default: %s)" % item["default"]
                                          if "default" in item else "")
                          for item in self.parameters]
        lines.append("Rules:")
        lines += ["%d. %s" % (index, rule) for index, rule in enumerate(self.rules, 1)]
        if self.outputs and not analyst:
            lines.append("Usual outputs:")
            lines += ["- %s" % item for item in self.outputs]
        if self.sql and analyst:
            lines.append("SQL hints:")
            lines += ["- %s" % item for item in self.sql]
        return "\n".join(lines)


class Library:
    def __init__(self, methods=(), errors=()):
        self.methods = {}
        self.errors = list(errors)
        for method in methods:
            if method.id in self.methods:
                self.errors.append("%s: the id is used twice" % method.id)
                continue
            self.methods[method.id] = method

    def __len__(self):
        return len(self.methods)

    def get(self, method_id):
        return self.methods.get(str(method_id or "").strip())

    def match(self, *texts):
        folded = fold(" ".join(str(text or "") for text in texts))
        return [method for method in self.methods.values() if method.matches(folded)]

    def catalog(self):
        return "\n".join(method.catalog_line() for method in self.methods.values())


def load(directory=DIRECTORY, trial=False):
    """Every method file of `directory`, in name order; unreadable ones are listed in
    Library.errors. Methods on trial are left out unless `trial`."""
    methods, errors = [], []
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith(".json"))
    except OSError as e:
        return Library(errors=["%s: %s" % (directory, e)])
    for name in names:
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as handle:
                data = json.load(handle)
            method = Method(data, name)
            if trial or method.status == ACTIVE:
                methods.append(method)
        except (OSError, ValueError) as e:
            errors.append("%s: %s" % (name, e))
    return Library(methods, errors)


@functools.lru_cache(maxsize=1)
def default_library():
    return load()
