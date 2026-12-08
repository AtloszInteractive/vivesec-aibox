"""Counts and totals over every row of a register table (test 8, X4).

  Push-Location adapter; python -m unittest register_tally_test; Pop-Location
"""
import datetime
import os
import tempfile
import unittest
from unittest.mock import patch

import llm
import register_tally as rt

DRIVE = "/storage/drives/kkv"
CLAIMS = DRIVE + "/nyilvantartas/karbejelentesek_2026.csv"
FREIGHT = DRIVE + "/nyilvantartas/fuvarok_2026.csv"
MIXED = DRIVE + "/nyilvantartas/hivatkozasok_2026.csv"

CLAIM_HEADERS = ["Kárszám", "Bejelentés dátuma", "Káresemény dátuma", "Ügyfél", "Kártípus",
                 "Kárösszeg (Ft)", "Tanú", "Státusz"]
CLIENTS = ["Kovács és Társa Kft.", "Duna Logisztika Zrt.", "Bakony Fa Bt.", "Tisza Pékség Kft.",
           "Mátra Építő Kft."]
KINDS = ["Raktári tűzkár", "Szállítási sérülés", "Beázás", "Gépjármű-ütközés", "Lopás"]
WITNESSES = ["Szabó Péter", "Nagy Eszter", "", "Tóth Gábor", "Kiss Anna"]
STATUSES = ["Bejelentve", "Folyamatban", "Lezárt", "Elutasítva"]

# 2026 Q4 by the date of the report: 20 claims, 14 150 000 Ft in total, written the
# ways a register holds an amount.
Q4_AMOUNTS = [450000, 820000, 1250000, 310000, 975000, 560000, 1480000, 225000, 690000,
              830000, 415000, 1120000, 365000, 740000, 980000, 295000, 610000, 520000, 875000,
              640000]
AMOUNT_TEXT = ["{:,}".format(a).replace(",", " ") if i % 3 == 0 else
               ("{:,}".format(a).replace(",", ".") + " Ft") if i % 3 == 1 else str(a)
               for i, a in enumerate(Q4_AMOUNTS)]


def q4_report_dates():
    days = [datetime.date(2026, 10, 1)]
    day = datetime.date(2026, 10, 3)
    while len(days) < 19:
        days.append(day)
        day += datetime.timedelta(days=4)
    days.append(datetime.date(2026, 12, 31))
    return days


def claims():
    """The claims register of an SME: Q3 and Q4 mixed, a Q4 2025 claim, and
    KÁR-2026-4117, an event of 2026-09-28 reported on 2026-10-01."""
    rows = []
    q3 = [datetime.date(2026, 7, 2) + datetime.timedelta(days=7 * i) for i in range(12)]
    number = 4100
    for i, day in enumerate(q3):
        rows.append(["KÁR-2026-%04d" % number, day.isoformat(),
                     (day - datetime.timedelta(days=2)).isoformat(), CLIENTS[i % 5],
                     KINDS[i % 5], "{:,}".format(300000 + 50000 * i).replace(",", " "),
                     WITNESSES[i % 5], "Lezárt"])
        number += 1
    number = 4117
    for i, (day, amount) in enumerate(zip(q4_report_dates(), AMOUNT_TEXT)):
        event = datetime.date(2026, 9, 28) if number == 4117 else day - datetime.timedelta(days=3)
        rows.append(["KÁR-2026-%04d" % number, day.isoformat(), event.isoformat(),
                     CLIENTS[i % 5], KINDS[(i + 2) % 5], amount, WITNESSES[(i + 1) % 5],
                     STATUSES[i % 4]])
        number += 1
    rows.append(["KÁR-2025-0991", "2025-11-12", "2025-11-10", CLIENTS[0], KINDS[0], "2 000 000",
                 "", "Lezárt"])
    return rows


FREIGHT_HEADERS = ["Fuvarszám", "Indulás dátuma", "Útvonal", "Fuvardíj (Ft)", "Státusz"]


