"""A point-by-point comparison matrix, checked by the code (51/5, AI24).

The 50/3 tables (document_points.py) give a comparison of two versions its points and
their texts. The rest of such a matrix was the model's: live (.64, 50/3) the approved
position of a point was typed by the model (the 1.4 row "no approved position", the
6.1 row the payment's), the negotiation question was "Igen" or the clause again, and
the rows came in the order of the point numbers as text ("14.2" before "6.3"). Here:

- references(pairs, tables): the rows of the other documents' tables (a clause list,
  a policy) linked to the points: "number" when a cell of the row is the point's number
  ("6.2"); "code" when the row's code carries the point's chapter number ("JK-06" for
  6.1-6.3), the table's codes are the chapters of the compared documents (most codes
  hit a chapter, most of those rows share words with their chapter's points) and the
  point is its chapter's only one or shares MIN_SHARED_WORDS informative words with the
  row; "chapter" for the chapter's other points (6.1 "Havi díj" under the payment
  terms of JK-06: the words cannot tell, the model judges); "content" when a row with no
  such link shares MIN_SHARED_WORDS words with the point (a guess, offered to the model).
  The rows go to the task table TABLE, one row per point, reference row and heading,
  the values verbatim.
- Points.review(columns, labels, rows): what the code corrects in a result table keyed
  by the points (a column of point numbers). A column named like a heading of a linked
  table: a point's "number"/"code" rows give its value ("JK-06: legalább 30 nap ...";
  the key in the first column the table fills, none when the table's key column is
  shown); under a "chapter" link the
  model's cell stays when it says there is none or quotes a row of that table (written
  whole, with its key), else the chapter's row is written; any other cell quoting a row
  of the table is written whole, with its key. A question column (QUESTION_WORDS) needs
  a real question for each point whose text changed: not empty, no bare yes/no, with a
  question mark, not the clause text again (question_problem). The rows go in the
  documents' order (the new version's, a dropped point where it stood in the old one);
  a grouping by a column the table's title names stays ("... by level": the "Piros"
  rows, then the "Sárga" ones, each group in the documents' order).
- question_prompt / parse_questions / template_question: the questions the review finds
  wanting are written by one model call; a question that still fails is the code's own,
  in the request's language.

Stdlib only.
"""
import json
import re
import unicodedata

TABLE = "point_references"
COLUMNS = ["point_no", "document_name", "row_key", "heading", "value", "link"]
SAMPLE_ROWS = 6
MAX_ROWS = 2000
LINK_NUMBER = "number"
LINK_CODE = "code"
LINK_CHAPTER = "chapter"
LINK_CONTENT = "content"
WRITTEN_LINKS = (LINK_NUMBER, LINK_CODE)
MIN_SHARED_WORDS = 2
SOURCED_CHARS = 10          # a cell quoting a reference value quotes this much of it
COMMON_SHARE = 0.4          # a word in more of the points' texts than this says nothing
CODE_HIT_SHARE = 0.6        # codes of a table that must be chapters of the documents
MAX_QUESTIONS = 12          # points a question call writes; the rest get the code's
QUESTION_NUM_PREDICT = 1500
QUESTION_WORDS = ("kerdes", "question", "frage", "sporgsmal", "spørgsmal")
YES_NO = {"igen", "nem", "yes", "no", "ja", "nein", "nej", "-", "–", "—", "x", "n/a"}
REPEAT_SHARE = 0.8          # a question made of the clause's words is the clause again
POINT_CELL_CHARS = 24       # a cell naming a point is short: "8.4 (új)", "11. → 15."

_CODE = re.compile(r"^\s*([^\W\d_]{1,10}[\s._/-]*0*(\d{1,3}))\s*$")
_POINT_CELL = re.compile(r"^\s*(?:§\s*)?(\d{1,3}(?:\.\d{1,3}){1,4})\.?\s*(?:§|pont)?\s*$",
                         re.IGNORECASE)
