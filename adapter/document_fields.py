"""The values the documents write after a label, as a task table (54/4, AL5).

A record of processing activities compared with the signed data processing agreements
(O7, .69) came back with "A szerződés határozatlan időre jön létre, 60 napos felmondási
idővel." as the agreement's tax number and purpose, and the breach clause as its data
categories: every processor "differs". The agreements state those fields in prose
("... másrészről Példa Kft. (székhely: ..., adószám: 12345678-2-13) mint
Adatfeldolgozó ...", "Az adatkezelés célja: bérszámfejtés."); the extracted rules
(office_extract.py) hold what a calculation needs (a notice period, a deadline), not
those fields, so the query took the sentences it had, or a numbered point by its
position (document_points.py: point 3 of one agreement is not point 3 of another).
In English the data categories came from point 2 under a GROUP BY that kept another
point's row: NULL for every agreement, and the health data of one was lost.

Here the code reads the fields themselves: every "label: value" a document writes.

- The text is read in paragraphs. A PDF's text breaks every line (with a blank line
  between them): a line ends its paragraph only when it ends a sentence or is clearly
  shorter than the document's full lines; the other documents write a paragraph a line.
- A label is the words before a colon followed by a space, back to the start of the
  sentence, of a parenthesis, or a comma or semicolon (at most MAX_LABEL_WORDS words;
  a time "10:30" or a link is no label).
- Its value runs to the end of its clause: the end of the sentence, a semicolon, the
  parenthesis the label stands in closing, or a comma that a next label follows. A
  list ("név, születési dátum, egészségügyi adatok (...)") stays whole.
- The party is the company the sentence names last before the label (a name ending in
  a legal form, company_names.py), e.g. the processor of its own tax number; a sentence
  that names none takes the document's own party (the one company of the document that
  not every other document names: the processor, not the controller), else empty.

One row per value: document_name, party, label, value (verbatim), the heading of its point
and the whole sentence. The prompt lines tell the planner and the analyst that a field is
read from `value` by its label or heading and document, never a sentence in its place, that
a register's items pair with documents by an identifier both write before their names, and
that a paired item's other fields come from the same document. Stdlib only.
"""
import re

import company_names

TABLE = "document_fields"
COLUMNS = ["document_name", "party", "label", "value", "heading", "sentence"]
RECORDS_TABLE = "document_records"
MAX_RECORD_COLUMNS = 24
MAX_LABEL_WORDS = 16
MAX_HEADING_WORDS = 8
MAX_VALUE_CHARS = 300
MAX_VALUE_WORDS = 45
MAX_SENTENCE_CHARS = 600
MAX_ROWS = 2000
MIN_FIELDS = 2              # a document gives fields only when it writes this many
SAMPLE_ROWS = 6
SHORT_LINE = 0.6            # a PDF line this much shorter than its full lines ends a paragraph
MAX_NAME_WORDS = 10

# Abbreviations a full stop does not end a sentence after (folded, without the stop).
_ABBREVIATIONS = {
    "kft", "zrt", "nyrt", "bt", "kkt", "rt", "ltd", "plc", "inc", "corp", "co", "llc", "gmbh",
    "ag", "aps", "u", "utca", "krt", "sz", "szam", "kb", "pl", "stb", "ill", "dr", "id",
    "no", "nr", "nos", "vs", "etc", "eg", "ie", "hrsz", "tel", "fax", "mr", "mrs", "ms",
    "st", "str", "bzw", "ca", "evtl", "inkl", "ggf", "vgl", "zb", "dvs", "bl", "mv", "jf",
    "ev", "ny", "cg", "art", "par", "pt", "ff",
}
_COLON = re.compile(r":(?=\s)")
_LABEL_START = re.compile(r"[(,;|\u2013\u2014]|\.\s|^")
_TIME_OR_LINK = re.compile(r"(?:\d|https?|ftp|mailto)$", re.I)
_NEXT_LABEL = re.compile(r",\s+((?:[^\s,;:()]+\s+){0,%d}[^\s,;:()]+):\s" % (MAX_LABEL_WORDS - 1))
_SENTENCE_END = re.compile(r"[.!?](?=\s+[\"'\u201e\u201c(]?[A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ0-9])|[.!?]\s*$")
_CONNECTORS = {"és", "es", "and", "und", "og", "&", "-", "\u2013", "of", "für", "for"}
_ROLE_MARKERS = {"mint", "as", "als", "som"}
_ID_LABEL = re.compile(
    r"azonosito|identifier|agreement (?:no|number|ref)|contract (?:no|number|ref)|"
    r"dpa (?:no|number|ref)|szerzodesszam|szerzodes szama|reference number|referenznummer|"
    r"kontraktnummer|aftalenummer")
_TAX_LABEL = re.compile(
    r"adoszam|adoazonosito|tax (?:number|id|no)|vat (?:number|id|no)|"
    r"steuernummer|steuer id|cvr|momsnummer|cvr nummer")
_PURPOSE_LABEL = re.compile(
    r"tevekenyseget vegzi|adatkezeles celja|adatkezelesi cel|purpose of (?:the )?processing|"
    r"purpose|subject")
_DATA_LABEL = re.compile(
    r"adatokat adja at|atadott szemelyes adatok|kezelt adatok kore|szemelyes adatok kore|"
    r"szemelyes adatokat kezeli|personal data transferred|personal data categories|"
    r"personal data|processed data")
