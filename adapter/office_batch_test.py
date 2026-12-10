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
        self.assertEqual(summary["rows"], [["HUF", 3, 2, 0, 1, 2000, 540, 2550, 1]])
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
        amounts = doc_amounts.collect([("a/1.pdf", quote, None), ("b/2.pdf", quote, None)])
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
        self.assertIn("Kimaradtak, mert a kötegük nem fejeződött be", notes)
        # without the code's tables nothing is left out
        plain = b.merge(self.runs(done, unfinished), 2, 100)
        self.assertEqual(len(plain["tables"]), 2)
        self.assertEqual(plain["batching"]["left_out"], [])


if __name__ == "__main__":
    unittest.main()
