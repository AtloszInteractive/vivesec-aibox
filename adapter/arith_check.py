"""Small calculations of an answer, checked by arithmetic (test 6, V7), and figures
with a broken digit grouping (V9).

V7: the strict chat (qwen4) was told to compute nothing, so it sent even "how many
hours in total" to the task button. A small calculation is allowed again when the
answer writes it out as an equation whose operands the sources write:

    8 + 6,5 + 4 = 18,5 óra          (8 + 6 + 4) / 3 = 6          1 200 Ft × 3 = 3 600 Ft

The box recomputes each equation. Its result is supported when the equation holds
and every operand is a figure of the sources (its value, not a few of its digits),
the result of an earlier equation of the answer, a unit constant (60, 100, 1000) or
the number of items an average divides by. A result the equation does not give, and
an operand no source writes, are unsupported. A count is supported when the answer
lists what it counts ("3 ticket (T-101, T-102, T-105)", or a bullet list after it).

Numbers are read in the four answer languages: "1,234.5" (English), "1.234,5"
(German, Danish), "1 234,5" (Hungarian, Danish); an equation holds when one reading
of all its figures (dot or comma decimals; a percent as itself or as a fraction)
makes it hold.

V9: "2 340 00 Ft" (right: 2 340 000) read as the digits 234000, a part of the
source's 2340000, and passed. A figure whose space groups are not all three digits
long is supported only when a source writes it exactly so.

X1 (test 8): a calculation the box cannot fully check is not a fabrication. A number a
source writes as a word ("tizenkét havi díj", "three months") is a source figure. An
equation that holds, has an operand a source gives, and whose other operands are
calendar factors ("12 × 4 850 000": an "annual" fee), follow by one operation from the
source figures on its line ("19 100 m² × 29 Ft" next to "312 → 341"), or are a source
figure times a calendar factor or a small number a source writes, is unchecked: its
results are reported (`Result.unchecked_results`) so the caller marks them instead of
replacing the answer. A figure written outside an equation that follows the same way is
found by `implicit()`. A wrong result, an unsourced term of a sum ("8 + 5" for the
source's 8 + 4) and an equation with no source figure stay unsupported.

X13 (test 8): figures a calculation derives from the sources are given, not guessed.
The days and months of a date range on a source line ("2026-06-01 – 2026-08-29": 90
nap), a time constant the answer names with its unit ("44 640 perc", 60 perc, 24 óra),
and the sum of several source figures of one column ("120 perc; 73 perc": 193 perc) are
operands like source figures. Outside an equation, a figure is supported when it is
such a given value, the sum of checked figures of the answer with the same unit, or
the percentage (rounded or truncated) of two figures on its line ("670 000 Ft, ez
20,9%"). A day or time factor no source gives is unchecked, not unsupported. A code
before an equation ("KRT-0450 árhatása 19 100 m² × ...") no longer joins its operand.

Pure stdlib, no I/O.
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

import date_check

_SPACE = " \u00a0\u202f"
_NUMBER = (r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?"
           r"|\d{1,3}(?:\.\d{3})+(?:,\d+)?"
           r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?"
           r"|\d+(?:[.,]\d+)?")
_CURRENCY = r"(?:[$€£]|EUR|USD|HUF|DKK)"
# A unit after a figure: "%", "Ft", "óra", "perc", "nap", "db", "kr.", "hours"; X48: a
# compound one too ("450 Ft/m²/nap"), a "/" right before letters.
_UNIT = r"(?:%|(?![xX](?![^\W\d_]))[^\W\d_]{1,12}\.?(?:/[^\W\d_]{1,8})*)"
_OPERAND = r"(?:%s\s?)?(?<![\w.,])(?:%s)(?![\d])(?:\s?%s)?" % (_CURRENCY, _NUMBER, _UNIT)
# One pass over the text, token by token (no nested quantifiers: linear on any input).
_TOKEN = re.compile(r"(?P<num>%s)|(?P<op>[+×·*÷/−=≈()]|(?<=\s)[-–xX:](?=\s))" % _OPERAND)
_GAP = re.compile(r"[ \t\u00a0\u202f]*")
_NUM_IN = re.compile(_NUMBER)
_DATE = re.compile(r"(?<!\d)(?:\d{4}\s?[-./]\s?\d{1,2}\s?[-./]\s?\d{1,2}"
                   r"|\d{1,2}\.\s?\d{1,2}\.\s?\d{4})(?!\d)")
_CONSTANTS = {Decimal(60), Decimal(100), Decimal(1000)}

# "3 ticket (A, B, C)", "3 tétel: A, B és C", "4 items:\n- A\n- B ..."
_COUNT = re.compile(r"(?<![\w.,])(\d{1,2})(?:\s+[^\W\d_][\w\-]*){1,3}\s*(?:\(([^()\n]+)\)|:"
                    r"[ \t]*([^\n]*))")
_ITEM_SPLIT = re.compile(r"\s*[,;]\s*|\s+(?:és|valamint|and|und|sowie|og)\s+", re.IGNORECASE)
_BULLET = re.compile(r"[ \t]*(?:[-*•]|\d+[.)])\s+\S")

# V9: "2 340 00", "2 34 000": space groups after the first that are not all 3 digits.
_GROUPED = re.compile(r"(?<![\w.,])\d{1,3}(?:[ \u00a0\u202f]\d{1,3}){2,}(?![\d])")


def _nfc(text):
    return unicodedata.normalize("NFC", text or "")


# X48 (test 9): "16 338 000 × 0,92 = **15 030 960 Ft**" -- an emphasis parted the result
# from its equation. Blanked to spaces, so every offset stays.
_EMPHASIS = re.compile(r"\*\*|__")


def _plain(text):
    return _EMPHASIS.sub(lambda match: " " * len(match.group(0)), _nfc(text))


# X48: a percent the sources write ("legfeljebb 8% kedvezmény", "27 százalék").
_PERCENT_IN = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d+)?)[ \u00a0\u202f]?"
                         r"(?:%|sz[aá]zal[eé]k|percent|prozent|procent)", re.IGNORECASE)


def percent_factors(texts):
    """X48 (test 9): the factors a percent of the sources makes: p/100, and 1 - p/100 and
    1 + p/100 ("× 0,92" for a discount of 8%, "× 1,27" for a 27% tax)."""
    out = set()
    for text in texts:
        for match in _PERCENT_IN.finditer(_nfc(text)):
            for comma_decimal in (True, False):
                value = _value(match.group(1), comma_decimal)
                if value is None or not 0 < value <= 100:
                    continue
                share = value / 100
                out.update((share, 1 + share))
                if share < 1:
                    out.add(1 - share)
    return out


def _digits(text):
    return re.sub(r"\D", "", text)


def _value(token, comma_decimal):
    """The value of a number token in one reading, None when the token is not a number
    in it ("12,5" in English, "1,234.5" in German)."""
    text = re.sub("[%s]" % _SPACE, "", token)
    thousands, decimal = (".", ",") if comma_decimal else (",", ".")
    if text.count(decimal) > 1:
        return None
    whole, _, fraction = text.partition(decimal)
    if thousands in whole:
        if not re.fullmatch(r"\d{1,3}(?:%s\d{3})+" % re.escape(thousands), whole):
            return None
        whole = whole.replace(thousands, "")
    if not whole.isdigit() or (fraction and not fraction.isdigit()):
        return None
    try:
        return Decimal(whole + ("." + fraction if fraction else ""))
    except InvalidOperation:
        return None


def _decimals(token):
    """The decimals a figure shows ("18,5" -> 1), for the rounding tolerance."""
    text = re.sub("[%s]" % _SPACE, "", token)
    match = re.search(r"[.,](\d+)$", text)
    if not match:
        return 0
    return len(match.group(1))


def _word_numbers():
    """{word: value} of the numbers 2-99 written as words (HU, EN, DE, DA). One is left
    out (an article in every language), and words that are common words of another
    language ("to", "fire", "ni", "ti") too."""
    words = {}
    hu_units = {"két": 2, "kettő": 2, "három": 3, "négy": 4, "öt": 5, "hat": 6, "hét": 7,
                "nyolc": 8, "kilenc": 9}
    hu_tens = {"tizen": 10, "huszon": 20, "harminc": 30, "negyven": 40, "ötven": 50,
               "hatvan": 60, "hetven": 70, "nyolcvan": 80, "kilencven": 90}
    words.update(hu_units)
    words.update({"tíz": 10, "húsz": 20})
    for prefix, tens in hu_tens.items():
        if tens >= 30:
            words[prefix] = tens
        for unit, value in dict(hu_units, egy=1).items():
            words[prefix + unit] = tens + value
    en_units = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9}
    words.update(en_units)
    words.update({"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
                  "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
                  "nineteen": 19})
    for name, tens in (("twenty", 20), ("thirty", 30), ("forty", 40), ("fifty", 50),
                       ("sixty", 60), ("seventy", 70), ("eighty", 80), ("ninety", 90)):
        words[name] = tens
        for unit, value in dict(en_units, one=1).items():
            words["%s-%s" % (name, unit)] = tens + value
    de_units = {"zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7,
                "acht": 8, "neun": 9}
    words.update(de_units)
    words.update({"zehn": 10, "elf": 11, "zwölf": 12, "dreizehn": 13, "vierzehn": 14,
                  "fünfzehn": 15, "sechzehn": 16, "siebzehn": 17, "achtzehn": 18,
                  "neunzehn": 19})
    for name, tens in (("zwanzig", 20), ("dreißig", 30), ("vierzig", 40), ("fünfzig", 50),
                       ("sechzig", 60), ("siebzig", 70), ("achtzig", 80), ("neunzig", 90)):
        words[name] = tens
        for unit, value in dict(de_units, ein=1, zwei=2).items():
            words["%sund%s" % (unit, name)] = tens + value
    da_units = {"tre": 3, "fem": 5, "seks": 6, "syv": 7, "otte": 8}
    words.update(da_units)
    words.update({"elleve": 11, "tolv": 12, "tretten": 13, "fjorten": 14, "femten": 15,
                  "seksten": 16, "sytten": 17, "atten": 18, "nitten": 19})
    for name, tens in (("tyve", 20), ("tredive", 30), ("fyrre", 40), ("halvtreds", 50),
                       ("tres", 60), ("halvfjerds", 70), ("firs", 80), ("halvfems", 90)):
        words[name] = tens
        for unit, value in dict(da_units, en=1, et=1, to=2, fire=4, ni=9).items():
            words["%sog%s" % (unit, name)] = tens + value
    return words


_WORDS = _word_numbers()
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)?")


def word_values(texts):
    """The values the texts write as number words ("tizenkét", "three", "zwölf")."""
    values = set()
    for text in texts:
        for match in _WORD.finditer(_nfc(text).lower()):
            value = _WORDS.get(match.group(0))
            if value is not None:
                values.add(Decimal(value))
    return values


def word_value(word):
    """The value of one number word ("hetvenkét" -> 72), None for any other word."""
    return _WORDS.get(_nfc(word or "").lower())


def source_values(texts):
    """The values the texts write as figures of their own (dates and codes left out),
    in both readings of a decimal mark, and as number words."""
    values = word_values(texts)
    for text in texts:
        text = _DATE.sub(" ", _nfc(text))
        for match in _NUM_IN.finditer(text):
            start, end = match.span()
            token = match.group(0)
            code = start > 1 and text[start - 1] == "-" and text[start - 2].isalpha()
            if code and "," in token:
                # "T-101,45": a code, then the next CSV field
                token = token.split(",", 1)[1]
                start = end - len(token)
            elif code:
                continue
            if re.search("[%s]" % _SPACE, token):
                # "Kiss Anna 8 120" may be two columns as well as 8120
                values.update(Decimal(part) for part in
                              re.split("[%s]" % _SPACE, token.split(",")[0]))
            before = text[start - 1] if start else ""
            after = text[end] if end < len(text) else ""
            if "," in token and (before == "," or after == ","):
                # a CSV row: "Kiss,8,6,4" holds 8, 6 and 4
                values.update(Decimal(part) for part in token.split(",") if part.isdigit())
            for comma_decimal in (True, False):
                value = _value(token, comma_decimal)
                if value is not None:
                    values.add(value)
    return values


_OPS = {"×": "*", "·": "*", "x": "*", "X": "*", "÷": "/", ":": "/", "−": "-", "–": "-",
        "≈": "="}


def _runs(text):
    """Runs of math tokens [(kind, text, percent, start, end)] with only spaces between."""
    runs, run, last = [], [], None
    for match in _TOKEN.finditer(text):
        # X13: two figures with no operator between ("KRT-0450 árhatása 19 100 m² × ...")
        # start a new run
        if run and (not _GAP.fullmatch(text, last, match.start())
                    or (match.group("num") and run[-1][0] == "num")):
            runs.append(run)
            run = []
        if match.group("num"):
            token = match.group("num")
            number = _NUM_IN.search(token)
            run.append(("num", number.group(0), "%" in token[number.end():],
                        match.start(), match.end()))
        else:
            op = match.group("op")
            run.append(("op", _OPS.get(op, op), False, match.start(), match.end()))
        last = match.end()
    if run:
        runs.append(run)
    return runs


class _Parser:
    """Recursive descent over one side's tokens; numbers become values by `read`."""

    def __init__(self, tokens, read):
        self.tokens, self.read, self.pos = tokens, read, 0
        self.divisors = []  # (number token index, items in the parenthesis it divides)
        self._last_group = 0
        self.groups = []  # X48: the values of its parentheses ("(341 − 312)": 29)

    def peek(self):
        return self.tokens[self.pos][1] if self.pos < len(self.tokens) else None

    def expr(self):
        value, terms = self.term(), 1
        while self.peek() in ("+", "-"):
            op = self.peek()
            self.pos += 1
            right = self.term()
            value = value + right if op == "+" else value - right
            terms += 1
        return value, terms

    def term(self):
        value = self.factor()
        while self.peek() in ("*", "/"):
            op = self.peek()
            self.pos += 1
            closed = self.pos > 1 and self.tokens[self.pos - 2][1] == ")"
            at = self.pos
            right = self.factor()
            if op == "*":
                value = value * right
            else:
                if right == 0:
                    raise ZeroDivisionError
                if closed and self.tokens[at][0] == "num":
                    self.divisors.append((at, self._last_group))
                value = value / right
        return value

    def factor(self):
        if self.pos >= len(self.tokens):
            raise ValueError
        kind, text, _ = self.tokens[self.pos]
        if text == "(":
            self.pos += 1
            value, terms = self.expr()
            if self.peek() != ")":
                raise ValueError
            self.pos += 1
            self._last_group = terms
            self.groups.append(value)
            return value
        if kind != "num":
            raise ValueError
        self.pos += 1
        value = self.read(self.pos - 1)
        if value is None:
            raise ValueError
        return value


