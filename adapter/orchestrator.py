"""Chat orchestrator (E26 analyst mode): the model plans, the adapter runs the graph.

A planning call decides what a message needs: graph queries (relations,
connections, timelines, patterns, counts, sequences ...), a document search,
or a question back to the user when a detail is missing. When the plan says
it must see the results first, the planner gets them and may add calls
(at most MAX_ROUNDS rounds). The adapter runs every query itself within the
caller's scope. The model never sees the graph API and cannot widen the
scope: it only names entities, kinds and relations from the active domain
profile, and those are resolved here. A name that fits several different
entities is asked back instead of guessed.

Every fact a query returns carries its verbatim quote and source, and becomes
one context in the RAG shape, so the answer cites it like any excerpt and the
UI opens the source the usual way. Evidence from documents the adapter's
policy hides is dropped (the graph's ACL copy may lag). Counts and sequences
come from the graph, never from the model.
"""
import json
import re
import sys
import threading
import time
import unicodedata

import gpu_gate
import llm
import name_anchor
import record_table
from dossier import TEXT as DOSSIER_TEXT

TOOLS = ("relations", "connection", "common", "timeline", "copresence",
         "shared_identifiers", "most_connected", "find_pattern", "count", "sequence",
         "investigate", "records", "read_all", "analyze_document")
# The document side of a plan: the caller runs these, not the graph.
DOCUMENT_TOOLS = ("read_all", "analyze_document")
GRAPH_TOOLS = tuple(t for t in TOOLS if t not in DOCUMENT_TOOLS)
MAX_READ_TERMS = 6
ENTITY_TYPES = ["person", "organization", "place", "identifier", "event", "object"]
GROUP_BY = {"entity": "focus", "other": "other", "month": "month", "year": "year",
            "relation": "relation", "other_kind": "other_kind"}
MAX_CALLS = 4
MAX_ROUNDS = 3
MAX_STEPS = 3
MAX_CANDIDATES = 6
PLAN_TIMEOUT = 120
MIN_PREFIX = 4
PROFILE_TTL = 60.0
SUMMARY_LINES = 6
MAX_JOINED_LISTED = 10
MAX_TALLY_LINES = 10
# The holders of shared identifiers whose own contact and kin links are listed.
MAX_HOLDERS = 10
# Rows of one count given to the answer; a full page is said to be cut.
COUNT_ROWS = 15
# The investigation (graph /query/investigate): levels the planner may ask for,
# and the links of one person named beside the first one ("also through").
MAX_INVESTIGATE_LEVELS = 4
DEFAULT_INVESTIGATE_LEVELS = 2
MAX_ALSO = 3
# Identity data of the people a result names: every identifying number, and the
# personal data only of those the message itself named (data minimisation).
ID_ATTRS = ("registry_number", "id_number")
PERSONAL_ATTRS = ("birth_date", "birth_place", "mother_name")
MAX_IDENTITY = 15
MAX_SYNONYMS = 12
# A one-word label or synonym shorter than this is too common to mean a relation.
MIN_STATED = 5
# The graph's built-in links: neither is an occurrence worth counting.
UNTALLIED = ("RELATED_TO", "CO_MENTIONED")
# ... nor the relation a named kind of link means ("Kapcsolatban áll" is not a
# contact): the planner is told so beside them.
GENERIC_RELATIONS = {
    "RELATED_TO": "generic: a link of no stated kind, only when no other relation fits",
    "CO_MENTIONED": "generic: named in the same sentence, not a relation",
}
_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
# Capitalised words after the first one: candidate names in a question.
_NAME_RE = re.compile(r"(?<=\s)[A-ZÁÉÍÓÖŐÚÜŰÄÆØÅ][\w\-]{2,}")
# A word that may be the start of a name; numbers and addresses are not.
_PLAIN_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")

PLANNER = (
    "You plan how to answer a message about the entities and events in the user's "
    "documents, using a knowledge graph built from them. You do not answer it; you "
    "choose tools.\n"
    "{vocabulary}\n"
    "Tools. Names are given as the user wrote them or as they appear in the "
    "conversation; kind and relation are ids from the lists above; dates are YYYY, "
    "YYYY-MM or YYYY-MM-DD:\n"
    "- relations {entity}: everything directly linked to one entity\n"
    "- connection {a, b}: the chain of documented links between two entities\n"
    "- common {a, b}: entities linked to both\n"
    "- timeline {entity, from?, to?}: the dated events of one entity in order\n"
    "- copresence {entity, from?, to?}: who was at the same place or event at the same time\n"
    "- shared_identifiers {kind?}: identifiers or addresses used by more than one person "
    "or organisation\n"
    "- most_connected {kind}: the entities with the most links of any relation; for "
    "\"the most\" of one relation use count\n"
    "- find_pattern {start: {kind?, name?}, steps: [{relation?, kind?, name?}], from?, "
    "to?}: chains of up to 3 links, e.g. {ex:find_pattern}{person_chain}\n"
    "- count {relation?, kind?, name?, other_kind?, in?, group_by, from?, to?}: counts links "
    "and ranks the groups. kind/name pick the side being counted, other_kind the linked "
    "side; in: a place the counted records must name (an institution, site or route, by its name "
    "or code as the user wrote it), for counts of one place. group_by entity ranks the "
    "kind/name side ({ex:count_entity}); other ranks what is "
    "linked to them ({ex:count_other}); "
    "month or year counts over time ({ex:count_period}); relation ranks the relation "
    "types (which kinds of links are most common); other_kind ranks the linked kinds\n"
    "- sequence {first, then, within_days, kind?, name?, from?, to?}: where a `then` "
    "relation of an entity follows its `first` relation within the given number of days "
    "(first and then are relation ids; kind is the entity both relations belong to), "
    "e.g. {ex:sequence}\n"
    "{investigate}"
    "{table}"
    "{deep}"
    "Relations: pick the one whose label or [also] words fit the user's word "
    "({ex:relation_words}); a generic relation is never the answer to a named kind of link. "
    "common needs two named entities: for the people of a kind linked to one named "
    "entity through something, use find_pattern. "
    "Identifiers and addresses (a phone number, account number, e-mail address, registry "
    "or ID number, street address) are names like any other: relations {entity: it} "
    "shows who holds it, and find_pattern may start from it "
    "({ex:identifier_chain}). {chain_rule}find_pattern "
    "returns only complete chains: when the message asks for each level of a chain (a "
    "person's contacts, the other people those contacts are linked to, then their "
    "contacts), add one find_pattern per level (1, 2 and 3 steps), not only the longest. "
    "For a chain of "
    "more than 3 links, find the first links with more: true and continue from the names "
    "found. The registry and ID numbers, birth data and mother's name of the people "
    "found come with the results: no call is needed for them.\n"
    "Reply with one JSON object only, one of:\n"
    '{"action": "tools", "calls": [{"tool": "...", "args": {...}}], '
    '"search": "<the request as a standalone question for a document search, in the '
    'user\'s language>", "more": false}\n'
    '{"action": "clarify", "question": "<one short question to the user>"}\n'
    '{"action": "chat"} -- only when the message is about the conversation itself '
    "(summarise that, thanks, rephrase).\n"
    "Rules: at most 4 calls per reply. A role, category or type word ({ex:kind_words}) "
    "is a kind id, never a name: name, entity, a and b are "
    "only for specific named people, places or things. Set more: true only when you "
    "must see the results before choosing further calls (first find who or what "
    "matches, then look into them, e.g. the top of a count, then relations or "
    "find_pattern with that name); a request whose second part is about the answer "
    "to its first part ({ex:two_part}) always needs more: "
    "true. You then get RESULTS SO FAR and reply with new "
    'calls or {"action": "done"}; never repeat a call. Resolve pronouns and follow-ups '
    "from the conversation. "
    "Pass names as given even when they may be incomplete (a surname alone): the system "
    "looks them up and lets the user choose between matches itself. Never ask which of "
    "several people or things with a name is meant, and never ask for context the tools "
    "do not need. "
    "Ask back ONLY when the request cannot be answered without the missing detail -- "
    "who or what is meant is unclear even with the conversation, or a second entity or "
    "a period the request depends on is missing. If the user has just answered your "
    "question, plan with that answer and never ask the same thing again. "
    "When no tool fits, plan calls: [] with a search."
)

# The find_pattern example for a person's contact chain; with the investigation
# offered, that chain is investigate's (the planner took the example over the
# tool and lost levels: BV P-1.2.2).
PERSON_CHAIN_EXAMPLE = "; {ex:person_chain}"
INVESTIGATE_CHAIN_RULE = (
    "A chain that starts from a named person or registry number along contacts or shared "
    "incidents ({ex:investigate_chain}) is ONE investigate call with the levels "
    "it needs, never find_pattern, relations or common. Other chains: ")

DEEP_TOOL = (
    "- read_all {terms, mode?}: reads EVERY passage of the documents that contains the "
    "terms, instead of the few best matching ones (takes a few minutes). Use it, beside "
    "or instead of graph tools, only when the message needs every case, mention or "
    "occurrence in the documents themselves (list all..., every..., in which reports..., "
    "how many times... is written, everything about X in the files) or something the "
    "graph does not hold (what was said, why, how). terms: 1-6 specific names or rare "
    "words as the documents would write them, word stems for inflected words "
    "(\"látogat\"), never generic words; mode all when every term must appear in the "
    "same passage, else any.\n"
    "- analyze_document {file}: reads ONE document from beginning to end and analyses "
    "all of it (takes minutes for a long file). Use it instead of read_all when the "
    "message asks for the analysis, summary or review of one specific file it names by "
    "its file name; file: that file name exactly as written in the message.\n"
)

INVESTIGATE_TOOL = (
    "- investigate {start, levels?}: the investigation of one starting point -- a person "
    "(name or registry number) or an identifier (phone number, address, e-mail, account "
    "number) -- level by level through {links}, as a table of every person reached: level, "
    "role, registry number, phone, address, e-mail and the path that links them. Use it, "
    "instead of relations or find_pattern chains, whenever the message asks about the "
    "contacts of a person or identifier, the further people ({ex:investigate_people}) "
    "reached through "
    "them, or several levels of such a chain. levels: how many links deep the message "
    "goes from the start ({ex:investigate_levels}); default 2. One call per "
    "starting point covers every level of its chain: no other call is needed for it, and "
    "more stays false.\n"
)
INVESTIGATE_SHARED_ARG = (
    " shared_contact: true only when the message asks to follow shared phone numbers, "
    "e-mail addresses or addresses as well (people who share one are linked through it, "
    "never as the same person); otherwise leave it out."
)

# E34 F4: the planner's examples come from the domain profile (ui.planner_examples,
# one English text per key; the BV profile holds the wording the planner had
# before, byte for byte). A key the profile lacks takes the neutral one here.
PLANNER_EXAMPLE_KEYS = (
    "find_pattern", "person_chain", "count_entity", "count_other", "count_period",
    "sequence", "relation_words", "identifier_chain", "kind_words", "two_part",
    "investigate_chain", "investigate_people", "investigate_levels")
NEUTRAL_EXAMPLES = {
    "find_pattern": "who works for the organisations that took part in a given event = start "
                    "{kind: person}, steps [{relation: the employment relation, kind: "
                    "organization}, {relation: the participation relation, name: the event}]",
    "person_chain": "the other people who share a named person's contacts = start {name: the "
                    "person}, steps [{relation: the contact relation, kind: person}, "
                    "{relation: the contact relation, kind: person}]",
    "count_entity": "the most contacted person = relation: the contact relation, kind: person; "
                    "the organisation with the most members = relation: the membership "
                    "relation, kind: organization, other_kind: person",
    "count_other": "who contacted a given person most often = name: that person",
    "count_period": "meetings per month",
    "sequence": "an event within 30 days after a meeting = first: the meeting relation, then: "
                "the participation relation, within_days: 30, kind: person",
    "relation_words": "a contact, a meeting, a call",
    "identifier_chain": "who uses a number and whose contacts they are = start {name: the "
                        "number}, steps [{relation: the use relation}, {relation: the contact "
                        "relation, kind: person}]",
    "kind_words": "employees, a customer, sites, events",
    "two_part": "who did X most, and who contacted them",
    "investigate_chain": "their contacts, the other people those contacts are linked to, the "
                         "people sharing an event with them, and so on",
    "investigate_people": "contacts of contacts",
    "investigate_levels": "a person's contacts, or the holders of a number = 1; the other "
                          "people those contacts are linked to, or the people sharing an "
                          "event with the person = 2; their contacts = 3; the further people "
                          "linked to those = 4",
}
_PLACEHOLDER = re.compile(r"\{(ex:[a-z_]+|vocabulary|investigate|table|person_chain|chain_rule|"
                          r"deep|links)\}")


def planner_examples(prof):
    """The planner's examples: the profile's ui.planner_examples per key, else
    the neutral ones (no profile, no block, an empty or missing key)."""
    own = ((prof or {}).get("ui") or {}).get("planner_examples")
    own = own if isinstance(own, dict) else {}
    out = {}
    for key in PLANNER_EXAMPLE_KEYS:
        text = own.get(key)
        out[key] = text if isinstance(text, str) and text.strip() else NEUTRAL_EXAMPLES[key]
    return out


def _fill(template, values):
    """One pass over the placeholders: a text put in is never read again (an
    example or a label holding "{deep}" stays as it is)."""
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def _example_values(examples):
    examples = examples or planner_examples(None)
    return {"ex:" + key: examples.get(key) or NEUTRAL_EXAMPLES[key]
            for key in PLANNER_EXAMPLE_KEYS}