_LIST_WORDS = re.compile(r"\s+(?:és|valamint|illetve|and|und|sowie|og)\s+", re.I)
_REGISTER_NAME = re.compile(
    r"adatfeldolgozo|processor|service provider|supplier|company|organisation|organization|"
    r"unternehmer|leverandor")
_REGISTER_REFERENCE = re.compile(
    r"^szerzodes(?:$|[\s/].*)|agreement.*(?:order|no|number|ref)|"
    r"contract.*(?:order|no|number|ref)|processor.*reference|auftrags.*(?:nr|nummer)|"
    r"aftale.*(?:nr|nummer)")
_REGISTER_CATEGORIES = re.compile(
    r"adatkategori|personal data categor|data transferred|personenbezogene daten|"
    r"personoplysninger|processed data")
_RECORD_COMPARISON = re.compile(
    r"adatkezelesi nyilvantartas|adatfeldolgoz|record of processing|records of processing|"
    r"data processing register|processor register|behandlingsaktivit|verarbeitungsverzeichnis|"
    r"elt[a-z]*er|discrep|difference|missing|fehlt|mangler")
_ISSUE = re.compile(
    r"hi[a-z]*ny|elt[eé]r|kulonb|különb|nincs|nem szerepel|nem tal[a-z]*l|missing|absent|"
    r"not in|no (?:document|contract|agreement|record|match)|differ|mismatch|"
    r"abweich|fehlt|nicht vorhanden|mangler|ikke .*forteg|afvig")
_NO_ISSUE = re.compile(
    r"nincs elt[eé]r|nincs kulonb|nincs különb|nem elt[eé]r|"
    r"no (?:difference|discrepancy|mismatch)|"
    r"without (?:difference|discrepancy)|matches|egyez|keine abweich|ingen afvig")
RECORD_FIXED_COLUMNS = [
    "document_name", "party", "party_key", "identifier", "tax_key", "purpose",
    "data_categories", "is_own_party",
]


def _fold(text):
    return company_names.fold(text)


def identifier_key(value):
    """An identifier without case, accents, spaces or punctuation."""
    if value is None:
        return None
    folded = "".join(ch for ch in _fold(value) if ch.isalnum())
    return folded or None


def list_items(value):
    """[(folded item, item as written)] of a comma/semicolon-separated list."""
    if value is None:
        return []
    text, depth, parts, current = str(value), 0, [], []
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        if ch in ",;\n\u2022" and not depth:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    out = []
    for part in parts:
        pieces, start = [], 0
        for word in _LIST_WORDS.finditer(part):
            before = part[:word.start()]
            if before.count("(") + before.count("[") == before.count(")") + before.count("]"):
                pieces.append(part[start:word.start()])
                start = word.end()
        pieces.append(part[start:])
        for item in pieces:
            item = item.strip(" .\t-\u2013")
            if item:
                out.append((_fold(item), item))
    return out


def same_list(a, b):
    """Whether two lists hold the same items, independent of order and punctuation."""
    if a is None or b is None:
        return None
    return int({key for key, _ in list_items(a)} == {key for key, _ in list_items(b)})


def _text_key(value):
    if value in (None, ""):
        return None
    return " ".join(_fold(value).split()) or None


def _row(headers, values):
    return dict(zip(headers, values))


def _register_fields(tables):
    """[(table name, [(field, value), ...])] of processor-register shaped tables."""
    out = []
    for table, headers, rows in tables or ():
        folded = [_fold(header) for header in headers]
        roles = {
            "party": next((i for i, header in enumerate(folded)
                           if _REGISTER_NAME.search(header)), None),
            "tax_key": next((i for i, header in enumerate(folded)
                             if _TAX_LABEL.search(header)), None),
            "identifier": next((i for i, header in enumerate(folded)
                                if _REGISTER_REFERENCE.search(header) or
                                _ID_LABEL.search(header)), None),
            "purpose": next((i for i, header in enumerate(folded)
                             if _PURPOSE_LABEL.search(header)), None),
            "data_categories": next((i for i, header in enumerate(folded)
                                     if _REGISTER_CATEGORIES.search(header) or
                                     _DATA_LABEL.search(header)), None),
        }
        if roles["party"] is None or not any(roles[name] is not None for name in
                                             ("tax_key", "identifier",
                                              "data_categories")):
            continue
        for values in rows or ():
            item = {name: values[index] if index is not None and index < len(values) else None
                    for name, index in roles.items()}
            item["table"] = table
            item["tax"] = item.get("tax_key")
            item["party_key"] = company_names.key(item["party"])
            item["tax_key"] = identifier_key(item["tax_key"])
            item["identifier_key"] = identifier_key(item["identifier"])
            if item["party_key"] or item["tax_key"] or item["identifier_key"]:
                out.append(item)
    return out


def _own_documents(headers, rows):
    if "is_own_party" not in headers:
        return []
    out = []
    for values in rows or ():
        item = _row(headers, values)
        if str(item.get("is_own_party") or 0) != "1":
            continue
        item["identifier_key"] = identifier_key(item.get("identifier"))
        out.append(item)
    return out


def _pair_registers(registers, documents):
    """One-to-one pairs by identifier, tax, then party key; unpaired sides are kept."""
    left, right, pairs = list(registers), list(documents), []
    getters = (lambda item: item.get("identifier_key"),
               lambda item: item.get("tax_key"),
               lambda item: item.get("party_key"))
    for getter in getters:
        by_left, by_right = {}, {}
        for item in left:
            key = getter(item)
            if key:
                by_left.setdefault(key, []).append(item)
        for item in right:
            key = getter(item)
            if key:
                by_right.setdefault(key, []).append(item)
        for key in list(by_left):
            a, b = by_left[key], by_right.get(key) or []
            if len(a) != 1 or len(b) != 1:
                continue
            pairs.append((a[0], b[0]))
            left.remove(a[0])
            right.remove(b[0])
    return pairs, left, right


