"""Deterministic checks and repair of return-reason summaries.

The Office agent may group free-text return reasons with model-written SQL.  This module
recognises the common return-reason vocabulary, computes the category counts from the
source rows, and replaces an inconsistent category summary.  Product and file names are
not special-cased.
"""
import re
from collections import Counter

import count_claims

from tablestore import TableError, fold


_CATEGORY_ORDER = ("size_small", "defect", "colour", "changed_mind", "late", "size_large",
                   "other")
_OTHER_LABELS = {"en": "Other", "hu": "Egyéb", "da": "Andet", "de": "Andere"}
_LABELS = {
    "en": {"size_small": "Too small / tight", "defect": "Manufacturing defect",
           "colour": "Colour differs", "changed_mind": "Changed mind",
           "late": "Arrived late", "size_large": "Too large / loose"},
    "hu": {"size_small": "Kicsi / szűk méret", "defect": "Gyártási hiba",
           "colour": "Szín eltér", "changed_mind": "Meggondolta magát",
           "late": "Későn érkezett", "size_large": "Túl nagy / bő"},
    "da": {"size_small": "For lille / stram", "defect": "Fabrikationsfejl",
           "colour": "Farven afviger", "changed_mind": "Fortrudt køb",
           "late": "Ankom for sent", "size_large": "For stor / løs"},
    "de": {"size_small": "Zu klein / eng", "defect": "Herstellungsfehler",
           "colour": "Farbe weicht ab", "changed_mind": "Kauf rückgängig gemacht",
           "late": "Zu spät angekommen", "size_large": "Zu groß / weit"},
}
_REASON_LABEL = re.compile(
    r"reason|cause|complaint|kategori|category|okok|visszakuldes|retur|grund|arsag|begrund")
_CATEGORY_LABEL = re.compile(
    r"category|kategoria|reason.*(?:category|type|group)|(?:ok|cause|complaint).*group|"
    r"okcsoport|grund.*(?:category|typ|gruppe)|arsag.*gruppe|begrund.*gruppe")
_COUNT_LABEL = re.compile(
    r"count|number|qty|quantity|darab|\bdb\b|menny|antal|menge|tally|returns?|visszakuld|"
    r"complaint")
_AMOUNT_LABEL = re.compile(r"amount|sum|total|refund|osszeg|visszaterit|belob|betrag")
_SHARE_LABEL = re.compile(r"share|percent|%|arany|andel|anteil")
_RANK_LABEL = re.compile(r"rank|order|sorrend|rang")
_ENTITY_LABEL = re.compile(
    r"^(?:products?|termek|termék|termekek|customers?|vevok?|partners?|item|items|"
    r"tetel|tetels?|codes?|kod|orders?|rendeles|employees?|workers?|persons?)"
    r"(?:\s+(?:name|id|key|code|nev|azonosito))?$")
_OTHER = re.compile(r"^(?:egyeb|other|andre|sonstig|diverse|rest|resten)$")
_TOTAL_LABEL = re.compile(r"^(?:total|totals|overall|osszesen|sum|gesamt|i alt)$")


