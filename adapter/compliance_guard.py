"""The compliance guard of an office task's result (X26), without a model.

A compliance matrix pairs each requirement with the offer's commitment and a status
("met", "deviation", "missing"). The model writes the commitments as literals in a CASE
over the requirement codes, or takes the offer's points in their order, and they slip:
in the .47 and .49 tests the SMS notification stood next to the 99.5% availability, the
management report next to the 4-hour fix, the warranty next to the dashboard, each
"met". A false "met" is worse than a stop. The guard looks at each result table that is
such a matrix and keeps a "met" only when the row's own commitment backs it by content:

- no_commitment: the row's commitment (and quote, source) cells are empty or say there
  is none: the status becomes the column's own "missing" wording, or "No commitment".
- marketing: the row is classed as a marketing claim (a cell starting so, or a
  "marketing?" column saying yes): "Not verified".
- off_subject: the commitment shares no subject word with its requirement (a word stem,
  an acronym such as SMS or WCAG, a designation such as IP68 (only itself, not IP65), or
  a word of the same SYNONYMS group: WCAG /
  accessibility): it is another requirement's. Its text leaves the row (a note takes its
  place in the commitment, source and reasoning cells) and the status becomes "Not
  verified". A bare figure or reference ("4", "1.7") names no subject: the row's
  reasoning is read then (the .48 run: "SSO" met by "the critical fix within 4 hours").
- moved: as off_subject, but another row's commitment names this requirement's subject
  and not its own row's: it is moved here (paired by content, not by order; each one
  once, only when one row clearly fits best), with its source cells; "Not verified",
  or a deviation by its figures.
- moved_away: a row (whatever its status) whose commitment was moved to its own
  requirement keeps none: the note takes its place and the status becomes "Not
  verified", or stays "missing" (the .51 test: the 8-hour support commitment, moved to
  its row, also stood as a "deviation" on the WCAG row).
- deviation / figures: the requirement and the commitment give a figure of the same
  unit (4 hours, 99.5%, 36 months) and the commitment's misses the requirement's bound
  ("at least" / "at most" in the requirement; else by the unit: hours, minutes and
  prices at most; percent, months, years and counts at least): the column's
  "deviation" wording ("Deviation"). Figures that differ where no bound is known
  (days): "Not verified".
- uncovered: the requirement gives a figure (99.5%, 36 months) and the commitment none of
  its unit: nothing shows the figure is kept, "Not verified" (33/2: a 99.5% "met" on a
  commitment that names no availability figure).
- no_source: the table has a source column and the row's source cells are empty or say
  there is none: a "met" needs its evidence, "Not verified".
- conflict: another cell of the row (reasoning, note, a second verdict) says there is no
  commitment or it is not verified, beside a "met" status (the .51 test: KOV-12 "met"
  and "no commitment" in one row): "Not verified", to be checked.
- shared_deviation: a row that is not "met" and has no commitment of its own, while a
  clause of another row's commitment names its subject with a figure of its unit that
  misses its bound (UC14 .52: "8 hours and 24 months warranty" on the support row, the
  36-month warranty row "missing"): the deviation wording, the clause in its note.

A bare figure of another unit ("24 months" for "85 pieces within 8 weeks") is another
requirement's commitment (off_subject); a bare figure the reasoning gives with the
requirement's unit ("48" and "48 óra" against "24 órán belül") is judged by it. A verdict
leaves with its commitment: an open row whose own commitment moved away takes "met" when
the commitment paired to it covers it (UC14 .52: KOV-07 "eltérés" judged the 8-hour
support beside Frankfurt). A status the guard sets rewrites the reasoning that backed the
old one ("Nincs eltérés" beside "nincs vállalás", "megfelel" beside 24 of 36 months). A
register's row that holds the requirement
itself (the questionnaire is a source table too) backs nothing: UC20 .52, K05's own
"DN100-DN400" hid the certificate's DN50-DN300.

A column that answers the question ("Válasz", "Answer": "igen, teljesítve") follows the
row's final status: a row that is not "met" (not verifiable, deviation, missing) does not
keep a "yes" there; the cell gets the status, to be checked (33/2, UC20).

A table is a matrix when it has a status column (by its header or by its values: most
are verdicts, one is "met"; else a deviation column whose "no deviation" is its "met":
UC20 .52, "Eltérés" beside a "Standard érték"), a commitment, quote, source or reasoning
column (by its header; the house's "standard value" is a commitment, and a reasoning
without any of the others is read as the commitment: UC14 .52) and a requirement column
(by its header, with the question beside an "expected value"; with a commitment column,
else the longest text column before it). review() returns the corrections; the office agent
(office_agent.py) writes them into the table before any later step reads it and
reports them (task_report.py).

Stdlib only.
"""
import os
import re
import unicodedata

import requirement_register  # imports this module back; both read each other at call time

MIN_WORD = 4            # a shorter word is not a subject word (an acronym is)
STEM = 6                # a word this long found inside another matches it (not állás / jótállás)
PREFIX = 5              # two words sharing a prefix this long, and all but SUFFIX letters
SUFFIX = 2              # of the shorter one, match (nyelvű / nyelvi, not műszerfal / műszaki)
TEXT_LENGTH = 10        # the mean cell length of a requirement column found by its place
STATUS_LENGTH = 40      # the mean cell length of a status column found by its values
VERDICT_SHARE = 0.6     # the share of verdicts among a status column's values
EPSILON = 1e-9

_WORD = re.compile(r"[a-z0-9]+")
_LETTERS = re.compile(r"[^\W\d_]+")
# 51/3 (AI22, UC20 K04): a designation of capitals and digits ("IP68", "DN400", "EN54")
# names its subject; a code of one letter ("K04", "Q2") does not
_DESIGNATION = re.compile(r"(?<!\w)[A-Z]{2,5}\d{1,5}(?!\w)")
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d+))?(?!\d)"
                     r"\s*(%|[a-z]+)?")
_BOUND_TOKEN = re.compile(r"[a-z]+|\u2265|\u2264|>=|<=")
_MIN_FIGURE = re.compile(r"\bmin\b\.?\s*\d")
_MAX_FIGURE = re.compile(r"\bmax\b\.?\s*\d")
# the number of a standard follows its body or the number it dates ("ISO 9001:2015")
_STANDARD = re.compile(r"(?:\b(?:iso|en|iec|din|msz|ieee|astm|ansi|wcag)\s?|\d:)$")

# Header stems, accent-free and lower case.
_STATUS_HEADERS = ("megfelel", "statusz", "status", "minosit", "teljesul", "teljesit",
                   "ertekel", "allapot", "complian", "fulfil", "state", "verdict", "erfull",
                   "zustand", "opfyld", "tilstand", "bewert", "vurder", "megallapit",
                   "eredmeny", "besorol", "finding", "result", "ergebnis", "resultat",
                   "igazolhat", "vallalhat", "verifiab", "belegbar", "nachweisbar",
                   "dokumenterbar")
_YES_HEADERS = ("teljesul", "teljesit", "megfelel", "complian", "fulfil", "erfull", "opfyld",
                "igazolhat", "vallalhat", "verifiab", "belegbar", "nachweisbar",
                "dokumenterbar")
_REQUIREMENT_HEADERS = ("kovetelm", "elvaras", "kriter", "requirement", "criteri",
                        "anforderung", "krav")
# a question list's question is its requirement (a tender's questionnaire: K01..K14)
_QUESTION_HEADERS = ("kerdes", "question", "frage", "sporgsmal")
_COMMITMENT_HEADERS = ("vallal", "ajanlat", "ajanlott", "commitment", "offer", "idezet",
                       "quote", "zusage", "angebot", "tilbud", "tilsagn", "citat", "zitat",
                       "valasz", "answer", "antwort", "svar", "bizonyit", "evidence",
                       "nachweis", "bevis", "tenyleges", "actual", "tatsachl", "faktisk",
                       # 42/3 (UC20 .59 run: "allitas", the commitment to state)
                       "allitas", "statement", "aussage", "udsagn")
# a commitment's header that may name a requirement too ("Műszaki követelmény")
_COMMITMENT_WEAK = ("megold", "muszak", "modja", "proposal", "proposed", "solution", "losung",
                    "losning", "vendor", "supplier", "szallit")
_SOURCE_HEADERS = ("forras", "hivatkoz", "source", "reference", "quelle", "kilde", "fundst")
# 51/3 (AI22, UC20 K04): the person who answers for a row ("Felelős (nem igazolható
# állítás)") is no commitment, though its header names a statement
_OWNER_HEADERS = ("felelos", "responsib", "owner", "verantwort", "zustandig", "ansvar")
# words a commitment names the requirement itself by ("a kérdés 8 hetet kér"), no subject
_REQUIREMENT_WORDS = ("kerdes", "kovetelm", "kert", "elvar", "question", "requir", "asked",
                      "frage", "anforder", "geforder", "sporgsmal", "krav")
_REASON_HEADERS = ("indokl", "magyaraz", "reason", "rationale", "justif", "explanation",
                   "begrund", "erklar", "forklar")
_NOTE_HEADERS = ("megjegyz", "comment", "note", "remark", "bemerk", "kommentar", "tisztaz",
                 "kerdes", "question", "frage", "sporgsmal", "javasl", "teendo", "action",
                 "marketing", "tipus", "type", "typ")
_ID_HEADERS = ("azonosit", "kod", "code", "sorszam", "nummer", "number", "nr", "id")
# a column that answers the question (a questionnaire's answer draft)
_ANSWER_HEADERS = ("valasz", "answer", "antwort", "svar")

# Status values.
_MET_STEMS = ("teljesul", "teljesit", "megfelel", "erfull", "opfyld", "igazolhat", "igazolt",
              "belegt", "belegbar", "nachweisbar", "verifiz", "dokumenteret", "dokumenterbar")
_MET_WORDS = ("met", "fulfilled", "compliant", "complies", "ok", "verified", "verifiable")
_YES_WORDS = ("igen", "yes", "ja")
_NEGATIVE = ("nem", "reszben", "reszleges", "not", "non", "partial", "partly", "partially",
             "nicht", "teilweise", "kein", "keine", "ikke", "delvis", "delvist", "no", "nincs")
_VERDICT_WORDS = ("ok", "no", "ja", "nem", "not", "met", "yes", "igen", "nein", "kein",
                  "keine", "ikke", "ingen", "intet", "non", "na")
_VERDICT_STEMS = ("teljes", "megfelel", "reszben", "reszleg", "elter", "hiany", "nincs",
                  "igazol", "ellenorz", "tisztaz", "marketing", "partial", "partly", "deviat",
                  "missing", "unverif", "fulfil", "complian", "erfull", "teilw", "abweich",
                  "fehlt", "nicht", "opfyld", "delvis", "afvig", "mangl", "dokumenter")
_MISSING_VALUES = ("nincs vallal", "no commitment", "keine zusage", "intet tilsagn",
                   "hiany", "missing", "fehlt", "mangler")
_UNVERIFIED_VALUES = ("nem igazolt", "nem igazolhat", "not verified", "unverified",
                      "not verifiable", "nicht belegt", "nicht nachweisbar",
                      "ikke dokumenteret")
# A register's status that keeps its record from backing a claim (a certificate under
# renewal, withdrawn or expired).
_UNUSABLE_VALUES = ("folyamatban", "megujitas", "nem felhasznalhato", "nem hasznalhato",
                    "visszavon", "felfuggeszt", "lejart", "ervenytelen", "in progress",
                    "pending", "renewal", "revoked", "withdrawn", "suspended", "not usable",
                    "expired", "invalid", "in bearbeitung", "erneuerung", "widerrufen",
                    "ausgesetzt", "abgelaufen", "ungultig", "under fornyelse", "fornyelse",
                    "tilbagekaldt", "suspenderet", "udlobet", "ugyldig")
_DEVIATION_VALUES = ("elteres", "deviation", "abweich", "afvig")
# 50/9 (AI10, UC20 .63: "ELTÉR" / "KÉSZ"): a status naming the deviation by its verb
_DEVIATION_WORDS = ("elter", "eltero", "deviates", "deviating", "deviant")
# 50/9: a word before a verdict that only adds to it ("szintén teljesül")
_FILLER_WORDS = ("szinten", "also", "likewise", "ebenfalls", "auch", "ogsa", "ligeledes")
# 42/3: a phrase calling the item optional, not a negation of its verdict
_OPTIONAL = re.compile(r"\b(?:nem kotelezo|nem kotelezoen|not mandatory|not required|"
                       r"non-mandatory|nicht verpflichtend|nicht obligatorisch|"
                       r"ikke obligatorisk|ikke pakr(?:ae|\u00e6)vet)\b")
# The guard's reasons whose row the sources show to deviate (38/2: a record that may not
# back it, a count left short, a sole source missing, as well as a figure).
_DEVIATING = ("deviation", "moved_deviation", "range", "shared_deviation", "count",
              "status", "unsourced", "excepted")
_CAMEL = re.compile(r"(?<=[a-záéíóöőúüűäåæø])(?=[A-ZÁÉÍÓÖŐÚÜŰÄÅÆØ])")
# A deviation column's "met": there is none (UC20 .52: "nincs eltérés" beside a 48-hour SLA
# asked within 24 hours).
_NO_DEVIATION = ("nincs elteres", "no deviation", "keine abweichung", "ingen afvigelse",
                 "nem ter el", "does not deviate", "weicht nicht ab", "afviger ikke")
# The header of an expected value (a requirement: "elvárt érték") or of a standard one
# (the house's standard commitment: "standard érték", AS-05).
_EXPECTED_HEADERS = ("elvart", "expected", "erwart", "forvent")
_STANDARD_HEADERS = ("standard", "sablon", "template", "vorlage", "skabelon")
_VALUE_HEADERS = ("ertek", "value", "wert", "vaerdi")
# Words of another cell of a "met" row that deny its commitment.
_DENIAL_VALUES = ("nincs vallal", "nem vallal", "nincs ra vallal", "nem tartalmaz vallal",
                  "vallalas nem szerepel", "vallalast nem tartalmaz", "no commitment",
                  "not committed", "no such commitment", "keine zusage", "nicht zugesagt",
                  "intet tilsagn", "ikke tilsagt")
_FLAG_VALUES = ("igen", "yes", "ja", "true", "1", "x")

# A commitment cell that says there is none.
_NONE_VALUES = ("", "-", "--", "n/a", "na", "none", "nincs", "nem", "keine", "kein", "ingen",
                "null", "nan", "x")
_NONE_PREFIXES = ("nincs ", "nem szerepel", "nem tartalmaz", "nem talal", "no commitment",
                  "not found", "not stated", "not mentioned", "keine ", "kein ", "ingen ",
                  "intet ", "ikke ")

# Words of a commitment or requirement that say nothing of its subject: generic words,
# bounds, periods, references to a section and bare affirmations.
_GENERIC = ("ajanlat", "vallal", "biztosit", "teljesit", "rendszer", "szolgaltat", "kovetelm",
            "megfelel", "tartalmaz", "szerint", "eseten", "valamint", "illetve", "amely",
            "minden", "keret", "resze", "altal", "offer", "provide", "commit", "system",
            "service", "require", "include", "within", "which", "angebot", "bietet",
            "anforder", "enthalt", "tilbud", "levere", "krav", "inden", "alle",
            "egyes", "teljes", "legalabb", "legfeljebb", "maximum", "minimum", "maximal",
            "minimal", "with", "from", "that", "this", "will", "shall", "eine", "einer", "wird",
            "werden", "eller", "skal", "vagy", "ahol", "mely", "lesz", "kell", "also", "oder",
            "sein", "belul", "alatt", "felett", "innerhalb", "mindestens", "hochstens",
            "mindst", "least", "most", "havi", "havont", "heti", "hetent", "napi", "napont",
            "evente", "monthly", "weekly", "daily", "yearly", "annual", "monatl", "taglich",
            "jahrl", "daglig", "szint", "alapon", "kozott", "garantalt", "guarantee",
            "garantiert", "rendelkezi", "rendelkezu", "pont", "fejezet", "szakasz", "section",
            "chapter", "oldal", "page", "abschn", "kapitel", "punkt", "afsnit", "mellekl",
            "annex", "append", "anlage", "bilag", "lasd", "siehe", "hivatkoz", "igen", "true",
            "elerhet", "available", "included", "inbegriff", "standard", "megvan")

# Unit words after a figure, by unit; a bound of the unit when the requirement says none.
_UNITS = {
    "h": ("ora", "oras", "oran", "orat", "oraban", "orara", "orai", "hour", "hours",
          "stunde", "stunden", "timer"),
    "min": ("perc", "perces", "percen", "percet", "percig", "minute", "minutes", "minuten",
            "minutter"),
    "d": ("nap", "napos", "napon", "napig", "napot", "napban", "napra", "napja", "munkanap",
          "munkanapon", "munkanapos", "munkanapig", "day", "days", "tag", "tage", "tagen",
          "werktag", "werktage", "werktagen", "dag", "dage", "hverdag", "hverdage"),
    "w": ("het", "hetes", "heten", "hetig", "hetet", "hetben", "hetre", "week", "weeks",
          "woche", "wochen", "uge", "uger"),
    "mo": ("honap", "honapos", "honapig", "honapot", "honapra", "honapban", "month",
           "months", "monat", "monate", "monaten", "maned", "maneder"),
    "y": ("ev", "eves", "evig", "evet", "evre", "evben", "year", "years", "jahr", "jahre",
          "jahren"),
    "%": ("szazalek", "szazalekos", "percent", "prozent", "procent"),
    "money:huf": ("ft", "huf", "forint", "forintot"),
    "money:eur": ("eur", "euro", "eurot"),
    "count": ("db", "darab", "darabot", "pcs", "piece", "pieces", "stuck", "stk"),
}
_UNIT_OF = {word: unit for unit, words in _UNITS.items() for word in words}
_UNIT_BOUND = {"h": "le", "min": "le", "money:huf": "le", "money:eur": "le",
               "%": "ge", "mo": "ge", "y": "ge", "count": "ge"}
_AT_LEAST = ("legalabb", "minimum", "minimalis", "mindestens", "mindst", "\u2265", ">=")
_AT_MOST = ("legfeljebb", "maximum", "maximalis", "hochstens", "belul", "within",
            "innerhalb", "\u2264", "<=")
