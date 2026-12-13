"""Which Office chat questions must be answered from the drive's documents only
(test report 4, R-K11).

The Spark runs the chat on the hybrid profile (ADAPTER_CHAT_POLICY=locked_hybrid):
general knowledge may answer a general question. Asked "Milyen titkosítással
dolgozik a vivesecbox?" when the search missed the FAQ, the model said there was
no document and then described "TLS and AES-256" as the box's encryption; asked
about a forgotten password, it described an e-mail reset link. Neither is in the
documents, and both are wrong about the product.

Deterministically, before the model is called:

- `reason()`: a question about the box, the ViVeSec products, the user's own
  company or its documents, or about a security or product attribute
  (encryption, password, recovery, backup, access, licence, warranty...), one
  that points at files (named, selected, a code or a folder), or one about a
  record, a case or what a document says ("Milyen diagnózis szerepel az MR
  elrendelésénél?", "a szerződés szerint", "in the minutes"; test 6, V2) is
  source-bound: it takes the grounded path (the passages, or the box's "not
  found, I searched here" text without a model call, and the ungrounded-number
  check). A general question ("Mi az a meniscus?", "Hogyan írjak felmondást?")
  stays hybrid;
- `admits_missing()`: a hybrid answer without a citation that says the documents
  do not cover the question was a document question after all: the box's "not
  found" text replaces it;
- `general_note()`: a hybrid answer without a citation is marked as general
  knowledge under the answer, and its amounts and percentages the sources do not
  hold are named as unchecked (`unsourced_figures()`, `figures_note()`; test 5, Q3);
  not when its markers were only grouped ("[#1, #3]", `split_citations()`) or its
  own words are the passages' (`drawn_from()`; X41).
"""
import os
import re
import unicodedata

import arith_check

# Names that make a question about this box, its maker or its products. Matched
# as the start of a word of the accent-folded question ("vivesecboxon").
PRODUCT_TERMS = ("vivesec", "vivetech", "aibox", "ai box", "office ai", "matrix ai")
# "a box", "boxot", "the box": the user's own appliance in this chat.
_BOX = re.compile(r"^box(?:ot|on|ban|ba|ra|rol|bol|hoz|nak|nal|tol|om|od|unk\w*|es)?$")

# The user's own company or data: "cégünk", "nálunk", "adataim", "our", "unser", "vores".
_OWN = re.compile(
    r"\b(?:cegunk\w*|nalunk|vallalatunk\w*|irodank\w*|termekeink\w*|termekunk\w*|"
    r"ugyfeleink\w*|szerzodesunk\w*|szerzodeseink\w*|arlistank\w*|dolgozoink\w*|"
    r"munkatarsaink\w*|adata(?:im|ink)\w*|fajljai(?:m|nk)\w*|"
    r"our|ours|unser\w*|vores)\b")

# Security and product attributes: a fact about them is a fact about the product
# or the company, never a general one (accent-folded word starts).
TOPIC_STEMS = (
    # Hungarian
    "titkosit", "jelszo", "jelszav", "helyreallit", "visszaallit", "mentes", "hozzafer",
    "fer hozza", "ferhet hozza", "jogosult", "licenc", "licensz", "garanci", "kulcscsere",
    "ketlepcsos", "ketfaktoros", "adatvedelm", "gdpr",
    # English
    "encrypt", "password", "passphrase", "recover", "backup", "back up", "licence",
    "license", "licensing", "warranty", "permission", "access control", "two-factor",
    "two factor", "2fa", "mfa", "totp",
    # German
    "verschlussel", "passwort", "kennwort", "wiederherstell", "sicherung", "lizenz",
    "garantie", "berechtigung", "zugriffsrecht", "dsgvo", "zwei-faktor",
    # Danish
    "krypter", "adgangskode", "gendan", "sikkerhedskopi", "licens", "garanti", "rettighed",
    "adgangsret", "tofaktor", "to-faktor",
)
# A request to write or draft something is not a fact question by its topic
# alone ("Írj egy jelszó-szabályzatot"); a product name still binds it.
_DRAFT = re.compile(
    r"^(?:kerlek\s+|please\s+|bitte\s+)?(?:irj|fogalmazz|szerkessz|javasolj|otletelj|"
    r"write|draft|compose|suggest|brainstorm|schreib\w*|entwirf|verfasse|skriv|foresla)\b")

REASON_POINTED, REASON_PRODUCT, REASON_OWN, REASON_TOPIC = "pointed", "product", "own", "topic"
REASON_DOCUMENT = "document"

