"""Questions over the rows of an imported register (52/10, AJ10).

A made-up fault ticket register of 120 records, the traps of the customer test:
the same fault back on the same machine after 4 and after exactly 7 days (counted),
after 8 days, on another machine or as another code (not counted); a supplier on
two lines, one on two machines of one line, two suppliers of one name and other
company forms, tickets with no supplier. The model is scripted: these tests hold
the box's side (the rows loaded whole and typed, the query run, asked again on an
error or an empty result, the result and its records cited, what the caller may
not see left out), not the quality of a real model's query.
"""
import datetime
import unittest

import orchestrator
import record_table

HEADER = ["Jegy", "Dátum", "Gép", "Hibakód", "Karbantartó", "Beszállító", "Lot",
          "Állásidő (perc)"]
FOLDER = "/storage/drives/gyar/hibajegyek"
TRAPS = [
    # the same fault back on the same machine within 7 days: Kovács (4), Tóth (7)
    ("2026-09-01", "Sor 1 / G01", "E12", "Kovács Béla", "Alfa Kft.", "L-101", "45"),
    ("2026-09-05", "Sor 1 / G01", "E12", "Szabó Ede", "Alfa Kft.", "L-102", "30"),
    ("2026-09-25", "Sor 3 / G06", "E09", "Tóth Gergely", "Alfa Kft.", "L-103", "20"),
    ("2026-10-02", "Sor 3 / G06", "E09", "Nagy Anna", "Alfa Kft.", "L-104", "25"),
    # after 8 days: no
    ("2026-09-10", "Sor 2 / G04", "E07", "Szabó Ede", "Béta Zrt.", "L-201", "60"),
    ("2026-09-18", "Sor 2 / G04", "E07", "Kovács Béla", "Béta Zrt.", "L-202", "15"),
    # the same code on another machine, another code on the same machine: no
    ("2026-09-20", "Sor 2 / G03", "E03", "Nagy Anna", "Béta Zrt.", "L-203", "35"),
    ("2026-09-22", "Sor 2 / G04", "E03", "Varga Pál", "", "", "10"),
    ("2026-09-23", "Sor 2 / G03", "E05", "Varga Pál", "", "", "12"),
    # one name, two suppliers, one line each
    ("2026-10-05", "Sor 1 / G02", "E21", "Varga Pál", "Gamma Bt.", "L-301", "40"),
    ("2026-10-07", "Sor 4 / G08", "E22", "Varga Pál", "Gamma Kft.", "L-302", "40"),
]
FILLER = {1: ("Delta Kft.", "Sor 1 / G02"), 2: ("Epszilon Kft.", "Sor 2 / G03"),
          3: ("Zéta Kft.", "Sor 3 / G05"), 4: ("Éta Kft.", "Sor 4 / G07")}
PEOPLE = ["Kovács Béla", "Szabó Ede", "Tóth Gergely", "Nagy Anna", "Varga Pál"]


def tickets():
    """120 rows: the traps, then filler tickets each with a code of its own and the
    one supplier of its line (no repeat, no supplier on two lines)."""
    rows = [list(t) for t in TRAPS]
    day = datetime.date(2026, 8, 1)
    n = 0
    while len(rows) < 120:
        line = n % 4 + 1
        supplier, machine = FILLER[line]
        rows.append([(day + datetime.timedelta(days=n % 90)).isoformat(), machine,
                     "F%03d" % n, PEOPLE[n % len(PEOPLE)], supplier if n % 7 else "",
                     "L-9%02d" % n if n % 7 else "", str(10 + n % 50)])
        n += 1
    return [["HJ-%03d" % (i + 1)] + r for i, r in enumerate(rows)]


def source(rows=None, visible_rows=None, from_text=0):
    rows = tickets() if rows is None else rows
    return {"id": "hibajegyek", "title": "Hibajegyek", "label": {}, "key_columns": ["Jegy"],
            "columns": list(HEADER), "count": len(rows), "from_text": from_text,
            "folders": [FOLDER],
            "rows": [{"record": "rec:%d" % i, "path": "%s/~records/hibajegyek/%04d" % (FOLDER, i),
                      "corpus_id": "c1", "title": "Hibajegyek", "values": r}
                     for i, r in enumerate(rows)]}


REPEAT_SQL = (
    "SELECT a.karbantarto AS karbantarto, count(*) AS esetek, "
    "group_concat(a._row || ',' || b._row) AS record_rows "
    "FROM hibajegyek a JOIN hibajegyek b ON a._row <> b._row AND a.gep = b.gep "
    "AND a.hibakod = b.hibakod AND b.datum > a.datum "
    "AND days_between(a.datum, b.datum) BETWEEN 0 AND 7 "
    "GROUP BY a.karbantarto ORDER BY a.karbantarto")