_WITHIN = ("belul", "within", "innerhalb", "inden")
_NUMBER_WORDS = {"egy": 1, "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6,
                 "het": 7, "nyolc": 8, "kilenc": 9, "tiz": 10, "tizenket": 12,
                 "tizenketto": 12, "huszonnegy": 24, "harminchat": 36, "one": 1, "two": 2,
                 "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "twelve": 12}

# Words of one subject, by their stems (a requirement and its commitment often say it
# in other words).
SYNONYMS = (
    ("rendelkezesre", "uptime", "availab", "verfugbar"),
    ("hibaelhar", "hibajavit", "javitas", "elharit", "repair", "resolution", "resolve",
     "behebung", "storungsbeh", "fejlrett"),
    ("akadalymentes", "wcag", "accessib", "barrierefrei"),
    ("jotall", "garanci", "garantie", "garanti", "szavatoss", "warrant", "gewahrleist"),
    ("oktatas", "kepzes", "training", "schulung", "tanfolyam", "uddannelse", "kurs"),
    ("ertesit", "notif", "alert", "benachricht", "sms", "underret"),
    ("kimutatas", "riport", "jelentes", "report", "bericht", "rapport"),
    ("muszerfal", "dashboard", "iranyitopult"),
    ("ugyfelszolgalat", "ugyfeltamogat", "helpdesk", "servicedesk", "support",
     "kundendienst", "kundeservice", "hotline"),
    ("bejelentkez", "sso", "saml", "login", "anmeld", "authentic", "hitelesit"),
    ("licenc", "licens", "lizenz"),
    ("mobil", "android", "iphone"),
    ("adattarol", "tarolas", "adatkozpont", "datacenter", "rechenzentrum", "hosting",
     "storage", "speicher"),
    ("magyar", "hungarian", "ungarisch", "ungarsk"),
)

TEXT = {
    "": {"missing": "No commitment", "unverified": "Not verified", "deviation": "Deviation",
         "no_match": "No commitment on this requirement's subject; to be checked",
         "moved": "Commitment paired by its content; to be checked",
         "status": "The register does not allow its record to back this ({status}); to be "
                   "checked",
         "range": "The evidence covers {said}, the requirement asks {asked}; to be checked",
         "uncovered": "The commitment does not give the requirement's figure ({asked}); to "
                      "be checked",
         "no_source": "No source backs the commitment; to be checked",
         "left_out": "An item of the source list the table left out; to be checked",
         "conflict": "The row contradicts itself (met, yet another cell says there is no "
                     "commitment); to be checked",
         "shared": "Another row's commitment gives it: \"{said}\"; to be checked",
         "missed": "The commitment misses the requirement's value ({asked}); to be checked",
         "invented": "The reasoning gives a figure the requirement's row does not state "
                     "({said}); to be checked",
         "verdict": "The reasoning contradicts the status; to be checked",
         "slipped": "The quoted text belongs to another requirement; to be checked",
         "count": "{count} items meet the conditions ({said}), the requirement asks "
                  "{asked}; to be checked",
         "unsourced": "A rule allows only one source for it (\"{rule}\"), and the selected "
                      "files hold none; to be checked",
         "excepted": "An exception of the offer narrows it (\"{rule}\"): not wholly in "
                     "the offer's price; to be checked",
         "answer": "{status}; to be checked",
         "met": "Met",
         "computed": "The commitment ({said}) keeps the requirement ({asked}), computed by "
                     "the system",
         "tally": "The verdicts of the matrix \"{table}\", counted from its rows: {items}",
         "cols": ("item", "requirement", "commitment", "status", "reasoning"),
         "listed": "Listed as a deviation in {table}",
         "checklist": "Submission checklist"},
    "hu": {"missing": "Nincs vállalás", "unverified": "Nem igazolt", "deviation": "Eltérés",
           "no_match": "Nincs a követelményhez tartalmilag illő vállalás; ellenőrizendő",
           "moved": "A vállalás tartalom szerint párosítva; ellenőrizendő",
           "status": "A nyilvántartás szerint a tétel nem használható igazolásra "
                     "({status}); ellenőrizendő",
           "range": "Az igazolás {said} tartományt fed le, a követelmény {asked}; "
                    "ellenőrizendő",
           "uncovered": "A vállalás nem adja meg a követelmény értékét ({asked}); "
                        "ellenőrizendő",
           "no_source": "A vállaláshoz nincs forrás; ellenőrizendő",
           "left_out": "A forráslista tétele, a táblából kimaradt; ellenőrizendő",
           "conflict": "A sor ellentmondásos (teljesül, de egy másik cellája szerint nincs "
                       "vállalás); ellenőrizendő",
           "shared": "Egy másik sor vállalása adja meg: „{said}”; ellenőrizendő",
           "missed": "A vállalás nem teljesíti a követelmény értékét ({asked}); "
                     "ellenőrizendő",
           "invented": "Az indoklás a követelmény sorában nem szereplő értéket ír ({said}); "
                       "ellenőrizendő",
           "verdict": "Az indoklás ellentmond az állapotnak; ellenőrizendő",
           "slipped": "Az idézett szöveg egy másik követelményhez tartozik; ellenőrizendő",
           "count": "A feltételeknek {count} tétel felel meg ({said}), a követelmény "
                    "{asked}; ellenőrizendő",
           "unsourced": "Egy szabály szerint csak egy forrásból adható meg („{rule}”), és "
                        "ilyen forrás nincs a kiválasztott fájlok között; ellenőrizendő",
           "excepted": "Az ajánlat egy kivétele szűkíti („{rule}”): nincs teljesen az "
                       "ajánlati árban; ellenőrizendő",
           "answer": "{status}; ellenőrizendő",
           "met": "Teljesül",
           "computed": "A vállalás ({said}) teljesíti a követelményt ({asked}), a rendszer "
                       "számolta",
           "tally": "A(z) „{table}” mátrix ítéletei a sorai alapján: {items}",
           "cols": ("tetel", "kovetelmeny", "vallalas", "allapot", "indoklas"),
           "listed": "Eltérésként szerepel a(z) „{table}” táblában",
           "checklist": "Beadási ellenőrzőlista"},
    "de": {"missing": "Keine Zusage", "unverified": "Nicht belegt", "deviation": "Abweichung",
           "no_match": "Keine inhaltlich passende Zusage zu dieser Anforderung; zu prüfen",
           "moved": "Zusage nach ihrem Inhalt zugeordnet; zu prüfen",
           "status": "Laut Register ist der Eintrag nicht als Nachweis verwendbar "
                     "({status}); zu prüfen",
           "range": "Der Nachweis deckt {said} ab, die Anforderung verlangt {asked}; "
                    "zu prüfen",
           "uncovered": "Die Zusage nennt den Wert der Anforderung nicht ({asked}); zu "
                        "prüfen",
           "no_source": "Keine Quelle belegt die Zusage; zu prüfen",
           "left_out": "Ein Punkt der Quellliste, den die Tabelle ausließ; zu prüfen",
           "conflict": "Die Zeile widerspricht sich (erfüllt, aber eine andere Zelle nennt "
                       "keine Zusage); zu prüfen",
           "shared": "Die Zusage einer anderen Zeile nennt es: „{said}“; zu prüfen",
           "missed": "Die Zusage erreicht den Wert der Anforderung nicht ({asked}); zu "
                     "prüfen",
           "invented": "Die Begründung nennt einen Wert, den die Zeile der Anforderung "
                       "nicht enthält ({said}); zu prüfen",
           "verdict": "Die Begründung widerspricht dem Status; zu prüfen",
           "slipped": "Der zitierte Text gehört zu einer anderen Anforderung; zu prüfen",
           "count": "{count} Einträge erfüllen die Bedingungen ({said}), die Anforderung "
                    "verlangt {asked}; zu prüfen",
           "unsourced": "Eine Regel lässt dafür nur eine Quelle zu („{rule}“), und die "
                        "ausgewählten Dateien enthalten keine; zu prüfen",
           "excepted": "Eine Ausnahme des Angebots schränkt es ein („{rule}“): nicht ganz im "
                       "Angebotspreis; zu prüfen",
           "answer": "{status}; zu prüfen",
           "met": "Erfüllt",
           "computed": "Die Zusage ({said}) erfüllt die Anforderung ({asked}), vom System "
                       "berechnet",
           "tally": "Die Bewertungen der Matrix „{table}“, aus ihren Zeilen gezählt: {items}",
           "cols": ("position", "anforderung", "zusage", "status", "begruendung"),
           "listed": "Als Abweichung in „{table}“ aufgeführt",
           "checklist": "Einreichungs-Checkliste"},
    "da": {"missing": "Intet tilsagn", "unverified": "Ikke dokumenteret",
           "deviation": "Afvigelse",
           "no_match": "Intet tilsagn om dette krav; skal kontrolleres",
           "moved": "Tilsagn parret efter indhold; skal kontrolleres",
           "status": "Ifølge registret kan posten ikke bruges som dokumentation "
                     "({status}); skal kontrolleres",
           "range": "Dokumentationen dækker {said}, kravet kræver {asked}; skal "
                    "kontrolleres",
           "uncovered": "Tilsagnet angiver ikke kravets værdi ({asked}); skal kontrolleres",
           "no_source": "Ingen kilde dokumenterer tilsagnet; skal kontrolleres",
           "left_out": "Et punkt fra kildelisten, som tabellen udelod; skal kontrolleres",
           "conflict": "Rækken modsiger sig selv (opfyldt, men en anden celle angiver intet "
                       "tilsagn); skal kontrolleres",
           "shared": "En anden rækkes tilsagn angiver det: »{said}«; skal kontrolleres",
           "missed": "Tilsagnet opfylder ikke kravets værdi ({asked}); skal kontrolleres",
           "invented": "Begrundelsen angiver en værdi, som kravets række ikke indeholder "
                       "({said}); skal kontrolleres",
           "verdict": "Begrundelsen modsiger status; skal kontrolleres",
           "slipped": "Den citerede tekst hører til et andet krav; skal kontrolleres",
           "count": "{count} poster opfylder betingelserne ({said}), kravet kræver "
                    "{asked}; skal kontrolleres",
           "unsourced": "En regel tillader kun én kilde til det (»{rule}«), og de valgte "
                        "filer indeholder ingen; skal kontrolleres",
           "excepted": "En undtagelse i tilbuddet indskrænker det (»{rule}«): ikke helt i "
                       "tilbudsprisen; skal kontrolleres",
           "answer": "{status}; skal kontrolleres",
           "met": "Opfyldt",
           "computed": "Tilsagnet ({said}) opfylder kravet ({asked}), beregnet af systemet",
           "tally": "Vurderingerne i matricen »{table}«, talt ud fra dens rækker: {items}",
           "cols": ("punkt", "krav", "tilsagn", "status", "begrundelse"),
           "listed": "Opført som afvigelse i »{table}«",
           "checklist": "Indsendelses-tjekliste"},
}
_LANG_NAMES = {"hungarian": "hu", "german": "de", "danish": "da"}


def fold(text):
    """Lower case without accents (ő -> o)."""
    text = unicodedata.normalize("NFKD", str(text if text is not None else ""))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _lang(value):
    text = str(value or "").strip().lower()
    return text if text in TEXT else _LANG_NAMES.get(text, "")


def _value_lang(value):
    """The language a "met" value is worded in, when its word tells; None otherwise."""
    first = (_WORD.findall(fold(value)) or [""])[0]
    for stems, words, code in ((("teljesul", "teljesit", "megfelel", "igazol"), ("igen",), "hu"),
                               (("erfull", "beleg", "nachweis", "verifiz"), ("ja",), "de"),
                               (("opfyld", "dokumenter"), (), "da"),
                               ((), ("met", "fulfilled", "compliant", "complies", "yes",
                                     "verified", "verifiable"), "")):
        if (stems and first.startswith(stems)) or first in words:
            return code
    return None


def _header(name, label):
    # a header written as one word ("StandardErtek", "ElteresErtekelese"; UC20 .52) reads
    # as its words
    text = _CAMEL.sub(" ", "%s %s" % (name, label or ""))
    return " ".join(_WORD.findall(fold(text).replace("_", " ")))


def _has(header, stems):
    words = header.split()
    return any(word.startswith(stem) if len(stem) > 2 else word == stem
               for word in words for stem in stems)


def _verdict_words(value):
    """The words of a status, without a phrase calling its item optional ("Igen, 4 óra
    oktatás (nem kötelező kérdés)": no negation of the verdict, 42/3 UC20 .59 K14) and
    without a leading word that only adds to it (50/9, UC20: "szintén teljesül")."""
    text = _OPTIONAL.sub(" ", fold(value))
    words = _WORD.findall(text)
    while len(words) > 1 and words[0] in _FILLER_WORDS:
        words = words[1:]
    return words


def _is_met(value, yes):
    words = _verdict_words(value)
    if words and " ".join(words).startswith(_NO_DEVIATION):
        return True
    if not words or any(word in _NEGATIVE for word in words):
        return False
    first = words[0]
    return (first.startswith(_MET_STEMS) or first in _MET_WORDS
            or (yes and first in _YES_WORDS))


def _verdict(value, yes):
    words = _WORD.findall(fold(value))
    while len(words) > 1 and words[0] in _FILLER_WORDS:
        words = words[1:]
    if not words:
        return False
    first = words[0]
    return first in _VERDICT_WORDS or first.startswith(_VERDICT_STEMS) or _is_met(value, yes)


def _empty(value):
    text = fold(value).strip().strip(".:;,()[]\"'").strip()
    if text in _NONE_VALUES or text in ("\u2013", "\u2014"):
        return True
    return text.startswith(_NONE_PREFIXES)


def _subjects(text):
    """The words of a cell that name its subject: content words, acronyms and
    designations ("IP68")."""
    raw = str(text if text is not None else "")
    found = {fold(token) for token in _LETTERS.findall(raw)
             if 3 <= len(token) <= 6 and token.isupper()}
    found |= {fold(token) for token in _DESIGNATION.findall(raw)}
    for word in _WORD.findall(fold(raw)):
        if (len(word) < MIN_WORD or not word.isalpha() or word.startswith(_GENERIC)
                or word in _UNIT_OF or word in _NUMBER_WORDS):
            continue
        found.add(word)
    return found


def _unit(word):
    if not word:
        return None
    if word == "%" or word in _UNIT_OF:
        return "%" if word == "%" else _UNIT_OF[word]
    if len(word) >= MIN_WORD and not word.startswith(_GENERIC):
        return "~" + word[:STEM]     # a count of things: 50 licences
    return None


def _figures(text):
    """The figures of a cell with their units: {(value, unit)}; years count as months and
    weeks as days (3 years keeps "36 months"). A standard's number ("ISO 9001",
    "9001:2015") is no figure."""
    folded = fold(text)
    found = set()
    for match in _NUMBER.finditer(folded):
        whole, decimals, word = match.groups()
        unit = _unit(word)
        if unit and not _STANDARD.search(folded[:match.start()]):
            value = re.sub(r"\D", "", whole) + ("." + decimals if decimals else "")
            found.add(_scaled(float(value), unit))
    tokens = _WORD.findall(folded)
    for before, word, after in zip([""] + tokens, tokens, tokens[1:]):
        # a number word after a figure is its unit ("6 hét szállítási": weeks, not seven)
        unit = _unit(after) if word in _NUMBER_WORDS and not before.isdigit() else None
        if unit and not (unit.startswith("~") and after in _NUMBER_WORDS):
            found.add(_scaled(float(_NUMBER_WORDS[word]), unit))
    return found


def _scaled(value, unit):
    if unit == "y":
        return value * 12, "mo"
    if unit == "w":
        return value * 7, "d"
    return value, unit


def _figure_labels(text, units):
    """The requirement's own wording of its figures of `units` ("99,5%")."""
    raw = str(text if text is not None else "")
    folded = fold(raw)
    labels = []
    for match in _NUMBER.finditer(folded):
        whole, decimals, word = match.groups()
        unit = _unit(word)
        value = re.sub(r"\D", "", whole) + ("." + decimals if decimals else "")
        if unit and _scaled(float(value), unit)[1] in units:
            label = raw[match.start():match.end()] if len(raw) == len(folded) \
                else match.group(0)
            labels.append(label.strip())
    return ", ".join(dict.fromkeys(labels))


def _bound(text):
    """"ge" or "le" when the requirement says "at least" or "at most"; None otherwise."""
    folded = fold(text)
    tokens = set(_BOUND_TOKEN.findall(folded))
    at_least = bool(tokens.intersection(_AT_LEAST)) or "at least" in folded \
        or bool(_MIN_FIGURE.search(folded))
    at_most = bool(tokens.intersection(_AT_MOST)) or "at most" in folded \
        or bool(_MAX_FIGURE.search(folded))
    if at_least != at_most:
        return "ge" if at_least else "le"
    return None


def _figure_check(asked_text, said_text):
    """"deviation" when the commitment's figure misses the requirement's bound,
    "figures" when figures of one unit differ and no bound is known; None otherwise."""
    said = _figures(said_text)
    bound = _bound(asked_text)
    tokens = set(_BOUND_TOKEN.findall(fold(asked_text)))
    # "85 db 8 héten belül": "within" bounds the period; more pieces are no deviation
    within = bound == "le" and tokens & set(_AT_MOST) <= set(_WITHIN) \
        and not _MAX_FIGURE.search(fold(asked_text)) and "at most" not in fold(asked_text)
    found = None
    for value, unit in _figures(asked_text):
        offered = [figure for figure, kind in said if kind == unit]
        if not offered:
            continue
        counted = unit == "count" or unit.startswith("~")
        rule = ("ge" if within and counted else bound) or _UNIT_BOUND.get(unit) \
            or (unit.startswith("~") and "ge") or None
        if rule == "ge":
            kept = any(figure >= value - EPSILON for figure in offered)
        elif rule == "le":
            kept = any(figure <= value + EPSILON for figure in offered)
        else:
            kept = any(abs(figure - value) <= EPSILON for figure in offered)
        if not kept:
            if rule:
                return "deviation"
            found = "figures"
    return found


# 42/3: the units whose bound the engine compares itself (a percent may be a tolerance,
# "±0,3%", and a price is the approved calculation's: the model's verdict stands there).
_KEPT_UNITS = ("count", "h", "min", "d", "mo")
_PARTIAL_VALUES = ("reszben", "reszleges", "partial", "partly", "teilweise", "delvis")
_COORDINATED = re.compile(r"\b((?:[a-z]+\s*,\s*)*[a-z]+)\s+(?:es|and|und|og|valamint|illetve)"
                          r"\s+([a-z]+)(?:\s+([a-z]+))?")
# Words of a commitment that narrow it (an exception, a condition, a negation).
_NARROWING = ("nem", "not", "nicht", "ikke", "kiveve", "kivetel", "except", "excluding",
              "ausser", "ausgenommen", "undtagen", "csak", "kizarolag", "only", "nur", "kun",
              "felar", "kulon", "separately", "gesondert", "separat")


def _figure_rule(asked_text, unit):
    """"ge", "le" or None: the direction a commitment's figure of `unit` keeps the
    requirement in (see _figure_check)."""
    folded = fold(asked_text)
    bound = _bound(asked_text)
    tokens = set(_BOUND_TOKEN.findall(folded))
    within = bound == "le" and tokens & set(_AT_MOST) <= set(_WITHIN) \
        and not _MAX_FIGURE.search(folded) and "at most" not in folded
    counted = unit == "count" or unit.startswith("~")
    return ("ge" if within and counted else bound) or _UNIT_BOUND.get(unit)


def _kept_figures(asked_text, said_text, told):
    """(said, asked) labels when the requirement's figures (a period at least one, a count
    or a period beside it) each have a figure of their unit in the commitment and every
    figure of those units in the commitment and the reasoning (`told`) keeps the
    requirement's bound ("100 db-ig 6 hét" for "85 db 8 héten belül"); None otherwise: a
    range, a percent, a price or a figure without a known bound is the model's to judge."""
    asked = _figures(asked_text)
    units = {unit for _, unit in asked}
    if not asked or not units <= set(_KEPT_UNITS) or units == {"count"} or \
            len(units) != len(asked) or _ranges(asked_text) or _ranges(said_text):
        return None
    said = _figures(said_text)
    if not said or {unit for _, unit in said} - units or \
            {unit for _, unit in _figures(told)} - units:
        return None
    for value, unit in asked:
        rule = _figure_rule(asked_text, unit)
        offered = [figure for figure, kind in said if kind == unit]
        stated = offered + [figure for figure, kind in _figures(told) if kind == unit]
        if rule not in ("ge", "le") or not offered:
            return None
        if not all(figure >= value - EPSILON if rule == "ge" else figure <= value + EPSILON
                   for figure in stated):
            return None
    return (_figure_labels(said_text, units), _figure_labels(asked_text, units))


def _coordinated(text):
    """The coordinated lists of a text ("magyar, angol és német nyelven"): [(items, noun)],
    items the list's words, noun the word after it."""
    found = []
    for match in _COORDINATED.finditer(fold(text)):
        items = [word for word in re.split(r"\s*,\s*", match.group(1))
                 if word] + [match.group(2)]
        items = [item.split()[-1] for item in items]
        found.append((items, match.group(3) or ""))
    return found


def _kept_items(asked_text, said_text):
    """(said, asked) when the requirement asks for a list of items ("Magyar és angol nyelvű
    felület") and a list of the commitment names each of them, of the same noun, without
    a word that narrows it (AE5, UC14 KOV-04: three languages offered); None otherwise."""
    if _figures(asked_text) or _ranges(asked_text):
        return None
    words = set(_WORD.findall(fold(said_text)))
    if words & set(_NARROWING):
        return None
    for items, noun in _coordinated(asked_text):
        if len(items) < 2 or any(len(item) < MIN_WORD or item.startswith(_GENERIC)
                                 for item in items):
            continue
        for offered, other in _coordinated(said_text):
            if len(offered) < len(items) or not all(
                    any(_same(item, word) for word in offered) for item in items):
                continue
            if noun and other and not _same(noun, other):
                continue
            listed = set(items) | {noun}
            rest = {word for word in _subjects(asked_text)
                    if not any(_same(word, item) for item in listed)}
            said = _subjects(said_text)
            if rest and not _score(rest, said):
                continue
            return (", ".join(offered), ", ".join(items))
    return None


def _kept(asked_text, said_text, told=""):
    """42/3: (said, asked) when the commitment keeps the requirement by the engine's own
    comparison (_kept_figures, _kept_items); None otherwise."""
    return _kept_figures(asked_text, said_text, told) or _kept_items(asked_text, said_text)


def _covered(asked_text, said_text):
    """Every figure of the requirement has a figure of its unit in the commitment."""
    said = {unit for _, unit in _figures(said_text)}
    return all(unit in said for _, unit in _figures(asked_text))


def _measured(asked_text, said_text):
    """Every measured figure of the requirement (a percent, a period, a price; not a count,
    which the commitment may name in its own words) has a figure of its unit in the
    commitment."""
    said = {unit for _, unit in _figures(said_text)}
    return all(unit in said for _, unit in _figures(asked_text)
               if unit != "count" and not unit.startswith("~"))


_RANGE = re.compile(r"(?<![\w.,/-])([a-z]{1,3})?\s?(\d+(?:[.,]\d+)?)\s*(?:-|\u2013|\u2014|\.\.)"
                    r"\s*([a-z]{1,3})?\s?(\d+(?:[.,]\d+)?)(?![\w.,/-])(?:\s*([a-z%]+))?")


def _ranges(text):
    """The ranges of a cell: [(low, high, kind, label)] ("DN50-DN300": kind "dn", "4-20 mA":
    kind "ma"); a range without a prefix or unit is not one (a date, a page span)."""
    found = []
    for match in _RANGE.finditer(fold(text)):
        before, low, prefix, high, unit = match.groups()
        kind = before or prefix or (unit[:STEM] if unit and unit not in _NUMBER_WORDS
                                    else "")
        if not kind or (before and prefix and before != prefix):
            continue
        low, high = (float(value.replace(",", ".")) for value in (low, high))
        if low > high:
            continue
        found.append((low, high, kind, match.group(0).strip().upper()))
    return found


def _range_check(asked_text, said_texts):
    """(asked, said) labels when the evidence has ranges of the requirement's kind and
    none of them holds the requirement's range (DN100-DN400 against DN50-DN300)."""
    for low, high, kind, label in _ranges(asked_text):
        offered = [item for text in said_texts for item in _ranges(text) if item[2] == kind]
        if offered and not any(lo <= low + EPSILON and high <= hi + EPSILON
                               for lo, hi, _, _ in offered):
            return label, ", ".join(sorted({item[3] for item in offered}))
    return None


_RECORD_ID = re.compile(r"^[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*-\d{1,6}[A-Za-z]?$")


def _records(records):
    """The rows of the source registers, ready to be matched: [{text, ids, subjects,
    status}] (status: the folded values of the row's status columns)."""
    out = []
    for record in records or []:
        headers = [_header(name, "") for name in record.get("headers") or []]
        rows = [list(row) for row in record.get("rows") or []]
        if not headers or not rows:
            continue
        status = [index for index, header in enumerate(headers)
                  if _has(header, _STATUS_HEADERS)]
        subjects = [_subjects(" ".join(str(cell) for index, cell in enumerate(row)
                                       if index not in status and cell not in (None, "")))
                    for row in rows]
        counts = {}
        for found in subjects:
            for word in found:
                counts[word] = counts.get(word, 0) + 1
        common = {word for word, count in counts.items()
                  if len(rows) >= 3 and count * 2 > len(rows)}
        for row, found in zip(rows, subjects):
            cells = [str(cell).strip() for cell in row if cell not in (None, "")]
            out.append({"text": " ".join(cells),
                        "ids": {cell for cell in cells if _RECORD_ID.match(cell)},
                        "subjects": found - common,
                        "status": [str(row[index]).strip() for index in status
                                   if index < len(row) and row[index] not in (None, "")]})
    return out


def _unusable(record):
    return [value for value in record["status"]
            if any(word in fold(value) for word in _UNUSABLE_VALUES)]


def _record_check(asked, asked_text, row_text, records):
    """("status", value) when the register's record that backs the row may not back it
    (under renewal, withdrawn); ("range", asked, said) when the records on the
    requirement's subject cover a narrower range; None otherwise. A record backs the
    row when the row names its id, or else when it is on the requirement's subject."""
    if not records:
        return None
    named = set(re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", row_text))
    # the requirement's own row (the questionnaire is a source table too) backs nothing
    # (UC20 .52: K05's own "DN100–DN400" hid the certificate's DN50–DN300)
    own = fold(asked_text).strip()
    spans = {item[:3] for item in _ranges(asked_text)}

    def is_own(record):
        if own and own in fold(record["text"]):
            return True
        held = {item[:3] for item in _ranges(record["text"])}
        return bool(spans) and spans <= held and bool(asked) \
            and _score(asked, record["subjects"]) == len(asked)

    records = [record for record in records if not is_own(record)]
    cited = [record for record in records if record["ids"] & named]
    topical = [record for record in records
               if asked and record["subjects"] and _score(record["subjects"], asked) > 0]
    for record in cited:
        bad = _unusable(record)
        if bad:
            return ("status", bad[0])
    if not cited:
        dated = [record for record in topical if record["status"]]
        if dated and all(_unusable(record) for record in dated):
            return ("status", _unusable(dated[0])[0])
        # 38/2 (UC20 K07): the record of the requirement's own subject decides, not one
        # sharing a word with it ("tanúsítvány" / the certifier "Tanúsító Kft.")
        best = max((_score(record["subjects"], asked) for record in dated), default=0)
        top = [record for record in dated if _score(record["subjects"], asked) == best]
        if best >= 2 and all(_unusable(record) for record in top):
            return ("status", _unusable(top[0])[0])
    ranged = _range_check(asked_text, [record["text"] for record in cited + topical])
    if ranged:
        return ("range",) + ranged
    return None


def _group(word):
    for number, stems in enumerate(SYNONYMS):
        if word.startswith(stems):
            return number
    return None


# -- 36/2: the reasoning's own figures, its verdict, and counted requirements --

# Words before a figure that state it as the requirement's ("a követelmény 3 alkalom"),
# and after it ("3 alkalom helyett 2").
_ASKED_WORDS = ("kovetelm", "elvar", "kert", "kiiras", "eloir", "requir", "asked", "expected",
                "anforder", "verlangt", "gefordert", "erwart", "krav", "forvent")
_INSTEAD = ("helyett", "instead", "statt", "anstelle", "stedet")
_CLAUSE_BREAK = re.compile(r"[.;:!?()\[\]\u2013\u2014]|,\s|\s(?:es|and|und|og|de|but|aber|men"
                           r"|while|wahrend)\s")
_PLAIN_NUMBER = re.compile(r"(?<![\w.,\-])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d+))?"
                           r"(?![\d\w])")
_QUOTES = re.compile("[\"\u201e\u201c\u201d\u00bb\u00ab]")
_CHECK_NOTES = ("ellenorizendo", "to be checked", "zu prufen", "skal kontrolleres")
# The first word of a reasoning that gives its verdict ("Eltérés: 48 óra", "Teljesül").
_OPEN_OPENERS = ("elteres", "hiany", "hianyzik", "deviation", "missing", "abweichung", "fehlt",
                 "afvigelse", "mangler")
_MET_OPENERS = ("teljesul", "teljesult", "teljesitve", "megfelel", "igazolt", "met",
                "fulfilled", "compliant", "erfullt", "opfyldt", "belegt")
_NOT_MET = ("nem teljesul", "nem felel meg", "not met", "not fulfilled", "nicht erfullt",
            "ikke opfyldt")


def _value(whole, decimals):
    return float(re.sub(r"\D", "", whole) + ("." + decimals if decimals else ""))


def _bare_numbers(text):
    return {_value(whole, decimals) for whole, decimals in _PLAIN_NUMBER.findall(fold(text))}


def _claims(text):
    """The figures a text states as asked: [(value, unit, label, context)]; context
    "asked" after a requirement word of its clause ("a követelmény 3 alkalom") or before
    "helyett" ("3 alkalom helyett 2"), "bound" after a bound ("legalább 24 hüvelykes")."""
    return [item for item in _claims_all(text) if item[3]]


def _claims_all(text):
    """Every figure of a text: [(value, unit, label, context)], context None when it is
    not stated as asked (see _claims)."""
    raw = str(text if text is not None else "")
    folded = fold(raw)
    found = []
    for match in _NUMBER.finditer(folded):
        whole, decimals, word = match.groups()
        unit = _unit(word)
        before = folded[:match.start()]
        if not unit or _STANDARD.search(before):
            continue
        prior = _WORD.findall(_CLAUSE_BREAK.split(before)[-1])
        after = _WORD.findall(folded[match.end():])[:2]
        context = None
        if any(token.startswith(_ASKED_WORDS) for token in prior[-6:]) or \
                set(after) & set(_INSTEAD):
            context = "asked"
        elif set(prior[-2:]) & set(_AT_LEAST + _AT_MOST) or prior[-1:] in (["min"], ["max"]) \
                or before.rstrip().endswith(("\u2265", "\u2264", ">=", "<=")):
            context = "bound"
        value, unit = _scaled(_value(whole, decimals), unit)
        label = raw[match.start():match.end()] if len(raw) == len(folded) else match.group(0)
        found.append((value, unit, label.strip(), context))
    return found


def _traced(value, unit, figured, bare=""):
    """Whether a figure stands in `figured` (by its value and unit, or as the difference of
    two of its figures of the unit) or as a bare number in `bare` ("48")."""
    figures = _figures(figured)
    if (value, unit) in figures or value in _bare_numbers(bare):
        return True
    same = [figure for figure, kind in figures if kind == unit]
    return any(abs(abs(a - b) - value) < EPSILON for a in same for b in same)


def _opens(value):
    """"met" or "open": the verdict a reasoning opens with ("Eltérés: 48 óra", "Teljesül,
    ..."); None when it opens with none."""
    if not isinstance(value, str):
        return None
    words = _WORD.findall(fold(value))
    if not words:
        return None
    head = " ".join(words[:4])
    if head.startswith(_NO_DEVIATION):
        return "met"
    if words[0] in _OPEN_OPENERS or head.startswith(_NOT_MET):
        return "open"
    if words[0] in _MET_OPENERS and not (len(words) > 1 and words[1] in _NEGATIVE):
        return "met"
    return None


_COUNT_ASK = re.compile(r"(?<![\w.,\-])(\d+)\s*(?:db|darab|pcs|pieces|stk|stuck)?\.?\s+"
                        r"([a-z]{4,})")
_YEAR_SPAN = re.compile(r"(?<!\d)((?:19|20)\d{2})\s*(?:-|\u2013|\u2014|\.\.)\s*"
                        r"((?:19|20)\d{2})(?!\d)")
_PER_ITEM = re.compile(r"(?<![a-z])(?:egyenkent|darabonkent|tetelenkent|kulon-kulon|each|"
                       r"apiece|jeweils|je|hver)\b\D{0,30}?(\d+(?:[.,]\d+)?)\s*"
                       r"(?:db|darab|pcs|stk|stuck)?\.?\s*([a-z]{3,})?")
_ONLY = ("csak", "kizarolag", "only", "solely", "nur", "ausschliesslich", "kun",
         "udelukkende")
_FLAGS = {"igen": True, "yes": True, "ja": True, "true": True, "nem": False, "no": False,
          "nein": False, "nej": False, "false": False}


def _flag(value):
    words = _WORD.findall(fold(value))
    return _FLAGS.get(words[0]) if words else None


def _cell_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    found = _bare_numbers(str(value or "").replace("+", " "))
    return found.pop() if len(found) == 1 else None


def _ruled(header, asked, texts):
    """Whether the requirement, or a rule line of the documents ("csak közölhető=igen
    referencia"), names a register's yes/no column by its header's word."""
    words = [word for word in header.split() if len(word) >= 5 and word.isalpha()]
    if any(word in asked for word in words):
        return True
    for _, text in texts or ():
        for line in str(text or "").splitlines():
            if line.count("|") >= 2 or line.count(",") + line.count(";") >= 3:
                continue    # a table's row, not a rule
            folded = fold(line)
            if any(word in folded for word in words) and \
                    set(_WORD.findall(folded)) & set(_ONLY):
                return True
    return False


def _qualifying(record, noun, asked, texts):
    """The ids of a register's rows that meet the requirement's conditions, when the
    register holds the items it counts (its ids' prefix starts the noun: REF-09 for
    "referencia", or its name holds the noun) and at least one condition applies: the
    year span ("2021-2026"), a per-item minimum ("egyenként legalább 50 db mérő", on the
    column its header names) and a yes/no column a rule makes a condition ("csak
    közölhető=igen"); None otherwise."""
    headers = [_header(name, "") for name in record.get("headers") or []]
    rows = [list(row) for row in record.get("rows") or []]
    if not headers or not rows:
        return None

    def column(position):
        return [row[position] if position < len(row) else None for row in rows]

    def filled(position):
        return [value for value in column(position) if value not in (None, "")]

    key = next((position for position in range(len(headers)) if filled(position) and all(
        isinstance(value, str) and _RECORD_ID.match(value.strip())
        for value in filled(position))), None)
    if key is None:
        return None
    prefixes = {fold(value).strip().split("-")[0] for value in filled(key)}
    name = fold(record.get("name") or "")
    if not (any(len(prefix) >= 3 and noun.startswith(prefix) for prefix in prefixes)
            or noun[:5] in name):
        return None
    keep = [True] * len(rows)
    applied = 0
    span = _YEAR_SPAN.search(asked)
    if span:
        low, high = sorted(int(year) for year in span.groups())
        year = next((position for position in range(len(headers)) if position != key
                     and filled(position) and all(
                         _cell_number(value) is not None
                         and 1900 <= _cell_number(value) <= 2100
                         and float(_cell_number(value)).is_integer()
                         for value in filled(position))), None)
        if year is not None:
            applied += 1
            for number, value in enumerate(column(year)):
                found = _cell_number(value)
                keep[number] &= found is not None and low <= found <= high
    per = _PER_ITEM.search(asked)
    if per and per.group(2):
        least, stem = float(per.group(1).replace(",", ".")), per.group(2)[:4]
        measure = next((position for position, header in enumerate(headers)
                        if position != key and stem in header.replace(" ", "")
                        and filled(position) and all(_cell_number(value) is not None
                                                     for value in filled(position))), None)
        if measure is not None:
            applied += 1
            for number, value in enumerate(column(measure)):
                found = _cell_number(value)
                keep[number] &= found is not None and found >= least
    for position, header in enumerate(headers):
        flags = [_flag(value) for value in filled(position)]
        if position == key or not flags or None in flags or not _ruled(header, asked, texts):
            continue
        applied += 1
        for number, value in enumerate(column(position)):
            keep[number] &= _flag(value) is True
    if not applied:
        return None
    return [str(rows[number][key]).strip() for number in range(len(rows)) if keep[number]]


def _counted(asked_text, records, texts):
    """36/2 (UC20 K10): (count, asked, ids) when the requirement asks for a number of a
    register's items ("3 db referencia ... (2021-2026), egyenként legalább 50 db mérő")
    and fewer of its rows meet the conditions; None otherwise. The count is the engine's,
    not the model's verdict."""
    raw = str(asked_text or "")
    folded = fold(raw)
    for match in _COUNT_ASK.finditer(folded):
        wanted, noun = int(match.group(1)), match.group(2)
        if noun in _UNIT_OF or noun in _NUMBER_WORDS or noun.startswith(_GENERIC):
            continue
        for record in records or []:
            ids = _qualifying(record, noun, folded, texts)
            if ids is None:
                continue
            if len(ids) >= wanted:
                return None
            label = raw[match.start():match.end()] if len(raw) == len(folded) \
                else match.group(0)
            return len(ids), label.strip(), ", ".join(ids) or "-"
    return None


def _code_text(code, records):
    """The text of the source registers' rows that hold the item's code as a cell (the
    questionnaire's row of K13: its expected evidence, "jóváhagyott árkalkuláció")."""
    if not code:
        return ""
    found = []
    for record in records or []:
        for row in record.get("rows") or []:
            cells = [str(cell).strip() for cell in row if cell not in (None, "")]
            if code in cells:
                found.append(" ".join(cells))
    return " ".join(found)


def _unsourced(asked_text, code, records, texts):
    """38/2 (UC20 K13): the rule line ("Ár kizárólag a ... jóváhagyott, aktuális ajánlati
    árkalkulációból adható meg.") when a rule of the documents allows only one source for
    the requirement, its expected evidence (the requirement's text, or its row of a
    register: "jóváhagyott árkalkuláció") names that source by at least two words, and no
    selected file or register is named by any of them; None otherwise."""
    if not texts:
        return None
    asked = _subjects(" ".join((str(asked_text or ""), _code_text(code, records))))
    if len(asked) < 2:
        return None
    names = " ".join([fold(os.path.basename(str(path or ""))) for path, _ in texts]
                     + [fold(record.get("name") or "") for record in records or []])
    for _, text in texts:
        for line in str(text or "").splitlines():
            if line.count("|") >= 2 or line.count(",") + line.count(";") >= 3:
                continue    # a table's row, not a rule
            folded = fold(line)
            if not set(_WORD.findall(folded)) & set(_ONLY):
                continue
            rule = _subjects(line)
            shared = []
            for word in asked:
                match = next((other for other in rule if _same(word, other)), None)
                if match is not None:
                    shared.append(os.path.commonprefix((word, match)))
            if len(shared) >= 2 and not any(len(stem) >= PREFIX and stem in names
                                            for stem in shared):
                return re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
    return None


# 40/5 (UC14 .57, KOV-03): a requirement asked "in the offer's price" whose subject an
# exception of the offer bills apart ("külön megrendelés alapján ... kerül számlázásra")
# deviates: the exception narrows it (the rules: "eltérés ... vagy kivétel szűkíti").
_IN_PRICE = re.compile(r"\b(?:ajanlati )?arban\b|\bin the (?:offer(?:ed)? )?price\b|"
                       r"\bincluded in the price\b|\bim (?:angebots)?preis\b|"
                       r"\bi (?:tilbuds)?prisen\b")
_BILLED_APART = re.compile(r"\bkulon (?:megrendel|dij|szamlaz|aron|arert|felar)|\bkulon\w* "
                           r"szamlaz|\bfelar|\bseparately (?:ordered|invoiced|charged|billed|"
                           r"priced)|\bnot included in the price\b|\bextra charge|"
                           r"\bgesondert (?:berechnet|in rechnung|bestellt)|\baufpreis|"
                           r"\bsepar(?:at|ately) (?:faktur|bestil|afregn)")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)]|#+)\s")


