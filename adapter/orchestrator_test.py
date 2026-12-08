"""Orchestrator planning and plan execution against a fake graph."""
import json
import unittest
from unittest.mock import patch

import llm
import orchestrator

DOC = {"d1": {"corpus_id": "c", "source_path": "/storage/drives/ops/a.txt", "title": "a",
              "kind": "txt"},
       "d2": {"corpus_id": "c", "source_path": "/storage/drives/ops/hr/secret.txt",
              "title": "s", "kind": "txt"}}


def node(nid, label, subtype="inmate", docs=1, aliases=()):
    return {"id": nid, "label": label, "type": "person", "subtype": subtype,
            "aliases": [label, *aliases], "documents": ["x"] * docs, "mentions": docs,
            "attributes": []}


def edge(eid, a, b, typ="VISITED", start=None, doc="d1", quote="q"):
    return {"id": eid, "a": a, "b": b, "type": typ, "start": start, "end": None,
            "raw_label": typ, "weak": False,
            "evidence": [{"doc_id": doc, "page": 1, "quote": quote}]}


KJ1 = node("p1", "Kovács János", docs=3)
KJ2 = node("p2", "Kovács János", docs=1)
KP = node("p3", "Kovács Péter")
NE = node("p4", "Nagy Éva", subtype="visitor")
TT = node("p5", "Titkos Tamás")
NODES = [KJ1, KJ2, KP, NE, TT]
EDGES = [edge("e1", "p4", "p1", start="2025-03-13", quote="Nagy Éva meglátogatta"),
         edge("e2", "p5", "p1", start="2025-04-01", doc="d2", quote="titkos"),
         edge("e3", "p4", "p2", start="2026-01-02", quote="második")]


class FakeGraph:
    def __init__(self, pending=0):
        self.calls = []
        self.pending = pending

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/review/list":
            return {"review": [], "total": self.pending}
        if path == "/profile/get":
            return {"profile": {
                "relation_types": [{"id": "VISITED", "label": {"en": "visited",
                                                               "hu": "meglátogatta"},
                                    "from": ["person"], "to": ["person"],
                                    "synonyms": ["látogatás"]},
                                   {"id": "INVOLVED_IN", "label": {"en": "involved in"}}],
                "entity_subtypes": [{"id": "inmate", "type": "person",
                                     "label": {"en": "Inmate", "hu": "Fogvatartott"}},
                                    {"id": "phone", "type": "identifier",
                                     "label": {"en": "Phone number", "hu": "Telefonszám"}}]}}
        if path == "/query/match":
            paths = [{"nodes": [NE, KJ1], "edges": [EDGES[0]]},
                     {"nodes": [TT, KJ1], "edges": [EDGES[1]]}]
            return {"paths": paths, "documents": DOC}
        if path == "/query/aggregate":
            return {"rows": [{"key": "p4", "label": "Nagy Éva", "count": 2, "distinct": 2,
                              "nodes": [NE, KJ1, KJ2], "samples": [EDGES[0], EDGES[2]]}],
                    "documents": DOC}
        if path == "/query/sequence":
            return {"pairs": [{"focus": NE, "first": EDGES[0], "then": EDGES[2], "days": 295,
                               "nodes": [KJ1, KJ2]},
                              {"focus": KJ1, "first": EDGES[0], "then": EDGES[1], "days": 19,
                               "nodes": [NE, TT]}], "documents": DOC}
        if path == "/query/find":
            text = orchestrator.fold(body["text"])
            hits = [n for n in NODES if all(any(w.startswith(t) for w in
                                                orchestrator.fold(n["label"]).split())
                                            for t in text.split())]
            return {"entities": hits, "documents": {}}
        if path == "/query/mentioned":
            return {"entities": [KJ1] if "kovacs janossal" in orchestrator.fold(body["text"])
                    else [], "documents": {}}
        if path == "/query/neighborhood":
            edges = [e for e in EDGES if body["id"] in (e["a"], e["b"])]
            return {"nodes": NODES, "edges": edges, "documents": DOC}
        if path == "/query/path":
            edges = [e for e in EDGES if {e["a"], e["b"]} == {body["a"], body["b"]}]
            return {"path": {"nodes": NODES, "edges": edges} if edges else None,
                    "documents": DOC}
        if path == "/query/timeline":
            items = [{"date": e["start"], "end": None, "type": e["type"],
                      "a": e["a"], "b": e["b"],
                      "other": next(n for n in NODES if n["id"] == (e["a"] if e["b"] == body["id"]
                                                                  else e["b"])),
                      "evidence": e["evidence"]}
                     for e in EDGES if body["id"] in (e["a"], e["b"])]
            return {"timeline": items, "documents": DOC}
        if path == "/query/ranking":
            return {"ranking": [{"node": KJ1, "degree": 2}], "documents": {}}
        if path == "/query/shared":
            phone = {"id": "id:phone:1", "label": "+36 1", "type": "identifier",
                     "subtype": "phone", "aliases": [], "documents": [], "mentions": 1}
            uses = [edge("u%d" % i, n["id"], phone["id"], typ="USES") for i, n in
                    enumerate((KJ1, KJ2, NE))]
            return {"shared": [
                {"identifier": phone, "holders": [{"node": KJ1, "edges": [uses[0]]},
                                                  {"node": KJ2, "edges": [uses[1]]}]},
                {"identifier": dict(phone, id="id:phone:2", label="+36 2"),
                 "holders": [{"node": KJ1, "edges": [uses[0]]},
                             {"node": NE, "edges": [uses[2]]}]}], "documents": DOC}
        raise AssertionError(path)


def run(calls, lang="Hungarian"):
    graph = FakeGraph()
    r = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                         lambda p: "/hr/" not in p, lang)
    return r, r.run(calls), graph


class PlanTest(unittest.TestCase):
    def test_parse_tools_clarify_chat_and_garbage(self):
        p = orchestrator.parse_plan('```json\n{"action": "tools", "calls": ['
                                    '{"tool": "connection", "args": {"a": "X", "b": "Y"}},'
                                    '{"tool": "connection", "args": {"a": "X"}},'
                                    '{"tool": "drop_graph", "args": {}},'
                                    '{"tool": "timeline", "args": {"entity": "X", '
                                    '"from": "2025-01-01", "to": "tomorrow"}}],'
                                    '"search": "X és Y"}\n```')
        self.assertEqual(["connection", "timeline"], [c["tool"] for c in p["calls"]])
        self.assertEqual({"entity": "X", "from": "2025-01-01"}, p["calls"][1]["args"])
        self.assertEqual("X és Y", p["search"])
        self.assertEqual("Melyik?", orchestrator.parse_plan(
            '{"action": "clarify", "question": "Melyik?"}')["question"])
        self.assertEqual("chat", orchestrator.parse_plan('{"action": "chat"}')["action"])
        self.assertIsNone(orchestrator.parse_plan("I think you should look at..."))
        self.assertIsNone(orchestrator.parse_plan('{"action": "clarify", "question": ""}'))

    def test_parse_pattern_count_sequence_and_rounds(self):
        p = orchestrator.parse_plan(
            '{"action": "tools", "more": true, "calls": ['
            '{"tool": "find_pattern", "args": {"start": {"kind": "visitor", "x": 1}, '
            '"steps": [{"relation": "VISITED", "kind": "inmate"}, "bad", {"name": "A12"}]}},'
            '{"tool": "count", "args": {"relation": "VISITED", "group_by": "weekday"}},'
            '{"tool": "sequence", "args": {"first": "VISITED", "then": "INVOLVED_IN", '
            '"within_days": "30"}},'
            '{"tool": "sequence", "args": {"first": "VISITED"}}]}')
        self.assertTrue(p["more"])
        self.assertEqual([
            {"tool": "find_pattern", "args": {
                "start": {"kind": "visitor"},
                "steps": [{"kind": "inmate", "relation": "VISITED"}, {"name": "A12"}]}},
            {"tool": "count", "args": {"relation": "VISITED", "group_by": "entity"}},
            {"tool": "sequence", "args": {"first": "VISITED", "then": "INVOLVED_IN",
                                          "within_days": 30}}], p["calls"])
        self.assertEqual("done", orchestrator.parse_plan('{"action": "done"}')["action"])
        self.assertFalse(orchestrator.parse_plan('{"action": "tools", "calls": []}')["more"])

    def test_vocabulary_lists_profile_kinds_and_relations(self):
        text = orchestrator.vocabulary(FakeGraph().post("/profile/get", {})["profile"],
                                       "Hungarian")
        self.assertIn("person (inmate = Fogvatartott)", text)
        self.assertIn("identifier (phone = Telefonszám)", text)
        self.assertIn("VISITED = meglátogatta (person -> person) [also: látogatás]", text)
        self.assertIn("INVOLVED_IN = involved in", text)
        self.assertNotIn("INVOLVED_IN = involved in [", text)
        with patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", return_value=('{"action": "done"}', 0, 0)) as chat:
            orchestrator.plan("Ki?", [], "Hungarian", text, "- relations: 2 results")
            system, user = chat.call_args[0][:2]
            self.assertIn("VISITED = meglátogatta", system)
            self.assertNotIn("{vocabulary}", system)
            self.assertIn("RESULTS SO FAR:\n- relations: 2 results", user)
            self.assertNotIn("{deep}", system)
            self.assertNotIn("read_all", system)  # not offered unless asked for
            orchestrator.plan("Ki?", [], "Hungarian", text, deep=True)
            self.assertIn("- read_all {terms, mode?}", chat.call_args[0][0])

    def test_read_all_terms_are_cleaned_and_the_graph_skips_them(self):
        plan = orchestrator.parse_plan(json.dumps({"action": "tools", "calls": [
            {"tool": "read_all", "args": {"terms": ["Kovács János", " ", "Kovács János",
                                                    "a" * 300] + ["t%d" % i for i in range(9)],
                                          "mode": "all"}},
            {"tool": "read_all", "args": {"terms": []}},
            {"tool": "read_all", "args": {"terms": "látogat"}},
            {"tool": "relations", "args": {"entity": "Kovács János"}}]}))
        reads = [c["args"] for c in plan["calls"] if c["tool"] == "read_all"]
        self.assertEqual(2, len(reads))
        self.assertEqual("all", reads[0]["mode"])
        self.assertEqual(orchestrator.MAX_READ_TERMS, len(reads[0]["terms"]))
        self.assertEqual(["Kovács János", "a" * 80], reads[0]["terms"][:2])
        self.assertEqual({"terms": ["látogat"], "mode": "any"}, reads[1])
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True)
        r.run(plan["calls"])
        self.assertEqual(["relations"], [c["tool"] for c in r.calls])

    def test_analyze_document_needs_a_file_and_the_graph_skips_it(self):
        plan = orchestrator.parse_plan(json.dumps({"action": "tools", "calls": [
            {"tool": "analyze_document", "args": {"file": "  Hazai-ICS-korkep.pdf "}},
            {"tool": "analyze_document", "args": {"file": ""}},
            {"tool": "analyze_document", "args": {}},
            {"tool": "relations", "args": {"entity": "Kovács János"}}]}))
        self.assertEqual([("analyze_document", {"file": "Hazai-ICS-korkep.pdf"}),
                          ("relations", {"entity": "Kovács János"})],
                         [(c["tool"], c["args"]) for c in plan["calls"]])
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True)
        r.run(plan["calls"])
        self.assertEqual(["relations"], [c["tool"] for c in r.calls])

    def test_plan_fails_open(self):
        with patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", side_effect=OSError("down")):
            self.assertIsNone(orchestrator.plan("Ki?", []))
        with patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", return_value=('{"action": "chat"}', 0, 0)) as chat:
            orchestrator.plan("Foglald össze", [{"role": "user", "content": "előző"}],
                              "Hungarian")
            system, user = chat.call_args[0][:2]
            self.assertIn("Hungarian", system)
            self.assertIn("USER: előző", user)
            self.assertEqual("json", chat.call_args[1]["response_format"])