class _Equation:
    def __init__(self, start, end, sides):
        self.start, self.end, self.sides = start, end, sides


_MAX_TOKENS = 60  # a small calculation; a longer chain is left to the number check


def _equations(text):
    """[_Equation] of the text: its sides as token lists. A chain with no operator, a long
    one, or one next to a date ("2026-12-08 − 2026-10-31 = 38", date_check's business), is
    not one."""
    out = []
    for run in _runs(text):
        while run and run[0][1] in ("=", ")", "+", "*", "/"):
            run = run[1:]
        if run and run[0][1] == "-" and not text[
                text.rfind("\n", 0, run[0][3]) + 1:run[0][3]].strip():
            # X48 (UC07): a list bullet ("- 19 100 × (341 − 312) = ..."), no minus sign
            run = run[1:]
        while run and run[-1][1] in ("=", "(", "+", "-", "*", "/"):
            run = run[:-1]
        if not run or len(run) > _MAX_TOKENS or not any(t[1] == "=" for t in run):
            continue
        if run[0][1] == "(" and sum(t[1] == "(" for t in run) > sum(t[1] == ")" for t in run):
            run = run[1:]
        if run and run[-1][1] == ")" and \
                sum(t[1] == ")" for t in run) > sum(t[1] == "(" for t in run):
            run = run[:-1]
        if not run:
            continue
        start, end = run[0][3], run[-1][4]
        if _DATE.search(text, max(0, start - 12), min(len(text), end + 12)):
            continue
        sides, side = [], []
        for token in run:
            if token[1] == "=":
                sides.append(side)
                side = []
            elif token[1] == "+" and not side and sides:
                # 34/4 (UC07): "= 312 620 + 241 280 = +306 650 Ft", a sign, no addition
                continue
            else:
                side.append(token[:3])
        sides.append(side)
        if len(sides) < 2 or not all(sides) or not any(
                t[0] == "op" and t[1] not in "()" for s in sides for t in s):
            continue
        equation = _Equation(start, end, sides)
        trimmed = _label_first(equation)
        if trimmed is not None and _solve(equation) is None and _solve(trimmed) is not None:
            equation = trimmed
        out.append(equation)
    return out


