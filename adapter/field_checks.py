"""A document's field filled with something else, and an item found "missing" whose
identifier a document writes (54/4, AL5).

O7 (.69, HU): the agreements' tax number and purpose came back as "A szerződés
határozatlan időre jön létre, 60 napos felmondási idővel.", their data categories as the
breach clause, so every processor "differed"; the Bakonyi agreement names the company in
full ("... és Tanácsadó Korlátolt Felelősségű Társaság"), the register in short, and the
processor came back "nincs szerződés" though the agreement writes its tax number. A
person sees both at once; these checks see them without a model:

    slipped(outputs, known)     [(title, column, key, [row], sample)]: an output column of
                                values (no text, quote, note or reason column) filled with
                                whole sentences or points of the documents (`known`, their
                                normalized texts), or one headed as an identifier (a tax
                                number) none of whose cells writes one: a field took another
                                text's place
    written(outputs, sources, texts)
                                [(title, [(item, identifier, document)])]: rows that say
                                their item has no counterpart ("nincs szerződés", "no
                                agreement", "Nem" under "Van-e aláírt szerződés?") though
                                an identifier of the item's source row (a tax number) is
                                written in a document

`outputs`: [{"name", "columns", "keys", "rows"}]; `sources`: [(name, headers, rows)] of
the source tables (item_checks._source_tables); `texts`: [(path, text)] of the documents.

Stdlib only.
"""
import re

import company_names
import document_fields
import uniform_checks
import value_compare

MIN_SLIPPED = 2
MIN_SENTENCE_WORDS = 5
MIN_ID_DIGITS = 8
MAX_ITEMS = 8
MAX_ID_ROWS = 2         # a document writing more items' identifiers is a list, not theirs

# The headers of columns that hold a text by design (a clause, a quote, a note, a reason).
_TEXT_HEADER = re.compile(
    r"szoveg|idezet|mondat|rendelkez|kikotes|\bpont\b|klauzul|megjegyz|leiras|megnevez|"
    r"allaspont|tartalek|naplobejegyz|indok|"
    r"magyaraz|forras|bizonyit|reszlet|eszrevetel|"
    r"\btext|quote|sentence|clause|provision|wording|\bnote|comment|remark|descri|reason|"
    r"explan|evidence|source|basis|detail|finding|designation|log entry|approved position|"
    r"fallback|standpunkt|reserve|"
    r"wortlaut|zitat|\bsatz|klausel|bestimmung|bemerk|beschreib|bezeichn|begrund|quelle|"
    r"ruckfall|logeintrag|"
    r"tekst|citat|saetning|bestemmelse|bemaerk|beskriv|kilde|holdning|reserveposition")
# The headers of an identifier column (a tax number, a registration number).
_ID_HEADER = re.compile(
    r"adoszam|adoazonosit|cegjegyzek|nyilvantartasi szam|"
    r"tax (?:number|id|no)|\bvat\b|registration (?:number|no)|company (?:number|no)|"
    r"steuernummer|steuer-?id|ust-?id|handelsregister|\bcvr\b|\bse-nr|momsnummer")
# An identifier written in a cell: digits in groups, a country prefix at most.
_IDENTIFIER = re.compile(r"(?<![\w.,])(?:[A-Z]{2,3}[ -]?)?\d[\d\-/ ]*\d(?![\w.,]?\d)")
_DATE = re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}$|^\d{1,2}[-./]\d{1,2}[-./]\d{4}$")
# What an item's counterpart is called: an absence verdict counts only about it.
_COUNTERPART = re.compile(
    r"szerzodes|megallapodas|dokumentum|okirat|"
    r"agreement|contract|\bdpa\b|document|counterpart|"
    r"vertrag|vereinbarung|dokument|aftale|kontrakt")
_NAMED = (r"(?:szerzodes\w*|megallapodas\w*|dokumentum\w*|okirat\w*|agreement|contract|dpa|"
          r"document|counterpart|vertrag\w*|vereinbarung\w*|dokument\w*|aftale\w*|"
          r"kontrakt\w*)")
# The absence said of the counterpart itself: "nincs (aláírt) szerződés", "no signed
# agreement", "agreement missing" -- not "agreement missing: bank account number", a
# list of what the agreement lacks.
_ABSENT_COUNTERPART = re.compile(
    r"\b(?:nincs|hianyzo|hianyzik|missing|no|without|nem talalhato|kein\w*|fehlt|ohne|"
    r"ingen|mangler|uden)\s+(?:\w+\s+){0,2}?" + _NAMED + r"\b|"
    r"\b" + _NAMED + r"(?:\s*[:\-–]\s*|\s+)(?:\w+\s+)?"
    r"(?:hianyzik|nincs|missing|not found|fehlt|mangler)\b"
    r"(?!\s*:)")
SHORT_VERDICT_WORDS = 3


def _has_counterpart(cell, header):
    """Whether a cell says its item has its counterpart ("Igen" under "Van-e aláírt
    szerződés?", "Yes" under "Signed agreement exists")."""
    return isinstance(cell, str) and value_compare._said(cell) == "yes" and \
        bool(uniform_checks._EXISTS.search(value_compare.fold(header))) and \
        bool(_COUNTERPART.search(value_compare.fold(header)))


