import unittest
from unittest.mock import patch

import cost_margin as cm
import llm
import unbilled_fees as uf
from cost_margin_test import table
from store_http_test import ROOM, StandaloneHttpCase

QUESTION = ("Mennyi a Fenyvesi Kerámia Kft. novemberi nem számlázott, felülvizsgálandó "
            "többlete forintban, és mennyi az ügyfél fedezete?")
HOURS = "/d/konyveles/munkaido_2026-11.csv"
BILLS = "/d/konyveles/szamlak_2026-11.csv"
COUNTS = "/d/konyveles/tetelszam_2026-11.csv"
CONTRACT = "/d/konyveles/szerzodesek.md"

HOUR_HEAD = ["datum", "ugyfel_kod", "munkatars", "dijtetel", "ora", "szamlazas"]
HOUR_ROWS = [
    ("2026-11-02", "KL-07", "Bodnár Ede", "", "4,0", "átalány"),
    ("2026-11-03", "KL-03", "Bodnár Ede", "", "2,0", "átalány"),
    ("2026-11-09", "KL-07", "Lukács Rita", "T-200", "7,5", "nem"),
    ("2026-11-12", "KL-03", "Lukács Rita", "T-200", "1,0", "nem"),
    ("2026-11-20", "KL-07", "Bodnár Ede", "T-220", "6,0", "nem"),
    ("2026-11-24", "KL-07", "Bodnár Ede", "T-200", "1,5", "nem"),
    ("2026-11-27", "KL-07", "Bodnár Ede", "T-200", "2,5", "igen"),
]
BILL_HEAD = ["szamlaszam", "ugyfel_kod", "tetel", "netto_huf"]
BILL_ROWS = [("KF-1201", "KL-03", "Havi átalánydíj", "80000"),
             ("KF-1202", "KL-07", "Havi átalánydíj", "150000"),
             ("KF-1203", "KL-07", "T-200 tanácsadás (2,5 óra)", "35000"),
             ("KF-1204", "KL-03", "T-100 többlettétel", "9000")]
COUNT_HEAD = ["ugyfel_kod", "ugyfel_nev", "konyvelt_tetel_db", "berszamfejtett_fo"]
COUNT_ROWS = [("KL-03", "Somlói Pékség Bt.", "350", "4"),
              ("KL-07", "Fenyvesi Kerámia Kft.", "1140", "17")]
CONTRACT_TEXT = (
    "# Megbízási szerződések\n\n"
    "| Ügyfélkód | Ügyfél | Havi átalány | Könyvelési keret | Bérszámfejtési keret |\n"
    "|---|---|---|---|---|\n"
    "| KL-03 | Somlói Pékség Bt. | 80 000 Ft | 300 tétel/hó | 5 fő |\n"
    "| KL-07 | Fenyvesi Kerámia Kft. | 150 000 Ft | 600 tétel/hó | 12 fő |\n\n"
    "## Díjtételek\n\n"
    "| Kód | Díjtétel | Díj |\n"
    "|---|---|---|\n"
    "| T-100 | Többlettétel a könyvelési kereten felül | 9 000 Ft / megkezdett 100 tétel |\n"
    "| T-110 | Többlet bérszámfejtett fő a kereten felül | 4 500 Ft / fő |\n"
    "| T-200 | Eseti tanácsadás | 14 000 Ft / óra |\n"
    "| T-220 | Pályázati elszámolás | 15 000 Ft / óra |\n\n"
    "## Belső önköltség\n"
    "Átlagos munkatársi önköltség: **9 200 Ft/óra** (bér + járulék + rezsi).\n")


def windows(text, path, size=30, overlap=6):
    """The index's chunks of a text file: overlapping word windows, tables flattened."""
    words = text.split()
    step = size - overlap
    return [{"source_path": path, "chunk_id": "%s-%d" % (path, i), "page_number": None,
             "text": " ".join(words[at:at + size])}
            for i, at in enumerate(range(0, max(1, len(words) - overlap), step))]


def tables(hours=None, bills=None, counts=None, counts_path=COUNTS, truncated=False):
    out = [(HOURS, hours or table(HOUR_HEAD, HOUR_ROWS, HOURS, split=4),
            {"source_path": HOURS, "truncated": truncated}),
           (counts_path, counts or table(COUNT_HEAD, COUNT_ROWS, counts_path),
            {"source_path": counts_path})]
    if bills is not False:
        out.append((BILLS, bills or table(BILL_HEAD, BILL_ROWS, BILLS), {"source_path": BILLS}))
    return out