def _after_label(text, equation):
    """X48 (UC19): "A legnagyobb kedvezmény 8% [#2]: 16 338 000 Ft × (1 − 0,08) = ..." is
    a label figure and a colon before the calculation, no division: the equation from
    the colon on, or None."""
    first = equation.sides[0]
    if len(first) < 4 or first[0][0] != "num" or first[1][1] != "/" or \
            first[2][0] != "num":
        return None
    colon = text.find(":", equation.start, equation.end)
    if colon < 0:
        return None
    return _Equation(colon + 1 + len(text[colon + 1:]) - len(text[colon + 1:].lstrip()),
                     equation.end, [first[2:]] + equation.sides[1:])


def _label_first(equation):
    """40/2 (AC2, UC24): "Augusztus 31 nap = 31 × 24 × 60 = 44 640 perc" opens with the
    label's figure, an operand of the next side, not a value the chain claims: the chain
    from the second side on, or None. The span stays the whole chain."""
    sides = equation.sides
    if len(sides) < 3 or len(sides[0]) != 1 or sides[0][0][0] != "num":
        return None
    label = _digits(sides[0][0][1])
    if not any(t[0] == "num" and _digits(t[1]) == label for t in sides[1]):
        return None
    return _Equation(equation.start, equation.end, sides[1:])


def _evaluate(equation, comma_decimal, percent_fraction):
    """[(value, tolerance, parser)] per side, or None when a side does not parse."""
    out = []
    for side in equation.sides:
        def read(index, side=side):
            _, token, percent = side[index]
            value = _value(token, comma_decimal)
            if value is not None and percent and percent_fraction:
                value = value / 100
            return value
        parser = _Parser(side, read)
        try:
            value, _ = parser.expr()
        except (ValueError, ZeroDivisionError, InvalidOperation):
            return None
        if parser.pos != len(side):
            return None
        numbers = [t for t in side if t[0] == "num"]
        single = len(side) == 1
        tolerance = (Decimal(5) / Decimal(10) ** (_decimals(numbers[0][1]) + 1)
                     if single else Decimal(0))
        out.append((value, tolerance, parser))
    return out


def _holds(equation, sides):
    """Whether all sides are equal. A result may round only a quotient (an average:
    "(8 + 6 + 5) / 3 = 6,33"); a sum, a difference or a product must be exact."""
    divides = any(t[1] == "/" for side in equation.sides for t in side)
    first = sides[0]
    for other in sides[1:]:
        gap = abs(first[0] - other[0])
        if gap and not (divides and gap < first[1] + other[1]):
            return False
    return True


def _unsourced(equation, comma_decimal, sides, have, derived, factors=frozenset()):
    """The operands no source, earlier result or constant gives: [(digits, value, factor)],
    `factor` when the operand multiplies or divides (next to × or ÷). X48: a factor a
    percent of the sources makes (`factors`: "× 0,92", "× (1 − 0,08)", "× 92%"), and the
    value of a parenthesis of another side ("19 100 × (341 − 312) = 19 100 × 29") are
    given too."""
    side_values = [side[0] for side in sides]
    out = []
    for number, (side, (_, _, parser)) in enumerate(zip(equation.sides, sides)):
        if len(side) == 1:
            continue
        divisors = dict(parser.divisors)
        groups = {value for other, (_, _, theirs) in enumerate(sides) if other != number
                  for value in theirs.groups}
        for index, (kind, token, percent) in enumerate(side):
            if kind != "num":
                continue
            value = _value(token, comma_decimal)
            if (value in have or value in derived or value in _CONSTANTS
                    or value in side_values or value in groups
                    or (index in divisors and value == divisors[index])
                    or _percent_factor(side, index, value, percent, comma_decimal, factors)):
                continue
            near = [side[i][1] for i in (index - 1, index + 1) if 0 <= i < len(side)]
            out.append((_digits(token), value, any(op in ("*", "/") for op in near)))
    return out


def _percent_factor(side, index, value, percent, comma_decimal, factors):
    """Whether the operand at `index` is a factor a source percent makes (X48): the factor
    itself, a percent figure of it ("92%"), or the 1 of "(1 − 0,08)"."""
    if not factors or value is None:
        return False
    if value in factors or (percent and value / 100 in factors):
        return True
    if value != 1 or index + 2 >= len(side) or side[index + 1][1] not in ("+", "-"):
        return False
    kind, token, other_percent = side[index + 2]
    other = _value(token, comma_decimal) if kind == "num" else None
    if other is None:
        return False
    other = other / 100 if other_percent else other
    return other < 1 and other in factors


def _anchored(equation, comma_decimal, have, derived, factors=frozenset()):
    """Whether an operand of the equation is a source figure, an earlier result or (X48)
    a factor a source percent makes (a constant is not)."""
    for side in equation.sides:
        if len(side) == 1:
            continue
        for kind, token, _ in side:
            if kind != "num":
                continue
            value = _value(token, comma_decimal)
            if value not in _CONSTANTS and (value in have or value in derived
                                            or value in factors):
                return True
    return False