def counterpart_absent(value, header):
    """Whether a cell says its item has no counterpart (an agreement, a document): an
    absence of it in the value, or a short verdict under a header naming it
    ("nincs szerződés"; "Nem" under "Van-e aláírt szerződés?"; "missing" under
    "Agreement"). "No – missing in register: bank account number" under "Data categories
    match" is about a category, not the agreement."""
    folded_value = re.sub(r"[_/]+", " ", value_compare.fold(value))
    if not uniform_checks.absent(folded_value, header):
        return False
    if _ABSENT_COUNTERPART.search(folded_value):
        return True
    folded = value_compare.fold(header)
    return len(str(value).split()) <= SHORT_VERDICT_WORDS and \
        bool(_COUNTERPART.search(folded)) and \
        bool(uniform_checks._EXISTS.search(folded) or len(folded.split()) <= 2)


def normalize(text):
    """A text compared without differences of case, accents, spacing and dashes."""
    return value_compare.fold(text).strip(" .;:")


def _headers(output):
    return list(output.get("columns") or output.get("keys") or [])


def _identifiers(text):
    """The identifiers written in a text, digits only ("12345678-2-13" is
    "12345678213"): at least MIN_ID_DIGITS digits, no date."""
    found = []
    for match in _IDENTIFIER.finditer(str(text or "")):
        token = match.group(0).strip()
        digits = re.sub(r"\D", "", token)
        if len(digits) >= MIN_ID_DIGITS and not _DATE.match(token) and \
                not re.fullmatch(r"\d{1,3}(?: \d{3})+", token):
            found.append(digits)
    return found


def slipped(outputs, known):
    """See the module docstring."""
    known = {text for text in known or () if len(text.split()) >= MIN_SENTENCE_WORDS}
    out = []
    for output in outputs or ():
        headers = _headers(output)
        keys = list(output.get("keys") or headers)
        rows = output.get("rows") or []
        for index, header in enumerate(headers):
            folded = value_compare.fold(header)
            if _TEXT_HEADER.search(folded):
                continue
            filled = [(r, row[index]) for r, row in enumerate(rows)
                      if index < len(row) and isinstance(row[index], str) and
                      row[index].strip()]
            if not filled:
                continue
            bad = [(r, cell) for r, cell in filled if normalize(cell) in known]
            if _ID_HEADER.search(folded):
                bad = [(r, cell) for r, cell in filled if not _identifiers(cell) and
                       len(cell.split()) >= 2 and not uniform_checks.absent(cell)]
            if len(bad) >= MIN_SLIPPED and 2 * len(bad) >= len(filled):
                out.append((output["name"], header, keys[index] if index < len(keys)
                            else header, [r for r, _ in bad], bad[0][1]))
    return out


def _source_row(row, sources):
    """(source row, the row's cell naming it) the output row names by a key (a name, a
    code), else None."""
    named = []
    for cell in row:
        if isinstance(cell, str) and len(value_compare.fold(cell)) >= 4 and \
                value_compare._said(cell) is None and not uniform_checks.absent(cell):
            named.append((cell, uniform_checks._keys(cell)))
    if not named:
        return None
    for name, keys in named:
        for _, _, source_rows in sources or ():
            for source_row in source_rows:
                if any(isinstance(cell, str) and uniform_checks._keys(cell) & keys
                       for cell in source_row):
                    return source_row, name
    return None


def _document_names(text, pdf):
    """{company key: name as written} of the company names a document writes."""
    found = {}
    for paragraph in document_fields.paragraphs(text, pdf):
        for start, end in document_fields.sentences(paragraph):
            for _, _, name in document_fields._names(paragraph[start:end]):
                key = company_names.key(name)
                if key and len(key) >= 3:
                    found.setdefault(key, name)
    return found


def written(outputs, sources, texts):
    """See the module docstring."""
    documents = []
    for path, text in texts or ():
        documents.append((path, set(_identifiers(text)),
                          _document_names(text, str(path or "").lower().endswith(".pdf"))))
    if not documents:
        return []
    # a document writing the identifiers or names of several source rows lists them (the
    # register itself, a list of partners): it is no item's own document
    for i, (path, found, names) in enumerate(documents):
        rows = 0
        for _, _, source_rows in sources or ():
            for source_row in source_rows:
                cells = [cell for cell in source_row if isinstance(cell, str)]
                if any(digits in found for cell in cells for digits in _identifiers(cell)) or \
                        any(company_names.key(cell) in names for cell in cells
                            if company_names.has_form(cell)):
                    rows += 1
        if rows > MAX_ID_ROWS:
            documents[i] = (path, set(), {})
    out = []
    for output in outputs or ():
        headers = _headers(output)
        items = []
        for row in output.get("rows") or []:
            cells = [(cell, headers[i] if i < len(headers) else "")
                     for i, cell in enumerate(row)]
            if not any(counterpart_absent(cell, header) for cell, header in cells) or \
                    any(_has_counterpart(cell, header) for cell, header in cells):
                continue
            paired = _source_row(row, sources)
            if paired is None:
                continue
            source_row, name = paired
            hit = None
            for cell in source_row:
                if not isinstance(cell, str):
                    continue
                for digits in _identifiers(cell):
                    path = next((p for p, found, _ in documents if digits in found), None)
                    if path:
                        hit = (name, cell.strip(), path.rsplit("/", 1)[-1])
                        break
                if hit:
                    break
            if hit is None and company_names.has_form(name):
                key = company_names.key(name)
                hit = next(((name, names[key], path.rsplit("/", 1)[-1])
                            for path, _, names in documents if key in names), None)
            if hit and hit[0] not in {item[0] for item in items}:
                items.append(hit)
        if items:
            out.append((output["name"], items[:MAX_ITEMS]))
    return out