class StatedRelationTest(unittest.TestCase):
    """A generic relation the planner chose gives way to the kind of link the
    message names; the vocabulary lists the generic ones last, marked."""

    PROFILE = {"relation_types": [
        {"id": "RELATED_TO", "label": {"hu": "Kapcsolatban áll"},
         "from": orchestrator.ENTITY_TYPES, "to": orchestrator.ENTITY_TYPES},
        {"id": "RELATIVE_OF", "label": {"hu": "Rokona"}, "from": ["person"], "to": ["person"],
         "synonyms": ["testvére", "kapcsolattartó"]},
        {"id": "INVOLVED_IN", "label": {"hu": "Érintett"}, "from": ["person"], "to": ["event"]},
        {"id": "PART_OF", "label": {"hu": "Része"}, "from": ["place"], "to": ["place"]}],
        "entity_subtypes": [{"id": "inmate", "type": "person", "label": {"hu": "Fogvatartott"}}]}

    def run_for(self, message):
        graph = FakeGraph()
        return orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "Hungarian",
                                prof=self.PROFILE, message=message), graph

    def test_the_named_kind_replaces_a_generic_relation(self):
        r, _ = self.run_for("Kik Csonka Tibor engedélyezett kapcsolattartói?")
        self.assertEqual(["RELATIVE_OF"], r.relation_ids("RELATED_TO"))
        self.assertEqual(["INVOLVED_IN"], r.relation_ids("INVOLVED_IN"))  # specific: kept
        r, _ = self.run_for("Mi köti össze Csonka Tibort és Kardos Gyulát?")
        self.assertEqual(["RELATED_TO"], r.relation_ids("RELATED_TO"))

    def test_the_ends_of_a_step_pick_between_several_named_kinds(self):
        r, _ = self.run_for("A vele közös eseményben érintett fogvatartottak kapcsolattartói")
        self.assertEqual(["RELATED_TO"], r.relation_ids("RELATED_TO"))  # two fit: kept
        self.assertEqual(["INVOLVED_IN"], r.relation_ids("RELATED_TO", (["event"], ["person"])))
        self.assertEqual(["RELATIVE_OF"], r.relation_ids("RELATED_TO", (["person"], ["person"])))
        # An unknown previous side: both still fit, so nothing is guessed.
        self.assertEqual(["RELATED_TO"], r.relation_ids("RELATED_TO", (None, ["person"])))

    def test_a_pattern_step_is_sent_with_the_named_relation(self):
        r, graph = self.run_for("Csonka Tibor kapcsolattartói mely fogvatartottaknak "
                                "kapcsolattartói még?")
        r.run([{"tool": "find_pattern", "args": {
            "start": {"kind": "inmate"},
            "steps": [{"relation": "RELATED_TO", "kind": "person"},
                      {"relation": "RELATED_TO", "kind": "Fogvatartott"}]}}])
        body = next(b for p, b in graph.calls if p == "/query/match")
        self.assertEqual([["RELATIVE_OF"], ["RELATIVE_OF"]],
                         [s["relations"] for s in body["steps"]])

    def test_a_fact_carries_the_users_word_for_its_link(self):
        r, _ = self.run_for("Kik Nagy Éva kapcsolattartói?")
        r.nodes.update({"p4": NE, "p1": KJ1})
        r.documents.update(DOC)
        r.edge_fact(edge("x", "p1", "p4", typ="RELATIVE_OF", quote="unokatestvére"))
        self.assertTrue(r.contexts[0]["text"].startswith(
            "Kovács János -- Rokona / kapcsolattartó -- Nagy Éva."), r.contexts[0]["text"])
        r, _ = self.run_for("Ki Nagy Éva rokona?")  # the label itself: nothing added
        r.nodes.update({"p4": NE, "p1": KJ1})
        r.documents.update(DOC)
        r.edge_fact(edge("x", "p1", "p4", typ="RELATIVE_OF"))
        self.assertTrue(r.contexts[0]["text"].startswith("Kovács János -- Rokona -- Nagy Éva."))

    def test_a_pattern_touching_no_one_named_is_skipped_quietly(self):
        r, graph = self.run_for("Kik Nagy Éva kapcsolattartói?")
        r.run([{"tool": "relations", "args": {"entity": "Nagy Éva"}},
               {"tool": "find_pattern", "args": {
                   "start": {"kind": "person"},
                   "steps": [{"relation": "RELATIVE_OF", "kind": "inmate"}]}}])
        self.assertFalse(any(p == "/query/match" for p, _ in graph.calls))
        self.assertTrue(r.info()["calls"][1]["skipped"])
        self.assertFalse(any("Gráfkeresés (find_pattern)" in n for n in r.notes))
        # Without a named entity the same pattern runs.
        r, graph = self.run_for("Kik a fogvatartottak kapcsolattartói?")
        r.run([{"tool": "find_pattern", "args": {
            "start": {"kind": "person"}, "steps": [{"relation": "RELATIVE_OF"}]}}])
        self.assertTrue(any(p == "/query/match" for p, _ in graph.calls))

    def test_vocabulary_lists_generic_relations_last_and_marked(self):
        text = orchestrator.vocabulary(self.PROFILE, "Hungarian")
        self.assertLess(text.index("RELATIVE_OF"), text.index("RELATED_TO"))
        self.assertIn("RELATED_TO = Kapcsolatban áll (person/", text)
        self.assertIn("-- generic:", text)
        self.assertIn("[also: testvére, kapcsolattartó]", text)

    def test_only_a_protected_member_is_offered_a_protected_relation(self):
        prof = dict(self.PROFILE, protected_principals=["group:bv-fefo"],
                    relation_types=self.PROFILE["relation_types"] + [
                        {"id": "PROVIDED_INFO", "label": {"en": "Provided information"},
                         "from": ["person"], "to": ["event"], "protected": True}])
        member = {"principals": ["everyone", "user:x", "group:bv-fefo"], "clearance": 1,
                  "membership_known": True, "default_classification": 1}
        for access in (None, dict(member, membership_known=False),
                       dict(member, principals=["everyone", "user:x"])):
            mine = orchestrator.for_caller(prof, access)
            self.assertNotIn("PROVIDED_INFO", orchestrator.vocabulary(mine))
            self.assertIsNone(orchestrator.investigate_config(mine, ["PROVIDED_INFO"], []))
        mine = orchestrator.for_caller(prof, member)
        self.assertIn("PROVIDED_INFO", orchestrator.vocabulary(mine))
        self.assertTrue(orchestrator.investigate_config(mine, ["PROVIDED_INFO"], []))
        self.assertIs(self.PROFILE, orchestrator.for_caller(self.PROFILE, None))