def record_discrepancies(tables, record_headers, record_rows):
    """Deterministic differences between processor registers and own-party records."""
    registers = _register_fields(tables)
    documents = _own_documents(record_headers, record_rows)
    pairs, only_register, only_document = _pair_registers(registers, documents)
    found = []
    for register in only_register:
        found.append({
            "kind": "missing_document", "register": register, "document": None,
            "party": register.get("party"), "identifier": register.get("identifier"),
            "tax_key": register.get("tax_key"), "fields": [],
        })
    for document in only_document:
        found.append({
            "kind": "missing_register", "register": None, "document": document,
            "party": document.get("party"), "identifier": document.get("identifier"),
            "tax_key": document.get("tax_key"), "fields": [],
        })
    for register, document in pairs:
        fields = []
        register_id = register.get("identifier_key")
        document_id = document.get("identifier_key")
        register_tax = register.get("tax_key")
        document_tax = document.get("tax_key")
        register_purpose = _text_key(register.get("purpose"))
        document_purpose = _text_key(document.get("purpose"))
        for field, same in (
                ("identifier", None if not (register_id and document_id) else
                 register_id == document_id),
                ("tax_key", None if not (register_tax and document_tax) else
                 register_tax == document_tax),
                ("purpose", None if not (register_purpose and document_purpose) else
                 register_purpose == document_purpose),
                ("data_categories", same_list(register.get("data_categories"),
                                              document.get("data_categories")))):
            if same == 0:
                fields.append(field)
        if fields:
            found.append({
                "kind": "field_mismatch", "register": register, "document": document,
                "party": register.get("party") or document.get("party"),
                "identifier": register.get("identifier") or document.get("identifier"),
                "tax_key": register.get("tax_key") or document.get("tax_key"),
                "fields": fields,
            })
    found.sort(key=lambda item: (item["kind"], item.get("party") or ""))
    return found, pairs


def _compact(value):
    return "".join(ch for ch in _fold(value) if ch.isalnum())


def _counterpart_absent(value, header=""):
    import field_checks  # noqa: PLC0415 -- field_checks imports this module's readers
    return field_checks.counterpart_absent(value, header)


def _row_entities_match(issue, row):
    compact = _compact(" | ".join(str(value) for value in row if value not in (None, "")))
    entities = []
    for side in (issue.get("register"), issue.get("document")):
        if side:
            entities.extend((side.get("identifier_key") or side.get("identifier"),
                             side.get("tax_key"), side.get("party_key")))
    keys = {_compact(value) for value in entities if value}
    return any(key and key in compact for key in keys)


def _field_mismatch_words(issue):
    fields = set(issue.get("fields") or ())
    if "data_categories" in fields:
        return re.compile(r"adat.*kategor|adatkategor|personal data|data categor|"
                          r"egeszsegugyi|health data|personenbezogene daten|"
                          r"kategor.*personoplys|helbredsoplys|"
                          r"\bhit data\b")
    if "purpose" in fields:
        return re.compile(r"cel|purpose|zweck|formal|formaal")
    if "identifier" in fields:
        return re.compile(r"azonosit|szerzod|agreement|contract|reference|referenz")
    if "tax_key" in fields:
        return re.compile(r"adoszam|tax (?:number|id|no)|vat|steuernummer|cvr")
    return _ISSUE


_MISSING_REGISTER = re.compile(
    r"missing (?:from|in) (?:the )?register|no register|register (?:entry )?missing|"
    r"agreement only|document only|not in (?:the )?register|unregistered|not registered|"
    r"hianyzo.*nyilvantartas|hianyzik.*nyilvantartas|nincs.*nyilvantartas|"
    r"nyilvantartasban nem szerepel|nyilvantartasbol kimaradt|kimaradt.*nyilvantartas|fehlt.*verzeichnis|mangler.*register|ikke.*register")


def _missing_register(value):
    return bool(_MISSING_REGISTER.search(re.sub(r"[_/]+", " ", _fold(value))))


def _issue_matches_row(issue, row, headers=None):
    """A row states this proved issue, with the expected kind rather than any complaint."""
    if not _row_entities_match(issue, row):
        return False
    headers = list(headers or [""] * len(row))
    absent = [(value, headers[index] if index < len(headers) else "")
              for index, value in enumerate(row)
              if _counterpart_absent(value, headers[index] if index < len(headers) else "")]
    if issue["kind"] == "missing_document":
        return bool(absent)
    if issue["kind"] == "missing_register":
        folded = _fold(" | ".join(str(value) for value in row if value not in (None, "")))
        return bool(absent or _missing_register(folded))
    if absent:
        return False
    text = " | ".join(str(value) for value in row if value not in (None, ""))
    folded = _fold(text)
    return bool(_ISSUE.search(folded) and not _NO_ISSUE.search(folded) and
                _field_mismatch_words(issue).search(folded))


def _language_is(lang, aliases):
    return str(lang or "").lower().startswith(aliases)


