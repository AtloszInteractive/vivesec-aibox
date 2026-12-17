"""A stated total held to the items an answer lists above it (53/2, AK10).

"Total net amount: USD 13,999" closed a Matrix answer that listed four orders of
2,472, 4,917, 1,556 and 5,056 USD (14,001). The arithmetic check (arith_check)
holds a calculation written out as an equation; a total on a line of its own
under a list or a table was held to nothing on the Matrix's hybrid path.

Here a total line ("Total", "Összesen", "Insgesamt", "I alt" ... with a figure)
is held to the item lines right above it: list items or table rows, one figure
each of the total's unit or currency (in a table: one column). When no reading
of the figures makes the items add up to the total (to the decimals it shows),
the total is wrong, unless a source writes it or other figures of the answer
give it (the total may cover more than the listed items). The caller asks the
model again with `rule`; a total still wrong is set to the items' sum (`fix`)
and said under the answer.

Pure stdlib, no I/O.
"""
import re
from decimal import Decimal

import arith_check

LABEL = "(wrong total: asked again)"
RULE = ("TOTAL CHECK: your previous answer states totals the items it lists do not add up "
        "to: %s. Write the answer again: add the listed figures again and give the correct "
        "total.")

_KEYWORD = re.compile(
    r"(?i)(?<![^\W\d_])(?:grand\s+total|subtotals?|total(?:s|t)?|in\s+total|"
    r"altogether|sum|summe|zwischensumme|delsum|"
    r"gesamt\w*|insgesamt|zusammen|összesen|mindösszesen|végösszeg|összesít\w*|"
    r"összeg(?:e|ük)?|részösszeg|reszosszeg|együtt(?:esen)?|i\s+alt|samlet|sammenlagt)"
    r"(?![^\W\d_])")
_BULLET = re.compile(r"^\s*(?:[-*•+]|\d{1,3}[.)])\s+")
_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_CURRENCY_BEFORE = re.compile(r"(?i)(USD|EUR|HUF|DKK|GBP|CHF|[$€£])\s?$")
_UNITS = {"$": "usd", "usd": "usd", "€": "eur", "eur": "eur", "euro": "eur", "£": "gbp",
          "gbp": "gbp", "ft": "huf", "huf": "huf", "forint": "huf", "kr": "dkk",
          "dkk": "dkk", "chf": "chf"}
_EMPTY_WORDS = {"a", "az", "és", "of", "and", "og", "und", "the", "for", "in", "is", "from"}
_MAX_POOL = 24
_MIN_ITEMS = 2
_AMOUNT_HEADER = re.compile(
    r"(?i)(?:amount|sum|total|net|gross|refund|fee|price|cost|value|"
    r"osszeg|összeg|dij|díj|ar\b|ertek|érték|visszaterit|visszatérít|"
    r"brutto|netto|betrag|belob|pris)")
_MONEY_TOKEN = re.compile(
    r"(?i)(?<![a-z0-9])(?:USD|EUR|HUF|DKK|GBP|CHF|Ft|forint\w*|euro|"
    r"[$€£]|kr\.?)(?![a-z0-9])")


def _plain(text):
    """Emphasis and source markers ("[#2]") blanked to spaces: every offset stays."""
    text = re.sub(r"\*\*|__", lambda m: " " * len(m.group(0)), text or "")
    return re.sub(r"\[#\d+\]", lambda m: " " * len(m.group(0)), text)


def _unit(line, figure):
    before = _CURRENCY_BEFORE.search(line[:figure.start])
    if before:
        return _UNITS.get(before.group(1).lower(), before.group(1).lower())
    word = (figure.unit or "").lower().rstrip(".")
    if not word or word in _EMPTY_WORDS:
        return ""
    return _UNITS.get(word, word[:4])


def _figures(line):
    """[(figure, unit)] of a line: no dates, codes, years or percentages."""
    out = []
    for figure in arith_check._figures(line):
        if figure.percent or not figure.values:
            continue
        if re.fullmatch(r"(?:19|20)\d\d", figure.token) and not _unit(line, figure):
            continue
        out.append((figure, _unit(line, figure)))
    return out