LINES_SQL = (
    "SELECT beszallito, count(DISTINCT substr(gep, 1, instr(gep, ' /') - 1)) AS sorok, "
    "group_concat(_row) AS record_rows FROM hibajegyek "
    "WHERE beszallito IS NOT NULL AND beszallito <> '' GROUP BY beszallito "
    "HAVING count(DISTINCT substr(gep, 1, instr(gep, ' /') - 1)) > 1")


class Script:
    """A model that answers with the given replies in turn and keeps what it saw."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, system, user):
        self.seen.append((system, user))
        return self.replies.pop(0) if self.replies else '{"sql": ""}'


def reply(sql, computes="the rows"):
    import json
    return json.dumps({"sql": sql, "computes": computes})


def everything(path):
    return True


class ComputeTest(unittest.TestCase):
    def test_the_repeat_within_seven_days_is_computed_on_every_row(self):
        model = Script(reply(REPEAT_SQL, "maintainers whose repair the same fault followed"))
        out = record_table.compute("Melyik karbantartó javítása után tér vissza ugyanaz a "
                                   "hiba 7 napon belül?", "", [source()], everything, model)
        head = out["contexts"][0]
        self.assertEqual(record_table.ORIGIN, head["origin"])
        self.assertIn("EVERY row", head["text"])
        self.assertIn("120 records", head["text"])
        self.assertIn("- Kovács Béla | 1 | records: HJ-001, HJ-002", head["text"])
        self.assertIn("- Tóth Gergely | 1 | records: HJ-003, HJ-004", head["text"])
        # the 8-day return, another machine, another code: none of them
        self.assertEqual(2, out["info"]["rows"])
        self.assertNotIn("Szabó Ede |", head["text"])
        cited = [c["text"] for c in out["contexts"][1:]]
        self.assertEqual(4, len(cited))
        self.assertIn("Jegy: HJ-001; Dátum: 2026-09-01; Gép: Sor 1 / G01; Hibakód: E12; "
                      "Karbantartó: Kovács Béla; Beszállító: Alfa Kft.; Lot: L-101; "
                      "Állásidő (perc): 45", cited)
        self.assertTrue(all(c["source_path"].startswith(FOLDER + "/~records/")
                            for c in out["contexts"]))
        self.assertEqual(["Kovács Béla", "Tóth Gergely"], out["labels"])
        # the model saw the schema with typed dates and every row counted, not the rows
        system, user = model.seen[0]
        self.assertIn("days_between", system)
        self.assertIn("TABLE hibajegyek (120 rows", user)
        self.assertIn("datum date (Dátum)", user)
        self.assertNotIn("HJ-050", user)

    def test_one_supplier_name_with_another_company_form_is_another_supplier(self):
        out = record_table.compute("Melyik beszállító szerepel több gyártósoron?", "",
                                   [source()], everything, Script(reply(LINES_SQL)))
        head = out["contexts"][0]["text"]
        self.assertEqual(1, out["info"]["rows"])
        self.assertIn("- Alfa Kft. | 2 | records: HJ-001, HJ-002, HJ-003, HJ-004", head)
        self.assertNotIn("Gamma", head)
        self.assertNotIn("Béta", head)
        self.assertRegex(head, r'The column "Beszállító" is empty in \d+ of the 120 records')
        self.assertNotIn("is empty in", record_table.compute(
            "?", "", [source()], everything, Script(reply(REPEAT_SQL)))["contexts"][0]["text"])

    def test_an_empty_value_is_no_group_of_the_result(self):
        sql = ("SELECT beszallito, count(DISTINCT gep) AS gepek, group_concat(_row) AS "
               "record_rows FROM hibajegyek GROUP BY beszallito HAVING count(DISTINCT gep) > 1")
        out = record_table.compute("?", "", [source()], everything, Script(reply(sql)))
        text = out["contexts"][0]["text"]
        self.assertIn("1 result row with an empty beszallito left out", text)
        self.assertNotIn("\n-  |", text)
        self.assertIn("- Alfa Kft. | 2", text)
        self.assertEqual(2, out["info"]["rows"])  # Alfa (2 lines) and Béta (2 machines)

    def test_a_failing_query_is_asked_again_with_the_error(self):
        model = Script(reply("SELECT nincs FROM hibajegyek"), reply(LINES_SQL))
        out = record_table.compute("Melyik beszállító?", "", [source()], everything, model)
        self.assertEqual((2, 1), (out["info"]["tries"], out["info"]["rows"]))
        self.assertIn("IT FAILED: no such column: nincs", model.seen[1][1])

    def test_an_empty_result_is_checked_once_and_then_said_as_none(self):
        none = ("SELECT beszallito, '' AS record_rows FROM hibajegyek "
                "WHERE beszallito = 'Omega Kft.'")
        model = Script(reply(none), reply(none))
        out = record_table.compute("Szerepel az Omega Kft.?", "", [source()], everything, model)
        self.assertEqual(2, out["info"]["tries"])
        self.assertIn("IT RETURNED NO ROWS", model.seen[1][1])
        self.assertIn("No record meets the question", out["contexts"][0]["text"])
        self.assertEqual(1, len(out["contexts"]))

    def test_a_query_that_never_runs_is_a_note_not_a_none(self):
        bad = reply("DELETE FROM hibajegyek")
        out = record_table.compute("Melyik?", "", [source()], everything, Script(bad, bad, bad))
        self.assertEqual([], out["contexts"])
        self.assertEqual(record_table.MAX_TRIES, out["info"]["tries"])
        self.assertIn("Do not state a count", out["notes"][0])

    def test_rows_the_caller_may_not_see_are_not_loaded(self):
        hidden = {"%s/~records/hibajegyek/%04d" % (FOLDER, i) for i in (0, 1)}
        out = record_table.compute("?", "", [source()], lambda p: p not in hidden,
                                   Script(reply(REPEAT_SQL)))
        self.assertEqual(118, out["info"]["records"])
        self.assertNotIn("Kovács Béla", out["contexts"][0]["text"])
        self.assertNotIn("HJ-001", "".join(c["text"] for c in out["contexts"]))

    def test_rows_read_from_the_text_and_a_cut_register_are_said(self):
        out = record_table.compute("?", "", [source(from_text=3)], everything,
                                   Script(reply(LINES_SQL)), truncated=True)
        text = out["contexts"][0]["text"]
        self.assertIn("3 records were imported before", text)
        self.assertIn("covers the first 120", text)


class PlannerTest(unittest.TestCase):
    def test_the_tool_is_offered_only_with_a_visible_register(self):
        self.assertEqual("", record_table.planner_line([]))
        line = record_table.planner_line([source()])
        self.assertIn('"Hibajegyek" (120 records; columns: Jegy, Dátum, Gép', line)
        self.assertEqual(1, orchestrator.parse_plan(
            '{"action": "tools", "calls": [{"tool": "records", "args": {"source": "Hibajegyek",'
            ' "question": "Q"}}]}')["calls"].__len__())
        seen = record_table.visible_sources({"sources": [source()]}, lambda p: False)
        self.assertEqual([], seen)

    def test_pick_by_name_else_all(self):
        other = dict(source(), id="szallitas", title="Szállítások")
        self.assertEqual(["hibajegyek"], [s["id"] for s in record_table.pick(
            [source(), other], "hibajegyek")])
        self.assertEqual(2, len(record_table.pick([source(), other], "")))


class FakeGraph:
    def __init__(self):
        self.posts = []

    def post(self, path, body):
        self.posts.append((path, body))
        if path == "/query/records":
            return {"sources": [source()], "truncated": False}
        return {}


class RunTest(unittest.TestCase):
    def test_the_run_computes_and_cites_outside_the_facts_cap(self):
        client = FakeGraph()
        run = orchestrator.Run(client, {"corpus_ids": ["c1"], "access": None}, everything,
                               "Hungarian", max_facts=2,
                               message="Melyik karbantartó után tér vissza a hiba 7 napon "
                                       "belül?",
                               record_sources=[dict(source(), rows=None)],
                               table_model=Script(reply(REPEAT_SQL)))
        run.run([{"tool": "records", "args": {"source": "Hibajegyek"}}])
        contexts = run.output()
        self.assertEqual(record_table.ORIGIN, contexts[0]["origin"])
        self.assertEqual(5, len(contexts))
        self.assertEqual(("/query/records", "hibajegyek", 5000),
                         (client.posts[0][0], client.posts[0][1]["source"],
                          client.posts[0][1]["limit"]))
        info = run.info()
        self.assertEqual(2, info["record_tables"][0]["rows"])
        self.assertEqual("records", info["calls"][0]["tool"])
        self.assertIn("Kovács Béla", run.summary())

    def test_without_a_register_the_tool_says_so(self):
        run = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c1"]}, everything)
        run.run([{"tool": "records", "args": {}}])
        self.assertIn("No imported register", run.output()[0]["text"])


if __name__ == "__main__":
    unittest.main()
