"""AK8 over HTTP: a Matrix chat question reaches the structured records of every
room the caller is a member of -- not only the first ("common") -- and never
those of a room it is not a member of. The chat's `drives` may only narrow."""
import unittest
from unittest.mock import patch

import corpus
from store_http_test import StandaloneHttpCase

COMMON = "/storage/drives/common"
DEMO = "/storage/drives/Demo"
SECRET = "/storage/drives/secret"


class FakeGraph:
    """The graph answers /query/records with a register in every room, as if it
    ignored the scope it was sent: the adapter must still keep to its own."""
    enabled = True
    timeout = 30

    def __init__(self):
        self.asked = []

    def post(self, path, body, **_):
        self.asked.append((path, sorted(body.get("corpus_ids") or [])))
        if path != "/query/records":
            return {}
        return {"sources": [
            {"id": "orders_" + room.rsplit("/", 1)[-1].lower(), "title": room, "count": 3,
             "columns": ["Order", "Amount"], "folders": [room]}
            for room in (COMMON, DEMO, SECRET)]}


class RoomScopeHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.graph = FakeGraph()
        service = self.service

        def answer(*_args, req_scope=None, access=None, **_kw):
            sources = service._record_sources(req_scope, access)
            return {"ok": True, "answer": "", "drives": list(req_scope.drive_roots),
                    "records": sorted(s["id"] for s in sources)}

        for name, value in (("GRAPH", self.graph), ("RECORD_TABLE", True),
                            ("APP_MODE", service.APP_ANALYST), ("_answer", answer)):
            patcher = patch.object(service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ask(self, rooms, drives=None):
        body = {"query": "Total amount of the orders?"}
        if drives is not None:
            body["drives"] = drives
        return self.call("POST", "/api/v1/ui/query", body, roles=("reader",),
                         drives=tuple(room + "/" for room in rooms), drive=rooms[0] + "/")

    def test_a_member_sees_the_records_of_every_room_of_theirs(self):
        status, out = self.ask((COMMON, DEMO))
        self.assertEqual(200, status, out)
        self.assertEqual([COMMON, DEMO], out["drives"])
        self.assertEqual(["orders_common", "orders_demo"], out["records"])
        asked = sorted(corpus.corpus_id_of_drive(r) for r in (COMMON, DEMO))
        self.assertEqual([("/query/records", asked)], self.graph.asked)

    def test_the_chosen_room_narrows(self):
        status, out = self.ask((COMMON, DEMO), drives=[DEMO])
        self.assertEqual(200, status, out)
        self.assertEqual(["orders_demo"], out["records"])
        self.assertEqual([("/query/records", [corpus.corpus_id_of_drive(DEMO)])],
                         self.graph.asked)

    def test_a_room_the_caller_is_not_a_member_of_stays_hidden(self):
        status, out = self.ask((COMMON,))
        self.assertEqual(200, status, out)
        self.assertEqual(["orders_common"], out["records"])
        status, out = self.ask((COMMON,), drives=[DEMO])
        self.assertEqual(403, status, out)
        status, out = self.ask((COMMON, DEMO), drives=[SECRET])
        self.assertEqual(403, status, out)
        self.assertNotIn(corpus.corpus_id_of_drive(SECRET),
                         [cid for _, ids in self.graph.asked for cid in ids])


if __name__ == "__main__":
    unittest.main()
