"""Source-backed corrections for a published price and opening-hours review."""
import re
from collections import defaultdict

from tablestore import norm_value
from value_compare import fold


_PRICE_LIST = re.compile(r"\b(?:arlista|dijjegyzek|price list|fee schedule|preisliste|prisliste)\b")
_HOURS = r"(?:rendel[eé]si id[őo]|nyitvatart[aá]s|opening hours|consultation (?:hours|times?)|sprechzeiten|öffnungszeiten|åbningstider)"
_ASK_HOURS = re.compile(r"\b(?:rendelesi id|nyitvatart|opening hours|consultation (?:hours|time)|sprechzeit|offnungszeit|abningstid)")
_CORRECT = re.compile(r"\b(?:regi|elavult|javitand|outdated|correct|obsolete|veraltet|foraeldet)\w*")
_PRICE_LABEL = r"(?:a (?:vizsg[aá]lat|szolg[aá]ltat[aá]s) d[ií]ja|d[ií]j|[aá]r|(?:service |consultation )?(?:price|fee)|preis|pris)"
_PRICE_LINE = re.compile(r"(?im)^[ \t#]*" + _PRICE_LABEL + r"\s*:\s*([^\n]+)")
_MONEY = re.compile(r"(?i)^(?:(?P<prefix>EUR|USD|GBP|HUF|DKK|[€$£]) *|)"
                    r"(?P<amount>\d+(?:[., \u00a0\u202f]\d+)*)"
                    r"(?: *(?P<suffix>Ft|HUF|EUR|USD|GBP|DKK|[€$£])(?!\w))?")
_CURRENCIES = {"ft": "huf", "€": "eur", "$": "usd", "£": "gbp"}
_SERVICE = {"szolgaltatas", "service", "item", "leistung", "ydelse"}
_PRICE = re.compile(r"^(?:dij|ar|price|fee|preis|pris)(?:$|[ (])")
_DAY = {"nap", "day", "tag", "dag"}
_WEEK = (
    r"hetfo(?:tol|n|ig)?|monday", r"kedd(?:tol|en|ig)?|tuesday",
    r"szerda(?:tol|n|ig)?|wednesday", r"csutortok(?:tol|on|ig)?|thursday",
    r"pentek(?:tol|en|ig)?|friday", r"szombat(?:tol|on|ig)?|saturday",
    r"vasarnap(?:tol|on|ig)?|sunday",
)
_WEEKDAY = "|".join(_WEEK)
_DAYS = re.compile(rf"({_WEEKDAY})(?:\s*(?:-|to|through)?\s*({_WEEKDAY}))?$")
_INTERVALS = r"(?:\d{1,2}:\d{2} *- *\d{1,2}:\d{2}|zarva|closed)"
_BLOCK = re.compile(rf"({_WEEKDAY})(?:\s*(?:-|to|through)?\s*({_WEEKDAY}))?\s+({_INTERVALS})")
_HOURS_LINE = re.compile(r"(?i)\b" + _HOURS + r"\s*:\s*([^\n.!?]+)")
_EXPIRES = re.compile(r"\b(?:marad ervenyben|remains? (?:valid|in effect)|valid until|until then)\b")
_EFFECTIVE = re.compile(r"\b(?:erveny(es|be)|januar|februar|marcius|aprilis|majus|junius|julius|augusztus|szeptember|oktober|november|december|effective|valid from|gultig ab|gaeldende fra)\b")


def _money(value, complete=False):
    text = str(value).strip()
    match = _MONEY.match(text)
    if not match or (complete and match.end() != len(text)):
        return None
    tags = [_CURRENCIES.get(tag.casefold(), tag.casefold())
            for tag in (match['prefix'], match['suffix']) if tag]
    if len(set(tags)) > 1:
        return None
    number = norm_value(match[0])
    if isinstance(number, (int, float)):
        return number, (tags or [None])[0], match[0]
    return None


def _days(first, last=None):
    start = next(index for index, pattern in enumerate(_WEEK) if re.fullmatch(pattern, first))
    end = next(index for index, pattern in enumerate(_WEEK) if re.fullmatch(pattern, last)) if last else start
    return range(start, end + 1)


