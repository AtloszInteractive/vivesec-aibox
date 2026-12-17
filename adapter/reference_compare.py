"""Deterministic comparison of dated reference lists with item leaflets."""
import os
import re
import unicodedata

import value_compare

_PRICE = re.compile(r"(?:\d{1,3}(?:[ \u00a0\u202f.]\d{3})+|\d+)\s*(?:Ft|HUF)\b",
                   re.IGNORECASE)
_TITLE_MARKERS = ("betegtajekoztato", "patient information", "patient leaflet",
                  "patienteninformation", "patientinformation")
_HOURS_MARKER = re.compile(
    r"(?:rendelési idő|consulting hours|opening hours|sprechzeiten|åbningstid)\s*:\s*(.*)",
    re.IGNORECASE,
)


def fold(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text.casefold()).strip()


def wants(request):
    text = fold(request)
    has_document = any(word in text for word in
                       ("betegtajekoztato", "leaflet", "patient information",
                        "patienteninformation"))
    has_price = any(word in text for word in ("ar", "dij", "price", "fee", "preis", "pris"))
    has_hours = any(word in text for word in
                    ("rendelesi ido", "nyitvatartas", "hours", "sprechzeiten", "abningstid"))
    has_compare = any(word in text for word in
                      ("regi", "uj", "javit", "elavult", "outdated", "compare", "different"))
    return has_document and has_price and has_hours and has_compare


def _title(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    folded = [fold(line) for line in lines]
    for index, line in enumerate(folded[:-1]):
        if line in _TITLE_MARKERS:
            return lines[index + 1]
    return None


def _price_value(text):
    matches = list(_PRICE.finditer(str(text or "")))
    if not matches:
        return None
    token = matches[-1].group(0)
    digits = re.sub(r"\D", "", token)
    return int(digits)


def _hours(text):
    for line in str(text or "").splitlines():
        match = _HOURS_MARKER.search(line)
        if match and ":" in line:
            return match.group(1).strip().rstrip(".")
    return None


def _table_roles(references):
    prices, hours = {}, []
    for table in references or ():
        headers = [fold(header) for header in table.get("headers") or ()]
        price_columns = [index for index, header in enumerate(headers)
                         if re.search(r"\b(ar|dij|price|fee|preis|pris)\w*", header)]
        if len(headers) >= 2 and price_columns:
            price = price_columns[-1]
            key = next((index for index in range(len(headers)) if index != price), 0)
            for row in table.get("rows") or ():
                if key < len(row) and price < len(row):
                    item = str(row[key] or "").strip()
                    value = _price_value(str(row[price] or ""))
                    if item and value is not None:
                        prices[fold(item)] = (item, value)

        day = next((index for index, header in enumerate(headers)
                    if re.search(r"\b(nap|day|tag|uge dag|dag)\w*", header)), None)
        hour = next((index for index, header in enumerate(headers)
                     if re.search(r"rendelesi ido|hours|sprechzeiten|abningstid", header)), None)
        if day is not None and hour is not None:
            hours += [("%s: %s" % (row[day], row[hour])).strip()
                      for row in table.get("rows") or ()
                      if day < len(row) and hour < len(row) and row[day] is not None]
    return prices, hours


def build(sources, references):
    """[(document, service, old_price, new_price, old_hours, new_hours, issue)]."""
    prices, reference_hours = _table_roles(references)
    if not prices:
        return []
    new_hours = "; ".join(reference_hours)
    reference_schedule = value_compare._schedule(new_hours)
    records = []
    for path, text in sources or ():
        if not os.path.splitext(str(path))[1].casefold() == ".docx":
            continue
        title = _title(text)
        if not title or fold(title) not in prices:
            continue
        old_price = _price_value(text)
        new_price = prices[fold(title)][1]
        old_hours = _hours(text)
        issues = []
        if old_price is not None and old_price != new_price:
            issues.append("price")
        if old_hours and reference_schedule and value_compare._schedule(old_hours) != \
                reference_schedule:
            issues.append("hours")
        if issues:
            records.append((path, title, old_price, new_price, old_hours, new_hours,
                            "price_and_hours" if len(issues) == 2 else issues[0]))
    return records
