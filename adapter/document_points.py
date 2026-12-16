"""The numbered points of the documents as a task table (50/3, AI3).

A point-by-point comparison of two versions of a contract or a policy needs each
point's text from each version, paired by the point's number. Built from the
extracted rules (office_extract.py) the pairing was guessed from the items' names
(".64": the 6.1 monthly fee in the row of 1.4, the 3rd version's 14.2 under the old
text, the old 6.3 and 9.1 empty). Here the code reads the points from the documents'
text itself:

- a point starts a line with its number: "6.1", "14.2.", "3)", "5. §", "§ 5", also
  in Markdown ("**6.1**", "## 7."); a single number needs its "." or ")" (or "§"),
  so a line starting with an amount or a year is no point;
- its text is the rest of that line, verbatim, and the lines it runs on to: a line
  cut inside a sentence (PDF) or a listed item ("a) ...", "- ..."); a blank line,
  a heading, a table row or the next point ends it;
- a document gives points only when it has at least MIN_POINTS of them.

The tables hold one row per point: the document (its path, as the extracted rules
name it), the point's number and its text (TABLE); and, for two documents that number
their points alike (two versions of a contract, a policy or a list: at least
MIN_SHARED numbers in common), their points paired by number (PAIR_TABLE), in both
orders, so a comparison only chooses the old and the new document and never joins
the points itself (.64 live: a FULL JOIN with the documents' filters in its ON
clause listed every point three times). Stdlib only.
"""
import re

TABLE = "document_points"
COLUMNS = ["document_name", "point_no", "point_text"]
PAIR_TABLE = "document_point_pairs"
PAIR_COLUMNS = ["document_a", "document_b", "point_no", "text_a", "text_b", "same_text"]
MIN_POINTS = 2
MIN_SHARED = 2
MAX_POINT_CHARS = 3000
MAX_ROWS = 2000
SAMPLE_ROWS = 4             # rows of each table shown in a prompt: the texts are there too

_POINT = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:[*_]{1,2})?\s*"
    r"(?:(?P<pre>§)\s*)?"
    r"(?P<no>\d{1,3}(?:\.\d{1,3}){0,4})"
    r"(?P<mark>\.?\s*§|\.|\))?"
    r"\s*(?:[*_]{1,2})?\s*[.:)]?\s+"
    r"(?P<text>\S.*)$")
_HEADING = re.compile(r"^\s*#{1,6}\s")
_TABLE_ROW = re.compile(r"^\s*\|")
_LISTED = re.compile(r"^\s*(?:[-\u2022\u2013*]\s|[a-z]\)\s|\([a-z]\)\s|[ivx]+\)\s)")
_SENTENCE_END = re.compile(r"[.!?;:\"\u201d)]\s*$")
_FIGURE_START = re.compile(r"^\d")


def _point(line):
    """(number, text) of a line that starts a point, else None."""
    found = _POINT.match(line)
    if not found:
        return None
    number, text = found.group("no"), found.group("text").strip()
    if "." not in number and not (found.group("mark") or found.group("pre")):
        return None
    if _FIGURE_START.match(text) and "." not in number:
        return None
    if not re.search(r"[^\W\d_]", text):
        return None
    return number.rstrip("."), text