def _data_category_wording(issue, lang):
    register = issue.get("register") or {}
    document = issue.get("document") or {}
    values = (register.get("data_categories"), document.get("data_categories"))
    if _language_is(lang, ("hungarian", "hu")):
        return "Adatkategória-eltérés: nyilvántartás: %s; szerződés: %s" % values
    if _language_is(lang, ("danish", "da")):
        return "Datakategorier afviger: register: %s; aftale: %s" % values
    if _language_is(lang, ("german", "de")):
        return "Datenkategorien weichen ab: Verzeichnis: %s; Vertrag: %s" % values
    return "Data categories differ: register: %s; agreement: %s" % values


def _data_category_short(lang):
    if _language_is(lang, ("hungarian", "hu")):
        return "Adatkategória-eltérés"
    if _language_is(lang, ("danish", "da")):
        return "Datakategori-afvigelse"
    if _language_is(lang, ("german", "de")):
        return "Datenkategorie-Abweichung"
    return "Data category mismatch"


def _data_category_action(lang):
    if _language_is(lang, ("hungarian", "hu")):
        return "Frissítse a nyilvántartás adatkategóriáit a szerződés szerint"
    if _language_is(lang, ("danish", "da")):
        return "Opdater registerets datakategorier, så de svarer til aftalen"
    if _language_is(lang, ("german", "de")):
        return "Datenkategorien im Verzeichnis an den Vertrag angleichen"
    return "Update the register's data categories to match the agreement"


_FIELD_DETAIL = re.compile(
    r"leiras|reszlet|megjegyz|indok|description|detail|note|reason|finding|"
    r"bem[aæ]rk|beskrivelse|beschreibung|begrund")
_FIELD_ACTION = re.compile(
    r"javasolt|intezkedes|action|recommend|suggest|anbefal|vorschlag|massnahme")



def _missing_wording(issue, lang, action=False):
    if issue["kind"] == "field_mismatch":
        return _data_category_action(lang) if action else _data_category_short(lang)
    missing_document = issue["kind"] == "missing_document"
    if _language_is(lang, ("hungarian", "hu")):
        if action:
            return "Pótolja a szerződést vagy törölje a nyilvántartási bejegyzést" if \
                missing_document else "Vegye fel a feldolgozót az adatkezelési nyilvántartásba"
        return "Hiányzó szerződés" if missing_document else "Hiányzó nyilvántartás"
    if _language_is(lang, ("danish", "da")):
        if action:
            return "Indgå en aftale eller fjern registerposten" if missing_document else \
                "Tilføj behandlingen til registret"
        return "Manglende aftale" if missing_document else "Manglende registerpost"
    if _language_is(lang, ("german", "de")):
        if action:
            return "Vereinbarung nachholen oder Registereintrag entfernen" if \
                missing_document else "Auftragnehmer im Verzeichnis erfassen"
        return "Fehlende Vereinbarung" if missing_document else "Fehlender Verzeichniseintrag"
    if action:
        return "Execute a data-processing agreement or remove the register entry" if \
            missing_document else "Add the processor to the processing register"
    return "Missing agreement" if missing_document else "Missing register entry"


def _issue_row(issue, headers, lang):
    side = issue.get("register") or issue.get("document") or {}
    if len(headers) == 1:
        values = [side.get("party"), side.get("identifier"),
                  side.get("tax") or side.get("tax_key"), _missing_wording(issue, lang)]
        if issue["kind"] == "field_mismatch":
            values.append(_data_category_wording(issue, lang))
        else:
            values.append(_missing_wording(issue, lang, action=True))
        return [" | ".join(str(value) for value in values if value)]
    row = [None] * len(headers)
    for index, header in enumerate(headers):
        folded = _fold(header)
        if re.search(r"adatfeldolgozo|processor|supplier|company|firm|name", folded):
            row[index] = side.get("party")
        elif re.search(r"adoszam|tax (?:number|id|no)|vat|cvr", folded):
            row[index] = side.get("tax_key")
        elif re.search(r"szerzod.*(?:szam|number|no|ref)|agreement.*(?:number|no|ref)|"
                       r"contract.*(?:number|no|ref)|reference|azonosito|identifier", folded):
            row[index] = side.get("identifier")
        elif _FIELD_ACTION.search(folded):
            row[index] = _missing_wording(issue, lang, action=True)
        elif re.search(r"tipus|kind|type|status|elt[eé]res|discrep", folded):
            row[index] = _missing_wording(issue, lang)
        elif _FIELD_DETAIL.search(folded):
            row[index] = (_data_category_wording(issue, lang) if issue["kind"] ==
                          "field_mismatch" else _missing_wording(issue, lang))
    missing = [index for index, value in enumerate(row) if value is None]
    if missing:
        detail = _data_category_wording(issue, lang) if issue["kind"] == "field_mismatch" \
            else _missing_wording(issue, lang)
        row[missing[-1]] = detail
    text = [str(value) for value in row if value not in (None, "")]
    if side.get("party") and not any(side.get("party") in value for value in text):
        summary = [side.get("party"), side.get("identifier"),
                   side.get("tax") or side.get("tax_key"),
                   _missing_wording(issue, lang)]
        if issue["kind"] == "field_mismatch":
            summary.append(_data_category_wording(issue, lang))
        row[0] = " | ".join(str(value) for value in summary if value)
    return row

