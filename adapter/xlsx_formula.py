"""Excel formulas of a template (E32, S4): tokens, references, moving and a
small evaluator. Pure stdlib.

tokens(text)              the tokens of a formula as stored in a part (no "="):
                          every reference a Ref, everything else kept as written,
                          so a formula is rebuilt exactly but for the references
                          changed (rewrite)
rewrite(text, change)     the formula with each Ref replaced by change(ref)
shift(text, rows, cols)   a shared formula moved to another cell (its relative
                          references move, the absolute ones stay)
Evaluator                 arithmetic, comparison, text join, references across
                          sheets, defined names and SUM, AVERAGE, MIN, MAX,
                          COUNT, ROUND, ABS, IF. Anything else (another
                          function, a structured or 3D reference, an array, a
                          cycle) is Unsupported: the cell keeps no cached value
                          and Excel computes it on opening.

A formula the tokenizer cannot read raises Unsupported as well; a caller that
must change its references then gives up (fail closed).
"""
import decimal
import math
import re

MAX_COL = 16384
MAX_ROW = 1048576
_COL = r"\$?[A-Z]{1,3}"
_ROW = r"\$?[0-9]{1,7}"
_SHEET = r"(?:'(?:[^']|'')+'|[A-Za-z_\u00a1-\uffff][\w.\u00a1-\uffff]*)"
_AREA = (r"(?P<cell>%s%s(?::%s%s)?)|(?P<cols>%s:%s)|(?P<rows>%s:%s)"
         % (_COL, _ROW, _COL, _ROW, _COL, _COL, _ROW, _ROW))
_REF = re.compile(r"(?:(?P<sheet>%s)!)?(?:%s)(?![\w(.!\[])" % (_SHEET, _AREA))
_SHEET_NAME = re.compile(r"(?P<sheet>%s)!(?P<name>[A-Za-z_\\\u00a1-\uffff][\w.\\\u00a1-\uffff]*)"
                         r"(?![\w(\[])" % _SHEET)
_CELL = re.compile(r"^(\$?)([A-Z]{1,3})(\$?)([0-9]{1,7})$")
_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_FUNC = re.compile(r"(?:_xlfn\.|_xlws\.)?([A-Za-z_][\w.]*)\(")
_BOOL = re.compile(r"(TRUE|FALSE)(?![\w(.])", re.I)
_NAME = re.compile(r"[A-Za-z_\\\u00a1-\uffff][\w.\\?\u00a1-\uffff]*")
_ERROR = re.compile(r"#(?:NULL!|DIV/0!|VALUE!|REF!|NAME\?|NUM!|N/A|GETTING_DATA|SPILL!|CALC!)")
_OPS = ("<>", "<=", ">=", "+", "-", "*", "/", "^", "&", "=", "<", ">", "%", ",", ";", "(",
        ")", ":")


class Unsupported(Exception):
    """A formula outside what this module reads or computes."""