# Match complete folded words or decisive phrases, not substrings which also occur in
# ordinary prose ("Länge", "Gift", "søm" as a generic conjunction, etc.).
_RULES = {
    "defect": re.compile(
        r"\bkiszakad(?:t|tak)?\b|\bnem\s+m[űu]k(?:odik|odott)?\b|\beltort\b|"
        r"\belvalt\b|\bfelfeslet(?:t)?\b|\bhibas\b|\bserult\b|"
        r"\b(?:broken|defect(?:ive)?|damaged|torn)\b|\b(?:does\s+)?not\s+work(?:ing)?\b|"
        r"\bseam\b.*\b(?:open(?:ed)?|split|torn)\b|\bhole\b|\bmanufactur\w*\s+(?:defect|fault)\b|"
        r"\bdefekt\b|\bkaputt\b|\bbesch[aä]digt\b|\bfunktioniert\s+nicht\b|"
        r"\bnaht\b.*\b(?:offen|gerissen|aufgegangen)\b|"
        r"\bbeskadiget\b|\bvirker\s+ikke\b|\bs[oø]m\b.*\b(?:revet|g[aå]et\s+op|brudt)\b"),
    "colour": re.compile(
        r"\bszin\w*\b.*\b(?:elter|mas|nem\s+olyan|sotetebb|vilagosabb|vartam|eloben)\b|"
        r"\bnem\s+tetszik.*\bszin\w*\b|"
        r"\b(?:kep\w*|foto)\b.*\b(?:szin\w*|sotetebb|vilagosabb|mas)\b|"
        r"\b(?:colour|color)\b.*\b(?:different|differs?|mismatch|wrong)\b|"
        r"\b(?:photo|picture)\b.*\b(?:different|darker|lighter|colour|color)\b|"
        r"\b(?:farbe|farbton)\b.*\b(?:abweich|anders|dunkler|heller|stimmt\s+nicht)\b|"
        r"\b(?:foto|bild)\b.*\b(?:farbe|dunkler|heller|anders)\b|"
        r"\bfarve\b.*\b(?:afvig|anden|m[oø]rkere|lysere)\b|"
        r"\bbillede\b.*\b(?:farve|m[oø]rkere|lysere|anden)\b"),
    "size_small": re.compile(
        r"\bkisebb\b|\bkicsi\b|\brovid\b.*\bszoros\b|\bszoros\b|\bszuk\b|\bszorit\b|"
        r"\bnagyobbat\s+kellett\b|\bnem\s+megy\s+r[aá]m\b|"
        r"\btoo\s+small\b|\btight\b|\btoo\s+short\b|\bnarrow\b|\bdoes\s+not\s+fit\b|"
        r"\bone\s+size\s+(?:up|larger)\b|"
        r"\bzu\s+klein\b|\beng\b|\bpasst\s+nicht\b|\bzu\s+kurz\b|"
        r"\beine\s+gr[oö]sse\s+gr[oö]sser\b|"
        r"\bfor\s+lille\b|\bstram\b|\bsn[aæ]ver\b|\ben\s+st[oø]rrelse\s+st[oø]rre\b"),
    "size_large": re.compile(
        r"\bnagy\b.*\b(?:l[oó]ty[oö]g|b[oő])\b|\bt[uú]l\s+b[oő]\b|\bl[oó]ty[oö]g\b|"
        r"\btoo\s+large\b|\btoo\s+wide\b|\bloose\b|"
        r"\bzu\s+gro[sß]{1,2}\b|\bzu\s+weit\b|\blocker\b|"
        r"\bfor\s+stor\b|\bfor\s+vid\b|\bl[oø]s\b"),
    "changed_mind": re.compile(
        r"\bmeggondolt\w*\b|\belallok\b|\bmegsem\s+kell\b|\bnem\s+lett\s+r[aá]\s+sz[uü]kseg\b|"
        r"\bchanged\s+my\s+mind\b|\bchanged\s+mind\b|\bno\s+longer\s+(?:want|need)\b|"
        r"\b(?:gave|sent)\s+it\s+back\s+because\s+.{0,40}\b(?:changed|no\s+longer)\b|"
        r"\banders\s+[üu]berlegt\b|\br[üu]ckg[aä]ngig\s+gemacht\b|"
        r"\bfortrudt\b|\bike.*(?:brug|behov)\b"),
    "late": re.compile(
        r"\bk[eé]sve\s+erkezett\b|\bt[uú]ra.*m[aá]r\s+nem\s+volt\s+j[oó]\b|"
        r"\bk[eé]t\s+het\s+alatt\b.*\b(?:m[aá]shol|kesve)\b|"
        r"\b(?:arrived|delivery|shipment|package)\s+.{0,20}\blate\b|"
        r"\b(?:delayed\s+(?:delivery|shipment|arrival)|delivery\s+delay)\b|\btoo\s+late\b|"
        r"\b(?:lieferung|sendung|ankunft).{0,20}\bversp[aä]tet\b|\bzu\s+sp[aä]t\s+angekommen\b|"
        r"\b(?:forsinket|for\s+sent)\b"),
}

_LABEL_RULES = {
    "defect": re.compile(
        r"\bhib\w*\b|\bminoseg\w*\b|\bserul\w*\b|\bdefect\w*\b|\bquality\b|"
        r"\bfehl(?:er|haft|funktion)\w*\b|\bmangel\w*\b|\bfejl\w*\b"),
    "colour": re.compile(
        r"\bszin\w*\b|\bcolor\w*\b|\bcolour\w*\b|\bappearance\b|\bfoto\w*\b|"
        r"\bphoto\w*\b|\bfarbe\w*\b|\bfarve\w*\b"),
    "changed_mind": re.compile(
        r"\bmeggondol\w*\b|\bgondol\w*\b|\belall\w*\b|\belgadolas\w*\b|"
        r"\bchanged\s+mind\w*\b|\bchange\s+of\s+mind\w*\b|\bno\s+longer\b|"
        r"\bfortrud\w*\b|\banders\s+uberlegt\b"),
    "late": re.compile(
        r"\b(?:kesve|keses|keson|erkezett|kiszallit|szallit|atvetel)\w*\b|\blate\b|"
        r"\bdel(?:ay|ivery\s+timing)\w*\b|\bverspat\w*\b|\bforsink\w*\b|"
        r"\bkiszallit\w*\b|\bszallit\w*\b|\batvetel\w*\b"),
    "size_large": re.compile(
        r"\btul\s+nagy\w*\b|\btoo\s+(?:large|wide|big)\b|\bloose\b|\bzu\s+gross\w*\b|"
        r"\bfor\s+stor\b"),
    "size_small": re.compile(
        r"\bmeret\w*\b|\bkicsi\w*\b|\bsmall\b|\btight\b|\bfit\b|\bsize\w*\b|"
        r"\bsizing\w*\b|\bgrosse\w*\b|\bstorrelse\w*\b|\bstram\w*\b"),
    "other": re.compile(r"\begyeb\w*\b|\bother\b|\bsonstig\w*\b|\bandet\b|\bdiverse\w*\b"),
}


