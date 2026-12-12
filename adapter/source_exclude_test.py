import unittest

import scope
import source_exclude
import workpack

ALPHA = "/storage/drives/alpha"
BETA = "/storage/drives/beta"


class ParseTest(unittest.TestCase):
    def test_unset_or_empty_gives_the_defaults_and_off_none(self):
        for raw in (None, "", "  "):
            self.assertEqual(source_exclude.parse(raw), source_exclude.DEFAULT_MARKERS)
        for raw in ("off", "OFF", "none"):
            self.assertEqual(source_exclude.parse(raw), ())

    def test_markers_are_folded_and_bad_ones_dropped(self):
        warnings = []
        markers = source_exclude.parse(" _Demó , ab, x/y, ..z, .hidden, _demo ,_NEM ",
                                       warn=warnings.append)
        self.assertEqual(markers, ("_demo", "_nem"))
        self.assertEqual(len(warnings), 4)

    def test_no_valid_marker_falls_back_to_the_defaults(self):
        warnings = []
        self.assertEqual(source_exclude.parse("a, ../x", warn=warnings.append),
                         source_exclude.DEFAULT_MARKERS)
        self.assertTrue(warnings)


class ExcludedTest(unittest.TestCase):
    def test_a_marked_folder_or_file_and_everything_below_it(self):
        for path in (ALPHA + "/_kizart", ALPHA + "/_kizart/bemutato.pdf",
                     ALPHA + "/projekt/_Kizárt anyagok/x/use_case.pdf",
                     ALPHA + "/projekt/_kizart_bemutato.pdf",
                     ALPHA + "/_EXCLUDED/demo.pdf", ALPHA + "/_udelukket/a.txt",
                     ALPHA + "/_ausgeschlossen/b.txt"):
            self.assertTrue(source_exclude.is_excluded(path), path)

    def test_other_names_are_sources(self):
        for path in (ALPHA + "/projekt/bemutato.pdf", ALPHA + "/kizart/x.pdf",
                     ALPHA + "/projekt/a_kizart.pdf", ALPHA + "/_demo/x.pdf", ALPHA):
            self.assertFalse(source_exclude.is_excluded(path), path)

    def test_the_drive_s_own_name_never_counts(self):
        drive = "/storage/drives/_kizart_drive"
        self.assertFalse(source_exclude.is_excluded(drive + "/report.pdf"))
        self.assertTrue(source_exclude.is_excluded(drive + "/_kizart/report.pdf"))

    def test_off_and_own_markers(self):
        self.assertFalse(source_exclude.is_excluded(ALPHA + "/_kizart/x.pdf", markers=()))
        self.assertTrue(source_exclude.is_excluded(ALPHA + "/DEMO-anyag/x.pdf",
                                                   markers=("demo",)))
        self.assertFalse(source_exclude.is_excluded(ALPHA + "/_kizart/x.pdf",
                                                    markers=("demo",)))

    def test_it_only_narrows_never_widens(self):
        """The exclusion is a further filter on what the scope admits: an
        unmarked path outside the scope or climbing out with `..` stays out,
        and a marked path inside it is left out."""
        req_scope = scope.resolve(ALPHA + "/")

        def source(path):
            return req_scope.contains_path(path) and not workpack.not_a_source(path, None)

        self.assertTrue(source(ALPHA + "/projekt/a.pdf"))
        self.assertFalse(source(ALPHA + "/_kizart/a.pdf"))
        for path in (BETA + "/projekt/a.pdf", ALPHA + "/_kizart/../../beta/a.pdf",
                     ALPHA + "/../beta/a.pdf", ALPHA + "/x/../_kizart/a.pdf"):
            self.assertFalse(source(path), path)
        # A `..` through a marked folder is still marked: nothing is let back in.
        self.assertTrue(source_exclude.is_excluded(ALPHA + "/_kizart/../a.pdf"))


if __name__ == "__main__":
    unittest.main()