def record_repairs(tables, record_headers, record_rows, outputs, lang="English"):
    """Rows to delete or replace where a paired item is falsely called a missing
    counterpart. A paired data-category mismatch is repaired to that actual kind."""
    expected, pairs = record_discrepancies(tables, record_headers, record_rows)
    by_pair = {(id(register), id(document)): issue for issue in expected
               if issue.get("register") is not None and issue.get("document") is not None
               for register, document in [(issue["register"], issue["document"])]}
    repairs = []
    for output in outputs or ():
        headers = list(output.get("columns") or output.get("keys") or ())
        deleted, replaced, items = [], [], []
        rows = output.get("rows") or ()
        canonical = bool(output.get("canonical") and headers and expected)
        if canonical:
            repairs.append({"name": output["name"],
                            "deleted": list(range(len(rows))),
                            "replaced": [],
                            "added": [_issue_row(issue, headers, lang) for issue in expected],
                            "items": [issue.get("party") or issue.get("identifier") or "-"
                                      for issue in expected]})
            continue
        valid_pairs = set()
        for issue in expected:
            if any(_issue_matches_row(issue, row, headers) for row in rows):
                register, document = issue.get("register"), issue.get("document")
                if register is not None and document is not None:
                    valid_pairs.add((id(register), id(document)))
        reconciled = set()
        for row_index, row in enumerate(rows):
            matched = [(register, document) for register, document in pairs
                       if _row_names_pair(row, register, document)]
            if len(matched) != 1:
                if not any(_issue_matches_row(issue, row, headers) for issue in expected):
                    text = _fold(" | ".join(str(value) for value in row
                                            if value not in (None, "")))
                    if _ISSUE.search(text) and not _NO_ISSUE.search(text):
                        deleted.append(row_index)
                        items.append("unidentified result row")
                continue
            register, document = matched[0]
            absent_cells = [index for index, value in enumerate(row)
                            if _counterpart_absent(
                                value, headers[index] if index < len(headers) else "")]
            missing_register = [index for index, value in enumerate(row)
                                if _missing_register(value)]
            if missing_register and not absent_cells:
                absent_cells = missing_register
            issue = by_pair.get((id(register), id(document)))
            if not absent_cells:
                if not any(_issue_matches_row(issue, row, headers) for issue in expected
                           if issue["kind"] in ("field_mismatch",)):
                    text = _fold(" | ".join(str(value) for value in row
                                            if value not in (None, "")))
                    if _ISSUE.search(text) and not _NO_ISSUE.search(text):
                        deleted.append(row_index)
                        items.append(register.get("party") or
                                     register.get("identifier") or "-")
                continue
            item = register.get("party") or register.get("identifier") or "-"
            pair_key = (id(register), id(document))
            if issue and issue["kind"] == "field_mismatch" and \
                    issue.get("fields") == ["data_categories"] and \
                    pair_key not in valid_pairs and pair_key not in reconciled:
                wording = _data_category_wording(issue, lang)
                columns = set(absent_cells)
                columns.update(index for index, header in enumerate(headers)
                               if _FIELD_ACTION.search(_fold(header)))
                for index, header in enumerate(headers):
                    if re.search(r"adatfeldolgozo|processor|supplier|company|firm|name",
                                 _fold(header)) or \
                            re.search(r"adoszam|tax (?:number|id|no)|vat|cvr", _fold(header)) or \
                            re.search(r"szerzod|agreement|contract|reference|azonosito|identifier",
                                      _fold(header)):
                        columns.add(index)
                for column in columns:
                    header = _fold(headers[column]) if column < len(headers) else ""
                    side = register if register else document
                    if re.search(r"adatfeldolgozo|processor|supplier|company|firm|name", header):
                        value = side.get("party")
                    elif re.search(r"adoszam|tax (?:number|id|no)|vat|cvr", header):
                        value = side.get("tax_key")
                    elif re.search(r"szerzod|agreement|contract|reference|azonosito|identifier",
                                   header):
                        value = side.get("identifier")
                    elif _FIELD_ACTION.search(header):
                        value = _data_category_action(lang)
                    else:
                        value = _data_category_wording(issue, lang) if \
                            (len(headers) == 1 or _FIELD_DETAIL.search(header)) else \
                            _data_category_short(lang)
                    replaced.append((row_index, column, value))
                reconciled.add(pair_key)
                items.append(item)
            else:
                deleted.append(row_index)
                items.append(item)
        complaint = bool(deleted or replaced or any(
            _issue_matches_row(issue, row, headers) for issue in expected for row in rows))
        added = []
        if complaint and headers:
            missing = [issue for issue in expected
                       if not any(_issue_matches_row(issue, row, headers) for row in rows)
                       and not any(item == (issue.get("party") or
                                            issue.get("identifier")) for item in items)]
            for issue in missing:
                added.append(_issue_row(issue, headers, lang))
                items.append(issue.get("party") or issue.get("identifier") or "-")
        if deleted or replaced or added:
            repairs.append({"name": output["name"], "deleted": deleted,
                            "replaced": replaced, "added": added,
                            "items": list(dict.fromkeys(items))})
    return repairs


def _row_names_pair(row, register, document):
    text = _compact(" ".join(str(value) for value in row if value not in (None, "")))
    for side in (register, document):
        keys = (identifier_key(side.get("identifier")) if side else None,
                side.get("tax_key") if side else None, side.get("party_key") if side else None)
        if any(key and _compact(key) in text for key in keys):
            return True
    return False


def compares_records(request):
    """Whether a request asks to reconcile a processing register with documents."""
    return bool(_RECORD_COMPARISON.search(_fold(request)))