def _clauses(text):
    """The paragraphs and list items of a document, their wrapped lines joined."""
    found, current = [], []
    for line in str(text or "").splitlines():
        if not line.strip() or _LIST_ITEM.match(line):
            if current:
                found.append(" ".join(current))
            current = [line.strip()] if line.strip() else []
        else:
            current.append(line.strip())
    if current:
        found.append(" ".join(current))
    return found


def _excepted(asked_text, texts):
    """40/5: the clause of the documents that bills apart the subject of a requirement
    asked in the offer's price (it shares two of the requirement's subjects); None
    otherwise."""
    if not texts or not _IN_PRICE.search(fold(asked_text)):
        return None
    asked = {word for word in _subjects(asked_text) if not _IN_PRICE.search(word)}
    if len(asked) < 2:
        return None
    for _, text in texts:
        for clause in _clauses(text):
            if clause.count("|") >= 2 or not _BILLED_APART.search(fold(clause)):
                continue
            said = _subjects(clause)
            shared = [word for word in asked if any(_same(word, other) for other in said)]
            if len(shared) >= 2:
                clause = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s*", "", clause).replace("**", "")
                return clause.strip()[:300]
    return None


def _same(a, b):
    if a == b:
        return True
    if not (a.isalpha() and b.isalpha()):
        return False    # a designation matches only itself (IP68, not IP65)
    group = _group(a)
    if group is not None and group == _group(b):
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= STEM and short in long_:
        return True
    return len(os.path.commonprefix((a, b))) >= max(PREFIX, len(short) - SUFFIX)


