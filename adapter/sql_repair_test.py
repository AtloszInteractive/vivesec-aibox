import sqlite3
import unittest

import sql_repair


def rows(sql):
    con = sqlite3.connect(":memory:")
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


class RepairTest(unittest.TestCase):
    def test_a_comma_after_the_last_column_of_a_union_part_is_dropped(self):
        """X33: UC04's matrix on the .50 had `... AS szovegjavaslat,` before UNION ALL."""
        bad = ("SELECT * FROM (SELECT 1 AS sorrend, 'a' AS pont, UNION ALL "
               "SELECT 2, 'b', UNION ALL SELECT 3, 'c') ORDER BY sorrend")
        with self.assertRaises(sqlite3.OperationalError):
            rows(bad)
        fixed, done = sql_repair.repair(bad)
        self.assertEqual(rows(fixed), [(1, "a"), (2, "b"), (3, "c")])
        self.assertEqual(done, ["a comma before UNION"])

    def test_order_by_inside_a_part_and_a_part_in_parentheses_are_wrapped(self):
        for bad, expected in (
                ("SELECT 2 AS n ORDER BY n LIMIT 1 UNION ALL SELECT 1 ORDER BY n",
                 sql_repair.ORDER_IN_PART % "UNION ALL"),
                ("(SELECT 2 AS n) UNION (SELECT 1) ORDER BY n",
                 sql_repair.PART_IN_PARENTHESES % "UNION")):
            with self.assertRaises(sqlite3.OperationalError):
                rows(bad)
            fixed, done = sql_repair.repair(bad)
            self.assertEqual(rows(fixed), [(1,), (2,)])
            self.assertEqual(done, [expected])

    def test_string_literals_quoted_names_and_valid_queries_are_left_alone(self):
        for sql in ("SELECT 'a, UNION' AS x, \"b,\" FROM t",
                    "SELECT a, b FROM t UNION ALL SELECT c, d FROM u ORDER BY 1",
                    "SELECT * FROM (SELECT 1 ORDER BY 1 LIMIT 1) UNION SELECT 2",
                    "SELECT x -- a, \nFROM t",
                    "SELECT sum(x) OVER (ORDER BY y) FROM t UNION ALL SELECT 1"):
            self.assertIsNone(sql_repair.repair(sql), sql)

    def test_full_width_punctuation_outside_literals_is_written_in_ascii(self):
        """36/1 (Z1): "，" between two columns stops SQLite ("unrecognized token")."""
        bad = ("SELECT 1 AS a，2 AS b、'x，y' AS c，\"d，e\"　AS f "
               "UNION ALL SELECT 3，4，'z'，5 -- ok，")
        with self.assertRaises(sqlite3.OperationalError):
            rows(bad)
        fixed, done = sql_repair.repair(bad)
        self.assertEqual(rows(fixed), [(1, 2, "x，y", "d，e"), (3, 4, "z", 5)])
        self.assertEqual(done, ["full-width punctuation (U+FF0C, U+3001, U+3000)"])
        self.assertEqual(sql_repair.narrow(bad), (fixed, done))
        # letters and digits are left alone: an unquoted name may hold them
        self.assertIsNone(sql_repair.narrow("SELECT ｘ１, 'a，' FROM t"))

    def test_a_total_filter_keeps_null_detail_rows(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.execute("CREATE TABLE amounts(label TEXT, amount INTEGER)")
        con.executemany("INSERT INTO amounts VALUES (?, ?)",
                        [(None, 100), ("Összesen", 100)])
        sql = ("SELECT SUM(amount) FROM amounts WHERE label != 'Összesen'")
        self.assertEqual(con.execute(sql).fetchone(), (None,))
        fixed, done = sql_repair.null_safe_totals(sql)
        self.assertEqual(con.execute(fixed).fetchone(), (100,))
        self.assertEqual(done, [sql_repair.NULL_TOTAL_FILTER % "Összesen"])
        self.assertIsNone(sql_repair.null_safe_totals(fixed))
        self.assertIsNone(sql_repair.null_safe_totals(
            "SELECT amount FROM amounts WHERE status != 'Összesítettés'"))
        literal = "SELECT 'label != ''Összesen''' AS example"
        self.assertIsNone(sql_repair.null_safe_totals(literal))
        self.assertIsNone(sql_repair.null_safe_totals(
            "-- label != 'Összesen'\nSELECT amount FROM amounts"))

    def test_a_postgres_derived_column_list_and_subscripts_become_sqlite(self):
        """40/1 (AC1): UC04's matrix on the .57 was `tema['Szint'] AS "Szint" FROM
        (VALUES ...) AS tema("Téma", "Szint")`, refused ("near "AS"") four times."""
        bad = ("SELECT tema.Téma, tema['Szint'] AS \"Szint\" FROM (VALUES\n"
               "  -- ===== A =====\n  ('a', 'Piros'),\n  ('b (x)', 'Sárga')\n"
               ") AS tema(\"Téma\", \"Szint\") ORDER BY 1")
        with self.assertRaises(sqlite3.OperationalError):
            rows(bad)
        fixed, done = sql_repair.repair(bad)
        self.assertEqual(rows(fixed), [("a", "Piros"), ("b (x)", "Sárga")])
        self.assertEqual(done, [sql_repair.SUBSCRIPT % "tema", sql_repair.DERIVED % "tema"])
        fixed, _ = sql_repair.repair("SELECT v.n FROM (SELECT 1 UNION ALL SELECT 2) v (n)")
        self.assertEqual(rows(fixed), [(1,), (2,)])
        # an alias in brackets and a function after a subquery are left alone
        for sql in ("SELECT a [x] FROM t", "SELECT a AS['x'] FROM t",
                    "SELECT * FROM (SELECT 1) AS s JOIN (SELECT 2) AS u ON (1)"):
            self.assertIsNone(sql_repair.repair(sql), sql)


class SyntaxHintTest(unittest.TestCase):
    def test_the_hint_shows_what_stands_before_the_token_sqlite_names(self):
        sql = "SELECT 'x UNION y' AS a, UNION ALL SELECT 2"
        hint = sql_repair.syntax_hint(sql, 'near "UNION": syntax error')
        self.assertIn("it stands 1 times", hint)
        self.assertIn("AS a, >>UNION<<", hint)
        self.assertIn("no comma after its last column", hint)
        self.assertEqual(sql_repair.syntax_hint(sql, "no such column: b"), "")


class ArityHintTest(unittest.TestCase):
    def test_a_three_argument_instr_points_to_split_part(self):
        hint = sql_repair.arity_hint("wrong number of arguments to function instr()")
        self.assertIn("split_part(text, separator, n)", hint)
        self.assertEqual(sql_repair.arity_hint("no such column: b"), "")


if __name__ == "__main__":
    unittest.main()
