import json
import os
import unittest
from unittest import mock

import compliance_guard
import reasoning_regen

COLUMNS = ["kod", "leiras", "vallalas", "allapot", "indoklas"]
LABELS = {"kod": "Kód", "leiras": "Leírás", "vallalas": "Vállalás", "allapot": "Állapot",
          "indoklas": "Indoklás"}
TEXTS = [("kiiras.docx", "KOV-01 6 db érintőképernyős sorszámkiadó kioszk\n"
                         "KOV-02 12 db váróterem-kijelző, legalább 43 hüvelyk"),
         ("ajanlat.docx", "A Szállító 6 db 21,5 hüvelykes érintőképernyős kioszkot szállít.\n"
                          "A váróterembe 10 db 43 hüvelykes kijelzőt adunk.")]


def matrix():
    # UC14 .53: "legalább 24 hüvelykes" for the bare "6 db kioszk"
    return [["KOV-01", "6 db érintőképernyős sorszámkiadó kioszk",
             "6 db 21,5 hüvelykes érintőképernyős kioszk", "eltérés",
             "A követelmény legalább 24 hüvelykes kioszkot ír elő"],
            ["KOV-02", "12 db váróterem-kijelző, legalább 43 hüvelyk",
             "10 db 43 hüvelykes kijelző", "eltérés", "12 db helyett 10 db"]]


def reply(status, reasoning):
    return json.dumps({"cells": {"Állapot": status, "indoklas": reasoning}},
                      ensure_ascii=False)