def _cells(line):
    """The cells of a table row with their offsets in the line, or None."""
    if line.strip().count("|") < 2:
        return None
    out, at = [], 0
    for part in line.split("|"):
        out.append((at, part))
        at += len(part) + 1
    stripped = line.strip()
    if stripped.startswith("|"):
        out = out[1:]
    if stripped.endswith("|"):
        out = out[:-1]
    return out


def _is_total(line):
    """Whether a line states a total: a table row whose first cell names one, a list
    item that starts so, or any other line that names one."""
    cells = _cells(line)
    if cells is not None:
        return bool(cells) and bool(_KEYWORD.search(cells[0][1]))
    item = _BULLET.match(line)
    if item:
        # "- Összesen: ...", not "- R-1002, nettó összeg: 2 472 USD"
        return bool(_KEYWORD.match(line[item.end():].lstrip(" *_")))
    return bool(_KEYWORD.search(line))


def _block(lines, index):
    """The item lines right above line `index` (blank lines and a table's separator
    skipped): list items or the body rows of one table."""
    out = []
    table = _cells(lines[index]) is not None
    at = index - 1
    gap = 0
    while at >= 0:
        line = lines[at]
        if not line.strip():
            if out or gap:
                break
            gap += 1
            at -= 1
            continue
        if _SEPARATOR.match(line):
            break
        row = _cells(line) is not None
        if table and not row:
            break
        if not row and not _BULLET.match(line):
            break
        if row and at + 1 < len(lines) and _SEPARATOR.match(lines[at + 1]):
            break  # a header row
        if _is_total(line):
            break
        out.insert(0, at)
        at -= 1
    if out and _cells(lines[out[0]]) is not None:
        table = True
    return out, table


def _readings(tokens):
    """The decimal-mark readings to try, the more likely first: "2,472" is English."""
    english = any(re.search(r"\d,\d{3}(?!\d)", t) for t in tokens) and not any(
        re.search(r"\d\.\d{3}(?!\d)", t) for t in tokens)
    return (False, True) if english else (True, False)


def _value(token, comma_decimal):
    return arith_check._value(token, comma_decimal)


def _holds(total, items):
    """None when some reading makes the items add up to the total, else (sum, reading)
    under the first reading that reads every figure."""
    tokens = [total.token] + [f.token for f in items]
    first = None
    for comma_decimal in _readings(tokens):
        stated = _value(total.token, comma_decimal)
        values = [_value(f.token, comma_decimal) for f in items]
        if stated is None or any(v is None for v in values):
            continue
        if stated < max(values):
            return None  # below an item of its own: no total of these items
        added = sum(values, Decimal(0))
        decimals = arith_check._decimals(total.token) if (
            "," in total.token[-4:] if comma_decimal else "." in total.token[-4:]) else 0
        if abs(added - stated) <= Decimal(5) / Decimal(10) ** (decimals + 1):
            return None
        if first is None:
            first = (added, comma_decimal, decimals)
    return first


def _written_like(value, token, comma_decimal, decimals):
    """`value` written as `token` writes its figure (its grouping and decimal mark)."""
    group = ""
    whole_token = token
    mark = "," if comma_decimal else "."
    if decimals:
        whole_token = token[:token.rfind(mark)]
    for candidate in (",", ".", " ", "\u00a0", "\u202f"):
        if candidate != mark and candidate in whole_token:
            group = candidate
            break
    rounded = value.quantize(Decimal(1).scaleb(-decimals)) if decimals \
        else value.to_integral_value()
    sign = "-" if rounded < 0 else ""
    whole, _, fraction = ("%f" % abs(rounded) if decimals else "%d" % abs(rounded)).partition(".")
    if group and len(whole) > 3:
        parts = []
        while whole:
            parts.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = group.join(parts)
    return sign + whole + (mark + fraction[:decimals] if decimals else "")


def _derived(total, unit, figures, sources_values, added):
    """Whether a source writes the total, or the listed items and other figures of the
    answer of its unit add up to it (a subtotal above, an opening balance): the total
    may cover more than the listed items. `figures`: [(figure, unit)] of the answer
    outside the total's line and items; `added`: the items' sum."""
    if any(v in sources_values for v in total.values):
        return True
    pool = sorted({v for f, u in figures if u == unit for v in f.values if v > 0})[:_MAX_POOL]
    for target in total.values:
        rest = target - added
        if rest <= 0:
            continue
        sums = arith_check._subset_sums(pool, rest)
        if sums is None or rest in sums:
            return True
    return False