_MAX_POOL = 40
# A factor of a calendar conversion no source needs to write: quarter (3 months), months
# per quarter... per year, days per week, hours per day, weeks and days per year.
_CALENDAR = {Decimal(v) for v in (3, 4, 6, 7, 12, 24, 52, 365)}
_SCALED_MIN = Decimal(100)
_DECIMAL_MIN = Decimal(1)


def _scaled(value, have):
    """Whether `value` is a figure of the sources (100 or more) multiplied or divided by a
    calendar factor or by a small whole number the sources write ("12 × 4 850 000"). 41/3
    (AD3, UC39): or multiplied by a small decimal the sources write ("91 000 Ft": 6,5 óra
    of a row and 14 000 Ft/óra of the fee list), an operand of a sum of such products."""
    factors = _CALENDAR | {v for v in have
                           if v == v.to_integral_value() and 2 <= v <= 100}
    for factor in factors:
        for base in (value / factor, value * factor):
            if base >= _SCALED_MIN and base in have:
                return True
    for factor in have:
        if factor != factor.to_integral_value() and _DECIMAL_MIN < factor <= 100 \
                and factor * 100 == (factor * 100).to_integral_value():
            if value / factor >= _SCALED_MIN and value / factor in have:
                return True
    return False


def _line(text, start, end):
    left = text.rfind("\n", 0, start) + 1
    right = text.find("\n", end)
    return left, (len(text) if right < 0 else right)


def _line_values(text, start, end, keep):
    """The values of the figures on the line of text[start:end] (dates and codes left out)
    that `keep` accepts, both readings of a decimal mark."""
    left, right = _line(text, start, end)
    line = _DATE.sub(lambda m: " " * len(m.group(0)), text[left:right])
    out = []
    for match in _NUM_IN.finditer(line):
        at = match.start()
        if at > 1 and line[at - 1] == "-" and line[at - 2].isalpha():
            continue
        for comma_decimal in (True, False):
            value = _value(match.group(0), comma_decimal)
            if value is not None and value not in out and keep(value):
                out.append(value)
    return out[:_MAX_POOL]


def _year(value):
    return value == value.to_integral_value() and 1900 <= value <= 2100


def _derivable(value, pool):
    """Whether one operation of two figures of `pool` gives `value` (a year is no term of
    a sum or difference; 0 and 1 are no operands)."""
    pool = [p for p in pool if p not in (0, 1) and p != value]
    for a in pool:
        for b in pool:
            if a * b == value or a / b == value:
                return True
            if not (_year(a) or _year(b)) and (a + b == value or a - b == value):
                return True
    return False


# X13 (test 8): minutes, hours and seconds of a day, week, month (28-31 days) and year. A
# figure the answer names with its unit ("a hónap 44 640 perc") is a constant, not a fact.
_TIME_CONSTANTS = {
    "minute": {Decimal(v) for v in (1440, 10080, 40320, 41760, 43200, 44640, 525600, 527040)},
    "hour": {Decimal(v) for v in (168, 672, 696, 720, 744, 8760, 8784)},
    "second": {Decimal(v) for v in (3600, 86400, 604800)},
}
_ALL_TIME = set().union(*_TIME_CONSTANTS.values())
_TIME_KINDS = {"minute", "hour", "second", "day"}
# Days of a month or a year: a factor no source needs to write either, but unchecked.
_PERIOD_DAYS = {Decimal(v) for v in (28, 29, 30, 31, 366)}
_DAY_WORD = re.compile(r"nap(?:ot|pal|ig|ja|j[aá]val|ra|on|os\w*|nyi|i)?|napt[aá]ri|days?"
                       r"|tage?n?|dage?n?|døgn\w*")
_UNIT_AFTER = re.compile(r"[ \u00a0\u202f]?(%|[^\W\d_]+\.?)")
_PERCENT_WORD = ("százal", "percent", "prozent", "procent")
_NO_UNIT = {"a", "az", "és", "of", "and", "og", "und", "the", "der", "die", "das", "is"}
_CELL_LABEL = re.compile(r"(?<![^\W\d_])([^\W\d_][^:;|\n]{0,40}?)\s*:\s*$")
_MAX_SUMS = 20000
_MIN_SUM = Decimal(100)


def _unit_kind(word):
    """'minute', 'hour', 'second', 'day' or 'other' for the unit word after a figure."""
    if not word:
        return None
    word = word.lower().rstrip(".")
    if word == "%" or word.startswith(_PERCENT_WORD):
        return "other"
    if word.startswith(("másodperc", "second", "sekund")) or word in ("mp", "s", "sec"):
        return "second"
    if word.startswith(("perc", "minut")) or word in ("min", "mins"):
        return "minute"
    if word.startswith(("ór", "hour", "stund")) or word in ("h", "std", "timer"):
        return "hour"
    if _DAY_WORD.fullmatch(word):
        return "day"
    return "other"


class _Figure:
    def __init__(self, token, values, start, end, unit):
        self.token, self.values, self.start, self.end = token, values, start, end
        self.digits = _digits(token)
        self.unit = (unit or "").lower().rstrip(".")
        self.kind = _unit_kind(unit)
        self.percent = unit == "%" or self.unit.startswith(_PERCENT_WORD)


def _figures(text):
    """[_Figure] of the text (dates and codes left out), with the unit word after each."""
    masked = _DATE.sub(lambda m: " " * len(m.group(0)), text)
    out = []
    for match in _NUM_IN.finditer(masked):
        at = match.start()
        if at > 1 and masked[at - 1] == "-" and masked[at - 2].isalpha():
            continue
        values = [v for v in (_value(match.group(0), c) for c in (True, False))
                  if v is not None]
        unit = _UNIT_AFTER.match(masked, match.end())
        out.append(_Figure(match.group(0), values, at, match.end(),
                           unit.group(1) if unit else None))
    return out


def _kinds(figures):
    """{value: the unit kinds the text names it with}."""
    out = {}
    for figure in figures:
        for value in figure.values:
            if figure.kind:
                out.setdefault(value, set()).add(figure.kind)
    return out


def _subset_sums(values, limit):
    """The sums of the subsets of `values` up to `limit`, None when there are too many."""
    sums = {Decimal(0)}
    for value in values[:_MAX_POOL]:
        sums |= {s + value for s in sums if s + value <= limit}
        if len(sums) > _MAX_SUMS:
            return None
    return sums


def _columns(sources):
    """{key: values} of the figures the sources write under one label ("Kiesés (perc):
    120; ...", a sheet's row record) or before one unit word in one source ("120 perc")."""
    groups = {}
    for index, text in enumerate(sources):
        text = _DATE.sub(lambda m: " " * len(m.group(0)), _nfc(text))
        for match in _NUM_IN.finditer(text):
            start = match.start()
            if start > 1 and text[start - 1] == "-" and text[start - 2].isalpha():
                continue
            value = _value(match.group(0), True)
            if value is None:
                value = _value(match.group(0), False)
            if value is None or value <= 0 or _year(value):
                continue
            cell = max(text.rfind(mark, 0, start) for mark in ";|\n\t") + 1
            label = _CELL_LABEL.search(text, cell, start)
            if label:
                groups.setdefault(("label", label.group(1).strip().lower()), []).append(value)
            unit = _UNIT_AFTER.match(text, match.end())
            word = unit.group(1).lower().rstrip(".") if unit else ""
            if word and word != "%" and word not in _NO_UNIT:
                groups.setdefault(("unit", index, word[:4]), []).append(value)
    return groups


