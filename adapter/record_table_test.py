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
import time
import unittest

import gpu_gate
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


M10_HEADERS = {
    "HU": ["Jegyszám", "Dátum", "Gyártósor", "Gép azonosító", "Gép neve", "Hibakód",
           "Hiba leírása", "Karbantartó", "Alkatrész", "Beszállító",
           "Alkatrész tétel", "Állásidő (perc)", "Lezárva"],
    "EN": ["Ticket no.", "Date", "Line", "Machine ID", "Machine name", "Fault code",
           "Fault description", "Technician", "Part", "Supplier", "Part lot",
           "Downtime (min)", "Closed"],
}


def m10_source(language):
    """120 synthetic records with the real HU/EN CSV shape, not the customer values."""
    qualified = [
        ("L1", "Lot-A", 100), ("L2", "Lot-A", 120),
        ("L4", "Lot-A", 140), ("L1", "Lot-A", 180),
        ("L2", "Lot-B", 100), ("L4", "Lot-B", 95), ("L1", "Lot-B", 110),
    ]
    rows = [["T-%03d" % (i + 1), "2026-10-01", line, "M-%d" % i, "Press",
             "F1", "test fault", "K. Anna", "Valve", "Túzok Hidraulika Kft.",
             lot, str(downtime), "Yes"]
            for i, (line, lot, downtime) in enumerate(qualified)]
    for i in range(8):
        rows.append(["T-%03d" % (len(rows) + 1), "2026-10-02", "L%d" % (i % 4 + 1),
                     "T-%d" % i, "Trap", "F2", "blank lot", "K. Béla", "Seal",
                     "Réti Alkatrész Bt.", "", str(10 + i), "Yes"])
    while len(rows) < 120:
        n = len(rows)
        rows.append(["T-%03d" % (n + 1), "2026-10-03", "L%d" % (n % 4 + 1),
                     "F-%d" % n, "Filler", "F%d" % n, "other", "K. Cecil",
                     "Part", "Egyedi %03d Kft." % n, "X-%03d" % n,
                     str(5 + n % 10), "Yes"])
    columns = M10_HEADERS[language]
    return {"id": "fault_tickets", "title": "Fault tickets", "label": {},
            "key_columns": [columns[0]], "columns": columns, "count": len(rows),
            "from_text": 0, "folders": [FOLDER],
            "rows": [{"record": "m10:%d" % i, "path": "%s/~records/fault_tickets/%04d"
                      % (FOLDER, i), "corpus_id": "c1", "title": "Fault tickets",
                      "values": row} for i, row in enumerate(rows)]}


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

    def test_fallback_keeps_every_computed_result_row(self):
        rows = [
            ["J-%d" % number, "2026-10-%02d" % number, "L1 / M%d" % number,
             "F%d" % number, "K%d" % number, "Supplier %d" % number,
             "Lot %d" % number, str(number * 10)]
            for number in range(1, 6)
        ]
        sql = (
            "SELECT beszallito, lot, COUNT(*) AS tickets, SUM(allasido_perc) AS downtime, "
            "group_concat(_row) AS record_rows FROM hibajegyek "
            "GROUP BY beszallito, lot ORDER BY beszallito"
        )
        out = record_table.compute(
            "List every supplier and lot", "", [source(rows)], everything,
            Script(reply(sql)))
        head = out["contexts"][0]
        self.assertEqual(3, sum(line.startswith("- ") for line in head["display"].splitlines()))
        for number in range(1, 6):
            self.assertIn("Supplier %d | Lot %d | 1 | %d" % (
                number, number, number * 10), head["fallback"])

        import service
        self.assertEqual(head["fallback"], service._record_table_answer_fallback(
            out["contexts"]))

    def test_empty_lot_is_not_a_group_for_hu_and_en_headers(self):
        for language, columns in (
                ("HU", ("beszallito", "alkatresz_tetel", "gyartosor",
                        "allasido_perc")),
                ("EN", ("supplier", "part_lot", "line", "downtime_min"))):
            with self.subTest(language=language):
                supplier, lot, line, downtime = columns
                sql = (
                    "SELECT {supplier}, {lot}, COUNT(DISTINCT {line}) AS lines, "
                    "COUNT(DISTINCT _row) AS tickets, SUM({downtime}) AS downtime, "
                    "group_concat(_row) AS record_rows FROM fault_tickets "
                    "GROUP BY {supplier}, {lot} "
                    "HAVING COUNT(DISTINCT {line}) > 1").format(
                        supplier=supplier, lot=lot, line=line, downtime=downtime)
                out = record_table.compute(
                    "Which supplier's same part lot failed on more than one line?", "",
                    [m10_source(language)], everything, Script(reply(sql)))
                text = out["contexts"][0]["text"]
                self.assertEqual(120, out["info"]["records"])
                self.assertEqual(2, out["info"]["rows"])
                self.assertIn("Túzok Hidraulika Kft. | Lot-A | 3 | 4 | 540", text)
                self.assertIn("Túzok Hidraulika Kft. | Lot-B | 3 | 3 | 305", text)
                self.assertNotIn("Réti Alkatrész", text)
                self.assertIn("result row with an empty %s left out" % lot, text)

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