def existing_category(value):
    """The semantic category of a model label, allowing common label stems and compounds."""
    text = re.sub(r"[^a-z0-9]+", " ", fold(value) or "").strip()
    matches = [key for key in ("defect", "colour", "changed_mind", "late", "size_large",
                               "size_small", "other") if _LABEL_RULES[key].search(text)]
    # A combined label is still usable only when it names one dominant category.
    return matches[0] if matches else None


def category(reason):
    """A stable return-reason category, or None when the vocabulary is not decisive."""
    text = fold(reason) or ""
    # A decisive fit/defect/colour statement wins over incidental context such as a gift.
    for key in ("defect", "colour", "size_small", "changed_mind", "late", "size_large"):
        if _RULES[key].search(text):
            return key
    return None


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and float(value).is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\s*\d+\s*", value):
        return int(value)
    return None


def _labels(store, name):
    return [(item.get("name"), item.get("original") or item.get("label") or item.get("name"))
            for item in store.column_labels(name)]


def _detect_source(store, source):
    table = store.table(source)
    labels = _labels(store, source)
    choices = [table["columns"].index(column) for column, label in labels
               if _REASON_LABEL.search(fold(label))]
    reason = next((index for index in choices
                   if sum(1 for row in table["rows"] if category(
                       row[index] if index < len(row) else "")) >= 2), None)
    return (table, labels, reason) if reason is not None else (None, None, None)


def summaries(store, outputs, lang="English"):
    """Return inconsistent or missing return-reason summaries from their source data."""
    found, summary_tables, fallback = [], set(), None
    language = {"Hungarian": "hu", "Danish": "da", "German": "de"}.get(lang, "en")
    for output in outputs:
        name = output.get("table")
        if not name:
            continue
        try:
            result = store.table(name)
        except TableError:
            continue
        rows, result_columns = result["rows"], result["columns"]
        if not rows or len(rows) >= 40:
            continue
        result_labels = _labels(store, name)
        category_at = next((index for index, (column, label) in enumerate(result_labels)
                            if index < len(result_columns)
                            and _CATEGORY_LABEL.search(fold(label))), None)
        count_at = next((index for index, (column, label) in enumerate(result_labels)
                         if index < len(result_columns)
                         and _COUNT_LABEL.search(fold(label))
                         and all(_number(row[index]) is not None for row in rows)), None)
        if category_at is None or count_at is None:
            continue
        # A category is an axis of this table, not a descriptive value beside another
        # entity (product, customer, order).  Multi-key breakdowns must stay intact.
        entity_columns = []
        for index, (_, label) in enumerate(result_labels):
            if index in (category_at, count_at) or not _ENTITY_LABEL.search(fold(label)):
                continue
            values = {str(row[index]).strip() for row in rows
                      if index < len(row) and isinstance(row[index], str) and row[index].strip()}
            if values:
                entity_columns.append(index)
        if entity_columns:
            continue
        summary_tables.add(name)
        source_spec = None
        for source in store.origins(name):
            source_table, source_labels, reason_at = _detect_source(store, source)
            if source_table is None or len(rows) >= len(source_table["rows"]):
                continue
            classified = [category(row[reason_at]) for row in source_table["rows"]]
            source_spec = (source, source_table, source_labels, reason_at, classified)
            break
        if source_spec is None:
            continue
        source, source_table, source_labels, reason_at, classified = source_spec
        classified = [key or "other" for key in classified]
        tally = {key: 0 for key in _CATEGORY_ORDER}
        amounts = {key: 0 for key in _CATEGORY_ORDER}
        amount_at = next((source_table["columns"].index(column)
                          for column, label in source_labels
                          if _AMOUNT_LABEL.search(fold(label))), None)
        for row, key in zip(source_table["rows"], classified):
            if key:
                tally[key] += 1
                if amount_at is not None:
                    value = row[amount_at]
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        amounts[key] += value
        existing, unmapped = {}, []
        for row in rows:
            if _TOTAL_LABEL.fullmatch(fold(row[category_at]) or ""):
                continue
            key = existing_category(row[category_at])
            if key is None:
                unmapped.append(str(row[category_at]))
                continue
            existing[key] = (existing.get(key) or 0) + (_number(row[count_at]) or 0)
        expected = {key: value for key, value in tally.items() if value}
        if not unmapped and existing == expected:
            continue
        amount_result = next((index for index, (_, label) in enumerate(result_labels)
                              if index != count_at and
                              _AMOUNT_LABEL.search(fold(label))), None)
        share_result = next((index for index, (_, label) in enumerate(result_labels)
                             if index != count_at and _SHARE_LABEL.search(fold(label))), None)
        rank_result = next((index for index, (_, label) in enumerate(result_labels)
                            if _RANK_LABEL.search(fold(label))), None)
        found.append({
            "title": output.get("title") or output.get("name") or name,
            "table": name, "columns": result_columns, "category": category_at,
            "count": count_at, "amount": amount_result, "share": share_result,
            "rank": rank_result, "expected": expected, "amounts": amounts,
            "source": source, "language": language,
            "repairable": not unmapped,
            "unmapped": unmapped,
            "unclassified": tally.get("other", 0),
        })
    if found or summary_tables:
        return found
    for output in outputs:
        for source in store.origins(output.get("table") or ""):
            source_table, source_labels, reason_at = _detect_source(store, source)
            if source_table is None:
                continue
            classified = [category(row[reason_at]) or "other" for row in source_table["rows"]]
            if sum(key != "other" for key in classified) < 2:
                continue
            fallback = (source, source_table, source_labels, classified)
            break
        if fallback:
            break
    if fallback:
        source, source_table, source_labels, classified = fallback
        tally = {key: 0 for key in _CATEGORY_ORDER}
        amounts = {key: 0 for key in _CATEGORY_ORDER}
        amount_at = next((source_table["columns"].index(column)
                          for column, label in source_labels
                          if _AMOUNT_LABEL.search(fold(label))), None)
        for row, key in zip(source_table["rows"], classified):
            tally[key] += 1
            if amount_at is not None and isinstance(row[amount_at], (int, float)):
                amounts[key] += row[amount_at]
        found.append({
            "title": "Return category check", "table": None,
            "columns": ["category", "return_count", "refunded_amount_huf"],
            "category": 0, "count": 1, "amount": 2, "share": None, "rank": None,
            "expected": {key: value for key, value in tally.items() if value},
            "amounts": amounts, "source": source, "language": language,
            "repairable": False, "unmapped": [], "unclassified": tally.get("other", 0),
            "supplement_only": True,
        })
    return found