_TEXT = {
    "ambiguous": {
        "en": "Several entries match \u201c%s\u201d. Which one do you mean?",
        "hu": "T\u00f6bb tal\u00e1lat is van erre: \u201e%s\u201d. Melyikre gondol?",
        "da": "Flere poster passer til \u201d%s\u201d. Hvilken mener du?",
        "de": "Mehrere Eintr\u00e4ge passen zu \u201e%s\u201c. Welchen meinen Sie?",
    },
    "documents": {"en": "%d documents", "hu": "%d dokumentum", "da": "%d dokumenter",
                  "de": "%d Dokumente"},
    "not_found": {
        "en": "Graph search: nothing named \u201c%s\u201d in the documents you may see.",
        "hu": "Gr\u00e1fkeres\u00e9s: \u201e%s\u201d nev\u0171 szerepl\u0151 nincs az \u00d6n "
              "sz\u00e1m\u00e1ra l\u00e1that\u00f3 dokumentumokban.",
        "da": "Grafs\u00f8gning: intet med navnet \u201d%s\u201d i de dokumenter, du har "
              "adgang til.",
        "de": "Graphsuche: nichts mit dem Namen \u201e%s\u201c in den Dokumenten, die Sie "
              "sehen d\u00fcrfen.",
    },
    "namesakes": {
        "en": "Graph search: %d separate records are named \u201c%s\u201d; the documents do "
              "not confirm they are the same.",
        "hu": "Gr\u00e1fkeres\u00e9s: %d k\u00fcl\u00f6n bejegyz\u00e9s viseli a \u201e%s\u201d "
              "nevet; a dokumentumok nem igazolj\u00e1k, hogy ugyanarr\u00f3l van sz\u00f3.",
        "da": "Grafs\u00f8gning: %d separate poster hedder \u201d%s\u201d; dokumenterne "
              "bekr\u00e6fter ikke, at det er den samme.",
        "de": "Graphsuche: %d getrennte Eintr\u00e4ge hei\u00dfen \u201e%s\u201c; die "
              "Dokumente best\u00e4tigen nicht, dass es dieselbe Person ist.",
    },
    "no_path": {
        "en": "Graph search: no documented chain of links between %s and %s.",
        "hu": "Gr\u00e1fkeres\u00e9s: %s \u00e9s %s k\u00f6z\u00f6tt nincs dokument\u00e1lt "
              "kapcsolatl\u00e1nc.",
        "da": "Grafs\u00f8gning: ingen dokumenteret k\u00e6de af forbindelser mellem %s og %s.",
        "de": "Graphsuche: keine dokumentierte Verbindungskette zwischen %s und %s.",
    },
    "nothing": {
        "en": "Graph search (%s): no result in the documents you may see.",
        "hu": "Gr\u00e1fkeres\u00e9s (%s): nincs tal\u00e1lat az \u00d6n sz\u00e1m\u00e1ra "
              "l\u00e1that\u00f3 dokumentumokban.",
        "da": "Grafs\u00f8gning (%s): intet resultat i de dokumenter, du har adgang til.",
        "de": "Graphsuche (%s): kein Ergebnis in den Dokumenten, die Sie sehen d\u00fcrfen.",
    },
    "unknown": {
        "en": "Graph search: \u201c%s\u201d is not a known kind or relation, so that query "
              "was skipped.",
        "hu": "Gr\u00e1fkeres\u00e9s: \u201e%s\u201d nem ismert fajta vagy kapcsolat, "
              "ez\u00e9rt ez a lek\u00e9rdez\u00e9s kimaradt.",
        "da": "Grafs\u00f8gning: \u201d%s\u201d er ikke en kendt type eller relation, s\u00e5 "
              "foresp\u00f8rgslen blev sprunget over.",
        "de": "Graphsuche: \u201e%s\u201c ist keine bekannte Art oder Beziehung, daher wurde "
              "diese Abfrage \u00fcbersprungen.",
    },
    # 54/1 (AL1): the analysis ran out of its shared time (ADAPTER_ANALYST_BUDGET)
    "budget": {
        "en": "The box answered with what it could work out within its time for this "
              "question; some of the computation did not finish. Ask a narrower question "
              "(one figure at a time) for the rest.",
        "hu": "A box azzal v\u00e1laszolt, amit a k\u00e9rd\u00e9sre sz\u00e1nt "
              "idej\u00e9n bel\u00fcl ki tudott sz\u00e1molni; a sz\u00e1m\u00edt\u00e1s "
              "egy r\u00e9sze nem k\u00e9sz\u00fclt el. A t\u00f6bbihez tegyen fel "
              "sz\u0171kebb k\u00e9rd\u00e9st (egyszerre egy adatra).",
        "da": "Boksen svarede med det, den kunne beregne inden for sin tid til "
              "sp\u00f8rgsm\u00e5let; en del af beregningen blev ikke f\u00e6rdig. Stil et "
              "sn\u00e6vrere sp\u00f8rgsm\u00e5l (et tal ad gangen) for resten.",
        "de": "Die Box hat mit dem geantwortet, was sie in der f\u00fcr diese Frage "
              "vorgesehenen Zeit berechnen konnte; ein Teil der Berechnung wurde nicht "
              "fertig. Stellen Sie f\u00fcr den Rest eine engere Frage (eine Zahl auf "
              "einmal).",
    },
    "ranking": {
        "en": "Graph statistics -- number of distinct linked entities, counted over the "
              "documents you may see:",
        "hu": "Gr\u00e1f-statisztika -- a kapcsol\u00f3d\u00f3 k\u00fcl\u00f6nb\u00f6z\u0151 "
              "szerepl\u0151k sz\u00e1ma, az \u00d6n sz\u00e1m\u00e1ra l\u00e1that\u00f3 "
              "dokumentumok alapj\u00e1n:",
        "da": "Grafstatistik -- antal forskellige forbundne enheder, talt i de dokumenter, "
              "du har adgang til:",
        "de": "Graphstatistik -- Anzahl verschiedener verbundener Eintr\u00e4ge, gez\u00e4hlt "
              "in den Dokumenten, die Sie sehen d\u00fcrfen:",
    },
    "count": {
        "en": "Graph count -- %s by %s, counted over the documents you may see:",
        "hu": "Gr\u00e1f-sz\u00e1ml\u00e1l\u00e1s -- %s, csoportos\u00edtva: %s, az \u00d6n "
              "sz\u00e1m\u00e1ra l\u00e1that\u00f3 dokumentumok alapj\u00e1n:",
        "da": "Graft\u00e6lling -- %s efter %s, talt i de dokumenter, du har adgang til:",
        "de": "Graphz\u00e4hlung -- %s nach %s, gez\u00e4hlt in den Dokumenten, die Sie sehen "
              "d\u00fcrfen:",
    },
    "count_row": {
        "en": "%d. %s -- %d links (%d different linked entities)",
        "hu": "%d. %s -- %d kapcsolat (%d k\u00fcl\u00f6nb\u00f6z\u0151 kapcsol\u00f3d\u00f3 "
              "szerepl\u0151)",
        "da": "%d. %s -- %d forbindelser (%d forskellige forbundne enheder)",
        "de": "%d. %s -- %d Verbindungen (%d verschiedene verbundene Eintr\u00e4ge)",
    },
    "count_row_kind": {
        "en": "%d. %s -- %s: %d different (%d links)",
        "hu": "%d. %s -- %s: %d k\u00fcl\u00f6nb\u00f6z\u0151 (%d kapcsolat)",
        "da": "%d. %s -- %s: %d forskellige (%d forbindelser)",
        "de": "%d. %s -- %s: %d verschiedene (%d Verbindungen)",
    },
    # One entity on several dates (a plate on two shipments): each date is an
    # occurrence of its own, not a duplicate (X5).
    "count_row_occasions": {
        "en": "%d. %s -- %s: %d different, %d occurrences in all (%d links; the same one "
              "on another date is another occurrence, not a duplicate)",
        "hu": "%d. %s -- %s: %d k\u00fcl\u00f6nb\u00f6z\u0151, \u00f6sszesen %d alkalommal "
              "(%d kapcsolat; ugyanaz m\u00e1s napon k\u00fcl\u00f6n alkalom, nem "
              "ism\u00e9tl\u00e9s)",
        "da": "%d. %s -- %s: %d forskellige, %d forekomster i alt (%d forbindelser; den samme "
              "p\u00e5 en anden dato er en ny forekomst, ikke en dublet)",
        "de": "%d. %s -- %s: %d verschiedene, insgesamt %d Vorkommen (%d Verbindungen; "
              "derselbe an einem anderen Tag ist ein weiteres Vorkommen, kein Duplikat)",
    },
    "all_links": {"en": "all links", "hu": "minden kapcsolat", "da": "alle forbindelser",
                  "de": "alle Verbindungen"},
    "group": {
        "en": {"entity": "entity", "other": "linked entity", "month": "month",
               "year": "year", "relation": "relation", "other_kind": "linked kind"},
        "hu": {"entity": "szerepl\u0151", "other": "kapcsol\u00f3d\u00f3 szerepl\u0151",
               "month": "h\u00f3nap", "year": "\u00e9v", "relation": "kapcsolatt\u00edpus",
               "other_kind": "kapcsol\u00f3d\u00f3 fajta"},
        "da": {"entity": "enhed", "other": "forbundet enhed", "month": "m\u00e5ned",
               "year": "\u00e5r", "relation": "relation", "other_kind": "forbundet type"},
        "de": {"entity": "Eintrag", "other": "verbundener Eintrag", "month": "Monat",
               "year": "Jahr", "relation": "Beziehung", "other_kind": "verbundene Art"},
    },
    "sequence": {
        "en": "Graph sequence -- %s followed by %s within %d days:",
        "hu": "Gr\u00e1f-sorrend -- %s ut\u00e1n %s, %d napon bel\u00fcl:",
        "da": "Grafsekvens -- %s efterfulgt af %s inden for %d dage:",
        "de": "Graphabfolge -- %s gefolgt von %s innerhalb von %d Tagen:",
    },
    "days": {"en": "%d days later", "hu": "%d nappal k\u00e9s\u0151bb",
             "da": "%d dage senere", "de": "%d Tage sp\u00e4ter"},
    "together": {"en": "both at", "hu": "egyszerre itt:", "da": "begge ved",
                 "de": "beide bei"},
    "investigate": {
        "en": "Investigation table (graph, over the documents you may see) from %s: %d people "
              "on %d levels, following %s. Level = links from the starting point; each "
              "\u201cInvestigation\u201d row gives one person's role, identifiers and the path "
              "that links them to the starting point (who is whose contact, who shared which "
              "event). Answer from these rows: pick the people the question asks for by their "
              "level, role and path, and list each with name, registry number and path; the "
              "other rows only explain the chain. %s",
        "hu": "Vizsg\u00e1lati t\u00e1bl\u00e1zat (gr\u00e1f, az \u00d6n sz\u00e1m\u00e1ra "
              "l\u00e1that\u00f3 dokumentumok alapj\u00e1n), kiindul\u00f3pont: %s; %d "
              "szem\u00e9ly, %d szint, a k\u00f6vetett kapcsolatok: %s. A szint a "
              "kiindul\u00f3pontt\u00f3l m\u00e9rt l\u00e9p\u00e9ssz\u00e1m; minden "
              "\u201eVizsg\u00e1lat\u201d sor egy szem\u00e9ly szerep\u00e9t, azonos\u00edt\u00f3 "
              "adatait \u00e9s a kiindul\u00f3ponthoz vezet\u0151 kapcsol\u00f3d\u00e1s\u00e1nak "
              "\u00fatj\u00e1t adja meg (ki kinek a kapcsolattart\u00f3ja, ki melyik "
              "esem\u00e9nyben \u00e9rintett vele egy\u00fctt). Ezekb\u0151l a sorokb\u00f3l "
              "v\u00e1laszoljon: a k\u00e9rd\u00e9s \u00e1ltal keresett szem\u00e9lyeket a "
              "szint\u00fck, szerep\u00fck \u00e9s az \u00fatjuk alapj\u00e1n v\u00e1lassza ki, "
              "\u00e9s mindegyiket n\u00e9vvel, nyilv\u00e1ntart\u00e1si sz\u00e1mmal \u00e9s az "
              "\u00fattal sorolja fel; a t\u00f6bbi sor csak a l\u00e1ncot magyar\u00e1zza. %s",
        "da": "Unders\u00f8gelsestabel (graf, i de dokumenter, du har adgang til) fra %s: %d "
              "personer p\u00e5 %d niveauer, f\u00f8lger %s. Niveau = forbindelser fra "
              "udgangspunktet; hver \u201dUnders\u00f8gelse\u201d-r\u00e6kke giver en persons rolle, "
              "identifikatorer og den vej, der forbinder dem med udgangspunktet (hvem der er "
              "hvis kontakt, hvem der delte hvilken h\u00e6ndelse). Svar ud fra disse "
              "r\u00e6kker: v\u00e6lg de personer, sp\u00f8rgsm\u00e5let sp\u00f8rger om, efter "
              "niveau, rolle og vej, og angiv hver med navn, registreringsnummer og vej; de "
              "\u00f8vrige r\u00e6kker forklarer kun k\u00e6den. %s",
        "de": "Untersuchungstabelle (Graph, in den Dokumenten, die Sie sehen d\u00fcrfen) ab %s: "
              "%d Personen auf %d Ebenen, entlang %s. Ebene = Verbindungen vom Ausgangspunkt; "
              "jede \u201eUntersuchung\u201c-Zeile nennt die Rolle, Kennungen und den Weg einer "
              "Person zum Ausgangspunkt (wer wessen Kontakt ist, wer welches Ereignis teilte). "
              "Antworten Sie anhand dieser Zeilen: W\u00e4hlen Sie die erfragten Personen nach "
              "Ebene, Rolle und Weg aus und nennen Sie jede mit Name, Registernummer und Weg; "
              "die \u00fcbrigen Zeilen erkl\u00e4ren nur die Kette. %s",
    },
    "investigate_complete": {
        "en": "For these levels the table is complete.",
        "hu": "Ezekre a szintekre a t\u00e1bl\u00e1zat teljes.",
        "da": "For disse niveauer er tabellen fuldst\u00e6ndig.",
        "de": "F\u00fcr diese Ebenen ist die Tabelle vollst\u00e4ndig.",
    },
    "investigate_cut": {
        "en": "The table was cut (at most %d new people from one person, %d rows in all), so "
              "more people may exist.",
        "hu": "A t\u00e1bl\u00e1zat csonkolva van (szem\u00e9lyenk\u00e9nt legfeljebb %d \u00faj "
              "szem\u00e9ly, \u00f6sszesen %d sor), tov\u00e1bbi szem\u00e9lyek is lehetnek.",
        "da": "Tabellen er afkortet (h\u00f8jst %d nye personer fra \u00e9n person, %d r\u00e6kker "
              "i alt), s\u00e5 der kan v\u00e6re flere personer.",
        "de": "Die Tabelle ist gek\u00fcrzt (h\u00f6chstens %d neue Personen je Person, insgesamt "
              "%d Zeilen), es kann weitere Personen geben.",
    },
    "investigate_shared": {
        "en": "%s (people linked to the same entity)",
        "hu": "%s (ugyanahhoz a szerepl\u0151h\u00f6z kapcsol\u00f3d\u00f3 szem\u00e9lyek)",
        "da": "%s (personer forbundet med samme enhed)",
        "de": "%s (Personen, die mit demselben Eintrag verbunden sind)",
    },
    "investigate_contact_step": {
        "en": "the other holders of a shared phone, e-mail or address (not the same person)",
        "hu": "a k\u00f6z\u00f6s telefonsz\u00e1m, e-mail-c\u00edm vagy lakc\u00edm t\u00f6bbi "
              "haszn\u00e1l\u00f3ja (nem azonos szem\u00e9ly)",
        "da": "de \u00f8vrige brugere af et f\u00e6lles telefonnummer, e-mail eller adresse "
              "(ikke samme person)",
        "de": "die weiteren Nutzer einer gemeinsamen Telefonnummer, E-Mail oder Adresse "
              "(nicht dieselbe Person)",
    },
    "investigate_contact_link": {"en": "shared contact data", "hu": "k\u00f6z\u00f6s el\u00e9rhet\u0151s\u00e9g",
                                 "da": "f\u00e6lles kontaktoplysning",
                                 "de": "gemeinsame Kontaktangabe"},
    "investigate_more": {
        "en": " (%d more linked people not listed: table limit)",
        "hu": " (tov\u00e1bbi %d kapcsol\u00f3d\u00f3 szem\u00e9ly a t\u00e1bla korl\u00e1tja "
              "miatt nem szerepel)",
        "da": " (%d flere forbundne personer er ikke med: tabellens gr\u00e6nse)",
        "de": " (%d weitere verbundene Personen nicht aufgef\u00fchrt: Tabellengrenze)",
    },
    "investigate_answer_rows": {
        "en": "The answer was written from the first %d of the table's %d rows (in level and "
              "name order); the whole table is in the spreadsheet export and the diagram. Do "
              "not conclude from these rows that all, each, none or only one of the people "
              "holds something: the rows not given may say otherwise.",
        "hu": "A v\u00e1lasz a vizsg\u00e1lati t\u00e1bla %d sor\u00e1b\u00f3l k\u00e9sz\u00fclt "
              "(\u00f6sszesen %d sor, szint \u00e9s n\u00e9v szerinti sorrendben); a teljes "
              "t\u00e1bla az Excel-exportban \u00e9s az \u00e1br\u00e1n l\u00e1that\u00f3. Ezekb\u0151l "
              "a sorokb\u00f3l ne vonjon le olyan \u00e1ll\u00edt\u00e1st, hogy mindegyik, egyik "
              "sem vagy csak egy szem\u00e9lyre igaz valami: a ki nem adott sorok m\u00e1st "
              "mutathatnak.",
        "da": "Svaret er skrevet ud fra de f\u00f8rste %d af tabellens %d r\u00e6kker (efter "
              "niveau og navn); hele tabellen findes i regnearkseksporten og diagrammet. "
              "Konklud\u00e9r ikke ud fra disse r\u00e6kker, at noget g\u00e6lder alle, hver, "
              "ingen eller kun \u00e9n person: de \u00f8vrige r\u00e6kker kan vise andet.",
        "de": "Die Antwort beruht auf den ersten %d der %d Tabellenzeilen (nach Ebene und "
              "Name); die ganze Tabelle steht im Tabellenexport und im Diagramm. Schlie\u00dfen "
              "Sie aus diesen Zeilen nicht, dass etwas f\u00fcr alle, jeden, keinen oder nur "
              "eine Person gilt: die \u00fcbrigen Zeilen k\u00f6nnen anderes zeigen.",
    },
    "investigate_row": {
        "en": "Investigation, level %d: %s -- %s -- path: %s%s.",
        "hu": "Vizsg\u00e1lat, %d. szint: %s -- %s -- kapcsol\u00f3d\u00e1s \u00fatja: %s%s.",
        "da": "Unders\u00f8gelse, niveau %d: %s -- %s -- forbindelsesvej: %s%s.",
        "de": "Untersuchung, Ebene %d: %s -- %s -- Verbindungsweg: %s%s.",
    },
    "investigate_start": {"en": "starting point", "hu": "kiindul\u00f3pont",
                          "da": "udgangspunkt", "de": "Ausgangspunkt"},
    "investigate_also": {"en": " (also through: %s)", "hu": " (tov\u00e1bbi sz\u00e1l: %s)",
                         "da": " (ogs\u00e5 gennem: %s)", "de": " (auch \u00fcber: %s)"},
    "columns": {
        "en": {"role": "role", "phone": "phone", "address": "address", "email": "e-mail"},
        "hu": {"role": "szerep", "phone": "telefon", "address": "lakc\u00edm",
               "email": "e-mail"},
        "da": {"role": "rolle", "phone": "telefon", "address": "adresse", "email": "e-mail"},
        "de": {"role": "Rolle", "phone": "Telefon", "address": "Adresse", "email": "E-Mail"},
    },
    "types": {
        "en": {"person": "Person", "organization": "Organisation", "place": "Place",
               "identifier": "Identifier", "event": "Event", "object": "Object"},
        "hu": {"person": "Szem\u00e9ly", "organization": "Szervezet", "place": "Hely",
               "identifier": "Azonos\u00edt\u00f3", "event": "Esem\u00e9ny",
               "object": "T\u00e1rgy"},
        "da": {"person": "Person", "organization": "Organisation", "place": "Sted",
               "identifier": "Identifikator", "event": "H\u00e6ndelse",
               "object": "Genstand"},
        "de": {"person": "Person", "organization": "Organisation", "place": "Ort",
               "identifier": "Kennung", "event": "Ereignis", "object": "Gegenstand"},
    },
    "tally": {
        "en": "Graph count -- repeated links of the entities asked about, counted once per "
              "date over the documents you may see (use these figures for how many times):",
        "hu": "Gr\u00e1f-sz\u00e1ml\u00e1l\u00e1s -- a k\u00e9rdezett szerepl\u0151k "
              "ism\u00e9tl\u0151d\u0151 kapcsolatai, d\u00e1tumonk\u00e9nt egyszer "
              "sz\u00e1molva, az \u00d6n sz\u00e1m\u00e1ra l\u00e1that\u00f3 dokumentumok "
              "alapj\u00e1n (a \u201eh\u00e1nyszor\u201d k\u00e9rd\u00e9sekhez ezeket a "
              "sz\u00e1mokat haszn\u00e1lja):",
        "da": "Graft\u00e6lling -- gentagne forbindelser for de adspurgte enheder, talt \u00e9n "
              "gang pr. dato i de dokumenter, du har adgang til (brug disse tal til hvor "
              "mange gange):",
        "de": "Graphz\u00e4hlung -- wiederholte Verbindungen der erfragten Eintr\u00e4ge, einmal "
              "pro Datum gez\u00e4hlt, in den Dokumenten, die Sie sehen d\u00fcrfen (verwenden "
              "Sie diese Zahlen f\u00fcr \u201ewie oft\u201c):",
    },
    "tally_row": {"en": "- %s -- %s -- %s: %d times (%s to %s)",
                  "hu": "- %s -- %s -- %s: %d alkalommal (%s \u00e9s %s k\u00f6z\u00f6tt)",
                  "da": "- %s -- %s -- %s: %d gange (fra %s til %s)",
                  "de": "- %s -- %s -- %s: %d-mal (von %s bis %s)"},
    "joined": {
        "en": "Linked by name: the records of these people from different documents were "
              "joined only by the same name; no birth date or ID number confirms it: %s.",
        "hu": "N\u00e9v alapj\u00e1n \u00f6sszekapcsolva: ezeknek a szem\u00e9lyeknek a "
              "k\u00fcl\u00f6nb\u00f6z\u0151 dokumentumokban szerepl\u0151 bejegyz\u00e9seit csak "
              "az azonos n\u00e9v k\u00f6ti \u00f6ssze, sz\u00fclet\u00e9si d\u00e1tum vagy "
              "azonos\u00edt\u00f3 nem er\u0151s\u00edti meg: %s.",
        "da": "Forbundet via navn: disse personers poster fra forskellige dokumenter er kun "
              "forbundet via samme navn; ingen f\u00f8dselsdato eller ID-nummer bekr\u00e6fter "
              "det: %s.",
        "de": "Namensbasiert verkn\u00fcpft: Die Eintr\u00e4ge dieser Personen aus "
              "verschiedenen Dokumenten sind nur \u00fcber den gleichen Namen verbunden; kein "
              "Geburtsdatum und keine Ausweisnummer best\u00e4tigt es: %s.",
    },
    "and_more": {"en": " and %d more", "hu": " \u00e9s m\u00e9g %d", "da": " og %d mere",
                 "de": " und %d weitere"},
    "counted_joined": {
        "en": "Linked by name: the counts treat records of the same name from different "
              "documents as one person, although no birth date or ID number confirms it.",
        "hu": "N\u00e9v alapj\u00e1n \u00f6sszekapcsolva: a sz\u00e1ml\u00e1l\u00e1s a "
              "k\u00fcl\u00f6nb\u00f6z\u0151 dokumentumokban szerepl\u0151 azonos nev\u0171 "
              "bejegyz\u00e9seket egy szem\u00e9lynek tekinti, b\u00e1r sz\u00fclet\u00e9si "
              "d\u00e1tum vagy azonos\u00edt\u00f3 ezt nem er\u0151s\u00edti meg.",
        "da": "Forbundet via navn: opt\u00e6llingen regner poster med samme navn fra "
              "forskellige dokumenter som \u00e9n person, selv om ingen f\u00f8dselsdato eller "
              "ID-nummer bekr\u00e6fter det.",
        "de": "Namensbasiert verkn\u00fcpft: Die Z\u00e4hlung behandelt gleichnamige "
              "Eintr\u00e4ge aus verschiedenen Dokumenten als eine Person, obwohl kein "
              "Geburtsdatum und keine Ausweisnummer es best\u00e4tigt.",
    },
    "ambiguous_names": {
        "en": "Graph search: %d names in the documents you may see belong to records that "
              "contradict each other (for example different birth dates), so they were not "
              "linked across documents; the result may be incomplete.",
        "hu": "Gr\u00e1fkeres\u00e9s: az \u00d6n sz\u00e1m\u00e1ra l\u00e1that\u00f3 "
              "dokumentumokban %d n\u00e9vhez egym\u00e1snak ellentmond\u00f3 bejegyz\u00e9sek "
              "tartoznak (p\u00e9ld\u00e1ul elt\u00e9r\u0151 sz\u00fclet\u00e9si d\u00e1tum), "
              "ez\u00e9rt ezeket nem kapcsoltuk \u00f6ssze a dokumentumok k\u00f6z\u00f6tt; az "
              "eredm\u00e9ny hi\u00e1nyos lehet.",
        "da": "Grafs\u00f8gning: %d navne i de dokumenter, du har adgang til, h\u00f8rer til "
              "poster, der modsiger hinanden (f.eks. forskellige f\u00f8dselsdatoer), s\u00e5 de "
              "blev ikke forbundet p\u00e5 tv\u00e6rs af dokumenter; resultatet kan v\u00e6re "
              "ufuldst\u00e6ndigt.",
        "de": "Graphsuche: %d Namen in den Dokumenten, die Sie sehen d\u00fcrfen, geh\u00f6ren "
              "zu Eintr\u00e4gen, die einander widersprechen (z. B. verschiedene "
              "Geburtsdaten), daher wurden sie nicht dokument\u00fcbergreifend verkn\u00fcpft; "
              "das Ergebnis kann unvollst\u00e4ndig sein.",
    },
    "qualified": {
        "en": "Same name, different place: %s -- the name in brackets (institution or source document) tells them apart. Keep it with the name in the answer and do not add up their figures.",
        "hu": "Azonos n\u00e9v, k\u00fcl\u00f6nb\u00f6z\u0151 hely: %s -- a z\u00e1r\u00f3jeles r\u00e9sz (int\u00e9zet vagy forr\u00e1sdokumentum) k\u00fcl\u00f6nb\u00f6zteti meg \u0151ket. A v\u00e1laszban is a z\u00e1r\u00f3jeles r\u00e9sszel egy\u00fctt nevezze meg \u0151ket, \u00e9s ne adja \u00f6ssze a sz\u00e1maikat.",
        "da": "Samme navn, forskelligt sted: %s -- navnet i parentes (institution eller kildedokument) skelner dem. Behold det sammen med navnet i svaret, og l\u00e6g ikke deres tal sammen.",
        "de": "Gleicher Name, anderer Ort: %s -- der Name in Klammern (Anstalt oder Quelldokument) unterscheidet sie. Behalten Sie ihn in der Antwort beim Namen und addieren Sie ihre Zahlen nicht.",
    },
    "unmerged": {
        "en": "Graph search: %d pairs of same-named records in the documents you may see "
              "await an administrator's merge decision. Until merged, links recorded in "
              "different documents are not joined, so this result may be incomplete.",
        "hu": "Gr\u00e1fkeres\u00e9s: az \u00d6n sz\u00e1m\u00e1ra l\u00e1that\u00f3 "
              "dokumentumokban %d azonos nev\u0171 bejegyz\u00e9sp\u00e1r v\u00e1r "
              "adminisztr\u00e1tori egyes\u00edt\u00e9si d\u00f6nt\u00e9sre. Am\u00edg nincsenek "
              "egyes\u00edtve, a k\u00fcl\u00f6nb\u00f6z\u0151 dokumentumokban r\u00f6gz\u00edtett "
              "kapcsolatok nem kapcsol\u00f3dnak \u00f6ssze, ez\u00e9rt az eredm\u00e9ny "
              "hi\u00e1nyos lehet.",
        "da": "Grafs\u00f8gning: %d par af poster med samme navn i de dokumenter, du har "
              "adgang til, venter p\u00e5 en administrators beslutning om sammenl\u00e6gning. "
              "Indtil da forbindes oplysninger fra forskellige dokumenter ikke, s\u00e5 "
              "resultatet kan v\u00e6re ufuldst\u00e6ndigt.",
        "de": "Graphsuche: %d Paare gleichnamiger Eintr\u00e4ge in den Dokumenten, die Sie "
              "sehen d\u00fcrfen, warten auf die Zusammenf\u00fchrungsentscheidung eines "
              "Administrators. Bis dahin werden Verbindungen aus verschiedenen Dokumenten "
              "nicht verkn\u00fcpft, das Ergebnis kann daher unvollst\u00e4ndig sein.",
    },
    "count_within": {
        "en": " Only the links stated in records or table rows that also name: %s.",
        "hu": " Csak azok a kapcsolatok, amelyeket olyan nyilvántartási rekord vagy "
              "táblázatsor rögzít, amely ezt is megnevezi: %s.",
        "da": " Kun forbindelser fra poster eller tabelrækker, der også nævner: %s.",
        "de": " Nur Verbindungen aus Datensätzen oder Tabellenzeilen, die auch Folgendes "
              "nennen: %s.",
    },
    "count_cut": {
        "en": "Only the first %d groups are listed; more may exist.",
        "hu": "Csak az első %d csoport szerepel a listában; további csoportok is lehetnek.",
        "da": "Kun de første %d grupper er vist; der kan være flere.",
        "de": "Nur die ersten %d Gruppen sind aufgeführt; es kann weitere geben.",
    },
    "partial": {
        "en": "Graph search: the graph results above are partial (not every row or link "
              "could be given to the answer). Do not conclude from them that all, each, "
              "none or only one of something holds: what is not listed may still exist. "
              "Give numbers only from a \u201cGraph count\u201d line.",
        "hu": "Gráfkeresés: a fenti gráf-eredmény részleges (nem minden sor vagy kapcsolat "
              "került a válaszba). Ne vonjon le belőle olyan állítást, hogy mindegyik, "
              "egyik sem vagy csak egy: ami nem szerepel benne, attól még létezhet. Számot "
              "csak „Gráf-számlálás” sorból adjon meg.",
        "da": "Grafsøgning: grafresultaterne ovenfor er ufuldstændige (ikke alle rækker eller "
              "forbindelser kom med i svaret). Konkludér ikke ud fra dem, at alle, hver, "
              "ingen eller kun én gælder: det, der ikke er nævnt, kan stadig findes. Angiv "
              "kun tal fra en \u201dGraftælling\u201d-linje.",
        "de": "Graphsuche: Die obigen Graphergebnisse sind unvollständig (nicht jede Zeile "
              "oder Verbindung ging in die Antwort ein). Schließen Sie daraus nicht, dass "
              "alle, jeder, keiner oder nur einer zutrifft: Nicht Aufgeführtes kann trotzdem "
              "bestehen. Zahlen nur aus einer \u201eGraphzählung\u201c-Zeile.",
    },
    "partial_claim": {
        "en": "Note: the answer makes a general claim (\u201c%s\u201d), but the graph results it "
              "was written from were partial; it holds only for the rows shown. The whole "
              "result is in the spreadsheet export and the graph counts.",
        "hu": "Figyelem: a válasz általános állítást tesz („%s”), de a gráf-eredmény, "
              "amelyből készült, részleges volt; az állítás csak a látott sorokra igaz. A "
              "teljes eredmény az Excel-exportban és a gráf-számlálásokban van.",
        "da": "Bemærk: svaret fremsætter en generel påstand (\u201d%s\u201d), men "
              "grafresultaterne, det bygger på, var ufuldstændige; den gælder kun for de viste "
              "rækker. Hele resultatet findes i regnearkseksporten og graftællingerne.",
        "de": "Hinweis: Die Antwort trifft eine allgemeine Aussage (\u201e%s\u201c), aber die "
              "zugrunde liegenden Graphergebnisse waren unvollständig; sie gilt nur für die "
              "gezeigten Zeilen. Das ganze Ergebnis steht im Tabellenexport und in den "
              "Graphzählungen.",
    },
    "namesake_counts": {
        "en": "Graph count over the whole register, per record named \u201c%s\u201d (separate "
              "records of one name; the links of each are its own):",
        "hu": "Gráf-számlálás a teljes nyilvántartásból, a „%s” nevű bejegyzésenként (egy "
              "név külön bejegyzései; mindegyiknek a saját kapcsolatai):",
        "da": "Graftælling over hele registret, pr. post med navnet \u201d%s\u201d (separate "
              "poster med ét navn; hver har sine egne forbindelser):",
        "de": "Graphzählung über das ganze Register, je Eintrag namens \u201e%s\u201c "
              "(getrennte Einträge eines Namens; jeder mit seinen eigenen Verbindungen):",
    },
    "namesake_count_row": {
        "en": "- %s: %d different linked people (%d links)",
        "hu": "- %s: %d különböző kapcsolódó személy (%d kapcsolat)",
        "da": "- %s: %d forskellige forbundne personer (%d forbindelser)",
        "de": "- %s: %d verschiedene verbundene Personen (%d Verbindungen)",
    },
    "by_number": {
        "en": "Graph search: of the %d records named \u201c%s\u201d, the one with the number "
              "the message gives (%s) is meant; the others are different people.",
        "hu": "Gráfkeresés: %d „%s” nevű bejegyzés közül az üzenetben megadott számú (%s) "
              "a keresett; a többi más személy.",
        "da": "Grafsøgning: af de %d poster med navnet \u201d%s\u201d menes den med nummeret i "
              "beskeden (%s); de øvrige er andre personer.",
        "de": "Graphsuche: Von den %d Einträgen namens \u201e%s\u201c ist der mit der Nummer aus "
              "der Nachricht (%s) gemeint; die übrigen sind andere Personen.",
    },
}
LANG_CODES = {"Hungarian": "hu", "English": "en", "Danish": "da", "German": "de"}


