"""Summary rows of a source table (R-K2): subtotals, totals and group headings.

Spreadsheet exports mix the records with rows that add them up: an SAP list
with its `*` result lines, a pivot table with "Bramac Összeg" after every
partner and "Végösszeg" at the end, Excel's Subtotal, a BEx report with
"Eredmény" / "Összeredmény", a hierarchy whose indented nodes hold the sum of
their children. A query that sums such a table counts every record two or
more times, and a top list takes "Összeredmény" for the largest partner.

`detect(header, rows, levels)` sorts the rows into data, subtotal, total and
group (a heading row with a label and no figures, the pivot's outline layout)
deterministically:

- a row is a candidate by its label (in a label column: a text column left of
  the figures) or its shape: an exact summary word ("Összesen", "Végösszeg",
  "Grand Total", "Gesamtergebnis", "I alt", ...), a summary word with the
  group's name ("Bramac Összeg", "Total Bramac"), a cell of only `*`, a row
  whose label columns are all empty, or a row the next rows are indented under;
- the figures decide: a candidate whose every figure is the sum of the data
  rows of its group (the data rows since an earlier summary row or the start
  of the table, or, for a total at the top, up to the next one) is a summary
  row;
- a weak candidate (a plain "Total", "Sum" or "Összeg", a `*`, an empty label,
  an indent) is a summary row only when the figures say so, over at least two
  rows: a partner called "Total Kft." or "Total" stays data. An exact summary
  word, or a summary word with the name of the group above, is a summary row
  by its label and position even when the figures do not add up
  (`verified` False), and the file-total control will show it.

When the table has summary or group rows, the label columns the file shows
only on a group's first row (the pivot's blank repeated labels) are filled
down within their group, and a pivot's "(üres)" / "(blank)" item becomes an
empty cell.

Stdlib only.
"""
import bisect
import re
import unicodedata

DATA = "data"
SUBTOTAL = "subtotal"
TOTAL = "total"
GROUP = "group"

MAX_TRIES = 200          # earlier group starts tried per candidate, besides the table start
NUMBER_SHARE = 0.8       # a figure column: this share of its cells (at least) are numbers
ROUNDS = 3               # rejected candidates rejoin the data; the rest is checked again

# Exact labels (case-folded, accents kept). A grand word names the total of the table.
GRAND_WORDS = frozenset((
    "összeredmény", "végösszeg", "mindösszesen", "teljes összeg", "főösszeg",
    "grand total", "overall result", "overall total", "total general", "general total",
    "gesamtergebnis", "gesamtsumme", "endsumme", "gesamtbetrag",
    "hovedtotal", "total i alt", "samlet total", "i alt i alt",
))
SUB_WORDS = frozenset((
    "összesen", "részösszeg", "eredmény", "részeredmény",
    "subtotal", "sub-total", "sub total", "result", "results",
    "zwischensumme", "teilsumme", "ergebnis", "summe", "zwischenergebnis",
    "i alt", "subtotal i alt", "delsum", "delsubtotal", "deltotal", "resultat",
))
WEAK_WORDS = frozenset(("total", "totals", "totalt", "sum", "summa", "összeg", "gesamt",
                        "samlet", "insgesamt"))
_NAMED_WORDS = ("összeg", "összesen", "eredmény", "részösszeg", "total", "totals", "result",
                "subtotal", "ergebnis", "summe", "i alt", "sum")
_SUFFIX = re.compile(r"^(?P<name>.+?)\s*[:\-\u2013]?\s+(?:%s)$" % "|".join(
    re.escape(word) for word in _NAMED_WORDS))
_PREFIX = re.compile(r"^(?:%s)\s*[:\-\u2013]?\s+(?P<name>.+)$" % "|".join(
    re.escape(word) for word in _NAMED_WORDS))
_STARS = re.compile(r"^\*+$")
BLANK_ITEMS = frozenset(("(üres)", "(blank)", "(leer)", "(tom)", "(tomme)", "(vide)"))

_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")
_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?$")
_EN_GROUPED = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_DECIMAL_COMMA = re.compile(r"^[+-]?\d+,\d+$")