def result_findings(request, tables, record_headers, record_rows, outputs):
    """Missing or false discrepancies in a model result, if it compares the register."""
    if not _RECORD_COMPARISON.search(_fold(request)):
        return []
    expected, pairs = record_discrepancies(tables, record_headers, record_rows)
    rows = [(output.get("name") or "Result",
             list(output.get("columns") or output.get("keys") or ()), row)
            for output in outputs or ()
            for row in output.get("rows") or ()]
    findings = []
    for issue in expected:
        if any(_issue_matches_row(issue, row, headers) for _, headers, row in rows):
            continue
        findings.append({
            "kind": "missing_discrepancy",
            "name": "item_record_missing_%s" % identifier_key(
                issue.get("identifier") or issue.get("party")),
            "item": issue.get("party") or issue.get("identifier") or "-",
            "detail": issue["kind"] + (
                ": %s" % ", ".join(issue["fields"]) if issue["fields"] else ""),
        })
    for _, headers, row in rows:
        absent = any(_counterpart_absent(
            value, headers[index] if index < len(headers) else "")
                     for index, value in enumerate(row)) or _missing_register(
                         " | ".join(str(value) for value in row if value not in (None, "")))
        if not absent:
            continue
        names = [(register, document) for register, document in pairs
                 if _row_names_pair(row, register, document)]
        if len(names) != 1:
            continue
        register, document = names[0]
        mismatch = next((issue for issue in expected
                         if issue.get("register") is register and
                         issue.get("document") is document), None)
        findings.append({
            "kind": "false_discrepancy",
            "name": "item_record_false_%s" % identifier_key(
                register.get("identifier") or register.get("party")),
            "item": register.get("party") or register.get("identifier") or "-",
            "detail": ("paired by identifier, tax or party, but called missing; actual "
                       "difference: %s" % ", ".join(mismatch.get("fields") or ()))
                      if mismatch else
                      ("paired by identifier, tax or party and fields agree"),
        })
    return findings


def paragraphs(text, pdf=False):
    """The document's paragraphs, each on one line with its spaces collapsed."""
    lines = [" ".join(line.split()) for line in str(text or "").replace("\r\n", "\n")
             .split("\n")]
    if not pdf:
        return [line for line in lines if line]
    filled = sorted(len(line) for line in lines if line)
    if not filled:
        return []
    full = filled[min(len(filled) - 1, int(len(filled) * 0.75))]
    out, current = [], ""
    for line in lines:
        if not line:
            continue
        current = (current + " " + line).strip()
        ended = re.search(r"[.!?;]\s*$", line) and not _abbreviation_end(line)
        complete_field = "|" in line and bool(_COLON.search(current)) and \
            current.count("(") == current.count(")")
        if ended or complete_field or len(line) < SHORT_LINE * full:
            out.append(current)
            current = ""
    if current:
        out.append(current)
    return out


def _abbreviation_end(text):
    """Whether `text` ends in an abbreviation's full stop ("Kft.", "u. 1.")."""
    found = re.search(r"(\S+)\.\s*$", text)
    return bool(found) and _fold(found.group(1)).strip("(") in _ABBREVIATIONS


def sentences(paragraph):
    """[(start, end)] of the sentences of one paragraph."""
    out, start = [], 0
    for found in _SENTENCE_END.finditer(paragraph):
        end = found.end()
        word = re.search(r"(\S+)$", paragraph[start:found.start()])
        if word and (_fold(word.group(1)).strip("(") in _ABBREVIATIONS or
                     re.fullmatch(r"\d{1,4}|[A-Za-z]", word.group(1))) and \
                end < len(paragraph.rstrip()):
            # "Kft. Példa", "1. A szerződés", "2026. Március": an abbreviation, a number
            # or an initial before the stop ends no sentence
            continue
        out.append((start, end))
        start = end
    if start < len(paragraph) and paragraph[start:].strip():
        out.append((start, len(paragraph)))
    return [(s + len(paragraph[s:e]) - len(paragraph[s:e].lstrip()), e) for s, e in out]


def _label(sentence, colon):
    """The label before the colon at `colon`, or None."""
    head = sentence[:colon]
    starts = [m.end() for m in _LABEL_START.finditer(head)]
    label = head[max(starts) if starts else 0:].strip(" \"'\u201e\u201d")
    words = label.split()
    if not words or len(words) > MAX_LABEL_WORDS or _TIME_OR_LINK.search(label):
        return None
    if not re.search(r"[^\W\d_]", label):
        return None
    return label


def _value(sentence, colon, in_parenthesis):
    """The value after the colon at `colon`, to the end of its clause."""
    rest = sentence[colon + 1:]
    end = len(rest)
    depth = 0
    for index, ch in enumerate(rest):
        if ch == "(":
            # a parenthesis that holds a next label ("Kft. (székhely: ...") ends the value
            close = rest.find(")", index)
            inner = rest[index + 1:close if close > 0 else len(rest)]
            if _COLON.search(inner) and _label(inner, _COLON.search(inner).start()):
                end = index
                break
            depth += 1
        elif ch == ")":
            if depth:
                depth -= 1
            elif in_parenthesis:
                end = index
                break
        elif ch == ";" and not depth:
            end = index
            break
        elif ch == ":" and not depth:
            # "a: b: c" -- the value runs only to the next label
            back = rest[:index]
            cut = back.rfind(",")
            end = cut if cut >= 0 else index
            break
    found = _NEXT_LABEL.search(rest[:end])
    if found:
        end = found.start()
    value = rest[:end].strip().rstrip(",;:").strip()
    if value.endswith(".") and not _abbreviation_end(value):
        value = value[:-1].rstrip()
    if not value or len(value) > MAX_VALUE_CHARS or len(value.split()) > MAX_VALUE_WORDS:
        return None
    return value


