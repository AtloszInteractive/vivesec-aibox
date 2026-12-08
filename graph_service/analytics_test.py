"""Patterns, counts and sequences over the visible subgraph."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analytics  # noqa: E402
from graph_store import MemoryGraphStore  # noqa: E402
from model import Document, Entity, Evidence, Mention, Relation  # noqa: E402
from visibility import Scope  # noqa: E402

SECRET = {"restricted": True, "allow": ["user:anna"], "deny": [], "classification": 0}
ANNA = {"principals": ["user:anna"], "clearance": 0, "membership_known": True,
        "default_classification": 0}
BELA = {"principals": ["user:bela"], "clearance": 0, "membership_known": True,
        "default_classification": 0}
INMATE = {"subtypes": ["inmate"]}
VISITOR = {"subtypes": ["visitor"]}


def rel(rid, typ, a, b, start, doc, quote="q"):
    return Relation(rid, typ, a, b, start, None, "", [Evidence(doc, quote)])


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        s = MemoryGraphStore()
        people = [Entity("I1", "person", "inmate", "Kiss Ádám"),
                  Entity("I2", "person", "inmate", "Nagy Béla"),
                  Entity("V1", "person", "visitor", "Szabó Vera"),
                  Entity("C1", "place", "cell", "104. zárka")]
        s.put_document(Document("d1", "c1", "/a/d1.csv"), people,
                       [Mention("m%d" % i, "d1", e.id, e.label) for i, e in enumerate(people)],
                       [rel("v1", "VISITED", "V1", "I1", "2025-03-01", "d1"),
                        rel("v2", "VISITED", "V1", "I2", "2025-04-10", "d1"),
                        rel("p1", "PLACED_IN", "I1", "C1", "2025-01-01", "d1"),
                        rel("p2", "PLACED_IN", "I2", "C1", "2025-02-01", "d1")])
        incident = Entity("E1", "event", "incident", "verekedés")
        s.put_document(Document("d2", "c1", "/a/d2.pdf", acl=SECRET),
                       [Entity("I1", "person", "inmate", "Kiss Ádám"), incident],
                       [Mention("n1", "d2", "I1", "Kiss Ádám"), Mention("n2", "d2", "E1", "verekedés")],
                       [rel("x1", "INVOLVED_IN", "I1", "E1", "2025-03-20", "d2")])
        self.s = s

    def view(self, access):
        return self.s.view(Scope(["c1"], access))

    def test_pattern_visitor_to_inmate_to_cell(self):
        paths = analytics.match(self.view(BELA), VISITOR, [
            {"relations": ["VISITED"], "target": INMATE},
            {"relations": ["PLACED_IN"], "target": {"subtypes": ["cell"]}}])
        self.assertEqual([["V1", "I1", "C1"], ["V1", "I2", "C1"]],
                         [[n["id"] for n in p["nodes"]] for p in paths])
        # Relations match either way round: the inmate side may start the pattern.
        paths = analytics.match(self.view(BELA), {"ids": ["I2"]},
                                [{"relations": ["VISITED"], "target": None}])
        self.assertEqual([["I2", "V1"]], [[n["id"] for n in p["nodes"]] for p in paths])

    def test_counts_by_entity_and_month_with_period(self):
        rows = analytics.aggregate(self.view(BELA), ["VISITED"], VISITOR, INMATE, "focus")
        self.assertEqual([("Szabó Vera", 2, 2)], [(r["label"], r["count"], r["distinct"])
                                                  for r in rows])
        self.assertEqual({"I1", "I2", "V1"}, {n["id"] for n in rows[0]["nodes"]})
        rows = analytics.aggregate(self.view(BELA), ["VISITED"], group_by="month",
                                   date_from="2025-04")
        self.assertEqual([("2025-04", 1)], [(r["key"], r["count"]) for r in rows])
        rows = analytics.aggregate(self.view(ANNA), None, INMATE, None, "relation")
        self.assertEqual({"PLACED_IN": 2, "VISITED": 2, "INVOLVED_IN": 1},
                         {r["key"]: r["count"] for r in rows})
        with self.assertRaises(ValueError):
            analytics.aggregate(self.view(BELA), group_by="salary")

    def test_sequence_respects_window_and_visibility(self):
        args = ({"relations": ["VISITED"]}, {"relations": ["INVOLVED_IN"]})
        pairs = analytics.sequence(self.view(ANNA), *args, within_days=30, focus=INMATE)
        self.assertEqual([("Kiss Ádám", 19)], [(p["focus"]["label"], p["days"]) for p in pairs])
        self.assertEqual([], analytics.sequence(self.view(ANNA), *args, within_days=10,
                                                focus=INMATE))
        self.assertEqual([], analytics.sequence(self.view(BELA), *args, within_days=30,
                                                focus=INMATE))

    def test_either_end_of_a_link_may_be_the_focus(self):
        person = {"types": ["person"]}
        # A visit links two people; the incident is the visited inmate's, not the visitor's.
        pairs = analytics.sequence(self.view(ANNA), {"relations": ["VISITED"]},
                                   {"relations": ["INVOLVED_IN"]}, within_days=30, focus=person)
        self.assertEqual([("Kiss Ádám", 19)], [(p["focus"]["label"], p["days"]) for p in pairs])
        self.assertEqual(["Szabó Vera", "verekedés"], [n["label"] for n in pairs[0]["nodes"]])
        paths = analytics.match(self.view(BELA), person, [
            {"relations": ["VISITED"], "target": person},
            {"relations": ["PLACED_IN"], "target": {"subtypes": ["cell"]}}])
        self.assertEqual([["V1", "I1", "C1"], ["V1", "I2", "C1"]],
                         [[n["id"] for n in p["nodes"]] for p in paths])
        rows = analytics.aggregate(self.view(BELA), ["VISITED"], person, None, "focus")
        self.assertEqual({"Szabó Vera": 2, "Kiss Ádám": 1, "Nagy Béla": 1},
                         {r["label"]: r["count"] for r in rows})
        # Per month a link still counts once.
        rows = analytics.aggregate(self.view(BELA), ["VISITED"], person, None, "month")
        self.assertEqual([("2025-03", 1), ("2025-04", 1)], [(r["key"], r["count"]) for r in rows])

    def test_service_route_validates_and_lists_documents(self):
        import domain_profile
        import service

        state = service.State(self.s, domain_profile.load("bv"))
        body = {"corpus_ids": ["c1"], "access": BELA}
        out = service.run_query(state, "aggregate", dict(
            body, relations=["VISITED"], focus=VISITOR, other=INMATE, group_by="month"))
        self.assertEqual(["2025-03", "2025-04"], [r["key"] for r in out["rows"]])
        self.assertEqual({"d1"}, set(out["documents"]))
        out = service.run_query(state, "sequence", dict(
            body, first={"relations": ["VISITED"]}, then={"relations": ["PLACED_IN"]},
            within_days=400, focus=INMATE))
        self.assertEqual([], out["pairs"])  # placements precede the visits
        for bad in ({"steps": []}, {"steps": [{"relations": "VISITED"}]},
                    {"steps": [{"target": {"types": ["ghost"]}}]},
                    {"steps": [{}], "date_from": "tegnap"}):
            with self.assertRaises(service.HttpError):
                service.run_query(state, "match", dict(body, **bad))


SHIPMENTS = """Fuvarazonosító;Dátum;Útvonal;Sofőr;Rendszám;Státusz
FUV-2026-1101;2026-11-03;Budapest - Szeged;Papp Levente;TRK-455;kiszállítva
FUV-2026-1102;2026-11-05;Budapest - Szeged;Kovács Gábor;MHZ-218;kiszállítva
FUV-2026-1103;2026-11-05;Budapest - Szeged;Tóth Anna;RKL-903;kiszállítva
FUV-2026-1104;2026-11-10;Budapest - Szeged;Papp Levente;TRK-455;kiszállítva
FUV-2026-1105;2026-11-18;Budapest - Szeged;Szabó Márk;NPT-771;kiszállítva
FUV-2026-1106;2026-11-24;Budapest - Szeged;Varga Éva;JKS-330;kiszállítva
FUV-2026-1107;2026-11-12;Budapest - Debrecen;Kovács Gábor;MHZ-218;kiszállítva
FUV-2026-1108;2026-10-28;Budapest - Szeged;Papp Levente;TRK-455;kiszállítva
FUV-2026-1109;2026-11-26;Budapest - Győr;Tóth Anna;RKL-903;törölve"""


def shipment_store():
    """The shipments of an SME as the table mapping reads a CSV uploaded as a
    document: one entity per distinct cell, the driver uses the plate on the
    row's date, each row its own evidence; the route is only named in the row."""
    entities, mentions, rels = {}, [], []

    def ent(eid, typ, sub, label):
        if eid not in entities:
            entities[eid] = Entity(eid, typ, sub, label)
            mentions.append(Mention("m-" + eid, "fuv", eid, label))
        return eid

    for n, line in enumerate(SHIPMENTS.splitlines()[1:]):
        number, date, route, driver, plate, status = line.split(";")
        ent("R:" + route, "place", "", route)
        d = ent("P:" + driver, "person", "", driver)
        p = ent("T:" + plate, "identifier", "license_plate", plate)
        f = ent("F:" + number, "identifier", "reference", number)
        rels.append(Relation("u%d" % n, "USES", d, p, date, None, status,
                             [Evidence("fuv", line, 1, "structured")]))
        rels.append(Relation("t%d" % n, "PARTICIPATED_IN", d, f, date, None, status,
                             [Evidence("fuv", line, 1, "structured")]))
    s = MemoryGraphStore()
    s.put_document(Document("fuv", "c1", "/kkv/fuvarok.csv"), list(entities.values()),
                   mentions, rels)
    return s