def stale_outputs(store, repaired):
    """Find uncorrected descendants of a grouping that the source proved wrong.

    A materialized category summary is not the only consumer of a model's labels:
    detail filters, rankings and scalar subqueries can share the same classification.
    A sibling that reads only unrelated columns (e.g. to sum refunds) is still valid.
    """
    settled = {item.get("supplemental") or item["table"] for item in repaired}
    sources = {item["source"]: item["expected"] for item in repaired}
    if not sources:
        return set()
    catalog = store.catalog()
    stale, wrong_columns = set(), set()
    for entry in catalog:
        name = entry["name"]
        if entry["kind"] != "result" or name in settled:
            continue
        reads = store.read_columns(name)
        if any(pair in wrong_columns or pair[0] in stale or pair[0] in settled
               for pair in reads):
            stale.add(name)
            continue
        origins = store.origins(name)
        if len(origins) != 1 or origins[0] not in sources:
            continue
        expected = sources[origins[0]]
        if entry["rows"] != sum(expected.values()):
            continue
        for index, column in enumerate(entry["columns"]):
            if not _CATEGORY_LABEL.search(fold(column["original"])):
                continue
            labels = [existing_category(row[index]) for row in store.table(name)["rows"]]
            if None not in labels and Counter(labels) != expected:
                wrong_columns.add((name, column["name"]))
    return stale | {name for name, _ in wrong_columns}


_COUNT_UNIT = re.compile(r"\s*(?:%|(?:ft|huf|eur|usd|forint\w*|percent|prozent|szazalek\w*)\b)")
_CLAUSE_BREAK = re.compile(r"[;!?\n]|\.(?=\s|$)")
_COORDINATOR = re.compile(r"\s+\b(?:and|or|es|vagy|valamint|und|oder|sowie|og|eller)\b\s+")
_DENOMINATOR = re.compile(r"\b(?:out\s+of|of|among|in|von|unter|af|blandt)\s+(?:the\s+)?(\d+)\b"
                          r"|\b(\d+)(?:[ -]?(?:bol|bel|kozul)|"
                          r"\s+(?:visszakuld\w*|visszaru\w*|eset\w*|tetel\w*)\s+kozul)\b")
_NON_AGGREGATE_COUNT = re.compile(
    r"\s+(?:(?:reason\s+)?categor\w*|(?:ok[-\s]*|grund|arsags)?kategor\w*|"
    r"of\s+(?:those|them|these)|"
    r"(?:eze|azo)kbol|kozuluk|davon|heraf)\b")
_PER_MEMBER = re.compile(r"\b(?:each|jeweils|hver|egyenkent|darabonkent)\b(?:\s+[^\W\d_]+){0,3}\s+$")
_SCOPE = re.compile(r"\b(?:overall|in\s+total|based\s+on|osszesen|alapjan|insgesamt|"
                    r"auf\s+grundlage|i\s+alt|pa\s+grundlag)\b")
_RESPECTIVELY = re.compile(r"\b(?:respectively|beziehungsweise|henholdsvis|sorrendben)\b")
_CASE_COUNT = re.compile(
    r"(?:case|return|refund|claim|issue|item|record|incident|problem)\w*|"
    r"(?:eset|visszakuld|visszaru|tetel|darab|db)\w*|"
    r"(?:fall|falle|rucksend|retour|reklamation|stuck)\w*|"
    r"(?:tilfaelde|retur|returnering|sag|stk)\w*")
_COUNT_PREDICATE = re.compile(
    r"(?:was|were|is|are|account\w*|represent\w*|caus\w*|and|or|miatt|volt|voltak|es|vagy|"
    r"wegen|war|waren|und|og|var)")


