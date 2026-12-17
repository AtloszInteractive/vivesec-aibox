import unittest

import reference_compare


class ReferenceCompareTest(unittest.TestCase):
    def test_leaflet_price_and_opening_hours_are_compared_to_reference_tables(self):
        sources = [
            ("/d/leaflets/kardiologia.docx",
             "Betegtájékoztató\nKardiológiai vizsgálat EKG-val\n"
             "A vizsgálat díja: 23 500 Ft."),
            ("/d/leaflets/gyermek.docx",
             "Betegtájékoztató\nGyermekorvosi vizsgálat\n"
             "A vizsgálat díja: 17 000 Ft.\n"
             "Rendelési idő: hétfőtől péntekig 8:00-18:00, szombaton zárva."),
            ("/d/leaflets/fizio.docx",
             "Betegtájékoztató\nGyógytorna / fizioterápia (45 perc)\n"
             "A vizsgálat díja: 12 500 Ft.\n"
             "Rendelési idő: hétfőtől csütörtökig 7:30-19:00, "
             "pénteken 7:30-15:00, szombaton 8:00-12:00."),
        ]
        references = [
            {"document": "/d/arlista.pdf",
             "headers": ["Szolgáltatás", "Díj"],
             "rows": [["Kardiológiai vizsgálat EKG-val", "26 000 Ft"],
                      ["Gyermekorvosi vizsgálat", "17 000 Ft"],
                      ["Gyógytorna / fizioterápia (45 perc)", "12 500 Ft"]]},
            {"document": "/d/rendelesi_ido.pdf",
             "headers": ["Nap", "Rendelési idő"],
             "rows": [["Hétfő-csütörtök", "7:30-19:00"],
                      ["Péntek", "7:30-15:00"],
                      ["Szombat", "8:00-12:00"],
                      ["Vasárnap", "zárva"]]},
        ]
        rows = reference_compare.build(sources, references)
        self.assertEqual([(row[1], row[6]) for row in rows], [
            ("Kardiológiai vizsgálat EKG-val", "price"),
            ("Gyermekorvosi vizsgálat", "hours"),
        ])


if __name__ == "__main__":
    unittest.main()
