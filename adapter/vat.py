"""The VAT rates the administrator sets, one table per machine.

The box sells and runs in several countries, so the rates are not built in: the
administrator keeps them (the customer's decision, 2026-12). One table serves every
app of a machine; it is kept in the company profile's settings (`vat_rates`,
company_profile.py), which ADAPTER_COMPANY_DIR shares between the apps of a Spark,
with its revision, lock and history.

A table is {home, rates: [{country, rate, category, valid_from, valid_to, note}]}:
`country` an ISO 3166 two-letter code (EL is GR, XI is GB), `rate` a percentage,
`category` standard, reduced, zero, exempt or reverse (reverse charge); zero,
exempt and reverse are 0 %. A period is inclusive and open at a missing end. `home`
is the country of a document that names none (empty: none).

What it is used for (doc_amounts.py), the document's own figures always first:
  * the check: the VAT rate a document writes (else its VAT over its net) is one the
    table lists for its country on its date (`check`); a rate the table does not
    list is flagged, never changed;
  * filling: a document that gives only its net (or only its gross) and writes no
    rate gets the other from the single standard rate of its country on its date,
    marked as computed (`fill_rate`); without one rate, nothing is filled;
  * matching: the rates of the document's country join the usual ones when the code
    looks for the gross among the amounts a document writes.
An empty table changes nothing: the code then works from the documents alone.

`suggestions()` is a starting list of standard rates the administration page offers
to take over: a proposal the administrator checks and saves, never used by itself.

Stdlib only.
"""
import datetime
import re

CATEGORIES = ("standard", "reduced", "zero", "exempt", "reverse")
ZERO_CATEGORIES = ("zero", "exempt", "reverse")
MAX_RATES = 500
MAX_NOTE = 200
MAX_RATE = 100.0
# The rates an amount is matched against when the document writes none and the table
# has none either (AG1): HU 27, 18, 5; DK 25; DE 19, 7.
USUAL_RATES = (27.0, 25.0, 19.0, 18.0, 7.0, 5.0)
# A VAT computed item by item is off its rate by a rounding (doc_amounts.VAT_SLACK).
SLACK = 0.005
TOLERANCE = 1.0
RATE_OK, RATE_OFF, RATE_UNCHECKED = "ok", "not_listed", "unchecked"