def _score(said, asked):
    return sum(1 for a in said if any(_same(a, b) for b in asked))


def _id_like(values):
    texts = [str(value).strip() for value in values if value not in (None, "")]
    return bool(texts) and all(len(text) <= 12 and " " not in text.strip() for text in texts)


def _mean_length(values):
    texts = [str(value).strip() for value in values if value not in (None, "")]
    return sum(len(text) for text in texts) / len(texts) if texts else 0


def _met_wording(values, yes, fallback, lower):
    """The column's own shortest "met" value (42/3), else the fallback; an inline verdict
    ("Igen, IP68 védettség") gives its first part ("Igen")."""
    found = sorted((value.split("(")[0].split(":")[0].split(",")[0].strip()
                    for value in values if isinstance(value, str) and _is_met(value, yes)),
                   key=len)
    if found and found[0] and len(found[0].split()) <= 3:
        return found[0]
    return fallback.lower() if lower else fallback


_DEVIATION_CLAUSE = re.compile(r"\s*(?:[\u2013\u2014;]|\s-)\s*(?:ELT[EÉ]R[EÉ]S|elt[eé]r[eé]s|"
                               r"Deviation|deviation|DEVIATION|Abweichung|ABWEICHUNG|"
                               r"Afvigelse|AFVIGELSE)\b.*$", re.S)


def _without_deviation(value):
    """A commitment without the deviation the model appended to it ("6 hét 100 db-ig –
    ELTÉRÉS: az elvárt 8 hét"), 42/3."""
    text = _DEVIATION_CLAUSE.sub("", str(value or "")).strip()
    return text or str(value or "")


def _wording(values, stems, fallback, lower):
    """The column's own wording of a status (its shortest value of the stem, without a
    qualifier in brackets: not "Nem igazolt (marketingállítás)"), else the fallback."""
    found = sorted((value.split("(")[0].strip() for value in values
                    if isinstance(value, str) and fold(value).strip().startswith(stems)),
                   key=len)
    if found and found[0] and len(found[0].split()) <= 3:
        return found[0]
    return fallback.lower() if lower else fallback


def _status(columns, headers, values):
    """(column, yes): the status column, by its header or else by its values."""
    found = []
    for position, column in enumerate(columns):
        texts = [value for value in values[column] if isinstance(value, str) and value.strip()]
        if not texts:
            continue
        named = _has(headers[column], _STATUS_HEADERS)
        # 40/4 (UC16 .57): a column of whether the row was checked ("HR-ellenőrzés
        # állapota": ellenőrzött / ellenőrizetlen) is no verdict on the requirement
        if named and _has(headers[column], _CHECK_HEADERS) and \
                not _has(headers[column], _VERDICT_HEADERS):
            continue
        # a deviation column ("Eltérés": "nincs eltérés" / "eltérés: 48 óra") rates the
        # row too, after a status column of its own
        deviating = not named and _has(headers[column], _DEVIATION_VALUES)
        yes = named and _has(headers[column], _YES_HEADERS)
        # 36/2 (UC14 .53): a status column by its header holds no "met" when the model
        # judged every item a deviation, and is the status column all the same
        if not named and not any(_is_met(value, yes) for value in texts):
            continue
        if sum(1 for value in texts if _verdict(value, yes)) < VERDICT_SHARE * len(texts):
            continue
        if not (named or deviating) and _mean_length(texts) > STATUS_LENGTH:
            continue
        found.append((not named, not deviating, position, column, yes))
    if not found:
        return None
    _, _, _, column, yes = min(found)
    return column, yes


def _inline_status(columns, headers, values):
    """(column, True): no status column, but a commitment or answer column whose cells
    open with their verdict ("Igen, IP68 védelem", "ELTÉRÉS: ±0,5%"; UC20 .51)."""
    for column in columns:
        if not (_has(headers[column], _COMMITMENT_HEADERS)
                or _has(headers[column], _ANSWER_HEADERS)):
            continue
        texts = [value for value in values[column] if isinstance(value, str) and value.strip()]
        if (texts and any(_is_met(value, True) for value in texts)
                and sum(1 for value in texts if _verdict(value, True))
                >= VERDICT_SHARE * len(texts)
                and _mean_length(texts) > STATUS_LENGTH / 2):
            return column, True
    return None


def _content(value):
    """An inline verdict's cell without its verdict: "Igen, IP68" -> "IP68"."""
    return re.sub(r"^\W*\w+[\s,.:;!\-\u2013\u2014]*", "", str(value or ""), count=1).strip()


def _roles(columns, labels, rows):
    headers = {column: _header(column, labels.get(column)) for column in columns}
    values = {column: [row[i] for row in rows] for i, column in enumerate(columns)}
    status = _status(columns, headers, values)
    inline = status is None
    if inline:
        status = _inline_status(columns, headers, values)
    if status is None:
        return None
    status_column, yes = status
    others = [column for column in columns if column != status_column]

    def has(column, stems):
        return _has(headers[column], stems)

    def valued(column, stems):
        return has(column, stems) and has(column, _VALUE_HEADERS)

    requirement = [column for column in others
                   if (has(column, _REQUIREMENT_HEADERS) or valued(column, _EXPECTED_HEADERS))
                   and not has(column, _ID_HEADERS)
                   and not has(column, _COMMITMENT_HEADERS)
                   and not _id_like(values[column])]
    commitment = [column for column in others
                  if (has(column, _COMMITMENT_HEADERS) or has(column, _COMMITMENT_WEAK)
                      or valued(column, _STANDARD_HEADERS))
                  and column not in requirement and not has(column, _ID_HEADERS)
                  and not has(column, _SOURCE_HEADERS) and not has(column, _OWNER_HEADERS)]
    if inline:
        commitment = [status_column] + commitment
    source = [column for column in others
              if has(column, _SOURCE_HEADERS) and column not in requirement]
    reasons = [column for column in others
               if has(column, _REASON_HEADERS)
               and column not in requirement + commitment + source]
    if not commitment and source:
        # the model's own header ("Allaszas" for "Vállalás", .51): the text column just
        # before the source is the commitment, the longest one before it the requirement
        # (the description, not its area: "Eszközök")
        texts = [column for column in columns[:columns.index(source[0])]
                 if column in others and column not in reasons
                 and not has(column, _NOTE_HEADERS) and not has(column, _ID_HEADERS)
                 and not _id_like(values[column])
                 and _mean_length(values[column]) >= TEXT_LENGTH]
        if len(texts) >= 2 and texts[-1] not in requirement:
            commitment = texts[-1:]
            requirement = requirement or [max(
                texts[:-1], key=lambda column: _mean_length(values[column]))]
    if not commitment and not source and reasons:
        # the reasoning is the row's only evidence ("Állapot", "Indoklás"; UC14 .52): it
        # names the commitment it read, so it is the one checked and paired
        commitment, reasons = reasons[:1], reasons[1:]
    if all(valued(column, _EXPECTED_HEADERS) for column in requirement):
        # a questionnaire: its question is the requirement ("Kérdés", not "KérdésAzon"),
        # with its expected value ("Elvárt érték": "24 órán belül")
        requirement = [column for column in others
                       if has(column, _QUESTION_HEADERS) and not has(column, _ID_HEADERS)
                       and column not in commitment + source + reasons + requirement
                       and not _id_like(values[column])
                       and _mean_length(values[column]) >= TEXT_LENGTH][:1] + requirement
    if not requirement and commitment:
        # "Megnevezés", "Leírás": the longest text column before the commitment (not
        # its area, "Eszközök")
        first = columns.index(commitment[0])
        texts = [column for column in columns[:first]
                 if column in others and column not in source + reasons
                 and not has(column, _NOTE_HEADERS) and not has(column, _ID_HEADERS)
                 and not _id_like(values[column])
                 and _mean_length(values[column]) >= TEXT_LENGTH]
        requirement = [max(texts, key=lambda column: _mean_length(values[column]))] \
            if texts else []
    if not requirement or not (commitment or source or reasons):
        return None
    ids = [column for column in others
           if column not in requirement + commitment + source + reasons
           and (has(column, _ID_HEADERS) or _id_like(values[column]))][:1]
    return {"status": status_column, "yes": yes, "requirement": requirement,
            "commitment": commitment, "source": source, "reasons": reasons, "ids": ids,
            "headers": headers, "others": others, "inline": inline}


def row_roles(columns, labels, rows):
    """The roles of a matrix's columns ({status, requirement, commitment, source, reasons,
    ids, inline}), None when the table is not a compliance matrix."""
    roles = _roles(columns, labels or {}, rows)
    if roles is None:
        return None
    return {key: roles[key] for key in ("status", "requirement", "commitment", "source",
                                        "reasons", "ids", "inline")}


def reshaped(before, after):
    """39/2 (UC20 .56): why a correction of a compliance matrix may not replace it, None
    when it may. `before`, `after`: {columns, labels, rows}. The reviewer wrote the matrix
    again by the order of its rows: the status column was gone, the guard saw no matrix,
    and K07 held K05's "MID B+D". A matrix keeps its status column, its columns and the
    rows of every code it held; a table that is no matrix is not judged."""
    if _roles(before["columns"], before.get("labels") or {}, before["rows"]) is None:
        return None
    labels = after.get("labels") or {}
    if _roles(after["columns"], labels, after["rows"]) is None:
        return "the compliance matrix lost its status column: keep every column and " \
            "correct only the rows that break the check"
    if len(after["columns"]) < len(before["columns"]):
        return "the compliance matrix lost %d of its %d columns" % (
            len(before["columns"]) - len(after["columns"]), len(before["columns"]))
    held = _keys(before["columns"], before["rows"])
    if held:
        kept = _keys(after["columns"], after["rows"])
        lost = sorted(set(held[1].values()) - set(kept[1].values() if kept else ()))
        if lost:
            return "the compliance matrix lost the rows of %s: keep a row for every item, " \
                "joined on its code" % ", ".join(lost)
    return None