# 53/2 (AK7): a self-join on the supplier counts each ticket once per ticket of another
# line: Alfa Kft. (4 tickets, 2 lines) came back with 8 tickets and twice its downtime.
PAIRED_SQL = (
    "SELECT a.beszallito, COUNT(*) AS jegyek, SUM(a.allasido_perc) AS allasido, "
    "group_concat(DISTINCT a._row) AS record_rows "
    "FROM hibajegyek a JOIN hibajegyek b ON a.beszallito = b.beszallito "
    "AND substr(a.gep, 1, 5) <> substr(b.gep, 1, 5) "
    "WHERE a.beszallito <> '' GROUP BY a.beszallito")
ONCE_SQL = (
    "SELECT beszallito, COUNT(*) AS jegyek, SUM(allasido_perc) AS allasido, "
    "group_concat(_row) AS record_rows FROM hibajegyek WHERE beszallito <> '' "
    "GROUP BY beszallito HAVING COUNT(DISTINCT substr(gep, 1, 5)) > 1")


class MultipliedTest(unittest.TestCase):
    QUESTION = "Melyik beszállító alkatrésze hibázik több soron, hány jeggyel?"

    def test_a_join_that_counts_a_record_twice_is_asked_again(self):
        model = Script(reply(PAIRED_SQL), reply(ONCE_SQL))
        out = record_table.compute(self.QUESTION, "", [source()], everything, model)
        self.assertIn("IT COUNTED RECORDS MORE THAN ONCE", model.seen[1][1])
        self.assertIn("jegyek = 8 for Alfa Kft., but the records of its row give only 4",
                      model.seen[1][1])
        text = out["contexts"][0]["text"]
        self.assertIn("- Alfa Kft. | 4 | 120 | records: HJ-001, HJ-002, HJ-003, HJ-004", text)
        self.assertEqual(ONCE_SQL, out["info"]["sql"])
        self.assertEqual([], out["info"]["multiplied_left"])
        self.assertNotIn("left out", text)

    def test_a_count_still_multiplied_is_left_out_and_said(self):
        model = Script(reply(PAIRED_SQL), reply(PAIRED_SQL))
        out = record_table.compute(self.QUESTION, "", [source()], everything, model)
        text = out["contexts"][0]["text"]
        self.assertEqual(["jegyek", "allasido"], out["info"]["multiplied_left"])
        self.assertIn("Result (1 rows): beszallito | records", text)
        self.assertIn("- Alfa Kft. | records: HJ-001", text)
        self.assertNotIn("| 8 |", text)
        self.assertIn("The box left out allasido, jegyek", text)

    def test_a_count_times_a_constant_is_no_quantity(self):
        made_up = ("SELECT beszallito, COUNT(*) AS jegyek, COUNT(*) * 10 AS allasido, "
                   "group_concat(_row) AS record_rows FROM hibajegyek WHERE beszallito <> '' "
                   "GROUP BY beszallito HAVING COUNT(DISTINCT substr(gep, 1, 5)) > 1")
        model = Script(reply(made_up), reply(made_up))
        out = record_table.compute(self.QUESTION, "", [source()], everything, model)
        self.assertIn("allasido is a count multiplied by 10", model.seen[1][1])
        text = out["contexts"][0]["text"]
        self.assertEqual(["allasido"], out["info"]["multiplied_left"])
        self.assertIn("- Alfa Kft. | 4 | records:", text)

    def test_a_join_to_a_second_register_is_held_to_the_records(self):
        parts = {"id": "alkatreszek", "title": "Alkatrészek", "label": {},
                 "key_columns": ["Cikkszám"], "columns": ["Cikkszám", "Beszállító"],
                 "count": 3, "from_text": 0, "folders": [FOLDER],
                 "rows": [{"record": "p:%d" % i, "corpus_id": "c1", "title": "Alkatrészek",
                           "path": "%s/~records/alkatreszek/%04d" % (FOLDER, i),
                           "values": ["A-%d" % i, "Alfa Kft."]} for i in range(3)]}
        joined = ("SELECT h.beszallito, COUNT(*) AS jegyek, group_concat(DISTINCT h._row) "
                  "AS record_rows FROM hibajegyek h JOIN alkatreszek p "
                  "ON p.beszallito = h.beszallito GROUP BY h.beszallito")
        out = record_table.compute(self.QUESTION, "", [source(), parts], everything,
                                   Script(reply(joined), reply(joined)))
        self.assertEqual(["jegyek"], out["info"]["multiplied_left"])
        self.assertEqual(12, out["info"]["multiplied"][0]["value"])

    def test_a_cte_that_counts_records_twice_is_held_to_its_rows(self):
        doubled = (
            "WITH doubled AS (SELECT * FROM hibajegyek UNION ALL "
            "SELECT * FROM hibajegyek) "
            "SELECT beszallito, COUNT(*) AS jegyek, group_concat(_row) AS record_rows "
            "FROM doubled WHERE beszallito <> '' GROUP BY beszallito "
            "HAVING COUNT(DISTINCT substr(gep, 1, 5)) > 1")
        out = record_table.compute(
            self.QUESTION, "", [source()], everything, Script(reply(doubled), reply(doubled)))
        self.assertEqual(["jegyek"], out["info"]["multiplied_left"])
        self.assertNotIn("| 8 |", out["contexts"][0]["text"])

    def test_a_pair_per_record_and_a_share_are_no_multiplication(self):
        out = record_table.compute("?", "", [source()], everything, Script(reply(REPEAT_SQL)))
        self.assertNotIn("multiplied", out["info"])
        share = ("SELECT beszallito, COUNT(*) * 100.0 / (SELECT COUNT(*) FROM hibajegyek) "
                 "AS arany, group_concat(_row) AS record_rows FROM hibajegyek "
                 "GROUP BY beszallito")
        out = record_table.compute("?", "", [source()], everything, Script(reply(share)))
        self.assertNotIn("multiplied", out["info"])

    def test_a_sum_of_an_expression_or_a_rounded_sum_is_held_to_the_records(self):
        # 54/1: SUM(a * b), SUM(CAST(x AS REAL)), ROUND(SUM(x), 1) over a join
        for item in ("SUM(CAST(a.allasido_perc AS REAL)) AS allasido",
                     "ROUND(SUM(a.allasido_perc), 1) AS allasido",
                     "SUM(a.allasido_perc * 2) AS allasido"):
            sql = PAIRED_SQL.replace("SUM(a.allasido_perc) AS allasido", item)
            model = Script(reply(sql), reply(ONCE_SQL))
            out = record_table.compute(self.QUESTION, "", [source()], everything, model)
            self.assertIn("allasido", [m["column"] for m in out["info"]["multiplied"]], item)
            self.assertEqual(ONCE_SQL, out["info"]["sql"], item)
        # two records paired in one expression: nothing to hold it to
        paired = PAIRED_SQL.replace("SUM(a.allasido_perc) AS allasido",
                                    "SUM(a.allasido_perc * b.allasido_perc) AS allasido")
        found = record_table._aggregates(paired, ["beszallito", "jegyek", "allasido",
                                                  "record_rows"])
        self.assertEqual(["jegyek"], [f["column"] for f in found])

    def test_a_spent_budget_starts_no_call_and_keeps_what_was_computed(self):
        # 54/1 (AL1): the question's shared budget (gpu_gate.within)
        model = Script(reply(ONCE_SQL))
        with gpu_gate.within(0):
            out = record_table.compute(self.QUESTION, "", [source()], everything, model)
        self.assertEqual(([], True), (model.seen, out["info"]["out_of_time"]))
        self.assertIn("its time for this question ran out", out["notes"][0])

        def slow(system, user):
            time.sleep(0.7)
            return Script(reply(PAIRED_SQL))(system, user)

        with gpu_gate.within(1.5):
            out = record_table.compute(self.QUESTION, "", [source()], everything, slow)
        self.assertEqual((1, True), (out["info"]["tries"], out["info"]["out_of_time"]))
        self.assertEqual(["jegyek", "allasido"], out["info"]["multiplied_left"])
        self.assertEqual(["allasido", "jegyek"], out["contexts"][0]["withheld"])
        self.assertIn("The box left out allasido, jegyek", out["contexts"][0]["text"])

        def cut(system, user):
            time.sleep(0.6)
            raise TimeoutError("the model call was not done within its time")

        with gpu_gate.within(1.5):
            out = record_table.compute(self.QUESTION, "", [source()], everything, cut)
        self.assertEqual(1, out["info"]["tries"])
        self.assertIn("its time for this question ran out", out["notes"][0])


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
    def __init__(self, revision=None, pending=0):
        self.posts = []
        self.revision = revision
        self.pending = pending

    def post(self, path, body):
        self.posts.append((path, body))
        if path == "/query/records":
            return {"sources": [source()], "truncated": False, "revision": self.revision}
        if path == "/review/list":
            return {"review": [], "total": self.pending}
        return {}