# Test 6 (V2): a question about a record, a case or a document's content ("Milyen diagnózis
# szerepel az MR elrendelésénél?") is answered from the documents; the hybrid path filled
# it in from general knowledge. Accent-folded word stems of the documents (HU, EN, DE, DA).
# Long stems also end a compound word ("munkaszerződés", "CAPA-nyilvántartás", "Arbeitsvertrag",
# "ansættelseskontrakt"; `_nouns`). "kerelm": "kérelmek".
_DOC_HU = (
    "dokumentum", "dokumentacio", "irat", "ugyirat", "akta", "dosszie", "fajl", "file",
    "mappa", "szerzodes", "megallapodas", "modositas", "jegyzokonyv", "emlekezteto",
    "feljegyzes", "jegyzet", "jegyzek", "beszamolo", "jelentes", "riport", "kimutatas",
    "osszesito", "osszefoglalo", "nyilvantartas", "tablazat", "munkalap", "lista", "szamla",
    "nyugta", "bizonylat", "elszamolas", "ajanlat", "rendeles", "szallitolevel", "igazolas",
    "tanusitvany", "okirat", "okmany", "kerelem", "igeny", "beadvany", "keresetlevel",
    "hatarozat", "vegzes", "itelet", "panasz", "reklamacio", "hibajegy", "kerdoiv", "palyazat",
    "kiiras", "specifikacio", "szabalyzat", "eljarasrend", "kezikonyv", "utmutato", "leiras",
    "tajekoztato", "prezentacio", "email", "levelezes", "level", "oneletrajz", "cv", "lelet",
    "zarojelentes", "ambulans", "beutalo", "korlap", "epikriz", "melleklet", "fejezet",
    "bekezdes", "zaradek", "naplo", "audit", "kerelm", "karton", "szakvelemeny",
    "koltsegterv", "papir", "jelenleti iv", "kotveny",
)
_DOC_EN = (
    "documents?", "documentation", "docs?", "files?", "folders?", "contracts?", "agreements?",
    "amendments?", "minutes", "reports?", "invoices?", "receipts?", "quotes?", "quotations?",
    "offers?", "proposals?", "purchase orders?", "polic(?:y|ies)", "letters?", "e?mails?",
    "memos?", "notes", "records", "logs?", "spreadsheets?", "checklists?", "claims?",
    "referrals?", "certificates?", "questionnaires?", "tenders?", "rf[pq]s?",
    "specifications?", "specs?", "manuals?", "handbooks?", "sops?", "cvs?", "resumes?",
    "attachments?", "appendix", "appendices", "annex(?:es)?", "sections?", "chapters?",
    "paragraphs?", "transcripts?", "decks?", "presentations?", "tickets?", "complaints?",
    "judg(?:e)?ments?", "rulings?", "filings?", "case files?", "dossiers?", "ledgers?",
    "medical records?", "audits?", "ndas?", "disputes?", "lawsuits?", "diar(?:y|ies)",
    "bills? of lading", "waybills?", "written warnings?", "notices?", "spec sheets?",
    "data sheets?",
)
_DOC_DE = (
    "dokument", "datei", "akte", "vertrag", "vereinbarung", "protokoll", "bericht", "rechnung",
    "angebot", "bestellung", "brief", "email", "mail", "notiz", "vermerk", "liste", "tabelle",
    "formular", "antrag", "bescheid", "beschluss", "urteil", "klageschrift", "uberweisung",
    "befund", "anordnung", "zertifikat", "nachweis", "fragebogen", "ausschreibung",
    "spezifikation", "handbuch", "anleitung", "richtlinie", "lebenslauf", "anhang", "abschnitt",
    "kapitel", "absatz", "unterlagen", "ordner", "vorgang", "gutachten", "aufstellung", "audit",
    "tagebuch", "kostenplan", "abmahnung", "police", "ruckruf",
)
_DOC_DA = (
    "dokument", "fil", "mappe", "kontrakt", "aftale", "tillæg", "referat", "rapport", "faktura",
    "tilbud", "bestilling", "brev", "email", "mail", "notat", "regneark", "skema", "ansøgning",
    "afgørelse", "henvisning", "journal", "epikrise", "attest", "certifikat", "udbud",
    "specifikation", "manual", "vejledning", "procedure", "politik", "cv", "bilag", "afsnit",
    "kapitel", "kapitl", "protokol", "kvittering", "erklæring", "sag", "checkliste",
    "korrespondance", "audit", "dagbog", "police",
)


def _nouns(stems, compound):
    """The stems as a regex; a stem of `compound` letters or more also ends a compound word
    ("munkaszerződés", "CAPA-nyilvántartás", "Arbeitsvertrag")."""
    return "(?:%s)" % "|".join(
        (r"[\w-]{0,24}" if len(stem) >= compound else "") + stem
        for stem in sorted(stems, key=len, reverse=True))


_W = r"[\w./'-]{1,24}"  # a word between the determiner and the noun: "MR", "v2", "8.1", "2026-os"
_HU_STEM = r"(?!hatarozatlan)" + _nouns(_DOC_HU, 5)
_HU_NOUN = _HU_STEM + r"\w*"
# a, az, ez, melyik ... (not "egy": "egy szerződésben" is any contract)
_HU_DET = (r"(?:a|az|e|ez|ezen|azon|ebben|abban|ebbol|abbol|ennek|annak|fenti|alabbi|"
           r"mellekelt|csatolt|feltoltott|kijelolt|beerkezett|melyik|mely|hany|hanyadik)")
_HU_DEF = r"\b%s(?:\s+%s){0,3}?\s+%s" % (_HU_DET, _W, _HU_NOUN)
# Which one, how many: not when choosing ("Melyik a legjobb szerződéstípus?").
_HU_CHOICE = (r"\b(?:legjobb|erdemes|ajanlott|celszeru|kell|kellenek|szukseges\w*|"
              r"valasszak|valasszam|hasznaljak)\b")
_HU_PATTERNS = (
    # "az MR elrendelésénél", "a jegyzőkönyvben", "a számlán", "melyik iratból"
    r"\b%s(?:\s+%s){0,4}?\s+%s-?(?:ban|ben|bol|nal|nel|n)\b" % (_HU_DET, _W, _HU_NOUN),
    # "a szerződés 8.1 pontjában", "a jegyzőkönyv 2. mellékletében"
    r"%s(?:\s+%s){0,2}?\s+(?:pontj|fejezet|bekezdes|melleklet|sor|oldal|resz|tetel|rovat|"
    r"mezo)\w*(?:ban|ben|bol|nal|nel|n)\b" % (_HU_DEF, _W),
    # "a szerződés (8.1 pontja) szerint / alapján"
    r"%s(?:\s+%s){0,2}?\s+(?:szerint|alapjan|ertelmeben)\b" % (_HU_DEF, _W),
    # "a CNC gépek karbantartási szerződése": a document of something ("a szó jelentése",
    # "a fa levele" are not)
    r"\b%s(?:\s+%s){1,3}?\s+(?!jelentes|level|leiras)%s(?:a|e|ja|je|ai|ei|jai|jei)\b"
    % (_HU_DET, _W, _HU_STEM),
    # "az ügyben", "melyik ügy(ben)", "ügyirat", "ügyszám" ("az úgy" is not an "ügy")
    r"\b(?:az|ebben az|abban az|adott|emlitett|mindket|ket|egyik|masik|melyik|mely|hany)\s+"
    r"ugy(?:ben|ek\w*|ei\w*|eben|ehez|et|nek|re|rol|bol|hoz)\b",
    r"\b(?:melyik|mely|hany)\s+ugy\b", r"\bugy(?:irat|szam|akta)\w*",
    # "a Horváth kontra Rózsa Bt. ügyben"
    r"\bkontra\b",
)
# "Melyik decemberi számla", "Hány szerződés"
_HU_WHICH = r"\b(?:melyik|mely|hany)(?:\s+%s)?\s+%s\b" % (_W, _HU_NOUN)
# "Mit tartalmaz a szerződés?", "Mit ír elő a szabályzat?", "a jegyzőkönyv szövege";
# "Foglald össze a szabályzat lényegét", "Ki írta alá a megbízási szerződést?"
_HU_VERB = (r"\b(?:tartalmaz\w*|tartalma\w*|szovege\w*|ir|irja|irnak|irt|irtak|"
            r"mond|mondja|mondanak|allit\w*|emlit\w*|rogzit\w*|feltuntet\w*|"
            r"eloir\w*|elo\s+ir\w*|olvashato|kiderul\w*|derul\s+ki|"
            r"foglald|foglalja|osszegezd|osszegezze|osszesitsd|osszesitse|kivonatold|"
            r"sorold fel|listazd|keresd meg|keresse meg|mutasd meg|mutassa meg|"
            r"ir(?:ta|tak|tad|tam)?\s+(?:meg\s+)?ala|alairta|alairtak|alairt|alairva|"
            r"hagyta jova|hagytak jova|jovahagyta|jovahagytak|javasol\w*|szol|szolnak|"
            r"nezd meg|nezze meg|benne van|benne vannak|benne volt)\b")
