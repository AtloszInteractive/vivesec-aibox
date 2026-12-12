"""A ranking the report's text states against the ranking of its own table (44/3, AF4).

.60: "the largest absolute decreases: BÁCS-KISKUN ÉSZAK, BÁCS-KISKUN DÉL, ..." while the
report's own table ranks BÁCS-KISKUN ÉSZAK -318.9 M second. A sentence with a
superlative ("legnagyobb", "largest", "größte", "største", "top") that names two or more
labels of one result table must name the first rows of that table by one of its figure
columns (largest first or smallest first); one that names all but one of them, and one
row further down instead, is wrong.

    misranked(text, tables, figures)   [{start, end, table, column, named, expected}]

`tables`: [{"name", "columns", "rows"}]; `figures(text)`: [(value, tolerance)] of the
numbers a text writes (task_report's number reading), used to tell which column the
sentence ranks by. Stdlib only.
"""
import re
import unicodedata

_SUPERLATIVE = re.compile(
    r"(?<!\w)(?:leg(?:nagyobb|kisebb|magasabb|alacsonyabb|több|kevesebb|jelentősebb|"
    r"erősebb|gyengébb|jobb|rosszabb)\w*|top[ -]?\d*|largest|biggest|highest|lowest|"
    r"smallest|greatest|steepest|sharpest|"
    r"größte\w*|grösste\w*|höchste\w*|niedrigste\w*|kleinste\w*|stärkste\w*|meisten|"
    r"største|højeste|laveste|mindste|fleste|kraftigste)(?!\w)", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+|\n")
_BULLET = re.compile(r"^\s*(?:[-*\u2022\u2013]|\d{1,2}[.)])\s+")
MIN_NAMED = 2
MAX_ROWS = 2000


def _fold(text):
    text = unicodedata.normalize("NFC", " ".join(str(text).split())).casefold()
    return text


def _segments(text):
    """(start, end) of the sentences of a text; a sentence ending in a colon takes the
    bullet lines after it."""
    pieces, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        pieces.append((start, match.end()))
        start = match.end()
    pieces.append((start, len(text)))
    out = []
    for begin, end in pieces:
        piece = text[begin:end]
        if not piece.strip():
            continue
        if out and _BULLET.match(piece) and (
                out[-1][2] or text[out[-1][0]:out[-1][1]].rstrip().endswith(":")):
            out[-1] = (out[-1][0], end, True)
            continue
        out.append((begin, end, False))
    return [(begin, end) for begin, end, _ in out]


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and value == value


def _mentions(segment, labels):
    """The labels a segment names (longest first, each place once)."""
    folded = _fold(segment)
    taken = [False] * len(folded)
    found = []
    for label in sorted(labels, key=len, reverse=True):
        for match in re.finditer(r"(?<!\w)%s(?!\w)" % re.escape(label), folded):
            if not any(taken[match.start():match.end()]):
                taken[match.start():match.end()] = [True] * (match.end() - match.start())
                found.append((match.start(), label))
                break
    return [label for _, label in sorted(found)]


def _supported(values, column, named, written):
    """Whether the segment writes a figure of a named row in this column."""
    return any(values[label].get(column) is not None and
               abs(abs(values[label][column]) - number) <= tolerance
               for label in named for number, tolerance in written)


def _check(segment, table, written):
    columns = table.get("columns") or []
    rows = [row for row in (table.get("rows") or [])[:MAX_ROWS]
            if isinstance(row, (list, tuple))]
    if len(rows) < MIN_NAMED + 1:
        return None
    width = len(columns)
    figures = [index for index in range(width)
               if sum(1 for row in rows if index < len(row) and _number(row[index]))
               >= len(rows) * 0.8]
    for index in range(width):
        cells = [row[index] for row in rows if index < len(row)]
        texts = [_fold(cell) for cell in cells if isinstance(cell, str) and cell.strip()]
        if len(texts) < len(rows) or len(set(texts)) < len(rows):
            # a label column names every row once
            continue
        named = _mentions(segment, set(texts))
        if len(named) < MIN_NAMED:
            continue
        by_label = {_fold(row[index]): {column: row[column] for column in figures
                                        if column < len(row) and _number(row[column])}
                    for row in rows}
        candidates, exact = [], False
        for column in figures:
            values = [(_fold(row[index]), row[column]) for row in rows
                      if column < len(row) and _number(row[column])]
            if len(values) < len(named) + 1:
                continue
            for reverse in (True, False):
                order = [label for label, _ in sorted(values, key=lambda item: item[1],
                                                      reverse=reverse)]
                top = order[:len(named)]
                common = set(top) & set(named)
                if common == set(named):
                    exact = True
                    break
                if len(common) == len(named) - 1 and len(named) >= 2:
                    candidates.append((column, reverse, order))
            if exact:
                break
        if exact or not candidates:
            continue
        supported = [item for item in candidates
                     if _supported(by_label, item[0], named, written)]
        pool = supported or (candidates if len(named) >= 3 else [])
        if len(pool) > 1:
            # the direction the sentence lists its rows in (largest first, or smallest)
            pool = [item for item in pool
                    if [item[2].index(label) for label in named] ==
                    sorted(item[2].index(label) for label in named)]
        if len(pool) != 1:
            continue
        column, reverse, order = pool[0]
        return {"table": table.get("name") or "", "column": str(columns[column]),
                "named": [_original(rows, index, label) for label in named],
                "expected": [_original(rows, index, label) for label in order[:len(named)]],
                "largest_first": reverse}
    return None


def _original(rows, index, label):
    for row in rows:
        if index < len(row) and isinstance(row[index], str) and _fold(row[index]) == label:
            return row[index].strip()
    return label


def misranked(text, tables, figures=lambda text: []):
    """The sentences of `text` that state a ranking of a table's rows other than the
    table's own (see the module doc)."""
    out = []
    if not text:
        return out
    for begin, end in _segments(text):
        segment = text[begin:end]
        if not _SUPERLATIVE.search(segment):
            continue
        written = figures(segment)
        for table in tables:
            found = _check(segment, table, written)
            if found:
                found.update(start=begin, end=end)
                out.append(found)
                break
    return out