_COUNTRY = re.compile(r"^[A-Z]{2}$")
_ALIASES = {"EL": "GR", "XI": "GB", "UK": "GB"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEYS = ("country", "rate", "category", "valid_from", "valid_to", "note")

# A VAT identification number: the country prefix and 8 to 12 digits (ATU12345678,
# DE123456789, NL123456789B01, CHE-123.456.789, NO123456789MVA), and the Hungarian
# tax number (12345678-2-42).
_VAT_ID_PREFIXES = ("AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR",
                    "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO",
                    "SE", "SI", "SK", "XI", "GB", "CH", "NO")
# Digits only, at most single spaces or dots between them: a date (2025-01-15) is no VAT
# number.
_VAT_ID = re.compile(r"(?<![A-Za-z0-9])(%s) ?(U?[0-9](?:[ .]?[0-9]){7,11})(?![0-9])"
                     % "|".join(p for p in _VAT_ID_PREFIXES if p != "CH"))
_CH_VAT_ID = re.compile(r"(?<![A-Za-z0-9])CHE[ \-]?[0-9]{3}\.?[0-9]{3}\.?[0-9]{3}(?![0-9])")
_HU_TAX_NUMBER = re.compile(r"(?<![\d\-])\d{8}-[1-5]-\d{2}(?![\d\-])")


class RatesInvalid(ValueError):
    """A table the box does not take: `field` ("rates[3].rate", "home") and `code` say
    which and why."""

    def __init__(self, field, code, message):
        super().__init__(message)
        self.field = field
        self.code = code

    def as_dict(self):
        return {"ok": False, "error": "invalid_vat_rates", "field": self.field,
                "code": self.code, "message": str(self)}


def _country(value, field):
    code = str(value or "").strip().upper()
    code = _ALIASES.get(code, code)
    if not _COUNTRY.match(code):
        raise RatesInvalid(field, "country", "the country is an ISO 3166 two-letter code")
    return code


def _day(value, field):
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        if not _DATE.match(text):
            raise ValueError(text)
        datetime.date.fromisoformat(text)
    except ValueError:
        raise RatesInvalid(field, "date", "a date is YYYY-MM-DD") from None
    return text


def _rate(value, field):
    if isinstance(value, bool):
        raise RatesInvalid(field, "rate", "the rate is a number")
    try:
        rate = float(str(value).strip().replace(",", ".")) if isinstance(value, str) \
            else float(value)
    except (TypeError, ValueError):
        raise RatesInvalid(field, "rate", "the rate is a number") from None
    if rate != rate or not 0 <= rate <= MAX_RATE:
        raise RatesInvalid(field, "rate", "the rate is between 0 and 100 %")
    if abs(round(rate, 2) - rate) > 1e-9:
        raise RatesInvalid(field, "rate", "the rate has at most two decimals")
    return int(rate) if rate.is_integer() else round(rate, 2)


def _overlap(one, other):
    start = max(one["valid_from"] or "0000-00-00", other["valid_from"] or "0000-00-00")
    end = min(one["valid_to"] or "9999-12-31", other["valid_to"] or "9999-12-31")
    return start <= end


def clean(raw):
    """The table `raw` as kept ({home, rates}), else RatesInvalid. The whole table is
    refused for one wrong entry; entries are sorted by country, category, rate and
    period."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise RatesInvalid("", "shape", "the table is an object {home, rates}")
    items = raw.get("rates") if raw.get("rates") is not None else []
    if not isinstance(items, list):
        raise RatesInvalid("rates", "shape", "rates is a list")
    if len(items) > MAX_RATES:
        raise RatesInvalid("rates", "too_many", "at most %d rates" % MAX_RATES)
    rates = []
    for index, item in enumerate(items):
        where = "rates[%d]" % index
        if not isinstance(item, dict):
            raise RatesInvalid(where, "shape", "a rate is an object")
        unknown = set(item) - set(_KEYS)
        if unknown:
            raise RatesInvalid(where, "shape", "unknown field %s" % sorted(unknown)[0])
        category = str(item.get("category") or "standard").strip().lower()
        if category not in CATEGORIES:
            raise RatesInvalid(where + ".category", "category",
                               "the category is one of %s" % ", ".join(CATEGORIES))
        rate = _rate(item.get("rate", 0 if category in ZERO_CATEGORIES else None),
                     where + ".rate")
        if category in ZERO_CATEGORIES and rate != 0:
            raise RatesInvalid(where + ".rate", "rate", "a %s rate is 0 %%" % category)
        if category not in ZERO_CATEGORIES and rate == 0:
            raise RatesInvalid(where + ".rate", "rate",
                               "a 0 % rate is of the zero, exempt or reverse category")
        entry = {"country": _country(item.get("country"), where + ".country"), "rate": rate,
                 "category": category,
                 "valid_from": _day(item.get("valid_from"), where + ".valid_from"),
                 "valid_to": _day(item.get("valid_to"), where + ".valid_to"),
                 "note": str(item.get("note") or "").strip() or None}
        if entry["valid_from"] and entry["valid_to"] and entry["valid_from"] > entry["valid_to"]:
            raise RatesInvalid(where + ".valid_to", "period", "the period ends before it starts")
        if entry["note"] and (len(entry["note"]) > MAX_NOTE or
                              any(ord(c) < 32 for c in entry["note"])):
            raise RatesInvalid(where + ".note", "note",
                               "the note is one line of at most %d characters" % MAX_NOTE)
        for other_index, other in enumerate(rates):
            if other["country"] != entry["country"] or other["category"] != entry["category"] \
                    or not _overlap(other, entry):
                continue
            # one standard rate of a country at a time; the same rate twice is a duplicate
            if entry["category"] == "standard" or other["rate"] == entry["rate"]:
                raise RatesInvalid(where, "overlap", "it overlaps rates[%d] (%s %s, %s)" % (
                    other_index, other["country"], other["category"], _period(other)))
        rates.append(entry)
    home = raw.get("home")
    home = _country(home, "home") if home not in (None, "") else None
    if home and rates and home not in {entry["country"] for entry in rates}:
        raise RatesInvalid("home", "home", "the home country has no rate in the table")
    rates.sort(key=lambda e: (e["country"], CATEGORIES.index(e["category"]), -e["rate"],
                              e["valid_from"] or ""))
    return {"home": home, "rates": rates}


def _period(entry):
    return "%s..%s" % (entry["valid_from"] or "", entry["valid_to"] or "")


def _valid(entry, day):
    return (entry["valid_from"] is None or entry["valid_from"] <= day) and \
        (entry["valid_to"] is None or day <= entry["valid_to"])


def countries_in(text):
    """The countries whose VAT number (or Hungarian tax number) the text writes, in the
    order written, without repeats."""
    text = str(text or "")
    found = [(m.start(), _ALIASES.get(m.group(1), m.group(1))) for m in _VAT_ID.finditer(text)]
    found += [(m.start(), "CH") for m in _CH_VAT_ID.finditer(text)]
    found += [(m.start(), "HU") for m in _HU_TAX_NUMBER.finditer(text)]
    out = []
    for _, code in sorted(found):
        if code not in out:
            out.append(code)
    return out


def today():
    return datetime.date.today().isoformat()


class RateTable:
    """A cleaned table (clean()'s, or None: empty) and what the code asks of it."""

    def __init__(self, data=None):
        data = data if isinstance(data, dict) else {}
        self.home = data.get("home")
        self.rates = [dict(entry) for entry in data.get("rates") or []]
        self._countries = {entry["country"] for entry in self.rates}

    @classmethod
    def of(cls, stored):
        """The table of a stored setting; one that no longer passes clean() is empty
        (fail-safe: the documents alone)."""
        try:
            return cls(clean({"home": (stored or {}).get("home"),
                              "rates": (stored or {}).get("rates")}))
        except (RatesInvalid, AttributeError):
            return cls()

    @property
    def configured(self):
        return bool(self.rates)

    def countries(self, text):
        """The countries of the table a document belongs to: the ones whose VAT number
        it writes, else the home country, else the table's single country; [] when it
        names only countries the table does not have."""
        named = countries_in(text)
        if named:
            return [code for code in named if code in self._countries]
        if self.home:
            return [self.home]
        return sorted(self._countries) if len(self._countries) == 1 else []

    def entries(self, countries, day=None):
        day = day or today()
        return [entry for entry in self.rates
                if entry["country"] in countries and _valid(entry, day)]

    def rates_of(self, countries):
        """Every positive rate of `countries`, of any period (to match amounts against)."""
        return {float(entry["rate"]) for entry in self.rates
                if entry["country"] in countries and entry["rate"] > 0}

    def check(self, countries, day, written=(), net=None, vat=None):
        """RATE_OK when the rates the document writes (else its VAT of its net) are rates
        the table lists for its countries on `day`, RATE_OFF when one is not,
        RATE_UNCHECKED without a table, a country of it or a rate of the document."""
        if not self.configured or not countries:
            return RATE_UNCHECKED
        listed = [float(entry["rate"]) for entry in self.entries(countries, day)]
        if written:
            return RATE_OK if all(any(abs(rate - other) < 0.005 for other in listed)
                                  for rate in written) else RATE_OFF
        if net is None or vat is None or net == 0:
            return RATE_UNCHECKED
        if net < 0:
            net, vat = -net, -vat
        if vat == 0:
            return RATE_OK if 0.0 in listed else RATE_OFF
        positive = [rate for rate in listed if rate > 0]
        if any(abs(vat - net * rate / 100.0) <= max(TOLERANCE, abs(vat) * SLACK)
               for rate in positive):
            return RATE_OK
        # items at several listed rates: their VAT lies between the lowest and the highest
        share = vat * 100.0 / net
        if len(positive) > 1 and min(positive) * (1 - SLACK) <= share <= \
                max(positive) * (1 + SLACK):
            return RATE_OK
        return RATE_OFF

    def fill_rate(self, countries, day):
        """The single standard rate of the document's single country on `day`, else None:
        no guess between countries or rates."""
        if len(countries) != 1:
            return None
        found = {float(entry["rate"]) for entry in self.entries(countries, day)
                 if entry["category"] == "standard"}
        return next(iter(found)) if len(found) == 1 else None


def view(stored):
    """What the administration page shows of a stored setting."""
    stored = stored if isinstance(stored, dict) else {}
    table = RateTable.of(stored)
    return {"home": table.home, "rates": table.rates,
            "updated_by": stored.get("updated_by"), "updated_at": stored.get("updated_at")}


# A starting list of standard rates (as known in 2025-08), with the earlier rate where it
# changed lately. Offered by the administration page to take over after a check; the box
# never uses it by itself.
_SUGGESTED = (
    ("AT", 20, None, None), ("BE", 21, None, None), ("BG", 20, None, None),
    ("CH", 7.7, None, "2023-12-31"), ("CH", 8.1, "2024-01-01", None),
    ("CY", 19, None, None), ("CZ", 21, None, None), ("DE", 19, None, None),
    ("DK", 25, None, None), ("EE", 22, "2024-01-01", "2025-06-30"),
    ("EE", 24, "2025-07-01", None), ("ES", 21, None, None),
    ("FI", 24, None, "2024-08-31"), ("FI", 25.5, "2024-09-01", None),
    ("FR", 20, None, None), ("GB", 20, None, None), ("GR", 24, None, None),
    ("HR", 25, None, None), ("HU", 27, None, None), ("IE", 23, None, None),
    ("IT", 22, None, None), ("LT", 21, None, None), ("LU", 17, None, None),
    ("LV", 21, None, None), ("MT", 18, None, None), ("NL", 21, None, None),
    ("NO", 25, None, None), ("PL", 23, None, None), ("PT", 23, None, None),
    ("RO", 19, None, "2025-07-31"), ("RO", 21, "2025-08-01", None),
    ("SE", 25, None, None), ("SI", 22, None, None),
    ("SK", 20, None, "2024-12-31"), ("SK", 23, "2025-01-01", None),
)
SUGGESTIONS_AS_OF = "2025-08"


def suggestions():
    return [{"country": country, "rate": rate, "category": "standard", "valid_from": start,
             "valid_to": end, "note": None} for country, rate, start, end in _SUGGESTED]
