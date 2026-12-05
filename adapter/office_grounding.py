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
  (encryption, password, recovery, backup, access, licence, warranty...), or one
  that points at files (named, selected, a code or a folder) is source-bound: it
  takes the grounded path (the passages, or the box's "not found, I searched
  here" text without a model call, and the ungrounded-number check);
- `admits_missing()`: a hybrid answer without a citation that says the documents
  do not cover the question was a document question after all: the box's "not
  found" text replaces it;
- `general_note()`: a hybrid answer without a citation is marked as general
  knowledge under the answer.
"""
import os
import re
import unicodedata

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
