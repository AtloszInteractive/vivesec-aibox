"""R-K3: a selection over the file limit of one run: what a run would read, the
batches, and the code's merge of the batches' results."""
import unittest
import office_batch as b
import task_report

ROOT = "/drives/sales"
SUM_SQL = 'SELECT count(*) AS db, ROUND(SUM(osszeg), 2) AS "osszeg", max(datum) AS utolso FROM a'
BY_SQL = 'SELECT partner, count(*) AS db, sum(osszeg) AS osszeg FROM a GROUP BY partner ' \
         'ORDER BY osszeg DESC'


def entries(count, folder=ROOT + "/2021", ext="csv", size=100):
    return [{"path": "%s/q_%03d.%s" % (folder, i, ext), "size": size} for i in range(count)]


def result(tables, steps, status="done", error=None):
    """A result in the shape of office_agent.Task.result."""
    return {"status": status, "error": error, "request": "q", "lang": "Hungarian", "params": {},
            "text": "ok", "tables": tables, "plan": {"summary": "s", "assumptions": ["a"],
                                                     "not_covered": []},
            "methods": [], "recipes": [], "parameters": [], "questions": [], "needs": [],
            "controls": [], "controls_skipped": [], "copies_left_out": [], "fixes": [],
            "extraction": None, "steps": steps, "trace": [],
            "sources": {"tables": [], "documents": []}, "model_calls": [{"role": "plan"}],
            "seconds": 1.0}


def table(name, step, keys, rows):
    return {"name": name, "table": step, "origin": "plan", "step": step, "columns": keys,
            "keys": keys, "rows": rows}


def step(name, sql):
    return {"name": name, "sql": sql, "table": name, "status": "done", "output": True}


class QueryShapeTest(unittest.TestCase):
    def test_the_kinds_of_the_columns(self):
        shape = b.query_shape(SUM_SQL)
        self.assertEqual(shape["columns"], [("db", b.SUM, None), ("osszeg", b.SUM, None),
                                            ("utolso", b.MAX, None)])
        shape = b.query_shape(BY_SQL)
        self.assertEqual([kind for _, kind, _ in shape["columns"]], [b.KEY, b.SUM, b.SUM])
        self.assertEqual(shape["order"], [("osszeg", True)])

    def test_what_cannot_be_combined(self):
        for sql in ("SELECT avg(x) AS a FROM t", "SELECT count(DISTINCT p) AS n FROM t",
                    "SELECT sum(x) * 1.0 / count(*) AS r FROM t"):
            self.assertIn(b.OTHER, [kind for _, kind, _ in b.query_shape(sql)["columns"]], sql)
        self.assertTrue(b.query_shape("SELECT p, sum(x) s FROM t GROUP BY p LIMIT 5")["cut"])
        self.assertIsNone(b.query_shape("SELECT * FROM t"))
        self.assertIsNone(b.query_shape("SELECT a FROM t UNION SELECT a FROM u"))

    def test_a_projection_of_an_earlier_step_takes_that_steps_kinds(self):
        res = result([table("T", "out", ["partner", "n"], [])],
                     [step("agg", "SELECT partner, count(*) AS n FROM a GROUP BY partner"),
                      step("out", 'SELECT partner, n FROM agg')])
        kinds, _ = b.column_kinds(res, res["tables"][0])
        self.assertEqual(kinds, [b.KEY, b.SUM])


class SelectionTest(unittest.TestCase):
    def test_batches_by_files_and_bytes(self):
        self.assertEqual([len(g) for g in b.split(entries(260), 100)], [100, 100, 60])
        self.assertEqual([len(g) for g in b.split(entries(10, size=40), 100, max_bytes=100)],
                         [2, 2, 2, 2, 2])
        # an unreadable type takes a file place but no byte budget
        self.assertEqual(len(b.split(entries(5, ext="jpg", size=10 ** 9), 100, 100)), 1)

    def test_the_coverage_of_a_large_folder(self):
        files = entries(130, ROOT + "/2021/eszak") + entries(130, ROOT + "/2021/del") + \
            entries(12, ROOT + "/2021/del/pdf", "pdf")
        found = b.coverage(files, "Mennyi az ajánlatok bruttó összege?", 100, 5)
        self.assertEqual({key: found[key] for key in ("files", "over", "batchable", "batches",
                                                      "fits")},
                         {"files": 272, "over": True, "batchable": True, "batches": 3,
                          "fits": True})
        self.assertEqual(found["types"], [{"ext": ".csv", "files": 260},
                                          {"ext": ".pdf", "files": 12}])
        self.assertEqual(found["subfolders"], [{"folder": ROOT + "/2021/del", "files": 142},
                                               {"folder": ROOT + "/2021/eszak", "files": 130}])
        analysis = b.coverage(files, "Elemezd a szerződések kockázatait", 100, 2)
        self.assertEqual((analysis["batchable"], analysis["fits"]), (False, False))
        # a question about the files themselves reads none: no limit
        self.assertFalse(b.coverage(files, "Hány PDF van?", 100, 5)["over"])

    def test_the_file_types(self):
        self.assertEqual(b.parse_types(["PDF", ".xlsx", "pdf"]), [".pdf", ".xlsx"])
        for bad in ("pdf", ["../x"], [1]):
            with self.assertRaises(ValueError):
                b.parse_types(bad)


