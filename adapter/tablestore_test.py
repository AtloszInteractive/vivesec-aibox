import datetime
import unittest

import tablestore
from tablestore import TableError, TableStore


HEADER = ["Cikk", "Költséghely", "Mennyiség", "Nettó (devizában)", "Dátum"]
ROWS = [
    ["GYÁ-001", "Gyártás", 1250, 26165000, datetime.datetime(2026, 9, 30)],
    [None, None, None, None, None],
    ["LOG-002", "Logisztika", "1 534", "64 105,86", "2026.10.01."],
    ["KAR-008", "Karbantartás", None, "-150 000", "2026-10-02"],
]


class TableStoreTest(unittest.TestCase):
    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)
        self.entry = self.store.load("szamlaexport 2026-10", HEADER, ROWS,
                                     source={"file": "szamlaexport_2026-10.xlsx", "sheet": "2026-10"})

    def test_lists_are_compared_by_their_items(self):
        # 54/4 (AL5): "név; e-mail cím" against "név, e-mail cím" was a difference
        self.store.load("l", ["a", "b"], [["név; e-mail cím", "Név, e-mail cím"],
                                          ["név; születési dátum",
                                           "név, születési dátum és egészségügyi adatok "
                                           "(vizsgálat, eredmény)"]])
        rows = self.store.query("SELECT same_list(a, b), list_missing(b, a), "
                                "list_missing(a, b) FROM l ORDER BY _row")["rows"]
        self.assertEqual(rows, [[1, None, None],
                                [0, "egészségügyi adatok (vizsgálat, eredmény)", None]])

    def test_split_part_reads_one_part_of_a_delimited_text(self):
        rows = self.store.query("SELECT split_part('2026-03-02 | 2026-06-01 | x', '|', 2), "
                                "split_part('a|b', '|', 3), instr('a|b', '|')")["rows"]
        self.assertEqual(rows, [["2026-06-01", None, 2]])

    def test_load_cleans_names_types_values_and_keeps_source_rows(self):
        self.assertEqual(self.entry["name"], "szamlaexport_2026_10")
        self.assertEqual([(c["name"], c["original"], c["type"]) for c in self.entry["columns"]], [
            ("cikk", "Cikk", "text"), ("koltseghely", "Költséghely", "text"),
            ("mennyiseg", "Mennyiség", "number"), ("netto_devizaban", "Nettó (devizában)", "number"),
            ("datum", "Dátum", "date")])
        self.assertEqual(self.entry["rows"], 3)
        self.assertEqual(self.store.table(self.entry["name"])["rows"], [
            [2, "GYÁ-001", "Gyártás", 1250, 26165000, "2026-09-30"],
            [4, "LOG-002", "Logisztika", 1534, 64105.86, "2026-10-01"],
            [5, "KAR-008", "Karbantartás", None, -150000, "2026-10-02"]])

    def test_codes_ambiguous_numbers_and_mixed_columns_stay_as_written(self):
        entry = self.store.load("t", ["kod", "ertek", "vegyes", "honap", "select", "2026-09 HUF"],
                                [["007", "1,234", 5, "2026-09", 1, "12%"],
                                 ["010", "2,5", "n/a", "2026-10", 2, "7,5%"]])
        self.assertEqual([c["type"] for c in entry["columns"]],
                         ["text", "text", "mixed", "text", "number", "number"])
        self.assertEqual([c["name"] for c in entry["columns"]][-2:], ["select_", "c_2026_09_huf"])
        self.assertEqual(self.store.table("t")["rows"][0][1:4], ["007", "1,234", 5])
        self.assertAlmostEqual(self.store.table("t")["rows"][1][6], 0.075)

    def test_a_figure_with_one_group_of_three_reads_as_its_column_groups(self):
        # 54/5 (AL6): "30.000" beside "1 500" was 30 ("Kontrollvizsgálat 30")
        entry = self.store.load("arlista", ["Szolgáltatás", "Díj", "Díj (Ft)", "Ár", "Mérték"],
                                [["Kontrollvizsgálat", "30.000", "30.000", "30,000", "1.250"],
                                 ["Leletmásolat", "1 500", "1.500", "1,500", "2.5"],
                                 ["EKG", "1.234.567", "8.000", "2.5", "1.500"]])
        self.assertEqual([c["type"] for c in entry["columns"]],
                         ["text", "number", "number", "number", "number"])
        self.assertEqual([row[2:] for row in self.store.table("arlista")["rows"]], [
            [30000, 30000, 30000, 1.25], [1500, 1500, 1500, 2.5], [1234567, 8000, 2.5, 1.5]])
        # nothing tells the grouping: as before
        entry = self.store.load("m", ["meres", "kod"], [["1.250", "1,234"], ["2.500", "2,345"]])
        self.assertEqual([c["type"] for c in entry["columns"]], ["number", "text"])
        self.assertEqual(self.store.table("m")["rows"][0][1:], [1.25, "1,234"])

    def test_a_column_loaded_as_text_keeps_clause_numbers_as_written(self):
        entry = self.store.load("p", ["point_no", "n"], [["6.1", "6.1"], ["6.10", 2]],
                                as_text=["point_no"])
        self.assertEqual([c["type"] for c in entry["columns"]], ["text", "number"])
        self.assertEqual(self.store.table("p")["rows"], [[2, "6.1", 6.1], [3, "6.10", 2]])
        self.assertEqual(self.store.query("SELECT n FROM p WHERE point_no = '6.10'")["rows"],
                         [[2]])

    def test_result_is_stored_as_a_table_with_its_sources(self):
        first = self.store.query("SELECT koltseghely, sum(netto_devizaban) AS netto "
                                 "FROM szamlaexport_2026_10 GROUP BY koltseghely ORDER BY 1",
                                 name="Költséghelyek")
        self.assertEqual(first["name"], "koltseghelyek")
        self.assertEqual(first["columns"], ["koltseghely", "netto"])
        self.assertEqual(first["sources"], ["szamlaexport_2026_10"])
        second = self.store.query("SELECT count(*) AS n FROM koltseghelyek WHERE netto > 0")
        self.assertEqual((second["name"], second["rows"]), ("r2", [[2]]))
        self.assertEqual(self.store.origins("r2"), ["szamlaexport_2026_10"])
        self.assertEqual(self.store.catalog()[1]["kind"], "result")
        self.assertIn("TABLE koltseghelyek (3 rows; result)", self.store.schema_text())

    def test_a_source_text_column_with_few_values_lists_them(self):
        statuses = ["kiszallitva"] * 6 + ["kesik", "reklamacio"]
        self.store.load("napi", ["azonosito", "statusz", "tomeg"],
                        [["R%d" % n, status, 100 + n] for n, status in enumerate(statuses)])
        text = self.store.schema_text(["napi"], sample_rows=3)
        # the sample rows show "kiszallitva" only; the query must know the rest
        self.assertIn("  values of statusz: 'kiszallitva', 'kesik', 'reklamacio'", text)
        self.assertNotIn("values of azonosito", text)
        self.assertNotIn("values of", self.store.schema_text(["napi"], sample_rows=0))
        self.store.query("SELECT statusz, count(*) AS n FROM napi GROUP BY 1", name="r")
        self.assertNotIn("values of", self.store.schema_text(["r"], sample_rows=1))

    def test_a_source_column_without_a_header_says_so(self):
        # 54/12 (AL16): the planner named such a column after a meaning of its own
        self.store.load("lap", ["kod", None, "osszeg"], [["A", 1, 2], ["B", 3, 4]])
        text = self.store.schema_text(["lap"], sample_rows=0)
        self.assertIn("col_2 number (no header in the file, column B)", text)
        self.assertIn("kod text", text)

    def test_a_table_shown_by_its_first_rows_says_it_holds_them_all(self):
        """X21 (test 8): the planner saw 3 of the 12 requirements and asked whether the
        whole list could be had; the description says the sample is not the table."""
        self.store.load("kovetelmenyek", ["kod", "kovetelmeny"],
                        [["KOV-%02d" % n, "Követelmény %d" % n] for n in range(1, 13)])
        text = self.store.schema_text(["kovetelmenyek"], sample_rows=3)
        self.assertIn("TABLE kovetelmenyek (12 rows", text)
        self.assertIn("  (the first 3 of its 12 rows shown; the table holds all 12)", text)
        self.assertNotIn("KOV-04", text)
        self.assertNotIn("rows shown", self.store.schema_text(["kovetelmenyek"],
                                                             sample_rows=12))

    def test_a_result_column_keeping_a_source_columns_name_gets_its_header(self):
        self.store.query("SELECT koltseghely, sum(netto_devizaban) AS netto_devizaban, "
                         "count(*) AS darab_db FROM szamlaexport_2026_10 GROUP BY 1",
                         name="koltseg")
        self.store.query("SELECT koltseghely, netto_devizaban AS \"Nettó, Ft\", darab_db "
                         "FROM koltseg", name="vegso")
        self.assertEqual(self.store.column_labels("vegso"), [
            {"name": "koltseghely", "label": "Költséghely", "sourced": True},
            {"name": "netto_ft", "label": "Nettó, Ft", "sourced": False},
            {"name": "darab_db", "label": "darab_db", "sourced": False}])
        self.assertEqual(self.store.column_labels("szamlaexport_2026_10")[3],
                         {"name": "netto_devizaban", "label": "Nettó (devizában)",
                          "sourced": True})
        with self.assertRaisesRegex(TableError, "no such table"):
            self.store.column_labels("nincs")

    def test_a_header_row_the_model_wrote_as_data_is_left_out(self):
        # 40/5 (UC14 .57): a raw, quoted header row in the table of risks
        result = self.store.query(
            "SELECT '\"Kód\"' AS \"Kód\", '\"Állapot\"' AS \"Állapot\", NULL AS megjegyzes "
            "UNION ALL SELECT 'KOV-12', 'teljesül', 'Kód' "
            "UNION ALL SELECT 'Kód', 'Kód', NULL", name="kockazat")
        self.assertEqual(result["rows"], [["KOV-12", "teljesül", "Kód"], ["Kód", "Kód", None]])
        self.assertEqual(self.store.table("kockazat")["rows"],
                         [["KOV-12", "teljesül", "Kód"], ["Kód", "Kód", None]])

    def test_a_result_nothing_derives_from_can_be_dropped_and_redone(self):
        self.store.query("SELECT cikk FROM szamlaexport_2026_10", name="cikkek")
        self.store.query("SELECT count(*) AS n FROM cikkek", name="darab")
        with self.assertRaisesRegex(TableError, "used by darab"):
            self.store.drop("cikkek")
        with self.assertRaisesRegex(TableError, "only a result"):
            self.store.drop("szamlaexport_2026_10")
        self.store.drop("darab")
        self.assertEqual(self.store.query("SELECT 1 AS n", name="darab")["name"], "darab")
        self.assertEqual([entry["name"] for entry in self.store.catalog()],
                         ["szamlaexport_2026_10", "cikkek", "darab"])
        self.assertEqual(len(self.store.trace()), 3)

    def test_the_engine_corrects_cells_of_a_result_and_later_queries_read_them(self):
        self.store.query("SELECT cikk, 'teljesül' AS allapot FROM szamlaexport_2026_10 "
                         "ORDER BY cikk DESC", name="matrix")
        self.store.set_cells("matrix", "allapot", {1: "nem igazolt"})
        self.assertEqual(self.store.table("matrix")["rows"], [
            ["LOG-002", "teljesül"], ["KAR-008", "nem igazolt"], ["GYÁ-001", "teljesül"]])
        self.assertEqual(self.store.query("SELECT count(*) AS n FROM matrix WHERE allapot = "
                                          "'teljesül'")["rows"], [[2]])
        with self.assertRaisesRegex(TableError, "only a result"):
            self.store.set_cells("szamlaexport_2026_10", "cikk", {0: "x"})
        with self.assertRaisesRegex(TableError, "no such column"):
            self.store.set_cells("matrix", "nincs", {0: "x"})
        with self.assertRaisesRegex(TableError, "no row 3"):
            self.store.set_cells("matrix", "allapot", {3: "x"})
        # 38/2: the engine completes a result with rows; the model's queries still only read
        self.store.append_rows("matrix", [["K07", "eltérés"]])
        self.assertEqual(self.store.table("matrix")["rows"][-1], ["K07", "eltérés"])
        self.assertEqual(self.store.query("SELECT count(*) AS n FROM matrix")["rows"], [[4]])
        with self.assertRaisesRegex(TableError, "only a result"):
            self.store.append_rows("szamlaexport_2026_10", [["x"]])
        with self.assertRaisesRegex(TableError, "needs 2 values"):
            self.store.append_rows("matrix", [["K08"]])
        with self.assertRaises(TableError):
            self.store.query("INSERT INTO matrix VALUES ('K09', 'x')")
        # 42/3: the engine takes rows off a result
        self.store.delete_rows("matrix", [0, 3])
        self.assertEqual(self.store.table("matrix")["rows"], [
            ["KAR-008", "nem igazolt"], ["GYÁ-001", "teljesül"]])
        with self.assertRaisesRegex(TableError, "only a result"):
            self.store.delete_rows("szamlaexport_2026_10", [0])
        with self.assertRaisesRegex(TableError, "no such row"):
            self.store.delete_rows("matrix", [2])
        with self.assertRaises(TableError):
            self.store.query("DELETE FROM matrix")

    def test_a_probe_sees_one_cell_replaced_and_leaves_no_trace(self):
        self.store.query("SELECT cikk, koltseghely, NULL AS megjegyzes FROM "
                         "szamlaexport_2026_10 ORDER BY cikk", name="lista")
        trace = len(self.store.trace())
        query = "SELECT cikk FROM lista WHERE koltseghely <> 'Gyártás' AND megjegyzes = ''"
        self.assertEqual(self.store.probe(query, "lista", "megjegyzes", 0, ""), 0)  # Gyártás
        self.assertEqual(self.store.probe(query, "lista", "megjegyzes", 1, ""), 1)
        self.assertEqual(self.store.probe("WITH x AS (SELECT * FROM lista) " + query.replace(
            "FROM lista", "FROM x"), "lista", "megjegyzes", 2, ""), 1)
        self.assertEqual(self.store.query(query)["rows"], [])
        self.assertEqual(len(self.store.trace()), trace + 1)
        with self.assertRaisesRegex(TableError, "no such result table"):
            self.store.probe(query, "szamlaexport_2026_10", "cikk", 0, "")
        with self.assertRaises(TableError):
            self.store.probe("DELETE FROM lista", "lista", "megjegyzes", 0, "")

    def test_only_reading_is_allowed(self):
        for sql in ("DELETE FROM szamlaexport_2026_10",
                    "UPDATE szamlaexport_2026_10 SET cikk = 'x'",
                    "CREATE TABLE x (a)",
                    "PRAGMA table_info(szamlaexport_2026_10)",
                    "ATTACH DATABASE 'x.db' AS x",
                    "WITH a AS (SELECT 1) INSERT INTO szamlaexport_2026_10 (cikk) SELECT * FROM a",
                    "SELECT * FROM pragma_table_info('szamlaexport_2026_10')",
                    "SELECT load_extension('x')",
                    "VACUUM"):
            with self.subTest(sql=sql), self.assertRaises(TableError):
                self.store.query(sql)
        self.assertEqual(len(self.store.table("szamlaexport_2026_10")["rows"]), 3)

    def test_one_statement_per_query(self):
        with self.assertRaisesRegex(TableError, "one statement"):
            self.store.query("SELECT 1; DELETE FROM szamlaexport_2026_10")
        self.assertEqual(self.store.query("SELECT 1 AS x;")["rows"], [[1]])
        self.assertEqual(len(self.store.table("szamlaexport_2026_10")["rows"]), 3)

    def test_time_and_row_limits(self):
        store = TableStore(sql_timeout=0.2, max_result_rows=5)
        self.addCleanup(store.close)
        with self.assertRaisesRegex(TableError, "longer than"):
            store.query("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) "
                        "SELECT count(*) FROM n")
        with self.assertRaisesRegex(TableError, "more than 5 rows"):
            store.query("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n "
                        "WHERE x < 6) SELECT x FROM n")
        self.assertEqual(store.query("SELECT 1 AS ok")["rows"], [[1]])
        small = TableStore(max_total_rows=2)
        self.addCleanup(small.close)
        with self.assertRaisesRegex(TableError, "too many rows"):
            small.load("t", ["a"], [[1], [2], [3]])

    def test_round_half_up_after_summing(self):
        self.assertEqual([tablestore.round_half_up(v) for v in (0.5, 1.5, 2.5, -2.5, None)],
                         [1, 2, 3, -3, None])
        self.assertEqual(tablestore.round_half_up(2.675, 2), 2.68)
        self.assertEqual(tablestore.round_half_up(1000 * 1.005), 1005)  # 1004.9999999999999
        self.assertEqual(tablestore.round_half_up(1250, -2), 1300)
        self.store.load("parts", ["v"], [[0.4], [0.4], [0.4]])
        row = self.store.query("SELECT round_half_up(sum(v)) AS sum_then_round, "
                               "sum(round_half_up(v)) AS round_then_sum FROM parts")["rows"][0]
        self.assertEqual(row, [1, 0])

    def test_date_functions(self):
        row = self.store.query(
            "SELECT days_between('2026-09-30', '2026-10-02'), add_days('2026-12-31', 1), "
            "add_months('2026-01-31', 1), add_months('2024-03-31', -1), "
            "iso_week('2026-12-31'), iso_year('2027-01-01'), add_months('nonsense', 1)")["rows"][0]
        self.assertEqual(row, [2, "2027-01-01", "2026-02-28", "2024-02-29", 53, 2026, None])

    def test_dates_written_in_the_common_forms_are_read(self):
        """AJ7: driver data sheets wrote their expiries as 10/03/2027, 2027.03.10. and
        '2027. március 10.'; the model's own substr() rebuilding dropped a quarter of them."""
        forms = ["2027-03-10", "2027.03.10.", "10/03/2027", "10.03.2027", "10-03-2027",
                 "2027. március 10.", "2027. márc. 10.", "10 March 2027", "March 10, 2027",
                 "10. März 2027", "10. marts 2027"]
        self.store.load("forms", ["d"], [[form] for form in forms])
        rows = self.store.query("SELECT to_date(d), days_between('2027-03-01', d) FROM forms")
        self.assertEqual(rows["rows"], [["2027-03-10", 9]] * len(forms))
        self.assertNotIn("unread_dates", rows)
        row = self.store.query("SELECT to_date('03/20/2027'), to_date('01/02/2027'), "
                               "to_date('31/02/2027'), to_date('BJ-11-1370')")["rows"][0]
        self.assertEqual(row, ["2027-03-20", "2027-02-01", None, None])

    def test_a_column_of_dates_is_typed_when_its_day_order_is_settled(self):
        self.store.load("dmy", ["d"], [["20/12/2026"], ["01/02/2027"]])
        self.store.load("mdy", ["d"], [["12/20/2026"], ["01/02/2027"]])
        self.store.load("open", ["d"], [["01/02/2027"], ["03/04/2027"]])
        self.store.load("mixed", ["d"], [["10.03.2027"], ["2027. február 28."], ["2027-01-05"]])
        found = {name: self.store.table(name)["rows"] for name in ("dmy", "mdy", "mixed")}
        self.assertEqual(found["dmy"], [[2, "2026-12-20"], [3, "2027-02-01"]])
        self.assertEqual(found["mdy"], [[2, "2026-12-20"], [3, "2027-01-02"]])
        self.assertEqual(found["mixed"], [[2, "2027-03-10"], [3, "2027-02-28"], [4, "2027-01-05"]])
        self.assertIn("d text", self.store.schema_text(["open"]))

    def test_unread_dates_of_a_query_are_reported(self):
        self.store.load("sheet", ["code", "d"], [["BJ-11-1370", "20/12/2026"],
                                                 ["INV-2027-0001", "2027.13.01."]])
        result = self.store.query(
            "SELECT substr(d, 7, 4) || '-' || substr(d, 1, 2) || '-' || substr(d, 4, 2) AS x, "
            "replace(d, '.', '-') AS y, days_between('2026-12-13', d) AS n, to_date(code) AS c "
            "FROM sheet")
        self.assertEqual(result["unread_dates"], ["2026-20-12", "2027-13-01-", "2027.13.01."])
        self.assertEqual(self.store.trace()[-1]["unread_dates"], result["unread_dates"])
        self.assertNotIn("unread_dates", self.store.query("SELECT to_date(code) FROM sheet"))

    def test_strftime_week_is_the_iso_week(self):
        # X1: SQLite's %W made 2026-11-23..28 (ISO week 48) week 47
        self.store.load("days", ["datum"], [["2026-11-23"], ["2026-11-28"], ["2027-01-01"]])
        rows = self.store.query(
            "SELECT strftime('%W', datum) AS w, STRFTIME('%Y-W%W', datum) AS label, "
            "strftime('%Y-%m-%d %W', datum) AS dated, strftime('%W', datum, '+7 days') AS next, "
            "strftime('%V %G %u', datum) AS v, strftime('%m', datum) AS m FROM days")["rows"]
        self.assertEqual(rows, [
            ["48", "2026-W48", "2026-11-23 48", "49", "48 2026 1", "11"],
            ["48", "2026-W48", "2026-11-28 48", "49", "48 2026 6", "11"],
            ["53", "2026-W53", "2027-01-01 53", "01", "53 2026 5", "01"]])
        row = self.store.query("SELECT strftime('%W', '2026.11.23.'), strftime('%W', 'x'), "
                               "strftime('%W', NULL)")["rows"][0]
        self.assertEqual(row, ["48", None, None])
        self.assertIn("strftime('%W'", self.store.trace()[0]["sql"])

    def test_fold_compares_names_loosely(self):
        row = self.store.query(
            "SELECT fold('  Kéztörlő   KARTON ') = fold('kéztörlő karton'), fold('Árfolyam'), "
            "fold(NULL), fold(12.0)")["rows"][0]
        self.assertEqual(row, [1, "arfolyam", None, "12"])

    def test_in_period(self):
        row = self.store.query(
            "SELECT in_period('2026-09-15', '2026-09'), in_period('2026-09 HUF', '2026-09'), "
            "in_period('2026-10', '2026-1'), in_period('2026-10', '2026-10'), "
            "in_period(NULL, '2026-10')")["rows"][0]
        self.assertEqual(row, [1, 1, 0, 1, None])

    def test_trace_records_queries_and_errors(self):
        self.store.query("SELECT cikk FROM szamlaexport_2026_10", name="cikkek")
        with self.assertRaises(TableError):
            self.store.query("SELECT nincs FROM szamlaexport_2026_10")
        trace = self.store.trace()
        self.assertEqual([(t["seq"], t["name"], t["rows"], t["sources"]) for t in trace],
                         [(1, "cikkek", 3, ["szamlaexport_2026_10"]), (2, None, None, [])])
        self.assertIn("no such column", trace[1]["error"])
        self.assertGreaterEqual(trace[0]["seconds"], 0)

    def test_a_clone_holds_the_tables_and_keeps_its_results_to_itself(self):
        self.store.query("SELECT cikk FROM szamlaexport_2026_10")
        copy = self.store.clone()
        self.addCleanup(copy.close)
        self.assertEqual(copy.table(self.entry["name"])["rows"],
                         self.store.table(self.entry["name"])["rows"])
        self.assertEqual([], copy.trace())
        found = copy.query("SELECT SUM(netto_devizaban) s, days_between(MIN(datum), "
                           "MAX(datum)) d FROM szamlaexport_2026_10")
        self.assertEqual([[26079105.86, 2]], found["rows"])
        self.assertEqual("r2", found["name"])
        self.assertNotIn("r2", [entry["name"] for entry in self.store.catalog()])
        self.assertEqual("r2", self.store.query("SELECT 1 x")["name"])