_EXCLUDED = re.compile(
    r"(?i)nélkül|kivéve|kívül|törölt|sztornó|visszavon|without|exclud|except|cancel|"
    r"ohne|außer|ausgenommen|storniert|uden|undtagen|ekskl|annuller")


def _excluded(total, items, texts):
    """Whether the total leaves out listed items the text says are left out ("without
    the cancelled order"): some of the items add up to it and a line says so."""
    if not any(_EXCLUDED.search(text) for text in texts):
        return False
    for comma_decimal in (True, False):
        values = [_value(f.token, comma_decimal) for f in items]
        stated = _value(total.token, comma_decimal)
        if stated is None or any(v is None for v in values):
            continue
        sums = arith_check._subset_sums(values, stated)
        if sums is None or stated in sums:
            return True
    return False


def found(text, sources=()):
    """[(written total, correct sum, start, end)]: the totals of `text` its listed items
    do not add up to (offsets in `text`)."""
    text = text or ""
    plain = _plain(text)
    lines = plain.split("\n")
    starts, at = [], 0
    for line in lines:
        starts.append(at)
        at += len(line) + 1
    sources_values = arith_check.source_values(list(sources or ()))
    every = [(index, f, u) for index, line in enumerate(lines) for f, u in _figures(line)]
    out = []
    for index, line in enumerate(lines):
        if "=" in line or not _is_total(line):
            continue
        rows, table = _block(lines, index)
        if len(rows) < _MIN_ITEMS:
            continue
        own_cells = _cells(line)
        for total, unit in _figures(line):
            items = _items(lines, rows, table, line, own_cells, total, unit)
            if not items or len(items) < _MIN_ITEMS:
                continue
            wrong = _holds(total, items)
            if wrong is None:
                continue
            others = [(f, u) for i, f, u in every if i != index and i not in rows]
            if _derived(total, unit, others, sources_values, wrong[0]) or _excluded(
                    total, items, [lines[r] for r in rows] + [line]):
                continue
            added, comma_decimal, decimals = wrong
            correct = _written_like(added, total.token, comma_decimal, decimals)
            start = starts[index] + total.start
            out.append((text[start:start + len(total.token)], correct, start,
                        start + len(total.token)))
    return out


def _items(lines, rows, table, line, own_cells, total, unit):
    """The item figures the total adds up: one per item line, of its unit (a table: the
    figures of one column, the total's own column when it is a table row)."""
    if table:
        columns = None
        if own_cells is not None:
            columns = [i for i, (at, cell) in enumerate(own_cells)
                       if at <= total.start <= at + len(cell)]
        width = max(len(_cells(lines[r]) or []) for r in rows)
        candidates = {}
        for column in (columns if columns else range(width)):
            figures = []
            for r in rows:
                cells = _cells(lines[r]) or []
                found_ = _figures(cells[column][1]) if column < len(cells) else []
                if len(found_) != 1 or found_[0][1] not in (unit, ""):
                    figures = None
                    break
                figures.append(found_[0][0])
            if figures:
                candidates[column] = figures
        if not candidates:
            return None
        for figures in candidates.values():
            if _holds(total, figures) is None:
                return figures
        if len(candidates) == 1:
            return next(iter(candidates.values()))
        return _one_of_unit(lines, rows, candidates, unit)
    figures = []
    for r in rows:
        bullet = _BULLET.match(lines[r])
        line_figures = _figures(lines[r][bullet.end():] if bullet else lines[r])
        same = [f for f, u in line_figures if u == unit]
        if len(same) != 1:
            if unit or len(line_figures) != 1:
                return None
            same = [line_figures[0][0]]
        figures.append(same[0])
    return figures


def _currency_unit(text):
    found = set()
    for token in _MONEY_TOKEN.findall(str(text or "")):
        key = token.casefold().rstrip(".")
        unit = _UNITS.get(key, key[:4])
        if unit:
            found.add(unit)
    return next(iter(found)) if len(found) == 1 else ""


