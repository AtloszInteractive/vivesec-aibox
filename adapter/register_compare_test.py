"""Tests of register_compare (X34): two registers compared over every row."""
import unittest

import register_compare as rc

EXPORT = "/storage/drives/lab/R1__rendszer_export.csv"
LOG = "/storage/drives/lab/R1__esemenynaplo.csv"
QUESTION = "Melyik tételhez hiányzik a naplóbejegyzés, vagy ellentmond az exportnak?"


def chunk(path, headers, rows, note=None):
    lines = ["Columns: " + " | ".join(headers)]
    lines += ["; ".join("%s: %s" % (h, v) for h, v in zip(headers, row) if v) for row in rows]
    if note:
        lines.append(note)
    return {"text": "\n".join(lines), "source_path": path, "chunk_id": path + "#1"}


def export(rows=None, note=None):
    rows = rows or [
        ("T-0001", "2026-03-02 08:00", "2026-03-02 09:00", "2026-03-02 10:00"),
        ("T-0002", "2026-03-02 08:10", "2026-03-02 09:10", "2026-03-02 10:10"),
        ("T-0003", "2026-03-02 08:20", "2026-03-02 09:20", "2026-03-02 10:20"),
        ("T-0004", "2026-03-02 08:30", "2026-03-02 09:30", "2026-03-02 10:30"),
    ]
    return (EXPORT, [chunk(EXPORT, ["tetel_id", "atvetel", "feldolgozas", "lezaras"], rows,
                           note)])


def log(moved=None, without=()):
    rows = []
    for n, minute in ((1, "00"), (2, "10"), (3, "20")):
        ident = "T-000%d" % n
        taken = moved if ident == "T-0002" and moved else "2026-03-02 08:%s" % minute
        rows.append((taken, ident, "átvétel, regisztráció"))
        if ident not in without:
            rows.append(("2026-03-02 09:%s" % minute, ident, "feldolgozás indítása"))
        # Names "lezaras" only later: never compared with that column.
        rows.append(("2026-03-02 09:5%s" % minute[1], ident, "tárolás lezárásig"))
    return (LOG, [chunk(LOG, ["idopont", "tetel_id", "esemeny"], rows)])