_POINT_IN = re.compile(r"\d{1,3}(?:\.\d{1,3}){0,4}")
_WORD = re.compile(r"[^\W\d_]{4,}")
_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_NONE = re.compile(r"^(?:nincs|none|no |not |n/a|keine?\b|ingen|-|–|—)")


def fold(text):
    """Lower case without accents (ő -> o)."""
    text = unicodedata.normalize("NFKD", str(text if text is not None else ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _norm(value):
    return " ".join(str(value if value is not None else "").split()).casefold()


def _heading_words(text):
    return re.findall(r"[a-z0-9øæå]+", fold(text))


def same_heading(label, heading):
    """A result column named like a table's heading: the same words, or the heading's
    two or more words all in the label ("Jóváhagyott álláspont (JK)")."""
    a, b = _heading_words(label), _heading_words(heading)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 2 and set(short) <= set(long_)


def is_question_column(label):
    folded = fold(label)
    return any(word in folded for word in QUESTION_WORDS)


# -- the reference tables --------------------------------------------------------------------

def _cells(line):
    cells = [cell.strip() for cell in line.strip().split("|")]
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return cells


def text_tables(path, text):
    """The Markdown tables of a document's text: [{"document", "headers", "rows"}] (a
    header line, its rule line, at least one row)."""
    found, block = [], []
    for line in str(text or "").replace("\r\n", "\n").split("\n") + [""]:
        if line.strip().startswith("|"):
            block.append(line)
            continue
        if len(block) >= 3 and _RULE.match(block[1]):
            headers = _cells(block[0])
            rows = [_cells(row) for row in block[2:] if not _RULE.match(row)]
            rows = [(row + [""] * len(headers))[:len(headers)] for row in rows]
            if len(headers) >= 2 and rows:
                found.append({"document": path, "headers": headers, "rows": rows})
        block = []
    return found


def _words(text):
    return {word.casefold() for word in _WORD.findall(str(text or ""))}


def _match(a, b):
    n = min(5, len(a), len(b))
    return a[:n] == b[:n]


def _shared(words, other):
    return {word for word in words if any(_match(word, item) for item in other)}


def _chapter(point):
    try:
        return int(str(point).split(".")[0])
    except ValueError:
        return None


class _Corpus:
    """The points of the compared documents: their texts (every version) and words."""

    def __init__(self, pair_rows):
        texts = {}
        for row in pair_rows or ():
            for text in (row[3], row[4]):
                if text:
                    texts.setdefault(row[2], [])
                    if text not in texts[row[2]]:
                        texts[row[2]].append(text)
        self.points = list(texts)
        words = {point: _words(" ".join(found)) for point, found in texts.items()}
        common = set()
        if len(words) >= 3:
            every = set().union(*words.values())
            common = {word for word in every
                      if sum(1 for found in words.values() if _shared({word}, found))
                      > COMMON_SHARE * len(words)}
        self.words = {point: found - common for point, found in words.items()}
        self.common = common

    def informative(self, text):
        return {word for word in _words(text) if not _shared({word}, self.common)}

    def chapter(self, number):
        return [point for point in self.points if _chapter(point) == number]


def _row_key(row):
    """(key column index, key text, chapter number) of a row's code in its first two
    cells ("JK-06"), or (None, None, None)."""
    for index, cell in enumerate(row[:2]):
        found = _CODE.match(str(cell or ""))
        if found:
            return index, found.group(1).strip(), int(found.group(2))
    return None, None, None


def _row_text(row, key_index):
    return " ".join(str(cell or "") for index, cell in enumerate(row) if index != key_index)


def reference_tables(tables, skip=()):
    """The tables a point can be linked to: every table of `tables` ([{"document",
    "headers", "rows"}]) with two or more columns and a row, not of a compared document
    (`skip`), with each row's key (keys: [(key index, key, chapter number)])."""
    found = []
    for table in tables or ():
        if table["document"] in skip or len(table["headers"]) < 2 or not table["rows"]:
            continue
        found.append(dict(table, keys=[_row_key(row) for row in table["rows"]]))
    return found


def _aligned(table, corpus):
    """True when the table's codes are the chapters of the compared documents."""
    coded = [(row, key) for row, key in zip(table["rows"], table["keys"]) if key[1]]
    if len(coded) < 2:
        return False
    hits = [(row, key) for row, key in coded if corpus.chapter(key[2])]
    if len(hits) < CODE_HIT_SHARE * len(coded) or len(hits) < 2:
        return False
    backed = sum(1 for row, key in hits if any(
        _shared(corpus.informative(_row_text(row, key[0])), corpus.words[point])
        for point in corpus.chapter(key[2])))
    return backed * 2 >= len(hits)


def references(pair_rows, tables, skip=()):
    """[{point, document, headers, row, key_index, key, link}] of the reference tables'
    rows linked to the paired points. `tables`: reference_tables(); `skip`: the
    documents compared."""
    corpus = _Corpus(pair_rows)
    if not corpus.points:
        return []
    known = set(corpus.points)
    found = []
    for table in tables or ():
        if table["document"] in skip:
            continue
        aligned = _aligned(table, corpus)
        for row, (key_index, key, number) in zip(table["rows"], table["keys"]):
            entry = {"document": table["document"], "headers": list(table["headers"]),
                     "row": list(row), "key_index": key_index, "key": key}
            words = corpus.informative(_row_text(row, key_index))
            linked = set()
            for cell in row:
                named = _POINT_CELL.match(str(cell or ""))
                if named and named.group(1) in known and named.group(1) not in linked:
                    linked.add(named.group(1))
                    found.append(dict(entry, point=named.group(1), link=LINK_NUMBER))
            chapter = corpus.chapter(number) if aligned and key else []
            for point in chapter:
                if point in linked:
                    continue
                linked.add(point)
                sure = len(chapter) == 1 or \
                    len(_shared(words, corpus.words[point])) >= MIN_SHARED_WORDS
                found.append(dict(entry, point=point, link=LINK_CODE if sure else LINK_CHAPTER))
            if linked:
                continue
            scores = {point: len(_shared(words, corpus.words[point])) for point in corpus.points}
            best = max(scores.values()) if scores else 0
            if best >= MIN_SHARED_WORDS:
                found += [dict(entry, point=point, link=LINK_CONTENT)
                          for point in corpus.points if scores[point] == best]
    order = {point: index for index, point in enumerate(corpus.points)}
    found.sort(key=lambda item: order.get(item["point"], len(order)))
    return found


def rows(links):
    """The rows of TABLE: [point_no, document_name, row_key, heading, value, link]."""
    out = []
    for link in links:
        for index, (heading, value) in enumerate(zip(link["headers"], link["row"])):
            if index == link["key_index"] or value in (None, "") or \
                    str(value).strip().rstrip(".") == link["point"]:
                continue
            out.append([link["point"], link["document"], link["key"], heading, value,
                        link["link"]])
    return out[:MAX_ROWS]


def prompt_lines(table):
    return ["", "POINT REFERENCES (found by the code; data): the task table %s links the "
            "numbered points to the rows of the other documents' tables (a clause list, a "
            "policy): point_no, document_name, row_key (the row's code), heading (the "
            "table's column header) and value (that cell, verbatim). link: number (the row "
            "names the point) and code (the row's code is the point's chapter and its words "
            "fit): the engine writes these values into a point matrix column named as the "
            "heading (e.g. the approved position); chapter (the row's code is the point's "
            "chapter, but its words may be about the chapter's other points) and content "
            "(shared words only): judge whether the row is about the point; if it is, quote "
            "its value whole, else write that there is none. Never write a position, a level "
            "or a figure no row gives. A negotiation question column holds, for each changed "
            "point, a real question to the other party in your own words, never a yes/no "
            "mark and never the clause text again. Keep the documents' point order (ORDER "
            "BY _row of the pairs), never the point numbers sorted as text." % table]


# -- the review of a result table -------------------------------------------------------------

def point_key(value, known):
    """The point a short cell names ("6.2", "8.4 (új)", 14.2 as a number), or None; a
    clause's text naming a point ("a 6.1 pont szerinti díj") names none."""
    if value is None:
        return None
    if isinstance(value, float):
        value = repr(value)
    value = str(value).strip()
    if len(value) > POINT_CELL_CHARS:
        return None
    for found in _POINT_IN.findall(value):
        if found in known:
            return found
    return None


def _quotes(cell, value):
    """True when a cell quotes a reference value (or the value is the cell's part)."""
    cell, value = _norm(cell).rstrip(" ."), _norm(value).rstrip(" .")
    if not cell or not value:
        return False
    return (len(value) >= SOURCED_CHARS and value in cell) or \
        (len(cell) >= SOURCED_CHARS and cell in value)


def question_problem(question, old, new):
    """Why a question cell is no question for a changed point, or None."""
    text = " ".join(str(question if question is not None else "").split())
    if not text:
        return "empty"
    if fold(text).strip(" .!") in YES_NO:
        return "yes_no"
    if "?" not in text:
        return "no_question"
    norm = _norm(text)
    asked = _words(text)
    for clause in (old, new):
        clause = _norm(clause)
        if not clause:
            continue
        if norm.rstrip("?").strip() == clause.rstrip(".").strip() or \
                (len(clause) >= 20 and clause.rstrip(".") in norm):
            return "repeats_text"
        if len(asked) >= 5 and len(_shared(asked, _words(clause))) >= REPEAT_SHARE * len(asked):
            return "repeats_text"
    return None


class Points:
    """The paired points and their reference rows, for the review of result tables."""

    def __init__(self, pair_rows, links=(), tables=()):
        self.pairs = {}
        self.order = {}         # the pair's rows come in the documents' order (merged_order)
        for row in pair_rows or ():
            pair = (row[0], row[1])
            self.pairs.setdefault(pair, {})[row[2]] = (row[3], row[4], bool(row[5]))
            self.order.setdefault(pair, []).append(row[2])
        self.known = {point for found in self.pairs.values() for point in found}
        self.links = {}
        for link in links or ():
            self.links.setdefault(link["point"], []).append(link)
        # the tables a point is linked to by its number or its chapter: the review writes
        # the columns named as their headings
        linked = {(link["document"], tuple(link["headers"])) for link in links or ()
                  if link["link"] != LINK_CONTENT}
        self.tables = [table for table in tables or ()
                       if (table["document"], tuple(table["headers"])) in linked]

    def __bool__(self):
        return bool(self.pairs)

    def _point_column(self, rows):
        best, count = None, 0
        for index in range(len(rows[0])):
            values = [row[index] for row in rows if row[index] not in (None, "")]
            hits = sum(1 for value in values if point_key(value, self.known))
            if hits >= 2 and hits >= 0.6 * len(values) and hits > count:
                best, count = index, hits
        return best

    def _pair(self, rows, column):
        """The two documents a table compares, old one first: the pair whose texts its
        cells quote, the old text left of the new one; else the first pair."""
        votes = {}
        for row in rows:
            point = point_key(row[column], self.known)
            cells = [_norm(cell) for i, cell in enumerate(row) if i != column]
            for pair, found in self.pairs.items():
                if point not in found:
                    continue
                at = [next((index for index, cell in enumerate(cells)
                            if text and cell and (cell == text or
                                                  (len(text) >= 15 and text in cell))), None)
                      for text in (_norm(text) for text in found[point][:2])]
                if at[0] is not None and at[1] is not None:
                    # the first quote of each text: the old one left of the new one
                    votes[pair] = votes.get(pair, 0) + (2 if at[0] < at[1] else 0)
                elif at[0] is not None or at[1] is not None:
                    votes[pair] = votes.get(pair, 0) + 1
        if votes:
            return max(votes, key=votes.get)
        return next(iter(self.pairs))

    def changed(self, pair, point):
        found = self.pairs.get(pair, {}).get(point)
        return found is None or not found[2]

    def texts(self, pair, point):
        found = self.pairs.get(pair, {}).get(point)
        return (found[0], found[1]) if found else (None, None)

    def keys(self, point):
        """The keys of the rows a point is linked to by its number or its chapter."""
        return list(dict.fromkeys(link["key"] for link in self.links.get(point, ())
                                  if link["link"] != LINK_CONTENT and link["key"]))

    def _cell(self, table, heading_index, cell, point, names, keyed):
        """The value the code writes into a point's cell under a heading of a linked
        table, or None when the cell stays. `keyed`: the first column the table fills,
        whose value names its row's key unless the table's key column is shown."""
        same = [link for link in self.links.get(point, ())
                if link["document"] == table["document"] and
                tuple(link["headers"]) == tuple(table["headers"])]
        sure = [link for link in same if link["link"] in WRITTEN_LINKS]
        chapter = [link for link in same if link["link"] == LINK_CHAPTER]
        quoted = [{"row": row, "key": key[1], "key_index": key[0]}
                  for row, key in zip(table["rows"], table["keys"])
                  if _quotes(cell, key[1] if heading_index == key[0] else row[heading_index])]
        none = not _norm(cell) or bool(_NONE.match(fold(cell).strip()))
        if sure:
            chosen = sure
        elif quoted:
            chosen = quoted
        elif chapter and not none:
            chosen = chapter
        else:
            return None
        key_shown = any(key[0] is not None and same_heading(name, table["headers"][key[0]])
                        for key in table["keys"] for name in names)
        values = []
        for link in chosen:
            is_key = heading_index == link["key_index"]
            value = link["key"] if is_key else link["row"][heading_index]
            if value in (None, ""):
                continue
            if not is_key and link["key"] and keyed and not key_shown:
                value = "%s: %s" % (link["key"], value)
            if value not in values:
                values.append(value)
        return "; ".join(str(value) for value in values) or None

    def review(self, columns, labels, rows, title=None):
        """{column, pair, fills, asks, order} of a result table, or None when it is no
        table of the points. fills: [{row, column, point, old, new}]; asks: the question
        cells to write [{row, column, point, problem, old_text, new_text, references}];
        order: the rows' new order (indexes), None when it stands. `title`: the table's
        title, which may name the column its rows are grouped by."""
        if not rows:
            return None
        names = [labels.get(column, column) for column in columns]
        column = self._point_column(rows)
        if column is None:
            return None
        pair = self._pair(rows, column)
        points = [point_key(row[column], self.known) for row in rows]
        out = {"column": columns[column], "pair": list(pair), "fills": [], "asks": [],
               "order": None}
        matched, filled, keyed = [], {}, set()
        for index, name in enumerate(names):
            if index == column or is_question_column(name):
                continue
            for table in self.tables:
                heading_index = next((position for position, heading
                                      in enumerate(table["headers"])
                                      if same_heading(name, heading)), None)
                if heading_index is None:
                    continue
                matched.append(index)
                first = id(table) not in keyed
                keyed.add(id(table))
                for row_number, point in enumerate(points):
                    if not point:
                        continue
                    old = rows[row_number][index]
                    new = self._cell(table, heading_index, old, point, names, first)
                    if new and _norm(old) != _norm(new):
                        filled[(row_number, index)] = new
                        out["fills"].append({"row": row_number, "column": columns[index],
                                             "point": point, "old": old, "new": new})
                break

        def value(row_number, position):
            return filled.get((row_number, position), rows[row_number][position])
        for index, name in enumerate(names):
            if index == column or not is_question_column(name):
                continue
            for row_number, point in enumerate(points):
                if not point or not self.changed(pair, point):
                    continue
                old_text, new_text = self.texts(pair, point)
                problem = question_problem(rows[row_number][index], old_text, new_text)
                if problem:
                    out["asks"].append({
                        "row": row_number, "column": columns[index], "point": point,
                        "problem": problem, "old_text": old_text, "new_text": new_text,
                        "references": ["%s: %s" % (names[position], value(row_number, position))
                                       for position in matched
                                       if _norm(value(row_number, position))]})
            break
        out["order"] = self._order(rows, column, points, pair, names, title)
        return out

    def _order(self, rows, column, points, pair, names, title):
        rank = {point: index for index, point in enumerate(self.order.get(pair, []))}
        if len(rows) < 2 or not any(point in rank for point in points):
            return None
        group = self._group_column(rows, column, names, title)
        late = len(rank)

        def key(index):
            return rank.get(points[index], late)
        if group is None:
            order = sorted(range(len(rows)), key=key)
        else:
            order, start = [], 0
            for index in range(1, len(rows) + 1):
                if index == len(rows) or _norm(rows[index][group]) != _norm(rows[start][group]):
                    order += sorted(range(start, index), key=key)
                    start = index
        return order if order != list(range(len(rows))) else None

    @staticmethod
    def _group_column(rows, column, names, title):
        """A column the rows are grouped by (each value in one run, 2..n/2 values) that
        the table's title names ("... prioritási szint szerint": Szint); a grouping the
        title does not ask for is the model's, the documents' order stands."""
        asked = _words(title)
        for index in range(len(rows[0])):
            if index == column or not _shared(_words(names[index]), asked):
                continue
            values = [_norm(row[index]) for row in rows]
            runs = [value for position, value in enumerate(values)
                    if position == 0 or value != values[position - 1]]
            if 2 <= len(runs) <= len(rows) // 2 and len(runs) == len(set(runs)):
                return index
        return None


# -- the questions ---------------------------------------------------------------------------

QUESTION_SYSTEM = """You write the negotiation questions of a point-by-point comparison \
of two versions of a document. For each POINT write one question that the negotiator \
asks the other party about that point's change.

Rules:
- A real question in {lang}, ending with "?", at most 35 words.
- Name the change in your own words; never copy the old or the new text whole.
- When REFERENCES are given for the point (an approved position, a fallback), ask \
towards them (what the other party would need to accept); never invent a position or a \
figure the texts do not give.
Reply with one JSON object only: {"questions": {"<point>": "<question>", ...}} with every \
POINT."""


def question_prompt(asks, lang):
    """(system, user) of the call that writes the questions of `asks`."""
    lines = []
    for ask in asks:
        lines += ["POINT %s" % ask["point"],
                  "OLD TEXT: %s" % (ask["old_text"] or "(not in the old version)"),
                  "NEW TEXT: %s" % (ask["new_text"] or "(not in the new version)")]
        if ask.get("references"):
            lines.append("REFERENCES: %s" % " | ".join(ask["references"]))
        lines.append("")
    return QUESTION_SYSTEM.replace("{lang}", lang or "the language of the texts"), \
        "\n".join(lines).strip()


def parse_questions(reply):
    """{point: question} of the model's reply. Raises ValueError."""
    text = str(reply or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("the reply is not a JSON object")
    data = json.loads(text[start:end + 1])
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, dict):
        raise ValueError("the reply has no questions object")
    return {str(point).strip(): " ".join(question.split())
            for point, question in questions.items() if isinstance(question, str)}


_TEMPLATES = {
    "hu": ("Elfogadható-e {article} {point} pont módosítása{key}, vagy a korábbi szöveg "
           "visszaállítását kérjük?"),
    "de": ("Ist die Änderung von Punkt {point}{key} annehmbar, oder verlangen wir die "
           "frühere Fassung zurück?"),
    "da": ("Kan ændringen af punkt {point}{key} accepteres, eller beder vi om den "
           "tidligere ordlyd?"),
    "en": ("Can the change to point {point}{key} be accepted, or do we ask for the "
           "earlier wording back?"),
}


def _article(point):
    """The Hungarian article before a point number read aloud: "az" before 1 (egy) and
    5, 50.. (öt), else "a"."""
    chapter = str(point).split(".")[0]
    return "az" if chapter == "1" or chapter.startswith("5") else "a"


def template_question(point, keys, lang):
    """The code's own question for a point (`lang` a code: hu, de, da, else English),
    naming the keys of its reference rows."""
    keys = [key for key in keys or () if key]
    template = _TEMPLATES.get(lang or "", _TEMPLATES["en"])
    key = " (%s)" % ", ".join(dict.fromkeys(keys)) if keys else ""
    text = template.format(point=point, key=key, article=_article(point))
    return text[0].upper() + text[1:]