WINDOW_SQL = (
    "WITH s AS (SELECT *, LEAD(_row) OVER w AS next_row, LEAD(datum) OVER w AS next_date "
    "FROM hibajegyek WINDOW w AS (PARTITION BY gep, hibakod ORDER BY datum, _row)) "
    "SELECT karbantarto, count(*) AS esetek, group_concat(_row || ',' || next_row) "
    "AS record_rows FROM s WHERE next_row IS NOT NULL "
    "AND days_between(datum, next_date) BETWEEN 0 AND 7 GROUP BY karbantarto "
    "ORDER BY karbantarto")


class CacheTest(unittest.TestCase):
    """A large register is read and loaded once per graph revision, never past the
    caller's own check."""

    def run_question(self, client, cache, revision):
        run = orchestrator.Run(client, {"corpus_ids": ["c1"], "access": None}, everything,
                               "Hungarian", message="Melyik karbantartó után tér vissza a "
                                                    "hiba 7 napon belül?",
                               record_sources=[dict(source(), rows=None, revision=revision)],
                               table_model=Script(reply(REPEAT_SQL)), table_cache=cache)
        run.run([{"tool": "records", "args": {"source": "Hibajegyek"}}])
        return run

    @staticmethod
    def reads(client):
        return sum(path == "/query/records" for path, _ in client.posts)

    def test_rows_are_read_again_only_when_the_revision_changes(self):
        cache, client = record_table.Cache(2), FakeGraph("b.1")
        first = self.run_question(client, cache, "b.1")
        second = self.run_question(client, cache, "b.1")
        self.assertEqual(1, self.reads(client))
        self.assertEqual(first.summary(), second.summary())
        self.assertEqual(2, second.info()["record_tables"][0]["rows"])
        client.revision = "b.2"
        self.run_question(client, cache, "b.2")
        self.assertEqual(2, self.reads(client))
        # a read the graph could not name a revision for is never kept
        client.revision = None
        self.run_question(client, cache, None)
        self.run_question(client, cache, None)
        self.assertEqual(4, self.reads(client))

    def test_kept_tables_follow_the_callers_check_and_each_question_has_its_own(self):
        cache, rows = record_table.Cache(2), source()
        hidden = {rows["rows"][0]["path"]}  # Kovács's first repair
        for _ in range(2):
            out = record_table.compute("?", "", [rows], everything, Script(reply(REPEAT_SQL)),
                                       cache=cache)
            self.assertEqual(120, out["info"]["records"])
            self.assertIn("Kovács Béla", out["contexts"][0]["text"])
        out = record_table.compute("?", "", [rows], lambda p: p not in hidden,
                                   Script(reply(REPEAT_SQL)), cache=cache)
        self.assertEqual(119, out["info"]["records"])
        self.assertNotIn("Kovács Béla", out["contexts"][0]["text"])
        self.assertEqual(2, len(cache._tables))

    def test_a_large_register_pairs_records_with_a_window_function(self):
        self.assertIn("never join a table to itself", record_table.prompt(
            record_table.LARGE_TABLE_ROWS + 1))
        self.assertIn("join the table to itself (FROM", record_table.prompt(120))
        out = record_table.compute("?", "", [source()], everything, Script(reply(WINDOW_SQL)))
        self.assertNotIn("error", out["info"])
        self.assertIn("Kovács Béla", out["contexts"][0]["text"])
        self.assertIn("Tóth Gergely", out["contexts"][0]["text"])

    def test_settings_fall_back_safely(self):
        self.assertEqual((4, 0, 32, 4), tuple(record_table.cache_size(v) for v in (
            None, "0", "999", "sok")))
        self.assertEqual((15.0, 1.0, 120.0, 15.0), tuple(record_table.sql_timeout(v) for v in (
            None, "0", "1e9", "nan")))
        self.assertEqual((200000, 200000), (record_table.max_rows(None),
                                            record_table.max_rows("999999")))