def _folded_positions(line):
    letters = [count_claims.fold(char) for char in line]
    return "".join(letters), [index for index, part in enumerate(letters) for _ in part]


def _category_labels(line, facts):
    folded, offsets = _folded_positions(line)
    labels = [(offsets[match.start()], offsets[match.end() - 1] + 1, key)
              for key, (label, _) in facts.items()
              for rule in (_LABEL_RULES[key], re.compile(
                  r"(?<!\w)" + re.escape(count_claims.fold(label)) + r"(?!\w)"))
              for match in rule.finditer(folded)]
    breaks = [(offsets[match.start()], offsets[match.end() - 1] + 1)
              for match in _COORDINATOR.finditer(folded)]
    return sorted(labels), breaks


def _category_numbers(line, lang):
    for match in count_claims._NAMED_CLAIM.finditer(line):
        said = match.group("n")
        value = count_claims._number(said, lang)
        if value is None or 1900 <= value <= 2100:
            continue
        start, end = match.span("n")
        before, after = line[:start], count_claims.fold(line[end:])
        folded_before = count_claims.fold(before)
        if (_PER_MEMBER.search(folded_before) or re.search(r"(?:#\s*|\bnumber\s+)$", folded_before)
                or re.search(r"\d(?:[., ]|\s*[-\u2013\u2014]\s*)$", before)
                or re.match(r"[.,]\d| +\d{3}\b|\s*[-\u2013\u2014]\s*\d", after)
                or _COUNT_UNIT.match(after) or _NON_AGGREGATE_COUNT.match(after)):
            continue
        yield start, end, said, value


def _category_pairs(line, facts, lang):
    folded = count_claims.fold(line)
    labels, breaks = _category_labels(line, facts)
    numbers = list(_category_numbers(line, lang))
    if not labels or not numbers:
        return
    denominators = {int(a or b) for a, b in _DENOMINATOR.findall(folded)}
    if denominators - {sum(value for _, value in facts.values())}:
        return  # a subgroup's count is not a claim about the aggregate
    if _RESPECTIVELY.search(folded):
        keys = list(dict.fromkeys(key for _, end, key in labels if end < numbers[0][0]))
        if len(keys) == len(numbers):
            yield from zip(numbers, keys)
        return
    # A coordinating conjunction starts a separate claim. A comma only does so if
    # both sides name a category; "size, affecting 11 returns" is one claim.
    for comma in re.finditer(r",\s+", line):
        if any(right <= comma.start() for _, right, _ in labels) and any(
                left >= comma.end() for left, _, _ in labels):
            breaks.append(comma.span())
    list_markers = {m.start(1) for m in re.finditer(r"(?:^|[:,])\s*\((\d+)\)\s+", line)}
    for number in numbers:
        start, end, _, value = number
        if value in denominators or (len(list_markers) > 1 and start in list_markers):
            continue
        near = []
        next_word = re.match(r"\s+([^\W\d_]+)", line[end:])
        next_key = count_claims.fold(next_word[1]) if next_word else ""
        counts_cases = _CASE_COUNT.fullmatch(next_key) or (
            denominators and next_key in count_claims._PARTITIVE)
        for left, right, key in labels:
            if right <= start:
                if next_word and not counts_cases:
                    continue  # e.g. the number of subgroups, not the size of this group
                first, last = right, start
            elif end <= left:
                first, last = end, left
                if not counts_cases:
                    if re.search(r"[,(:]", line[first:last]):
                        continue
                    following = re.match(r"\s+([^\W\d_]+)", line[right:])
                    if following:
                        word = count_claims.fold(following[1])
                        if not (_CASE_COUNT.fullmatch(word) or _COUNT_PREDICATE.fullmatch(word)):
                            continue
            else:
                continue
            gap = line[first:last]
            if (len(gap) <= 35 and not re.search(r"\d|%|[/;]", gap)
                    and not _SCOPE.search(count_claims.fold(gap))
                    and not any(first <= a and b <= last for a, b in breaks)):
                near.append((len(gap), key))
        if near:
            distance = min(gap for gap, _ in near)
            keys = {key for gap, key in near if gap == distance}
            if len(keys) == 1:
                yield number, keys.pop()


