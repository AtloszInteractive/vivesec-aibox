import unittest
from unittest.mock import patch

import cost_margin as cm
import llm
from store_http_test import ROOM, StandaloneHttpCase

QUESTION = ("Mennyi a Fenyvesi Kerámia Kft. novemberi nem számlázott többlete forintban, és "
            "mennyi az ügyfél fedezete?")
HOURS = "/d/konyveles/munkaido_2026-11.csv"
BILLS = "/d/konyveles/szamlak_2026-11.csv"
CONTRACT = "/d/konyveles/szerzodesek.md"

HOUR_HEAD = ["datum", "ugyfel_kod", "munkatars", "feladat", "ora", "szamlazas"]
HOUR_ROWS = [
    ("2026-11-02", "KL-07", "Bodnár Ede", "Könyvelés", "4,0", "átalány"),
    ("2026-11-03", "KL-03", "Bodnár Ede", "Könyvelés", "2,0", "átalány"),
    ("2026-11-05", "KL-07", "Lukács Rita", "Bérszámfejtés", "1,5", "átalány"),
    ("2026-11-09", "KL-07", "Lukács Rita", "Hitelkérelem (cash-flow, mérleg)", "7,5", "nem"),
    ("2026-11-12", "KL-03", "Lukács Rita", "Bevallások", "3,0", "átalány"),
    ("2026-11-20", "KL-07", "Bodnár Ede", "Pályázati elszámolás", "6,0", "nem"),
    ("2026-11-27", "KL-07", "Bodnár Ede", "Könyvelés", "2,5", "átalány"),
]
BILL_HEAD = ["szamlaszam", "ugyfel_kod", "tetel", "netto_huf"]
BILL_ROWS = [("KF-1201", "KL-03", "Havi átalánydíj", "80000"),
             ("KF-1202", "KL-07", "Havi átalánydíj", "150000")]
CONTRACT_TEXT = ("| KL-03 | Somlói Pékség Bt. | 80 000 Ft |\n"
                 "| KL-07 | Fenyvesi Kerámia Kft. | 150 000 Ft |\n"
                 "## Belső önköltség\n"
                 "Átlagos munkatársi önköltség: **9 200 Ft/óra** (bér + járulék + rezsi).\n"
                 "| T-200 | Eseti tanácsadás | 14 000 Ft / óra |")


def table(head, rows, path, split=None):
    """The index's chunks of a CSV: a `Columns:` line, then labelled rows."""
    lines = ["; ".join("%s: %s" % (h, v) for h, v in zip(head, row) if v) for row in rows]
    parts = [lines] if split is None else [lines[:split], lines[split - 1:]]
    return [{"source_path": path, "chunk_id": "%s-%d" % (path, i), "page_number": None,
             "text": "\n".join(["Columns: " + " | ".join(head)] + part)}
            for i, part in enumerate(parts)]


def tables(hours=None, bills=None, truncated=False):
    return [(HOURS, hours or table(HOUR_HEAD, HOUR_ROWS, HOURS, split=4),
             {"source_path": HOURS, "truncated": truncated}),
            (BILLS, bills or table(BILL_HEAD, BILL_ROWS, BILLS), {"source_path": BILLS})]


