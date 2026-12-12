"""python -m unittest asked_amounts_test"""
import unittest

import asked_amounts
import doc_amounts
import task_report

QUOTE = "Nettó összesen: 1 000 Ft\nÁFA (27%): 270 Ft\nFizetendő (bruttó): 1 270 Ft"


def coded(texts, request, lang="hu"):
    rows = doc_amounts.collect([("a/%d.pdf" % i, text, None)
                                for i, text in enumerate(texts)])["rows"]
    return {"status": "done", "error": None, "request": request, "lang": lang,
            "tables": doc_amounts.tables(rows, lang), "controls": []}


def model(columns, rows, request):
    return {"status": "done", "error": None, "request": request, "lang": "Hungarian",
            "tables": [{"name": "Ajánlatok", "columns": columns, "rows": rows}],
            "controls": []}


class AskedTest(unittest.TestCase):
    def test_the_amounts_a_request_names_typos_too(self):
        self.assertEqual(asked_amounts.asked("Hány árajánat van az Árajánlatok mapában, mennyi "
                                             "a brutó és netó végösszegük?"), ["gross", "net"])
        self.assertEqual(asked_amounts.asked("mennyi osszesen bruttoban meg nettoban"),
                         ["gross", "net"])
        self.assertEqual(asked_amounts.asked("What is the total incl. VAT?"), ["gross"])
        self.assertEqual(asked_amounts.asked("Hány árajánlat van, és van-e köztük ismétlődő?"),
                         [])


class SettleTest(unittest.TestCase):
    def test_a_gross_the_documents_do_not_give_leaves_the_task_partial(self):
        result = coded(["Nettó összesen: 1 000 Ft", "Nettó összesen: 2 000 Ft"],
                       "Mennyi a bruttó végösszegük?")
        self.assertEqual(asked_amounts.settle(result), [("gross", 2, 2)])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["error"]["code"], "incomplete")
        control = result["controls"][-1]
        self.assertEqual((control["status"], control["engine"], control["rows"]),
                         ("failed", True, 2))
        rule = [item["rule"] for item in task_report._controls(result, "hu")]
        self.assertEqual(rule, ["Az eredmény minden dokumentumra megadja a kérésben kért "
                                "bruttó összeget (2 dokumentumból 2 nélküle)"])

    def test_every_document_s_gross_given_the_task_stays_done(self):
        result = coded([QUOTE, QUOTE.replace("1 000", "2 000").replace("1 270", "2 270")],
                       "Mennyi a nettó és a bruttó összegük?")
        self.assertEqual(asked_amounts.settle(result), [])
        self.assertEqual((result["status"], result["controls"]), ("done", []))

    def test_a_model_table_gives_the_amount_in_a_numeric_column_named_so(self):
        request = "Mennyi az ajánlatok bruttó összege?"
        result = model(["Ügyfél", "Bruttó összeg (Ft)"], [["Kiss", 1270]], request)
        self.assertEqual(asked_amounts.settle(result), [])
        self.assertEqual(result["status"], "done")
        # a source or a count of the gross is not the gross
        result = model(["Ügyfél", "Nettó", "Bruttó forrása", "Számolt bruttó"],
                       [["Kiss", 1000, "nincs", 0]], request)
        self.assertEqual(asked_amounts.settle(result), [("gross", None, None)])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(task_report._controls(result, "en")[0]["rule"],
                         "The result gives the gross amount the request asks for")

    def test_a_partial_result_keeps_its_stop_and_a_text_only_one_is_left_alone(self):
        result = model(["Ügyfél"], [["Kiss"]], "bruttó összeg?")
        result.update(status="partial", error={"code": "time_limit", "message": "late"})
        asked_amounts.settle(result)
        self.assertEqual((result["status"], result["error"]["code"], len(result["controls"])),
                         ("partial", "time_limit", 1))
        prose = model(["Ügyfél"], [["Kiss"]], "bruttó összeg?")
        prose["text_only"] = True
        self.assertEqual(asked_amounts.settle(prose), [])
        self.assertEqual(prose["status"], "done")


if __name__ == "__main__":
    unittest.main()
