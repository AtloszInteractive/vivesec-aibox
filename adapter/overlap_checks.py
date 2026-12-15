"""An item both counted and left out (54/7, AL10/AK1).

The 21st and 22nd tests (O2 extra work, HU) listed an extra-work item among the billed
items and in the table of the items that cannot be billed at once. A list of what was
left out and a table computed from the rest exclude each other; the code sees the
overlap without a model:

    overlaps(outputs)   [(left-out title, counted title, [item codes])]: the item codes
                        (letters and digits: T-105, PM-02, KOV-05) an output listing what
                        is left out (excluded, not billed, rejected, kizárt, nicht
                        abrechenbar…, by its title or step name) shares with another output
                        that counts them (a row of its own with a figure other than 0)

`outputs`: [{"name", "table", "columns", "rows"}]. A table whose title says it holds both
(all items with their status) is neither side; a code in a row without a figure (a
status list) is not counted.

Stdlib only.
"""
import re

import value_compare

MAX_ITEMS = 8           # codes named in a finding

# What an output that lists the left-out items is called, folded (no accents), in four
# languages and the planner's English step names.
_LEFT_OUT = re.compile(
    r"\bexclu|\bleft[ _]out|\bnot[ _]bill|\bnon[ _-]?bill|\bunbill|\bcannot[ _]be[ _]bill|"
    r"\bnot[ _]charge|\bnot[ _]order|\brejected|\bomitted|\bdisallow|\bineligible|"
    r"\bkizar|\bnem[ _]elszamol|\bel[ _]nem[ _]szamol|\bnem[ _]szamlaz|\bnem[ _]szamolhato|"
    r"\bkimarad|\belutasit|\bnem[ _]rendelt|\bnem[ _]megrendelt|"
    r"\bausgeschlossen|\bnicht[ _]abrechenbar|\bnicht[ _]abgerechnet|\bnicht[ _]beauftragt|"
    r"\bnicht[ _]angeordnet|\babgelehnt|\bnicht[ _]berechn|"
    r"\budelukk|\bikke[ _]fakturer|\bikke[ _]afregn|\bafvist")
# A code: letters and digits in one token, joined by a separator or with two digits at
# least (T-105, PM-02, NA-01, R04), never a plain number or a unit (m2, m³).
_CODE = re.compile(r"^(?=\S*[^\W\d_])(?=\S*\d)(?:\S*[-./]\S*|\S*\d\S*\d\S*)$")
MAX_CODE_CHARS = 30


def _left_out(output):
    words = " ".join(str(output.get(key) or "") for key in ("name", "table"))
    return bool(_LEFT_OUT.search(value_compare.fold(words).replace("_", " ")))


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _code(cell):
    return isinstance(cell, str) and len(cell.strip()) <= MAX_CODE_CHARS and \
        bool(_CODE.match(cell.strip()))


def _codes(rows, counted):
    """{folded code: code as written} of the code columns of `rows` (every filled cell a
    code but one, a total row's label; a unit such as m2 is none); with `counted` only
    those of rows holding a figure other than 0."""
    width = max((len(row) for row in rows), default=0)
    found = {}
    for column in range(width):
        cells = [row[column] for row in rows
                 if column < len(row) and row[column] not in (None, "")]
        codes = [value_compare.fold(cell) for cell in cells if _code(cell)]
        if not codes or len(codes) < len(cells) - 1:
            continue
        for row in rows:
            cell = row[column] if column < len(row) else None
            if not _code(cell):
                continue
            if counted and not any((_number(value) or 0) != 0 for value in row):
                continue
            found.setdefault(value_compare.fold(cell), cell.strip())
    return found


def overlaps(outputs):
    """See the module docstring."""
    outputs = [output for output in outputs or () if output.get("rows")]
    left = [output for output in outputs if _left_out(output)]
    if not left:
        return []
    found = []
    for out in left:
        out_codes = _codes(out["rows"], counted=False)
        if not out_codes:
            continue
        for other in outputs:
            if other is out or _left_out(other):
                continue
            shared = sorted(set(out_codes) & set(_codes(other["rows"], counted=True)))
            if shared:
                found.append((out["name"], other["name"],
                              [out_codes[code] for code in shared][:MAX_ITEMS]))
    return found