class MergeTest(unittest.TestCase):
    def runs(self, *results):
        return [{"result": res, "files": ["f%d" % i] * 100} for i, res in enumerate(results)]

    def test_counts_and_totals_add_up_and_groups_are_resorted(self):
        first = result([table("Összesen", "s", ["db", "osszeg", "utolso"],
                              [[100, 1000.5, "2021-05-01"]]),
                        table("Partnerenként", "p", ["partner", "db", "osszeg"],
                              [["Bramac", 90, 900], ["Villas", 10, 100]])],
                       [step("s", SUM_SQL), step("p", BY_SQL)])
        second = result([table("Összesen", "s", ["db", "osszeg", "utolso"],
                               [[60, 2000, "2021-12-01"]]),
                         table("Partnerenként", "p", ["partner", "db", "osszeg"],
                               [["Villas", 50, 1950], ["Tondach", 10, 50]])],
                        [step("s", SUM_SQL), step("p", BY_SQL)])
        merged = b.merge(self.runs(first, second), 160, 100)
        total, by = merged["tables"]
        self.assertEqual((total["rows"], total["merged"]), ([[160, 3000.5, "2021-12-01"]],
                                                            b.MERGED))
        self.assertEqual(by["rows"], [["Villas", 60, 2050], ["Bramac", 90, 900],
                                      ["Tondach", 10, 50]])
        self.assertEqual(merged["status"], "done")
        self.assertEqual(merged["batching"]["merged"], ["Összesen", "Partnerenként"])
        self.assertEqual(merged["batching"]["per_batch"], [])
        self.assertEqual(len(merged["model_calls"]), 2)
        self.assertEqual([s["name"] for s in merged["steps"]], ["b1_s", "b1_p", "b2_s", "b2_p"])

    def test_a_list_is_joined(self):
        sql = "SELECT fajl, osszeg FROM a"
        runs = self.runs(result([table("Lista", "l", ["fajl", "osszeg"], [["a", 1]])],
                                [step("l", sql)]),
                         result([table("Lista", "l", ["fajl", "osszeg"], [["b", 2], ["c", 3]])],
                                [step("l", sql)]))
        self.assertEqual(b.merge(runs, 200, 100)["tables"][0]["rows"],
                         [["a", 1], ["b", 2], ["c", 3]])

    def test_an_average_or_a_table_one_batch_lacks_stays_per_batch(self):
        avg = "SELECT avg(osszeg) AS atlag FROM a"
        first = result([table("Átlag", "a", ["atlag"], [[10]]),
                        table("Csak itt", "c", ["db"], [[1]])],
                       [step("a", avg), step("c", "SELECT count(*) AS db FROM a")])
        second = result([table("Átlag", "a", ["atlag"], [[30]])], [step("a", avg)],
                        status="partial", error={"code": "time_limit", "message": "late"})
        merged = b.merge(self.runs(first, second), 200, 100)
        self.assertEqual([t["name"] for t in merged["tables"]],
                         ["Átlag [1/2]", "Átlag [2/2]", "Csak itt [1/2]"])
        self.assertEqual(merged["batching"]["per_batch"], ["Átlag", "Csak itt"])
        self.assertEqual(merged["status"], "partial")
        self.assertEqual(merged["error"], {"code": "time_limit", "message": "batch 2/2: late"})

    def test_ae9_the_code_s_amounts_stand_when_every_batch_s_model_call_stopped(self):
        import doc_amounts
        quote = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nBruttó összesen: 1 270 Ft"
        stopped = {"code": "model_timeout", "message": "late"}
        amounts = doc_amounts.add(
            doc_amounts.collect([("a/1.pdf", quote, None), ("a/2.pdf", "", "scanned")]),
            doc_amounts.collect([("b/3.pdf", quote.replace("1 270", "1 280"), None)]))
        merged = b.merge(self.runs(result([], [], "failed", stopped),
                                   result([], [], "failed", stopped)), 3, 100, amounts)
        self.assertEqual(merged["status"], "partial")
        self.assertEqual(merged["error"]["code"], "model_timeout")
        summary, detail, missing = merged["tables"]
        # AG1: the documents are compared on their amounts: none repeats another
        self.assertEqual(summary["rows"], [["HUF", 3, 2, 0, 1, 2000, 540, 2550, 1, 0, 0, 0,
                                            2000, 2550]])
        self.assertEqual(len(detail["rows"]), 3)
        self.assertEqual(missing["rows"], [["a/2.pdf", "nincs szöveg (szkennelt?)"]])
        self.assertEqual(merged["batching"]["amounts"], [t["name"] for t in merged["tables"]])
        # without them the run stays failed, as before
        self.assertEqual(b.merge(self.runs(result([], [], "failed", stopped),
                                           result([], [], "failed", stopped)), 3, 100)["status"],
                         "failed")

    def test_ae9_an_unfinished_batch_s_own_count_gives_way_to_the_code_s(self):
        import doc_amounts
        quote = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nBruttó összesen: 1 270 Ft"
        amounts = doc_amounts.collect([("a/1.pdf", quote, None),
                                       ("b/2.pdf", "Nettó összesen: 2 000 Ft\nÁFA (27%): 540 Ft"
                                        "\nBruttó összesen: 2 540 Ft\nMásik ajánlat.", None)])
        done = result([table("Lista", "l", ["fajl"], [["a/1.pdf"]])],
                      [step("l", "SELECT fajl FROM a")])
        unfinished = result([table("Darab", "d", ["db"], [[0]])],
                            [step("d", "SELECT count(*) AS db FROM a")],
                            status="partial", error={"code": "incomplete", "message": "x"})
        merged = b.merge(self.runs(done, unfinished), 2, 100, amounts)
        names = [t["name"] for t in merged["tables"]]
        self.assertEqual(names[2:], ["Lista [1/2]"])
        self.assertEqual(merged["batching"]["left_out"], ["Darab [2/2]"])
        notes = " ".join(task_report.coverage_notes(merged, "hu"))
        self.assertIn("a rendszer számolta ki", notes)
        self.assertIn("Kimaradtak, mert csak a kötegük fájljaira vonatkoznak", notes)
        # "Darab" has no batch copy left: it is not listed as one shown per batch
        self.assertEqual(merged["batching"]["per_batch"], ["Lista"])
        # without the code's tables nothing is left out
        plain = b.merge(self.runs(done, unfinished), 2, 100)
        self.assertEqual(len(plain["tables"]), 2)
        self.assertEqual(plain["batching"]["left_out"], [])

    def test_a_context_failure_on_an_amount_step_is_recovered_by_the_code_table(self):
        import doc_amounts
        quote = "Nett\u00f3 \u00f6sszesen: 1 000 Ft\n\u00c1FA (27%): 270 Ft\nBrutt\u00f3 \u00f6sszesen: 1 270 Ft"
        amounts = doc_amounts.collect([("a/1.pdf", quote, None),
                                      ("b/2.pdf", quote.replace("1 270", "2 540"), None)])
        done = result([table("Lista", "l", ["fajl"], [["a/1.pdf"]])],
                      [step("l", "SELECT fajl FROM a")])
        stopped = result([table("\u00d6sszeg", "a", ["brutto"], [[0]])],
                         [step("a", "SELECT sum(brutto) AS brutto FROM a")],
                         status="partial", error={"code": "model_context", "message": "too big"})
        merged = b.merge(self.runs(done, stopped), 2, 100, amounts)
        self.assertEqual(merged["status"], "done")
        self.assertIsNone(merged["error"])

    def test_ag1_the_duplicates_table_whenever_the_request_asks_about_them(self):
        import doc_amounts
        amounts = doc_amounts.collect([
            ("a/1.pdf", "Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 270 Ft", None),
            ("b/2.pdf", "Nettó összesen: 2 000 Ft\nFizetendő (bruttó): 2 540 Ft", None)])
        first, second = result([], []), result([], [])
        first["request"] = "Mennyi a bruttó összegük, és van-e ami kétszer szerepel?"
        merged = b.merge(self.runs(first, second), 2, 100, amounts)
        listed = merged["tables"][2]
        self.assertEqual((listed["step"], listed["rows"][0][1]),
                         ("document_duplicates", doc_amounts.label("no_duplicates", "hu")))
        first["request"] = "Mennyi a bruttó összegük?"
        merged = b.merge(self.runs(first, second), 2, 100, amounts)
        self.assertNotIn("document_duplicates", [t["step"] for t in merged["tables"]])

    def test_af3_a_batch_s_note_on_its_own_share_is_not_the_result_s(self):
        first = result([], [])
        first["plan"].update(assumptions=["A 300 fájl 4 batchre van osztva; ez a futás az 1. "
                                          "batch adatait dolgozza fel.", "Árak nettóban."],
                             not_covered=["A 300 fájlból ez csak az 1. batch (89 fájl)."])
        second = result([], [])
        second["plan"].update(assumptions=["Ez a 2. köteg 100 fájlja.", "Árak nettóban."])
        merged = b.merge(self.runs(first, second), 200, 100)
        self.assertEqual(merged["plan"]["assumptions"], ["Árak nettóban."])
        self.assertEqual(merged["plan"]["not_covered"], [])

    def test_af3_the_code_s_amounts_stand_for_a_batch_s_unfinished_gross_step(self):
        import doc_amounts
        quote = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nBruttó összesen: 1 270 Ft"
        amounts = doc_amounts.collect([("a/1.pdf", "Kalkuláció száma: BR-2021-0001\n" + quote,
                                        None),
                                       ("b/2.pdf", "Kalkuláció száma: BR-2021-0002\n" + quote,
                                        None)])
        unverified = {"code": "unverified", "message": "no control tested a row"}

        def batch(*extra):
            # the 44/2 measurement: the list failed, the gross built on it was skipped
            out = result([], [dict(step("l", "SELECT 1"), status="failed",
                                   title="Ajánlatok listája"),
                              dict(step("b", "SELECT 1"), status="skipped", uses=["l"],
                                   title="Bruttó összegek fájlonkénti bontása")] + list(extra),
                         status="failed", error=unverified)
            out["controls"] = [{"name": "c", "rule": "a bruttó egyezik", "status": "skipped",
                                "uses": ["b", "l"]}]
            out["questions"] = [{"name": "n", "question": "Ajánlatok száma (mennyiség)",
                                 "status": "assumed", "kind": "missing_input"},
                                {"name": "d", "question": "Duplikált tételek azonosítása",
                                 "status": "assumed", "kind": "missing_input"},
                                {"name": "k", "question": "Melyik vevő?", "status": "open"}]
            return out
        customers = dict(step("v", "SELECT 1"), status="failed", title="Vevők listája")
        # the 44/2 measurement: a finished batch's own total of its files ("4, gross 0")
        own = result([table("Nettó és bruttó összesítés", "g", ["db", "brutto"], [[4, 0]]),
                      table("Ajánlatok listája", "l", ["fajl"], [["c/3.pdf"]])],
                     [step("g", "SELECT count(*) AS db, 0 AS brutto FROM a"),
                      step("l", "SELECT fajl FROM a")])
        merged = b.merge(self.runs(batch(customers), own), 2, 100, amounts)
        self.assertEqual([s["name"] for s in merged["steps"]], ["b1_v", "b2_g", "b2_l"])
        self.assertEqual(merged["controls"], [])
        self.assertEqual(merged["batching"]["superseded"], ["b1_b", "b1_l"])
        self.assertEqual([q["name"] for q in merged["questions"]], ["k"])
        self.assertEqual(merged["batching"]["left_out"], ["Nettó és bruttó összesítés [2/2]"])
        self.assertEqual(merged["tables"][-1]["name"], "Ajánlatok listája [2/2]")
        # the customers' list is still missing: the run stays partial
        self.assertEqual((merged["status"], merged["error"]["code"]), ("partial", "unverified"))
        # with nothing of its own missing, the batch's stop is not the result's
        merged = b.merge(self.runs(batch(), result([], [], "failed",
                                                   {"code": "data_missing", "message": "x"})),
                         2, 100, amounts)
        self.assertEqual((merged["status"], merged["error"], merged["steps"]),
                         ("done", None, []))
        # without the code's tables the batch's steps are still not computed
        plain = b.merge(self.runs(batch(customers), result([], [])), 2, 100)
        self.assertEqual([s["name"] for s in plain["steps"]], ["b1_l", "b1_b", "b1_v"])
        self.assertEqual(plain["status"], "failed")

    def test_af3_beside_the_code_s_tables_a_batch_s_notes_on_amounts_and_its_files_go(self):
        import doc_amounts
        quote = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nBruttó összesen: 1 270 Ft"
        amounts = doc_amounts.collect([("a/1.pdf", "Kalkuláció száma: BR-2021-0001\n" + quote,
                                        None),
                                       ("b/2.pdf", "Kalkuláció száma: BR-2021-0002\n" + quote,
                                        None)])
        notes = {"assumptions": ["A mappában 4 PDF fájl van, csak egy ajánlat.",
                                 "A 2 fájl mind ajánlat.", "Árak forintban."],
                 "not_covered": ["Bruttó és nettó végösszegek kiszámítása: nincs szöveg.",
                                 "Duplikált ajánlatok ellenőrzése: nincs adat.",
                                 "Vevők rangsora."]}
        # the 44/2 measurement: a finished batch's list of its quotes with garbage amounts
        listing = table("Az árajánlatok listája", "l", ["fajl", "netto_osszeg"],
                        [["c/3.pdf", 0]])
        own = result([listing], [step("l", "SELECT fajl, 0 AS netto_osszeg FROM a")])
        own["plan"].update(notes)
        merged = b.merge(self.runs(own, result([], [])), 2, 100, amounts)
        self.assertEqual(merged["plan"]["assumptions"], ["A 2 fájl mind ajánlat.",
                                                         "Árak forintban.", "a"])
        self.assertEqual(merged["plan"]["not_covered"], ["Vevők rangsora."])
        self.assertEqual(merged["batching"]["left_out"], ["Az árajánlatok listája [1/2]"])
        # without the code's tables they are the batches' own result
        own = result([listing], [step("l", "SELECT fajl, 0 AS netto_osszeg FROM a")])
        own["plan"].update(notes)
        plain = b.merge(self.runs(own, result([], [])), 2, 100)
        self.assertTrue(set(notes["assumptions"]) <= set(plain["plan"]["assumptions"]))
        self.assertEqual(plain["plan"]["not_covered"], notes["not_covered"])
        self.assertEqual(plain["batching"]["left_out"], [])

    def test_af3_a_batch_s_failed_check_on_its_own_count_goes_with_its_table(self):
        import doc_amounts
        quote = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nBruttó összesen: 1 270 Ft"
        amounts = doc_amounts.collect([("a/1.pdf", "Kalkuláció száma: BR-2021-0001\n" + quote,
                                        None),
                                       ("b/2.pdf", "Kalkuláció száma: BR-2021-0002\n" + quote,
                                        None)])
        failed = {"code": "check_failed", "message": "the controls found errors"}

        def batch(*extra):
            # the 44/2 measurement: "the quotes are the 96 files" failed on the batch's count
            out = result([table("Ajánlatok száma", "n", ["db"], [[95]])] + list(extra),
                         [step("n", "SELECT 95 AS db")] +
                         [step(t["step"], "SELECT 1") for t in extra],
                         status="partial", error=failed)
            out["controls"] = [{"name": "c", "rule": "db = 96", "status": "failed",
                                "uses": ["n"]}]
            return out
        merged = b.merge(self.runs(batch(), result([], [])), 2, 100, amounts)
        self.assertEqual((merged["status"], merged["error"], merged["controls"]),
                         ("done", None, []))
        # a table of its own beside the code's still stands on the failed check
        merged = b.merge(self.runs(batch(table("Vevők", "v", ["vevo"], [["X"]])),
                                   result([], [])), 2, 100, amounts)
        self.assertEqual((merged["status"], merged["error"]["code"]),
                         ("partial", "check_failed"))
        # without the code's tables the check is the batch's own
        plain = b.merge(self.runs(batch(), result([], [])), 2, 100)
        self.assertEqual([c["name"] for c in plain["controls"]], ["b1_c"])


if __name__ == "__main__":
    unittest.main()