# ... with the document as the subject or object ("a szerződés", "a fájlok", "a jegyzőkönyve",
# "a szerződést"), not "a szerződésről" ("Mit ír elő a Ptk. a szerződésről?" asks the law).
_HU_DEF_NOUN = (r"\b%s(?:\s+%s){0,3}?\s+%s(?:e|a|ek|ok|ak|ei|ai|je|ja|jei|jai|i|k|t|et|at|"
                r"ot|eket|okat|akat|jet|jat)?\b" % (_HU_DET, _W, _HU_STEM))
# Indicative only: "szerepeljen", "kell szerepelnie" ask what should be in a document.
_HU_LISTED = (r"\b(?:szerepel|szerepelnek|szerepelt|szerepeltek|fel van tuntetve|"
              r"van feltuntetve|le van irva|van leirva|van rogzitve)\b")
_HU_INDEF = r"\begy(?:\s+%s){0,2}?\s+%s\b" % (_W, _HU_NOUN)

_EN_NOUN = "(?:%s)" % "|".join(_DOC_EN)
_EN_DET = (r"(?:the|this|that|these|those|attached|uploaded|enclosed|above|following|"
           r"provided|given|said|my|your|which)")
_EN_CHOICE = (r"\b(?:need|needed|should|best|recommend\w*|required|must|do i|to use|"
              r"necessary)\b")
_EN_PATTERNS = (
    # "in the minutes", "according to the contract", "on the attached invoice"
    r"\b(?:in|inside|within|from|on|under|per|according to|based on|as per|pursuant to)\s+"
    r"%s(?:\s+%s){0,3}?\s+%s\b" % (_EN_DET, _W, _EN_NOUN),
    # "the contract says", "What does the report mention", "the agreement allow"
    r"\b(?:the|this|that|these|those|which)(?:\s+%s){0,2}?\s+%s\s+(?:say|says|said|state|"
    r"states|stated|mention|mentions|mentioned|list|lists|contain|contains|specify|specifies|"
    r"show|shows|indicate|indicates|note|notes|stipulate|stipulates|require|requires|"
    r"provide|provides|record|records|refer|refers|allow|allows|permit|permits|cover|covers|"
    r"include|includes|define|defines|prohibit|prohibits)\b" % (_W, _EN_NOUN),
    # "Summarize the latest email thread", "find the clause about termination"
    r"\b(?:summari[sz]e|find|locate|pull up|show me|list|extract|quote)\s+(?:all\s+)?"
    r"(?:the|this|that|these|those|my)(?:\s+%s){0,3}?\s+(?:%s|clauses?|findings?)\b"
    % (_W, _EN_NOUN),
    # "Did the client sign the NDA?", "Who signed the contract"
    r"\bsign(?:ed)?\s+(?:the|this|that|my)(?:\s+%s){0,2}?\s+%s\b" % (_W, _EN_NOUN),
    # "in the Miller case", "in the Thompson dispute" (not "in the worst case")
    r"\b(?:in|from|on|for)\s+the\s+(?!(?:worst|best|base|edge|use|test|general|same|latter|"
    r"former|first|second|last|extreme|typical|special|likely|unlikely|rare|simple|other|"
    r"opposite|ideal|normal|usual)\b)[\w.'-]+\s+(?:case|matter|litigation)\b(?!\s+of)",
)
_EN_WHICH = r"\bwhich(?:\s+%s)?\s+%s\b" % (_W, _EN_NOUN)
_EN_LISTED = (r"\b(?:is|are|was|were|be|been)(?:\s+\S+){0,3}?\s+(?:mentioned|stated|"
              r"listed|recorded|documented|noted|specified|written down|cited)\b")
_EN_INDEF = r"\b(?:a|an|any|every)(?:\s+%s){0,2}?\s+%s\b" % (_W, _EN_NOUN)

# "Berechnung" (a calculation) is no "Rechnung".
_DE_NOUN = r"(?!berechnung)" + _nouns(_DOC_DE, 5) + r"\w{0,3}"
_DE_CHOICE = r"\b(?:brauche\w*|benotige\w*|sollte\w*|soll|beste\w*|empfohlen\w*|muss|mussen)\b"
_DE_PATTERNS = (
    # "im Protokoll", "laut Vertrag", "gemäß dem Angebot", "auf der Rechnung"
    r"\b(?:im|in\s+(?:der|den|dem|diesem|dieser|diesen|welche[mnr]?)|aus\s+(?:dem|der|den|"
    r"diesem|dieser)|laut(?:\s+(?:dem|der|den))?|gemass(?:\s+(?:dem|der|den))?|"
    r"nach\s+(?:dem|der|den)|auf\s+(?:dem|der|den))(?:\s+%s){0,3}?\s+%s\b" % (_W, _DE_NOUN),
    # "der Bericht erwähnt"
    r"\b(?:der|die|das|dem|den|dieser|diese|dieses|welche[rsm]?)(?:\s+%s){0,2}?\s+%s\s+"
    r"(?:sagt|sagen|steht|stehen|erwahnt|erwahnen|enthalt|enthalten|nennt|nennen|besagt|"
    r"regelt|zeigt|zeigen|listet|vorsieht|sieht|erlaubt)\b" % (_W, _DE_NOUN),
    r"\bin\s+welche[mnr]?\s+(?:fall|akte|vorgang|verfahren)\b",
)
# "Was sagt der Vertrag", "Fasse die Unterlagen zusammen", "Wer hat den Vertrag
# unterschrieben" (the verb and the document searched apart)
_DE_VERB = (r"\b(?:sagt|sagen|besagt|regelt|enthalt|enthalten|erwahnt|nennt|zeigt|fasse|"
            r"fassen|finde|finden|zeige|unterschrieben|unterzeichnet|zusammen|deckt|abdeckt|"
            r"umfasst|vorsieht)\b")