def _names(sentence):
    """[(start, end, name)] of the company names a sentence writes (a legal form at their
    end), in order."""
    tokens = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", sentence)]
    out = []
    for i in range(len(tokens)):
        for spelling, _ in company_names._SPELLINGS:
            size = len(spelling)
            if i + 1 < size:
                continue
            words = [re.sub(r"^\W+|\W+$", "", _fold(t[2])) for t in tokens[i - size + 1:i + 1]]
            if tuple(words) != spelling:
                continue
            last = tokens[i][2]
            if re.search(r"[,;:)]\S*$|\(", "".join(t[2] for t in tokens[i - size + 1:i])):
                continue
            first = i - size + 1
            j = first - 1
            core = []
            while j >= 0 and len(core) < MAX_NAME_WORDS:
                word = tokens[j][2]
                if re.search(r"[,;:.()]$", word) and not _fold(word).rstrip(".") in \
                        _ABBREVIATIONS:
                    break
                bare = word.strip("\"'\u201e\u201d")
                if bare[:1].isupper() or bare[:1].isdigit() and core:
                    core.insert(0, j)
                elif _fold(bare) in _CONNECTORS and core:
                    core.insert(0, j)
                else:
                    break
                j -= 1
            while core and _fold(tokens[core[0]][2]) in _CONNECTORS:
                core.pop(0)
            if j >= 0 and _fold(tokens[j][2]) in _ROLE_MARKERS:
                # "mint Adatkezelő és Példa Kft.": the word after "mint" is a role
                joined = [k for k in core if _fold(tokens[k][2]) in _CONNECTORS]
                if joined:
                    core = core[core.index(joined[0]) + 1:]
            if not core:
                continue
            start = tokens[core[0]][0]
            end = tokens[i][0] + len(re.sub(r"[,;:)]+$", "", last))
            out.append((start, end, sentence[start:end].strip("\"'\u201e\u201d")))
            break
    return out


def fields(text, pdf=False):
    """[(party, label, value, sentence)] of one document's text."""
    out = []
    section = None
    for paragraph in paragraphs(text, pdf):
        spans = sentences(paragraph)
        if len(spans) == 1 and not _COLON.search(paragraph) and _heading(paragraph):
            # a heading line ("3. Időtartam", "DATA PROCESSING AGREEMENT"): the section's
            section = _heading(paragraph)
            continue
        first = paragraph[spans[0][0]:spans[0][1]] if spans else ""
        lead = _heading(first) if len(spans) > 1 and not _COLON.search(first) else None
        for index, (start, end) in enumerate(spans):
            sentence = paragraph[start:end].strip()
            if not sentence:
                continue
            heading = lead if index and lead else section
            names = _names(sentence)
            heading_names = _names(heading or "")
            heading_party = heading_names[0][2] if len(heading_names) == 1 else ""
            for colon in _COLON.finditer(sentence):
                label = _label(sentence, colon.start())
                if label is None:
                    continue
                before = sentence[:colon.start()]
                in_parenthesis = before.count("(") > before.count(")")
                value = _value(sentence, colon.start(), in_parenthesis)
                if value is None:
                    continue
                label_at = colon.start() - len(label)
                party = next((name for s, e, name in reversed(names) if e <= label_at),
                             heading_party)
                out.append((party, label, value, heading or "",
                            sentence[:MAX_SENTENCE_CHARS]))
    return out


def _heading(text):
    """The words of a heading ("2. A kezelt adatok köre." is "A kezelt adatok köre"), or
    None when the text is no heading (too long, a colon, no word, or a sentence: a full
    stop after more than four words with no point number before them)."""
    text = str(text or "").strip()
    number = re.match(r"(?:§\s*)?\d{1,3}(?:\.\d{1,3})*\.?\)?\s+", text)
    body = text[number.end():] if number else text
    ended = bool(re.search(r"[.!?]$", body))
    body = body.rstrip(".").strip()
    words = body.split()
    if not body or ":" in body or len(words) > MAX_HEADING_WORDS or \
            not re.search(r"[^\W\d_]", body) or (ended and not number and len(words) > 4):
        return None
    return body


def rows(texts):
    """The rows of TABLE over [(path, text)]: [document_name, party, label, value,
    heading, sentence]; a document with fewer than MIN_FIELDS fields gives none. A field
    whose sentence names no company takes the document's own party: the one company of the
    document that not every other document names (the processor of an agreement, not the
    controller every agreement names); none when that is not one company."""
    found = []
    for path, text in texts or ():
        listed = fields(text, pdf=str(path or "").lower().endswith(".pdf"))
        if len(listed) >= MIN_FIELDS:
            found.append((path, listed))
    keys = {}
    for path, listed in found:
        for key in {company_names.key(item[0]) for item in listed if item[0]}:
            keys[key] = keys.get(key, 0) + 1
    out = []
    for path, listed in found:
        own = {}
        for item in listed:
            key = company_names.key(item[0]) if item[0] else None
            if key and len(found) > 1 and keys[key] < len(found):
                own.setdefault(key, item[0])
        default = next(iter(own.values())) if len(own) == 1 else None
        out += [[path, party or default, label, value, heading or None, sentence]
                for party, label, value, heading, sentence in listed]
    return out[:MAX_ROWS]