def _table_amount_totals(tables):
    """[(table, column, value, unit)] of money totals explicitly written by result tables."""
    out = []
    for table in tables or ():
        headers = [str(value) for value in table.get("columns") or ()]
        for row in table.get("rows") or ():
            if not any(_KEYWORD.search(str(value or "")) for value in row):
                continue
            row_currency = _currency_unit(" ".join(str(value or "") for value in row))
            for index, value in enumerate(row):
                header = headers[index] if index < len(headers) else ""
                if not (_AMOUNT_HEADER.search(header) or _currency_unit(header)):
                    continue
                figures = _figures(str(value or ""))
                if not figures:
                    continue
                unit = _currency_unit(header) or _currency_unit(str(value or "")) or row_currency
                if not unit:
                    continue
                for figure, _ in figures:
                    for reading in (True, False):
                        amount = _value(figure.token, reading)
                        if amount is not None:
                            out.append((table.get("name") or "", header, amount, unit))
                            break
    return out


def table_claims(text, tables):
    """Monetary total/subtotal claims in prose that disagree with result table totals."""
    expected = _table_amount_totals(tables)
    if not expected:
        return []
    currencies = {unit for _, _, _, unit in expected}
    out = []
    at = 0
    for line in (text or "").splitlines():
        plain = _plain(line)
        if _KEYWORD.search(plain):
            line_currencies = {
                _currency_unit(token) for token in _MONEY_TOKEN.findall(plain)
                if _currency_unit(token)
            }
            for figure, unit in _figures(plain):
                unit = unit or (next(iter(line_currencies)) if len(line_currencies) == 1 else "")
                monetary = set(_UNITS.values())
                if len(line_currencies) > 1 and unit in monetary:
                    out.append({
                        "kind": "currency", "said": plain.strip(),
                        "written": figure.token, "unit": "/".join(sorted(line_currencies)),
                        "tables": expected, "start": at + figure.start,
                        "end": at + figure.end,
                    })
                    continue
                if unit not in monetary:
                    continue
                if unit not in currencies:
                    out.append({
                        "kind": "currency", "said": plain.strip(),
                        "written": figure.token, "unit": unit,
                        "tables": expected, "start": at + figure.start,
                        "end": at + figure.end,
                    })
                    continue
                values = {amount for _, _, amount, expected_unit in expected
                          if expected_unit == unit}
                amount = next((
                    amount for comma_decimal in (True, False)
                    if (amount := _value(figure.token, comma_decimal)) is not None
                ), None)
                if amount is None or amount in values:
                    continue
                out.append({
                    "kind": "amount", "said": plain.strip(), "written": figure.token,
                    "unit": unit, "values": sorted(values),
                    "tables": [item for item in expected if item[3] == unit],
                    "start": at + figure.start, "end": at + figure.end,
                })
        at += len(line) + 1
    return out


def _one_of_unit(lines, rows, candidates, unit):
    """Of several columns of figures (none adding up to the total), the one whose cells
    or header write the total's unit, when exactly one does."""
    if not unit:
        return None
    header = _cells(lines[rows[0] - 2]) if rows[0] >= 2 and _SEPARATOR.match(
        lines[rows[0] - 1]) else None
    marked = []
    for column, figures in candidates.items():
        cells = [(_cells(lines[r]) or [])[column][1] for r in rows]
        named = header is not None and column < len(header) and any(
            _UNITS.get(word.lower(), word.lower()[:4]) == unit
            for word in re.findall(r"[$€£]|[^\W\d_]+", header[column][1]))
        if named or any(_unit(cell, f) == unit for cell, f in zip(cells, figures)):
            marked.append(figures)
    return marked[0] if len(marked) == 1 else None


def rule(wrong):
    return RULE % "; ".join("%s (the items add up to %s)" % (written, correct)
                            for written, correct, _, _ in wrong[:3])


def fix(text, sources=()):
    """(text, [(written, correct)]): each wrong total set to its items' sum."""
    wrong = found(text, sources)
    for written, correct, start, end in sorted(wrong, key=lambda w: -w[2]):
        text = text[:start] + correct + text[end:]
    return text, [(written, correct) for written, correct, _, _ in wrong]