_DE_DEF_NOUN = (r"\b(?:der|die|das|den|dem|des|dieser|diese|dieses)(?:\s+%s){0,2}?\s+%s\b"
                % (_W, _DE_NOUN))
_DE_WHICH = r"\bwelche[nrsm]?(?:\s+%s)?\s+%s\b" % (_W, _DE_NOUN)
_DE_LISTED = r"\b(?:erwahnt|aufgefuhrt|aufgelistet|vermerkt|festgehalten|angefuhrt)\b"
_DE_INDEF = r"\b(?:ein|eine|einem|einer|einen|eines)(?:\s+%s){0,2}?\s+%s\b" % (_W, _DE_NOUN)

_DA_NOUN = _nouns(_DOC_DA, 6)
# The definite form: "kontrakten", "referatet", "tilbuddet", "protokollen"
_DA_DEF_NOUN = r"%s(?:en|et|erne|ene|n|t|ne|det|tet|len|ken|ten)\b" % _DA_NOUN
_DA_CHOICE = r"\b(?:skal|bør|bedste|anbefal\w*|kræve\w*|brug\w*|nødvendig\w*)\b"
_DA_PATTERNS = (
    # "i kontrakten", "ifølge referatet", "på fakturaen", "i denne aftale"
    r"\b(?:i|ifølge|fra|pa|under|ud fra|af)\s+(?:%s\s+){0,2}?%s" % (_W, _DA_DEF_NOUN),
    r"\b(?:i|ifølge|fra|pa|under|ud fra)\s+(?:denne|dette|disse|den|det|de|hvilken|hvilket|"
    r"hvilke)(?:\s+%s){0,2}?\s+%s\w*\b" % (_W, _DA_NOUN),
    r"\bhvilk(?:en|et|e)\s+sag\w*\b",
    # "i medarbejderens fratrædelsesaftale"
    r"\b(?:i|ifølge|fra|pa)\s+\w+s\s+%s\w*\b" % _DA_NOUN,
    # "hvad siger henvisningen", "opsummer korrespondancen", "hvem har underskrevet kontrakten"
    r"\b(?:siger|sagde|nævner|indeholder|viser|angiver|beskriver|opsummer|sammenfat|find|vis|"
    r"underskrevet|underskrev)\s+(?:%s\s+){0,2}?%s" % (_W, _DA_DEF_NOUN),
    r"\b%s\s+(?:siger|sagde|nævner|indeholder|viser|angiver|beskriver|tillader)\b"
    % _DA_DEF_NOUN,
)
_DA_WHICH = r"\bhvilk(?:en|et|e)(?:\s+%s)?\s+%s\w*\b" % (_W, _DA_NOUN)
_DA_LISTED = (r"\b(?:star\s+(?:der\s+)?(?:i|pa)|nævnt|nævnes|nævner|fremgar|opført|anført|"
              r"angivet|registreret)\b")
_DA_INDEF = r"\b(?:en|et)(?:\s+%s){0,2}?\s+%s\b" % (_W, _DA_NOUN)

_DOC_PATTERNS = re.compile("|".join(_HU_PATTERNS + _EN_PATTERNS + _DE_PATTERNS + _DA_PATTERNS))
_WHICH = ((re.compile(_HU_WHICH), re.compile(_HU_CHOICE)),
          (re.compile(_EN_WHICH), re.compile(_EN_CHOICE)),
          (re.compile(_DE_WHICH), re.compile(_DE_CHOICE)),
          (re.compile(_DA_WHICH), re.compile(_DA_CHOICE)))
_VERB_AND_NOUN = ((re.compile(_HU_VERB), re.compile(_HU_DEF_NOUN)),
                  (re.compile(_DE_VERB), re.compile(_DE_DEF_NOUN)))
# A question is short; a long pasted text is judged by its start (and stays fast).
_MAX_CHARS = 2000
_LISTED = re.compile("|".join((_HU_LISTED, _EN_LISTED, _DE_LISTED, _DA_LISTED)))
_INDEF = re.compile("|".join((_HU_INDEF, _EN_INDEF, _DE_INDEF, _DA_INDEF)))
# Asked in general: "Mi szerepel általában egy munkaszerződésben?"
_GENERIC = re.compile(
    r"\b(?:altalaban|altalanossagban|altalanosan|tipikusan|jellemzoen|rendszerint|"
    r"szokasosan|usually|typically|generally|in general|normally|commonly|"
    r"normalerweise|ublicherweise|allgemein|typischerweise|grundsatzlich|"
    r"normalt|typisk|generelt|sædvanligvis|almindeligvis)\b")
# What a document should hold, how to write it: "Mit írjak a levélben?", "Mi szerepeljen
# egy felmondólevélben?", "Mi a számla kötelező tartalma?", "What should I write …?"
_ADVICE = re.compile(
    r"\b(?:irjak|irjam|fogalmazzak|fogalmazzam|kezdjem|zarjam|szerkesszem|"
    r"szerepeljen\w*|szerepelnie|szerepelniuk|kell(?:ene)? szerepel\w*|"
    r"tartalmaznia|tartalmazniuk|kell(?:ene)? tartalmaz\w*|kotelezo tartalm\w*|"
    r"should i (?:write|include|put|say|mention)|do i (?:write|phrase|word|format)|"
    r"how (?:to|do i|should i|can i) (?:write|phrase|word|draft|structure)|"
    r"soll(?:te)? ich (?:schreiben|formulieren|erwahnen)|"
    r"skal jeg skrive|bør jeg skrive|hvordan skriver jeg)\b")


def _document(text):
    """Does the (folded) question ask about a record, a case or a document's content?"""
    text = re.sub(r"\be-mail", "email", text[:_MAX_CHARS])
    if _GENERIC.search(text) or _ADVICE.search(text):
        return False
    if _DOC_PATTERNS.search(text):
        return True
    if any(which.search(text) and not choice.search(text) for which, choice in _WHICH):
        return True
    if any(verb.search(text) and noun.search(text) for verb, noun in _VERB_AND_NOUN):
        return True
    return _LISTED.search(text) is not None and not _INDEF.search(text)


def fold(text):
    plain = unicodedata.normalize("NFKD", (text or "").casefold())
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())


