import unittest

from office_extract import batches, numbers, normalize, salvage, value_in_quote, verify

TEXTS = [("docs/szerzodes.docx",
          "A Alfa Kft díja 2026. január 1-től 2,5%-kal nő.\n"
          "A havi díj 1 250 000 Ft. Az „A” típusú tétel – jóváírás – nem indexálható."),
         ("level.pdf", "Árfolyam: 1.000 EUR = 395 500 HUF.")]


def item(**extra):
    data = {"kind": "parameter", "subject": "Alfa Kft", "name": "indexation_rate",
            "value": 2.5, "value_text": "", "unit": "%", "valid_from": "2026-01-01",
            "quote": "díja 2026. január 1-től 2,5%-kal nő", "document": "szerzodes.docx"}
    data.update(extra)
    return data


class VerifyTest(unittest.TestCase):
    def test_a_stated_item_is_kept_with_a_percentage_as_a_fraction(self):
        kept, rejected = verify([item()], TEXTS)
        self.assertEqual(rejected, [])
        self.assertEqual(kept, [{
            "kind": "parameter", "subject": "Alfa Kft", "name": "indexation_rate",
            "value": 0.025, "value_text": None, "unit": "fraction", "valid_from": "2026-01-01",
            "quote": "díja 2026. január 1-től 2,5%-kal nő", "reference": None,
            "document": "docs/szerzodes.docx"}])
        kept, _ = verify([item(value=0.025)], TEXTS)
        self.assertEqual(kept[0]["value"], 0.025)

    def test_quotes_match_across_case_spacing_dashes_and_quotation_marks(self):
        kept, rejected = verify([
            item(kind="rule", name="credit", value=None, value_text="not indexed",
                 quote='az "a"  típusú tétel - jóváírás - nem indexálható', document=""),
            item(name="monthly_fee", value="1250000", unit="HUF", quote="A havi díj 1 250 000 Ft"),
            item(name="rate", value=395500, unit="HUF", quote="1.000 EUR = 395 500 HUF",
                 document="szerzodes.docx")], TEXTS)
        self.assertEqual(rejected, [])
        self.assertEqual([(row["name"], row["value"], row["document"]) for row in kept],
                         [("credit", None, "docs/szerzodes.docx"),
                          ("monthly_fee", 1250000, "docs/szerzodes.docx"),
                          ("rate", 395500, "level.pdf")])

    def test_invented_quotes_numbers_and_malformed_items_are_rejected(self):
        kept, rejected = verify([
            item(quote="díja 2026. január 1-től 4%-kal nő"),
            item(value=4),
            item(value="sok"),
            item(kind="guess"),
            item(quote="nő"),
            "text",
        ], TEXTS)
        self.assertEqual(kept, [])
        self.assertEqual([entry["reason"] for entry in rejected], [
            "the quote is not in the documents", "the value is not written in the quote",
            "the value is not a number", "unknown kind",
            "the quote is missing, too short or too long", "not an object"])

    def test_repeated_items_are_kept_once(self):
        kept, _ = verify([item(), item(), item(subject="Béta Kft")], TEXTS)
        self.assertEqual([row["subject"] for row in kept], ["Alfa Kft", "Béta Kft"])
        # AJ2: the same words, document and value listed again under another name and kind
        kept, _ = verify([item(), item(kind="record", name="price_increase"),
                          item(name="index", subject="alfa kft")], TEXTS)
        self.assertEqual([row["name"] for row in kept], ["indexation_rate"])

    def test_a_records_own_quantity_is_bound_to_the_record(self):
        texts = [("naplo.pdf",
                  "A 3. tétel szerint 24 m2 vízszigetelést pótmunkaként rendelem el.")]
        quantity = {"kind": "parameter", "subject": "vízszigetelés",
                    "name": "waterproofing_quantity", "value": 24, "value_text": "",
                    "unit": "m2", "valid_from": "", "quote": "24 m2 vízszigetelést",
                    "document": "naplo.pdf"}
        record = {"kind": "record", "subject": "vízszigetelés",
                  "name": "waterproofing_order", "value": None, "value_text": "elrendelve",
                  "unit": "", "valid_from": "2026-11-05",
                  "quote": texts[0][1], "document": "naplo.pdf"}
        kept, rejected = verify([quantity, record], texts)
        self.assertEqual(rejected, [])
        self.assertEqual((kept[1]["value"], kept[1]["unit"]), (24, "m2"))

    def test_an_ambiguous_record_value_stays_unbound(self):
        texts = [("naplo.pdf", "A 24 m2 és 16 m2 vízszigetelést együtt kell elkészíteni.")]
        common = {"subject": "vízszigetelés", "value_text": "", "unit": "m2",
                  "valid_from": "", "document": "naplo.pdf"}
        parameters = [dict(common, kind="parameter", name="a", value=24,
                           quote="24 m2 és 16 m2 vízszigetelést"),
                      dict(common, kind="parameter", name="b", value=16,
                           quote="24 m2 és 16 m2 vízszigetelést")]
        record = dict(common, kind="record", name="work", value=None,
                      quote=texts[0][1])
        kept, rejected = verify(parameters + [record], texts)
        self.assertEqual(rejected, [])
        self.assertIsNone(kept[2]["value"])

    def test_an_explicit_item_reference_is_extracted_for_joins(self):
        texts = [("naplo.pdf", "Mennyiség: 24 m2, a szerződés szerinti 3. tétel alapján.")]
        row = {"kind": "record", "subject": "vízszigetelés", "name": "waterproofing",
               "value": 24, "value_text": "", "unit": "m2", "valid_from": "2026-11-05",
               "quote": texts[0][1], "document": "naplo.pdf"}
        kept, rejected = verify([row], texts)
        self.assertEqual(rejected, [])
        self.assertEqual(kept[0]["reference"], "3")

    def test_a_leaflet_generic_subject_uses_the_document_title(self):
        text = ("Klinika\n\nBetegtájékoztató\nKardiológiai vizsgálat EKG-val\n"
                "Díj\nA vizsgálat díja: 23 500 Ft.")
        row = {"kind": "parameter", "subject": "Díj", "name": "fee", "value": 23500,
               "value_text": "", "unit": "HUF", "valid_from": "",
               "quote": "A vizsgálat díja: 23 500 Ft.",
               "document": "betegtajekoztato_kardiologia.docx"}
        kept, rejected = verify([row], [(row["document"], text)])
        self.assertEqual(rejected, [])
        self.assertEqual(kept[0]["subject"], "Kardiológiai vizsgálat EKG-val")