_FRACTIONS = {
    "en": (r"two[ -]thirds", r"(?:an?\s+|one[ -])?quarter", r"(?:an?\s+|one[ -])?half",
           r"(?:an?\s+|one[ -])?third", r"(?:(?:a|the)\s+)?majority"),
    "hu": (r"ket[ -]?harmad\w*", r"(?:egy[ -]?)?negyed\w*", r"fel(?:e|et)?",
           r"(?:egy[ -]?)?harmad\w*", r"tobbseg\w*"),
    "de": (r"(?:zwei[ -]?)drittel", r"(?:(?:ein|das)\s+)?viertel",
           r"(?:(?:die|eine)\s+)?halfte", r"(?:(?:ein|das)\s+)?drittel",
           r"(?:(?:die|eine)\s+)?mehrheit"),
    "da": (r"(?:to[ -]?)tredjedele?", r"(?:(?:en|et)\s+)?fjerdedel(?:en)?",
           r"(?:(?:en|et)\s+)?halvdel(?:en)?", r"(?:(?:en|et)\s+)?tredjedel(?:en)?",
           r"(?:(?:et|en)\s+)?flertal(?:let)?"),
}
_SHARE_VALUES = (2 / 3, 1 / 4, 1 / 2, 1 / 3, None)
_COMBINED = re.compile(r"\b(?:combined|together|egyutt\w*|osszesen|zusammen|tilsammen|samlet)\b")
_CATEGORY_UNITS = {"en": ("case", "cases"), "hu": ("eset", "eset"),
                   "de": ("Fall", "F\u00e4lle"), "da": ("tilf\u00e6lde", "tilf\u00e6lde")}


def _share_unit(count, lang):
    return _CATEGORY_UNITS[lang][count != 1]


_SHARE_UNIT = re.compile(r"(?:case|return|claim|issue|item|record|incident|problem|eset|visszakuld|"
                         r"visszaru|tetel|darab|db|fall|falle|rucksend|retour|reklamation|stuck|"
                         r"tilfaelde|retur|returnering|sag|stk)\w*")
_GROUP_JOIN = re.compile(
    r"(?:\s*/\s*[^\W\d_]+)?(?:\s*\(?\d+\s+" + _SHARE_UNIT.pattern + r"\)?)?"
    r"[\s()?-]*(?:[,+/]|\b(?:and|or|es|vagy|valamint|und|oder|sowie|og|eller)\b|&)"
    r"[\s,/()?-]*(?:(?:and|or|es|vagy|und|og)\s+)?"
    r"(?:(?:the|a|az|die|der|das|den|det)\s+)?")
_SHARE_TAIL = re.compile(r"^(?:\s+(?:of|the|all|a|az|der|aller|af|de|alle|osszes)\b)*"
                         r"\s+([^\W\d_]+)")
_SHARE_SCOPE = re.compile(r"\b(?:first|second|third|fourth|last|erste\w*|zweite\w*|dritte\w*|"
                          r"els[oa]|masodik|harmadik|negyedik|forste|anden|sidste)\s*$")
_MORE_SHARE = re.compile(r"\b(?:more\s+than|over|tobb\s+mint|mehr\s+als|mere\s+end)\s*$")
_LESS_SHARE = re.compile(r"\b(?:less\s+than|under|kevesebb\s+mint|weniger\s+als|mindre\s+end)\s*$")
_HU_MORE_SHARE = re.compile(r"^\s+(?:felett|folott)\b")
_HU_LESS_SHARE = re.compile(r"^\s+alatt\b")
_APPROX_SHARE = re.compile(r"\b(?:about|roughly|approximately|around|mintegy|korulbelul|nagyjabol|"
                           r"etwa|ungefahr|rund|omkring|cirka|ca\.?)\s*$")
_SHARE_WITH_COUNT = re.compile(
    r"(?<!\d)(?P<percent>\d{1,3}(?:[.,]\d+)?%)(?P<suffix>-\w+)?\s+"
    r"\((?P<count>\d+)\s+(?P<unit>[^\W\d_]+)\)")


def share_percent(count, total, lang):
    shown = "%.1f%%" % (100 * count / total)
    return shown if lang == "en" else shown.replace(".", ",")


def _share_groups(line, facts):
    labels, _ = _category_labels(line, facts)
    if "/" in line:
        folded, offsets = _folded_positions(line)
        aliases = {}
        for key, (label, _) in facts.items():
            if "/" in label:
                for word in re.findall(r"\b[^\W\d_]{2,}\b", count_claims.fold(label)):
                    aliases.setdefault(word, set()).add(key)
        for match in re.finditer(r"\b[^\W\d_]{2,}\b", folded):
            keys = aliases.get(match[0], set())
            if len(keys) == 1 and (folded[:match.start()].rstrip().endswith("/")
                                   or folded[match.end():].lstrip().startswith("/")):
                labels.append((offsets[match.start()], offsets[match.end() - 1] + 1, next(iter(keys))))
    groups = []
    for start, end, key in sorted(set(labels), key=lambda item: (item[0], -item[1])):
        if groups and start < groups[-1][1]:
            continue  # prefer a full label or a longer semantic match over a contained word
        gap = count_claims.fold(line[groups[-1][1]:start]) if groups else ""
        if groups and (_GROUP_JOIN.fullmatch(gap) or not gap.strip() and key in groups[-1][2]):
            left, _, keys = groups[-1]
            groups[-1] = left, end, keys | {key}
        else:
            groups.append((start, end, {key}))
    return groups


_SHARE_DEFINITION = re.compile(
    r"^\s*([\w -]{3,60}?)\s*(?:\(([^()]*)\)|[\u2013\u2014]([^\u2013\u2014]*)[\u2013\u2014])")