def own_terms(env=None):
    """ADAPTER_OFFICE_OWN_TERMS: further product or company names (comma separated)."""
    raw = (env if env is not None else os.environ).get("ADAPTER_OFFICE_OWN_TERMS", "")
    return [term for term in (fold(t) for t in raw.split(",")) if len(term) >= 2]


def _starts_word(text, term):
    return re.search(r"(?<![a-z0-9])" + re.escape(term), text) is not None


def reason(question, names=(), pointed=False):
    """Why an Office chat question must be answered from the documents only, or
    None when general knowledge may answer it. `names` are further product or
    company names (the company profile's name, own_terms()); `pointed` that the
    question named or selected files, or a code or a folder narrowed the search."""
    if pointed:
        return REASON_POINTED
    text = fold(question)
    if not text:
        return None
    words = re.findall(r"[a-z0-9]+", text)
    if any(_starts_word(text, term) for term in PRODUCT_TERMS) or any(
            _BOX.match(word) for word in words):
        return REASON_PRODUCT
    if any(_starts_word(text, term) for term in (fold(n) for n in names or ()) if len(term) >= 2):
        return REASON_PRODUCT
    if _OWN.search(text):
        return REASON_OWN
    if not _DRAFT.match(text) and any(_starts_word(text, stem) for stem in TOPIC_STEMS):
        return REASON_TOPIC
    if _document(text):
        return REASON_DOCUMENT
    return None


def sourced_history(history):
    """The history a source-bound answer may build on: an exchange whose answer
    cited no document (a general-knowledge answer of the hybrid chat, or one that
    found nothing) is left out, so its claims are not reused as facts; task turns
    and the turns without a pair stay."""
    turns = list(history or [])
    out, i = [], 0
    while i < len(turns):
        turn = turns[i]
        nxt = turns[i + 1] if i + 1 < len(turns) else None
        if (turn.get("role") == "user" and nxt is not None and nxt.get("role") == "assistant"
                and not turn.get("task") and not nxt.get("task")):
            if nxt.get("sources"):
                out += [turn, nxt]
            i += 2
            continue
        out.append(turn)
        i += 1
    return out


# A hybrid answer saying the documents do not cover the question (HU, EN, DE, DA;
# accent-folded): the model took it for a document question.
_MISSING = re.compile(
    r"(?:"
    r"\b(?:dokumentum\w*|fajl\w*|forras\w*|reszlet\w*|anyag\w*)\b[^.!?\n]{0,50}"
    r"\b(?:nincs|nem (?:tartalmaz|szerepel|talalhato|emlit|ter ki|derul ki))\w*"
    r"|\b(?:nincs|nem talalhato|nem talaltam|nem szerepel|nem all rendelkezesre)\w*\b"
    r"[^.!?\n]{0,50}\b(?:dokumentum\w*|fajl\w*|forras\w*)"
    r"|\b(?:documents?|files?|sources?|passages?|context)\b[^.!?\n]{0,40}"
    r"\b(?:do not|don't|does not|doesn't|contain no|provide no|mention no|lack)\b"
    r"|\b(?:no|not)\b[^.!?\n]{0,30}\b(?:information|details?|data|mention)\b[^.!?\n]{0,40}"
    r"\b(?:in|from) the (?:documents?|files?|provided|supplied|context|sources?)\b"
    r"|\b(?:dokument\w*|dateien?|quellen?|unterlagen)\b[^.!?\n]{0,40}\b(?:keine?|nicht)\b"
    r"|\bkeine?\b[^.!?\n]{0,30}\b(?:informationen?|angaben?|daten)\b[^.!?\n]{0,30}"
    r"\b(?:dokument\w*|dateien?|unterlagen)"
    r"|\b(?:dokument\w*|filer\w*|kilder?)\b[^.!?\n]{0,40}\b(?:ikke|ingen)\b"
    r"|\bingen\b[^.!?\n]{0,30}\b(?:oplysninger|information|data)\b[^.!?\n]{0,30}"
    r"\b(?:dokument\w*|filer\w*)"
    # Test 8 (X15, UC47 Q2): the box's own not-found sentence (llm.no_detail) in the
    # model's words, "A keresés nem hozott a kérdéshez releváns részletet".
    r"|\bkereses\w*\b[^.!?\n]{0,30}\bnem (?:hozott|talalt)\b"
    r"|\b(?:nem|nincs\w*)\b[^.!?\n]{0,40}\brelevans (?:reszlet|talalat|informacio|adat)\w*"
    r"|\bsearch\w*\b[^.!?\n]{0,30}\b(?:found|returned) no\b"
    r"|\bno relevant (?:passages?|details?|information)\b"
    r"|\bsuche\b[^.!?\n]{0,40}\bkeine\b"
    r"|\bkeine relevanten? (?:stellen?|angaben|informationen)\b"
    r"|\bs[oø]gning\w*\b[^.!?\n]{0,30}\bfandt ingen\b"
    r"|\bingen relevant\w* (?:passage|oplysning)\w*"
    r")")


def admits_missing(answer):
    """Does an answer say that the documents do not cover the question?"""
    return _MISSING.search(fold(answer)) is not None


_GENERAL_NOTE = {
    "Hungarian": ("Általános tudásból válaszoltam, nem a meghajtó dokumentumaiból. A box, a "
                  "termékek, a cég és a dokumentumok adatairól csak forrással válaszolok."),
    "English": ("Answered from general knowledge, not from the drive's documents. Facts about "
                "the box, the products, the company and its documents are answered only from "
                "sources."),
    "Danish": ("Besvaret ud fra generel viden, ikke ud fra drevets dokumenter. Oplysninger om "
               "boksen, produkterne, virksomheden og dens dokumenter besvares kun ud fra kilder."),
    "German": ("Aus allgemeinem Wissen beantwortet, nicht aus den Dokumenten des Laufwerks. "
               "Fakten über die Box, die Produkte, das Unternehmen und seine Dokumente werden "
               "nur aus Quellen beantwortet."),
}


def general_note(lang):
    """The line under a hybrid Office answer that cites no document."""
    return _GENERAL_NOTE.get(lang or "", _GENERAL_NOTE["English"])