class RunTest(unittest.TestCase):
    def test_complete_register_does_not_add_unmerged_graph_pairs(self):
        client = FakeGraph(pending=670)
        run = orchestrator.Run(
            client, {"corpus_ids": ["c1"], "access": None}, everything,
            "Hungarian", message="Melyik beszállító?", record_sources=[
                dict(source(), rows=None)], table_model=Script(reply(LINES_SQL)))
        run.run([{"tool": "records", "args": {"source": "Hibajegyek"}}])
        self.assertFalse(any(path == "/review/list" for path, _ in client.posts))
        self.assertFalse(any("azonos nevű bejegyzéspár" in c["text"]
                             for c in run.output()))

    def test_failed_register_keeps_the_relevant_unmerged_graph_caveat(self):
        client = FakeGraph(pending=670)
        run = orchestrator.Run(
            client, {"corpus_ids": ["c1"], "access": None}, everything,
            "Hungarian", message="Melyik beszállító?", record_sources=[
                dict(source(), rows=None)],
            table_model=Script(reply("SELECT missing FROM hibajegyek"),
                               reply("SELECT missing FROM hibajegyek"),
                               reply("SELECT missing FROM hibajegyek")))
        run.run([
            {"tool": "records", "args": {"source": "Hibajegyek"}},
            {"tool": "count", "args": {"relation": "SUPPLIES",
                                       "group_by": "entity"}},
        ])
        self.assertFalse(run.info()["record_tables"][0].get("complete"))
        self.assertTrue(any(path == "/review/list" for path, _ in client.posts))
        self.assertTrue(any("670 azonos nevű bejegyzéspár" in c["text"]
                            for c in run.output()))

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
        self.assertEqual(("/query/records", "hibajegyek", 200000),
                         (client.posts[0][0], client.posts[0][1]["source"],
                          client.posts[0][1]["limit"]))
        info = run.info()
        self.assertEqual(2, info["record_tables"][0]["rows"])
        self.assertEqual("records", info["calls"][0]["tool"])
        self.assertIn("Kovács Béla", run.summary())

    def test_a_spent_budget_ends_the_rounds_and_says_so_under_the_answer(self):
        # 54/1 (AL1): the planning rounds and the tools share ADAPTER_ANALYST_BUDGET
        run = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c1"], "access": None},
                               everything, "Hungarian", message="Melyik beszállító?",
                               record_sources=[dict(source(), rows=None)],
                               table_model=Script(reply(REPEAT_SQL)))
        first = {"action": "tools", "more": True,
                 "calls": [{"tool": "records", "args": {"source": "Hibajegyek"}}]}
        with gpu_gate.within(0):
            _, info = orchestrator.orchestrate(run, first,
                                               lambda results: self.fail("replanned"))
        self.assertEqual("out_of_time", info["stop"])
        self.assertTrue(info["record_tables"][0]["out_of_time"])
        self.assertTrue(orchestrator.budget_note(info, "Hungarian").startswith("A box azzal"))
        self.assertIsNone(orchestrator.budget_note({"stop": "complete"}, "Hungarian"))
        self.assertEqual((180, 300, 180, 180), tuple(orchestrator.analyst_budget(v) for v in (
            None, "300", "5", "soon")))

    def test_a_plan_that_ran_out_of_time_is_told_apart(self):
        import socket
        from unittest import mock
        for error, timed_out in ((socket.timeout("slow"), True),
                                 (gpu_gate.OutOfTime("spent"), True),
                                 (ValueError("bad"), False)):
            with mock.patch.object(orchestrator.llm, "_chat", side_effect=error):
                self.assertIsNone(orchestrator.plan("Melyik?", []))
            self.assertEqual(timed_out, orchestrator.plan_timed_out(), error)

    def test_without_a_register_the_tool_says_so(self):
        run = orchestrator.Run(FakeGraph(), {"corpus_ids": ["c1"]}, everything)
        run.run([{"tool": "records", "args": {}}])
        self.assertIn("No imported register", run.output()[0]["text"])


if __name__ == "__main__":
    unittest.main()