def documents(text=CONTRACT_TEXT, truncated=False):
    return [(CONTRACT, windows(text, CONTRACT), {"source_path": CONTRACT,
                                                  "truncated": truncated})]


class PrecomputeTest(unittest.TestCase):
    def test_the_unbilled_hours_and_the_quota_overruns_of_the_named_client(self):
        out = uf.precompute(QUESTION, tables(), documents())
        info = out["info"]
        # T-200 (7,5 + 1,5) × 14 000 = 126 000 (its billed row and invoice left out); T-220
        # 6,0 × 15 000 = 90 000; T-100 1140 − 600 = 540, 6 started hundreds × 9 000 =
        # 54 000; T-110 17 − 12 = 5 × 4 500 = 22 500
        self.assertEqual(list(info["clients"]), ["KL-07"])
        self.assertEqual(info["clients"]["KL-07"]["items"],
                         {"T-200": 126000.0, "T-220": 90000.0, "T-100": 54000.0,
                          "T-110": 22500.0})
        self.assertEqual(info["clients"]["KL-07"]["surplus"], 292500.0)
        context = out["contexts"][0]
        self.assertEqual((context["source_path"], context["origin"]), (HOURS, uf.ORIGIN))
        self.assertEqual(context["surpluses"], ["292 500 Ft"])
        text = context["text"]
        self.assertIn("9,0 unbilled hours (7,5 + 1,5) × 14 000 = 126 000 Ft.", text)
        self.assertIn("1 140 tétel (konyvelt_tetel_db) − 600 tétel/hó quota (Könyvelési "
                      "keret) = 540 over; 6 started blocks of 100 × 9 000 = 54 000 Ft", text)
        self.assertIn("17 fő (berszamfejtett_fo) − 12 fő quota (Bérszámfejtési keret) = 5 "
                      "over; 5 fő × 4 500 = 22 500 Ft", text)
        self.assertIn("Unbilled surplus = 126 000 + 90 000 + 54 000 + 22 500 = 292 500 Ft.",
                      text)
        self.assertIn("Fenyvesi Kerámia Kft.", text)
        self.assertNotIn("KL-03", text)

    def test_a_quota_overrun_already_billed_is_taken_off(self):
        out = uf.precompute("Mennyi a Somlói Pékség Bt. nem számlázott többlete?", tables(),
                            documents())
        self.assertEqual(out["info"]["clients"],
                         {"KL-03": {"surplus": 14000.0, "unpriced": 0,
                                    "items": {"T-200": 14000.0, "T-100": 9000.0}}})
        self.assertIn("1 started block of 100 × 9 000 = 9 000 Ft; 9 000 Ft already billed "
                      "in szamlak_2026-11.csv, unbilled 0 Ft", out["contexts"][0]["text"])

    def test_an_unpriced_unbilled_row_leaves_the_total_open(self):
        rows = HOUR_ROWS + [("2026-11-28", "KL-07", "Bodnár Ede", "X-15", "3,0", "nem")]
        out = uf.precompute(QUESTION, tables(hours=table(HOUR_HEAD, rows, HOURS)),
                            documents())
        self.assertEqual(out["contexts"][0]["surpluses"], [])
        self.assertIn("not priced (left to the sources' rule): X-15 3,0 hours",
                      out["contexts"][0]["text"])
        self.assertIn("Unbilled surplus of the priced items", out["contexts"][0]["text"])

    def test_a_text_naming_no_client_gives_no_fee_items(self):
        # the search brings the price list of another use case's files too
        other = CONTRACT_TEXT.replace("KL-0", "ZZ-0").replace("4 500 Ft", "5 500 Ft")
        given = documents() + [("/d/mas/arlista.md", windows(other, "/d/mas/arlista.md"),
                                {"source_path": "/d/mas/arlista.md"})]
        out = uf.precompute(QUESTION, tables(), given)
        self.assertEqual(out["info"]["clients"]["KL-07"]["items"]["T-110"], 22500.0)

    def test_nothing_is_worked_out_when_unsure(self):
        no_started = CONTRACT_TEXT.replace("megkezdett ", "")
        no_quota_word = CONTRACT_TEXT.replace("Többlet bérszámfejtett fő a kereten felül",
                                              "Bérszámfejtett fő")
        two_prices = CONTRACT_TEXT + "\n| Kód | Díj |\n|---|---|\n| T-200 | 16 000 Ft / óra |\n"
        no_count = table(["ugyfel_kod", "konyvelt_tetel_db"],
                         [(r[0], r[2]) for r in COUNT_ROWS], COUNTS)
        cases = {
            "not asked": ("Mennyi a Fenyvesi Kerámia Kft. fedezete?", tables(), documents()),
            "block price not started": (QUESTION, tables(), documents(no_started)),
            "per unit with no quota": (QUESTION, tables(), documents(no_quota_word)),
            "two prices of one item": (QUESTION, tables(), documents(two_prices)),
            "no count column": (QUESTION, tables(counts=no_count), documents()),
            "count of another month": (QUESTION, tables(
                counts_path="/d/konyveles/tetelszam_2026-10.csv"), documents()),
            "no invoice table": (QUESTION, tables(bills=False), documents()),
            "table indexed in part": (QUESTION, tables(truncated=True), documents()),
            "text indexed in part": (QUESTION, tables(), documents(truncated=True)),
            "no fee items": (QUESTION, tables(), []),
        }
        for name, (question, given, docs) in cases.items():
            with self.subTest(name):
                self.assertIsNone(uf.precompute(question, given, docs))

    def test_stitch_reads_the_overlap_once(self):
        self.assertEqual(uf.stitch(windows(CONTRACT_TEXT, CONTRACT)),
                         " ".join(CONTRACT_TEXT.split()))

    def test_asks_in_the_four_languages(self):
        for question in ("Mennyi a nem számlázott többlet?",
                         "What is the unbilled amount of the client?",
                         "Wie hoch ist der nicht abgerechnete Betrag?",
                         "Hvad er det ikke fakturerede beløb?"):
            self.assertTrue(uf.asks(question), question)
        self.assertFalse(uf.asks("Mennyi az ügyfél fedezete?"))