def records(rows):
    """(headers, rows) of RECORDS_TABLE, one row per party of a document.

    Stable identity and comparison fields precede one column per repeated label. A label
    written twice for one party with different values holds them both joined by " | ".
    """
    documents = {row[0] for row in rows}
    seen = {}
    for document, _, label, _, _, _ in rows:
        key = _fold(label).strip()
        seen.setdefault(key, {"labels": {}, "documents": set()})
        seen[key]["labels"][label] = seen[key]["labels"].get(label, 0) + 1
        seen[key]["documents"].add(document)
    least = 2 if len(documents) > 1 else 1
    keys = [key for key in seen if len(seen[key]["documents"]) >= least]
    keys = sorted(keys, key=lambda k: -len(seen[k]["documents"]))[:MAX_RECORD_COLUMNS]
    order = {}
    for document, _, label, _, _, _ in rows:
        key = _fold(label).strip()
        if key in keys:
            order.setdefault(key, len(order))
    keys = sorted(keys, key=order.get)
    if not rows:
        return [], []
    headers = RECORD_FIXED_COLUMNS + [
        max(seen[key]["labels"].items(), key=lambda item: item[1])[0] for key in keys]
    out, at, semantic, identifiers, owners = [], {}, {}, {}, {}
    for document, party, label, value, _, _ in rows:
        pair = (document, company_names.key(party) if party else None)
        if pair not in at:
            at[pair] = len(out)
            out.append([document, party, company_names.key(party) if party else None,
                        None, None, None, None, 0] + [None] * len(keys))
        elif party and len(party) > len(out[at[pair]][1] or ""):
            out[at[pair]][1] = party
        semantic.setdefault(pair, {})
        folded = _fold(label).strip()
        if _TAX_LABEL.search(folded):
            semantic[pair]["tax_key"] = identifier_key(value)
        elif _ID_LABEL.search(folded):
            identifiers.setdefault(document, value)
            owners.setdefault(document, pair[1])
        elif _PURPOSE_LABEL.search(folded):
            semantic[pair]["purpose"] = value
            owners.setdefault(document, pair[1])
        elif _DATA_LABEL.search(folded):
            semantic[pair]["data_categories"] = value
            owners.setdefault(document, pair[1])
        key = _fold(label).strip()
        if key not in keys:
            continue
        row = out[at[pair]]
        column = len(RECORD_FIXED_COLUMNS) + keys.index(key)
        if row[column] is None:
            row[column] = value
        elif value not in row[column].split(" | "):
            row[column] += " | " + value
    for pair, index in at.items():
        row = out[index]
        row[3] = identifiers.get(pair[0])
        row[4] = semantic[pair].get("tax_key")
        row[5] = semantic[pair].get("purpose")
        row[6] = semantic[pair].get("data_categories")
        row[7] = int(owners.get(pair[0]) == pair[1])
    return headers, out


def prompt_lines(table, records_table=None):
    """The table for every prompt of the task: what it holds and how a field is read."""
    lines = [
        "", "DOCUMENT FIELDS (read by the code from the documents' text; data): the task "
        "table %s lists every value a document writes after a label and a colon "
        "(\"adószám: 12345678-2-13\", \"The purpose of the processing: payroll\"), one row "
        "per value: document_name, party (the company the sentence names before the "
        "label; for a sentence that names none, the document's own party: the one company "
        "of the document the other documents do not all name; else empty), label (the "
        "words before the colon, verbatim), value (the words after it to the end of their "
        "clause, verbatim), heading (the title of the point or section the value stands "
        "in, e.g. \"A kezelt adatok köre\", else empty) and sentence." % table,
        "A field a document states (an identifier such as a tax number, a purpose, a list "
        "of categories, a date) is read from value: the row of that document whose label "
        "or heading names the field (label LIKE '%%adószám%%', '%%tax number%%', "
        "'%%célja%%', '%%purpose%%'; heading LIKE '%%adatok köre%%', '%%personal data%%') "
        "and, where a document writes it for several parties, the party's row. Never put a "
        "sentence, a point's text, a rule's quote or another label's value in a field's "
        "place, and never type a value from the texts; a field no row holds for a document "
        "stays empty (NULL), and the result says it was not found.",
        "Pair the items of a register with the documents by an identifier both write (a "
        "tax number, a registration number, an agreement number; compare identifier_key() "
        "on both sides, so spaces and hyphens do not change it) and then every item no "
        "identifier paired by company_key() of its name: a document "
        "may write the name longer or shorter than the register, or another identifier "
        "(a difference to show, never a missing document). An item is without a document "
        "only when neither pairs it. Once an item is paired with a document, every other "
        "field of it is read from that same document (its document_name), never looked up "
        "by the name again. Compare two lists (data categories, items) with "
        "same_list() and show what one side lacks with list_missing(), never as text.",
    ]
    if records_table:
        lines.append(
            "The task table %s holds the same values one row per party of a document. "
            "Its stable columns are party_key, identifier, tax_key, purpose and "
            "data_categories, plus is_own_party (a heuristic: 1 for the first party "
            "assigned an identifier, purpose or data-category field; it is not a verified "
            "processor role), followed by the labels the documents write. Pair a register row "
            "to identifier first, then tax_key, then party_key (company_key() of its name), "
            "and use the fields of that same is_own_party row. After an identifier or tax "
            "number pairs, do not report a longer/shorter company name as a discrepancy. "
            "Compare in both directions: every register item and every is_own_party document "
            "row. A document with no register counterpart is an exception just as a register "
            "item with no document is one; never use a one-way LEFT JOIN that loses either "
            "side. Headings such as Subject or Personal data transferred are headings, never "
            "field values. Join once per item (never to %s again)." %
            (records_table, table))
    return lines