class SummaryRowsTest(unittest.TestCase):
    """R-K2: a pack table's subtotal and total rows stay out of its data."""

    HEADER = ["Év", "Partner", "Nettó"]
    ROWS = [[2023, "Bramac", "100"], [None, "Total Kft.", "40"], ["2023 Összeg", None, "140"],
            [2024, "Bramac", "70,5"], ["2024 Összeg", None, "70,5"],
            ["Összeredmény", None, "210,5"]]

    def setUp(self):
        self.store = TableStore()
        self.addCleanup(self.store.close)

    def test_summary_rows_go_to_their_own_table(self):
        entry = self.store.load("forgalom", self.HEADER, self.ROWS, summaries=True,
                                row_numbers=[5, 6, 7, 8, 9, 10],
                                source={"file": "f.xlsx", "sheet": "2023", "notes": ["x"]})
        self.assertEqual(entry["rows"], 3)
        self.assertEqual(self.store.table("forgalom")["rows"], [
            [5, 2023, "Bramac", 100], [6, 2023, "Total Kft.", 40], [8, 2024, "Bramac", 70.5]])
        self.assertEqual(self.store.query("SELECT sum(netto) AS s FROM forgalom")["rows"],
                         [[210.5]])
        summary = entry["summary"]
        self.assertEqual((summary["table"], summary["subtotal"], summary["total"],
                          summary["group"], summary["filled"], summary["unverified"]),
                         ("forgalom_totals", 2, 1, 0, ["ev"], []))
        self.assertEqual(summary["totals"], [{"row": 10, "label": "Összeredmény",
                                              "values": {"netto": 210.5}, "verified": True}])
        totals = self.store.table("forgalom_totals")
        self.assertEqual(totals["columns"], ["_row", "_row_kind", "ev", "partner", "netto"])
        self.assertEqual([row[:2] for row in totals["rows"]],
                         [[7, "subtotal"], [9, "subtotal"], [10, "total"]])
        catalog = {item["name"]: item for item in self.store.catalog()}
        self.assertEqual(catalog["forgalom_totals"]["summary_of"], "forgalom")
        self.assertEqual(catalog["forgalom_totals"]["source"],
                         {"file": "f.xlsx", "sheet": "2023", "summary_of": "forgalom"})
        self.assertEqual(self.store.origins("forgalom_totals"), ["forgalom_totals"])

    def test_the_total_row_keeps_its_ratios_apart(self):
        entry = self.store.load("lapok", ["Lap", "2022", "2023", "Változás %"],
                                [["Bramac", 200, 100, -50], ["Villas", 100, 80, -20],
                                 ["Összeredmény", 300, 180, -40]], summaries=True)
        self.assertEqual(entry["summary"]["totals"], [{
            "row": 4, "label": "Összeredmény", "values": {"c_2022": 300, "c_2023": 180},
            "verified": True, "ratios": {"valtozas": -40}}])

    def test_a_total_row_its_rows_do_not_add_up_to_keeps_their_sum(self):
        # 45/2 (AG2): the file's Összeredmény holds more than its rows; the planner is told
        entry = self.store.load("lapok", ["Lap", "2022", "2023"],
                                [["Bramac", 200, 100], ["Villas", 100, 80],
                                 ["Összeredmény", 300, 185]], summaries=True)
        self.assertEqual(entry["summary"]["totals"][0]["rows_sum"], {"c_2023": 180})
        self.assertEqual(entry["summary"]["totals"][0]["values"], {"c_2022": 300, "c_2023": 185})

    def test_without_summaries_or_summary_rows_nothing_changes(self):
        entry = self.store.load("nyers", self.HEADER, self.ROWS)
        self.assertEqual((entry["rows"], "summary" in entry), (6, False))
        entry = self.store.load("sima", ["Partner", "Nettó"], [["Total", 1], ["Alfa", 2]],
                                summaries=True)
        self.assertEqual((entry["rows"], "summary" in entry), (2, False))
        self.assertEqual([item["name"] for item in self.store.catalog()], ["nyers", "sima"])

    def test_a_name_at_the_length_limit_keeps_its_totals_apart(self):
        """Q6: <name>_totals cut to the length limit came back as <name> itself."""
        for length in (46, 47, 48, 60):
            store = TableStore()
            self.addCleanup(store.close)
            entry = store.load("h" * length, self.HEADER, self.ROWS, summaries=True)
            totals = entry["summary"]["table"]
            self.assertNotEqual(totals, entry["name"])
            self.assertTrue(totals.endswith("_totals"), totals)
            self.assertLessEqual(len(totals), 48)
            self.assertEqual(store.table(totals)["columns"][:2], ["_row", "_row_kind"])

    def test_the_row_limit_counts_the_summary_rows(self):
        small = TableStore(max_total_rows=5)
        self.addCleanup(small.close)
        with self.assertRaisesRegex(TableError, "too many rows: 6 more"):
            small.load("forgalom", self.HEADER, self.ROWS, summaries=True)


if __name__ == "__main__":
    unittest.main()
