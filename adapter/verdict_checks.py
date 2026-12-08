"""A verdict that contradicts its own figures (UC16).

A result table that holds a figure ("Gyakorlat (év)": 9), its threshold ("Min.
gyakorlat (év)": 5) and a verdict on them ("Gyakorlat teljesülés": "Elégtelen") can be
checked without a model: the verdict is the met one exactly when the figure keeps the
threshold. `pairs` finds such columns, `sql` writes the engine control that returns the
rows whose verdict contradicts their figures. Stdlib only.
"""
import re
import unicodedata

MAX_VERDICTS = 6        # a verdict column holds a few distinct values

_WORD = re.compile(r"[a-z0-9]+")

_AT_LEAST = ("min", "minimum", "minimal", "minimalis", "legalabb", "kuszob", "threshold",
             "schwell", "mindest", "mindst", "taerskel", "terskel")
_AT_MOST = ("max", "maximum", "maximal", "maximalis", "legfeljebb", "hochst", "hoechst",
            "hojst")
_BOUND_WORDS = _AT_LEAST + _AT_MOST

_NEGATIVE_WORDS = ("nem", "not", "nicht", "ikke", "no", "nein", "nincs", "fail", "failed",
                   "below", "under", "unter", "kein", "keine", "ingen")
_NEGATIVE_STEMS = ("elegtelen", "insuffic", "inadequa", "unzureich", "hiany", "utilstraek",
                   "utilstrack", "alacsony", "kevesebb", "nemmegfelel", "unterschreit")
_POSITIVE_WORDS = ("met", "ok", "igen", "yes", "pass", "passed", "ja")
_POSITIVE_STEMS = ("megfelel", "teljesul", "teljesit", "elegendo", "elegseg", "sufficien",
                   "adequa", "fulfil", "complian", "erfull", "ausreich", "opfyld",
                   "tilstraek", "tilstrack")


def fold(text):
    text = unicodedata.normalize("NFKD", str(text if text is not None else ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _words(text):
    return _WORD.findall(fold(text).replace("_", " "))


def verdict(value):
    """"met", "not_met" or None (not a verdict)."""
    words = _words(value)
    if not words:
        return None
    if any(word in _NEGATIVE_WORDS or word.startswith(_NEGATIVE_STEMS) for word in words):
        return "not_met"
    if words[0] in _POSITIVE_WORDS or words[0].startswith(_POSITIVE_STEMS):
        return "met"
    return None


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value if value is not None else "").strip().replace("\u00a0", "")
    text = text.replace(" ", "").replace("%", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _filled(values):
    return [value for value in values if value is not None and str(value).strip() != ""]


def _bound(header):
    words = _words(header)
    if any(word in _AT_LEAST for word in words):
        return "ge"
    if any(word in _AT_MOST for word in words):
        return "le"
    return None


def _topic(header):
    return {word for word in _words(header)
            if len(word) >= 4 and word not in _BOUND_WORDS and not word.isdigit()}


def pairs(columns, labels, rows):
    """[{verdict, actual, limit, bound, labels: {verdict, actual, limit}, met, not_met}]:
    the verdict columns of a table judged on a figure column against a threshold column
    of a shared subject. `columns`: the table's column names, `labels` their headers
    (same order). met/not_met: the verdict values of each kind found in the table."""
    labels = list(labels) if labels and len(labels) == len(columns) else list(columns)
    values = {column: [row[i] for row in rows] for i, column in enumerate(columns)}
    header = dict(zip(columns, labels))
    numeric = [column for column in columns if _filled(values[column]) and all(
        _number(value) is not None for value in _filled(values[column]))]
    limits = [column for column in numeric if _bound(header[column])]
    verdicts = []
    for column in columns:
        filled = _filled(values[column])
        if column in numeric or not filled or len(set(map(str, filled))) > MAX_VERDICTS:
            continue
        kinds = [verdict(value) for value in filled]
        if all(kinds):
            verdicts.append(column)
    found = []
    for limit in limits:
        topic = _topic(header[limit])
        actual = [column for column in numeric if column != limit and not _bound(header[column])
                  and topic & _topic(header[column])]
        if len(actual) != 1:
            continue
        found.append((actual[0], limit, topic | _topic(header[actual[0]])))
    out = []
    for column in verdicts:
        mine = [item for item in found if item[2] & _topic(header[column])]
        if not mine and len(found) == 1 and len(verdicts) == 1:
            mine = found
        if len(mine) != 1:
            continue
        actual, limit, _ = mine[0]
        filled = sorted(set(str(value) for value in _filled(values[column])))
        out.append({"verdict": column, "actual": actual, "limit": limit,
                    "bound": _bound(header[limit]),
                    "labels": {"verdict": header[column], "actual": header[actual],
                               "limit": header[limit]},
                    "met": [value for value in filled if verdict(value) == "met"],
                    "not_met": [value for value in filled if verdict(value) == "not_met"]})
    return out


def _quote(name):
    return '"%s"' % str(name).replace('"', '""')


def _literal(value):
    return "'%s'" % str(value).replace("'", "''")


def sql(table, pair):
    """The query of the rows whose verdict contradicts their figures."""
    def number(column):
        return ("CAST(REPLACE(REPLACE(REPLACE(TRIM(CAST(%s AS TEXT)), ' ', ''), '%%', ''), "
                "',', '.') AS REAL)" % _quote(column))

    def filled(column):
        return "%s IS NOT NULL AND TRIM(CAST(%s AS TEXT)) <> ''" % (_quote(column),
                                                                    _quote(column))

    keeps = "%s %s %s" % (number(pair["actual"]), ">=" if pair["bound"] == "ge" else "<=",
                          number(pair["limit"]))
    wrong = []
    if pair["not_met"]:
        wrong.append("(%s AND CAST(%s AS TEXT) IN (%s))" % (
            keeps, _quote(pair["verdict"]), ", ".join(map(_literal, pair["not_met"]))))
    if pair["met"]:
        wrong.append("(NOT (%s) AND CAST(%s AS TEXT) IN (%s))" % (
            keeps, _quote(pair["verdict"]), ", ".join(map(_literal, pair["met"]))))
    return "SELECT * FROM %s WHERE %s AND %s AND (%s)" % (
        _quote(table), filled(pair["actual"]), filled(pair["limit"]), " OR ".join(wrong))