def _fits(key, figure, line):
    """Whether a column of the sources may sum to `figure`: same unit, its unit in the
    column's label, or a word of the label on the figure's line."""
    if key[0] == "unit":
        return bool(figure.unit) and figure.unit[:4] == key[2]
    label = key[1]
    if figure.unit and len(figure.unit) >= 2 and figure.unit[:4] in label:
        return True
    return any(word[:5] in line for word in re.findall(r"[^\W\d_]{4,}", label))


def _given(text, figures, sources, have):
    """X13 (test 8): the values the sources give without writing them: the length of a
    date range (days, months), a sum of a column of theirs that a figure of the answer
    states ("120 perc; 73 perc" -> 193 perc), a time constant the answer names with its
    unit ("44 640 perc")."""
    days, months = date_check.spans(sources)
    given = {Decimal(v) for v in days | months}
    for figure in figures:
        for value in figure.values:
            if value in _TIME_CONSTANTS.get(figure.kind, ()):
                given.add(value)
    targets = [f for f in figures if not f.percent and
               not any(v in have or v in given for v in f.values)]
    targets = [(f, [v for v in f.values if v >= 2]) for f in targets]
    targets = [(f, values) for f, values in targets if values][:_MAX_POOL]
    if not targets:
        return given
    limit = max(v for _, values in targets for v in values)
    sums = {}
    for key, values in _columns(sources).items():
        for figure, figure_values in targets:
            left, right = _line(text, figure.start, figure.end)
            if not _fits(key, figure, text[left:right].lower()):
                continue
            if key not in sums:
                sums[key] = _subset_sums(values, limit) or set()
            given.update(v for v in figure_values if v in sums[key])
    return given


def _percent_of(figure, pool):
    """Whether a percent figure is a ratio of two figures of `pool` (a/b, (a-b)/b or
    (a-b)/a), rounded or cut to the decimals it shows."""
    decimals = _decimals(figure.token)
    half = Decimal(5) / Decimal(10) ** (decimals + 1)
    step = Decimal(1) / Decimal(10) ** decimals
    pool = [p for p in pool if p != 0]
    for shown in figure.values:
        for a in pool:
            for b in pool:
                if a == b:
                    continue
                for ratio in (a / b, (a - b) / b, (a - b) / a):
                    gap = abs(ratio) * 100 - shown
                    if abs(gap) <= half or 0 <= gap < step:
                        return True
    return False


class Result:
    """What the arithmetic check found in one answer."""

    def __init__(self):
        self.spans = []      # (start, end) of the equations it checked
        self.proven = set()  # digit strings of supported results and counts
        self.bad = []        # digit strings of wrong results and unsourced operands
        self.numbers = set()  # digit strings of every figure of the equations
        # X1: digit strings of the operands of an unchecked equation (a factor or a step
        # no source writes), the results of such equations as the text writes them, and
        # the values those results take (operands of later equations)
        self.unchecked = []
        self.unchecked_results = []
        self.unchecked_values = set()
        # X13: the values the answer's checked equations give (operands of later steps)
        self.values = set()
        # X48: digit strings of the calendar and clock operands of a time conversion
        # ("31" of "31 × 24 × 60 = 44 640"), constants wherever the answer writes them
        self.constants = set()
        # X48: digit strings of the results of equations that do not hold
        # ("16 338 000 × 0,92 = 15 130 960"): a false calculation, never a minor slip
        self.wrong = []


def _time_constant(unsourced, sides):
    """Whether an equation that holds is a time conversion: its operands no source gives
    are days of a month or a year and calendar or clock factors, and it gives a time
    constant ("31 × 24 × 60 = 44 640")."""
    clock = _PERIOD_DAYS | _CALENDAR | _CONSTANTS
    return all(value in clock for _, value, _ in unsourced) and \
        all(side[0] in _ALL_TIME for side in sides)


def _outside(text, figures, result, have, given, derived, factors=frozenset()):
    """X13 (test 8): the figures outside the equations that the sources give (`given`), that
    sum two or more checked figures of the answer ("összesen 302 500 Ft"), or that are a
    percentage of two checked figures on their line ("670 000 Ft, ez 20,9%"). X48: a
    factor a percent of the sources makes ("a 0,92-es szorzó", "a listaár 92%-a")."""
    def inside(figure):
        return any(s <= figure.start < e for s, e in result.spans)

    known = set(derived)
    for figure in figures:
        if not inside(figure) and any(v in given for v in figure.values):
            result.proven.add(figure.digits)
        elif not inside(figure) and factors and any(
                (v / 100 if figure.percent else v) in factors and
                (figure.percent or v != v.to_integral_value()) for v in figure.values):
            result.proven.add(figure.digits)

    def checked(figure):
        return figure.digits in result.proven or any(v in have or v in known
                                                     for v in figure.values)

    terms = {}
    for figure in figures:
        if checked(figure) and not figure.percent:
            for value in figure.values:
                if value > 0 and not _year(value):
                    terms.setdefault(figure.unit[:4], set()).add(value)
                    break
    for figure in figures:
        if inside(figure) or figure.percent or checked(figure):
            continue
        targets = [v for v in figure.values if v >= _MIN_SUM]
        pool = sorted(terms.get(figure.unit[:4], set()) if figure.unit
                      else set().union(*terms.values()) if terms else set())
        if not targets or len(pool) < 2:
            continue
        sums = _subset_sums(pool, max(targets)) or set()
        if any(v in sums and v not in pool for v in targets):
            result.proven.add(figure.digits)
            known.update(targets)
    for figure in figures:
        if not figure.percent or inside(figure) or figure.digits in result.proven:
            continue
        pool = _line_values(text, figure.start, figure.end,
                            lambda v: v in have or v in known)
        if _percent_of(figure, pool):
            result.proven.add(figure.digits)


def _solve(equation):
    """(comma_decimal, sides) of the first reading under which `equation` holds, or None."""
    for comma_decimal in (True, False):
        for percent_fraction in (False, True):
            sides = _evaluate(equation, comma_decimal, percent_fraction)
            if sides is not None and _holds(equation, sides):
                return comma_decimal, sides
    return None


