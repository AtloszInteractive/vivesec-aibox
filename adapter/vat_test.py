import unittest

import vat


def _table(*rates, home=None):
    return vat.RateTable(vat.clean({"home": home, "rates": list(rates)}))


class CleanTest(unittest.TestCase):
    def test_entry_is_normalised_and_sorted(self):
        data = vat.clean({"home": "hu", "rates": [
            {"country": "hu", "rate": "5", "category": "reduced"},
            {"country": "HU", "rate": 27.0},
            {"country": "EL", "rate": 24, "note": "  mainland  "},
        ]})
        self.assertEqual(data["home"], "HU")
        self.assertEqual([(e["country"], e["rate"], e["category"]) for e in data["rates"]],
                         [("GR", 24, "standard"), ("HU", 27, "standard"),
                          ("HU", 5, "reduced")])
        self.assertEqual(data["rates"][0]["note"], "mainland")

    def test_empty_table(self):
        self.assertEqual(vat.clean(None), {"home": None, "rates": []})
        self.assertEqual(vat.clean({"home": "HU"}), {"home": "HU", "rates": []})

    def assertRefused(self, raw, field, code):
        with self.assertRaises(vat.RatesInvalid) as caught:
            vat.clean(raw)
        self.assertEqual((caught.exception.field, caught.exception.code), (field, code))
        self.assertEqual(caught.exception.as_dict()["error"], "invalid_vat_rates")

    def test_refusals(self):
        self.assertRefused({"rates": [{"country": "HUN", "rate": 27}]},
                           "rates[0].country", "country")
        self.assertRefused({"rates": [{"country": "HU", "rate": 127}]}, "rates[0].rate", "rate")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27.125}]},
                           "rates[0].rate", "rate")
        self.assertRefused({"rates": [{"country": "HU", "rate": True}]}, "rates[0].rate", "rate")
        self.assertRefused({"rates": [{"country": "HU", "rate": 0}]}, "rates[0].rate", "rate")
        self.assertRefused({"rates": [{"country": "HU", "rate": 5, "category": "exempt"}]},
                           "rates[0].rate", "rate")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27, "category": "x"}]},
                           "rates[0].category", "category")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27, "valid_from": "2025-13-01"}]},
                           "rates[0].valid_from", "date")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27, "valid_from": "2025-02-01",
                                       "valid_to": "2025-01-01"}]}, "rates[0].valid_to", "period")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27, "extra": 1}]},
                           "rates[0]", "shape")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27, "note": "a\nb"}]},
                           "rates[0].note", "note")
        self.assertRefused({"home": "DE", "rates": [{"country": "HU", "rate": 27}]},
                           "home", "home")
        self.assertRefused({"rates": [{"country": "HU", "rate": 27}] * (vat.MAX_RATES + 1)},
                           "rates", "too_many")

    def test_standard_rates_of_a_country_do_not_overlap(self):
        self.assertRefused({"rates": [{"country": "SK", "rate": 20, "valid_to": "2025-01-31"},
                                      {"country": "SK", "rate": 23, "valid_from": "2025-01-01"}]},
                           "rates[1]", "overlap")
        data = vat.clean({"rates": [
            {"country": "SK", "rate": 20, "valid_to": "2024-12-31"},
            {"country": "SK", "rate": 23, "valid_from": "2025-01-01"},
            {"country": "HU", "rate": 5, "category": "reduced"},
            {"country": "HU", "rate": 18, "category": "reduced"},
        ]})
        self.assertEqual(len(data["rates"]), 4)
        self.assertRefused({"rates": [{"country": "HU", "rate": 5, "category": "reduced"},
                                      {"country": "HU", "rate": 5, "category": "reduced"}]},
                           "rates[1]", "overlap")

    def test_suggestions_pass_the_check(self):
        data = vat.clean({"home": "HU", "rates": vat.suggestions()})
        self.assertEqual(len(data["rates"]), len(vat.suggestions()))