# X41: the model groups its markers ("[#1, #3]", "[#2-#4]", "[# 1]"); the UI and the
# saved document read them as the single markers, the box's checks only "[#n]".
_MARKER_RUN = re.compile(r"\[#\s*(\d+)((?:\s*[,;\-\u2013]\s*#?\s*\d+)*)\s*\]")
_MAX_RANGE = 10
# 35/4: a range written with two markers ("[#1]-[#3]", "[#1] – [#3]"): on the screen
# the dash stood between two superscripts and the sources between them were missing.
_MARKER_SPAN = re.compile(r"\[#(\d+)\][ \t]*[-\u2013][ \t]*(?=\[#(\d+)\])")


def split_citations(text):
    """`text` with each grouped source marker written as single ones: "[#1, #3]" ->
    "[#1][#3]", "[#2-#4]" -> "[#2][#3][#4]", "[#1]-[#3]" -> "[#1][#2][#3]"; a single
    "[#n]" stays as it is."""
    def single(match):
        refs = [int(match.group(1))]
        for sep, number in re.findall(r"\s*([,;\-\u2013])\s*#?\s*(\d+)", match.group(2)):
            number = int(number)
            if sep in "-\u2013" and refs[-1] < number <= refs[-1] + _MAX_RANGE:
                refs += list(range(refs[-1] + 1, number + 1))
            else:
                refs.append(number)
        return "".join("[#%d]" % ref for ref in refs)

    def span(match):
        first, last = int(match.group(1)), int(match.group(2))
        if first < last <= first + _MAX_RANGE:
            return "".join("[#%d]" % ref for ref in range(first, last))
        return "[#%d]" % first

    if not text:
        return text
    return _MARKER_SPAN.sub(span, _MARKER_RUN.sub(single, text))


# X45: a marker between a number and its ending ("2 [#1]-ben") parts them on the screen
# ("2 -ben"), and one glued to a number or an identifier ("118[#48]", "FUV-2223[#1]")
# reads as its digits ("11848"). The ending goes back to its number, the marker after it.
_SUFFIX_SPLIT = re.compile(
    r"(?<=[\d%])[ \t]*((?:\[#\d+\][ \t]*)*\[#\d+\])-([^\W\d_]{1,8})(?![\w-])")
_GLUED = re.compile(r"(?<=\d)(?=\[#\d+\])")


def place_citations(text):
    """`text` with each "[#n]" marker clear of the number before it: "2 [#1]-ben" ->
    "2-ben [#1]", "118[#48]" -> "118 [#48]". Other text stays as it is."""
    if not text:
        return text
    text = _SUFFIX_SPLIT.sub(lambda m: "-%s %s" % (m.group(2), m.group(1)), text)
    return _GLUED.sub(" ", text)


# Test 10 (Z8, UC17): the model wrote a marker as the word of its sentence ("a [#2] csak
# a teljesítés és a lejárat közötti napot tartalmazza"); the screen draws the marker as a
# superscript and the saved document drops it, so both read "a csak ... tartalmazza".
# The marker gets a word to stand by: "a forrás [#2]", "a forrásban [#2]" ("a [#2]-ben"),
# or the document word it was put before ("a [#2] táblázat" -> "a táblázat [#2]").
# 38/3 (AA8): the markers of one such noun may come apart ("a [#2] [#3] csak", "a [#2],
# [#3]", "a [#2] és [#3]"), the space before them may be a no-break one, and a Hungarian
# adjective ending ("a [#2]-es sor") reads "a -es sor": the noun takes the markers' place.
_SP = "[ \\t\\u00a0]"
_NOUN_MARKER = {
    "Hungarian": re.compile(
        r"(?<![\w\-\[\]#])(a|az|A|Az){sp}+(\[#\d+\](?:(?:{sp}*[,;]{sp}*|{sp}+(?:és|meg|"
        r"valamint|vagy){sp}+|{sp}*)\[#\d+\])*)(?:-([^\W\d_]{{1,5}})(?![\w-]))?"
        r"(?=({sp}+[^\W\d_][\w-]*|{sp}*[.,;:!?)]|{sp}*$))".format(sp=_SP), re.MULTILINE),
    "English": re.compile(
        r"(?<![\w\-\[\]#])(the|The){sp}+(\[#\d+\](?:(?:{sp}*[,;]{sp}*|{sp}+(?:and|or)"
        r"{sp}+|{sp}*)\[#\d+\])*)()"
        r"(?=({sp}+[^\W\d_][\w-]*|{sp}*[.,;:!?)]|{sp}*$))".format(sp=_SP), re.MULTILINE),
}
_SOURCE_WORD = {"Hungarian": "forrás", "English": "source"}
_DOCUMENT_WORDS = {
    "Hungarian": ("dokumentum", "fájl", "file", "táblázat", "tábla", "jelentés",
                  "jegyzőkönyv", "szerződés", "számla", "levél", "kimutatás", "lista",
                  "forrás", "részlet", "melléklet", "adatlap", "nyilvántartás", "napló"),
    "English": ("document", "file", "table", "report", "list", "sheet", "source", "passage",
                "invoice", "contract", "letter", "record", "log"),
}
# "forrás" with the ending the model gave the marker; an ending not here keeps the text.
_HU_SOURCE_ENDINGS = {
    "ban": "ban", "ben": "ban", "ból": "ból", "ből": "ból", "ba": "ba", "be": "ba",
    "ra": "ra", "re": "ra", "ról": "ról", "ről": "ról", "nak": "nak", "nek": "nak",
    "hoz": "hoz", "hez": "hoz", "höz": "hoz", "tól": "tól", "től": "tól",
    "t": "t", "et": "t", "at": "t", "ot": "t",
    "öt": "t", "on": "on", "en": "on", "ön": "on", "n": "on", "nál": "nál", "nél": "nál",
    "ig": "ig", "ként": "ként",
}
_HU_ADJECTIVE_ENDINGS = ("es", "as", "os", "ös", "s", "beli")
_HU_VOWELS = "aáeéiíoóöőuúüű"


def _article_for(article, noun, lang):
    """The Hungarian article agreed with the noun it now stands before ("az adatlap",
    "a táblázat"), its capital kept; other languages keep theirs."""
    if lang != "Hungarian":
        return article
    agreed = "az" if noun[:1].lower() in _HU_VOWELS else "a"
    return agreed.capitalize() if article[:1].isupper() else agreed