class RunTest(unittest.TestCase):
    def test_namesakes_are_kept_together_and_hidden_evidence_dropped(self):
        r, contexts, _ = run([{"tool": "relations", "args": {"entity": "Kovács János"}}])
        texts = [c["text"] for c in contexts]
        self.assertTrue(any("2 külön bejegyzés" in t for t in texts), texts)
        facts = [c for c in contexts if c["origin"] == "graph"]
        self.assertEqual(2, len(facts))
        self.assertTrue(all("Titkos" not in c["text"] for c in contexts))
        self.assertIn("meglátogatta", facts[0]["text"])
        self.assertEqual("/storage/drives/ops/a.txt", facts[0]["source_path"])
        self.assertEqual(["Kovács János"], r.info()["entities"])
        # Under the answer too, as is: the model may drop it from the text.
        self.assertIn("2 külön bejegyzés viseli a „Kovács János” nevet", r.caveat)

    def test_partial_name_with_different_people_is_asked_back(self):
        with self.assertRaises(orchestrator.Clarify) as cm:
            run([{"tool": "relations", "args": {"entity": "Kovács"}}])
        self.assertIn("Melyikre gondol", cm.exception.question)
        self.assertIn("Kovács Péter (Fogvatartott, 1 dokumentum)", cm.exception.question)
        # The two Kovács János records are one option.
        self.assertEqual(1, cm.exception.question.count("Kovács János"))
        self.assertIn("Kovács János (Fogvatartott, 4 dokumentum)", cm.exception.question)

    def test_inflected_partial_name_is_asked_back_with_matches(self):
        with self.assertRaises(orchestrator.Clarify) as cm:
            run([{"tool": "timeline", "args": {"entity": "Kovácsot"}}])
        self.assertIn("Kovács Péter", cm.exception.question)
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True, "Hungarian")
        self.assertIn("Kovács Péter", r.name_options("Mikor szállították át Kovácsot?"))
        self.assertIsNone(r.name_options("Mi a helyzet vele?"))
        self.assertIsNone(r.name_options("Mikor látogatták meg Nagy Évát?"))

    def test_inflected_name_and_unknown_name(self):
        _, contexts, _ = run([{"tool": "timeline", "args": {"entity": "Kovács Jánossal"}},
                              {"tool": "relations", "args": {"entity": "Senki Sem"}}],
                             lang="English")
        texts = [c["text"] for c in contexts]
        self.assertTrue(any("2025-03-13" in t for t in texts), texts)
        self.assertTrue(any("nothing named" in t for t in texts), texts)

    def test_an_identifier_that_is_not_there_is_not_taken_for_a_name(self):
        # Its first letters fit "Kovács ...": no question back about those people.
        _, contexts, _ = run([{"tool": "relations",
                               "args": {"entity": "kovacs.janos@example.hu"}}])
        texts = [c["text"] for c in contexts]
        self.assertEqual(1, len(texts), texts)
        self.assertIn("kovacs.janos@example.hu", texts[0])
        self.assertNotIn("Kovács", texts[0])

    def test_identity_data_goes_with_the_people_found(self):
        attrs = {"p4": [("mother_name", "Anya Anna", "d1"), ("id_number", "123456AB", "d1"),
                        ("birth_date", "1990-01-01", "d2")],
                 "p1": [("registry_number", "NY-100001", "d1"),
                        ("mother_name", "Titok Teréz", "d1")]}

        class Graph(FakeGraph):
            def post(self, path, body):
                out = json.loads(json.dumps(super().post(path, body)))
                for n in out.get("nodes") or out.get("entities") or []:
                    n["attributes"] = [{"name": k, "value": v, "doc_id": d, "page": 2}
                                       for k, v, d in attrs.get(n["id"], [])]
                return out

        r = orchestrator.Run(Graph(), {"corpus_ids": ["c"], "access": None},
                             lambda p: "/hr/" not in p, "Hungarian")
        contexts = r.run([{"tool": "relations", "args": {"entity": "Nagy Éva"}}])
        identity = [c for c in contexts if c["origin"] == "graph" and c["text"].count(" -- ") == 1]
        # The person asked about: every identifying number and personal data the
        # caller may see; the birth date stands in a hidden document only.
        self.assertEqual("Nagy Éva -- Azonosító szám: 123456AB; Anyja neve: Anya Anna.",
                         identity[0]["text"])
        self.assertEqual(("/storage/drives/ops/a.txt", 2),
                         (identity[0]["source_path"], identity[0]["page_number"]))
        # A person the facts reach: the numbers only, not the mother's name.
        self.assertEqual("Kovács János -- Nyilvántartási szám: NY-100001.", identity[1]["text"])
        self.assertTrue(all("1990" not in c["text"] and "Titok" not in c["text"]
                            for c in contexts))
        self.assertEqual(2, len(identity))
        self.assertNotIn("NY-100001", "\n".join(c["text"] for c in contexts
                                                if c not in identity))
        # A later round looking into a person found: still not asked about by the user.
        contexts = r.run([{"tool": "relations", "args": {"entity": "Kovács János"}}], 2)
        self.assertTrue(all("Titok" not in c["text"] for c in contexts))
        self.assertIn("Kovács János -- Nyilvántartási szám: NY-100001.",
                      [c["text"] for c in contexts])

    def test_an_identity_fact_cites_the_page_of_its_own_values(self):
        attrs = [("id_number", "123456AB", "d1", 1), ("birth_date", "1990-01-01", "d1", 1),
                 ("id_number", "123456AB", "d3", 1), ("mother_name", "Anya Anna", "d3", 3)]
        docs = dict(DOC, d3={"corpus_id": "c", "source_path": "/storage/drives/ops/b.txt",
                             "title": "b", "kind": "txt"})

        class Graph(FakeGraph):
            def post(self, path, body):
                out = json.loads(json.dumps(super().post(path, body)))
                for n in out.get("nodes") or out.get("entities") or []:
                    if n["id"] == "p4":
                        n["attributes"] = [{"name": k, "value": v, "doc_id": d, "page": p}
                                           for k, v, d, p in attrs]
                if "documents" in out:
                    out["documents"] = docs
                return out

        r = orchestrator.Run(Graph(), {"corpus_ids": ["c"], "access": None},
                             lambda p: True, "Hungarian")
        contexts = r.run([{"tool": "relations", "args": {"entity": "Nagy Éva"}}])
        identity = {c["text"]: c for c in contexts if c["text"].startswith("Nagy Éva -- ")
                    and c["text"].count(" -- ") == 1}
        mother = identity["Nagy Éva -- Anyja neve: Anya Anna."]
        self.assertEqual(("/storage/drives/ops/b.txt", 3),
                         (mother["source_path"], mother["page_number"]))

    def test_connection_and_missing_path(self):
        _, contexts, _ = run([{"tool": "connection", "args": {"a": "Nagy Éva",
                                                              "b": "Kovács Péter"}}])
        self.assertEqual(1, len(contexts))
        self.assertIn("nincs dokumentált kapcsolatlánc", contexts[0]["text"])
        _, contexts, _ = run([{"tool": "connection", "args": {"a": "Nagy Éva",
                                                              "b": "Kovács János"}}])
        self.assertEqual(2, sum(c["origin"] == "graph" for c in contexts))

    def test_ranking_note_and_fact_budget(self):
        _, contexts, _ = run([{"tool": "most_connected", "args": {"kind": "person"}}])
        self.assertIn("1. Kovács János -- 2", contexts[0]["text"])
        graph = FakeGraph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English",
                             max_facts=1)
        out = r.run([{"tool": "relations", "args": {"entity": "Nagy Éva"}}])
        self.assertEqual(1, sum(c["origin"] == "graph" for c in out))

    def test_shared_kind_is_mapped_to_profile_subtypes(self):
        r, contexts, graph = run([{"tool": "shared_identifiers",
                                   "args": {"kind": "telefonszám"}}])
        body = next(b for p, b in graph.calls if p == "/query/shared")
        self.assertEqual(["phone"], body["subtypes"])
        self.assertEqual(["c"], body["corpus_ids"])
        # Two records of one name are not two people sharing a number.
        self.assertEqual(2, len(contexts))
        self.assertTrue(all("+36 1" not in c["text"] for c in contexts))

    def test_find_pattern_maps_kinds_and_relation_synonyms(self):
        _, contexts, graph = run([{"tool": "find_pattern", "args": {
            "start": {"kind": "person"},
            "steps": [{"relation": "látogatás", "kind": "Fogvatartott"}]}}])
        body = next(b for p, b in graph.calls if p == "/query/match")
        self.assertEqual({"types": ["person"]}, body["start"])
        self.assertEqual([{"relations": ["VISITED"], "target": {"subtypes": ["inmate"]}}],
                         body["steps"])
        self.assertEqual(["c"], body["corpus_ids"])
        facts = [c for c in contexts if c["origin"] == "graph"]
        self.assertEqual(1, len(facts))  # the hidden document's link is dropped
        self.assertIn("Nagy Éva -- meglátogatta -- Kovács János", facts[0]["text"])

    def test_unknown_relation_or_kind_skips_the_query(self):
        _, contexts, graph = run([
            {"tool": "find_pattern", "args": {"steps": [{"relation": "BRIBED"}]}},
            {"tool": "count", "args": {"other_kind": "dinosaur", "group_by": "entity"}}])
        self.assertFalse([p for p, _ in graph.calls if p in ("/query/match",
                                                            "/query/aggregate")])
        texts = [c["text"] for c in contexts]
        self.assertTrue(any("\u201eBRIBED\u201d nem ismert" in t for t in texts), texts)
        self.assertTrue(any("\u201edinosaur\u201d nem ismert" in t for t in texts), texts)

    def test_count_note_and_sample_facts(self):
        _, contexts, graph = run([{"tool": "count", "args": {
            "relation": "VISITED", "other_kind": "inmate", "group_by": "entity"}}],
            lang="English")
        body = next(b for p, b in graph.calls if p == "/query/aggregate")
        self.assertEqual((["VISITED"], None, {"subtypes": ["inmate"]}, "focus"),
                         (body["relations"], body["focus"], body["other"], body["group_by"]))
        self.assertIn("visited by entity", contexts[0]["text"])
        self.assertIn("1. Nagy Éva -- Inmate: 2 different (2 links)", contexts[0]["text"])
        self.assertEqual(1, sum(c["origin"] == "graph" for c in contexts))

    def test_kind_given_as_a_name_filters_by_kind(self):
        _, _, graph = run([{"tool": "count", "args": {
            "name": "Fogvatartott", "kind": "person", "relation": "VISITED",
            "group_by": "entity"}}])
        body = next(b for p, b in graph.calls if p == "/query/aggregate")
        self.assertEqual({"subtypes": ["inmate"]}, body["focus"])
        self.assertFalse([b for p, b in graph.calls if p == "/query/find"])

    def test_kind_given_as_an_entity_name_is_skipped_quietly(self):
        # "common: Kovács, cell" once put "nothing named \u201ccell\u201d" into the answer.
        r, contexts, graph = run([{"tool": "common", "args": {"a": "Kovács Péter",
                                                              "b": "inmate"}}],
                                 lang="English")
        self.assertEqual([], contexts)
        self.assertEqual(["Kovács Péter"], [b["text"] for p, b in graph.calls
                                            if p == "/query/find"])
        self.assertEqual(0, r.calls[0]["facts"])

    def test_option_lines_name_entity_types_in_the_users_language(self):
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True, "Hungarian")
        plain = dict(KP, subtype="", label="Kovács M.")
        self.assertEqual("Kovács M. (Személy, 1 dokumentum)", r.describe([plain]))
        self.assertEqual("Kovács Péter (Fogvatartott, 1 dokumentum)", r.describe([KP]))

    def test_timeline_keeps_the_direction_of_a_link(self):
        # Kovács János's timeline: he was visited, he did not visit.
        _, contexts, _ = run([{"tool": "timeline", "args": {"entity": "Kovács János"}}])
        facts = [c["text"] for c in contexts if c["origin"] == "graph"]
        self.assertTrue(facts)
        self.assertTrue(all(f.startswith("Nagy Éva -- meglátogatta -- Kovács János")
                            for f in facts), facts)

        class OldService(FakeGraph):
            def post(self, path, body):
                res = super().post(path, body)
                for item in res.get("timeline") or []:
                    item.pop("a"), item.pop("b")
                return res

        r = orchestrator.Run(OldService(), {"corpus_ids": ["c"]}, lambda p: True, "Hungarian")
        out = r.run([{"tool": "timeline", "args": {"entity": "Nagy Éva"}}])
        self.assertTrue(any(c["text"].startswith("Nagy Éva -- meglátogatta") for c in out))

    def test_repeated_links_are_counted_by_the_code(self):
        visits = [edge("t1", "p4", "p3", start="2025-03-01"),
                  edge("t2", "p4", "p3", start="2025-04-01", quote="masodik"),
                  edge("t3", "p4", "p3", start="2025-05-02"),
                  edge("t4", "p4", "p3", start="2025-05"),  # the same, less precise
                  edge("t5", "p4", "p3", start="2025-06-01", doc="d2"),  # hidden
                  edge("t6", "p4", "p3"),  # undated
                  edge("t8", "p3", "p4", typ="RELATED_TO", start="2025-03-01"),
                  edge("t9", "p3", "p4", typ="RELATED_TO", start="2025-04-01"),
                  edge("t7", "p3", "p1", start="2025-07-01")]  # once only

        class Visits(FakeGraph):
            def post(self, path, body):
                if path == "/query/neighborhood":
                    self.calls.append((path, body))
                    return {"nodes": NODES, "documents": DOC,
                            "edges": [e for e in visits if body["id"] in (e["a"], e["b"])]}
                return super().post(path, body)

        # The facts cap does not cap the count.
        r = orchestrator.Run(Visits(), {"corpus_ids": ["c"]}, lambda p: "/hr/" not in p,
                             "Hungarian", max_facts=1)
        out = r.run([{"tool": "relations", "args": {"entity": "Kovács Péter"}}])
        self.assertEqual(1, sum(c["origin"] == "graph" for c in out))
        notes = [c["text"] for c in out if c["text"].startswith("Gráf-számlálás -- a kérdezett")]
        self.assertEqual(1, len(notes), [c["text"] for c in out])
        self.assertEqual(["- Nagy Éva -- meglátogatta -- Kovács Péter: 3 alkalommal "
                          "(2025-03-01 és 2025-05-02 között)"], notes[0].split("\n")[1:])
        # Links of entities nobody asked about are not tallied.
        r = orchestrator.Run(Visits(), {"corpus_ids": ["c"]}, lambda p: True, "English")
        out = r.run([{"tool": "most_connected", "args": {"kind": "person"}}])
        self.assertFalse(any(c["text"].startswith("Graph count -- repeated") for c in out))
        # Namesakes' links are counted together, as their facts are listed together.
        _, out, _ = run([{"tool": "relations", "args": {"entity": "Kovács János"}}],
                        lang="English")
        notes = [c["text"] for c in out if c["text"].startswith("Graph count -- repeated")]
        self.assertEqual(["- Nagy Éva -- visited -- Kovács János: 2 times "
                          "(2025-03-13 to 2026-01-02)"], notes[0].split("\n")[1:])

    def test_pending_namesake_merges_are_noted_once(self):
        graph = FakeGraph(pending=3)
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English")
        out = r.run([{"tool": "count", "args": {"relation": "VISITED", "group_by": "entity"}},
                     {"tool": "count", "args": {"relation": "VISITED", "group_by": "other"}}])
        notes = [c["text"] for c in out if "await an administrator" in c["text"]]
        self.assertEqual(1, len(notes))
        self.assertIn("3 pairs", notes[0])
        self.assertEqual([{"corpus_ids": ["c"], "limit": 1}],
                         [b for p, b in graph.calls if p == "/review/list"])
        # Over time the split records do not matter; nothing pending, nothing said.
        _, contexts, graph = run([{"tool": "count", "args": {"relation": "VISITED",
                                                             "group_by": "month"}}])
        self.assertFalse([p for p, _ in graph.calls if p == "/review/list"])
        _, contexts, graph = run([{"tool": "count", "args": {"relation": "VISITED",
                                                             "group_by": "entity"}}])
        self.assertTrue([p for p, _ in graph.calls if p == "/review/list"])
        self.assertFalse(any("adminisztr" in c["text"] for c in contexts))

    def test_empty_pattern_names_the_pending_merges_as_its_reason(self):
        class NoMatch(FakeGraph):
            def post(self, path, body):
                if path in ("/query/match", "/query/sequence"):
                    self.calls.append((path, body))
                    return {"paths": [], "pairs": [], "documents": {}}
                return super().post(path, body)

        graph = NoMatch(pending=5)
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English")
        out = r.run([{"tool": "find_pattern", "args": {"steps": [{"relation": "VISITED"}]}},
                     {"tool": "sequence", "args": {"first": "VISITED", "then": "INVOLVED_IN"}}])
        notes = [c["text"] for c in out if c["origin"] == "graph-note"]
        self.assertEqual(2, len(notes))
        self.assertIn("(find_pattern): no result", notes[0])
        self.assertIn("5 pairs of same-named records", notes[0])
        self.assertNotIn("same-named", notes[1])  # said once
        self.assertEqual(1, sum(p == "/review/list" for p, _ in graph.calls))
        self.assertIn("5 pairs of same-named records", r.info()["caveat"])
        self.assertNotIn("caveat", orchestrator.Run(
            FakeGraph(pending=5), {"corpus_ids": ["c"]}, lambda p: True).info())

    def test_name_join_lists_who_was_joined_and_why_a_result_is_empty(self):
        class Joined(FakeGraph):
            empty = False

            def post(self, path, body):
                if path == "/query/match":
                    self.calls.append((path, body))
                    if self.empty:
                        return {"paths": [], "namesakes": {"ambiguous": 3}, "documents": {}}
                    return {"paths": [{"nodes": [NE, dict(KJ1, joined=["a", "b", "c"])],
                                       "edges": [EDGES[0]]}],
                            "namesakes": {"ambiguous": 3}, "documents": DOC}
                return super().post(path, body)

        graph = Joined(pending=7)
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English",
                             name_join=True)
        call = [{"tool": "find_pattern", "args": {"steps": [{"relation": "VISITED"}]}}]
        out = r.run(call)
        body = next(b for p, b in graph.calls if p == "/query/match")
        self.assertIs(True, body["join_namesakes"])
        joined = [c["text"] for c in out if c["text"].startswith("Linked by name")]
        self.assertEqual(["Linked by name: the records of these people from different documents"
                          " were joined only by the same name; no birth date or ID number "
                          "confirms it: Kovács János (3)."], joined)
        self.assertIn("Kovács János (3)", r.info()["caveat"])
        # The merge queue says nothing about joined records.
        self.assertFalse([p for p, _ in graph.calls if p == "/review/list"])
        graph = Joined()
        graph.empty = True
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English",
                             name_join=True)
        r.run(call)
        self.assertIn("3 names in the documents you may see", r.info()["caveat"])
        # Off: the graph is asked plainly.
        graph = Joined()
        orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True).run(call)
        self.assertNotIn("join_namesakes", next(b for p, b in graph.calls
                                                if p == "/query/match"))

    def test_name_join_is_reported_only_where_it_changes_the_answer(self):
        joined_kj = dict(KJ1, joined=["a", "b"])

        class Rows(FakeGraph):
            row_node = None

            def post(self, path, body):
                if path == "/query/aggregate":
                    self.calls.append((path, body))
                    return {"rows": [{"key": "k", "label": "Kovács János", "count": 2,
                                      "distinct": 1, "node": self.row_node,
                                      "nodes": [NE, joined_kj], "samples": [EDGES[0]]}],
                            "documents": DOC}
                return super().post(path, body)

        def caveat(group, row_node=None):
            graph = Rows()
            graph.row_node = row_node
            r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English",
                                 name_join=True)
            r.run([{"tool": "count", "args": {"relation": "VISITED", "group_by": group}}])
            return r.info().get("caveat") or ""

        self.assertEqual("", caveat("month"))  # a link counts once, joined or not
        self.assertIn("Kovács János (2)", caveat("entity", joined_kj))
        self.assertIn("the counts treat records of the same name", caveat("entity", NE))

    def test_same_named_places_are_told_apart_in_a_note(self):
        cells = [("c1", "102. számú zárka (Kőhegyi Intézet)", 5),
                 ("c2", "102. számú zárka (Lista.xlsx)", 6), ("c3", "Kovács János (x)", 1)]

        class Cells(FakeGraph):
            def post(self, path, body):
                if path == "/query/aggregate":
                    self.calls.append((path, body))
                    return {"rows": [{"key": k, "label": label, "count": n, "distinct": n,
                                      "node": None, "nodes": [], "samples": []}
                                     for k, label, n in cells], "documents": DOC}
                return super().post(path, body)

        def notes(rows):
            cells[:] = rows
            r = orchestrator.Run(Cells(), {"corpus_ids": ["c"]}, lambda p: True, "English")
            out = r.run([{"tool": "count", "args": {"relation": "VISITED",
                                                     "group_by": "other"}}])
            return [c["text"] for c in out if c["origin"] == "graph-note"]

        texts = notes(list(cells))
        self.assertTrue(any(t.startswith("Same name, different place: 102. számú zárka --")
                            for t in texts), texts)
        self.assertFalse(any("Kovács János" in t and t.startswith("Same name") for t in texts))
        # One qualified variant alone needs no warning.
        self.assertFalse(any(t.startswith("Same name") for t in notes(
            [("c1", "102. számú zárka (Kőhegyi Intézet)", 5)])))

    def test_sequence_lists_only_visible_pairs(self):
        _, contexts, _ = run([{"tool": "sequence", "args": {
            "first": "VISITED", "then": "VISITED", "within_days": 300}}])
        note = contexts[0]["text"]
        self.assertIn("meglátogatta után meglátogatta, 300 napon belül", note)
        self.assertIn("- Nagy Éva: meglátogatta Kovács János (2025-03-13) -> "
                      "meglátogatta Kovács János (2026-01-02), 295 nappal később", note)
        self.assertTrue(all("Titkos" not in c["text"] for c in contexts))

    def test_orchestrate_replans_with_results(self):
        graph = FakeGraph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "English")
        first = {"action": "tools", "more": True, "search": "",
                 "calls": [{"tool": "most_connected", "args": {"kind": "person"}}]}
        seen = []

        def replan(results):
            seen.append(results)
            return {"action": "tools", "more": True, "search": "",
                    "calls": [{"tool": "timeline", "args": {"entity": "Nagy Éva"}}]}

        contexts, info = orchestrator.orchestrate(r, first, replan, max_rounds=2)
        self.assertEqual(1, len(seen))  # the last round does not replan
        self.assertIn("most_connected", seen[0])
        self.assertIn("Kovács János", seen[0])
        self.assertEqual([1, 2], [c["round"] for c in info["calls"]])
        self.assertTrue(any("2025-03-13" in c["text"] for c in contexts))
        self.assertEqual("max_rounds", info["stop"])
        r2 = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True, "English")
        _, info = orchestrator.orchestrate(r2, first, lambda results: {"action": "done"})
        self.assertEqual(1, len(info["calls"]))
        self.assertEqual("done", info["stop"])

    def test_repeated_calls_end_the_rounds_and_rankings_reach_the_planner(self):
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True, "English")
        first = {"action": "tools", "more": True, "search": "",
                 "calls": [{"tool": "count", "args": {"relation": "VISITED",
                                                      "group_by": "entity"}}]}
        seen = []

        def replan(results):
            seen.append(results)
            return first

        _, info = orchestrator.orchestrate(r, first, replan, max_rounds=3)
        self.assertEqual(1, len(seen))
        self.assertEqual(1, len(info["calls"]))
        self.assertEqual("repeat", info["stop"])
        self.assertIn("1. Nagy Éva -- 2 links", seen[0])


