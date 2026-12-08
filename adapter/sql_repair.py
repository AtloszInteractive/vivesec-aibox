"""Repairs of a model's SQLite query that the engine refused for its syntax (X33).

qwen4 writes a long UNION ALL of literal rows (a deviation matrix, a compliance matrix)
and slips in it the same few ways: a comma after the last column of one SELECT (the
UC04 run on the .50: `... AS szovegjavaslat,` then `UNION ALL`), an ORDER BY or LIMIT
inside one SELECT of the compound, or a SELECT of the compound in parentheses. SQLite
refuses each ("near "UNION": syntax error", "ORDER BY clause should come after UNION ALL
not before"), and asked again with the error the model tends to send the same query back.

repair() rewrites only these patterns (and, 36/1, full-width punctuation: narrow()),
outside string literals, quoted names and comments, and returns None when there is
nothing to rewrite. The query it returns runs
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
    tokens = _drop_commas(_tokens(text_in), done)
    nested = _nest(tokens)
    if nested is not None:
        tokens = _flat(_compound(nested, done))
    fixed = "".join(token[1] for token in tokens)
    if fixed == text or not done:
        return None
    seen = []
    for item in done:
        if item not in seen:
            seen.append(item)
    return fixed, seen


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