def review(columns, labels, rows, lang="", records=None, texts=None, strict=()):
    """The corrections of a result table: [{row, column, old, new, reason, requirement,
    cells, moved_from}] (row: the index in `rows`; cells: the row's other corrected cells,
    [{column, old, new}]; moved_from: the row whose commitment was moved here), or []
    when the table is not a compliance matrix or every "met" status is backed.
    `labels`: {column: header} (the result's column labels). `records`: the source
    registers, [{headers, rows, name}]: a "met" row whose record may not back it (a
    certificate under renewal) or covers a narrower range than the requirement is
    corrected too, and so is one asking for more of a register's items than meet its
    conditions (count). `texts`: the documents, [(path, text)]: their rule lines and
    figures.

    36/2: a row (whatever its status) whose reasoning states a figure as the requirement's
    that its requirement row does not give, or whose requirement holds a figure its
    register record does not (invented); one whose reasoning opens with the opposite
    verdict (verdict); one quoting a text that stands in another row too and shares no
    subject with its requirement (slipped): "Not verified", to be checked; an invented
    figure beside a deviation the requirement's own figures show keeps the deviation.
    `strict`: the indexes of rows whose reasoning is checked whatever their open status
    ("Not verified" too; 37/1: a row the model wrote again)."""
    roles = _roles(columns, labels or {}, rows)
    if roles is None:
        return []
    index = {column: i for i, column in enumerate(columns)}
    status_column, yes = roles["status"], roles["yes"]
    requirement, commitment = roles["requirement"], roles["commitment"]
    source, reasons, headers = roles["source"], roles["reasons"], roles["headers"]
    registers = _records(records)
    inline = roles["inline"]

    def joined(row, which):
        return " ".join(_content(row[index[column]]) if inline and column == status_column
                        else str(row[index[column]]) for column in which
                        if row[index[column]] not in (None, ""))

    terms = []
    for row in rows:
        asked_text, said_text = joined(row, requirement), joined(row, commitment)
        asked, said = _subjects(asked_text), _subjects(said_text)
        own = bool(asked and said) and _score(said, asked) > 0
        if asked and said and not own and source:
            # 42/3 (UC20 .59 K11, K14): a commitment of figures only ("6 hét 100 db-ig",
            # "1 alkalom 4 óra") whose source cell names the subject and holds its figures
            # ("Szállítási határidő | 100 db-ig 6 hét") is its own requirement's
            cited = joined(row, source)
            figures, held = set(_figures(said_text)), set(_figures(cited))
            own = bool(figures & held) and figures <= held | set(_figures(asked_text)) and \
                _score(_subjects(cited), asked) > 0
        if asked and said and not own and all(
                word.startswith(_REQUIREMENT_WORDS) for word in said) and \
                _covered(asked_text, said_text):
            # 42/3 (UC20 .59 run: "standard 6 hét (100 db-ig), a kérdés 8 hét/85 db-ot
            # kér"): a commitment naming no subject but the requirement itself ("a kérdés")
            # whose figures cover the requirement's units is its own requirement's
            own = True
        terms.append({"asked_text": asked_text, "said_text": said_text, "asked": asked,
                      "said": said, "own": own,
                      "empty": all(_empty(row[index[column]]) for column in commitment)})

    def denied(row):
        """Another cell of the row says there is no commitment or it is not verified."""
        for column in roles["others"]:
            if column in requirement + roles["ids"]:
                continue
            text = fold(row[index[column]]).strip() if isinstance(row[index[column]], str) \
                else ""
            words = _WORD.findall(text)
            if not words:
                continue
            if (words[0] in ("hiany", "missing", "fehlt", "mangler")
                    or text.startswith(_UNVERIFIED_VALUES)
                    or any(phrase in text for phrase in _DENIAL_VALUES)):
                return True
        return False

    explain = reasons + [column for column in commitment if column not in reasons
                         and _has(headers[column], _REASON_HEADERS)]
    evidence = []

    def source_figures():
        if not evidence:
            found = set()
            for _, text in texts or ():
                for line in str(text or "").splitlines():
                    found |= _figures(line)
            evidence.append(found)
        return evidence[0]

    def invented(number, row):
        """The labels of the figures the row's reasoning states as asked that its own
        cells do not give (a bound's may stand in the documents: a commitment's
        "legalább"), and of its requirement's figures its register record does not."""
        own = [column for column in columns if column not in explain]
        figured = " ".join(str(row[index[column]]) for column in own
                           if row[index[column]] not in (None, ""))
        bare = joined(row, [column for column in requirement + commitment
                            if column not in explain])
        found = []
        for column in explain:
            for value, unit, label, context in _claims(row[index[column]]):
                if _traced(value, unit, figured, bare) or (
                        context == "bound" and (value, unit) in source_figures()):
                    continue
                if label not in found:
                    found.append(label)
            # 38/1 (UC14 .54): a condition stated as the requirement that its row does not
            # name ("a követelmény hazai szerverhelyszín"); a cell no role took may hold the
            # requirement the roles missed
            taken = set(explain + requirement + commitment + roles["source"] + roles["ids"])
            stated = " ".join([terms[number]["asked_text"], joined(
                row, [other for other in roles["others"] if other not in taken])])
            for label in requirement_register.unstated(row[index[column]], stated):
                if label not in found:
                    found.append(label)
        code = joined(row, roles["ids"]).strip()
        held = [record for record in registers if code and code in record["ids"]]
        asked_text = terms[number]["asked_text"]
        if held and any(_score(terms[number]["asked"], record["subjects"]) for record in held):
            text = " ".join(record["text"] for record in held)
            for value, unit, label, _ in _claims_all(asked_text):
                if not _traced(value, unit, text, text) and label not in found:
                    found.append(label)
        return found

    def opposed(row, met):
        """The row's reasoning opens with the verdict opposite to its status."""
        return any(_opens(row[index[column]]) == ("open" if met else "met")
                   for column in explain)

    def judge(number, row):
        backing = commitment or source
        if backing and all(_empty(row[index[column]]) for column in backing):
            return "no_commitment"
        if denied(row):
            return "conflict"
        if opposed(row, True):
            return "verdict"
        if any(fold(row[index[column]]).strip().startswith("marketing")
               for column in roles["others"] if isinstance(row[index[column]], str)) or any(
                   _has(headers[column], ("marketing",))
                   and fold(row[index[column]]).strip() in _FLAG_VALUES
                   for column in roles["others"]):
            return "marketing"
        if commitment and source and all(_empty(row[index[column]]) for column in source):
            return "no_source"
        term = terms[number]
        if not term["asked"]:
            return None
        said_text = term["said_text"]
        if term["said"]:
            if not term["own"]:
                return "off_subject"
        elif {unit for _, unit in _figures(said_text)} & {
                unit for _, unit in _figures(term["asked_text"])}:
            pass    # a bare figure of the requirement's unit ("8 óra"): its figure decides
        elif reasons:
            # a bare figure ("4", "24") or a bare reference names no subject: the row's
            # reasoning says which commitment it read
            said_text = joined(row, commitment + reasons)
            if _figure_check(term["asked_text"], said_text) == "deviation":
                # a bare "48" whose reasoning says "48 óra" against "24 órán belül"
                return "deviation"
            said = _subjects(said_text)
            if not said:
                return None
            if _score(said, term["asked"]) == 0:
                return "off_subject"
        elif {unit for _, unit in _figures(said_text)
              if unit != "count" and not unit.startswith("~")}:
            # a bare figure of another unit ("24 hónap" for "85 db 8 héten belül", "100
            # db-ig 6 hét" for a unit price; UC20 .52): another requirement's
            return "off_subject"
        else:
            return None
        check = _figure_check(term["asked_text"], said_text)
        if check is None and not _measured(term["asked_text"], said_text):
            return "uncovered"
        return check

    decisions, notes = {}, {}
    for number, row in enumerate(rows):
        old = row[index[status_column]]
        if not isinstance(old, str) or not _is_met(old, yes):
            continue
        term = terms[number]
        counted = _counted(term["asked_text"], records, texts) if records else None
        if counted:
            # the register's rows that meet the requirement's conditions are too few (UC20
            # .53: K10 "3 db referencia", two of the list qualify)
            decisions[number], notes[number] = "count", counted
            continue
        decision = judge(number, row)
        if decision is None:
            made_up = invented(number, row)
            if made_up:
                decision, notes[number] = "invented", (", ".join(made_up),)
        if decision is None and term["asked"]:
            # its evidence holds a narrower range, or its register's record may not back it
            ranged = _range_check(term["asked_text"],
                                  [joined(row, commitment + source + reasons)])
            found = ("range",) + ranged if ranged else _record_check(
                term["asked"], term["asked_text"],
                joined(row, [column for column in columns
                             if column not in requirement + [status_column]]), registers)
            if found:
                decision, notes[number] = found[0], found[1:]
        if decision:
            decisions[number] = decision

    moved = {}
    # 36/2: a table without any "met" (a list of exceptions, a matrix judged all open)
    # gets only the checks of its reasonings, not the pairing of its commitments
    if commitment and any(isinstance(row[index[status_column]], str)
                          and _is_met(row[index[status_column]], yes) for row in rows):
        # a row not judged met, without a commitment of its own subject, may get the
        # commitment that slid off its row
        open_rows = [number for number, row in enumerate(rows)
                     if number not in decisions and terms[number]["asked"]
                     and not (isinstance(row[index[status_column]], str)
                              and _is_met(row[index[status_column]], yes))
                     and (terms[number]["empty"] or not terms[number]["own"])]
        moved = _pairing(decisions, terms, open_rows)
        # a row whose commitment went to its own requirement keeps none (UC14 .51: the
        # 8-hour support commitment also stood, "eltérés", on the WCAG row)
        for donor in set(moved.values()) - set(moved) - set(decisions):
            decisions[donor] = "moved_away"
        # a row left without a commitment whose figure stands in another row's commitment
        # beside that row's own (UC14 .52: "8 órán belüli hibaelhárítást és 24 hónap
        # jótállást" on the support row; the 36-month warranty row "missing")
        for number in open_rows:
            old = rows[number][index[status_column]]
            if number in moved or number in decisions or (
                    isinstance(old, str) and fold(old).strip().startswith(_DEVIATION_VALUES)):
                continue
            clause = _shared(number, terms)
            if clause:
                decisions[number], notes[number] = "shared_deviation", (clause,)
    # 36/2 (UC14 .53): an open row whose reasoning opens "met", or states a figure as the
    # requirement's that its row does not give ("legalább 24 hüvelykes", "3 alkalom" for
    # 2), unless the requirement's own figures show the deviation
    for number, row in enumerate(rows):
        old = row[index[status_column]]
        if number in decisions or number in moved or not isinstance(old, str) or \
                _is_met(old, yes):
            continue
        state = fold(old).strip()
        checked = number in strict
        if not checked and not state.startswith(_DEVIATION_VALUES + _MISSING_VALUES):
            continue
        if opposed(row, False):
            decisions[number] = "verdict"
            continue
        if not checked and not state.startswith(_DEVIATION_VALUES):
            continue
        made_up = invented(number, row)
        if made_up and _figure_check(terms[number]["asked_text"],
                                     terms[number]["said_text"]) != "deviation":
            decisions[number], notes[number] = "invented", (", ".join(made_up),)
    # 36/2 (UC14 .53: KOV-05's "piacvezető" quote on KOV-09, 10 and 12): a quote that
    # stands in several rows leaves those whose requirement it says nothing of
    slipped = {}
    for number, column in _slipped(rows, index, explain, terms).items():
        if number in decisions or number in moved or number in set(moved.values()):
            continue
        decisions[number] = "slipped"
        slipped[number] = column
    # 38/1 (UC14 .54): a reasoning about another row's requirement (the kiosk on KOV-04)
    for number, column in requirement_register.foreign(rows, index, explain, terms,
                                                       roles["ids"]).items():
        if number in decisions or number in moved or number in set(moved.values()):
            continue
        decisions[number] = "slipped"
        slipped[number] = column
    # 38/2 (UC20 .54: K07, K10, K13 "nem igazolt", the key "eltérés"): a row the sources
    # show to deviate is a deviation, not an unverified claim: its register's record may
    # not back it (a certificate under renewal) or covers a narrower range, fewer of a
    # register's items meet its conditions than it asks, or a rule allows only a source
    # the selected files do not hold
    donors = set(moved.values())
    for number, row in enumerate(rows):
        reason = decisions.get(number)
        old = row[index[status_column]]
        if number in moved or number in donors or not isinstance(old, str) or \
                reason in _DEVIATING:
            continue
        state = fold(old).strip()
        met = _is_met(old, yes)
        if reason is None and not met and not state.startswith(
                _UNVERIFIED_VALUES + _MISSING_VALUES):
            continue    # judged a deviation (or partly met) by the model: it stands
        term = terms[number]
        found = None
        if reason is not None or not met:
            # a "met" row without a decision passed these checks already
            counted = _counted(term["asked_text"], records, texts) if records else None
            if counted:
                found = ("count", counted)
            elif term["asked"]:
                checked = _record_check(
                    term["asked"], term["asked_text"],
                    joined(row, [column for column in columns
                                 if column not in requirement + [status_column]]), registers)
                if checked:
                    found = (checked[0], checked[1:])
        if found is None:
            rule = _unsourced(term["asked_text"], joined(row, roles["ids"]).strip(), records,
                              texts)
            if rule:
                found = ("unsourced", (rule,))
        if found is None:
            clause = _excepted(term["asked_text"], texts)
            if clause:
                found = ("excepted", (clause,))
        if found:
            decisions[number], notes[number] = found
            slipped.pop(number, None)
    # 42/3 (AE3, UC20 .59 K10: "csak REF-09 felel meg", REF-09 and REF-14 qualify): a
    # deviation the engine's count backs, whose reasoning leaves out an item it counts,
    # takes the engine's count, so the matrix, its lists and the text tell the same
    for number, row in enumerate(rows):
        old = row[index[status_column]]
        if number in decisions or number in moved or number in donors or not records or \
                not isinstance(old, str) or _state(old, yes) != "open":
            continue
        counted = _counted(terms[number]["asked_text"], records, texts)
        if not counted or counted[2] == "-":
            continue
        told = " ".join([_content(old)] + [str(row[index[column]]) for column in explain
                                           if row[index[column]] not in (None, "")])
        whole = " ".join(str(cell) for cell in row if isinstance(cell, str))
        if re.search(r"(?<![\w.,\-])%d(?![\w.,\-])" % counted[0], fold(whole)):
            continue    # the row states the engine's count ("Eltérés: 2 referencia")
        items = [item.strip() for item in counted[2].split(",") if item.strip()]
        if not re.search(r"\d", told) and not any(item in told for item in items):
            continue    # a bare verdict tells no count to correct
        if any(item not in told for item in items):
            decisions[number], notes[number] = "count", counted
    # 42/3 (AE3, UC20 .59 K11: "85 db 8 héten belül" against "6 hét 100 db-ig", judged a
    # deviation 5/5; AE5, UC14 KOV-04: Hungarian and English asked, three languages
    # offered): an open row whose own commitment keeps every figure of the requirement by
    # its bound, or names every item of its list, is met. The engine compares, not the
    # model; a row any check above finds deviating keeps its verdict.
    for number, row in enumerate(rows):
        old = row[index[status_column]]
        if number in decisions or number in moved or number in donors or \
                not isinstance(old, str) or _state(old, yes) != "open":
            continue
        state = fold(old).strip()
        term = terms[number]
        if state.startswith(_MISSING_VALUES + _PARTIAL_VALUES) or term["empty"] or \
                not term["own"] or denied(row) or \
                (source and all(_empty(row[index[column]]) for column in source)):
            continue
        told = " ".join([_content(old) if not inline else ""] + [
            str(row[index[column]]) for column in reasons if row[index[column]] not in
            (None, "")])
        kept = _kept(term["asked_text"], " ".join(
            _without_deviation(row[index[column]]) for column in commitment
            if row[index[column]] not in (None, "")), told)
        if kept is None:
            continue
        if _counted(term["asked_text"], records, texts) if records else None:
            continue
        if _record_check(term["asked"], term["asked_text"], joined(
                row, [column for column in columns
                      if column not in requirement + [status_column]]), registers):
            continue
        if _unsourced(term["asked_text"], joined(row, roles["ids"]).strip(), records,
                      texts) or _excepted(term["asked_text"], texts):
            continue
        decisions[number], notes[number] = "computed", kept
    status_values = [row[index[status_column]] for row in rows]
    donors = set(moved.values())
    fixes = []
    for number in sorted(set(decisions) | set(moved)):
        reason = decisions.get(number, "open")
        row = rows[number]
        old = row[index[status_column]]
        code = _value_lang(old)
        words = TEXT[_lang(lang) if code is None else code]
        lower = isinstance(old, str) and old == old.lower()
        cells = {}
        donor = moved.get(number)
        new = None
        if donor is not None:
            opened = reason == "open"
            reason = "moved"
            for column in commitment + source:
                cells[column] = rows[donor][index[column]]
            for column in reasons:
                cells[column] = words["moved"]
            check = _figure_check(terms[number]["asked_text"], terms[donor]["said_text"])
            if check == "deviation":
                reason = "moved_deviation"
            elif check is None and _covered(terms[number]["asked_text"],
                                            terms[donor]["said_text"]):
                reason = "moved_met"    # its own commitment backs it: the status stands
                if opened:
                    # judged without its commitment: the commitment's row had judged it met
                    given = rows[donor][index[status_column]]
                    new = given if isinstance(given, str) and _is_met(given, yes) else old
                    if new is old and number in donors:
                        # its verdict judged the commitment that left it (UC14 .52: KOV-07
                        # "eltérés" for the 8-hour support beside Frankfurt)
                        new = next((value for value in status_values if isinstance(
                            value, str) and _is_met(value, yes)), old)
            elif opened:
                new = old
        elif reason in ("off_subject", "moved_away"):
            note = (commitment or reasons or source)[0]
            for column in commitment + source + reasons:
                cells[column] = words["no_match"] if column == note else ""
        elif reason == "shared_deviation":
            cells[(commitment + reasons)[0]] = words["shared"].format(said=notes[number][0])
        elif reason == "no_commitment" and reasons:
            # its reasoning ("Nincs eltérés") would deny the missing commitment
            cells[reasons[0]] = words["no_match"]
        elif reason in ("status", "range") and reasons:
            parts = notes[number]
            cells[reasons[0]] = (words["status"].format(status=parts[0]) if reason == "status"
                                 else words["range"].format(asked=parts[0], said=parts[1]))
        elif reason in ("invented", "verdict", "count", "unsourced", "excepted") and (
                explain or inline):
            if reason == "invented":
                note = words["invented"].format(said=notes[number][0])
            elif reason == "count":
                count, asked, ids = notes[number]
                note = words["count"].format(count=count, asked=asked, said=ids)
            elif reason in ("unsourced", "excepted"):
                note = words[reason].format(rule=notes[number][0])
            else:
                note = words["verdict"]
            # an inline verdict's cell without a reasoning column takes the note itself
            cells[explain[0] if explain else status_column] = note
        elif reason == "slipped":
            cells[slipped[number]] = words["slipped"]
        elif reason == "computed":
            said, asked = notes[number]
            note = words["computed"].format(said=said, asked=asked)
            for column in commitment:
                value = row[index[column]]
                if isinstance(value, str) and column != status_column:
                    cells[column] = _without_deviation(value)
            if reasons:
                cells[reasons[0]] = note
            if inline:
                cells[status_column] = _without_deviation(_content(old))
        elif reason in ("uncovered", "no_source", "conflict", "deviation") and reasons:
            # the reasoning of the old verdict ("a követelménynek megfelel") would deny it
            asked_text = terms[number]["asked_text"]
            units = {unit for _, unit in _figures(asked_text)
                     if unit != "count" and not unit.startswith("~")}
            if reason == "deviation":
                cells[reasons[0]] = words["missed"].format(asked=_figure_labels(
                    asked_text, {unit for _, unit in _figures(asked_text)}))
            else:
                cells[reasons[0]] = words[reason].format(asked=_figure_labels(
                    asked_text,
                    (units - {unit for _, unit in _figures(joined(row, commitment))})
                    or units))
        if new is not None:
            pass
        elif reason == "moved_met" or (
                reason == "moved_away" and isinstance(old, str)
                and fold(old).strip().startswith(_MISSING_VALUES)):
            new = old
        elif reason == "no_commitment":
            new = _wording(status_values, _MISSING_VALUES, words["missing"], lower)
        elif reason == "computed":
            new = _met_wording(status_values, yes, words["met"], lower)
        elif reason in _DEVIATING:
            new = _wording(status_values, _DEVIATION_VALUES, words["deviation"], lower)
        else:
            new = _wording(status_values, _UNVERIFIED_VALUES, words["unverified"], lower)
        if reason in ("count", "computed") and not inline and not explain and \
                isinstance(old, str) and len(_WORD.findall(fold(old))) > 3:
            # the status cell held the old verdict's reasoning: it takes the engine's note
            if reason == "count":
                note = words["count"].format(count=notes[number][0], asked=notes[number][1],
                                             said=notes[number][2])
            else:
                note = words["computed"].format(said=notes[number][0],
                                                asked=notes[number][1])
            new = "%s: %s" % (new.split(":")[0].strip(), note)
        if inline:
            # the verdict and the commitment share the cell: "Eltérés: 48 órán belül"
            if status_column in cells:
                content = cells.pop(status_column)
                if reason not in ("off_subject", "moved_away", "invented", "verdict",
                                  "count", "slipped", "unsourced", "excepted", "computed"):
                    content = (content if reason == "moved_met" and donor is not None
                               else _content(content))
            else:
                content = _content(old)
            if not (reason == "moved_met" and donor is not None):
                new = "%s: %s" % (new, content) if content else new
            elif content:
                new = content
        changed = [{"column": column, "old": row[index[column]], "new": value}
                   for column, value in cells.items() if row[index[column]] != value]
        if new == old and not changed and reason != "moved_met":
            continue
        named = " ".join(part for part in (joined(row, roles["ids"]),
                                           terms[number]["asked_text"]) if part)
        fixes.append({"row": number, "column": status_column, "old": old, "new": new,
                      "reason": reason, "requirement": named[:120], "moved_from": donor,
                      "cells": changed})
        if reason == "invented":
            fixes[-1]["found"] = notes[number][0]
    _align_answers(rows, index, roles, terms, fixes, lang)
    return fixes


def _slipped(rows, index, columns, terms):
    """{row: column}: a reasoning cell quoting a text (in quotes) that stands in another
    row too, beside a requirement it shares no subject with: it slipped there from its own
    row. A commitment cell is the pairing's (_pairing), a text of several commitments
    standing in their rows alike is not a quote."""
    seen = {}
    for number, row in enumerate(rows):
        for column in dict.fromkeys(columns):
            value = row[index[column]]
            if not isinstance(value, str) or _empty(value):
                continue
            folded = fold(value)
            key = " ".join(_WORD.findall(folded))
            if len(key) < 12 or any(note in folded for note in _CHECK_NOTES) or \
                    not _QUOTES.search(value):
                continue
            seen.setdefault(key, []).append((number, column, value))
    found = {}
    for places in seen.values():
        if len({number for number, _, _ in places}) < 2:
            continue
        subjects = _subjects(places[0][2])
        if not subjects:
            continue
        for number, column, _ in places:
            asked = terms[number]["asked"]
            if asked and _score(subjects, asked) == 0:
                found.setdefault(number, column)
    return found


def _align_answers(rows, index, roles, terms, fixes, lang):
    """33/2 (UC20): a "yes" in an answer column of a row whose final status is not "met"
    (not verifiable, deviation, missing) becomes that status, to be checked; the fix of
    the row gets the cell, or a row without one gets a fix of its own (reason "answer")."""
    status_column, yes, headers = roles["status"], roles["yes"], roles["headers"]
    answers = [column for column in roles["others"]
               if _has(headers[column], _ANSWER_HEADERS) and column != status_column
               and column not in roles["requirement"] + roles["ids"]]
    if not answers:
        return
    by_row = {fix["row"]: fix for fix in fixes}
    met = [value for row in rows for value in [row[index[status_column]]]
           if isinstance(value, str) and _is_met(value, yes)]
    code = next((found for found in map(_value_lang, met) if found is not None), None)
    words = TEXT[_lang(lang) if code is None else code]
    for number, row in enumerate(rows):
        fix = by_row.get(number)
        final = fix["new"] if fix else row[index[status_column]]
        if not isinstance(final, str) or _is_met(final, yes) or not _verdict(final, yes):
            continue
        current = {cell["column"]: cell["new"] for cell in (fix or {}).get("cells", [])}
        changed = []
        for column in answers:
            value = current.get(column, row[index[column]])
            first = (_WORD.findall(fold(value)) or [""])[0] if isinstance(value, str) else ""
            if first not in _YES_WORDS and not _is_met(value, True):
                continue
            changed.append({"column": column, "old": row[index[column]],
                            "new": words["answer"].format(status=final.strip())})
        if not changed:
            continue
        if fix:
            kept = [cell for cell in fix["cells"]
                    if cell["column"] not in {item["column"] for item in changed}]
            fix["cells"] = kept + changed
            continue
        named = " ".join(part for part in (
            " ".join(str(row[index[column]]) for column in roles["ids"]
                     if row[index[column]] not in (None, "")),
            terms[number]["asked_text"]) if part)
        fixes.append({"row": number, "column": status_column, "old": final, "new": final,
                      "reason": "answer", "requirement": named[:120], "moved_from": None,
                      "cells": changed})
    fixes.sort(key=lambda fix: fix["row"])


_CLAUSE = re.compile(r"\s(?:és|es|and|und|og|valamint|illetve|sowie)\s|[;()\u2013\u2014]|,\s",
                     re.IGNORECASE)


def _shared(number, terms):
    """The clause of another row's commitment that names this row's subject and gives a
    figure of its measured unit, when every such clause misses the requirement's bound
    ("24 hónap teljes körű jótállást" against "Jótállás legalább 36 hónap"); else None."""
    asked_text, asked = terms[number]["asked_text"], terms[number]["asked"]
    units = {unit for _, unit in _figures(asked_text)
             if unit != "count" and not unit.startswith("~")}
    if not units or not asked:
        return None
    found = []
    for other, term in enumerate(terms):
        if other == number or term["empty"] or not term["said_text"]:
            continue
        for clause in _CLAUSE.split(term["said_text"]):
            clause = (clause or "").strip(" .,")
            if (clause and _score(_subjects(clause), asked) > 0
                    and units & {unit for _, unit in _figures(clause)}):
                found.append((_figure_check(asked_text, clause), clause))
    if found and all(check == "deviation" for check, _ in found):
        return found[0][1]
    return None


def _pairing(decisions, terms, open_rows=()):
    """{row: donor row}: an off-subject row (or an open row: not "met", without a
    commitment of its own subject) gets the commitment of another row that names its
    subject but not its own row's; a donor goes to the one row it fits best (a tie moves
    nothing)."""
    donors = [number for number, term in enumerate(terms)
              if term["said"] and not term["own"] and not term["empty"]]
    takers = [number for number, reason in sorted(decisions.items())
              if reason == "off_subject"]
    takers += [number for number in open_rows if number not in takers]
    wanted = {}
    for number in takers:
        asked = terms[number]["asked"]
        scored = sorted(((_score(terms[donor]["said"], asked), donor)
                         for donor in donors if donor != number), reverse=True)
        scored = [item for item in scored if item[0] > 0]
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            wanted.setdefault(scored[0][1], []).append((scored[0][0], number))
    moved = {}
    for donor, rows in wanted.items():
        rows.sort(reverse=True)
        # a row it does not go to fits it as well (UC14 .51: the SMS commitment, already
        # on the SMS row, is no WCAG commitment for sharing "beteg")
        rest = max((_score(terms[donor]["said"], term["asked"])
                    for number, term in enumerate(terms)
                    if number not in (donor, rows[0][1]) and term["asked"]), default=0)
        if (len(rows) == 1 or rows[0][0] > rows[1][0]) and rows[0][0] > rest:
            moved[rows[0][1]] = donor
    return moved


# -- 35/3: the tables of one result agree with its matrix --

KEY_SHARE = 0.6         # the share of a column's values opening with a code (K01, KOV-07)
_KEY = re.compile(r"\s*([A-Z]{1,4}-?\d{2,3})(?![\w-])")
# A checklist's "ready" ("kész", "rendben"): met, unless denied.
_READY = ("kesz", "rendben", "ready", "done", "complete", "completed", "fertig", "bereit",
          "erledigt", "klar", "faerdig", "parat",
          # 42/3 (UC20 .59): a status written as true/false ("IGAZ" / "ELTÉRÉS")
          "igaz", "true", "wahr", "sandt")