def freight():
    return [["FUV-2026-%04d" % (300 + i),
             (datetime.date(2026, 9, 20) + datetime.timedelta(days=5 * i)).isoformat(),
             ["Budapest - Szeged", "Győr - Budapest", "Debrecen - Miskolc"][i % 3],
             str(120000 + 1000 * i), ["Kiszállítva", "Úton"][i % 2]] for i in range(25)]


def render(headers, rows, not_indexed=0):
    """A CSV the way the RAG indexes it (rag_service/extract.py _render_records)."""
    lines = ["Columns: " + " | ".join(headers)]
    for row in rows:
        lines.append("; ".join("%s: %s" % (h, v) for h, v in zip(headers, row) if v))
    if not_indexed:
        lines.append("(%d further rows of this file were not indexed)" % not_indexed)
    return "\n".join(lines)


def chunks(path, text, size=60, overlap=20):
    """Row chunks with the columns line repeated and the last rows of a chunk
    carried into the next one (poc/chunking.py chunk_rows)."""
    lines = text.split("\n")
    header, body = lines[:1], lines[1:]
    out, current, words = [], [], 0
    for line in body:
        n = len(line.split())
        if current and words + n > size:
            out.append(header + current)
            carried, carried_words = [], 0
            for prev in reversed(current):
                if carried_words + len(prev.split()) > overlap:
                    break
                carried.insert(0, prev)
                carried_words += len(prev.split())
            current, words = carried, carried_words
        current.append(line)
        words += n
    out.append(header + current)
    return [{"chunk_id": "%s#%d" % (path.rsplit("/", 1)[-1], i), "corpus_id": "kkv",
             "source_path": path, "page_number": 1, "score": None, "text": "\n".join(c)}
            for i, c in enumerate(out)]


class Rag:
    """The two RAG calls of a count: table headers, one table read whole."""

    def __init__(self, tables, truncated=()):
        self.tables = tables          # path -> text
        self.truncated = set(truncated)
        self.read = []

    def list_tables(self):
        return [{"path": path, "headers": text.split("\n", 1)[0]}
                for path, text in self.tables.items()]

    def read_table(self, path):
        self.read.append(path)
        parts = chunks(path, self.tables[path])
        used = parts[:-2] if path in self.truncated else parts
        return used, {"found": True, "source_path": path, "chunks_total": len(parts),
                      "chunks_used": len(used), "truncated": len(used) < len(parts)}

    def ask(self, question, only=None):
        return rt.tally(question, "hu", self.list_tables, self.read_table, only=only)


def standard():
    return Rag({CLAIMS: render(CLAIM_HEADERS, claims()),
                FREIGHT: render(FREIGHT_HEADERS, freight())})


# X30: the claim types of the KKV demo register (DEMO_Matrix_2026-12) in 2026 Q4, as the
# tester counted them: 6 / 3 965 000, 5 / 3 795 000, 6 / 4 530 000, 3 / 1 860 000 Ft.
DEMO_KINDS = {"parkolási kár": [450000, 820000, 615000, 700000, 680000, 700000],
              "oldalütközés": [975000, 560000, 1100000, 640000, 520000],
              "ráfutás": [1480000, 225000, 690000, 830000, 415000, 890000],
              "koccanás": [365000, 740000, 755000]}
# The answer of .47: right totals, a breakdown of its own, every line of it wrong.
WRONG_BREAKDOWN = (
    "2026 Q4-ben 20 kárbejelentés érkezett, a kárösszegek összege 14 150 000 Ft [#1].\n\n"
    "Kártípus szerinti bontás:\n"
    "- parkolási kár: 5 db, 3 400 000 Ft\n"
    "- oldalütközés: 5 db, 3 795 000 Ft\n"
    "- ráfutás: 5 db, 3 960 000 Ft\n"
    "- koccanás: 3 db, 2 000 000 Ft\n\n"
    "A legtöbb bejelentés Kovács és Társa Kft.-től érkezett.")