def person(nid, label, subtype="", attrs=()):
    return {"id": nid, "label": label, "type": "person", "subtype": subtype,
            "aliases": [label], "documents": ["d1"], "mentions": 1,
            "attributes": [{"name": n, "value": v, "doc_id": d, "page": 2} for n, v, d in attrs]}


def thing(nid, label, typ, subtype):
    return {"id": nid, "label": label, "type": typ, "subtype": subtype, "aliases": [label],
            "documents": ["d1"], "mentions": 1, "attributes": []}


class InvestigationGraph:
    """Sas Tibor's investigation as the graph answers it. d2 is in a folder the
    adapter's policy hides (the graph's ACL copy lags): Kiss Bori, reached only
    through it, must vanish together with Illés Dénes reached only through her."""
    S = person("S", "Sas Tibor", "inmate", [("registry_number", "NY-100", "d1"),
                                            ("registry_number", "NY-999", "d2")])
    K1 = person("K1", "Kende Anna")
    K2 = person("K2", "Kiss Bori")
    I3 = person("I3", "Izsó Csaba", "inmate", [("registry_number", "NY-300", "d1")])
    I4 = person("I4", "Illés Dénes", "inmate")
    M = person("M", "Major Ede", "inmate")
    E = thing("E", "verekedés (2025-03-01)", "event", "incident")
    # An incident linked visibly from Sas Tibor whose other half (to Mohácsi
    # Gréta) rests on the hidden document: both must vanish.
    E2 = thing("E2", "szökés (2025-04-02)", "event", "incident")
    MG = person("MG", "Mohácsi Gréta")
    P = thing("P", "+36 30 111 1111", "identifier", "phone")
    # Held by Kiss Bori only, on a visible document: gone with her.
    P2 = thing("P2", "+36 20 222 2222", "identifier", "phone")
    A = thing("A", "Fő utca 5.", "place", "address")
    MAIL = thing("X", "kende@example.hu", "identifier", "email")

    def __init__(self, truncated=False):
        self.calls = []
        self.truncated = truncated

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/profile/get":
            return {"profile": {
                "relation_types": [
                    {"id": "RELATIVE_OF", "label": {"en": "Relative of", "hu": "Rokona"},
                     "synonyms": ["kapcsolattartó"]},
                    {"id": "INVOLVED_IN", "label": {"en": "Involved in", "hu": "Érintett"}},
                    {"id": "USES", "label": {"en": "Uses", "hu": "Használja"}},
                    {"id": "RELATED_TO", "label": {"en": "Related to"}}],
                "entity_subtypes": [{"id": "inmate", "type": "person",
                                     "label": {"en": "Inmate", "hu": "Fogvatartott"}}]}}
        if path == "/query/find":
            return {"entities": [self.S] if "sas" in orchestrator.fold(body["text"]) else [],
                    "documents": {}}
        if path == "/review/list":
            return {"review": [], "total": 0}
        if path == "/query/investigate":
            def via(frm, eid, to, typ="RELATIVE_OF", doc="d1", through=None, doc2=None):
                link = {"from": frm, "edge": edge(eid, frm, through["id"] if through else to,
                                                  typ, doc=doc)}
                if through:
                    link.update(through=through, edge2=edge(eid + "b", through["id"], to,
                                                            typ, doc=doc2 or doc))
                return link
            r1 = via("S", "r1", "K1")
            # One link stated in a visible and in a hidden document.
            r1["edge"]["evidence"].append({"doc_id": "d2", "page": 9, "quote": "titok"})
            rows = [
                {"level": 0, "node": self.S, "via": [], "held": []},
                {"level": 1, "node": self.K1, "via": [r1], "held": [
                    {"node": self.P, "edge": edge("u1", "K1", "P", "USES")},
                    {"node": self.A, "edge": edge("h1", "K1", "A", "RESIDES_AT")},
                    {"node": self.MAIL, "edge": edge("m1", "K1", "X", "USES", doc="d2")}]},
                {"level": 1, "node": self.K2, "via": [via("S", "r2", "K2", doc="d2")],
                 "held": [{"node": self.P2, "edge": edge("u2", "K2", "P2", "USES")}]},
                {"level": 1, "node": self.M, "via": [via("S", "x1", "M", "INVOLVED_IN",
                                                         through=self.E)], "held": []},
                {"level": 1, "node": self.MG, "via": [via("S", "x2", "MG", "INVOLVED_IN",
                                                          through=self.E2, doc2="d2")],
                 "held": []},
                {"level": 2, "node": self.I3, "via": [via("K2", "r5", "I3"),
                                                      via("K1", "r4", "I3")],
                 "held": []},
                {"level": 2, "node": self.I4, "via": [via("K2", "r7", "I4")], "held": []}]
            return {"rows": rows, "truncated": self.truncated, "levels": 2,
                    "documents": DOC}
        raise AssertionError(path)


