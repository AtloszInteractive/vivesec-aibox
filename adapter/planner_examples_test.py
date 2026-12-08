"""The analyst planner's examples from the domain profile (E34 F4).

The BV profile (graph_service/profiles/bv.json, ui.planner_examples) must give
the planner the very prompt it had before the examples left orchestrator.py:
OLD_* below are those constants verbatim (main before E34), assembled the old
way and compared byte for byte with the new assembly from the profile; since then
the count line names its `in` (test 7, B1). Without a
profile, or without examples, the planner gets neutral ones.

  Push-Location adapter; python -m unittest planner_examples_test; Pop-Location
"""
import json
import os
import unittest
from unittest.mock import patch

import llm
import orchestrator

PROFILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                        "graph_service", "profiles")
DEEP = orchestrator.DEEP_TOOL
BV_WORDS = ("inmate", "cell", "visit", "fogvatart", "zárka")

# -- the planner's text before E34, verbatim -----------------------------------------
OLD_PLANNER = (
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
    "to?}: chains of up to 3 links, e.g. who visited the inmates placed in a given cell "
    "= start {kind: the visitors' kind}, steps [{relation: the visit relation, kind: "
    "the inmates' kind}, {relation: the placement relation, name: the cell}]{person_chain}\n"
    "- count {relation?, kind?, name?, other_kind?, in?, group_by, from?, to?}: counts links "
    "and ranks the groups. kind/name pick the side being counted, other_kind the linked "
    "side; in: a place the counted records must name (an institution, site or route, by its name "
    "or code as the user wrote it), for counts of one place. group_by entity ranks the "
    "kind/name side (the most visited inmate = relation: "
    "the visit relation, kind: the inmates' kind; the cell with the most inmates = "
        "relation: the placement relation, kind: the cells' kind, other_kind: the inmates' "
        "kind); other ranks what is "
    "linked to them (who visited a given person most often = name: that person); "
    "month or year counts over time (visits per month); relation ranks the relation "
    "types (which kinds of links are most common); other_kind ranks the linked kinds\n"
    "- sequence {first, then, within_days, kind?, name?, from?, to?}: where a `then` "
    "relation of an entity follows its `first` relation within the given number of days "
    "(first and then are relation ids; kind is the entity both relations belong to), "
    "e.g. an incident within 30 days after a visit = first: the visit relation, then: "
    "the involvement relation, within_days: 30, kind: the visited side's kind\n"
    "{investigate}"
    "{deep}"
    "Relations: pick the one whose label or [also] words fit the user's word (a contact, "
    "a visit, a call); a generic relation is never the answer to a named kind of link. "
    "common needs two named entities: for the people of a kind linked to one named "
    "entity through something, use find_pattern. "
    "Identifiers and addresses (a phone number, account number, e-mail address, registry "
    "or ID number, street address) are names like any other: relations {entity: it} "
    "shows who holds it, and find_pattern may start from it (who uses a number and whose "
    "contacts they are = start {name: the number}, steps [{relation: the use relation}, "
    "{relation: the contact relation, kind: the inmates' kind}]). {chain_rule}find_pattern "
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
    "Rules: at most 4 calls per reply. A role, category or type word (inmates, a "
    "visitor, cells, incidents) is a kind id, never a name: name, entity, a and b are "
    "only for specific named people, places or things. Set more: true only when you "
    "must see the results before choosing further calls (first find who or what "
    "matches, then look into them, e.g. the top of a count, then relations or "
    "find_pattern with that name); a request whose second part is about the answer "
    "to its first part (who did X most, and who visited them) always needs more: "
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
OLD_PERSON_CHAIN_EXAMPLE = (
    "; the other inmates who share a named person's contacts = start {name: the person}, "
    "steps [{relation: the contact relation, kind: person}, {relation: the contact "
    "relation, kind: the inmates' kind}]")
OLD_INVESTIGATE_CHAIN_RULE = (
    "A chain that starts from a named person or registry number along contacts or shared "
    "incidents (their contacts, the other inmates those contacts belong to, the people "
    "sharing an incident with them, and so on) is ONE investigate call with the levels "
    "it needs, never find_pattern, relations or common. Other chains: ")
OLD_INVESTIGATE_TOOL = (
    "- investigate {start, levels?}: the investigation of one starting point -- a person "
    "(name or registry number) or an identifier (phone number, address, e-mail, account "
    "number) -- level by level through %s, as a table of every person reached: level, "
    "role, registry number, phone, address, e-mail and the path that links them. Use it, "
    "instead of relations or find_pattern chains, whenever the message asks about the "
    "contacts of a person or identifier, the further people (inmates) reached through "
    "them, or several levels of such a chain. levels: how many links deep the message "
    "goes from the start (a person's contacts, or the holders of a number = 1; the other "
    "inmates those contacts belong to, or the people sharing an event with the person = 2; "
    "their contacts = 3; the further inmates of those = 4); default 2. One call per "
    "starting point covers every level of its chain: no other call is needed for it, and "
    "more stays false.\n"
)


def old_system(vocab, investigate="", deep=False, lang="Hungarian"):
    """The planner's system prompt as orchestrator.plan() built it before E34."""
    return OLD_PLANNER.replace("{vocabulary}", vocab).replace(
        "{investigate}", investigate or "").replace(
        "{person_chain}", "" if investigate else OLD_PERSON_CHAIN_EXAMPLE).replace(
        "{chain_rule}", OLD_INVESTIGATE_CHAIN_RULE if investigate else "").replace(
        "{deep}", DEEP if deep else "") + (
        " Write any question to the user in %s." % lang if lang else "") + \
        llm.organisation_block()


def load(name):
    with open(os.path.join(PROFILES, name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def new_system(**kwargs):
    seen = []

    def chat(system, user, **kw):
        seen.append(system)
        return '{"action": "chat"}', None, None
    with patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", chat):
        orchestrator.plan("Ki?", [], "Hungarian", **kwargs)
    return seen[0]


@unittest.skipUnless(os.path.isdir(PROFILES), "needs graph_service/ next to adapter/")
class BvBytesTest(unittest.TestCase):
    def test_the_bv_planner_prompt_is_unchanged_byte_for_byte(self):
        bv = load("bv")
        examples = orchestrator.planner_examples(bv)
        vocab = orchestrator.vocabulary(bv, "Hungarian")
        cfg = orchestrator.investigate_config(bv, ["RELATIVE_OF", "CONTACT_OF"], ["INVOLVED_IN"],
                                              shared_contact="ask")
        line = orchestrator.investigate_tool(bv, cfg, "Hungarian")
        for investigate in ("", line):
            for deep in (False, True):
                old = old_system(vocab, investigate, deep).encode("utf-8")
                new = new_system(vocab=vocab, investigate=investigate, deep=deep,
                                 examples=examples).encode("utf-8")
                self.assertEqual(old, new, (bool(investigate), deep))

    def test_the_bv_investigation_line_is_unchanged_byte_for_byte(self):
        bv = load("bv")
        for shared in ("off", "ask"):
            cfg = orchestrator.investigate_config(bv, ["RELATIVE_OF", "CONTACT_OF"],
                                                  ["INVOLVED_IN"], shared_contact=shared)
            labels = {r["id"]: orchestrator._label_of(r.get("label"), "hu", r["id"])
                      for r in bv["relation_types"]}
            parts = ["%s (%s)" % (rid, labels.get(rid, rid)) for rid in cfg["relations"]]
            parts += ["people sharing a %s (%s) link to the same entity" % (rid, labels[rid])
                      for rid in cfg["via"]]
            old = OLD_INVESTIGATE_TOOL % " and ".join(parts)
            if cfg["shared_contact"] == "ask":
                old = old.rstrip("\n") + orchestrator.INVESTIGATE_SHARED_ARG + "\n"
            self.assertEqual(old.encode("utf-8"), orchestrator.investigate_tool(
                bv, cfg, "Hungarian").encode("utf-8"), shared)


@unittest.skipUnless(os.path.isdir(PROFILES), "needs graph_service/ next to adapter/")
class NeutralTest(unittest.TestCase):
    def test_without_a_profile_or_examples_the_examples_are_neutral(self):
        for prof in (None, {}, {"ui": {}}, {"ui": {"planner_examples": {}}}, load("generic")):
            for investigate in ("", "- investigate {start}\n"):
                text = new_system(vocab="V", investigate=investigate,
                                  examples=orchestrator.planner_examples(prof)).casefold()
                for word in BV_WORDS:
                    self.assertNotIn(word, text, (prof, investigate))
        # No examples at all (an older caller): neutral too.
        self.assertNotIn("inmate", new_system(vocab="V").casefold())
        # The generic template holds exactly the neutral examples.
        self.assertEqual(orchestrator.NEUTRAL_EXAMPLES,
                         orchestrator.planner_examples(load("generic")))

    def test_a_profile_overrides_per_key_and_its_text_is_not_read_again(self):
        prof = {"ui": {"planner_examples": {"count_period": "batches per week {deep}",
                                            "two_part": "  "}}}
        examples = orchestrator.planner_examples(prof)
        self.assertEqual(orchestrator.NEUTRAL_EXAMPLES["two_part"], examples["two_part"])
        text = new_system(vocab="V", examples=examples)
        self.assertIn("(batches per week {deep})", text)
        self.assertNotIn("full-reading", text.casefold())
        self.assertNotIn("{ex:", text)
        manufacturing = new_system(vocab="V", examples=orchestrator.planner_examples(
            load("manufacturing")))
        self.assertIn("complaints per month", manufacturing)
        self.assertNotIn("inmate", manufacturing.casefold())


if __name__ == "__main__":
    unittest.main()