_CHECK_HEADERS = ("ellenorz", "check", "kesz", "ready", "prufung", "kontrol", "bereit")
# 41/1: a checklist's name, and its column asking whether the proof is at hand
_CHECKLIST_NAMES = ("ellenorzolista", "checklist", "checkliste", "tjekliste")
_AVAILABLE_HEADERS = ("elerhet", "available", "verfugbar", "vorhanden", "tilgaeng",
                      "elokeszit", "prepared", "vorbereit", "forberedt", "rendelkezesre")
# A status header that names a verdict, not just a state ("Ellenőrzés eredménye").
_VERDICT_HEADERS = tuple(stem for stem in _STATUS_HEADERS
                         if stem not in ("statusz", "status", "allapot", "state", "zustand",
                                         "tilstand"))
# A check's value: done ("ellenőrzött") or not done ("ellenőrizetlen"; 40/4, UC16 .57).
_CHECKED_VALUES = ("ellenorzott", "ellenorizve", "ellenorizett", "verified", "checked",
                   "gepruft", "kontrolliert", "kontrolleret")
_UNCHECKED_VALUES = ("ellenorizetlen", "unchecked", "ungepruft", "ukontrolleret")
_OPEN_STEMS = _DEVIATION_VALUES + ("hiany", "missing", "fehl", "mangl", "nincs", "tisztaz",
                                   "ellenorz", "marketing", "partial", "reszben", "reszleg",
                                   "teilw", "delvis", "unverif", "kein", "ingen", "intet")
# What a list of exceptions holds, by its name; a requirement not "met" in the matrix
# belongs to the lists of its kind ("Eltéréslista": the deviations).
_LIST_KINDS = (
    ("unverified", ("nem igazol", "unverif", "not verif", "nicht beleg", "nicht nachweis",
                    "ikke dokumenter", "ellenorizetlen", "igazolatlan", "unchecked",
                    "ungepruft", "ukontroller")),
    ("deviation", ("elteres", "eltero", "deviat", "discrepan", "abweich", "afvig")),
    ("missing", ("hiany", "missing", "gap", "fehlend", "fehlt", "lucke", "mangl")),
)


def _keys(columns, rows):
    """(index, {row: code}): the first column most of whose values open with a code."""
    for index in range(len(columns)):
        values = {number: str(row[index]).strip() for number, row in enumerate(rows)
                  if index < len(row) and row[index] not in (None, "")}
        codes = {number: m.group(1) for number, value in values.items()
                 for m in [_KEY.match(value)] if m}
        if values and len(codes) >= KEY_SHARE * len(values):
            return index, codes
    return None


def _state(value, yes):
    """"met", "open" or None (no verdict) of a status cell."""
    if not isinstance(value, str):
        return None
    text = fold(value).strip()
    words = _verdict_words(value)
    if not words:
        return None
    negative = any(word in _NEGATIVE for word in words)
    if text.startswith(_UNCHECKED_VALUES):
        return "open"
    if not negative and text.startswith(_CHECKED_VALUES):
        return "met"
    if _is_met(value, yes) or (words[0] in _READY and not negative):
        return "met"
    if negative or words[0].startswith(_OPEN_STEMS) or words[0] in _DEVIATION_WORDS or \
            text.startswith(_UNVERIFIED_VALUES):
        return "open"
    return None


def _kind(value):
    text = fold(value).strip()
    if text.startswith(_DEVIATION_VALUES) or \
            (_WORD.findall(text) or [""])[0] in _DEVIATION_WORDS:
        return "deviation"
    if text.startswith(_MISSING_VALUES) or text.startswith("nincs"):
        return "missing"
    return "unverified"


def _list_kinds(name):
    text = " ".join(_WORD.findall(fold(_CAMEL.sub(" ", str(name or "")))))
    return {kind for kind, stems in _LIST_KINDS if any(stem in text for stem in stems)}


def _check_column(columns, labels, rows, name=""):
    """(column, yes): a table's status column: the matrix's, else a checklist's ("Ellenőrzés
    állapota": kész / hiányos), by its header and its values; in a table named a checklist,
    a column asking whether its proof is at hand (41/1, UC20 .58: "igazolás elérhető-e":
    igen / nem) too."""
    roles = _roles(columns, labels, rows)
    if roles is not None:
        return roles["status"], roles["yes"]
    for position, column in enumerate(columns):
        header = _header(column, labels.get(column))
        if not (_has(header, _STATUS_HEADERS) or _has(header, _CHECK_HEADERS)):
            continue
        values = [row[position] for row in rows
                  if isinstance(row[position], str) and row[position].strip()]
        if values and sum(1 for value in values if _state(value, False)) \
                >= VERDICT_SHARE * len(values):
            return column, False
    if not _has(" ".join(_WORD.findall(fold(_CAMEL.sub(" ", str(name or ""))))),
                _CHECKLIST_NAMES):
        return None
    for position, column in enumerate(columns):
        if not _has(_header(column, labels.get(column)), _AVAILABLE_HEADERS):
            continue
        values = [fold(row[position]).strip() for row in rows
                  if isinstance(row[position], str) and row[position].strip()]
        if values and sum(1 for value in values
                          if _WORD.findall(value)[:1] and _WORD.findall(value)[0] in
                          _YES_WORDS + _NEGATIVE) >= VERDICT_SHARE * len(values):
            return column, True
    return None


def _split_verdicts(columns, labels, rows):
    """A matrix rating its rows by criteria (40/4, UC16: "Gyakorlat teljesül", "Állás
    teljesül") without a verdict of its own: two named verdict columns at odds in a row.
    Its first verdict column is no row's status, so it is set against no other table."""
    headers = {column: _header(column, labels.get(column)) for column in columns}
    found = []
    for position, column in enumerate(columns):
        header = headers[column]
        if not _has(header, _STATUS_HEADERS) or (_has(header, _CHECK_HEADERS) and
                                                 not _has(header, _VERDICT_HEADERS)):
            continue
        states = [_state(row[position], _has(header, _YES_HEADERS))
                  if position < len(row) else None for row in rows]
        if sum(1 for state in states if state) >= VERDICT_SHARE * max(1, len(rows)):
            found.append(states)
    return any(len({column[number] for column in found} - {None}) > 1
               for number in range(len(rows)))


# A source cell saying there is none ("forrás hiányzik", "no source"), 42/3.
_NO_SOURCE = re.compile(r"\b(?:hiany\w*|nincs|missing|none|fehlt|keine|mangler|ingen)\b")
# 42/3 (UC20 .59: "elvart_ertek" / "allaso_ertek"): a list of deviations naming its
# commitment only as a value, beside the value asked for
_VALUE_HEADERS = ("ertek", "value", "wert", "vaerdi")
_ASKED_VALUE_HEADERS = ("elvar", "kert", "kovetelm", "expect", "requir", "asked", "erwart",
                        "gefordert", "soll", "forvent", "krav")
# a checklist's column of what to supply, beside its reasons, takes the computed note
_SUPPLY_HEADERS = ("hianypotl", "potland", "nachreich", "nachzureich", "supplement",
                   "eftersend")
# 42/3 (UC20 .59 "Teendő"): a checklist's column of what to do takes it too
_ACTION_HEADERS = ("teendo", "action", "todo", "massnahm", "aufgabe", "opgave", "handling")


def _align_available(table, rows, number, position, key_column, yes, new, at_hand, key,
                     changes, against):
    """42/3 (UC20 .59: K11 "kész" beside "igazolás előkészítve: nem"): a checklist row the
    engine set a state of takes the matching word in its yes/no column asking whether the
    proof is at hand: "no" for an open item, "yes" for a met one whose source is named."""
    state = _state(new, yes)
    if state == "met" and not at_hand:
        return
    if state not in ("met", "open"):
        return
    wanted = state == "met"
    labels = table.get("labels") or {}
    for at, name in enumerate(table["columns"]):
        if at in (position, key_column) or \
                not _has(_header(name, labels.get(name)), _AVAILABLE_HEADERS):
            continue
        word = _flag_word(rows, at, wanted)
        if not word or _flag(rows[number][at]) is wanted:
            continue
        changes.append({"table": table["name"], "row": number, "column": name,
                        "old": rows[number][at], "new": word, "code": key,
                        "against": against, "note": True})
        rows[number][at] = word


def _cleared(keyed, skip, verdicts, extra, matrix, records, texts):
    """42/3 (UC20 .59 run: no matrix, K11 on the list of deviations, "Nem eltérés: a
    standard 6 hét jobb, mint a kért 8 hét"): {code: (said, asked, list name)} for the rows
    of a list of deviations whose own commitment keeps the requirement by the engine's
    comparison (_kept: "Standard: 6 hét (100 db-ig)" for "85 db szállítása 8 héten
    belül"), unless the matrix holds the item open, a rule judges it (extra) or a record,
    count or clause of the documents may say otherwise, as review() does."""
    reasons_headers = dict(_LIST_ROLES)["reasons"]
    prepared = _records(records)
    found = {}
    for table, rows, codes, key_column in keyed:
        if table is skip or "deviation" not in _list_kinds(table["name"]):
            continue
        labels = table.get("labels") or {}
        columns = table["columns"]
        roles = _register_roles(columns, labels)
        requirement = [column for column in roles["requirement"]
                       if columns.index(column) != key_column and
                       not _id_like([row[columns.index(column)] for row in rows])]
        taken = set(requirement) | set(roles["commitment"]) | set(roles["source"])
        reasons = [column for column in columns if column not in taken and
                   _has(_header(column, labels.get(column)), reasons_headers)]
        commitment = roles["commitment"] or [
            column for column in columns if column not in taken and column not in reasons
            and _has(_header(column, labels.get(column)), _VALUE_HEADERS)
            and not _has(_header(column, labels.get(column)), _ASKED_VALUE_HEADERS)]
        if not requirement or not commitment:
            continue
        for number, code in codes.items():
            if code in found or (matrix and verdicts.get(code, ("met",))[0] == "open") or \
                    (code in extra and extra[code][3] is not None):
                continue
            row = rows[number]

            def cells(names):
                return " ".join(str(row[columns.index(name)]) for name in names
                                if not _empty(row[columns.index(name)]))
            asked = cells(requirement)
            said = " ".join(_without_deviation(row[columns.index(name)])
                            for name in commitment
                            if not _empty(row[columns.index(name)]))
            if not asked.strip() or not said.strip():
                continue
            kept = _kept(asked, said, cells(reasons))
            if kept is None or (_counted(asked, records, texts) if records else None) or \
                    _unsourced(asked, code, records, texts) or _excepted(asked, texts):
                continue
            if prepared and _record_check(_subjects(asked), asked, " ".join(
                    str(value) for value in row if not _empty(value)), prepared):
                continue
            found[code] = kept + (table["name"],)
    return found


def _state_column(table, rows):
    """50/9: (position, yes) of a table of states' own verdict column (a matrix's status,
    a checklist's "Állapot"), not of a yes/no column asking whether the proof is at hand;
    None for a list of exceptions or a table without one."""
    if _list_kinds(table["name"]):
        return None
    labels = table.get("labels") or {}
    found = _check_column(table["columns"], labels, rows, table["name"])
    if found is None or _has(_header(found[0], labels.get(found[0])), _AVAILABLE_HEADERS):
        return None
    return table["columns"].index(found[0]), found[1]


def _own_states(table, rows, key_column, main):
    """50/9: whether a table's states are the items' own verdicts: the matrix, a checklist,
    or a table whose rows hold the item's requirement too ("Vállalás-tervezet"); another
    table's state may judge another subject (a certificate table's "nincs tanúsítvány")."""
    if table is main or is_checklist(table["name"]):
        return True
    columns = table["columns"]
    return any(columns.index(column) != key_column and
               not _id_like([row[columns.index(column)] for row in rows])
               for column in _register_roles(columns, table.get("labels") or {})[
                   "requirement"])


def _kept_states(keyed, main, listed, cleared, extra, records, texts):
    """50/9 (AI10, UC20 .63/.64: K11 "ELTÉR" in the table of states, its own source cell
    "AS-05: szállítási határidő 100 db-ig 6 hét" for "85 db szállítása 8 héten belül"):
    {code: (said, asked, table name)} for the open states of a table of the items' own
    states (_own_states) whose row's own source (or a value of its own, "Standard
    vállalás: 100 db-ig 6 hét") keeps the requirement by the engine's comparison (_kept),
    unless a list of deviations holds the item (`listed`), a rule judges it (extra) or a
    record, count or clause of the documents may say otherwise, as _cleared checks. The
    item is no deviation: it is cleared like a row of the list of deviations."""
    prepared = _records(records)
    found = {}
    for table, rows, codes, key_column in keyed:
        state_column = _state_column(table, rows)
        if state_column is None or not _own_states(table, rows, key_column, main):
            continue
        position = state_column[0]
        labels = table.get("labels") or {}
        columns = table["columns"]
        roles = _register_roles(columns, labels)
        requirement = [column for column in roles["requirement"]
                       if columns.index(column) not in (key_column, position) and
                       not _id_like([row[columns.index(column)] for row in rows])]
        sources = [column for column in columns if columns.index(column) != position and (
            column in roles["source"] or
            _has(_header(column, labels.get(column)), _STANDARD_HEADERS))]
        # a commitment or a value column ("meglévő érték") counts only when its figures
        # differ from the requirement's: one restating it ("Igen, 85 db 8 héten belül") is
        # the model's claim, not the engine's comparison
        values = [column for column in columns
                  if columns.index(column) not in (position, key_column) and
                  column not in sources and column not in requirement and (
                      column in roles["commitment"] or (
                          _has(_header(column, labels.get(column)), _VALUE_HEADERS) and
                          not _has(_header(column, labels.get(column)),
                                   _ASKED_VALUE_HEADERS)))]
        if not sources and not values:
            continue
        for number, code in codes.items():
            if code in found or code in cleared or code in listed or \
                    (code in extra and extra[code][3] is not None):
                continue
            row = rows[number]
            if _state(row[position], state_column[1]) != "open":
                continue

            def cells(names):
                return " ".join(str(row[columns.index(name)]) for name in names
                                if not _empty(row[columns.index(name)]))
            asked = cells(requirement) or _question_of(code, records).get("requirement", "")
            if not asked.strip():
                continue
            kept = _kept(asked, cells(sources)) if cells(sources).strip() else None
            if kept is None and cells(values).strip():
                kept = _kept(asked, " ".join(_without_deviation(row[columns.index(name)])
                                             for name in values
                                             if not _empty(row[columns.index(name)])))
                if kept is not None and fold(kept[0]) == fold(kept[1]):
                    kept = None
            if kept is None or (_counted(asked, records, texts) if records else None) or \
                    _unsourced(asked, code, records, texts) or _excepted(asked, texts):
                continue
            if prepared and _record_check(_subjects(asked), asked, " ".join(
                    str(value) for value in row if not _empty(value)), prepared):
                continue
            found[code] = kept + (table["name"],)
    return found


def _restate(table, rows, number, position, key_column, yes, code, new, note, against,
             changes, stored):
    """50/9: a table of states' cell set to `new`, `note` in its reasoning columns, and a
    checklist's yes/no column of the proof at hand set to match; a row the cross-check
    added (at or beyond `stored`, the number of the table's rows as given) is set in place
    only, the others are recorded in `changes` too."""
    labels = table.get("labels") or {}
    cells = [(position, new)]
    if note:
        cells += [(at, note[0]) for at, name in enumerate(table["columns"])
                  if at not in (position, key_column) and _has(
                      _header(name, labels.get(name)),
                      dict(_LIST_ROLES)["reasons"] + _SUPPLY_HEADERS + _ACTION_HEADERS)]
    found = []
    for at, value in cells:
        change = {"table": table["name"], "row": number, "column": table["columns"][at],
                  "old": rows[number][at], "new": value, "code": code,
                  "against": note[1] if note else against}
        if at != position:
            change["note"] = True
        found.append(change)
        rows[number][at] = value
    if is_checklist(table["name"]):
        _align_available(table, rows, number, position, key_column, yes, new,
                         bool(note) and _state(new, yes) == "met", code, found,
                         note[1] if note else against)
    if number < stored:
        changes.extend(found)


def _deviation_codes(keyed):
    """50/9: {code: list} the items the lists of deviations hold, but for a row whose own
    status says it is met (a list judging every item: "nincs eltérés")."""
    found = {}
    for table, rows, codes, _ in keyed:
        if "deviation" not in _list_kinds(table["name"]):
            continue
        column = _check_column(table["columns"], table.get("labels") or {}, rows,
                               table["name"])
        position = table["columns"].index(column[0]) if column else None
        for number, key in sorted(codes.items()):
            if position is None or _state(rows[number][position], column[1]) != "met":
                found.setdefault(key, table)
    return found


def _follow_deviations(keyed, main, main_rows, status, verdicts, extra, cleared, words,
                       changes):
    """50/9 (AI10, UC20 .63/.64: K13 "KÉSZ" in the table of states while the list of
    deviations holds it, K14 without a state): the tables of the items' own states (the
    matrix, a checklist, _own_states) follow the list of deviations, the one source of the
    deviations: an item the list holds is open (its own open word, the list named as the
    reason), an item the engine computes kept (`cleared`) and the list does not hold is
    met, and no row stays without a state (the matrix's verdict, a rule's, else "not
    verified"; a cell's own words, "nem kötelező", stay beside it). The codes whose state
    in the matrix changed, so no table contradicts it there any more."""
    listed = _deviation_codes(keyed)
    resolved = set()
    for table, rows, codes, key_column in keyed:
        state_column = _state_column(table, rows)
        if state_column is None or not _own_states(table, rows, key_column, main):
            continue
        position, yes = state_column
        wording = _list_wording(rows, position, yes)
        for number, key in sorted(codes.items()):
            cell = rows[number][position]
            state = _state(cell, yes)
            note = None
            if key in listed and state != "open":
                new = wording.get("open") or words["deviation"]
                note = (words["listed"].format(table=listed[key]["name"]), listed[key]["name"])
            elif key not in listed and key in cleared and state != "met":
                new = wording.get("met") or words["met"]
                note = (words["computed"].format(said=cleared[key][0], asked=cleared[key][1]),
                        cleared[key][2])
            elif state is None:
                held, kind = "unverified", "unverified"
                if key in verdicts and table is not main:
                    held = verdicts[key][0]
                    kind = _kind(main_rows[verdicts[key][1]][status])
                elif key in extra:
                    held, kind = extra[key][0], extra[key][1]
                new = wording.get(held) or words["met" if held == "met" else kind]
            else:
                continue
            told = "" if cell is None else str(cell).strip()
            if state is None and told and \
                    _state("%s (%s)" % (new, told), yes) == _state(new, yes):
                # the model's own words beside the state ("Teljesül (nem kötelező)")
                new = "%s (%s)" % (new, told)
            _restate(table, rows, number, position, key_column, yes, key, new, note,
                     main["name"], changes, len(table.get("rows") or []))
            if table is main:
                resolved.add(key)
    return resolved