_QUALIFIED = re.compile(r"^(.*\S) \(([^()]+)\)$")
# A registry, ID or case number a message may name a person by ("G898358", "NY-301205").
_NUMBER_RE = re.compile(r"(?<![\w/-])[A-Za-z]{0,4}[-/]?\d[\dA-Za-z/-]{2,}(?![\w/-])")


def _t(key, code):
    return _TEXT[key].get(code) or _TEXT[key]["en"]


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").casefold())
                   if unicodedata.category(c) != "Mn").strip()


def shown_label(node_id, node, code, kind_label=None):
    """A graph node's name for the model, never its internal id: a person, event
    or record id is a hash the answer would copy (M2-1: "4de88373..." in place of
    two orders). Without a label: the value an identifier, place or organisation
    id is made of, else the node's kind in the user's language."""
    node = node or {}
    node_id = node_id or node.get("id")
    # The graph labels a node no visible document names by its id.
    if node.get("label") and node["label"] != node_id:
        return node["label"]
    prefix, _, rest = str(node_id or "").partition(":")
    rest = rest.split("@", 1)[0]
    if prefix == "id" and ":" in rest:
        return rest.split(":", 1)[1]
    if prefix in ("organization", "place", "object") and rest:
        return rest
    kind = node.get("subtype") or node.get("type") or (prefix if prefix in ENTITY_TYPES else "")
    if not kind:
        return "\u2013"
    return kind_label(kind) if kind_label else _t("types", code).get(kind) or kind


