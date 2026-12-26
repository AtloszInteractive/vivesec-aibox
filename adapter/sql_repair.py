"""Repairs of a model's SQLite query that the engine refused for its syntax (X33).

qwen4 writes a long UNION ALL of literal rows (a deviation matrix, a compliance matrix)
and slips in it the same few ways: a comma after the last column of one SELECT (the
UC04 run on the .50: `... AS szovegjavaslat,` then `UNION ALL`), an ORDER BY or LIMIT
inside one SELECT of the compound, or a SELECT of the compound in parentheses. SQLite
refuses each ("near "UNION": syntax error", "ORDER BY clause should come after UNION ALL
not before"), and asked again with the error the model tends to send the same query back.

repair() rewrites only these patterns (and, 36/1, full-width punctuation: narrow(); 40/1,
PostgreSQL's `(VALUES ...) AS t(a, b)` and `t['a']`), outside string literals, quoted
names and comments, and returns None when there is nothing to rewrite. The query it returns runs
through the same store.query() as any other (one read-only SELECT, the authorizer), so
the rules of what a query may do stay as they are. syntax_hint() tells the model where a
syntax error is when no repair helps: SQLite names only the token.

Stdlib only.
"""
import re

_TOKEN = re.compile(r"""
    (?P<str>'(?:[^']|'')*'?)
  | (?P<qid>"(?:[^"]|"")*"?|`[^`]*`?|\[[^\]]*\]?)
  | (?P<cmt>--[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<ws>\s+)
  | (?P<word>[^\W\d][\w$]*)
  | (?P<num>\d[\w.]*)
  | (?P<op>.)
""", re.S | re.X)

_COMPOUND = ("union", "intersect", "except")
# a comma right before one of these ends a list it has no next item for
_AFTER_LIST = _COMPOUND + ("from", "where", "group", "having", "order", "limit")
_QUERY_START = ("select", "with", "values")
HINT_PLACES = 3
HINT_CHARS = 80

COMMA = "a comma before %s"
ORDER_IN_PART = "ORDER BY or LIMIT inside a part of a %s"
PART_IN_PARENTHESES = "a part of a %s in parentheses"
WIDE = "full-width punctuation (%s)"
DERIVED = "a column list after the alias of a subquery (%s)"
SUBSCRIPT = "a column written as %s['name']"
NULL_TOTAL_FILTER = "a NULL-safe exclusion of the summary row %s"

# 40/1 (AC1): the UC04 run on the .57 wrote the deviation matrix as PostgreSQL does,
# `FROM (VALUES ...) AS tema("Téma", ...)` and `tema['Téma']`; SQLite refuses both
# ("near "AS": syntax error") and the model sent the same query back three times. A
# column list after a subquery's alias is what a CTE takes, `(WITH tema(...) AS (VALUES
# ...) SELECT * FROM tema) AS tema`; a bracketed string right after a table name is the
# quoted column `tema."Téma"`.
_SUBSCRIPT = re.compile(r"\['((?:[^']|'')*)'\]", re.S)
_NOT_ALIAS = ("as", "on", "using", "where", "join", "left", "right", "full", "inner",
              "outer", "cross", "natural", "group", "order", "limit", "having", "window",
              "select", "from", "values", "with") + _COMPOUND

# 36/1 (Z1): qwen4 now and then writes a CJK comma, parenthesis or space between the
# columns of a query ("1，2"); SQLite stops at it ("unrecognized token"), and asked
# again the model may send it back. Outside string literals, quoted names and comments
# such a character is never valid, so its ASCII form is what was meant. Letters and
# digits are left alone: an unquoted name may hold them.
_WIDE = {0x3000: " ", 0x3001: ",", 0x3002: "."}
_WIDE.update({code: chr(code - 0xFEE0) for code in range(0xFF01, 0xFF5F)
              if not chr(code - 0xFEE0).isalnum()})
