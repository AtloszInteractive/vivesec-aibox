"""Deterministic checks and repair of return-reason summaries.

The Office agent may group free-text return reasons with model-written SQL.  This module
recognises the common return-reason vocabulary, computes the category counts from the
source rows, and replaces an inconsistent category summary.  Product and file names are
not special-cased.
"""
import re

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
        r"\bszin\b.*\b(?:elter|mas|nem\s+olyan|sotetebb|vilagosabb)\b|"
        r"\b(?:kep|foto)\b.*\b(?:szin|sotetebb|vilagosabb|mas)\b|"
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

_CATEGORY_ALIASES = {
    "size_small": re.compile(
        r"^(?:too small / tight|kicsi / szuk meret|for lille / stram|zu klein / eng)$"),
    "defect": re.compile(
        r"^(?:manufacturing defect|gyartasi hiba|fabrikationsfejl|herstellungsfehler)$"),
    "colour": re.compile(
        r"^(?:colour differs|szin elter|farven afviger|farbe weicht ab)$"),
    "changed_mind": re.compile(
        r"^(?:changed mind|meggondolta magat|fortrudt kob|kauf ruckgangig gemacht)$"),
    "late": re.compile(
        r"^(?:arrived late|keson erkezett|ankom for sent|zu spat angekommen)$"),
    "size_large": re.compile(
        r"^(?:too large / loose|tul nagy / bo|for stor / los|zu gross / weit)$"),
    "other": _OTHER,
}


def category(reason):
    """A stable return-reason category, or None when the vocabulary is not decisive."""
    text = fold(reason)
    # A decisive fit/defect/colour statement wins over incidental context such as a gift.
    for key in ("defect", "colour", "size_small", "changed_mind", "late", "size_large"):
        if _RULES[key].search(text):
            return key
    return None


def existing_category(value):
    """The semantic category of an output label, only when the label is unambiguous."""
    text = fold(value)
    matches = [key for key, pattern in _CATEGORY_ALIASES.items() if pattern.fullmatch(text)]
    return matches[0] if len(matches) == 1 else None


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
    """Return inconsistent return-reason summaries that can be rebuilt from their sources."""
    found = []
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
        existing, unmapped, duplicates = {}, [], []
        for row in rows:
            key = existing_category(row[category_at])
            if key is None:
                unmapped.append(str(row[category_at]))
                continue
            count = _number(row[count_at])
            if key in existing:
                duplicates.append(key)
            existing[key] = count
        expected = {key: value for key, value in tally.items() if value}
        if not unmapped and not duplicates and existing == expected:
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
            "repairable": not unmapped and not duplicates,
            "unmapped": unmapped,
            "unclassified": tally.get("other", 0),
        })
    return found


def mend(store, found):
    """Replace wrong category summaries. Returns descriptions of changed tables."""
    changed = []
    for item in found:
        if not item.get("repairable", False):
            continue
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
        try:
            table = store.table(item["table"])
            store.delete_rows(item["table"], range(len(table["rows"])))
            store.append_rows(item["table"], rows)
        except TableError:
            continue
        changed.append(item)
    return changed
