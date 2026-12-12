import io
import re
import unittest
import zipfile

import deck_chart
import docgen
import ooxml_guard
import pptx_master

SALES = {"type": "line", "unit": "", "categories": ["Q1", "Q2", "Q3"],
         "series": [{"name": "R&D", "values": [1.5, 2.0, 2.5], "display": ["1,5", "2,0", "2,5"]},
                    {"name": "Sales", "values": [3.0, 2.0, 4.0], "display": ["3", "2", "4"]}],
         "points": []}


def deck(chart, title="Trend"):
    slides = [{"cover": True, "title": "Deck"}, {"title": title, "bullets": ["Up"], "chart": chart}]
    package = ooxml_guard.check(docgen.builtin_template(), "pptx", name="builtin.pptx")
    data = pptx_master.build(package, slides, "Deck", lang="hu")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return data, {name: z.read(name).decode("utf-8") for name in z.namelist()
                      if name.endswith((".xml", ".rels"))}


class DeckChartTest(unittest.TestCase):
    def test_series_are_literals_with_a_legend_and_the_deck_passes_the_closed_check(self):
        data, parts = deck(SALES)
        ooxml_guard.check(data, "pptx", name="deck.pptx")
        chart = parts["ppt/charts/chart1.xml"]
        self.assertIn("<c:lineChart>", chart)
        self.assertEqual(chart.count("<c:ser>"), 2)
        self.assertIn("<c:v>R&amp;D</c:v>", chart)
        self.assertIn('<c:pt idx="2"><c:v>2.5</c:v></c:pt>', chart)
        self.assertIn("<c:legend>", chart)
        self.assertNotIn("<c:dLbl>", chart)             # two series: the axis, not labels
        self.assertFalse(re.search(r"<c:f>|externalData|embeddings", chart))
        self.assertIn('lang="hu-HU"', chart)

    def test_one_series_shows_each_value_as_the_report_writes_it(self):
        chart = dict(SALES, type="bar", series=SALES["series"][:1])
        _, parts = deck(chart)
        xml = parts["ppt/charts/chart1.xml"]
        self.assertEqual(re.findall(r"<a:t>([^<]*)</a:t>", xml), ["1,5", "2,0", "2,5"])
        self.assertNotIn("<c:legend>", xml)
        self.assertIn('descr="Trend: R&amp;D: Q1 1,5, Q2 2,0, Q3 2,5"', parts["ppt/slides/slide2.xml"])

    def test_a_pie_takes_one_positive_series_else_it_is_a_bar_chart(self):
        pie = dict(SALES, type="pie", series=SALES["series"][1:])
        xml = deck_chart.part(pie).decode("utf-8")
        self.assertIn("<c:pieChart>", xml)
        self.assertEqual(xml.count("<c:dPt>"), 3)
        self.assertNotIn("<c:valAx>", xml)
        self.assertIn("<c:barChart>", deck_chart.part(dict(SALES, type="pie")).decode("utf-8"))
        negative = dict(pie, series=[dict(pie["series"][0], values=[3.0, -1.0, 4.0])])
        self.assertIn("<c:barChart>", deck_chart.part(negative).decode("utf-8"))

    def test_the_value_axis_reads_percent_when_the_labels_do(self):
        """.161 deck run: bars labelled 60,9% and -15,6% stood on an axis of 0,8 and -0,4."""
        def axis(values, shown, zoomed=False):
            return deck_chart.axis_format([{"values": values, "display": shown}], zoomed)
        self.assertEqual(axis([0.609, -0.156], ["60,9%", "\u221215,6%"]), "0%")
        self.assertEqual(axis([8.0, 12.5], ["8%", "12,5%"]), '0"%"')
        self.assertEqual(axis([0.9979, 0.9987], ["99,79%", "99,87%"], zoomed=True), "0.00%")
        self.assertEqual(axis([1.5, 2.0], ["1,5", "2,0"]), "General")
        self.assertEqual(axis([0.5, 2.0], ["50%", "7%"]), "General")    # neither reading
        chart = dict(SALES, type="bar", series=[
            {"name": "Growth", "values": [0.609, -0.156], "display": ["60,9%", "-15,6%"]}],
            categories=["Budapest", "North"])
        self.assertIn('<c:numFmt formatCode="0%" sourceLinked="0"/>',
                      deck_chart.part(chart).decode("utf-8"))

    def test_a_single_point_draws_no_chart(self):
        one = {"points": [{"label": "Q1", "value": 5.0, "display": "5"}]}
        self.assertIsNone(deck_chart.part(one))
        _, parts = deck(one)
        self.assertFalse([name for name in parts if name.startswith("ppt/charts/")])
        self.assertNotIn("graphicFrame", parts["ppt/slides/slide2.xml"])


if __name__ == "__main__":
    unittest.main()