class NumbersTest(unittest.TestCase):
    def test_written_numbers_and_their_readings(self):
        self.assertEqual(numbers("2,5% és 1 250 000,5 Ft, -12"),
                         [(2.5, True), (1250000.5, False), (-12.0, False)])
        self.assertEqual(sorted(value for value, _ in numbers("1.000")), [1.0, 1000.0])
        self.assertEqual(numbers("1,234.50"), [(1234.5, False)])
        self.assertEqual(value_in_quote(27, "%", "27 %-os áfa"), (0.27, "fraction"))
        self.assertIsNone(value_in_quote(2.7, "%", "27 %-os áfa"))
        self.assertEqual(normalize("A  „B”\u00a0–\nC"), 'a "b" - c')


class BatchesTest(unittest.TestCase):
    def test_documents_are_grouped_cut_and_left_out_within_the_budget(self):
        groups, notes = batches([("a", "x" * 6), ("b", "y" * 3), ("c", " "), ("d", "z" * 15),
                                 ("e", "w" * 2)], chars=10, calls=2)
        self.assertEqual([[path for path, _ in group] for group in groups], [["a", "b"], ["d"]])
        self.assertEqual(notes, ["d: only the first 10 of 15 characters were read",
                                 "e: not read (the extraction budget is used up)"])


class SalvageTest(unittest.TestCase):
    def test_the_complete_items_of_a_cut_reply_are_kept(self):
        # 54/4 (AL5): EN O7's reply ran out of its budget and every rule was lost
        reply = ('{"items": [{"kind": "parameter", "name": "a"}, {"kind": "rule", '
                 '"name": "b, \\"c\\" {d}"}, {"kind": "record", "na')
        self.assertEqual(salvage(reply), [{"kind": "parameter", "name": "a"},
                                          {"kind": "rule", "name": 'b, "c" {d}'}])
        self.assertEqual(salvage("not json"), [])


if __name__ == "__main__":
    unittest.main()