def _week(value):
    """Normalize a fully parsed weekly schedule, not merely its time ranges."""
    value = fold(value)
    intervals = {}
    for block in re.split(r"[,;]", value):
        match = _BLOCK.fullmatch(block.strip())
        if not match:
            return {}
        days = list(_days(match[1], match[2]))
        if not days or any(day in intervals for day in days):
            return {}
        intervals.update((day, norm_value(match[3])) for day in days)
    return intervals


def _catalogs(tables, documents):
    prices, schedules = defaultdict(dict), defaultdict(dict)
    for table in tables:
        path = table.get('document')
        text = documents.get(path, '')
        lines = [fold(line.lstrip('# ')) for line in text.splitlines() if line.strip()]
        if not lines:
            continue
        headers = [fold(header) for header in table['headers']]
        rows = table['rows']
        if len(headers) != 2 or any(len(row) != 2 for row in rows):
            continue
        for index, header in enumerate(headers):
            other = 1 - index
            if header in _SERVICE and _PRICE.search(headers[other]) and any(
                    _PRICE_LIST.match(line) for line in lines[:12]):
                for row in rows:
                    price = _money(row[other], complete=True)
                    if price:
                        prices[path].setdefault(fold(row[index]), set()).add(
                            (str(row[index]), *price))
            if header in _DAY and _ASK_HOURS.match(headers[other]) and any(
                    _ASK_HOURS.match(line) and _EFFECTIVE.search(line) for line in lines[:12]):
                for row in rows:
                    label = fold(row[index])
                    days = _DAYS.fullmatch(label)
                    value = norm_value(row[other])
                    if not days or not re.fullmatch(_INTERVALS, fold(row[other])):
                        continue
                    for day in _days(days[1], days[2]):
                        schedules[path].setdefault(day, set()).add((str(row[index]), str(row[other]), value))
    return prices, schedules


def asked(request):
    request = fold(request)
    return bool(_PRICE_LIST.search(request) and _ASK_HOURS.search(request) and _CORRECT.search(request))


def findings(tables, texts):
    """Return only proved discrepancies; absence of evidence is not a clean bill."""
    documents = dict(texts)
    prices, schedules = _catalogs(tables, documents)
    if len(prices) != 1 or len(schedules) != 1:
        return []
    price_path, by_service = next(iter(prices.items()))
    hours_path, by_day = next(iter(schedules.items()))
    if not by_day or any(len(options) != 1 for options in by_day.values()):
        return []
    schedule = {day: next(iter(options)) for day, options in sorted(by_day.items())}
    current = {day: row[2] for day, row in schedule.items()}
    current_text = ', '.join(f'{label} {hours}' for label, hours, _ in dict.fromkeys(schedule.values()))
    expired = []
    for match in re.finditer(r"\(([^()]+)\)([^()]{0,100})", documents[hours_path]):
        before = fold(documents[hours_path][max(0, match.start() - 75):match.start()])
        if _ASK_HOURS.search(before) and _EXPIRES.search(fold(match[2])):
            week = _week(match[1])
            if week:
                expired.append(week)
    result = []
    for path, text in documents.items():
        if path in (price_path, hours_path):
            continue
        headings = {fold(line.lstrip('# ')) for line in text.splitlines() if line.strip()}
        matches = headings.intersection(by_service)
        if len(matches) != 1:
            continue
        options = by_service[next(iter(matches))]
        if len(options) != 1:
            continue
        service, new_price, currency, new_display = next(iter(options))
        old_prices = {_money(match[1]) for match in _PRICE_LINE.finditer(text)} - {None}
        if len(old_prices) == 1:
            old_price, old_currency, old_display = next(iter(old_prices))
            if currency == old_currency and currency and old_price != new_price:
                result.append(('price', service, old_display, new_display, path, price_path))
        old_hours = {match[1].strip() for match in _HOURS_LINE.finditer(text)}
        if len(old_hours) != 1:
            continue
        old_text = next(iter(old_hours))
        old = _week(old_text)
        # An omitted closing day is not an outdated schedule. Require the obsolete
        # published hours to match on every day that the reference names.
        if old and old.keys() <= current.keys() and any(
                all(old.get(day) == hours for day, hours in week.items()) and
                any(current[day] != hours for day, hours in week.items()) for week in expired):
            result.append(('hours', service, old_text, current_text, path, hours_path))
    return result