class CountryTest(unittest.TestCase):
    def test_vat_numbers(self):
        self.assertEqual(vat.countries_in("USt-IdNr.: DE 123 456 789, UID ATU12345678"),
                         ["DE", "AT"])
        self.assertEqual(vat.countries_in("VAT EL123456789 / CHE-123.456.789 MWST"),
                         ["GR", "CH"])
        self.assertEqual(vat.countries_in("Adószám: 12345678-2-42"), ["HU"])

    def test_dates_and_words_are_no_vat_number(self):
        self.assertEqual(vat.countries_in("PAID AT 2025-01-15, IT 12 items, DE 1234"), [])
        self.assertEqual(vat.countries_in("Invoice 20250115-1-23456"), [])

    def test_table_countries(self):
        table = _table({"country": "HU", "rate": 27}, {"country": "DE", "rate": 19}, home="HU")
        self.assertEqual(table.countries("DE123456789"), ["DE"])
        self.assertEqual(table.countries("no number"), ["HU"])
        self.assertEqual(table.countries("FR12345678901"), [])
        single = _table({"country": "DK", "rate": 25})
        self.assertEqual(single.countries("no number"), ["DK"])
        self.assertEqual(_table({"country": "DK", "rate": 25},
                                {"country": "SE", "rate": 25}).countries("x"), [])


class CheckFillTest(unittest.TestCase):
    def setUp(self):
        self.table = _table({"country": "SK", "rate": 20, "valid_to": "2024-12-31"},
                            {"country": "SK", "rate": 23, "valid_from": "2025-01-01"},
                            {"country": "SK", "rate": 10, "category": "reduced"},
                            {"country": "SK", "rate": 0, "category": "reverse"})

    def test_written_rates(self):
        self.assertEqual(self.table.check(["SK"], "2025-03-01", written=[23.0, 10.0]), vat.RATE_OK)
        self.assertEqual(self.table.check(["SK"], "2025-03-01", written=[20.0]), vat.RATE_OFF)
        self.assertEqual(self.table.check(["SK"], "2024-03-01", written=[20.0]), vat.RATE_OK)

    def test_rate_of_net_and_vat(self):
        self.assertEqual(self.table.check(["SK"], "2025-03-01", net=1000.0, vat=230.0), vat.RATE_OK)
        self.assertEqual(self.table.check(["SK"], "2025-03-01", net=1000.0, vat=270.0),
                         vat.RATE_OFF)
        self.assertEqual(self.table.check(["SK"], "2025-03-01", net=-1000.0, vat=-230.0),
                         vat.RATE_OK)
        self.assertEqual(self.table.check(["SK"], "2025-03-01", net=1000.0, vat=0.0), vat.RATE_OK)

    def test_unchecked(self):
        self.assertEqual(self.table.check([], "2025-03-01", written=[23.0]), vat.RATE_UNCHECKED)
        self.assertEqual(vat.RateTable().check(["SK"], "2025-03-01", written=[23.0]),
                         vat.RATE_UNCHECKED)
        self.assertEqual(self.table.check(["SK"], "2025-03-01", net=1000.0), vat.RATE_UNCHECKED)

    def test_fill_rate_by_date(self):
        self.assertEqual(self.table.fill_rate(["SK"], "2025-03-01"), 23.0)
        self.assertEqual(self.table.fill_rate(["SK"], "2024-03-01"), 20.0)
        self.assertIsNone(self.table.fill_rate(["SK", "HU"], "2025-03-01"))
        self.assertIsNone(self.table.fill_rate([], "2025-03-01"))

    def test_stored_table_that_no_longer_passes_is_empty(self):
        self.assertFalse(vat.RateTable.of({"rates": [{"country": "X", "rate": 1}]}).configured)
        self.assertFalse(vat.RateTable.of(None).configured)
        table = vat.RateTable.of({"rates": [{"country": "HU", "rate": 27},
                                            {"country": "HU", "rate": 0, "category": "exempt"}]})
        self.assertEqual(table.rates_of(["HU"]), {27.0})
        self.assertEqual(table.rates_of(["DE"]), set())


if __name__ == "__main__":
    unittest.main()