# A general claim over a whole set ("mindegyik csak egyhez kapcsolódik") that a
# partial graph result cannot carry (B1, Q10). Matched on folded text.
_UNIVERSAL = {
    "hu": r"\b(mindegyik\w*|mindannyi\w*|valamennyi\w*|egyik\w*\s+sem|egyikuk\s+sem|"
          r"senki\s+(?:mas|sem)\w*|kivetel\s+nelkul|csak\s+egy(?:hez|et|re|nel|tol|ikhez)\b|"
          r"kizarolag\s+egy\w*)",
    "en": r"\b(each of (?:them|these|the \w+)|every one of|all of them|none of (?:them|the)|"
          r"no other|only one|without exception)\b",
    "da": r"\b(hver af dem|alle sammen|ingen af dem|ingen andre|kun (?:en|et|een)|"
          r"uden undtagelse)\b",
    "de": r"\b(jede[rsn]? von ihnen|alle von ihnen|keine[rsn]? von ihnen|kein(?:e|en)? andere\w*|"
          r"nur (?:eine[nmrs]?|ein)\b|ausnahmslos)",
}


def universal_claims(text, lang=None):
    """The general claims ("mindegyik", "egyik sem", "only one") an answer makes,
    as written (folded), distinct, in order."""
    code = LANG_CODES.get(lang or "", "en")
    text = unicodedata.normalize("NFC", text or "")
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                    if unicodedata.category(c) != "Mn")
    # Accents removed one for one: the claim is quoted as the answer wrote it.
    same = len(plain) == len(text)
    found = []
    for m in re.finditer(_UNIVERSAL.get(code, _UNIVERSAL["en"]), plain):
        claim = " ".join((text[m.start():m.end()] if same else m.group(0)).split())
        if claim not in found:
            found.append(claim)
    return found


def partial_claim_note(answer, info, lang=None):
    """The note shown under an answer that draws a general claim from a partial
    graph result; None otherwise."""
    if not answer or not (info or {}).get("partial"):
        return None
    claims = universal_claims(answer, lang)
    if not claims:
        return None
    return _t("partial_claim", LANG_CODES.get(lang or "", "en")) % ", ".join(claims[:3])


# 54/1 (AL1): the planning rounds and the tools of one question share one time budget.
# M10 ("beszállító több soron") ran ~11 minutes: every planning call (PLAN_TIMEOUT), every
# query try of every register call (record_table) and every round had its own time-out,
# and they added up, with the GPU queue's wait inside each. When the budget is spent no
# further call starts; the answer is made from what was worked out, with budget_note.
DEFAULT_BUDGET = 180


def analyst_budget(raw):
    """ADAPTER_ANALYST_BUDGET: seconds the planning and the tools of one question may take
    together (30-1800). Unset or invalid: DEFAULT_BUDGET (invalid logged)."""
    text = (raw or "").strip()
    if not text:
        return DEFAULT_BUDGET
    try:
        value = int(text)
    except ValueError:
        value = None
    if value is None or not 30 <= value <= 1800:
        sys.stderr.write("[adapter] ADAPTER_ANALYST_BUDGET=%r is not 30-1800 seconds: %d\n"
                         % (raw, DEFAULT_BUDGET))
        return DEFAULT_BUDGET
    return value


def out_of_time():
    """The question's budget (gpu_gate.within) has no room for another model call."""
    left = gpu_gate.remaining()
    return left is not None and left < gpu_gate.MIN_CALL_SECONDS


def budget_note(info, lang=None):
    """The note under an answer whose analysis ran out of its budget; None otherwise."""
    info = info or {}
    if info.get("stop") != "out_of_time" and not any(
            t.get("out_of_time") for t in info.get("record_tables") or ()):
        return None
    return _t("budget", LANG_CODES.get(lang or "", "en"))


# -- the domain profile ----------------------------------------------------------
_PROFILE = {"at": 0.0, "profile": None, "client": None}


def profile(client):
    """The active domain profile, cached briefly (an admin may change it)."""
    if _PROFILE["profile"] is None or _PROFILE["client"] is not client \
            or time.time() - _PROFILE["at"] > PROFILE_TTL:
        _PROFILE.update(profile=client.post("/profile/get", {}).get("profile") or {},
                        at=time.time(), client=client)
    return _PROFILE["profile"]


def protected_member(prof, access):
    """E29: is the caller one of the profile's protected_principals (the FEFO)?
    `access` is the flattened filter (acl.Access.as_rag()); only a membership
    the directory answered without error counts, as in the graph."""
    principals = {str(p).casefold() for p in (prof or {}).get("protected_principals") or ()}
    if not principals or not isinstance(access, dict) or access.get("membership_known") is not True:
        return False
    return bool(principals & {str(p).casefold() for p in access.get("principals") or ()})


def for_caller(prof, access):
    """The profile as this caller's planner and investigation may use it: without
    the protected relations (an informant's link) unless the caller is a member.
    The graph hides them anyway; the planner must not even suggest them."""
    if not prof or protected_member(prof, access) or not any(
            r.get("protected") for r in prof.get("relation_types") or []):
        return prof
    return dict(prof, relation_types=[r for r in prof.get("relation_types") or []
                                      if not r.get("protected")])


def _label_of(labels, code, fallback):
    labels = labels or {}
    return labels.get(code) or labels.get("en") or fallback


def vocabulary(prof, lang=None):
    """The kinds and relations of the profile, for the planner."""
    code = LANG_CODES.get(lang or "", "en")
    subtypes = {}
    for s in prof.get("entity_subtypes") or []:
        subtypes.setdefault(s.get("type"), []).append(
            "%s = %s" % (s["id"], _label_of(s.get("label"), code, s["id"])))
    kinds = ["%s (%s)" % (t, ", ".join(subtypes[t])) if subtypes.get(t) else t
             for t in ENTITY_TYPES]
    relations = []
    # The generic built-ins last: listed first, they were picked for named links.
    ordered = sorted(prof.get("relation_types") or [],
                     key=lambda r: r.get("id") in GENERIC_RELATIONS)
    for r in ordered:
        ends = ""
        if r.get("from") or r.get("to"):
            ends = " (%s -> %s)" % ("/".join(r.get("from") or ["any"]),
                                    "/".join(r.get("to") or ["any"]))
        # The words a user may write for it ("kapcsolattartó" for a relative).
        also = [s for s in r.get("synonyms") or [] if isinstance(s, str) and s.strip()]
        if also:
            ends += " [also: %s]" % ", ".join(also[:MAX_SYNONYMS])
        if r["id"] in GENERIC_RELATIONS:
            ends += " -- %s" % GENERIC_RELATIONS[r["id"]]
        relations.append("%s = %s%s" % (r["id"], _label_of(r.get("label"), code, r["id"]), ends))
    return ("ENTITY KINDS (a kind is a type or one of its subtypes): %s\nRELATIONS: %s"
            % ("; ".join(kinds), "; ".join(relations)))


SHARED_CONTACT_MODES = ("off", "ask", "always")


def shared_contact_mode(raw):
    """ADAPTER_INVESTIGATE_SHARED_CONTACT: ask (default when unset), always or off;
    an unknown value is off (the investigation then never takes the step)."""
    if raw is None or not raw.strip():
        return "ask"
    value = raw.strip().lower()
    return value if value in SHARED_CONTACT_MODES else "off"


def investigate_config(prof, relations, via, branch=50, max_rows=500, answer_rows=80,
                       shared_contact="off"):
    """The links an investigation follows, limited to the profile's relations;
    None (no investigate tool) when none of them is there: an unknown id must
    not turn into "follow everything". `answer_rows`: the rows given to the
    answer model (the export, the diagram and the summaries get them all).
    `shared_contact`: whether the "through a shared contact" step is off, taken
    when the message asks for it, or always; only with holding relations."""
    known = {r.get("id") for r in (prof or {}).get("relation_types") or []}
    relations = [r for r in relations or [] if r in known and r not in GENERIC_RELATIONS]
    via = [r for r in via or [] if r in known and r not in GENERIC_RELATIONS]
    if not relations and not via:
        return None
    holding = any(r.get("holding") for r in (prof or {}).get("relation_types") or [])
    if shared_contact not in SHARED_CONTACT_MODES or not holding:
        shared_contact = "off"
    return {"relations": relations, "via": via, "branch": max(1, min(int(branch), 50)),
            "max_rows": max(1, min(int(max_rows), 500)),
            "answer_rows": max(1, min(int(answer_rows), 500)), "shared_contact": shared_contact}


def investigate_tool(prof, config, lang=None):
    """The planner's line for the investigation, naming the links it follows."""
    if not config:
        return ""
    code = LANG_CODES.get(lang or "", "en")
    labels = {r["id"]: _label_of(r.get("label"), code, r["id"])
              for r in (prof or {}).get("relation_types") or []}
    parts = ["%s (%s)" % (rid, labels.get(rid, rid)) for rid in config["relations"]]
    parts += ["people sharing a %s (%s) link to the same entity" % (rid, labels.get(rid, rid))
              for rid in config["via"]]
    line = _fill(INVESTIGATE_TOOL, dict(_example_values(planner_examples(prof)),
                                        links=" and ".join(parts)))
    if config.get("shared_contact") == "ask":
        line = line.rstrip("\n") + INVESTIGATE_SHARED_ARG + "\n"
    return line


# -- planning ------------------------------------------------------------------
def _transcript(history, turns=6, chars=600):
    lines = []
    for turn in (history or [])[-turns:]:
        content = (turn.get("content") or "").strip()
        if turn.get("role") in ("user", "assistant") and content:
            lines.append("%s: %s" % ("USER" if turn["role"] == "user" else "ASSISTANT",
                                     content[:chars]))
    return "\n".join(lines)


def _text(value, cap=120):
    return value.strip()[:cap] if isinstance(value, str) and value.strip() else None


def _side_args(value):
    value = value if isinstance(value, dict) else {}
    return {k: v for k, v in (("kind", _text(value.get("kind"))),
                              ("name", _text(value.get("name")))) if v}


def _clean_args(tool, args):
    args = args if isinstance(args, dict) else {}
    if tool == "analyze_document":
        name = _text(args.get("file"), 260)
        return {"file": name} if name else None
    if tool == "read_all":
        raw = args.get("terms")
        raw = [raw] if isinstance(raw, str) else raw
        terms = list(dict.fromkeys(t for t in (_text(x, 80) for x in raw or []) if t))
        if not terms:
            return None
        return {"terms": terms[:MAX_READ_TERMS],
                "mode": "all" if args.get("mode") == "all" else "any"}
    if tool == "records":
        return {k: v for k, v in (("source", _text(args.get("source"))),
                                  ("question", _text(args.get("question"), 500))) if v}
    if tool == "investigate":
        start = args.get("start")
        if isinstance(start, dict):
            start = start.get("name")
        start = _text(start) or _text(args.get("entity")) or _text(args.get("name"))
        if not start:
            return None
        levels = args.get("levels")
        if isinstance(levels, str) and levels.strip().isdigit():
            levels = int(levels.strip())
        if isinstance(levels, bool) or not isinstance(levels, int):
            levels = DEFAULT_INVESTIGATE_LEVELS
        out = {"start": start, "levels": max(1, min(levels, MAX_INVESTIGATE_LEVELS))}
        if args.get("shared_contact") is True:
            out["shared_contact"] = True
        return out
    out = {}
    for key in ("entity", "a", "b", "kind", "name", "relation", "other_kind", "first", "then"):
        value = _text(args.get(key))
        if value:
            out[key] = value
    for key in ("from", "to"):
        value = args.get(key)
        if isinstance(value, str) and _DATE_RE.match(value.strip()):
            out[key] = value.strip()
    if tool == "find_pattern":
        steps = []
        for raw in [s for s in args.get("steps") or [] if isinstance(s, dict)][:MAX_STEPS]:
            step = _side_args(raw)
            relation = _text(raw.get("relation"))
            if relation:
                step["relation"] = relation
            steps.append(step)
        if not steps:
            return None
        out["start"] = _side_args(args.get("start"))
        out["steps"] = steps
    if tool == "count":
        group = args.get("group_by")
        out["group_by"] = group if group in GROUP_BY else "entity"
        place = _text(args.get("in"))
        if place:
            out["in"] = place
    if tool == "sequence":
        days = args.get("within_days")
        out["within_days"] = days if isinstance(days, int) and 0 <= days <= 3660 else 30
    need = {"relations": ("entity",), "timeline": ("entity",), "copresence": ("entity",),
            "connection": ("a", "b"), "common": ("a", "b"),
            "sequence": ("first", "then")}.get(tool, ())
    return out if all(k in out for k in need) else None


def parse_plan(text):
    """The planner's reply as {"action", "calls", "search", "question", "more"}, or None."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    if action == "clarify":
        question = data.get("question")
        if isinstance(question, str) and question.strip():
            return {"action": "clarify", "question": question.strip()[:500], "calls": [],
                    "search": "", "more": False}
        return None
    if action in ("chat", "done"):
        return {"action": action, "calls": [], "search": "", "more": False}
    if action != "tools":
        return None
    calls = []
    for call in data.get("calls") or []:
        if not isinstance(call, dict) or call.get("tool") not in TOOLS:
            continue
        args = _clean_args(call["tool"], call.get("args"))
        if args is not None:
            calls.append({"tool": call["tool"], "args": args})
    search = data.get("search")
    return {"action": "tools", "calls": calls[:MAX_CALLS],
            "search": search.strip()[:500] if isinstance(search, str) else "",
            "more": data.get("more") is True}


def plan(question, history, lang=None, vocab="", results="", deep=False, investigate="",
         examples=None, table=""):
    """One planning call; None when the model is off, fails or answers nonsense
    (the caller then keeps the plain document + graph-facts path). `deep` offers
    the full-reading tool (first round only); `investigate` is the planner's line
    for the investigation tool (investigate_tool), "" when it is not offered;
    `table` the line of the register tool (record_table.planner_line), "" when no
    register is visible. `examples`: planner_examples(profile); None: the neutral ones."""
    if llm.GENERATE == "off":
        return None
    _PLAN.timed_out = False
    values = _example_values(examples)
    system = _fill(PLANNER, dict(
        values, vocabulary=vocab, investigate=investigate or "", table=table or "",
        person_chain="" if investigate else _fill(PERSON_CHAIN_EXAMPLE, values),
        chain_rule=_fill(INVESTIGATE_CHAIN_RULE, values) if investigate else "",
        deep=DEEP_TOOL if deep else "")) + (
        " Write any question to the user in %s." % lang if lang else "") + \
        llm.organisation_block()
    convo = _transcript(history)
    user = ("CONVERSATION:\n%s\n\nMESSAGE: %s" % (convo, question)) if convo \
        else "MESSAGE: %s" % question
    if results:
        user += ("\n\nRESULTS SO FAR:\n%s\n\nPlan the next calls with the names found "
                 "above (the top of a ranking first) for the part of the message still "
                 'unanswered, or reply {"action": "done"} if nothing is left. Never repeat '
                 "a call listed above." % results)
    try:
        content, _, _ = llm._chat(system, user, timeout=PLAN_TIMEOUT, stream=False,
                                  num_predict=600, response_format="json")
    except Exception as e:  # noqa: BLE001
        # 54/1 (AL1): a plan that did not fit its time is said under the answer
        _PLAN.timed_out = isinstance(e, TimeoutError) or \
            isinstance(getattr(e, "reason", None), TimeoutError)
        return None
    parsed = parse_plan(content)
    if parsed is None:
        return None
    # "Sava György" for the "Száva György" the user wrote finds nobody (name_anchor)
    return anchor_plan(parsed, name_anchor.Reference(
        name_anchor.user_texts(question, history) + [results or ""]))


_NAME_ARGS = ("entity", "a", "b", "name", "start")


def anchor_plan(parsed, reference):
    """The plan with the names its calls and its search misspell set to the spelling of
    `reference` (name_anchor)."""
    def name(value):
        return name_anchor.anchor(value, reference, capitalized_only=False)[0] \
            if isinstance(value, str) else value

    def side(value):
        return dict(value, name=name(value["name"])) \
            if isinstance(value, dict) and "name" in value else value

    calls = []
    for call in parsed["calls"]:
        args = dict(call["args"])
        for key in _NAME_ARGS:
            if key in args:
                args[key] = side(args[key]) if isinstance(args[key], dict) else name(args[key])
        if "steps" in args:
            args["steps"] = [side(step) for step in args["steps"]]
        if "terms" in args:
            args["terms"] = [name(term) for term in args["terms"]]
        if "question" in args:
            args["question"] = name_anchor.anchor(args["question"], reference)[0]
        calls.append(dict(call, args=args))
    out = dict(parsed, calls=calls)
    for key in ("search", "question"):
        if out.get(key):
            out[key] = name_anchor.anchor(out[key], reference)[0]
    return out


_PLAN = threading.local()


def plan_timed_out():
    """Whether this thread's last plan() call ran out of time (54/1)."""
    return bool(getattr(_PLAN, "timed_out", False))