def coordinated_aliases(text, facts):
    """Resolve a short label that the slide notes explicitly define as several categories."""
    aliases = {}
    for _, line in _clauses(text):
        definition = _SHARE_DEFINITION.match(line)
        if not definition:
            continue
        name = count_claims.fold(definition[1].strip())
        members = definition[2] or definition[3]
        groups = _share_groups(members, facts) if members else []
        if len(groups) == 1 and len(groups[0][2]) > 1:
            aliases.setdefault(name, set()).add(frozenset(groups[0][2]))
    return {name: next(iter(keys)) for name, keys in aliases.items() if len(keys) == 1}


def _expand_aliases(line, groups, aliases):
    folded, offsets = _folded_positions(line)
    for name, keys in aliases.items():
        for match in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", folded):
            left, right = offsets[match.start()], offsets[match.end() - 1] + 1
            groups = [group for group in groups if group[1] <= left or right <= group[0]]
            groups.append((left, right, keys))
    return groups


def _share_keys(line, groups, start, stop):
    near = []
    for left, right, keys in groups:
        gap = line[right:start] if right <= start else line[stop:left] if stop <= left else None
        if gap is not None and len(gap) <= 72 and not _COORDINATOR.search(count_claims.fold(gap)):
            near.append((len(gap), frozenset(keys)))
    if near:
        distance = min(n for n, _ in near)
        closest = {keys for n, keys in near if n == distance}
        if len(closest) == 1:
            return closest.pop()
    return ()


def _share_claims(line, facts, lang, total, aliases=None):
    if not total or lang not in _FRACTIONS:
        return
    folded, offsets = _folded_positions(line)
    if any(int(a or b) != total for a, b in _DENOMINATOR.findall(folded)):
        return
    groups = _share_groups(line, facts)
    if aliases:
        groups = _expand_aliases(line, groups, aliases)
    pattern = r"\b(?:" + "|".join("(?P<f%d>%s)" % pair for pair in enumerate(_FRACTIONS[lang])) + r")\b"
    for match in re.finditer(pattern, folded):
        before = folded[:match.start()]
        if _SHARE_SCOPE.search(before):
            continue
        more, less = _MORE_SHARE.search(before), _LESS_SHARE.search(before)
        qualifier = more or less or _APPROX_SHARE.search(before)
        after = folded[match.end():]
        suffix = None
        if lang == "hu" and not (more or less):
            more, less = _HU_MORE_SHARE.match(after), _HU_LESS_SHARE.match(after)
            suffix = more or less
        span_end = match.end() + (suffix.end() if suffix else 0)
        tail = _SHARE_TAIL.match(after) if not suffix else None
        previous = re.search(r"\b([^\W\d_]+)\s+$", before[:qualifier.start()] if qualifier else before)
        if tail and not _SHARE_UNIT.fullmatch(tail[1]) and not (
                previous and _SHARE_UNIT.fullmatch(previous[1])):
            continue  # a share of money, time or something else is not a share of cases
        start = offsets[qualifier.start() if qualifier else match.start()]
        stop = offsets[span_end - 1] + 1
        keys = _share_keys(line, groups, start, stop)
        if not keys:
            continue
        count = sum(facts[key][1] for key in keys)
        share = count / total
        stated = _SHARE_VALUES[int(match.lastgroup[1:])]
        if stated is None:
            difference = .5 - share
        elif more:
            difference = stated - share
        elif less:
            difference = share - stated
        else:
            difference = abs(share - stated)
        if difference <= .05 + 1e-12:
            continue
        percent = share_percent(count, total, lang)
        if lang == "hu":
            percent += "-\u00e1t" if match[0].endswith(("at", "et")) else "-a"
        noun = " + ".join(label for key, (label, _) in facts.items() if key in keys)
        yield {"start": start, "stop": stop, "said": line[start:stop], "noun": noun,
               "fix": "%s (%d %s)" % (percent, count, _share_unit(count, lang)),
               "verified_share": (share, count), "facts": []}

    for match, keys, count, percent, correct in _paired_shares(line, groups, facts, lang, total):
        if correct:
            continue
        noun = " + ".join(label for key, (label, _) in facts.items() if key in keys)
        yield {"start": match.start(), "stop": match.end(), "said": match[0], "noun": noun,
               "fix": "%s%s (%d %s)" % (percent, match["suffix"] or "", count, _share_unit(count, lang)),
               "verified_share": (count / total, count), "facts": []}


def _paired_shares(line, groups, facts, lang, total):
    for match in _SHARE_WITH_COUNT.finditer(line):
        keys = _share_keys(line, groups, *match.span())
        if not keys or not _SHARE_UNIT.fullmatch(count_claims.fold(match["unit"])):
            continue
        count = sum(facts[key][1] for key in keys)
        percent = share_percent(count, total, lang)
        same_share = match["percent"].replace(",", ".") == percent.replace(",", ".")
        yield match, keys, count, percent, count == int(match["count"]) and same_share


def _clauses(text):
    offset = 0
    for mark in _CLAUSE_BREAK.finditer(text):
        yield offset, text[offset:mark.start()]
        offset = mark.end()
    yield offset, text[offset:]