def _tokens(sql):
    return [(match.lastgroup, match.group()) for match in _TOKEN.finditer(sql)]


def _next_token(tokens, index):
    while index < len(tokens) and tokens[index][0] in ("ws", "cmt"):
        index += 1
    return index


def _total_filter(tokens, index):
    """(end, column, operator, quoted label) at an SQL comparison token."""
    if tokens[index][0] not in ("word", "qid"):
        return None
    column = tokens[index][1]
    at = _next_token(tokens, index + 1)
    if at < len(tokens) and tokens[at] == ("op", "."):
        name = _next_token(tokens, at + 1)
        if name >= len(tokens) or tokens[name][0] not in ("word", "qid"):
            return None
        column += "." + tokens[name][1]
        at = _next_token(tokens, name + 1)
    elif at < len(tokens) and tokens[at][0] == "word":
        return None
    if at >= len(tokens):
        return None
    op = tokens[at][1]
    if op == "!":
        end = _next_token(tokens, at + 1)
        if end >= len(tokens) or tokens[end] != ("op", "="):
            return None
        op, at = "!=", end
    elif op == "<":
        end = _next_token(tokens, at + 1)
        if end >= len(tokens) or tokens[end] != ("op", ">"):
            return None
        op, at = "<>", end
    else:
        return None
    label = _next_token(tokens, at + 1)
    if label >= len(tokens) or tokens[label][0] != "str":
        return None
    return label + 1, column, op, tokens[label][1]


def null_safe_totals(sql):
    """Rewrite a model control's `column != 'Total'` as a NULL-safe summary filter.

    A result's detail rows often have no value in the label column. SQL's three-valued
    comparison excludes those rows too, making SUM(NULL-filled detail rows) NULL and a
    correct total look different.
    """
    import summary_rows

    tokens, out, found = _tokens(sql), [], []
    index = 0
    while index < len(tokens):
        match = _total_filter(tokens, index)
        if not match:
            out.append(tokens[index][1])
            index += 1
            continue
        end, column, op, quoted = match
        label = quoted[1:-1].replace("''", "'")
        if summary_rows.label_kind(label)[0] not in ("strong", "named"):
            out += [token[1] for token in tokens[index:end]]
            index = end
            continue
        before = "".join(token[1] for token in tokens[:index])
        if re.search(re.escape(column) + r"\s+IS\s+NULL\s+OR\s*$", before,
                     re.IGNORECASE):
            out += [token[1] for token in tokens[index:end]]
            index = end
            continue
        found.append(label)
        out.append("(%s IS NULL OR %s %s %s)" % (column, column, op, quoted))
        index = end
    fixed = "".join(out)
    return (fixed, [NULL_TOTAL_FILTER % label for label in found]) if found else None


def _word(token):
    return token[1].lower() if token[0] == "word" else None


def _significant(token):
    return token[0] not in ("ws", "cmt")


def _drop_commas(tokens, done):
    kept = []
    for index, token in enumerate(tokens):
        if token == ("op", ","):
            following = next((other for other in tokens[index + 1:] if _significant(other)),
                             None)
            if following is None or following == ("op", ")") or \
                    _word(following) in _AFTER_LIST:
                done.append(COMMA % (following[1].upper() if following else "the end"))
                continue
        kept.append(token)
    return kept


def _subscripts(tokens, done):
    out = []
    for token in tokens:
        found = _SUBSCRIPT.fullmatch(token[1]) if token[0] == "qid" else None
        if found and out and out[-1][0] in ("word", "qid") and \
                _word(out[-1]) not in _NOT_ALIAS:
            name = found.group(1).replace("''", "'")
            out += [("op", "."), ("qid", '"%s"' % name.replace('"', '""'))]
            done.append(SUBSCRIPT % out[-3][1])
            continue
        out.append(token)
    return out


def _next(items, index):
    while index < len(items) and not isinstance(items[index], list) and \
            not _significant(items[index]):
        index += 1
    return index