def points(text):
    """[(number, text)] of the numbered points of one document, in order. 54/4 (AL5): a
    PDF's text has a blank line after every line it breaks; a point cut inside a sentence
    runs on across it to a line that goes on in lower case ("The purpose of the" /
    "processing: payroll")."""
    found, current, gap = [], None, False
    for raw in str(text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line and current is not None and not _SENTENCE_END.search(current[1]) and \
                not _HEADING.match(raw):
            gap = True
            continue
        if gap and current is not None:
            gap = False
            if line[:1].islower() and not _point(line) and len(current[1]) < MAX_POINT_CHARS:
                current[1] = (current[1] + " " + line)[:MAX_POINT_CHARS]
                continue
            current = None
        gap = False
        if not line or _HEADING.match(raw) or _TABLE_ROW.match(raw):
            point = _point(line) if line and _HEADING.match(raw) else None
            current = None
            if point:
                current = [point[0], point[1]]
                found.append(current)
            continue
        point = _point(line)
        if point:
            current = [point[0], point[1]]
            found.append(current)
        elif current is not None and (not _SENTENCE_END.search(current[1]) or
                                      _LISTED.match(line)):
            if len(current[1]) < MAX_POINT_CHARS:
                current[1] = (current[1] + " " + line)[:MAX_POINT_CHARS]
        else:
            current = None
    return [(number, _clean(body)) for number, body in found]


def _clean(text):
    """The point's text with the Markdown emphasis around it off; the words stay."""
    text = re.sub(r"^(?:[*_]{1,2})\s*|\s*(?:[*_]{1,2})$", "", text.strip())
    return " ".join(text.split())


def _documents(texts):
    """[(path, [(number, text)])] of the documents with at least MIN_POINTS points."""
    found = []
    for path, text in texts or ():
        listed = points(text)
        if len(listed) >= MIN_POINTS:
            found.append((path, listed))
    return found


def rows(texts):
    """The rows of TABLE over [(path, text)]: [document_name, point_no, point_text]."""
    out = [[path, number, body] for path, listed in _documents(texts)
           for number, body in listed]
    return out[:MAX_ROWS]


def _same(a, b):
    return a is not None and b is not None and " ".join(a.split()) == " ".join(b.split())


def merged_order(order_a, order_b):
    """The point numbers of two versions in the second one's order, a number only the
    first has right after the one it followed there (51/5: a dropped point stays where
    it stood, a new one where it comes)."""
    out = list(dict.fromkeys(order_b))
    for index, number in enumerate(order_a):
        if number in out:
            continue
        before = order_a[index - 1] if index else None
        out.insert(out.index(before) + 1 if before in out else 0, number)
    return out


def pair_rows(texts):
    """The rows of PAIR_TABLE: for every ordered pair of documents sharing MIN_SHARED
    point numbers, each number of either in the documents' order (merged_order: the
    second document's, a number only the first has where it stood there):
    [document_a, document_b, point_no, text_a, text_b, same_text]. A number a document
    writes twice keeps its first point."""
    documents = []
    for path, listed in _documents(texts):
        by_number = {}
        for number, body in listed:
            by_number.setdefault(number, body)
        documents.append((path, [number for number, _ in listed], by_number))
    out = []
    for path_a, order_a, a in documents:
        for path_b, order_b, b in documents:
            if path_a == path_b or len(set(a) & set(b)) < MIN_SHARED:
                continue
            numbers = merged_order(order_a, order_b)
            out += [[path_a, path_b, number, a.get(number), b.get(number),
                     1 if _same(a.get(number), b.get(number)) else 0] for number in numbers]
    return out[:MAX_ROWS]


def prompt_lines(points_table, pairs_table=None):
    """The tables for every prompt of the task: what they hold and how a comparison of
    documents reads them."""
    lines = ["", "DOCUMENT POINTS (read by the code from the documents' text; data): the "
             "task table %s lists the numbered points (clauses, sections) of the documents, "
             "one row per point: document_name, point_no (its number as written) and "
             "point_text (its text, verbatim); ORDER BY _row keeps the documents' order."
             % points_table]
    if pairs_table:
        lines.append(
            "The task table %s pairs the points of two documents that number their points "
            "alike (versions of a contract, a policy or a list) by point_no: document_a, "
            "document_b, point_no, text_a and text_b (verbatim; empty where that document "
            "lacks the point), same_text (1 when the two texts are the same, else 0); each "
            "pair of documents is there in both orders. A comparison point by point reads "
            "it: choose the old version as document_a and the new one as document_b "
            "(WHERE document_a = '<old>' AND document_b = '<new>'), keep the points whose "
            "same_text is 0, take text_a as the old text and text_b as the new text as they "
            "are, ORDER BY _row. Never join the points yourself." % pairs_table)
    lines.append("Never put a point's text together from the extracted rules or by typing "
                 "it, and never guess a point's number from a rule's name.")
    return lines