def verified_share_spans(text, facts, lang, total):
    """The exact share/count pairs the ordinary per-row check must not reinterpret."""
    if not total or not facts or lang not in _CATEGORY_UNITS or "%" not in text:
        return []
    verified = []
    for offset, line in _clauses(text):
        if any(int(a or b) != total for a, b in _DENOMINATOR.findall(count_claims.fold(line))):
            continue
        verified.extend((offset + match.start(), offset + match.end())
                        for match, _, _, _, correct in _paired_shares(
                            line, _share_groups(line, facts), facts, lang, total) if correct)
    return verified


def prose_claims(text, facts, lang, total=None, aliases=None):
    """Check aggregate category claims against the settled numeric cells, not
    against the number of rows in a detail table or the presence of a bare number.
    """
    if not facts:
        return []
    found = []
    for offset, line in _clauses(text):
        end = offset + len(line)
        shares = list(_share_claims(line, facts, lang, total, aliases))
        shares_spans = [(item["start"], item["stop"]) for item in shares]
        shares_spans.extend(verified_share_spans(line, facts, lang, total))
        groups = _share_groups(line, facts) if total else ()
        for (start, stop, said, value), key in _category_pairs(line, facts, lang):
            if any(start < right and stop > left for left, right in shares_spans):
                continue
            keys = next((keys for _, end_at, keys in reversed(groups)
                         if key in keys and len(keys) > 1 and 0 <= start - end_at <= 35
                         and _COMBINED.search(count_claims.fold(line[end_at:start]))), {key})
            label = " + ".join(label for k, (label, _) in facts.items() if k in keys)
            expected = sum(facts[k][1] for k in keys)
            if value != expected:
                found.append({"start": offset + start, "stop": offset + stop, "end": end,
                              "said": said, "noun": label, "facts": [],
                              "value": ("", "", label, expected), "fix": expected})
        found.extend(dict(item, start=offset + item["start"], stop=offset + item["stop"], end=end)
                     for item in shares)
    return found


def settled_counts(item):
    labels = dict(_LABELS[item["language"]], other=_OTHER_LABELS[item["language"]])
    return {key: (labels[key], count) for key, count in item["expected"].items()}


def corrected_rows(item):
    """Localized deterministic rows of a source-based return-category summary."""
    language = item["language"]
    labels = dict(_LABELS.get(language, _LABELS["en"]))
    labels["other"] = _OTHER_LABELS.get(language, "Other")
    ordered = sorted(item["expected"], key=lambda key: (-item["expected"][key],
                                                      _CATEGORY_ORDER.index(key)))
    total = sum(item["expected"].values())
    rows = []
    for key in ordered:
        row = [None] * len(item["columns"])
        row[item["category"]] = labels[key]
        row[item["count"]] = item["expected"][key]
        if item["amount"] is not None:
            row[item["amount"]] = item["amounts"].get(key)
        if item["share"] is not None:
            row[item["share"]] = item["expected"][key] / total if total else 0
        if item["rank"] is not None:
            row[item["rank"]] = 1 + sum(1 for other in ordered
                                       if item["expected"][other] > item["expected"][key])
        rows.append(row)
    return rows


def supplemental(store, item, name):
    """Add a deterministic category table when the model uses an unknown grouping."""
    language = item["language"]
    headers = {
        "en": ("Return category", "Number of returns", "Refunded amount (HUF)"),
        "hu": ("Visszaküldési kategória", "Darabszám", "Visszatérített összeg (Ft)"),
        "da": ("Returkategori", "Antal returneringer", "Refunderet beløb (HUF)"),
        "de": ("Rücksendegrund", "Anzahl Rücksendungen", "Erstatteter Betrag (HUF)"),
    }[language]
    data = item["expected"]
    labels = dict(_LABELS.get(language, _LABELS["en"]))
    labels["other"] = _OTHER_LABELS.get(language, "Other")
    values = sorted(data, key=lambda key: (-data[key], _CATEGORY_ORDER.index(key)))

    def literal(value):
        if value is None:
            return "NULL"
        if isinstance(value, (int, float)):
            return str(value)
        return "'%s'" % str(value).replace("'", "''")

    def identifier(value):
        return '"%s"' % str(value).replace('"', '""')

    selects = ["SELECT %s AS %s, %s AS %s, %s AS %s FROM %s WHERE 0" % (
        literal(labels[values[0]]), identifier(headers[0]), data[values[0]], identifier(headers[1]),
        item["amounts"].get(values[0], 0), identifier(headers[2]), item["source"])]
    selects += ["SELECT %s, %s, %s" % (
        literal(labels[key]), data[key], item["amounts"].get(key, 0)) for key in values]
    return store.query(" UNION ALL ".join(selects), name=name)


def mend(store, found):
    """Replace wrong category summaries. Returns descriptions of changed tables."""
    changed = []
    for item in found:
        if not item.get("repairable", False):
            continue
        rows = corrected_rows(item)
        try:
            table = store.table(item["table"])
            store.delete_rows(item["table"], range(len(table["rows"])))
            store.append_rows(item["table"], rows)
        except TableError:
            continue
        changed.append(item)
    return changed