def demo():
    rows, number = [], 4117
    day = datetime.date(2026, 10, 1)
    kinds = [(kind, amount) for kind, amounts in DEMO_KINDS.items() for amount in amounts]
    for i, (kind, amount) in enumerate(kinds):
        rows.append(["KÁR-2026-%04d" % number, day.isoformat(),
                     (day - datetime.timedelta(days=2)).isoformat(), CLIENTS[i % 5], kind,
                     "{:,}".format(amount).replace(",", " "), "", STATUSES[i % 4]])
        number += 1
        day += datetime.timedelta(days=4)
    return Rag({CLAIMS: render(CLAIM_HEADERS, rows)})


class BreakdownTest(unittest.TestCase):
    """X30: the box computes the breakdown and holds the answer's to it."""

    def info(self):
        return demo().ask(TallyTest.QUESTION)["info"]

    def test_the_breakdown_by_claim_type_is_computed_and_given(self):
        result = demo().ask(TallyTest.QUESTION)
        info = result["info"]
        self.assertEqual((20, 14150000.0), (info["matching"], info["sum"]))
        kinds = info["breakdowns"][0]
        self.assertEqual("Kártípus", kinds["column"])
        self.assertEqual({"parkolási kár": (6, 3965000.0), "oldalütközés": (5, 3795000.0),
                          "ráfutás": (6, 4530000.0), "koccanás": (3, 1860000.0)},
                         {g["value"]: (g["count"], g["sum"]) for g in kinds["groups"]})
        text = result["contexts"][0]["text"]
        self.assertIn("Breakdown by \"Kártípus\"", text)
        self.assertIn("- ráfutás: 6 rows, sum 4 530 000", text)
        self.assertIn("do not compute or estimate any other breakdown", text)
        # A count question alone: the groups are counted, no sums are offered.
        counted = demo().ask("Hány kárbejelentés van 2026 Q4-ben?")["contexts"][0]["text"]
        self.assertIn("- ráfutás: 6 rows\n", counted)

    def test_a_wrong_breakdown_is_removed_and_the_box_one_is_said(self):
        info = self.info()
        answer, wrong = rt.check_answer(WRONG_BREAKDOWN, info)
        self.assertEqual(["Kártípus"], wrong)
        self.assertNotIn("bontás:", answer)
        self.assertNotIn("3 400 000", answer)
        self.assertNotIn("3 795 000", answer)
        self.assertIn("20 kárbejelentés érkezett, a kárösszegek összege 14 150 000 Ft", answer)
        self.assertIn("Kovács és Társa", answer)
        note = rt.breakdown_note("hu", info, wrong)
        self.assertIn("„Kártípus” szerinti bontása nem egyezett", note)
        self.assertIn("parkolási kár: 6 db, összeg 3 965 000; ráfutás: 6 db, összeg 4 530 000",
                      note)
        self.assertIn("Összesen: 20 db, összeg 14 150 000.", note)
        for code, word in (("en", "Breakdown check"), ("da", "Kontrol af opdeling"),
                           ("de", "Prüfung der Aufschlüsselung")):
            self.assertIn(word, rt.breakdown_note(code, info, wrong))

    def test_a_wrong_table_or_sentence_goes_too(self):
        info = self.info()
        table = ("Összesen 20 db, 14 150 000 Ft [#1].\n\n| Kártípus | Darab | Összeg |\n"
                 "|---|---|---|\n| Parkolási kár | 5 | 3 400 000 Ft |\n"
                 "| Ráfutás | 6 | 4 530 000 Ft |\n| **Összesen** | 20 | 14 150 000 Ft |")
        answer, wrong = rt.check_answer(table, info)
        self.assertEqual((["Kártípus"], "Összesen 20 db, 14 150 000 Ft [#1]."), (wrong, answer))
        prose = ("20 kárbejelentés [#1].\nEbből 6 parkolási kár, 5 oldalütközés, 5 ráfutás "
                 "és 3 koccanás.")
        self.assertEqual(("20 kárbejelentés [#1].", ["Kártípus"]), rt.check_answer(prose, info))

    def test_a_right_breakdown_and_other_figures_stay(self):
        info = self.info()
        for answer in (
                "Kártípus szerint:\n- Parkolási károk: 6 db (3 965 000 Ft, 28%)\n"
                "- Ráfutás: 6 db, 4.530.000 Ft\n- koccanás: 3 a 20-ból, 1 860 000 Ft",
                "| Kártípus | Darab | Összeg |\n|---|---|---|\n| oldalütközés | 5 | 3 795 000 |",
                "Ebből 6 parkolási kár, 5 oldalütközés, 6 ráfutás és 3 koccanás [#1].",
                "Ebből parkolási kár 6, oldalütközés 5, ráfutás 6 és koccanás 3 [#1].",
                # a record of the register, not a group: its own amount
                "- KÁR-2026-4117 (parkolási kár, 2026-10-01): 450 000 Ft",
                "A ráfutásos károk 2026 Q4-ben jellemzőek [#1]."):
            self.assertEqual((answer, []), rt.check_answer(answer, info), answer)
        self.assertEqual(("x", []), rt.check_answer("x", {"matching": 3}))


