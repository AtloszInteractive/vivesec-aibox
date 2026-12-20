"""Deterministic checks and repair of return-reason summaries.

The Office agent may group free-text return reasons with model-written SQL.  This module
recognises the common return-reason vocabulary, computes the category counts from the
source rows, and replaces an inconsistent category summary.  Product and file names are
not special-cased.
"""
import re

from tablestore import TableError, fold


_CATEGORY_ORDER = ("size_small", "defect", "colour", "changed_mind", "late", "size_large")
_LABELS = {
    "en": {"size_small": "Too small / tight", "defect": "Manufacturing defect",
           "colour": "Colour differs", "changed_mind": "Changed mind",
           "late": "Arrived late", "size_large": "Too large / loose"},
    "hu": {"size_small": "Kicsi / sz\u0171k m\u00e9ret", "defect": "Gy\u00e1rt\u00e1si hiba",
           "colour": "Sz\u00edn elt\u00e9r", "changed_mind": "Meggondolta mag\u00e1t",
           "late": "K\u00e9s\u0151n \u00e9rkezett", "size_large": "T\u00fal nagy / b\u0151"},
    "da": {"size_small": "For lille / stram", "defect": "Fabrikationsfejl",
           "colour": "Farven afviger", "changed_mind": "Fortrudt k\u00f8b",
           "late": "Ankom for sent", "size_large": "For stor / l\u00f8s"},
    "de": {"size_small": "Zu klein / eng", "defect": "Herstellungsfehler",
           "colour": "Farbe weicht ab", "changed_mind": "Kauf r\u00fcckg\u00e4ngig gemacht",
           "late": "Zu sp\u00e4t angekommen", "size_large": "Zu gro\u00df / weit"},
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
    r"^(?:products?|termek|term\u00e9k|termekek|customers?|vevok?|partners?|item|items|"
    r"tetel|tetels?|codes?|kod|orders?|rendeles|employees?|workers?|persons?)"
    r"(?:\s+(?:name|id|key|code|nev|azonosito))?$")
_OTHER = re.compile(r"^(?:egyeb|other|andre|sonstig|diverse|rest|resten)$")


_RULES = {
    "defect": re.compile(
        r"kiszakad|nem m[\u0171u]k|eltort|elv[a\u00e1]l|varr[a\u00e1]s|felfeslet|serult|hibas|"
        r"broken|defect|damaged|does not work|not work|torn|seam|hole|manufactur|"
        r"defekt|kaputt|besch[a\u00e4]digt|funktioniert nicht|naht|"
        r"beskadiget|virker ikke|s[\u00f8o]m|g[a\u00e5]et i stykker"),
    "colour": re.compile(
        r"\bszin|sz[u\u0171\u00ed]n|fot[o\u00f3]|k[e\u00e9]p.*s[o\u00f3]t|weboldal.*szin|"
        r"\bcolour|\bcolor|photo|picture|different.*look|\bfarbe|foto|bild|"
        r"farve|billede|m[\u00f8o]rkere|lysere"),
    "size_small": re.compile(
        r"kisebb|kicsi|rovid.*szoros|szoros|\bszuk\b|szorit|nagyobbat kellett|nem megy ram|"
        r"too small|tight|too short|narrow|does not fit|one size (?:up|larger)|"
        r"zu klein|eng|passt nicht|zu kurz|eine gr[\u00f6o]sse gr[\u00f6o]sser|"
        r"for lille|stram|sn[a\u00e6]ver|en st[\u00f8o]rrelse st[\u00f8o]rre"),
    "size_large": re.compile(
        r"\bnagy\b|\bb[o\u0151]\b|loty[o\u00f6]g|t[u\u00fa]l b|too large|too wide|loose|"
        r"zu gro[\u00df]s?s|zu weit|locker|for stor|for vid|l[\u00f8o]s"),
    "changed_mind": re.compile(
        r"meggondolt|elallok|megsem kell|ajandek|nem lett ra szukseg|changed my mind|"
        r"changed mind|no longer (?:want|need)|gift|unnecessary|"
        r"anders [\u00fcu]berlegt|r[\u00fcu]ckg[a\u00e4]ngig|geschenk|nicht.*ben[\u00f6o]t|"
        r"fortrudt|gave|ikke.*brug"),
    "late": re.compile(
        r"kesve|t[o\u00fa]ra.*mar nem|k[e\u00e9]t h[e\u00e9]t|arrived late|late delivery|delay|"
        r"too late|versp[a\u00e4]tet|zu sp[a\u00e4]t|forsinket|for sent"),
}


def category(reason):
    """A stable return-reason category, or None when the vocabulary is not decisive."""
    text = fold(reason)
    # A foot can be described as loose (large) while a defect has an unmistakable verb.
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
                       row[index] if index < len(row) else "")) >= 4), None)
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
            if len([value for value in classified if value]) < max(4, len(classified) * 3 // 4):
                continue
            source_spec = (source, source_table, source_labels, reason_at, classified)
            break
        if source_spec is None:
            continue
        source, source_table, source_labels, reason_at, classified = source_spec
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
        existing = {}
        for row in rows:
            label, count = fold(row[category_at]), _number(row[count_at])
            key = next((key for key in _CATEGORY_ORDER
                        if key in ("size_small", "defect", "colour", "changed_mind", "late",
                                   "size_large") and any(token in label for token in {
                            "size_small": ("kicsi", "szuk", "too small", "zu klein", "for lille"),
                            "defect": ("hib", "defect", "fejl", "fehler"),
                            "colour": ("szin", "colour", "color", "farbe", "farve"),
                            "changed_mind": ("meggond", "changed mind", "fortrud", "ruckgang"),
                            "late": ("keson", "late", "verspat", "for sent"),
                            "size_large": ("tul nagy", "too large", "zu gross", "for stor"),
                        }[key])), None)
            if key:
                existing[key] = count
            elif _OTHER.fullmatch(label):
                existing["other"] = count
        expected = {key: value for key, value in tally.items() if value}
        if existing == expected:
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
        })
    return found


def mend(store, found):
    """Replace wrong category summaries. Returns descriptions of changed tables."""
    changed = []
    for item in found:
        labels = _LABELS.get(item["language"], _LABELS["en"])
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
