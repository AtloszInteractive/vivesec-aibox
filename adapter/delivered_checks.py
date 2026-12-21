"""Independent checks of the delivered task tables, not of the planner's SQL."""
import re
from collections import defaultdict

import answer_guard
import date_check
import llm
from task_checks import fold

_LOG = re.compile(r"\b(?:\w*naplo\w*|(?:construction |site |work |activity |event )?log\b|"
                  r"\w*tagebuch\w*|\w*logbog\w*|\w*dagbog\w*)")
_ENTRY = re.compile(
    r"^[ \t]*(?:(\d+)\.?[ \t]+(?:sorszamu[ \t]+)?bejegyzes\b|"
    r"(?:log[ \t]+)?(?:entry|eintrag|post(?:ering)?)\s*(?:no\.?|nr\.?|#|:)?[ \t]*(\d+)\b)"
    r"([^\n]*)", re.M)
_LOG_REF = re.compile(r"\b(?:bejegyzes\w*|naplo\w*|log (?:entry|number|id|ref\w*)|"
                      r"entry (?:no|number|id)|eintrag\w*|tagebuch\w*|logbog\w*|postnummer)\b")
_REF = re.compile(r"^(?:forras sor|sorszam|reference(?: (?:number|no|id))?|source (?:row|entry)|"
                  r"kildereference)\.?$")
_PRICE = re.compile(r"\b(?:unit price|\w*egysegar\w*|einzelpreis|einheitspreis|stykpris|"
                    r"enhedspris|net amount|netto (?:ertek|osszeg|betrag)|nettobelob)\b")
_QUANTITY = re.compile(r"\b(?:mennyiseg\w*|quantity|quantities|qty|menge|antal|maengde)\b")
_UNIT = re.compile(r"^(?:unit(?: of measure(?:ment)?)?|uom|(?:mertek)?egyseg|"
                   r"(?:mass|meng(?:en|e))?einheit|(?:mal)?enhed)(?:\s*\([^)]*\))?$")
_MEASURE = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*"
                      r"(m[23]|cm[23]?|mm[23]?|m|km|db|pcs?\.?|pieces?|st(?:k|uck)\.?|"
                      r"kg|g|t|tons?|ml|l|liter|h|hours?|ora|stunden|timer)(?!\w)")
_CURRENCY = re.compile(r"(?:huf|ft\.?|eur|usd|gbp|dkk|chf|cad|aud|pln|czk|sek|nok|"
                       r"forint|euro|dollar|kroner|kr\.?|[€$£¥])", re.I)
_DESCRIPTION = re.compile(r"\b(?:description|megnevezes|leiras|bezeichnung|beschreibung|beskrivelse)\b")
_QUOTE = re.compile(r"\b(?:quote|quotation|idezet|zitat|citat|verbatim|original wording)\b")
_KEY = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+){2,}")
_EVALUATION = re.compile(r"\b(?:\w*ertekel\w*|evaluation|appraisal|assessment|\w*beurteilung\w*|"
                         r"\w*bewertung\w*|\w*vurdering\w*)\b")
_NOTES = re.compile(r"\b(?:jegyzet\w*|notes?|notiz\w*|notat\w*|mentor\w*)\b")
_PERSON = re.compile(r"^\s*(?:munkatars|employee|colleague|mitarbeiter(?:in)?|medarbejder)"
                     r"[ \t]*(?:[:|][ \t]*|\n)([^|\n]+)", re.M)
_OBSERVATION = re.compile(
    r"^[ \t]*(?:tapasztalatok|megfigyelesek|eross[eé]gek|fejlesztendo teruletek|"
    r"observations|findings|strengths|areas for improvement|"
    r"beobachtungen|feststellungen|starken|entwicklungsbedarf|"
    r"observationer|iagttagelser|styrker|udviklingsomrader)[ \t]*:?[ \t]*(?=\S|$)", re.M)
_NOTE_END = re.compile(r"^[ \t]*(?:egyeb|other|sonstiges|ovrigt|"
                       r"javaslat\b|recommendation\b|empfehlung\b|anbefaling\b)", re.M)
_RECOMMENDATION = re.compile(r"\b(?:javaslat|recommendation|empfehlung|anbefaling)\b")
_ASPECT_BREAK = re.compile(r"[,;!?]|\.(?!\d)|\n|\b(?:de|but|aber|men|és|and|und|og)\b", re.I)
_COMMON = frozenset("""tovabbra figyelni arra annyira egeszen nagyon alapjan szerint hogy kell
    illetve ezt azok ezek munka munkahely feladat kapott volt van lesz maradt tovabbi
    meg mindig szinten tovabba without there their which would could these those really
    should however generally work tasks staff still already also because dorthin sollte
    bereits wurde weiterhin sowie immer arbejde stadig heller dette deres skulle""".split())