class ShipmentCountTest(unittest.TestCase):
    """Matrix KKV test (.46, X5): "how many shipments on the Budapest - Szeged route
    in November 2026" is 6; Papp Levente drove TRK-455 twice on it (11-03, 11-10)
    and two drivers set off on 11-05."""

    def setUp(self):
        self.view = shipment_store().view(Scope(["c1"], BELA))

    def count(self, focus, within=("R:Budapest - Szeged",), relations=("USES",)):
        return analytics.aggregate(self.view, list(relations), focus, None, "month",
                                   "2026-11", "2026-11", within=list(within))

    def test_a_reused_plate_is_one_entity_but_one_occurrence_per_day(self):
        [row] = self.count({"subtypes": ["license_plate"]})
        self.assertEqual(("2026-11", 6, 5, 6),
                         (row["key"], row["count"], row["entities"], row["occurrences"]))
        [row] = self.count({"types": ["person"]})
        self.assertEqual((6, 5, 6), (row["count"], row["entities"], row["occurrences"]))
        # The shipment numbers are one each, whatever links they have.
        [row] = self.count({"subtypes": ["reference"]}, relations=())
        self.assertEqual((6, 6, 6), (row["count"], row["entities"], row["occurrences"]))

    def test_a_route_named_only_in_the_document_row_narrows_the_count(self):
        [row] = self.count({"subtypes": ["license_plate"]}, within=("R:Budapest - Debrecen",))
        self.assertEqual((1, 1), (row["count"], row["occurrences"]))
        # An unknown place, or none at all, still counts nothing.
        self.assertEqual([], self.count({"subtypes": ["license_plate"]}, within=("nobody",)))
        self.assertEqual([], self.count({"subtypes": ["license_plate"]}, within=()))

    def test_an_event_is_one_occurrence_however_many_links_it_has(self):
        s = MemoryGraphStore()
        people = [Entity("A", "person", "", "Kiss Ádám"), Entity("B", "person", "", "Nagy Béla"),
                  Entity("E", "event", "odin_entry", "R-2026/1")]
        s.put_document(Document("d", "c1", "/o.csv"), people,
                       [Mention("m" + e.id, "d", e.id, e.label) for e in people],
                       [rel("i1", "INVOLVED_IN", "A", "E", "2026-11-02", "d"),
                        rel("i2", "INVOLVED_IN", "B", "E", "2026-11-03", "d")])
        [row] = analytics.aggregate(s.view(Scope(["c1"], BELA)), ["INVOLVED_IN"],
                                    {"subtypes": ["odin_entry"]}, None, "month")
        self.assertEqual((2, 1, 1), (row["count"], row["entities"], row["occurrences"]))


if __name__ == "__main__":
    unittest.main()