class PrecomputeTest(unittest.TestCase):
    def test_every_hour_of_the_named_client_costed_and_its_margin(self):
        out = cm.precompute(QUESTION, tables(), [(CONTRACT, CONTRACT_TEXT)])
        info = out["info"]
        # 4,0 + 1,5 + 7,5 + 6,0 + 2,5 = 21,5 hours (the overlap row read once), the
        # unbilled ones too; 21,5 × 9 200 = 197 800; 150 000 − 197 800 = −47 800
        self.assertEqual(list(info["clients"]), ["KL-07"])
        self.assertEqual(info["clients"]["KL-07"],
                         {"hours": 21.5, "cost": 197800.0, "billed": 150000.0,
                          "margin": -47800.0})
        context = out["contexts"][0]
        self.assertEqual((context["source_path"], context["origin"]), (HOURS, cm.ORIGIN))
        text = context["text"]
        self.assertIn("4,0 + 1,5 + 7,5 + 6,0 + 2,5 = 21,5", text)
        self.assertIn("cost = 21,5 × 9 200 = 197 800 Ft", text)
        self.assertIn("margin = 150 000 − 197 800 = \u221247 800 Ft", text)
        self.assertIn("Átlagos munkatársi önköltség: 9 200 Ft/óra", text)
        self.assertNotIn("KL-03", text)
        self.assertEqual(context["margins"], ["\u221247 800 Ft"])

    def test_a_rate_on_a_flattened_table_line_is_quoted_by_its_clause(self):
        # x431: the index gave the contract's markdown as one line, quoted whole
        flat = CONTRACT_TEXT.replace("\n", " ")
        out = cm.precompute(QUESTION, tables(), [(CONTRACT, flat)])
        self.assertEqual(list(out["info"]["clients"]), ["KL-07"])
        self.assertIn("(szerzodesek.md: \"Belső önköltség Átlagos munkatársi önköltség: "
                      "9 200 Ft/óra (bér + járulék + rezsi)\")", out["contexts"][0]["text"])

    def test_the_cost_rate_is_read_from_the_other_files_when_the_passages_lack_it(self):
        out = cm.precompute(QUESTION, tables(), [(CONTRACT, CONTRACT_TEXT.split("##")[0])],
                            lambda: [(CONTRACT, CONTRACT_TEXT)])
        self.assertEqual(out["info"]["rate"], 9200.0)

    def test_without_a_named_client_every_client_is_listed(self):
        out = cm.precompute("Mennyi az ügyfelek fedezete novemberben?", tables(),
                            [(CONTRACT, CONTRACT_TEXT)])
        self.assertEqual(out["info"]["clients"]["KL-03"]["margin"], 80000 - 5 * 9200)
        self.assertEqual(sorted(out["info"]["clients"]), ["KL-03", "KL-07"])

    def test_nothing_is_worked_out_when_unsure(self):
        two_rates = CONTRACT_TEXT + "\nBelső óradíj (önköltség), júliustól: 9 800 Ft/óra"
        two_hours = table(HOUR_HEAD + ["ora_tervezett"], [r + ("3",) for r in HOUR_ROWS], HOURS)
        no_client = table(["datum", "ora"], [(r[0], r[4]) for r in HOUR_ROWS], HOURS)
        cases = {
            "not asked": ("Mennyi a Fenyvesi Kerámia Kft. nem számlázott többlete?",
                          tables(), CONTRACT_TEXT),
            "no rate": (QUESTION, tables(), CONTRACT_TEXT.split("##")[0]),
            "two rates": (QUESTION, tables(), two_rates),
            "two hour columns": (QUESTION, tables(hours=two_hours), CONTRACT_TEXT),
            "no client column": (QUESTION, tables(hours=no_client), CONTRACT_TEXT),
            "indexed in part": (QUESTION, tables(truncated=True), CONTRACT_TEXT),
        }
        for name, (question, given, text) in cases.items():
            with self.subTest(name):
                self.assertIsNone(cm.precompute(question, given, [(CONTRACT, text)]))

    def test_the_margin_is_left_out_without_one_sure_invoice_table(self):
        dated = table(["datum"] + BILL_HEAD, [("2026-12-01",) + r for r in BILL_ROWS], BILLS)
        second = (BILLS + "2", table(BILL_HEAD, BILL_ROWS, BILLS + "2"), {})
        for name, given in (("another month", tables(bills=dated)),
                            ("two invoice tables", tables() + [second])):
            with self.subTest(name):
                out = cm.precompute(QUESTION, given, [(CONTRACT, CONTRACT_TEXT)])
                self.assertEqual(out["info"]["clients"]["KL-07"],
                                 {"hours": 21.5, "cost": 197800.0})
                self.assertNotIn("margin =", out["contexts"][0]["text"])

    def test_asks_in_the_four_languages(self):
        for question in ("Mennyi a fedezet?", "What is the client's margin?",
                         "Wie hoch ist der Deckungsbeitrag?", "Hvad er dækningsbidraget?",
                         "Mekkora az önköltség?"):
            self.assertTrue(cm.asks(question), question)
        self.assertFalse(cm.asks("Hány órát dolgoztunk novemberben?"))


class ChatTest(StandaloneHttpCase):
    """The chat's search path; the RAG and the model are fakes (no real answer)."""

    def post(self, path, body):
        files = {ROOM + "/k/munkaido.csv": table(HOUR_HEAD, HOUR_ROWS, ROOM + "/k/munkaido.csv"),
                 ROOM + "/k/szamlak.csv": table(BILL_HEAD, BILL_ROWS, ROOM + "/k/szamlak.csv")}
        contract = {"source_path": ROOM + "/k/szerzodes.md", "chunk_id": "s1",
                    "score": 0.6, "page_number": None, "text": CONTRACT_TEXT}
        if path == "/rag/document_context":
            return {"contexts": files.get(body["source_path"], []),
                    "document": {"source_path": body["source_path"], "truncated": False}}
        if path == "/rag/search_context":
            return {"contexts": [contract] + files[ROOM + "/k/munkaido.csv"]
                    + files[ROOM + "/k/szamlak.csv"], "debug": {}}
        return {"ok": True}

    def test_the_model_gets_the_box_cost_and_margin_after_the_passages(self):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen["contexts"] = contexts
            return "A fedezet −47 800 Ft [#1]", "fake"

        with patch.object(self.service, "rag_post_json", self.post), \
                patch.object(llm, "generate", generate):
            access = self.service.ACL.access_for("anna", None, None)
            result = self.service._answer("anna", ROOM + "/", QUESTION, 5, "Hungarian",
                                          access=access)
        note = seen["contexts"][-1]
        self.assertEqual(note["origin"], cm.ORIGIN)
        self.assertNotEqual(seen["contexts"][0].get("origin"), cm.ORIGIN)
        self.assertIn("margin = 150 000 − 197 800 = \u221247 800 Ft", note["text"])
        self.assertEqual(result["retrieval_debug"]["cost_margin"]["clients"]["KL-07"]["margin"],
                         -47800.0)


if __name__ == "__main__":
    unittest.main()