# M1-4 (.50): the KKV demo register of 2026 Q4, by report month: October 9 claims,
# 7 650 000 Ft, November 11, 6 500 000 Ft, none in December.
KKV_MONTHS = {10: [895000, 920000, 320000, 1120000, 1370000, 225000, 660000, 895000, 1245000],
              11: [435000, 735000, 635000, 235000, 970000, 530000, 660000, 695000, 210000,
                   935000, 460000]}
# The answer of .50: the right count, a monthly breakdown of its own and a December.
WRONG_MONTHS = (
    "**20 kárbejelentés** szerepel a 2026 Q4-i időszakban (októbertől decemberig), összesen "
    "**14 150 000 Ft** kárösszeggel [#1].\n\n### Havi bontás\n\n"
    "| Hónap | Darabszám | Összeg (Ft) |\n|---|---|---|\n"
    "| 2026. október | 9 | 7 755 000 |\n| 2026. november | 10 | 6 630 000 |\n"
    "| 2026. december | 1 | 0 (nincs találat) |\n\n"
    "A legnagyobb kár október 15-én érkezett (KÁR-2026-4108, 1 370 000 Ft).")


def kkv_months():
    rows, number = [], 4101
    for month, amounts in KKV_MONTHS.items():
        for i, amount in enumerate(amounts):
            rows.append(["KÁR-2026-%04d" % number, "2026-%02d-%02d" % (month, 1 + 2 * i),
                         "2026-%02d-01" % month, CLIENTS[i % 5], KINDS[i % 5], str(amount), "",
                         STATUSES[i % 4]])
            number += 1
    return Rag({CLAIMS: render(CLAIM_HEADERS, rows)})


class MonthTest(unittest.TestCase):
    """M1-4: the box breaks a period down by month; the answer's months are held to it."""

    def test_the_months_of_the_period_are_computed_an_empty_one_with_0(self):
        result = kkv_months().ask(TallyTest.QUESTION)
        info = result["info"]
        self.assertEqual((20, 14150000.0), (info["matching"], info["sum"]))
        months = [b for b in info["breakdowns"] if b.get("by") == "month"][0]
        self.assertEqual("Bejelentés dátuma", months["column"])
        self.assertEqual([("2026-10", 9, 7650000.0), ("2026-11", 11, 6500000.0),
                          ("2026-12", 0, 0.0)],
                         [(g["value"], g["count"], g["sum"]) for g in months["groups"]])
        text = result["contexts"][0]["text"]
        self.assertIn("Breakdown by month of \"Bejelentés dátuma\"", text)
        self.assertIn("- 2026-10: 9 rows, sum 7 650 000\n- 2026-11: 11 rows, sum 6 500 000\n"
                      "- 2026-12: 0 rows, sum 0", text)
        # One month: nothing to break down.
        one = kkv_months().ask("Hány kárbejelentés van 2026 októberében?")["info"]
        self.assertFalse([b for b in one.get("breakdowns") or [] if b.get("by") == "month"])

    def test_a_wrong_month_or_an_invented_one_goes_and_the_box_one_is_said(self):
        info = kkv_months().ask(TallyTest.QUESTION)["info"]
        answer, wrong = rt.check_answer(WRONG_MONTHS, info)
        self.assertEqual(["Bejelentés dátuma"], wrong)
        for gone in ("7 755 000", "6 630 000", "december | 1", "| Hónap"):
            self.assertNotIn(gone, answer)
        self.assertIn("összesen **14 150 000 Ft**", answer)
        self.assertIn("október 15-én érkezett (KÁR-2026-4108, 1 370 000 Ft)", answer)
        note = rt.breakdown_note("hu", info, wrong)
        self.assertIn("2026-10: 9 db, összeg 7 650 000; 2026-11: 11 db, összeg 6 500 000; "
                      "2026-12: 0 db, összeg 0", note)
        # The months right (an empty December said as 0): it stays.
        right = WRONG_MONTHS.replace("7 755 000", "7 650 000").replace(
            "november | 10 | 6 630 000", "november | 11 | 6 500 000").replace(
            "december | 1 | 0 (nincs találat)", "december | 0 | 0")
        self.assertEqual((right, []), rt.check_answer(right, info))
        self.assertEqual([], rt.check_answer("Okt. 9 db, nov. 11 db [#1].", info)[1])

    def test_a_value_named_with_a_suffix_narrows_the_rows(self):
        # M1-3: "parkolási káros ügyek" names the claim type "parkolási kár".
        info = demo().ask("Mely parkolási káros ügyek voltak 2026 Q4-ben, és mennyi a "
                          "kárösszegük összesen?")["info"]
        self.assertEqual(({"Kártípus": ["parkolási kár"]}, 6, 3965000.0),
                         (info["filters"], info["matching"], info["sum"]))