class CompareTest(unittest.TestCase):
    def test_missing_record_and_contradicting_event_time(self):
        out = rc.compare(QUESTION, [export(), log(moved="2026-03-02 09:40")])
        text = out["contexts"][0]["text"]
        self.assertIn("but not in R1__esemenynaplo.csv at all: T-0004", text)
        self.assertIn('- T-0002: R1__rendszer_export.csv writes "atvetel" = 2026-03-02 08:10; '
                      "R1__esemenynaplo.csv writes átvétel, regisztráció at 2026-03-02 09:40",
                      text)
        self.assertNotIn('"lezaras"', text)
        info = out["info"]["pairs"][0]
        self.assertEqual((info["key"], info["shared"], info["only"][EXPORT], info["conflicts"],
                          info["gaps"], info["complete"]),
                         ("tetel_id", 3, ["T-0004"], ["T-0002"], [], True))
        self.assertEqual([c["source_path"] for c in out["contexts"]], [EXPORT, LOG])
        self.assertEqual(out["contexts"][0]["origin"], rc.ORIGIN)
        # The log's own rows of the flagged record travel along, verbatim.
        self.assertIn("idopont: 2026-03-02 09:40; tetel_id: T-0002", out["contexts"][1]["text"])
        self.assertEqual(out["contexts"][0]["register"]["conflicts"], [
            {"id": "T-0002", "column": "atvetel", "value": "2026-03-02 08:10",
             "other": "átvétel, regisztráció 2026-03-02 09:40"}])

    def test_a_file_readings_missing_claim_gives_way_to_the_comparison(self):
        # 42/2 (AE4): a full review's reading of the log "M-… is not in the excerpts"
        out = rc.compare(QUESTION, [export(), log()])
        reading = {"source_path": LOG, "origin": "review",
                   "text": "A T-0001 átvétele 08:00. A T-0002 nem szerepel a részletekben. "
                           "A T-0004 nem szerepel a naplóban."}
        other = dict(reading, source_path="/storage/drives/lab/jegyzet.docx")
        contexts, settled = rc.settle(out["contexts"] + [reading, other])
        self.assertEqual(settled, 2)
        text = contexts[-2]["text"]
        self.assertIn("A T-0001 átvétele 08:00.", text)
        self.assertNotIn("T-0002 nem szerepel", text)
        self.assertNotIn("T-0004 nem szerepel", text)
        self.assertIn(rc.SETTLED.split("%")[0][:20], text)
        self.assertEqual(contexts[-1], other)

    def test_a_readings_finding_keeps_its_quote_and_a_count_of_some_goes(self):
        # 51/2 (AI21, local run fix 0): the record in one clause, what is missing in the
        # next; "csak 3 minta … szerepel" read from parts of the log
        out = rc.compare(QUESTION, [export(), log()])
        quote = '"idopont: 2026-03-02 08:00; tetel_id: T-0001; esemeny: átvétel" (p.1)'
        reading = {"source_path": LOG, "origin": "review", "text": "\n".join([
            "A napló 3 tétel átvételét tartalmazza, de csak 2 tétel feldolgozása (T-0001, "
            "T-0002) szerepel. A tételek a C-1 gépen futottak. Feldolgozás csak a T-0001 "
            "esetén van. A napló csak gépi napló.",
            "- T-0001-nek csak átvétele van; a feldolgozás hiányzik. " + quote,
            "- A T-0002 az egyetlen tétel, amelynél feldolgozás is van " + quote,
            "- A napló első sora, T-0002 " + quote])}
        text = rc.settle(out["contexts"] + [reading])[0][-1]["text"]
        self.assertTrue(text.startswith("A tételek a C-1 gépen futottak. A napló csak gépi "
                                        "napló.\n- %s\n- %s\n- A napló első sora" % (quote, quote)),
                        text)
        self.assertNotIn("csak 2", text)
        self.assertNotIn("egyetlen", text)

    def test_the_records_in_both_and_the_events_checked_are_said_and_kept(self):
        # 41/3 (AD6): the answer called records the passages showed no row of missing
        out = rc.compare(QUESTION, [export(), log(without=("T-0003",))])
        first = out["contexts"][0]
        self.assertIn("In both tables: T-0001, T-0002, T-0003", first["text"])
        self.assertIn('Every record in both was checked for a "atvetel" / "feldolgozas" event '
                      "in R1__esemenynaplo.csv", first["text"])
        self.assertEqual({k: v for k, v in first["register"].items() if k != "rows"}, {
            "tables": [EXPORT, LOG], "shared": ["T-0001", "T-0002", "T-0003"],
            "only": {EXPORT: ["T-0004"], LOG: []}, "checked": ["atvetel", "feldolgozas"],
            "gaps": ["T-0003"], "complete": True,
            "names": ["R1__rendszer_export.csv", "R1__esemenynaplo.csv"], "key": "tetel_id",
            "conflicts": []})
        self.assertNotIn("register", out["contexts"][1])
        incomplete = rc.compare(QUESTION, [
            export(note="(12 further rows of this sheet were not indexed)"), log()])
        self.assertFalse(incomplete["contexts"][0]["register"]["complete"])

    def test_agreeing_registers_list_nothing_but_the_missing(self):
        info = rc.compare(QUESTION, [log(), export()])["info"]["pairs"][0]
        self.assertEqual((info["tables"], info["conflicts"], info["only"][EXPORT]),
                         ([EXPORT, LOG], [], ["T-0004"]))

    def test_a_record_without_the_named_event_is_a_gap(self):
        out = rc.compare(QUESTION, [export(), log(without=("T-0003",))])
        self.assertEqual(out["info"]["pairs"][0]["gaps"], ["T-0003"])
        self.assertIn('- T-0003: no "feldolgozas" event', out["contexts"][0]["text"])

    def test_two_wide_tables_compare_their_same_columns(self):
        other = "/storage/drives/lab/R1__masik_export.csv"
        rows = [("T-0001", "2026-03-02 08:00", "", ""), ("T-0002", "2026-03-02 08:15", "", ""),
                ("T-0003", "2026-03-02 08:20", "", "")]
        second = (other, [chunk(other, ["tetel_id", "Atvetel", "x", "y"], rows)])
        info = rc.compare(QUESTION, [export(), second])["info"]["pairs"][0]
        self.assertEqual((info["conflicts"], info["only"][EXPORT]), (["T-0002"], ["T-0004"]))

    def test_rows_not_read_make_it_incomplete(self):
        out = rc.compare(QUESTION, [
            export(note="(12 further rows of this sheet were not indexed)"), log()],
            {LOG: {"truncated": True}})
        self.assertFalse(out["info"]["pairs"][0]["complete"])
        self.assertIn("INCOMPLETE: 12 rows of R1__rendszer_export.csv were not indexed; "
                      "the index returned only part of R1__esemenynaplo.csv",
                      out["contexts"][0]["text"])

    def test_nothing_to_compare(self):
        self.assertIsNone(rc.compare("Mikor vették át a T-0002 tételt?", [export(), log()]))
        unrelated = "/storage/drives/lab/arlista.csv"
        prices = (unrelated, [chunk(unrelated, ["cikkszam", "ar"],
                                    [("A-100x", "10"), ("B-200y", "20")])])
        self.assertIsNone(rc.compare(QUESTION, [export(), prices]))
        self.assertIsNone(rc.compare(QUESTION, [export()]))

    def test_asks(self):
        for question in (QUESTION, "Which samples are missing from the log?",
                         "Wo widerspricht das Protokoll dem Export?",
                         "Hvilke prøver mangler i loggen?",
                         "Melyik bérváltozás vagy kérés nem rendelkezik HR-jóváhagyással "
                         "vagy belépési adattal?"):
            self.assertTrue(rc.asks(question), question)
        self.assertFalse(rc.asks("Ki vette át a mintát?"))


