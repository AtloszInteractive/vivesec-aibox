"""python -m unittest asked_amounts_test"""
import unittest

import asked_amounts
import doc_amounts
import task_report
import vat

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
        control = result["controls"][0]
        self.assertEqual((control["status"], control["engine"], control["rows"]),
                         ("failed", True, 2))
        rule = [item["rule"] for item in task_report._controls(result, "hu")]
        self.assertEqual(rule, ["Az eredmény minden dokumentumra megadja a kérésben kért "
                                "bruttó összeget (2 dokumentumból 2 nélküle)",
                                "Minden dokumentumnál nettó + ÁFA = bruttó (2 dokumentumból "
                                "0 eltér)"])

    def test_every_document_s_gross_given_the_task_stays_done(self):
        result = coded([QUOTE, QUOTE.replace("1 000", "2 000").replace("1 270", "2 270")],
                       "Mennyi a nettó és a bruttó összegük?")
        self.assertEqual(asked_amounts.settle(result), [])
        self.assertEqual(result["status"], "done")
        self.assertEqual([(c["name"], c["status"]) for c in result["controls"]],
                         [("amounts_agree", "passed")])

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


class AgreeTest(unittest.TestCase):
    """AI1: the code's amounts that contradict themselves are no done result."""

    def test_a_gross_that_is_no_net_plus_vat_leaves_the_task_partial(self):
        result = coded([QUOTE, "Nettó összesen: 1 000 Ft\nFizetendő (bruttó): 1 500 Ft"],
                       "Hány ajánlat van, és mennyi a bruttó összegük?")
        self.assertEqual(asked_amounts.settle(result), [(asked_amounts.AGREE, 1, 2)])
        self.assertEqual((result["status"], result["error"]["code"]), ("partial", "incomplete"))
        control = result["controls"][-1]
        self.assertEqual((control["name"], control["status"], control["rows"]),
                         ("amounts_agree", "failed", 1))
        self.assertEqual(task_report._controls(result, "hu")[-1]["rule"],
                         "Minden dokumentumnál nettó + ÁFA = bruttó (2 dokumentumból 1 eltér)")

    def test_an_amount_added_at_its_minimum_is_said_and_the_task_stays_done(self):
        offer = QUOTE + "\nSzerelés nettó: 200 Ft-tól\nSzerelés bruttó: 254 Ft-tól"
        result = coded([QUOTE, offer], "Mennyi a nettó és a bruttó összegük?")
        self.assertEqual(asked_amounts.settle(result), [])
        self.assertEqual(result["status"], "done")
        self.assertEqual([(c["name"], c["status"]) for c in result["controls"]],
                         [("amounts_agree", "passed"), ("amounts_minimum", "passed")])
        self.assertTrue(task_report._controls(result, "hu")[-1]["rule"].startswith(
            "1 dokumentum minimumként (\u201e-tól\u201d) ír összeget"))


class VatRatesTest(unittest.TestCase):
    """The administrator's VAT rates (vat.py): a rate not listed is said, the task stays
    done."""

    def test_a_rate_the_table_does_not_list_is_a_failed_control_only(self):
        table = vat.RateTable(vat.clean({"home": "HU", "rates": [{"country": "HU",
                                                                  "rate": 27}]}))
        rows = doc_amounts.collect([("a/1.pdf", QUOTE, None),
                                    ("a/2.pdf", QUOTE.replace("27%", "18%")
                                     .replace("270", "180").replace("1 270", "1 180"),
                                     None)], rates=table)["rows"]
        result = {"status": "done", "error": None, "request": "Mennyi a bruttó összegük?",
                  "lang": "hu", "tables": doc_amounts.tables(rows, "hu"), "controls": []}
        self.assertEqual(asked_amounts.settle(result), [])
        self.assertEqual(result["status"], "done")
        control = result["controls"][-1]
        self.assertEqual((control["name"], control["status"], control["rows"]),
                         ("vat_rates_listed", "failed", 1))
        self.assertEqual(task_report._controls(result, "hu")[-1]["rule"],
                         "Minden dokumentum ÁFA-kulcsa szerepel az admin kulcstáblájában "
                         "(2 dokumentumból 1 nem)")

    def test_without_a_table_there_is_no_such_control(self):
        result = coded([QUOTE], "Mennyi a bruttó összegük?")
        asked_amounts.settle(result)
        self.assertNotIn("vat_rates_listed", [c["name"] for c in result["controls"]])


if __name__ == "__main__":
    unittest.main()