class TallyTest(unittest.TestCase):
    QUESTION = "Hány kárbejelentés van 2026 Q4-ben, és mennyi a kárösszegek összege?"

    def test_the_quarter_is_counted_and_summed_over_every_row(self):
        self.assertEqual(14150000, sum(Q4_AMOUNTS))
        result = standard().ask(self.QUESTION)
        info = result["info"]
        self.assertEqual((CLAIMS, 20, 14150000.0, "Bejelentés dátuma", "Kárösszeg (Ft)"),
                         (info["path"], info["matching"], info["sum"], info["date_column"],
                          info["amount_column"]))
        self.assertTrue(result["complete"])
        context = result["contexts"][0]
        self.assertEqual((CLAIMS, rt.ORIGIN), (context["source_path"], context["origin"]))
        self.assertIn("Matching rows: 20", context["text"])
        self.assertIn("Sum of \"Kárösszeg (Ft)\": 14 150 000 (over 20 rows)", context["text"])
        self.assertIn("2026 Q4 (2026-10-01 to 2026-12-31)", context["text"])
        # Reported on the first day of the quarter, the event in Q3: it is in.
        self.assertIn("- Kárszám: KÁR-2026-4117; Bejelentés dátuma: 2026-10-01", context["text"])
        self.assertNotIn("KÁR-2026-4111", context["text"])
        self.assertNotIn("INCOMPLETE", context["text"])

    def test_overlapping_chunks_are_read_once(self):
        rag = standard()
        parts = chunks(CLAIMS, rag.tables[CLAIMS])
        self.assertGreater(len(parts), 5)
        sheets = rt.read_rows(parts)
        self.assertEqual(len(claims()), len(sheets[0].rows))
        self.assertEqual("KÁR-2026-4117", sheets[0].rows[12]["Kárszám"])

    def test_the_date_column_the_question_names_is_used(self):
        info = standard().ask("Hány káresemény történt 2026 Q4-ben?")["info"]
        self.assertEqual(("Káresemény dátuma", 18), (info["date_column"], info["matching"]))

    def test_month_and_year_periods(self):
        rag = standard()
        november = rag.ask("Hány kárbejelentés érkezett 2026 novemberében?")["info"]
        self.assertEqual(("2026-11", 7), (november["period"], november["matching"]))
        year = rag.ask("Hány kárbejelentés volt 2026-ban összesen?")["info"]
        self.assertEqual(("2026", 32), (year["period"], year["matching"]))
        before = rag.ask("Hány kárbejelentés volt 2025 Q4-ben?")["info"]
        self.assertEqual(1, before["matching"])

    def test_the_record_prefix_picks_the_rows_of_a_mixed_register(self):
        mixed = [[row[0], row[1], row[5], row[3]] for row in claims()] + \
            [[row[0], row[1], row[3], row[2]] for row in freight()]
        rag = Rag({MIXED: render(["Hivatkozási szám", "Dátum", "Összeg", "Megnevezés"], mixed)})
        info = rag.ask(self.QUESTION)["info"]
        self.assertEqual(("KÁR", 20, 14150000.0), (info["prefix"], info["matching"], info["sum"]))

    def test_a_value_the_question_names_narrows_the_rows(self):
        info = standard().ask("Hány lezárt kárbejelentés van 2026 Q4-ben?")["info"]
        self.assertEqual({"Státusz": ["Lezárt"]}, info["filters"])
        self.assertEqual(5, info["matching"])

    def test_a_partly_indexed_table_is_said_to_be_incomplete(self):
        rag = Rag({CLAIMS: render(CLAIM_HEADERS, claims(), not_indexed=7)})
        result = rag.ask(self.QUESTION)
        self.assertFalse(result["complete"])
        text = result["contexts"][0]["text"]
        self.assertIn("7 further rows of this table were not indexed", text)
        self.assertIn("do not state that there are none", text)
        cut = Rag({CLAIMS: render(CLAIM_HEADERS, claims())}, truncated=[CLAIMS]).ask(self.QUESTION)
        self.assertFalse(cut["complete"])
        self.assertIn("the index returned only", cut["contexts"][0]["text"])
        self.assertLess(cut["info"]["matching"], 20)

    def test_other_questions_are_left_alone(self):
        rag = standard()
        for question in ("Mi történt a KÁR-2026-4117 ügyben?",
                         "Összegezd a kárbejelentéseket!",
                         "Hány napig tartott a KÁR-2026-4117 rendezése?"):
            self.assertIsNone(rag.ask(question), question)
        self.assertEqual([], rag.read)

    def test_no_table_for_the_records_gives_a_note_not_a_count(self):
        rag = standard()
        # A column label ("Ügyfél") does not name the kind of record.
        result = rag.ask("Hány ügyfél panaszkodott 2026 Q4-ben?")
        self.assertEqual("search-note", result["contexts"][0]["origin"])
        self.assertIn("Do not say that there are none", result["contexts"][0]["text"])
        self.assertFalse(result["complete"])
        self.assertIsNone(rag.ask("Hány munkatárs dolgozik a cégnél?"))

    def test_a_named_file_is_counted_without_the_question_naming_it(self):
        mixed = Rag({MIXED: render(["Azonosító", "Dátum", "Összeg"],
                                   [["A-%d" % i, "2026-10-%02d" % (i + 1), "1000"]
                                    for i in range(5)])})
        self.assertEqual("search-note", mixed.ask("Hány tétel van 2026 Q4-ben?")
                         ["contexts"][0]["origin"])
        info = mixed.ask("Hány tétel van 2026 Q4-ben?", only={MIXED})["info"]
        self.assertEqual(5, info["matching"])