def _names(group):
    inner = [item for item in group[1:-1] if isinstance(item, list) or _significant(item)]
    return bool(inner) and all(
        not isinstance(item, list) and
        (item == ("op", ",") if number % 2 else item[0] in ("word", "qid"))
        for number, item in enumerate(inner)) and len(inner) % 2 == 1


def _derived(items, done):
    """The items with `(subquery) AS alias(columns)` as `(WITH alias(columns) AS
    (subquery) SELECT * FROM alias) AS alias`."""
    items = [item[:1] + _derived(item[1:-1], done) + item[-1:]
             if isinstance(item, list) else item for item in items]
    out = []
    index = 0
    while index < len(items):
        item = items[index]
        if _is_query_group(item):
            at = _next(items, index + 1)
            if at < len(items) and not isinstance(items[at], list) and _word(items[at]) == "as":
                at = _next(items, at + 1)
            alias = items[at] if at < len(items) else None
            if alias is not None and not isinstance(alias, list) and \
                    alias[0] in ("word", "qid") and _word(alias) not in _NOT_ALIAS:
                columns = _next(items, at + 1)
                if columns < len(items) and isinstance(items[columns], list) and \
                        _names(items[columns]):
                    space, star = ("ws", " "), ("op", "*")
                    out.append([("op", "("), ("word", "WITH"), space, alias, items[columns],
                                space, ("word", "AS"), space, item, space,
                                ("word", "SELECT"), space, star, space, ("word", "FROM"),
                                space, alias, ("op", ")")])
                    out.extend(items[index + 1:at + 1])
                    done.append(DERIVED % alias[1])
                    index = columns + 1
                    continue
        out.append(item)
        index += 1
    return out


def _nest(tokens):
    """The tokens with each parenthesized part as a list of its own (with its brackets);
    None when the brackets do not pair."""
    stack = [[]]
    for token in tokens:
        if token == ("op", "("):
            stack.append([token])
        elif token == ("op", ")"):
            if len(stack) == 1:
                return None
            group = stack.pop()
            group.append(token)
            stack[-1].append(group)
        else:
            stack[-1].append(token)
    return stack[0] if len(stack) == 1 else None


def _flat(items):
    out = []
    for item in items:
        if isinstance(item, list):
            out.extend(_flat(item))
        else:
            out.append(item)
    return out


def _first(items):
    return next((item for item in items if isinstance(item, list) or _significant(item)), None)


def _is_query_group(item):
    if not isinstance(item, list):
        return False
    inner = _first(item[1:-1])
    return inner is not None and not isinstance(inner, list) and _word(inner) in _QUERY_START


def _wrap(items):
    return [("word", "SELECT"), ("ws", " "), ("op", "*"), ("ws", " "), ("word", "FROM"),
            ("ws", " "), [("op", "(")] + items + [("op", ")")]]


def _compound(items, done):
    """The items of one level with its compound's parts made valid for SQLite."""
    items = [item[:1] + _compound(item[1:-1], done) + item[-1:]
             if isinstance(item, list) else item for item in items]
    parts, operators, current = [], [], []
    index = 0
    while index < len(items):
        item = items[index]
        if not isinstance(item, list) and _word(item) in _COMPOUND:
            operator = [item]
            following = index + 1
            while following < len(items) and not isinstance(items[following], list) and \
                    not _significant(items[following]):
                following += 1
            if following < len(items) and not isinstance(items[following], list) and \
                    _word(items[following]) == "all":
                operator = items[index:following + 1]
                index = following
            parts.append(current)
            operators.append(operator)
            current = []
        else:
            current.append(item)
        index += 1
    parts.append(current)
    if not operators:
        return items
    name = " ".join(_word(token).upper() for token in operators[0] if _significant(token))
    out = []
    for number, part in enumerate(parts):
        last = number == len(parts) - 1
        start = next((i for i, item in enumerate(part)
                      if isinstance(item, list) or _significant(item)), None)
        if start is not None and _is_query_group(part[start]):
            part = part[:start] + _wrap(part[start][1:-1]) + part[start + 1:]
            done.append(PART_IN_PARENTHESES % name)
        first = _first(part)
        if not last and first is not None and not isinstance(first, list) and \
                _word(first) != "with" and any(
                    not isinstance(item, list) and _word(item) in ("order", "limit")
                    for item in part):
            lead = start or 0
            tail = len(part)
            while tail > lead and not isinstance(part[tail - 1], list) and \
                    not _significant(part[tail - 1]):
                tail -= 1
            part = part[:lead] + _wrap(part[lead:tail]) + part[tail:]
            done.append(ORDER_IN_PART % name)
        out.extend(part)
        if not last:
            out.extend(operators[number])
    return out