class InvestigateTest(unittest.TestCase):
    CONFIG = {"relations": ["RELATIVE_OF"], "via": ["INVOLVED_IN"], "branch": 10,
              "max_rows": 80, "answer_rows": 80}

    def run_investigation(self, graph=None, message="Sas Tibor kapcsolattartói", **kw):
        graph = graph or InvestigationGraph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                             lambda p: "/hr/" not in p, "Hungarian",
                             message=message, investigate=kw.pop("config", self.CONFIG), **kw)
        out = r.run([{"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 2}}])
        return r, out, graph

    def test_one_row_per_person_reached_with_role_identifiers_and_path(self):
        r, out, graph = self.run_investigation()
        texts = [c["text"] for c in out]
        rows = [c for c in out if c["text"].startswith("Vizsgálat,")]
        self.assertEqual(["Sas Tibor", "Kende Anna", "Major Ede", "Izsó Csaba"],
                         [c["text"].split(": ", 1)[1].split(" -- ")[0] for c in rows])
        self.assertEqual(
            "Vizsgálat, 1. szint: Kende Anna -- szerep: Személy; telefon: +36 30 111 1111; "
            "lakcím: Fő utca 5. -- kapcsolódás útja: Sas Tibor \u2014[Rokona / "
            "kapcsolattartó]\u2014 Kende Anna.", rows[1]["text"])
        self.assertIn("szerep: Fogvatartott; Nyilvántartási szám: NY-100 -- kapcsolódás "
                      "útja: kiindulópont.", rows[0]["text"])
        self.assertIn("Sas Tibor \u2014[Érintett: verekedés (2025-03-01)]\u2014 Major Ede",
                      rows[2]["text"])
        self.assertIn("Nyilvántartási szám: NY-300", rows[3]["text"])
        # Each row is a citable fact of the document that states its link.
        self.assertEqual(("/storage/drives/ops/a.txt", "graph"),
                         (rows[1]["source_path"], rows[1]["origin"]))
        # The header says what the table covers, ahead of the rows.
        header = next(c for c in out if c["origin"] == "graph-note")
        self.assertLess(out.index(header), out.index(rows[0]))
        self.assertIn("kiindulópont: Sas Tibor; 4 személy, 2 szint", header["text"])
        self.assertIn("Rokona / kapcsolattartó, Érintett (ugyanahhoz", header["text"])
        self.assertIn("a táblázat teljes", header["text"])
        body = graph.calls[-1][1] if graph.calls[-1][0] == "/query/investigate" else \
            next(b for p, b in graph.calls if p == "/query/investigate")
        self.assertEqual((["S"], ["RELATIVE_OF"], ["INVOLVED_IN"], 2, 10, 80),
                         (body["seeds"], body["relations"], body["via_relations"],
                          body["levels"], body["branch"], body["limit"]))
        self.assertNotIn("join_namesakes", body)
        info = r.info()["investigations"][0]
        self.assertEqual(["+36 30 111 1111"], info["rows"][1]["phone"])
        self.assertEqual([0, 1, 1, 2], [row["level"] for row in info["rows"]])
        self.assertTrue(any("NY-100" in t for t in texts))

    def test_what_the_adapter_hides_is_dropped_with_all_reached_through_it(self):
        _, out, _ = self.run_investigation()
        text = "\n".join(c["text"] for c in out)
        for hidden in ("Kiss Bori", "Illés Dénes", "kende@example.hu", "NY-999"):
            self.assertNotIn(hidden, text)
        # Izsó Csaba stays: Kende Anna links him too.
        self.assertIn("Sas Tibor \u2014[Rokona / kapcsolattartó]\u2014 Kende Anna \u2014[Rokona "
                      "/ kapcsolattartó]\u2014 Izsó Csaba", text)
        self.assertTrue(all(c["source_path"] is None or "/hr/" not in c["source_path"]
                            for c in out))

    def test_a_cut_table_says_so_and_namesakes_are_joined_on_request(self):
        r, out, graph = self.run_investigation(InvestigationGraph(truncated=True),
                                               name_join=True)
        header = next(c for c in out if c["origin"] == "graph-note")
        self.assertIn("csonkolva", header["text"])
        self.assertIn("legfeljebb 10 új személy, összesen 80 sor", header["text"])
        # Shown under the answer as well: the model may leave it out.
        self.assertIn("legfeljebb 10 új személy", r.info()["caveat"])
        body = next(b for p, b in graph.calls if p == "/query/investigate")
        self.assertTrue(body["join_namesakes"])

    def test_a_row_says_how_many_people_the_limits_left_out_from_it(self):
        class Cut(InvestigationGraph):
            def post(self, path, body):
                res = super().post(path, body)
                if path == "/query/investigate":
                    res = dict(res, rows=[dict(res["rows"][0], more=3)] + res["rows"][1:])
                return res
        r, out, _ = self.run_investigation(Cut(truncated=True))
        start = next(c for c in out if c["text"].startswith("Vizsgálat, 0."))
        self.assertIn("további 3 kapcsolódó személy a tábla korlátja miatt nem szerepel",
                      start["text"])
        self.assertEqual([3, 0, 0, 0], [row["more"] for row in
                                        r.info()["investigations"][0]["rows"]])

    def test_rows_past_the_answer_share_go_to_the_table_only(self):
        r, out, _ = self.run_investigation(config=dict(self.CONFIG, answer_rows=2))
        rows = [c for c in out if c["text"].startswith("Vizsgálat,")]
        self.assertEqual(["Sas Tibor", "Kende Anna"],
                         [c["text"].split(": ", 1)[1].split(" -- ")[0] for c in rows])
        # The export, the diagram and the summaries keep every row.
        self.assertEqual(4, len(r.info()["investigations"][0]["rows"]))
        self.assertEqual(4, len(r.investigation_graphs[0]["rows"]))
        header = next(c for c in out if c["origin"] == "graph-note")
        self.assertIn("a vizsgálati tábla 2 sorából készült (összesen 4 sor", header["text"])
        self.assertIn("a teljes tábla az Excel-exportban", r.info()["caveat"])
        self.assertNotIn("caveat", self.run_investigation()[0].info())

    def test_the_subgraph_has_the_rows_their_links_and_what_they_hold(self):
        r, _, _ = self.run_investigation()
        [sub] = r.investigation_graphs
        nodes = {n["id"]: n for n in sub["nodes"]}
        edges = {e["id"]: e for e in sub["edges"]}
        # The rows' people, the incident between Sas Tibor and Major Ede, and
        # Kende Anna's visible phone and address.
        self.assertEqual({"S", "K1", "M", "I3", "E", "P", "A"}, set(nodes))
        # Direct links, both halves through the incident, and the held identifiers.
        self.assertEqual({"r1", "r4", "x1", "x1b", "u1", "h1"}, set(edges))
        self.assertEqual(("S", "E", "E", "M"), (edges["x1"]["a"], edges["x1"]["b"],
                                                edges["x1b"]["a"], edges["x1b"]["b"]))
        self.assertTrue(all(e["a"] in nodes and e["b"] in nodes for e in sub["edges"]))
        self.assertEqual({"d1"}, set(sub["documents"]))
        self.assertFalse(sub["truncated"])
        # Each row's level and path: the start is marked, the levels can be drawn.
        self.assertEqual([("S", 0), ("K1", 1), ("M", 1), ("I3", 2)],
                         [(row["id"], row["level"]) for row in sub["rows"]])
        self.assertEqual("Sas Tibor \u2014[Rokona / kapcsolattartó]\u2014 Kende Anna",
                         sub["rows"][1]["path"])
        self.assertNotIn("investigation_graphs", json.dumps(r.info()))
        self.assertNotIn("edges", json.dumps(r.info()["investigations"]))

    def test_the_subgraph_drops_hidden_evidence_and_all_reached_only_through_it(self):
        r, _, _ = self.run_investigation()
        [sub] = r.investigation_graphs
        nodes = {n["id"]: n for n in sub["nodes"]}
        ids = set(nodes) | {e["id"] for e in sub["edges"]}
        # Kiss Bori (hidden link), Illés Dénes and her phone (only through her),
        # the second incident and Mohácsi Gréta (its second half is hidden), Kende
        # Anna's e-mail (hidden), and Kiss Bori's link to Izsó Csaba.
        for hidden in ("K2", "I4", "P2", "u2", "E2", "MG", "x2", "x2b", "X", "m1", "r2",
                       "r5", "r7"):
            self.assertNotIn(hidden, ids)
        blob = json.dumps(sub, ensure_ascii=False)
        for hidden in ("Kiss Bori", "Illés Dénes", "+36 20 222 2222", "szökés", "Mohácsi",
                       "kende@example.hu", "NY-999", "titok", "/hr/", '"d2"'):
            self.assertNotIn(hidden, blob)
        # A link stated in a visible and a hidden document keeps the visible one.
        r1 = next(e for e in sub["edges"] if e["id"] == "r1")
        self.assertEqual(["d1"], [ev["doc_id"] for ev in r1["evidence"]])
        self.assertEqual(["NY-100"], [a["value"] for a in nodes["S"]["attributes"]])

    def test_an_all_visible_subgraph_keeps_every_link(self):
        r = orchestrator.Run(InvestigationGraph(truncated=True), {"corpus_ids": ["c"]},
                             lambda p: True, "Hungarian", investigate=self.CONFIG)
        r.run([{"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 2}}])
        [sub] = r.investigation_graphs
        self.assertTrue(sub["truncated"])
        self.assertEqual({"r1", "r2", "x1", "x1b", "x2", "x2b", "r4", "r5", "r7", "u1", "h1",
                          "m1", "u2"}, {e["id"] for e in sub["edges"]})
        self.assertEqual({"d1", "d2"}, set(sub["documents"]))
        i3 = next(row for row in sub["rows"] if row["id"] == "I3")
        # The "Y": reached from both, the second one named beside the path.
        self.assertEqual((2, ["Kende Anna"]), (i3["level"], i3["also"]))
        self.assertIn("Kiss Bori", i3["path"])

    def test_an_investigation_ends_the_planning_rounds(self):
        r = orchestrator.Run(InvestigationGraph(), {"corpus_ids": ["c"]}, lambda p: True,
                             "Hungarian", investigate=self.CONFIG)
        first = {"action": "tools", "more": True, "search": "", "calls": [
            {"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 3}}]}
        replanned = []
        _, info = orchestrator.orchestrate(r, first, lambda results: replanned.append(1))
        self.assertEqual(([], "investigated"), (replanned, info["stop"]))
        self.assertEqual(1, len(info["investigations"]))
        self.assertEqual(7, info["facts"])  # the table rows are the facts

    def test_a_joined_row_replaces_the_record_the_name_lookup_found(self):
        class Joined(InvestigationGraph):
            def post(self, path, body):
                res = super().post(path, body)
                if path == "/query/investigate":
                    rows = [dict(r) for r in res["rows"]]
                    rows[0]["node"] = dict(self.S, joined=["S", "S2"], documents=["d1", "d3"])
                    res = dict(res, rows=rows)
                return res
        r, _, _ = self.run_investigation(Joined(), name_join=True)
        # The name lookup stored Sas Tibor's own record first; the row is the joined one.
        self.assertEqual(["d1", "d3"], r.nodes["S"]["documents"])
        self.assertEqual(["d1"], r.nodes["K1"]["documents"])

    def test_from_a_number_a_question_about_contacts_goes_two_levels(self):
        class Phone(InvestigationGraph):
            def post(self, path, body):
                if path == "/query/find" and "36" in body["text"]:
                    return {"entities": [self.P], "documents": {}}
                return super().post(path, body)

        def levels(message, start):
            graph = Phone()
            r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "Hungarian",
                                 message=message, investigate=self.CONFIG)
            r.run([{"tool": "investigate", "args": {"start": start, "levels": 1}}])
            body = next(b for p, b in graph.calls if p == "/query/investigate")
            return body["levels"], r.info()["calls"][0]["args"]["levels"]
        number = "+36 30 111 1111"
        self.assertEqual((2, 2), levels("A %s használói mely fogvatartottaknak "
                                        "kapcsolattartói?" % number, number))
        self.assertEqual((1, 1), levels("Kik használják a %s számot?" % number, number))
        # A person's contacts are level 1.
        self.assertEqual((1, 1), levels("Sas Tibor kapcsolattartói", "Sas Tibor"))

    def test_without_a_configuration_the_call_is_skipped_quietly(self):
        r, out, graph = self.run_investigation(config=None)
        self.assertEqual([], out)
        self.assertNotIn("/query/investigate", [p for p, _ in graph.calls])
        self.assertTrue(r.info()["calls"][0]["skipped"])

    def test_configuration_keeps_known_specific_relations_only(self):
        prof = InvestigationGraph().post("/profile/get", {})["profile"]
        cfg = orchestrator.investigate_config(prof, ["RELATIVE_OF", "CONTACT_OF", "RELATED_TO"],
                                              ["INVOLVED_IN"], 99, 9999)
        self.assertEqual({"relations": ["RELATIVE_OF"], "via": ["INVOLVED_IN"], "branch": 50,
                          "max_rows": 500, "answer_rows": 80, "shared_contact": "off"}, cfg)
        self.assertIsNone(orchestrator.investigate_config(prof, ["CONTACT_OF"], ["RELATED_TO"]))
        line = orchestrator.investigate_tool(prof, cfg, "Hungarian")
        self.assertIn("RELATIVE_OF (Rokona) and people sharing a INVOLVED_IN (Érintett)", line)
        self.assertNotIn("shared_contact", line)
        self.assertEqual("", orchestrator.investigate_tool(prof, None))

    def test_the_shared_contact_step_is_asked_for_and_fails_safe(self):
        self.assertEqual(["ask", "ask", "always", "off", "off"],
                         [orchestrator.shared_contact_mode(v)
                          for v in (None, " ", "ALWAYS", "off", "yes")])
        prof = InvestigationGraph().post("/profile/get", {})["profile"]
        holding = dict(prof, relation_types=prof["relation_types"] + [
            {"id": "USES", "label": {"en": "Uses"}, "from": ["person"], "to": ["identifier"],
             "holding": True}])
        cfg = orchestrator.investigate_config(holding, ["RELATIVE_OF"], [], shared_contact="ask")
        self.assertEqual("ask", cfg["shared_contact"])
        line = orchestrator.investigate_tool(holding, cfg)
        self.assertIn("shared_contact: true only when", line)
        self.assertTrue(line.endswith("\n"))
        # Without a holding relation there is nothing to share.
        self.assertEqual("off", orchestrator.investigate_config(
            prof, ["RELATIVE_OF"], [], shared_contact="always")["shared_contact"])
        p = orchestrator.parse_plan(json.dumps({"action": "tools", "calls": [
            {"tool": "investigate", "args": {"start": "NY-1", "shared_contact": True}},
            {"tool": "investigate", "args": {"start": "NY-2", "shared_contact": "yes"}}]}))
        self.assertEqual([True, None], [c["args"].get("shared_contact") for c in p["calls"]])

    def test_the_planner_gets_the_tool_only_when_offered_and_args_are_cleaned(self):
        p = orchestrator.parse_plan(json.dumps({"action": "tools", "calls": [
            {"tool": "investigate", "args": {"start": "NY-100", "levels": "3"}},
            {"tool": "investigate", "args": {"start": {"name": "Sas Tibor"}, "levels": 9}},
            {"tool": "investigate", "args": {"entity": "+36 30 111 1111"}},
            {"tool": "investigate", "args": {"levels": 2}}]}))
        self.assertEqual([{"start": "NY-100", "levels": 3}, {"start": "Sas Tibor", "levels": 4},
                          {"start": "+36 30 111 1111", "levels": 2}],
                         [c["args"] for c in p["calls"]])
        seen = []

        def fake_chat(system, user, **kw):
            seen.append(system)
            return '{"action": "chat"}', None, None
        with patch.object(llm, "GENERATE", "on"), patch.object(llm, "_chat", fake_chat):
            orchestrator.plan("Ki?", [], "Hungarian", "V", investigate="- investigate {start}\n")
            orchestrator.plan("Ki?", [], "Hungarian", "V")
        self.assertIn("- investigate {start}", seen[0])
        self.assertNotIn("investigate", seen[1])
        self.assertNotIn("{investigate}", seen[1])
        # With the investigation offered, the contact chain is no longer taught
        # as a find_pattern example; without it, it still is.
        self.assertNotIn("share a named person's contacts", seen[0])
        self.assertIn("is ONE investigate call", seen[0])
        self.assertIn("share a named person's contacts", seen[1])
        self.assertNotIn("{person_chain}", seen[0] + seen[1])
        self.assertNotIn("{chain_rule}", seen[0] + seen[1])


class PreferInvestigationTest(unittest.TestCase):
    """BV P-1.2.2: the planner may still plan a person's contact chain as
    find_pattern calls, one per level; they run as one investigation."""
    CONFIG = InvestigateTest.CONFIG

    def run_plan(self, calls, config=CONFIG):
        graph = InvestigationGraph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                             lambda p: "/hr/" not in p, "Hungarian",
                             message="Sas Tibor kapcsolattartói", investigate=config)
        r.run(calls)
        return r, graph

    @staticmethod
    def pattern(start, *relations, **extra):
        return {"tool": "find_pattern", "args": dict(
            {"start": start, "steps": [{"relation": rel, "kind": "person"}
                                       for rel in relations]}, **extra)}

    def test_contact_chains_per_level_become_one_investigation(self):
        r, graph = self.run_plan([
            self.pattern({"name": "Sas Tibor"}, "RELATIVE_OF"),
            self.pattern({"name": "Sas Tibor"}, "RELATIVE_OF", "kapcsolattartó"),
            self.pattern({"kind": "inmate", "name": "Sas Tibor"}, "RELATIVE_OF",
                         "INVOLVED_IN", "INVOLVED_IN")])
        info = r.info()
        self.assertEqual([("investigate", {"start": "Sas Tibor", "levels": 2},
                           "find_pattern")],
                         [(c["tool"], c["args"], c.get("rewritten")) for c in info["calls"]])
        self.assertEqual(1, [p for p, _ in graph.calls].count("/query/investigate"))
        self.assertNotIn("/query/match", [p for p, _ in graph.calls])
        self.assertEqual(1, len(info["investigations"]))

    def test_a_planned_investigation_absorbs_the_chains_of_its_start(self):
        r, _ = self.run_plan([
            {"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 1}},
            self.pattern({"name": "sas tibor"}, "RELATIVE_OF", "RELATIVE_OF", "RELATIVE_OF")])
        self.assertEqual([("investigate", {"start": "Sas Tibor", "levels": 3})],
                         [(c["tool"], c["args"]) for c in r.info()["calls"]])

    def test_other_chains_stay_as_planned(self):
        keep = [
            # an identifier held through a holding link (BV 2.x: not rewritten)
            self.pattern({"name": "+36 30 111 1111"}, "USES", "RELATIVE_OF"),
            # a kind, not a named start
            self.pattern({"kind": "inmate"}, "RELATIVE_OF"),
            self.pattern({"name": "Fogvatartott"}, "RELATIVE_OF"),
            # a named end, a period, a chain ending on the incident, a generic link
            {"tool": "find_pattern", "args": {"start": {"name": "Sas Tibor"}, "steps": [
                {"relation": "RELATIVE_OF", "name": "Kende Anna"}]}},
            self.pattern({"name": "Sas Tibor"}, "RELATIVE_OF", **{"from": "2025"}),
            self.pattern({"name": "Sas Tibor"}, "INVOLVED_IN"),
            self.pattern({"name": "Sas Tibor"}, "RELATED_TO"),
            self.pattern({"name": "Sas Tibor"}, "VISITED")]
        r = orchestrator.Run(InvestigationGraph(), {"corpus_ids": ["c"]}, lambda p: True,
                             "Hungarian", investigate=self.CONFIG)
        self.assertEqual(keep, r.prefer_investigation(keep))
        # Without the investigation tool nothing changes.
        r = orchestrator.Run(InvestigationGraph(), {"corpus_ids": ["c"]}, lambda p: True)
        chain = [self.pattern({"name": "Sas Tibor"}, "RELATIVE_OF")]
        self.assertEqual(chain, r.prefer_investigation(chain))

    def test_levels_are_capped(self):
        r = orchestrator.Run(InvestigationGraph(), {"corpus_ids": ["c"]}, lambda p: True,
                             "Hungarian", investigate=self.CONFIG)
        [call] = r.prefer_investigation([self.pattern({"name": "Sas Tibor"}, *["RELATIVE_OF"] * 3,
                                                      "INVOLVED_IN", "INVOLVED_IN",
                                                      "RELATIVE_OF")])
        self.assertEqual({"start": "Sas Tibor", "levels": 4}, call["args"])


class DocumentRefsTest(unittest.TestCase):
    """A report's file number (graph document metadata) goes with the facts it backs."""

    class Graph(InvestigationGraph):
        def post(self, path, body):
            res = super().post(path, body)
            if path == "/profile/get":
                res["profile"]["identifier_patterns"] = [
                    {"id": "case_number", "subtype": "case_number",
                     "label": {"en": "Case or file number", "hu": "Ügy- vagy iktatószám"}}]
            elif "documents" in res and res["documents"]:
                docs = json.loads(json.dumps(res["documents"]))
                if body.get("doc_refs") == ["case_number"]:
                    docs["d1"]["refs"] = {"case_number": ["J-2025/0001", "J-2024/0099"],
                                          "phone": ["+36 1"]}
                res = dict(res, documents=docs)
            return res

    def test_rows_carry_the_file_number_when_asked(self):
        graph = self.Graph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: "/hr/" not in p,
                             "Hungarian", investigate=InvestigateTest.CONFIG,
                             doc_refs=["case_number"])
        out = r.run([{"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 1}}])
        rows = [c["text"] for c in out if c["text"].startswith("Vizsgálat,")]
        self.assertTrue(rows)
        self.assertTrue(all(t.endswith(" [Ügy- vagy iktatószám: J-2025/0001, J-2024/0099]")
                            for t in rows), rows)
        body = next(b for p, b in graph.calls if p == "/query/investigate")
        self.assertEqual(["case_number"], body["doc_refs"])

    def test_without_the_setting_nothing_is_asked_or_shown(self):
        graph = self.Graph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"]}, lambda p: True, "Hungarian",
                             investigate=InvestigateTest.CONFIG)
        out = r.run([{"tool": "investigate", "args": {"start": "Sas Tibor", "levels": 1}}])
        self.assertNotIn("iktatószám", json.dumps(out, ensure_ascii=False))
        body = next(b for p, b in graph.calls if p == "/query/investigate")
        self.assertNotIn("doc_refs", body)

    def test_a_fact_names_the_file_number_before_its_quote(self):
        r = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c"]}, lambda p: True, "English",
                             doc_refs=["case_number"])
        r._profile = {"identifier_patterns": [], "entity_subtypes": [
            {"id": "case_number", "type": "identifier", "label": {"en": "Case number"}}],
            "relation_types": [{"id": "VISITED", "label": {"en": "visited"}}]}
        r.documents = {"d1": dict(DOC["d1"], refs={"case_number": ["J-2025/0001"]})}
        r.nodes = {n["id"]: n for n in NODES}
        r.edge_fact(EDGES[0])
        self.assertEqual('Nagy Éva -- visited -- Kovács János (2025-03-13). '
                         '[Case number: J-2025/0001] "Nagy Éva meglátogatta"',
                         r.contexts[0]["text"])


class BvGraph:
    """BV test 7 (B1, B2) in small: two inmates named Balogh Ákos with different
    registry numbers, the sister of the first and his cellmate, two contacts
    sharing an address, and an institution an ODIN count is narrowed to."""
    BA1 = person("BA1", "Balogh Ákos", "inmate", [("registry_number", "G898358", "d1")])
    BA2 = person("BA2", "Balogh Ákos", "inmate", [("registry_number", "G111111", "d1")])
    BH = person("BH", "Balogh Henrietta", "contact")
    SZM = person("SZM", "Szűcs Márton", "inmate")
    FR = person("FR", "Fodor Rita", "contact")
    KB = person("KB", "Kun Barnabás", "inmate")
    INST = thing("I1", "Kőhegyi Intézet", "place", "institution")
    CELL = thing("C214", "214", "place", "cell")
    ADDR = thing("A1", "Fő utca 1.", "place", "address")
    NODES = [BA1, BA2, BH, SZM, FR, KB, INST, CELL, ADDR]
    EDGES = [edge("c1", "BH", "BA1", "CONTACT_OF", "2025-01-01", quote="testvére"),
             edge("c2", "FR", "SZM", "CONTACT_OF", "2025-02-01", quote="élettársa"),
             edge("c3", "FR", "KB", "CONTACT_OF", "2025-03-01", quote="ismerős"),
             edge("c4", "BA2", "KB", "CONTACT_OF", "2025-04-01", quote="ismerős"),
             edge("p1", "BA1", "C214", "PLACED_IN", "2026-11-01", quote="214"),
             edge("h1", "BH", "A1", "RESIDES_AT", quote="Fő utca 1."),
             edge("h2", "FR", "A1", "RESIDES_AT", quote="Fő utca 1.")]
    PROFILE = {
        "relation_types": [
            {"id": "CONTACT_OF", "label": {"en": "Approved contact of", "hu": "Kapcsolattartója"}},
            {"id": "PLACED_IN", "label": {"en": "Placed in", "hu": "Elhelyezve"},
             "presence": True},
            {"id": "INVOLVED_IN", "label": {"en": "Involved in", "hu": "Érintett"},
             "presence": True},
            {"id": "RESIDES_AT", "label": {"en": "Address", "hu": "Lakcíme"}, "holding": True}],
        "entity_subtypes": [
            {"id": "inmate", "type": "person", "label": {"hu": "Fogvatartott"}},
            {"id": "contact", "type": "person", "label": {"hu": "Kapcsolattartó"}},
            {"id": "institution", "type": "place", "label": {"en": "Institution",
                                                             "hu": "Intézet"}},
            {"id": "address", "type": "place", "label": {"hu": "Cím"}},
            {"id": "odin_entry", "type": "event", "label": {"hu": "ODIN-bejegyzés"}}],
        "structured_sources": [{
            "id": "odin", "codelists": {"intezet": {"01": "Kőhegyi Intézet",
                                                    "02": "Nyírvölgyi Intézet"}},
            "entities": [{"ref": "entry", "type": "event", "subtype": "odin_entry"},
                         {"ref": "institution", "type": "place", "subtype": "institution",
                          "codelist": "intezet"}]}]}

    def __init__(self):
        self.calls = []

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/profile/get":
            return {"profile": self.PROFILE}
        if path == "/review/list":
            return {"review": [], "total": 0}
        if path == "/query/find":
            text = orchestrator.fold(body["text"])
            hits = [n for n in self.NODES if orchestrator.fold(n["label"]).startswith(text)]
            return {"entities": hits, "documents": DOC}
        if path == "/query/mentioned":
            return {"entities": [], "documents": {}}
        if path == "/query/neighborhood":
            return {"nodes": self.NODES, "documents": DOC,
                    "edges": [e for e in self.EDGES if body["id"] in (e["a"], e["b"])]}
        if path == "/query/copresence":
            together = {"other": self.SZM, "place": self.CELL, "from": "2026-11-05",
                        "to": "2026-11-17",
                        "evidence": [{"doc_id": "d1", "page": 1, "quote": "214. zárka"}]}
            return {"copresence": [together] if body["id"] == "BA1" else [],
                    "documents": DOC}
        if path == "/query/aggregate":
            ids = (body.get("focus") or {}).get("ids") or []
            if ids:
                links = {i: [e for e in self.EDGES if i in (e["a"], e["b"])
                             and e["type"] == "CONTACT_OF"] for i in ids}
                return {"rows": [{"key": i, "label": "x", "count": len(links[i]),
                                  "distinct": len(links[i]), "entities": 1, "samples": [],
                                  "nodes": []} for i in ids if links[i]], "documents": {}}
            return {"rows": [{"key": "2026-11", "label": "2026-11", "count": 7, "distinct": 7,
                              "entities": 4, "samples": [], "nodes": []}], "documents": {}}
        if path == "/query/shared":
            if "place" not in body.get("types", ["identifier"]):
                return {"shared": [], "documents": {}}
            return {"shared": [{"identifier": self.ADDR, "holders": [
                {"node": self.BH, "edges": [self.EDGES[5]]},
                {"node": self.FR, "edges": [self.EDGES[6]]}]}], "documents": DOC}
        raise AssertionError(path)


class BvTest7Test(unittest.TestCase):
    """Matrix BV test 7: B1 (counts over the whole register, no general claim from a
    partial result) and B2 (a person identified by number, every kind of link)."""

    def run_bv(self, calls, message="", investigate=None):
        graph = BvGraph()
        r = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None},
                             lambda p: "/hr/" not in p, "Hungarian", message=message,
                             investigate=investigate)
        out = r.run(calls)
        return r, [c["text"] for c in out], graph

    def test_odin_entries_of_one_institution_by_its_code(self):
        count = {"relation": "INVOLVED_IN", "kind": "odin_entry", "group_by": "month",
                 "from": "2026-11", "to": "2026-11"}
        for args, message in ((dict(count, **{"in": "01"}), "ODIN 01 november"),
                              (count, "Hány ODIN-esemény volt novemberben a 01-es "
                                      "intézetben?")):
            _, texts, graph = self.run_bv([{"tool": "count", "args": args}], message)
            body = next(b for p, b in graph.calls if p == "/query/aggregate")
            self.assertEqual(["I1"], body["within"])
            note = next(t for t in texts if t.startswith("Gráf-számlálás"))
            self.assertIn("1. 2026-11 -- ODIN-bejegyzés: 4 különböző (7 kapcsolat)", note)
            self.assertIn("Kőhegyi Intézet", note)
        # A code no source knows narrows to nothing: the count is not run over everyone.
        _, texts, graph = self.run_bv([{"tool": "count", "args": dict(count, **{"in": "99"})}])
        self.assertNotIn("/query/aggregate", [p for p, _ in graph.calls])

    def test_a_person_named_by_registry_number_with_every_kind_of_link(self):
        r, texts, graph = self.run_bv(
            [{"tool": "relations", "args": {"entity": "Balogh Ákos"}}],
            "Kikkel áll kapcsolatban Balogh Ákos (G898358)?")
        asked = [b["id"] for p, b in graph.calls if p == "/query/neighborhood"]
        self.assertEqual(["BA1"], asked)
        joined = "\n".join(texts)
        self.assertIn("Balogh Henrietta -- Kapcsolattartója -- Balogh Ákos", joined)
        # The cellmate is no direct link, but one of his relations all the same.
        self.assertIn("Balogh Ákos, Szűcs Márton egyszerre itt: 214 (2026-11-05 - 2026-11-17)",
                      joined)
        self.assertIn("az üzenetben megadott számú (G898358) a keresett", joined)
        self.assertNotIn("Kun Barnabás", joined)

    def test_namesakes_are_told_apart_and_counted_per_record(self):
        _, texts, _ = self.run_bv([{"tool": "relations", "args": {"entity": "Balogh Ákos"}}],
                                  "Kikkel áll kapcsolatban Balogh Ákos?")
        joined = "\n".join(texts)
        self.assertIn("Balogh Henrietta -- Kapcsolattartója -- Balogh Ákos (G898358)", joined)
        self.assertIn("Balogh Ákos (G111111) -- Kapcsolattartója -- Kun Barnabás", joined)
        counts = next(t for t in texts if "a teljes nyilvántartásból" in t)
        self.assertIn("- Balogh Ákos (G898358): 1 különböző kapcsolódó személy", counts)
        self.assertIn("- Balogh Ákos (G111111): 1 különböző kapcsolódó személy", counts)
        self.assertNotIn("Azonos név, különböző hely", joined)

    def test_a_shared_address_with_whose_contacts_its_holders_are(self):
        cfg = {"relations": ["CONTACT_OF"], "via": [], "branch": 10, "max_rows": 80,
               "answer_rows": 80}
        _, texts, graph = self.run_bv([{"tool": "shared_identifiers",
                                        "args": {"kind": "address"}}],
                                      "Kiknek közös a lakcíme?", investigate=cfg)
        body = next(b for p, b in graph.calls if p == "/query/shared")
        self.assertEqual((["place"], ["address"]), (body["types"], body["subtypes"]))
        joined = "\n".join(texts)
        for fact in ("Fodor Rita -- Kapcsolattartója -- Szűcs Márton",
                     "Fodor Rita -- Kapcsolattartója -- Kun Barnabás",
                     "Balogh Henrietta -- Kapcsolattartója -- Balogh Ákos"):
            self.assertIn(fact, joined)

    def test_a_partial_result_says_so_and_a_general_claim_from_it_is_flagged(self):
        r, out, _ = InvestigateTest().run_investigation(
            config=dict(InvestigateTest.CONFIG, answer_rows=2))
        info = r.info()
        self.assertTrue(info["partial"])
        self.assertTrue(any(c["text"].startswith("Gráfkeresés: a fenti gráf-eredmény "
                                                 "részleges") for c in out))
        answer = "Mindegyik Fodor Rita csak egyhez kapcsolódik [#3]."
        note = orchestrator.partial_claim_note(answer, info, "Hungarian")
        self.assertIn("(„Mindegyik, csak egyhez”)", note)
        self.assertIsNone(orchestrator.partial_claim_note(answer, {}, "Hungarian"))
        self.assertIsNone(orchestrator.partial_claim_note("Kovács a legtöbb [#1].", info,
                                                          "Hungarian"))
        self.assertEqual(["None of them"], orchestrator.universal_claims(
            "None of them is linked to two inmates.", "English"))


class KkvShipmentGraph:
    """Matrix KKV test (.46, X5) in small: the shipments of a CSV uploaded as a
    document; the route is a place the rows name. The month row is what the graph
    gives for TRK-455 driven twice on the route (graph_service analytics_test)."""
    ROUTE = thing("R1", "Budapest - Szeged", "place", "")
    PROFILE = {
        "relation_types": [{"id": "USES", "label": {"en": "Uses", "hu": "Használja"}}],
        "entity_subtypes": [
            {"id": "license_plate", "type": "identifier", "label": {"hu": "Rendszám"}},
            {"id": "reference", "type": "identifier", "label": {"hu": "Hivatkozási szám"}}]}

    def __init__(self, row):
        self.row, self.calls = row, []

    def post(self, path, body):
        self.calls.append((path, body))
        if path == "/profile/get":
            return {"profile": self.PROFILE}
        if path == "/review/list":
            return {"review": [], "total": 0}
        if path == "/query/find":
            text = orchestrator.fold(body["text"])
            hit = text in orchestrator.fold(self.ROUTE["label"])
            return {"entities": [self.ROUTE] if hit else [], "documents": DOC}
        if path == "/query/aggregate":
            return {"rows": [dict(self.row, key="2026-11", label="2026-11", samples=[],
                                  nodes=[])], "documents": {}}
        raise AssertionError(path)


class KkvShipmentCountTest(unittest.TestCase):
    """Matrix KKV test (.46, X5): "Hány kiszállított fuvar volt Budapest - Szeged
    útvonalon 2026 novemberében?" is 6; the count by plate said "5 különböző" and
    the answer took the second trip of TRK-455 for a duplicate."""
    CALL = {"tool": "count", "args": {"relation": "USES", "kind": "license_plate",
                                      "in": "Budapest - Szeged", "group_by": "month",
                                      "from": "2026-11", "to": "2026-11"}}

    def note(self, row):
        graph = KkvShipmentGraph(row)
        r = orchestrator.Run(graph, {"corpus_ids": ["c"], "access": None}, lambda p: True,
                             "Hungarian", message="Hány kiszállított fuvar volt Budapest - "
                                                  "Szeged útvonalon 2026 novemberében?")
        texts = [c["text"] for c in r.run([self.CALL])]
        body = next(b for p, b in graph.calls if p == "/query/aggregate")
        self.assertEqual(["R1"], body["within"])
        return next(t for t in texts if t.startswith("Gráf-számlálás"))

    def test_a_plate_used_on_two_days_counts_twice(self):
        note = self.note({"count": 6, "distinct": 6, "entities": 5, "occurrences": 6})
        self.assertIn("1. 2026-11 -- Rendszám: 5 különböző, összesen 6 alkalommal "
                      "(6 kapcsolat", note)
        self.assertNotIn("Rendszám: 5 különböző (6 kapcsolat)", note)
        self.assertIn("Budapest - Szeged", note)

    def test_one_occurrence_each_keeps_the_short_line(self):
        note = self.note({"count": 12, "distinct": 12, "entities": 6, "occurrences": 6})
        self.assertIn("1. 2026-11 -- Rendszám: 6 különböző (12 kapcsolat)", note)


class InternalIdTest(unittest.TestCase):
    """Matrix KKV (.50, M2-1): two orders were named in the answer by a hash
    ("4de88373..."): the graph labels a node no visible document names by its id,
    and a fact names a node it did not return by its id."""
    ORDER = {"id": "event:4de88373abcd:t0.3.0", "label": "event:4de88373abcd:t0.3.0",
             "type": "event", "subtype": "", "aliases": [], "documents": [], "mentions": 0,
             "attributes": []}

    def graph(self):
        graph = FakeGraph()
        post = graph.post

        def fake(path, body):
            if path in ("/query/neighborhood", "/query/path"):
                edges = [edge("o1", "p4", self.ORDER["id"], typ="INVOLVED_IN"),
                         edge("o2", "p4", "person:4de88373abcd1234", typ="INVOLVED_IN"),
                         edge("o3", "p4", "id:phone:+3611", typ="INVOLVED_IN")]
                return {"nodes": [NE, self.ORDER], "edges": edges, "documents": DOC}
            return post(path, body)
        graph.post = fake
        return graph

    def test_a_fact_never_names_an_internal_id(self):
        r = orchestrator.Run(self.graph(), {"corpus_ids": ["c"], "access": None},
                             lambda p: True, "Hungarian")
        texts = [c["text"] for c in r.run([{"tool": "relations",
                                             "args": {"entity": "Nagy Éva"}}])]
        joined = "\n".join(texts)
        self.assertNotIn("4de88373", joined)
        self.assertIn("Nagy Éva -- involved in -- Esemény", joined)
        self.assertIn("Nagy Éva -- involved in -- Személy", joined)
        self.assertIn("Nagy Éva -- involved in -- +3611", joined)

    def test_chat_graph_facts_never_name_an_internal_id(self):
        import graph_context
        graph = self.graph()
        post = graph.post
        graph.post = lambda path, body: (
            {"entities": [NE, KJ1], "documents": DOC} if path == "/query/mentioned"
            else post(path, body))
        out, _ = graph_context.GraphFacts(graph).contexts(
            "Nagy Éva és Kovács János", {"corpus_ids": ["c"]}, lambda p: True, "Hungarian")
        joined = "\n".join(c["text"] for c in out)
        self.assertIn("Nagy Éva", joined)
        self.assertNotIn("4de88373", joined)


if __name__ == "__main__":
    unittest.main()