def orchestrate(run, first, replan, max_rounds=MAX_ROUNDS):
    """Runs the plan; while it asks to see results, replans with them.
    `replan(results_text)` returns the next plan or None. Raises Clarify."""
    current = first
    for round_no in range(1, max_rounds + 1):
        run.run(current["calls"], round_no)
        if not current.get("more"):
            run.stop = "complete"
            break
        if run.investigations:
            # The table already holds every level of the chain: further rounds
            # only re-query parts of it and crowd the answer with partial chains.
            run.stop = "investigated"
            break
        if round_no == max_rounds:
            run.stop = "max_rounds"
            break
        if out_of_time():
            # 54/1: the question's budget is spent: no further planning round
            run.stop = "out_of_time"
            break
        nxt = replan(run.summary())
        if not nxt or nxt["action"] != "tools":
            run.stop = "out_of_time" if nxt is None and plan_timed_out() else \
                (nxt or {}).get("action") or "invalid"
            break
        # A planner that repeats itself has nothing further to look up.
        nxt = dict(nxt, calls=run.fresh(nxt["calls"]))
        if not nxt["calls"]:
            run.stop = "repeat"
            break
        current = nxt
    return run.output(), run.info()


def _links(relation, ends):
    """Whether a profile relation can join the two sides (types or None for any)
    in either direction."""
    if not ends:
        return True
    a, b = ends
    src, dst = relation.get("from") or ENTITY_TYPES, relation.get("to") or ENTITY_TYPES

    def fits(side, allowed):
        return side is None or bool(set(side) & set(allowed))
    return (fits(a, src) and fits(b, dst)) or (fits(a, dst) and fits(b, src))


# -- running the plan ----------------------------------------------------------
class Clarify(Exception):
    """A name the user gave fits several different entities."""

    def __init__(self, question):
        super().__init__(question)
        self.question = question


def _table_model(system, user):
    """The table tool's query writer: one JSON call of the chat model."""
    content, _, _ = llm._chat(system, user, timeout=PLAN_TIMEOUT, stream=False,
                              num_predict=record_table.NUM_PREDICT, response_format="json")
    return content