def narrow(sql):
    """(the query with its full-width punctuation outside string literals, quoted names
    and comments in ASCII, [what was rewritten]) or None when there is none."""
    text = str(sql or "")
    out, found = [], []
    for kind, part in _tokens(text):
        if kind not in ("str", "qid", "cmt"):
            for character in part:
                if ord(character) in _WIDE:
                    name = "U+%04X" % ord(character)
                    if name not in found:
                        found.append(name)
            part = part.translate(_WIDE)
        out.append(part)
    if not found:
        return None
    return "".join(out), [WIDE % ", ".join(found)]


def repair(sql):
    """(the rewritten query, [what was rewritten]) or None when nothing is."""
    text = str(sql or "")
    done = []
    wide = narrow(text)
    if wide:
        text_in = wide[0]
        done.extend(wide[1])
    else:
        text_in = text
    tokens = _subscripts(_drop_commas(_tokens(text_in), done), done)
    nested = _nest(tokens)
    if nested is not None:
        tokens = _flat(_compound(_derived(nested, done), done))
    fixed = "".join(token[1] for token in tokens)
    if fixed == text or not done:
        return None
    seen = []
    for item in done:
        if item not in seen:
            seen.append(item)
    return fixed, seen


_ARITY_HELP = {
    "instr": "instr(text, search) takes exactly two arguments: it finds only the first "
             "occurrence. For the n-th part of a delimited text use split_part(text, "
             "separator, n), e.g. split_part(quote, '|', 2).",
    "substr": "substr(text, start[, length]) takes two or three arguments.",
}


def arity_hint(error):
    """What a call with the wrong number of arguments should be, or ""."""
    found = re.search(r"wrong number of arguments to function (\w+)\(\)", str(error))
    if not found:
        return ""
    name = found.group(1).lower()
    return _ARITY_HELP.get(name, "%s() was called with the wrong number of arguments." % name)


def syntax_hint(sql, error):
    """Where a syntax error SQLite names only by its token is: the text before each
    place the token stands (outside string literals), or "" when it is not one."""
    found = re.search(r'near "([^"]+)": syntax error', str(error))
    if not found:
        return ""
    token = found.group(1).lower()
    tokens = _tokens(str(sql or ""))
    places = []
    for index, item in enumerate(tokens):
        if item[1].lower() != token or item[0] in ("str", "qid", "cmt"):
            continue
        before = "".join(other[1] for other in tokens[:index])
        before = re.sub(r"\s+", " ", before[-HINT_CHARS:]).strip()
        places.append("... %s >>%s<<" % (before, item[1]))
    if not places:
        return ""
    lines = ["SQLite stopped at %s; it stands %d times, after:" % (found.group(1), len(places))]
    lines += places[:HINT_PLACES]
    if token in _COMPOUND or token == "all":
        lines.append("In a UNION every SELECT has the same columns, no comma after its last "
                     "column, no ORDER BY or LIMIT (only after the last SELECT) and no "
                     "parentheses around it.")
    return "\n".join(lines)