class PartsTest(unittest.TestCase):
    def test_periods(self):
        for text, label in (("2026 Q4-ben", "2026 Q4"), ("Q4 2026", "2026 Q4"),
                            ("2026. IV. negyedévében", "2026 Q4"),
                            ("a 2026-os év negyedik negyedévében", "2026 Q4"),
                            ("fourth quarter of 2026", "2026 Q4"), ("4. Quartal 2026", "2026 Q4"),
                            ("2026. november", "2026-11"), ("2026 októberében", "2026-10"),
                            ("2026-10-01 - 2026-10-15", "2026-10-01 - 2026-10-15"),
                            ("2026-ban", "2026")):
            self.assertEqual(label, rt.window(text, "hu").label, text)
        self.assertIsNone(rt.window("a KÁR-2026-4117 ügy", "hu"))
        self.assertIsNone(rt.window("tavaly", "hu"))

    def test_amounts(self):
        for text, value in (("1 250 000", 1250000), ("1.250.000 Ft", 1250000),
                            ("850000", 850000), ("1 250 000,50", 1250000.5),
                            ("1,250,000.50", 1250000.5), ("12,5", 12.5),
                            ("1\u00a0250\u00a0000 HUF", 1250000)):
            self.assertEqual(value, rt.parse_amount(text), text)
        for text in ("", "n/a", "KÁR-2026-4117", "2026-10-01"):
            self.assertIsNone(rt.parse_amount(text), text)
        self.assertEqual("14 150 000", rt.format_amount(14150000.0))