def noun_citations(text, lang):
    """`text` with each source marker the model used as a noun given its word (see
    _NOUN_MARKER): "a [#2] csak" -> "a forrás [#2] csak", "A [#2]-ben" -> "A forrásban
    [#2]", "az [#1] táblázat" -> "a táblázat [#1]", "a [#2]-es sor" -> "a sor [#2]".
    Other languages, and text without such a marker, stay as they are."""
    pattern = _NOUN_MARKER.get(lang or "")
    if not text or pattern is None:
        return text
    word, documents = _SOURCE_WORD[lang], _DOCUMENT_WORDS[lang]
    out, last = [], 0
    for match in pattern.finditer(text):
        article, markers, ending, after = match.groups()
        markers = "".join(re.findall(r"\[#\d+\]", markers))
        noun = after.strip()
        out.append(text[last:match.start()])
        last = match.end()
        adjective = bool(ending) and ending.lower() in _HU_ADJECTIVE_ENDINGS
        if noun[:1].isalpha() and (adjective or (
                not ending and noun.lower().startswith(documents))):
            out.append("%s %s %s" % (_article_for(article, noun, lang), noun, markers))
            last += len(after)
            continue
        if ending:
            # "-val", "-tel", "-al": the instrumental, written after the marker's own letter
            ending = "sal" if re.fullmatch(r"[^\W\d_]?[ae]l", ending.lower()) else \
                _HU_SOURCE_ENDINGS.get(ending.lower())
            if ending is None:
                out.append(match.group(0))
                continue
        if lang == "Hungarian":
            article = article[0]
        out.append("%s %s%s %s" % (article, word, ending or "", markers))
    out.append(text[last:])
    return "".join(out)


# 34/6 (.52, UC38 and Matrix M1-5): the model puts its markers in parentheses
# ("([#1], [#2])"); the UI draws the marker digits by CSS, so the text read or copied
# from the screen is "(, )", and so is the answer once the markers of no source (a
# register count, a named record) are dropped.
_MARKER_PARENS = re.compile(r"\([ \t]*((?:\[#\d+\][ \t]*[,;]?[ \t]*)+)\)")
_EMPTY_PARENS = re.compile(r"[ \t]*\([ \t]*[,;][ \t,;]*\)|(?<=\S)[ \t]+\([ \t]*\)")
# 50/15 (E02): markers parted by a comma ("[#1], [#2]", a table's Source column) leave the
# comma alone once the screen or the saved document draws the marker digits elsewhere.
_PARTED_MARKERS = re.compile(r"(\[#\d+\])[ \t]*[,;][ \t]*(?=\[#\d+\])")


def bare_citations(text):
    """`text` with parentheses holding only source markers written as the bare markers
    ("a kár ([#1], [#2])." -> "a kár [#1][#2]."), markers parted only by a comma
    written together ("[#1], [#2]" -> "[#1][#2]"), and the parentheses left empty by
    dropped markers ("(, )", " ()") removed. Other parentheses stay as they are."""
    if not text:
        return text
    text = _MARKER_PARENS.sub(lambda m: "".join(re.findall(r"\[#\d+\]", m.group(1))), text)
    text = _PARTED_MARKERS.sub(r"\1", text)
    return _EMPTY_PARENS.sub("", text)


def sourced_refs(citations):
    """The refs ("3") of the citations the UI can show as a source: a file, or a profile
    (its origin and title). The box's own notes ("search-note", "graph-note") have none."""
    return {str(c["ref"]) for c in citations or ()
            if c.get("path") or (c.get("origin") and c.get("title"))}


def drop_markers(text, refs):
    """`text` without the "[#n]" markers whose n is not in `refs`, and the space before
    each."""
    if not text:
        return text
    return re.sub(r"[ \t]*\[#(\d+)\]",
                  lambda m: m.group(0) if m.group(1) in refs else "", text)


# 51/2 (AI21): "…, 2 nem [11]." in an answer citing "[#1]": a marker without its "#"
_BARE_MARKER = re.compile(r"(?<![\w#\[\]])\[(\d{1,3})\](?![(\[:])")


def hash_markers(text, count):
    """`text` with a bare "[n]" written as the marker "[#n]" when it numbers one of the
    `count` passages and the text cites with "[#n]" markers; other text stays."""
    if not text or not re.search(r"\[#\d+\]", text):
        return text
    return _BARE_MARKER.sub(lambda m: "[#%s]" % m.group(1)
                            if 1 <= int(m.group(1)) <= count else m.group(0), text)


# X41: an uncited hybrid answer whose own words are the passages': taken from the
# documents (the model left out its markers), not from general knowledge.
_DRAWN_MIN_WORDS = 6
_DRAWN_SHARE = 0.6
_DRAWN_MIN_LEN = 5
_DRAWN_STEM = 6


def _content_words(text):
    return {w for w in re.findall(r"[^\W\d_]+", fold(text)) if len(w) >= _DRAWN_MIN_LEN}


# 41/2 (AD7, .58 demo 01): an uncited Hungarian reply letter written wholly from the drive
# (serial HV2026-08814, lot L2026-07B, CAPA-2026-007) holds about half of its words in the
# passages (the letter's own wording, the inflected forms), and was said to be general
# knowledge. Codes of letters and digits the passages write are no general knowledge.
DRAWN_MIN_CODES = 2
_CODE = re.compile(r"[^\W_](?:[\w./-]*[^\W_])?")
_CODE_MIN_LEN = 4


def _is_code(token):
    # the letters lead ("hv2026-08814", "bt-5521"): a date's ending ("22-én") is no code
    return len(token) >= _CODE_MIN_LEN and re.search(r"\d", token) is not None and \
        re.search(r"[^\W\d_]", token.split("-")[0]) is not None


def _codes(text, prefixes=False):
    """The codes of `text` (folded): tokens of letters and digits ("hv2026-08814"); with
    `prefixes`, also each one's part before an ending ("hv2026-08814-es": "hv2026-08814")."""
    out = set()
    for token in _CODE.findall(fold(text)):
        parts = token.split("-")
        for end in range(1, len(parts) + 1) if prefixes else (len(parts),):
            code = "-".join(parts[:end])
            if _is_code(code):
                out.add(code)
    return out


def held_codes(answer, passages, question=""):
    """The codes the answer writes that a passage writes as a whole and the question does
    not (sorted)."""
    held = set()
    for text in passages or ():
        held |= _codes(text)
    return sorted((_codes(answer, prefixes=True) & held) - _codes(question, prefixes=True))


