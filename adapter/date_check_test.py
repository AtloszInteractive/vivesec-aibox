"""Day counts held to arithmetic (test 6, V1: "1090 nap", right: 38).

  Push-Location adapter; python -m unittest date_check_test; Pop-Location
"""
import datetime
import unittest

import date_check as dc

ROW = "TAN-FM-19044,Fürjes Műanyagtechnika Kft.,2023-10-19,2026-10-31"
SOURCES = [ROW, "Audit napja: 2026-12-08", "Fizetési határidő: 30 nap", "Késés (nap): 12"]


def values(text, sources=SOURCES):
    return [value for value, _, _ in dc.unsupported(text, sources)]


class DatesTest(unittest.TestCase):
    def test_the_written_forms_of_a_date(self):
        day = datetime.date(2026, 10, 31)
        for text in ("2026-10-31", "2026.10.31.", "2026. 10. 31.", "2026. október 31-én",
                     "31.10.2026", "31. Oktober 2026", "31 October 2026", "October 31, 2026",
                     "31. oktober 2026"):
            self.assertEqual(dc.dates("Lejárat: %s." % text), [day], text)

    def test_codes_and_impossible_days_are_no_dates(self):
        self.assertEqual(dc.dates("TAN-FM-19044, 2026-13-45, v2.1.3"), [])


class DayCountTest(unittest.TestCase):
    def test_a_wrong_or_unshown_subtraction_is_unsupported(self):
        # V1: the reply as the tester got it, and with the dates it was taken from.
        self.assertEqual(values("1090 nappal az audit napja előtt járt le [#1]."), [1090])
        self.assertEqual(values("Utolsó audit 2023-10-19, lejárat 2026-10-31: 1090 nap."),
                         [1090])
        self.assertEqual(values("It expired 38 days before the audit."), [38])

    def test_the_difference_of_the_answer_s_own_dates_is_supported(self):
        for text in ("Lejárat 2026-10-31 [#1], audit 2026-12-08 [#2]: 38 nappal előtte.",
                     "2026. október 31-én járt le, az audit 2026. december 8-án van: 38 nap.",
                     "Expired on 31 October 2026, audit on December 8, 2026: 38 days.",
                     "Abgelaufen am 31.10.2026, Audit am 08.12.2026: 38 Tage.",
                     "Udløb 2026-10-31, audit 2026-12-08: 38 dage.",
                     # counted with both ends
                     "2026-10-31 és 2026-12-08 között 39 naptári nap."):
            self.assertEqual(values(text), [], text)
            self.assertTrue(dc.proven(text), text)

    def test_a_day_count_the_sources_write_is_supported(self):
        for text in ("A fizetési határidő 30 nap.", "A késés 12 nap.",
                     "TAN-FM-19044: 2026-10-31."):
            self.assertEqual(values(text), [], text)

    def test_digits_inside_a_date_or_a_code_support_nothing(self):
        self.assertEqual(values("19044 nap", [ROW]), [19044])
        self.assertEqual(values("31 nap", [ROW]), [31])

    def test_business_days_and_other_words_are_not_checked(self):
        for text in ("5 munkanap alatt", "within 5 working days", "binnen 5 Arbeitstagen",
                     "5 tag a bizottságban", "a napló 7 bejegyzése"):
            self.assertEqual(values(text), [], text)

    def test_replace_marks_only_the_unsupported_number(self):
        text, removed = dc.replace_unsupported(
            "Lejárt 1090 nappal az audit előtt; határidő 30 nap.", SOURCES, "[ellenőrizetlen]")
        self.assertEqual((text, removed),
                         ("Lejárt [ellenőrizetlen] nappal az audit előtt; határidő 30 nap.", 1))


class SpansTest(unittest.TestCase):
    """X13 (test 8): "24 m² × 90 nap": the 90 days are the source's date range."""

    def test_a_date_range_of_a_source_line_gives_its_days_and_months(self):
        for source in ("Időtartam: 2026-06-01 – 2026-08-29, díj 450 Ft/m2/nap",
                       "Közterület-használat június 1-jétől augusztus 29-ig",
                       "Zeitraum: 1. Juni bis 29. August 2026"):
            days, _ = dc.spans([source])
            self.assertEqual(days, {89, 90}, source)
            self.assertEqual(values("A díj 90 napra szól.", [source]), [], source)
        self.assertEqual(dc.spans(["2026-06-01 – 2026-08-31"])[1], {3})
        # dates on different lines are no range
        self.assertEqual(dc.spans(["Kezdet: 2026-06-01\nVége: 2026-08-29"]), (set(), set()))
        self.assertEqual(values("A díj 95 napra szól.", ["2026-06-01 – 2026-08-29"]), [95])


class HourCountTest(unittest.TestCase):
    """Test 8, X16: hours between a work order's report and the call-out."""
    SOURCES = ["Munkalap: ML-2026-0456; Bejelentés: 2026-11-02 08:15; "
               "Kiszállás: 2026-11-05 15:15", "Kiszállás a bejelentéstől 48 órán belül."]

    def test_the_answer_s_own_moments_prove_the_hours(self):
        for text in ("Bejelentés 2026-11-02 08:15, kiszállás 2026-11-05 15:15: 79 óra telt el.",
                     "2026. november 2. 08:15-kor jelentették, november 5. 15:15-kor szálltak "
                     "ki: 79 órát vett igénybe.",
                     "2026-09-03 10:00 és 09-04 15:30 között 29 óra 30 perc telt el.",
                     "Reported 2026-11-02 08:15, on site 2026-11-05 15:15: 79 hours."):
            self.assertEqual(values(text, []), [], text)
            self.assertTrue(dc.proven(text), text)

    def test_an_unshown_or_wrong_hour_count_is_unsupported(self):
        self.assertEqual(values("79 óra telt el [#1].", []), [79])
        self.assertEqual(values("Bejelentés 2026-11-02 08:15, kiszállás 2026-11-05 15:15: "
                                "29 óra 30 perc.", []), [29])
        # the source's own figure ("48 órán belül") and a day span times 24
        self.assertEqual(values("A vállalás 48 óra.", self.SOURCES), [])
        self.assertEqual(values("2026-11-02 és 2026-11-04 között 48 óra.", []), [])
        self.assertEqual(dc.datetimes("2026-11-02 08:15 és 11-05 15:15"),
                         [datetime.datetime(2026, 11, 2, 8, 15),
                          datetime.datetime(2026, 11, 5, 15, 15)])


if __name__ == "__main__":
    unittest.main()