class ChatTest(StandaloneHttpCase):
    """The chat's search path; the RAG and the model are fakes (no real answer)."""

    def post(self, path, body):
        files = {ROOM + "/k/munkaido_2026-11.csv": table(HOUR_HEAD, HOUR_ROWS,
                                                        ROOM + "/k/munkaido_2026-11.csv"),
                 ROOM + "/k/szamlak_2026-11.csv": table(BILL_HEAD, BILL_ROWS,
                                                       ROOM + "/k/szamlak_2026-11.csv"),
                 ROOM + "/k/tetelszam_2026-11.csv": table(COUNT_HEAD, COUNT_ROWS,
                                                         ROOM + "/k/tetelszam_2026-11.csv"),
                 ROOM + "/k/szerzodes.md": windows(CONTRACT_TEXT, ROOM + "/k/szerzodes.md")}
        if path == "/rag/document_context":
            return {"contexts": files.get(body["source_path"], []),
                    "document": {"source_path": body["source_path"], "truncated": False}}
        if path == "/rag/search_context":
            return {"contexts": [dict(c, score=0.6) for chunks in files.values()
                                 for c in chunks], "debug": {}}
        return {"ok": True}

    def test_the_model_gets_the_box_surplus_and_the_margin_points_to_it(self):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen["contexts"] = contexts
            return "A többlet 292 500 Ft, a fedezet −12 800 Ft [#1]", "fake"

        with patch.object(self.service, "rag_post_json", self.post), \
                patch.object(llm, "generate", generate):
            access = self.service.ACL.access_for("anna", None, None)
            result = self.service._answer("anna", ROOM + "/", QUESTION, 5, "Hungarian",
                                          access=access)
        origins = [c.get("origin") for c in seen["contexts"]]
        self.assertEqual(origins[-2:], [uf.ORIGIN, cm.ORIGIN])
        self.assertEqual(seen["contexts"][-2]["surpluses"], ["292 500 Ft"])
        self.assertIn("UNBILLED SURPLUS PRE-CALCULATION", seen["contexts"][-1]["text"])
        debug = result["retrieval_debug"]
        self.assertEqual(debug["unbilled_fees"]["clients"]["KL-07"]["surplus"], 292500.0)
        self.assertIn("KL-07", debug["cost_margin"]["clients"])


if __name__ == "__main__":
    unittest.main()