def _register(keyed, main, verdicts, records, texts, wanted=()):
    """41/1: (register, {code: (state, kind, row number, rule)}) for the codes of the table
    listing all the items (more codes than the matrix, every code of the matrix among them,
    no status of its own) that the matrix does not judge: "open" "deviation" with the rule
    line when a rule allows only one source the files lack (_unsourced), a record under
    renewal backs it or fewer of a register's rows meet its conditions (_counted); else
    "met" when
    its commitment is written and no list of exceptions names it, "open" otherwise. A code
    the matrix holds open is there too when it lacks such a source (K13 "nem").
    (None, {}) without such a table. register: (table, rows, codes, key column, roles)."""
    judged = set(verdicts)
    found = None
    for table, rows, codes, key_column in keyed:
        held = set(codes.values())
        labels = table.get("labels") or {}
        if table is main or not judged <= held or len(held) <= len(judged) or \
                _list_kinds(table["name"]) or \
                _check_column(table["columns"], labels, rows, table["name"]):
            continue
        if found is None or len(held) > len(set(found[2].values())):
            found = (table, rows, codes, key_column, _register_roles(table["columns"], labels))
    if found is None and main is not None:
        # 42/3 (UC20 .59 run 3: K14 "nem kötelező", no verdict): the matrix lists every
        # item itself; the rule judges the rows it holds no verdict on
        for table, rows, codes, key_column in keyed:
            if table is main and set(codes.values()) - judged:
                found = (table, rows, codes, key_column,
                         _register_roles(table["columns"], table.get("labels") or {}))
    listed = False
    if found is None and main is not None and wanted:
        # 42/3 (UC20 .59 run: the plan kept only the mandatory questions, K14 in no
        # table): the source list holding every item of the matrix and more; it holds no
        # commitment, so an item it adds is not verified, unless a rule judges it
        own = next(set(codes.values()) for table, _, codes, _ in keyed if table is main)
        for record in records or []:
            columns = [str(name) for name in record.get("headers") or []]
            rows = [list(row) for row in record.get("rows") or []]
            got = _keys(columns, rows) if columns and rows else None
            held = set(got[1].values()) if got else set()
            if got and own < held and len(own) >= KEY_SHARE * len(held) and \
                    (held - own) & set(wanted):
                found = ({"name": record.get("name") or "", "columns": columns,
                          "labels": {}}, rows, got[1], got[0], _register_roles(columns, {}))
                listed = True
                break
    if found is None:
        return None, {}
    table, rows, codes, key_column, roles = found
    index = {column: position for position, column in enumerate(table["columns"])}
    # the codes' own column ("KerdesAzon") is no requirement text
    roles["requirement"] = [column for column in roles["requirement"]
                            if index[column] != key_column and not _id_like(
                                [row[index[column]] for row in rows])]
    excepted = {code for other, _, other_codes, _ in keyed
                if _list_kinds(other["name"]) for code in other_codes.values()}
    prepared = _records(records)
    extra = {}
    for number, code in sorted(codes.items()):
        if code in extra or (code in judged and verdicts[code][0] != "open") or \
                (listed and (code in own or code not in wanted)):
            continue
        row = rows[number]
        asked = " ".join(str(row[index[column]]) for column in roles["requirement"]
                         if row[index[column]] not in (None, ""))
        rule = _unsourced(asked, code, records, texts)
        if rule is None and prepared:
            # 42/3 (UC20 .59 run: no matrix, K07 "Kész" in the checklist): the register's
            # record of the item's own subject under renewal backs nothing (38/2)
            told = asked if len(_subjects(asked)) >= 2 else _code_text(code, records)
            checked = _record_check(_subjects(told), told, " ".join(
                str(value) for value in row if value not in (None, "")) + " " + told,
                prepared)
            if checked and checked[0] == "status":
                rule = checked
        if rule is None and records and not listed:
            # 42/3 (UC20 .59 K10: "REF-09, REF-14" for 3 references asked, written as a
            # commitment): fewer of a register's rows meet the conditions than asked
            counted = _counted(asked, records, texts)
            if counted and counted[2] != "-":
                rule = ("count", counted)
        if code in judged:
            # an open item of the matrix ("nem" of a checklist) without its only source
            if rule is not None:
                extra[code] = ("open", "deviation", number, rule)
            continue
        if rule is not None:
            extra[code] = ("open", "deviation", number, rule)
            continue
        if listed:
            extra[code] = ("unverified", "unverified", number, None)
            continue
        committed = any(not _empty(row[index[column]]) for column in roles["commitment"])
        if not roles["commitment"]:
            # a table without a commitment column names it with its source ("standard
            # vállalás AS-05 (1 alkalom, 4 óra)"); "forrás hiányzik" names none
            committed = any(not _empty(row[index[column]]) and
                            _state(row[index[column]], False) != "open" and
                            not _NO_SOURCE.search(fold(str(row[index[column]])))
                            for column in roles["source"])
        extra[code] = ("met" if committed and code not in excepted else "open",
                       "unverified" if committed else "missing", number, None)
    return found, extra


def _asked(register, code, records):
    """42/3: {"requirement": text} for a row built from an item list without a text of
    the requirement (only its codes): the question cell of the source register's row
    holding the code (the questionnaire); {} otherwise."""
    if register is None or register[4]["requirement"]:
        return {}
    return _question_of(code, records)


def _question_of(code, records):
    """{"requirement": text} the question cell of the source register's row holding the
    code; {} when none."""
    for record in records or []:
        headers = [_header(name, "") for name in record.get("headers") or []]
        asked = [index for index, header in enumerate(headers)
                 if _has(header, _REQUIREMENT_HEADERS + _QUESTION_HEADERS)
                 and not _has(header, _ID_HEADERS)]
        for row in record.get("rows") or []:
            if code not in [str(cell).strip() for cell in row]:
                continue
            texts = [str(row[index]).strip() for index in asked
                     if index < len(row) and str(row[index] or "").strip() != code
                     and len(str(row[index] or "").strip()) >= TEXT_LENGTH]
            if texts:
                return {"requirement": max(texts, key=len)}
    return {}


def _rule_note(words, rule):
    """The reasoning of an item a rule judges: a record that may not back it (42/3,
    ("status", value)), or the rule line allowing only one source (41/1)."""
    if isinstance(rule, tuple) and rule[0] == "count":
        return words["count"].format(count=rule[1][0], asked=rule[1][1], said=rule[1][2])
    if isinstance(rule, tuple):
        return words["status"].format(status=rule[1])
    return words["unsourced"].format(rule=rule)


def cross_check(tables, records=None, texts=None, lang="", wanted=()):
    """The tables of one result that judge the same requirements agree with its matrix
    (35/3, UC20: K05 "Nem igazolt" in the matrix, "kész" in the submission checklist; UC14:
    the list of gaps without KOV-07). `tables`: [{name, columns, labels, rows}]. The matrix
    is the compliance matrix (review()) keyed by the most codes; another table keyed by
    its codes ("K05") with a status column, or a list of its exceptions (deviations, gaps,
    unverified claims, by its name), is set against it, code by code. The matrix is the
    one source of the verdicts: its "met" passed review() (a commitment backs it) and the
    item checks, the other tables' verdicts nothing.

    - the matrix does not hold the requirement met, the other table does: its cell takes
      the matrix's status;
    - the matrix holds it met, the other table not (or lists it as an exception): nothing
      is rewritten (UC20 34/2: the list of unverified claims named K04/K06/K08, met by
      the product sheet); the codes are returned as contradicted, to be set right.

    Returns {"main": name, "changes": [{table, row, column, old, new, code, against}],
    "omitted": [(list name, [codes])], "contradicted": [(table name, [codes])],
    "misaligned": [(list name, [codes])], "additions": [{table, code, row, against}]}:
    additions, the rows a list of exceptions lacks, built from the matrix rows of their
    codes (_completion, 38/2) and added to `tables` too; omitted, the codes a list of
    exceptions leaves out whose matrix status is of its kind (a "not verified" counts as a
    gap) and no row could be built for; misaligned,
    the codes whose row of a list of exceptions holds another item's content or none
    (_misaligned); None without a matrix.

    41/1 (UC20 .58): a matrix judging only some of the items (the 6 codes of "Nem
    igazolható állítások") is completed by the table listing them all (the 14 of the
    "Vállalás-tervezet", without a status of its own), rule by rule: an item a rule of the
    documents allows only one source for, missing from the selected files (`records`,
    `texts`, _unsourced: K13 without its approved price calculation), is a deviation and
    a list of deviations takes it; a checklist takes every item it left out (K14), met when
    its commitment is written and no list of exceptions names it, open otherwise.

    42/3: an item whose record of its own subject may not back it (under renewal, 38/2)
    is a deviation by rule too. When no table lists all the items, a source list holding
    the matrix's codes and more is that table for the codes the request names
    (`wanted`, "K01-K14"): an item the plan filtered out (K14, not mandatory) is added to
    the matrix and the checklist as not verified, unless a rule judges it.

    A row of a list of deviations whose own commitment keeps the requirement by the
    engine's comparison (_cleared, UC20 K11 "Nem eltérés: a standard 6 hét jobb") leaves
    the lists of exceptions ("removals": [{table, row, code, against}], only when there
    are any; the rows in the table's order as given) and a checklist's open status of the item takes its "met"
    word, its reasoning the computed note; also without a matrix."""
    keyed = []
    for table in tables:
        rows = [list(row) for row in table.get("rows") or []]
        found = _keys(table["columns"], rows)
        if found:
            keyed.append((table, rows, found[1], found[0]))
    matrices = [(len(set(codes.values())), position)
                for position, (table, rows, codes, _) in enumerate(keyed)
                if _roles(table["columns"], table.get("labels") or {}, rows) is not None
                and not _split_verdicts(table["columns"], table.get("labels") or {}, rows)]
    if not matrices:
        # 41/1 (UC20 .58 run 1): no table holds a verdict; the table listing all the
        # items still completes the lists by rule (K13 a deviation, K14 checked)
        register, extra = _register(keyed, None, {}, records, texts)
        if register is None:
            # 42/3: no table to complete by; a list of deviations may still hold an item
            # the engine computes kept; 50/9 (AI10): or a checklist hold the items' states,
            # which follow it
            if not _cleared(keyed, None, {}, {}, False, records, texts) and not (
                    _deviation_codes(keyed) and any(
                        _state_column(table, rows) and _own_states(table, rows, key, None)
                        for table, rows, _, key in keyed)):
                return None
            main, main_rows, main_codes, main_key = {"name": "", "columns": []}, [], {}, None
        else:
            main, main_rows, main_codes, main_key = register[:4]
        roles, status, yes, verdicts, matrix = None, None, False, {}, False
    else:
        main, main_rows, main_codes, main_key = \
            keyed[max(matrices, key=lambda item: (item[0], -item[1]))[1]]
        labels = main.get("labels") or {}
        roles = _roles(main["columns"], labels, main_rows)
        status = main["columns"].index(roles["status"])
        yes = roles["yes"]
        verdicts = {}
        for number, key in main_codes.items():
            state = _state(main_rows[number][status], yes)
            if state is None:
                continue
            held = verdicts.get(key)
            if held is None or (held[0] == "met" and state == "open"):
                verdicts[key] = (state, number)
        register, extra = _register(keyed, main, verdicts, records, texts, wanted)
        matrix = True
    words = TEXT[_lang(lang)]

    def computed(number):
        if not matrix:
            return None
        row = main_rows[number]

        def cells(names):
            return " ".join(str(row[main["columns"].index(name)]) for name in names
                            if row[main["columns"].index(name)] not in (None, ""))
        return _kept(cells(roles["requirement"]), " ".join(
            _without_deviation(row[main["columns"].index(name)])
            for name in roles["commitment"]
            if row[main["columns"].index(name)] not in (None, "")),
            cells(roles["reasons"]))
    changes, omitted, contradicted, misaligned, additions = [], [], [], [], []
    cleared = _cleared(keyed, main if matrix else None, verdicts, extra, matrix, records,
                       texts)
    # 50/9 (AI10): an open state whose own row's source keeps the requirement is cleared
    # too; the matrix's own state takes "met" at once, so no list is completed with it
    kept_states = _kept_states(keyed, main if matrix else None, _deviation_codes(keyed),
                               cleared, extra, records, texts)
    for key, kept in kept_states.items():
        cleared.setdefault(key, kept)
    main_state = _state_column(main, main_rows) if matrix else None
    if main_state is not None and kept_states:
        wording = _list_wording(main_rows, main_state[0], main_state[1])
        for number, key in sorted(main_codes.items()):
            if key not in kept_states or \
                    _state(main_rows[number][main_state[0]], main_state[1]) != "open":
                continue
            said, asked, against = kept_states[key]
            _restate(main, main_rows, number, main_state[0], main_key, main_state[1], key,
                     wording.get("met") or words["met"],
                     (words["computed"].format(said=said, asked=asked), against),
                     main["name"], changes, len(main.get("rows") or []))
            verdicts[key] = ("met", number)
    documents = texts
    texts = {key: " ".join(str(value) for value in main_rows[number] if value not in (None, ""))
             for key, (_, number) in verdicts.items()}
    others = [item for item in keyed if item[0] is not main]
    # 42/3: a row of a list of exceptions whose item the engine computes kept is no
    # exception; the item leaves every list of exceptions that holds no commitment of its
    # own, or one it keeps too
    removals = []
    for table, rows, codes, key_column in others:
        if not cleared or not _list_kinds(table["name"]):
            continue
        columns = table["columns"]
        commitment = _register_roles(columns, table.get("labels") or {})["commitment"]
        gone = set()
        for number, key in codes.items():
            if key not in cleared:
                continue
            said = " ".join(_without_deviation(rows[number][columns.index(name)])
                            for name in commitment
                            if not _empty(rows[number][columns.index(name)]))
            if said.strip() and table["name"] != cleared[key][2] and \
                    _kept(cleared[key][1], said) is None:
                continue
            gone.add(number)
            removals.append({"table": table["name"], "row": number, "code": key,
                             "against": cleared[key][2]})
        if gone:
            kept_rows = [row for number, row in enumerate(rows) if number not in gone]
            shifted = {number - sum(1 for other in gone if other < number): key
                       for number, key in codes.items() if number not in gone}
            rows[:] = kept_rows
            codes.clear()
            codes.update(shifted)
    # 46/3 (AG5): what a list of deviations holds is a deviation in every table of states too
    deviated = {}
    for table, rows, codes, key_column in others:
        if "deviation" in _list_kinds(table["name"]):
            for number, key in sorted(codes.items()):
                deviated.setdefault(key, (table, rows[number]))
    for table, rows, codes, key_column in others:
        kinds = _list_kinds(table["name"])
        found = _check_column(table["columns"], table.get("labels") or {}, rows,
                              table["name"])
        position = table["columns"].index(found[0]) if found else None

        def contradicts(number):
            state = _state(rows[number][position], found[1]) if found else None
            return state != "met" if kinds else state == "open"
        against = sorted({key for number, key in codes.items()
                          if verdicts.get(key, ("",))[0] == "met" and contradicts(number)})
        if against and (kinds or found is None):
            contradicted.append((table["name"], against))
        if kinds:
            if "missing" in kinds:
                kinds = kinds | {"unverified"}
            listed = set(codes.values())
            left = sorted(key for key, (state, number) in verdicts.items()
                          if state == "open" and key not in listed
                          and _kind(main_rows[number][status]) in kinds)
            completed = []
            for key in left:
                row = _completion(main, main_rows[verdicts[key][1]], roles, table, rows,
                                  key_column, key, found)
                if row is not None:
                    completed.append(key)
                    additions.append({"table": table["name"], "code": key, "row": row,
                                      "against": main["name"]})
                    rows.append(row)
                    codes[len(rows) - 1] = key
            # 41/1: an item without the only source a rule allows (K13) is a deviation
            for key in sorted(extra):
                state, kind, number, rule = extra[key]
                if rule is None or kind not in kinds or key in set(codes.values()):
                    continue
                left.append(key)
                row = _completion(register[0], register[1][number], register[4], table,
                                  rows, key_column, key, found, given=dict({
                                      "status": words["deviation"],
                                      "reasons": _rule_note(words, rule)},
                                      **_asked(register, key, records)))
                if row is not None:
                    completed.append(key)
                    additions.append({"table": table["name"], "code": key, "row": row,
                                      "against": register[0]["name"], "register": True})
                    rows.append(row)
                    codes[len(rows) - 1] = key
            left = [key for key in left if key not in completed]
            if left:
                omitted.append((table["name"], left))
            off = _misaligned(rows, key_column, codes, texts)
            if off:
                misaligned.append((table["name"], off))
            continue
        checklist = _has(" ".join(_WORD.findall(fold(_CAMEL.sub(" ", str(table["name"]))))),
                         _CHECKLIST_NAMES)
        if found is None and not checklist:
            continue
        column, column_yes = found or (None, False)
        asked_columns = [
            name for name in _register_roles(table["columns"], table.get("labels") or {})[
                "requirement"] if table["columns"].index(name) != key_column]

        def asked_of(number, rows=rows):
            text = " ".join(str(rows[number][table["columns"].index(name)])
                            for name in asked_columns
                            if not _empty(rows[number][table["columns"].index(name)]))
            counted = _counted(text, records, documents) if text.strip() else None
            return counted if counted and counted[2] != "-" else None
        for number, key in (codes.items() if found else ()):
            verdict = verdicts.get(key, ("",))[0]
            cell = rows[number][position]
            state = _state(cell, column_yes)
            freed = False
            if verdict == "open" and state == "met":
                new = str(main_rows[verdicts[key][1]][status]).split(";")[0].strip()
                word = _list_wording(rows, position, column_yes).get("open")
                if checklist and word and fold(word).strip() != fold(new).strip() and \
                        len(_WORD.findall(fold(new))) > 3:
                    # 42/3 (UC20 .59 K10 "Eltérés: A feltételeknek 2 tétel felel meg ..."
                    # as the checklist's state): the list's own word, the matrix's text
                    # beside it, where the model's "Kész" would stay
                    told = " ".join(str(main_rows[verdicts[key][1]][main["columns"].index(
                        name)]) for name in roles["reasons"] if not _empty(
                            main_rows[verdicts[key][1]][main["columns"].index(name)]))
                    freed = (told.strip() or str(main_rows[verdicts[key][1]][status]).strip(),
                             main["name"])
                    new = word
            elif key not in verdicts and key in extra and extra[key][3] is not None \
                    and state == "met":
                # 41/1: "kész" for an item without the only source a rule allows
                new = _list_wording(rows, position, column_yes).get("open") or \
                    words["deviation"]
                if isinstance(extra[key][3], tuple) and extra[key][3][0] == "count":
                    # 42/3: the count the checklist's "igen" leaves out goes beside it
                    freed = (_rule_note(words, extra[key][3]), register[0]["name"])
            elif verdict == "met" and state == "open" and \
                    fold(str(cell)).strip().startswith(_UNVERIFIED_VALUES):
                # 40/5 (UC14 .57): KOV-12 "nem igazolt" in the table of risks, met in the
                # matrix, whose "met" passed review(): the evidence is there. Another
                # "open" ("hiányos" of a checklist) may judge something else: contradicted.
                new = str(main_rows[verdicts[key][1]][status]).split(";")[0].strip()
            elif verdict == "met" and state == "open" and _kind(cell) == "deviation" and \
                    (kept := computed(verdicts[key][1])):
                # 42/3 (AE3, UC20 .59 K11 "ELTÉRÉS" in the checklist): a "met" the engine
                # computes from the matrix row's own figures is no judgement to weigh; a
                # "hiányos" may still mean a missing document
                new = _list_wording(rows, position, column_yes).get("met") or \
                    str(main_rows[verdicts[key][1]][status]).split(";")[0].strip()
                if checklist:
                    freed = (words["computed"].format(said=kept[0], asked=kept[1]),
                             main["name"])
            elif key in cleared and checklist and verdict != "open" and state == "open":
                # 42/3: "HIÁNYPÓTLÁS" of an item the engine took off the list of deviations;
                # another table's state ("nincs tanúsítvány") is no verdict of the item
                new = _list_wording(rows, position, column_yes).get("met") or words["met"]
                freed = (words["computed"].format(said=cleared[key][0], asked=cleared[key][1]),
                         cleared[key][2])
            elif checklist and records and verdict != "open" and state == "met" and \
                    asked_of(number):
                # 42/3 (AE3, UC20 .59 K10 "igen" with REF-12, which may not be named):
                # fewer of a register's rows meet the conditions than the item asks for
                count, asked, ids = asked_of(number)
                new = _list_wording(rows, position, column_yes).get("open") or \
                    words["deviation"]
                first = ids.split(",")[0].strip()
                freed = (words["count"].format(count=count, asked=asked, said=ids),
                         next((record["name"] for record in records
                               if any(first in row for row in record["rows"])),
                              table["name"]))
            elif key in deviated and state == "met" and verdict != "met" and \
                    deviated[key][0] is not table:
                # 46/3 (AG5): the list of deviations names it, the table's state says met
                new = _list_wording(rows, position, column_yes).get("open") or \
                    words["deviation"]
                freed = (words["listed"].format(table=deviated[key][0]["name"]),
                         deviated[key][0]["name"])
            else:
                continue
            changes.append({"table": table["name"], "row": number, "column": column,
                            "old": cell, "new": new, "code": key,
                            "against": freed[1] if freed else main["name"]
                            if key in verdicts else register[0]["name"]})
            rows[number][position] = new
            if freed:
                for name in table["columns"]:
                    at = table["columns"].index(name)
                    if at in (position, key_column) or not _has(
                            _header(name, (table.get("labels") or {}).get(name)),
                            dict(_LIST_ROLES)["reasons"] + _SUPPLY_HEADERS + _ACTION_HEADERS):
                        continue
                    changes.append({"table": table["name"], "row": number, "column": name,
                                    "old": rows[number][at], "new": freed[0], "code": key,
                                    "against": freed[1], "note": True})
                    rows[number][at] = freed[0]
            if checklist:
                _align_available(table, rows, number, position, key_column, column_yes, new,
                                 key in verdicts and _available(
                                     main_rows[verdicts[key][1]], main["columns"], roles, {}),
                                 key, changes,
                                 freed[1] if freed else main["name"])
        against = [key for key in against if found and
                   any(code == key and _state(rows[number][position], column_yes) == "open"
                       for number, code in codes.items())]
        if against:
            contradicted.append((table["name"], against))
        # 46/3 (AG5, UC20 .62 run 3: K13 in the list of deviations, not in the state
        # table): a table of states that holds most of the listed items takes the rest
        held = set(codes.values())
        absent = sorted(key for key in deviated if key not in held and deviated[key][0]
                        is not table)
        if absent and (found or checklist) and len(held) >= KEY_SHARE * len(
                held | set(deviated)):
            wording = _list_wording(rows, position, column_yes) if found else {}
            for key in absent:
                source, source_row = deviated[key]
                row = _completion(
                    source, source_row, _register_roles(source["columns"],
                                                        source.get("labels") or {}),
                    table, rows, key_column, key, found, sparse=checklist,
                    given={"status": wording.get("open") or words["deviation"],
                           "reasons": words["listed"].format(table=source["name"])})
                if row is None:
                    continue
                additions.append({"table": table["name"], "code": key, "row": row,
                                  "against": source["name"], "register": True})
                rows.append(row)
                codes[len(rows) - 1] = key
        # 40/5 (AC6, UC20 .57): a checklist keyed by most of the matrix's codes takes the
        # rows it left out (K14 of the submission checklist), like a list of exceptions;
        # 41/1: most of all the items' codes, when the matrix judges only some of them
        listed = set(codes.values())
        judged = set(verdicts) | set(extra)
        left = [key for key in sorted(judged) if key not in listed]
        if not left or len(listed & judged) < KEY_SHARE * len(judged):
            continue
        wording = _list_wording(rows, position, column_yes) if found else {}
        completed = []
        for key in left:
            # 42/3 (UC20 .59 AE3): a checklist takes the item even with cells left empty
            # (an owner, a deadline): left out, the text only called it "to be added"
            if key in verdicts:
                state, number = verdicts[key]
                row = _completion(main, main_rows[number], roles, table, rows, key_column,
                                  key, found, sparse=checklist)
                source = main["name"]
            else:
                state, _, number, rule = extra[key]
                given = {"status": wording.get(state)}
                if state == "unverified":
                    given = {"status": words["unverified"], "reasons": words["left_out"]}
                if rule is not None:
                    given = {"status": wording.get("open") or words["deviation"],
                             "reasons": _rule_note(words, rule)}
                given.update(_asked(register, key, records))
                row = _completion(register[0], register[1][number], register[4], table,
                                  rows, key_column, key, found, given=given,
                                  sparse=checklist)
                source = register[0]["name"]
            if row is None:
                continue
            if found and wording.get(state) and key in verdicts:
                row[position] = wording[state]
            completed.append(key)
            addition = {"table": table["name"], "code": key, "row": row, "against": source}
            if key not in verdicts:
                addition["register"] = True
            additions.append(addition)
            rows.append(row)
            codes[len(rows) - 1] = key
        left = [key for key in left if key not in completed]
        if left:
            omitted.append((table["name"], left))
    # 41/1 (UC20 .58 run: the checklist itself the matrix, K14 left out): a matrix that is
    # no list of exceptions and holds most of the items takes those it left out, by rule
    held = set(main_codes.values())
    if matrix and register is not None and not _list_kinds(main["name"]) and \
            len(held) >= KEY_SHARE * len(set(register[2].values())):
        wording = _list_wording(main_rows, status, yes)
        for key in sorted(extra):
            state, _, number, rule = extra[key]
            if key in held or key in verdicts:
                continue
            given = {"status": wording.get(state)}
            if state == "unverified":
                given = {"status": words["unverified"], "reasons": words["left_out"]}
            if rule is not None:
                given = {"status": wording.get("open") or words["deviation"],
                         "reasons": _rule_note(words, rule)}
            if not given["status"]:
                continue
            given.update(_asked(register, key, records))
            row = _completion(register[0], register[1][number], register[4], main,
                              main_rows, main_key, key, (roles["status"], yes), given=given)
            if row is None:
                omitted.append((main["name"], [key]))
                continue
            additions.append({"table": main["name"], "code": key, "row": row,
                              "against": register[0]["name"], "register": True})
    resolved = _follow_deviations(keyed, main, main_rows, status if matrix else None,
                                  verdicts, extra, cleared, words, changes)
    if resolved:
        contradicted = [(name, [code for code in codes if code not in resolved])
                        for name, codes in contradicted]
        contradicted = [(name, codes) for name, codes in contradicted if codes]
    found = {"main": main["name"], "changes": changes, "omitted": omitted,
             "contradicted": contradicted, "misaligned": misaligned, "additions": additions,
             "tally": _tally(main_rows, main_codes, status) if matrix and others else []}
    if removals:
        found["removals"] = removals
    return found