def _flat(value):
    return " ".join(fold(value).split())


def _dates(value):
    return set(date_check.dates(str(value or "")))


def _quantity(value):
    qty = _number(value)
    if qty is None and isinstance(value, str):
        measure = _MEASURE.match(fold(value).strip())
        if measure:
            qty = _number(measure[1])
    return qty


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(str(value).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _index(table, pattern):
    labels = table.get("columns") or []
    keys = table.get("keys") or labels
    return next((i for i, label in enumerate(labels)
                 if pattern.search(_flat(label).replace("_", " ")) or
                 (i < len(keys) and pattern.search(_flat(keys[i]).replace("_", " ")))), None)


def _cell(row, index):
    return row[index] if index is not None and index < len(row) else None


def _basename(path):
    return fold(path).replace("\\", "/").rsplit("/", 1)[-1]


def _log_entries(request, sources):
    if not _LOG.search(fold(request)):
        return []
    names = {path for path, _ in sources if _basename(path) in fold(request)}
    out = []
    for path, text in sources:
        if names and path not in names:
            continue
        # The request names a log, not an arbitrary numbered attachment.
        text = fold(text)
        if not _LOG.search(fold(path).replace("_", " ")) and not _LOG.search(text[:300]):
            continue
        matches = list(_ENTRY.finditer(text))
        for i, match in enumerate(matches):
            body = _flat(text[match.end():matches[i + 1].start() if i + 1 < len(matches) else None])
            out.append((path, int(match[1] or match[2]), _dates(match[3]), body,
                        {(_number(q), unit) for q, unit in _MEASURE.findall(body)}))
    return out


def _bound_entry(row, quantity, entries):
    day = {day for cell in row for day in _dates(cell)}
    quotes = {_flat(cell) for cell in row if isinstance(cell, str) and len(cell) >= 28}
    cited = {_basename(cell) for cell in row if isinstance(cell, str)}
    documents = {path for path, *_ in entries if _basename(path) in cited}
    candidates = [entry for entry in entries if (not documents or entry[0] in documents)
                  and (not day or day & entry[2])]
    quoted = [entry for entry in candidates if any(quote in entry[3] for quote in quotes)]
    if quoted:
        candidates = quoted
    elif day:
        if quantity is not None:
            candidates = [entry for entry in candidates if any(q == quantity for q, _ in entry[4])]
    else:
        return None
    return candidates[0] if len(candidates) == 1 else None


def _reference(value):
    number = _number(value)
    if number is not None or not isinstance(value, str):
        return number
    labelled = _ENTRY.fullmatch(_flat(value))
    if labelled and not labelled[3].strip(" .:"):
        return _number(labelled[1] or labelled[2])
    marked = re.fullmatch(r"(?:(?:#|nr\.?|no\.?)\s*)?(\d+)\.?", fold(value).strip())
    return _number(marked[1]) if marked else None


def _table_findings(table, entries, extraction):
    title = table.get("name") or ""
    ref = _index(table, _LOG_REF)
    if ref is None:
        ref = _index(table, _REF)
    quantity, unit, price, description = (
        _index(table, p) for p in (_QUANTITY, _UNIT, _PRICE, _DESCRIPTION))
    names = {item.get("name") for item in extraction} if description is not None else set()
    if not entries and not names:
        return
    bad_ref = bad_unit = bad_description = 0
    for row in table.get("rows") or []:
        info = _cell(row, description)
        if isinstance(info, str) and info in names and _KEY.fullmatch(info):
            bad_description += 1
        qty, amount = _quantity(_cell(row, quantity)), _number(_cell(row, price))
        if not entries or _not_detail(row, qty, amount, description):
            continue
        entry = _bound_entry(row, qty, entries)
        number = _reference(_cell(row, ref))
        if entry is None or number != entry[1]:
            bad_ref += 1
        value = _cell(row, unit)
        if entry and entry[4] and isinstance(value, str) and _CURRENCY.fullmatch(value.strip()):
            bad_unit += 1
    for reason, count in (("record_reference", bad_ref), ("measure_unit", bad_unit),
                          ("description", bad_description)):
        if count:
            yield reason, title, count


def _not_detail(row, quantity, amount, description):
    # Only priced detail rows require a log reference; totals and excluded items do not.
    return (amount is None or not (_cell(row, description) or quantity is not None)
            or any(_flat(cell) in {"total", "grand total", "osszesen", "gesamt", "summe", "i alt"}
                   for cell in row))


def _foreign(text, lang):
    detected = llm.detect_lang(text)
    if not detected or detected == lang:
        return False
    if answer_guard.mixed_words(text, lang):
        return True
    # Hungarian inflections and short headers may have few function words. Distinct,
    # characteristic words are stronger evidence than a single accented name.
    letters = {"Hungarian": "áéíóőúű", "German": "äß", "Danish": "æøå"}.get(detected)
    return bool(letters and len({word for word in re.findall(r"[^\W\d_]+", text.lower())
                                if any(char in word for char in letters)}) >= 3)


def _language_findings(result, tables, sources):
    lang = result.get("lang")
    if lang not in answer_guard.LATIN_LANGS:
        return
    plan = result.get("plan") or {}
    summary = answer_guard.prose(plan.get("summary"))
    if _foreign(summary, lang):
        yield "answer_language", "", 1
    source_text = None
    for table in tables:
        title = table.get("name") or ""
        headers = table.get("columns") or []
        headings = " ".join([title, *headers])
        if _foreign(headings, lang):
            yield "answer_language", title, 1
            continue
        # Assess authored prose in descriptive columns, not names, locations, identifiers
        # or quotations kept in the source language.
        column = _index(table, _DESCRIPTION)
        if column is None or _QUOTE.search(_flat(headers[column])):
            continue
        foreign = set()
        for row in table.get("rows") or []:
            text = _cell(row, column)
            if not isinstance(text, str) or not _foreign(answer_guard.prose(text), lang):
                continue
            if source_text is None:
                source_text = tuple(_flat(text) for _, text in sources)
            if not any(_flat(text) in source for source in source_text):
                foreign.add(text)
        if foreign:
            yield "answer_language", title, len(foreign)


def _terms(text):
    return {word[:6] for word in re.findall(r"\b[a-z]{4,}\b", fold(text))
            if word not in _COMMON}


def _acronyms(text):
    return {fold(word) for word in re.findall(r"\b[A-Z]{2,}\b", text)}


def _note_text(text):
    """Normalize the reading layer's Markdown headings and two-cell metadata rows."""
    lines = []
    for line in text.splitlines():
        line = re.sub(r"^\s*#{1,6}\s+", "", line)
        line = re.sub(r"^\s*\*\*(.+?)\*\*", r"\1", line)
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [cell.strip().strip("*_ ") for cell in stripped[1:-1].split("|")]
            if len(cells) == 2 and all(cells) and not re.fullmatch(r"[:-]+", cells[0]):
                line = ": ".join(cells)
        lines.append(line)
    return "\n".join(lines)


def _observation_sections(text):
    block = None
    for line in text.splitlines():
        label = fold(line)
        if (heading := _OBSERVATION.match(label)):
            if block is not None:
                yield " ".join(block)
            block = [line[heading.end():]]
        elif _NOTE_END.match(label):
            if block is not None:
                yield " ".join(block)
            block = None
        elif block is not None:
            block.append(line)
    if block is not None:
        yield " ".join(block)


def _note_metadata(store, paths):
    fields = defaultdict(lambda: (set(), set()))
    if store is None:
        return fields
    for entry in store.catalog():
        path = (entry.get("source") or {}).get("path")
        if entry["kind"] != "source" or path not in paths or len(entry["columns"]) != 2:
            continue
        for _, label, value in store.table(entry["name"])["rows"]:
            if value is None:
                continue
            people, dates = fields[path]
            if _PERSON.match(f"{fold(label)}: {fold(value)}"):
                people.add(_flat(value))
            elif fold(label) in {"date", "datum", "dato"}:
                dates.update(_dates(value))
    return fields


def _observation_gaps(request, lang, tables, sources, extraction, store):
    asked = fold(request)
    if not (_EVALUATION.search(asked) and _NOTES.search(asked)):
        return 0
    # The validated extraction can supply a subject if the reader's text replaced a
    # metadata table with a placeholder; its recommendation has to occur in this note.
    by_document = defaultdict(list)
    for item in extraction:
        if item.get("subject") and _RECOMMENDATION.search(fold(item.get("quote"))):
            by_document[item.get("document")].append(item)
    notes = {}
    source_notes = [(path, _note_text(text)) for path, text in sources]
    metadata = _note_metadata(store, {path for path, text in source_notes if _OBSERVATION.search(fold(text))})
    for path, original in source_notes:
        body = fold(original)
        sections = list(_observation_sections(original))
        # A note's signature/header date, not a due date embedded in the recommendation.
        days = {day for line in original.splitlines()
                if re.fullmatch(r"(?:[^:,.0-9]{1,60}[,:]\s*)?[0-9].{6,30}", line.strip())
                for day in _dates(line)}
        people, dates = metadata[path]
        if len(dates) == 1:
            days = dates
        detected = llm.detect_lang(original)
        if not sections or not days or (detected and detected != lang):
            continue
        person = _PERSON.search(body)
        found = ({_flat(person[1])} if person else people) or {
            _flat(item["subject"]) for item in by_document[path]
            if _flat(item["quote"]) in _flat(original)}
        if len(found) != 1:
            continue
        person = found.pop()
        day = max(days)
        if person in notes and notes[person][0] > day:
            continue
        aspects = []
        for section in sections:
            for clause in _ASPECT_BREAK.split(section):
                terms = _terms(clause)
                # Short acronyms (tool names) are concrete even when alone in a clause.
                acronyms = _acronyms(clause)
                if acronyms or len(terms) >= 2:
                    aspects.append(acronyms or terms)
        if person in notes and notes[person][0] == day:
            notes[person][1].extend(aspects)
        else:
            notes[person] = day, aspects
    output = defaultdict(set)
    for table in tables:
        for row in table.get("rows") or []:
            for person in notes.keys() & {_flat(cell) for cell in row if isinstance(cell, str)}:
                for cell in row:
                    if isinstance(cell, str) and _flat(cell) != person:
                        output[person].update(_terms(cell))
                        output[person].update(_acronyms(cell))
    return sum(any(not (aspect & output[person]) for aspect in aspects)
               for person, (_, aspects) in notes.items())


def prompt_lines(request, sources):
    lines = []
    if _log_entries(request, sources):
        lines.append("For each priced detail row taken from a numbered log, put the log's own entry "
                     "number in a separate log-entry column; a contract item ID or extraction row "
                     "number is not that reference. Use the measured quantity unit, not the price "
                     "currency, and use readable descriptions, not extraction keys.")
    if _EVALUATION.search(fold(request)) and _NOTES.search(fold(request)):
        lines.append("For each subject, summarize the concrete strengths and issues in the latest "
                     "applicable note separately from its recommendation. Keep named tools, "
                     "skills and specific concerns; a generic assessment or verdict is not enough.")
    return lines


def apply(result, sources, store=None):
    """Record independent failures without replacing an earlier stop or altering evidence."""
    if result.get("status") not in ("done", "partial"):
        return []
    tables = [table for table in result.get("tables") or [] if not table.get("working")]
    request = "\n".join(filter(None, (result.get("refines_request"), result.get("request"))))
    items = (result.get("extraction") or {}).get("items") or []
    entries = _log_entries(request, sources)
    findings = [(reason, table, count) for output in tables
                for reason, table, count in _table_findings(output, entries, items)]
    findings.extend(_language_findings(result, tables, sources))
    gaps = _observation_gaps(request, result.get("lang"), tables, sources, items, store)
    if gaps:
        findings.append(("observation_coverage", "", gaps))
    controls = [{"name": "delivered_" + reason, "rule": rule, "uses": [], "engine": True,
                 "wording": {"key": key, "table": table, "n": count}, "sql": None,
                 "rows": count, "sample": None, "status": "failed", "error": None,
                 "unchecked": None}
                for reason, table, count in findings
                for key, rule in [_MESSAGES[reason]]]
    if controls:
        result.setdefault("controls", []).extend(controls)
        result["status"] = "partial"
        if not result.get("error"):
            result["error"] = {"code": "incomplete", "message": "; ".join(
                dict.fromkeys(control["rule"] for control in controls))}
    return controls


_MESSAGES = {
    "record_reference": ("control_record_reference", "The source entry identifiers could not be verified."),
    "measure_unit": ("control_measure_unit", "A quantity unit is a currency despite the source unit."),
    "description": ("control_description_key", "Internal keys appear instead of descriptions."),
    "answer_language": ("control_answer_language", "Some delivered text is not in the requested language."),
    "observation_coverage": ("control_observation_coverage", "The summary may omit observations from the latest notes."),
}