def _number(value):
    """The number of a cell (a number, or a number written as text), else None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value and value not in (float("inf"),
                                                                 float("-inf")) else None
    if not isinstance(value, str):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    s = value.strip()
    if _NUMBER.match(s):
        digits = s.lstrip("+-")
        if len(digits) > 1 and digits[0] == "0" and digits[1].isdigit():
            return None
        return float(s)
    if _GROUPED.match(s):
        return float(re.sub(r"[ \u00a0\u202f]", "", s).replace(",", "."))
    if _EN_GROUPED.match(s):
        return float(s.replace(",", ""))
    if _DECIMAL_COMMA.match(s):
        return float(s.replace(",", "."))
    return None


def _text(value):
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text or None


def fold(text):
    """A label as the word lists hold it: case-folded, NFC, one space, without the
    colons and stars around it."""
    text = unicodedata.normalize("NFC", " ".join(str(text).split())).casefold()
    return text.strip(" :*").strip()


def label_kind(text):
    """(strength, grand, name) of a label: strength "strong" (an exact summary
    word), "named" (a summary word with a group's name, which `name` holds), "weak"
    (a word a record may also carry, or only stars) or None."""
    raw = " ".join(str(text).split())
    folded = fold(raw)
    if not folded:
        return ("weak", False, None) if _STARS.match(raw) else (None, False, None)
    if folded in GRAND_WORDS:
        return "strong", True, None
    if folded in SUB_WORDS:
        return "strong", False, None
    if folded in WEAK_WORDS:
        return "weak", False, None
    match = _SUFFIX.match(folded) or _PREFIX.match(folded)
    if match:
        return "named", False, match.group("name").strip(" :*")
    if raw.startswith("*"):
        return "weak", False, None
    return None, False, None


class Detection:
    """`kinds`: data, subtotal, total or group per row; `verified`: per row, True
    when the figures of a summary row add up to its group; `rows`: the rows with
    the filled-down labels; `filled`: {column index: cells filled}; `blanks`: the
    pivot blank items emptied; `figures`: the figure columns' indexes."""

    def __init__(self, kinds, verified, rows, filled, blanks, figures):
        self.kinds = kinds
        self.verified = verified
        self.rows = rows
        self.filled = filled
        self.blanks = blanks
        self.figures = figures

    def count(self, kind):
        return sum(1 for item in self.kinds if item == kind)

    @property
    def found(self):
        return any(kind != DATA for kind in self.kinds)


class _Candidate:
    __slots__ = ("strength", "grand", "name", "label_col", "node_end")

    def __init__(self, strength, grand=False, name=None, label_col=None, node_end=None):
        self.strength = strength
        self.grand = grand
        self.name = name
        self.label_col = label_col
        self.node_end = node_end


def _tolerance(value):
    return max(0.011, abs(value) * 1e-9)


class _Sums:
    """Prefix sums of the figure columns over the data rows."""

    def __init__(self, numbers, figures, is_data):
        n = len(is_data)
        self.count = [0] * (n + 1)
        for i in range(n):
            self.count[i + 1] = self.count[i] + (1 if is_data[i] else 0)
        self.sum, self.seen = {}, {}
        for c in figures:
            total, seen = [0.0] * (n + 1), [0] * (n + 1)
            column = numbers[c]
            for i in range(n):
                value = column[i] if is_data[i] else None
                total[i + 1] = total[i] + (value or 0.0)
                seen[i + 1] = seen[i] + (0 if value is None else 1)
            self.sum[c], self.seen[c] = total, seen


def detect(header, rows, levels=None):
    """Sorts `rows` (lists as wide as `header`) into data, subtotal, total and group
    rows; see the module doc. `levels`: each row's indent in the file, or None."""
    rows = [list(row) for row in rows]
    n, width = len(rows), len(header)
    kinds = [DATA] * n
    verified = [False] * n
    if n < 2 or width < 2:
        return Detection(kinds, verified, rows, {}, 0, [])
    numbers = [[_number(row[c]) for row in rows] for c in range(width)]
    figures = []
    for c in range(width):
        filled = sum(1 for row in rows if row[c] is not None and str(row[c]).strip())
        found = sum(1 for value in numbers[c] if value is not None)
        if found and found >= NUMBER_SHARE * filled:
            figures.append(c)
    if not figures:
        return Detection(kinds, verified, rows, {}, 0, [])
    first_figure = figures[0]
    labels = [c for c in range(width) if c not in figures and c < first_figure] or \
        [c for c in range(width) if c not in figures]
    if levels is not None and len(levels) != n:
        levels = None

    candidates, groups = {}, set()
    for i, row in enumerate(rows):
        has_figure = any(numbers[c][i] is not None for c in figures)
        texts = [(c, _text(row[c])) for c in labels if _text(row[c])]
        best = None
        for c, text in texts:
            strength, grand, name = label_kind(text)
            if strength and (best is None or ("strong", "named", "weak").index(strength) <
                             ("strong", "named", "weak").index(best.strength)):
                best = _Candidate(strength, grand, name, c)
        if best is None and any(isinstance(row[c], str) and _STARS.match(row[c].strip())
                                for c in range(width) if row[c] is not None):
            best = _Candidate("weak")
        if best is None and has_figure and not texts and \
                all(row[c] is None or str(row[c]).strip() == "" for c in labels):
            best = _Candidate("weak")
        if best is None and has_figure and levels is not None and i + 1 < n and \
                (levels[i + 1] or 0) > (levels[i] or 0):
            end = i + 1
            while end < n and (levels[end] or 0) > (levels[i] or 0):
                end += 1
            best = _Candidate("weak", node_end=end)
        if best is not None:
            if best.strength == "named" and not has_figure:
                best = None
            elif best.strength == "weak" and not has_figure:
                best = None
        if best is not None:
            candidates[i] = best
            continue
        if not has_figure and len(texts) == 1 and \
                sum(1 for value in row if value is not None and str(value).strip()) == 1 \
                and i + 1 < n:
            c = texts[0][0]
            nxt = rows[i + 1][c]
            deeper = levels is not None and (levels[i + 1] or 0) > (levels[i] or 0)
            if nxt is None or str(nxt).strip() == "" or deeper:
                groups.add(i)

    if not candidates and not groups:
        return Detection(kinds, verified, rows, {}, 0, figures)

    def group_names(i, c, skip):
        """The nearest label of column c above and below row i on a row that is not a
        summary candidate (`skip`): the group the row closes, or opens (a blank
        repeated label is found on the group's first row)."""
        names = set()
        for step in (-1, 1):
            j = i + step
            while 0 <= j < n:
                value = rows[j][c] if j not in skip else None
                value = _text(value) if isinstance(value, str) else (
                    None if value is None or isinstance(value, bool) else
                    str(int(value)) if isinstance(value, float) and value.is_integer()
                    else str(value))
                if value:
                    names.add(fold(value))
                    break
                j += step
        return names

    # a column without negative figures lets the search stop once a group's sum is past
    # the candidate's figure
    signs = {c: all(value is None or value >= 0 for value in numbers[c]) for c in figures}
    accepted = {}
    rejected = set()
    order = sorted(candidates)
    for _ in range(ROUNDS):
        # every candidate is judged again on the data of the round before: a rejected
        # one ("Total Kft.") is a record now, and the group it belongs to adds up
        is_data = [i not in candidates or i in rejected for i in range(n)]
        for i in groups:
            is_data[i] = False
        sums = _Sums(numbers, figures, is_data)
        live = [i for i in order if i not in rejected]
        skip = set(live)
        accepted, now_rejected = {}, set()
        for i in order:
            candidate = candidates[i]
            named = candidate.strength == "named" and candidate.label_col is not None and \
                candidate.name in group_names(i, candidate.label_col, skip)
            minimum = 1 if candidate.strength == "strong" or named or \
                candidate.node_end is not None else 2
            position = bisect.bisect_left(live, i)
            after = live[position + 1:] if position < len(live) and live[position] == i \
                else live[position:]
            span = _verify(i, candidate, live[:position], after, numbers, figures, sums, n,
                           minimum, signs)
            if span is not None:
                accepted[i] = (span, True)
            elif candidate.strength == "strong" or named:
                accepted[i] = (None, False)
            else:
                now_rejected.add(i)
        if now_rejected == rejected:
            break
        rejected = now_rejected

    data_rows = [i for i in range(n) if i not in accepted and i not in groups]
    first_data = data_rows[0] if data_rows else n
    last_data = data_rows[-1] if data_rows else -1
    for i, (span, ok) in accepted.items():
        candidate = candidates[i]
        verified[i] = ok
        if candidate.strength == "named":
            kinds[i] = SUBTOTAL
        elif span is not None:
            start, end = span
            covers = start <= first_data and end > last_data
            kinds[i] = TOTAL if covers else SUBTOTAL
        elif candidate.grand:
            kinds[i] = TOTAL
        else:
            kinds[i] = TOTAL if i > last_data or i < first_data else SUBTOTAL
    for i in groups:
        kinds[i] = GROUP

    if not any(kind != DATA for kind in kinds):
        return Detection(kinds, verified, rows, {}, 0, figures)
    filled, blanks = _fill_down(rows, kinds, labels, candidates)
    return Detection(kinds, verified, rows, filled, blanks, figures)


def _verify(i, candidate, before, after, numbers, figures, sums, n, minimum, signs):
    """(start, end) of the data rows whose figures the candidate's are the sums of,
    or None. A total below its rows is tried first, then one above them. `before` and
    `after`: the other summary rows above and below it, the groups' bounds."""
    if candidate.node_end is not None:
        return (i + 1, candidate.node_end) \
            if _adds_up(i, i + 1, candidate.node_end, numbers, figures, sums, minimum) else None
    bound = next((c for c in figures if signs[c] and numbers[c][i] is not None), None)

    def past(start, end):
        if bound is None:
            return False
        value = numbers[bound][i]
        return sums.sum[bound][end] - sums.sum[bound][start] > value + _tolerance(value)

    starts = [0] + [j + 1 for j in before]
    for tried, start in enumerate(reversed(starts)):
        if past(start, i) or tried >= MAX_TRIES:
            if _adds_up(i, 0, i, numbers, figures, sums, minimum):
                return 0, i
            break
        if _adds_up(i, start, i, numbers, figures, sums, minimum):
            return start, i
    ends = list(after) + [n]
    for tried, end in enumerate(ends):
        if past(i + 1, end) or tried >= MAX_TRIES:
            if _adds_up(i, i + 1, n, numbers, figures, sums, minimum):
                return i + 1, n
            break
        if _adds_up(i, i + 1, end, numbers, figures, sums, minimum):
            return i + 1, end
    return None


def _adds_up(i, start, end, numbers, figures, sums, minimum):
    """Whether row i's figures are the sums of the data rows in [start, end): at least
    one non-zero figure matches and none differs. A figure equal to that of the
    group's first and last row (a year, a code the group shares) is neither."""
    if end <= start or sums.count[end] - sums.count[start] < minimum:
        return False
    matched = 0
    for c in figures:
        value = numbers[c][i]
        if value is None:
            continue
        total = sums.sum[c][end] - sums.sum[c][start]
        seen = sums.seen[c][end] - sums.seen[c][start]
        if seen and abs(total - value) <= _tolerance(value):
            if value:
                matched += 1
            continue
        if _shared(value, numbers[c], start, end, sums):
            continue
        return False
    return matched > 0


def _shared(value, column, start, end, sums):
    first = next((column[j] for j in range(start, end)
                  if sums.count[j + 1] > sums.count[j]), None)
    last = next((column[j] for j in range(end - 1, start - 1, -1)
                 if sums.count[j + 1] > sums.count[j]), None)
    return first is not None and first == value and last == value


def _fill_down(rows, kinds, labels, candidates):
    """Fills the blank repeated labels of a pivot-style table in place; returns
    ({column: cells filled}, pivot blank items emptied). A column is filled when it
    is in the leading run of label columns that have blanks, its first data row
    holds a value, and it never repeats a value on consecutive non-empty rows."""
    data = [i for i, kind in enumerate(kinds) if kind == DATA]
    if not data:
        return {}, 0
    # the rows that show the labels: the records and the group headings above them
    shown_rows = [i for i, kind in enumerate(kinds) if kind in (DATA, GROUP)]
    columns = []
    for c in labels:
        values = [rows[i][c] for i in shown_rows]
        empty = [value is None or (isinstance(value, str) and not value.strip())
                 for value in values]
        if not any(empty[k] for k, i in enumerate(shown_rows) if kinds[i] == DATA):
            break
        if empty[0]:
            break
        shown = [fold(value) for value, blank in zip(values, empty) if not blank]
        if any(a == b for a, b in zip(shown, shown[1:])):
            break
        columns.append(c)
    blanks = 0
    if not columns:
        for i in data:
            for c in labels:
                if isinstance(rows[i][c], str) and fold(rows[i][c]) in BLANK_ITEMS:
                    rows[i][c] = None
                    blanks += 1
        return {}, blanks
    memory = {c: None for c in columns}
    filled = {}
    blank = object()

    def reset_from(c):
        for other in columns:
            if other >= c:
                memory[other] = None

    for i, row in enumerate(rows):
        kind = kinds[i]
        if kind in (SUBTOTAL, TOTAL):
            candidate = candidates.get(i)
            column = candidate.label_col if candidate is not None else None
            if kind == TOTAL and column is None:
                reset_from(columns[0])
            elif column is not None and column in memory:
                reset_from(column)
            continue
        if kind == GROUP:
            for c in columns:
                if row[c] is not None and str(row[c]).strip():
                    reset_from(c)
                    memory[c] = row[c]
                    break
            continue
        for c in columns:
            value = row[c]
            if value is None or (isinstance(value, str) and not value.strip()):
                remembered = memory[c]
                if remembered is not None and remembered is not blank:
                    row[c] = remembered
                    filled[c] = filled.get(c, 0) + 1
                continue
            for other in columns:
                if other > c:
                    memory[other] = None
            if isinstance(value, str) and fold(value) in BLANK_ITEMS:
                row[c] = None
                memory[c] = blank
                blanks += 1
            else:
                memory[c] = value
        for c in labels:
            if c not in memory and isinstance(row[c], str) and fold(row[c]) in BLANK_ITEMS:
                row[c] = None
                blanks += 1
    return filled, blanks