def is_checklist(name):
    """Whether a table's or a step's name says it is a checklist."""
    return _has(" ".join(_WORD.findall(fold(_CAMEL.sub(" ", str(name or ""))))),
                _CHECKLIST_NAMES)


def asks_checklist(request):
    """46/3 (AG5): whether the request asks for a checklist ("adj beadási ellenőrzőlistát")."""
    text = " ".join(_WORD.findall(fold(str(request or ""))))
    return is_checklist(text) or bool(re.search(r"ellenorzo lista|check list", text))


def checklist_title(lang):
    return TEXT[_lang(lang)]["checklist"]


def built_checklist(tables, records=None, texts=None, lang="", wanted=()):
    """46/3 (AG5, UC20 .62: "Beadási ellenőrzőlista: nem készült el"): the checklist the
    request asks for, built by rule when its step failed or the plan left it out: a row for
    every item of the matrix (else of the table listing all the items, _register), the
    state the matrix judges (met, or its open status word), a rule's deviation (K13 without
    its approved price calculation), an item a list of exceptions names a deviation too.
    {"columns", "rows", "against", "codes"} (the columns' names in the result's language),
    None when no table holds the items."""
    keyed = []
    for table in tables:
        rows = [list(row) for row in table.get("rows") or []]
        found = _keys(table["columns"], rows)
        if found:
            keyed.append((table, rows, found[1], found[0]))
    matrices = [(len(set(codes.values())), position)
                for position, (table, rows, codes, _) in enumerate(keyed)
                if not is_checklist(table["name"])
                and _roles(table["columns"], table.get("labels") or {}, rows) is not None
                and not _split_verdicts(table["columns"], table.get("labels") or {}, rows)]
    main = roles = status = None
    main_rows, main_codes, verdicts = [], {}, {}
    if matrices:
        main, main_rows, main_codes, _ = keyed[max(matrices, key=lambda item: (
            item[0], -item[1]))[1]]
        roles = _roles(main["columns"], main.get("labels") or {}, main_rows)
        status = main["columns"].index(roles["status"])
        for number, key in main_codes.items():
            state = _state(main_rows[number][status], roles["yes"])
            if state is None:
                continue
            held = verdicts.get(key)
            if held is None or (held[0] == "met" and state == "open"):
                verdicts[key] = (state, number)
    register, extra = _register([item for item in keyed if not is_checklist(item[0]["name"])],
                                main, verdicts, records, texts, wanted)
    if main is None and register is None:
        return None
    words = TEXT[_lang(lang)]
    excepted = {code for other, _, other_codes, _ in keyed
                if _list_kinds(other["name"]) for code in other_codes.values()}
    order = []
    for codes in ([register[2]] if register else []) + [main_codes]:
        for number in sorted(codes):
            if codes[number] not in order:
                order.append(codes[number])
    if not order:
        return None
    asked_columns = {}
    if register:
        taken = register[0]["columns"]
        asked_columns = {"table": register, "columns": [
            taken.index(name) for name in register[4]["requirement"]]}
    rows = []
    for code in order:
        said = _question_of(code, records).get("requirement", "")
        if register and code in register[2].values() and not said:
            number = next(number for number, key in sorted(register[2].items())
                          if key == code)
            said = " ".join(str(register[1][number][position])
                            for position in asked_columns["columns"]
                            if not _empty(register[1][number][position]))
        if not said and code in verdicts and roles["requirement"]:
            row = main_rows[verdicts[code][1]]
            said = " ".join(str(row[main["columns"].index(name)])
                            for name in roles["requirement"]
                            if not _empty(row[main["columns"].index(name)]))
        if not said:
            said = _asked(register, code, records).get("requirement", "")
        promised = ""
        if code in verdicts and roles["commitment"]:
            row = main_rows[verdicts[code][1]]
            promised = " ".join(str(row[main["columns"].index(name)])
                                for name in roles["commitment"]
                                if not _empty(row[main["columns"].index(name)]))
        if not promised and register and code in register[2].values():
            number = next(number for number, key in sorted(register[2].items())
                          if key == code)
            promised = " ".join(
                str(register[1][number][register[0]["columns"].index(name)])
                for name in register[4]["commitment"] or register[4]["source"]
                if not _empty(register[1][number][register[0]["columns"].index(name)]))
        reasons = ""
        if code in extra and extra[code][3] is not None:
            state, kind, reasons = "open", "deviation", _rule_note(words, extra[code][3])
        elif code in verdicts:
            state, number = verdicts[code]
            kind = _kind(main_rows[number][status])
            if state == "open":
                reasons = " ".join(str(main_rows[number][main["columns"].index(name)])
                                   for name in roles["reasons"]
                                   if not _empty(main_rows[number][main["columns"].index(name)]))
        elif code in extra:
            state, kind = extra[code][0], extra[code][1]
        else:
            state, kind = "open", "unverified"
            reasons = words["left_out"]
        if state == "met" and code in excepted:
            state, kind = "open", "deviation"
        word = words["met"] if state == "met" else words[kind]
        rows.append([code, said, promised, word, reasons])
    columns = list(words["cols"])
    # the commitment is what the guard sets a "met" against; a column no row fills is out
    for position in (4, 2):
        if all(_empty(row[position]) for row in rows):
            columns.pop(position)
            for row in rows:
                row.pop(position)
    return {"columns": columns, "rows": rows,
            "against": (register[0] if register else main)["name"], "codes": order}


def _list_wording(rows, position, yes):
    """{"met": value, "open": value}: the words a list's own status column uses most for
    each state ("kész", "hiányos"), so a completed row reads like its siblings."""
    counts = {}
    for row in rows:
        value = row[position] if position < len(row) else None
        state = _state(value, yes)
        if state:
            text = str(value).strip()
            counts.setdefault(state, {}).setdefault(text, 0)
            counts[state][text] += 1
    found = {state: max(seen.items(), key=lambda item: (item[1], -len(item[0])))[0]
             for state, seen in counts.items()}
    if yes and len(found) < 2:
        # a yes/no column holding one of its words names the other in the same language
        words = {fold(text).strip() for seen in counts.values() for text in seen}
        for pair in (("igen", "nem"), ("yes", "no"), ("ja", "nein"), ("ja", "nej")):
            if words & set(pair):
                found.setdefault("met", pair[0])
                found.setdefault("open", pair[1])
                break
    return found


def _tally(rows, codes, status):
    """[(status, [codes])]: the matrix's codes by their status as written (its first
    part, "eltérés; ellenőrizendő" is "eltérés"), in the order of the rows (38/2)."""
    groups, seen = [], {}
    for number in sorted(codes):
        value = rows[number][status]
        if not isinstance(value, str) or not value.strip():
            continue
        shown = value.split(";")[0].strip()
        key = fold(shown).strip()
        if key not in seen:
            seen[key] = len(groups)
            groups.append((shown, []))
        if codes[number] not in groups[seen[key]][1]:
            groups[seen[key]][1].append(codes[number])
    return groups


def tally_note(lang, main, tally):
    """38/2 (UC20 .54): the matrix's verdicts counted from its rows, for the text that
    sums them up ("eltérés 6: K03, K05, K07, K10, K12, K13")."""
    if not tally:
        return ""
    items = "; ".join("%s %d: %s" % (shown, len(codes), ", ".join(codes))
                      for shown, codes in tally)
    return TEXT[_lang(lang)]["tally"].format(table=main, items=items)


# A list's column by its header, read from the matrix row (38/2): the role it takes.
_LIST_ROLES = (
    ("status", _STATUS_HEADERS + _CHECK_HEADERS),
    ("requirement", _REQUIREMENT_HEADERS + _QUESTION_HEADERS),
    ("commitment", _COMMITMENT_HEADERS),
    ("source", _SOURCE_HEADERS),
    ("reasons", _REASON_HEADERS + ("megjegyz", "comment", "note", "remark", "bemerk",
                                   "leiras", "descr", "beschreib", "beskriv", "elteres",
                                   "deviat", "abweich", "afvig")),
)


def _register_roles(columns, labels):
    """41/1: the roles of an item list without a status column (UC20 .58 "Vállalás-tervezet":
    KerdesAzon, kerdes, Valalas, ForrasDokumentum), for _completion."""
    roles = {"status": None, "inline": False, "requirement": [], "commitment": [],
             "source": [], "reasons": []}
    for column in columns:
        header = _header(column, labels.get(column))
        if _has(header, _COMMITMENT_HEADERS + ("valal",)) and \
                not _has(header, _OWNER_HEADERS):
            roles["commitment"].append(column)
        elif _has(header, _SOURCE_HEADERS):
            roles["source"].append(column)
        elif _has(header, _REQUIREMENT_HEADERS + _QUESTION_HEADERS):
            roles["requirement"].append(column)
    return roles


def _available(row, columns, roles, given):
    """42/3: whether the proof of a completed row is at hand, for a yes/no column of its
    list ("Forrás_elérhető"): a source (else a commitment) is named, and no rule found it
    missing."""
    if "reasons" in given:
        return False
    for role in ("source", "commitment"):
        picked = [name for name in roles.get(role) or () if name in columns]
        if picked:
            return any(not _empty(row[columns.index(name)]) and
                       not fold(row[columns.index(name)]).strip().startswith(_NONE_PREFIXES)
                       for name in picked)
    return None


def _flag_word(rows, position, wanted):
    """The yes or no word a list's own column uses ("igen" / "nem"); None when its values
    are no flags."""
    values = [row[position] for row in rows if position < len(row)
              and isinstance(row[position], str) and row[position].strip()]
    flags = [(value.strip(), _flag(value)) for value in values]
    if not values or sum(1 for _, flag in flags if flag is not None) < VERDICT_SHARE * len(values):
        return None
    return next((value for value, flag in flags if flag is wanted), "")


def _completion(main, row, roles, table, rows, key_column, code, found, given=None,
                sparse=False):
    """38/2 (UC20 .54): the row a list of exceptions lacks, built from the matrix row of
    its code: a column of the same header takes its value, another one the value of its
    role (status, reasoning, requirement, commitment, source; a list's "Eltérés" its
    reasoning). None when half of the list's other columns would stay empty (an owner, a
    deadline): the model completes it; `sparse` (42/3, a checklist) keeps the row with
    them empty. `given`: {role: value} a role takes instead (41/1: the status and the
    reasoning of a row built from the item list). A column of yes/no values (42/3:
    "Forrás_elérhető") takes its own word for whether the row's source is at hand."""
    given = given or {}
    columns, labels = table["columns"], table.get("labels") or {}
    main_labels = main.get("labels") or {}

    def own(column, label):
        return " ".join(_WORD.findall(fold(_CAMEL.sub(" ", str(label or column)))
                                      .replace("_", " ")))
    same = {own(column, main_labels.get(column)): position
            for position, column in enumerate(main["columns"])}
    width = len(row)
    status = found[0] if found else None
    available = _available(row, main["columns"], roles, given)
    values, filled = [], 0
    for position, column in enumerate(columns):
        if position == key_column:
            values.append(code)
            continue
        value = None
        match = same.get(own(column, labels.get(column)))
        flag = _flag_word(rows, position, available) \
            if column != status and available is not None else None
        if column == status and "status" in given:
            value = given["status"]
        elif flag is not None:
            value = flag
        elif match is not None and match < width:
            value = row[match]
        else:
            header = own(column, labels.get(column))
            for role, stems in _LIST_ROLES:
                if column == status:
                    role = "status"
                elif not _has(header, stems):
                    continue
                if role in given:
                    value = given[role]
                    break
                if role == "status" and roles["status"] is None:
                    break
                if role == "status":
                    picked = [roles["status"]]
                else:
                    picked = [name for name in roles[role] if name != roles["status"]]
                    if not picked and role == "reasons" and roles["inline"]:
                        picked = [roles["status"]]
                if picked and picked[0] is not None:
                    value = row[main["columns"].index(picked[0])]
                break
        if value not in (None, ""):
            filled += 1
        values.append(value)
    if len(columns) < 2 or (filled * 2 < len(columns) - 1 and not sparse):
        return None
    return values


def _misaligned(rows, key, codes, texts):
    """36/2 (UC20 .53): the codes of a list's rows that do not hold their own item's
    content, set against the item's matrix row (`texts`: {code: its text}): a row empty in
    most of the columns its sibling rows fill (K05's row), or one with a figure of a count,
    or of a unit its matrix row uses, that the row gives none of (K12's row holding the
    references' "300 db"): no cell of the row traces a figure to the matrix row. The list
    is matched by code, not by its order."""
    if len(rows) < 2:
        return []

    def blank(value):
        return value is None or (isinstance(value, str) and not value.strip())

    width = max(len(row) for row in rows)
    filled = [sum(1 for row in rows if position < len(row) and not blank(row[position]))
              for position in range(width)]
    found = set()
    for number, code in codes.items():
        own = texts.get(code)
        if own is None:
            continue
        row = list(rows[number]) + [None] * (width - len(rows[number]))
        siblings = len(rows) - 1
        expected = [position for position in range(width) if position != key
                    and (filled[position] - (0 if blank(row[position]) else 1)) * 2 > siblings]
        empty = [position for position in expected if blank(row[position])]
        if expected and len(empty) * 2 > len(expected):
            found.add(code)
            continue
        units = {unit for _, unit in _figures(own)}
        if not units:
            continue
        # 41/1 (UC20 .58, the checklist as the matrix): a row is its own item's when one of
        # its cells holds a figure of the matrix row ("±0,3%" asked), though another gives
        # the commitment's figure the matrix does not hold ("±0,5%" offered)
        foreign = traced = False
        for position, value in enumerate(row):
            if position == key or not isinstance(value, str):
                continue
            figures = [(figure, unit) for figure, unit in _figures(value)
                       if unit in units or unit == "count" or unit.startswith("~")]
            if not figures:
                continue
            if any(_traced(figure, unit, own, own) for figure, unit in figures):
                traced = True
            else:
                foreign = True
        if foreign and not traced:
            found.add(code)
    return sorted(found)