class Asker:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, system, user):
        self.calls.append((system, user))
        answer = self.replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Stop(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class RegenerateTest(unittest.TestCase):
    def run_regen(self, ask, rows=None, fixes=None):
        rows = rows or matrix()
        if fixes is None:
            fixes = compliance_guard.review(COLUMNS, LABELS, rows, "Hungarian", texts=TEXTS)
        return reasoning_regen.regenerate(COLUMNS, LABELS, rows, fixes, "Hungarian", ask,
                                          texts=TEXTS)

    def test_the_guard_marks_the_invented_threshold(self):
        fixes = compliance_guard.review(COLUMNS, LABELS, matrix(), "Hungarian", texts=TEXTS)
        self.assertEqual([(fix["row"], fix["reason"], fix["found"]) for fix in fixes],
                         [(0, "invented", "24 hüvelykes")])

    def test_a_row_written_again_that_the_guard_accepts_takes_the_place(self):
        ask = Asker(reply("Teljesül", "Teljesül: 6 db érintőképernyős kioszkot vállal, a "
                                      "követelmény 6 db kioszkot kér."))
        accepted, log = self.run_regen(ask)
        self.assertEqual(accepted, {0: ["KOV-01", "6 db érintőképernyős sorszámkiadó kioszk",
                                        "6 db 21,5 hüvelykes érintőképernyős kioszk",
                                        "Teljesül", "Teljesül: 6 db érintőképernyős kioszkot "
                                        "vállal, a követelmény 6 db kioszkot kér."]})
        self.assertEqual([entry["outcome"] for entry in log], ["accepted"])
        system, user = ask.calls[0]
        self.assertIn("only from the REQUIREMENT", system)
        self.assertIn("REQUIREMENT (KOV-01): 6 db érintőképernyős sorszámkiadó kioszk", user)
        self.assertIn("PROBLEM FOUND: The reasoning states 24 hüvelykes as required", user)
        # the offer's line, not the requirement's own
        self.assertIn("[ajanlat.docx]\nA Szállító 6 db 21,5 hüvelykes", user)
        self.assertNotIn("[kiiras.docx]", user)
        self.assertIn("Teljesül", user.split("STATUS VALUES:")[1].split("\n")[0])

    def test_a_row_that_still_invents_the_threshold_keeps_the_mark(self):
        ask = Asker(reply("eltérés", "Eltérés: a követelmény legalább 24 hüvelykes kioszkot "
                                     "kér, a vállalás 21,5 hüvelyk."))
        accepted, log = self.run_regen(ask)
        self.assertEqual(accepted, {})
        self.assertEqual((log[0]["outcome"], log[0]["detail"]), ("rejected", "invented"))
        # "Nem igazolt" is no way out: the row written again is checked whatever its status
        ask = Asker(reply("Nem igazolt", "A követelmény legalább 24 hüvelykes kioszkot kér."))
        accepted, log = self.run_regen(ask)
        self.assertEqual((accepted, log[0]["outcome"]), ({}, "rejected"))

    def test_a_failed_call_or_reply_keeps_the_mark(self):
        for answer in (RuntimeError("timed out"), "nem JSON", json.dumps({"cells": {}})):
            accepted, log = self.run_regen(Asker(answer))
            self.assertEqual((accepted, log[0]["outcome"]), ({}, "error"))
        with self.assertRaises(Stop):
            self.run_regen(Asker(Stop("cancelled")))

    def test_at_most_max_rows_are_asked_and_a_task_bound_stops_the_rest(self):
        count = reasoning_regen.MAX_ROWS + 2
        rows = [["KOV-%02d" % n] + matrix()[0][1:] for n in range(1, count + 1)]
        fixes = [{"row": n, "reason": "invented", "requirement": rows[n][0], "found": "24",
                  "old": "eltérés", "column": "allapot", "cells": []} for n in range(count)]
        ask = Asker(*["{}"] * count)
        accepted, log = self.run_regen(ask, rows, fixes)
        self.assertEqual((accepted, len(ask.calls)), ({}, reasoning_regen.MAX_ROWS))
        self.assertEqual([entry["outcome"] for entry in log],
                         ["error"] * reasoning_regen.MAX_ROWS + ["skipped"] * 2)
        ask = Asker(Stop("model_call_limit"))
        accepted, log = self.run_regen(ask, rows, fixes)
        self.assertEqual(len(ask.calls), 1)
        self.assertEqual([entry["outcome"] for entry in log],
                         ["error"] + ["skipped"] * (count - 1))

    def test_an_overlooked_row_is_judged_from_the_offer_and_not_left_missing(self):
        # 39/1 (UC14 .56): "Hiány" for the SMS the offer's 3.7 quotes word by word
        texts = [("kovetelmenyek.csv", "KOV-09;értékelt;SMS-értesítés a beteg sorra kerülése "
                                       "előtt;Funkció"),
                 ("ajanlat.md", "**3.7. Értesítés.** SMS-értesítés a beteg sorra kerülése "
                                "előtt, beállítható időzítéssel.")]
        rows = [["KOV-09", "SMS-értesítés a beteg sorra kerülése előtt", "nincs vállalás",
                 "Hiány", "Hiány: nincs vállalás az ajánlatban"]]
        fixes = [{"row": 0, "reason": "overlooked", "requirement": "KOV-09", "old": "Hiány",
                  "column": "allapot", "cells": [], "found": "**3.7. Értesítés.** SMS"}]

        def regen(answer):
            ask = Asker(answer)
            result = reasoning_regen.regenerate(COLUMNS, LABELS, rows, fixes, "Hungarian",
                                                ask, texts=texts)
            return result, ask.calls[0][1]

        (accepted, log), user = regen(json.dumps({"cells": {
            "vallalas": "SMS-értesítés a beteg sorra kerülése előtt (3.7)",
            "allapot": "Teljesül", "indoklas": "Teljesül: a 3.7 pont vállalja."}},
            ensure_ascii=False))
        self.assertEqual(accepted[0][3], "Teljesül")
        self.assertEqual(log[0]["outcome"], "accepted")
        self.assertIn("PROBLEM FOUND: The row says the offer makes no commitment", user)
        self.assertIn("[ajanlat.md]\n**3.7. Értesítés.** SMS-értesítés", user)
        self.assertNotIn("[kovetelmenyek.csv]", user)
        (accepted, log), _ = regen(reply("Hiány", "Hiány: az ajánlat nem vállalja."))
        self.assertEqual((accepted, log[0]["outcome"], log[0]["detail"]),
                         ({}, "rejected", "still missing"))

    def test_mode(self):
        for value, expected in ((None, "on"), ("off", "off"), ("OFF", "off"), ("yes", "off")):
            env = {} if value is None else {"ADAPTER_REASONING_REGEN": value}
            with mock.patch.dict(os.environ, env, clear=False):
                if value is None:
                    os.environ.pop("ADAPTER_REASONING_REGEN", None)
                self.assertEqual(reasoning_regen.mode(), expected)


if __name__ == "__main__":
    unittest.main()