def col_number(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def col_letters(n):
    out = ""
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def cell_name(col, row):
    return "%s%d" % (col_letters(col), row)


def parse_cell(text):
    """(col, row) of "B12" / "$B$12", or None."""
    match = _CELL.match(text or "")
    if not match:
        return None
    col, row = col_number(match.group(2)), int(match.group(4))
    if not (1 <= col <= MAX_COL and 1 <= row <= MAX_ROW):
        return None
    return col, row


def unquote(sheet):
    if sheet and sheet.startswith("'"):
        return sheet[1:-1].replace("''", "'")
    return sheet


def quote(sheet):
    """A sheet name as a reference writes it."""
    if re.match(r"^[A-Za-z_\u00a1-\uffff][\w.\u00a1-\uffff]*$", sheet) and \
            not re.match(r"^[A-Za-z]{1,3}[0-9]+$", sheet) and \
            sheet.upper() not in ("TRUE", "FALSE"):
        return sheet
    return "'%s'" % sheet.replace("'", "''")


class Ref:
    """A reference: `sheet` (None: the formula's own sheet), `kind` cell |
    area | cols | rows, the bounds (1-based, None for the open side of a
    whole column or row) and which parts are absolute ($)."""

    __slots__ = ("sheet", "sheet_text", "kind", "c1", "r1", "c2", "r2", "absolute")

    def __init__(self, sheet, kind, c1, r1, c2, r2, absolute, sheet_text=None):
        self.sheet = sheet
        self.sheet_text = sheet_text
        self.kind = kind
        self.c1, self.r1, self.c2, self.r2 = c1, r1, c2, r2
        self.absolute = absolute        # (c1, r1, c2, r2)

    def copy(self, **changes):
        out = Ref(self.sheet, self.kind, self.c1, self.r1, self.c2, self.r2, self.absolute,
                  self.sheet_text)
        for key, value in changes.items():
            setattr(out, key, value)
        return out

    @property
    def rows(self):
        return (1, MAX_ROW) if self.kind == "cols" else (self.r1, self.r2)

    @property
    def cols(self):
        return (1, MAX_COL) if self.kind == "rows" else (self.c1, self.c2)

    def text(self):
        a = self.absolute
        if self.kind == "cols":
            body = "%s%s:%s%s" % ("$" if a[0] else "", col_letters(self.c1),
                                  "$" if a[2] else "", col_letters(self.c2))
        elif self.kind == "rows":
            body = "%s%d:%s%d" % ("$" if a[1] else "", self.r1, "$" if a[3] else "", self.r2)
        else:
            body = "%s%s%s%d" % ("$" if a[0] else "", col_letters(self.c1),
                                 "$" if a[1] else "", self.r1)
            if self.kind == "area":
                body += ":%s%s%s%d" % ("$" if a[2] else "", col_letters(self.c2),
                                       "$" if a[3] else "", self.r2)
        if self.sheet is None:
            return body
        return "%s!%s" % (self.sheet_text or quote(self.sheet), body)

    def __repr__(self):
        return "Ref(%s)" % self.text()


def _ref(match):
    sheet_text = match.group("sheet")
    sheet = unquote(sheet_text) if sheet_text else None
    if sheet is not None and ":" in sheet:
        raise Unsupported("3D reference")
    if match.group("cell"):
        ends = []
        for part in match.group("cell").split(":"):
            cell = re.match(r"^(\$?)([A-Z]+)(\$?)([0-9]+)$", part)
            ends.append((col_number(cell.group(2)), int(cell.group(4)),
                         bool(cell.group(1)), bool(cell.group(3))))
        (c1, r1, ca1, ra1), (c2, r2, ca2, ra2) = ends[0], ends[-1]
        for col, row in ((c1, r1), (c2, r2)):
            if not (1 <= col <= MAX_COL and 1 <= row <= MAX_ROW):
                raise Unsupported("reference out of the sheet")
        return Ref(sheet, "area" if len(ends) == 2 else "cell", c1, r1, c2, r2,
                   (ca1, ra1, ca2, ra2), sheet_text)
    if match.group("cols"):
        first, second = match.group("cols").split(":")
        c1, c2 = col_number(first.lstrip("$")), col_number(second.lstrip("$"))
        if not (1 <= c1 <= MAX_COL and 1 <= c2 <= MAX_COL):
            raise Unsupported("reference out of the sheet")
        return Ref(sheet, "cols", c1, None, c2, None,
                   (first.startswith("$"), False, second.startswith("$"), False), sheet_text)
    first, second = match.group("rows").split(":")
    r1, r2 = int(first.lstrip("$")), int(second.lstrip("$"))
    if not (1 <= r1 <= MAX_ROW and 1 <= r2 <= MAX_ROW):
        raise Unsupported("reference out of the sheet")
    return Ref(sheet, "rows", None, r1, None, r2,
               (False, first.startswith("$"), False, second.startswith("$")), sheet_text)


class Token:
    __slots__ = ("kind", "text", "value")

    def __init__(self, kind, text, value=None):
        self.kind = kind        # ws str num bool err ref name func struct array op
        self.text = text
        self.value = value

    def __repr__(self):
        return "Token(%s, %r)" % (self.kind, self.text)


def _bracket(text, start):
    """The end of the bracket group opening at `start`."""
    depth, i = 0, start
    while i < len(text):
        if text[i] == "'" and i + 1 < len(text):     # an escaped character in a column name
            i += 2
            continue
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise Unsupported("unclosed bracket")


def tokens(text):
    text = text or ""
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch in " \t\r\n":
            j = i
            while j < len(text) and text[j] in " \t\r\n":
                j += 1
            out.append(Token("ws", text[i:j]))
            i = j
            continue
        if ch == '"':
            j = i + 1
            while True:
                j = text.find('"', j)
                if j < 0:
                    raise Unsupported("unclosed string")
                if text[j + 1:j + 2] == '"':
                    j += 2
                    continue
                break
            out.append(Token("str", text[i:j + 1], text[i + 1:j].replace('""', '"')))
            i = j + 1
            continue
        if ch == "#":
            match = _ERROR.match(text, i)
            if not match:
                raise Unsupported("unknown error literal")
            out.append(Token("err", match.group(0), XlError(match.group(0))))
            i = match.end()
            continue
        match = _REF.match(text, i)
        if match:
            out.append(Token("ref", match.group(0), _ref(match)))
            i = match.end()
            continue
        match = _SHEET_NAME.match(text, i)
        if match:
            sheet = unquote(match.group("sheet"))
            if ":" in sheet:
                raise Unsupported("3D reference")
            out.append(Token("name", match.group(0), (sheet, match.group("name"))))
            i = match.end()
            continue
        match = _NUMBER.match(text, i)
        if match and not (i and (text[i - 1].isalnum() or text[i - 1] in "_.")):
            out.append(Token("num", match.group(0), float(match.group(0))))
            i = match.end()
            continue
        match = _FUNC.match(text, i)
        if match:
            out.append(Token("func", match.group(0), match.group(1).upper()))
            i = match.end()
            continue
        match = _BOOL.match(text, i)
        if match:
            out.append(Token("bool", match.group(0), match.group(1).upper() == "TRUE"))
            i = match.end()
            continue
        if ch == "[":
            j = _bracket(text, i)
            out.append(Token("struct", text[i:j]))
            i = j
            continue
        match = _NAME.match(text, i)
        if match:
            j = match.end()
            if text[j:j + 1] == "[":
                j = _bracket(text, j)
                out.append(Token("struct", text[i:j], match.group(0)))
            else:
                out.append(Token("name", text[i:j], (None, match.group(0))))
            i = j
            continue
        if ch == "{":
            j = i + 1
            while j < len(text) and text[j] != "}":
                if text[j] == '"':
                    j = text.find('"', j + 1)
                    if j < 0:
                        raise Unsupported("unclosed string")
                j += 1
            if j >= len(text):
                raise Unsupported("unclosed array")
            out.append(Token("array", text[i:j + 1]))
            i = j + 1
            continue
        for op in _OPS:
            if text.startswith(op, i):
                out.append(Token("op", op))
                i += len(op)
                break
        else:
            raise Unsupported("unexpected character %r" % ch)
    return out


def references(text):
    """The Refs of a formula, in order."""
    return [token.value for token in tokens(text) if token.kind == "ref"]


def rewrite(text, change):
    """`text` with every reference replaced by change(ref) (a Ref, or None to
    keep it); the rest of the formula as written."""
    parts, changed = [], False
    for token in tokens(text):
        if token.kind == "ref":
            new = change(token.value)
            if new is not None:
                parts.append(new.text())
                changed = True
                continue
        parts.append(token.text)
    return "".join(parts) if changed else text


def shift(text, rows, cols):
    """A shared formula as it reads `rows` rows and `cols` columns away from
    its first cell."""
    def move(ref):
        a = ref.absolute
        c1, r1, c2, r2 = ref.c1, ref.r1, ref.c2, ref.r2
        if c1 is not None:
            c1 = c1 if a[0] else c1 + cols
            c2 = c2 if a[2] else c2 + cols
        if r1 is not None:
            r1 = r1 if a[1] else r1 + rows
            r2 = r2 if a[3] else r2 + rows
        for col in (c1, c2):
            if col is not None and not 1 <= col <= MAX_COL:
                raise Unsupported("a shared formula moves off the sheet")
        for row in (r1, r2):
            if row is not None and not 1 <= row <= MAX_ROW:
                raise Unsupported("a shared formula moves off the sheet")
        return ref.copy(c1=c1, r1=r1, c2=c2, r2=r2)
    return rewrite(text, move)


# -- evaluation --------------------------------------------------------------------------

class XlError(str):
    """An Excel error value (#DIV/0!, #VALUE!, ...)."""


DIV0 = XlError("#DIV/0!")
VALUE = XlError("#VALUE!")
NAME = XlError("#NAME?")
NUM = XlError("#NUM!")


class Range:
    def __init__(self, values):
        self.values = values        # [[value]] by row

    def flat(self):
        for row in self.values:
            for value in row:
                yield value


class _Parser:
    def __init__(self, text):
        self.items = [token for token in tokens(text) if token.kind != "ws"]
        self.at = 0

    def peek(self):
        return self.items[self.at] if self.at < len(self.items) else None

    def take(self):
        token = self.peek()
        self.at += 1
        return token

    def op(self, *ops):
        token = self.peek()
        if token is not None and token.kind == "op" and token.text in ops:
            self.at += 1
            return token.text
        return None

    def parse(self):
        node = self.comparison()
        if self.peek() is not None:
            raise Unsupported("unexpected %r" % self.peek().text)
        return node

    def comparison(self):
        node = self.concat()
        while True:
            op = self.op("=", "<>", "<", ">", "<=", ">=")
            if op is None:
                return node
            node = ("bin", op, node, self.concat())

    def concat(self):
        node = self.additive()
        while self.op("&"):
            node = ("bin", "&", node, self.additive())
        return node

    def additive(self):
        node = self.multiplicative()
        while True:
            op = self.op("+", "-")
            if op is None:
                return node
            node = ("bin", op, node, self.multiplicative())

    def multiplicative(self):
        node = self.power()
        while True:
            op = self.op("*", "/")
            if op is None:
                return node
            node = ("bin", op, node, self.power())

    def power(self):
        node = self.unary()
        while self.op("^"):
            node = ("bin", "^", node, self.unary())
        return node

    def unary(self):
        op = self.op("-", "+")
        if op == "-":
            return ("neg", self.unary())
        if op == "+":
            return self.unary()
        node = self.primary()
        while self.op("%"):
            node = ("pct", node)
        return node

    def primary(self):
        token = self.take()
        if token is None:
            raise Unsupported("the formula ends early")
        if token.kind in ("num", "str", "bool", "err"):
            return ("const", token.value)
        if token.kind == "ref":
            return ("ref", token.value)
        if token.kind == "name":
            return ("name",) + tuple(token.value)
        if token.kind == "func":
            args = []
            if self.op(")"):
                return ("call", token.value, args)
            while True:
                nxt = self.peek()
                if nxt is not None and nxt.kind == "op" and nxt.text in (",", ")"):
                    args.append(("empty",))
                else:
                    args.append(self.comparison())
                if self.op(")"):
                    return ("call", token.value, args)
                if not self.op(","):
                    raise Unsupported("a function's arguments")
        if token.kind == "op" and token.text == "(":
            node = self.comparison()
            if not self.op(")"):
                raise Unsupported("unclosed parenthesis")
            return node
        raise Unsupported("%s is not computed here" % token.kind)


def parse(text):
    return _Parser(text).parse()


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def number(value):
    if isinstance(value, XlError):
        return value
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if _is_number(value):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return VALUE


def text_of(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if _is_number(value):
        return general(value)
    return str(value)


def general(value):
    """A number as Excel's General format writes it (up to 15 significant digits)."""
    value = float(value)
    if value.is_integer() and abs(value) < 1e15:
        return "%d" % value
    return ("%.15g" % value).replace("e+0", "E+").replace("e-0", "E-").replace("e", "E")


def truth(value):
    if isinstance(value, XlError):
        return value
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if _is_number(value):
        return value != 0
    upper = str(value).strip().upper()
    if upper in ("TRUE", "FALSE"):
        return upper == "TRUE"
    return VALUE


def _rank(value):
    if isinstance(value, bool):
        return 2
    if isinstance(value, str):
        return 1
    return 0


def compare(op, left, right):
    if left is None:
        left = "" if isinstance(right, str) and not isinstance(right, XlError) else \
            (False if isinstance(right, bool) else 0.0)
    if right is None:
        right = "" if isinstance(left, str) else (False if isinstance(left, bool) else 0.0)
    if _rank(left) != _rank(right):
        a, b = _rank(left), _rank(right)
    elif isinstance(left, str):
        a, b = left.casefold(), right.casefold()
    else:
        a, b = left, right
    return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b,
            ">=": a >= b}[op]


def excel_round(value, digits):
    quantum = decimal.Decimal(1).scaleb(-int(digits))
    try:
        rounded = decimal.Decimal(repr(float(value))).quantize(quantum,
                                                              rounding=decimal.ROUND_HALF_UP)
    except decimal.InvalidOperation:
        return NUM
    return float(rounded)


class Evaluator:
    """Computes the formulas of a workbook. `cells(sheet, col, row)` gives
    (value, formula) of a cell (formula None for a constant, the sheet name as
    the workbook writes it); `names` maps (sheet or None, name casefolded) to
    a defined name's formula; `sheets` are the sheet names."""

    MAX_RANGE = 200000

    def __init__(self, cells, names=None, sheets=()):
        self.cells = cells
        self.names = names or {}
        self.sheets = {name.casefold(): name for name in sheets}
        self._memo = {}
        self._active = set()

    def _sheet(self, name, own):
        if name is None:
            return own
        found = self.sheets.get(name.casefold())
        if found is None:
            raise Unsupported("no sheet %s" % name)
        return found

    def value(self, sheet, col, row):
        """The value of a cell; Unsupported when its formula is not computed here."""
        key = (sheet, col, row)
        if key in self._memo:
            found = self._memo[key]
            if isinstance(found, Unsupported):
                raise found
            return found
        value, formula = self.cells(sheet, col, row)
        if formula is None:
            return value
        if key in self._active:
            raise Unsupported("circular reference")
        self._active.add(key)
        try:
            result = self.formula(formula, sheet)
        except Unsupported as e:
            self._memo[key] = e
            raise
        except RecursionError:
            self._memo[key] = Unsupported("too deep")
            raise self._memo[key]
        finally:
            self._active.discard(key)
        self._memo[key] = result
        return result

    def formula(self, text, sheet):
        result = self._eval(parse(text), sheet)
        if isinstance(result, Range):
            result = self._scalar(result)
        if result is None:
            return 0.0
        if _is_number(result) and not math.isfinite(result):
            return NUM
        return result

    def _range(self, ref, sheet):
        sheet = self._sheet(ref.sheet, sheet)
        if ref.kind in ("cols", "rows"):
            raise Unsupported("whole column or row")
        r1, r2 = sorted((ref.r1, ref.r2))
        c1, c2 = sorted((ref.c1, ref.c2))
        if (r2 - r1 + 1) * (c2 - c1 + 1) > self.MAX_RANGE:
            raise Unsupported("range too large")
        return Range([[self.value(sheet, c, r) for c in range(c1, c2 + 1)]
                      for r in range(r1, r2 + 1)])

    @staticmethod
    def _scalar(value):
        if isinstance(value, Range):
            if len(value.values) == 1 and len(value.values[0]) == 1:
                return value.values[0][0]
            raise Unsupported("a range where one value is needed")
        return value

    def _name(self, scope, name, sheet):
        key = name.casefold()
        text = None
        if scope is not None:
            text = self.names.get((self._sheet(scope, sheet).casefold(), key))
        else:
            text = self.names.get((sheet.casefold(), key)) if sheet else None
            if text is None:
                text = self.names.get((None, key))
        if text is None:
            return NAME
        guard = ("name", key)
        if guard in self._active:
            raise Unsupported("circular name")
        self._active.add(guard)
        try:
            return self._eval(parse(text), sheet)
        finally:
            self._active.discard(guard)

    def _eval(self, node, sheet):
        kind = node[0]
        if kind == "const":
            return node[1]
        if kind == "empty":
            return None
        if kind == "ref":
            ref = node[1]
            if ref.kind == "cell":
                return self.value(self._sheet(ref.sheet, sheet), ref.c1, ref.r1)
            return self._range(ref, sheet)
        if kind == "name":
            return self._name(node[1], node[2], sheet)
        if kind == "neg":
            value = number(self._scalar(self._eval(node[1], sheet)))
            return value if isinstance(value, XlError) else -value
        if kind == "pct":
            value = number(self._scalar(self._eval(node[1], sheet)))
            return value if isinstance(value, XlError) else value / 100.0
        if kind == "bin":
            return self._binary(node[1], self._scalar(self._eval(node[2], sheet)),
                                self._scalar(self._eval(node[3], sheet)))
        if kind == "call":
            return self._call(node[1], node[2], sheet)
        raise Unsupported(kind)

    @staticmethod
    def _binary(op, left, right):
        for value in (left, right):
            if isinstance(value, XlError):
                return value
        if op == "&":
            return text_of(left) + text_of(right)
        if op in ("=", "<>", "<", ">", "<=", ">="):
            return compare(op, left, right)
        a, b = number(left), number(right)
        for value in (a, b):
            if isinstance(value, XlError):
                return value
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            return DIV0 if b == 0 else a / b
        try:
            result = a ** b
        except (OverflowError, ZeroDivisionError):
            return NUM
        return NUM if isinstance(result, complex) else float(result)

    def _numbers(self, args, sheet, count=False):
        """The numbers of aggregate arguments, or the first error. A range gives
        its numbers only; a direct argument is taken as a number (TRUE is 1).
        COUNT (`count`) skips what is not a number, errors included."""
        out = []
        for arg in args:
            value = self._eval(arg, sheet)
            if isinstance(value, Range):
                for item in value.flat():
                    if isinstance(item, XlError):
                        if not count:
                            return item
                    elif _is_number(item):
                        out.append(float(item))
                continue
            if value is None and arg[0] == "empty":
                if count:
                    continue
                value = 0.0
            converted = number(value)
            if isinstance(converted, XlError):
                if count:
                    continue
                return converted
            out.append(converted)
        return out

    def _call(self, name, args, sheet):
        if name == "IF":
            if not 1 <= len(args) <= 3:
                raise Unsupported("IF arguments")
            test = truth(self._scalar(self._eval(args[0], sheet)))
            if isinstance(test, XlError):
                return test
            if test:
                return self._eval(args[1], sheet) if len(args) > 1 else True
            if len(args) < 3:
                return False
            return self._eval(args[2], sheet)
        if name in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT"):
            values = self._numbers(args, sheet, count=name == "COUNT")
            if isinstance(values, XlError):
                return values
            if name == "SUM":
                return math.fsum(values)
            if name == "COUNT":
                return float(len(values))
            if name == "AVERAGE":
                return DIV0 if not values else math.fsum(values) / len(values)
            if not values:
                return 0.0
            return min(values) if name == "MIN" else max(values)
        if name == "ABS":
            if len(args) != 1:
                raise Unsupported("ABS arguments")
            value = number(self._scalar(self._eval(args[0], sheet)))
            return value if isinstance(value, XlError) else abs(value)
        if name == "ROUND":
            if len(args) != 2:
                raise Unsupported("ROUND arguments")
            value = number(self._scalar(self._eval(args[0], sheet)))
            digits = number(self._scalar(self._eval(args[1], sheet)))
            for item in (value, digits):
                if isinstance(item, XlError):
                    return item
            return excel_round(value, math.trunc(digits))
        raise Unsupported("function %s" % name)