class AnswerTest(unittest.TestCase):
    """The Matrix AI's answer path reads the table, not five passages."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {
            "ADAPTER_PKI_DIR": cls.temp.name + "/pki",
            "ADAPTER_FILES_DIR": cls.temp.name + "/files",
            "ADAPTER_FEEDBACK_DIR": cls.temp.name + "/feedback",
            "ADAPTER_JOBS_DIR": cls.temp.name + "/jobs",
            "ADAPTER_SESSION_DIR": cls.temp.name + "/sessions",
            "ADAPTER_STORAGE_MODE": "off",
            "ADAPTER_META_PATH": "",
        }):
            import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        import session
        self.service.SESSIONS = session.SessionManager()
        self.rag = standard()
        self.prompts = []
        self.reply = ("2026 Q4-ben 20 kárbejelentés volt, a kárösszegek összege 14 150 000 Ft "
                      "[#1].")

        def chat(system, user, *args, **kwargs):
            self.prompts.append(user)
            return (self.reply, 0, 0)

        patches = [patch.object(llm, "GENERATE", "on"), patch.object(llm, "TITLES", False),
                   patch.object(llm, "_chat", chat),
                   patch.object(self.service, "APP_MODE", self.service.APP_ANALYST),
                   patch.object(self.service, "rag_post_json", self.post)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def post(self, path, body):
        if path == "/rag/table_headers":
            return {"documents": self.rag.list_tables(), "truncated": False}
        if path == "/rag/document_context":
            contexts, document = self.rag.read_table(body["source_path"])
            return {"contexts": contexts, "document": document}
        # The search: five freight passages, no claim of the quarter among them.
        return {"contexts": chunks(FREIGHT, self.rag.tables[FREIGHT])[:5]}

    def ask(self, question):
        return self.service._answer("lars", DRIVE, question, 5, "Hungarian")

    def test_the_count_and_total_come_from_the_whole_table(self):
        result = self.ask(TallyTest.QUESTION)
        prompt = self.prompts[-1]
        self.assertIn("Matching rows: 20", prompt)
        self.assertIn("14 150 000", prompt)
        self.assertEqual(CLAIMS, result["citations"][0]["path"])
        self.assertEqual(20, result["register_tally"]["matching"])
        self.assertIn("14 150 000 Ft", result["answer"])
        # Counted over every row: no "based on N retrieved passages" note.
        self.assertNotIn("Sz\u00e1mol\u00e1si megjegyz\u00e9s", result["answer"])
        self.assertNotIn("partial_count", result["confidence"]["degraded"])

    def test_the_source_card_shows_the_rows_not_the_instruction(self):
        # X31: "REGISTER COUNT computed by the box ..." was on the source card.
        result = self.ask(TallyTest.QUESTION)
        card = result["citations"][0]
        self.assertTrue(card["snippet"].startswith(
            "Kárszám: KÁR-2026-4117; Bejelentés dátuma: 2026-10-01"), card["snippet"])
        self.assertNotIn("REGISTER", card["snippet"])
        self.assertNotIn("REGISTER", result["hits"][0]["snippet"])
        self.assertIn("REGISTER COUNT", self.prompts[-1])

    def test_a_wrong_breakdown_is_replaced_by_the_box_one(self):
        self.rag = demo()
        self.rag.tables[FREIGHT] = render(FREIGHT_HEADERS, freight())
        self.reply = WRONG_BREAKDOWN
        result = self.ask(TallyTest.QUESTION)
        self.assertIn("- ráfutás: 6 rows, sum 4 530 000", self.prompts[-1])
        answer = result["answer"]
        self.assertIn("14 150 000 Ft", answer)
        self.assertNotIn("3 400 000", answer)
        self.assertIn("> Bontás-ellenőrzés", answer)
        self.assertIn("koccanás: 3 db, összeg 1 860 000", answer)
        self.assertIn("breakdown_corrected", result["confidence"]["degraded"])
        self.assertNotEqual("green", result["confidence"]["band"])
        self.reply = WRONG_BREAKDOWN.replace("5 db, 3 400 000", "6 db, 3 965 000").replace(
            "5 db, 3 960 000", "6 db, 4 530 000").replace("2 000 000", "1 860 000")
        result = self.ask(TallyTest.QUESTION)
        self.assertIn("- ráfutás: 6 db, 4 530 000 Ft", result["answer"])
        self.assertNotIn("Bontás-ellenőrzés", result["answer"])

    def test_without_a_table_the_passages_are_said_to_be_a_sample(self):
        self.rag.tables = {FREIGHT: self.rag.tables[FREIGHT]}
        self.ask(TallyTest.QUESTION)
        self.assertIn("SEARCH NOTES", self.prompts[-1])
        self.assertIn("Do not say that there are none", self.prompts[-1])
        self.assertNotIn("Matching rows", self.prompts[-1])

    def test_it_can_be_switched_off(self):
        with patch.object(self.service, "REGISTER_TALLY", False):
            result = self.ask(TallyTest.QUESTION)
        self.assertNotIn("Matching rows", self.prompts[-1])
        self.assertNotIn("register_tally", result)

    def planned_full_reading(self):
        """The analyst planner of the Matrix AI picks a full reading (M1-4, .50)."""
        import orchestrator
        service = self.service
        reads = []

        def read_all(*args, **kwargs):
            reads.append(args[0])
            return [], chunks(FREIGHT, self.rag.tables[FREIGHT])[:2], {"read": 2}

        graph = unittest.mock.MagicMock(enabled=True)
        plan = {"action": "tools", "search": "2026 Q4 kárbejelentések",
                "calls": [{"tool": "read_all", "args": {"terms": ["kárbejelentés"]}}]}
        for p in (patch.object(service, "GRAPH", graph),
                  patch.object(service, "GRAPH_CHAT", False),
                  patch.object(service, "DEEP_READ", True),
                  patch.object(service, "_read_all", read_all),
                  patch.object(orchestrator, "for_caller", return_value={}),
                  patch.object(orchestrator, "profile", return_value={}),
                  patch.object(orchestrator, "vocabulary", return_value=""),
                  patch.object(orchestrator, "investigate_config", return_value=None),
                  patch.object(orchestrator, "investigate_tool", return_value=""),
                  patch.object(orchestrator, "planner_examples", return_value=""),
                  patch.object(orchestrator, "plan", return_value=plan)):
            p.start()
            self.addCleanup(p.stop)
        return reads

    def test_a_planned_full_reading_of_a_count_is_counted_over_the_table(self):
        reads = self.planned_full_reading()
        result = self.ask(TallyTest.QUESTION)
        self.assertEqual([], reads)
        self.assertIn("Matching rows: 20", self.prompts[-1])
        self.assertIn("Sum of \"Kárösszeg (Ft)\": 14 150 000", self.prompts[-1])
        self.assertEqual(CLAIMS, result["citations"][0]["path"])
        self.assertEqual(14150000.0, result["register_tally"]["sum"])

    def test_without_a_whole_table_the_full_reading_stays(self):
        reads = self.planned_full_reading()
        self.rag.truncated = {CLAIMS}
        result = self.ask(TallyTest.QUESTION)
        self.assertEqual([{"terms": ["kárbejelentés"]}], reads)
        self.assertNotIn("REGISTER COUNT", self.prompts[-1])
        self.assertNotIn("register_tally", result)
        reads.clear()
        self.rag.tables = {FREIGHT: self.rag.tables[FREIGHT]}
        self.ask(TallyTest.QUESTION)
        self.assertEqual(1, len(reads))
        self.assertNotIn("SEARCH NOTE", self.prompts[-1])


if __name__ == "__main__":
    unittest.main()