class Run:
    """Executes plans against the graph within one caller's scope."""

    def __init__(self, client, scope_body, visible, lang=None, max_facts=40, prof=None,
                 name_join=False, message="", investigate=None, doc_refs=(),
                 record_sources=None, table_model=None, table_rows=None, followup=False,
                 table_cache=None, table_timeout=None):
        self.client = client
        self.scope = scope_body
        self.visible = visible
        self.code = LANG_CODES.get(lang or "", "en")
        self.max_facts = max_facts
        # 52/10: the registers whose rows the table tool computes on (/query/records,
        # rows: false); empty: no tool. `table_model(system, user)` writes its query.
        self.record_sources = list(record_sources or [])
        self.table_model = table_model or _table_model
        self.table_rows = table_rows or record_table.DEFAULT_MAX_ROWS
        # record_table.Cache shared by the questions (None: rows read on each), and the
        # seconds one of its queries may run.
        self.table_cache = table_cache
        self.table_timeout = table_timeout or record_table.SQL_TIMEOUT
        self.record_tables = []
        # A message that continues the conversation (the planner's wording resolves it).
        self.followup = bool(followup)
        # The identifier subtypes a source document states as its own file or
        # case number ("case_number"): shown beside the facts it backs.
        self.doc_refs = [s for s in doc_refs or () if s]
        # investigate_config(): the links an investigation follows; None: no tool.
        self.investigate_cfg = investigate
        # The investigation tables: their rows go to the answer outside the facts
        # cap (a cut table would read as complete), and to the response for export.
        self.table = []
        # The nodes of the investigation rows as the graph gave them: the
        # spreadsheet reads birth data from here (personal_data()); never part of
        # the answer or the response.
        self._row_nodes = {}
        # What the answer must show about its tables (cut, rows left to the export).
        self._table_notes = []
        self.investigations = []
        # Per investigation: its visible subgraph (investigation_graph()), kept
        # out of the answer; the subgraph view rebuilds it on request.
        self.investigation_graphs = []
        # The user's message: a kind of link it names ("kapcsolattartói") overrides a
        # generic relation the planner chose for it.
        self.message = message or ""
        self._stated = None
        # Patterns, sequences and counts treat same-named records as one person
        # (graph_service/namesakes.py); the answer names who was joined so.
        self.name_join = name_join
        self.joined = {}
        self._namesake_notes = []
        self._joined_counts = False
        self._ambiguous = 0
        self.contexts = []
        self.notes = []
        self.documents = {}
        self.nodes = {}
        self.calls = []
        self._seen = set()
        self._names = {}
        self._profile = prof
        self._maps = None
        self._call_facts = 0
        self._call_budget = max_facts
        self._call_labels = set()
        # Distinct dates of each link of a named entity: how many times, counted here.
        self._tally = {}
        # The people the facts name, in order: their identity data goes with them.
        self._people = []
        # The ids of the names the first planning round passed: the people the
        # message itself is about (later rounds continue from names found).
        self._asked = set()
        self._round = 1
        # A kind word passed as a name ("cell"): its query is skipped quietly.
        self._kind_as_name = False
        # A call skipped on purpose (a pattern touching no one the message named).
        self._quiet = False
        self._unmerged = None
        self._unmerged_noted = False
        # Shown under the answer when a cross-document query came back empty
        # for a reason the model tends to drop (records awaiting a merge).
        self._reason = None
        # Why the planning rounds ended (complete, done, repeat, max_rounds ...).
        self.stop = None
        # Relation facts given to the answer, and those only named together (proactive.py).
        self.edge_facts = 0
        self.weak_facts = 0
        # Folded names several separate records carry: their facts name each record
        # with its number or birth date, so a link is never read as another's (B2).
        self._shared_labels = set()
        # The results given to the answer are a part of what the graph found (a
        # facts cap, a cut table or ranking): said once, and checked under the answer.
        self.partial = False
        self._namesakes_counted = set()

    def query(self, name, **params):
        if self.name_join and name in ("match", "aggregate", "sequence", "investigate"):
            params["join_namesakes"] = True
        if self.doc_refs:
            params["doc_refs"] = list(self.doc_refs)
        res = self.client.post("/query/" + name, dict(self.scope, **params))
        self.documents.update(res.get("documents") or {})
        if params.get("join_namesakes"):
            self._ambiguous = max(self._ambiguous,
                                  int((res.get("namesakes") or {}).get("ambiguous") or 0))
        return res

    def _mark_joined(self, nodes):
        """Note the people of a result that stand for several same-named records."""
        for node in nodes:
            if node and len(node.get("joined") or []) > 1 and node.get("label"):
                self.joined[node["label"]] = len(node["joined"])

    # the domain profile, in the user's language
    def _label_maps(self):
        if self._maps is None:
            if self._profile is None:
                self._profile = self.client.post("/profile/get", {}).get("profile") or {}
            self._maps = (
                {r["id"]: r for r in self._profile.get("relation_types") or []},
                {s["id"]: s for s in self._profile.get("entity_subtypes") or []})
        return self._maps

    def _label(self, entries, key):
        return _label_of((entries.get(key) or {}).get("label"), self.code, key)

    def _kind_label(self, kind):
        """A subtype or entity type id in the user's language."""
        _, subtypes = self._label_maps()
        if kind in subtypes:
            return self._label(subtypes, kind)
        return _t("types", self.code).get(kind) or kind

    def kind_spec(self, kind):
        """A side filter for a kind (type or subtype, by id or label); None if unknown."""
        if not kind:
            return {}
        found = self.kind_of_word(kind)
        if found in ENTITY_TYPES:
            return {"types": [found]}
        if found:
            return {"subtypes": [found]}
        self.notes.append(_t("unknown", self.code) % kind)
        return None

    def relation_ids(self, relation, ends=None):
        """Relation type ids for an id, label or synonym; [] when none is given,
        None when it is unknown (a count over every relation would mislead).
        `ends`: (types, types) a pattern step links -- the previous and the target
        side, None for any --, used when a generic relation gives way to the
        stated one."""
        if not relation:
            return []
        wanted = fold(relation)
        relations, _ = self._label_maps()
        ids = [rid for rid, r in relations.items()
               if wanted in {fold(rid), *(fold(v) for v in (r.get("label") or {}).values()),
                             *(fold(v) for v in r.get("synonyms") or [])}]
        if not ids:
            self.notes.append(_t("unknown", self.code) % relation)
            return None
        if set(ids) <= set(GENERIC_RELATIONS):
            stated = self._stated_relations(ends)
            if len(stated) == 1:
                return stated
        return ids

    def _stated_relations(self, ends=None):
        """The specific relations the message names by a label or synonym word
        (inflected: "kapcsolattartói") that can link the two `ends`."""
        relations, _ = self._label_maps()
        return [rid for rid in self._stated_terms()
                if _links(relations[rid], ends)]

    def _stated_terms(self):
        """{relation id: the label or synonym the message names it by}, once per run."""
        if self._stated is not None:
            return self._stated
        words = re.findall(r"\w+", fold(self.message))
        text = " ".join(words)
        relations, _ = self._label_maps()
        self._stated = {}
        for rid, r in relations.items():
            if rid in GENERIC_RELATIONS:
                continue
            terms = [t for t in [*(r.get("label") or {}).values(), *(r.get("synonyms") or [])]
                     if isinstance(t, str)]
            for original in terms:
                term = " ".join(re.findall(r"\w+", fold(original)))
                if len(term) < MIN_STATED and " " not in term:
                    continue
                if (" " in term and term in text) or any(w.startswith(term) for w in words):
                    self._stated[rid] = original
                    break
        return self._stated

    def _types_of(self, spec):
        """The entity types a side filter can match (None: any)."""
        if not spec:
            return None
        if spec.get("types"):
            return list(spec["types"])
        _, subtypes = self._label_maps()
        types = {(subtypes.get(s) or {}).get("type") for s in spec.get("subtypes") or []}
        types |= {(self.nodes.get(i) or {}).get("type") for i in spec.get("ids") or []}
        return sorted(t for t in types if t) or None

    def kind_of_word(self, word):
        """The kind id a word names ("Fogvatartott" -> inmate), else None."""
        wanted = fold(word)
        if wanted in ENTITY_TYPES:
            return wanted
        _, subtypes = self._label_maps()
        for sid, s in subtypes.items():
            if wanted in {fold(sid), *(fold(v) for v in (s.get("label") or {}).values())}:
                return sid
        return None

    def side(self, kind=None, name=None):
        """The filter for one side of a link; None when it cannot match anything."""
        if name and self.kind_of_word(name):
            # A category passed as a name ("Inmate") means every entity of that kind;
            # the word is at least as specific as a kind given beside it.
            kind, name = self.kind_of_word(name), None
        spec = self.kind_spec(kind)
        if spec is None:
            return None  # an unknown kind must not widen the search to everything
        if name:
            ids = self.resolve(name)
            if not ids:
                return None
            spec = dict(spec, ids=ids)
        return spec

    def describe(self, nodes):
        """One option line for records sharing a name (namesakes are one choice)."""
        node = nodes[0]
        kind = self._kind_label(node.get("subtype") or node["type"])
        docs = sum(len(n.get("documents") or []) for n in nodes)
        count = ("1 document" if docs == 1 and self.code == "en"
                 else _t("documents", self.code) % docs)
        return "%s (%s, %s)" % (node["label"], kind, count)

    def _options(self, name, found):
        """The ask-back text when `found` holds different names, else None."""
        groups = {}
        for n in found:
            groups.setdefault(fold(n["label"]), []).append(n)
        if len(groups) < 2:
            return None
        options = "\n".join("- " + self.describe(g)
                            for g in list(groups.values())[:MAX_CANDIDATES])
        return "%s\n\n%s" % (_t("ambiguous", self.code) % name, options)

    def _find_prefix(self, word):
        """Entities for one inflected word ("Nagyot" -> Nagy ...), longest prefix first."""
        for cut in range(len(word), MIN_PREFIX - 1, -1):
            stem = word[:cut]
            found = (self.query("find", text=stem, limit=20, types=ENTITY_TYPES)
                     .get("entities") or [])
            # "Nagy" means the Nagys, not "Nagykanizsa".
            whole = [n for n in found if fold(stem) in fold(n["label"]).split()]
            if whole or found:
                return stem, whole or found
        return word, []

    def name_options(self, text):
        """For a question the planner wants to ask back: if the message names
        someone only partly and the graph knows several such names, list them."""
        if self.query("mentioned", text=(text or "")[:4000], limit=1,
                      types=ENTITY_TYPES).get("entities"):
            return None  # a full name is there; the planner's own question stands
        for word in _NAME_RE.findall(text or ""):
            stem, found = self._find_prefix(word)
            question = self._options(stem, found)
            if question:
                return question
        return None

    def resolve(self, name):
        """Ids for one name. Namesakes (same name, separate records) are kept
        together; different entities that fit a partial name are asked back."""
        key = fold(name)
        if key in self._names:
            return self._names[key]
        if self.kind_of_word(name):
            # A planner slip ("common: Kovács, cell"): a kind is no one's name, and
            # a "nothing named cell" note would reach the answer.
            self._kind_as_name = True
            return []
        found = self.query("find", text=name, limit=8, types=ENTITY_TYPES).get("entities") or []
        exact = [n for n in found if key in {fold(x) for x in [n["label"], *n.get("aliases", [])]}]
        if exact:
            picked = exact
        elif len(found) == 1 or len({fold(n["label"]) for n in found}) == 1:
            picked = found
        elif found:
            raise Clarify(self._options(name, found))
        else:
            # Inflected forms ("Kovács Jánossal") are matched by the mention finder.
            picked = (self.query("mentioned", text=name, limit=1, types=ENTITY_TYPES)
                      .get("entities") or [])
            # A number, e-mail or address that is not there is just not there:
            # its first letters ("kovacs.gabor@...") are nobody's name.
            if not picked and len(name.split()) == 1 and _PLAIN_WORD.fullmatch(name):
                stem, found = self._find_prefix(name)
                question = self._options(stem, found)
                if question:
                    raise Clarify(question)
                picked = found
        for node in picked:
            self.nodes[node["id"]] = node
        if len(picked) > 1:
            numbered = self._by_stated_number(picked)
            if numbered:
                # The message names the person by a registry or ID number: the
                # namesakes holding another (or none) are other people (B2, Q01).
                self.notes.append(_t("by_number", self.code) % (
                    len(picked), picked[0]["label"], ", ".join(numbered[1])))
                picked = numbered[0]
        if not picked:
            self.notes.append(_t("not_found", self.code) % name)
        elif len(picked) > 1:
            note = _t("namesakes", self.code) % (len(picked), picked[0]["label"])
            self.notes.append(note)
            # Two people of one name must not read as one: said under the answer too.
            if note not in self._namesake_notes:
                self._namesake_notes.append(note)
            self._shared_labels.update(fold(n["label"]) for n in picked)
            self._count_namesakes(picked)
        self._names[key] = [n["id"] for n in picked]
        if self._round == 1:
            self._asked.update(self._names[key])
        return self._names[key]

    def _id_values(self, node):
        """{folded, spaceless value: as written} of the registry and ID numbers a
        node's visible documents state."""
        out = {}
        for attr in node.get("attributes") or []:
            doc = self.documents.get(attr.get("doc_id"))
            if attr.get("name") in ID_ATTRS and doc is not None \
                    and self.visible(doc.get("source_path") or ""):
                value = str(attr.get("value") or "")
                out[re.sub(r"\s+", "", fold(value))] = value
        return out

    def _by_stated_number(self, picked):
        """(the namesakes holding a number the message writes, those numbers), or
        None when the message gives none of theirs."""
        stated = {re.sub(r"\s+", "", fold(m)) for m in _NUMBER_RE.findall(self.message)}
        if not stated:
            return None
        kept, numbers = [], []
        for node in picked:
            held = self._id_values(node)
            hits = [held[v] for v in held if v in stated]
            if hits:
                kept.append(node)
                numbers += [h for h in hits if h not in numbers]
        return (kept, numbers) if kept else None

    def _qualifier(self, node):
        """What tells one of several same-named records apart: its registry or ID
        number, else its birth date, as its visible documents state; "" if none."""
        numbers = list(self._id_values(node).values())
        if numbers:
            return ", ".join(sorted(numbers))
        labels = {k: v.get(self.code) or v["en"] for k, v in DOSSIER_TEXT["attr"].items()}
        for name in ("birth_date", "birth_place", "mother_name"):
            for attr in node.get("attributes") or []:
                doc = self.documents.get(attr.get("doc_id"))
                if attr.get("name") == name and doc is not None \
                        and self.visible(doc.get("source_path") or ""):
                    return "%s: %s" % (labels.get(name, name), attr.get("value"))
        return ""

    def _count_namesakes(self, picked):
        """Each same-named record's links counted over the whole register (one
        aggregate, not the facts the answer gets): which of them is linked to
        several people is read from here (B1, Q10). Advisory: a graph that cannot
        answer leaves it out."""
        ids = [n["id"] for n in picked]
        key = tuple(sorted(ids))
        if key in self._namesakes_counted:
            return
        self._namesakes_counted.add(key)
        try:
            res = self.client.post("/query/aggregate", dict(
                self.scope, focus={"ids": ids[:50]}, other={"types": ["person"]},
                group_by="focus", limit=len(ids)))
        except Exception:  # noqa: BLE001 -- the note is advisory
            return
        self.documents.update(res.get("documents") or {})
        rows = {r.get("key"): r for r in res.get("rows") or [] if r.get("key") in ids}
        if not rows:
            return
        lines = []
        for node in sorted(picked, key=lambda n: (-(rows.get(n["id"]) or {}).get("distinct", 0),
                                                  n["id"])):
            row = rows.get(node["id"]) or {}
            lines.append(_t("namesake_count_row", self.code) % (
                self._name(node["id"]), int(row.get("distinct") or 0),
                int(row.get("count") or 0)))
        self.notes.append(_t("namesake_counts", self.code) % picked[0]["label"]
                          + "\n" + "\n".join(lines))

    def _evidence(self, edge):
        return [ev for ev in edge.get("evidence") or []
                if ev.get("doc_id") in self.documents
                and self.visible(self.documents[ev["doc_id"]].get("source_path") or "")]

    def _ref_label(self, subtype):
        """The profile's word for a document number: its pattern's label
        ("Ügy- vagy iktatószám"), else the subtype's."""
        self._label_maps()
        for pattern in (self._profile or {}).get("identifier_patterns") or []:
            if pattern.get("subtype") == subtype:
                return _label_of(pattern.get("label"), self.code, subtype)
        return self._kind_label(subtype)

    def doc_ref_note(self, doc):
        """' [Ügy- vagy iktatószám: J-2025/6545]': the numbers a source document
        states (the graph's document metadata); "" when none."""
        refs = (doc or {}).get("refs") or {}
        parts = ["%s: %s" % (self._ref_label(sub), ", ".join(str(v) for v in vals))
                 for sub, vals in sorted(refs.items())
                 if sub in self.doc_refs and isinstance(vals, list) and vals]
        return " [%s]" % "; ".join(parts) if parts else ""

    def _add(self, text, ev):
        if len(self.contexts) >= self.max_facts or self._call_facts >= self._call_budget:
            self.partial = True
            return False
        doc = self.documents[ev["doc_id"]]
        key = (text, doc.get("source_path"), ev.get("page"))
        if key in self._seen:
            return True
        self._seen.add(key)
        quote = " ".join((ev.get("quote") or "").split())
        self.contexts.append({
            "text": "%s%s%s" % (text, self.doc_ref_note(doc), ' "%s"' % quote if quote else ""),
            "source_path": doc.get("source_path"), "corpus_id": doc.get("corpus_id"),
            "page_number": ev.get("page"), "chunk_id": None, "score": 1.0,
            "origin": "graph"})
        self._call_facts += 1
        return True

    def _shown(self, node_id, node=None):
        node = (self.nodes.get(node_id) or {}) if node is None else node
        return shown_label(node_id, node, self.code, self._kind_label)

    def _name(self, node_id):
        node = self.nodes.get(node_id) or {}
        label = self._shown(node_id, node)
        if fold(label) in self._shared_labels:
            qualifier = self._qualifier(node)
            if qualifier:
                return "%s (%s)" % (label, qualifier)
        return label

    def _relation_name(self, rtype):
        relations, _ = self._label_maps()
        return self._label(relations, rtype)

    def _relation_word(self, rtype):
        """The relation's label, with the user's own word for it when the message
        names it so ("Rokona / kapcsolattartó"): the answer must see that this is
        the link asked about."""
        name = self._relation_name(rtype)
        stated = self._stated_terms().get(rtype)
        if stated and fold(stated) not in fold(name):
            name = "%s / %s" % (name, stated)
        return name

    def edge_fact(self, edge):
        evidence = self._evidence(edge)
        if not evidence:
            return 0
        self._count_date(edge)
        name = self._relation_word(edge["type"])
        raw = edge.get("raw_label") or ""
        if raw and raw != edge["type"] and not re.fullmatch(r"[A-Z0-9_]+", raw):
            name = "%s (%s)" % (name, raw)
        when = edge.get("start") or ""
        if edge.get("end") and edge["end"] != when:
            when = "%s - %s" % (when, edge["end"])
        a, b = self._name(edge["a"]), self._name(edge["b"])
        text = "%s -- %s -- %s%s." % (a, name, b, " (%s)" % when if when else "")
        added = int(self._add(text, evidence[0]))
        if added:
            self._call_labels.update((a, b))
            self._note_people(edge["a"], edge["b"])
            self.weak_facts += 1 if edge.get("weak") else 0
            self.edge_facts += 1
        return added

    def _note_people(self, *ids):
        for eid in ids:
            if eid not in self._people and (self.nodes.get(eid) or {}).get("type") == "person":
                self._people.append(eid)

    def _identity(self):
        """One fact per person and source document with the identity data the
        caller may see: the people the message asked about first, then those the
        facts name."""
        named = [i for ids in self._names.values() for i in ids if i in self._asked]
        labels = {k: v.get(self.code) or v["en"] for k, v in DOSSIER_TEXT["attr"].items()}
        out = []
        for eid in list(dict.fromkeys(named + self._people)):
            node = self.nodes.get(eid) or {}
            if node.get("type") != "person":
                continue
            wanted = ID_ATTRS + (PERSONAL_ATTRS if eid in named else ())
            by_doc, pages = {}, {}
            for attr in node.get("attributes") or []:
                doc = self.documents.get(attr.get("doc_id"))
                if attr.get("name") in wanted and doc is not None \
                        and self.visible(doc.get("source_path") or ""):
                    by_doc.setdefault(attr["doc_id"], {}).setdefault(
                        attr["name"], set()).add(str(attr.get("value")))
                    if isinstance(attr.get("page"), int):
                        key = (attr["doc_id"], attr["name"])
                        pages[key] = min(pages.get(key, attr["page"]), attr["page"])
            values, sources = {}, []
            # The documents stating the most first; another only for what is left.
            for doc_id, attrs in sorted(by_doc.items(), key=lambda kv: (-len(kv[1]), kv[0])):
                new = {k: v for k, v in attrs.items() if k not in values}
                if new:
                    values.update(new)
                    sources.append((doc_id, new))
            for doc_id, attrs in sources:
                if len(out) >= MAX_IDENTITY:
                    return out
                parts = ["%s: %s" % (labels.get(k, k), " / ".join(sorted(attrs[k])))
                         for k in wanted if k in attrs]
                doc = self.documents[doc_id]
                # The page of a value this fact states, not of one another document gave.
                stated = [pages[(doc_id, k)] for k in attrs if (doc_id, k) in pages]
                out.append({"text": "%s -- %s." % (self._shown(eid, node), "; ".join(parts)),
                            "source_path": doc.get("source_path"),
                            "corpus_id": doc.get("corpus_id"),
                            "page_number": min(stated) if stated else None,
                            "chunk_id": None, "score": 1.0, "origin": "graph"})
        return out

    def _remember(self, res):
        for node in res.get("nodes") or []:
            if node:
                self.nodes.setdefault(node["id"], node)

    def _count_date(self, edge):
        """Tallies a dated, visible link of an entity the message named, before
        the facts cap: the answer's "how many times" comes from here."""
        if not edge.get("start"):
            return
        named = {i for ids in self._names.values() for i in ids}
        if not named & {edge["a"], edge["b"]}:
            return
        relations, _ = self._label_maps()
        # A free-form link (RELATED_TO "testvére" beside each visit row) or a
        # co-mention is no event of its own.
        if edge["type"] in UNTALLIED or edge["type"] not in relations:
            return
        self._tally.setdefault((edge["type"], edge["a"], edge["b"]), set()).add(edge["start"])

    def _tally_note(self):
        # By name, as the facts read: namesakes are kept together like in resolve()
        # (one person's visits recorded in several documents are several records).
        relations, _ = self._label_maps()
        groups = {}
        for (rtype, a, b), dates in self._tally.items():
            a, b = self._name(a), self._name(b)
            if (relations.get(rtype) or {}).get("symmetric") and b < a:
                a, b = b, a
            groups.setdefault((rtype, a, b), set()).update(dates)
        rows = []
        for (rtype, a, b), dates in groups.items():
            # "2025-03" beside "2025-03-13" is the same occasion, less precisely dated.
            dates = sorted(d for d in dates
                           if not any(o != d and o.startswith(d) for o in dates))
            if len(dates) > 1:
                rows.append((len(dates), a, self._relation_name(rtype), b, dates))
        if not rows:
            return None
        rows.sort(key=lambda r: (-r[0], r[1], r[2], r[3]))
        lines = []
        for n, a, rel, b, dates in rows[:MAX_TALLY_LINES]:
            # The span, not the dates: listed here, they were answered from the
            # note and the cited facts were left out.
            lines.append(_t("tally_row", self.code) % (a, rel, b, n, dates[0], dates[-1]))
        return _t("tally", self.code) + "\n" + "\n".join(lines)

    def _edges(self, edges):
        ordered = sorted(edges, key=lambda e: (not e.get("start"), e.get("start") or "", e["id"]))
        return sum(self.edge_fact(e) for e in ordered)

    # -- the tools -------------------------------------------------------------
    def relations(self, args):
        facts = 0
        for eid in self.resolve(args["entity"]):
            res = self.query("neighborhood", id=eid, hops=1, limit=80)
            self._remember(res)
            if res.get("truncated"):
                self.partial = True
            facts += self._edges([e for e in res.get("edges") or [] if eid in (e["a"], e["b"])])
            if (self.nodes.get(eid) or {}).get("type") == "person":
                # Cellmates and the others of an incident are no direct link: a
                # person's relations name them too (B2, Q01's cellmate).
                facts += self._together(eid)
        return facts

    def _presence(self):
        relations, _ = self._label_maps()
        return [rid for rid, r in relations.items() if r.get("presence")]

    def connection(self, args):
        ids_a, ids_b = self.resolve(args["a"]), self.resolve(args["b"])
        facts, found = 0, False
        for a in ids_a[:3]:
            for b in ids_b[:3]:
                path = self.query("path", a=a, b=b, max_hops=6).get("path")
                if path:
                    found = True
                    self._remember(path)
                    facts += sum(self.edge_fact(e) for e in path.get("edges") or [])
        if ids_a and ids_b and not found:
            self.notes.append(_t("no_path", self.code) % (args["a"], args["b"]))
        return facts

    def common(self, args):
        facts = 0
        for a in self.resolve(args["a"])[:3]:
            for b in self.resolve(args["b"])[:3]:
                for item in self.query("common", a=a, b=b).get("common") or []:
                    if item.get("node"):
                        self.nodes.setdefault(item["node"]["id"], item["node"])
                    facts += self.edge_fact(item["edge_a"]) + self.edge_fact(item["edge_b"])
        return facts

    def timeline(self, args):
        facts = 0
        for eid in self.resolve(args["entity"]):
            items = self.query("timeline", id=eid, date_from=args.get("from"),
                               date_to=args.get("to")).get("timeline") or []
            for item in items:
                other = item.get("other") or {}
                if other:
                    self.nodes.setdefault(other["id"], other)
                # The link's own direction (a visit is the visitor's, not the visited's).
                a, b = item.get("a"), item.get("b")
                if {a, b} != {eid, other.get("id", "")}:
                    a, b = eid, other.get("id", "")
                edge = {"id": "", "a": a, "b": b, "type": item["type"],
                        "start": item.get("date"), "end": item.get("end"),
                        "evidence": item.get("evidence") or []}
                facts += self.edge_fact(edge)
        return facts

    def copresence(self, args):
        return sum(self._together(eid, args.get("from"), args.get("to"), asked=True)
                   for eid in self.resolve(args["entity"]))

    def _together(self, eid, date_from=None, date_to=None, asked=False):
        """Who was at the same place or event as `eid` at the same time. Beside
        another tool (`asked` false) only when the profile has a presence relation."""
        if not asked and not self._presence():
            return 0
        facts = 0
        word = _t("together", self.code)
        items = self.query("copresence", id=eid, date_from=date_from,
                           date_to=date_to).get("copresence") or []
        for item in items:
            evidence = self._evidence({"evidence": item.get("evidence") or []})
            if not evidence:
                continue
            self.nodes.setdefault(item["other"]["id"], item["other"])
            span = item["from"] + (" - %s" % item["to"] if item.get("to")
                                   and item["to"] != item["from"] else "")
            text = "%s, %s %s %s (%s)." % (self._name(eid), self._name(item["other"]["id"]),
                                            word, self._shown(item["place"].get("id"),
                                                              item["place"]), span)
            for ev in evidence[:2]:
                if self._add(text, ev):
                    facts += 1
                    self._call_labels.add(item["other"]["label"])
                    self._note_people(item["other"]["id"])
        return facts

    def shared_identifiers(self, args):
        facts = 0
        # Addresses are places: without them a shared address was never found (B2, Q06).
        params = {"limit": 20, "types": ["identifier", "place"]}
        if args.get("kind"):
            spec = self.kind_spec(args["kind"])
            if spec is None:
                return 0
            if spec.get("subtypes"):
                params["subtypes"] = spec["subtypes"]
            params["types"] = [t for t in self._types_of(spec) or params["types"]
                               if t in ("identifier", "place")] or params["types"]
        holders_seen = []
        for item in self.query("shared", **params).get("shared") or []:
            holders = item.get("holders") or []
            # Namesakes (one person split into records) are not "several people".
            if len({fold(h["node"]["label"]) for h in holders}) < 2:
                continue
            self.nodes.setdefault(item["identifier"]["id"], item["identifier"])
            for holder in holders:
                self.nodes.setdefault(holder["node"]["id"], holder["node"])
                facts += sum(self.edge_fact(e) for e in holder.get("edges") or [])
                if holder["node"]["id"] not in holders_seen:
                    holders_seen.append(holder["node"]["id"])
        # Who the holders are: their contact and kin links (the inmates a contact
        # sharing the address belongs to), each a fact of its own.
        for hid in holders_seen[:MAX_HOLDERS]:
            facts += self._person_links(hid)
        return facts

    def _person_links(self, eid):
        """The investigation's person-to-person links of one person (contact,
        relative); none without an investigation config or for a non-person."""
        wanted = set((self.investigate_cfg or {}).get("relations") or ())
        if not wanted or (self.nodes.get(eid) or {}).get("type") != "person":
            return 0
        res = self.query("neighborhood", id=eid, hops=1, limit=80)
        self._remember(res)
        return self._edges([e for e in res.get("edges") or []
                            if e["type"] in wanted and eid in (e["a"], e["b"])])

    def most_connected(self, args):
        kind = (args.get("kind") or "person").casefold()
        kind = kind if kind in ENTITY_TYPES else "person"
        ranking = self.query("ranking", types=[kind], limit=10).get("ranking") or []
        if ranking:
            lines = ["%d. %s -- %d" % (i, self._shown(r["node"]["id"], r["node"]), r["degree"])
                     for i, r in enumerate(ranking, 1)]
            self.notes.append(_t("ranking", self.code) + "\n" + "\n".join(lines))
            self._call_labels.update(r["node"]["label"] for r in ranking)
        return len(ranking)

    def find_pattern(self, args):
        start = self.side(**args.get("start") or {})
        steps = []
        previous = self._types_of(start)
        for step in args["steps"]:
            target = self.side(step.get("kind"), step.get("name"))
            if target is None:
                return 0
            relations = self.relation_ids(step.get("relation"),
                                          (previous, self._types_of(target)))
            if relations is None:
                return 0
            steps.append({"relations": relations or None, "target": target or None})
            previous = self._types_of(target)
        if start is None:
            return 0
        if self._asked and not (start or {}).get("ids") \
                and not any((s["target"] or {}).get("ids") for s in steps):
            # The message names someone: a chain over the whole graph that
            # touches no one named is noise that crowds out the facts asked for.
            self._quiet = True
            return 0
        res = self.query("match", start=start or None, steps=steps, limit=40,
                         date_from=args.get("from"), date_to=args.get("to"))
        facts = 0
        for path in res.get("paths") or []:
            self._remember(path)
            self._mark_joined(path.get("nodes") or [])
            facts += sum(self.edge_fact(e) for e in path.get("edges") or [])
        return facts

    def _spec_label(self, spec):
        """The user-language label of a single-subtype side filter, else None."""
        subtypes = (spec or {}).get("subtypes") or []
        if len(subtypes) != 1:
            return None
        return self._label(self._label_maps()[1], subtypes[0])

    def _coded(self):
        """{folded code: [name]} of the codes a structured source names an entity by
        ("01" -> the institution), with the subtypes each source's rows hold beside
        it: {code: ([name], {subtype})}."""
        self._label_maps()
        out = {}
        for source in (self._profile or {}).get("structured_sources") or []:
            lists = source.get("codelists") or {}
            beside = {e.get("subtype") for e in source.get("entities") or [] if e.get("subtype")}
            for ent in source.get("entities") or []:
                for code, name in (lists.get(ent.get("codelist")) or {}).items():
                    names, subtypes = out.setdefault(fold(code), ([], set()))
                    if name not in names:
                        names.append(name)
                    subtypes |= beside
        return out

    def _record_place(self, word):
        """The ids of the place a count's `in` names, by name or by a source's code
        ("01", "01-es intézet"); None when it names nothing the caller sees."""
        coded = self._coded()
        key = fold(word)
        lead = re.match(r"[0-9a-z]+", key)
        names = (coded.get(key) or (coded.get(lead.group(0)) if lead else None)
                 or ([word], set()))[0]
        ids = []
        for name in names:
            ids += [i for i in self.resolve(name) if i not in ids]
        return ids or None

    def _stated_place(self, counted):
        """A place the message names by a source's code next to its kind's word
        ("a 01-es intézetben") or by its full name, when a source's rows hold it
        beside the counted kind; None otherwise. The planner may leave `in` out."""
        if not counted:
            return None
        words = re.findall(r"\w+", fold(self.message))
        text = " ".join(words)
        _, subtypes = self._label_maps()
        for source in (self._profile or {}).get("structured_sources") or []:
            beside = {e.get("subtype") for e in source.get("entities") or []}
            if not counted & beside:
                continue
            lists = source.get("codelists") or {}
            for ent in source.get("entities") or []:
                kind = subtypes.get(ent.get("subtype")) or {}
                stems = {w for v in (kind.get("label") or {}).values() if isinstance(v, str)
                         for w in fold(v).split()[:1] if len(w) >= MIN_PREFIX}
                for code, name in (lists.get(ent.get("codelist")) or {}).items():
                    if " ".join(re.findall(r"\w+", fold(name))) in text:
                        return name
                    for i, w in enumerate(words):
                        if w == fold(code) and any(
                                x.startswith(s) for x in words[max(0, i - 2):i + 3]
                                for s in stems):
                            return code
        return None

    def count(self, args):
        relations = self.relation_ids(args.get("relation"))
        name = args.get("name")
        place = args.get("in")
        if name and not place and fold(name) in self._coded():
            # A bare code is no one's name: the planner meant the place counted in.
            place, name = name, None
        focus = self.side(args.get("kind"), name)
        other = self.kind_spec(args.get("other_kind"))
        if relations is None or focus is None or other is None:
            return 0
        if not place:
            place = self._stated_place(set((focus or {}).get("subtypes") or [])
                                       | set((other or {}).get("subtypes") or []))
        within = None
        if place:
            within = self._record_place(place)
            if within is None:
                return 0  # an unknown place must not widen the count to everywhere
        group = GROUP_BY[args.get("group_by") or "entity"]
        extra = {"within": within} if within else {}
        rows = self.query("aggregate", relations=relations or None, focus=focus or None,
                          other=other or None, group_by=group, limit=COUNT_ROWS,
                          date_from=args.get("from"), date_to=args.get("to"),
                          **extra).get("rows") or []
        if not rows:
            return 0
        relations_map, _ = self._label_maps()
        what = ", ".join(self._relation_name(r) for r in relations) if relations \
            else _t("all_links", self.code)
        lines = []
        # Name the kind the "different" figure counts, when the call fixed it.
        counted = self._spec_label(other if group == "focus" else
                                   focus if group == "other" else None)
        # Per period, relation or kind: how many different entities of the counted
        # kind (the ODIN entries of a month), not only how many links.
        per_entity = self._spec_label(focus) if group not in ("focus", "other") else None
        for i, row in enumerate(rows, 1):
            label = row["label"]
            if isinstance(row.get("node"), dict):
                label = self._shown(row["node"].get("id"), row["node"])
            if group == "relation":
                label = self._label(relations_map, row["key"])
            elif group == "other_kind":
                label = self._kind_label(row["key"])
            if counted:
                lines.append(_t("count_row_kind", self.code) % (
                    i, label, counted, row["distinct"], row["count"]))
            elif per_entity and row.get("entities") is not None:
                occasions = row.get("occurrences")
                if occasions is not None and occasions != row["entities"]:
                    lines.append(_t("count_row_occasions", self.code) % (
                        i, label, per_entity, row["entities"], occasions, row["count"]))
                else:
                    lines.append(_t("count_row_kind", self.code) % (
                        i, label, per_entity, row["entities"], row["count"]))
            else:
                lines.append(_t("count_row", self.code) % (
                    i, label, row["count"], row["distinct"]))
            self._call_labels.add(label)
        if len(rows) >= COUNT_ROWS:
            self.partial = True
            lines.append(_t("count_cut", self.code) % COUNT_ROWS)
        head = _t("count", self.code) % (
            what, _t("group", self.code)[args.get("group_by") or "entity"])
        if within:
            head += _t("count_within", self.code) % ", ".join(self._name(i) for i in within)
        self.notes.append(head + "\n" + "\n".join(lines))
        if group in ("focus", "other"):
            # Per-entity figures are where joining by name changes the numbers.
            self._mark_joined([row.get("node") for row in rows])
            self._joined_counts = self._joined_counts or any(
                len(n.get("joined") or []) > 1 for row in rows for n in row.get("nodes") or [])
        for row in rows[:8]:
            self._remember(row)
            for edge in row.get("samples") or []:
                if self.edge_fact(edge):
                    break
        return len(rows)

    def sequence(self, args):
        first, then = self.relation_ids(args["first"]), self.relation_ids(args["then"])
        focus = self.side(args.get("kind"), args.get("name"))
        if not first or not then or focus is None:
            return 0
        pairs = self.query("sequence", first={"relations": first}, then={"relations": then},
                           within_days=args.get("within_days", 30), focus=focus or None,
                           date_from=args.get("from"), date_to=args.get("to"),
                           limit=30).get("pairs") or []
        if not pairs:
            return 0
        lines = []
        for pair in pairs:
            e1, e2 = pair["first"], pair["then"]
            # The listing names both links, so both must be visible to the caller.
            if not self._evidence(e1) or not self._evidence(e2):
                continue
            self.nodes.setdefault(pair["focus"]["id"], pair["focus"])
            self._remember(pair)
            self._mark_joined([pair["focus"], *(pair.get("nodes") or [])])
            lines.append("- %s: %s %s (%s) -> %s %s (%s), %s" % (
                self._shown(pair["focus"]["id"], pair["focus"]),
                self._relation_name(e1["type"]), self._name(e1["b"] if e1["a"] ==
                                                           pair["focus"]["id"] else e1["a"]),
                e1["start"], self._relation_name(e2["type"]),
                self._name(e2["b"] if e2["a"] == pair["focus"]["id"] else e2["a"]),
                e2["start"], _t("days", self.code) % pair["days"]))
            self.edge_fact(e1)
            self.edge_fact(e2)
            self._call_labels.add(pair["focus"]["label"])
        if not lines:
            return 0
        self.notes.append(_t("sequence", self.code) % (
            self._relation_name(first[0]), self._relation_name(then[0]),
            args.get("within_days", 30)) + "\n" + "\n".join(lines))
        return len(lines)

    # -- the investigation -----------------------------------------------------
    def _link_evidence(self, link):
        """The visible evidence of one investigation link; through a shared
        entity both halves must be visible. [] when it rests on a hidden one."""
        first = self._evidence(link["edge"])
        if not first or link.get("edge2") is None:
            return first
        return self._evidence(link["edge2"])

    def _node_source(self, node):
        """A visible document stating a starting point (its attributes first)."""
        candidates = [(a.get("doc_id"), a.get("page")) for a in node.get("attributes") or []]
        candidates += [(d, None) for d in node.get("documents") or []]
        for doc_id, page in candidates:
            doc = self.documents.get(doc_id)
            if doc is not None and self.visible(doc.get("source_path") or ""):
                return {"doc_id": doc_id, "page": page if isinstance(page, int) else None}
        return None

    def _link_label(self, link):
        through = link.get("through")
        if link.get("shared_contact"):
            # Two records sharing a number are linked through it, not as one person.
            return "%s: %s" % (_t("investigate_contact_link", self.code),
                               self._shown((through or {}).get("id"), through or {}))
        name = self._relation_word(link["edge"]["type"])
        if through:
            name = "%s: %s" % (name, self._shown(through.get("id"), through))
        return name

    def personal_data(self, node_id, names=PERSONAL_ATTRS):
        """(subtype, {attribute: [values]}) of one investigation row's person,
        from the documents the caller may see; (None, {}) for anything else."""
        node = self._row_nodes.get(node_id) or {}
        if node.get("type") != "person":
            return None, {}
        values = {}
        for attr in node.get("attributes") or []:
            doc = self.documents.get(attr.get("doc_id"))
            if attr.get("name") in names and doc is not None \
                    and self.visible(doc.get("source_path") or ""):
                found = values.setdefault(attr["name"], [])
                if str(attr.get("value")) not in found:
                    found.append(str(attr.get("value")))
        return node.get("subtype") or "", values

    def _row_values(self, node, held):
        """The identifying data of one row: ID attributes and the identifiers and
        places the person holds, from visible documents only."""
        values = {"registry_number": [], "id_number": [], "phone": [], "address": [],
                  "email": [], "other": {}}
        for attr in node.get("attributes") or []:
            doc = self.documents.get(attr.get("doc_id"))
            if attr.get("name") in ID_ATTRS and doc is not None \
                    and self.visible(doc.get("source_path") or ""):
                values[attr["name"]].append(str(attr.get("value")))
        for item in held:
            other = item.get("node") or {}
            if not other or not self._evidence(item.get("edge") or {}):
                continue
            label = self._shown(other.get("id"), other)
            subtype = other.get("subtype") or ""
            if other.get("type") == "place":
                values["address"].append(label)
            elif subtype in ("phone", "email"):
                values[subtype].append(label)
            else:
                values["other"].setdefault(self._kind_label(subtype or other.get("type")),
                                           []).append(label)
        for key, vals in values.items():
            if key == "other":
                values[key] = {k: list(dict.fromkeys(v)) for k, v in vals.items()}
            else:
                values[key] = list(dict.fromkeys(vals))
        return values

    def _row_text(self, row):
        cols = _t("columns", self.code)
        attr_labels = {k: v.get(self.code) or v["en"] for k, v in DOSSIER_TEXT["attr"].items()}
        parts = ["%s: %s" % (cols["role"], row["role"])]
        parts += ["%s: %s" % (attr_labels[k], " / ".join(row[k])) for k in ID_ATTRS if row[k]]
        parts += ["%s: %s" % (cols[k], ", ".join(row[k])) for k in ("phone", "address", "email")
                  if row[k]]
        parts += ["%s: %s" % (k, ", ".join(v)) for k, v in sorted(row["other"].items())]
        also = _t("investigate_also", self.code) % ", ".join(row["also"]) if row["also"] else ""
        if row.get("more"):
            also += _t("investigate_more", self.code) % row["more"]
        path = row["path"] if row["level"] else _t("investigate_start", self.code)
        return _t("investigate_row", self.code) % (row["level"], row["name"], "; ".join(parts),
                                                   path, also)

    def _asks_holders_contacts(self, ids):
        """The start is an identifier or place (no person) and the message names
        one of the investigation's contact relations ("kapcsolattartói")."""
        cfg = self.investigate_cfg or {}
        if any((self.nodes.get(i) or {}).get("type") in ("person", None) for i in ids):
            return False
        return any(rid in cfg.get("relations", ()) for rid in self._stated_terms())

    def records(self, args):
        """52/10: the answer computed over every visible row of a register
        (record_table.py); its result and the records it rests on go to the
        answer outside the facts cap (a cut result would read as complete)."""
        if not self.record_sources:
            self.notes.append("No imported register is visible here: the table tool has "
                              "nothing to compute on.")
            return 0
        sources, truncated = [], False
        for chosen in record_table.pick(self.record_sources, args.get("source")):
            res = self._record_rows(chosen)
            sources += res.get("sources") or []
            truncated = truncated or bool(res.get("truncated"))
        question = self.message or args.get("question") or ""
        # The planner's standalone wording resolves a follow-up; on a first question it
        # only adds its own reading ("több gyártósoron (különböző gépeken)").
        out = record_table.compute(question, (args.get("question") or "") if self.followup
                                   else "", sources, self.visible, self.table_model, truncated,
                                   cache=self.table_cache, timeout=self.table_timeout)
        self.record_tables.append(out["info"])
        self.notes.extend(out["notes"])
        self.table.extend(out["contexts"])
        self._call_labels = set(out["labels"])
        return len(out["contexts"])

    def _record_rows(self, chosen):
        """The rows of one register (/query/records), from the table cache while the
        graph's revision of them is the one this question's summary was read at."""
        params = {"source": chosen["id"], "limit": self.table_rows}
        if self.table_cache is None:
            return self.query("records", **params)
        request = dict(self.scope, **params)
        if self.doc_refs:
            request["doc_refs"] = list(self.doc_refs)
        res = self.table_cache.rows(request, chosen.get("revision"),
                                    lambda: self.query("records", **params))
        self.documents.update(res.get("documents") or {})
        return res

    def investigate(self, args):
        """The level-by-level investigation table of one starting point: one row
        per person, each its own fact, and a note on what the table covers. The
        rows the adapter's own policy hides (the graph's ACL copy may lag) are
        dropped with everyone reached only through them."""
        cfg = self.investigate_cfg
        if not cfg:
            self._quiet = True
            return 0
        ids = self.resolve(args["start"])
        if not ids:
            return 0
        levels = args.get("levels", DEFAULT_INVESTIGATE_LEVELS)
        if levels < 2 and self._asks_holders_contacts(ids):
            # From a number or address, level 1 is its holders; a message about
            # their contacts (BV 2.2) needs the next level too.
            levels = args["levels"] = 2
        mode = cfg.get("shared_contact", "off")
        shared = mode == "always" or (mode == "ask" and bool(args.get("shared_contact")))
        extra = {"shared_contact": True} if shared else {}
        res = self.query("investigate", seeds=ids[:20], relations=cfg["relations"],
                         via_relations=cfg["via"], levels=levels, branch=cfg["branch"],
                         limit=cfg["max_rows"], **extra)
        answer_rows = cfg.get("answer_rows", cfg["max_rows"])
        kept, rows = {}, []
        sub_nodes, sub_edges = {}, {}
        for raw in res.get("rows") or []:
            node = raw.get("node") or {}
            if not node.get("id"):
                continue
            if raw.get("level", 0) == 0:
                links, source = [], self._node_source(node)
            else:
                links = [link for link in raw.get("via") or []
                         if link.get("from") in kept and self._link_evidence(link)]
                source = self._link_evidence(links[0])[0] if links else None
            if source is None:
                continue
            if node.get("joined") or node["id"] not in self.nodes:
                # The joined node (same_name) holds every record's documents;
                # the one the name lookup stored first holds only its own.
                self.nodes[node["id"]] = node
            self._mark_joined([node])
            label = self._name(node["id"])
            path, also = label, []
            if links:
                parent = kept[links[0]["from"]]
                path = "%s \u2014[%s]\u2014 %s" % (parent["path"], self._link_label(links[0]),
                                                  label)
                also = list(dict.fromkeys(kept[link["from"]]["name"] for link in links[1:]
                                          if link["from"] != links[0]["from"]))[:MAX_ALSO]
            doc = self.documents[source["doc_id"]]
            row = dict({"level": raw.get("level", 0), "id": node["id"], "name": label,
                        "type": node.get("type"),
                        "role": self._kind_label(node.get("subtype") or node.get("type"))},
                       **self._row_values(node, raw.get("held") or []))
            row.update(path=path, also=also, source=doc.get("source_path"),
                       page=source.get("page"), more=int(raw.get("more") or 0))
            if len(node.get("joined") or []) > 1:
                row["joined"] = len(node["joined"])
            kept[node["id"]] = row
            rows.append(row)
            self._row_nodes[node["id"]] = node
            self._sub_add(sub_nodes, sub_edges, node, None)
            for link in links:
                self._sub_add(sub_nodes, sub_edges, None, link["edge"])
                if link.get("edge2") is not None:
                    self._sub_add(sub_nodes, sub_edges, link.get("through"), link["edge2"])
            for item in raw.get("held") or []:
                if item.get("node") and self._evidence(item.get("edge") or {}):
                    self._sub_add(sub_nodes, sub_edges, item["node"], item["edge"])
            if len(rows) <= answer_rows:
                self.table.append({"text": self._row_text(row) + self.doc_ref_note(doc),
                                   "source_path": doc.get("source_path"),
                                   "corpus_id": doc.get("corpus_id"),
                                   "page_number": row["page"], "chunk_id": None, "score": 1.0,
                                   "origin": "graph"})
            self._call_labels.add(label)
        if not rows:
            return 0
        follows = [self._relation_word(r) for r in cfg["relations"]]
        follows += [_t("investigate_shared", self.code) % self._relation_word(r)
                    for r in cfg["via"]]
        if shared:
            follows.append(_t("investigate_contact_step", self.code))
        truncated = bool(res.get("truncated"))
        cut = _t("investigate_cut", self.code) % (cfg["branch"], cfg["max_rows"])
        tail = cut if truncated else _t("investigate_complete", self.code)
        if len(rows) > answer_rows:
            # The rows past the answer's share would read as absent.
            shown = _t("investigate_answer_rows", self.code) % (answer_rows, len(rows))
            tail = "%s %s" % (tail, shown)
            self._table_notes.append(shown)
            self.partial = True
        if truncated:
            self._table_notes.append(cut)
            self.partial = True
        self.notes.append(_t("investigate", self.code) % (
            ", ".join(r["name"] for r in rows if r["level"] == 0),
            sum(1 for r in rows if r["type"] == "person"), max(r["level"] for r in rows),
            ", ".join(follows), tail))
        self.investigations.append({"start": args["start"], "levels": levels,
                                    "truncated": truncated, "rows": rows})
        if shared:
            self.investigations[-1]["shared_contact"] = True
        self.investigation_graphs.append(self._sub_graph(sub_nodes, sub_edges, rows, truncated))
        # A person's cellmates and the others of their incidents are not on the
        # contact chain the table follows: the starting people's are facts (B2).
        for row in [r for r in rows if r["level"] == 0 and r["type"] == "person"][:MAX_ALSO]:
            self._together(row["id"])
        return len(rows)

    def _doc_shown(self, doc_id):
        doc = self.documents.get(doc_id)
        return doc is not None and self.visible(doc.get("source_path") or "")

    def _sub_add(self, nodes, edges, node, edge):
        """One node and/or edge of an investigation's subgraph. Only links the
        caller can verify are passed here; their hidden evidence is dropped."""
        if node and node.get("id") and node["id"] not in nodes:
            docs = [d for d in node.get("documents") or [] if self._doc_shown(d)]
            shown = dict(node, documents=docs, attributes=[
                a for a in node.get("attributes") or [] if self._doc_shown(a.get("doc_id"))])
            if len(docs) < len(node.get("documents") or []):
                # The count of mentions would include the hidden documents.
                shown["mentions"] = len(docs)
            nodes[node["id"]] = shown
        if edge and edge.get("id") and edge["id"] not in edges:
            evidence = self._evidence(edge)
            if evidence:
                edges[edge["id"]] = dict(edge, evidence=evidence)

    def _sub_graph(self, nodes, edges, rows, truncated):
        """The subgraph of one investigation in the /query/neighborhood shape
        (nodes, edges, documents, truncated), with each row's level and path."""
        kept = [e for e in edges.values() if e.get("a") in nodes and e.get("b") in nodes]
        doc_ids = {ev["doc_id"] for e in kept for ev in e["evidence"]}
        for node in nodes.values():
            doc_ids.update(node.get("documents") or [])
            doc_ids.update(a.get("doc_id") for a in node.get("attributes") or [])
        return {"nodes": list(nodes.values()), "edges": kept,
                "documents": {d: self.documents[d] for d in sorted(doc_ids, key=str)
                              if self._doc_shown(d)},
                "truncated": truncated,
                "rows": [{"id": r["id"], "level": r["level"], "name": r["name"],
                          "role": r["role"], "path": r["path"], "also": r["also"]}
                         for r in rows]}

    def fresh(self, calls):
        """The calls not run yet in this run."""
        done = {(c["tool"], json.dumps(c["args"], sort_keys=True)) for c in self.calls}
        out = []
        for call in calls:
            key = (call["tool"], json.dumps(call["args"], sort_keys=True))
            if key not in done:
                done.add(key)
                out.append(call)
        return out

    def _relation_id(self, word):
        """The relation id a planner's word names (id, label or synonym), quietly;
        None when unknown or generic."""
        relations, _ = self._label_maps()
        wanted = fold(word or "")
        for rid, r in relations.items():
            words = {fold(rid), *(fold(v) for v in (r.get("label") or {}).values()
                                  if isinstance(v, str)),
                     *(fold(s) for s in r.get("synonyms") or [] if isinstance(s, str))}
            if wanted in words:
                return None if rid in GENERIC_RELATIONS else rid
        return None

    def _chain_levels(self, args):
        """How many investigation levels a find_pattern chain is, or None when it
        is not one: it must start from a named person (not a kind, not an
        identifier held through a holding link), follow only the investigation's
        links -- a contact link is a level, a shared entity (person -> incident ->
        person) is one -- and filter by no name or period."""
        cfg = self.investigate_cfg
        start = args.get("start") or {}
        name = start.get("name")
        if not cfg or not name or self.kind_of_word(name) or args.get("from") \
                or args.get("to"):
            return None
        levels, pending_via = 0, False
        for step in args.get("steps") or []:
            if step.get("name"):
                return None
            rid = self._relation_id(step.get("relation"))
            if pending_via:
                if rid not in cfg["via"]:
                    return None
                levels, pending_via = levels + 1, False
            elif rid in cfg["relations"]:
                levels += 1
            elif rid in cfg["via"]:
                pending_via = True
            else:
                return None
        if pending_via or not levels:
            return None
        return min(levels, MAX_INVESTIGATE_LEVELS)

    def prefer_investigation(self, calls):
        """A person's contact or shared-incident chain planned as find_pattern
        calls (one per level, BV P-1.2.2) becomes one investigate call from the
        same start with the deepest level asked: the same people, every level
        kept, and the table the export, the subgraph and the summaries build on.
        Any other call stays as planned."""
        if not self.investigate_cfg:
            return calls
        out, by_start = [], {}
        for call in calls:
            if call["tool"] == "investigate":
                key = fold(call["args"]["start"])
                if key in by_start:
                    by_start[key]["args"]["levels"] = max(by_start[key]["args"]["levels"],
                                                          call["args"]["levels"])
                    if call["args"].get("shared_contact"):
                        by_start[key]["args"]["shared_contact"] = True
                    continue
                call = dict(call, args=dict(call["args"]))
                by_start[key] = call
            elif call["tool"] == "find_pattern":
                levels = self._chain_levels(call["args"])
                if levels is not None:
                    name = call["args"]["start"]["name"]
                    key = fold(name)
                    if key in by_start:
                        by_start[key]["args"]["levels"] = max(by_start[key]["args"]["levels"],
                                                              levels)
                        by_start[key].setdefault("rewritten", "find_pattern")
                        continue
                    call = {"tool": "investigate", "args": {"start": name, "levels": levels},
                            "rewritten": "find_pattern"}
                    by_start[key] = call
            out.append(call)
        return out

    def run(self, calls, round_no=1):
        """Runs one round of calls; raises Clarify on an ambiguous name."""
        self._round = round_no
        # read_all is the document side of a plan; the caller runs it.
        calls = self.fresh(self.prefer_investigation(
            [c for c in calls if c["tool"] in GRAPH_TOOLS]))
        # One broad call (a crowded cell) must not crowd out the others' facts.
        self._call_budget = max(6, self.max_facts // max(1, len(calls)))
        for call in calls:
            noted = len(self.notes)
            self._call_facts = 0
            self._call_labels = set()
            self._kind_as_name = False
            self._quiet = False
            facts = getattr(self, call["tool"])(call["args"])
            self.calls.append({"tool": call["tool"], "args": call["args"], "facts": facts,
                               "round": round_no, "entities": sorted(self._call_labels)[:20]})
            if call.get("rewritten"):
                self.calls[-1]["rewritten"] = call["rewritten"]
            if self._quiet:
                self.calls[-1]["skipped"] = True
            cross = call["tool"] in ("find_pattern", "sequence")
            if self._quiet:
                continue
            complete_record_table = any(record_table.complete(info)
                                        for info in self.record_tables)
            if not facts and len(self.notes) == noted and not self._kind_as_name:
                text = _t("nothing", self.code) % call["tool"]
                reason = self._empty_reason() if cross and not self._unmerged_noted else None
                if reason:
                    # Said in the same breath, so the answer cannot drop the reason.
                    text += " " + reason
                    self._unmerged_noted = True
                    self._reason = reason
                self.notes.append(text)
            elif not complete_record_table and not self.name_join and ((cross and not facts) or (
                    call["tool"] == "count"
                    and call["args"].get("group_by", "entity") in ("entity", "other"))):
                self._note_unmerged()
        return self.output()

    def _empty_reason(self):
        """Why a cross-document query may have found nothing, or None."""
        if self.name_join:
            # Joined records cannot be the reason; conflicting namesakes can.
            return _t("ambiguous_names", self.code) % self._ambiguous \
                if self._ambiguous else None
        pending = self._pending()
        return _t("unmerged", self.code) % pending if pending else None

    def _joined_note(self):
        """Which people were joined by name alone in the results, or None."""
        if not self.joined:
            return _t("counted_joined", self.code) if self._joined_counts else None
        names = sorted(self.joined)
        listed = ", ".join("%s (%d)" % (n, self.joined[n]) for n in names[:MAX_JOINED_LISTED])
        if len(names) > MAX_JOINED_LISTED:
            listed += _t("and_more", self.code) % (len(names) - MAX_JOINED_LISTED)
        return _t("joined", self.code) % listed

    @property
    def caveat(self):
        """Shown under the answer as is: the model may drop these."""
        parts = [p for p in self._namesake_notes + [self._joined_note(), self._reason]
                 + self._table_notes if p]
        return "\n\n".join(parts) or None

    def _pending(self):
        """Same-named record pairs awaiting a merge decision in the visible
        documents (0 when unknown); asked once per run."""
        if self._unmerged is None:
            try:
                self._unmerged = int(self.client.post(
                    "/review/list", dict(self.scope, limit=1)).get("total") or 0)
            except Exception:  # noqa: BLE001 -- the note is advisory
                self._unmerged = 0
        return self._unmerged

    def _note_unmerged(self):
        """Unmerged namesakes split cross-document chains and per-entity counts;
        say so once."""
        if not self._unmerged_noted and self._pending():
            self._unmerged_noted = True
            self.notes.append(_t("unmerged", self.code) % self._pending())

    def _qualified_note(self):
        """Places that share a name ("102. sz\u00e1m\u00fa z\u00e1rka" of two prisons, or of
        a list naming no prison) carry their container or document in brackets; a
        model tends to drop the brackets and add the figures up."""
        labels = {label for c in self.calls for label in c["entities"]}
        labels |= {n["label"] for n in self.nodes.values() if n.get("label")}
        bases = {}
        for label in labels:
            m = _QUALIFIED.match(label)
            if m and fold(m.group(1)) not in self._shared_labels:
                bases.setdefault(m.group(1), set()).add(label)
        same = sorted(b for b, variants in bases.items() if len(variants) > 1 or b in labels)
        return _t("qualified", self.code) % ", ".join(same[:5]) if same else None

    def output(self):
        joined = self._joined_note()
        qualified = self._qualified_note()
        tally = self._tally_note()
        partial = _t("partial", self.code) if self.partial else None
        notes = [{"text": n, "source_path": None, "title": "graph search", "corpus_id": None,
                  "page_number": None, "chunk_id": None, "score": 1.0, "origin": "graph-note"}
                 for n in self.notes + [x for x in (tally, joined, qualified, partial) if x]]
        return notes + self.table + self.contexts + self._identity()

    def summary(self):
        """What the calls so far found, for the next planning round. Rankings and
        sequences keep their top lines: the next round looks into those entities."""
        lines = ["- %s %s: %d results; entities: %s" % (
            c["tool"], json.dumps(c["args"], ensure_ascii=False), c["facts"],
            ", ".join(c["entities"]) or "none") for c in self.calls]
        lines += ["- note: %s" % "\n  ".join(n.split("\n")[:SUMMARY_LINES + 1])
                  for n in self.notes]
        return "\n".join(lines)

    def info(self):
        out = {"calls": [dict({k: c[k] for k in ("tool", "args", "facts", "round")},
                              **({"skipped": True} if c.get("skipped") else {}),
                              **({"rewritten": c["rewritten"]} if c.get("rewritten") else {}))
                         for c in self.calls],
               "facts": len(self.contexts) + len(self.table),
               "entities": sorted({n["label"] for n in self.nodes.values()
                                   if any(n["id"] in ids for ids in self._names.values())})}
        if self.caveat:
            out["caveat"] = self.caveat
        if self.partial:
            out["partial"] = True
        if self.stop:
            out["stop"] = self.stop
        if self.investigations:
            # The table as data: the base of the spreadsheet export and subgraph view.
            out["investigations"] = self.investigations
        if self.record_tables:
            out["record_tables"] = self.record_tables
        return out