def _written(value, decimals, comma_decimal):
    value = value.quantize(Decimal(1).scaleb(-decimals)) if decimals else \
        value.to_integral_value()
    whole, _, fraction = ("%f" % value if decimals else "%d" % value).partition(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    if len(whole) > 4:
        groups = []
        while whole:
            groups.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = " ".join(groups)
    fraction = fraction[:decimals]
    return sign + whole + (("," if comma_decimal else ".") + fraction if fraction else "")


def wrong_equations(text):
    """X51 (UC24): [(written, correct)] of the calculations of `text` that hold under no
    reading ("118 + 51 = 168"): the calculation as the text writes it and the value of
    its left side, written with the decimals of its result. Percentages are left out
    (whether "%" is a fraction there is not the box's to guess)."""
    text = _plain(text)
    out = []
    for equation in _equations(text):
        if _solve(equation) is not None or any(
                t[0] == "num" and t[2] for side in equation.sides for t in side):
            continue
        last = equation.sides[-1]
        if len(last) != 1 or len(equation.sides[0]) < 3:
            continue
        for comma_decimal in (True, False):
            sides = _evaluate(equation, comma_decimal, False)
            if sides:
                correct = _written(sides[0][0], _decimals(last[0][1]), comma_decimal)
                out.append((text[equation.start:equation.end].rstrip(".,;:"), correct))
                break
    return out


def check(text, sources):
    """Check the equations and counts of `text` against the `sources` (texts)."""
    text = _plain(text)
    result = Result()
    figures = _figures(text)
    kinds = _kinds(figures)
    have = source_values(sources)
    given = _given(text, figures, sources, have)
    have = have | given
    factors = percent_factors(sources)
    derived = set()
    tainted = set()
    for equation in _equations(text):
        found = _solve(equation)
        if found is None:
            labelled = _after_label(text, equation)
            if labelled is not None and _solve(labelled) is not None:
                equation, found = labelled, _solve(labelled)
        result.spans.append((equation.start, equation.end))
        for side in equation.sides:
            result.numbers.update(_digits(t[1]) for t in side if t[0] == "num")
        results = [side[0][1] for side in equation.sides[1:] if len(side) == 1] or \
            [side[0][1] for side in equation.sides[:1] if len(side) == 1]
        if found is None:
            readable = [(c, sides) for c in (True, False)
                        for sides in [_evaluate(equation, c, False)] if sides]
            if not readable:
                # not a calculation the box can read: its figures stay with the number check
                result.spans.pop()
                continue
            comma_decimal, sides = readable[0]
            result.bad.extend(_digits(r) for r in results)
            result.wrong.extend(_digits(r) for r in results)
            result.bad.extend(digits for digits, _, _ in
                              _unsourced(equation, comma_decimal, sides, have,
                                         derived | tainted, factors))
            continue
        comma_decimal, sides = found
        unsourced = _unsourced(equation, comma_decimal, sides, have, derived | tainted,
                               factors)
        uses_tainted = any(_value(t[1], comma_decimal) in tainted
                           for side in equation.sides if len(side) > 1
                           for t in side if t[0] == "num")
        if unsourced and not uses_tainted and _time_constant(unsourced, sides):
            # X48 (UC24): "31 × 24 × 60 = 44 640 perc" is the minutes of a month, a
            # constant, not a figure to check against the sources; "egy 31 napos hónap"
            # next to it is that constant too
            result.proven.update(digits for digits, _, _ in unsourced)
            result.constants.update(digits for digits, _, _ in unsourced)
            unsourced = []
        if unsourced or uses_tainted:
            pool = None
            unchecked = []
            anchored = _anchored(equation, comma_decimal, have, derived | tainted, factors)
            for digits, value, factor in unsourced:
                if factor and value in _CALENDAR:
                    unchecked.append(digits)
                    continue
                named = kinds.get(value, set())
                if "other" not in named and (
                        value in _ALL_TIME
                        or (factor and (named & _TIME_KINDS or value in _PERIOD_DAYS))):
                    # X13: a time conversion ("44 640" minutes) or a time-unit factor
                    # ("× 90 nap") no source gives: marked, not refused
                    unchecked.append(digits)
                    continue
                if _scaled(value, have):
                    anchored = True
                    unchecked.append(digits)
                    continue
                if pool is None:
                    pool = _line_values(text, equation.start, equation.end,
                                        lambda v: v in have or v in derived)
                if not _derivable(value, pool):
                    unchecked = None
                    break
                unchecked.append(digits)
            if unchecked is None or not anchored:
                result.bad.extend(digits for digits, _, _ in unsourced)
                continue
            result.unchecked.extend(d for d in unchecked if d not in result.unchecked)
            for token in results:
                if token not in result.unchecked_results:
                    result.unchecked_results.append(token)
            values = {side[0] for side in sides}
            tainted.update(values)
            result.unchecked_values.update(values)
            continue
        derived.update(side[0] for side in sides)
        result.proven.update(_digits(r) for r in results)
    result.values = set(derived)
    _outside(text, figures, result, have, given, derived, factors)
    for match in _COUNT.finditer(text):
        count = int(match.group(1))
        inline = match.group(2) or match.group(3)
        if inline and inline.strip():
            items = [item for item in _ITEM_SPLIT.split(inline.strip().rstrip(".")) if item]
        else:
            items = []
            for line in text[match.end():].split("\n")[1:]:
                if not _BULLET.match(line):
                    break
                items.append(line)
        if count >= 2 and len(items) == count:
            result.proven.add(str(count))
    return result


def _derivable3(value, pool):
    """Whether the product of three figures of `pool` gives `value` ("972 000 Ft: 24 m²,
    90 nap, 450 Ft/m²/nap"); 0 and 1 are no factors."""
    pool = sorted({p for p in pool if p not in (0, 1) and p != value})[:_MAX_POOL]
    for i, a in enumerate(pool):
        for j in range(i, len(pool)):
            ab = a * pool[j]
            if ab > value:
                break
            for c in pool[j:]:
                if ab * c == value:
                    return True
                if ab * c > value:
                    break
    return False


def _line_sum(values, pool):
    """Whether three or more figures of `pool` sum to one of `values` (100 or more; two
    are `_derivable`): "összesen 302 500 Ft (42 500 + 60 000 + 200 000)"."""
    targets = [v for v in values if v >= _MIN_SUM]
    pool = sorted({p for p in pool if p > 0 and not _year(p)} - set(targets))
    if not targets or len(pool) < 3:
        return False
    sums = _subset_sums(pool, max(targets)) or set()
    return any(v in sums for v in targets)


def _answer_derivable(value, pool):
    """X48 (test 9, UC13): whether two or three different checked figures of the answer
    give `value` (1000 or more) as a product ("1 134 000 Ft": 28 m², 90 nap and 450 Ft/m²/
    nap on lines above), or two of them as a sum or a difference ("a különbözet 270 000
    Ft": 1 134 000 - 864 000). A figure is used once."""
    if value < _MIN_ANSWER_WIDE:
        return False
    pool = [p for p in pool if p not in (0, 1) and p != value][:_MAX_POOL]
    whole = [p for p in pool if p >= _MIN_ANSWER_WIDE and not _year(p)]
    for i, a in enumerate(whole):
        for b in whole[i + 1:]:
            if a + b == value or abs(a - b) == value:
                return True
    for i, a in enumerate(pool):
        for j in range(i + 1, len(pool)):
            ab = a * pool[j]
            if ab == value:
                return True
            for c in pool[j + 1:]:
                if ab * c == value:
                    return True
    return False


# X48: the smallest figure an answer-wide step may give (a total, a fee), not a count.
_MIN_ANSWER_WIDE = Decimal(1000)


def implicit(text, sources, unverified, results=()):
    """[(digits, figure as written)]: the figures of `text` whose digits are `unverified`
    and that one operation of two figures on their line gives, figures a source writes,
    or `results` (values of equations of the text). A figure found so is a step of the
    pool for the next ("341 − 312" -> 29, then "19 100 × 29" -> 553 900). X48: then a
    figure of 1000 or more that checked figures of the whole answer give
    (_answer_derivable), a factor a source percent makes among them."""
    text = _plain(text)
    unverified = set(unverified)
    if not unverified:
        return []
    sourced = source_values(sources)
    figures = _figures(text)
    have = sourced | set(results) | _given(text, figures, sources, sourced)
    factors = percent_factors(sources)
    found = []
    changed = True
    wide = False
    while changed:
        changed = False
        answer_pool = None
        if wide:
            answer_pool = sorted({v for f in figures for v in f.values
                                  if v in have and f.digits not in unverified - {
                                      d for d, _ in found}} | factors)
        for figure in figures:
            digits, values = figure.digits, figure.values
            if digits not in unverified or any(digits == f[0] for f in found):
                continue
            pool = _line_values(text, figure.start, figure.end, lambda v: v in have)
            if (any(_derivable(value, pool) or _derivable3(value, pool)
                    or _scaled(value, sourced) for value in values)
                    or _line_sum(values, pool)
                    or (figure.percent and _percent_of(figure, pool))
                    or (answer_pool is not None and not figure.percent and any(
                        _answer_derivable(value, answer_pool) for value in values))):
                found.append((digits, figure.token))
                have.update(values)
                changed = True
        if not changed and not wide:
            wide = changed = True
    return found


# 50/10 (the company's phone "+36 70 588 1234" noted as "wrongly grouped figure (36 70 588)"):
# a run of digit groups is no figure when a plus sign or a phone word leads it, it starts
# with a zero, or more digits follow it (the pattern stopped inside a longer chain).
_PHONE_CUE = re.compile(r"(?i)(?:tel|telefon|mobil\w*|phone|fax|hívj\w*|ring|call|"
                        r"tlf|telefonnummer)\W{0,3}$")
_DIGIT_AFTER = re.compile(r"[ \u00a0\u202f\-/]?\d")


def _phone_like(text, start, end):
    first = re.split("[%s]" % _SPACE, text[start:end])[0]
    return text[max(0, start - 1):start] in ("+", "(") or (len(first) > 1 and first.startswith("0")) \
        or bool(_PHONE_CUE.search(text[max(0, start - 16):start])) \
        or bool(_DIGIT_AFTER.match(text, end))


def malformed(text):
    """[(figure, start, end)]: figures whose space grouping is broken ("2 340 00")."""
    out = []
    text = _nfc(text)
    for match in _GROUPED.finditer(text):
        if _phone_like(text, match.start(), match.end()):
            continue
        groups = re.split("[%s]" % _SPACE, match.group(0))
        tail = groups[1:]
        if any(len(g) == 3 for g in tail) and any(len(g) != 3 for g in tail):
            out.append((match.group(0), match.start(), match.end()))
    return out


def _spaced(text):
    return re.sub("[%s]+" % _SPACE, " ", _nfc(text))


def unsourced_malformed(text, sources):
    """The broken-grouping figures of `text` no source writes exactly so."""
    written = [_spaced(source) for source in sources]
    out = []
    for figure, _, _ in malformed(text):
        exact = re.compile(r"(?<![\d])%s(?![\d])" % re.escape(_spaced(figure)))
        if not any(exact.search(source) for source in written) and figure not in out:
            out.append(figure)
    return out


# Test 9 (X34, UC39 Q2): "T-200 + T-220 = 226 00 Ft" -- a digit of a group lost. Two groups
# are a broken figure only with a currency after them ("10 20" may be a time, a column);
# 35/4: also "226 00,- Ft", "226 00 forintot", "226 00 [#1] Ft", "**226 00** Ft".
_SHORT_GROUPED = re.compile(
    r"(?<![\w.,\-])(?<!\d[ \u00a0\u202f])\d{1,3}[ \u00a0\u202f]\d{1,2}(?=(?:,-)?[*_]*"
    r"(?:[ \u00a0\u202f]*\[#\d+\])*[ \u00a0\u202f]?(?:(?:Ft|HUF|EUR|USD|DKK|kr\.?|€|\$)"
    r"(?![^\W\d_])|forint|eur[oó]))", re.IGNORECASE)
_MAX_REPAIRS = 30


def _source_pair(value, have):
    """Whether two different source figures (1000 or more) add up to `value`, or one is
    `value` more than the other: "T-200 + T-220 = 226 00 Ft" with 100 000 and 126 000 in
    the sources."""
    whole = {v for v in have if v >= _MIN_ANSWER_WIDE and not _year(v)}
    return any((value - a in whole and value - a != a) or a + value in whole for a in whole)


def _broken(text, written):
    """[(figure, start, end)] of `text` (NFC): the broken groupings no source writes so."""
    found = [(m.group(0), m.start(), m.end()) for m in _SHORT_GROUPED.finditer(text)]
    found += [f for f in malformed(text) if not any(s < f[2] and f[1] < e for _, s, e in found)]
    out = []
    for figure, start, end in found:
        exact = re.compile(r"(?<![\d])%s(?![\d])" % re.escape(_spaced(figure)))
        if not any(exact.search(source) for source in written):
            out.append((figure, start, end))
    return sorted(out, key=lambda f: f[1])


def broken_figures(text, sources):
    """The figures of `text` with a group a digit short ("226 00 Ft", "2 34 000") that no
    source writes so, as written: what `fix_grouping()` left. Other odd groupings (a
    phone number) are not named."""
    out = []
    for figure, _, _ in _broken(_nfc(text or ""), [_spaced(s) for s in sources]):
        if figure not in out and _repairs(figure):
            out.append(figure)
    return out


def _repairs(figure):
    """The figures `figure` may have meant: one digit put into each of its two-digit groups
    after the first ("226 00" -> "226 000" ... "226 009"), correctly grouped."""
    groups = re.split("[%s]" % _SPACE, figure)
    options = [[groups[0]]]
    for group in groups[1:]:
        if len(group) == 3:
            options.append([group])
        elif len(group) == 2:
            options.append(sorted({group[:i] + d + group[i:] for i in range(3)
                                   for d in "0123456789"}))
        else:
            return []
    out = [[]]
    for choice in options:
        out = [done + [group] for done in out for group in choice]
        if len(out) > _MAX_REPAIRS:
            return []
    return [" ".join(groups) for groups in out]


def fix_grouping(text, sources):
    """(text, {written: fixed}): the figures with a broken space grouping ("226 00 Ft",
    "2 34 000") that no source writes so, replaced by the one figure a digit more in a
    short group makes that a source gives, an equation of the answer proves (checked with
    the figure in place), one operation of two other figures of the answer gives, three
    or more of them add up to (a column's total) or two source figures add up to or
    differ by. A figure with no such reading, or with several, stays (`broken_figures()`
    names it)."""
    text = _nfc(text)
    if not text:
        return text, {}
    written = [_spaced(source) for source in sources]
    have = None
    fixes = {}
    for figure, start, end in reversed(_broken(text, written)):
        if have is None:
            have = source_values(sources)
        options = [(o, Decimal(o.replace(" ", ""))) for o in _repairs(figure)]
        rest = [v for v in source_values([text[:start] + " " + text[end:]]) if v >= _MIN_SUM]
        good = set()
        for option, value in options:
            trial = text[:start] + option + text[end:]
            result = check(trial, sources)
            if (value in have or option.replace(" ", "") in result.proven
                    or _derivable(value, rest)):
                good.add(option)
        if not good:
            # a wider reading only when the close ones give none
            good = {o for o, v in options if _line_sum([v], rest) or _source_pair(v, have)}
        if len(good) == 1:
            fixed = good.pop()
            text = text[:start] + fixed + text[end:]
            fixes[figure] = fixed
    return text, fixes

# 34/4 (UC07): "**A KRT-0310 árhatása októberre: 40 000 Ft.**" over "16 500 × 3 =
# 49 500 Ft" below it: the opening stated a figure before the calculation gave it.
_LEAD_UNIT = re.compile(r"[ \u00a0\u202f]?([^\W\d_]{1,12}(?:/[^\W\d_]{1,8})*)")
_CURRENCY_UNITS = {"huf": "ft", "forint": "ft", "ft.": "ft"}
_LEAD_LINES = 3
# "Árhatás = Σ mennyiség × (...)\n\n = 19 100 × (341 − 312)\n = 553 900 Ft": one calculation
_CONTINUED = re.compile(r"[ \t]*\n(?:[ \t]*\n)*(?=[ \t]*=)")
_STEM = re.compile(r"[^\W\d_]{5,}")
_SENTENCE_END = re.compile(r"(?:[.!?;]\s|\n)")


def _stems(text):
    return {word[:6] for word in _STEM.findall(text.lower())}


def _unit_at(text, end):
    match = _LEAD_UNIT.match(text, end)
    if not match:
        return ""
    unit = match.group(1).lower()
    return _CURRENCY_UNITS.get(unit, unit)


def _lead_span(text):
    """(start, end) of the answer's opening: its first lines that are not a heading, up to
    a blank line; None when there is none."""
    start, lines = None, 0
    pos = 0
    for line in text.split("\n"):
        end = pos + len(line)
        stripped = line.strip()
        if start is None:
            if stripped and not stripped.startswith("#"):
                start = pos
        if start is not None:
            if not stripped or lines >= _LEAD_LINES:
                return start, pos
            lines += 1
        pos = end + 1
    return (start, len(text)) if start is not None else None


def _results(text):
    """([(start, value, written, unit, stems)], operands) of the calculations of `text`
    that hold: the unit of their result and the word stems of the label before it in its
    sentence; the values the calculations take as operands. A calculation continued line
    by line ("= ...") is one."""
    text = _CONTINUED.sub(lambda match: " " * len(match.group(0)), text)
    out, operands = [], set()
    for equation in _equations(text):
        solved = _solve(equation)
        last = equation.sides[-1]
        if solved is None or len(last) != 1 or last[0][0] != "num":
            continue
        operands.update(_value(t[1], solved[0]) for side in equation.sides[:-1]
                        for t in side if t[0] == "num")
        written = last[0][1]
        at = text.rfind(written, equation.start, equation.end)
        unit = _unit_at(text, at + len(written)) if at >= 0 else ""
        if unit:
            before = text[max(0, equation.start - 200):equation.start]
            ends = list(_SENTENCE_END.finditer(before))
            label = before[ends[-1].end():] if ends else before
            out.append((equation.start, solved[1][-1][0], written, unit, _stems(label)))
    return out, operands


def lead_clashes(text, sources=()):
    """[(start, end, written, result)] of the figures the answer's opening states that its
    own calculation below contradicts: a figure with the unit of a holding calculation's
    result, of no such result's value, written nowhere else in the answer and in no
    source (a guess made before computing, not a figure of the material). `result` is the
    calculation's figure the opening meant: the one final result with that unit (no other
    calculation takes it), or among several the one whose label shares a word with the
    opening ("árhatása", "Árhatás = ..."); None when that is not clear."""
    text = _plain(text)
    span = _lead_span(text)
    if not span or "=" in text[span[0]:span[1]]:
        return []
    results, operands = _results(text)
    results = [r for r in results if r[0] >= span[1]]
    if not results:
        return []
    have = None
    out = []
    for match in _NUM_IN.finditer(text, span[0], span[1]):
        unit = _unit_at(text, match.end())
        same = [r for r in results if r[3] == unit]
        value = _value(match.group(0), True)
        if not unit or not same or value is None or value < _MIN_SUM or \
                value in {r[1] for r in same}:
            continue
        rest = text[:match.start()] + " " + text[match.end():]
        if value in {_value(m.group(0), True) for m in _NUM_IN.finditer(rest)}:
            continue
        if have is None:
            have = source_values(sources)
        if value in have:
            continue
        final = [r for r in same if r[1] not in operands] or same
        if len({r[1] for r in final}) > 1:
            opening = _stems(text[span[0]:match.start()])
            final = [r for r in final if r[4] & opening]
        result = final[-1][2] if len({r[1] for r in final}) == 1 else None
        out.append((match.start(), match.end(), match.group(0), result))
    return out


def fix_lead(text, sources=()):
    """(text, fixed [(written, result)], left [written]): the opening's figures
    lead_clashes finds replaced by the result of the answer's own checked calculation;
    one with no clear result is left."""
    text = _nfc(text)
    fixed, left = [], []
    for start, end, written, result in sorted(lead_clashes(text, sources), reverse=True):
        if result is None or text[start:end] != written:
            left.insert(0, written)
            continue
        text = text[:start] + result + text[end:]
        fixed.insert(0, (written, result))
    return text, fixed, left

# 34/4 decision: "16 500 × (201 − 198) = 16 500 × 3 = 44 340 Ft", still wrong after the
# second call, gets its computed 49 500 instead of the answer withheld.
_MAX_FIX_ROUNDS = 8


def _figure_re(written):
    body = "".join("[ \u00a0\u202f]" if c in _SPACE else re.escape(c) for c in written)
    return re.compile(r"(?<![\w.,])%s(?![\d]|[.,]\d|[ \u00a0\u202f]\d{3}(?!\d))" % body)


def _one_fix(text, sources):
    """(text, (written, correct)) of the first wrong calculation of `text` the box can set
    right, (text, None) when none is left, or None when one is left it cannot: its
    operands are not all figures of the sources, results of the answer's holding
    calculations or constants, its sides before the result disagree, or its readings
    give different values."""
    plain = _plain(text)
    wrong = []
    for equation in _equations(plain):
        if _solve(equation) is not None or any(
                t[0] == "num" and t[2] for side in equation.sides for t in side):
            continue
        wrong.append(equation)
    if not wrong:
        return text, None
    equation = wrong[0]
    last = equation.sides[-1]
    if len(last) != 1 or last[0][0] != "num" or len(equation.sides[0]) < 3:
        return None
    readings = {}
    for comma_decimal in (True, False):
        sides = _evaluate(equation, comma_decimal, False)
        if sides:
            readings[comma_decimal] = sides
    values = {sides[0][0] for sides in readings.values()}
    if len(values) != 1:
        return None
    comma_decimal = True if True in readings else False
    sides = readings[comma_decimal]
    if len({side[0] for side in sides[:-1]}) != 1:
        return None
    checked = check(text, sources)
    have = source_values(sources)
    have = have | _given(plain, _figures(plain), sources, have)
    factors = percent_factors(sources)
    if _unsourced(equation, comma_decimal, sides, have, checked.values, factors) or \
            not _anchored(equation, comma_decimal, have, checked.values, factors):
        return None
    written = last[0][1]
    correct = _written(sides[0][0], _decimals(written), comma_decimal)
    at = plain.rfind(written, equation.start, equation.end)
    if at < 0:
        return None
    old = _value(written, comma_decimal)
    text = text[:at] + correct + text[at + len(written):]
    if old not in have and old not in checked.values:
        # the wrong figure said again (the opening, a total that adds it) follows it
        text = _figure_re(written).sub(correct, text)
    return text, (written, correct)


def fix_wrong(text, sources=()):
    """(text, [(written, correct)]): every wrong calculation of `text` set to its computed
    result, and the wrong figure where the answer says it again; a later calculation
    that took it is then set right in turn. All or nothing: when a wrong calculation is
    left the box cannot set right (an operand no source, holding result or constant
    gives, sides that disagree), `text` comes back unchanged and the number check
    withholds it as before."""
    text = _nfc(text)
    fixed, current = [], text
    for _ in range(_MAX_FIX_ROUNDS):
        step = _one_fix(current, sources)
        if step is None:
            return text, []
        current, done = step
        if done is None:
            return current, fixed
        fixed.append(done)
    return text, []