class NumberKeyTest(unittest.TestCase):
    """44/1 (AF2, UC38): the employee working since 11-16 the attendance export has and
    the employee register lacks; the registers are keyed by a bare "torzsszam"."""
    MASTER = "/storage/drives/hr/UC38__munkavallaloi_torzs.csv"
    ATTENDANCE = "/storage/drives/hr/UC38__jelenleti_export.csv"
    CHANGES = "/storage/drives/hr/UC38__hr_valtozaslista.csv"
    QUESTION = ("Melyik bérváltozás vagy kérés nem rendelkezik HR-jóváhagyással "
                "vagy belépési adattal?")
    PEOPLE = (("10211", "Kovács Péter"), ("10215", "Szabó Mária"), ("10239", "Héder Bálint"))

    def tables(self):
        master = (self.MASTER, [chunk(self.MASTER, ["torzsszam", "nev", "belepes", "darabszam"],
                                      [(i, n, "2021-09-15", "1200") for i, n in self.PEOPLE])])
        rows = [(i, n, "2026-11-%02d" % d, "M", "8") for d in (2, 3, 4) for i, n in self.PEOPLE]
        rows += [("10250", "Nádasdi Kitti", "2026-11-%02d" % d, "M", "8") for d in (16, 17)]
        attendance = (self.ATTENDANCE, [chunk(
            self.ATTENDANCE, ["torzsszam", "nev", "datum", "jelenlet_kod", "ora"], rows)])
        changes = (self.CHANGES, [chunk(
            self.CHANGES, ["valtozas_id", "torzsszam", "nev", "jovahagyta"],
            [("HRV-2026-11-01", "10211", "Kovács Péter", "Bodnár Krisztina"),
             ("HRV-2026-11-04", "10239", "Héder Bálint", "")])])
        return [changes, master, attendance]

    def test_the_employee_working_without_a_master_record_is_listed_by_name(self):
        out = rc.compare(self.QUESTION, self.tables())
        info = out["info"]["pairs"]
        self.assertEqual(len(info), 1)
        self.assertEqual((info[0]["key"], info[0]["shared"], info[0]["only"][self.ATTENDANCE],
                          info[0]["only"][self.MASTER]), ("torzsszam", 3, ["10250"], []))
        self.assertIn("UC38__jelenleti_export.csv but not in UC38__munkavallaloi_torzs.csv "
                      "at all: 10250 (Nádasdi Kitti)", out["contexts"][0]["text"])
        self.assertIn("torzsszam: 10250; nev: Nádasdi Kitti; datum: 2026-11-16",
                      out["contexts"][1]["text"])

    def test_a_count_or_a_short_number_is_no_identifier(self):
        counts = "/storage/drives/hr/darab.csv"
        table = (counts, [chunk(counts, ["darabszam", "oraszam"],
                                [("10211", "8"), ("10215", "8"), ("10239", "6")])])
        master = self.tables()[1]
        self.assertIsNone(rc.compare(self.QUESTION, [master, table]))


if __name__ == "__main__":
    unittest.main()