def drawn_from(answer, passages, question=""):
    """Is an uncited answer drawn from the passages' texts? Of its content words not in
    the question, at least _DRAWN_SHARE (and _DRAWN_MIN_WORDS) are written in a passage
    (the same word, or the same first _DRAWN_STEM letters: "leadvédelmet" and
    "leadvédelem"); or (41/2) it writes DRAWN_MIN_CODES of the passages' own codes
    (held_codes)."""
    if len(held_codes(answer, passages, question)) >= DRAWN_MIN_CODES:
        return True
    asked = _content_words(question)
    asked_stems = {a[:_DRAWN_STEM] for a in asked}
    own = {w for w in _content_words(answer) if w not in asked and w[:_DRAWN_STEM] not in asked_stems}
    if len(own) < _DRAWN_MIN_WORDS:
        return False
    held = set()
    for text in passages or ():
        held |= _content_words(text)
    stems = {w[:_DRAWN_STEM] for w in held if len(w) >= _DRAWN_STEM}
    found = [w for w in own if w in held or (len(w) >= _DRAWN_STEM and w[:_DRAWN_STEM] in stems)]
    return len(found) >= _DRAWN_MIN_WORDS and len(found) >= _DRAWN_SHARE * len(own)


# Test 5 (Q3): an amount or a percentage of an uncited hybrid answer (a tax computed from
# general knowledge) that the documents, the question and the conversation do not hold.
_NUMBER = r"\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
_FIGURE = re.compile(
    r"(?:[$€]\s?|\b(?:USD|EUR|HUF|DKK)\s?)(?:%s)"
    r"|(?<![\w.,])(?:%s)\s?(?:%%|Ft\b|HUF\b|forint\w*|USD\b|EUR\b|eur[oó]\w*|DKK\b|kr\.?(?!\w)"
    r"|kroner\b|doll[aá]r\w*|[$€])" % (_NUMBER, _NUMBER), re.IGNORECASE)
_MAX_FIGURES = 5


def _digits(text):
    return re.sub(r"\D", "", text)


def unsourced_figures(answer, sources=()):
    """The amounts and percentages of `answer` none of the `sources` texts holds (at most
    _MAX_FIGURES, as the answer writes them). A result the box recomputed from the sources'
    figures (test 6, V7) is held; a figure with a broken grouping ("2 340 00 Ft", V9) is
    not, unless a source writes it so."""
    have = {_digits(m.group(0)) for text in sources
            for m in re.finditer(_NUMBER, text or "")}
    arithmetic = arith_check.check(answer, sources)
    out = list(arith_check.unsourced_malformed(answer, sources))
    broken = [(start, end) for figure, start, end in arith_check.malformed(answer)
              if figure in out]
    for match in _FIGURE.finditer(answer or ""):
        digits = _digits(match.group(0))
        figure = " ".join(match.group(0).split())
        if any(start < match.end() and match.start() < end for start, end in broken):
            continue
        if digits in arithmetic.bad or (
                digits and digits not in arithmetic.proven
                and not any(digits == h or digits in h for h in have) and figure not in out):
            if figure not in out:
                out.append(figure)
    return out[:_MAX_FIGURES]


_FIGURES_NOTE = {
    "Hungarian": ("A válaszban szereplő számok (%s) nem a meghajtó dokumentumaiból származnak, "
                  "és nincsenek ellenőrizve. A fájlokból számolt, ellenőrzött eredményhez "
                  "használja a „%s” gombot."),
    "English": ("The figures in this answer (%s) do not come from the drive's documents and are "
                "not checked. For a checked result computed from the files, use the '%s' "
                "button."),
    "Danish": ("Tallene i svaret (%s) stammer ikke fra drevets dokumenter og er ikke "
               "kontrolleret. Brug knappen '%s' for et kontrolleret resultat beregnet ud fra "
               "filerne."),
    "German": ("Die Zahlen dieser Antwort (%s) stammen nicht aus den Dokumenten des Laufwerks "
               "und sind nicht geprüft. Für ein geprüftes, aus den Dateien berechnetes Ergebnis "
               "verwenden Sie die Schaltfläche „%s“."),
}


def figures_note(lang, figures, button):
    """The line under an uncited hybrid Office answer with figures of its own."""
    template = _FIGURES_NOTE.get(lang or "", _FIGURES_NOTE["English"])
    return template % (", ".join(figures), button)


# Test 10 (Z6, UC07): the 341 Ft of a hybrid answer came from the October invoice lines,
# but the model marked only the September ones; the cards and the saved document's
# source list left the file the figure came from out.
_FIGURE_MIN_DIGITS = 3
_FIGURE_MAX_HOLDERS = 2


def _whole(digits_of, text):
    """The digits of a number and of its whole part ("341,00" -> "34100", "341")."""
    match = re.match(r"(.*?)[.,]\d{1,2}$", text.strip())
    return {digits_of(text)} | ({digits_of(match.group(1))} if match else set())


def _numbers_of(texts, pattern):
    out = []
    for text in texts:
        numbers = set()
        for match in pattern.finditer(text or ""):
            number = re.search(_NUMBER, match.group(0))
            if number:
                numbers |= _whole(_digits, number.group(0))
        out.append(numbers)
    return out


def figure_refs(answer, passages, cited):
    """The refs (1-based positions in `passages`, as strings) of the passages holding an
    amount or a percentage of `answer` that no `cited` passage holds: those writing it as
    an amount or a percentage, else those writing its number (a table cell). A figure of
    fewer than _FIGURE_MIN_DIGITS digits ("5%") or held by more than _FIGURE_MAX_HOLDERS
    passages names no source."""
    passages = list(passages or ())
    held = _numbers_of(passages, re.compile(_NUMBER))
    as_figure = _numbers_of(passages, _FIGURE)
    out = []
    for match in _FIGURE.finditer(answer or ""):
        number = re.search(_NUMBER, match.group(0))
        if not number:
            continue
        figure = {d for d in _whole(_digits, number.group(0)) if len(d) >= _FIGURE_MIN_DIGITS}
        if not figure or any(figure & held[int(ref) - 1] for ref in cited
                             if ref.isdigit() and 0 < int(ref) <= len(held)):
            continue
        holders = [str(position) for position, numbers in enumerate(as_figure, 1)
                   if figure & numbers] or [str(position) for position, numbers
                                            in enumerate(held, 1) if figure & numbers]
        if len(holders) > _FIGURE_MAX_HOLDERS:
            continue
        out += [ref for ref in holders if ref not in cited and ref not in out]
    return out
